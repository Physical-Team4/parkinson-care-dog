"""하드웨어 없이 개발·테스트할 때 쓰는 가짜 adapter."""
from __future__ import annotations

import logging
import time
from collections import deque
from collections.abc import Callable
from dataclasses import replace
from typing import Any

import numpy as np

from pi.app.adapters.audio_dsp import SPEECH_SAMPLE_RATE, ChunkBuilder, StreamResampler
from pi.app.adapters.base import (
    AudioChunk,
    Detection,
    MarkerObs,
    MicrophoneError,
    MicStats,
    PersonPose,
    Recognition,
    RemoteError,
)
from pi.app.views import serial_messages as sm
from pi.app.views.api_schemas import Op

log = logging.getLogger(__name__)


class MockEsp32Link:
    """connected=False로 USB 분리를 흉내 낸다: send는 dropped로, read는 None."""

    def __init__(self) -> None:
        self.sent: list[bytes] = []
        self.dropped: list[bytes] = []
        self.inbox: deque[dict[str, Any]] = deque()
        self.connected = True

    def send(self, line: bytes) -> None:
        if not self.connected:
            self.dropped.append(line)
            return
        self.sent.append(line)
        msg = sm.decode(line)
        if msg and "id" in msg:
            self.inbox.append({"t": sm.ACK, "id": msg["id"], "ok": True})

    def read_message(self, timeout_s: float) -> dict[str, Any] | None:
        if not self.connected:
            return None
        if not self.inbox and timeout_s > 0:
            # 실제 시리얼처럼 잠깐 기다린다 (최대 5ms). 안 기다리면 mock 메인 루프가 CPU를 독차지해
            # 음성 스레드가 늦어지는 등 시간에 기대는 테스트가 들쭉날쭉해짐 (2026-12-02)
            time.sleep(min(timeout_s, 0.005))
        return self.inbox.popleft() if self.inbox else None

    def close(self) -> None:
        pass


class MockRemote:
    """Supabase 가짜. online=False면 네트워크 끊김처럼 RemoteError(permanent=False)."""

    def __init__(self, online: bool = True) -> None:
        self.online = online
        self.executed: list[Op] = []
        self.status_rows: list[dict] = []
        self.broadcasts: list[tuple[str, str, dict]] = []
        self.settings = {"target_bpm": 96, "target_db": 68, "follow_limit_cm": 150, "watch_after_arrival": True,
                         "medication_times": ["08:00", "12:30", "18:00", "22:00"]}
        self.commands: list[dict] = []
        self.rooms: list[dict] | None = None

    def _check(self) -> None:
        if not self.online:
            raise RemoteError("offline", permanent=False)

    def execute(self, op: Op) -> Any:
        self._check()
        self.executed.append(op)
        log.debug("mock %s %s %s", op.kind, op.target, op.payload)
        return {"alert_id": len(self.executed), "merged": False, "duplicate": False} if op.kind == "rpc" else None

    def insert_status(self, row: dict) -> None:
        self._check()
        self.status_rows.append(row)

    def broadcast(self, topic: str, event: str, payload: dict) -> None:
        self._check()
        self.broadcasts.append((topic, event, payload))

    def fetch_settings(self) -> dict:
        self._check()
        return dict(self.settings)

    # ── 대시보드 명령 (robot_commands 흉내) ──
    def add_command(self, kind: str, target: str | None = None) -> int:
        """테스트용: 대시보드가 명령을 넣은 것처럼."""
        cid = len(self.commands) + 1
        self.commands.append({"id": cid, "kind": kind, "target": target, "status": "pending", "error": None})
        return cid

    def claim_commands(self, kinds: list[str]) -> list[dict]:
        self._check()
        out = [c for c in self.commands if c["status"] == "pending" and c["kind"] in kinds]
        for c in out:
            c["status"] = "sent"
        return [dict(c) for c in out]

    def finish_command(self, cmd_id: int, status: str, error: str | None = None) -> None:
        self._check()
        for c in self.commands:
            if c["id"] == cmd_id:
                c["status"], c["error"] = status, error

    def fail_open_commands(self, kinds: list[str], error: str) -> None:
        self._check()
        for c in self.commands:
            if c["status"] == "sent" and c["kind"] in kinds:
                c["status"], c["error"] = "failed", error

    def set_rooms(self, rooms: list[dict]) -> None:
        self._check()
        self.rooms = [dict(r) for r in rooms]


class MockCamera:
    def __init__(self, width: int = 640, height: int = 480) -> None:
        self.shape = (height, width, 3)
        self.closed = False

    def capture(self) -> np.ndarray:
        return np.zeros(self.shape, dtype=np.uint8)

    def close(self) -> None:
        self.closed = True


class MockPoseEstimator:
    """정해 둔 결과를 차례로 돌려준다 (다 쓰면 마지막 것 반복). 기본은 사람 없음."""

    def __init__(self, results: list[list[PersonPose]] | None = None,
                 input_size: tuple[int, int] = (640, 640)) -> None:
        self.results = results or [[]]
        self.input_size = input_size
        self.calls = 0
        self.closed = False

    def infer(self, frame: np.ndarray) -> list[PersonPose]:
        r = self.results[min(self.calls, len(self.results) - 1)]
        self.calls += 1
        return r

    def close(self) -> None:
        self.closed = True


class MockMarkerDetector:
    """정해 둔 마커 결과를 차례로 돌려준다 (다 쓰면 마지막 것 반복). 기본은 마커 없음."""

    def __init__(self, results: list[list[MarkerObs]] | None = None) -> None:
        self.results = results or [[]]
        self.calls = 0
        self.last_ms = 0.0

    def detect(self, frame: np.ndarray) -> list[MarkerObs]:
        r = self.results[min(self.calls, len(self.results) - 1)]
        self.calls += 1
        return r


class MockObjectDetector:
    """정해 둔 물체 검출 결과를 차례로 돌려준다. 기본은 아무것도 없음."""

    def __init__(self, results: list[list[Detection]] | None = None) -> None:
        self.results = results or [[]]
        self.calls = 0
        self.last_ms = 0.0
        self.closed = False

    def detect(self, frame: np.ndarray) -> list[Detection]:
        r = self.results[min(self.calls, len(self.results) - 1)]
        self.calls += 1
        return r

    def close(self) -> None:
        self.closed = True


class MockMicrophone:
    """합성 신호를 내는 가짜 마이크. 실제 adapter와 같은 ChunkBuilder(변환·증폭)를 거친다.

    signal: 시각 배열(초) → 원본 샘플 함수. 없으면 amplitude·freq_hz 사인파 (+ noise 표준편차의 잡음).
    끊김·버퍼 초과·overflow 흉내: disconnect(), reconnect(), drop_next(frames), overflow_next().
    record()는 예전처럼 매번 0초부터 만든 신호를 16kHz·증폭 없이 돌려준다 (raw_rate=16000이면 예전 값과 같음).
    """
    sample_rate = SPEECH_SAMPLE_RATE

    def __init__(self, amplitude: float = 0.0, *, freq_hz: float = 220.0, raw_rate: int = SPEECH_SAMPLE_RATE,
                 gain: float = 1.0, block_s: float = 0.1, noise: float = 0.0, seed: int = 0,
                 signal: Callable[[np.ndarray], np.ndarray] | None = None) -> None:
        self.amplitude = amplitude
        self.freq_hz = freq_hz
        self.raw_rate = raw_rate
        self.gain = gain
        self.block = max(1, round(raw_rate * block_s))
        self.noise = noise
        self.signal = signal
        self._rng = np.random.default_rng(seed)
        self._builder = ChunkBuilder(raw_rate, gain)
        self._running = False
        self._connected = True
        self._pos = 0              # 다음 원본 샘플 번호 (신호 시각)
        self._drop = 0
        self._overflow = False
        self._stats = MicStats()

    def _generate(self, start: int, n: int) -> np.ndarray:
        t = (start + np.arange(n)) / self.raw_rate
        if self.signal is not None:
            x = np.asarray(self.signal(t), dtype=np.float64)
        else:
            x = self.amplitude * np.sin(2 * np.pi * self.freq_hz * t)
        if self.noise:
            x = x + self._rng.normal(0.0, self.noise, n)
        return np.clip(x, -1.0, 1.0).astype(np.float32)

    @property
    def connected(self) -> bool:
        return self._connected and self._running

    def start(self) -> None:
        self._running = True

    def stop(self) -> None:
        self._running = False

    def close(self) -> None:
        self.stop()

    def stats(self) -> MicStats:
        return replace(self._stats)

    def disconnect(self) -> None:
        self._connected = False

    def reconnect(self) -> None:
        """실제 adapter처럼 이전 필터 상태를 버린다."""
        self._connected = True
        self._builder.reset()
        self._drop, self._overflow = 0, False
        self._stats.reconnects += 1

    def drop_next(self, frames: int) -> None:
        """다음 덩어리 앞의 원본 frames개를 버린 것처럼 (버퍼 초과)."""
        self._drop += frames

    def overflow_next(self) -> None:
        self._overflow = True
        self._stats.overflow_count += 1

    def read(self, timeout_s: float = 0.0) -> AudioChunk | None:
        if not self.connected:
            return None
        if self._drop:
            self._pos += self._drop
            self._stats.queue_dropped_frames += self._drop
        raw = self._generate(self._pos, self.block)
        self._pos += self.block
        chunk = self._builder.build(raw, self._pos / self.raw_rate, dropped_frames=self._drop,
                                    overflow=self._overflow)
        self._drop, self._overflow = 0, False
        self._stats.chunks += 1
        self._stats.raw_frames += raw.size
        return chunk

    def record(self, seconds: float) -> np.ndarray:
        if self._running:
            raise RuntimeError("스트리밍 중에는 record()를 쓰지 않는다")
        if not self._connected:
            raise MicrophoneError("가짜 마이크 끊김")
        n = int(self.sample_rate * seconds)
        raw_n = int(np.ceil(seconds * self.raw_rate)) + self.raw_rate // 10   # 변환 끝부분 여유
        out = StreamResampler(self.raw_rate, self.sample_rate).process(self._generate(0, raw_n))
        return out[:n]


class MockRecognizer:
    """가짜 음성 인식: texts를 순서대로 돌려준다 (없으면 ""). 받은 발화 길이를 기록한다."""

    def __init__(self, texts: list[str] | None = None, conf: float = 1.0) -> None:
        self.texts = deque(texts or [])
        self.conf = conf
        self.calls: list[int] = []

    def recognize(self, audio: np.ndarray) -> Recognition:
        self.calls.append(len(audio))
        text = self.texts.popleft() if self.texts else ""
        return Recognition(text=text, words=tuple((w, self.conf) for w in text.split()))


class MockSpeechProb:
    """가짜 VAD 모델: 512샘플 RMS가 level 이상이면 1.0, 아니면 0.0. probs를 주면 그 순서대로 돌려준다.

    reset 횟수와 받은 frame 수를 기록한다 (끊김 때 초기화 확인용).
    """
    window = 512
    sample_rate = SPEECH_SAMPLE_RATE

    def __init__(self, level: float = 0.01, probs: list[float] | None = None) -> None:
        self.level = level
        self.probs = deque(probs) if probs is not None else None
        self.resets = 0
        self.frames = 0

    def prob(self, frame: np.ndarray) -> float:
        if len(frame) != self.window:
            raise ValueError("frame length")
        self.frames += 1
        if self.probs is not None:
            return self.probs.popleft() if self.probs else 0.0
        return 1.0 if float(np.sqrt(np.mean(np.square(frame, dtype=np.float64)))) >= self.level else 0.0

    def reset(self) -> None:
        self.resets += 1


class MockPowerMonitor:
    """값을 바꿔 가며 배터리 정책을 시험한다. power_ok=None이면 GPIO6 미설정 상태."""

    def __init__(self, pct: float | None = 100.0, power_ok: bool | None = False,
                 temp_c: float | None = 45.0) -> None:
        self.pct = pct
        self.ok = power_ok
        self.temp_c = temp_c

    def battery_pct(self) -> float | None:
        return self.pct

    def power_ok(self) -> bool | None:
        return self.ok

    def charging(self) -> bool | None:
        return self.ok

    def cpu_temp_c(self) -> float | None:
        return self.temp_c


class MockHost:
    def __init__(self) -> None:
        self.poweroff_calls = 0

    def poweroff(self) -> None:
        log.warning("mock poweroff")
        self.poweroff_calls += 1


class MockNotifier:
    def __init__(self) -> None:
        self.messages: list[str] = []

    def send(self, text: str) -> None:
        self.messages.append(text)
