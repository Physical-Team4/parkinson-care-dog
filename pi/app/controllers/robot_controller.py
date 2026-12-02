"""ESP32 이벤트를 받아 서비스·Supabase로 넘기는 controller (담당: B).

계산·판정은 여기서 하지 않는다. 메시지 종류에 따라 알맞은 곳으로 전달만 한다.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from pi.app.adapters.base import PowerMonitor, RemoteError, RemoteStore
from pi.app.services.medication_sync import MedicationSync
from pi.app.services.sync import SyncService
from pi.app.views import serial_messages as sm
from pi.app.views.api_schemas import AlertReport, GaitSession, RobotStatus

log = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _count(v: Any) -> int:
    return int(v) if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0


def gait_session_from_msg(msg: dict[str, Any], received_at: datetime) -> GaitSession | None:
    """ESP32 gait_end → GaitSession (담당: C, docs/serial-protocol.md F3).
    started_ms·ended_ms는 ESP32 ticks라 벽시계가 아니다 → 끝 = 받은 시각, 시작 = 끝 − 길이."""
    started, ended = _num(msg.get("started_ms")), _num(msg.get("ended_ms"))
    if started is None or ended is None or ended < started:
        return None
    avg = _num(msg.get("avg_bpm"))
    target = msg.get("target_bpm")
    return GaitSession(
        started_at=received_at - timedelta(milliseconds=ended - started),
        ended_at=received_at,
        avg_bpm=avg,
        target_bpm=target if isinstance(target, int) and not isinstance(target, bool) else None,
        stop_count=_count(msg.get("stop_count")),
        restart_count=_count(msg.get("restart_count")),
    )


class RobotController:
    def __init__(self, sync: SyncService, remote: RemoteStore, power: PowerMonitor,
                 esp32_timeout_s: float, clock: Callable[[], datetime] = _utcnow,
                 medication: MedicationSync | None = None) -> None:
        self.sync = sync
        # F1 복약 기록 (med_due/med_ok/med_missed). main.py는 ESP32 send를 넣은 것을 주입
        self.medication = medication or MedicationSync(sync.submit, clock=clock)
        self.remote = remote
        self.power = power
        self.esp32_timeout_s = esp32_timeout_s
        self.clock = clock
        self._last_esp_status: dict[str, Any] = {}
        self._last_esp_status_at: float | None = None
        self._next_id = 1
        self._status_ok_at: float | None = None      # 진단: 마지막 status 전송 성공 (send_status)
        self._status_fails = 0
        self._status_fail_logged: float | None = None

    def next_id(self) -> int:
        msg_id = self._next_id
        self._next_id += 1
        return msg_id

    # ── ESP32 → Pi ──
    def handle_esp32_message(self, msg: dict[str, Any], now_s: float | None = None) -> None:
        now_s = time.monotonic() if now_s is None else now_s
        t = msg.get("t")
        if t == sm.STATUS:
            self._last_esp_status = msg
            self._last_esp_status_at = now_s
        elif t == sm.TOUCH_SOS:
            self.sync.submit(AlertReport("touch", self.clock()).to_op())
        elif t in (sm.MED_DUE, sm.MED_OK, sm.MED_MISSED):
            self.medication.handle(msg)       # medication_logs + 미확인 알람
        elif t == sm.GAIT_END:
            session = gait_session_from_msg(msg, self.clock())
            if session is None:
                log.warning("bad gait_end: %s", msg)
            else:
                self.sync.submit(session.to_op())   # gait_sessions (대기열: 끊겨도 나중에 보냄)
        elif t == sm.ACK:
            pass  # TODO(B): 명령별 ack 대기 처리
        else:
            log.warning("unknown esp32 message: %s", msg)

    def esp32_lost(self) -> None:
        """시리얼이 끊김 → 마지막 status를 바로 버린다 (타임아웃 3초를 기다리지 않음).
        다시 연결돼도 새 status가 올 때까지 esp32_ok=false."""
        self._last_esp_status = {}
        self._last_esp_status_at = None

    def esp32_ok(self, now_s: float | None = None) -> bool:
        """ESP32 status가 esp32_timeout_s 안에 왔는지."""
        now_s = time.monotonic() if now_s is None else now_s
        return (self._last_esp_status_at is not None
                and now_s - self._last_esp_status_at <= self.esp32_timeout_s)

    # Pi만 아는 동작 mode (예: F4 발성 안내 중 "voice"). ESP32가 대기·충전일 때만 덮어쓴다 (보행·경보·복약이 우선)
    mode_override: Callable[[], str | None] | None = None

    def esp32_raw_mode(self, now_s: float | None = None) -> str | None:
        """ESP32가 보고한 mode 그대로 (끊겼으면 None)."""
        return self._last_esp_status.get("mode") if self.esp32_ok(now_s) else None

    def esp32_mode(self, now_s: float | None = None) -> str | None:
        """로봇 mode (끊겼으면 None). 비전 F7·이동·리듬·대시보드 status가 쓴다. Pi 안내 중이면 voice."""
        mode = self.esp32_raw_mode(now_s)
        if mode in ("idle", "charging") and self.mode_override is not None:
            return self.mode_override() or mode
        return mode

    def esp32_field(self, name: str, now_s: float | None = None) -> Any:
        """최근 ESP32 status의 필드 (끊겼으면 None). 예: robot_tipped (이동 판단, A M6)."""
        return self._last_esp_status.get(name) if self.esp32_ok(now_s) else None

    # ── Pi → Supabase (2초마다, 대기열 없음) ──
    def build_status(self, now_s: float | None = None) -> RobotStatus:
        fresh = self.esp32_ok(now_s)
        esp = self._last_esp_status if fresh else {}
        return RobotStatus(
            esp32_ok=fresh,
            mode=self.esp32_mode(now_s),
            dog_battery_pct=esp.get("dog_battery_pct"),
            pi_battery_pct=self.power.battery_pct(),
            pi_charging=self.power.charging(),
            pi_temp_c=self.power.cpu_temp_c(),
            follow_distance_cm=esp.get("follow_distance_cm"),
            laser_on=esp.get("laser_on"),
            bpm=esp.get("bpm"),
            robot_tipped=esp.get("robot_tipped"),
        )

    # 진단 (2026-11-30, D): 연결돼 있는데 대시보드 "연결 끊김" 알람이 나는 원인 확인용. 동작은 예전과 같다(실패하면 버림).
    #   - 예전에는 status 전송 실패가 DEBUG 로그라 실기기에서 보이지 않았다 → 실패는 WARNING (60초에 1번), 복구는 INFO
    #   - 성공 간격이 status_gap_warn_s를 넘으면 WARNING: 메인 루프가 다른 네트워크 요청(자세 Broadcast·설정 조회·
    #     대기열 재전송, 요청당 최대 3초)에 막혔다는 뜻. 서버는 30초 넘게 status가 없으면 끊김 알람 (db 006)
    status_gap_warn_s = 6.0
    status_fail_log_s = 60.0

    def send_status(self, now_s: float | None = None) -> bool:
        now_s = time.monotonic() if now_s is None else now_s
        try:
            self.remote.insert_status(self.build_status(now_s).to_json())
        except RemoteError as e:
            self._status_fails += 1
            if self._status_fail_logged is None or now_s - self._status_fail_logged >= self.status_fail_log_s:
                self._status_fail_logged = now_s
                log.warning("status 전송 실패 %d번째 (대시보드에 연결 끊김으로 보일 수 있음): %s", self._status_fails, e)
            return False
        last_ok = self._status_ok_at
        if self._status_fails:
            log.info("status 전송 복구 (%d번 실패 뒤)", self._status_fails)
            self._status_fails, self._status_fail_logged = 0, None
        elif last_ok is not None and now_s - last_ok > self.status_gap_warn_s:
            log.warning("status 전송 간격 %.1f초 (기준 2초) — 메인 루프 지연", now_s - last_ok)
        self._status_ok_at = now_s
        return True
