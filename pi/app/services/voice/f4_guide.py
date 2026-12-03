"""F4 발성 훈련 음성 안내 (D-016: 측정·판정 없음, 마이크 안 씀). 작성: D (2026-11-30), 통합·시작 트리거: B와 합의 후.

MechDog MP3로 지속 발성("아~") 훈련을 안내하는 순서만 관리한다. 소리 재생은 Pi → ESP32 `sound`(track).
  시작 안내 → [준비(숨 들이쉬기) → 발성 안내("아~ 크고 길게") → 발성 대기 → 쉬기] × reps → 끝 안내
- 블로킹 없음: tick(now)를 메인 루프에서 부르면 때가 된 안내만 보낸다 (controllers가 호출, 하드웨어 접근 없음).
- 트랙 번호·횟수·시간은 전부 설정(pi/app/config.py F4_GUIDE_*). 필요한 트랙 번호가 None이면 시작하지 않고 이유를 돌려준다.
- 성공·실패를 판정하지 않는다 → "성공"/"다시 해 봐요" 트랙은 쓰지 않는다 (측정형 F4를 되살릴 때 사용, PR #64).
- 기록하지 않는다 (voice_sessions 쓰지 않음, D-016 확정 3).
- 안내 음성이 마이크로 다시 들어가 음성 명령(Vosk)·발성으로 잘못 인식되지 않게: 안내를 보낸 순간부터
  (안내 길이 추정 + 여유) 동안 mic_guard_active()가 True → 음성 인식 루프(B)는 그동안 들어온 소리를 버린다.
  MP3 모듈은 재생 끝 신호를 주지 않으므로 길이는 설정값(파일을 만든 뒤 실측해서 넣기).
- 로봇이 거절하면(ack ok:false, 예: 보행 중 "busy") 바로 멈춘다. handle_ack()에 ESP32 ack를 넘겨 줄 것.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass

from pi.app.views import serial_messages as sm

log = logging.getLogger(__name__)

# 단계 이름 (대시보드·로그 표시용). 순서는 F4GuideSession._plan()
START, READY, PHONATE, HOLD, REST, END, DONE, STOPPED = (
    "start", "ready", "phonate", "hold", "rest", "end", "done", "stopped")


@dataclass(frozen=True)
class F4GuideConfig:
    """설정값 (pi/app/config.py → from_settings). 시간은 초. 전부 임시값, 팀 협의 후 확정 (docs/todo.md)."""
    track_start: int | None = None      # "발성 훈련을 시작합니다. 편하게 앉아 주세요"
    track_ready: int | None = None      # "숨을 크게 들이쉬세요" (없으면 이 단계 건너뜀)
    track_phonate: int | None = None    # "'아' 소리를 크고 길게 내 주세요"
    track_rest: int | None = None       # "잠시 쉬세요"
    track_end: int | None = None        # "발성 훈련을 마칩니다. 수고하셨습니다"
    reps: int = 3                       # 발성 횟수
    phonate_s: float = 10.0             # 발성 안내 뒤 기다리는 시간 (사람이 "아~" 하는 시간)
    rest_s: float = 5.0                 # 쉬기 안내 뒤 기다리는 시간
    prompt_s: float = 5.0               # 안내 음성 한 개의 길이 추정 (파일 만든 뒤 실측)
    mic_guard_tail_s: float = 1.0       # 안내가 끝난 뒤에도 마이크를 무시하는 여유 (방 울림)

    @classmethod
    def from_settings(cls, s) -> F4GuideConfig:
        return cls(s.f4_guide_track_start, s.f4_guide_track_ready, s.f4_guide_track_phonate, s.f4_guide_track_rest,
                   s.f4_guide_track_end, s.f4_guide_reps, s.f4_guide_phonate_s, s.f4_guide_rest_s,
                   s.f4_guide_prompt_s, s.f4_guide_mic_guard_tail_s)

    def missing(self) -> list[str]:
        """꼭 있어야 하는데 없는 설정 이름 (준비 안내는 선택)."""
        need = {"F4_GUIDE_TRACK_START": self.track_start, "F4_GUIDE_TRACK_PHONATE": self.track_phonate,
                "F4_GUIDE_TRACK_REST": self.track_rest, "F4_GUIDE_TRACK_END": self.track_end}
        out = [k for k, v in need.items() if v is None]
        if self.reps < 1:
            out.append("F4_GUIDE_REPS")
        return out


class F4GuideSession:
    """한 번의 안내 세션. start() → tick() 반복 → state가 done/stopped면 끝."""

    def __init__(self, cfg: F4GuideConfig, send: Callable[[bytes], None], next_id: Callable[[], int]) -> None:
        self.cfg = cfg
        self._send = send
        self._next_id = next_id
        self.state = DONE              # 아직 시작 안 함 / 끝남
        self.rep = 0                   # 지금 몇 번째 발성 (1부터)
        self.reason: str | None = None  # 멈춘 이유
        self._steps: list[tuple[str, int | None, float]] = []
        self._next_at: float | None = None
        self._guard_until = 0.0
        self._ids: set[int] = set()
        self.first_sound_id: int | None = None   # 이번 세션 첫 안내 sound의 msg id (시작 결과를 ESP32 ack로 정할 때 씀)

    @property
    def active(self) -> bool:
        return self.state not in (DONE, STOPPED)

    def _plan(self) -> list[tuple[str, int | None, float]]:
        """(단계, 트랙, 이 안내 뒤 기다릴 초). 트랙 None인 준비 단계는 뺀다."""
        c = self.cfg
        steps = [(START, c.track_start, c.prompt_s)]
        for _ in range(c.reps):
            if c.track_ready is not None:
                steps.append((READY, c.track_ready, c.prompt_s))
            steps.append((PHONATE, c.track_phonate, c.prompt_s))
            steps.append((HOLD, None, c.phonate_s))             # 소리 없이 기다림 (사람이 발성)
            steps.append((REST, c.track_rest, c.prompt_s + c.rest_s))
        steps[-1] = (END, c.track_end, c.prompt_s)               # 마지막 쉬기 대신 끝 안내
        return steps

    def start(self, now: float, robot_mode: str | None, esp32_ok: bool) -> str | None:
        """시작. 반환: None = 시작함, 문장 = 시작 안 한 이유. 로봇이 대기(idle)·충전(charging) 중일 때만."""
        if self.active:
            return "이미 안내 중"
        missing = self.cfg.missing()
        if missing:
            log.warning("F4 안내 끔: 설정 없음 %s", ", ".join(missing))
            return "설정 없음: " + ", ".join(missing)
        if not esp32_ok:
            return "ESP32 응답 없음"
        if robot_mode not in ("idle", "charging"):
            return f"로봇이 {robot_mode} 중"
        self._steps = self._plan()
        self.state, self.rep, self.reason = START, 0, None
        self._ids.clear()
        self.first_sound_id = None
        self._next_at = now
        self.tick(now)
        return None

    def stop(self, reason: str = "사용자 멈춤") -> None:
        if self.active:
            self.state, self.reason = STOPPED, reason
            self._steps, self._next_at = [], None
            log.info("F4 안내 멈춤: %s", reason)

    def tick(self, now: float) -> None:
        while self.active and self._next_at is not None and now >= self._next_at:
            if not self._steps:
                self.state, self._next_at = DONE, None
                log.info("F4 안내 끝 (%d회)", self.rep)
                return
            step, track, wait_s = self._steps.pop(0)
            self.state = step
            if step == PHONATE:
                self.rep += 1
            if track is not None:
                msg_id = self._next_id()
                self._ids.add(msg_id)
                if self.first_sound_id is None:
                    self.first_sound_id = msg_id
                self._send(sm.sound(track, msg_id))
                self._guard_until = max(self._guard_until, now + self.cfg.prompt_s + self.cfg.mic_guard_tail_s)
            self._next_at = self._next_at + wait_s

    def handle_ack(self, msg: dict) -> None:
        """ESP32 ack 중 이 세션이 보낸 sound에 대한 거절이면 멈춘다."""
        if msg.get("id") in self._ids and msg.get("ok") is False:
            self.stop(f"로봇이 거절 ({msg.get('err')})")

    def mic_guard_active(self, now: float) -> bool:
        """안내 음성이 나오는 중(+여유)인지. True인 동안 들어온 마이크 소리는 명령·발성으로 쓰지 말 것."""
        return now < self._guard_until
