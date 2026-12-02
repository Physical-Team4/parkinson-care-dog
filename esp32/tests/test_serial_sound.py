"""ESP32 `sound` 명령 (F4 발성 훈련 안내, D-016) + status 진단 필드 (PC에서: pytest esp32/tests)."""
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
sys.modules.setdefault("utime", utime)
sys.modules.setdefault("ujson", json)

from controllers import serial_cmd  # noqa: E402


class FakeMp3:
    def __init__(self, ok=True):
        self.ok, self.played = ok, []

    def play(self, track):
        self.played.append(track)
        return self.ok and track is not None


@pytest.fixture
def env(monkeypatch):
    out, logs = [], []
    monkeypatch.setattr(serial_cmd, "send", out.append)
    monkeypatch.setattr(serial_cmd, "log", logs.append)
    sc = serial_cmd.SerialCommands.__new__(serial_cmd.SerialCommands)   # select.poll(stdin) 없이 (Windows)
    sc.hb = types.SimpleNamespace(beat=lambda: None)
    sc.rhythm = types.SimpleNamespace(mode="idle")
    sc.medication = types.SimpleNamespace(pending_due=None)
    sc.mp3 = FakeMp3()
    sc.buzzer = None
    sc.nav = None                     # 로봇 이동 (services/nav.py) 없음
    return types.SimpleNamespace(sc=sc, out=out, logs=logs)


def handle(env, msg):
    env.sc._handle_line(json.dumps(msg))
    return env.out[-1]


def test_sound_plays_track_and_acks(env):
    assert handle(env, {"t": "sound", "id": 5, "track": 12}) == {"t": "ack", "id": 5, "ok": True}
    assert env.sc.mp3.played == [12]


@pytest.mark.parametrize("track", [None, 0, -1, "3", 2.5, True])
def test_sound_rejects_bad_track(env, track):
    reply = handle(env, {"t": "sound", "id": 1, "track": track})
    assert reply["ok"] is False and reply["err"] == "bad track"
    assert env.sc.mp3.played == []


def test_sound_refused_while_walking_so_beat_continues(env):
    env.sc.rhythm.mode = "walking"
    reply = handle(env, {"t": "sound", "id": 2, "track": 3})
    assert reply == {"t": "ack", "id": 2, "ok": False, "err": "busy"}
    assert env.sc.mp3.played == []


def test_sound_without_mp3_module(env):
    env.sc.mp3 = FakeMp3(ok=False)
    assert handle(env, {"t": "sound", "id": 3, "track": 3})["err"] == "no mp3"


def test_unknown_still_unknown(env):
    assert handle(env, {"t": "nope", "id": 9})["err"] == "unknown"


def test_status_has_diagnostic_mv_and_fits_one_line(env):
    battery = types.SimpleNamespace(external_power=lambda now: True, pct=lambda now: None, mv=lambda now: 12660)
    rhythm = types.SimpleNamespace(mode="idle", follow_distance_cm=300, bpm=110)
    laser = types.SimpleNamespace(is_on=lambda: False)
    env.sc.medication = types.SimpleNamespace(pending_due=None)
    env.sc.send_status(rhythm, laser, battery, types.SimpleNamespace(tipped=False), 0)
    st = env.out[-1]
    assert st["mode"] == "charging" and st["dog_battery_pct"] is None and st["dog_battery_mv"] == 12660
    longest = dict(st, mode="medication", dog_battery_pct=100)
    assert len(json.dumps(longest).encode()) + 1 <= 256      # 프레임 최대 256바이트 (serial-protocol.md)


class FakeBuzzer:
    def __init__(self):
        self.beeps = []

    def beep(self, tones, volume, gap_ms, now):
        self.beeps.append(tones)
        return True


def test_cue_sos_again_beeps_when_no_mp3_track(env):
    """음성 "도와줘" 한 번 → Pi cue sos_again → MP3 번호가 없으면 부저 삐삐 (A 2026-12-02)."""
    env.sc.buzzer = FakeBuzzer()
    assert handle(env, {"t": "cue", "id": 7, "what": "sos_again"}) == {"t": "ack", "id": 7, "ok": True}
    assert env.sc.buzzer.beeps and env.sc.mp3.played == [None]


def test_cue_unknown_rejected(env):
    reply = handle(env, {"t": "cue", "id": 8, "what": "party"})
    assert reply["ok"] is False and reply["err"] == "bad cue"
