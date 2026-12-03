"""F4 발성 안내 앱 연결 (controllers/voice_guide_controller.py): 대시보드 voice_guide_* → 안내, 로봇 mode voice, 마이크 무시."""
import dataclasses

import pi.main as pi_main
from pi.app.adapters import mock
from pi.app.controllers.command_controller import CommandWorker
from pi.app.controllers.robot_controller import RobotController
from pi.app.controllers.voice_guide_controller import VOICE_GUIDE_KINDS, VoiceGuideController
from pi.app.models.outbox import Outbox
from pi.app.services.sync import SyncService
from pi.app.services.voice.command_actions import VoiceAction
from pi.app.services.voice.f4_guide import F4GuideConfig, F4GuideSession
from pi.app.views import serial_messages as sm

CFG = F4GuideConfig(track_start=31, track_ready=32, track_phonate=33, track_rest=34, track_end=35,
                    reps=2, phonate_s=10.0, rest_s=5.0, prompt_s=4.0, mic_guard_tail_s=1.0)


def make(cfg=CFG):
    remote, link = mock.MockRemote(), mock.MockEsp32Link()
    worker = CommandWorker(remote, 2.0, kinds=list(VOICE_GUIDE_KINDS))
    ids = iter(range(1, 1000))
    clock = {"t": 0.0}
    g = VoiceGuideController(worker, F4GuideSession(cfg, link.send, lambda: next(ids)), clock=lambda: clock["t"])
    return g, worker, remote, link, clock


def sounds(link):
    return [m["track"] for m in (sm.decode(x) for x in link.sent) if m["t"] == "sound"]


def start(g, worker, remote, mode="idle"):
    remote.add_command("voice_guide_start")
    worker.step()
    g.tick(0.0, True, mode)
    worker.step()


def first_sound_id(link):
    return next(m["id"] for m in (sm.decode(x) for x in link.sent) if m["t"] == "sound")


def test_start_plays_guide_and_command_done():
    g, worker, remote, link, _ = make()
    start(g, worker, remote)
    assert remote.commands[0]["status"] != "done" and g.active   # 첫 안내 ack 전에는 결과를 정하지 않음
    g.on_ack({"t": "ack", "id": first_sound_id(link), "ok": True})
    worker.step()
    assert remote.commands[0]["status"] == "done" and g.active
    assert sounds(link) == [31]                               # 시작 안내
    assert g.mode_override() == "voice"
    t = 0.0
    while g.active and t < 200:
        t += 0.5
        g.tick(t, True, "idle")
    assert sounds(link) == [31, 32, 33, 34, 32, 33, 35]       # 2회 반복 후 끝 안내 (마지막 쉬기 대신)
    assert g.mode_override() is None


def test_no_mp3_numbers_fails_with_no_sound():
    g, worker, remote, link, _ = make(F4GuideConfig())
    start(g, worker, remote)
    assert (remote.commands[0]["status"], remote.commands[0]["error"]) == ("failed", "no_sound")
    assert link.sent == []


def test_first_sound_rejected_fails_command_and_stops_guide():
    g, worker, remote, link, _ = make()
    start(g, worker, remote)
    g.on_ack({"t": "ack", "id": first_sound_id(link), "ok": False, "err": "no mp3"})   # MP3 모듈 인식 안 됨 (실기기 12-03)
    worker.step()
    assert (remote.commands[0]["status"], remote.commands[0]["error"]) == ("failed", "no mp3")
    assert not g.active and g.idle and g.mode_override() is None


def test_first_sound_no_ack_times_out():
    g, worker, remote, link, _ = make()
    start(g, worker, remote)
    g.tick(3.0, True, "idle")                                 # 3초까지는 기다림
    worker.step()
    assert remote.commands[0]["status"] != "failed" and g.active
    g.tick(3.1, True, "idle")
    worker.step()
    assert (remote.commands[0]["status"], remote.commands[0]["error"]) == ("failed", "timeout")
    assert not g.active and g.idle
    g.on_ack({"t": "ack", "id": first_sound_id(link), "ok": True})   # 늦게 온 ack는 결과를 바꾸지 않음
    worker.step()
    assert remote.commands[0]["status"] == "failed"


def test_other_ack_ignored_and_start_while_waiting_is_busy():
    g, worker, remote, link, _ = make()
    start(g, worker, remote)
    mid = first_sound_id(link)
    g.on_ack({"t": "ack", "id": mid + 100, "ok": False, "err": "busy"})   # 다른 명령의 ack
    worker.step()
    assert remote.commands[0]["status"] != "failed" and g.active and not g.idle
    remote.add_command("voice_guide_start")
    worker.step()
    g.tick(0.5, True, "idle")
    worker.step()
    assert remote.commands[1]["error"] == "busy"
    g.on_ack({"t": "ack", "id": mid, "ok": True})
    worker.step()
    assert remote.commands[0]["status"] == "done"


def test_blocked_when_busy_or_esp32_off():
    for mode, busy, esp_ok, err in [("walking", False, True, "busy"), ("idle", True, True, "busy"),
                                    ("idle", False, False, "esp32")]:
        g, worker, remote, link, _ = make()
        remote.add_command("voice_guide_start")
        worker.step()
        g.tick(0.0, esp_ok, mode, busy=busy)
        worker.step()
        assert remote.commands[0]["error"] == err, (mode, busy, esp_ok)


def test_stop_command_and_other_activity_stop_guide():
    g, worker, remote, link, _ = make()
    start(g, worker, remote)
    remote.add_command("voice_guide_stop")
    worker.step()
    g.tick(1.0, True, "idle")
    worker.step()
    assert not g.active and remote.commands[1]["status"] == "done"
    g, worker, remote, link, _ = make()
    start(g, worker, remote)
    g.tick(1.0, True, "medication")                          # 복약 알림 시작 → 안내 멈춤
    assert not g.active


def test_mic_guard_while_prompt_plays():
    g, worker, remote, _, clock = make()
    start(g, worker, remote)
    clock["t"] = 2.0
    assert g.mic_guard() is True                              # 안내 4초 + 여유 1초
    clock["t"] = 5.5
    assert g.mic_guard() is False


def test_robot_mode_reported_as_voice_only_when_calm():
    sync = SyncService(Outbox(":memory:"), mock.MockRemote(), 60)
    ctrl = RobotController(sync, mock.MockRemote(), mock.MockPowerMonitor(), 3.0)
    ctrl.mode_override = lambda: "voice"
    ctrl.handle_esp32_message({"t": "status", "mode": "idle"}, now_s=0.0)
    assert ctrl.esp32_mode(0.1) == "voice" and ctrl.esp32_raw_mode(0.1) == "idle"
    assert ctrl.build_status(0.1).mode == "voice"
    ctrl.handle_esp32_message({"t": "status", "mode": "walking"}, now_s=0.2)
    assert ctrl.esp32_mode(0.3) == "walking"                  # 보행·경보·복약이 우선


class QueueOnly:
    def __init__(self, actions):
        self.actions = list(actions)

    def drain(self):
        out, self.actions = self.actions, []
        return out


def test_voice_stop_also_stops_guide():
    g, worker, remote, link, _ = make()
    start(g, worker, remote)
    pi_main.send_voice_actions(QueueOnly([VoiceAction("stop", "멈춰")]), link, lambda: 900, None, None, g)
    assert not g.active


def test_main_run_mock_voice_guide_without_numbers(tmp_path):
    from pi.app.config import load_settings
    settings = dataclasses.replace(load_settings(tmp_path / "none.env"), mock_hardware=True,
                                   nav_home_map=tmp_path / "none.yaml", nav_poll_s=0.1)
    built = {}
    real_build = pi_main.build

    def build(s):
        out = real_build(s)
        built["ctrl"] = out[1]
        out[1].remote.add_command("voice_guide_start")
        return out
    pi_main.build = build
    try:
        pi_main.run(settings, max_seconds=1.0)
    finally:
        pi_main.build = real_build
    cmd = built["ctrl"].remote.commands[0]
    assert cmd["status"] == "failed" and cmd["error"] in ("no_sound", "esp32")


def _rows(remote):
    return [(c["kind"], c["status"], c.get("error")) for c in remote.commands]


def test_dashboard_stop_while_waiting_fails_start_and_ignores_late_ack():
    """첫 안내 ack 전에 멈춤 → 시작 명령은 failed stopped (늦게 온 ack ok로 done이 되지 않음)."""
    g, worker, remote, link, _ = make()
    start(g, worker, remote)
    remote.add_command("voice_guide_stop")
    worker.step()
    g.tick(0.5, True, "idle")
    worker.step()
    assert _rows(remote) == [("voice_guide_start", "failed", "stopped"), ("voice_guide_stop", "done", None)]
    g.on_ack({"t": "ack", "id": first_sound_id(link), "ok": True})   # 늦게 온 ack
    worker.step()
    assert _rows(remote)[0] == ("voice_guide_start", "failed", "stopped")
    assert not g.active and g.idle


def test_voice_stop_before_ack_fails_start():
    """음성 "멈춰"(stop()) 뒤 tick 전에 ack ok가 와도 done이 아님."""
    g, worker, remote, link, _ = make()
    start(g, worker, remote)
    g.stop("음성 '멈춰'")
    g.on_ack({"t": "ack", "id": first_sound_id(link), "ok": True})
    worker.step()
    assert _rows(remote) == [("voice_guide_start", "failed", "stopped")]


def test_esp32_lost_while_waiting_fails_with_esp32():
    g, worker, remote, link, _ = make()
    start(g, worker, remote)
    g.tick(0.5, False, "idle")
    worker.step()
    assert _rows(remote) == [("voice_guide_start", "failed", "esp32")]
    assert not g.active
