# MechDog 배터리 전압 → dog_battery_pct (담당: D). 형식: docs/serial-protocol.md
# 펌웨어 Hiwonder.Battery_power() = 전원 전압 mV (위키, 공식 시리얼 CMD|6|$와 같은 값).
#   실기기 (2026-11-27): 보조배터리(12V 출력)로 켰을 때 12660으로 고정 → LiPo가 아니면 잔량을 알 수 없음.
# 변환: DOG_BATTERY_EMPTY_MV = 0%, DOG_BATTERY_FULL_MV = 100% 직선. DOG_BATTERY_MAX_VALID_MV보다 높으면
#   LiPo가 아닌 외부 전원으로 보고 None ("데이터 없음") — 100%로 잘못 보이지 않게.
#
# 흔들림 줄이기 (2026-11-30, D): 실기기에서 %가 2초 사이 10%p 넘게 오르내림 (validation 2026-11-28 6-2).
#   원인: 5초마다 전압을 한 번만 읽어 그대로 %로 바꿈 → 서보가 움직이는 순간의 전압 강하·측정 잡음이 그대로 보임.
#   1. DOG_BATTERY_READ_MS마다 읽어 최근 DOG_BATTERY_WINDOW_MS 안의 값만 모은다 (읽기 실패는 넣지 않음).
#   2. 그 중앙값(median)으로 %·외부 전원을 판단한다 → 순간 튐 하나는 무시된다.
#   3. %는 DOG_BATTERY_HYSTERESIS_PCT 이상 바뀔 때만 새 값으로 (1%p 사이 깜빡임 방지).
#   4. 창 안에 읽은 값이 하나도 없으면 None — 예전 값이나 지어낸 값을 보내지 않는다.
# 실제 잔량 곡선이 직선이 아니고(LiPo), 보행 중 전압은 낮게 나온다 → %는 추정치. 멀티미터 비교는 docs/todo.md.
#
# 측정 불가 (2026-12-01, D): 중앙값이 DOG_BATTERY_SATURATED_MV 이상이면 측정 회로(ADC)가 최댓값에 걸린 것.
#   실제 전압을 모르므로 %는 None, external_power()도 False ("충전 중"으로 단정하지 않음).
#   대시보드는 ESP32 응답 중 + 잔량 없음 + 충전 아님을 "측정 불가"로 표시 (dashboard/static/js/model.js connectionRows).
# 충전 추정 끔 (2026-12-03, D): 12600 고정 보드가 SATURATED(12660)에 안 걸려 "충전 중"으로 보임.
#   포화 기준을 12000으로 낮추고, 전압으로 충전을 추정하는 판정은 DOG_BATTERY_CHARGE_DETECT(기본 False)로 끔
#   → LiPo 범위(8.9V)를 넘는 값은 모두 "측정 불가". 충전기 실측 기준이 생기면 다시 켠다.
import utime

import config


def to_pct(mv):
    """mV → 0~100 정수. 기준값이 없거나 범위 밖(외부 전원)이면 None."""
    empty, full, max_valid = config.DOG_BATTERY_EMPTY_MV, config.DOG_BATTERY_FULL_MV, config.DOG_BATTERY_MAX_VALID_MV
    if mv is None or empty is None or full is None or full <= empty:
        return None
    if max_valid is not None and mv > max_valid:
        return None
    pct = (mv - empty) * 100 / (full - empty)
    return int(round(max(0, min(100, pct))))


def median(values):
    """값 목록의 중앙값 (짝수 개면 가운데 두 값의 평균, 정수). 빈 목록이면 None."""
    if not values:
        return None
    s = sorted(values)
    n = len(s)
    if n % 2:
        return s[n // 2]
    return (s[n // 2 - 1] + s[n // 2]) // 2


class Battery:
    def __init__(self, log=None):
        self._read = None
        try:
            import Hiwonder
            self._read = Hiwonder.Battery_power
        except Exception:
            self._read = None
        self._log = log
        self._at = None
        self._samples = []          # [(ticks, mV), ...] 최근 창 안의 읽은 값
        self._shown = None          # 마지막으로 보낸 % (히스테리시스 기준)
        self._warned = None

    def _sample(self, now):
        if self._read is None:
            return
        if self._at is None or utime.ticks_diff(now, self._at) >= config.DOG_BATTERY_READ_MS:
            self._at = now
            try:
                self._samples.append((now, int(self._read())))
            except Exception:
                pass                # 읽기 실패는 버림. 창 안에 값이 없으면 None이 된다
        window = config.DOG_BATTERY_WINDOW_MS
        self._samples = [(t, v) for (t, v) in self._samples if utime.ticks_diff(now, t) < window]

    def mv(self, now):
        """최근 창 안 전압의 중앙값 (mV). 읽은 값이 없으면 None."""
        self._sample(now)
        return median([v for (_, v) in self._samples])

    def saturated(self, now):
        """전압을 잴 수 없으면 True: 중앙값 >= DOG_BATTERY_SATURATED_MV (측정 회로 포화),
        또는 충전 감지를 끈 상태(DOG_BATTERY_CHARGE_DETECT False)에서 LiPo 범위(DOG_BATTERY_MAX_VALID_MV)를 넘을 때."""
        mv = self.mv(now)
        if mv is None:
            return False
        sat = getattr(config, "DOG_BATTERY_SATURATED_MV", None)
        if sat is not None and mv >= sat:
            return True
        max_valid = config.DOG_BATTERY_MAX_VALID_MV
        return not getattr(config, "DOG_BATTERY_CHARGE_DETECT", False) and max_valid is not None and mv > max_valid

    def external_power(self, now):
        """충전기 등 외부 전원이 꽂혀 있으면 True (DOG_BATTERY_MAX_VALID_MV < 중앙값 전압, 측정 불가 값은 제외).
        ESP32에는 충전 신호선이 없어 전압으로만 추정한다 → 만충 LiPo(8.4V)와 충전 중(8.4V)은 구분 못 함.
        DOG_BATTERY_CHARGE_DETECT가 False면 항상 False (실기기에서 추정이 맞지 않음, config.py)."""
        if not getattr(config, "DOG_BATTERY_CHARGE_DETECT", False):
            return False
        mv = self.mv(now)
        max_valid = config.DOG_BATTERY_MAX_VALID_MV
        return mv is not None and max_valid is not None and mv > max_valid and not self.saturated(now)

    def pct(self, now):
        mv = self.mv(now)
        raw = to_pct(mv)
        if raw is None:
            self._shown = None
        elif self._shown is None or abs(raw - self._shown) >= config.DOG_BATTERY_HYSTERESIS_PCT:
            self._shown = raw
        # 처음 한 번, 그리고 상태가 바뀔 때만 경고 (매초 출력 금지)
        reason = None
        if self._read is None:
            reason = "no Hiwonder.Battery_power"
        elif mv is None:
            reason = "no reading"
        elif config.DOG_BATTERY_EMPTY_MV is None or config.DOG_BATTERY_FULL_MV is None:
            reason = "DOG_BATTERY_*_MV None"
        elif self.saturated(now):
            reason = "unmeasurable: " + str(mv) + "mV (ADC saturated or out of 2S LiPo range)"
        elif raw is None:
            reason = "external power? " + str(mv) + "mV > DOG_BATTERY_MAX_VALID_MV"
        if reason != self._warned:
            self._warned = reason
            if reason and self._log:
                self._log("warn: battery pct off (" + reason + ")")
        return self._shown
