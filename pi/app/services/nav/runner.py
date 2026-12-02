"""앱에서 한 번의 이동(대시보드 "방으로 보내기")을 맡는다 (담당 A, M6). 판단만, 하드웨어·네트워크 없음.

docs/proposals/2026-12-02-m6-nav-app.md (팀 합의 2026-12-02):
- 시작 전 확인: ESP32 연결, 넘어짐, 다른 동작 중(보행·경보·복약·발성 안내·충전), Pi 배터리 부족, 취침 시간대,
  지도·목적지 → 안 되면 이유(err)를 돌려준다. 지도·목적지 문제는 "길 잃음" 알람도 낸다.
- 이동 중: RouteNavigator(M4)를 그대로 돌린다. 경로 지도에 있는 마커를 lost_alert_s(7분) 동안 하나도 못 보면 실패 + 알람.
- 이동 중 취소: 다른 동작 시작(mode), 넘어짐, ESP32 끊김 3초, 낙상 알람(F6) → 멈춤 (알람 없음, 명령 결과에만 남김).
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import time

from pi.app.adapters.base import MarkerObs
from pi.app.services.nav.approach import ApproachConfig
from pi.app.services.nav.home_map import HomeMap
from pi.app.services.nav.route import RouteNavigator
from pi.app.services.vision.monitor import in_hours

# 이 mode면 시작하지 않고, 이동 중이면 멈춘다 (리듬 보행·경보·복약 알림·발성 안내·MechDog 충전 중)
BUSY_MODES = ("walking", "alarm", "medication", "voice", "charging")
ALARM_REASONS = ("lost", "no_route", "no_map")   # 이 이유로 실패하면 "길 잃음" 알람 (로봇 문제를 보호자에게)


@dataclass(frozen=True)
class RobotView:
    """이번 판단에 쓰는 로봇 상태 (main 루프가 RobotController·X1200에서 모아 넘긴다)."""
    esp32_ok: bool
    mode: str | None = None
    tipped: bool | None = None
    pi_battery_pct: float | None = None
    pi_charging: bool | None = None
    camera_ok: bool = True         # 비전(카메라·마커 인식)이 돌고 있는지


@dataclass(frozen=True)
class RunnerStep:
    action: str                    # move / hold / done / fail
    stride: int = 0
    angle: int = 0
    reason: str | None = None      # fail 이유 (lost / no_route / fall_alarm / interrupted / tipped / esp32)
    info: dict = field(default_factory=dict)

    @property
    def alarm(self) -> bool:
        return self.action == "fail" and self.reason in ALARM_REASONS


class NavRunner:
    def __init__(self, cfg: ApproachConfig, home: HomeMap | None, *, lost_alert_s: float,
                 sleep_hours: tuple[time, time] | None, pi_low_pct: float,
                 local_time: Callable[[], time], esp32_grace_s: float = 3.0) -> None:
        self.cfg = cfg
        self.home = home
        self.lost_alert_s = lost_alert_s
        self.sleep_hours = sleep_hours
        self.pi_low_pct = pi_low_pct
        self.local_time = local_time
        self.esp32_grace_s = esp32_grace_s
        self.goal: str | None = None
        self.route: RouteNavigator | None = None
        self._last_seen = 0.0          # 지도 마커를 마지막으로 본 시각 (7분 판정)
        self._last_marker: int | None = None
        self._start = 0.0
        self._esp32_lost_at: float | None = None
        self._falls0 = 0

    @property
    def active(self) -> bool:
        return self.route is not None

    # ── 시작 ──
    def start_block(self, goal: str, robot: RobotView) -> str | None:
        """시작할 수 없는 이유 (없으면 None). 지도·목적지 문제는 no_map·no_route (→ 알람)."""
        if self.active:
            return "busy"
        if self.home is None:              # 설정 문제는 로봇 상태보다 먼저 알린다 (알람)
            return "no_map"
        if goal not in self.home.rooms:
            return "no_route"
        if not robot.esp32_ok:
            return "esp32"
        if not robot.camera_ok:
            return "camera"
        if robot.tipped:
            return "tipped"
        if robot.mode in BUSY_MODES:
            return "busy"
        if (robot.pi_battery_pct is not None and robot.pi_battery_pct < self.pi_low_pct
                and robot.pi_charging is not True):
            return "pi_low"
        if self.sleep_hours is not None and in_hours(self.local_time(), self.sleep_hours):
            return "sleep_hours"           # 밤 이동 안 함 (어두우면 마커·장애물 인식이 약함, A 확정 2026-12-02)
        return None

    def start(self, goal: str, now: float, fall_alarms: int = 0, turn_back: tuple[int, float] | None = None) -> None:
        """turn_back=(각도, 초): 지켜보기(M5)로 돈 만큼 먼저 되돌아 마커 쪽을 본 뒤 찾기 (마커가 보이면 바로 멈춤)."""
        self.goal = goal
        self.route = RouteNavigator(self.cfg, self.home, goal)
        if turn_back is not None:
            self.route.start_turn(turn_back[0], turn_back[1], now)
        self._start = self._last_seen = now
        self._last_marker = None
        self._esp32_lost_at = None
        self._falls0 = fall_alarms

    def stop(self) -> None:
        self.route = None

    def detail(self, reason: str, now: float) -> dict:
        """알람 detail: 이유·목적지·마지막으로 본 마커·찾은 시간만 (영상·좌표·지도 구조 없음)."""
        return {"reason": "not_found" if reason == "lost" else reason, "goal": self.goal,
                "last_marker": self._last_marker, "searched_s": round(now - self._last_seen if self.active else 0.0)}

    # ── 이동 중 (nav_hz마다) ──
    def step(self, markers: list[MarkerObs], now: float, robot: RobotView, fall_alarms: int = 0) -> RunnerStep:
        if self.route is None:
            return RunnerStep("hold")
        cancel = self._cancel_reason(now, robot, fall_alarms)
        if cancel is not None:
            return self._end(RunnerStep("fail", reason=cancel))
        known = [m for m in markers if m.marker_id in self.home.markers]
        if known:
            self.route.cancel_turn()        # 되돌다 지도 마커가 보이면 바로 그 마커로
            self._last_seen = now
            self._last_marker = max(known, key=lambda m: m.side_px).marker_id
        elif now - self._last_seen >= self.lost_alert_s:
            return self._end(RunnerStep("fail", reason="lost", info=self.detail("lost", now)))
        st = self.route.step(markers, now)
        if st.action == "done":
            return self._end(RunnerStep("done", info=st.info))
        if st.action == "lost":
            reason = "no_route" if "no_route_from" in st.info else "lost"
            return self._end(RunnerStep("fail", reason=reason, info=self.detail(reason, now)))
        if st.action == "move":
            return RunnerStep("move", st.stride, st.angle, info=st.info)
        return RunnerStep("hold", info=st.info)

    def on_ack(self, front_cm, now: float) -> None:
        if self.route is not None:
            self.route.on_ack(front_cm, now)

    def on_reject(self, err: str, now: float) -> None:
        if self.route is not None:
            self.route.on_reject(err, now)

    def _cancel_reason(self, now: float, robot: RobotView, fall_alarms: int) -> str | None:
        if fall_alarms > self._falls0:
            return "fall_alarm"             # 낙상 의심 → 즉시 정지 (카메라가 멈춰야 판정 정확, 사람 옆에서 걷지 않게)
        if robot.tipped:
            return "tipped"
        if not robot.camera_ok:
            return "camera"
        if robot.esp32_ok:
            self._esp32_lost_at = None
        else:
            self._esp32_lost_at = self._esp32_lost_at if self._esp32_lost_at is not None else now
            if now - self._esp32_lost_at >= self.esp32_grace_s:
                return "esp32"
        if robot.mode in BUSY_MODES:
            return "interrupted"            # 경보·복약 알림·보행 등이 시작됨 → 그쪽이 우선
        return None

    def _end(self, step: RunnerStep) -> RunnerStep:
        self.route = None
        return step
