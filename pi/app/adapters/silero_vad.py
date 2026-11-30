"""Silero VAD ONNX 실행 (담당 B, 음성 Phase 4). onnxruntime CPU, torch 없음.

공식 OnnxWrapper(silero-vad v6.2.3 `src/silero_vad/utils_vad.py`)와 같은 방식:
- 16kHz는 512샘플씩. 모델 입력 `input`은 [앞 덩어리 마지막 64샘플(context) + 이번 512샘플] = (1, 576) float32
- `state` (2, 1, 128) float32를 넣고, 출력 `stateN`을 다음 호출에 넣는다
- `sr`은 int64 스칼라 16000
- 처음·reset 뒤에는 state·context 모두 0
입력 범위는 float32 -1~1 (공식 read_audio와 같음). 범위를 넘는 값은 자른다.

모델 파일은 레포에 넣지 않는다. 받는 법: docs/setup.md "Silero VAD 모델".
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import numpy as np

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000
WINDOW = 512
CONTEXT = 64
STATE_SHAPE = (2, 1, 128)


class SileroVadOnnx:
    window = WINDOW
    sample_rate = SAMPLE_RATE

    def __init__(self, model_path: Path | str, *, session: Any = None, threads: int = 1) -> None:
        if session is None:
            import onnxruntime as ort   # 지연 import (설치 안 된 환경에서도 다른 코드는 import 가능)
            path = Path(model_path)
            if not path.is_file():
                raise FileNotFoundError(f"Silero VAD 모델 없음: {path} (docs/setup.md 'Silero VAD 모델')")
            opts = ort.SessionOptions()
            opts.inter_op_num_threads = 1
            opts.intra_op_num_threads = threads
            session = ort.InferenceSession(str(path), sess_options=opts, providers=["CPUExecutionProvider"])
        names = {i.name for i in session.get_inputs()}
        if not {"input", "state", "sr"} <= names:
            raise ValueError(f"Silero VAD v5/v6 입력(input·state·sr)이 아님: {sorted(names)}")
        self._session = session
        self._sr = np.array(SAMPLE_RATE, dtype=np.int64)
        self.reset()

    def reset(self) -> None:
        self._state = np.zeros(STATE_SHAPE, dtype=np.float32)
        self._context = np.zeros((1, CONTEXT), dtype=np.float32)

    def prob(self, frame: np.ndarray) -> float:
        x = np.asarray(frame, dtype=np.float32).reshape(-1)
        if x.size != WINDOW:
            raise ValueError(f"Silero VAD 16kHz 입력은 {WINDOW}샘플 (받은 것 {x.size})")
        x = np.clip(x, -1.0, 1.0)[None, :]
        inp = np.concatenate([self._context, x], axis=1)          # (1, 576)
        out, state = self._session.run(None, {"input": inp, "state": self._state, "sr": self._sr})
        self._state = np.asarray(state, dtype=np.float32)
        self._context = inp[:, -CONTEXT:]
        return float(np.asarray(out).reshape(-1)[0])
