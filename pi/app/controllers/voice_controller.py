"""음성 명령 루프 (담당 B, 음성 Phase 7 일부). 마이크 → VAD → STT → 명령 분류 → walk/stop 대기열.

- 별도 스레드에서 돈다. ESP32로 직접 보내지 않고 대기열에 넣기만 한다 → pi/main.py 메인 루프가 `drain()`으로 꺼내
  기존 `esp32.send()`로 보낸다 (시리얼 쓰기·메시지 id는 메인 스레드 하나에서만).
- `VOICE_COMMANDS_ENABLED`(기본 false)일 때만 만든다. 만들 수 없으면(마이크·모델·STT 설정 없음) 경고하고 None → 앱은 계속.
- 음성은 저장하지 않는다 (발화는 메모리에서 인식 후 버림). D-015: 보행 중에도 듣는다 (정지를 요구하지 않음).
"""
from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable
from typing import Any

from pi.app.adapters.base import Microphone, RemoteStore
from pi.app.services.settings_sync import esp32_fields
from pi.app.services.voice.command_actions import VoiceAction, VoiceCommandActions
from pi.app.services.voice.commands import CommandRecognizer
from pi.app.services.voice.vad import SpeechSegmenter

log = logging.getLogger(__name__)


class SettingsBpm:
    """walk에 넣을 목표 박자: Supabase settings.target_bpm (기존 SettingsSync와 같은 변환 esp32_fields).
    조회 실패면 마지막으로 받은 값, 한 번도 못 받았으면 None (→ walk 안 보냄)."""

    def __init__(self, remote: RemoteStore) -> None:
        self.remote = remote
        self.last: int | None = None

    def __call__(self) -> int | None:
        try:
            bpm = esp32_fields(self.remote.fetch_settings()).get("bpm")
            if isinstance(bpm, int) and not isinstance(bpm, bool):
                self.last = bpm
        except Exception as e:  # noqa: BLE001 - 네트워크 실패는 마지막 값으로
            log.warning("목표 박자 조회 실패 → 마지막 값 %s 사용: %s", self.last, e)
        return self.last


class VoiceCommandController:
    def __init__(self, mic: Microphone, segmenter: SpeechSegmenter, commands: CommandRecognizer,
                 actions: VoiceCommandActions, *, read_timeout_s: float = 0.2) -> None:
        self.mic = mic
        self.segmenter = segmenter
        self.commands = commands
        self.actions = actions
        self.read_timeout_s = read_timeout_s
        self._queue: queue.Queue[VoiceAction] = queue.Queue()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.utterances = 0
        self.errors = 0

    def start(self) -> None:
        self.mic.start()
        self._thread = threading.Thread(target=self._run, name="voice-commands", daemon=True)
        self._thread.start()
        log.info("음성 명령 연결 켬: 출발/걷자 → walk, 멈춰/멈춰 주세요 → stop, 잘게 → 취침 선언(취침 시간대만), "
                 "도와줘 → 10초 안 두 번이면 위급 알람(첫 번째는 부저 sos_again), "
                 "약 먹기 완료/약 먹기 완료요 → 복약 확인(복약 대기 중만)")

    def step(self) -> None:
        """마이크 한 덩어리 처리 (스레드 루프 한 번, 테스트에서 직접 부름)."""
        chunk = self.mic.read(timeout_s=self.read_timeout_s)
        if chunk is None:
            return
        for utt in self.segmenter.feed(chunk):
            self.utterances += 1
            result = self.commands.handle(utt)
            if result.event is None:
                continue
            action = self.actions.action_for(result.event)
            if action is not None:
                self._queue.put(action)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.step()
            except Exception:  # noqa: BLE001 - 음성 루프 오류로 앱 전체를 멈추지 않음
                self.errors += 1
                log.exception("음성 명령 루프 오류 (계속)")
                self._stop.wait(0.5)

    def drain(self) -> list[VoiceAction]:
        """지금까지 쌓인 동작 (메인 루프에서 매 회전 부름)."""
        out: list[VoiceAction] = []
        while True:
            try:
                out.append(self._queue.get_nowait())
            except queue.Empty:
                return out

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=3.0)
        try:
            self.mic.close()
        except Exception:  # noqa: BLE001
            log.exception("마이크 닫기 실패")


def build_voice(settings: Any, remote: RemoteStore, *,
                make_parts: Callable[[Any], tuple[Microphone, Any, Any]] | None = None) -> VoiceCommandController | None:
    """VOICE_COMMANDS_ENABLED면 컨트롤러를 만든다. 꺼져 있거나 만들 수 없으면 None (경고, 앱은 계속).
    make_parts(settings) → (마이크, VAD 모델, 인식기): 테스트에서 가짜 주입용. 없으면 실제 adapter."""
    if not settings.voice_commands_enabled:
        log.info("VOICE_COMMANDS_ENABLED=false → 음성 명령 꺼짐 (마이크를 열지 않음)")
        return None
    try:
        mic, model, recognizer = (make_parts or _real_parts)(settings)
    except Exception as e:  # noqa: BLE001
        log.warning("음성 명령을 켤 수 없음 → 꺼진 채로 계속: %s", e)
        return None
    from pi.app.services.voice.vad import VadConfig
    seg = SpeechSegmenter(model, VadConfig.from_settings(settings))
    return VoiceCommandController(mic, seg, CommandRecognizer(recognizer),
                                  VoiceCommandActions(SettingsBpm(remote), sleep_window(settings)))


def sleep_window(settings: Any, local_time: Callable[[], Any] | None = None) -> Callable[[], bool]:
    """"잘게"를 받을 수 있는 때 = 취침 시간대(SLEEP_HOURS) 안. 미설정이면 항상 False (A, 2026-12-02)."""
    from pi.app.services.vision.monitor import _local_time, in_hours
    hours = settings.sleep_hours
    clock = local_time or _local_time
    return lambda: hours is not None and in_hours(clock(), hours)


def _real_parts(settings: Any) -> tuple[Microphone, Any, Any]:
    if settings.mock_hardware:
        raise RuntimeError("mock 모드에서는 실제 마이크를 열지 않음")
    from pi.app.adapters.microphone import UsbMicrophone
    from pi.app.adapters.remote_stt import create_recognizer
    from pi.app.adapters.silero_vad import SileroVadOnnx
    mic = UsbMicrophone.from_settings(settings)
    if mic is None:
        raise RuntimeError("마이크 장치 미설정 (.env MIC_DEVICE)")
    recognizer = create_recognizer(settings)      # STT_BACKEND: remote = PC STT 서버 (권장), local = Pi SenseVoice
    log.info("음성 인식: %s%s", settings.stt_backend,
             f" ({settings.stt_server_url})" if settings.stt_backend == "remote" else "")
    return mic, SileroVadOnnx(settings.vad_model_path), recognizer
