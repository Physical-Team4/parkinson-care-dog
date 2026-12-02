"""음성 명령 → ESP32 메시지 (담당 B, 음성 Phase 7 일부). 판단만 하고 보내지는 않는다 (보내기는 controller·main 루프).

- 연결하는 명령은 둘뿐: "출발"·"걷자" → `walk`(bpm = Supabase `settings.target_bpm`), "멈춰"·"멈춰 주세요" → `stop`.
- "도와줘"(sos)·"잘게"(sleep)는 로봇 동작·알람과 연결하지 않고 로그만 남긴다 (담당자 협의 전, docs/todo.md "음성 명령 → 동작 연결").
- 이 기능 전체는 `VOICE_COMMANDS_ENABLED`(기본 false)일 때만 쓰인다. 음성은 유일한 정지 수단이 아니다 (터치·전원 스위치 등 별도).
- bpm을 모르면 `walk`를 보내지 않는다: ESP32는 `bpm`이 없으면 자기 기본값(96)으로 걷기 때문 (esp32/controllers/serial_cmd.py).
- 보행 중 "출발" 재수신은 그대로 `walk`를 보낸다: ESP32 `Rhythm.start()`가 보행 중이면 박자만 다시 맞춘다 (새 세션 아님).
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass

from pi.app.services.voice.commands import CommandEvent
from pi.app.views import serial_messages as sm

log = logging.getLogger(__name__)

CONNECTED = ("walk", "stop")      # 실제 로봇 동작과 연결하는 명령 (나머지는 로그만)


@dataclass(frozen=True)
class VoiceAction:
    """음성 명령 하나에 대해 ESP32로 보낼 것. kind = walk / stop. bpm은 walk일 때만."""
    kind: str
    word: str
    bpm: int | None = None

    def to_line(self, msg_id: int) -> bytes:
        if self.kind == "walk":
            return sm.walk(self.bpm, msg_id)
        if self.kind == "stop":
            return sm.stop(msg_id)
        raise ValueError(f"unknown voice action: {self.kind}")


class VoiceCommandActions:
    """CommandEvent → VoiceAction (또는 None).

    bpm_source: 지금 목표 박자(int) 또는 None(모름)을 돌려주는 함수. 실패해도 예외를 내지 않아야 한다
    (예: Supabase settings 조회 → 마지막으로 받은 값). walk 명령을 받았을 때만 부른다.
    """

    def __init__(self, bpm_source: Callable[[], int | None]) -> None:
        self.bpm_source = bpm_source
        self.ignored: dict[str, int] = {}     # 연결 안 한 명령별 횟수 (로그·통계용)

    def action_for(self, ev: CommandEvent) -> VoiceAction | None:
        if ev.command == "stop":
            return VoiceAction("stop", ev.word)
        if ev.command == "walk":
            bpm = self.bpm_source()
            if bpm is None or not sm.BPM_MIN <= bpm <= sm.BPM_MAX:
                log.warning("음성 '%s' → walk 안 보냄: 목표 박자를 모름 또는 범위 밖 (%s)", ev.word, bpm)
                return None
            return VoiceAction("walk", ev.word, bpm)
        self.ignored[ev.command] = self.ignored.get(ev.command, 0) + 1
        log.info("음성 '%s'(%s) 인식 — 동작 연결 안 함 (담당자 협의 전)", ev.word, ev.command)
        return None
