# 머리 앞 초음파 거리 (담당: A, docs/navigation.md §11 ②). 장치는 눈(drivers/eyes.py)과 같은 I2CSonar.
# getDistance() 단위: cm (M0 2026-11-30 A: 20cm에 21.0, 50cm에 48.6). 150cm 이상은 들쭉날쭉.
# 쓰는 곳: 가까운 장애물 정지(NAV_STOP_CM), Pi 찾기에서 "가장 트인 쪽" 고르기 (front_cm).
# 장치가 없거나 읽기 실패면 아무것도 막지 않는다 (None).
import utime

import config


class Sonar:
    def __init__(self, dev):
        self._dev = dev               # Hiwonder_IIC.I2CSonar (eyes.dev). None이면 꺼짐
        self._at = None
        self.cm = None                # 마지막으로 읽은 값 (실패면 None)
        self._near = 0                # 기준 안쪽으로 연속 읽힌 횟수

    def reset(self):
        self._near = 0
        self._at = None

    def update(self, now, limit_cm=None):
        """SONAR_READ_MS마다 한 번 읽는다. limit_cm이 있으면 그 안쪽 연속 횟수를 센다."""
        if self._dev is None:
            return
        if self._at is not None and utime.ticks_diff(now, self._at) < config.SONAR_READ_MS:
            return
        self._at = now
        try:
            v = float(self._dev.getDistance())
        except Exception:
            v = None
        self.cm = v
        if limit_cm is not None and v is not None and 0 < v <= limit_cm:
            self._near += 1
        else:
            self._near = 0            # 읽기 실패·0 이하·멀리 → 연속 끊김

    def near(self, now, limit_cm):
        """limit_cm 안에 장애물이 SONAR_NEAR_COUNT번 연속 읽히면 True."""
        if self._dev is None or limit_cm is None:
            return False
        self.update(now, limit_cm)
        return self._near >= config.SONAR_NEAR_COUNT

    def recent_cm(self, now, max_age_ms=1000):
        """최근(max_age_ms 안)에 읽은 거리. 없으면 None."""
        if self._at is None or self.cm is None or utime.ticks_diff(now, self._at) > max_age_ms:
            return None
        return round(self.cm, 1)
