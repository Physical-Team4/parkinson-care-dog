"""여러 사람 추적 (담당: A). 프레임 사이에서 같은 사람에게 같은 번호를 붙인다. 프레임은 다루지 않는다.

매칭 순서:
  1) 박스 겹침(IoU) 큰 쌍부터
  2) 남은 것끼리 중심 거리 / 이전 박스 높이 < center_max_ratio (빠른 낙상은 박스 모양이 급히 바뀌어 IoU가 작다)
  3) 그래도 남은 추적 1개 + 검출 1개면 그냥 이음 (한 명뿐인 집에서 쓰러지는 순간 추적이 끊기지 않게)
     단 박스 넓이 차이가 fallback_max_area_ratio배 이내일 때만 (쓰러져도 넓이는 비슷: 세로로 길던 박스가 가로로 길어짐.
     화면 끝의 가는 조각 박스가 지나가는 사람을 가로채지 않게, 집 시험 2026-11-29)
max_age_s 동안 안 보인 추적은 끝낸다 (expired로 돌려줌).

가짜 사람 거르기: 새로 나타난 검출은 "후보"로 두고, confirm_s 동안 연속으로 보여야 번호를 받는다.
한 번이라도 안 보이면 후보는 바로 버린다 (바닥 물건·옷이 잠깐씩 사람으로 잡히는 것, 집 시험 2026-11-27).
후보는 판정에 쓰지 않으므로 알람·사람 수·F7 멈춤에 영향이 없다.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from pi.app.adapters.base import PersonPose


@dataclass
class Track:
    track_id: int
    person: PersonPose
    last_s: float
    seen_now: bool = field(default=True)
    first_s: float = 0.0        # 처음 보인 시각 (후보 확정용)

    @property
    def bbox(self) -> tuple[float, float, float, float]:
        return self.person.bbox


def area(b) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def iou(a, b) -> float:
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def center_dist_ratio(prev, cur, frame_aspect: float) -> float:
    """중심 거리 / 이전 박스 높이 (가로는 픽셀 비율 보정)."""
    dx = ((cur[0] + cur[2]) - (prev[0] + prev[2])) / 2 * frame_aspect
    dy = ((cur[1] + cur[3]) - (prev[1] + prev[3])) / 2
    return (dx * dx + dy * dy) ** 0.5 / max(prev[3] - prev[1], 1e-6)


class PersonTracker:
    def __init__(self, iou_min: float, center_max_ratio: float, max_age_s: float, frame_aspect: float,
                 confirm_s: float = 0.0, fallback_max_area_ratio: float | None = None) -> None:
        self.iou_min = iou_min
        self.center_max_ratio = center_max_ratio
        self.max_age_s = max_age_s
        self.frame_aspect = frame_aspect
        self.confirm_s = max(0.0, confirm_s)
        self.fallback_max_area_ratio = fallback_max_area_ratio
        self.tracks: dict[int, Track] = {}      # 확정된 사람 (번호 있음)
        self.tentative: list[Track] = []        # 후보 (track_id=0)
        self._next_id = 1

    def _similar_area(self, a, b) -> bool:
        if self.fallback_max_area_ratio is None:
            return True
        lo, hi = sorted((area(a), area(b)))
        return hi <= lo * self.fallback_max_area_ratio

    def update(self, people: list[PersonPose], now: float) -> tuple[list[Track], list[Track]]:
        """반환: (지금 보이는 확정 추적, 이번에 끝난 확정 추적). 이번에 확정된 추적은 보이는 추적에 포함."""
        n_conf = len(self.tracks)
        old = list(self.tracks.values()) + self.tentative    # 확정 먼저 (같은 점수면 확정 쪽과 이어짐)
        for t in old:
            t.seen_now = False
        free_t = set(range(len(old)))
        free_p = set(range(len(people)))
        pairs: list[tuple[int, int]] = []

        cand = sorted(((iou(old[i].bbox, people[j].bbox), i, j) for i in free_t for j in free_p), reverse=True)
        for v, i, j in cand:
            if v < self.iou_min:
                break
            if i in free_t and j in free_p:
                pairs.append((i, j))
                free_t.discard(i)
                free_p.discard(j)

        cand = sorted((center_dist_ratio(old[i].bbox, people[j].bbox, self.frame_aspect), i, j)
                      for i in free_t for j in free_p)
        for d, i, j in cand:
            if d > self.center_max_ratio:
                break
            if i in free_t and j in free_p:
                pairs.append((i, j))
                free_t.discard(i)
                free_p.discard(j)

        # 확정된 사람이 1명뿐이고 그 사람과 검출 1개만 남았으면 이음 (후보는 세지 않음)
        if n_conf == 1 and free_t == {0} and len(free_p) == 1:
            j = next(iter(free_p))
            if self._similar_area(old[0].bbox, people[j].bbox):
                pairs.append((free_t.pop(), free_p.pop()))

        for i, j in pairs:
            t = old[i]
            t.person, t.last_s, t.seen_now = people[j], now, True
        for j in sorted(free_p):
            self.tentative.append(Track(0, people[j], now, first_s=now))

        keep: list[Track] = []
        for t in self.tentative:
            if not t.seen_now:
                continue                        # 끊김 → 가짜로 보고 버림
            if now - t.first_s >= self.confirm_s - 1e-9:
                t.track_id = self._next_id
                self._next_id += 1
                self.tracks[t.track_id] = t
            else:
                keep.append(t)
        self.tentative = keep

        expired = [t for t in self.tracks.values() if not t.seen_now and now - t.last_s > self.max_age_s]
        for t in expired:
            del self.tracks[t.track_id]
        visible = [t for t in self.tracks.values() if t.seen_now]
        return visible, expired
