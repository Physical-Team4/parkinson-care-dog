"""원격 음성 인식 (담당 B). Windows PC의 STT 서버에 발화를 보내고 텍스트를 받는다.

- 서버: sherpa-onnx 공식 `sherpa-onnx-offline-websocket-server` + 같은 SenseVoiceSmall 모델, 같은 인식 설정
  (language=ko, use_itn=true, num_threads=2). 실행 방법: pc/stt_server/README.md, docs/setup.md 5.
- 프로토콜 (서버 소스 offline-websocket-server-impl.cc 기준):
  보내기 binary [int32 LE 샘플레이트][int32 LE 바이트 수][float32 LE 샘플] → 받기 JSON 문자열 ("text" 키) → 끝 "Done".
- 실패(연결 안 됨, 타임아웃, 연결 끊김, 응답 형식 오류)하면 빈 텍스트를 돌려준다 → 명령 미실행.
  예외를 밖으로 던지지 않는다. Pi 모델로 바꿔 인식하지 않는다 (메모리 절감을 지키려고).
- 실패한 연결은 버리고 다음 발화 때 다시 연결한다 (자동 재연결).
- sherpa_onnx를 import하지 않는다 (remote에서는 Pi에 SenseVoice를 올리지 않음). 음성은 보내기만 하고 보관하지 않는다.
- websockets (BSD-3-Clause)는 처음 연결할 때 import한다.
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from typing import Any, Callable

import numpy as np

from pi.app.adapters.base import Recognition
from pi.app.adapters.sense_voice import SAMPLE_RATE, normalize

log = logging.getLogger(__name__)

CHUNK_BYTES = 10240   # 공식 Python 클라이언트와 같은 분할 크기
MAX_MESSAGE_BYTES = 1 << 20


@dataclass
class RemoteStats:
    requests: int = 0
    failures: int = 0
    connects: int = 0
    last_error: str = ""
    last_ms: float = 0.0   # 마지막 요청 왕복 시간 (연결 포함)


def _default_connect(url: str, timeout_s: float) -> Any:
    from websockets.sync.client import connect   # 지연 import
    # 발화마다 연결을 맺지 않고 유지하므로 with 없이 직접 연결 (websockets 17 문서의 legacy=True 방식)
    return connect(url, open_timeout=timeout_s, close_timeout=0.5, max_size=MAX_MESSAGE_BYTES,
                   compression=None, legacy=True)


class RemoteSpeechRecognizer:
    def __init__(self, url: str, *, timeout_s: float = 2.0,
                 connect: Callable[[str, float], Any] | None = None) -> None:
        if not url.startswith(("ws://", "wss://")):
            raise ValueError(f"STT_SERVER_URL은 ws:// 또는 wss://로 시작해야 함: {url!r}")
        self.url = url
        self.timeout_s = timeout_s
        self._connect = connect or _default_connect
        self._ws: Any = None
        self.stats = RemoteStats()

    def recognize(self, audio: np.ndarray) -> Recognition:
        samples = np.clip(np.asarray(audio, dtype=np.float32), -1.0, 1.0).astype("<f4")
        payload = (SAMPLE_RATE.to_bytes(4, "little") + (samples.size * 4).to_bytes(4, "little")
                   + samples.tobytes())
        self.stats.requests += 1
        t0 = time.perf_counter()
        try:
            if self._ws is None:
                self._ws = self._connect(self.url, self.timeout_s)
                self.stats.connects += 1
                log.info("STT 서버 연결: %s", self.url)
            for i in range(0, len(payload), CHUNK_BYTES):
                self._ws.send(payload[i:i + CHUNK_BYTES])
            reply = self._ws.recv(timeout=self.timeout_s)
            raw = str(json.loads(reply).get("text", "")).strip()
        except Exception as e:  # noqa: BLE001 - 어떤 실패든 명령 미실행으로 처리
            self.stats.failures += 1
            self.stats.last_error = f"{type(e).__name__}: {e}"
            self.stats.last_ms = (time.perf_counter() - t0) * 1000
            log.warning("원격 STT 실패 (명령 미실행, 다음 발화 때 다시 연결): %s", self.stats.last_error)
            self._drop()
            return Recognition(text="")
        self.stats.last_ms = (time.perf_counter() - t0) * 1000
        log.debug("원격 STT %.0fms: %r", self.stats.last_ms, raw)
        return Recognition(text=normalize(raw))

    def _drop(self) -> None:
        ws, self._ws = self._ws, None
        if ws is not None:
            try:
                ws.close()
            except Exception:  # noqa: BLE001
                pass

    def close(self) -> None:
        if self._ws is not None:
            try:
                self._ws.send("Done")
            except Exception:  # noqa: BLE001
                pass
        self._drop()


def create_recognizer(settings: Any) -> Any:
    """STT_BACKEND에 따라 인식기를 만든다. local(기본) = Pi SenseVoice, remote = PC STT 서버.

    local은 FileNotFoundError·ImportError를, remote는 주소가 없거나 잘못되면 ValueError를 낸다.
    """
    backend = settings.stt_backend
    if backend == "remote":
        if not settings.stt_server_url:
            raise ValueError("STT_BACKEND=remote인데 STT_SERVER_URL이 비어 있음 (docs/setup.md 5)")
        return RemoteSpeechRecognizer(settings.stt_server_url, timeout_s=settings.stt_timeout_s)
    if backend == "local":
        from pi.app.adapters.sense_voice import SenseVoiceRecognizer
        return SenseVoiceRecognizer(settings.sense_voice_model_dir)
    raise ValueError(f"STT_BACKEND는 local 또는 remote: {backend!r}")
