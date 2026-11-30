"""로봇 이동 nav_move·nav_stop (PC에서: pytest esp32/tests). docs/navigation.md §6."""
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
utime = sys.modules["utime"]
sys.modules.setdefault("ujson", __import__("json"))

import config  # noqa: E402
from controllers import serial_cmd  # noqa: E402
from services import nav as nav_mod  # noqa: E402


class FakeGait:
    def __init__(self):
        self.calls = []

    def drive(self, stride, angle):
        self.calls.append(("drive", stride, angle))

    def stop(self):
        self.calls.append(("stop",))


class Flag:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def make(monkeypatch, alive=True):
    monkeypatch.setattr(nav_mod, "log", lambda *_: None)
    gait = FakeGait()
    rhythm = Flag(mode="idle")
    hb = Flag(alive=alive)
    hb.pi_alive = lambda: hb.alive
    tilt = Flag(tipped=False)
    return nav_mod.Nav(gait, rhythm, hb, tilt), gait, rhythm, hb, tilt


def test_move_clamps_and_stops_after_ttl(monkeypatch):
    n, gait, *_ = make(monkeypatch)
    assert n.move(250, -45, 500, now=1000) == (True, None)
    assert gait.calls == [("drive", config.NAV_STRIDE_LIMIT_MM, -config.NAV_ANGLE_LIMIT_DEG)] and n.active
    n.tick(1499)
    assert n.active
    n.tick(1500)
    assert not n.active and n.last_stop == "ttl" and gait.calls[-1] == ("stop",)


def test_resend_extends_ttl(monkeypatch):
    n, *_ = make(monkeypatch)
    n.move(50, 0, 500, now=0)
    n.move(50, 0, 500, now=400)
    n.tick(800)
    assert n.active


def test_ttl_capped(monkeypatch):
    n, *_ = make(monkeypatch)
    n.move(50, 0, 60000, now=0)
    n.tick(config.NAV_TTL_MAX_MS)
    assert not n.active


def test_refuses_when_busy_no_pi_or_tipped(monkeypatch):
    n, gait, rhythm, hb, tilt = make(monkeypatch)
    rhythm.mode = "walking"
    assert n.move(50, 0, 500, 0) == (False, "busy")
    rhythm.mode, hb.alive = "idle", False
    assert n.move(50, 0, 500, 0) == (False, "no_pi")
    hb.alive, tilt.tipped = True, True
    assert n.move(50, 0, 500, 0) == (False, "tipped")
    assert gait.calls == [] and not n.active
    tilt.tipped = False
    assert n.move("x", 0, 500, 0) == (False, "bad")       # 숫자가 아님


def test_stops_on_pi_lost_tipped_or_f3(monkeypatch):
    for attr, val, why in (("hb", False, "no_pi"), ("tilt", True, "tipped"), ("rhythm", "walking", "busy")):
        n, gait, rhythm, hb, tilt = make(monkeypatch)
        n.move(50, 10, 1000, now=0)
        if attr == "hb":
            hb.alive = val
        elif attr == "tilt":
            tilt.tipped = val
        else:
            rhythm.mode = val
        n.tick(100)
        assert not n.active and n.last_stop == why


def test_zero_command_stops(monkeypatch):
    n, gait, *_ = make(monkeypatch)
    n.move(50, 0, 500, 0)
    assert n.move(0, 0, 500, 10) == (True, None) and not n.active


def make_serial(monkeypatch, nav):
    fake_select = types.SimpleNamespace(POLLIN=1, poll=lambda: types.SimpleNamespace(register=lambda *a: None))
    monkeypatch.setattr(serial_cmd, "select", fake_select)
    sent = []
    monkeypatch.setattr(serial_cmd, "send", sent.append)
    monkeypatch.setattr(serial_cmd, "log", lambda *_: None)
    rhythm = Flag(mode="idle", stopped=0)
    rhythm.stop = lambda: setattr(rhythm, "stopped", rhythm.stopped + 1)
    s = serial_cmd.SerialCommands(Flag(), rhythm, None, None, None, nav)
    return s, sent, rhythm


def test_serial_nav_move_ack_and_stop_also_stops_nav(monkeypatch):
    n, gait, *_ = make(monkeypatch)
    s, sent, rhythm = make_serial(monkeypatch, n)
    s._handle_line('{"t":"nav_move","id":5,"stride":40,"angle":-10,"ttl_ms":600}')
    assert sent[-1] == {"t": "ack", "id": 5, "ok": True} and n.active and gait.calls[-1] == ("drive", 40, -10)
    s._handle_line('{"t":"stop","id":6}')
    assert not n.active and rhythm.stopped == 1
    s._handle_line('{"t":"nav_move","stride":40,"angle":0,"ttl_ms":600}')
    s._handle_line('{"t":"nav_stop"}')
    assert not n.active and n.last_stop == "nav_stop"


def test_serial_without_nav_refuses(monkeypatch):
    s, sent, _ = make_serial(monkeypatch, None)
    s._handle_line('{"t":"nav_move","id":1,"stride":40}')
    assert sent[-1] == {"t": "ack", "id": 1, "ok": False, "err": "unknown"}


class FakeIn:
    """sys.stdin 대신: 바이트를 하나씩 내준다 (buffer)."""

    def __init__(self, data):
        self.data = bytearray(data)

    def read(self, n):
        out, self.data = bytes(self.data[:n]), self.data[n:]
        return out


def test_poll_survives_garbage_bytes(monkeypatch):
    """USB 연결 순간의 깨진 바이트 → 그 줄만 버리고 다음 명령은 정상 처리 (예전엔 UnicodeError로 메인 루프가 멈춤)."""
    n, gait, *_ = make(monkeypatch)
    s, sent, _ = make_serial(monkeypatch, n)
    data = bytes([0x48, 0x21, 0x9F, 0xFF, 0xFE, 0x30, 0x0A]) + b'{"t":"nav_move","id":9,"stride":30,"angle":0,"ttl_ms":500}' + bytes([0x0A])
    feed = FakeIn(data)
    s._stdin_b = feed
    s._poll = types.SimpleNamespace(poll=lambda t: len(feed.data) > 0)
    s.poll()
    assert sent[-1] == {"t": "ack", "id": 9, "ok": True} and n.active


def test_gait_drive_skips_repeated_same_command(monkeypatch):
    """Pi가 0.2초마다 같은 nav_move를 보내도 MechDog move()는 값이 바뀔 때만 (걸음 흔들림 방지)."""
    calls = []

    class FakeDog:
        def set_default_pose(self):
            calls.append("pose")

        def move(self, s, a):
            calls.append((s, a))
    monkeypatch.setitem(sys.modules, "HW_MechDog", types.SimpleNamespace(MechDog=FakeDog))
    from services import gait as gait_mod
    g = gait_mod.Gait()
    calls.clear()
    g.drive(40, -5)
    g.drive(40, -5)
    g.drive(40, -10)
    g.stop()
    g.drive(40, -10)
    assert calls == [(40, -5), (40, -10), (0, 0), (40, -10)]


class FakeSonarDev:
    def __init__(self, vals):
        self.vals = list(vals)

    def getDistance(self):
        return self.vals.pop(0) if len(self.vals) > 1 else self.vals[0]


def test_sonar_needs_consecutive_near_readings():
    from drivers.sonar import Sonar
    s = Sonar(FakeSonarDev([21, 80, 21, 22, 90]))
    t = 0
    seen = []
    for _ in range(5):
        seen.append(s.near(t, 25))
        t += config.SONAR_READ_MS
    assert seen == [False, False, False, True, False]     # 한 번 튄 21은 무시, 두 번 연속이면 장애물
    assert Sonar(None).near(0, 25) is False and Sonar(FakeSonarDev([5])).near(0, None) is False


def test_obstacle_blocks_forward_but_not_turn_in_place(monkeypatch):
    from drivers.sonar import Sonar
    n, gait, rhythm, hb, tilt = make(monkeypatch)
    n.sonar = Sonar(FakeSonarDev([20]))
    n.sonar.near(0, config.NAV_STOP_CM)                    # 첫 번째 가까움
    assert n.move(40, 0, 600, now=config.SONAR_READ_MS) == (False, "obstacle")
    assert not n.active and n.last_stop == "obstacle"
    assert n.move(0, 30, 600, now=2 * config.SONAR_READ_MS) == (True, None)   # 제자리 회전은 허용


def test_obstacle_stops_while_walking(monkeypatch):
    from drivers.sonar import Sonar
    n, gait, *_ = make(monkeypatch)
    n.sonar = Sonar(FakeSonarDev([100, 100, 20, 20]))
    assert n.move(40, 0, 1500, now=0) == (True, None)
    t = 0
    while n.active and t < 1000:
        t += config.SONAR_READ_MS
        n.tick(t)
    assert not n.active and n.last_stop == "obstacle" and gait.calls[-1] == ("stop",)


def test_ack_has_front_cm_and_turning_reads_sonar(monkeypatch):
    from drivers.sonar import Sonar
    n, gait, *_ = make(monkeypatch)
    n.sonar = Sonar(FakeSonarDev([137.5]))
    s, sent, _ = make_serial(monkeypatch, n)
    s._handle_line('{"t":"nav_move","id":3,"stride":0,"angle":30,"ttl_ms":600}')   # 제자리 회전 중에도 읽음
    assert sent[-1] == {"t": "ack", "id": 3, "ok": True, "front_cm": 137.5}
    n.sonar = None
    s._handle_line('{"t":"nav_move","id":4,"stride":0,"angle":30,"ttl_ms":600}')
    assert "front_cm" not in sent[-1]                                              # 센서 없으면 필드 없음
