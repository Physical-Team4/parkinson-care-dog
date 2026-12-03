"""PD-Dog Pi 앱 시작점 (담당: B).  실행: 레포 루트에서 `python -m pi.main`

adapter 구현(실기기/mock)을 고르고 controller·service에 주입한 뒤 메인 루프를 돈다.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone

from pi.app.adapters import mock
from pi.app.config import Settings, load_settings
from pi.app.controllers.command_controller import CommandWorker, build_rhythm
from pi.app.controllers.nav_controller import build_nav
from pi.app.controllers.robot_controller import RobotController
from pi.app.controllers.voice_guide_controller import build_voice_guide
from pi.app.controllers.vision_controller import build_vision
from pi.app.controllers.voice_controller import build_voice
from pi.app.models.outbox import Outbox
from pi.app.services.medication_sync import MedicationSync
from pi.app.services.nav.runner import RobotView
from pi.app.services.power import BatteryPolicy, PowerGuard
from pi.app.services.settings_sync import SettingsSync
from pi.app.services.sync import SyncService
from pi.app.views import serial_messages as sm
from pi.app.views.api_schemas import AlertReport

log = logging.getLogger("pd-dog")


def build(settings: Settings):
    if settings.mock_hardware:
        log.info("mock hardware mode")
        esp32 = mock.MockEsp32Link()
        remote = mock.MockRemote()
        power = mock.MockPowerMonitor()
        host = mock.MockHost()
        outbox = Outbox(":memory:")
    else:
        from pi.app.adapters.esp32_serial import SerialEsp32Link
        from pi.app.adapters.host import LinuxHost
        from pi.app.adapters.supabase_rest import SupabaseRest
        from pi.app.adapters.x1200 import X1200PowerMonitor

        if not (settings.esp32_serial_port and settings.supabase_url and settings.supabase_service_key):
            raise SystemExit("ESP32_SERIAL_PORT, SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY를 .env에 "
                             "설정하거나 PD_DOG_MOCK_HARDWARE=true로 실행하세요.")
        esp32 = SerialEsp32Link(settings.esp32_serial_port, settings.esp32_serial_baud)
        remote = SupabaseRest(settings.supabase_url, settings.supabase_service_key)
        power = X1200PowerMonitor(settings.x1200_i2c_bus, settings.x1200_i2c_addr,
                                  settings.x1200_pld_gpio, settings.x1200_pld_power_ok_level)
        host = LinuxHost()
        outbox = Outbox(settings.queue_path)
    sync = SyncService(outbox, remote, settings.queue_max_backoff_s)
    ctrl = RobotController(sync, remote, power, settings.esp32_status_timeout_s)
    ctrl.medication = MedicationSync(sync.submit, esp32.send, ctrl.next_id,
                                     settings.medication_confirm_timeout_s, settings.medication_missed_grace_s)
    settings_sync = SettingsSync(remote, esp32.send, settings.settings_poll_interval_s,
                                 settings.esp32_clock_sync_interval_s)
    policy = BatteryPolicy(settings.pi_battery_low_pct, settings.pi_battery_low_clear_pct,
                           settings.pi_battery_shutdown_pct, settings.pi_shutdown_confirm_checks,
                           settings.pi_shutdown_on_power_loss)
    guard = PowerGuard(power, esp32, sync, host, policy, ctrl.next_id)
    # 대시보드 명령 (robot_commands): 이동(M6)·리듬 보행. 명령 주고받기 스레드 하나를 같이 쓴다 (A)
    commands = CommandWorker(remote, settings.nav_poll_s, kinds=[])
    nav = build_nav(settings, remote, sync.submit, esp32.send, ctrl.next_id, worker=commands,   # 끄면 None
                    watch_enabled=lambda: settings_sync.watch_after_arrival)
    rhythm = build_rhythm(settings, commands, esp32.send, ctrl.next_id, lambda: settings_sync.target_bpm,
                          nav.cancel if nav is not None else None,
                          (lambda: nav.watching) if nav is not None else (lambda: False))
    guide = build_voice_guide(settings, commands, esp32.send, ctrl.next_id)   # F4 발성 안내 (A). 끄면 None
    if guide is not None:
        ctrl.mode_override = guide.mode_override   # 안내 중 status·이동·리듬이 "voice"로 봄
    ctrl.commands, ctrl.nav, ctrl.rhythm, ctrl.guide = commands, nav, rhythm, guide
    vision = build_vision(settings, sync, remote, settings.mock_hardware, nav=nav is not None)   # 못 쓰면 None
    return esp32, ctrl, guard, settings_sync, vision, nav


def run(settings: Settings, max_seconds: float | None = None) -> None:
    esp32, ctrl, guard, settings_sync, vision, nav = build(settings)
    voice = build_voice(settings, ctrl.remote)   # VOICE_COMMANDS_ENABLED=false(기본)면 None (B)
    started = last_hb = last_status = last_flush = last_power = last_med = time.monotonic()
    if vision is not None:
        vision.start()
    if nav is not None:
        nav.start()
    rhythm = getattr(ctrl, "rhythm", None)
    guide = getattr(ctrl, "guide", None)
    commands = getattr(ctrl, "commands", None)
    if voice is not None and guide is not None:
        voice.commands.guard = guide.mic_guard     # 안내 음성을 음성 명령으로 잘못 듣지 않게 (D-016)
    if commands is not None:
        commands.start()
    pi_power = PiPowerCache(ctrl.power)
    if voice is not None:
        try:
            voice.start()
        except Exception as e:  # noqa: BLE001 - 마이크를 못 열어도 앱은 계속
            log.warning("음성 명령 시작 실패 → 꺼진 채로 계속: %s", e)
            voice = None
    try:
        while max_seconds is None or time.monotonic() - started < max_seconds:
            if voice is not None:   # 음성 walk·stop: 네트워크 작업보다 먼저 보낸다 (B, Phase 7 일부). 잘게 → 비전
                send_voice_actions(voice, esp32, ctrl.next_id, vision, nav, guide, ctrl.sync.submit, ctrl.medication)
            now = time.monotonic()
            if now - last_power >= settings.power_check_interval_s:
                last_power = now
                if guard.tick():   # 배터리 종료 시작 → 대기열 닫고 OS 종료 요청함
                    break
            if now - last_hb >= settings.heartbeat_interval_s:
                esp32.send(sm.heartbeat())
                last_hb = now
            if not esp32.connected:   # USB 분리·MechDog 꺼짐 → 예전 status를 바로 버림 (재연결은 adapter가)
                ctrl.esp32_lost()
            if now - last_status >= settings.status_interval_s:
                ctrl.send_status()  # 실패하면 버림 (대기열 없음)
                last_status = now
            settings_sync.tick(now, ctrl.esp32_ok(now))   # 설정 바뀜·ESP32 재부팅 → settings, 10분마다 시계
            if now - last_med >= settings.medication_check_interval_s:
                ctrl.medication.tick()   # 로봇이 잊은 복약 대기 → missed
                last_med = now
            if now - last_flush >= settings.queue_flush_interval_s:
                ctrl.sync.flush()   # 끊겼던 동안 쌓인 알람·기록 재전송
                last_flush = now
            msg = esp32.read_message(timeout_s=0.05)
            if msg is not None:
                ctrl.handle_esp32_message(msg)
                if nav is not None and msg.get("t") == sm.ACK:   # 이동 nav_move의 응답 (front_cm·거절) (A)
                    nav.on_ack(msg, time.monotonic())
                if rhythm is not None and msg.get("t") == sm.ACK:   # 대시보드 보행 시작·정지 응답 (A)
                    rhythm.on_ack(msg)
                if guide is not None and msg.get("t") == sm.ACK:    # F4 첫 안내 응답 → 시작 done/failed, 거절 → 멈춤
                    guide.on_ack(msg)
            if vision is not None:   # F6·F7 판정(알람은 대기열) + 자세 Broadcast 0.4초 (A)
                vision.tick(time.monotonic(), ctrl.esp32_mode(), ctrl.esp32_ok())
            if nav is not None:      # 대시보드 이동 명령 처리 + 이동 중 nav_move (A, M6)
                tick_nav(nav, vision, ctrl, pi_power, time.monotonic())
            if guide is not None and not guide.idle:     # F4 발성 안내 (A)
                now3 = time.monotonic()
                guide.tick(now3, ctrl.esp32_ok(now3), ctrl.esp32_raw_mode(now3),
                           busy=nav is not None and (nav.active or nav.watching))
            if rhythm is not None and not rhythm.idle:   # 대시보드 보행 시작·정지 (A)
                now2 = time.monotonic()
                rhythm.tick(now2, robot_view(ctrl, pi_power, vision, now2), nav is not None and nav.active)
    finally:
        if nav is not None:
            nav.close()             # 이동 중이면 nav_stop + 결과 app_stopped
        if commands is not None:
            commands.stop()         # 남은 명령 결과 기록
        if voice is not None:
            voice.stop()
        if vision is not None:
            vision.stop()
        esp32.close()


class PiPowerCache:
    """이동 판단용 Pi 배터리 (I²C를 루프마다 읽지 않게 5초 캐시)."""

    def __init__(self, power, every_s: float = 5.0) -> None:
        self.power, self.every_s = power, every_s
        self._t: float | None = None
        self.pct: float | None = None
        self.charging: bool | None = None

    def read(self, now: float) -> tuple[float | None, bool | None]:
        if self._t is None or now - self._t >= self.every_s:
            self._t = now
            try:
                self.pct, self.charging = self.power.battery_pct(), self.power.charging()
            except Exception:  # noqa: BLE001
                self.pct, self.charging = None, None
        return self.pct, self.charging


def robot_view(ctrl, pi_power: PiPowerCache, vision, now: float) -> RobotView:
    pct, charging = pi_power.read(now)
    return RobotView(esp32_ok=ctrl.esp32_ok(now), mode=ctrl.esp32_mode(now),
                     tipped=bool(ctrl.esp32_field("robot_tipped", now)), pi_battery_pct=pct, pi_charging=charging,
                     camera_ok=vision is not None and vision.worker.alive)


def tick_nav(nav, vision, ctrl, pi_power: PiPowerCache, now: float) -> None:
    if nav.idle:                     # 대부분의 시간: 할 일 없음 (루프를 가볍게)
        if vision is not None:
            vision.nav_markers = False
        return
    robot = robot_view(ctrl, pi_power, vision, now)
    markers = vision.markers_for_nav(now) if vision is not None else []
    nav.tick(now, robot, markers, vision.fall_alarm_count if vision is not None else 0,
             vision.people_cx(now) if vision is not None else [])
    if vision is not None:
        vision.nav_markers = nav.active


def send_voice_actions(voice, esp32, next_id, vision=None, nav=None, guide=None, submit=None,
                       medication=None) -> int:
    """음성 컨트롤러 대기열의 walk·stop을 ESP32로 보내고, sleep(잘게)은 비전 취침 선언. 처리한 개수.
    med("약 먹기 완료")는 복약 대기 중일 때만 confirm_voice()로 확인 (터치와 중복 확인 방지는 MedicationSync, D-025).
    이동 중(M6)에는 "출발"(walk)을 보내지 않는다 (팀 합의 2026-12-02). "멈춰"는 항상 보낸다 (이동도 멈춤).
    지켜보기(M5) 중 "출발"은 보행 조건을 확인한 뒤 지켜보기를 끝내고(nav_stop으로 회전 정지) walk를 보낸다 (D-024)."""
    sent = 0
    for action in voice.drain():
        if action.kind == "walk" and nav is not None and nav.active:
            log.info("음성 '%s' → 이동 중이라 보행 시작 안 함", action.word)
            continue
        if action.kind == "walk" and nav is not None and nav.watching:
            if not esp32.connected:     # 보낼 수 없으면 지켜보기를 그대로 둔다
                log.warning("음성 '%s' → walk 못 보냄: ESP32 연결 없음 (지켜보기 유지)", action.word)
                continue
            nav.cancel(f"음성 '{action.word}' → 보행 시작")
            if nav.watching:
                log.warning("음성 '%s' → 지켜보기가 끝나지 않아 보행 시작 안 함", action.word)
                continue
            esp32.send(sm.nav_stop())   # 지켜보며 돌던 회전을 먼저 세운다 (돌지 않았으면 ESP32에서 무시됨)
        if action.kind == "stop" and nav is not None:
            nav.cancel(f"음성 '{action.word}'")   # ESP32 stop이 이동도 멈춤 → Pi도 nav_move를 그만 보냄
        if action.kind == "stop" and guide is not None:
            guide.stop(f"음성 '{action.word}'")
        if action.kind == "sos":       # "도와줘" 두 번 → 위급 알람 (대기열: 인터넷이 끊겨도 나중에 감)
            if submit is None:
                log.warning("음성 '%s' → 알람 못 보냄 (대기열 없음)", action.word)
                continue
            submit(AlertReport("voice", datetime.now(timezone.utc), detail={"word": action.word}).to_op())
            log.warning("음성 '%s' → 위급 알람 voice", action.word)
            sent += 1
            continue
        if action.kind == "med":      # 복약 확인: 기록·med_ack는 MedicationSync가 (대기 중이 아니면 None)
            if medication is None:
                log.warning("음성 '%s' → 복약 확인 못 함 (복약 연결 없음)", action.word)
                continue
            due = medication.confirm_voice()
            if due is None:
                log.info("음성 '%s' → 복약 대기 중이 아님 (이미 확인됐거나 알림 전) → 무시", action.word)
                continue
            log.info("음성 '%s' → 복약 %s 확인 (med_ack)", action.word, due)
            sent += 1
            continue
        if action.kind == "sleep":
            if vision is None:
                log.warning("음성 '%s' → 취침 선언 못 함: 비전 꺼짐", action.word)
                continue
            vision.set_sleep_mode(True, time.monotonic())
            log.info("음성 '%s' → 취침 선언", action.word)
            sent += 1
            continue
        if not esp32.connected:
            log.warning("음성 '%s' → %s 못 보냄: ESP32 연결 없음", action.word, action.kind)
            continue
        esp32.send(action.to_line(next_id()))
        log.info("음성 '%s' → ESP32 %s%s", action.word, action.kind, f" (bpm {action.bpm})" if action.bpm else "")
        sent += 1
    return sent


def _stop_on_sigterm(signum, frame) -> None:
    """systemd stop·재부팅은 SIGTERM을 보낸다. 기본 동작은 finally 없이 바로 끝나므로 예외로 바꿔
    run()의 정리(이동 nav_stop, 음성·비전 멈춤, 명령 결과 기록, 시리얼 닫기)가 실행되게 한다."""
    raise SystemExit(0)


def main() -> None:
    import signal
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    signal.signal(signal.SIGTERM, _stop_on_sigterm)
    log.info("PD-Dog 앱 시작")
    try:
        run(load_settings())
    finally:
        log.info("PD-Dog 앱 끝")


if __name__ == "__main__":
    main()
