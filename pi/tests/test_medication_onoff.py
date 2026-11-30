"""F1 복약 알림 ON/OFF 경로 검증 (2026-11-30, 기능 코드 변경 없음).
대시보드 medication_schedule.enabled → Pi fetch_settings(enabled=eq.true만) → ESP32 settings.med_times → 알림."""
from __future__ import annotations

import sys
import types
from pathlib import Path

from pi.app.adapters import mock
from pi.app.adapters.supabase_rest import SupabaseRest
from pi.app.services.settings_sync import SettingsSync
from pi.app.views import serial_messages as sm


class FakeResp:
    def __init__(self, data):
        self.status_code, self._data, self.text = 200, data, ""

    def json(self):
        return self._data


class FakeSession:
    """requests.Session 대신: medication_schedule 조회 조건을 기록하고, enabled 필터대로 돌려준다."""

    def __init__(self, rows):
        self.rows, self.calls, self.headers = rows, [], {}

    def request(self, method, url, timeout=None, params=None, **kw):
        self.calls.append((url, dict(params or {})))
        if url.endswith("/settings"):
            return FakeResp([{"target_bpm": 96, "target_db": 68, "follow_limit_cm": 150}])
        want = params.get("enabled")
        rows = [r for r in self.rows if want != "eq.true" or r["enabled"]]
        return FakeResp([{"time_of_day": r["time_of_day"]} for r in rows])


def rest_with(rows):
    r = SupabaseRest("https://example.invalid", "test-key")
    r._s = FakeSession(rows)
    return r


def test_fetch_settings_only_enabled_doses():
    r = rest_with([{"time_of_day": "08:00:00", "enabled": True}, {"time_of_day": "12:30:00", "enabled": False},
                   {"time_of_day": "18:00:00", "enabled": True}])
    assert r.fetch_settings()["medication_times"] == ["08:00", "18:00"]          # OFF(12:30)는 로봇에 안 감
    assert any(p.get("enabled") == "eq.true" for _, p in r._s.calls)


def test_all_off_sends_empty_list_to_robot():
    r = rest_with([{"time_of_day": "08:00:00", "enabled": False}])
    assert r.fetch_settings()["medication_times"] == []
    remote = mock.MockRemote()
    remote.settings = {"target_bpm": 96, "follow_limit_cm": 150, "medication_times": []}
    sent = []
    SettingsSync(remote, sent.append, poll_s=20, clock_s=600, now_text=lambda: "07:00:00").tick(1, True)
    assert sm.decode(sent[0])["med_times"] == []                                 # 빈 목록도 보냄 = 알림 없음


def test_turning_on_again_reaches_robot_within_poll():
    remote = mock.MockRemote()
    remote.settings = {"target_bpm": 96, "follow_limit_cm": 150, "medication_times": []}
    sent = []
    s = SettingsSync(remote, sent.append, poll_s=20, clock_s=600, now_text=lambda: "07:00:00")
    s.tick(1, True)
    remote.settings["medication_times"] = ["08:00"]                              # 대시보드에서 다시 켬
    s.tick(15, True)
    assert len(sent) == 1                                                        # 20초 주기 전에는 안 읽음
    s.tick(22, True)
    assert sm.decode(sent[-1])["med_times"] == ["08:00"]


def test_esp32_no_alert_when_list_empty(monkeypatch):
    esp = Path(__file__).resolve().parents[2] / "esp32"
    sys.path.insert(0, str(esp))
    utime = types.ModuleType("utime")
    utime.ticks_diff, utime.ticks_ms, utime.ticks_add = (lambda a, b: a - b), (lambda: 0), (lambda a, b: a + b)
    monkeypatch.setitem(sys.modules, "utime", sys.modules.get("utime", utime))
    sys.modules.setdefault("ujson", __import__("json"))
    from services import medication as med_mod
    sent = []
    monkeypatch.setattr(med_mod, "send", sent.append)
    monkeypatch.setattr(med_mod, "log", lambda *_: None)
    quiet = types.SimpleNamespace(play=lambda t: False, color=lambda *a: None, off=lambda: None,
                                  beep=lambda *a: True)
    m = med_mod.Medication(quiet, quiet, quiet)
    assert m.set_times([]) is True                                               # Pi가 보낸 빈 목록 → 기본 시각 지움
    m.set_clock("07:59:00", 0)
    hb = types.SimpleNamespace(pi_alive=lambda: True)
    for t in range(0, 24 * 3600 * 1000, 60 * 1000):                             # 하루 종일
        m.tick(t, None, hb)
    assert sent == []
    assert m.set_times(["08:00"]) is True                                         # 다시 켬 → 다음 날 08:00 알림
    m.tick(24 * 3600 * 1000 + 60 * 1000, None, hb)
    assert sent and sent[-1]["t"] == "med_due"
