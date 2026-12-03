"""음성 명령 → ESP32 walk·stop 연결 (음성 Phase 7 일부). 하드웨어 없이: `pytest pi/tests/test_voice_actions.py`

마이크·VAD 모델·인식기·ESP32·Supabase는 모두 가짜. 실제 마이크·PC STT 서버 검증은 docs/validation 기록.
"""
import dataclasses
import time
from datetime import datetime

import numpy as np
import pytest

import pi.main as pi_main
from pi.app.adapters import mock
from pi.app.config import load_settings
from pi.app.controllers import voice_controller as vc
from pi.app.services.voice.command_actions import VoiceAction, VoiceCommandActions
from pi.app.services.voice.commands import CommandEvent, CommandRecognizer
from pi.app.services.voice.vad import SpeechSegmenter
from pi.app.views import serial_messages as sm
from pi.tests.test_esp32_sync import KST, logs, make_med
from pi.tests.test_nav_app import OK as NAV_OK
from pi.tests.test_watch import arrive, make_nav


def ev(command, word):
    return CommandEvent(command, word, 1.0, 1.5, 0.0)


# ── 명령 → 동작 ──
def test_walk_uses_target_bpm():
    a = VoiceCommandActions(lambda: 100).action_for(ev("walk", "출발"))
    assert a == VoiceAction("walk", "출발", 100)
    assert sm.decode(a.to_line(7)) == {"t": "walk", "id": 7, "bpm": 100}


def test_stop_needs_no_bpm():
    calls = []
    a = VoiceCommandActions(lambda: calls.append(1) or 100).action_for(ev("stop", "멈춰 주세요"))
    assert a == VoiceAction("stop", "멈춰 주세요")
    assert sm.decode(a.to_line(8)) == {"t": "stop", "id": 8}
    assert calls == []                                   # 정지는 설정 조회를 기다리지 않음


@pytest.mark.parametrize("bpm", [None, 49, 111])
def test_walk_not_sent_without_valid_bpm(bpm):
    """bpm을 모르거나 범위(50~110, D-023) 밖이면 보내지 않음 (ESP32는 bpm 없으면 자기 기본값으로 걷는다)."""
    assert VoiceCommandActions(lambda: bpm).action_for(ev("walk", "걷자")) is None


@pytest.mark.parametrize("command,word", [("sleep", "잘게")])
def test_other_commands_are_log_only(command, word):
    acts = VoiceCommandActions(lambda: 100)
    assert acts.action_for(ev(command, word)) is None
    assert acts.ignored == {command: 1}


# ── 목표 박자 (Supabase settings, 기존 SettingsSync 변환) ──
class FlakyRemote:
    def __init__(self, rows):
        self.rows = list(rows)

    def fetch_settings(self):
        r = self.rows.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def test_settings_bpm_keeps_last_value_on_failure():
    src = vc.SettingsBpm(FlakyRemote([{"target_bpm": 104}, OSError("offline"), {"target_bpm": None}]))
    assert src() == 104
    assert src() == 104          # 조회 실패 → 마지막 값
    assert src() == 104          # 값 없음 → 마지막 값


def test_settings_bpm_none_until_first_success():
    assert vc.SettingsBpm(FlakyRemote([OSError("offline")]))() is None


# ── 마이크 → VAD → 인식 → 대기열 ──
def burst_signal(t):
    """1–2초에 소리, 나머지 조용 (48kHz 원본)."""
    return np.where((t >= 1.0) & (t < 2.0), 0.2 * np.sin(2 * np.pi * 300 * t), 0.0)


def short_bursts(t):
    """1.2초마다 0.2–0.8초에 소리 (16kHz 원본, 변환 없이 빨리 읽히게)."""
    ph = t % 1.2
    return np.where((ph >= 0.2) & (ph < 0.8), 0.2 * np.sin(2 * np.pi * 300 * t), 0.0)


def make_controller(texts, bpm=100):
    mic = mock.MockMicrophone(raw_rate=48000, signal=burst_signal)
    seg = SpeechSegmenter(mock.MockSpeechProb(level=0.05))
    return vc.VoiceCommandController(mic, seg, CommandRecognizer(mock.MockRecognizer(texts)),
                                     VoiceCommandActions(lambda: bpm))


@pytest.mark.parametrize("text,expected", [
    ("출발", [VoiceAction("walk", "출발", 100)]),
    ("멈춰 주세요.", [VoiceAction("stop", "멈춰 주세요")]),
    ("잘게", []),
    ("약 먹기 완료요.", [VoiceAction("med", "약 먹기 완료요")]),   # 복약 대기 여부는 main이 확인
    ("출발 하지 마", []),        # 발화 전체 일치만 명령 (Phase 5 규칙 그대로)
    ("", []),                     # STT 실패·빈 결과 → 아무것도 안 보냄
])
def test_controller_queues_only_walk_and_stop(text, expected):
    c = make_controller([text])
    c.mic.start()
    for _ in range(40):           # 4초
        c.step()
    assert c.utterances == 1
    assert c.drain() == expected
    assert c.drain() == []        # 한 번 꺼내면 비워짐


def test_controller_thread_start_stop():
    c = make_controller(["멈춰"])
    c.start()
    deadline = time.monotonic() + 3.0
    got = []
    while time.monotonic() < deadline and not got:
        got = c.drain()
        time.sleep(0.02)
    c.stop()
    assert got == [VoiceAction("stop", "멈춰")]
    assert not c._thread.is_alive()


# ── 설정·조립 ──
def test_disabled_by_default(tmp_path):
    s = load_settings(tmp_path / "none.env")
    assert s.voice_commands_enabled is False
    assert vc.build_voice(s, mock.MockRemote()) is None


def test_enabled_from_env(tmp_path):
    p = tmp_path / ".env"
    p.write_text("VOICE_COMMANDS_ENABLED=true\n", encoding="utf-8")
    assert load_settings(p).voice_commands_enabled is True


def test_build_failure_keeps_app_running(tmp_path):
    s = dataclasses.replace(load_settings(tmp_path / "none.env"), voice_commands_enabled=True, mock_hardware=True)
    assert vc.build_voice(s, mock.MockRemote()) is None        # mock 모드는 실제 마이크를 열지 않음

    def broken(_):
        raise RuntimeError("no mic")
    assert vc.build_voice(s, mock.MockRemote(), make_parts=broken) is None


# ── main 루프: 대기열 → ESP32 ──
class QueueOnly:
    def __init__(self, actions):
        self.actions = list(actions)

    def drain(self):
        out, self.actions = self.actions, []
        return out


def test_send_voice_actions_to_esp32():
    link = mock.MockEsp32Link()
    ids = iter(range(1, 10))
    n = pi_main.send_voice_actions(QueueOnly([VoiceAction("walk", "출발", 96), VoiceAction("stop", "멈춰")]),
                                   link, lambda: next(ids))
    assert n == 2
    assert [sm.decode(x) for x in link.sent] == [{"t": "walk", "id": 1, "bpm": 96}, {"t": "stop", "id": 2}]


def test_send_voice_actions_when_esp32_disconnected():
    link = mock.MockEsp32Link()
    link.connected = False
    assert pi_main.send_voice_actions(QueueOnly([VoiceAction("stop", "멈춰")]), link, lambda: 1) == 0
    assert link.sent == [] and link.dropped == []


# ── "잘게" → 비전 취침 선언 (취침 시간대만, A 2026-12-02) ──
def test_sleep_only_inside_sleep_window():
    allowed = [False]
    acts = VoiceCommandActions(lambda: 100, lambda: allowed[0])
    assert acts.action_for(ev("sleep", "잘게")) is None              # 낮: 오인식이면 느린 낙상을 놓칠 수 있어 안 받음
    allowed[0] = True
    assert acts.action_for(ev("sleep", "잘게")) == VoiceAction("sleep", "잘게")


def test_sleep_window_from_settings():
    from datetime import time as t
    from types import SimpleNamespace
    s = SimpleNamespace(sleep_hours=(t(22, 0), t(7, 0)))
    assert vc.sleep_window(s, lambda: t(23, 30))() is True
    assert vc.sleep_window(s, lambda: t(6, 59))() is True
    assert vc.sleep_window(s, lambda: t(14, 0))() is False
    assert vc.sleep_window(SimpleNamespace(sleep_hours=None), lambda: t(23, 30))() is False   # 미설정 = 안 받음


class FakeVision:
    def __init__(self):
        self.calls = []

    def set_sleep_mode(self, on, now_s):
        self.calls.append(on)


def test_send_voice_actions_sleep_goes_to_vision_not_esp32():
    link, vis = mock.MockEsp32Link(), FakeVision()
    n = pi_main.send_voice_actions(QueueOnly([VoiceAction("sleep", "잘게")]), link, lambda: 1, vis)
    assert n == 1 and vis.calls == [True] and link.sent == []
    assert pi_main.send_voice_actions(QueueOnly([VoiceAction("sleep", "잘게")]), link, lambda: 1, None) == 0


def test_main_run_sends_voice_walk_then_stop(monkeypatch, tmp_path):
    """mock 하드웨어 + 가짜 음성 부품으로 pi.main.run 전체: 출발 → walk(target_bpm), 멈춰 → stop."""
    settings = dataclasses.replace(load_settings(tmp_path / "none.env"), mock_hardware=True,
                                   voice_commands_enabled=True)
    built = {}

    def fake_build_voice(s, remote):
        remote.settings["target_bpm"] = 104
        c = vc.build_voice(s, remote, make_parts=lambda _: (
            mock.MockMicrophone(raw_rate=16000, signal=short_bursts),
            mock.MockSpeechProb(level=0.05), mock.MockRecognizer(["출발", "멈춰"])))
        built["voice"] = c
        return c

    real_build = pi_main.build

    def build(s):
        out = real_build(s)
        built["esp32"] = out[0]
        return out

    monkeypatch.setattr(pi_main, "build_voice", fake_build_voice)
    monkeypatch.setattr(pi_main, "build", build)
    pi_main.run(settings, max_seconds=3.0)
    voice_lines = [m for m in (sm.decode(x) for x in built["esp32"].sent) if m["t"] in ("walk", "stop")]
    assert [(m["t"], m.get("bpm")) for m in voice_lines] == [("walk", 104), ("stop", None)]
    assert not built["voice"]._thread.is_alive()       # 종료 시 음성 스레드도 멈춤


# ── "도와줘" 두 번 → 위급 알람 (A 2026-12-02) ──
def test_sos_needs_two_utterances_within_window():
    clock = {"t": 0.0}
    acts = VoiceCommandActions(lambda: 100, clock=lambda: clock["t"], sos_window_s=10.0)
    a1 = acts.action_for(ev("sos", "도와줘"))
    assert a1 == VoiceAction("sos_again", "도와줘")
    assert sm.decode(a1.to_line(3)) == {"t": "cue", "id": 3, "what": "sos_again"}   # 부저 삐삐 (한 번 더)
    clock["t"] = 6.0
    assert acts.action_for(ev("sos", "도와줘")) == VoiceAction("sos", "도와줘")         # 10초 안 두 번째 → 알람
    clock["t"] = 7.0
    assert acts.action_for(ev("sos", "도와줘")).kind == "sos_again"                   # 다시 처음부터
    clock["t"] = 20.0
    assert acts.action_for(ev("sos", "도와줘")).kind == "sos_again"                   # 10초 지나면 첫 번째로


def test_sos_said_twice_in_one_breath_is_immediate():
    acts = VoiceCommandActions(lambda: 100)
    assert acts.action_for(ev("sos", "도와줘 도와줘")).kind == "sos"


def test_send_voice_actions_sos_submits_voice_alert_and_cue_goes_to_esp32():
    link, ops = mock.MockEsp32Link(), []
    n = pi_main.send_voice_actions(QueueOnly([VoiceAction("sos_again", "도와줘"), VoiceAction("sos", "도와줘")]),
                                   link, lambda: 41, None, None, None, ops.append)
    assert n == 2
    assert [sm.decode(x)["t"] for x in link.sent] == ["cue"]
    assert ops[0].payload["p_source"] == "voice" and ops[0].payload["p_detail"] == {"word": "도와줘"}


# ── 지켜보기(M5) 중 음성 "출발" (D-024): 보행 조건 확인 → 지켜보기 종료 → nav_stop → walk ──
def test_voice_walk_while_watching_ends_watch_then_walks():
    nav, remote, link = make_nav()
    arrive(nav, remote)
    nav.tick(0.4, NAV_OK, [], 0, [0.1])               # 사람 쪽으로 도는 중
    before = len(link.sent)
    n = pi_main.send_voice_actions(QueueOnly([VoiceAction("walk", "출발", 50)]), link, lambda: 900, nav=nav)
    assert n == 1 and not nav.watching
    assert [m["t"] for m in map(sm.decode, link.sent[before:])] == ["nav_stop", "walk"]


def test_voice_walk_while_watching_keeps_watch_when_esp32_disconnected():
    nav, remote, link = make_nav()
    arrive(nav, remote)
    link.connected = False
    before = len(link.sent)
    assert pi_main.send_voice_actions(QueueOnly([VoiceAction("walk", "출발", 50)]), link, lambda: 1, nav=nav) == 0
    assert nav.watching and len(link.sent) == before


def test_voice_walk_still_blocked_while_navigating():
    nav, remote, link = make_nav()
    remote.add_command("nav_go", "goal")
    nav.worker.step()
    nav.tick(0.0, NAV_OK, [], 0)
    assert nav.active
    before = len(link.sent)
    assert pi_main.send_voice_actions(QueueOnly([VoiceAction("walk", "출발", 50)]), link, lambda: 1, nav=nav) == 0
    assert nav.active and len(link.sent) == before


def test_voice_stop_while_watching_ends_watch_and_sends_stop():
    nav, remote, link = make_nav()
    arrive(nav, remote)
    before = len(link.sent)
    assert pi_main.send_voice_actions(QueueOnly([VoiceAction("stop", "멈춰")]), link, lambda: 901, nav=nav) == 1
    assert not nav.watching and sm.decode(link.sent[before:][-1])["t"] == "stop"


# ── 음성 복약 확인 "약 먹기 완료"·"약 먹기 완료요" (D-025): 복약 대기 중일 때만, 터치와 중복 확인 없음 ──
def test_med_command_becomes_med_action():
    acts = VoiceCommandActions(lambda: 100)
    assert acts.action_for(ev("med", "약 먹기 완료")) == VoiceAction("med", "약 먹기 완료")
    assert acts.ignored == {}


def test_voice_med_confirms_pending_dose_with_voice_method_and_med_ack():
    med, remote, med_sent, _ = make_med(datetime(2026, 11, 27, 8, 2, tzinfo=KST))
    med.handle({"t": "med_due", "due": "08:00"})
    link = mock.MockEsp32Link()
    n = pi_main.send_voice_actions(QueueOnly([VoiceAction("med", "약 먹기 완료")]), link, lambda: 1, medication=med)
    assert n == 1
    assert logs(remote)[-1] == ("upsert", "2026-11-27T08:00:00+09:00", "confirmed")
    assert remote.executed[-1].payload["method"] == "voice"
    assert sm.decode(med_sent[-1]) == {"t": "med_ack", "id": 7, "due": "08:00"}
    assert link.sent == []                                      # med는 to_line으로 보내지 않음 (med_ack만)
    # 같은 복약에 또 말하면 이미 확인됨 → 아무것도 안 함
    k = len(remote.executed)
    assert pi_main.send_voice_actions(QueueOnly([VoiceAction("med", "약 먹기 완료요")]), link, lambda: 2,
                                      medication=med) == 0
    assert len(remote.executed) == k


def test_voice_med_without_pending_dose_does_nothing():
    med, remote, med_sent, _ = make_med(datetime(2026, 11, 27, 8, 2, tzinfo=KST))
    link = mock.MockEsp32Link()
    assert pi_main.send_voice_actions(QueueOnly([VoiceAction("med", "약 먹기 완료")]), link, lambda: 1,
                                      medication=med) == 0
    assert med_sent == [] and link.sent == [] and remote.executed == []


def test_voice_med_after_touch_confirm_is_ignored():
    med, remote, med_sent, _ = make_med(datetime(2026, 11, 27, 8, 2, tzinfo=KST))
    med.handle({"t": "med_due", "due": "08:00"})
    med.handle({"t": "med_ok", "due": "08:00", "method": "touch"})      # 터치로 먼저 확인 (기존 방식 그대로)
    k = len(remote.executed)
    assert pi_main.send_voice_actions(QueueOnly([VoiceAction("med", "약 먹기 완료")]), mock.MockEsp32Link(),
                                      lambda: 1, medication=med) == 0
    assert len(remote.executed) == k and med_sent == []
    assert [op.payload.get("method") for op in remote.executed if op.payload.get("status") == "confirmed"] == ["touch"]


def test_voice_med_without_medication_link_is_skipped():
    assert pi_main.send_voice_actions(QueueOnly([VoiceAction("med", "약 먹기 완료")]), mock.MockEsp32Link(),
                                      lambda: 1) == 0
