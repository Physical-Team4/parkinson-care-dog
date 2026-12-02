# USB 시리얼 명령 처리 (담당: D, F3 명령은 C와 합의). 형식: docs/serial-protocol.md
# USB = REPL 포트. 디버그는 log()로 '#' 붙여 출력.
import sys
import select
import ujson
import utime

import config
from services import sounds

MAX_LINE = 256
# WonderCode는 업로드할 때 백슬래시 이스케이프를 진짜 글자로 바꿔 버린다 → 이 파일에는 백슬래시를 쓰지 않는다 (2026-12-01 C)
NL = chr(10)                  # 줄바꿈 문자
NL_B = bytes([10])            # 줄바꿈 바이트


def log(text):
    sys.stdout.write("# " + str(text) + NL)


def send(msg):
    sys.stdout.write(ujson.dumps(msg) + NL)


class SerialCommands:
    def __init__(self, heartbeat, rhythm, medication, mp3, buzzer, nav=None):
        self.hb = heartbeat
        self.nav = nav                # 로봇 이동 (services/nav.py, A). None이면 nav_* 거절
        self.rhythm = rhythm
        self.medication = medication
        self.mp3 = mp3
        self.buzzer = buzzer
        self._poll = select.poll()
        self._poll.register(sys.stdin, select.POLLIN)
        self._stdin_b = getattr(sys.stdin, "buffer", None)   # 바이트 읽기 (없으면 글자 읽기 + 예외 처리)
        self._buf = b""
        # Pi 배터리 상태 (pi_low / shutdown). 서비스가 보고 경보 모드를 준비한다 (D-001)
        self.pi_battery_low = False
        self.pi_shutting_down = False

    def poll(self):
        # 읽을 수 있는 동안만 한 바이트씩 (블로킹 금지). 바이트로 모아 줄 단위로 글자로 바꾼다:
        # USB를 꽂거나 mpremote가 접속할 때 깨진 바이트(잡음)가 들어오면, 글자로 읽다가 UnicodeError로
        # 메인 루프 전체가 멈췄다 (2026-11-30 A 실기기). 이제 그 줄만 버리고 계속 돈다.
        n = 0
        while n < 1024 and self._poll.poll(0):   # 잡음이 계속 들어와도 한 번에 너무 오래 붙잡지 않음
            n += 1
            try:
                if self._stdin_b is not None:
                    ch = self._stdin_b.read(1)
                else:
                    ch = sys.stdin.read(1).encode()
            except Exception:
                self._buf = b""
                continue
            if not ch:
                break
            if ch == NL_B:
                raw, self._buf = self._buf, b""
                try:
                    line = raw.decode()
                except Exception:
                    log("bad bytes")
                    continue
                self._handle_line(line)
            elif len(self._buf) < MAX_LINE:
                self._buf += ch
            else:
                self._buf = b""

    def _handle_line(self, line):
        line = line.strip()
        if not line:
            return
        try:
            msg = ujson.loads(line)
            t = msg["t"]
        except Exception:
            log("bad line")
            return
        msg_id = msg.get("id")
        ok, err = True, None
        extra = None                  # ack에 덧붙일 값 (nav_move → front_cm)
        if t == "hb":
            self.hb.beat()
        elif t == "walk":
            ok, err = self.rhythm.start(msg.get("bpm", config.BPM_DEFAULT))
        elif t == "stop":             # 어떤 상황에서든 "멈춰" 한 번으로 보행·이동 모두 정지
            self.rhythm.stop()
            if self.nav is not None:
                self.nav.stop("stop")
        elif t == "nav_move":
            if self.nav is None:
                ok, err = False, "unknown"
            else:
                now = utime.ticks_ms()
                ok, err = self.nav.move(msg.get("stride", 0), msg.get("angle", 0), msg.get("ttl_ms", 0), now)
                cm = self.nav.front_cm(now)
                if cm is not None:
                    extra = {"front_cm": cm}  # Pi 찾기: 둘러볼 때 가장 트인 쪽 고르기
        elif t == "nav_stop":
            if self.nav is not None:
                self.nav.stop("nav_stop")
        elif t == "bpm":
            ok, err = self.rhythm.set_bpm(msg.get("bpm"))
        elif t == "laser":
            self.rhythm.force_laser(bool(msg.get("on")))
        elif t == "settings":
            # 모든 필드 선택: 있는 것만 반영 (now만 오는 시계 맞추기 메시지도 있음)
            if "now" in msg:
                self.medication.set_clock(msg["now"], utime.ticks_ms())
            if "med_times" in msg:
                self.medication.set_times(msg["med_times"])
            self.rhythm.apply_settings(msg)
        elif t == "med_ack":
            self.medication.confirm(msg.get("due"), "voice")
        elif t == "pi_low":
            # "로봇을 충전해 주세요" (MP3_TRACK_PI_LOW, None이면 부저)
            self.pi_battery_low = True
            sounds.play("pi_low", self.mp3, self.buzzer, utime.ticks_ms())
            log("pi battery low " + str(msg.get("pct")))
        elif t == "shutdown":
            # Pi가 곧 꺼짐 → hb 끊김 전에 무응답으로 보고 이후 경보는 현장 소리로 (D-001)
            self.pi_battery_low = True
            self.pi_shutting_down = True
            self.hb.shutdown()
            sounds.play("shutdown", self.mp3, self.buzzer, utime.ticks_ms())
            log("pi shutdown " + str(msg.get("reason")))
        elif t == "sound":
            ok, err = self.play_sound(msg.get("track"))
        elif t == "cue":              # Pi가 알려 주는 짧은 현장 신호 (지금은 "도와줘" 한 번 들음만)
            if msg.get("what") == "sos_again":
                ok = sounds.play("sos_again", self.mp3, self.buzzer, utime.ticks_ms()) is not None
                err = None if ok else "no sound"
            else:
                ok, err = False, "bad cue"
        else:
            ok, err = False, "unknown"
        if msg_id is not None:
            reply = {"t": "ack", "id": msg_id, "ok": ok}
            if err:
                reply["err"] = err
            if extra:
                reply.update(extra)
            send(reply)

    def play_sound(self, track):
        """Pi `sound` → MP3 트랙 재생 (F4 발성 훈련 안내 등, D-016). 기존 drivers/mp3.py를 그대로 쓴다.
        - 보행(박자음이 MP3를 씀) 중에는 거절: 박자음이 끊기지 않게 (err "busy")
        - track은 SD 카드 파일 번호(1 이상 정수). 번호는 Pi 설정에서만 정한다 (여기서 추측하지 않음)
        - ack ok는 "재생 명령을 모듈에 보냄"까지. 소리가 끝났는지는 알 수 없다 (모듈이 끝 신호를 안 줌, 미확인)"""
        if type(track) is not int or track < 1:
            return False, "bad track"
        if self.rhythm.mode != "idle":
            return False, "busy"
        if not self.mp3.play(track):
            return False, "no mp3"
        log("sound " + str(track))
        return True, None

    def send_status(self, rhythm, laser, battery, tilt, now):
        mode = rhythm.mode
        if mode == "idle" and self.nav is not None and self.nav.active:
            mode = "navigating"           # 로봇 이동 중 (Pi F7 누적 멈춤, docs/navigation.md)
        elif mode == "idle" and self.medication.pending_due is not None:
            mode = "medication"           # 복약 확인 기다리는 중 (보행 중이면 보행이 먼저)
        elif mode == "idle" and battery.external_power(now):
            mode = "charging"             # 충전기(외부 전원) 연결됨. 우선순위: 보행 > 복약 > 충전 > 대기
        send({
            "t": "status",
            "mode": mode,
            "dog_battery_pct": battery.pct(now),   # LiPo가 아니거나 못 읽으면 None (drivers/battery.py)
            "follow_distance_cm": rhythm.follow_distance_cm,
            "laser_on": laser.is_on(),
            "bpm": rhythm.bpm if rhythm.mode != "idle" else None,   # paused(사람 기다림)에도 박자음은 계속
            "robot_tipped": tilt.tipped,  # IMU 기울기 (services/tilt.py). IMU 없으면 None
            # 진단용 (2026-11-30): 잔량·충전 판정에 쓴 전압 중앙값(mV). Pi는 아직 대시보드로 보내지 않음
            # (robot_status에 열 없음, docs/serial-protocol.md). 시리얼 모니터·PC 중계로 충전기 연결 시 실측할 때 사용
            "dog_battery_mv": battery.mv(now),
        })
