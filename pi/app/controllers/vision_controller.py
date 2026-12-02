"""비전 루프 (담당: A). 카메라·Hailo는 작업 스레드에서, F6·F7 판정과 전송은 메인 루프에서.

- VisionWorker (스레드): camera.capture → estimator.infer (→ 잠자리 판단이 필요할 때만 마커 인식).
  프레임은 여기서 바로 버린다 (저장·전송 금지). 결과(사람 목록·시각·마커)만 큐에 넣는다.
- VisionController (메인 루프에서 tick): 큐의 결과를 차례로 VisionMonitor.update에 넣는다.
  알람은 monitor 안에서 SyncService.submit(대기열) → 끊겨도 재전송. 자세는 pose_interval_s마다
  Realtime Broadcast(대기열 없음, 실패하면 버림). 판정·전송을 메인 스레드에서 해서 SyncService(SQLite)를
  스레드 하나에서만 쓴다.
- 카메라·Hailo를 못 열면 비전만 끄고 앱은 계속 돈다 (ESP32·대시보드 기능 유지).
"""
from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from pi.app.adapters.base import Camera, MarkerDetector, MarkerObs, PersonPose, PoseEstimator, RemoteStore
from pi.app.services.sync import SyncService
from pi.app.services.vision.monitor import VisionMonitor

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class VisionFrame:
    """프레임 한 장의 인식 결과 (프레임 자체는 없음)."""
    t: float                               # 촬영 시각 (monotonic)
    people: list[PersonPose]
    markers: list[MarkerObs] | None        # 잠자리 판단이 필요할 때만, 아니면 None


class VisionWorker:
    """카메라 → 포즈 추론 스레드. 결과는 크기 제한 큐에 (가득 차면 가장 오래된 것을 버림)."""

    def __init__(self, camera: Camera, estimator: PoseEstimator, marker_detector: MarkerDetector | None = None,
                 want_markers: Callable[[], bool] = lambda: False, maxsize: int = 30,
                 clock: Callable[[], float] = time.monotonic, min_interval_s: float = 0.0) -> None:
        self.camera, self.estimator = camera, estimator
        self.marker_detector, self.want_markers = marker_detector, want_markers
        self.results: queue.Queue[VisionFrame] = queue.Queue(maxsize=maxsize)
        self.clock = clock
        self.min_interval_s = min_interval_s     # mock 카메라는 기다리지 않으므로 속도 제한 (실카메라는 프레임마다 기다림)
        self.error: str | None = None
        self.frames = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="vision", daemon=True)
        self._thread.start()

    def step(self) -> None:
        """한 프레임 처리 (스레드 루프 한 바퀴, 테스트에서 직접 부름)."""
        frame = self.camera.capture()
        t = self.clock()
        people = self.estimator.infer(frame)
        markers = None
        if self.marker_detector is not None and self.want_markers():
            markers = self.marker_detector.detect(frame)
        del frame                              # 원본 프레임 즉시 폐기
        item = VisionFrame(t, people, markers)
        while True:
            try:
                self.results.put_nowait(item)
                break
            except queue.Full:
                try:
                    self.results.get_nowait()  # 메인 루프가 밀리면 오래된 결과부터 버림
                except queue.Empty:
                    pass
        self.frames += 1

    def _run(self) -> None:
        try:
            while not self._stop.is_set():
                t0 = time.monotonic()
                self.step()
                if self.min_interval_s:
                    self._stop.wait(max(0.0, self.min_interval_s - (time.monotonic() - t0)))
        except Exception as e:                 # 카메라·Hailo 오류 → 비전만 멈춤
            self.error = f"{type(e).__name__}: {e}"
            log.exception("비전 작업 스레드 중단")

    @property
    def alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def stop(self, timeout_s: float = 2.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout_s)
        for close in (self.camera.close, self.estimator.close):
            try:
                close()
            except Exception:
                log.exception("비전 장치 닫기 실패")


class VisionController:
    """메인 루프에서 tick(now) 호출. robot_mode·esp32_ok는 RobotController에서 받는다."""

    def __init__(self, worker: VisionWorker, monitor: VisionMonitor, sync: SyncService, remote: RemoteStore,
                 pose_topic: str, pose_interval_s: float, broadcast_pose: bool = True) -> None:
        self.worker, self.monitor = worker, monitor
        self.sync, self.remote = sync, remote
        self.pose_topic, self.pose_interval_s = pose_topic, pose_interval_s
        self.broadcast_pose = broadcast_pose
        self._last_pose_s: float | None = None
        self.last_pose = None
        self._warned_dead = False
        self.nav_markers = False                # 이동 중(M6) → 프레임마다 마커 인식 (평소엔 잠자리 시간대만)
        self.last_markers: list[MarkerObs] = []
        self.last_markers_t: float | None = None
        self.last_frame_t: float | None = None   # 마지막으로 판정한 프레임 시각 (지켜보기용 사람 위치)

    def start(self) -> None:
        self.worker.start()

    def markers_for_nav(self, now_s: float, max_age_s: float = 0.5) -> list[MarkerObs]:
        """이동에 쓸 최근 마커 (오래됐으면 빈 목록 = 못 봄)."""
        if self.last_markers_t is None or now_s - self.last_markers_t > max_age_s:
            return []
        return self.last_markers

    def people_cx(self, now_s: float, max_age_s: float = 0.5) -> list[float]:
        """지금 보이는 사람들의 화면 가로 가운데 (0~1). 지켜보기(M5)가 사람 쪽으로 돌 때 쓴다."""
        if self.last_frame_t is None or now_s - self.last_frame_t > max_age_s:
            return []
        return [(p.bbox[0] + p.bbox[2]) / 2 for p in self.monitor.people]

    @property
    def fall_alarm_count(self) -> int:
        return self.monitor.fall_alarm_count

    def stop(self) -> None:
        self.worker.stop()

    def set_sleep_mode(self, on: bool, now_s: float) -> None:
        """취침 선언·해제 (음성 "잘게" 등). 메인 루프에서만 부른다 (monitor는 메인 스레드 전용)."""
        self.monitor.set_sleep_mode(on, now_s)

    def tick(self, now_s: float, robot_mode: str | None, esp32_ok: bool) -> int:
        """쌓인 인식 결과를 판정하고, 때가 되면 자세를 보낸다. 반환: 이번에 판정한 프레임 수."""
        n = 0
        while True:
            try:
                fr = self.worker.results.get_nowait()
            except queue.Empty:
                break
            self.last_pose = self.monitor.update(fr.people, fr.t, robot_mode, esp32_ok, fr.markers)
            if fr.markers is not None:
                self.last_markers, self.last_markers_t = fr.markers, fr.t
            self.last_frame_t = fr.t
            n += 1
        if self.worker.error and not self._warned_dead:
            self._warned_dead = True
            log.error("비전 꺼짐 (작업 스레드 오류: %s) → 낙상·무움직임 감지 안 됨", self.worker.error)
        if (self.broadcast_pose and self.last_pose is not None
                and (self._last_pose_s is None or now_s - self._last_pose_s >= self.pose_interval_s)):
            self._last_pose_s = now_s
            self.sync.send_now(self.remote.broadcast, self.pose_topic, "pose", self.last_pose.to_json())
        return n


def frame_interval_s(max_fps: float | None) -> float:
    """VISION_MAX_FPS → 프레임 사이 최소 간격(초). 0·None이면 제한 없음."""
    return 1.0 / max_fps if max_fps and max_fps > 0 else 0.0


def build_vision(settings, sync: SyncService, remote: RemoteStore, mock_hardware: bool,
                 nav: bool = False) -> VisionController | None:
    """설정대로 카메라·포즈 모델을 열어 VisionController를 만든다. 못 쓰면 None (경고만, 앱은 계속).
    nav=True면 마커 인식기를 같이 연다 (이동 중 같은 프레임에서 인식, M6)."""
    if not settings.vision_enabled:
        log.warning("VISION_ENABLED=false → 비전 끔 (낙상·무움직임 감지 안 됨)")
        return None
    monitor = VisionMonitor.from_settings(settings, sync)
    try:
        if mock_hardware:
            from pi.app.adapters import mock
            camera = mock.MockCamera(settings.camera_width, settings.camera_height)
            estimator = mock.MockPoseEstimator()
            markers = mock.MockMarkerDetector() if (monitor.sleep_spot_active or nav) else None
        else:
            if settings.pose_hef is None:
                log.warning("POSE_HEF 미설정 → 비전 끔 (낙상·무움직임 감지 안 됨). docs/setup.md 2-3-2")
                return None
            from pi.app.adapters.camera import PiCamera
            from pi.app.adapters.hailo import HailoPoseEstimator
            estimator = HailoPoseEstimator(settings.pose_hef, settings.pose_score_threshold,
                                           settings.pose_iou_threshold, settings.pose_max_people)
            try:
                camera = PiCamera((settings.camera_width, settings.camera_height),
                                  settings.camera_hflip, settings.camera_vflip)
            except Exception:
                estimator.close()
                raise
            markers = None
            if monitor.sleep_spot_active or nav:
                from pi.app.adapters.markers import ArucoMarkerDetector
                markers = ArucoMarkerDetector(settings.marker_dict)
    except Exception:
        log.exception("카메라·포즈 모델을 열지 못함 → 비전 끔 (앱은 계속)")
        return None
    holder: list[VisionController] = []
    worker = VisionWorker(camera, estimator, markers,
                          lambda: monitor.wants_markers or (bool(holder) and holder[0].nav_markers),
                          min_interval_s=0.1 if mock_hardware else frame_interval_s(settings.vision_max_fps))
    log.info("비전 켬: %s", "mock" if mock_hardware else settings.pose_hef.name)
    ctl = VisionController(worker, monitor, sync, remote, settings.pose_topic, settings.pose_interval_s,
                           settings.pose_broadcast)
    holder.append(ctl)
    return ctl
