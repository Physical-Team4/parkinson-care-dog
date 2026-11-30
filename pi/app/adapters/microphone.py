"""USB 마이크 adapter (담당: B). Microphone Protocol 구현, sounddevice(PortAudio) 사용.

- 음성은 메모리에서만. 파일 저장·녹음 기능을 넣지 말 것 (CLAUDE.md 안전·개인정보).
- 장치는 설정(MIC_DEVICE: 이름 일부 또는 번호)으로만 고른다. 카드 번호는 바뀔 수 있어 이름을 권장 (docs/setup.md 2-7).
- 증폭(MIC_GAIN)은 인식 경로(speech_16k)에만. 원본(raw)·audio_16k·record()는 증폭하지 않는다 (D-014 제안).
- 장치가 없거나 스트림이 끊기면 예외로 앱을 멈추지 않고 connected=False로 두고, read()에서
  mic_reconnect_interval_s마다 다시 연다. 다시 열면 이전 버퍼와 필터 상태를 버린다.
- PortAudio 콜백 스레드는 원본 블록을 큐에 넣기만 한다. 변환·증폭은 read()를 부른 쪽 스레드에서.

장치 목록 갱신 (PortAudio 재초기화):
- PortAudio는 처음 초기화할 때 만든 장치 목록을 계속 쓴다. USB를 다시 꽂아 카드 번호가 바뀌면
  옛 목록으로는 열 수 없다 (2026-11-29 Pi 실측: 분리 중 옛 목록의 hw:2 열기 → "Cannot get card index for 2").
  그래서 끊긴 뒤·열기 실패 뒤 다시 열기 전에, 우리 스트림을 완전히 닫은 상태에서 PortAudio를 재초기화한다.
- 제약: sounddevice의 **비공개 함수** `_terminate()`·`_initialize()`를 쓴다 (0.5.6 기준). 버전이 바뀌면 없어지거나
  동작이 달라질 수 있다 → 없으면 경고만 하고 옛 목록으로 계속 시도한다. 재초기화 실패도 예외 없이 다음 주기에 다시.
- 제약: Pa_Terminate는 **프로세스 안의 모든 PortAudio 스트림**을 닫는다. 같은 프로세스에서 이 마이크 말고
  PortAudio(sounddevice) 스트림을 쓰는 곳이 생기면 이 방식을 다시 검토해야 한다 (지금은 마이크뿐).

끊김 판단 (mic_stall_timeout_s, 기본 1초):
- Pi 실측에서 USB를 뽑은 뒤 스트림을 닫기 전까지 프로세스 CPU가 코어 하나 100%였다 (닫으면 바로 0%).
  PortAudio ALSA 스레드가 오류를 되풀이하는 것으로 **추정**하며 근본 원인은 확인하지 않았다.
  그래서 입력이 끊기면 빨리(1초) 닫는다.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import replace
from typing import TYPE_CHECKING, Any

import numpy as np

from pi.app.adapters.audio_dsp import SPEECH_SAMPLE_RATE, ChunkBuilder
from pi.app.adapters.base import AudioChunk, MicrophoneError, MicStats

if TYPE_CHECKING:
    from pi.app.config import Settings

log = logging.getLogger(__name__)


def _load_sounddevice() -> Any:
    import sounddevice  # PortAudio 필요. 테스트에서는 가짜를 주입

    return sounddevice


def find_input_device(devices: Any, device: str | int) -> int:
    """MIC_DEVICE → PortAudio 장치 번호. 숫자면 번호, 아니면 이름에 포함(대소문자 무시)된 첫 입력 장치."""
    devs = list(devices)
    if isinstance(device, int) or (isinstance(device, str) and device.strip().isdigit()):
        idx = int(device)
        if 0 <= idx < len(devs) and devs[idx].get("max_input_channels", 0) > 0:
            return idx
        raise MicrophoneError(f"입력 장치 번호 {idx} 없음")
    key = str(device).strip().lower()
    for i, d in enumerate(devs):
        if key in str(d.get("name", "")).lower() and d.get("max_input_channels", 0) > 0:
            return i
    raise MicrophoneError(f"이름에 '{device}'가 들어간 입력 장치 없음")


class UsbMicrophone:
    sample_rate = SPEECH_SAMPLE_RATE

    def __init__(self, device: str | int, *, sample_rate: int | None = None, gain: float = 1.0,
                 block_s: float = 0.1, queue_max_s: float = 2.0, reconnect_interval_s: float = 2.0,
                 stall_timeout_s: float = 1.0, sd: Any | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        if not gain > 0:
            raise ValueError(f"MIC_GAIN은 0보다 커야 함: {gain}")
        if block_s <= 0 or queue_max_s < block_s:
            raise ValueError("mic_block_s > 0, mic_queue_max_s ≥ mic_block_s 이어야 함")
        self.device = device
        self.requested_rate = sample_rate
        self.gain = float(gain)
        self.block_s = block_s
        self.queue_max_s = queue_max_s
        self.reconnect_interval_s = reconnect_interval_s
        self.stall_timeout_s = stall_timeout_s
        self._sd = sd
        self._clock = clock
        self._cond = threading.Condition()
        self._queue: deque[np.ndarray] = deque()
        self._queued_frames = 0
        self._pending_dropped = 0
        self._pending_overflow = False
        self._gen = 0                 # 연결 세대. 이전 스트림의 늦은 콜백은 버린다
        self._stream: Any = None
        self._builder: ChunkBuilder | None = None
        self.raw_rate: int | None = None
        self.device_name: str | None = None
        self._running = False
        self._ever_opened = False
        self._needs_refresh = False   # 끊김·열기 실패 뒤 → 다음 열기 전에 장치 목록 갱신
        self._refresh_warned = False
        self._lost_logged = False
        self._next_retry = 0.0
        self._last_data = 0.0
        self._stats = MicStats()

    @classmethod
    def from_settings(cls, s: Settings, **overrides: Any) -> UsbMicrophone | None:
        """MIC_DEVICE가 비어 있으면 None (마이크 끔, 경고). overrides는 개발 스크립트용 (device, gain 등)."""
        kw: dict[str, Any] = {"device": s.mic_device, "sample_rate": s.mic_sample_rate, "gain": s.mic_gain,
                              "block_s": s.mic_block_s, "queue_max_s": s.mic_queue_max_s,
                              "reconnect_interval_s": s.mic_reconnect_interval_s,
                              "stall_timeout_s": s.mic_stall_timeout_s}
        kw.update({k: v for k, v in overrides.items() if v is not None})
        if kw["device"] in (None, ""):
            log.warning("MIC_DEVICE 미설정 → 마이크 끔 (docs/setup.md 2-7)")
            return None
        return cls(**kw)

    # ── 상태 ──
    @property
    def connected(self) -> bool:
        return self._stream is not None

    def stats(self) -> MicStats:
        with self._cond:
            return replace(self._stats)

    # ── 시작·정지 ──
    def start(self) -> None:
        self._running = True
        if self._stream is None:
            self._try_open()

    def stop(self) -> None:
        self._running = False
        self._close_stream()

    def close(self) -> None:
        self.stop()

    def _try_open(self) -> bool:
        try:
            if self._sd is None:
                self._sd = _load_sounddevice()
            if self._needs_refresh and self._stream is None:
                self._refresh_devices()
            self._open()
            self._needs_refresh = False
            return True
        except Exception as e:  # noqa: BLE001 - 장치 없음, PortAudio 오류 등 → 나중에 다시
            self._stream = None
            self._needs_refresh = True
            with self._cond:
                self._stats.open_failures += 1
            self._next_retry = self._clock() + self.reconnect_interval_s
            if not self._lost_logged:
                log.warning("마이크 열기 실패, %.0f초마다 다시 시도: %s", self.reconnect_interval_s, e)
                self._lost_logged = True
            return False

    def _refresh_devices(self) -> None:
        """PortAudio 재초기화로 장치 목록 갱신. 우리 스트림이 닫힌 상태에서만 부른다. 실패해도 예외 없음."""
        assert self._stream is None, "스트림이 열린 채로 PortAudio를 재초기화하면 안 됨"
        sd = self._sd
        terminate, initialize = getattr(sd, "_terminate", None), getattr(sd, "_initialize", None)
        if terminate is None or initialize is None:
            if not self._refresh_warned:
                log.warning("sounddevice에 _terminate/_initialize 없음 → 장치 목록 갱신 못 함 (카드 번호가 바뀌면 재연결 실패 가능)")
                self._refresh_warned = True
            return
        try:
            terminate()
        except Exception as e:  # noqa: BLE001 - 이미 종료된 상태 등. 초기화는 그래도 시도
            log.debug("PortAudio 종료 오류(무시): %s", e)
        try:
            initialize()
        except Exception as e:  # noqa: BLE001 - 다음 주기에 다시 (그때까지 목록 조회·열기는 실패)
            with self._cond:
                self._stats.refresh_failures += 1
            log.warning("PortAudio 재초기화 실패, 다음 시도 때 다시: %s", e)
            return
        with self._cond:
            self._stats.device_refreshes += 1

    def _open(self) -> None:
        sd = self._sd
        devices = sd.query_devices()
        idx = find_input_device(devices, self.device)
        info = list(devices)[idx]
        rate = int(self.requested_rate or info["default_samplerate"])
        builder = ChunkBuilder(rate, self.gain)       # 샘플레이트·gain 검사 (16kHz 미만이면 ValueError)
        with self._cond:
            self._gen += 1
            gen = self._gen
            self._reset_buffers()
            self.raw_rate = rate          # 콜백의 버퍼 한도 계산에 필요 → 스트림 시작 전에
            self._last_data = self._clock()
        stream = sd.InputStream(device=idx, channels=1, samplerate=rate, dtype="float32",
                                blocksize=max(1, round(rate * self.block_s)),
                                callback=lambda indata, frames, t, status: self._callback(gen, indata, status))
        try:
            stream.start()
        except Exception:
            stream.close()
            raise
        self._builder = builder
        self._stream = stream
        self.device_name = str(info.get("name", idx))
        with self._cond:
            if self._ever_opened:
                self._stats.reconnects += 1
        self._ever_opened = True
        self._lost_logged = False
        log.info("마이크 연결: %s (%dHz, gain %.2f)", self.device_name, rate, self.gain)

    def _close_stream(self) -> None:
        stream, self._stream = self._stream, None
        with self._cond:
            self._gen += 1        # 닫는 중에 들어오는 콜백 무시
            self._reset_buffers()
        if stream is not None:
            for fn in (stream.stop, stream.close):
                try:
                    fn()
                except Exception as e:  # noqa: BLE001 - 이미 빠진 장치
                    log.debug("마이크 스트림 닫기 오류(무시): %s", e)

    def _reset_buffers(self) -> None:
        """_cond 잡은 상태에서. 이전 연결의 버퍼·누락 표시를 버린다 (필터 상태는 새 ChunkBuilder로)."""
        self._queue.clear()
        self._queued_frames = 0
        self._pending_dropped = 0
        self._pending_overflow = False

    def _lost(self, reason: str) -> None:
        log.warning("마이크 끊김 (%s) → %.0f초마다 다시 연결", reason, self.reconnect_interval_s)
        self._lost_logged = True
        self._close_stream()
        self._needs_refresh = True
        self._next_retry = self._clock() + self.reconnect_interval_s

    # ── PortAudio 콜백 (별도 스레드) ──
    def _callback(self, gen: int, indata: Any, status: Any) -> None:
        block = np.array(indata[:, 0] if getattr(indata, "ndim", 1) > 1 else indata,
                         dtype=np.float32, copy=True)
        with self._cond:
            if gen != self._gen:
                return
            if status is not None and getattr(status, "input_overflow", False):
                self._pending_overflow = True
                self._stats.overflow_count += 1
            self._queue.append(block)
            self._queued_frames += block.size
            max_frames = int((self.raw_rate or 0) * self.queue_max_s)
            while self._queued_frames > max_frames and len(self._queue) > 1:
                old = self._queue.popleft()       # 오래된 것부터 버림 (최신 소리 우선)
                self._queued_frames -= old.size
                self._pending_dropped += old.size
                self._stats.queue_dropped_frames += old.size
            self._last_data = self._clock()
            self._cond.notify_all()

    # ── 읽기 ──
    def read(self, timeout_s: float) -> AudioChunk | None:
        if not self._running:
            return None
        if self._stream is None and (self._clock() < self._next_retry or not self._try_open()):
            time.sleep(max(0.0, min(timeout_s, 0.05)))   # 끊긴 동안 호출 쪽이 바쁘게 돌지 않게
            return None
        with self._cond:
            if not self._queue:
                self._cond.wait(timeout_s)
            if self._queue:
                block = self._queue.popleft()
                self._queued_frames -= block.size
                dropped, self._pending_dropped = self._pending_dropped, 0
                overflow, self._pending_overflow = self._pending_overflow, False
                self._stats.chunks += 1
                self._stats.raw_frames += block.size
            else:
                block = None
        if block is None:
            self._check_health()
            return None
        assert self._builder is not None
        return self._builder.build(block, self._clock(), dropped_frames=dropped, overflow=overflow)

    def _check_health(self) -> None:
        stream = self._stream
        if stream is None:
            return
        if not getattr(stream, "active", True):
            self._lost("스트림 멈춤")
        elif self._clock() - self._last_data > self.stall_timeout_s:
            self._lost(f"{self.stall_timeout_s:.0f}초 동안 입력 없음")

    def record(self, seconds: float) -> np.ndarray:
        """seconds만큼 받아 16kHz, 증폭 없음(audio_16k). 받지 못하면 MicrophoneError."""
        if self._running:
            raise RuntimeError("스트리밍 중에는 record()를 쓰지 않는다 (read()의 AudioChunk 사용)")
        need = round(self.sample_rate * seconds)
        parts: list[np.ndarray] = []
        got = 0
        deadline = time.monotonic() + seconds + max(2.0, self.stall_timeout_s)
        self.start()
        try:
            while got < need and time.monotonic() < deadline:
                chunk = self.read(timeout_s=0.2)
                if chunk is None:
                    continue
                if not chunk.continuous and got:
                    parts, got = [], 0          # 끊긴 소리는 이어 붙이지 않고 처음부터
                parts.append(chunk.audio_16k)
                got += chunk.audio_16k.size
        finally:
            self.stop()
        if got < need:
            raise MicrophoneError(f"{seconds}초 중 {got / self.sample_rate:.2f}초만 받음")
        return np.concatenate(parts)[:need]
