"""대시보드 → 로봇 이동 (담당 A, M6). 판단은 services/nav/runner.py, 여기는 주고받기만.

- 명령 통로: db 007 robot_commands. 별도 스레드가 nav_poll_s마다 claim_robot_commands(nav_go·nav_stop)로 가져오고,
  결과(done/failed)를 기록한다 (네트워크가 늦어도 메인 루프·이동이 막히지 않게). 실패한 기록은 다음 회차에 다시.
- 메인 루프 tick(): 가져온 명령 처리 → nav_hz마다 runner.step → ESP32 nav_move(id)/nav_stop.
  ESP32 ack(front_cm·거절 err)는 on_ack()로 받는다 (main이 넘김).
- 마커: 비전 스레드가 같은 카메라 프레임에서 인식 (이동 중에만 켬, vision.nav_markers). 프레임은 저장하지 않는다.
- "길 잃음"(nav_lost) 알람: SyncService 대기열 → 끊겨도 나중에 보냄. 한 번의 이동에 한 번.
- 시작할 때: 지도 방 이름 목록(키·표시 이름만)을 올리고, 예전 실행에서 sent로 남은 이동 명령을 실패(restarted)로 닫는다.
"""
from __future__ import annotations

import dataclasses
import logging
import queue
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pi.app.controllers.command_controller import NAV_KINDS, CommandWorker
from pi.app.services.nav.approach import ApproachConfig
from pi.app.services.nav.home_map import HomeMap
from pi.app.services.nav.runner import BUSY_MODES, NavRunner, RobotView, RunnerStep
from pi.app.services.nav.watch import WatchConfig, WatchRunner
from pi.app.views import serial_messages as sm
from pi.app.views.api_schemas import AlertReport

log = logging.getLogger(__name__)

KINDS = NAV_KINDS


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class NavController:
    def __init__(self, runner: NavRunner, worker: CommandWorker, send: Callable[[bytes], None],
                 next_id: Callable[[], int], submit: Callable[[Any], None], *, hz: float, ttl_ms: int,
                 clock: Callable[[], datetime] = _utcnow, owns_worker: bool = True,
                 watch: WatchRunner | None = None, watch_enabled: Callable[[], bool] = lambda: True) -> None:
        self.runner = runner
        self.watch = watch                      # 도착 뒤 제자리 지켜보기 (M5 줄인 버전). None이면 안 함
        self.watch_enabled = watch_enabled      # 대시보드 설정 (settings.watch_after_arrival)
        self._watch_falls = 0
        self._watch_turning = False
        self.worker = worker
        self.inbox = worker.box("nav")
        self.owns_worker = owns_worker          # False면 main이 worker를 시작·정지 (리듬 명령과 같이 씀)
        self.send = send
        self.next_id = next_id
        self.submit = submit
        self.period = 1.0 / hz
        self.ttl_ms = ttl_ms
        self.clock = clock
        self.cmd_id: int | None = None          # 지금 이동 중인 nav_go 명령
        self._ids: set[int] = set()             # 이번 이동에서 보낸 nav_move id (ack 맞추기)
        self._last_step = 0.0
        self.last: RunnerStep | None = None

    @property
    def active(self) -> bool:
        return self.runner.active

    @property
    def watching(self) -> bool:
        return self.watch is not None and self.watch.active

    @property
    def idle(self) -> bool:
        """이동·지켜보기 중이 아니고 처리할 명령도 없음 → 메인 루프가 로봇 상태를 모으지 않아도 됨."""
        return not self.runner.active and not self.watching and self.inbox.empty()

    def start(self) -> None:
        if self.owns_worker:
            self.worker.start()

    # ── 메인 루프 ──
    def tick(self, now: float, robot: RobotView, markers, fall_alarms: int = 0,
             people_cx: list[float] | None = None) -> None:
        while True:
            try:
                cmd = self.inbox.get_nowait()
            except queue.Empty:
                break
            self._handle(cmd, now, robot, fall_alarms)
        if self.watching and not self.runner.active:
            if now - self._last_step >= self.period:
                self._last_step = now
                self._watch_tick(now, robot, fall_alarms, people_cx or [])
            return
        if not self.runner.active or now - self._last_step < self.period:
            return
        self._last_step = now
        st = self.runner.step(markers or [], now, robot, fall_alarms)
        self.last = st
        if st.action == "move":
            mid = self.next_id()
            self._ids.add(mid)
            self.send(sm.nav_move(st.stride, st.angle, self.ttl_ms, msg_id=mid))
        elif st.action == "done":
            log.info("이동 도착: %s %s", self.runner.goal, st.info)
            self._finish_run("done", None)
            if self.watch is not None and self.watch_enabled():
                self.watch.start(now)               # 도착한 자리에서 제자리로만 돌며 사람 지켜보기 (M5)
                self._watch_falls, self._watch_turning = fall_alarms, False
                log.info("지켜보기 시작 (제자리, 좌우 %.0f° 안)", self.watch.cfg.max_deg)
        elif st.action == "fail":
            log.warning("이동 실패 (%s): %s %s", st.reason, self.runner.goal, st.info)
            if st.alarm:
                self._alarm(st.reason, now, st.info)
            self._finish_run("failed", st.reason)
        # hold(잠깐 못 봄)은 아무것도 보내지 않는다: 직전 명령이 ttl 동안 이어지고 계속 못 보면 ESP32가 스스로 선다

    def on_ack(self, msg: dict, now: float) -> None:
        """ESP32 ack. 이번 이동의 nav_move id일 때만 (front_cm → 트인 쪽·비켜 가기, 거절 err → 뒤로·비켜 가기)."""
        if not self.runner.active or msg.get("id") not in self._ids:
            return
        if "front_cm" in msg:
            self.runner.on_ack(msg["front_cm"], now)
        if not msg.get("ok", True) and msg.get("err"):
            self.runner.on_reject(msg["err"], now)

    def cancel(self, why: str) -> None:
        """다른 경로의 정지 (음성 "멈춰" 등): ESP32는 이미 섰다. Pi가 nav_move를 다시 보내지 않게 이동을 끝낸다."""
        self._stop_watch(f"취소: {why}", send_stop=False)
        if self.runner.active:
            log.info("이동 취소: %s", why)
            self.runner.stop()
            self._finish_run("done", "cancelled")

    def close(self) -> None:
        """앱 종료: 이동 중이면 멈추고 결과를 남긴다."""
        self._stop_watch("앱 종료")
        if self.runner.active:
            self.runner.stop()
            self._finish_run("failed", "app_stopped")
        if self.owns_worker:
            self.worker.stop()

    # ── 명령 처리 ──
    def _handle(self, cmd: dict, now: float, robot: RobotView, fall_alarms: int) -> None:
        cid, kind = cmd.get("id"), cmd.get("kind")
        if kind == "nav_stop":
            self._stop_watch("대시보드 멈춤")
            if self.runner.active:
                log.info("대시보드 이동 멈춤")
                self.runner.stop()
                self._finish_run("done", "cancelled")
            else:
                self.send(sm.nav_stop())
            self.worker.finish(cid, "done", None)
            return
        if kind != "nav_go":
            self.worker.finish(cid, "failed", "bad_kind")
            return
        goal = str(cmd.get("target") or "")
        block = self.runner.start_block(goal, robot)
        if block is not None:
            log.warning("이동 시작 안 함 (%s): %s", block, goal)
            if block in ("no_map", "no_route"):
                self.runner.goal = goal
                self._alarm(block, now, {})
            self.worker.finish(cid, "failed", block)
            return
        turn_back = None
        if self.watching:
            turned = self.watch.stop(now)
            if abs(turned) > 0.3:               # 지켜보며 돈 만큼 반대로 먼저 돌아 마커 쪽을 본다
                turn_back = (-int(self.watch.cfg.turn_deg) if turned > 0 else int(self.watch.cfg.turn_deg),
                             abs(turned))
            self.send(sm.nav_stop())
        self.runner.start(goal, now, fall_alarms, turn_back)
        self.cmd_id, self._ids, self._last_step = cid, set(), float("-inf")   # 첫 단계는 바로
        log.info("이동 시작: %s (명령 %s)", goal, cid)

    # ── 지켜보기 (M5 줄인 버전) ──
    def _watch_tick(self, now: float, robot: RobotView, fall_alarms: int, people_cx: list[float]) -> None:
        if fall_alarms > self._watch_falls:
            self._stop_watch("낙상 알람 → 멈춰서 지켜봄")      # 카메라가 멈춰 있어야 판정이 정확
            return
        if not robot.esp32_ok or robot.tipped or robot.mode in BUSY_MODES:
            self._stop_watch(f"다른 동작·상태 ({robot.mode})")
            return
        ws = self.watch.step(people_cx, now)
        if ws.angle:
            self.send(sm.nav_move(0, ws.angle, self.ttl_ms, msg_id=self.next_id()))
            self._watch_turning = True
        elif self._watch_turning:
            self.send(sm.nav_stop())            # 바로 세운다 (ttl 동안 더 돌면 돈 양 계산이 틀어짐)
            self._watch_turning = False

    def _stop_watch(self, why: str, send_stop: bool = True) -> None:
        if not self.watching:
            return
        self.watch.stop()
        log.info("지켜보기 끝: %s", why)
        if send_stop and self._watch_turning:
            self.send(sm.nav_stop())
        self._watch_turning = False

    def _finish_run(self, status: str, error: str | None) -> None:
        self.send(sm.nav_stop())
        if self.cmd_id is not None:
            self.worker.finish(self.cmd_id, status, error)
        self.cmd_id, self._ids = None, set()

    def _alarm(self, reason: str, now: float, info: dict) -> None:
        detail = self.runner.detail(reason, now)
        detail.update({k: v for k, v in info.items() if k in ("reason", "goal", "last_marker", "searched_s")})
        self.submit(AlertReport("nav_lost", self.clock(), detail=detail).to_op())


def build_nav(settings, remote, submit: Callable[[Any], None], send: Callable[[bytes], None],
              next_id: Callable[[], int], *, local_time: Callable[[], Any] | None = None,
              worker: CommandWorker | None = None,
              watch_enabled: Callable[[], bool] | None = None) -> NavController | None:
    """앱 이동 기능. NAV_APP_ENABLED=false면 None. 지도가 없어도 만든다 (명령에 no_map으로 답하고 알람)."""
    if not settings.nav_app_enabled:
        log.info("NAV_APP_ENABLED=false → 대시보드 이동 명령 끔")
        return None
    from pi.app.services.vision.monitor import _local_time
    home = _load_map(settings.nav_home_map)
    cfg = ApproachConfig.from_settings(settings)
    if not (cfg.marker_cm and cfg.focal_px):
        cfg = dataclasses.replace(cfg, stop_cm=None)   # 거리 추정 불가 → 크기(px)로 도착 (스크립트와 같음)
    # 찾기 제한은 7분 판정보다 길게 (7분 판정이 먼저 실패·알람을 낸다)
    cfg = dataclasses.replace(cfg, explore_s=settings.nav_lost_alert_s + 60)
    runner = NavRunner(cfg, home, lost_alert_s=settings.nav_lost_alert_s, sleep_hours=settings.sleep_hours,
                       pi_low_pct=settings.pi_battery_low_pct, local_time=local_time or _local_time)
    owns = worker is None
    if worker is None:
        worker = CommandWorker(remote, settings.nav_poll_s, kinds=[])
    worker.add_kinds(NAV_KINDS)
    worker.set_rooms(home.room_list() if home else [])
    log.info("대시보드 이동 명령 켬: 방 %s, 길 잃음 %d초", list(home.rooms) if home else "없음 (지도 없음)",
             settings.nav_lost_alert_s)
    watch = WatchRunner(WatchConfig.from_settings(settings)) if settings.nav_watch_enabled else None
    return NavController(runner, worker, send, next_id, submit, hz=settings.nav_hz, ttl_ms=settings.nav_ttl_ms,
                         owns_worker=owns, watch=watch, watch_enabled=watch_enabled or (lambda: True))


def _load_map(path: Path | None) -> HomeMap | None:
    if path is None or not path.is_file():
        log.warning("집 지도 없음 (%s) → 이동 명령은 no_map으로 실패 + 길 잃음 알람", path)
        return None
    try:
        return HomeMap.load(path)
    except Exception:
        log.exception("집 지도를 읽지 못함 (%s) → 이동 명령은 no_map", path)
        return None
