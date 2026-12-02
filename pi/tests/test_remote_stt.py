"""원격 STT 어댑터 (adapters/remote_stt.py). 하드웨어·모델 없이: `pytest pi/tests/test_remote_stt.py`

localhost에 sherpa-onnx offline websocket server와 같은 프로토콜의 가짜 서버를 띄워 실제 websockets로 주고받는다.
websockets가 없으면 통신 테스트는 건너뛴다 (설정·생성 테스트는 돈다).
"""
import json
import socket
import sys
import threading
from types import SimpleNamespace

import numpy as np
import pytest

from pi.app.adapters.remote_stt import RemoteSpeechRecognizer, create_recognizer
from pi.app.config import load_settings
from pi.app.services.voice.commands import CommandRecognizer
from pi.app.services.voice.vad import Utterance

SR = 16000


def utt(seconds=0.5):
    return Utterance(1.0, 1.0 + seconds, np.full(int(seconds * SR), 0.1, np.float32), "silence", 0.9, 0.8)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class FakeServer:
    """[int32 sr][int32 bytes][float32...] 받고 JSON {"text": ...} 보냄 (C++ 서버와 같은 형식)."""

    def __init__(self, port: int, text: str = "멈춰.", reply: bool = True, delay_s: float = 0.0) -> None:
        import time

        from websockets.sync.server import serve
        self.text, self.reply, self.received = text, reply, []
        self.replies = []   # 보낼 텍스트를 차례로 바꿀 때 (비면 self.text)

        def handler(ws):
            buf = b""
            for msg in ws:
                if msg == "Done":
                    return
                buf += msg
                if len(buf) >= 8 and len(buf) >= 8 + int.from_bytes(buf[4:8], "little"):
                    sr = int.from_bytes(buf[:4], "little")
                    self.received.append((sr, np.frombuffer(buf[8:], "<f4").copy()))
                    buf = b""
                    if self.reply:
                        if delay_s:
                            time.sleep(delay_s)
                        text = self.replies.pop(0) if self.replies else self.text
                        try:
                            ws.send(json.dumps({"lang": "<|ko|>", "text": text}))
                        except Exception:   # 클라이언트가 이미 끊음
                            return

        self.srv = serve(handler, "127.0.0.1", port, max_size=None)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def stop(self) -> None:
        self.srv.shutdown()


@pytest.fixture
def port():
    pytest.importorskip("websockets")
    return free_port()


def test_recognize_protocol_and_normalize(port):
    srv = FakeServer(port, text="멈춰 주세요.")
    try:
        r = RemoteSpeechRecognizer(f"ws://127.0.0.1:{port}", timeout_s=2.0)
        audio = np.linspace(-2, 2, 8000, dtype=np.float32)   # -1~1 밖은 잘라서 보냄
        assert r.recognize(audio).text == "멈춰 주세요"     # 문장부호는 Pi local과 같은 normalize
        sr, got = srv.received[0]
        assert sr == SR and got.size == 8000 and got.min() == -1.0 and got.max() == 1.0
        # 연결 재사용
        assert r.recognize(audio).text == "멈춰 주세요" and r.stats.connects == 1 and r.stats.failures == 0
        r.close()
    finally:
        srv.stop()


def test_long_utterance_split_into_chunks(port):
    srv = FakeServer(port, text="출발")
    try:
        r = RemoteSpeechRecognizer(f"ws://127.0.0.1:{port}")
        assert r.recognize(np.zeros(6 * SR, np.float32)).text == "출발"
        assert srv.received[0][1].size == 6 * SR
    finally:
        srv.stop()


def test_command_flows_through(port):
    srv = FakeServer(port, text="멈춰.")
    try:
        res = CommandRecognizer(RemoteSpeechRecognizer(f"ws://127.0.0.1:{port}")).handle(utt())
        assert res.event is not None and res.event.command == "stop"
    finally:
        srv.stop()


def test_server_down_means_no_command(port):
    r = RemoteSpeechRecognizer(f"ws://127.0.0.1:{port}", timeout_s=0.5)
    res = CommandRecognizer(r).handle(utt())
    assert res.event is None and res.text == ""
    assert r.stats.failures == 1 and r.stats.connects == 0 and r.stats.last_error


def test_reconnects_after_server_restart(port):
    url = f"ws://127.0.0.1:{port}"
    srv = FakeServer(port, text="출발")
    r = RemoteSpeechRecognizer(url, timeout_s=1.0)
    assert r.recognize(np.zeros(SR, np.float32)).text == "출발"
    srv.stop()
    assert r.recognize(np.zeros(SR, np.float32)).text == ""      # 끊김 → 빈 결과
    srv = FakeServer(port, text="걷자")
    try:
        assert r.recognize(np.zeros(SR, np.float32)).text == "걷자"  # 다음 발화 때 다시 연결
        assert r.stats.connects == 2 and r.stats.failures == 1
    finally:
        srv.stop()


def test_no_reply_times_out(port):
    srv = FakeServer(port, reply=False)
    try:
        r = RemoteSpeechRecognizer(f"ws://127.0.0.1:{port}", timeout_s=0.3)
        assert r.recognize(np.zeros(SR, np.float32)).text == ""
        assert r.stats.failures == 1 and "Timeout" in r.stats.last_error
    finally:
        srv.stop()


def test_late_reply_is_not_used(port):
    """타임아웃 뒤 늦게 온 결과는 버린다: 그 발화는 명령 미실행, 다음 발화가 늦은 결과를 받지 않는다."""
    srv = FakeServer(port, delay_s=0.5)
    srv.replies = ["멈춰", "출발"]   # 첫 발화(늦게 옴) = 멈춰, 둘째 발화 = 출발
    try:
        r = RemoteSpeechRecognizer(f"ws://127.0.0.1:{port}", timeout_s=0.2)
        res = CommandRecognizer(r).handle(utt())
        assert res.event is None and r.stats.failures == 1
        r.timeout_s = 2.0
        res = CommandRecognizer(r).handle(utt())
        assert res.event is not None and res.event.command == "walk"   # 늦게 온 "멈춰"가 아님
        assert r.stats.connects == 2
    finally:
        srv.stop()


def test_bad_reply_is_failure():
    class Ws:
        def send(self, _):
            pass

        def recv(self, timeout):
            return "not json"

        def close(self):
            pass

    r = RemoteSpeechRecognizer("ws://x:1", connect=lambda url, t: Ws())
    assert r.recognize(np.zeros(10, np.float32)).text == "" and r.stats.failures == 1


def test_rejects_non_ws_url():
    with pytest.raises(ValueError):
        RemoteSpeechRecognizer("http://pc:6006")


def test_settings_defaults_and_env(monkeypatch):
    for k in ("STT_BACKEND", "STT_SERVER_URL", "STT_TIMEOUT_S"):
        monkeypatch.delenv(k, raising=False)
    s = load_settings()
    assert (s.stt_backend, s.stt_server_url, s.stt_timeout_s) == ("local", None, 2.0)
    monkeypatch.setenv("STT_BACKEND", " Remote ")
    monkeypatch.setenv("STT_SERVER_URL", " ws://192.168.0.10:6006 ")
    monkeypatch.setenv("STT_TIMEOUT_S", "1.5")
    s = load_settings()
    assert (s.stt_backend, s.stt_server_url, s.stt_timeout_s) == ("remote", "ws://192.168.0.10:6006", 1.5)


def test_create_recognizer_remote_does_not_load_local_model(monkeypatch):
    monkeypatch.delitem(sys.modules, "sherpa_onnx", raising=False)
    s = SimpleNamespace(stt_backend="remote", stt_server_url="ws://192.168.0.10:6006", stt_timeout_s=1.0,
                        sense_voice_model_dir=None)
    r = create_recognizer(s)
    assert isinstance(r, RemoteSpeechRecognizer) and r.timeout_s == 1.0
    assert "sherpa_onnx" not in sys.modules


def test_create_recognizer_errors(tmp_path):
    with pytest.raises(ValueError):
        create_recognizer(SimpleNamespace(stt_backend="remote", stt_server_url=None, stt_timeout_s=2.0))
    with pytest.raises(ValueError):
        create_recognizer(SimpleNamespace(stt_backend="cloud", stt_server_url=None, stt_timeout_s=2.0))
    with pytest.raises(FileNotFoundError):   # local은 기존 SenseVoiceRecognizer 그대로
        create_recognizer(SimpleNamespace(stt_backend="local", sense_voice_model_dir=tmp_path))
