"""Vosk 음성 인식 (담당 B, 음성 Phase 5). Pi에 설치된 vosk 0.3.45 + vosk-model-small-ko-0.22.

- 명령어 목록(grammar)으로 인식 범위를 제한한다. 공식 사용법: `KaldiRecognizer(model, rate, json.dumps(words))`.
- 한국어 small 모델은 `[unk]`를 어휘에 없다며 무시하고, 상관없는 말도 목록 단어로 억지로 맞춘다.
  개발자 안내대로 `<UNK>`를 쓴다 (alphacep/vosk-api Issue 2041, 2026-05). `<UNK>`가 나오면 목록 밖의 말이다.
- 발화(VAD가 자른 구간)마다 recognizer를 새로 만들어 앞 발화의 영향을 받지 않게 한다.
- 모델 파일은 레포에 넣지 않는다 (docs/setup.md 5).
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from types import ModuleType
from typing import Any

import numpy as np

from pi.app.adapters.base import Recognition

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000


class VoskRecognizer:
    def __init__(self, model_path: Path | str, grammar: list[str] | None = None, *,
                 vosk_module: ModuleType | None = None) -> None:
        if vosk_module is None:
            import vosk as vosk_module   # 지연 import
            vosk_module.SetLogLevel(-1)
        path = Path(model_path)
        if not path.is_dir():
            raise FileNotFoundError(f"Vosk 모델 없음: {path} (docs/setup.md 5)")
        self._vosk = vosk_module
        self._model: Any = vosk_module.Model(str(path))
        self._grammar = json.dumps(grammar, ensure_ascii=False) if grammar else None

    def recognize(self, audio: np.ndarray) -> Recognition:
        pcm = (np.clip(np.asarray(audio, dtype=np.float32), -1.0, 1.0) * 32767).astype("<i2").tobytes()
        if self._grammar is not None:
            rec = self._vosk.KaldiRecognizer(self._model, SAMPLE_RATE, self._grammar)
        else:
            rec = self._vosk.KaldiRecognizer(self._model, SAMPLE_RATE)
        rec.SetWords(True)
        rec.AcceptWaveform(pcm)
        res = json.loads(rec.FinalResult())
        words = tuple((w.get("word", ""), float(w.get("conf", 0.0))) for w in res.get("result", []))
        return Recognition(text=res.get("text", "").strip(), words=words)
