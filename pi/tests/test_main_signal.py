"""systemd stop(SIGTERM) → 정리하고 끝나는지 (pi/main.py)."""
import dataclasses

import pytest

import pi.main as pi_main
from pi.app.config import load_settings


def test_sigterm_handler_raises_system_exit():
    with pytest.raises(SystemExit):
        pi_main._stop_on_sigterm(15, None)


def test_system_exit_in_loop_still_cleans_up(monkeypatch, tmp_path):
    """루프 중 SystemExit(=SIGTERM) → finally에서 명령 결과 기록·ESP32 닫기가 실행된다."""
    settings = dataclasses.replace(load_settings(tmp_path / "none.env"), mock_hardware=True,
                                   nav_home_map=tmp_path / "none.yaml")
    built = {}
    real_build = pi_main.build

    def build(s):
        out = real_build(s)
        built["ctrl"] = out[1]
        out[0].close = lambda: built.__setitem__("closed", True)
        return out

    calls = {"n": 0}

    def boom(*a, **k):
        calls["n"] += 1
        if calls["n"] > 3:
            raise SystemExit(0)

    monkeypatch.setattr(pi_main, "build", build)
    monkeypatch.setattr(pi_main, "tick_nav", boom)
    with pytest.raises(SystemExit):
        pi_main.run(settings, max_seconds=5.0)
    assert built.get("closed")
    assert built["ctrl"].remote.rooms == []             # 명령 스레드가 끝나며 마지막 회차(방 목록 등)를 기록
