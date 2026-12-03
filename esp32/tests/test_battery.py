"""MechDog 배터리 전압 → dog_battery_pct (PC에서: pytest esp32/tests)."""
import sys
import types
from pathlib import Path

ESP32 = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ESP32))
utime = types.ModuleType("utime")
utime.ticks_diff = lambda a, b: a - b
utime.ticks_ms = lambda: 0
utime.ticks_add = lambda a, b: a + b
sys.modules.setdefault("utime", utime)

import config  # noqa: E402
from drivers import battery as bat  # noqa: E402

READ = config.DOG_BATTERY_READ_MS


def fw(monkeypatch, values):
    """가짜 Hiwonder.Battery_power: 목록 값을 차례로, None이면 읽기 실패(예외)."""
    it = iter(values)

    def read():
        v = next(it)
        if v is None:
            raise OSError("i2c")
        return v
    monkeypatch.setitem(sys.modules, "Hiwonder", types.SimpleNamespace(Battery_power=read))


def test_to_pct_linear_and_clamped():
    assert bat.to_pct(6400) == 0
    assert bat.to_pct(8400) == 100
    assert bat.to_pct(7400) == 50
    assert bat.to_pct(6000) == 0           # 기준보다 낮아도 0
    assert bat.to_pct(8700) == 100         # 만충 직후 살짝 높아도 100
    assert bat.to_pct(None) is None


def test_external_power_is_not_battery():
    assert bat.to_pct(12660) is None       # 보조배터리 12V 출력 (실기기 값)


def test_unset_thresholds_turn_off(monkeypatch):
    monkeypatch.setattr(config, "DOG_BATTERY_FULL_MV", None)
    assert bat.to_pct(7400) is None


def test_median():
    assert bat.median([]) is None
    assert bat.median([7400]) == 7400
    assert bat.median([7600, 7400, 6900]) == 7400
    assert bat.median([7400, 7600]) == 7500


def test_reads_every_interval_and_warns_once(monkeypatch):
    fw(monkeypatch, [12660, 12660] + [7400] * 20)
    logs = []
    b = bat.Battery(logs.append)
    assert b.pct(0) is None                               # 1번째 읽기: 보조배터리
    assert b.pct(READ // 2) is None                       # 간격 안에서는 다시 안 읽음
    assert len(logs) == 1 and "unmeasurable" in logs[0]   # 12660 = 측정 불가 (ADC 포화)
    assert b.pct(READ) is None                            # 2번째 읽기: 같은 이유 → 경고 다시 안 함
    assert len(logs) == 1
    t = READ
    while b.pct(t) is None:                               # LiPo로 바꾸면 중앙값이 바뀌는 대로 %
        t += READ
    assert b.pct(t) == 50
    assert t <= 4 * READ                                  # 창 안 값 과반이 LiPo가 되면 (보조배터리 2번 + LiPo 3번)


def test_servo_dips_and_noise_do_not_jump_pct(monkeypatch):
    """2026-11-28 실기기: %가 2초 사이 10%p 넘게 흔들림 → 순간 전압 강하·잡음은 중앙값으로 무시."""
    # 7400mV(50%) 근처 ±40mV 잡음 + 가끔 서보 순간 강하 6900mV(25%)·튐 7900mV(75%)
    seq = [7400, 7420, 6900, 7380, 7410, 7900, 7390, 7400, 6900, 7430, 7370, 7400, 7900, 7410, 7390] * 3
    fw(monkeypatch, seq)
    b = bat.Battery()
    shown = [b.pct(i * READ) for i in range(len(seq))]
    assert max(shown) - min(shown) <= 2                   # 예전 방식이면 25%~75%로 오르내림
    assert all(48 <= p <= 52 for p in shown)


def test_hysteresis_and_real_drop(monkeypatch):
    """1%p 사이 깜빡임은 무시, 실제로 내려가면 따라감."""
    fw(monkeypatch, [7400, 7420, 7400, 7420, 7400, 7420] + [7000] * 30)
    b = bat.Battery()
    first = [b.pct(i * READ) for i in range(6)]
    assert len(set(first)) == 1                           # 50 ↔ 51 깜빡이지 않음
    later = [b.pct((6 + i) * READ) for i in range(30)]
    assert later[-1] == 30                                # 7000mV = 30%
    assert later == sorted(later, reverse=True)           # 내려가는 방향으로만 (오르내림 없음)


def test_read_failure_gives_none_not_old_value(monkeypatch):
    """데이터 수신 실패가 창 시간 넘게 이어지면 예전 값을 계속 보내지 않고 None."""
    n_fail = config.DOG_BATTERY_WINDOW_MS // READ + 2
    fw(monkeypatch, [7400] * 3 + [None] * n_fail)
    logs = []
    b = bat.Battery(logs.append)
    assert [b.pct(i * READ) for i in range(3)] == [50, 50, 50]
    assert b.pct(4 * READ) == 50                          # 잠깐 실패는 창 안 값으로 유지
    assert b.pct((3 + n_fail - 1) * READ) is None         # 창 안에 읽은 값이 없음 → 없음
    assert any("no reading" in m for m in logs)


def test_external_power_flag_is_stable(monkeypatch):
    """충전기·외부 전원 판정도 중앙값: 한 번 튄 값으로 '충전 중'이 깜빡이지 않음 (2026-11-28 '충전기 없이 charging').
    충전 추정을 켰을 때(DOG_BATTERY_CHARGE_DETECT True)의 동작."""
    monkeypatch.setattr(config, "DOG_BATTERY_CHARGE_DETECT", True)
    fw(monkeypatch, [8300, 8300, 9100, 8300, 8300] + [9500] * 30 + [8300] * 30)
    b = bat.Battery()
    flags = [b.external_power(i * READ) for i in range(5)]
    assert flags == [False] * 5                           # 9100 한 번 → 무시
    on = [b.external_power((5 + i) * READ) for i in range(30)]
    assert on[-1] is True and on.index(True) <= 5         # 충전기 꽂음 → 몇 초 뒤 True 유지
    assert all(on[on.index(True):])
    off = [b.external_power((35 + i) * READ) for i in range(30)]
    assert off[-1] is False and all(not f for f in off[off.index(False):])   # 분리 → 해제


def test_saturated_reading_is_unmeasurable_not_charging(monkeypatch):
    """2026-12-01 실기기: ADC가 최댓값(4095)에 걸려 Battery_power()가 계속 12660 → '충전 중'이 아니라 측정 불가."""
    fw(monkeypatch, [12660] * 20)
    logs = []
    b = bat.Battery(logs.append)
    for i in range(20):
        assert b.pct(i * READ) is None
        assert b.saturated(i * READ) is True
        assert b.external_power(i * READ) is False
    assert len(logs) == 1 and "unmeasurable" in logs[0]


def test_saturation_check_can_be_turned_off(monkeypatch):
    monkeypatch.setattr(config, "DOG_BATTERY_SATURATED_MV", None)
    monkeypatch.setattr(config, "DOG_BATTERY_CHARGE_DETECT", True)
    fw(monkeypatch, [12660] * 3)
    b = bat.Battery()
    assert b.saturated(0) is False
    assert b.external_power(0) is True                    # 예전 판정 (외부 전원)


def test_saturation_value_differs_by_board(monkeypatch):
    """2026-12-03 보고: 충전기 없이 12600 고정 → 예전 기준(12660)에 안 걸려 '충전 중'으로 보였음.
    보드마다 포화값이 달라도(12600·12660) 측정 불가, 충전 아님."""
    for v in (12600, 12660):
        fw(monkeypatch, [v] * 5)
        logs = []
        b = bat.Battery(logs.append)
        assert b.pct(0) is None
        assert b.saturated(0) is True
        assert b.external_power(0) is False
        assert len(logs) == 1 and "unmeasurable" in logs[0]


def test_charge_detect_off_by_default_means_unmeasurable(monkeypatch):
    """충전 추정을 끈 기본값: LiPo 범위를 넘는 값(예: 9500)은 충전이 아니라 측정 불가."""
    assert config.DOG_BATTERY_CHARGE_DETECT is False
    fw(monkeypatch, [9500] * 5)
    b = bat.Battery()
    assert b.pct(0) is None
    assert b.saturated(0) is True
    assert b.external_power(0) is False


def test_no_firmware_module(monkeypatch):
    monkeypatch.delitem(sys.modules, "Hiwonder", raising=False)
    b = bat.Battery()
    assert b.pct(0) is None
    assert b.mv(0) is None
