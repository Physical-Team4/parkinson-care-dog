"""마커 하나로 다가가기 (담당: A, docs/navigation.md §7 ALIGN·APPROACH). 하드웨어 없음, 계산만.

마커의 화면 가로 위치로 각도를, 크기(또는 추정 거리)로 도착을 정한다. 마커를 놓치면 멈춘다.
각도 부호: MechDog move()와 같이 왼쪽 +. 마커가 화면 오른쪽(cx > 0.5)이면 오른쪽(-)으로 돈다.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from pi.app.adapters.base import MarkerObs
from pi.app.adapters.markers import estimate_distance_cm

Action = Literal["move", "hold", "done", "lost"]


@dataclass(frozen=True)
class ApproachConfig:
    stride_mm: int
    align_stride_mm: int
    turn_gain_deg: float
    max_angle_deg: float
    align_tol: float
    stop_side_px: float
    stop_cm: float | None = None
    marker_cm: float | None = None
    focal_px: float | None = None
    lost_s: float = 1.5
    find_s: float = 10.0            # 시작 후 한 번도 못 봤을 때 기다리는 시간
    invert_turn: bool = False       # 카메라 방향 때문에 반대로 돌면 true
    angle_step_deg: int = 1         # 각도를 이 단위로 반올림 (명령이 덜 바뀌게 → 걸음 안정)
    align_turn_deg: float | None = None   # 정렬 중 고정 회전 각도 (None이면 비례 각도)
    search_turn_deg: float | None = None   # 마커를 못 보면 제자리에서 이 각도로 돌며 찾기 (None이면 끔 → 멈춰 기다림)
    search_s: float = 45.0          # 찾기 최대 시간 (M0: 약 9°/s → 45초 ≈ 한 바퀴). 넘으면 놓침
    coast_s: float = 0.0           # 잠깐 못 봐도 이 시간까지는 직전 명령으로 계속 걷기 (멈췄다 다시 출발하면 흔들려 또 놓침)

    @classmethod
    def from_settings(cls, s, **override) -> ApproachConfig:
        kw = dict(stride_mm=s.nav_stride_mm, align_stride_mm=s.nav_align_stride_mm,
                  angle_step_deg=s.nav_angle_step_deg, coast_s=s.nav_coast_s, align_turn_deg=s.nav_align_turn_deg,
                  turn_gain_deg=s.nav_turn_gain_deg, max_angle_deg=30.0, align_tol=s.nav_align_tol,
                  stop_side_px=s.nav_stop_side_px, stop_cm=s.nav_stop_cm, marker_cm=s.marker_size_cm,
                  focal_px=s.camera_focal_px, lost_s=s.nav_lost_s, find_s=s.nav_find_s,
                  search_turn_deg=s.nav_search_turn_deg, search_s=s.nav_search_s)
        kw.update({k: v for k, v in override.items() if v is not None})
        return cls(**kw)


@dataclass(frozen=True)
class NavStep:
    action: Action                  # move: 걷기 / hold: 멈춰서 기다림 / done: 도착 / lost: 놓침
    stride: int = 0
    angle: int = 0
    info: dict = field(default_factory=dict)


class MarkerApproach:
    def __init__(self, cfg: ApproachConfig, target_id: int | None = None) -> None:
        self.cfg = cfg
        self.target_id = target_id
        self._last_seen: float | None = None
        self._start: float | None = None
        self._aligning = False      # 보폭 15(옆으로 치우침) ↔ 40 전환에 여유를 둠 (자주 바뀌면 걸음이 흔들림)
        self._last_move: NavStep | None = None
        self._last_off = -1.0           # 마지막으로 본 마커의 가로 치우침 (찾을 때 그쪽으로 돈다. 처음엔 왼쪽)
        self._search_start: float | None = None

    def _pick(self, markers: list[MarkerObs]) -> MarkerObs | None:
        cand = [m for m in markers if self.target_id is None or m.marker_id == self.target_id]
        return max(cand, key=lambda m: m.side_px) if cand else None

    def step(self, markers: list[MarkerObs], now: float) -> NavStep:
        cfg = self.cfg
        if self._start is None:
            self._start = now
        m = self._pick(markers)
        if m is None and cfg.search_turn_deg:
            # 찾기 켬: lost_s 동안 못 보면 (처음 시작도 같음) 제자리에서 돌며 찾는다 → 보이면 바로 다가가기로
            since = now - (self._last_seen if self._last_seen is not None else self._start)
            if since <= cfg.lost_s:
                return NavStep("hold", info={"missing_s": round(since, 2)})
            if self._search_start is None:
                self._search_start = now
            searched = now - self._search_start
            if searched > cfg.search_s:
                return NavStep("lost", info={"seen": self._last_seen is not None, "searched_s": round(searched, 1)})
            sign = 1 if cfg.invert_turn else -1
            angle = (sign if self._last_off > 0 else -sign) * min(cfg.search_turn_deg, cfg.max_angle_deg)
            return NavStep("move", 0, int(angle), {"search_s": round(searched, 1)})
        if m is None:
            if self._last_seen is None:          # 아직 한 번도 못 봄 → find_s 동안 찾는 중
                if now - self._start <= cfg.find_s:
                    return NavStep("hold", info={"searching_s": round(now - self._start, 1)})
                return NavStep("lost", info={"seen": False})
            # 시작 후 find_s 동안은 놓쳐도 기다린다: 걷기 시작할 때 MechDog가 앉았다 일어나며 카메라가
            # 크게 흔들려 1.5초 넘게 못 볼 수 있다 (2026-11-30 실기기). 못 보는 동안은 명령이 없어 ESP32가 ttl로 선다.
            if now - self._last_seen > cfg.lost_s and now - self._start > cfg.find_s:
                return NavStep("lost", info={"seen": True})
            missing = round(now - self._last_seen, 2)
            lm = self._last_move
            if lm is not None and now - self._last_seen <= cfg.coast_s:
                # 걸음 흔들림으로 몇 프레임 못 봄 → 멈추지 않고 직전 명령 그대로 (2026-11-30 실기기:
                # 못 볼 때마다 ttl로 섰다가 다시 출발 → 출발 동작에 카메라가 흔들려 또 놓침이 반복됐다)
                return NavStep("move", lm.stride, lm.angle, {"coast_s": missing})
            return NavStep("hold", info={"missing_s": missing})
        self._last_seen = now
        self._search_start = None
        off = m.cx - 0.5
        self._last_off = off
        dist = (estimate_distance_cm(m, cfg.marker_cm, cfg.focal_px)
                if cfg.stop_cm is not None else None)
        info = {"id": m.marker_id, "cx": round(m.cx, 3), "side_px": round(m.side_px, 1)}
        if dist is not None:
            info["cm"] = round(dist)
        if (dist is not None and dist <= cfg.stop_cm) or (dist is None and m.side_px >= cfg.stop_side_px):
            self._last_move = None
            return NavStep("done", info=info)
        sign = 1 if cfg.invert_turn else -1
        angle = max(-cfg.max_angle_deg, min(cfg.max_angle_deg, sign * cfg.turn_gain_deg * off))
        q = max(1, cfg.angle_step_deg)
        angle = q * round(angle / q)
        # 치우침이 align_tol을 넘으면 정렬(보폭 align_stride_mm), 절반 안으로 돌아와야 다시 직진 (경계에서 왔다 갔다 방지)
        if abs(off) > cfg.align_tol:
            self._aligning = True
        elif abs(off) < cfg.align_tol / 2:
            self._aligning = False
        stride = cfg.align_stride_mm if self._aligning else cfg.stride_mm
        if self._aligning and cfg.align_turn_deg:
            # 정렬 중에는 고정 각도로 돈다 (M0: move(0, ±30) ≈ 9°/s 거의 제자리, 2026-11-30). 작은 각도는 회전이 느림
            angle = (sign if off > 0 else -sign) * min(cfg.align_turn_deg, cfg.max_angle_deg)
        self._last_move = NavStep("move", int(stride), int(angle), info)
        return self._last_move
