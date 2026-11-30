"""음성 명령 분류 (담당 B, 음성 Phase 5). VAD 발화(Utterance) → 음성 인식 → 명령 이벤트.

- 명령어는 docs/features.md에 있는 것만: "출발"·"걷자" → walk, "멈춰" → stop, "도와줘" → sos, "잘게" → sleep.
- 인식 범위는 명령어 + `<UNK>`로 제한한다 (adapters/vosk_recognizer.py 설명). `<UNK>`·빈 결과는 명령 아님.
- 한 발화에 명령어가 여러 개면 첫 번째를 쓴다.
- 결과는 로그·이벤트로만 낸다. 로봇 동작(walk·stop·알람·취침)과 연결하지 않는다 (Phase 7, D-014·D-015).
- 안내 음성 재생 중(guard()가 True, 예: F4 안내 `F4GuideSession.mic_guard_active`)에 들어온 발화는 인식하지 않고 버린다.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass

from pi.app.adapters.base import SpeechRecognizer
from pi.app.services.voice.vad import Utterance

log = logging.getLogger(__name__)

COMMANDS: dict[str, str] = {"출발": "walk", "걷자": "walk", "멈춰": "stop", "도와줘": "sos", "잘게": "sleep"}
UNKNOWN = "<UNK>"
GRAMMAR: list[str] = [*COMMANDS, UNKNOWN]


@dataclass(frozen=True)
class CommandEvent:
    command: str          # walk / stop / sos / sleep
    word: str             # 인식된 단어
    start_s: float        # 발화 시각 (VAD 기준 초)
    end_s: float
    conf: float           # Vosk 단어 신뢰도 (한국어 small 모델은 믿기 어려움, 기록용)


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
        for word, conf in rec.words or tuple((w, 0.0) for w in rec.text.split()):
            cmd = COMMANDS.get(word)
            if cmd is not None:
                ev = CommandEvent(cmd, word, utt.start_s, utt.end_s, conf)
                log.info("음성 명령 %s (%s, conf %.2f) %.2f–%.2fs", cmd, word, conf, utt.start_s, utt.end_s)
                return CommandResult(ev, rec.text)
        log.info("명령 아님: %r %.2f–%.2fs", rec.text, utt.start_s, utt.end_s)
        return CommandResult(None, rec.text)
