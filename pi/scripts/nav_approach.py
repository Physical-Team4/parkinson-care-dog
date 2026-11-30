"""개발용: 마커 하나를 보고 다가가기 (담당 A, docs/navigation.md M3). pi.main과 같이 켜지 말 것 (시리얼·카메라 공유 불가).

    # Pi (레포 루트, pd-dog 환경). MechDog는 esp32/ 코드(nav_move 포함)가 올라가 있어야 함
    python -m pi.scripts.nav_approach --dry-run                 # 걷지 않고 명령만 출력 (카메라·방향 확인)
    python -m pi.scripts.nav_approach --target-id 1             # 1번 마커로 걸어감
    python -m pi.scripts.nav_approach --target-id 1 --stop-px 250 --stride 30 --invert-turn
    python -m pi.scripts.nav_approach --to bedroom --map pi/config/home_map.example.yaml --seconds 300   # 마커 경로 (M4)

- 0.2초마다 nav_move(ttl 0.6초)를 다시 보낸다. 스크립트가 멈추거나 죽으면 ESP32가 0.6초 안에 스스로 선다.
- 도착(마커가 충분히 큼)·놓침(1.5초, 처음에는 10초까지 찾음)·시간 초과·Ctrl+C → nav_stop.
- 마커를 1.5초 못 보면 (처음 시작도) 찾기: 제자리에서 ±30°로 한 바퀴 둘러보기(40초, 마지막으로 본 쪽으로)
  → 없으면 둘러볼 때 앞 초음파가 가장 멀었던(트인) 쪽으로 돌아서 8초(약 50cm) 걷기 → 다시 둘러보기 … 최대 3분.
  걷다가 앞 25cm 장애물이면 약 90° 돌아서 다른 쪽으로 (좌우 번갈아). ESP32가 거리를 안 보내면 무작위 방향.
  보이면 바로 다가가기. --no-search면 예전처럼 멈춰 기다림. 찾기를 끝까지 보려면 --seconds 240.
- 잠깐 못 봄(hold)에는 아무것도 안 보냄 → 직전 명령이 ttl 동안 이어지다 ESP32가 스스로 선다 (섰다 걸었다 방지).
- --dry-run은 도착·놓침에도 끝내지 않고 --seconds 동안 계속 출력 (로봇을 돌려 가며 방향 확인).
- --view: 브라우저로 마커 테두리·이동 명령을 본다 (카메라 영상은 보내지 않음, 검은 배경).
  노트북: ssh -L 8765:127.0.0.1:8765 <user>@<pi> → http://localhost:8765
- ESP32가 Pi 하트비트를 보고 이동을 허락하므로 1초마다 hb도 보낸다.
- 영상은 저장·전송하지 않는다 (프레임은 마커 인식 후 바로 버림).
"""
from __future__ import annotations

import argparse
import dataclasses
import logging
import time
from collections.abc import Callable
from pathlib import Path

from pi.app.config import load_settings
from pi.app.services.nav.approach import ApproachConfig, MarkerApproach, NavStep
from pi.app.views import serial_messages as sm

log = logging.getLogger("nav_approach")


REJECT_HINT = {
    "obstacle": "(앞 초음파 25cm 안에 물체 → 치우면 다시 걸음)",
    "no_pi": "(하트비트 못 받음)",
    "busy": "(리듬 보행 중)",
    "tipped": "(넘어짐)",
    "unknown": "(ESP32 코드가 예전 것 → esp32/ 다시 업로드)",
}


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
        out: Callable[[str], None] = print, stop_at_end: bool = True,
        on_step: Callable[[tuple[int, int], NavStep, float], None] | None = None) -> str:
    """반환: 끝난 이유 (done / lost / timeout / error). stop_at_end=False(--dry-run)면 도착·놓침에도 계속 출력."""
    period = 1.0 / hz
    start = last_hb = last_print = clock()
    link.send(sm.heartbeat())
    reason = "timeout"
    step: NavStep | None = None
    last_action = None
    msg_id = 0
    last_err = None
    try:
        while clock() - start < max_s:
            t0 = clock()
            if t0 - last_hb >= 1.0:
                link.send(sm.heartbeat())
                last_hb = t0
            frame = camera.capture()
            markers = detector.detect(frame)
            size = (frame.shape[1], frame.shape[0])
            del frame                          # 원본 프레임 즉시 폐기
            step = approach.step(markers, t0)
            if step.action == "move":
                msg_id += 1                     # id를 붙여야 ESP32가 ack(거절 이유: obstacle·no_pi 등)를 보낸다
                link.send(sm.nav_move(step.stride, step.angle, ttl_ms, msg_id=msg_id))
            elif step.action in ("done", "lost"):
                link.send(sm.nav_stop())
            # hold(잠깐 못 봄)은 아무것도 보내지 않는다: 걷는 중 흔들림으로 한 프레임씩 자주 놓치는데
            # 그때마다 nav_stop을 보내면 섰다 걸었다를 반복했다 (2026-11-30 실기기). 직전 명령이 ttl_ms 동안
            # 이어지고, 계속 못 보면 ESP32가 ttl로 스스로 선다. 놓침(lost)·끝에는 nav_stop.
            while (msg := link.read_message(timeout_s=0.0)) is not None:
                if msg.get("t") == sm.ACK:
                    err = None if msg.get("ok", True) else msg.get("err")
                    if "front_cm" in msg and hasattr(approach, "on_ack"):
                        approach.on_ack(msg["front_cm"], clock())   # 둘러볼 때 가장 트인 쪽 고르기
                    if err and hasattr(approach, "on_reject"):
                        approach.on_reject(err, clock())   # 찾으며 걷다 장애물 → 방향 바꾸기
                    if err != last_err:        # 바뀔 때만 (0.2초마다 같은 줄 방지)
                        out(f"  ESP32 거절: {err} {REJECT_HINT.get(err, '')}" if err else "  ESP32 다시 받음")
                        last_err = err
                elif msg.get("t") == sm.STATUS and msg.get("mode"):
                    pass
            if on_step is not None:
                on_step(size, step, t0 - start)
            if t0 - last_print >= 0.5 or step.action != last_action:   # 상태가 바뀔 때 + 0.5초마다
                last_print = t0
                last_action = step.action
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


class _RecordingDetector:
    """마커 인식 결과를 화면용으로 같이 남긴다 (프레임은 보관하지 않음)."""

    def __init__(self, detector) -> None:
        self.detector = detector
        self.found: list = []

    @property
    def last_ms(self) -> float:
        return self.detector.last_ms

    def detect(self, frame):
        self.found = self.detector.detect(frame)
        return self.found


def view_payload(size: tuple[int, int], found: list, ms: float, step: NavStep, elapsed: float) -> dict:
    """pose_viewer.html 형식 + nav (영상 없음)."""
    w, h = size
    return {
        "w": w, "h": h, "fps": 0, "ms": round(ms, 1), "timing": {}, "people": [], "jpeg": None, "judge": None,
        "markers": {"ms": round(ms, 1), "list": [
            {"id": m.marker_id, "corners": [[round(float(x), 4), round(float(y), 4)] for x, y in m.corners],
             "cx": round(m.cx, 3), "side_px": round(m.side_px, 1), "dist_cm": step.info.get("cm"),
             "bearing_deg": None}
            for m in found]},
        "nav": {"t": round(elapsed, 1), "action": step.action, "stride": step.stride, "angle": step.angle,
                "info": step.info},
    }


def start_view(detector, port: int = 8765):
    """브라우저 화면 서버 (127.0.0.1만, SSH 터널로 봄). 반환: (기록하는 detector, on_step, server)."""
    import threading
    from http.server import ThreadingHTTPServer

    from pi.scripts.pose_viewer import Latest, make_handler

    latest = Latest()
    rec = _RecordingDetector(detector)
    fps = {"t": time.monotonic(), "n": 0, "v": 0.0}

    def on_step(size, step, elapsed):
        fps["n"] += 1
        now = time.monotonic()
        if now - fps["t"] >= 1.0:
            fps["v"], fps["t"], fps["n"] = fps["n"] / (now - fps["t"]), now, 0
        payload = view_payload(size, rec.found, rec.last_ms, step, elapsed)
        payload["fps"] = round(fps["v"], 1)
        latest.put(payload)

    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(latest, False))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"화면: http://127.0.0.1:{port} (노트북: ssh -L {port}:127.0.0.1:{port} <user>@<pi>)", flush=True)
    return rec, on_step, server


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target-id", type=int, help="목표 마커 번호 (없으면 가장 큰 마커)")
    ap.add_argument("--stop-px", type=float, help="마커 한 변이 이 px 이상이면 도착 (기본: config nav_stop_side_px)")
    ap.add_argument("--stop-cm", type=float, help="거리로 도착 판단 (MARKER_SIZE_CM·CAMERA_FOCAL_PX 있을 때)")
    ap.add_argument("--stride", type=int, help="보폭 mm (기본: config nav_stride_mm)")
    ap.add_argument("--invert-turn", action="store_true", help="반대 방향으로 돌면 켜기")
    ap.add_argument("--to", help="집 지도 목적지 (방 이름 또는 마커 번호). 마커 여러 개를 이어서 감 (M4)")
    ap.add_argument("--map", help="집 지도 YAML (기본: .env NAV_HOME_MAP, ~/pd-dog-data/home_map.yaml)")
    ap.add_argument("--no-search",action="store_true", help="마커를 못 보면 돌며 찾지 않고 멈춰 기다림")
    ap.add_argument("--seconds", type=float, default=60, help="최대 시간 (기본 60초)")
    ap.add_argument("--dry-run", action="store_true", help="MechDog에 보내지 않고 출력만")
    ap.add_argument("--port", help="기본: .env ESP32_SERIAL_PORT")
    ap.add_argument("--view", action="store_true", help="브라우저 화면 (마커 테두리·이동 명령, 영상 없음). 포트 8765")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    s = load_settings()

    cfg = ApproachConfig.from_settings(s, stride_mm=args.stride, stop_side_px=args.stop_px,
                                       invert_turn=args.invert_turn or None)
    if args.no_search:
        cfg = dataclasses.replace(cfg, search_turn_deg=None)
    if args.stop_cm is not None:
        cfg = dataclasses.replace(cfg, stop_cm=args.stop_cm)
    if not (cfg.marker_cm and cfg.focal_px):
        cfg = dataclasses.replace(cfg, stop_cm=None)   # 거리 추정 불가 → 크기(px)로 도착
    if args.to is not None:
        from pi.app.services.nav.home_map import HomeMap
        from pi.app.services.nav.route import RouteNavigator
        map_path = Path(args.map) if args.map else s.nav_home_map
        if map_path is None or not map_path.is_file():
            raise SystemExit(f"집 지도 없음: {map_path} (예시: pi/config/home_map.example.yaml, .env NAV_HOME_MAP 또는 --map)")
        home = HomeMap.load(map_path)
        try:
            approach = RouteNavigator(cfg, home, args.to)
        except ValueError as e:
            raise SystemExit(str(e)) from None
        print(f"목적지 {args.to} → 마커 {home.label(approach.goal)} (지도 {map_path})")
    else:
        approach = MarkerApproach(cfg, args.target_id)

    from pi.app.adapters.camera import PiCamera
    from pi.app.adapters.markers import ArucoMarkerDetector
    camera = PiCamera((s.camera_width, s.camera_height), s.camera_hflip, s.camera_vflip)
    detector = ArucoMarkerDetector(s.marker_dict)
    on_step, server = None, None
    if args.view:
        detector, on_step, server = start_view(detector)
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
            stop_at_end=not args.dry_run, on_step=on_step)
    finally:
        link.close()
        camera.close()
        if server is not None:
            server.shutdown()


if __name__ == "__main__":
    main()
