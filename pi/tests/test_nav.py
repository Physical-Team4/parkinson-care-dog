"""로봇 이동: 마커 하나로 다가가기 (services/nav/approach.py, scripts/nav_approach.py)."""
import numpy as np

from pi.app.adapters import mock
from pi.app.adapters.base import MarkerObs
from pi.app.views import serial_messages as sm
from pi.scripts.nav_approach import PrintLink, run
from pi.app.services.nav.approach import ApproachConfig, MarkerApproach

CFG = ApproachConfig(stride_mm=40, align_stride_mm=15, turn_gain_deg=60, max_angle_deg=30, align_tol=0.12,
                     stop_side_px=200, lost_s=1.5)


def mk(cx=0.5, side=100.0, mid=1):
    c = np.array([[cx - .05, .45], [cx + .05, .45], [cx + .05, .55], [cx - .05, .55]], np.float32)
    return MarkerObs(mid, c, cx, side, 640, 480)


def test_centered_marker_walks_straight():
    s = MarkerApproach(CFG, 1).step([mk()], 0.0)
    assert (s.action, s.stride, s.angle) == ("move", 40, 0)


def test_marker_on_right_turns_right_slowly():
    s = MarkerApproach(CFG, 1).step([mk(cx=0.8)], 0.0)
    assert s.action == "move" and s.angle < 0 and s.stride == 15          # 오른쪽 = 각도 음수 (move()는 왼쪽 +)
    s = MarkerApproach(CFG, 1).step([mk(cx=0.2)], 0.0)
    assert s.angle > 0


def test_angle_clamped_and_invert():
    s = MarkerApproach(CFG, 1).step([mk(cx=1.0)], 0.0)
    assert s.angle == -30
    inv = ApproachConfig(**{**CFG.__dict__, "invert_turn": True})
    assert MarkerApproach(inv, 1).step([mk(cx=0.8)], 0.0).angle > 0


def test_done_when_big_enough_or_close():
    assert MarkerApproach(CFG, 1).step([mk(side=210)], 0.0).action == "done"
    dist = ApproachConfig(**{**CFG.__dict__, "stop_cm": 60, "marker_cm": 15, "focal_px": 900})
    assert MarkerApproach(dist, 1).step([mk(side=200)], 0.0).action == "move"     # 15*900/200 = 67cm
    assert MarkerApproach(dist, 1).step([mk(side=230)], 0.0).action == "done"     # 59cm


def test_other_ids_ignored_and_lost_after_timeout():
    a = MarkerApproach(CFG, 1)
    assert a.step([mk(mid=7)], 0.0).action == "hold"                       # 아직 못 봄 → 찾는 중
    assert a.step([mk()], 1.0).action == "move"
    assert a.step([], 2.0).action == "hold"                                # 잠깐 놓침 → 멈춰서 기다림
    assert a.step([], 2.6).action == "hold"                                # 시작 find_s 안: 앉았다 일어나는 중일 수 있어 기다림
    t = CFG.find_s + 5
    assert a.step([mk()], t).action == "move"
    assert a.step([], t + 1.0).action == "hold"
    assert a.step([], t + 1.6).action == "lost"                            # 시작 뒤에는 lost_s(1.5초)




def test_run_sends_moves_then_stops_on_arrival():
    det = mock.MockMarkerDetector([[mk(side=100)], [mk(side=150)], [mk(side=220)]])
    link, t = PrintLink(), [0.0]

    def clock():
        return t[0]

    def sleep(dt):
        t[0] += 0.2
    out = []
    reason = run(mock.MockCamera(), det, link, MarkerApproach(CFG, 1), hz=5, ttl_ms=600, max_s=10,
                 clock=clock, sleep=sleep, out=out.append)
    kinds = [sm.decode(x)["t"] for x in link.sent]
    assert reason == "done"
    assert kinds[0] == "hb" and kinds.count("nav_move") == 2 and kinds[-1] == "nav_stop"
    move = sm.decode(next(x for x in link.sent if b"nav_move" in x))
    assert move["ttl_ms"] == 600 and move["stride"] == 40


def test_run_brief_miss_sends_nothing():
    """걷는 중 한 프레임 놓침 → nav_stop을 보내지 않음 (섰다 걸었다 방지, ESP32 ttl이 안전장치)."""
    det = mock.MockMarkerDetector([[mk(side=100)], [], [mk(side=120)], [mk(side=220)]])
    link, t = PrintLink(), [0.0]

    def sleep(dt):
        t[0] += 0.2
    run(mock.MockCamera(), det, link, MarkerApproach(CFG, 1), hz=5, ttl_ms=600, max_s=10,
        clock=lambda: t[0], sleep=sleep, out=lambda _: None)
    kinds = [sm.decode(x)["t"] for x in link.sent if b'"hb"' not in x]
    assert kinds == ["nav_move", "nav_move", "nav_stop", "nav_stop"]   # 도착 + finally


def test_run_stops_on_exception():
    class Boom(mock.MockCamera):
        def capture(self):
            raise RuntimeError("camera")
    link = PrintLink()
    reason = run(Boom(), mock.MockMarkerDetector(), link, MarkerApproach(CFG, 1), hz=5, ttl_ms=600, max_s=1,
                 out=lambda _: None)
    assert reason == "error" and sm.decode(link.sent[-1])["t"] == "nav_stop"


def test_nav_messages():
    assert sm.decode(sm.nav_move(40, -10, 600)) == {"t": "nav_move", "stride": 40, "angle": -10, "ttl_ms": 600}
    assert sm.decode(sm.nav_stop()) == {"t": "nav_stop"}


def test_never_seen_waits_find_s_then_lost():
    a = MarkerApproach(CFG, 1)
    assert a.step([], 0.0).action == "hold" and a.step([], CFG.find_s).action == "hold"
    assert a.step([], CFG.find_s + 0.1).action == "lost"


def test_dry_run_keeps_going_after_lost():
    t = [0.0]

    def sleep(dt):
        t[0] += 0.2
    out = []
    reason = run(mock.MockCamera(), mock.MockMarkerDetector(), PrintLink(), MarkerApproach(CFG, 1), hz=5,
                 ttl_ms=600, max_s=CFG.find_s + 3, clock=lambda: t[0], sleep=sleep, out=out.append,
                 stop_at_end=False)
    assert reason == "timeout" and any("lost" in str(x) for x in out)


def test_view_payload_has_markers_and_nav_without_image():
    from pi.app.services.nav.approach import NavStep
    from pi.scripts.nav_approach import view_payload
    p = view_payload((640, 480), [mk(cx=0.7, side=150)], 3.2, NavStep("move", 15, -12, {"id": 1}), 4.0)
    assert p["jpeg"] is None and p["people"] == []
    assert p["markers"]["list"][0]["id"] == 1 and len(p["markers"]["list"][0]["corners"]) == 4
    assert p["nav"]["action"] == "move" and p["nav"]["angle"] == -12


def test_run_prints_on_change_not_every_frame():
    t = [0.0]

    def sleep(dt):
        t[0] += 0.2
    out = []
    run(mock.MockCamera(), mock.MockMarkerDetector(), PrintLink(), MarkerApproach(CFG, 1), hz=5, ttl_ms=600,
        max_s=CFG.find_s + 5, clock=lambda: t[0], sleep=sleep, out=out.append, stop_at_end=False)
    lost_lines = [x for x in out if "lost" in str(x)]
    assert 0 < len(lost_lines) <= 12        # 5초 동안 0.2초마다(25줄)가 아니라 0.5초마다 + 바뀔 때


def test_run_calls_on_step_with_frame_size():
    seen = []
    t = [0.0]

    def sleep(dt):
        t[0] += 0.2
    run(mock.MockCamera(), mock.MockMarkerDetector([[mk(side=250)]]), PrintLink(), MarkerApproach(CFG, 1), hz=5,
        ttl_ms=600, max_s=1, clock=lambda: t[0], sleep=sleep, out=lambda _: None,
        on_step=lambda size, step, el: seen.append((size, step.action)))
    assert seen and seen[0] == ((640, 480), "done")


def test_angle_steps_and_stride_hysteresis():
    import dataclasses
    a = MarkerApproach(dataclasses.replace(CFG, angle_step_deg=5), 1)
    s = a.step([mk(cx=0.66)], 0.0)                       # 60 × 0.16 = 9.6 → 10, 치우침 → 15
    assert (s.stride, s.angle) == (15, -10)
    assert a.step([mk(cx=0.6)], 0.2).stride == 15        # 0.10: 아직 절반(0.06) 밖 → 그대로 15
    s = a.step([mk(cx=0.55)], 0.4)
    assert (s.stride, s.angle) == (40, -5)               # 0.05: 절반 안 → 40, 3 → 5


def test_coast_keeps_last_move_then_holds():
    import dataclasses
    a = MarkerApproach(dataclasses.replace(CFG, coast_s=1.0), 1)
    first = a.step([mk(cx=0.5)], 0.0)
    s = a.step([], 0.6)
    assert (s.action, s.stride, s.angle) == ("move", first.stride, first.angle) and "coast_s" in s.info
    assert a.step([], 1.2).action == "hold"                 # coast_s 넘음 → 명령 없음 (ESP32 ttl로 정지)


def test_align_turns_in_place_with_fixed_angle():
    import dataclasses
    a = MarkerApproach(dataclasses.replace(CFG, align_stride_mm=0, align_turn_deg=30), 1)
    s = a.step([mk(cx=0.7)], 0.0)
    assert (s.stride, s.angle) == (0, -30)                  # 오른쪽에 있음 → 제자리에서 오른쪽(-)으로
    assert a.step([mk(cx=0.3)], 0.2).angle == 30
    s = a.step([mk(cx=0.52)], 0.4)
    assert s.stride == CFG.stride_mm and abs(s.angle) <= 5  # 가운데로 오면 직진


def test_run_prints_esp32_reject_once():
    class AckLink(PrintLink):
        def __init__(self):
            super().__init__()
            self.inbox = []

        def send(self, line):
            super().send(line)
            m = sm.decode(line)
            if m.get("t") == "nav_move":
                self.inbox.append({"t": "ack", "id": m["id"], "ok": False, "err": "obstacle"})

        def read_message(self, timeout_s):
            return self.inbox.pop(0) if self.inbox else None
    t = [0.0]

    def sleep(dt):
        t[0] += 0.2
    out = []
    run(mock.MockCamera(), mock.MockMarkerDetector([[mk(side=100)]] * 10), AckLink(), MarkerApproach(CFG, 1), hz=5,
        ttl_ms=600, max_s=2, clock=lambda: t[0], sleep=sleep, out=out.append)
    assert sum("obstacle" in str(x) for x in out) == 1


def test_search_turns_in_place_until_found_then_approaches():
    import dataclasses
    a = MarkerApproach(dataclasses.replace(CFG, search_turn_deg=30, search_s=45), 1)
    assert a.step([], 0.0).action == "hold"                       # 처음 1.5초는 보기만
    s = a.step([], 2.0)
    assert (s.action, s.stride, s.angle) == ("move", 0, 30)      # 처음엔 왼쪽(+)으로 제자리 회전
    assert "search_s" in s.info
    assert a.step([mk(cx=0.5)], 3.0).action == "move" and a.step([mk(cx=0.5)], 3.0).stride == CFG.stride_mm
    a.step([mk(cx=0.8)], 4.0)                                     # 오른쪽에서 마지막으로 봄
    s = a.step([], 6.0)
    assert (s.stride, s.angle) == (0, -30)                       # 놓친 쪽(오른쪽)으로 찾기
    assert a.step([], 6.0 + 46).action == "lost"                 # 한 바퀴 넘게 못 찾음


def test_explore_scan_walk_avoid_cycle():
    import dataclasses
    cfg = dataclasses.replace(CFG, search_turn_deg=30, search_s=40, explore_walk_s=8, explore_avoid_s=10,
                              explore_s=180, back_s=2, clear_cm=30)
    a = MarkerApproach(cfg, 1)
    a.step([], 0.0)
    s = a.step([], 2.0)
    assert s.info["search"] == "scan" and (s.stride, s.angle) == (0, 30)        # 둘러보기
    # 둘러보는 동안 앞 거리: 대부분 벽(40cm), 29~31초째만 트임(52 ≈ 초음파 한계), 6553.5(측정 실패)는 버림
    for k in range(1, 40):
        cm = 52.0 if 29 <= k <= 31 else (6553.5 if k == 10 else 40.0)
        a.on_ack(cm, 2.0 + k)
    s = a.step([], 43.0)
    # 트인 구간 29~31초의 가운데 30초 → 반 바퀴(20초)보다 멀어 반대로 10초 돌아감
    assert s.info["search"] == "face" and (s.stride, s.angle) == (0, -30) and s.info["open_at_s"] == 30
    assert a.step([], 52.5).info["search"] == "face"
    s = a.step([], 53.5)
    assert s.info["search"] == "walk" and (s.stride, s.angle) == (CFG.stride_mm, 0)   # 트인 쪽으로 걷기
    a.on_reject("obstacle", 55.0)
    s = a.step([], 55.2)
    assert s.info["maneuver"] == "back" and s.stride == -CFG.stride_mm          # 장애물 → 먼저 뒤로
    s = a.step([], 57.5)
    assert s.info["maneuver"] == "avoid" and s.stride == 0                      # 그다음 돌기
    first = s.angle
    assert a.step([], 68.0).info["search"] == "walk"                            # 10초 돈 뒤 다시 걷기
    a.on_reject("obstacle", 69.0)
    a.step([], 69.2)
    assert a.step([], 71.5).angle == -first                                     # 다음 장애물은 반대쪽으로
    assert a.step([], 82.0).info["search"] == "walk"
    a.on_ack(20.0, 89.0)                                                        # 벽 가까이에서 걷기 끝
    s = a.step([], 90.5)
    assert s.info.get("maneuver") == "back"                                     # 둘러보기 전에 먼저 뒤로
    a.on_ack(45.0, 92.0)
    assert a.step([], 93.0).info["search"] == "scan"
    assert a.step([mk(cx=0.5)], 95.0).info.get("search") is None              # 찾으면 다가가기
    a.step([], 97.0)
    assert a.step([], 97.0 + 181).action == "lost"                             # 다시 찾기 3분 초과


def test_blocked_while_approaching_marker_detours():
    import dataclasses
    cfg = dataclasses.replace(CFG, back_s=2, explore_avoid_s=10, detour_s=4)
    a = MarkerApproach(cfg, 1)
    assert a.step([mk(cx=0.5, side=120)], 0.0).stride == CFG.stride_mm
    a.on_reject("obstacle", 0.1)
    names = [a.step([mk(cx=0.5, side=120)], t).info.get("maneuver") for t in (0.2, 3.0, 13.5, 17.6)]
    assert names == ["back", "avoid", "detour", None]                          # 뒤로 → 돌기 → 돌아가기 → 다시 마커로


def test_explore_without_distance_picks_random_direction():
    import dataclasses
    cfg = dataclasses.replace(CFG, search_turn_deg=30, search_s=40, explore_walk_s=8)
    a = MarkerApproach(cfg, 1, rng_seed=1)
    a.step([], 0.0)
    a.step([], 2.0)
    s = a.step([], 43.0)                                                       # 예전 ESP32: front_cm 없음
    assert s.info["search"] == "face" and s.stride == 0 and 0 < a._phase_s <= 20


def test_run_passes_obstacle_to_approach():
    class Rec(MarkerApproach):
        got = []

        def on_reject(self, err, now):
            self.got.append(err)

    class AckLink(PrintLink):
        def __init__(self):
            super().__init__()
            self.inbox = []

        def send(self, line):
            super().send(line)
            m = sm.decode(line)
            if m.get("t") == "nav_move":
                self.inbox.append({"t": "ack", "id": m["id"], "ok": False, "err": "obstacle"})

        def read_message(self, timeout_s):
            return self.inbox.pop(0) if self.inbox else None
    t = [0.0]

    def sleep(dt):
        t[0] += 0.2
    a = Rec(CFG, 1)
    run(mock.MockCamera(), mock.MockMarkerDetector([[mk(side=100)]] * 5), AckLink(), a, hz=5, ttl_ms=600, max_s=1,
        clock=lambda: t[0], sleep=sleep, out=lambda _: None)
    assert "obstacle" in a.got


def test_after_detour_search_turns_back_toward_marker():
    """비켜 가려고 왼쪽(+)으로 돌았으면, 마커를 다시 찾을 때 오른쪽(-)으로 둘러본다 (한 바퀴 돌지 않게)."""
    import dataclasses
    cfg = dataclasses.replace(CFG, back_s=2, explore_avoid_s=10, detour_s=4, search_turn_deg=30, search_s=40,
                              explore_walk_s=15)
    for _ in range(2):                                         # 좌우 번갈아도 늘 반대쪽으로
        a = MarkerApproach(cfg, 1)
        a.step([mk(cx=0.5, side=120)], 0.0)
        a.on_reject("obstacle", 0.1)
        avoid = a.step([], 3.0).angle
        a.step([], 13.5)                                        # detour
        s = a.step([], 19.5)                                    # 마커 안 보임 → 둘러보기
        assert s.info.get("search") == "scan" and s.angle == -avoid


def test_marker_hidden_by_close_object_detours_instead_of_full_scan():
    """다가가다 마커를 놓쳤는데 앞 40cm 안에 물체 → 가린 것으로 보고 비켜 가기 (한 번만), 그다음엔 둘러보기."""
    import dataclasses
    cfg = dataclasses.replace(CFG, back_s=2, explore_avoid_s=10, detour_s=4, search_turn_deg=30, search_s=40,
                              explore_walk_s=15, block_cm=40)
    a = MarkerApproach(cfg, 1)
    a.step([mk(cx=0.5, side=80)], 0.0)
    a.on_ack(28.5, 0.1)                                         # 25cm 전이라 obstacle 없음
    s = a.step([], 2.0)
    assert s.info.get("maneuver") == "back"
    names = [a.step([], t).info.get("maneuver") for t in (5.0, 15.5)]
    assert names == ["avoid", "detour"]
    a.on_ack(30.0, 18.0)                                        # 비켜 간 뒤에도 가까워도 또 비켜 가지 않음
    s = a.step([], 20.0)
    assert s.info.get("search") == "scan"
    a2 = MarkerApproach(cfg, 1)                                 # 앞이 트였으면 예전처럼 둘러보기
    a2.step([mk(cx=0.5, side=80)], 0.0)
    a2.on_ack(52.0, 0.1)
    assert a2.step([], 2.0).info.get("search") == "scan"


def test_marker_lost_ahead_keeps_walking_then_detours_on_obstacle():
    """거의 정면의 마커를 놓치고 앞 50cm 안에 아무것도 없으면(먼 물체가 가림) 둘러보기 전에 앞으로 더 걷기.
    물체에 닿으면 비켜 가기, 시간이 지나면 둘러보기."""
    import dataclasses
    cfg = dataclasses.replace(CFG, back_s=2, explore_avoid_s=10, detour_s=4, search_turn_deg=30, search_s=40,
                              explore_walk_s=15, block_cm=48, blind_s=8)
    a = MarkerApproach(cfg, 1)
    a.step([mk(cx=0.55, side=80)], 0.0)
    a.on_ack(51.8, 0.1)                                         # 50cm 안 아무것도 없음
    s = a.step([], 2.0)
    assert (s.stride, s.angle) == (CFG.stride_mm, 0) and "blind_s" in s.info   # 앞으로 계속
    a.on_reject("obstacle", 5.0)                                # 상자에 닿음
    assert a.step([], 5.2).info.get("maneuver") == "back"
    b = MarkerApproach(cfg, 1)                                  # 아무것도 안 닿으면 8초 뒤 둘러보기
    b.step([mk(cx=0.55, side=80)], 0.0)
    b.on_ack(51.8, 0.1)
    assert "blind_s" in b.step([], 9.0).info
    assert b.step([], 10.0).info.get("search") == "scan"
    c = MarkerApproach(cfg, 1)                                  # 옆에 있던 마커를 놓치면 예전처럼 둘러보기
    c.step([mk(cx=0.8, side=80)], 0.0)
    assert c.step([], 2.0).info.get("search") == "scan"


def test_pi_avoids_at_30cm_before_esp32_stop():
    """앞으로 걷다 초음파 30cm 안 2번 연속 → ESP32 obstacle 없이도 먼저 비켜 가기. 제자리 회전 중이면 안 함."""
    import dataclasses
    cfg = dataclasses.replace(CFG, back_s=2, explore_avoid_s=12, detour_s=4, avoid_cm=30)
    a = MarkerApproach(cfg, 1)
    assert a.step([mk(cx=0.5, side=80)], 0.0).stride == CFG.stride_mm
    a.on_ack(45.0, 0.1)
    assert a.step([mk(cx=0.5, side=80)], 0.2).stride == CFG.stride_mm      # 45cm: 아직 그대로
    a.on_ack(29.0, 0.3)
    assert a.step([mk(cx=0.5, side=85)], 0.4).stride == CFG.stride_mm      # 한 번은 무시 (튀는 값)
    a.on_ack(28.0, 0.5)
    s = a.step([mk(cx=0.5, side=88)], 0.6)
    assert s.info.get("maneuver") == "back"                                # 두 번 연속 → 비켜 가기
    b = MarkerApproach(dataclasses.replace(cfg, search_turn_deg=30, search_s=47), 1)
    b.step([], 0.0)
    b.step([], 2.0)                                                        # 둘러보기 (보폭 0)
    b.on_ack(20.0, 2.1)
    b.on_ack(20.0, 2.3)
    assert b.step([], 2.4).info.get("search") == "scan"                    # 제자리 회전 중엔 안 함


def test_lost_just_before_arrival_counts_as_arrived():
    """도착 크기의 85% 이상에서 놓치면 (가까워 화면 밖으로 나감) 뒤로·비켜 가기·둘러보기 대신 도착.
    실기기 2026-12-02: 178·183·200px에서 놓친 뒤 수 분 헤맴."""
    import dataclasses
    cfg = dataclasses.replace(CFG, back_s=2, explore_avoid_s=12, detour_s=8, search_turn_deg=30, search_s=47,
                              explore_walk_s=15, block_cm=48, blind_s=12, near_done=0.85)
    a = MarkerApproach(cfg, 2)
    a.step([mk(cx=0.52, side=183, mid=2)], 0.0)
    a.on_ack(51.0, 0.1)
    assert a.step([], 1.0).action == "hold"                     # lost_s 동안은 기다림 (다시 보일 수 있음)
    s = a.step([], 1.7)
    assert s.action == "done" and s.info["id"] == 2 and s.info.get("near_lost")
    b = MarkerApproach(cfg, 2)                                  # 아직 멀면(160px < 170) 예전처럼 앞으로 더 걷기
    b.step([mk(cx=0.52, side=160, mid=2)], 0.0)
    b.on_ack(51.0, 0.1)
    assert "blind_s" in b.step([], 1.7).info
    c = MarkerApproach(dataclasses.replace(cfg, near_done=0.0), 2)   # 끄면 예전 그대로
    c.step([mk(cx=0.52, side=183, mid=2)], 0.0)
    c.on_ack(51.0, 0.1)
    assert c.step([], 1.7).action != "done"


def test_sonar_near_with_big_centered_marker_is_arrival_not_obstacle():
    """마커가 도착 직전 크기로 정면에 보이는데 초음파 30cm 안 → 마커가 붙은 벽이므로 비켜 가지 않고 도착.
    마커가 작거나 옆이면 진짜 장애물 → 예전처럼 비켜 가기."""
    import dataclasses
    cfg = dataclasses.replace(CFG, back_s=2, explore_avoid_s=12, detour_s=8, avoid_cm=30, near_done=0.85)
    a = MarkerApproach(cfg, 1)
    a.step([mk(cx=0.5, side=175)], 0.0)
    a.on_ack(29.0, 0.1)
    a.step([mk(cx=0.5, side=178)], 0.2)
    a.on_ack(28.0, 0.3)
    s = a.step([mk(cx=0.52, side=180)], 0.4)
    assert s.action == "done" and s.info.get("near_wall") and s.info["front_cm"] == 28.0
    b = MarkerApproach(cfg, 1)                                  # 멀리 작은 마커 + 30cm 물체 → 비켜 가기
    b.step([mk(cx=0.5, side=100)], 0.0)
    b.on_ack(29.0, 0.1)
    b.step([mk(cx=0.5, side=100)], 0.2)
    b.on_ack(28.0, 0.3)
    assert b.step([mk(cx=0.5, side=100)], 0.4).info.get("maneuver") == "back"
    c = MarkerApproach(cfg, 1)                                  # 크지만 옆(cx 0.8) → 비켜 가기
    c.step([mk(cx=0.5, side=175)], 0.0)
    c.on_ack(29.0, 0.1)
    c.step([mk(cx=0.5, side=178)], 0.2)
    c.on_ack(28.0, 0.3)
    assert c.step([mk(cx=0.8, side=180)], 0.4).info.get("maneuver") == "back"


def test_still_hidden_after_detour_detours_again_same_side():
    """비켜 간 뒤 마커 쪽으로 18초 둘러봐도 없으면 (아직 물체 뒤) 같은 쪽으로 한 번 더 비켜 간다. 최대 2번."""
    import dataclasses
    cfg = dataclasses.replace(CFG, back_s=2, explore_avoid_s=12, detour_s=8, search_turn_deg=30, search_s=47,
                              explore_walk_s=15, block_cm=48, post_detour_scan_s=18, detour_tries=2)
    a = MarkerApproach(cfg, 1)
    a.step([mk(cx=0.5, side=80)], 0.0)
    a.on_ack(35.0, 0.1)                                         # 가까운 상자가 가림 → 바로 비켜 가기
    assert a.step([], 2.0).info.get("maneuver") == "back"
    avoid = a.step([], 4.5).angle
    assert a.step([], 17.0).info.get("maneuver") == "detour"
    s = a.step([], 25.5)                                        # 비켜 간 뒤 마커 쪽(반대)으로 둘러보기
    assert s.info.get("search") == "scan" and s.angle == -avoid
    s = a.step([], 25.5 + 18.5)                                 # 18초 지나도 없음 → 같은 쪽으로 다시
    assert s.info.get("maneuver") == "avoid" and s.angle == avoid
    assert a.step([], 44.0 + 12.5).info.get("maneuver") == "detour"
    s = a.step([], 44.0 + 12.5 + 8.5)
    assert s.info.get("search") == "scan" and s.angle == -avoid
    s = a.step([], 65.0 + 18.5)                                 # 두 번 비켜 갔으면 일반 찾기 (한 바퀴 계속)
    assert s.info.get("search") == "scan"
    assert a.step([mk(cx=0.5, side=90)], 90.0).stride > 0      # 찾으면 다가가기
