"""집 지도·여러 마커 경로 (docs/navigation.md §5·§7 M4). 하드웨어 없음."""
from pathlib import Path

import numpy as np
import pytest

from pi.app.adapters.base import MarkerObs
from pi.app.services.nav.approach import ApproachConfig
from pi.app.services.nav.home_map import HomeMap
from pi.app.services.nav.route import RouteNavigator

EXAMPLE = Path(__file__).resolve().parents[1] / "config" / "home_map.example.yaml"
CFG = ApproachConfig(stride_mm=40, align_stride_mm=15, turn_gain_deg=60, max_angle_deg=30, align_tol=0.12,
                     stop_side_px=200, lost_s=1.5, find_s=10.0, search_turn_deg=30, search_s=40)


def mk(mid, cx=0.5, side=100.0):
    c = np.array([[cx - .05, .45], [cx + .05, .45], [cx + .05, .55], [cx - .05, .55]], np.float32)
    return MarkerObs(mid, c, cx, side, 640, 480)


def test_example_map_loads_and_routes():
    home = HomeMap.load(EXAMPLE)
    assert home.goal_id("bedroom") == 3 and home.goal_id(4) == 4
    assert home.route(1, 3) == [1, 2, 3]
    assert home.route(4, 10) == [4, 2, 3, 10]
    assert home.route(3, 3) == [3]
    assert home.turn_hint(1, 2) == "right" and home.turn_hint(2, 1) == "left" and home.turn_hint(3, 2) is None


def test_bad_maps_rejected():
    with pytest.raises(ValueError):
        HomeMap.from_dict({"markers": {1: {}}, "edges": [{"from": 1, "to": 9}]})
    with pytest.raises(ValueError):
        HomeMap.from_dict({"markers": {1: {}, 2: {}}, "edges": [{"from": 1, "to": 2, "turn": "up"}]})
    with pytest.raises(ValueError):
        HomeMap.load(EXAMPLE).goal_id("garage")
    assert HomeMap.from_dict({"markers": {1: {}, 2: {}}}).route(1, 2) is None   # 이어진 길 없음


def test_route_navigator_follows_markers_with_turn_hint():
    home = HomeMap.load(EXAMPLE)
    nav = RouteNavigator(CFG, home, "bedroom")
    s = nav.step([mk(1, side=120), mk(7, side=300)], 0.0)        # 7은 지도에 없음 → 무시, 1로 다가감
    assert s.action == "move" and s.info["leg"] == "locate" and s.info["id"] == 1
    s = nav.step([mk(1, side=210)], 1.0)                           # 1 도착 → 경로 1→2→3
    assert s.action == "hold" and nav.path == [1, 2, 3] and nav.target == 2
    nav.step([], 1.2)
    s = nav.step([], 3.0)                                          # 2를 찾기: 힌트 right → 오른쪽(-)으로 둘러보기
    assert s.action == "move" and (s.stride, s.angle) == (0, -30) and s.info["search"] == "scan"
    s = nav.step([mk(1, side=300), mk(2, cx=0.5, side=150)], 4.0)    # 1이 더 커도 목표는 2
    assert s.info["id"] == 2 and s.info["leg"].endswith("→2")
    s = nav.step([mk(2, side=220)], 5.0)                           # 2 도착 → 다음 3
    assert s.action == "hold" and nav.target == 3
    s = nav.step([mk(3, side=230)], 6.0)
    assert s.action == "done" and s.info["route"] == [1, 2, 3]


def test_route_navigator_goes_straight_to_goal_if_seen():
    nav = RouteNavigator(CFG, HomeMap.load(EXAMPLE), "kitchen")
    s = nav.step([mk(1, side=150), mk(4, side=110)], 0.0)
    assert s.info["id"] == 4                                       # 목적지가 보이면 바로 거기로
    assert nav.step([mk(4, side=210)], 1.0).action == "done"


def test_route_navigator_no_route():
    home = HomeMap.from_dict({"markers": {1: {}, 2: {}}, "rooms": {"x": 2}})
    nav = RouteNavigator(CFG, home, "x")
    assert nav.step([mk(1, side=210)], 0.0).action == "lost"
