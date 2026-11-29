"""마이크 입력 (adapters/audio_dsp.py, microphone.py, mock.MockMicrophone). 하드웨어 없이 가짜 sounddevice로."""
import logging

import numpy as np
import pytest

from pi.app.adapters import audio_dsp
from pi.app.adapters.audio_dsp import ChunkBuilder, StreamResampler, apply_gain
from pi.app.adapters.base import MicrophoneError
from pi.app.adapters.microphone import UsbMicrophone, find_input_device
from pi.app.adapters.mock import MockMicrophone
from pi.app.config import load_settings
from pi.scripts import voice_check


def sine(freq, rate, seconds, amp=0.5):
    return (amp * np.sin(2 * np.pi * freq * np.arange(int(rate * seconds)) / rate)).astype(np.float32)


def rms_db(x):
    return 20 * np.log10(np.sqrt(np.mean(np.asarray(x, np.float64) ** 2)) + 1e-12)


def run_blocks(rs, x, sizes):
    out, i, j = [], 0, 0
    while i < x.size:
        n = sizes[j % len(sizes)]
        out.append(rs.process(x[i:i + n]))
        i, j = i + n, j + 1
    return np.concatenate(out)


# ── 샘플링 변환 ──
@pytest.mark.parametrize("rate", [48000, 44100])
def test_resample_sample_count(rate):
    x = sine(440, rate, 3.0)
    out = StreamResampler(rate).process(x)
    assert abs(out.size - 3.0 * 16000) <= 1


@pytest.mark.parametrize("rate", [48000, 44100])
def test_resample_blocks_match_one_shot(rate):
    """블록 크기가 제각각이어도 한 번에 바꾼 것과 같다 (경계 연속성, 샘플 수)."""
    x = sine(523, rate, 2.0) + sine(3100, rate, 2.0, 0.2)
    whole = StreamResampler(rate).process(x)
    blocks = run_blocks(StreamResampler(rate), x, [round(rate * 0.1), 1, 777, 4410, 3, 2000])
    assert blocks.size == whole.size
    np.testing.assert_allclose(blocks, whole, atol=1e-5)
    # 경계에서 튀지 않음: 이웃 샘플 차이가 신호 최대 기울기 수준
    assert np.max(np.abs(np.diff(blocks[400:]))) < 0.5


@pytest.mark.parametrize("rate", [48000, 44100])
def test_resample_passband_and_alias(rate):
    skip = 400  # 필터 시작 구간
    passed = StreamResampler(rate).process(sine(1000, rate, 1.0))[skip:]
    assert rms_db(passed) == pytest.approx(rms_db(sine(1000, rate, 1.0)), abs=0.5)
    # 16kHz 나이퀴스트(8kHz) 위 성분은 접혀 들어오지 않아야 함
    alias = StreamResampler(rate).process(sine(11000, rate, 1.0))[skip:]
    assert rms_db(alias) - rms_db(sine(11000, rate, 1.0)) < -40


def test_resample_passthrough_16k():
    x = sine(440, 16000, 0.5)
    np.testing.assert_array_equal(StreamResampler(16000).process(x), x)


def test_resample_reset_clears_state():
    a, b = sine(700, 48000, 0.3), sine(1300, 48000, 0.3)
    rs = StreamResampler(48000)
    rs.process(a)
    rs.reset()
    np.testing.assert_array_equal(rs.process(b), StreamResampler(48000).process(b))


def test_resample_rejects_upsampling():
    with pytest.raises(ValueError):
        StreamResampler(8000)


# ── 증폭: 원본은 그대로 ──
def test_gain_only_on_speech_path():
    raw = sine(440, 48000, 0.5, amp=0.3)
    raw_copy = raw.copy()
    c1 = ChunkBuilder(48000, 1.0).build(raw, t=0.0)
    c5 = ChunkBuilder(48000, 5.0).build(raw, t=0.0)
    np.testing.assert_array_equal(raw, raw_copy)            # 입력을 바꾸지 않음
    np.testing.assert_array_equal(c5.raw, raw)               # F4용 원본 = 증폭 없음
    np.testing.assert_array_equal(c5.audio_16k, c1.audio_16k)
    np.testing.assert_allclose(c5.speech_16k, np.clip(c1.audio_16k * 5, -1, 1), atol=1e-6)
    assert c1.gain_clip_ratio == 0.0
    # 0.3 × 5 = 1.5 → |sin| > 1/1.5 인 비율 = 1 - (2/π)·asin(2/3) ≈ 0.535
    assert c5.gain_clip_ratio == pytest.approx(1 - 2 / np.pi * np.arcsin(2 / 3), abs=0.02)
    assert np.max(np.abs(c5.speech_16k)) <= 1.0


def test_clip_ratio_and_gain_validation():
    y, r = apply_gain(np.array([0.1, 0.5, -0.6], np.float32), 2.0)
    assert r == pytest.approx(1 / 3)
    np.testing.assert_allclose(y, [0.2, 1.0, -1.0])
    assert audio_dsp.clip_ratio(np.array([1.0, -1.0, 0.2, 0.0], np.float32)) == 0.5
    with pytest.raises(ValueError):
        ChunkBuilder(48000, 0.0)


def test_chunk_builder_marks_gaps():
    b = ChunkBuilder(48000, 1.0)
    first = b.build(np.zeros(4800, np.float32), t=0.0)
    second = b.build(np.zeros(4800, np.float32), t=0.1)
    gap = b.build(np.zeros(4800, np.float32), t=0.3, dropped_frames=4800)
    assert first.after_reconnect and not first.continuous
    assert second.continuous and second.seq == 1
    assert gap.dropped_frames == 4800 and not gap.continuous


# ── 가짜 sounddevice ──
class Flags:
    def __init__(self, overflow=False):
        self.input_overflow = overflow


class FakeStream:
    def __init__(self, sd, kw):
        self.sd, self.kw, self.active = sd, kw, False
        self.callback = kw["callback"]

    def start(self):
        self.active = True
        for block in self.sd.auto_blocks:     # record() 시험용: 시작하자마자 들어오는 입력
            self.feed(block)

    def stop(self):
        self.active = False

    def close(self):
        self.active = False

    def feed(self, block, overflow=False):
        self.callback(np.asarray(block, np.float32).reshape(-1, 1), len(block), None, Flags(overflow))


class FakeSD:
    def __init__(self, devices):
        self.devices = devices
        self.streams = []
        self.fail_open = False
        self.auto_blocks = []

    def query_devices(self):
        return list(self.devices)

    def InputStream(self, **kw):
        if self.fail_open:
            raise RuntimeError("PortAudio: device unavailable")
        s = FakeStream(self, kw)
        self.streams.append(s)
        return s


DEVICES = [
    {"name": "AB13X USB Audio: - (hw:2,0)", "max_input_channels": 0, "default_samplerate": 48000.0},  # 출력만
    {"name": "Built-in", "max_input_channels": 2, "default_samplerate": 44100.0},
    {"name": "AB13X USB Audio: - (hw:2,0) in", "max_input_channels": 1, "default_samplerate": 48000.0},
]


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def make_mic(sd=None, **kw):
    sd = sd or FakeSD(DEVICES)
    clock = Clock()
    kw = {"block_s": 0.1, "queue_max_s": 0.5, "reconnect_interval_s": 2.0, "stall_timeout_s": 2.0, **kw}
    return UsbMicrophone("ab13x", sd=sd, clock=clock, **kw), sd, clock


def test_find_input_device_by_name_and_index():
    assert find_input_device(DEVICES, "ab13x") == 2          # 출력 전용 장치는 건너뜀
    assert find_input_device(DEVICES, "1") == 1
    with pytest.raises(MicrophoneError):
        find_input_device(DEVICES, "없는마이크")
    with pytest.raises(MicrophoneError):
        find_input_device(DEVICES, 0)                        # 입력 채널 없음


def test_stream_chunks_48k_with_gain():
    mic, sd, _ = make_mic(gain=5.0)
    mic.start()
    assert mic.connected and mic.raw_rate == 48000
    assert sd.streams[0].kw["samplerate"] == 48000 and sd.streams[0].kw["blocksize"] == 4800
    blocks = [sine(440, 48000, 0.1, amp=0.1) for _ in range(3)]
    for b in blocks:
        sd.streams[0].feed(b)
    chunks = [mic.read(0.01) for _ in range(3)]
    assert chunks[0].after_reconnect and chunks[1].continuous and chunks[2].continuous
    np.testing.assert_array_equal(chunks[1].raw, blocks[1])
    out = np.concatenate([c.audio_16k for c in chunks])
    np.testing.assert_allclose(out, StreamResampler(48000).process(np.concatenate(blocks)), atol=1e-5)
    assert chunks[1].gain == 5.0 and chunks[1].gain_clip_ratio == 0.0
    assert mic.read(0.01) is None                            # 더 없음


def test_queue_overflow_drops_oldest_and_reports():
    mic, sd, _ = make_mic(queue_max_s=0.3)
    mic.start()
    blocks = [np.full(4800, i / 10, np.float32) for i in range(5)]   # 0.5초 > 버퍼 0.3초
    for b in blocks:
        sd.streams[0].feed(b)
    c = mic.read(0.01)
    assert c.raw[0] == pytest.approx(0.2)                    # 0·1번째 덩어리는 버려짐
    assert c.dropped_frames == 9600 and not c.continuous
    assert mic.stats().queue_dropped_frames == 9600
    assert mic.read(0.01).dropped_frames == 0


def test_input_overflow_flag():
    mic, sd, _ = make_mic()
    mic.start()
    sd.streams[0].feed(np.zeros(4800), overflow=True)
    c = mic.read(0.01)
    assert c.overflow and mic.stats().overflow_count == 1


def test_missing_device_retries_until_available(caplog):
    sd = FakeSD([DEVICES[1]])                               # AB13X 없음
    mic, _, clock = make_mic(sd=sd)
    with caplog.at_level(logging.WARNING):
        mic.start()                                          # 예외 없이
    assert not mic.connected and "마이크 열기 실패" in caplog.text
    assert mic.read(0.01) is None
    sd.devices = DEVICES                                     # 꽂음
    clock.t = 1.0
    assert mic.read(0.01) is None and not mic.connected      # 재시도 간격 전
    clock.t = 2.5
    mic.read(0.01)
    assert mic.connected and mic.stats().open_failures == 1


def test_reconnect_resets_buffers_and_filter():
    mic, sd, clock = make_mic(queue_max_s=0.2)
    mic.start()
    old = sd.streams[0]
    old.feed(sine(300, 48000, 0.1))
    mic.read(0.01)                                           # 필터에 이전 소리가 남음
    for _ in range(3):
        old.feed(sine(300, 48000, 0.1))                      # 버퍼 초과 → 누락 표시가 쌓임
    old.active = False                                       # USB 분리
    while mic.read(0.01) is not None:                        # 끊기기 전 입력은 그대로 전달
        pass
    assert not mic.connected
    old.feed(np.ones(4800))                                  # 끊긴 스트림의 늦은 콜백 → 버림
    assert not mic._queue and mic._pending_dropped == 0
    clock.t = 3.0
    assert mic.read(0.01) is None                            # 이 호출에서 다시 엶 (아직 데이터 없음)
    assert mic.connected and len(sd.streams) == 2
    new_block = sine(900, 48000, 0.1)
    sd.streams[1].feed(new_block)
    c = mic.read(0.01)
    assert c.after_reconnect and c.seq == 0 and c.dropped_frames == 0
    np.testing.assert_array_equal(c.raw, new_block)
    np.testing.assert_array_equal(c.audio_16k, StreamResampler(48000).process(new_block))   # 필터 새로
    assert mic.stats().reconnects == 1


def test_stall_detected():
    mic, _, clock = make_mic(stall_timeout_s=2.0)
    mic.start()
    clock.t = 2.5                                            # 열려 있지만 입력 없음
    assert mic.read(0.01) is None and not mic.connected


def test_open_failure_does_not_raise():
    sd = FakeSD(DEVICES)
    sd.fail_open = True
    mic, _, _ = make_mic(sd=sd)
    mic.start()
    assert not mic.connected and mic.stats().open_failures == 1


def test_low_device_rate_rejected_without_crash():
    sd = FakeSD([{"name": "AB13X", "max_input_channels": 1, "default_samplerate": 8000.0}])
    mic, _, _ = make_mic(sd=sd)
    mic.start()
    assert not mic.connected


@pytest.mark.parametrize("rate", [48000, 44100])
def test_record_returns_16k_without_gain(rate):
    sd = FakeSD([{"name": "AB13X", "max_input_channels": 1, "default_samplerate": float(rate)}])
    x = sine(440, rate, 0.6, amp=0.3)
    blk = round(rate * 0.1)
    sd.auto_blocks = [x[i:i + blk] for i in range(0, x.size, blk)]
    mic, _, _ = make_mic(sd=sd, gain=5.0, queue_max_s=1.0)
    y = mic.record(0.5)
    assert y.dtype == np.float32 and y.size == 8000
    np.testing.assert_allclose(y, StreamResampler(rate).process(x)[:8000], atol=1e-5)   # 증폭 없음
    assert not mic.connected                                 # 끝나면 닫음


def test_record_while_streaming_is_error():
    mic, _, _ = make_mic()
    mic.start()
    with pytest.raises(RuntimeError):
        mic.record(0.1)


def test_record_fails_when_no_input(monkeypatch):
    sd = FakeSD([DEVICES[1]])
    mic, _, _ = make_mic(sd=sd, stall_timeout_s=0.1)
    times = iter(np.arange(0, 100, 0.5))
    monkeypatch.setattr("pi.app.adapters.microphone.time.monotonic", lambda: next(times))
    monkeypatch.setattr("pi.app.adapters.microphone.time.sleep", lambda s: None)
    with pytest.raises(MicrophoneError):
        mic.record(0.5)


# ── 설정 ──
def test_settings_mic_defaults(monkeypatch, tmp_path):
    for k in ("MIC_DEVICE", "MIC_SAMPLE_RATE", "MIC_GAIN"):
        monkeypatch.delenv(k, raising=False)
    s = load_settings(tmp_path / "none.env")
    assert s.mic_device is None and s.mic_sample_rate is None and s.mic_gain == 1.0
    assert UsbMicrophone.from_settings(s) is None            # 미설정 → 끔


def test_settings_mic_from_env(monkeypatch, tmp_path):
    monkeypatch.setenv("MIC_DEVICE", " AB13X ")
    monkeypatch.setenv("MIC_SAMPLE_RATE", "48000")
    monkeypatch.setenv("MIC_GAIN", "5")
    s = load_settings(tmp_path / "none.env")
    assert (s.mic_device, s.mic_sample_rate, s.mic_gain) == ("AB13X", 48000, 5.0)
    mic = UsbMicrophone.from_settings(s, sd=FakeSD(DEVICES), gain=2.0)   # 스크립트 덮어쓰기
    assert mic.device == "AB13X" and mic.gain == 2.0 and mic.requested_rate == 48000


# ── 가짜 마이크 ──
def test_mock_record_backward_compatible():
    y = MockMicrophone(amplitude=0.5).record(1.0)
    t = np.arange(16000) / 16000
    np.testing.assert_array_equal(y, (0.5 * np.sin(2 * np.pi * 220 * t)).astype(np.float32))
    assert MockMicrophone().record(0.25).size == 4000 and not MockMicrophone().record(0.1).any()


def test_mock_streaming_48k_gap_and_reconnect():
    mic = MockMicrophone(amplitude=0.3, raw_rate=48000, gain=5.0)
    assert mic.read() is None                                # start 전
    mic.start()
    a, b = mic.read(), mic.read()
    assert a.raw.size == 4800 and a.audio_16k.size >= 1590 and b.continuous
    assert np.max(np.abs(a.raw)) <= 0.3 + 1e-6 and b.gain_clip_ratio > 0.3
    mic.drop_next(4800)
    assert mic.read().dropped_frames == 4800
    mic.overflow_next()
    assert mic.read().overflow
    mic.disconnect()
    assert mic.read() is None and not mic.connected
    mic.reconnect()
    c = mic.read()
    assert c.after_reconnect and c.seq == 0
    st = mic.stats()
    assert st.queue_dropped_frames == 4800 and st.overflow_count == 1 and st.reconnects == 1


def test_mock_record_44k_length():
    assert MockMicrophone(amplitude=0.2, raw_rate=44100).record(0.5).size == 8000


# ── voice_check (출력 계산만) ──
def test_voice_check_window_line():
    b = ChunkBuilder(48000, 5.0)
    w = voice_check.Window()
    w.add(b.build(sine(440, 48000, 0.1, amp=0.3), t=0.0))
    w.add(b.build(sine(440, 48000, 0.1, amp=0.3), t=0.1, dropped_frames=10))
    line = w.line(connected=True)
    assert "원본 RMS" in line and "버림 10샘플" in line and "연결됨" in line
    assert voice_check.Window().line(connected=False).startswith("입력 없음")


# ── 장치 목록 갱신 (PortAudio 재초기화) ──
class CachingFakeSD(FakeSD):
    """PortAudio처럼 초기화 때의 장치 목록을 계속 돌려준다. 실제 장치(system)와 번호가 어긋나면 열기 실패."""

    def __init__(self, devices):
        super().__init__(devices)
        self.system = list(devices)
        self.cached = list(devices)
        self.calls = []
        self.fail_init = False

    def query_devices(self):
        if self.cached is None:
            raise RuntimeError("PortAudio not initialized")
        return list(self.cached)

    def InputStream(self, **kw):
        if self.cached is None:
            raise RuntimeError("PortAudio not initialized")
        idx = kw["device"]
        if idx >= len(self.system) or self.system[idx]["name"] != self.cached[idx]["name"]:
            raise RuntimeError(f"Cannot get card index for {idx}")
        return super().InputStream(**kw)

    def _terminate(self):
        self.calls.append(("terminate", [s.active for s in self.streams]))
        self.cached = None

    def _initialize(self):
        self.calls.append(("initialize", None))
        if self.fail_init:
            raise RuntimeError("Error initializing PortAudio")
        self.cached = list(self.system)


BUILTIN = {"name": "Built-in", "max_input_channels": 2, "default_samplerate": 44100.0}
OTHER = {"name": "USB Camera Mic", "max_input_channels": 1, "default_samplerate": 48000.0}
AB13X = {"name": "AB13X USB Audio: - (hw:2,0)", "max_input_channels": 1, "default_samplerate": 48000.0}


def unplug(mic, sd, clock):
    sd.streams[-1].active = False          # USB 분리 → 스트림 멈춤
    sd.system = [BUILTIN]
    assert mic.read(0.01) is None and not mic.connected


def test_reconnect_after_device_number_change():
    sd = CachingFakeSD([BUILTIN, AB13X])
    mic, _, clock = make_mic(sd=sd)
    mic.start()
    assert sd.streams[0].kw["device"] == 1 and sd.calls == []   # 첫 열기는 갱신 안 함
    unplug(mic, sd, clock)
    sd.system = [BUILTIN, OTHER, AB13X]                          # 다른 포트·다른 번호로 다시 꽂힘
    clock.t = 3.0
    mic.read(0.01)
    assert mic.connected and sd.streams[-1].kw["device"] == 2  # 이름으로 새 번호를 찾음
    # 재초기화는 우리 스트림이 모두 닫힌 뒤에만
    assert sd.calls[0] == ("terminate", [False]) and sd.calls[1][0] == "initialize"
    st = mic.stats()
    assert st.reconnects == 1 and st.device_refreshes == 1 and st.refresh_failures == 0
    sd.streams[-1].feed(np.zeros(4800))
    c = mic.read(0.01)
    assert c.after_reconnect and c.seq == 0


def test_stale_list_would_fail_without_refresh():
    """갱신이 없으면 옛 번호로 열려다 실패 (Pi 실측 'Cannot get card index'와 같은 상황)."""
    sd = CachingFakeSD([BUILTIN, AB13X])
    sd.system = [BUILTIN, OTHER, AB13X]
    with pytest.raises(RuntimeError, match="card index"):
        sd.InputStream(device=find_input_device(sd.query_devices(), "ab13x"), callback=None)


def test_refresh_failure_keeps_running_and_retries():
    sd = CachingFakeSD([BUILTIN, AB13X])
    mic, _, clock = make_mic(sd=sd)
    mic.start()
    unplug(mic, sd, clock)
    sd.system = [BUILTIN, AB13X]
    sd.fail_init = True
    clock.t = 3.0
    assert mic.read(0.01) is None and not mic.connected          # 예외 없이 계속
    st = mic.stats()
    assert st.refresh_failures == 1 and st.open_failures == 1
    sd.fail_init = False
    clock.t = 6.0
    mic.read(0.01)
    assert mic.connected and mic.stats().device_refreshes == 1


def test_refresh_each_retry_while_unplugged_then_found():
    sd = CachingFakeSD([BUILTIN, AB13X])
    mic, _, clock = make_mic(sd=sd)
    mic.start()
    unplug(mic, sd, clock)
    for t in (3.0, 6.0):                                         # 뽑혀 있는 동안: 갱신 후 "장치 없음"
        clock.t = t
        assert mic.read(0.01) is None
    assert mic.stats().device_refreshes == 2 and mic.stats().open_failures == 2
    sd.system = [AB13X, BUILTIN]                                 # 번호 0으로 돌아옴
    clock.t = 9.0
    mic.read(0.01)
    assert mic.connected and sd.streams[-1].kw["device"] == 0


def test_missing_private_api_warns_once_and_keeps_trying(caplog):
    sd = FakeSD(DEVICES)                                         # _terminate/_initialize 없음
    mic, _, clock = make_mic(sd=sd)
    mic.start()
    sd.streams[0].active = False
    with caplog.at_level(logging.WARNING):
        mic.read(0.01)
        clock.t = 3.0
        mic.read(0.01)
    assert mic.connected                                         # 같은 번호면 옛 목록으로도 열림
    assert caplog.text.count("_terminate/_initialize 없음") == 1


def test_first_open_failure_refreshes_before_retry():
    sd = CachingFakeSD([BUILTIN])                                # 부팅 때 마이크 없음
    mic, _, clock = make_mic(sd=sd)
    mic.start()
    assert not mic.connected and sd.calls == []
    sd.system = [BUILTIN, AB13X]
    clock.t = 3.0
    mic.read(0.01)
    assert mic.connected and mic.stats().device_refreshes == 1


def test_stall_default_is_one_second(monkeypatch, tmp_path):
    monkeypatch.delenv("MIC_DEVICE", raising=False)
    assert load_settings(tmp_path / "none.env").mic_stall_timeout_s == 1.0
    mic, _, clock = make_mic(stall_timeout_s=load_settings(tmp_path / "none.env").mic_stall_timeout_s)
    mic.start()
    clock.t = 0.9
    assert mic.read(0.01) is None and mic.connected
    clock.t = 1.1
    assert mic.read(0.01) is None and not mic.connected
