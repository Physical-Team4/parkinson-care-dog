"""대시보드 → 로봇 명령 (db 007 robot_commands). 담당 A (2026-12-02, 팀장 결정으로 리듬 명령도 A가 연결).

- CommandWorker (스레드): nav_poll_s마다 claim_robot_commands로 맡은 종류의 명령을 가져와 종류별 상자(inboxes)에 넣고,
  결과(done/failed)를 기록한다. 네트워크가 늦어도 메인 루프가 막히지 않게 하고, 실패한 기록은 다음 회차에 다시.
  시작할 때 예전 실행에서 sent로 남은 명령을 failed(restarted)로 닫고, 방 이름 목록(키·표시 이름만)을 올린다.
- RhythmController (메인 루프): rhythm_start → ESP32 walk(bpm = 설정 target_bpm, 음성 "출발"과 같은 값),
  rhythm_stop → ESP32 stop (이동도 멈춤 → 이동 취소). ESP32 ack로 done/failed를 정한다 (3초 안에 없으면 timeout).
"""
from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable

from pi.app.services.nav.runner import RobotView
from pi.app.views import serial_messages as sm

log = logging.getLogger(__name__)

NAV_KINDS = ["nav_go", "nav_stop"]
RHYTHM_KINDS = ["rhythm_start", "rhythm_stop"]
# 이 mode면 보행을 시작하지 않는다 (경보·복약 알림·발성 안내·MechDog 충전 중). walking·paused는 이미 보행 중
RHYTHM_BUSY_MODES = ("alarm", "medication", "voice", "charging", "navigating")


def group_of(kind: str) -> str:
    return kind.split("_", 1)[0]          # nav_go → nav, rhythm_start → rhythm


class CommandWorker:
    """robot_commands 주고받기 스레드. 메인 루프는 inboxes만 읽고 finish()만 부른다."""

    def __init__(self, remote, poll_s: float, rooms: list[dict] | None = None,
                 kinds: list[str] | None = None) -> None:
        self.remote = remote
        self.poll_s = poll_s
        self.kinds: list[str] = list(NAV_KINDS if kinds is None else kinds)
        self.inboxes: dict[str, queue.Queue[dict]] = {}
        self._finish: queue.Queue[tuple[int, str, str | None]] = queue.Queue()
        self._rooms = rooms                    # 올릴 방 목록 (성공하면 None)
        self._cleaned = False                  # 예전 sent 정리
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="robot-commands", daemon=True)
        self._warned = 0.0

    @property
    def inbox(self) -> queue.Queue[dict]:
        return self.box("nav")

    def box(self, group: str) -> queue.Queue[dict]:
        return self.inboxes.setdefault(group, queue.Queue())

    def add_kinds(self, kinds: list[str]) -> None:
        """시작 전에만 (맡을 처리기가 있는 종류만 가져온다. 없으면 대시보드 명령이 15초 뒤 만료)."""
        self.kinds += [k for k in kinds if k not in self.kinds]

    def set_rooms(self, rooms: list[dict]) -> None:
        self._rooms = rooms

    def start(self) -> None:
        if self.kinds:
            self._thread.start()

    def finish(self, cmd_id: int, status: str, error: str | None = None) -> None:
        self._finish.put((cmd_id, status, error))

    def step(self) -> None:
        """한 회차 (테스트에서 직접 부름)."""
        try:
            if not self._cleaned and self.kinds:
                self.remote.fail_open_commands(self.kinds, "restarted")
                self._cleaned = True
            if self._rooms is not None:
                self.remote.set_rooms(self._rooms)
                log.info("방 이름 %d개 올림 (지도 구조는 올리지 않음)", len(self._rooms))
                self._rooms = None
            pending: list[tuple[int, str, str | None]] = []
            while True:
                try:
                    pending.append(self._finish.get_nowait())
                except queue.Empty:
                    break
            for i, item in enumerate(pending):
                try:
                    self.remote.finish_command(*item)
                except Exception:
                    for rest in pending[i:]:     # 실패한 것부터 다음 회차에 다시
                        self._finish.put(rest)
                    raise
            if self.kinds:
                for row in self.remote.claim_commands(self.kinds):
                    self.box(group_of(str(row.get("kind", "")))).put(row)
        except Exception as e:  # noqa: BLE001 - 네트워크 실패는 다음 회차에
            now = time.monotonic()
            if now - self._warned > 60:
                log.warning("대시보드 명령 주고받기 실패 (다음 회차에 다시): %s", e)
                self._warned = now

    def _run(self) -> None:
        while not self._stop.is_set():
            self.step()
            self._stop.wait(self.poll_s)

    def stop(self) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=3.0)
        self.step()                             # 마지막 결과(app_stopped 등)를 한 번 더 시도


class RhythmController:
    """대시보드 리듬 보행 시작·정지 (F3). ESP32가 보행·박자·ToF 따라오기를 맡고, Pi는 명령만 전달."""

    def __init__(self, worker: CommandWorker, send: Callable[[bytes], None], next_id: Callable[[], int],
                 bpm: Callable[[], int | None], *, ack_timeout_s: float = 3.0,
                 cancel_nav: Callable[[str], None] | None = None,
                 watching: Callable[[], bool] = lambda: False) -> None:
        self.worker = worker
        self.inbox = worker.box("rhythm")
        self.send = send
        self.next_id = next_id
        self.bpm = bpm
        self.ack_timeout_s = ack_timeout_s
        self.cancel_nav = cancel_nav
        self.watching = watching                # 도착 후 지켜보기(M5) 중인지
        self._waiting: dict[int, tuple[int, float]] = {}   # ESP32 msg id → (명령 id, 보낸 시각)

    @property
    def idle(self) -> bool:
        return not self._waiting and self.inbox.empty()

    def tick(self, now: float, robot: RobotView, nav_active: bool = False) -> None:
        while True:
            try:
                cmd = self.inbox.get_nowait()
            except queue.Empty:
                break
            self._handle(cmd, now, robot, nav_active)
        for mid, (cid, t) in list(self._waiting.items()):
            if now - t > self.ack_timeout_s:
                del self._waiting[mid]
                log.warning("리듬 명령 %s: ESP32 응답 없음", cid)
                self.worker.finish(cid, "failed", "timeout")

    def on_ack(self, msg: dict) -> None:
        item = self._waiting.pop(msg.get("id"), None)
        if item is None:
            return
        ok = msg.get("ok", True)
        self.worker.finish(item[0], "done" if ok else "failed", None if ok else str(msg.get("err") or "rejected")[:40])

    def _handle(self, cmd: dict, now: float, robot: RobotView, nav_active: bool) -> None:
        cid, kind = cmd.get("id"), cmd.get("kind")
        if kind == "rhythm_stop":
            if self.cancel_nav is not None:
                self.cancel_nav("대시보드 보행 정지")   # ESP32 stop은 이동도 멈춤 → Pi도 nav_move를 그만 보냄
            self._send_wait(sm.stop, cid, now)
            log.info("대시보드 → 보행 정지")
            return
        if kind != "rhythm_start":
            self.worker.finish(cid, "failed", "bad_kind")
            return
        block = self.start_block(robot, nav_active)
        bpm = self.bpm()
        if block is None and (bpm is None or not sm.BPM_MIN <= bpm <= sm.BPM_MAX):
            block = "no_bpm"            # 목표 박자를 모름 (ESP32 기본값으로 걷지 않게, 음성과 같은 규칙)
        if block is not None:
            log.warning("대시보드 → 보행 시작 안 함 (%s)", block)
            self.worker.finish(cid, "failed", block)
            return
        if self.watching() and self.cancel_nav is not None:
            # 음성 "출발"과 같게 (D-024): 지켜보기를 끝내고 돌던 회전을 먼저 세운 뒤 보행.
            # 안 그러면 status가 walking으로 바뀔 때까지(약 1초) 지켜보기 회전 명령이 더 나간다 (ESP32가 busy로 거절)
            self.cancel_nav("대시보드 보행 시작")
            self.send(sm.nav_stop())
        self._send_wait(lambda mid: sm.walk(bpm, mid), cid, now)
        log.info("대시보드 → 보행 시작 (bpm %s)", bpm)

    @staticmethod
    def start_block(robot: RobotView, nav_active: bool) -> str | None:
        if not robot.esp32_ok:
            return "esp32"
        if robot.tipped:
            return "tipped"
        if nav_active or robot.mode in RHYTHM_BUSY_MODES:
            return "busy"
        return None

    def _send_wait(self, make: Callable[[int], bytes], cid: int, now: float) -> None:
        mid = self.next_id()
        self._waiting[mid] = (cid, now)
        self.send(make(mid))


def build_rhythm(settings, worker: CommandWorker, send: Callable[[bytes], None], next_id: Callable[[], int],
                 bpm: Callable[[], int | None], cancel_nav: Callable[[str], None] | None,
                 watching: Callable[[], bool] = lambda: False) -> RhythmController | None:
    if not settings.rhythm_commands_enabled:
        log.info("RHYTHM_COMMANDS_ENABLED=false → 대시보드 보행 명령 끔")
        return None
    worker.add_kinds(RHYTHM_KINDS)
    log.info("대시보드 보행 명령 켬 (박자 = 설정 target_bpm)")
    return RhythmController(worker, send, next_id, bpm, cancel_nav=cancel_nav, watching=watching)
