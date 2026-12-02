"""여러 마커 경로 따라가기 (담당 A, docs/navigation.md §7 M4). 하드웨어 없음, 계산만.

1. LOCATE: 지도에 있는 마커 아무거나 찾아 다가간다 (거기가 출발점). 처음부터 목적지가 보이면 바로 목적지로.
2. 출발점 → 목적지 경로(BFS)를 정하고, 다음 마커를 목표로 MarkerApproach를 새로 만든다.
   지도의 turn 힌트(left/right)가 있으면 그쪽으로 돌며 찾기 시작.
3. 마지막 마커에 도착하면 done. 중간에 놓침(lost)이면 lost.
MarkerApproach와 같은 모양(step·on_reject·on_ack)이라 scripts/nav_approach.run에 그대로 넣는다.
"""
from __future__ import annotations

from pi.app.adapters.base import MarkerObs
from pi.app.services.nav.approach import ApproachConfig, MarkerApproach, NavStep
from pi.app.services.nav.home_map import HomeMap


class RouteNavigator:
    def __init__(self, cfg: ApproachConfig, home: HomeMap, goal: str | int, rng_seed: int | None = None) -> None:
        self.cfg = cfg
        self.home = home
        self.goal = home.goal_id(goal)
        self.rng_seed = rng_seed
        self.path: list[int] | None = None     # 정해지면 [출발, …, 목적지]
        self.leg = 0                           # path[leg]로 가는 중
        self._approach = MarkerApproach(cfg, None, rng_seed)   # LOCATE: 지도 마커 중 가장 큰 것

    @property
    def target(self) -> int | None:
        return self.path[self.leg] if self.path else None

    def start_turn(self, angle: int, seconds: float, now: float) -> None:
        self._approach.start_turn(angle, seconds, now)

    def cancel_turn(self) -> None:
        self._approach.cancel_turn()

    def on_reject(self, err, now) -> None:
        self._approach.on_reject(err, now)

    def on_ack(self, front_cm, now) -> None:
        self._approach.on_ack(front_cm, now)

    def _next_leg(self, arrived: int) -> None:
        self.leg += 1
        nxt = self.path[self.leg]
        a = MarkerApproach(self.cfg, nxt, self.rng_seed)
        hint = self.home.turn_hint(arrived, nxt)
        if hint == "left":
            a._last_off = -1.0 if not self.cfg.invert_turn else 1.0    # 찾기 시작 방향 (왼쪽 +)
        elif hint == "right":
            a._last_off = 1.0 if not self.cfg.invert_turn else -1.0
        self._approach = a

    def step(self, markers: list[MarkerObs], now: float) -> NavStep:
        if self.path is None:
            known = [m for m in markers if m.marker_id in self.home.markers]
            goal_seen = [m for m in known if m.marker_id == self.goal]
            if goal_seen:
                known = goal_seen                      # 목적지가 보이면 바로 거기로
            st = self._approach.step(known, now)
            if st.action == "done":
                start = st.info.get("id")
                path = self.home.route(start, self.goal) if start is not None else None
                if path is None:
                    return NavStep("lost", info={"no_route_from": start, "goal": self.goal})
                self.path, self.leg = path, 0
                if len(path) == 1:
                    return NavStep("done", info={**st.info, "route": path})
                self._next_leg(path[0])
                return NavStep("hold", info={"arrived": self.home.label(start), "route": path})
            return self._tag(st, "locate")
        st = self._approach.step(markers, now)
        if st.action == "done":
            arrived = self.path[self.leg]
            if self.leg == len(self.path) - 1:
                return NavStep("done", info={**st.info, "route": self.path})
            self._next_leg(arrived)
            return NavStep("hold", info={"arrived": self.home.label(arrived), "next": self.home.label(self.target)})
        return self._tag(st, f"{self.leg}/{len(self.path) - 1}→{self.target}")

    def _tag(self, st: NavStep, leg: str) -> NavStep:
        return NavStep(st.action, st.stride, st.angle, {"leg": leg, **st.info})
