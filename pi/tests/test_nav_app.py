"""M6 앱 이동: 대시보드 명령 → 이동 → 도착·실패·취소, 7분 "길 잃음" 알람 (services/nav/runner.py, controllers/nav_controller.py).
하드웨어·네트워크 없음 (MockRemote = robot_commands 흉내). 설계: docs/proposals/2026-12-02-m6-nav-app.md."""
import dataclasses
from datetime import datetime, time, timezone

import numpy as np

import pi.main as pi_main
from pi.app.adapters import mock
from pi.app.adapters.base import MarkerObs
from pi.app.controllers.nav_controller import CommandWorker, NavController
from pi.app.services.nav.approach import ApproachConfig
from pi.app.services.nav.home_map import HomeMap
from pi.app.services.nav.runner import NavRunner, RobotView
from pi.app.services.voice.command_actions import VoiceAction
from pi.app.views import serial_messages as sm

CFG = ApproachConfig(stride_mm=40, align_stride_mm=0, turn_gain_deg=60, max_angle_deg=30, align_tol=0.12,
                     stop_side_px=200, lost_s=1.5, find_s=10.0, search_turn_deg=30, search_s=47,
                     explore_walk_s=15, explore_s=480)
HOME = HomeMap.from_dict({"markers": {1: {"name": "출발"}, 2: {"name": "도착"}},
                          "edges": [{"from": 1, "to": 2, "turn": "right"}],
                          "rooms": {"start": 1, "goal": {"marker": 2, "label": "안방"}}})
OK = RobotView(esp32_ok=True, mode="idle", tipped=False, pi_battery_pct=80.0, pi_charging=False)
T0 = datetime(2026, 12, 2, 14, 0, tzinfo=timezone.utc)


def mk(mid, cx=0.5, side=100.0):
    c = np.array([[cx - .05, .45], [cx + .05, .45], [cx + .05, .55], [cx - .05, .55]], np.float32)
    return MarkerObs(mid, c, cx, side, 640, 480)


def make(home=HOME, lost_alert_s=420.0, local=time(14, 0), sleep_hours=(time(22, 0), time(7, 0))):
    remote = mock.MockRemote()
    link = mock.MockEsp32Link()
    alarms = []
    ids = iter(range(1, 100000))
    runner = NavRunner(CFG, home, lost_alert_s=lost_alert_s, sleep_hours=sleep_hours, pi_low_pct=20.0,
                       local_time=lambda: local)
    worker = CommandWorker(remote, 2.0, home.room_list() if home else [])
    nav = NavController(runner, worker, link.send, lambda: next(ids), alarms.append, hz=5.0, ttl_ms=600,
                        clock=lambda: T0)
    return nav, remote, link, alarms


def sent(link):
    return [sm.decode(x) for x in link.sent]


def drive(nav, t0, t1, markers_at, robot=OK, falls=0, dt=0.2):
    t = t0
    while t < t1 and (nav.active or t == t0):
        nav.tick(t, robot, markers_at(t), falls)
        t = round(t + dt, 3)
    return t


def test_rooms_uploaded_and_old_commands_closed():
    nav, remote, _, _ = make()
    remote.commands.append({"id": 9, "kind": "nav_go", "target": "goal", "status": "sent", "error": None})
    nav.worker.step()
    assert remote.rooms == [{"key": "start", "label": "start"}, {"key": "goal", "label": "안방"}]   # 마커 번호 없음
    assert remote.commands[0]["status"] == "failed" and remote.commands[0]["error"] == "restarted"


def test_go_to_room_arrives_and_reports_done():
    nav, remote, link, alarms = make()
    cid = remote.add_command("nav_go", "goal")
    nav.worker.step()                                   # 가져감 (sent)
    assert remote.commands[0]["status"] == "sent"

    def markers(t):
        if t < 3:
            return [mk(1, side=120 + 30 * t)]            # 출발 마커로 다가감
        if t < 4:
            return [mk(1, side=210)]
        return [mk(2, side=min(210, 100 + 20 * (t - 4)))]   # 다음 마커 보임 → 도착
    drive(nav, 0.0, 60.0, markers)
    assert not nav.active
    kinds = [m["t"] for m in sent(link)]
    assert "nav_move" in kinds and kinds[-1] == "nav_stop"
    assert all("id" in m for m in sent(link) if m["t"] == "nav_move")      # ack를 받으려면 id 필요
    nav.worker.step()                                   # 결과 기록
    assert remote.commands[0]["status"] == "done" and remote.commands[0]["error"] is None and cid == 1
    assert alarms == []


def test_lost_after_7_minutes_stops_and_alarms_once():
    nav, remote, link, alarms = make()
    remote.add_command("nav_go", "goal")
    nav.worker.step()
    drive(nav, 0.0, 600.0, lambda t: [mk(1, cx=0.9, side=80)] if t < 1 else [])   # 처음 한 번 보고 못 찾음
    assert not nav.active
    assert len(alarms) == 1
    op = alarms[0]
    assert op.payload["p_source"] == "nav_lost"
    d = op.payload["p_detail"]
    assert d["reason"] == "not_found" and d["goal"] == "goal" and d["last_marker"] == 1 and d["searched_s"] >= 420
    assert sent(link)[-1]["t"] == "nav_stop"
    nav.worker.step()
    assert remote.commands[0]["status"] == "failed" and remote.commands[0]["error"] == "lost"


def test_seeing_map_marker_resets_lost_timer():
    nav, remote, _, alarms = make(lost_alert_s=60.0)
    remote.add_command("nav_go", "goal")
    nav.worker.step()
    # 50초마다 잠깐 지도 마커가 보이면 60초 판정이 다시 시작 → 150초까지 실패 안 함
    drive(nav, 0.0, 150.0, lambda t: [mk(1, cx=0.95, side=60)] if int(t) % 50 == 0 else [])
    assert alarms == []


def test_unknown_room_or_no_map_fails_now_with_alarm():
    nav, remote, _, alarms = make()
    remote.add_command("nav_go", "garage")
    nav.worker.step()
    nav.tick(0.0, OK, [], 0)
    assert not nav.active and alarms[0].payload["p_detail"]["reason"] == "no_route"
    nav.worker.step()
    assert remote.commands[0]["error"] == "no_route"
    nav2, remote2, _, alarms2 = make(home=None)
    remote2.add_command("nav_go", "goal")
    nav2.worker.step()
    nav2.tick(0.0, OK, [], 0)
    assert alarms2[0].payload["p_detail"]["reason"] == "no_map"
    assert remote2.rooms == []


def test_start_blocked_without_alarm():
    cases = [(RobotView(esp32_ok=False), "esp32"),
             (dataclasses.replace(OK, mode="walking"), "busy"),
             (dataclasses.replace(OK, mode="charging"), "busy"),
             (dataclasses.replace(OK, tipped=True), "tipped"),
             (dataclasses.replace(OK, pi_battery_pct=15.0), "pi_low"),
             (dataclasses.replace(OK, camera_ok=False), "camera")]
    for robot, err in cases:
        nav, remote, link, alarms = make()
        remote.add_command("nav_go", "goal")
        nav.worker.step()
        nav.tick(0.0, robot, [], 0)
        nav.worker.step()
        assert (remote.commands[0]["status"], remote.commands[0]["error"]) == ("failed", err), err
        assert alarms == [] and not [m for m in sent(link) if m["t"] == "nav_move"]
    nav, remote, _, _ = make()                          # 충전 중이면 Pi 배터리가 낮아도 됨
    remote.add_command("nav_go", "goal")
    nav.worker.step()
    nav.tick(0.0, dataclasses.replace(OK, pi_battery_pct=15.0, pi_charging=True), [], 0)
    assert nav.active


def test_no_moving_during_sleep_hours():
    nav, remote, _, alarms = make(local=time(23, 30))
    remote.add_command("nav_go", "goal")
    nav.worker.step()
    nav.tick(0.0, OK, [], 0)
    nav.worker.step()
    assert remote.commands[0]["error"] == "sleep_hours" and alarms == []


def start(nav, remote, t=0.0):
    remote.add_command("nav_go", "goal")
    nav.worker.step()
    nav.tick(t, OK, [mk(1, side=100)], 0)
    assert nav.active


def test_dashboard_stop_cancels():
    nav, remote, link, _ = make()
    start(nav, remote)
    remote.add_command("nav_stop")
    nav.worker.step()
    nav.tick(0.4, OK, [mk(1, side=100)], 0)
    assert not nav.active and sent(link)[-1]["t"] == "nav_stop"
    nav.worker.step()
    assert [(c["kind"], c["status"], c["error"]) for c in remote.commands] == [
        ("nav_go", "done", "cancelled"), ("nav_stop", "done", None)]


def test_fall_alarm_interrupts_and_busy_mode_interrupts():
    nav, remote, link, alarms = make()
    start(nav, remote)
    nav.tick(0.4, OK, [mk(1)], 1)                       # 낙상 알람 1건 생김 → 즉시 정지
    assert not nav.active and sent(link)[-1]["t"] == "nav_stop" and alarms == []
    nav.worker.step()
    assert remote.commands[0]["error"] == "fall_alarm"
    nav, remote, _, _ = make()
    start(nav, remote)
    nav.tick(0.4, dataclasses.replace(OK, mode="medication"), [mk(1)], 0)   # 복약 알림 시작 → 우선
    nav.worker.step()
    assert remote.commands[0]["error"] == "interrupted"


def test_esp32_lost_briefly_tolerated_then_fails():
    nav, remote, _, _ = make()
    start(nav, remote)
    off = RobotView(esp32_ok=False)
    nav.tick(0.4, off, [mk(1)], 0)
    nav.tick(2.0, off, [mk(1)], 0)
    assert nav.active                                   # 3초까지는 기다림
    nav.tick(3.6, off, [mk(1)], 0)
    assert not nav.active
    nav.worker.step()
    assert remote.commands[0]["error"] == "esp32"


def test_second_go_while_moving_is_busy():
    nav, remote, _, _ = make()
    start(nav, remote)
    remote.add_command("nav_go", "start")
    nav.worker.step()
    nav.tick(0.4, OK, [mk(1)], 0)
    nav.worker.step()
    assert nav.active and remote.commands[1]["error"] == "busy"


def test_ack_only_for_this_runs_ids():
    nav, remote, link, _ = make()
    start(nav, remote)
    got = []
    nav.runner.on_reject = lambda err, now: got.append(err)
    my_id = [m for m in sent(link) if m["t"] == "nav_move"][-1]["id"]
    nav.on_ack({"t": "ack", "id": 99999, "ok": False, "err": "obstacle"}, 0.5)   # 다른 명령의 ack
    nav.on_ack({"t": "ack", "id": my_id, "ok": False, "err": "obstacle"}, 0.5)
    assert got == ["obstacle"]


def test_result_write_retried_after_network_failure():
    nav, remote, _, _ = make()
    nav.worker.step()
    remote.add_command("nav_stop")
    nav.worker.step()
    nav.tick(0.0, OK, [], 0)                            # 이동 중 아님 → 바로 done
    remote.online = False
    nav.worker.step()                                   # 기록 실패 (경고만)
    assert remote.commands[0]["status"] == "sent"
    remote.online = True
    nav.worker.step()
    assert remote.commands[0]["status"] == "done"


def test_close_while_moving_stops_and_records():
    nav, remote, link, _ = make()
    start(nav, remote)
    nav.close()
    assert sent(link)[-1]["t"] == "nav_stop" and remote.commands[0]["error"] == "app_stopped"


class QueueOnly:
    def __init__(self, actions):
        self.actions = list(actions)

    def drain(self):
        out, self.actions = self.actions, []
        return out


def test_voice_walk_ignored_while_moving_and_stop_cancels():
    nav, remote, link, _ = make()
    start(nav, remote)
    n = pi_main.send_voice_actions(QueueOnly([VoiceAction("walk", "출발", 96)]), link, lambda: 500, None, nav)
    assert n == 0 and nav.active and "walk" not in [m["t"] for m in sent(link)]
    pi_main.send_voice_actions(QueueOnly([VoiceAction("stop", "멈춰")]), link, lambda: 501, None, nav)
    assert not nav.active and sent(link)[-1]["t"] == "stop"
    nav.worker.step()
    assert remote.commands[0]["error"] == "cancelled"


def test_main_run_mock_handles_nav_command(monkeypatch, tmp_path):
    """mock 하드웨어로 pi.main.run 전체: 지도 없음 → 명령이 no_map으로 끝나고 nav_lost 알람이 대기열로."""
    from pi.app.config import load_settings
    settings = dataclasses.replace(load_settings(tmp_path / "none.env"), mock_hardware=True,
                                   nav_home_map=tmp_path / "none.yaml", nav_poll_s=0.1)
    built = {}
    real_build = pi_main.build

    def build(s):
        out = real_build(s)
        built["ctrl"] = out[1]
        out[1].remote.add_command("nav_go", "goal")
        return out
    monkeypatch.setattr(pi_main, "build", build)
    pi_main.run(settings, max_seconds=1.5)
    remote = built["ctrl"].remote
    assert remote.commands[0]["status"] == "failed" and remote.commands[0]["error"] == "no_map"
    assert any(op.kind == "rpc" and op.payload.get("p_source") == "nav_lost" for op in remote.executed)


def test_offline_remote_does_not_crash_worker():
    nav, remote, _, _ = make()
    remote.online = False
    nav.worker.step()                                   # 예외 없이 경고만
    remote.online = True
    nav.worker.step()
    assert remote.rooms is not None                     # 다시 연결되면 올림
