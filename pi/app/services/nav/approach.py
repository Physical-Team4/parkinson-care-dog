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

    @classmethod
    def from_settings(cls, s, **override) -> ApproachConfig:
        kw = dict(stride_mm=s.nav_stride_mm, align_stride_mm=s.nav_align_stride_mm,
                  turn_gain_deg=s.nav_turn_gain_deg, max_angle_deg=30.0, align_tol=s.nav_align_tol,
                  stop_side_px=s.nav_stop_side_px, stop_cm=s.nav_stop_cm, marker_cm=s.marker_size_cm,
                  focal_px=s.camera_focal_px, lost_s=s.nav_lost_s, find_s=s.nav_find_s)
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

    def _pick(self, markers: list[MarkerObs]) -> MarkerObs | None:
        cand = [m for m in markers if self.target_id is None or m.marker_id == self.target_id]
        return max(cand, key=lambda m: m.side_px) if cand else None

    def step(self, markers: list[MarkerObs], now: float) -> NavStep:
        cfg = self.cfg
        if self._start is None:
            self._start = now
        m = self._pick(markers)
        if m is None:
            if self._last_seen is None:          # 아직 한 번도 못 봄 → find_s 동안 찾는 중
                if now - self._start <= cfg.find_s:
                    return NavStep("hold", info={"searching_s": round(now - self._start, 1)})
                return NavStep("lost", info={"seen": False})
            if now - self._last_seen > cfg.lost_s:
                return NavStep("lost", info={"seen": True})
            return NavStep("hold", info={"missing_s": round(now - self._last_seen, 2)})
        self._last_seen = now
        off = m.cx - 0.5
        dist = (estimate_distance_cm(m, cfg.marker_cm, cfg.focal_px)
                if cfg.stop_cm is not None else None)
        info = {"id": m.marker_id, "cx": round(m.cx, 3), "side_px": round(m.side_px, 1)}
        if dist is not None:
            info["cm"] = round(dist)
        if (dist is not None and dist <= cfg.stop_cm) or (dist is None and m.side_px >= cfg.stop_side_px):
            return NavStep("done", info=info)
        sign = 1 if cfg.invert_turn else -1
        angle = max(-cfg.max_angle_deg, min(cfg.max_angle_deg, sign * cfg.turn_gain_deg * off))
        stride = cfg.align_stride_mm if abs(off) > cfg.align_tol else cfg.stride_mm
        return NavStep("move", int(stride), int(round(angle)), info)
