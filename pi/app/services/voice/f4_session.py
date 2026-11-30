"""F4 지속 발성 훈련 측정·세션 (담당: B). docs/features.md "F4 측정 기준".

한 세션 = 로봇 정지 확인 → 바닥 잡음 측정 → "아~" 시도 N회 (사이에 쉬는 시간).
시도마다 지속시간, 평균·최고 상대 음량(dBFS), 음량 안정성을 잰다.

- 음량은 **증폭 전 원본(AudioChunk.raw)**으로만 계산한다 (MIC_GAIN과 무관, D-014).
- 소음계 보정이 없어 값은 **dBFS(상대값)**이다. dB SPL, target_db(68) 달성 여부는 판정하지 않고
  항상 "미판정(보정 없음)"으로 둔다. 임의 보정값을 더하지 않는다.
- 시간 목표 달성 여부와 음량 판정은 따로 둔다. 시간 목표·시도 수는 MVP 임시값 (의료 기준 아님).
- 클리핑, 데이터 누락(버퍼 초과·overflow), 재연결, 입력 끊김은 측정 오류 → 그 시도는 미판정.
- 결과 객체만 만든다. DB용 VoiceSession 변환·전송은 보류 (보정되지 않은 dBFS를 peak_db에 넣지 않는다).
- 음성은 저장하지 않는다. 프레임별 dB 숫자만 메모리에 두고 시도가 끝나면 버린다.
- 시간은 벽시계가 아니라 받은 오디오 길이로 센다 (덩어리가 늦게 와도 지속시간이 같음).
  벽시계는 입력이 아예 안 들어올 때(끊김)만 쓴다.

로봇 정지 확인 (StopConfirmer):
- 측정 전에 서보가 멈춰 있어야 한다 (CLAUDE.md). Phase 2에는 인터페이스와 가짜만 있다.
- Phase 3(UART)에서 구현할 때 주의 (2026-11-30 D 답변): ESP32의 stop `ack`는 "정지 명령을 받아 실행했다"는 뜻이지
  물리적으로 다 멈췄다는 뜻이 아니다. 완전 정지까지 약 1초가 더 걸린다. → status의 `idle`이 실제 정지를
  뜻하는지 확인하고, 가능하면 idle 확인을 우선한다 (안 되면 ack 뒤 대기 시간).
"""
from __future__ import annotations

import logging
import math
import statistics
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Protocol

from pi.app.adapters.base import AudioChunk, Microphone
from pi.app.services.voice.loudness import dbfs
from pi.app.services.voice.phonation import EnergyPhonationDetector, Frame, PhonationDetector

log = logging.getLogger(__name__)

UNCALIBRATED = "uncalibrated"      # 음량(dB SPL·target_db) 판정: 소음계 보정 없음 → 미판정

# 시도 상태
MEASURED = "measured"              # 정상 측정
NO_ATTEMPT = "no_attempt"          # 대기 시간 안에 발성이 없음 (또는 최소 길이 미만만 있었음)
INVALID = "invalid"                # 측정 오류로 미판정

# 미판정 이유
CLIPPING = "clipping"              # 원본이 풀스케일에 닿음 (실제 음량을 모름)
DROPPED = "dropped"                # 버퍼 초과로 샘플을 버림
OVERFLOW = "overflow"              # 장치 입력 overflow
RECONNECT = "reconnect"            # 마이크 재연결
NO_INPUT = "no_input"              # 입력이 들어오지 않음 (끊김)

# 세션 상태 (+ NO_INPUT: 바닥 잡음도 못 잼)
COMPLETED = "completed"
ROBOT_NOT_STOPPED = "robot_not_stopped"


class StopConfirmer(Protocol):
    """로봇(서보)이 멈췄는지 확인. Phase 3에서 UART로 구현 (위 모듈 설명)."""

    def confirm_stopped(self, timeout_s: float) -> bool: ...


class MockStopConfirmer:
    """테스트용. 정해진 결과를 돌려주고 호출을 기록한다."""

    def __init__(self, stopped: bool = True) -> None:
        self.stopped = stopped
        self.calls: list[float] = []

    def confirm_stopped(self, timeout_s: float) -> bool:
        self.calls.append(timeout_s)
        return self.stopped


class UncheckedStopConfirmer:
    """개발용 CLI 전용: 로봇과 연결하지 않고 '정지'로 본다. 로봇을 끄거나 멈춘 상태에서만 쓸 것."""

    def confirm_stopped(self, timeout_s: float) -> bool:
        log.warning("로봇 정지 확인 안 함 (개발용). 로봇이 멈춘 상태에서만 측정하세요")
        return True


@dataclass(frozen=True)
class F4Config:
    """장비마다 다른 값(onset/offset margin)과 MVP 임시값은 Settings(.env)에서, 나머지는 공통 기본값."""
    target_duration_s: float = 5.0     # 시간 목표 (MVP 임시)
    trials: int = 3                    # 세션당 시도 (MVP 임시)
    onset_margin_db: float = 10.0      # 장비별 (F4_ONSET_MARGIN_DB)
    offset_margin_db: float = 6.0      # 장비별 (F4_OFFSET_MARGIN_DB)
    confirm_s: float = 0.3             # 시작·끝 확인 시간 (짧은 소리·짧은 끊김 무시)
    min_attempt_s: float = 1.0         # 이보다 짧은 소리는 시도로 안 침 (기침·박수)
    max_trial_s: float = 40.0          # 한 시도 최대 (노인 MPT 21–23초 + 여유). 넘으면 그 시점에 끝 (F4_MAX_TRIAL_S)
    onset_wait_s: float = 10.0         # 시도 안내 뒤 이 시간 안에 시작하지 않으면 '시도 없음'
    rest_s: float = 5.0                # 시도 사이 쉬는 시간, 입력은 읽어서 버림 (F4_REST_S)
    warmup_s: float = 0.5              # 연결(재연결) 직후 버리는 시간 (PR #56 10-1 연결 직후 신호 튐)
    noise_floor_s: float = 2.0         # 세션 시작 때 바닥 잡음 측정 (중앙값)
    stability_trim_s: float = 0.5      # 안정성 계산 때 발성 앞뒤에서 빼는 시간 (시작·끝 음량 변화)
    stop_timeout_s: float = 3.0        # 로봇 정지 확인 대기
    no_input_timeout_s: float = 3.0    # 벽시계로 이 시간 동안 덩어리가 없으면 입력 끊김
    read_timeout_s: float = 0.2

    def __post_init__(self) -> None:
        if self.rest_s < 0:
            raise ValueError("rest_s는 0 이상")
        if self.trials < 1:
            raise ValueError("trials는 1 이상")
        if self.target_duration_s <= 0 or self.min_attempt_s <= 0:
            raise ValueError("target_duration_s, min_attempt_s는 0보다 커야 함")
        if self.max_trial_s < self.target_duration_s:
            raise ValueError("max_trial_s는 target_duration_s 이상이어야 함")
        if self.offset_margin_db > self.onset_margin_db:
            raise ValueError("offset_margin_db는 onset_margin_db보다 클 수 없음")

    @classmethod
    def from_settings(cls, s: Any, **overrides: Any) -> F4Config:
        kw: dict[str, Any] = {"target_duration_s": s.f4_target_duration_s, "trials": s.f4_trials_per_session,
                              "rest_s": s.f4_rest_s, "max_trial_s": s.f4_max_trial_s,
                              "onset_margin_db": s.f4_onset_margin_db, "offset_margin_db": s.f4_offset_margin_db}
        kw.update({k: v for k, v in overrides.items() if v is not None})
        return cls(**kw)


@dataclass(frozen=True)
class TrialResult:
    index: int                              # 1부터
    status: str                             # MEASURED / NO_ATTEMPT / INVALID
    invalid_reason: str | None = None       # INVALID일 때만
    duration_s: float | None = None         # 발성 지속시간 (MEASURED, INVALID 중 발성이 있었으면 참고값)
    mean_dbfs: float | None = None          # 발성 구간 평균 (에너지 평균 = 구간 전체 RMS)
    max_dbfs: float | None = None           # 0.1초 프레임 중 최고 (loudness.peak_db와 같은 창)
    stability_sd_db: float | None = None    # 앞뒤를 뺀 구간의 프레임 dB 표준편차. 작을수록 일정 (자체 지표)
    duration_goal_met: bool | None = None   # 시간 목표 달성 (MEASURED일 때만)
    hit_max: bool = False                   # max_trial_s에서 끊음
    loudness_judgement: str = UNCALIBRATED  # dB SPL·target_db 판정: 항상 미판정


@dataclass
class F4SessionResult:
    started_at: datetime
    ended_at: datetime | None = None
    status: str = COMPLETED                 # COMPLETED / ROBOT_NOT_STOPPED / NO_INPUT
    noise_floor_dbfs: float | None = None
    onset_dbfs: float | None = None         # 발성 시작 기준 (바닥 + onset margin)
    target_duration_s: float = 0.0
    trials: list[TrialResult] = field(default_factory=list)
    loudness_judgement: str = UNCALIBRATED

    @property
    def attempts(self) -> int:
        """정상 측정된 시도 수."""
        return sum(t.status == MEASURED for t in self.trials)

    @property
    def invalid_count(self) -> int:
        return sum(t.status == INVALID for t in self.trials)

    @property
    def duration_goal_met_count(self) -> int:
        return sum(bool(t.duration_goal_met) for t in self.trials)

    @property
    def best_duration_s(self) -> float | None:
        v = [t.duration_s for t in self.trials if t.status == MEASURED and t.duration_s is not None]
        return max(v) if v else None

    @property
    def max_dbfs(self) -> float | None:
        v = [t.max_dbfs for t in self.trials if t.status == MEASURED and t.max_dbfs is not None]
        return max(v) if v else None


class _NoInput(Exception):
    pass


def _flag_reason(chunk: AudioChunk) -> str | None:
    if chunk.after_reconnect:
        return RECONNECT
    if chunk.dropped_frames:
        return DROPPED
    if chunk.overflow:
        return OVERFLOW
    return None


def power_mean_db(levels: list[float]) -> float:
    """dB 값들의 에너지 평균 (구간 전체 RMS와 같음, 프레임 길이가 같을 때)."""
    return 10.0 * math.log10(sum(10.0 ** (v / 10.0) for v in levels) / len(levels))


class F4Session:
    """마이크는 호출하는 쪽이 start()해서 넘긴다 (세션은 열고 닫지 않음)."""

    def __init__(self, mic: Microphone, stop_confirmer: StopConfirmer, config: F4Config | None = None, *,
                 detector: PhonationDetector | None = None,
                 on_event: Callable[[str, dict[str, Any]], None] | None = None,
                 clock: Callable[[], float] = time.monotonic,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        self.mic = mic
        self.stop_confirmer = stop_confirmer
        self.cfg = config or F4Config()
        self.detector = detector or EnergyPhonationDetector(self.cfg.onset_margin_db, self.cfg.offset_margin_db,
                                                            self.cfg.confirm_s)
        self._on_event = on_event
        self._clock = clock
        self._now = now
        self._t = 0.0             # 오디오 시간 (초)
        self._skip_until = 0.0    # 이 시각 전 프레임은 버림 (연결 직후)
        self._carried_reason: str | None = None

    # ── 공통 ──
    def _emit(self, kind: str, **info: Any) -> None:
        if self._on_event is not None:
            self._on_event(kind, info)

    def _next_frame(self) -> tuple[Frame, str | None]:
        """다음 프레임과 그 앞의 끊김 이유(없으면 None).

        연결 직후 warmup_s는 버린다. 버린 덩어리에 있던 끊김 표시는 다음에 돌려주는 프레임에 붙인다.
        no_input_timeout_s 동안 덩어리가 없으면 _NoInput.
        """
        deadline = self._clock() + self.cfg.no_input_timeout_s
        while True:
            chunk = self.mic.read(timeout_s=self.cfg.read_timeout_s)
            if chunk is None:
                if self._clock() >= deadline:
                    raise _NoInput
                continue
            deadline = self._clock() + self.cfg.no_input_timeout_s
            dur = chunk.raw.size / chunk.raw_rate
            if chunk.after_reconnect:
                self._skip_until = self._t + self.cfg.warmup_s
            reason = self._carried_reason or _flag_reason(chunk)
            frame = Frame(self._t, dur, dbfs(chunk.raw), chunk)
            self._t += dur
            if frame.t + 1e-9 < self._skip_until:
                self._carried_reason = reason
                continue
            self._carried_reason = None
            return frame, reason

    # ── 세션 ──
    def run(self) -> F4SessionResult:
        res = F4SessionResult(started_at=self._now(), target_duration_s=self.cfg.target_duration_s)
        try:
            if not self.stop_confirmer.confirm_stopped(self.cfg.stop_timeout_s):
                res.status = ROBOT_NOT_STOPPED
                self._emit("robot_not_stopped")
                return res
            self._emit("noise_floor_start", seconds=self.cfg.noise_floor_s)
            try:
                res.noise_floor_dbfs = self._measure_floor()
            except _NoInput:
                res.status = NO_INPUT
                self._emit("no_input")
                return res
            self.detector.reset(res.noise_floor_dbfs)
            res.onset_dbfs = res.noise_floor_dbfs + self.cfg.onset_margin_db
            self._emit("noise_floor", floor_dbfs=res.noise_floor_dbfs, onset_dbfs=res.onset_dbfs)
            for i in range(1, self.cfg.trials + 1):
                if i > 1:
                    self._emit("rest", seconds=self.cfg.rest_s)
                    self._rest()
                self._emit("trial_start", index=i, wait_s=self.cfg.onset_wait_s)
                trial = self._run_trial(i, res.noise_floor_dbfs)
                res.trials.append(trial)
                self._emit("trial_end", result=trial)
            return res
        finally:
            res.ended_at = self._now()

    def _measure_floor(self) -> float:
        """바닥 잡음: 연속 noise_floor_s 동안의 프레임 dB 중앙값. 끊기면 처음부터."""
        levels: list[float] = []
        got = 0.0
        while got + 1e-9 < self.cfg.noise_floor_s:
            f, reason = self._next_frame()
            if reason is not None and levels:
                levels, got = [], 0.0
            levels.append(f.level_dbfs)
            got += f.duration_s
        return statistics.median(levels)

    def _rest(self) -> None:
        end = self._t + self.cfg.rest_s
        try:
            while self._t + 1e-9 < end:
                self._next_frame()
        except _NoInput:
            pass      # 다음 시도에서 다시 판단

    def _run_trial(self, index: int, floor: float) -> TrialResult:
        cfg = self.cfg
        det = self.detector
        det.reset(floor)
        listen_start = self._t
        frames: list[tuple[float, float, float, float]] = []   # (t, dur, dB, clip) — 숫자만, 음성은 안 남김
        start: float | None = None
        try:
            while True:
                f, reason = self._next_frame()
                if reason is not None:
                    if start is not None:          # 발성 중 끊김 → 미판정
                        return TrialResult(index, INVALID, invalid_reason=reason, duration_s=round(f.t - start, 3))
                    det.reset(floor)               # 시작 전이면 후보만 버리고 계속
                    frames.clear()
                frames.append((f.t, f.duration_s, f.level_dbfs, f.chunk.raw_clip_ratio))
                tr = det.update(f)
                if start is None:
                    if tr is not None and tr.voiced:
                        start = tr.at
                    elif not det.pending:
                        if f.t + f.duration_s - listen_start >= cfg.onset_wait_s:
                            return TrialResult(index, NO_ATTEMPT)
                        frames.clear()
                    continue
                end: float | None = None
                hit_max = False
                if tr is not None and not tr.voiced:
                    end = tr.at
                elif f.t + f.duration_s - start >= cfg.max_trial_s:
                    end, hit_max = start + cfg.max_trial_s, True
                if end is None:
                    continue
                if end - start + 1e-9 < cfg.min_attempt_s:     # 짧은 소리 → 시도 아님, 계속 기다림
                    start = None
                    det.reset(floor)
                    frames.clear()
                    if f.t + f.duration_s - listen_start >= cfg.onset_wait_s:
                        return TrialResult(index, NO_ATTEMPT)
                    continue
                return self._evaluate(index, start, end, frames, hit_max)
        except _NoInput:
            if start is not None:
                return TrialResult(index, INVALID, invalid_reason=NO_INPUT, duration_s=round(self._t - start, 3))
            return TrialResult(index, INVALID, invalid_reason=NO_INPUT)

    def _evaluate(self, index: int, start: float, end: float,
                  frames: list[tuple[float, float, float, float]], hit_max: bool) -> TrialResult:
        cfg = self.cfg
        seg = [fr for fr in frames if start - 1e-9 <= fr[0] < end - 1e-9]
        duration = round(end - start, 3)
        if any(clip > 0 for _, _, _, clip in seg):
            return TrialResult(index, INVALID, invalid_reason=CLIPPING, duration_s=duration)
        levels = [db for _, _, db, _ in seg]
        trim = cfg.stability_trim_s
        core = [db for t, d, db, _ in seg if t >= start + trim - 1e-9 and t + d <= end - trim + 1e-9]
        sd = statistics.pstdev(core) if len(core) >= 3 else None
        return TrialResult(
            index, MEASURED, duration_s=duration,
            mean_dbfs=round(power_mean_db(levels), 2), max_dbfs=round(max(levels), 2),
            stability_sd_db=None if sd is None else round(sd, 2),
            duration_goal_met=duration + 1e-9 >= cfg.target_duration_s, hit_max=hit_max)
