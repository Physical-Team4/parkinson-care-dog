"""M5 줄인 버전: 도착 뒤 제자리 지켜보기 (services/nav/watch.py) + 다음 이동 때 되돌기 (controllers/nav_controller.py)."""
import dataclasses
from datetime import time

from pi.app.adapters import mock
from pi.app.controllers.command_controller import CommandWorker
from pi.app.controllers.nav_controller import NavController
from pi.app.services.nav.runner import NavRunner, RobotView
from pi.app.services.nav.watch import WatchConfig, WatchRunner
from pi.app.services.settings_sync import SettingsSync
from pi.app.views import serial_messages as sm
from pi.tests.test_nav_app import CFG, HOME, OK, T0, mk

WCFG = WatchConfig(turn_deg=30, deg_per_s=360 / 48, max_deg=90.0, center_tol=0.15, lost_s=3.0, rescan_s=300.0)
LIM = 90 / (360 / 48)          # 90° = 12초


def run_watch(w, people_at, t0, t1, dt=0.2):
    angles, t = [], t0
    while t < t1:
        angles.append(w.step(people_at(t), t).angle)
        t = round(t + dt, 3)
    return angles


def test_turns_toward_person_and_stops_when_centered():
    w = WatchRunner(WCFG)
    w.start(0.0)
    assert w.step([0.1], 0.0).angle == 30                     # 화면 왼쪽 → 왼쪽(+)으로
    assert w.step([0.5], 1.0).angle == 0                      # 가운데 → 멈춤
    assert w.turned_s == 1.0                                  # 직전 1초 동안 왼쪽으로 돈 것만 셈
    assert w.step([0.9], 1.2).angle == -30                    # 오른쪽 → 오른쪽(-)


def test_never_turns_past_90_degrees():
    w = WatchRunner(WCFG)
    w.start(0.0)
    angles = run_watch(w, lambda t: [0.0], 0.0, 30.0)         # 사람이 계속 화면 왼쪽 끝
    assert max(w.turned_s, 0) <= LIM + 0.3
    assert angles[-1] == 0                                    # 한계에서 멈춤


def test_sweeps_both_sides_then_returns_to_marker_direction_and_waits():
    w = WatchRunner(WCFG)
    w.start(0.0)
    run_watch(w, lambda t: [], 0.0, 80.0)                     # 아무도 없음 → 한 번 둘러보기
    assert abs(w.turned_s) <= 0.5                             # 가운데(마커 쪽)로 돌아옴
    assert run_watch(w, lambda t: [], 80.0, 120.0) == [0] * 200   # 5분 동안은 다시 안 돎
    angles = run_watch(w, lambda t: [], 80.0, 80.0 + 300.5)
    assert any(a != 0 for a in angles[-5:]) or any(a != 0 for a in angles)   # rescan_s 뒤 다시 둘러보기


def test_brief_loss_does_not_trigger_sweep():
    w = WatchRunner(WCFG)
    w.start(0.0)
    w.step([0.5], 0.0)
    assert w.step([], 2.0).angle == 0                         # lost_s(3초) 전


def make_nav(watch_on=True):
    remote, link = mock.MockRemote(), mock.MockEsp32Link()
    ids = iter(range(1, 100000))
    runner = NavRunner(CFG, HOME, lost_alert_s=420.0, sleep_hours=None, pi_low_pct=20.0,
                       local_time=lambda: time(14, 0))
    worker = CommandWorker(remote, 2.0)
    nav = NavController(runner, worker, link.send, lambda: next(ids), [].append, hz=5.0, ttl_ms=600,
                        clock=lambda: T0, watch=WatchRunner(WCFG), watch_enabled=lambda: watch_on)
    return nav, remote, link


def arrive(nav, remote):
    remote.add_command("nav_go", "start")                     # 목적지 = 1번 마커 (바로 앞)
    nav.worker.step()
    nav.tick(0.0, OK, [mk(1, side=210)], 0)
    assert not nav.active


def sent(link):
    return [sm.decode(x) for x in link.sent]


def test_watch_starts_after_arrival_and_respects_setting():
    nav, remote, _ = make_nav()
    arrive(nav, remote)
    assert nav.watching and not nav.idle
    nav2, remote2, _ = make_nav(watch_on=False)               # 대시보드에서 끔
    arrive(nav2, remote2)
    assert not nav2.watching and nav2.idle


def test_watch_turns_in_place_only_and_stops_rotation_immediately():
    nav, remote, link = make_nav()
    arrive(nav, remote)
    nav.tick(0.4, OK, [], 0, [0.1])
    m = sent(link)[-1]
    assert (m["t"], m["stride"], m["angle"]) == ("nav_move", 0, 30)   # 걷지 않음 (보폭 0)
    nav.tick(0.8, OK, [], 0, [0.5])
    assert sent(link)[-1]["t"] == "nav_stop"                  # 가운데 오면 바로 세움


def test_next_go_turns_back_toward_marker_first():
    nav, remote, link = make_nav()
    arrive(nav, remote)
    t = 0.4
    while t < 5.0:                                            # 사람 쪽(왼쪽)으로 약 4.6초 돔
        nav.tick(t, OK, [], 0, [0.05])
        t = round(t + 0.2, 3)
    turned = nav.watch.turned_s
    assert turned > 4
    remote.add_command("nav_go", "goal")
    nav.worker.step()
    nav.tick(t, OK, [], 0, [])
    assert nav.active and not nav.watching
    first = [m for m in sent(link) if m["t"] == "nav_move"][-1]
    assert first["angle"] == -30 and first["stride"] == 0     # 반대(오른쪽)로 먼저 되돌기
    nav.tick(t + 0.2, OK, [mk(1, cx=0.9, side=80)], 0, [])    # 되돌다 마커가 보이면 바로 그 마커로
    m = sent(link)[-1]
    assert m["t"] == "nav_move" and "maneuver" not in str(nav.last.info)


def test_watch_stops_on_fall_alarm_or_other_activity():
    nav, remote, link = make_nav()
    arrive(nav, remote)
    nav.tick(0.4, OK, [], 0, [0.1])
    nav.tick(0.8, OK, [], 1, [0.1])                           # 낙상 알람 → 멈춰서 그대로 지켜봄 (회전 안 함)
    assert not nav.watching and sent(link)[-1]["t"] == "nav_stop"
    nav, remote, _ = make_nav()
    arrive(nav, remote)
    nav.tick(0.4, dataclasses.replace(OK, mode="walking"), [], 0, [])   # 리듬 보행 시작됨
    assert not nav.watching


def test_dashboard_stop_and_voice_stop_end_watch():
    nav, remote, link = make_nav()
    arrive(nav, remote)
    remote.add_command("nav_stop")
    nav.worker.step()
    nav.tick(0.4, OK, [], 0, [])
    assert not nav.watching
    nav, remote, _ = make_nav()
    arrive(nav, remote)
    nav.cancel("음성 멈춰")
    assert not nav.watching


def test_settings_flag_from_dashboard():
    remote, link = mock.MockRemote(), mock.MockEsp32Link()
    ss = SettingsSync(remote, link.send, 60, 600, now_text=lambda: "12:00:00")
    assert ss.watch_after_arrival is True                     # 아직 못 받음 → 켬
    remote.settings["watch_after_arrival"] = False
    ss.tick(0.0, True)
    assert ss.watch_after_arrival is False
    del remote.settings["watch_after_arrival"]                # 008 전 DB (열 없음) → 켬
    ss.tick(100.0, True)
    assert ss.watch_after_arrival is True


def test_robot_view_untouched():
    assert RobotView(esp32_ok=True).camera_ok is True
