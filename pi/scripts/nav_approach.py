"""개발용: 마커 하나를 보고 다가가기 (담당 A, docs/navigation.md M3). pi.main과 같이 켜지 말 것 (시리얼·카메라 공유 불가).

    # Pi (레포 루트, pd-dog 환경). MechDog는 esp32/ 코드(nav_move 포함)가 올라가 있어야 함
    python -m pi.scripts.nav_approach --dry-run                 # 걷지 않고 명령만 출력 (카메라·방향 확인)
    python -m pi.scripts.nav_approach --target-id 1             # 1번 마커로 걸어감
    python -m pi.scripts.nav_approach --target-id 1 --stop-px 250 --stride 30 --invert-turn

- 0.2초마다 nav_move(ttl 0.6초)를 다시 보낸다. 스크립트가 멈추거나 죽으면 ESP32가 0.6초 안에 스스로 선다.
- 도착(마커가 충분히 큼)·놓침(1.5초, 처음에는 10초까지 찾음)·시간 초과·Ctrl+C → nav_stop.
- --dry-run은 도착·놓침에도 끝내지 않고 --seconds 동안 계속 출력 (로봇을 돌려 가며 방향 확인).
- ESP32가 Pi 하트비트를 보고 이동을 허락하므로 1초마다 hb도 보낸다.
- 영상은 저장·전송하지 않는다 (프레임은 마커 인식 후 바로 버림).
"""
from __future__ import annotations

import argparse
import dataclasses
import logging
import time
from collections.abc import Callable

from pi.app.config import load_settings
from pi.app.services.nav.approach import ApproachConfig, MarkerApproach, NavStep
from pi.app.views import serial_messages as sm

log = logging.getLogger("nav_approach")


class PrintLink:
    """--dry-run: 보내는 대신 출력."""

    connected = True

    def __init__(self) -> None:
        self.sent: list[bytes] = []

    def send(self, line: bytes) -> None:
        self.sent.append(line)

    def read_message(self, timeout_s: float):
        return None

    def close(self) -> None:
        pass


def run(camera, detector, link, approach: MarkerApproach, *, hz: float, ttl_ms: int, max_s: float,
        clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
        out: Callable[[str], None] = print, stop_at_end: bool = True) -> str:
    """반환: 끝난 이유 (done / lost / timeout / error). stop_at_end=False(--dry-run)면 도착·놓침에도 계속 출력."""
    period = 1.0 / hz
    start = last_hb = last_print = clock()
    link.send(sm.heartbeat())
    reason = "timeout"
    step: NavStep | None = None
    try:
        while clock() - start < max_s:
            t0 = clock()
            if t0 - last_hb >= 1.0:
                link.send(sm.heartbeat())
                last_hb = t0
            frame = camera.capture()
            markers = detector.detect(frame)
            del frame
            step = approach.step(markers, t0)
            if step.action == "move":
                link.send(sm.nav_move(step.stride, step.angle, ttl_ms))
            else:
                link.send(sm.nav_stop())
            while (msg := link.read_message(timeout_s=0.0)) is not None:
                if msg.get("t") == sm.ACK and not msg.get("ok", True):
                    out(f"  ESP32 거절: {msg.get('err')}")
                elif msg.get("t") == sm.STATUS and msg.get("mode"):
                    pass
            if t0 - last_print >= 0.5 or step.action in ("done", "lost"):
                last_print = t0
                out(f"{t0 - start:5.1f}s {step.action:5s} stride={step.stride:3d} angle={step.angle:+3d} {step.info}")
            if step.action in ("done", "lost") and stop_at_end:
                reason = step.action
                break
            sleep(max(0.0, period - (clock() - t0)))
    except KeyboardInterrupt:
        reason = "stopped"
    except Exception:
        log.exception("이동 중 오류")
        reason = "error"
    finally:
        link.send(sm.nav_stop())
    out({"done": "✅ 도착", "lost": "마커를 놓쳐서 멈춤", "timeout": "시간 초과로 멈춤",
         "stopped": "Ctrl+C로 멈춤", "error": "오류로 멈춤"}[reason])
    return reason


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target-id", type=int, help="목표 마커 번호 (없으면 가장 큰 마커)")
    ap.add_argument("--stop-px", type=float, help="마커 한 변이 이 px 이상이면 도착 (기본: config nav_stop_side_px)")
    ap.add_argument("--stop-cm", type=float, help="거리로 도착 판단 (MARKER_SIZE_CM·CAMERA_FOCAL_PX 있을 때)")
    ap.add_argument("--stride", type=int, help="보폭 mm (기본: config nav_stride_mm)")
    ap.add_argument("--invert-turn", action="store_true", help="반대 방향으로 돌면 켜기")
    ap.add_argument("--seconds", type=float, default=60, help="최대 시간 (기본 60초)")
    ap.add_argument("--dry-run", action="store_true", help="MechDog에 보내지 않고 출력만")
    ap.add_argument("--port", help="기본: .env ESP32_SERIAL_PORT")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    s = load_settings()

    cfg = ApproachConfig.from_settings(s, stride_mm=args.stride, stop_side_px=args.stop_px,
                                       invert_turn=args.invert_turn or None)
    if args.stop_cm is not None:
        cfg = dataclasses.replace(cfg, stop_cm=args.stop_cm)
    if not (cfg.marker_cm and cfg.focal_px):
        cfg = dataclasses.replace(cfg, stop_cm=None)   # 거리 추정 불가 → 크기(px)로 도착
    approach = MarkerApproach(cfg, args.target_id)

    from pi.app.adapters.camera import PiCamera
    from pi.app.adapters.markers import ArucoMarkerDetector
    camera = PiCamera((s.camera_width, s.camera_height), s.camera_hflip, s.camera_vflip)
    detector = ArucoMarkerDetector(s.marker_dict)
    if args.dry_run:
        link = PrintLink()
    else:
        from pi.app.adapters.esp32_serial import SerialEsp32Link
        port = args.port or s.esp32_serial_port
        if not port:
            raise SystemExit("--port 또는 .env ESP32_SERIAL_PORT가 필요합니다.")
        link = SerialEsp32Link(port, s.esp32_serial_baud)
        time.sleep(1.0)     # 포트 열림·ESP32가 hb를 받을 시간
    print(f"목표 마커 {args.target_id if args.target_id is not None else '(가장 큰 것)'}, "
          f"도착: {'%.0fcm' % cfg.stop_cm if cfg.stop_cm else '%.0fpx' % cfg.stop_side_px}, 보폭 {cfg.stride_mm}mm"
          f"{', 실제로 걷지 않음 (dry-run)' if args.dry_run else ''}. Ctrl+C로 멈춤")
    try:
        run(camera, detector, link, approach, hz=s.nav_hz, ttl_ms=s.nav_ttl_ms, max_s=args.seconds,
            stop_at_end=not args.dry_run)
    finally:
        link.close()
        camera.close()


if __name__ == "__main__":
    main()
