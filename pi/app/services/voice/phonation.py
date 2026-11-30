"""발성 구간 감지 (F4 지속 발성용, 담당: B).

지금은 **임시 에너지 기준** 감지만 있다: 세션 시작 때 잰 바닥 잡음보다 일정 dB 이상 큰 프레임이
confirm_s 동안 이어지면 시작, 일정 dB 아래가 confirm_s 동안 이어지면 끝.
시작·끝 기준을 따로 둬(시작 > 끝) 경계에서 깜빡이지 않게 한다.

나중에 Silero VAD(Phase 4)를 붙일 때는 PhonationDetector를 구현한 클래스를 만들어 바꿔 끼운다.
Frame에 원본 덩어리(chunk)가 들어 있어 VAD는 chunk.audio_16k를 쓰면 된다.
F4 음량 값(level_dbfs)은 어떤 감지기를 쓰든 증폭 전 원본(chunk.raw)에서 계산한 것이다.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from pi.app.adapters.base import AudioChunk

_EPS_S = 1e-6


@dataclass(frozen=True)
class Frame:
    """마이크 덩어리 하나 (보통 0.1초). 시각은 세션 시작부터 센 오디오 시간(초)."""
    t: float                # 이 프레임 시작 시각
    duration_s: float
    level_dbfs: float       # 원본(raw) RMS dBFS
    chunk: AudioChunk


@dataclass(frozen=True)
class Transition:
    """확정된 시작/끝. at은 조건을 처음 만족한 프레임의 시작 시각 (확인 시간만큼 거슬러 올라감)."""
    voiced: bool
    at: float


class PhonationDetector(Protocol):
    @property
    def voiced(self) -> bool: ...

    @property
    def pending(self) -> bool:
        """시작(또는 끝) 후보가 확인 중인지."""
        ...

    def reset(self, noise_floor_dbfs: float) -> None:
        """새 시도 전, 또는 끊김 뒤. 상태를 버리고 바닥 잡음을 다시 정한다."""
        ...

    def update(self, frame: Frame) -> Transition | None: ...


class EnergyPhonationDetector:
    """바닥 잡음 + margin 기준 임시 감지기. margin은 장비별 설정(F4_ONSET/OFFSET_MARGIN_DB)."""

    def __init__(self, onset_margin_db: float, offset_margin_db: float, confirm_s: float = 0.3) -> None:
        if offset_margin_db > onset_margin_db:
            raise ValueError(f"끝 기준({offset_margin_db}dB)은 시작 기준({onset_margin_db}dB)보다 클 수 없음")
        if confirm_s <= 0:
            raise ValueError("confirm_s는 0보다 커야 함")
        self.onset_margin_db = onset_margin_db
        self.offset_margin_db = offset_margin_db
        self.confirm_s = confirm_s
        self.reset(float("-inf"))

    @property
    def voiced(self) -> bool:
        return self._voiced

    @property
    def pending(self) -> bool:
        return self._run_start is not None

    @property
    def onset_dbfs(self) -> float:
        return self.floor_dbfs + self.onset_margin_db

    @property
    def offset_dbfs(self) -> float:
        return self.floor_dbfs + self.offset_margin_db

    def reset(self, noise_floor_dbfs: float) -> None:
        self.floor_dbfs = noise_floor_dbfs
        self._voiced = False
        self._run_start: float | None = None
        self._run_len = 0.0

    def update(self, frame: Frame) -> Transition | None:
        # 지금 상태를 바꾸는 쪽의 조건을 만족하는지 (말하는 중이면 끝 조건, 아니면 시작 조건)
        if self._voiced:
            toward_change = frame.level_dbfs < self.offset_dbfs
        else:
            toward_change = frame.level_dbfs >= self.onset_dbfs
        if not toward_change:
            self._run_start, self._run_len = None, 0.0
            return None
        if self._run_start is None:
            self._run_start = frame.t
        self._run_len += frame.duration_s
        if self._run_len + _EPS_S < self.confirm_s:
            return None
        at = self._run_start
        self._voiced = not self._voiced
        self._run_start, self._run_len = None, 0.0
        return Transition(self._voiced, at)
