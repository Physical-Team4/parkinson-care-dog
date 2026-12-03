"""F4 발성 훈련 음성 안내를 앱에 연결 (A, 2026-12-02. 안내 순서 서비스는 D의 services/voice/f4_guide.py 그대로).

- 시작·멈춤: 대시보드 → robot_commands voice_guide_start / voice_guide_stop (리듬 보행과 같은 통로, CommandWorker).
  시작 명령은 첫 안내 sound의 ESP32 ack로 결과를 정한다 (리듬 보행 명령과 같은 방식, 안내 전체는 몇 분 걸림):
  ack ok → done, 거절 → failed + ESP32 err (예: "no mp3" = MP3 모듈 인식 안 됨, 안내도 멈춤),
  ack_timeout_s(3초) 안에 ack 없음 → failed timeout (안내 멈춤).
  ack 전에 안내가 멈추면 (음성 "멈춰"·대시보드 멈춤·다른 동작 시작) → failed stopped, ESP32 끊김이면 failed esp32.
  ESP32에 보내기 전에 시작할 수 없으면 바로 failed + 이유:
  no_sound(MP3 트랙 번호 설정 없음) / esp32 / busy(다른 동작 중·이동 중·이미 안내 중).
- 안내 중에는 로봇 mode를 "voice"로 보고한다 (ESP32는 F4를 모름): 대시보드 "발성 훈련 안내 중" 표시,
  이동·리듬·지켜보기는 voice를 다른 동작으로 보고 시작하지 않는다 (RobotController.mode_override).
- 안내 음성이 로봇 마이크로 다시 들어가 음성 명령으로 잘못 인식되지 않게 mic_guard()가 True인 동안 발화를 버린다
  (main이 음성 명령 인식기의 guard로 넘긴다).
- 안내 중 보행·경보·복약 알림이 시작되면 (ESP32 mode) 안내를 멈춘다. 측정·기록 없음 (D-016).
"""
from __future__ import annotations

import logging
import queue
import time
from collections.abc import Callable

from pi.app.controllers.command_controller import CommandWorker
from pi.app.services.voice.f4_guide import F4GuideConfig, F4GuideSession

log = logging.getLogger(__name__)

VOICE_GUIDE_KINDS = ["voice_guide_start", "voice_guide_stop"]
CALM_MODES = ("idle", "charging")          # 이 mode에서만 안내 (MP3를 박자음과 같이 쓰므로)


class VoiceGuideController:
    def __init__(self, worker: CommandWorker, session: F4GuideSession,
                 clock: Callable[[], float] = time.monotonic, ack_timeout_s: float = 3.0) -> None:
        self.worker = worker
        self.inbox = worker.box("voice")
        self.session = session
        self.clock = clock
        self.ack_timeout_s = ack_timeout_s
        self._starting: tuple[int, int, float] | None = None   # (명령 id, 첫 sound msg id, 보낸 시각): ack 기다림

    @property
    def active(self) -> bool:
        return self.session.active

    @property
    def idle(self) -> bool:
        return not self.session.active and self._starting is None and self.inbox.empty()

    def mode_override(self) -> str | None:
        """안내 중이면 "voice" (status·이동·리듬 판단에 쓰임)."""
        return "voice" if self.session.active else None

    def mic_guard(self) -> bool:
        return self.session.mic_guard_active(self.clock())

    def tick(self, now: float, esp32_ok: bool, raw_mode: str | None, busy: bool = False) -> None:
        """raw_mode: ESP32가 보고한 mode (덮어쓰기 전). busy: 이동·지켜보기 중."""
        while True:
            try:
                cmd = self.inbox.get_nowait()
            except queue.Empty:
                break
            self._handle(cmd, now, esp32_ok, raw_mode, busy)
        if self.session.active:
            if not esp32_ok:
                self.session.stop("ESP32 응답 없음")
            elif raw_mode not in CALM_MODES:
                self.session.stop(f"다른 동작 시작 ({raw_mode})")
            else:
                self.session.tick(now)
        self._check_start(now, esp32_ok)

    def _check_start(self, now: float, esp32_ok: bool) -> None:
        """첫 안내 ack를 기다리는 시작 명령: 그 사이 안내가 멈췄거나 응답이 늦으면 failed."""
        if self._starting is None:
            return
        if not self.session.active:    # 기다리는 중 멈춤 → 늦게 온 ack ok로 done이 되지 않게
            self._finish_start("failed", "esp32" if not esp32_ok else "stopped",
                               f"첫 안내 응답 전에 안내 멈춤 ({self.session.reason})")
        elif now - self._starting[2] > self.ack_timeout_s:
            self.session.stop("첫 안내 응답 없음 (timeout)")
            self._finish_start("failed", "timeout", f"첫 안내에 ESP32 응답 없음 ({self.ack_timeout_s:.0f}초)")

    def _finish_start(self, status: str, err: str | None, why: str) -> None:
        cid = self._starting[0]
        self._starting = None
        if status == "done":
            log.info("F4 안내 시작 확인 (%s)", why)
        else:
            log.warning("F4 안내 시작 실패: %s", why)
        self.worker.finish(cid, status, err)

    def on_ack(self, msg: dict) -> None:
        self.session.handle_ack(msg)                       # 거절이면 안내를 멈춘다
        if self._starting is None or msg.get("id") != self._starting[1]:
            return
        if not msg.get("ok", True):
            err = str(msg.get("err") or "rejected")[:40]
            self._finish_start("failed", err, f"로봇이 첫 안내 거절 ({err})")
        elif not self.session.active:  # ack 전에 stop()으로 멈춤 (음성 "멈춰" 등)
            self._finish_start("failed", "stopped", f"첫 안내 응답 전에 안내 멈춤 ({self.session.reason})")
        else:
            self._finish_start("done", None, "첫 안내 재생")

    def stop(self, why: str) -> None:
        self.session.stop(why)

    def _handle(self, cmd: dict, now: float, esp32_ok: bool, raw_mode: str | None, busy: bool) -> None:
        cid, kind = cmd.get("id"), cmd.get("kind")
        if kind == "voice_guide_stop":
            self.session.stop("대시보드 멈춤")
            self.worker.finish(cid, "done", None)
            return
        if kind != "voice_guide_start":
            self.worker.finish(cid, "failed", "bad_kind")
            return
        if busy or self.session.active or self._starting is not None:
            self.worker.finish(cid, "failed", "busy")
            return
        why = self.session.start(now, raw_mode, esp32_ok)
        if why is None:
            mid = self.session.first_sound_id
            log.info("대시보드 → F4 발성 안내 시작 (첫 안내 ESP32 응답 기다림)")
            if mid is None:                                 # 계획상 없지만 보낸 소리가 없으면 기다릴 ack도 없다
                self.worker.finish(cid, "done", None)
            else:
                self._starting = (cid, mid, now)
            return
        err = ("no_sound" if why.startswith("설정 없음") else "esp32" if why.startswith("ESP32") else "busy")
        log.warning("대시보드 → F4 안내 시작 안 함 (%s): %s", err, why)
        self.worker.finish(cid, "failed", err)


def build_voice_guide(settings, worker: CommandWorker, send: Callable[[bytes], None],
                      next_id: Callable[[], int]) -> VoiceGuideController | None:
    if not settings.voice_guide_commands_enabled:
        log.info("VOICE_GUIDE_COMMANDS_ENABLED=false → 대시보드 발성 안내 끔")
        return None
    cfg = F4GuideConfig.from_settings(settings)
    missing = cfg.missing()
    worker.add_kinds(VOICE_GUIDE_KINDS)
    log.info("대시보드 발성 안내 켬%s", f" (MP3 번호 없음 → 시작하면 no_sound: {', '.join(missing)})" if missing else "")
    return VoiceGuideController(worker, F4GuideSession(cfg, send, next_id))
