"""F4 발성 훈련 음성 안내 (D-016) + sound 메시지 + status 전송 진단. 하드웨어 없이: pytest pi/tests"""
from __future__ import annotations

import json
import logging

import pytest

from pi.app.adapters import mock
from pi.app.config import load_settings
from pi.app.controllers.robot_controller import RobotController
from pi.app.models.outbox import Outbox
from pi.app.services.sync import SyncService
from pi.app.services.voice import f4_guide as g
from pi.app.views import serial_messages as sm

CFG = g.F4GuideConfig(track_start=11, track_ready=12, track_phonate=13, track_rest=14, track_end=15,
                      reps=2, phonate_s=10.0, rest_s=5.0, prompt_s=4.0, mic_guard_tail_s=1.0)


class Robot:
    def __init__(self):
        self.sent: list[dict] = []
        self.ids = iter(range(100, 1000))

    def send(self, line: bytes) -> None:
        self.sent.append(json.loads(line))

    def next_id(self) -> int:
        return next(self.ids)

    def tracks(self):
        return [m["track"] for m in self.sent]


def run(session, until: float, step: float = 0.5):
    t = 0.0
    while t <= until:
        session.tick(t)
        t += step


def test_sound_message_format():
    assert json.loads(sm.sound(7, 3)) == {"t": "sound", "id": 3, "track": 7}
    for bad in (0, -1, None, "3", True, 2.0):
        with pytest.raises(ValueError):
            sm.sound(bad, 1)


def test_full_sequence_order_and_timing():
    r = Robot()
    s = g.F4GuideSession(CFG, r.send, r.next_id)
    assert s.start(0.0, "idle", True) is None
    assert r.tracks() == [11]                                   # 시작 안내는 바로
    run(s, 200)
    # 시작 → (준비 → 발성 안내 → [발성 대기] → 쉬기) → (준비 → 발성 안내 → [발성 대기]) → 끝
    assert r.tracks() == [11, 12, 13, 14, 12, 13, 15]
    assert s.state == g.DONE and s.rep == 2 and not s.active
    assert all(m["t"] == "sound" and isinstance(m["id"], int) for m in r.sent)


def test_timeline():
    r = Robot()
    s = g.F4GuideSession(CFG, r.send, r.next_id)
    s.start(0.0, "idle", True)
    at = {}
    t = 0.0
    while s.active and t < 200:
        n = len(r.sent)
        s.tick(t)
        if len(r.sent) > n:
            at.setdefault(r.sent[-1]["track"], t)
        t += 0.5
    assert at[12] == 4.0          # 시작 안내 4초 뒤 준비
    assert at[13] == 8.0          # 준비 안내 4초 뒤 발성 안내
    assert at[14] == 22.0         # 발성 안내 4초 + 발성 대기 10초 뒤 쉬기


def test_ready_track_optional():
    r = Robot()
    cfg = g.F4GuideConfig(**{**CFG.__dict__, "track_ready": None})
    s = g.F4GuideSession(cfg, r.send, r.next_id)
    s.start(0.0, "idle", True)
    run(s, 200)
    assert r.tracks() == [11, 13, 14, 13, 15]


def test_missing_tracks_turns_off_with_reason(caplog):
    r = Robot()
    s = g.F4GuideSession(g.F4GuideConfig(), r.send, r.next_id)
    with caplog.at_level(logging.WARNING):
        why = s.start(0.0, "idle", True)
    assert "F4_GUIDE_TRACK_START" in why and "F4_GUIDE_TRACK_END" in why
    assert r.sent == [] and not s.active
    assert "F4 안내 끔" in caplog.text


@pytest.mark.parametrize("mode,ok,expect", [("walking", True, "walking"), ("medication", True, "medication"),
                                            ("idle", False, "ESP32"), (None, True, "None")])
def test_only_starts_when_robot_idle(mode, ok, expect):
    r = Robot()
    s = g.F4GuideSession(CFG, r.send, r.next_id)
    assert expect in s.start(0.0, mode, ok)
    assert r.sent == []
    assert g.F4GuideSession(CFG, r.send, r.next_id).start(0.0, "charging", True) is None


def test_no_duplicate_start_and_stop():
    r = Robot()
    s = g.F4GuideSession(CFG, r.send, r.next_id)
    s.start(0.0, "idle", True)
    assert s.start(1.0, "idle", True) == "이미 안내 중"         # 두 번 눌러도 한 번만
    s.stop()
    run(s, 200)
    assert r.tracks() == [11] and s.state == g.STOPPED


def test_robot_refusal_stops_session():
    r = Robot()
    s = g.F4GuideSession(CFG, r.send, r.next_id)
    s.start(0.0, "idle", True)
    s.handle_ack({"t": "ack", "id": 999, "ok": False, "err": "busy"})   # 다른 명령의 거절은 무시
    assert s.active
    s.handle_ack({"t": "ack", "id": r.sent[0]["id"], "ok": False, "err": "busy"})
    assert s.state == g.STOPPED and "busy" in s.reason


def test_mic_guard_covers_prompts_but_not_phonation():
    """안내 음성이 마이크로 다시 들어가 명령·발성으로 인식되지 않게 그 구간만 막고, 사람이 발성하는 시간은 열어 둔다."""
    r = Robot()
    s = g.F4GuideSession(CFG, r.send, r.next_id)
    s.start(0.0, "idle", True)
    guard = {}
    t = 0.0
    while t < 30:
        s.tick(t)
        guard[t] = s.mic_guard_active(t)
        t += 0.5
    assert guard[0.0] and guard[4.5]                           # 시작 안내 4초 + 여유 1초
    assert guard[12.5]                                         # 발성 안내(8초) + 4초 + 여유
    assert not guard[13.0] and not guard[20.0]                 # 발성 대기 중에는 막지 않음
    assert guard[22.0]                                         # 쉬기 안내


def test_config_from_env(monkeypatch):
    for k in ("F4_GUIDE_TRACK_START", "F4_GUIDE_TRACK_PHONATE", "F4_GUIDE_REPS", "F4_GUIDE_PHONATE_S"):
        monkeypatch.delenv(k, raising=False)
    s = load_settings()
    assert s.f4_guide_track_start == 31 and s.f4_guide_reps == 3        # 비우면 SD 카드 기본 31~35 (2026-12-03)
    monkeypatch.setenv("F4_GUIDE_TRACK_START", "0")
    assert load_settings().f4_guide_track_start is None                  # 0이면 그 안내 끔
    monkeypatch.setenv("F4_GUIDE_TRACK_START", "21")
    monkeypatch.setenv("F4_GUIDE_REPS", "5")
    monkeypatch.setenv("F4_GUIDE_PHONATE_S", "8")
    s = load_settings()
    cfg = g.F4GuideConfig.from_settings(s)
    assert (cfg.track_start, cfg.reps, cfg.phonate_s) == (21, 5, 8.0)


# ── status 전송 진단 (연결 끊김 오알람 원인 확인용) ──
def make_ctrl(online=True):
    remote = mock.MockRemote(online=online)
    sync = SyncService(Outbox(":memory:"), remote)
    return RobotController(sync, remote, mock.MockPowerMonitor(), 3.0), remote


def test_status_failure_and_gap_are_logged(caplog):
    ctrl, remote = make_ctrl(online=False)
    with caplog.at_level(logging.WARNING):
        assert ctrl.send_status(now_s=0.0) is False
        assert ctrl.send_status(now_s=2.0) is False                       # 60초 안 실패는 다시 안 찍음
    assert caplog.text.count("status 전송 실패") == 1
    remote.online = True
    caplog.clear()
    with caplog.at_level(logging.INFO):
        assert ctrl.send_status(now_s=4.0) is True
        assert ctrl.send_status(now_s=6.0) is True
        assert ctrl.send_status(now_s=15.0) is True                       # 9초 간격 → 메인 루프 지연
    assert "복구" in caplog.text and "간격 9.0초" in caplog.text
    assert len(remote.status_rows) == 3
