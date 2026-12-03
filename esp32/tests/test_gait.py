"""걸음 타이밍: 리듬 보행이 바꾼 값을 이동(drive) 때 기본값으로 되돌리는지 (PC에서: pytest esp32/tests)."""
import json
import sys
import types
from pathlib import Path

ESP32 = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ESP32))
utime = types.ModuleType("utime")
utime.ticks_diff = lambda a, b: a - b
utime.ticks_ms = lambda: 0
utime.ticks_add = lambda a, b: a + b
utime.sleep_ms = lambda ms: None
sys.modules.setdefault("utime", utime)
sys.modules.setdefault("ujson", json)


class FakeDog:
    def __init__(self):
        self.calls = []

    def set_default_pose(self):
        self.calls.append(("pose",))

    def set_gait_params(self, *a):
        self.calls.append(("params",) + a)

    def move(self, *a):
        self.calls.append(("move",) + a)


hw = types.ModuleType("HW_MechDog")
hw.MechDog = FakeDog
sys.modules["HW_MechDog"] = hw

import config  # noqa: E402
from services import gait as gait_mod  # noqa: E402


def make():
    g = gait_mod.Gait()
    g._dog.calls.clear()
    return g, g._dog


def test_drive_after_rhythm_restores_nav_gait_params():
    g, dog = make()
    g.set_tempo(1200)                                   # 50 BPM 리듬 보행
    assert dog.calls[-1][0] == "params" and dog.calls[-1][2] == 1200 - config.GAIT_LIFT_MS
    g.stop()
    dog.calls.clear()
    g.drive(40, 0)                                      # 그 뒤 방으로 보내기
    assert dog.calls == [("params",) + config.NAV_GAIT_PARAMS, ("move", 40, 0)]
    dog.calls.clear()
    g.drive(40, 0)                                      # 한 번만 되돌림, 같은 명령은 다시 안 보냄
    g.drive(0, 30)
    assert dog.calls == [("move", 0, 30)]


def test_drive_without_rhythm_does_not_touch_params():
    g, dog = make()
    g.drive(40, 0)
    assert dog.calls == [("move", 40, 0)]


def test_rhythm_after_drive_sets_tempo_again():
    g, dog = make()
    g.drive(40, 0)
    g.set_tempo(1200)
    g.drive(40, 0)                                      # 리듬 뒤 같은 보폭이라도 되돌린 뒤 다시 move
    assert ("params",) + config.NAV_GAIT_PARAMS in dog.calls and dog.calls[-1] == ("move", 40, 0)
