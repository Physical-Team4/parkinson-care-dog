"""방에 도착한 뒤 제자리에서 사람 지켜보기 (담당 A, M5 줄인 버전, 2026-12-02). 판단만, 하드웨어 없음.

- 걷지 않는다. 제자리 회전만 (보폭 0). 사람에게 다가가지 않음 → 파킨슨 환자가 로봇에 걸려 넘어질 일이 없게.
- 사람이 보이면 화면 가운데에 오도록 돈다. 안 보이면 마커 방향 기준 좌우 max_deg(90°)까지 한 번 둘러보고 가운데로
  돌아와 멈춘다 (rescan_s마다 다시). 회전 범위를 넘지 않아서 다음 길찾기 때 마커가 가까이 있다.
- 돈 양(turned_s, 왼쪽 +)을 기록한다 → 다음 "방으로 보내기" 때 반대로 그만큼 먼저 돌아 마커 쪽을 본다.
- 회전 각도는 시간으로 센다 (deg_per_s, M0·12-02 실측: 한 바퀴 약 47~49초). IMU에 방향(yaw)이 없음.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class WatchConfig:
    turn_deg: int = 30            # 제자리 회전 명령 각도 (길찾기와 같음, move(0, ±30))
    deg_per_s: float = 360 / 47   # 회전 속도 (nav_search_s = 한 바퀴 초)
    max_deg: float = 90.0         # 마커 방향 기준 좌우 최대
    center_tol: float = 0.15      # 사람 가운데가 화면 가운데에서 이만큼(0~0.5) 안이면 멈춤
    lost_s: float = 3.0           # 사람을 이만큼 못 보면 둘러보기
    rescan_s: float = 300.0       # 둘러봐도 없으면 이만큼 뒤에 다시 둘러보기 (계속 돌면 서보 열·배터리)
    invert_turn: bool = False     # 길찾기 설정과 같음

    @classmethod
    def from_settings(cls, s) -> WatchConfig:
        return cls(turn_deg=int(min(s.nav_search_turn_deg or 30, 30)), deg_per_s=360.0 / s.nav_search_s,
                   max_deg=s.nav_watch_max_deg, rescan_s=s.nav_watch_rescan_s)


@dataclass(frozen=True)
class WatchStep:
    angle: int = 0                # 0이면 멈춤 (hold), 아니면 move(0, angle)
    info: str = ""


class WatchRunner:
    def __init__(self, cfg: WatchConfig) -> None:
        self.cfg = cfg
        self.active = False
        self.turned_s = 0.0           # 마커 방향에서 돈 시간 (회전 명령 각도 부호 기준: + = move 각도 +)
        self._dir = 0                 # 지금 보내고 있는 회전 방향 (0 = 멈춤)
        self._last_t = 0.0
        self._last_person = 0.0
        self._next_sweep = 0.0
        self._targets: list[float] = []   # 둘러보기 목표 (돈 시간 기준)

    @property
    def turned_deg(self) -> float:
        return self.turned_s * self.cfg.deg_per_s

    def start(self, now: float) -> None:
        self.active, self.turned_s, self._dir = True, 0.0, 0
        self._last_t = self._last_person = now
        self._next_sweep = now                    # 처음엔 사람이 안 보이면 lost_s 뒤 바로 둘러보기
        self._targets = []

    def stop(self, now: float | None = None) -> float:
        """지켜보기를 끝내고 돈 시간(회전 명령 부호 기준)을 돌려준다 → 반대로 그만큼 돌면 마커 쪽."""
        if now is not None:
            self._account(now)
        self.active, self._dir = False, 0
        return self.turned_s

    def step(self, people_cx: list[float], now: float) -> WatchStep:
        """people_cx: 이번에 보인 사람들의 화면 가로 가운데(0~1). 반환: 이번에 돌 방향."""
        if not self.active:
            return WatchStep()
        self._account(now)
        lim = self.cfg.max_deg / self.cfg.deg_per_s
        if people_cx:
            self._last_person = now
            self._targets = []
            off = max(people_cx, key=lambda c: -abs(c - 0.5)) - 0.5   # 가운데에 가장 가까운 사람
            if abs(off) <= self.cfg.center_tol:
                return self._hold(now, "가운데")
            want = 1 if off < 0 else -1           # 화면 왼쪽 → move 각도 + (왼쪽). 카메라 반대면 뒤집음
            if self.cfg.invert_turn:
                want = -want
            if want * self.turned_s >= lim:
                return self._hold(now, "회전 한계")
            return self._move(want, now, "사람 쪽으로")
        if now - self._last_person < self.cfg.lost_s:
            return self._hold(now, "잠깐 못 봄")
        if not self._targets and now >= self._next_sweep:
            first = 1 if self.turned_s <= 0 else -1       # 덜 돈 쪽부터
            self._targets = [first * lim, -first * lim, 0.0]
        if not self._targets:
            return self._hold(now, "기다림")
        target = self._targets[0]
        dt_per_step = 0.25
        if abs(self.turned_s - target) <= dt_per_step:
            self._targets.pop(0)
            if not self._targets:
                self._next_sweep = now + self.cfg.rescan_s
            return self._hold(now, "둘러보기 지점")
        return self._move(1 if target > self.turned_s else -1, now, "둘러보기")

    def _account(self, now: float) -> None:
        """직전 명령 방향으로 돈 시간을 더한다 (명령은 다음 step까지 이어진다)."""
        self.turned_s += self._dir * max(0.0, now - self._last_t)
        self._last_t = now

    def _move(self, direction: int, now: float, why: str) -> WatchStep:
        self._dir = direction
        return WatchStep(direction * self.cfg.turn_deg, why)

    def _hold(self, now: float, why: str) -> WatchStep:
        self._dir = 0
        return WatchStep(0, why)
