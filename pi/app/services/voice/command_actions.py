"""음성 명령 → ESP32 메시지 (담당 B, 음성 Phase 7 일부). 판단만 하고 보내지는 않는다 (보내기는 controller·main 루프).

- ESP32로 보내는 명령: "출발"·"걷자" → `walk`(bpm = Supabase `settings.target_bpm`), "멈춰"·"멈춰 주세요" → `stop`.
- "잘게"(sleep) → 비전 취침 선언 (ESP32로 보내지 않음, main이 vision.set_sleep_mode 호출). **취침 시간대(SLEEP_HOURS)
  안에서만** 받는다: 선언 중에는 느린 하강·과정 못 본 누움을 잠으로 보므로, 낮에 오인식되면 느린 낙상 알람을 놓칠 수 있다
  (2026-12-02 A 결정, 검증 기록 2026-12-02-voice-command-actions 8절). SLEEP_HOURS가 없으면 받지 않는다.
- "도와줘"(sos) → **sos_window_s(10초) 안에 두 번** 들으면 위급 알람 `voice` (A, 2026-12-02. TV·혼잣말 오인식 방지).
  첫 번째에는 ESP32 `cue sos_again`(부저 삐삐 / MP3 "한 번 더 말씀해 주세요")으로 한 번 더 말하라고 알린다.
  "도와줘 도와줘"를 한 발화로 말하면 바로 알람. 터치 3초 SOS는 따로 그대로 있다.
- "약 먹기 완료"·"약 먹기 완료요"(med) → 복약 확인 (D-025). main이 `MedicationSync.confirm_voice()`를 부른다:
  복약 대기 중일 때만 confirmed(method voice) + ESP32 `med_ack`, 대기 중이 아니거나 이미 터치로 확인했으면 아무것도 안 함.
  묻는 말투("약 먹기 완료?")도 같은 글자로 인식돼 확인될 수 있다 (STT가 물음표를 붙이지 않음, D-025 한계).
- 이 기능 전체는 `VOICE_COMMANDS_ENABLED`(기본 false)일 때만 쓰인다. 음성은 유일한 정지 수단이 아니다 (터치·전원 스위치 등 별도).
- bpm을 모르면 `walk`를 보내지 않는다: ESP32는 `bpm`이 없으면 자기 기본값(96)으로 걷기 때문 (esp32/controllers/serial_cmd.py).
- 보행 중 "출발" 재수신은 그대로 `walk`를 보낸다: ESP32 `Rhythm.start()`가 보행 중이면 박자만 다시 맞춘다 (새 세션 아님).
"""
from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

from pi.app.services.voice.commands import CommandEvent, command_key
from pi.app.views import serial_messages as sm

log = logging.getLogger(__name__)

CONNECTED = ("walk", "stop", "sleep", "sos", "med")   # 동작과 연결하는 명령. sleep은 비전, sos는 알람(+ 첫 번째 cue), med는 복약 확인


@dataclass(frozen=True)
class VoiceAction:
    """음성 명령 하나에 대한 동작. kind = walk / stop / sos_again (ESP32로 보냄) / sleep (비전 취침 선언) /
    sos (위급 알람) / med (복약 확인, main이 confirm_voice). bpm은 walk일 때만."""
    kind: str
    word: str
    bpm: int | None = None

    def to_line(self, msg_id: int) -> bytes:
        if self.kind == "walk":
            return sm.walk(self.bpm, msg_id)
        if self.kind == "stop":
            return sm.stop(msg_id)
        if self.kind == "sos_again":
            return sm.cue("sos_again", msg_id)
        raise ValueError(f"unknown voice action: {self.kind}")


class VoiceCommandActions:
    """CommandEvent → VoiceAction (또는 None).

    bpm_source: 지금 목표 박자(int) 또는 None(모름)을 돌려주는 함수. 실패해도 예외를 내지 않아야 한다
    (예: Supabase settings 조회 → 마지막으로 받은 값). walk 명령을 받았을 때만 부른다.
    """

    def __init__(self, bpm_source: Callable[[], int | None],
                 sleep_allowed: Callable[[], bool] = lambda: False, *, sos_window_s: float = 10.0,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.bpm_source = bpm_source
        self.sleep_allowed = sleep_allowed    # 지금 "잘게"를 받아도 되는지 (취침 시간대). 기본은 받지 않음
        self.sos_window_s = sos_window_s
        self.clock = clock
        self._sos_first: float | None = None  # 첫 번째 "도와줘"를 들은 시각
        self.ignored: dict[str, int] = {}     # 연결 안 한 명령별 횟수 (로그·통계용)

    def action_for(self, ev: CommandEvent) -> VoiceAction | None:
        if ev.command == "stop":
            return VoiceAction("stop", ev.word)
        if ev.command == "sos":
            now = self.clock()
            if command_key(ev.word) == command_key("도와줘 도와줘"):
                self._sos_first = None
                return VoiceAction("sos", ev.word)
            if self._sos_first is not None and now - self._sos_first <= self.sos_window_s:
                self._sos_first = None
                log.warning("음성 '%s' 두 번 → 위급 알람", ev.word)
                return VoiceAction("sos", ev.word)
            self._sos_first = now
            log.info("음성 '%s' 한 번 → %.0f초 안에 한 번 더 말하면 위급 알람", ev.word, self.sos_window_s)
            return VoiceAction("sos_again", ev.word)
        if ev.command == "med":
            return VoiceAction("med", ev.word)   # 대기 중인 복약 확인은 main(confirm_voice)이 판단
        if ev.command == "sleep":
            if self.sleep_allowed():
                return VoiceAction("sleep", ev.word)
            self.ignored["sleep"] = self.ignored.get("sleep", 0) + 1
            log.info("음성 '%s' → 취침 시간대(SLEEP_HOURS)가 아니거나 미설정 → 취침 선언 안 함", ev.word)
            return None
        if ev.command == "walk":
            bpm = self.bpm_source()
            if bpm is None or not sm.BPM_MIN <= bpm <= sm.BPM_MAX:
                log.warning("음성 '%s' → walk 안 보냄: 목표 박자를 모름 또는 범위 밖 (%s)", ev.word, bpm)
                return None
            return VoiceAction("walk", ev.word, bpm)
        self.ignored[ev.command] = self.ignored.get(ev.command, 0) + 1
        log.info("음성 '%s'(%s) 인식 — 동작 연결 안 함 (담당자 협의 전)", ev.word, ev.command)
        return None
