"""마이크 신호 처리 보조 (numpy만, 하드웨어 없음). microphone.py와 mock.py가 같이 쓴다.

- 샘플링 변환: 장치 샘플레이트(AB13X 48kHz, 다른 마이크 44.1kHz 등) → 16kHz (Silero VAD·음성 인식 입력).
  저역 통과 FIR(윈도우 sinc)로 거른 뒤 뽑는다. 블록 경계에서 필터 상태를 이어 받아 끊김이 없다.
  scipy는 팀 환경(environment.yml)에 없어서 쓰지 않는다.
- 증폭: 인식 경로(speech_16k)에만. 원본(raw)·audio_16k는 그대로 둔다 (F4 측정용, D-014 제안).
  증폭 배율은 설정(MIC_GAIN)에서만 받는다. 기본 1.0 = 끔.
"""
from __future__ import annotations

import math

import numpy as np

from pi.app.adapters.base import AudioChunk

SPEECH_SAMPLE_RATE = 16000
FULL_SCALE_LEVEL = 0.999   # |x| ≥ 이 값이면 풀스케일에 닿은 것으로 본다 (int16 최대 32767/32768 ≈ 0.99997)

# 저역 통과: 7kHz까지 통과, 16kHz 기준 나이퀴스트(8kHz) 위는 걸러 접힘(aliasing)을 막는다
_CUTOFF_HZ = 7000.0
_TRANSITION_HZ = 1500.0


def lowpass_taps(in_rate: int, cutoff_hz: float = _CUTOFF_HZ, transition_hz: float = _TRANSITION_HZ) -> np.ndarray:
    """Blackman 윈도우 sinc. DC 이득 1."""
    n = math.ceil(5.5 * in_rate / transition_hz) | 1   # 홀수 (대칭, 지연 일정)
    m = np.arange(n) - (n - 1) / 2
    fc = cutoff_hz / in_rate
    h = 2 * fc * np.sinc(2 * fc * m) * np.blackman(n)
    return (h / h.sum()).astype(np.float64)


class StreamResampler:
    """블록 단위 샘플링 변환. process()를 여러 번 불러도 한 번에 바꾼 것과 같은 결과가 나온다.

    출력 k번째 샘플은 (필터를 거친) 입력의 k × in_rate / out_rate 위치. 정수 배(48k→16k)면 그냥 뽑고,
    아니면(44.1k→16k) 이웃 두 샘플을 선형 보간한다. 위치는 정수 연산으로 계산해 오차가 쌓이지 않는다.
    """

    def __init__(self, in_rate: int, out_rate: int = SPEECH_SAMPLE_RATE) -> None:
        if in_rate <= 0 or out_rate <= 0:
            raise ValueError("샘플레이트는 양수여야 함")
        if in_rate < out_rate:
            raise ValueError(f"입력 {in_rate}Hz < 출력 {out_rate}Hz (올림 변환은 지원 안 함)")
        self.in_rate = in_rate
        self.out_rate = out_rate
        self.passthrough = in_rate == out_rate
        self._taps = None if self.passthrough else lowpass_taps(in_rate)
        self.reset()

    def reset(self) -> None:
        """필터 상태·위치 초기화 (재연결, 샘플 누락 뒤)."""
        n = 0 if self._taps is None else len(self._taps)
        self._hist = np.zeros(max(n - 1, 0), dtype=np.float64)
        self._prev = 0.0          # 이전 블록의 마지막 필터 출력 (블록 경계 보간용)
        self._consumed = 0        # 지금까지 받은 입력 샘플 수
        self._k = 0               # 다음 출력 샘플 번호

    def process(self, x: np.ndarray) -> np.ndarray:
        x = np.asarray(x, dtype=np.float32).reshape(-1)
        if self.passthrough:
            return x.copy()
        if x.size == 0:
            return np.zeros(0, dtype=np.float32)
        buf = np.concatenate([self._hist, x.astype(np.float64)])
        filtered = np.convolve(buf, self._taps, mode="valid")      # 길이 = len(x)
        self._hist = buf[-(len(self._taps) - 1):]
        # f[j] = 입력 절대 위치 (consumed - 1 + j)의 필터 출력. f[0]은 이전 블록 마지막 값
        f = np.concatenate([[self._prev], filtered])
        start = self._consumed - 1
        total = self._consumed + x.size
        # 출력 k의 위치 p = k*in/out. floor(p)+1 ≤ total-1 이어야 보간 가능 → 나머지는 다음 블록으로
        k_end = ((total - 1) * self.out_rate - 1) // self.in_rate + 1   # p < total-1 인 k의 개수
        ks = np.arange(self._k, max(k_end, self._k), dtype=np.int64)
        num = ks * self.in_rate
        idx = num // self.out_rate - start
        frac = (num % self.out_rate) / self.out_rate
        out = f[idx] * (1.0 - frac) + f[np.minimum(idx + 1, len(f) - 1)] * frac
        self._k += ks.size
        self._prev = float(filtered[-1])
        self._consumed = total
        return out.astype(np.float32)


def clip_ratio(x: np.ndarray, level: float = FULL_SCALE_LEVEL) -> float:
    return float(np.mean(np.abs(x) >= level)) if x.size else 0.0


def apply_gain(x: np.ndarray, gain: float) -> tuple[np.ndarray, float]:
    """x × gain을 -1~1로 자른다 (hard clip). 반환: (결과, 잘린 샘플 비율). x는 바꾸지 않는다."""
    y = x.astype(np.float32) * np.float32(gain)
    ratio = float(np.mean(np.abs(y) > 1.0)) if y.size else 0.0
    return np.clip(y, -1.0, 1.0), ratio


class ChunkBuilder:
    """원본 블록 → AudioChunk. 연결마다 새로 만들거나 reset()한다."""

    def __init__(self, raw_rate: int, gain: float) -> None:
        if not gain > 0:
            raise ValueError(f"증폭 배율은 0보다 커야 함: {gain}")
        self.raw_rate = raw_rate
        self.gain = float(gain)
        self.resampler = StreamResampler(raw_rate, SPEECH_SAMPLE_RATE)
        self.seq = 0
        self._fresh = True

    def reset(self) -> None:
        self.resampler.reset()
        self.seq = 0
        self._fresh = True

    def build(self, raw: np.ndarray, t: float, dropped_frames: int = 0, overflow: bool = False) -> AudioChunk:
        raw = np.asarray(raw, dtype=np.float32).reshape(-1)
        if dropped_frames:
            # 빠진 구간 앞뒤 소리를 필터가 섞지 않게 상태를 비운다
            self.resampler.reset()
        audio = self.resampler.process(raw)
        speech, gain_clip = apply_gain(audio, self.gain)
        chunk = AudioChunk(raw=raw, raw_rate=self.raw_rate, audio_16k=audio, speech_16k=speech,
                           gain=self.gain, raw_clip_ratio=clip_ratio(raw), gain_clip_ratio=gain_clip,
                           dropped_frames=int(dropped_frames), overflow=bool(overflow),
                           after_reconnect=self._fresh, seq=self.seq, t=t)
        self.seq += 1
        self._fresh = False
        return chunk
