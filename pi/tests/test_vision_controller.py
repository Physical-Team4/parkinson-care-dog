"""비전 루프 (controllers/vision_controller.py, pi/main.py 연결)."""
import dataclasses

import pi.main as pi_main
from pi.app.adapters import mock
from pi.app.config import load_settings
from pi.app.controllers.vision_controller import VisionController, VisionFrame, VisionWorker, build_vision
from pi.app.models.outbox import Outbox
from pi.app.services.sync import SyncService
from pi.app.services.vision.monitor import VisionMonitor
from pi.tests.test_vision_rules import LIE, S, SETTLE, STAND, T0, pose, timeline


def make(broadcast=True, interval=0.4):
    remote = mock.MockRemote()
    sync = SyncService(Outbox(":memory:"), remote)
    monitor = VisionMonitor.from_settings(S, sync, clock=lambda: T0)
    worker = VisionWorker(mock.MockCamera(), mock.MockPoseEstimator(), maxsize=100000)   # 시험은 미리 채워 넣음
    return VisionController(worker, monitor, sync, remote, "robot:pose", interval, broadcast), remote


def feed(ctrl, frames):
    for t, people in frames:
        ctrl.worker.results.put(VisionFrame(t, people, None))


def test_worker_step_puts_result_without_frame():
    est = mock.MockPoseEstimator([[pose("standing")]])
    w = VisionWorker(mock.MockCamera(), est, clock=lambda: 12.5)
    w.step()
    fr = w.results.get_nowait()
    assert fr.t == 12.5 and len(fr.people) == 1 and fr.markers is None
    assert not any(hasattr(fr, a) for a in ("frame", "image", "jpeg"))   # 프레임은 결과에 없음


def test_worker_queue_drops_oldest_when_full():
    w = VisionWorker(mock.MockCamera(), mock.MockPoseEstimator(), maxsize=3, clock=iter(range(10)).__next__)
    for _ in range(5):
        w.step()
    assert [w.results.get_nowait().t for _ in range(3)] == [2, 3, 4]


def test_markers_only_when_wanted():
    md = mock.MockMarkerDetector()
    want = {"v": False}
    w = VisionWorker(mock.MockCamera(), mock.MockPoseEstimator(), md, lambda: want["v"])
    w.step()
    want["v"] = True
    w.step()
    a, b = w.results.get_nowait(), w.results.get_nowait()
    assert a.markers is None and b.markers == [] and md.calls == 1


def test_fall_alarm_goes_to_queue_and_pose_is_broadcast():
    ctrl, remote = make()
    frames = timeline((SETTLE, STAND), (0.5, lambda t: [pose("lying", t)]), (6, LIE))
    feed(ctrl, frames)
    assert ctrl.tick(frames[-1][0], "idle", True) == len(frames)
    assert [op.payload["p_source"] for op in remote.executed] == ["camera"]       # 낙상 알람 (대기열 경유)
    [(topic, event, payload)] = remote.broadcasts
    assert (topic, event, payload["state"]) == ("robot:pose", "pose", "lying") and len(payload["keypoints"]) == 17


def test_pose_broadcast_interval_and_off_switch():
    ctrl, remote = make(interval=0.4)
    for k in range(10):                           # 0.1초마다 tick → 0.4초마다 1번
        feed(ctrl, [(k * 0.1, STAND)])
        ctrl.tick(k * 0.1, "idle", True)
    assert len(remote.broadcasts) == 3            # 0.0, 0.4, 0.8
    off, remote2 = make(broadcast=False)
    feed(off, [(0.0, STAND)])
    off.tick(0.0, "idle", True)
    assert remote2.broadcasts == []


def test_no_broadcast_before_first_result_and_worker_error_keeps_app():
    ctrl, remote = make()
    assert ctrl.tick(0.0, None, False) == 0 and remote.broadcasts == []
    ctrl.worker.error = "RuntimeError: camera gone"
    assert ctrl.tick(1.0, None, False) == 0       # 예외 없이 계속
    assert ctrl._warned_dead


def test_build_vision_switches(tmp_path):
    base = load_settings(tmp_path / "none.env")
    sync = SyncService(Outbox(":memory:"), mock.MockRemote())
    assert build_vision(dataclasses.replace(base, vision_enabled=False), sync, mock.MockRemote(), True) is None
    assert build_vision(dataclasses.replace(base, pose_hef=None), sync, mock.MockRemote(), False) is None
    v = build_vision(base, sync, mock.MockRemote(), True)
    assert isinstance(v, VisionController) and isinstance(v.worker.camera, mock.MockCamera)


def test_main_runs_vision_in_mock_mode(tmp_path):
    settings = dataclasses.replace(load_settings(tmp_path / "none.env"), mock_hardware=True)
    built = {}
    real_build = pi_main.build

    def build(s):
        out = real_build(s)
        built["ctrl"], built["vision"] = out[1], out[4]
        return out

    pi_main.build, orig = build, pi_main.build
    try:
        pi_main.run(settings, max_seconds=1.0)
    finally:
        pi_main.build = orig
    vision = built["vision"]
    assert vision is not None and vision.worker.frames >= 5
    assert not vision.worker.alive                                   # 끝날 때 스레드 정리
    poses = [p for topic, ev, p in built["ctrl"].remote.broadcasts if topic == settings.pose_topic]
    assert poses and poses[-1]["state"] == "none"                    # mock 카메라: 사람 없음


def test_vision_max_fps_setting(tmp_path, monkeypatch):
    """VISION_MAX_FPS(기본 20) → 프레임 사이 최소 간격. 0이면 제한 없음 (2026-12-02 A: 발열·배터리)."""
    from pi.app.controllers.vision_controller import frame_interval_s
    monkeypatch.delenv("VISION_MAX_FPS", raising=False)
    assert load_settings(tmp_path / "none.env").vision_max_fps == 20.0
    assert frame_interval_s(20.0) == 0.05
    assert frame_interval_s(0) == 0.0 and frame_interval_s(None) == 0.0
    monkeypatch.setenv("VISION_MAX_FPS", "10")
    assert frame_interval_s(load_settings(tmp_path / "none.env").vision_max_fps) == 0.1
