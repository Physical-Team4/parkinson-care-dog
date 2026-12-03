# F3 리듬 큐잉 보행 (담당: C): 박자 타이머 + 레이저 깜빡임 + MP3 박자음 + 뒤 ToF로 사람 기다리기.
# 동작 (docs/serial-protocol.md "F3 리듬 큐잉"):
#   walk → (ToF 있으면) paused로 사람 기다림 → 보이면 walking → 놓치면 paused (stop_count)
#   → 다시 보이면 walking (restart_count) → 오래 놓치거나 stop이면 끝 → gait_end 1번
#   박자음·레이저는 paused에서도 계속 (사람이 박자를 듣고 따라오게)
import utime

import config
from controllers.serial_cmd import log, send


class Rhythm:
    def __init__(self, laser, gait, mp3, tof=None):
        self.laser = laser
        self.gait = gait
        self.mp3 = mp3
        self.tof = tof                # drivers/vl53l1x.py. None·비활성이면 기다리지 않고 바로 걷는다
        self.mode = "idle"            # idle / walking / paused
        self.bpm = config.BPM_DEFAULT
        self.follow_limit_cm = config.FOLLOW_LIMIT_CM_DEFAULT
        self.follow_distance_cm = None
        self.beat_count = 0
        self._next_beat = None
        self._laser_off_at = None
        self._forced_laser = None
        self._guard_at = None         # 다음 레이저 꺼짐 재확인 시각
        # 세션 (gait_end)
        self.stop_count = 0
        self.restart_count = 0
        self._started_ms = None
        self._target_bpm = None
        self._bpm_since = None        # 지금 박자가 시작된 시각 (시간 가중 평균)
        self._bpm_ms_sum = 0          # Σ 박자 × 그 박자로 지낸 ms
        self._found_once = False      # 처음 사람을 찾아 출발한 것은 restart로 세지 않음
        self._lost_since = None
        self._found_since = None

    def _beat_ms(self):
        return 60000 // self.bpm

    def _following(self):
        return self.tof is not None and self.tof.enabled

    def start(self, bpm, now=None):
        if self.mode != "idle":       # 이미 보행 중: 세션을 새로 열지 않고 박자만
            return self.set_bpm(bpm, now)
        if bpm is None or not (config.BPM_MIN <= bpm <= config.BPM_MAX):
            return False, "bpm range"
        if self.tof is not None:
            # 보행 시작마다 다시 찾고 연속 측정을 새로 시작한다. 부팅 때 못 찾은 경우(2026-12-02 검증 5-1)뿐 아니라,
            # 찾았어도 측정이 멈춰 값이 계속 None인 경우가 있었다 (2026-12-03 A 실기기: 앱에서만 follow_distance_cm 계속 null,
            # 같은 드라이버로 MechDog 켜진 뒤 새로 초기화하면 정상). 센서가 있으면 약 0.1~1초 걸림.
            self.tof.find()
        if not self._following() and config.RHYTHM_REQUIRE_TOF:
            log("warn: rhythm refused - no tof (person cannot be followed)")
            return False, "no tof"    # 사람과 상관없이 계속 걷지 않게. Pi는 대시보드 명령에 failed "no tof"
        ok, err = self.set_bpm(bpm, now)
        if not ok:
            return ok, err
        now = utime.ticks_ms() if now is None else now
        self.beat_count = 0
        self._next_beat = now
        self._forced_laser = None     # 이전 laser 강제 명령은 새 보행에 넘기지 않음
        self.stop_count = self.restart_count = 0
        self._started_ms = now
        self._target_bpm = bpm
        self._bpm_since = now
        self._bpm_ms_sum = 0
        self._lost_since = self._found_since = None
        self.gait.set_tempo(self._beat_ms())
        if self._following():
            self.mode = "paused"      # 뒤에 사람이 보일 때까지 제자리 (박자음은 시작)
            self._found_once = False
            log("rhythm start " + str(bpm) + " bpm, waiting for person")
        else:
            self.mode = "walking"
            self._found_once = True
            self.gait.walk(config.GAIT_SPEED)
            log("rhythm start " + str(bpm) + " bpm, no tof")
        return True, None

    def guard_pi(self, pi_alive, now):
        """Pi 신호(hb)가 끊기면 보행을 멈춘다 (A, 2026-12-02). 보행은 Pi의 walk로만 시작하고, 대시보드 정지·
        음성 "멈춰"도 Pi를 거친다 → USB가 빠지거나 Pi가 멈추면 멈출 방법이 전원 스위치뿐이라 스스로 선다.
        (이동 nav_move는 이미 ttl로 멈춤.) 기준 시간은 PI_TIMEOUT_MS (Pi 무응답 경보와 같음). 반환: 멈췄으면 True"""
        if self.mode != "idle" and not pi_alive:
            log("pi lost -> rhythm stop")
            self.stop(now, "pi_lost")
            return True
        return False

    def stop(self, now=None, reason="stop"):
        was_active = self.mode != "idle"
        self.mode = "idle"
        self._next_beat = None
        self.follow_distance_cm = None
        self._forced_laser = None     # 강제 끄기가 다음 보행까지 남지 않게 (2026-12-02 검증 4-6)
        self.laser.off()
        self.gait.stop()
        self.mp3.pause()
        if was_active and self._found_once:
            self._send_gait_end(utime.ticks_ms() if now is None else now, reason)
        elif was_active:
            log("rhythm end " + reason + " before the person came - no gait_end")

    def _add_bpm_time(self, now):
        if self._bpm_since is not None:
            self._bpm_ms_sum += self.bpm * utime.ticks_diff(now, self._bpm_since)
            self._bpm_since = now

    def _send_gait_end(self, now, reason):
        self._add_bpm_time(now)
        dur = utime.ticks_diff(now, self._started_ms)
        avg = round(self._bpm_ms_sum / dur, 1) if dur > 0 else float(self.bpm)
        send({
            "t": "gait_end",
            "started_ms": self._started_ms,
            "ended_ms": now,
            "avg_bpm": avg,
            "target_bpm": self._target_bpm,
            "stop_count": self.stop_count,
            "restart_count": self.restart_count,
        })
        log("rhythm end " + reason + " stops " + str(self.stop_count) + " restarts " + str(self.restart_count))
        self._started_ms = self._bpm_since = None

    def set_bpm(self, bpm, now=None):
        if bpm is None or not (config.BPM_MIN <= bpm <= config.BPM_MAX):
            return False, "bpm range"
        if self.mode != "idle":
            self._add_bpm_time(utime.ticks_ms() if now is None else now)
        self.bpm = bpm
        if self.mode != "idle":
            self.gait.set_tempo(self._beat_ms())
        return True, None

    def force_laser(self, on):
        self._forced_laser = on
        self.laser.on() if on else self.laser.off()

    def apply_settings(self, msg):
        if msg.get("bpm") is not None:
            self.set_bpm(msg["bpm"])
        if msg.get("follow_limit_cm") is not None:
            self.follow_limit_cm = msg["follow_limit_cm"]

    def _follow(self, now):
        """뒤 사람 거리로 walking ↔ paused. 오래 놓치면 끝."""
        if not self._following():
            return
        self.tof.update(now)
        d = self.tof.distance_cm()
        self.follow_distance_cm = d
        if d is not None and d <= self.follow_limit_cm:
            self._lost_since = None
            if self.mode == "paused":
                if self._found_since is None:
                    self._found_since = now
                elif utime.ticks_diff(now, self._found_since) >= config.FOLLOW_FOUND_CONFIRM_MS:
                    self._found_since = None
                    self.mode = "walking"
                    if self._found_once:
                        self.restart_count += 1
                    self._found_once = True
                    self.gait.walk(config.GAIT_SPEED)
                    log("person found " + str(d) + " cm - walk")
            return
        self._found_since = None
        if self._lost_since is None:
            self._lost_since = now
        lost_ms = utime.ticks_diff(now, self._lost_since)
        if lost_ms >= config.FOLLOW_LOST_END_MS:
            log("person lost too long - end")
            self.stop(now, "lost")
        elif self.mode == "walking" and lost_ms >= config.FOLLOW_LOST_CONFIRM_MS:
            self.mode = "paused"
            self.stop_count += 1
            self.gait.stop()
            log("person lost - waiting")

    def tick(self, now):
        self.gait.tick(now)
        if self._guard_at is None or utime.ticks_diff(now, self._guard_at) >= 0:
            self._guard_at = utime.ticks_add(now, config.LASER_GUARD_MS)
            self.laser.guard()        # 꺼져 있어야 할 때 다시 끔 (펌웨어가 IO23을 건드림, drivers/laser.py)
        if self._laser_off_at is not None and utime.ticks_diff(now, self._laser_off_at) >= 0:
            if self._forced_laser is None:
                self.laser.off()
            self._laser_off_at = None
        if self.mode == "idle":
            return
        self._follow(now)
        if self.mode == "idle" or self._next_beat is None:
            return
        if utime.ticks_diff(now, self._next_beat) >= 0:
            if self._forced_laser is None:
                self.laser.on()
                self._laser_off_at = utime.ticks_add(now, config.LASER_BLINK_MS)
            self.mp3.play(config.MP3_TRACK_BEAT)   # 트랙 번호 None이면 소리 없이 진행
            self.beat_count += 1
            # 예정 시각 기준으로 다음 박자를 잡아 밀리지 않게 함
            self._next_beat = utime.ticks_add(self._next_beat, self._beat_ms())
