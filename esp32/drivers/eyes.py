# 머리 발광 초음파의 RGB 눈 (담당: D). 내장, IIC1. 위키 예제: Hiwonder_IIC.I2CSonar(Hiwonder_IIC.IIC(1))
# setRGB(0, r, g, b)는 실기기에서 동작 확인함 (D, 터치 테스트). 모듈이 없으면 아무 동작 안 함.
#
# 2026-12-03 실기기(B 장비): 복약 중 터치로 확인하면 눈이 주황으로 남음 (3회 중 3회), 전원을 껐다 켜야 돌아옴.
#   터치·복약 로직은 초록 → 꺼짐을 쓴다 (PC 시뮬레이션 확인) → 눈 쓰기가 장치에 반영되지 않은 것으로 봄. 원인 미확정
#   (docs/validation/2026-12-03-voice-med-m5-device-validation.md 7-2). 예전에는 쓰기 예외를 조용히 버려 기록이 없었다.
# 그래서 (실기기 효과 미검증):
#   - 바라는 색을 기억하고, 쓰기가 실패하면 tick()에서 EYES_RETRY_MS마다 다시 쓴다 (EYES_RETRY_MAX번까지).
#   - EYES_REOPEN_AFTER번 연속 실패할 때마다 장치를 다시 연다.
#   - 실패·복구는 log로 남긴다 ("# eyes write failed ..." / "# eyes ok after N failures").
#   - EYES_MIN_GAP_MS 안에 연달아 쓰지 않는다 (미뤘다가 tick()에서 씀).
# 블로킹 없음: color()는 한 번만 써 보고, 나머지는 tick(now)가 한다.
import utime

import config
from controllers.serial_cmd import log


def _open():
    """눈 장치를 연다. 없거나 실패하면 None."""
    try:
        import Hiwonder_IIC
        return Hiwonder_IIC.I2CSonar(Hiwonder_IIC.IIC(config.EYES_I2C_BUS))
    except Exception:
        return None


class Eyes:
    def __init__(self):
        self._dev = _open()
        self._want = None       # 바라는 색 (r, g, b)
        self._pending = False   # 아직 장치에 못 쓴 색이 있음
        self._last_at = None    # 마지막으로 써 본 시각
        self._fails = 0         # 연속 실패 횟수 (색 요청이 바뀌어도 이어 셈: 로그 1번·다시 열기)
        self._tries = 0         # 지금 색을 써 본 횟수 (EYES_RETRY_MAX면 그만)

    @property
    def dev(self):
        """같은 장치의 초음파 거리(drivers/sonar.py)가 같이 쓴다. 없으면 None.
        주의: 다시 연 뒤에도 Sonar는 처음 받은 객체를 계속 쓴다."""
        return self._dev

    def color(self, r, g, b):
        if self._dev is None:
            return
        self._want = (r, g, b)
        self._pending = True
        self._tries = 0
        self._flush(utime.ticks_ms())

    def off(self):
        self.color(0, 0, 0)

    def tick(self, now):
        if self._pending:
            self._flush(now)

    def _flush(self, now):
        if self._dev is None or not self._pending:
            return
        wait = config.EYES_RETRY_MS if self._fails else config.EYES_MIN_GAP_MS
        if self._last_at is not None and utime.ticks_diff(now, self._last_at) < wait:
            return
        self._last_at = now
        self._tries += 1
        r, g, b = self._want
        try:
            self._dev.setRGB(0, r, g, b)   # 0 = 두 눈 모두
        except Exception as e:
            self._fails += 1
            if self._fails == 1:
                log("warn: eyes write failed " + repr(e))
            if self._fails % config.EYES_REOPEN_AFTER == 0:
                dev = _open()
                if dev is not None:
                    self._dev = dev
                    log("eyes reopened after " + str(self._fails) + " failures")
            if self._tries >= config.EYES_RETRY_MAX:
                self._pending = False      # 메인 루프 보호: 다음 색 요청까지 그만 씀
                log("warn: eyes gave up after " + str(self._tries) + " tries")
            return
        if self._fails:
            log("eyes ok after " + str(self._fails) + " failures")
            self._fails = 0
        self._pending = False
