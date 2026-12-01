"""ESP32 gait_end → gait_sessions (F3, 담당: C). 실행: 레포 루트에서 `pytest pi/tests`"""
from datetime import datetime, timedelta, timezone

from pi.app.adapters import mock
from pi.app.controllers.robot_controller import RobotController, gait_session_from_msg
from pi.app.models.outbox import Outbox
from pi.app.services.sync import SyncService

T0 = datetime(2026, 12, 1, 3, 0, tzinfo=timezone.utc)
MSG = {"t": "gait_end", "started_ms": 1000, "ended_ms": 181000, "avg_bpm": 95.5,
       "target_bpm": 96, "stop_count": 2, "restart_count": 1}


def test_gait_end_becomes_session_ending_when_received():
    s = gait_session_from_msg(MSG, T0)
    assert s.ended_at == T0 and s.started_at == T0 - timedelta(minutes=3)
    assert (s.avg_bpm, s.target_bpm, s.stop_count, s.restart_count) == (95.5, 96, 2, 1)


def test_gait_end_optional_and_bad_fields():
    s = gait_session_from_msg({"t": "gait_end", "started_ms": 0, "ended_ms": 5000}, T0)
    assert s.avg_bpm is None and s.target_bpm is None and s.stop_count == 0 and s.restart_count == 0
    assert gait_session_from_msg({"t": "gait_end", "started_ms": 9, "ended_ms": 5}, T0) is None
    assert gait_session_from_msg({"t": "gait_end", "ended_ms": 5}, T0) is None
    s = gait_session_from_msg({**MSG, "stop_count": -1, "target_bpm": True}, T0)
    assert s.stop_count == 0 and s.target_bpm is None


def test_controller_queues_gait_session_while_offline():
    remote = mock.MockRemote(online=False)
    sync = SyncService(Outbox(":memory:"), remote)
    ctrl = RobotController(sync, remote, mock.MockPowerMonitor(), esp32_timeout_s=3.0, clock=lambda: T0)
    ctrl.handle_esp32_message(MSG)
    ctrl.handle_esp32_message({"t": "gait_end", "started_ms": "x"})   # 잘못된 메시지는 버림
    assert len(sync.outbox) == 1

    remote.online = True
    assert sync.flush(now=10**10) == 1
    op = remote.executed[0]
    assert (op.kind, op.target) == ("insert", "gait_sessions")
    assert op.payload["ended_at"] == "2026-12-01T03:00:00+00:00"
    assert op.payload["started_at"] == "2026-12-01T02:57:00+00:00"
    assert op.payload["stop_count"] == 2 and op.payload["client_id"]
