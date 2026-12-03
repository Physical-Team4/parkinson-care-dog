"""눈 RGB 쓰기 (drivers/eyes.py, PC에서: pytest esp32/tests).
2026-12-03 실기기: 복약 중 터치 뒤 눈이 주황으로 남음 → 쓰기 실패를 기록하고 다시 쓴다 (실기기 효과 미검증)."""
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
sys.modules.setdefault("ujson", __import__("json"))

import config  # noqa: E402
from drivers import eyes as eyes_mod  # noqa: E402

ORANGE, GREEN, OFF = (0xFF, 0x60, 0x00), (0x00, 0xFF, 0x00), (0, 0, 0)


class FakeSonar:
    """setRGB가 fail_left번 실패(OSError)한 뒤 성공. 성공한 색만 shown에 남긴다."""
    opened = []

    def __init__(self, bus, fail_left=0):
        self.shown, self.calls, self.fail_left = [], 0, fail_left
        FakeSonar.opened.append(self)

    def setRGB(self, which, r, g, b):
        self.calls += 1
        if self.fail_left:
            self.fail_left -= 1
            raise OSError(116)            # ETIMEDOUT
        self.shown.append((r, g, b))


def make(monkeypatch, fail_first=0, fail_reopened=0):
    """눈 하나. 처음 연 장치는 fail_first번, 다시 연 장치는 fail_reopened번 실패."""
    FakeSonar.opened = []
    clock = {"t": 0}
    monkeypatch.setattr(eyes_mod.utime, "ticks_ms", lambda: clock["t"])
    logs = []
    monkeypatch.setattr(eyes_mod, "log", logs.append)
    iic = types.SimpleNamespace(
        IIC=lambda bus: bus,
        I2CSonar=lambda bus: FakeSonar(bus, fail_first if not FakeSonar.opened else fail_reopened))
    monkeypatch.setitem(sys.modules, "Hiwonder_IIC", iic)
    return eyes_mod.Eyes(), clock, logs


def run(e, clock, until_ms, step=5):
    while clock["t"] < until_ms:
        clock["t"] += step
        e.tick(clock["t"])


def test_writes_once_when_device_ok(monkeypatch):
    e, clock, logs = make(monkeypatch)
    e.color(*ORANGE)
    clock["t"] = 100
    e.color(*GREEN)
    clock["t"] = 600
    e.off()
    run(e, clock, 2000)
    assert FakeSonar.opened[0].shown == [ORANGE, GREEN, OFF]
    assert logs == []


def test_failed_write_is_logged_once_and_retried(monkeypatch):
    """예전: 예외를 버려 마지막 색(주황)이 남고 기록도 없음 → 지금: 기록 1번 + 다시 써서 꺼짐."""
    e, clock, logs = make(monkeypatch, fail_first=3)
    e.color(*ORANGE)                      # 실패 1
    run(e, clock, 2000)                   # 200ms마다 다시: 실패 2·3 → 성공
    assert FakeSonar.opened[0].shown == [ORANGE]
    assert logs[0].startswith("warn: eyes write failed")
    assert logs[-1] == "eyes ok after 3 failures"
    assert len(logs) == 2
    e.off()
    assert FakeSonar.opened[0].shown == [ORANGE, OFF]


def test_latest_color_wins(monkeypatch):
    """실패한 주황을 다시 쓰기 전에 초록 → 꺼짐이 오면 마지막 색(꺼짐)만 쓴다."""
    e, clock, logs = make(monkeypatch, fail_first=1)
    e.color(*ORANGE)                      # 실패
    clock["t"] = 100
    e.color(*GREEN)                       # 아직 다시 쓸 때 아님 (200ms)
    clock["t"] = 150
    e.off()
    run(e, clock, 1000)
    assert FakeSonar.opened[0].shown == [OFF]


def test_reopens_device_after_repeated_failures(monkeypatch):
    e, clock, logs = make(monkeypatch, fail_first=1000, fail_reopened=0)
    e.off()
    run(e, clock, config.EYES_RETRY_MS * (config.EYES_REOPEN_AFTER + 2))
    assert len(FakeSonar.opened) == 2                     # 처음 + 다시 연 장치
    assert FakeSonar.opened[0].calls == config.EYES_REOPEN_AFTER
    assert FakeSonar.opened[1].shown == [OFF]             # 다시 연 장치로 꺼짐
    assert any(m.startswith("eyes reopened") for m in logs)


def test_gives_up_after_max_tries(monkeypatch):
    """계속 실패하면 EYES_RETRY_MAX번 뒤 그만 (메인 루프를 계속 막지 않음). 다음 색 요청 때 다시 시도."""
    e, clock, logs = make(monkeypatch, fail_first=10 ** 6, fail_reopened=10 ** 6)
    e.off()
    run(e, clock, config.EYES_RETRY_MS * (config.EYES_RETRY_MAX + 10))
    total = sum(s.calls for s in FakeSonar.opened)
    assert total == config.EYES_RETRY_MAX
    assert logs[-1] == "warn: eyes gave up after %d tries" % config.EYES_RETRY_MAX
    assert sum(m.startswith("warn: eyes write failed") for m in logs) == 1   # 실패 기록은 1번만
    e.color(*GREEN)
    assert sum(s.calls for s in FakeSonar.opened) == total + 1


def test_back_to_back_writes_are_spaced(monkeypatch):
    """복약 깜빡임 바로 뒤(같은 루프) 터치 주황 → EYES_MIN_GAP_MS 뒤에 쓴다."""
    e, clock, logs = make(monkeypatch)
    e.color(0x00, 0x40, 0xFF)             # 파랑 깜빡임
    e.color(*ORANGE)                      # 같은 시각
    assert FakeSonar.opened[0].shown == [(0x00, 0x40, 0xFF)]
    run(e, clock, config.EYES_MIN_GAP_MS + 5)
    assert FakeSonar.opened[0].shown == [(0x00, 0x40, 0xFF), ORANGE]


def test_no_device_does_nothing(monkeypatch):
    monkeypatch.delitem(sys.modules, "Hiwonder_IIC", raising=False)
    e = eyes_mod.Eyes()
    e.color(*ORANGE)
    e.tick(100)
    assert e.dev is None
