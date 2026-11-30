"""말소리 구간 자르기 (담당 B, 음성 Phase 4). 입력은 Phase 1 마이크의 `AudioChunk.speech_16k`(16kHz, 증폭 적용).

모델(SpeechProbModel, 실제는 Silero)이 window(512샘플 = 32ms)마다 낸 말소리 확률로 발화를 자른다.
공식 VADIterator와 같은 두 기준: threshold 이상이면 시작, 말하는 중에 neg_threshold 미만이 min_silence_s 이어지면 끝.

- min_speech_s보다 짧은 발화는 버린다 (기침·딸깍 소리)
- 발화 앞 pre_roll_s를 붙인다 (첫 소리가 잘리지 않게)
- max_utterance_s가 되면 그 자리에서 자른다
- 소리가 끊기면 (재연결·버퍼 초과·overflow, chunk.continuous=False) 모델 state·context와 발화 버퍼를 모두 버린다.
  끊긴 앞뒤 소리를 이어 붙이지 않기 위해서다. 끊김 때문에 말하던 발화는 내보내지 않는다

발화 음성은 메모리에서만 다음 단계(음성 명령 인식·화자 인식, Phase 5·6)로 넘기고 저장하지 않는다.
시간은 받은 샘플 수 기준(초)이다.

모델 state 초기화 (state_reset, .env VAD_STATE_RESET, 기본 켬):
Silero는 앞 소리 정보를 state로 계속 들고 있어서, 잡음이 깔린 채 오래 돌면 뒤쪽 발화의 확률이 낮아진다
(Pi 실측 2026-11-30, silero-vad Discussion #726). 그래서 모델 state·context만 비우고 발화·앞 여유 버퍼는 그대로 둔다.
- 발화가 무음으로 끝나 내보낸 직후 1번 (silero-vad Discussion #791 개발자 답변: speech_end마다 reset_states 권장)
- 말하지 않는 동안: 마지막 초기화 뒤 오디오 2초가 지났고 최근 5개 창(약 160ms) 확률이 모두 0.1 미만이면
  (Pipecat PR #6207 `SileroVADAnalyzer._maybe_reset_model`과 같은 조건, BSD-2-Clause. 코드는 옮기지 않고 조건만 따름)
말하는 중(무음 후보를 세는 중 포함)과 최대 길이에서 자른 직후에는 초기화하지 않는다.
"""
from __future__ import annotations

import logging
from collections import deque
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from pi.app.adapters.base import AudioChunk, SpeechProbModel

log = logging.getLogger(__name__)

# 말하지 않는 동안의 주기 초기화 조건 (Pipecat PR #6207 값)
RESET_INTERVAL_S = 2.0       # 마지막 초기화 뒤 이만큼 오디오가 지나야 함
RESET_MAX_PROB = 0.1         # 이 확률 미만인 창이
RESET_LOW_WINDOWS = 5        # 연속 이만큼 (512샘플 × 5 ≈ 160ms)


@dataclass(frozen=True)
class VadConfig:
    """초기값은 Phase 4 제안값. 작은 목소리·짧은 명령·느린 발화에 맞게 .env(VAD_*)로 바꾼다."""
    threshold: float = 0.5          # 이 확률 이상이면 말 시작 (VAD_THRESHOLD)
    neg_threshold: float = 0.35     # 말하는 중 이 확률 미만이면 무음 후보 (VAD_NEG_THRESHOLD)
    min_speech_s: float = 0.25      # 이보다 짧은 발화는 버림 (VAD_MIN_SPEECH_MS)
    min_silence_s: float = 0.5      # 무음이 이만큼 이어지면 발화 끝 (VAD_MIN_SILENCE_MS)
    pre_roll_s: float = 0.3         # 발화 앞에 붙이는 소리 (VAD_PRE_ROLL_MS)
    max_utterance_s: float = 6.0    # 한 발화 최대 (VAD_MAX_UTTERANCE_S)
    end_pad_s: float = 0.1          # 발화 끝 뒤로 붙이는 소리 (min_silence_s보다 길면 그 값까지만)
    state_reset: bool = True        # 발화 끝·조용한 동안 모델 state 초기화 (VAD_STATE_RESET, 모듈 설명)

    def __post_init__(self) -> None:
        if not 0.0 < self.threshold < 1.0:
            raise ValueError("threshold must be in (0, 1)")
        if not 0.0 < self.neg_threshold <= self.threshold:
            raise ValueError("neg_threshold must be in (0, threshold]")
        if self.min_speech_s < 0 or self.min_silence_s <= 0 or self.pre_roll_s < 0 or self.end_pad_s < 0:
            raise ValueError("durations must be >= 0 (min_silence_s > 0)")
        if self.max_utterance_s <= self.min_speech_s:
            raise ValueError("max_utterance_s must be > min_speech_s")

    @classmethod
    def from_settings(cls, s: Any, **overrides: Any) -> VadConfig:
        values = dict(threshold=s.vad_threshold, neg_threshold=s.vad_neg_threshold,
                      min_speech_s=s.vad_min_speech_ms / 1000, min_silence_s=s.vad_min_silence_ms / 1000,
                      pre_roll_s=s.vad_pre_roll_ms / 1000, max_utterance_s=s.vad_max_utterance_s,
                      state_reset=s.vad_state_reset)
        values.update({k: v for k, v in overrides.items() if v is not None})
        return cls(**values)


@dataclass
class Utterance:
    start_s: float                  # 말 시작 (pre_roll 빼고, 받은 샘플 기준 초)
    end_s: float                    # 말 끝
    audio: np.ndarray = field(repr=False)   # 16kHz float32, pre_roll·end_pad 포함. 메모리에서만
    reason: str                     # "silence" / "max"
    max_prob: float
    mean_prob: float

    @property
    def duration_s(self) -> float:
        return self.end_s - self.start_s


SILENCE = "silence"
MAX = "max"


class SpeechSegmenter:
    def __init__(self, model: SpeechProbModel, config: VadConfig | None = None) -> None:
        self.model = model
        self.cfg = config or VadConfig()
        sr = model.sample_rate
        self.sr = sr
        self.win = model.window
        self._win_s = self.win / sr
        self._pre_max = int(round(self.cfg.pre_roll_s * sr))
        self.resets = 0                # 끊김 때문에 초기화한 횟수
        self.dropped_utterances = 0    # 끊김 때문에 버린 말하던 발화 수
        self.state_resets = 0          # state_reset으로 모델만 초기화한 횟수
        self.last_prob: float | None = None
        self._pos = 0                  # 모델에 넣은 샘플 수 (시간 기준)
        self._since_reset = 0          # 마지막 모델 초기화 뒤 창 수
        self._low_run = 0              # 최근 연속으로 RESET_MAX_PROB 미만인 창 수
        self._reset_windows = int(np.ceil(RESET_INTERVAL_S * sr / self.win))
        self._clear()

    def _clear(self) -> None:
        self._rest = np.zeros(0, dtype=np.float32)       # window에 못 미친 남은 샘플
        self._pre: deque[np.ndarray] = deque()            # 말 시작 전 최근 소리 (pre_roll)
        self._pre_len = 0
        self._speech: list[np.ndarray] = []               # 말하는 중 소리
        self._probs: list[float] = []
        self._start: int | None = None                    # 말 시작 샘플
        self._temp_end: int | None = None                 # 무음 후보 시작 샘플

    @property
    def in_speech(self) -> bool:
        return self._start is not None

    def reset(self) -> None:
        """모델 state·context와 모든 버퍼를 버린다."""
        if self._start is not None:
            self.dropped_utterances += 1
        self.model.reset()
        self._since_reset = self._low_run = 0
        self._clear()

    def _reset_model(self) -> None:
        """모델 state·context만 비운다. 발화·앞 여유·남은 샘플 버퍼는 그대로."""
        self.model.reset()
        self.state_resets += 1
        self._since_reset = self._low_run = 0

    def feed(self, chunk: AudioChunk) -> list[Utterance]:
        if not chunk.continuous:
            self.resets += 1
            if self._start is not None:
                log.info("입력 끊김 → 말하던 발화 버림")
            self.reset()
        return self.feed_samples(chunk.speech_16k)

    def feed_samples(self, samples: np.ndarray) -> list[Utterance]:
        """이어진 16kHz 샘플을 넣는다 (파일 확인·테스트용. 마이크는 feed)."""
        x = np.asarray(samples, dtype=np.float32).reshape(-1)
        buf = np.concatenate([self._rest, x]) if self._rest.size else x
        out: list[Utterance] = []
        n = buf.size // self.win
        for i in range(n):
            frame = buf[i * self.win:(i + 1) * self.win]
            u = self._step(frame)
            if u is not None:
                out.append(u)
        self._rest = buf[n * self.win:].copy()
        return out

    def flush(self) -> list[Utterance]:
        """입력을 끝낼 때 말하던 발화를 무음으로 끝난 것처럼 내보낸다 (파일 끝 등)."""
        if self._start is None:
            return []
        end = self._temp_end if self._temp_end is not None else self._pos
        u = self._emit(end, SILENCE)
        return [u] if u is not None else []

    # ── 내부 ──
    def _step(self, frame: np.ndarray) -> Utterance | None:
        p = self.model.prob(frame)
        self.last_prob = p
        self._since_reset += 1
        self._low_run = self._low_run + 1 if p < RESET_MAX_PROB else 0
        u, ended_by_silence = self._advance(frame, p)
        if self.cfg.state_reset and self._start is None:     # 말하는 중에는 초기화하지 않음
            if ended_by_silence or (self._since_reset >= self._reset_windows
                                    and self._low_run >= RESET_LOW_WINDOWS):
                self._reset_model()
        return u

    def _advance(self, frame: np.ndarray, p: float) -> tuple[Utterance | None, bool]:
        """발화 상태를 한 창 진행. (내보낸 발화, 무음으로 발화가 끝났는지)"""
        frame_start = self._pos
        self._pos += self.win
        cfg = self.cfg
        if self._start is None:
            if p >= cfg.threshold:
                self._start = frame_start
                self._speech = [frame.copy()]
                self._probs = [p]
                self._temp_end = None
                return None, False
            self._pre.append(frame.copy())
            self._pre_len += frame.size
            while self._pre and self._pre_len - self._pre[0].size >= self._pre_max:
                self._pre_len -= self._pre.popleft().size
            return None, False

        self._speech.append(frame.copy())
        self._probs.append(p)
        if p >= cfg.threshold:
            self._temp_end = None
        elif p < cfg.neg_threshold and self._temp_end is None:
            self._temp_end = frame_start
        if self._temp_end is not None and (self._pos - self._temp_end) / self.sr >= cfg.min_silence_s:
            return self._emit(self._temp_end, SILENCE), True
        if (self._pos - self._start) / self.sr >= cfg.max_utterance_s:
            return self._emit(self._pos, MAX), False    # 말이 이어질 수 있어 초기화하지 않음
        return None, False

    def _emit(self, end: int, reason: str) -> Utterance | None:
        start = self._start
        assert start is not None
        speech = np.concatenate(self._speech) if self._speech else np.zeros(0, dtype=np.float32)
        pad = min(self.cfg.end_pad_s, self.cfg.min_silence_s) if reason == SILENCE else 0.0
        keep = min(speech.size, end - start + int(round(pad * self.sr)))
        n_probs = max(1, int(np.ceil((end - start) / self.win)))
        probs = self._probs[:n_probs]
        pre = np.concatenate(list(self._pre))[-self._pre_max:] if self._pre and self._pre_max else \
            np.zeros(0, dtype=np.float32)
        audio = np.concatenate([pre, speech[:keep]])
        duration = (end - start) / self.sr
        self._pre.clear()
        self._pre_len = 0
        tail = speech[end - start:][-self._pre_max:] if self._pre_max else speech[:0]
        if tail.size:   # 끝난 뒤 무음 구간은 다음 발화의 pre_roll로
            self._pre.append(tail.copy())
            self._pre_len = tail.size
        self._speech, self._probs = [], []
        self._start = self._temp_end = None
        if duration + 1e-9 < self.cfg.min_speech_s:
            return None
        return Utterance(start / self.sr, end / self.sr, audio, reason,
                         max_prob=float(max(probs)), mean_prob=float(np.mean(probs)))
