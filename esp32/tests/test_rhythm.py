"""F3 리듬 큐잉: 뒤 ToF로 사람 기다리기·멈춤·다시 출발, gait_end (PC에서: pytest esp32/tests)."""
import json
import sys
import types
from pathlib import Path

import pytest

ESP32 = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ESP32))
utime = types.ModuleType("utime")
utime.ticks_diff = lambda a, b: a - b
utime.ticks_ms = lambda: 0
utime.ticks_add = lambda a, b: a + b
utime.sleep_ms = lambda ms: None
sys.modules.setdefault("utime", utime)
sys.modules.setdefault("ujson", json)

import config  # noqa: E402
from drivers import vl53l1x  # noqa: E402
from services import rhythm as rhythm_mod  # noqa: E402

LIMIT = config.FOLLOW_LIMIT_CM_DEFAULT


class Fake:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        return lambda *a: self.calls.append((name,) + a) or True


class FakeTof:
    def __init__(self, enabled=True, found_on_retry=False):
        self.enabled, self.cm = enabled, None
        self.found_on_retry, self.finds = found_on_retry, 0

    def find(self):
        self.finds += 1
        self.enabled = self.enabled or self.found_on_retry
        return self.enabled

    def update(self, now):
        pass

    def distance_cm(self):
        return self.cm


@pytest.fixture
def env(monkeypatch):
    sent = []
    monkeypatch.setattr(rhythm_mod, "send", sent.append)
    monkeypatch.setattr(rhythm_mod, "log", lambda *_: None)
    tof, gait = FakeTof(), Fake()
    r = rhythm_mod.Rhythm(Fake(), gait, Fake(), tof)
    return types.SimpleNamespace(r=r, tof=tof, gait=gait, sent=sent)


def run(r, start, end, step=50):
    for now in range(start, end + 1, step):
        r.tick(now)


def walks(gait):
    return sum(1 for c in gait.calls if c[0] == "walk")


def test_waits_for_person_then_walks_without_counting_restart(env):
    r = env.r
    assert r.start(96, now=0) == (True, None)
    assert r.mode == "paused" and walks(env.gait) == 0
    run(r, 0, 2000)                                   # 아무도 없음 → 계속 기다림
    assert r.mode == "paused" and r.stop_count == 0
    env.tof.cm = 80
    run(r, 2050, 2050 + config.FOLLOW_FOUND_CONFIRM_MS)
    assert r.mode == "walking" and walks(env.gait) == 1
    assert r.restart_count == 0 and r.follow_distance_cm == 80


def test_lost_pauses_found_restarts_and_gait_end(env):
    r = env.r
    env.tof.cm = 80
    r.start(96, now=0)
    run(r, 0, 1000)
    assert r.mode == "walking"
    env.tof.cm = LIMIT + 10                           # 한계보다 멀어짐 = 놓침
    run(r, 1050, 1050 + config.FOLLOW_LOST_CONFIRM_MS)
    assert r.mode == "paused" and r.stop_count == 1
    env.tof.cm = 90
    run(r, 2100, 2100 + config.FOLLOW_FOUND_CONFIRM_MS)
    assert r.mode == "walking" and r.restart_count == 1
    r.stop(now=60000)
    assert r.mode == "idle" and r.follow_distance_cm is None
    (end,) = env.sent
    assert end == {"t": "gait_end", "started_ms": 0, "ended_ms": 60000, "avg_bpm": 96.0,
                   "target_bpm": 96, "stop_count": 1, "restart_count": 1}


def test_lost_too_long_ends_session(env):
    r = env.r
    env.tof.cm = 80
    r.start(96, now=0)
    run(r, 0, 1000)
    env.tof.cm = None
    run(r, 1050, 1050 + config.FOLLOW_LOST_END_MS)
    assert r.mode == "idle"
    assert len(env.sent) == 1 and env.sent[0]["stop_count"] == 1


def test_nobody_came_sends_no_gait_end(env):
    r = env.r
    r.start(96, now=0)
    run(r, 0, config.FOLLOW_LOST_END_MS + 100)
    assert r.mode == "idle" and env.sent == []


def test_avg_bpm_is_time_weighted_and_walk_again_only_changes_bpm(env):
    r = env.r
    env.tof.cm = 80
    r.start(80, now=0)
    run(r, 0, 1000)
    assert r.start(100, now=30000) == (True, None)    # 보행 중 walk → 박자만 바꿈
    assert r.mode != "idle"
    r.stop(now=60000)
    (end,) = env.sent
    assert end["avg_bpm"] == 90.0 and end["target_bpm"] == 80 and end["started_ms"] == 0


def test_without_tof_start_is_refused(monkeypatch):
    monkeypatch.setattr(rhythm_mod, "log", lambda *_: None)
    monkeypatch.setattr(config, "RHYTHM_REQUIRE_TOF", True)
    gait, tof = Fake(), FakeTof(enabled=False)
    r = rhythm_mod.Rhythm(Fake(), gait, Fake(), tof)
    assert r.start(96, now=0) == (False, "no tof")     # 사람과 상관없이 걷지 않음 (검증 5-1)
    assert r.mode == "idle" and walks(gait) == 0 and tof.finds == 1
    assert rhythm_mod.Rhythm(Fake(), gait, Fake(), None).start(96, now=0) == (False, "no tof")


def test_tof_found_again_at_start(monkeypatch):
    monkeypatch.setattr(rhythm_mod, "log", lambda *_: None)
    monkeypatch.setattr(config, "RHYTHM_REQUIRE_TOF", True)
    tof = FakeTof(enabled=False, found_on_retry=True)  # 부팅 때 못 찾았지만 시작할 때 찾음
    r = rhythm_mod.Rhythm(Fake(), Fake(), Fake(), tof)
    assert r.start(96, now=0) == (True, None) and r.mode == "paused"


def test_tof_restarted_at_every_start_even_if_found(env):
    # 2026-12-03 실기기: 부팅 때 찾았어도 측정이 멈춰 값이 계속 None → 보행 시작마다 다시 초기화
    assert env.r.start(50, now=0) == (True, None) and env.tof.finds == 1
    env.r.stop(100)
    assert env.r.start(50, now=200) == (True, None) and env.tof.finds == 2


def test_bad_bpm_refused_before_tof_check(env):
    env.tof.enabled = False
    assert env.r.start(150, now=0) == (False, "bpm range") and env.tof.finds == 0


def test_without_tof_walks_right_away_when_allowed(monkeypatch):
    monkeypatch.setattr(config, "RHYTHM_REQUIRE_TOF", False)
    sent = []
    monkeypatch.setattr(rhythm_mod, "send", sent.append)
    monkeypatch.setattr(rhythm_mod, "log", lambda *_: None)
    gait = Fake()
    r = rhythm_mod.Rhythm(Fake(), gait, Fake(), FakeTof(enabled=False))
    r.start(96, now=0)
    assert r.mode == "walking" and walks(gait) == 1
    run(r, 0, 20000)
    assert r.mode == "walking" and r.follow_distance_cm is None
    r.stop(now=20000)
    assert sent[0]["stop_count"] == 0


def test_bad_bpm_refused(env):
    assert env.r.start(150, now=0) == (False, "bpm range")
    assert env.r.mode == "idle"


# ── 드라이버: 중앙값·무효값·멈춤 ──
def make_tof(monkeypatch, reads):
    monkeypatch.setattr(vl53l1x, "log", lambda *_: None)
    t = vl53l1x.VL53L1X.__new__(vl53l1x.VL53L1X)
    t.enabled, t._hist, t._last_new, t._last_read = True, [], None, None
    it = iter(reads)
    t.read = lambda: next(it)
    t._w = lambda *a: None
    return t


def test_tof_median_and_invalid(monkeypatch):
    t = make_tof(monkeypatch, [1000, 1200, None, 900, 5000])
    for i in range(5):
        t.update(i * config.TOF_READ_MS)
    assert t.distance_cm() == 120.0                   # [900,1000,1200,5000] 중앙값 1200mm
    t2 = make_tof(monkeypatch, [None, None, 800])
    for i in range(3):
        t2.update(i * config.TOF_READ_MS)
    assert t2.distance_cm() is None                   # 유효값이 절반 이하


def test_tof_stale_drops_value(monkeypatch):
    t = make_tof(monkeypatch, [1000] + [vl53l1x.NO_NEW] * 50)
    t.update(0)
    assert t.distance_cm() == 100.0
    now = 0
    while now <= config.TOF_STALE_MS + config.TOF_READ_MS:
        now += config.TOF_READ_MS
        t.update(now)
    assert t.distance_cm() is None


def test_tof_disabled_by_config(monkeypatch):
    monkeypatch.setattr(config, "TOF_ENABLED", False)
    t = vl53l1x.VL53L1X()
    assert not t.enabled and t.distance_cm() is None
    t.update(0)                                       # 꺼져 있으면 아무것도 안 읽음


def test_tof_not_found_on_pc(monkeypatch):
    monkeypatch.setattr(config, "TOF_ENABLED", True)  # PC에는 Hiwonder_IIC가 없음 → 꺼진 채로
    monkeypatch.setattr(vl53l1x, "log", lambda *_: None)
    t = vl53l1x.VL53L1X()
    assert not t.enabled and t.distance_cm() is None


def test_stops_walking_when_pi_heartbeat_lost(env):
    """Pi 신호가 끊기면 (USB 분리·Pi 멈춤) 보행을 스스로 멈춘다. 대기 중에는 아무것도 안 함."""
    r = env.r
    env.tof.cm = 80
    r.start(96, now=0)
    run(r, 0, 1000)
    assert r.mode == "walking"
    assert r.guard_pi(True, 1100) is False and r.mode == "walking"
    assert r.guard_pi(False, 6000) is True
    assert r.mode == "idle" and ("stop",) in env.gait.calls
    (end,) = env.sent
    assert end["t"] == "gait_end"                      # 기록은 남김 (Pi가 다시 연결돼야 전달됨)
    assert r.guard_pi(False, 7000) is False            # 이미 멈춤 → 다시 안 함


def test_pi_lost_while_waiting_for_person_also_stops(env):
    r = env.r
    r.start(96, now=0)                                  # 뒤에 사람 없음 → paused (박자음은 나는 중)
    assert r.mode == "paused"
    assert r.guard_pi(False, 500) is True and r.mode == "idle"


# ── 레이저: 리듬 큐잉 밖에서는 꺼짐 유지 ──
def test_laser_guard_runs_while_idle(env):
    r = env.r
    run(r, 0, 1000)                                    # 보행 안 함
    guards = [c for c in r.laser.calls if c[0] == "guard"]
    assert len(guards) >= 1000 // config.LASER_GUARD_MS
    assert not [c for c in r.laser.calls if c[0] == "on"]


def test_forced_laser_off_does_not_outlive_session(env):
    r = env.r
    env.tof.cm = 80
    r.start(96, now=0)
    r.force_laser(False)                               # 이번 보행 동안 깜빡임 끔
    run(r, 0, 3000)
    assert not [c for c in r.laser.calls if c[0] == "on"]
    r.stop(now=3000)
    r.start(96, now=4000)                              # 다음 보행은 다시 박자 깜빡임
    run(r, 4000, 6000)
    assert [c for c in r.laser.calls if c[0] == "on"]


def test_laser_driver_reclaims_pin(monkeypatch):
    calls = []

    class FakePin:
        OUT = 1

        def __init__(self, n, mode=None, value=None):
            calls.append(("new", n, value))

        def init(self, mode, value=None):
            calls.append(("init", value))

        def value(self, v):
            calls.append(("value", v))

    monkeypatch.setitem(sys.modules, "machine", types.SimpleNamespace(Pin=FakePin))
    sys.modules.pop("drivers.laser", None)
    from drivers import laser as laser_mod
    las = laser_mod.Laser(23)
    assert calls[0] == ("new", 23, 0) and las.is_on() is False
    las.on()
    las.guard()                                        # 켜져 있을 때는 건드리지 않음
    assert calls[-1] == ("init", 1)
    las.off()
    las.guard()
    assert calls[-2:] == [("init", 0), ("init", 0)]
    assert laser_mod.Laser(None).is_on() is None
