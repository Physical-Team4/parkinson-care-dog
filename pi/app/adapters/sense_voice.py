"""SenseVoiceSmall 음성 인식 (담당 B, 음성 Phase 5). sherpa-onnx 2.0.1 (Apache-2.0)의 OfflineRecognizer.

- 모델: sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17 (FunAudioLLM/SenseVoice를 변환한 것,
  가중치는 FunASR Model License — 출처·모델 이름 표기). 받는 법·SHA256: docs/setup.md 5.
  같은 이름의 `...-int8-2025-09-09`는 광둥어로 미세조정한 다른 모델이라 쓰지 않는다.
- VAD가 자른 발화를 통째로 인식한다 (비스트리밍). 언어는 한국어로 고정 (language="ko").
- 결과 끝에 문장부호가 붙어("출발.") 단어 비교가 안 되므로, 문장부호만 공백으로 바꿔 넘긴다.
  명령 판정 기준(단어 정확 일치)은 services/voice/commands.py 그대로.
- Vosk 한국어 small 모델은 이 장비 근접 발화에서 0/10이라 쓰지 않는다 (docs/decisions.md D-017).
"""
from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

import numpy as np

from pi.app.adapters.base import Recognition

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000
MODEL_FILE = "model.int8.onnx"
TOKENS_FILE = "tokens.txt"
_PUNCT = re.compile(r"[^\w\s]")


def normalize(text: str) -> str:
    """문장부호를 공백으로 바꾸고 공백을 하나로."""
    return " ".join(_PUNCT.sub(" ", text).split())


class SenseVoiceRecognizer:
    def __init__(self, model_dir: Path | str, *, language: str = "ko", num_threads: int = 2,
                 recognizer: Any = None) -> None:
        if recognizer is None:
            d = Path(model_dir)
            if not (d / MODEL_FILE).is_file() or not (d / TOKENS_FILE).is_file():
                raise FileNotFoundError(f"SenseVoice 모델 없음: {d} (docs/setup.md 5)")
            import sherpa_onnx   # 지연 import
            recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
                model=str(d / MODEL_FILE), tokens=str(d / TOKENS_FILE), language=language,
                use_itn=True, num_threads=num_threads)
        self._rec = recognizer

    def recognize(self, audio: np.ndarray) -> Recognition:
        stream = self._rec.create_stream()
        stream.accept_waveform(SAMPLE_RATE, np.clip(np.asarray(audio, dtype=np.float32), -1.0, 1.0))
        self._rec.decode_stream(stream)
        raw = stream.result.text.strip()
        log.debug("SenseVoice: %r", raw)
        return Recognition(text=normalize(raw))
