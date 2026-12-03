"""대시보드 리듬 보행 시작·정지 (controllers/command_controller.py, robot_commands rhythm_*). 하드웨어·네트워크 없음."""
import dataclasses

import pi.main as pi_main
from pi.app.adapters import mock
from pi.app.controllers.command_controller import RHYTHM_KINDS, CommandWorker, RhythmController
from pi.app.services.nav.runner import RobotView
from pi.app.views import serial_messages as sm

OK = RobotView(esp32_ok=True, mode="idle", tipped=False)


def make(bpm=96):
    remote, link = mock.MockRemote(), mock.MockEsp32Link()
    worker = CommandWorker(remote, 2.0, kinds=list(RHYTHM_KINDS))
    ids = iter(range(100, 1000))
    cancelled = []
    rc = RhythmController(worker, link.send, lambda: next(ids), lambda: bpm, cancel_nav=cancelled.append)
    return rc, worker, remote, link, cancelled


def sent(link):
    return [sm.decode(x) for x in link.sent]


def run_cmd(rc, worker, remote, kind, robot=OK, nav_active=False, now=0.0):
    cid = remote.add_command(kind)
    worker.step()
    rc.tick(now, robot, nav_active)
    return cid


def test_start_sends_walk_with_target_bpm_and_done_on_ack():
    rc, worker, remote, link, _ = make()
    run_cmd(rc, worker, remote, "rhythm_start")
    msg = sent(link)[-1]
    assert (msg["t"], msg["bpm"]) == ("walk", 96)
    rc.on_ack({"t": "ack", "id": msg["id"], "ok": True})
    worker.step()
    assert (remote.commands[0]["status"], remote.commands[0]["error"]) == ("done", None)


def test_esp32_reject_becomes_failed_with_reason():
    rc, worker, remote, link, _ = make()
    run_cmd(rc, worker, remote, "rhythm_start")
    rc.on_ack({"t": "ack", "id": sent(link)[-1]["id"], "ok": False, "err": "busy"})
    worker.step()
    assert (remote.commands[0]["status"], remote.commands[0]["error"]) == ("failed", "busy")


def test_no_ack_times_out():
    rc, worker, remote, _, _ = make()
    run_cmd(rc, worker, remote, "rhythm_start")
    rc.tick(5.0, OK)
    worker.step()
    assert remote.commands[0]["error"] == "timeout" and rc.idle


def test_start_blocked():
    cases = [(RobotView(esp32_ok=False), False, "esp32"), (dataclasses.replace(OK, tipped=True), False, "tipped"),
             (OK, True, "busy"), (dataclasses.replace(OK, mode="medication"), False, "busy"),
             (dataclasses.replace(OK, mode="charging"), False, "busy")]
    for robot, nav_active, err in cases:
        rc, worker, remote, link, _ = make()
        run_cmd(rc, worker, remote, "rhythm_start", robot, nav_active)
        worker.step()
        assert remote.commands[0]["error"] == err and link.sent == [], err
    rc, worker, remote, link, _ = make(bpm=None)      # 목표 박자를 모르면 보내지 않음 (ESP32 기본값으로 걷지 않게)
    run_cmd(rc, worker, remote, "rhythm_start")
    worker.step()
    assert remote.commands[0]["error"] == "no_bpm" and link.sent == []


def test_already_walking_restart_is_allowed():
    rc, worker, remote, link, _ = make()
    run_cmd(rc, worker, remote, "rhythm_start", dataclasses.replace(OK, mode="walking"))
    assert sent(link)[-1]["t"] == "walk"               # ESP32가 박자만 다시 맞춤 (새 세션 아님)


def test_stop_sends_stop_and_cancels_navigation():
    rc, worker, remote, link, cancelled = make()
    run_cmd(rc, worker, remote, "rhythm_stop", RobotView(esp32_ok=False))   # 정지는 상태와 상관없이 보냄
    msg = sent(link)[-1]
    assert msg["t"] == "stop" and cancelled
    rc.on_ack({"t": "ack", "id": msg["id"], "ok": True})
    worker.step()
    assert remote.commands[0]["status"] == "done"


def test_worker_claims_only_handled_kinds_and_routes_by_group():
    remote = mock.MockRemote()
    worker = CommandWorker(remote, 2.0, kinds=["rhythm_start"])
    remote.add_command("nav_go", "goal")
    remote.add_command("rhythm_start")
    worker.step()
    assert remote.commands[0]["status"] == "pending"   # 처리기가 없는 종류는 가져가지 않음 (15초 뒤 만료)
    assert worker.box("rhythm").get_nowait()["kind"] == "rhythm_start"


def test_main_run_mock_rhythm_command_fails_without_esp32(tmp_path):
    from pi.app.config import load_settings
    settings = dataclasses.replace(load_settings(tmp_path / "none.env"), mock_hardware=True,
                                   nav_home_map=tmp_path / "none.yaml", nav_poll_s=0.1)
    built = {}
    real_build = pi_main.build

    def build(s):
        out = real_build(s)
        built["ctrl"] = out[1]
        out[1].remote.add_command("rhythm_start")
        return out
    pi_main.build = build
    try:
        pi_main.run(settings, max_seconds=1.0)
    finally:
        pi_main.build = real_build
    cmd = built["ctrl"].remote.commands[0]
    assert (cmd["status"], cmd["error"]) == ("failed", "esp32")    # mock ESP32는 status를 안 보냄


def test_start_while_watching_ends_watch_and_stops_rotation_first():
    """지켜보기(M5) 중 대시보드 보행 시작 → 음성 "출발"과 같게 (D-024): 지켜보기 끝 → nav_stop → walk."""
    remote, link = mock.MockRemote(), mock.MockEsp32Link()
    worker = CommandWorker(remote, 2.0, kinds=list(RHYTHM_KINDS))
    state = {"watching": True}
    cancelled = []

    def cancel(why):
        cancelled.append(why)
        state["watching"] = False
    rc = RhythmController(worker, link.send, iter(range(100, 200)).__next__, lambda: 50,
                          cancel_nav=cancel, watching=lambda: state["watching"])
    run_cmd(rc, worker, remote, "rhythm_start")
    assert cancelled and [m["t"] for m in sent(link)] == ["nav_stop", "walk"]
    assert sent(link)[-1]["bpm"] == 50


def test_blocked_start_keeps_watching():
    remote, link = mock.MockRemote(), mock.MockEsp32Link()
    worker = CommandWorker(remote, 2.0, kinds=list(RHYTHM_KINDS))
    cancelled = []
    rc = RhythmController(worker, link.send, iter(range(100, 200)).__next__, lambda: 50,
                          cancel_nav=cancelled.append, watching=lambda: True)
    run_cmd(rc, worker, remote, "rhythm_start", RobotView(esp32_ok=False))
    assert cancelled == [] and link.sent == []          # 시작 못 하면 지켜보기 그대로
