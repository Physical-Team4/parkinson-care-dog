"""마커 하나로 다가가기 (담당: A, docs/navigation.md §7 ALIGN·APPROACH). 하드웨어 없음, 계산만.

마커의 화면 가로 위치로 각도를, 크기(또는 추정 거리)로 도착을 정한다. 마커를 놓치면 멈춘다.
각도 부호: MechDog move()와 같이 왼쪽 +. 마커가 화면 오른쪽(cx > 0.5)이면 오른쪽(-)으로 돈다.
"""
from __future__ import annotations

import random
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
    search_s: float = 45.0          # 한 번 둘러보기(제자리 회전) 시간 (M0: 약 9°/s → 40초 ≈ 한 바퀴)
    explore_walk_s: float = 0.0     # 둘러봐도 없으면 이만큼 앞으로 걷고 다시 둘러보기. 0이면 둘러보기 한 번 뒤 놓침
    explore_avoid_s: float = 10.0   # 걷다가 앞 장애물(ESP32 "obstacle")이면 이만큼 제자리 회전 후 다시 걷기 (≈ 90°)
    open_cap_cm: float = 50.0       # 가장 트인 쪽 고를 때 이보다 먼 값은 같게("트임") 봄. 실기기 2026-12-01: 아무것도
                                    # 없으면 방향·머리 기울기와 상관없이 51~52(측정 한계로 추정), 가끔 145·406 튐 → 50
    open_tol_cm: float = 5.0        # 가장 먼 값에서 이만큼 안이면 "트임"으로 보고, 트인 구간이 가장 넓은 곳의 가운데로
    bad_cm: float = 1000.0          # 이보다 큰 front_cm은 측정 실패로 버림 (실기기 6553.5 = 65535/10)
    back_s: float = 0.0             # 앞이 막히면(obstacle) 먼저 이만큼 뒤로 걷기. 0이면 안 함
    detour_s: float = 0.0           # 마커로 가다 막혔을 때: 뒤로 → 돌기 → 이만큼 앞으로 (돌아가기). 0이면 안 함
    clear_cm: float | None = None   # 제자리 둘러보기 전 앞이 이보다 가까우면 먼저 뒤로 (벽에 붙어 돌다 부딪힘 방지)
    block_cm: float | None = None   # 다가가다 마커를 놓쳤을 때 앞이 이보다 가까우면 "물체가 가림" → 비켜 가기
    blind_s: float = 0.0            # 거의 정면의 마커를 놓치면 둘러보기 전에 이만큼 그 방향으로 더 걷기. 0이면 안 함
    blind_off: float = 0.15         # "거의 정면": 마지막으로 본 가로 치우침이 이보다 작을 때
    avoid_cm: float | None = None   # 앞으로 걷다 초음파가 이 안을 2번 연속이면 Pi가 먼저 비켜 가기. None이면 ESP32 정지만
    post_detour_scan_s: float = 0.0  # 비켜 간 뒤 마커 쪽으로 이만큼만 둘러보고, 없으면 같은 쪽으로 한 번 더 비켜 가기. 0이면 끔
    detour_tries: int = 2           # 같은 놓침에 비켜 가기 최대 횟수 (그 뒤엔 일반 찾기)
    explore_s: float = 180.0       # 찾기 전체 시간 제한 (둘러보기+걷기 반복). 넘으면 놓침
    coast_s: float = 0.0           # 잠깐 못 봐도 이 시간까지는 직전 명령으로 계속 걷기 (멈췄다 다시 출발하면 흔들려 또 놓침)
    near_done: float = 0.0         # 도착 크기(stop_side_px)의 이 비율 이상에서 놓치면 도착으로 봄. 0이면 끔

    @classmethod
    def from_settings(cls, s, **override) -> ApproachConfig:
        kw = dict(stride_mm=s.nav_stride_mm, align_stride_mm=s.nav_align_stride_mm,
                  angle_step_deg=s.nav_angle_step_deg, coast_s=s.nav_coast_s, align_turn_deg=s.nav_align_turn_deg,
                  turn_gain_deg=s.nav_turn_gain_deg, max_angle_deg=30.0, align_tol=s.nav_align_tol,
                  stop_side_px=s.nav_stop_side_px, stop_cm=s.nav_stop_cm, marker_cm=s.marker_size_cm,
                  focal_px=s.camera_focal_px, lost_s=s.nav_lost_s, find_s=s.nav_find_s,
                  search_turn_deg=s.nav_search_turn_deg, search_s=s.nav_search_s,
                  explore_walk_s=s.nav_explore_walk_s, explore_avoid_s=s.nav_explore_avoid_s,
                  explore_s=s.nav_explore_s, back_s=s.nav_back_s, detour_s=s.nav_detour_s,
                  clear_cm=s.nav_clear_cm, block_cm=s.nav_block_cm, blind_s=s.nav_blind_s,
                  avoid_cm=s.nav_avoid_cm, post_detour_scan_s=s.nav_post_detour_scan_s,
                  near_done=s.nav_near_done)
        kw.update({k: v for k, v in override.items() if v is not None})
        return cls(**kw)


@dataclass(frozen=True)
class NavStep:
    action: Action                  # move: 걷기 / hold: 멈춰서 기다림 / done: 도착 / lost: 놓침
    stride: int = 0
    angle: int = 0
    info: dict = field(default_factory=dict)


class MarkerApproach:
    def __init__(self, cfg: ApproachConfig, target_id: int | None = None, rng_seed: int | None = None) -> None:
        self.cfg = cfg
        self.target_id = target_id
        self._last_seen: float | None = None
        self._start: float | None = None
        self._aligning = False      # 보폭 15(옆으로 치우침) ↔ 40 전환에 여유를 둠 (자주 바뀌면 걸음이 흔들림)
        self._last_move: NavStep | None = None
        self._last_off = -1.0           # 마지막으로 본 마커의 가로 치우침 (찾을 때 그쪽으로 돈다. 처음엔 왼쪽)
        self._explore_start: float | None = None   # 찾기 시작 시각 (마커를 보면 None)
        self._phase: str | None = None              # 찾기 단계: scan(둘러보기) / walk(조금 걷기) / avoid(장애물 피해 돌기)
        self._phase_start = 0.0
        self._phase_s = 0.0                         # face·avoid 단계 길이
        self._turn = 0                              # face·avoid 회전 각도 (부호 = 방향)
        self._scan_turn = 0                         # 둘러보기 회전 각도 (부호 = 방향)
        self._scan_log: list[tuple[float, float]] = []   # 둘러보는 동안 (시각, 앞 거리 cm)
        self._last_cm: float | None = None          # 마지막으로 받은 앞 거리 (화면 진단용)
        self._face_info: dict = {}                  # 트인 쪽을 어떻게 골랐는지 (화면 진단용)
        self._avoid_flip = 1                       # 장애물 피할 때 좌우를 번갈아 (같은 패턴 반복 방지)
        self._rng = random.Random(rng_seed)
        # 짧은 동작 순서 (뒤로·돌기·돌아가기). 찾기 단계·마커 다가가기보다 먼저 실행 (실기기 2026-12-01: 벽에 붙어
        # 제자리 회전하다 부딪힘, 마커로 가다 막히면 40초 넘게 제자리)
        self._man: list[tuple[str, int, int, float]] | None = None   # (이름, 보폭, 각도, 초)
        self._man_i = 0
        self._man_start = 0.0
        self._after_man: str | None = None          # 동작이 끝나면 다시 시작할 찾기 단계
        self._block_for: float | None = None        # "물체가 마커를 가림" 비켜 가기를 한 놓침 (마지막으로 본 시각)
        self._avoided_for: float | None = None      # 비켜 가기를 한 놓침 (그 뒤에는 앞으로 더 걷지 않고 둘러보기)
        self._near_n = 0                            # 초음파가 avoid_cm 안으로 연속 읽힌 횟수
        self._avoid_dir = 0                         # 마지막 비켜 가기 회전 각도 (부호 = 방향)
        self._detour_n = 0                          # 같은 놓침에 비켜 간 횟수
        self._last_stride = 0                       # 직전에 보낸 보폭 (앞으로 걷는 중인지)
        self._last_near = False                     # 마지막으로 본 마커가 도착 직전 크기였는지 (near_done)
        self._last_info: dict = {}                  # 마지막으로 본 마커 정보 (놓침 = 도착일 때 그대로 돌려줌)

    def _set_phase(self, phase: str, now: float) -> None:
        self._phase, self._phase_start = phase, now

    def _start_maneuver(self, steps: list[tuple[str, int, int, float]], now: float, after: str | None) -> None:
        steps = [s for s in steps if s[3] > 0]
        if steps:
            self._man, self._man_i, self._man_start, self._after_man = steps, 0, now, after

    def _maneuver_step(self, now: float) -> NavStep | None:
        while self._man is not None:
            name, stride, angle, dur = self._man[self._man_i]
            if now - self._man_start <= dur:
                return NavStep("move", stride, angle, {"maneuver": name, "front_cm": self._last_cm})
            self._man_i += 1
            self._man_start = now
            if self._man_i >= len(self._man):
                self._man = None
                if self._after_man is not None and self._explore_start is not None:
                    self._set_phase(self._after_man, now)
                    if self._after_man == "scan":
                        self._scan_log = []
        return None

    def start_turn(self, angle: int, seconds: float, now: float) -> None:
        """먼저 제자리에서 angle 방향으로 seconds 동안 돈다 (지켜보기 뒤 마커 쪽으로 되돌기, M5).
        못 찾으면 같은 방향으로 이어서 둘러본다. 도는 중 목표 마커가 보이면 바로 다가가기 (cancel_turn)."""
        if seconds <= 0 or angle == 0:
            return
        sign = 1 if self.cfg.invert_turn else -1
        self._last_off = 1.0 if (sign > 0) == (angle > 0) else -1.0   # 둘러보기 회전이 같은 방향이 되게
        self._start_maneuver([("turnback", 0, int(angle), seconds)], now, None)

    def cancel_turn(self) -> None:
        if self._man is not None and self._man[self._man_i][0] == "turnback":
            self._man = None

    def on_reject(self, err: str | None, now: float) -> None:
        """ESP32 거절 알림. 앞 장애물이면: 뒤로 → 돌기(좌우 번갈아) → (마커로 가던 중이면) 조금 앞으로 돌아가기."""
        if err != "obstacle":
            return
        if self._man is not None and self._man[self._man_i][0] != "detour":
            return                                  # 이미 피하는 중 (돌아가다 또 막히면 다시)
        searching = self._explore_start is not None
        if searching and self._phase != "walk":
            return                                  # 제자리 회전 중엔 막히지 않음 (보폭 0)
        self._start_avoid(now, searching)

    def _start_avoid(self, now: float, searching: bool) -> None:
        """뒤로 → 약 90° 돌기(좌우 번갈아) → 찾는 중이면 다시 걷기 / 마커로 가던 중이면 비켜 가기."""
        cfg = self.cfg
        self._avoided_for = self._last_seen
        self._avoid_flip = -self._avoid_flip
        turn = self._avoid_flip * int(min(cfg.search_turn_deg or 30, cfg.max_angle_deg))
        self._avoid_dir = turn
        if not searching:
            self._detour_n = 1
        steps = [("back", -int(cfg.stride_mm), 0, cfg.back_s), ("avoid", 0, turn, cfg.explore_avoid_s)]
        if not searching:
            steps.append(("detour", int(cfg.stride_mm), 0, cfg.detour_s))
            # 비켜 가려고 돈 만큼 마커는 반대쪽에 있다 → 다시 찾을 때 돌았던 반대쪽으로 둘러본다
            # (실기기 2026-12-01: 마지막으로 본 쪽 = 거의 정면이라 방향이 무작위 → 반대로 돌면 거의 한 바퀴)
            sign = 1 if cfg.invert_turn else -1
            back_turn = -turn                       # 둘러보기 회전이 이 부호가 되도록 _last_off를 맞춘다
            self._last_off = 1.0 if (back_turn > 0) == (sign > 0) else -1.0
        self._start_maneuver(steps, now, "walk" if searching else None)

    def on_ack(self, front_cm: float | None, now: float) -> None:
        """ESP32 nav_move 응답의 앞 초음파 거리. 둘러보는 동안 모아 가장 트인 쪽을 고른다."""
        if front_cm is not None and not (0 < front_cm <= self.cfg.bad_cm):
            front_cm = None                         # 측정 실패 (6553.5 등)
        self._last_cm = front_cm
        lim = self.cfg.avoid_cm
        self._near_n = self._near_n + 1 if (lim is not None and front_cm is not None and front_cm < lim) else 0
        if self._phase == "scan" and self._man is None and front_cm is not None:
            self._scan_log.append((now - self._phase_start, float(front_cm)))

    def _open_offset_s(self) -> float | None:
        """둘러보기 시작부터 '가장 트인 쪽'을 바라본 때까지의 초. 거리 기록이 없으면 None.
        초음파는 약 50cm 너머를 잘 못 봐서(실기기: 트인 쪽도 51~52) 가장 큰 값 하나가 아니라,
        가장 큰 값 근처(open_tol_cm)가 가장 길게 이어진 구간의 가운데를 고른다."""
        log = self._scan_log
        if not log:
            return None
        cap = self.cfg.open_cap_cm
        vals = [min(cm, cap) for _, cm in log]
        # 이웃 3개 중앙값 (초음파가 한 번 튄 값으로 고르지 않게)
        smooth = [sorted(vals[max(0, i - 1):i + 2])[len(vals[max(0, i - 1):i + 2]) // 2] for i in range(len(vals))]
        thr = max(smooth) - self.cfg.open_tol_cm
        best_run, run = (0, 0), None
        for i, v in enumerate(smooth + [float("-inf")]):
            if v >= thr and run is None:
                run = i
            elif v < thr and run is not None:
                if i - run > best_run[1] - best_run[0]:
                    best_run = (run, i)
                run = None
        mid = (best_run[0] + best_run[1] - 1) // 2
        return log[mid][0]

    def _start_scan(self, now: float) -> None:
        cfg = self.cfg
        sign = 1 if cfg.invert_turn else -1
        self._scan_turn = int((sign if self._last_off > 0 else -sign) * min(cfg.search_turn_deg, cfg.max_angle_deg))
        self._scan_log = []
        self._set_phase("scan", now)
        if cfg.clear_cm is not None and self._last_cm is not None and self._last_cm < cfg.clear_cm:
            # 벽에 붙어서 제자리 회전하면 돌면서 밀려 부딪힘 → 먼저 뒤로
            self._start_maneuver([("back", -int(cfg.stride_mm), 0, cfg.back_s)], now, "scan")

    def _start_face(self, now: float) -> None:
        """한 바퀴 둘러본 뒤 가장 트인 쪽으로 돌아선다 (짧은 쪽으로). 거리를 모르면 무작위 방향."""
        cfg = self.cfg
        off = self._open_offset_s()
        log = self._scan_log
        if off is None:
            off = self._rng.uniform(0.2, 0.8) * cfg.search_s
            self._face_info = {"open": "무작위 (거리 못 받음 → ESP32 controllers 업로드 확인)"}
        else:
            cms = [cm for _, cm in log]
            best = min(max(cm for t, cm in log if t == off), cfg.open_cap_cm)
            self._face_info = {"open_at_s": round(off, 1), "open_cm": best, "n": len(cms),
                               "min_cm": round(min(cms)), "max_cm": round(max(cms))}
        if off <= cfg.search_s / 2:
            self._turn, self._phase_s = self._scan_turn, off           # 둘러본 방향 그대로 더 돌기
        else:
            self._turn, self._phase_s = -self._scan_turn, cfg.search_s - off   # 반대로 돌아가기
        self._set_phase("face", now)

    def _pick(self, markers: list[MarkerObs]) -> MarkerObs | None:
        cand = [m for m in markers if self.target_id is None or m.marker_id == self.target_id]
        return max(cand, key=lambda m: m.side_px) if cand else None

    def _is_near(self, m: MarkerObs) -> bool:
        """도착 직전 크기인지 (도착 기준의 near_done 비율 이상)."""
        cfg = self.cfg
        if not cfg.near_done:
            return False
        dist = estimate_distance_cm(m, cfg.marker_cm, cfg.focal_px) if cfg.stop_cm is not None else None
        if dist is not None:
            return dist * cfg.near_done <= cfg.stop_cm
        return m.side_px >= cfg.near_done * cfg.stop_side_px

    def step(self, markers: list[MarkerObs], now: float) -> NavStep:
        if self._start is None:
            self._start = now
        # 앞으로 걷는 중 초음파가 avoid_cm 안을 2번 연속 → ESP32 정지(25cm)를 기다리지 않고 먼저 비켜 간다
        # (A 요청 2026-12-01: 50cm 밖 물체도 걸어가다 30cm가 되면 비켜 가기). ESP32 25cm 정지는 안전장치로 그대로.
        if (self.cfg.avoid_cm is not None and self._near_n >= 2 and self._last_stride > 0
                and (self._man is None or self._man[self._man_i][0] == "detour")):
            self._near_n = 0
            m = self._pick(markers) if self._man is None else None
            if m is not None and self._is_near(m) and abs(m.cx - 0.5) < self.cfg.blind_off:
                # 도착 직전 크기의 마커가 정면 → 초음파가 본 건 마커가 붙은 벽. 비켜 가지 말고 도착 (2026-12-02 A)
                self._last_move, self._last_stride = None, 0
                return NavStep("done", info={"id": m.marker_id, "cx": round(m.cx, 3),
                                             "side_px": round(m.side_px, 1), "front_cm": self._last_cm,
                                             "near_wall": True})
            searching = self._explore_start is not None and self._phase == "walk"
            if self._explore_start is None or searching:
                self._start_avoid(now, searching)
        s = self._step(markers, now)
        self._last_stride = s.stride if s.action == "move" else 0
        return s

    def _step(self, markers: list[MarkerObs], now: float) -> NavStep:
        cfg = self.cfg
        man = self._maneuver_step(now)          # 뒤로·돌기·돌아가기 중이면 그게 먼저
        if man is not None:
            return man
        m = self._pick(markers)
        if m is None and cfg.search_turn_deg:
            # 찾기 켬: lost_s 동안 못 보면 (처음 시작도 같음) 제자리에서 돌며 찾는다 → 보이면 바로 다가가기로
            since = now - (self._last_seen if self._last_seen is not None else self._start)
            if since <= cfg.lost_s:
                return NavStep("hold", info={"missing_s": round(since, 2)})
            if (self._explore_start is None and self._last_seen is not None and self._last_near
                    and since - cfg.lost_s <= 1.0):             # 놓친 직후만 (비켜 가기 등 다른 동작 뒤에는 아님)
                # 도착 직전 크기에서 놓침 = 이미 마커 앞. 가까우면 걸음 흔들림에 화면 밖으로 잘 나감
                # (실기기 2026-12-02: 178·183·200px에서 놓친 뒤 뒤로·비켜 가기·한 바퀴로 수 분 손해) → 도착
                self._last_near = False
                self._last_move = None
                return NavStep("done", info={**self._last_info, "near_lost": True})
            if (self._explore_start is None and self._last_seen is not None and cfg.block_cm is not None
                    and self._block_for != self._last_seen          # 같은 놓침에는 한 번만 (비켜 간 뒤엔 둘러보기)
                    and self._last_cm is not None and self._last_cm < cfg.block_cm):
                self._block_for = self._last_seen
                # 다가가다 놓쳤는데 바로 앞에 물체 → 물체가 마커를 가린 것. 둘러보면 계속 가려져 한 바퀴를 돈다
                # (실기기 2026-12-01: 28cm에서 가려짐, 25cm 정지 전이라 obstacle 없음) → 비켜 가기
                self._last_cm = None                # 같은 값으로 다시 들어오지 않게
                self._start_avoid(now, searching=False)
                man = self._maneuver_step(now)
                if man is not None:
                    return man
            if (self._explore_start is None and self._last_seen is not None and cfg.blind_s
                    and self._avoided_for != self._last_seen            # 비켜 간 뒤에는 바로 둘러보기
                    and abs(self._last_off) < cfg.blind_off and since - cfg.lost_s <= cfg.blind_s):
                # 거의 정면의 마커로 가다 놓침 → 마커는 아직 앞에 있고 50cm 밖 물체가 가렸을 가능성이 큼 (초음파는
                # 50cm 너머를 못 봄. 실기기 2026-12-01: 둘러보기로 110초 손해). 그 방향으로 조금 더 걷는다:
                # 물체에 닿으면 obstacle → 비켜 가기, 마커가 다시 보이면 다가가기, 시간이 지나면 둘러보기.
                return NavStep("move", int(cfg.stride_mm), 0,
                               {"blind_s": round(since - cfg.lost_s, 1), "front_cm": self._last_cm})
            # 둘러보기(제자리 한 바퀴) → 없으면 조금 걷기 → 다시 둘러보기 … (explore_s까지).
            # 걷는 중 카메라가 흔들려 잘 못 보므로 주로 서서 둘러볼 때 찾는다. 걷다가 장애물이면 돌아서 다른 쪽으로.
            # 가장 트인 쪽: 둘러보는 동안 ESP32가 보낸 앞 거리(front_cm)로 고른다 (on_ack).
            if self._explore_start is None:
                self._explore_start = now
                self._start_scan(now)
            total = now - self._explore_start
            if total > cfg.explore_s:
                return NavStep("lost", info={"seen": self._last_seen is not None, "searched_s": round(total, 1)})
            el = now - self._phase_start
            if (self._phase == "scan" and cfg.post_detour_scan_s and self._last_seen is not None
                    and self._avoided_for == self._last_seen and 0 < self._detour_n < cfg.detour_tries
                    and el > cfg.post_detour_scan_s):
                # 비켜 간 뒤 마커 쪽으로 둘러봐도 안 보임 → 아직 물체 뒤. 한 바퀴 다 돌지 말고 같은 쪽으로 더 비켜 간다
                # (실기기 2026-12-01: 24cm만 비켜 가 계속 가려진 채 한 바퀴 → 일반 찾기로 빙글빙글)
                self._detour_n += 1
                self._explore_start, self._phase = None, None
                self._start_maneuver([("avoid", 0, self._avoid_dir, cfg.explore_avoid_s),
                                      ("detour", int(cfg.stride_mm), 0, cfg.detour_s)], now, None)
                man = self._maneuver_step(now)
                if man is not None:
                    return man
            if self._phase == "scan" and el > cfg.search_s:
                if not cfg.explore_walk_s:
                    return NavStep("lost", info={"seen": self._last_seen is not None, "searched_s": round(total, 1)})
                self._start_face(now)
            elif self._phase == "face" and now - self._phase_start > self._phase_s:
                self._set_phase("walk", now)
            elif self._phase == "walk" and el > cfg.explore_walk_s:
                self._start_scan(now)
                man = self._maneuver_step(now)      # 벽에 가까우면 둘러보기 전에 뒤로
                if man is not None:
                    return man
            info = {"search": self._phase, "search_s": round(total, 1), "front_cm": self._last_cm}
            if self._phase == "face":
                info.update(self._face_info)
            if self._phase == "walk":
                return NavStep("move", int(cfg.stride_mm), 0, info)
            if self._phase == "face":
                return NavStep("move", 0, int(self._turn), info)
            return NavStep("move", 0, int(self._scan_turn), info)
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
        self._explore_start, self._phase = None, None
        self._detour_n = 0
        off = m.cx - 0.5
        self._last_off = off
        dist = (estimate_distance_cm(m, cfg.marker_cm, cfg.focal_px)
                if cfg.stop_cm is not None else None)
        info = {"id": m.marker_id, "cx": round(m.cx, 3), "side_px": round(m.side_px, 1)}
        if dist is not None:
            info["cm"] = round(dist)
        self._last_info = info
        self._last_near = self._is_near(m)
        if self._last_cm is not None:
            info = {**info, "front_cm": self._last_cm}      # 진단: 마커를 보며 다가갈 때 초음파 값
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
