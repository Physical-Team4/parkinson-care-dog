# 로봇 이동 (담당: A, docs/navigation.md §6). Pi가 nav_move를 5~10Hz로 다시 보내는 동안만 걷는다.
# 안전 규칙 (Pi와 상관없이): ttl_ms 지남·Pi 하트비트 끊김·넘어짐 → 정지. F3 박자 보행 중에는 거절.
# 앞 초음파: 앞으로 걸을 때(보폭 > 0) NAV_STOP_CM 안에 장애물이면 정지·거절("obstacle"). 제자리 회전·뒤로는 막지 않음.
import utime

import config
from controllers.serial_cmd import log


def _clamp(v, lim):
    return max(-lim, min(lim, v))


class Nav:
    def __init__(self, gait, rhythm, hb, tilt, sonar=None):
        self.gait = gait
        self.rhythm = rhythm
        self.hb = hb
        self.tilt = tilt
        self.sonar = sonar            # drivers/sonar.py. None이면 장애물 정지 없음
        self.active = False
        self._until = None
        self._stride = 0
        self.last_stop = None         # 마지막 정지 이유 (디버그)

    def _blocked(self, stride, now):
        # 이동 중에는 보폭과 상관없이 늘 읽는다 (제자리 회전 중 거리 → Pi가 가장 트인 쪽을 고름). 막는 건 앞으로 걸을 때만
        if self.sonar is None:
            return False
        if config.NAV_STOP_CM is None:
            self.sonar.update(now)
            return False
        near = self.sonar.near(now, config.NAV_STOP_CM)
        return stride > 0 and near

    def front_cm(self, now):
        """최근 앞 초음파 거리(cm). 없으면 None (ack·status의 front_cm)."""
        return self.sonar.recent_cm(now) if self.sonar is not None else None

    def move(self, stride, angle, ttl_ms, now):
        """반환 (ok, err). err: busy(F3 보행 중) / no_pi(하트비트 없음) / tipped / obstacle(앞 장애물) / bad"""
        if self.rhythm.mode != "idle":
            return False, "busy"
        if not self.hb.pi_alive():
            return False, "no_pi"
        if self.tilt.tipped:
            return False, "tipped"
        try:
            stride = int(_clamp(int(stride), config.NAV_STRIDE_LIMIT_MM))
            angle = int(_clamp(int(angle), config.NAV_ANGLE_LIMIT_DEG))
            ttl = int(min(max(int(ttl_ms), 0), config.NAV_TTL_MAX_MS))
        except Exception:
            return False, "bad"
        if stride == 0 and angle == 0:
            self.stop("zero")
            return True, None
        if self._blocked(stride, now):
            self.stop("obstacle")
            return False, "obstacle"
        self.gait.drive(stride, angle)
        self.active = True
        self._stride = stride
        self._until = utime.ticks_add(now, ttl)
        return True, None

    def stop(self, why="stop"):
        if self.active:
            self.gait.stop()
            log("nav stop " + why)
        self.active = False
        self._until = None
        self._stride = 0
        self.last_stop = why

    def tick(self, now):
        if not self.active:
            return
        if utime.ticks_diff(now, self._until) >= 0:
            self.stop("ttl")
        elif not self.hb.pi_alive():
            self.stop("no_pi")
        elif self.tilt.tipped:
            self.stop("tipped")
        elif self.rhythm.mode != "idle":
            self.stop("busy")
        elif self._blocked(self._stride, now):
            self.stop("obstacle")
