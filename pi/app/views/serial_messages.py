"""Pi ↔ ESP32 시리얼 메시지 형식 (docs/serial-protocol.md 초안 v0).

형식만 정의한다. 업무 로직은 services, 송수신은 adapters/esp32_serial.py.
"""
from __future__ import annotations

import json
from typing import Any

MAX_LINE_BYTES = 256
DEBUG_PREFIX = "#"

# Pi → ESP32
HEARTBEAT = "hb"
WALK = "walk"
STOP = "stop"
SET_BPM = "bpm"
LASER = "laser"
SETTINGS = "settings"
MED_ACK = "med_ack"
SOUND = "sound"
PI_LOW = "pi_low"
SHUTDOWN = "shutdown"
SHUTDOWN_REASONS = ("battery", "power_loss")
NAV_MOVE = "nav_move"       # 로봇 이동 (docs/navigation.md §6, 합의 전 시험 구현)
NAV_STOP = "nav_stop"

# ESP32 → Pi
STATUS = "status"
TOUCH_SOS = "touch_sos"
MED_DUE = "med_due"
MED_OK = "med_ok"
MED_MISSED = "med_missed"
GAIT_END = "gait_end"
ACK = "ack"

BPM_MIN, BPM_MAX = 50, 110   # D-023 (기본 50)


def encode(t: str, msg_id: int | None = None, **fields: Any) -> bytes:
    msg: dict[str, Any] = {"t": t}
    if msg_id is not None:
        msg["id"] = msg_id
    msg.update(fields)
    line = json.dumps(msg, separators=(",", ":"), ensure_ascii=False).encode("utf-8") + b"\n"
    if len(line) > MAX_LINE_BYTES:
        raise ValueError(f"serial message too long: {len(line)} bytes")
    return line


def decode(line: bytes | str) -> dict[str, Any] | None:
    """한 줄을 메시지로. 빈 줄·디버그(#)·깨진 줄은 None."""
    if isinstance(line, bytes):
        line = line.decode("utf-8", errors="replace")
    line = line.strip()
    if not line or line.startswith(DEBUG_PREFIX):
        return None
    try:
        msg = json.loads(line)
    except json.JSONDecodeError:
        return None
    if not isinstance(msg, dict) or "t" not in msg:
        return None
    return msg


def walk(bpm: int, msg_id: int) -> bytes:
    if not BPM_MIN <= bpm <= BPM_MAX:
        raise ValueError(f"bpm must be {BPM_MIN}~{BPM_MAX}")
    return encode(WALK, msg_id, bpm=bpm)


def stop(msg_id: int) -> bytes:
    return encode(STOP, msg_id)


def heartbeat() -> bytes:
    return encode(HEARTBEAT)


def sound(track: int, msg_id: int) -> bytes:
    """ESP32 MP3 트랙 재생 (F4 발성 훈련 안내 등, D-016). ESP32는 보행 중이면 ack ok:false err "busy"."""
    if isinstance(track, bool) or not isinstance(track, int) or track < 1:
        raise ValueError("track must be an int >= 1")
    return encode(SOUND, msg_id, track=track)


def pi_low(pct: float, msg_id: int) -> bytes:
    """Pi 배터리 부족 → ESP32 경보 모드 준비 + MP3 안내."""
    return encode(PI_LOW, msg_id, pct=round(pct))


def shutdown(reason: str, msg_id: int) -> bytes:
    """Pi가 곧 꺼짐. 이후 hb가 끊기므로 ESP32는 MP3 경보 경로로 (D-001)."""
    if reason not in SHUTDOWN_REASONS:
        raise ValueError(f"reason must be one of {SHUTDOWN_REASONS}")
    return encode(SHUTDOWN, msg_id, reason=reason)


def settings(now: str | None = None, med_times: list[str] | None = None, bpm: int | None = None,
             follow_limit_cm: int | None = None) -> bytes:
    """대시보드 설정 + 시계 → ESP32. 모든 필드 선택, None은 빼고 보낸다 (now만 보내면 시계 맞추기)."""
    fields = {"now": now, "med_times": med_times, "bpm": bpm, "follow_limit_cm": follow_limit_cm}
    return encode(SETTINGS, **{k: v for k, v in fields.items() if v is not None})


def nav_move(stride: int, angle: int, ttl_ms: int, msg_id: int | None = None) -> bytes:
    """이동: stride mm(앞+), angle °(왼쪽+), ttl_ms 안에 다시 안 보내면 ESP32가 스스로 멈춤."""
    return encode(NAV_MOVE, msg_id, stride=int(stride), angle=int(angle), ttl_ms=int(ttl_ms))


def nav_stop(msg_id: int | None = None) -> bytes:
    return encode(NAV_STOP, msg_id)


def cue(what: str, msg_id: int) -> bytes:
    """짧은 현장 신호. what = "sos_again" ("도와줘" 한 번 들음 → 삐삐, 한 번 더 말하면 SOS). docs/serial-protocol.md"""
    if what not in ("sos_again",):
        raise ValueError(f"unknown cue: {what}")
    return encode("cue", msg_id, what=what)


def med_ack(due: str, msg_id: int) -> bytes:
    """복약 확인됨 (음성, 또는 이미 확인된 복약을 로봇이 다시 알릴 때) → ESP32는 조용히 대기만 끝낸다."""
    return encode(MED_ACK, msg_id, due=due)
