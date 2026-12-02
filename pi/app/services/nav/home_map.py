"""집 지도 = 마커 연결표 (담당 A, docs/navigation.md §5 M4). 하드웨어 없음.

- 집마다 다르므로 레포에는 예시만: pi/config/home_map.example.yaml. 실제 파일은 Pi 로컬 (.env NAV_HOME_MAP,
  기본 ~/pd-dog-data/home_map.yaml). 집 구조라서 Supabase에는 올리지 않는다.
- edges는 양방향 길. turn은 "from 마커에 도착한 뒤 to 마커를 찾으려면 어느 쪽으로 돌지" 힌트 (left/right).
  반대 방향(to → from) 힌트는 따로 적지 않으면 없음 → 그때는 마지막으로 본 쪽으로 돌며 찾는다.
- 경로: 너비 우선 탐색(BFS). 마커가 수십 개 이하라 부담 없음.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

TURNS = ("left", "right")


@dataclass(frozen=True)
class MapMarker:
    marker_id: int
    name: str = ""
    room: str | None = None
    kind: str | None = None          # 예: sleep_spot


@dataclass
class HomeMap:
    markers: dict[int, MapMarker]
    links: dict[int, dict[int, str | None]] = field(default_factory=dict)   # from → {to: turn 힌트}
    rooms: dict[str, int] = field(default_factory=dict)
    room_labels: dict[str, str] = field(default_factory=dict)   # 대시보드 버튼 이름 (없으면 키). 지도 구조는 안 올림

    @classmethod
    def from_dict(cls, data: dict) -> HomeMap:
        if not isinstance(data, dict):
            raise ValueError("집 지도는 markers·edges·rooms가 있는 표여야 합니다")
        markers: dict[int, MapMarker] = {}
        for k, v in (data.get("markers") or {}).items():
            v = v or {}
            mid = int(k)
            markers[mid] = MapMarker(mid, str(v.get("name", "")), v.get("room"), v.get("type"))
        links: dict[int, dict[int, str | None]] = {m: {} for m in markers}
        for e in data.get("edges") or []:
            a, b = int(e["from"]), int(e["to"])
            for mid in (a, b):
                if mid not in markers:
                    raise ValueError(f"edges에 markers에 없는 번호: {mid}")
            turn = e.get("turn")
            if turn is not None and turn not in TURNS:
                raise ValueError(f"turn은 left/right만: {turn}")
            links[a][b] = turn
            links[b].setdefault(a, e.get("back_turn"))       # 반대 방향 힌트 (선택)
        rooms: dict[str, int] = {}
        labels: dict[str, str] = {}
        for name, v in (data.get("rooms") or {}).items():
            # 방: 마커 번호, 또는 {marker: 번호, label: 표시 이름} (M6 대시보드 버튼)
            mid = v.get("marker") if isinstance(v, dict) else v
            if mid is None or int(mid) not in markers:
                raise ValueError(f"rooms.{name}가 markers에 없는 번호: {mid}")
            rooms[str(name)] = int(mid)
            labels[str(name)] = str(v.get("label") or name) if isinstance(v, dict) else str(name)
        return cls(markers, links, rooms, labels)

    @classmethod
    def load(cls, path: Path) -> HomeMap:
        import yaml
        with open(path, encoding="utf-8") as f:
            return cls.from_dict(yaml.safe_load(f))

    def goal_id(self, goal: str | int) -> int:
        """목적지: 방 이름(rooms) 또는 마커 번호."""
        if isinstance(goal, str) and goal in self.rooms:
            return self.rooms[goal]
        try:
            mid = int(goal)
        except (TypeError, ValueError):
            raise ValueError(f"모르는 목적지: {goal} (방: {', '.join(self.rooms) or '없음'})") from None
        if mid not in self.markers:
            raise ValueError(f"지도에 없는 마커: {mid}")
        return mid

    def route(self, start: int, goal: int) -> list[int] | None:
        """start → goal 마커 순서 (둘 다 포함). 길이 없으면 None."""
        if start not in self.markers or goal not in self.markers:
            return None
        prev: dict[int, int | None] = {start: None}
        q = deque([start])
        while q:
            cur = q.popleft()
            if cur == goal:
                break
            for nxt in sorted(self.links.get(cur, {})):
                if nxt not in prev:
                    prev[nxt] = cur
                    q.append(nxt)
        if goal not in prev:
            return None
        path = [goal]
        while prev[path[-1]] is not None:
            path.append(prev[path[-1]])
        return path[::-1]

    def room_list(self) -> list[dict]:
        """대시보드용 방 목록 [{key, label}] (지도 순서). 마커 번호·연결은 넣지 않는다."""
        return [{"key": k, "label": self.room_labels.get(k, k)} for k in self.rooms]

    def turn_hint(self, a: int, b: int) -> str | None:
        return self.links.get(a, {}).get(b)

    def label(self, mid: int) -> str:
        m = self.markers.get(mid)
        return f"{mid}({m.name})" if m and m.name else str(mid)
