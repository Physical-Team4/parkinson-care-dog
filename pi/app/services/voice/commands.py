"""음성 명령 분류 (담당 B, 음성 Phase 5). VAD 발화(Utterance) → 음성 인식 → 명령 이벤트.

- 명령어는 docs/features.md에 있는 것만: "출발"·"걷자" → walk, "멈춰"·"멈춰 주세요" → stop, "도와줘" → sos, "잘게" → sleep,
  "약 먹기 완료"·"약 먹기 완료요" → med (복약 확인, D-025).
- 인식은 SenseVoiceSmall(adapters/sense_voice.py, 문장부호 정리 후 텍스트).
  **발화 전체**에서 공백·문장부호를 뺀 글자가 명령어(공백 뺀 형태)와 정확히 같을 때만 명령 ("멈춰주세요" = "멈춰 주세요").
  명령어가 들어 있어도 다른 말이 붙으면 명령 아님 ("출발 하지 마", "멈춰 멈춰", "어 멈춰"). 빈 결과·다른 말도 명령 아님.
  비슷한 말("찰게" 등 STT 오인식 결과)은 별칭으로 받지 않는다 (docs/decisions.md D-017).
- 결과는 로그·이벤트로만 낸다. 로봇 동작 연결은 이 파일 밖에서 한다: `VOICE_COMMANDS_ENABLED`(기본 false)일 때만
  walk·stop·취침·"도와줘"(10초 안 두 번 → 알람)·복약 확인을 `services/voice/command_actions.py`가 정한다 (Phase 7, 2026-12-02).
- 안내 음성 재생 중(guard()가 True, 예: F4 안내 `F4GuideSession.mic_guard_active`)에 들어온 발화는 인식하지 않고 버린다.
"""
from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass

from pi.app.adapters.base import SpeechRecognizer
from pi.app.services.voice.vad import Utterance

log = logging.getLogger(__name__)

COMMANDS: dict[str, str] = {"출발": "walk", "걷자": "walk", "멈춰": "stop", "멈춰 주세요": "stop",
                            "도와줘": "sos", "도와줘 도와줘": "sos", "잘게": "sleep",
                            "약 먹기 완료": "med", "약 먹기 완료요": "med"}
# "도와줘 도와줘"(한 발화에 두 번)는 별칭이 아니라 반복: 두 번 말하기 규칙을 한 번에 채운 것 (A, 2026-12-02)
# 복약 확인 "약 먹기 완료"·"약 먹기 완료요": 실시간 비교 시험으로 고름 (B, 2026-12-03, D-025). "요"는 높임 형태로 정식 등록

_NOT_LETTER = re.compile(r"[\W_]+")   # 공백·문장부호 (한글·영숫자·가나 등 글자는 남김)


def command_key(text: str) -> str:
    """비교용: 공백·문장부호를 모두 뺀 글자."""
    return _NOT_LETTER.sub("", text)


_BY_KEY: dict[str, str] = {command_key(w): w for w in COMMANDS}


def match_command(text: str) -> str | None:
    """발화 전체가 명령어와 정확히 같으면 그 명령어(COMMANDS의 키), 아니면 None."""
    key = command_key(text)
    return _BY_KEY.get(key) if key else None


@dataclass(frozen=True)
class CommandEvent:
    command: str          # walk / stop / sos / sleep / med
    word: str             # 인식된 단어
    start_s: float        # 발화 시각 (VAD 기준 초)
    end_s: float
    conf: float           # 단어 신뢰도. SenseVoice는 주지 않아 0.0 (기록용)


@dataclass(frozen=True)
class CommandResult:
    event: CommandEvent | None
    text: str             # 인식 텍스트 그대로 (로그용)
    ignored: bool = False  # guard 때문에 인식하지 않음


class CommandRecognizer:
    def __init__(self, recognizer: SpeechRecognizer, guard: Callable[[], bool] | None = None) -> None:
        self.recognizer = recognizer
        self.guard = guard
        self.ignored = 0

    def handle(self, utt: Utterance) -> CommandResult:
        if self.guard is not None and self.guard():
            self.ignored += 1
            log.debug("안내 재생 중 발화 무시 %.2f–%.2fs", utt.start_s, utt.end_s)
            return CommandResult(None, "", ignored=True)
        rec = self.recognizer.recognize(utt.audio)
        word = match_command(rec.text)
        if word is not None:
            cmd = COMMANDS[word]
            conf = min((c for _, c in rec.words), default=0.0)
            ev = CommandEvent(cmd, word, utt.start_s, utt.end_s, conf)
            log.info("음성 명령 %s (%s, conf %.2f) %.2f–%.2fs", cmd, word, conf, utt.start_s, utt.end_s)
            return CommandResult(ev, rec.text)
        log.info("명령 아님: %r %.2f–%.2fs", rec.text, utt.start_s, utt.end_s)
        return CommandResult(None, rec.text)
