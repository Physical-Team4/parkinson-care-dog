"""개발용 pose 뷰어: 노트북 브라우저에서 인식 결과(bbox·뼈대)를 실시간으로 본다. (담당 A, D-011)

    # Pi (레포 루트, pd-dog 환경)
    python -m pi.scripts.pose_viewer --hef ~/pd-dog-models/hailo8l/yolov8s_pose.hef            # 뼈대만
    python -m pi.scripts.pose_viewer --hef ~/pd-dog-models/hailo8l/yolov8s_pose.hef --video    # 카메라 화면 + 뼈대
    python -m pi.scripts.pose_viewer --markers --video                                         # + 로봇 이동 마커 표시
    python -m pi.scripts.pose_viewer --markers --video --log      # + 판정 기록 (숫자만, logs/) → python -m pi.scripts.vision_log
    python -m pi.scripts.pose_viewer --markers-only --video                                    # Hailo 없이 카메라 + 마커만
    python -m pi.scripts.pose_viewer --markers-only --video --marker-cm 12 --at-cm 100 --target-id 1
                                                       # + 터미널 Enter로 정량 측정 (3초 준비 후 10초, 반복 가능)
    # 노트북
    ssh -L 8765:127.0.0.1:8765 <user>@<pi>     → 브라우저 http://localhost:8765

영상 규칙 예외 (docs/decisions.md D-011):
- 개발용으로만. 앱 본체(pi.main)에서 import·실행하지 않는다.
- 카메라 화면은 --video를 켰을 때만 보낸다. 기본은 키포인트만.
- 디스크에 쓰지 않는다. 메모리에 최신 1장만 두고 다음 프레임이 덮어쓴다.
- 127.0.0.1에만 열어 SSH 터널로만 본다 (같은 와이파이의 다른 기기에서 접속 불가).
- 화면에 찍히는 사람은 동의한 팀원만.
"""
from __future__ import annotations

import argparse
import base64
import json
import logging
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import numpy as np

from pi.app.config import load_settings

log = logging.getLogger("pose_viewer")
PAGE = Path(__file__).with_name("pose_viewer.html")


class Latest:
    """최신 결과 1개만 메모리에 둔다 (프레임 JPEG 포함 시에도 1장)."""

    def __init__(self) -> None:
        self.cond = threading.Condition()
        self.seq = 0
        self.payload = b"{}"

    def put(self, payload: dict) -> None:
        data = json.dumps(payload).encode()
        with self.cond:
            self.seq += 1
            self.payload = data
            self.cond.notify_all()

    def wait_after(self, seq: int, timeout: float) -> tuple[int, bytes]:
        with self.cond:
            self.cond.wait_for(lambda: self.seq > seq, timeout=timeout)
            return self.seq, self.payload


def run_loop(camera, estimator, latest: Latest, encode_jpeg, stop: threading.Event, quality: int,
             min_interval_s: float = 0.0, judge=None, markers=None) -> None:
    """judge: (people, now_s) -> dict 이면 F6·F7 판정 결과를 화면에 같이 보낸다.
    markers: (frame) -> dict 이면 로봇 이동 마커 인식 결과를 같이 보낸다."""
    try:
        _loop(camera, estimator, latest, encode_jpeg, stop, quality, min_interval_s, judge, markers)
    except Exception as e:
        log.exception("추론 루프 중단")
        latest.put({"error": f"{type(e).__name__}: {e}"})


def _loop(camera, estimator, latest: Latest, encode_jpeg, stop: threading.Event, quality: int,
          min_interval_s: float, judge, markers=None) -> None:
    fps_t, fps_n, fps = time.perf_counter(), 0, 0.0
    while not stop.is_set():
        t0 = time.perf_counter()
        frame = camera.capture()
        people = estimator.infer(frame)
        marker_info = markers(frame) if markers else None
        h, w = frame.shape[:2]
        jpeg = encode_jpeg(frame, quality) if encode_jpeg else None
        del frame  # 원본 프레임 즉시 폐기 (JPEG는 latest에서 다음 프레임이 덮어씀)
        fps_n += 1
        if (now := time.perf_counter()) - fps_t >= 1.0:
            fps, fps_t, fps_n = fps_n / (now - fps_t), now, 0
        latest.put({
            "w": w, "h": h, "fps": round(fps, 1),
            "ms": round((time.perf_counter() - t0) * 1e3, 1),
            "timing": {k: round(v, 1) for k, v in getattr(estimator, "last_timing", {}).items()},
            "people": [{"bbox": [round(v, 4) for v in p.bbox], "score": round(p.score, 3),
                        "kpts": np.round(p.keypoints, 4).tolist()} for p in people],
            "jpeg": base64.b64encode(jpeg).decode() if jpeg else None,
            "judge": judge(people, t0) if judge else None,
            "markers": marker_info,
        })
        if min_interval_s:
            stop.wait(max(0.0, min_interval_s - (time.perf_counter() - t0)))


class NoPose:
    """--markers-only용: 포즈 추론 없이 항상 사람 없음 (Hailo·HEF 불필요)."""

    def infer(self, frame) -> list:
        return []

    def close(self) -> None:
        pass


class Judge:
    """F6·F7 판정을 화면 확인용으로 돌린다. 알람은 Supabase로 보내지 않고 메모리 가짜(MockRemote)에만 쌓인다.
    로봇은 정지 상태로 가정 (ESP32 연결 없이 뷰어만 켜므로)."""

    def __init__(self, settings, marker_view=None, vlog=None) -> None:
        from pi.app.adapters.mock import MockRemote
        from pi.app.models.outbox import Outbox
        from pi.app.services.sync import SyncService
        from pi.app.services.vision.monitor import VisionMonitor

        self.remote = MockRemote()
        self.monitor = VisionMonitor.from_settings(settings, SyncService(Outbox(":memory:"), self.remote))
        self.alarms: list[dict] = []
        self.marker_view = marker_view   # --markers면 같은 프레임 마커로 잠자리 판단
        self.vlog = vlog                 # --log면 판정 기록 (scripts/vision_log.py)

    def __call__(self, people, now_s: float) -> dict:
        markers = self.marker_view.last if self.marker_view else None
        pose = self.monitor.update(people, now_s, "idle", True, markers)
        while self.remote.executed:
            pl = self.remote.executed.pop(0).payload
            self.alarms.append({"at": time.strftime("%H:%M:%S"), "source": pl["p_source"],
                                "confidence": pl["p_confidence"], "detail": pl["p_detail"]})
            log.warning("판정 알람 (전송 안 함): %s", self.alarms[-1])
            if self.vlog:
                self.vlog.alarm(now_s, self.alarms[-1])
        if self.vlog:
            self.vlog.frame(now_s, people, self.monitor)
        self.alarms = self.alarms[-5:]
        return {"state": pose.state, "resting": self.monitor.resting, "sleep": self.monitor.sleep_mode,
                "still_s": round(self.monitor.no_motion.still_s(now_s)),
                "persons": [{"id": p.track_id, "state": p.state, "resting": p.resting, "focus": p.focus,
                             "spot": p.at_sleep_spot,
                             "bbox": [round(v, 4) for v in p.bbox]} for p in self.monitor.people],
                "alarms": self.alarms}


class MarkerView:
    """로봇 이동 마커를 화면 확인용으로 인식한다 (docs/navigation.md M1). 거리·방향은 설정값이 있을 때만."""

    def __init__(self, detector, marker_cm: float | None, focal_px: float | None) -> None:
        self.detector = detector
        self.marker_cm, self.focal_px = marker_cm, focal_px
        self.last = []          # 마지막 프레임 마커 (Judge가 잠자리 판단에 씀)
        self.measure = None     # --markers-only 측정 (MarkerMeasure). 같은 인식 결과를 받아 감

    def __call__(self, frame) -> dict:
        from pi.app.adapters.markers import estimate_bearing_deg, estimate_distance_cm

        found = self.detector.detect(frame)
        self.last = found
        if self.measure:
            self.measure.feed(found, self.detector.last_ms)
        def r(v, n=1):
            return None if v is None else round(v, n)
        return {"ms": round(self.detector.last_ms, 1), "list": [
            {"id": m.marker_id, "corners": np.round(m.corners, 4).tolist(), "cx": round(m.cx, 3),
             "side_px": round(m.side_px, 1),
             "dist_cm": r(estimate_distance_cm(m, self.marker_cm, self.focal_px), 0),
             "bearing_deg": r(estimate_bearing_deg(m, self.focal_px))} for m in found]}


class MarkerMeasure:
    """--markers-only 정량 측정. 뷰어 루프가 이미 인식한 결과만 모은다 (카메라·인식 추가 없음).
    계산은 marker_test.py와 같음: 인식률, 한 변·가로 위치 중앙값, 초점거리 = 한 변 × 거리 / 크기, 인식 ms."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.active, self.until, self.start_t = False, 0.0, 0.0
        self.frames, self.side, self.off, self.times = 0, {}, {}, []

    def start(self, seconds: float, now: float | None = None) -> None:
        now = time.perf_counter() if now is None else now
        with self.lock:
            self.frames, self.side, self.off, self.times = 0, {}, {}, []
            self.active, self.start_t, self.until = True, now, now + seconds

    def stop(self, now: float | None = None) -> float:
        """측정 끝. 실제 측정 시간(초)을 돌려준다."""
        now = time.perf_counter() if now is None else now
        with self.lock:
            self.active = False
            return min(now, self.until) - self.start_t

    def feed(self, found, ms: float, now: float | None = None) -> None:
        now = time.perf_counter() if now is None else now
        with self.lock:
            if not self.active or now > self.until:
                return
            self.frames += 1
            self.times.append(ms)
            for m in found:
                self.side.setdefault(m.marker_id, []).append(m.side_px)
                self.off.setdefault(m.marker_id, []).append(m.cx * 2 - 1)   # -1(왼쪽)~+1(오른쪽)

    def summary(self, elapsed_s: float, marker_cm: float | None, at_cm: float | None,
                target: int | None, note: str) -> list[str]:
        import statistics as st
        with self.lock:
            frames, side, off, times = self.frames, dict(self.side), dict(self.off), list(self.times)
        note = f"{note} (pose_viewer 스트리밍 병행)".strip()
        size = f"{marker_cm:g}cm" if marker_cm else "?"
        dist = f"{at_cm:g}cm" if at_cm else "?"
        out = ["", "=== 측정 결과: pose_viewer --markers-only, 브라우저 스트리밍 병행 (marker_test.py 단독과 FPS 다를 수 있음) ===",
               f"측정 {elapsed_s:.1f}초, {frames}프레임 ({frames / elapsed_s if elapsed_s > 0 else 0:.1f} fps)"]
        if times:
            out.append(f"마커 인식 시간: 중앙값 {st.median(times):.1f}ms, 최대 {max(times):.1f}ms (CPU)")
        if not frames:
            return out + ["프레임 0 → 뷰어 루프 오류 확인"]
        ids = [target] if target is not None else sorted(side)
        if not ids:
            return out + [f"{frames}프레임 중 마커 인식 0 → 거리·크기·조명·초점 확인"]
        rows = []
        for i in ids:
            v = side.get(i, [])
            rate = len(v) / frames * 100
            med = st.median(v) if v else None
            focal = med * at_cm / marker_cm if med and at_cm and marker_cm else None
            label = "목표 " if target is not None else ""
            out.append(f"{label}#{i}: 인식률 {rate:.0f}% ({len(v)}/{frames})"
                       + (f", 한 변 중앙값 {med:.1f}px, 가로 위치 중앙값 {st.median(off[i]):+.2f}" if v else "")
                       + (f", 초점거리 추정 {focal:.0f}px (→ .env CAMERA_FOCAL_PX)" if focal else ""))
            rows.append(f"| {size} | {dist} | {rate:.0f}% | {f'{med:.0f}' if med else '-'} | "
                        f"{f'{focal:.0f}' if focal else '-'} | {note} |")
        if target is not None:
            others = {i: len(v) for i, v in sorted(side.items()) if i != target}
            out.append("목표 외 검출: " + (", ".join(f"#{i} {n}프레임" for i, n in others.items()) or "없음"))
        return out + ["navigation.md 표에 붙일 줄:"] + rows

    def run(self, seconds: float, prep_s: float, marker_cm, at_cm, target, note) -> None:
        """준비 시간 후 seconds 동안 기록하고 결과를 터미널에 찍는다."""
        for k in range(int(prep_s), 0, -1):
            print(f"  {k}…", flush=True)
            time.sleep(1)
        print(f"측정 시작 ({seconds:g}초)", flush=True)
        self.start(seconds)
        time.sleep(seconds)
        print("\n".join(self.summary(self.stop(), marker_cm, at_cm, target, note)), flush=True)


def measure_console(measure: MarkerMeasure, args, marker_cm: float | None) -> None:
    """터미널에서 측정 시작. 뷰어는 계속 켜져 있고 여러 번 반복할 수 있다."""
    at_cm, note = args.at_cm, args.note
    while True:
        try:
            line = input(f"\n[측정] Enter=시작 (거리 {f'{at_cm:g}' if at_cm else '?'}cm, {args.seconds:g}초)"
                         " | '<거리cm> [메모]'=바꾸고 시작 | q=측정 끝(뷰어 유지) > ").strip()
        except EOFError:     # 터미널 입력 없음 (백그라운드 실행 등) → 측정 기능만 끔
            return
        if line == "q":
            print("측정 끝. 뷰어는 Ctrl+C로 끕니다.", flush=True)
            return
        if line:
            head, _, rest = line.partition(" ")
            try:
                at_cm = float(head)
            except ValueError:
                print("첫 값은 거리(cm) 숫자입니다. 예: 150 형광등 정면", flush=True)
                continue
            note = rest.strip() or note
        measure.run(args.seconds, 3, marker_cm, at_cm, args.target_id, note)


def make_handler(latest: Latest, video: bool, judge: Judge | None = None):
    page = PAGE.read_bytes()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):  # 요청마다 찍지 않음
            pass

        def _send(self, code: int, ctype: str, body: bytes) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            url = urlparse(self.path)
            if url.path == "/":
                self._send(200, "text/html; charset=utf-8", page)
            elif url.path == "/sleep" and judge is not None:   # 시험용: 취침 선언·해제 ("잘게" 대신)
                on = parse_qs(url.query).get("on", ["0"])[0] == "1"
                judge.monitor.set_sleep_mode(on, time.perf_counter())
                self._send(200, "text/plain", b"ok")
            elif url.path == "/latest":
                after = int(parse_qs(url.query).get("after", ["0"])[0])
                seq, data = latest.wait_after(after, timeout=2.0)
                self._send(200, "application/json",
                           b'{"seq":%d,"video":%s,"d":' % (seq, b"true" if video else b"false") + data + b"}")
            else:
                self._send(404, "text/plain", b"not found")

    return Handler


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--hef", type=Path, help="기본: .env POSE_HEF")
    ap.add_argument("--video", action="store_true", help="카메라 화면도 보냄 (개발용 예외, D-011)")
    ap.add_argument("--quality", type=int, default=60, help="--video JPEG 품질")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--mock", action="store_true", help="하드웨어 없이 (PC에서 화면 확인용)")
    ap.add_argument("--markers", action="store_true", help="로봇 이동 마커(ArUco) 인식·표시 (CPU 추가 사용)")
    ap.add_argument("--markers-only", action="store_true",
                    help="포즈 추론 없이 카메라 + 마커만 (Hailo·HEF 불필요, F6·F7 판정 끔)")
    ap.add_argument("--log", action="store_true",
                    help="판정 기록을 logs/vision-*.jsonl에 저장 (검출 점수·박스·번호·상태·알람, 영상 없음). 터미널 메모+Enter로 표시")
    g = ap.add_argument_group("--markers-only 측정 (터미널에서 Enter로 시작, 3초 준비)")
    g.add_argument("--marker-cm", type=float, help="인쇄한 마커 검은 사각형 한 변 (cm). 기본: .env MARKER_SIZE_CM")
    g.add_argument("--at-cm", type=float, help="카메라~마커 거리 (cm). 측정 때마다 바꿀 수 있음")
    g.add_argument("--target-id", type=int, help="목표 마커 번호 (그 외 번호는 따로 기록)")
    g.add_argument("--note", default="", help="표 비고 (조명·각도 등)")
    g.add_argument("--seconds", type=float, default=10, help="측정 시간 (기본 10초)")
    args = ap.parse_args()
    if args.target_id is not None and not 0 <= args.target_id < 50:
        ap.error("DICT_4X4_50 마커 번호는 0~49")
    if args.markers_only:
        if args.hef:
            ap.error("--markers-only는 포즈 추론을 하지 않으므로 --hef와 같이 쓸 수 없습니다.")
        args.markers = True
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    s = load_settings()

    encode_jpeg = None
    if args.mock:
        from pi.app.adapters import mock
        from pi.app.adapters.base import PersonPose
        k = np.array([[0.5, 0.2 + 0.04 * i, 0.9] for i in range(17)], np.float32)  # 대충 세로로 선 사람
        camera = mock.MockCamera(s.camera_width, s.camera_height)
        estimator = (NoPose() if args.markers_only
                     else mock.MockPoseEstimator([[PersonPose((0.4, 0.15, 0.6, 0.9), 0.9, k)]]))
    elif args.markers_only:
        from pi.app.adapters.camera import PiCamera
        estimator = NoPose()
        camera = PiCamera((s.camera_width, s.camera_height), s.camera_hflip, s.camera_vflip)
    else:
        from pi.app.adapters.camera import PiCamera
        from pi.app.adapters.hailo import HailoPoseEstimator
        hef = (args.hef or s.pose_hef)
        if hef is None:
            raise SystemExit("--hef 또는 .env POSE_HEF가 필요합니다.")
        estimator = HailoPoseEstimator(hef.expanduser(), s.pose_score_threshold,
                                       s.pose_iou_threshold, s.pose_max_people)
        camera = PiCamera((s.camera_width, s.camera_height), s.camera_hflip, s.camera_vflip)
    if args.video:
        import simplejpeg  # picamera2와 함께 apt로 설치됨
        encode_jpeg = lambda f, q: simplejpeg.encode_jpeg(f, quality=q, colorspace="RGB")  # noqa: E731
        log.warning("⚠️ --video: 카메라 화면을 SSH 터널로 보냅니다 (개발용, 저장 안 함, D-011)")

    marker_view = None
    if args.markers:
        if args.mock:
            from pi.app.adapters.mock import MockMarkerDetector
            detector = MockMarkerDetector()
        else:
            from pi.app.adapters.markers import ArucoMarkerDetector
            detector = ArucoMarkerDetector(s.marker_dict)
        marker_view = MarkerView(detector, s.marker_size_cm, s.camera_focal_px)
        if not (s.marker_size_cm and s.camera_focal_px):
            log.warning("MARKER_SIZE_CM·CAMERA_FOCAL_PX 미설정 → 마커 거리·방향 추정 끔 (M0 측정 후 .env)")

    latest, stop = Latest(), threading.Event()
    vlog = None
    if args.log and not args.markers_only:
        from pi.scripts.vision_log import VisionLog, mark_console, new_log_path
        vlog = VisionLog(new_log_path())
        threading.Thread(target=mark_console, args=(vlog,), daemon=True).start()
    elif args.log:
        log.warning("--log는 포즈 판정 기록용 → --markers-only에서는 무시")
    judge = None if args.markers_only else Judge(s, marker_view, vlog)
    if args.markers_only:
        log.info("--markers-only: 포즈 추론·F6·F7 판정 끔 (Hailo 없이 카메라 + 마커만)")
    elif s.sleep_marker_ids and not args.markers:
        log.warning("잠자리 마커가 설정돼 있지만 --markers가 꺼져 있음 → 잠자리 판단 안 함")
    worker = threading.Thread(target=run_loop, args=(camera, estimator, latest, encode_jpeg, stop, args.quality,
                                    0.1 if args.mock else 0.0, judge, marker_view),
                              daemon=True)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(latest, args.video, judge))
    server.daemon_threads = True
    worker.start()
    log.info("http://127.0.0.1:%d  (노트북: ssh -L %d:127.0.0.1:%d <user>@<pi> 후 http://localhost:%d)",
             args.port, args.port, args.port, args.port)
    if args.markers_only:   # 같은 루프의 인식 결과를 받아 측정 (카메라·인식 중복 없음)
        marker_view.measure = MarkerMeasure()
        threading.Thread(target=measure_console, args=(marker_view.measure, args, args.marker_cm or s.marker_size_cm),
                         daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        worker.join(timeout=2)
        server.server_close()
        camera.close()
        estimator.close()
        if vlog:
            vlog.close()
            print(f"기록 저장: {vlog.path} → 요약: python -m pi.scripts.vision_log", flush=True)


if __name__ == "__main__":
    main()
