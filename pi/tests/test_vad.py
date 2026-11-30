"""음성 Phase 4 VAD. 하드웨어 없이: `pytest pi/tests/test_vad.py`

실제 모델 테스트(Real*)는 ~/pd-dog-models/silero_vad.onnx(또는 PD_DOG_MODEL_DIR)와
samples/silero_test.wav(silero-vad v6.2.3 tests/data/test.wav)가 있어야 돌고, 없으면 건너뛴다 (건너뛰면 실제 검증 아님).
"""
from types import SimpleNamespace

import numpy as np
import pytest

from pi.app.adapters import mock
from pi.app.adapters.audio_dsp import ChunkBuilder
from pi.app.adapters.silero_vad import CONTEXT, STATE_SHAPE, WINDOW, SileroVadOnnx
from pi.app.config import load_settings
from pi.app.services.voice import vad
from pi.app.services.voice.vad import SpeechSegmenter, VadConfig
from pi.scripts import vad_check

SR = 16000
W = 512
WIN_S = W / SR


# ── adapter: 공식 OnnxWrapper와 같은 입력을 넣는지 (가짜 session) ──
class FakeSession:
    def __init__(self):
        self.calls = []

    def get_inputs(self):
        return [SimpleNamespace(name=n) for n in ("input", "state", "sr")]

    def run(self, _outputs, feeds):
        self.calls.append({k: np.array(v, copy=True) for k, v in feeds.items()})
        state = feeds["state"] + 1.0          # 호출마다 바뀌는 state
        return [np.array([[0.25]], dtype=np.float32), state]


def test_adapter_context_state_and_sr():
    sess = FakeSession()
    m = SileroVadOnnx("unused", session=sess)
    a = np.linspace(-0.5, 0.5, W, dtype=np.float32)
    b = np.linspace(0.2, -0.2, W, dtype=np.float32)
    assert m.prob(a) == pytest.approx(0.25)
    m.prob(b)
    c1, c2 = sess.calls
    assert c1["input"].shape == (1, CONTEXT + W) and c1["input"].dtype == np.float32
    assert np.all(c1["input"][0, :CONTEXT] == 0)                       # 처음 context는 0
    assert np.array_equal(c1["input"][0, CONTEXT:], a)
    assert np.array_equal(c2["input"][0, :CONTEXT], a[-CONTEXT:])      # 앞 덩어리 마지막 64샘플
    assert c1["state"].shape == STATE_SHAPE and np.all(c1["state"] == 0)
    assert np.all(c2["state"] == 1.0)                                  # 앞 출력 state를 다시 넣음
    assert c1["sr"].dtype == np.int64 and int(c1["sr"]) == 16000 and c1["sr"].shape == ()


def test_adapter_reset_clears_context_and_state():
    sess = FakeSession()
    m = SileroVadOnnx("unused", session=sess)
    m.prob(np.full(W, 0.3, np.float32))
    m.reset()
    m.prob(np.full(W, 0.1, np.float32))
    after = sess.calls[-1]
    assert np.all(after["input"][0, :CONTEXT] == 0) and np.all(after["state"] == 0)


def test_adapter_rejects_wrong_length_and_clips():
    sess = FakeSession()
    m = SileroVadOnnx("unused", session=sess)
    with pytest.raises(ValueError):
        m.prob(np.zeros(480, np.float32))
    m.prob(np.full(W, 3.0, np.float32))
    assert sess.calls[-1]["input"].max() == 1.0


def test_adapter_rejects_old_model_inputs():
    sess = FakeSession()
    sess.get_inputs = lambda: [SimpleNamespace(name=n) for n in ("input", "h", "c", "sr")]
    with pytest.raises(ValueError):
        SileroVadOnnx("unused", session=sess)


def test_adapter_missing_model_file(tmp_path):
    pytest.importorskip("onnxruntime")
    with pytest.raises(FileNotFoundError):
        SileroVadOnnx(tmp_path / "none.onnx")


# ── segmenter 규칙 (가짜 모델 확률 열) ──
def run_probs(probs, cfg=None, tail=0):
    m = mock.MockSpeechProb(probs=list(probs) + [0.0] * tail)
    seg = SpeechSegmenter(m, cfg or VadConfig())
    x = np.arange((len(probs) + tail) * W, dtype=np.float32) / 1e6   # 위치를 알 수 있는 작은 값
    return seg, seg.feed_samples(x)


def frames(seconds):
    return int(round(seconds / WIN_S))


def test_segment_start_end_with_hysteresis():
    probs = [0.0] * 20 + [0.9] * 30 + [0.4] * 10 + [0.9] * 10 + [0.1] * frames(0.6)
    seg, out = run_probs(probs)
    assert len(out) == 1                                   # 0.4(neg 이상)는 끝으로 안 봄
    u = out[0]
    assert u.start_s == pytest.approx(20 * WIN_S)
    assert u.end_s == pytest.approx(70 * WIN_S)            # 첫 무음 후보 frame
    assert u.reason == vad.SILENCE and u.max_prob == pytest.approx(0.9)


def test_brief_dip_below_neg_shorter_than_min_silence_continues():
    probs = [0.9] * 20 + [0.1] * frames(0.3) + [0.9] * 20 + [0.1] * frames(0.6)
    _, out = run_probs(probs)
    assert len(out) == 1


def test_short_blip_dropped():
    probs = [0.0] * 10 + [0.9] * 5 + [0.0] * frames(0.6)    # 0.16초 < 0.25
    _, out = run_probs(probs)
    assert out == []


def test_min_speech_configurable_for_short_commands():
    probs = [0.0] * 10 + [0.9] * 5 + [0.0] * frames(0.6)
    _, out = run_probs(probs, VadConfig(min_speech_s=0.1))
    assert len(out) == 1


def test_threshold_configurable_for_quiet_voice():
    probs = [0.0] * 10 + [0.45] * 20 + [0.0] * frames(0.6)
    assert run_probs(probs)[1] == []
    assert len(run_probs(probs, VadConfig(threshold=0.4, neg_threshold=0.3))[1]) == 1


def test_min_silence_configurable_for_slow_speech():
    probs = [0.9] * 20 + [0.1] * frames(0.6) + [0.9] * 20 + [0.1] * frames(1.0)
    assert len(run_probs(probs)[1]) == 2
    assert len(run_probs(probs, VadConfig(min_silence_s=0.8))[1]) == 1


def test_pre_roll_and_end_pad_in_audio():
    probs = [0.0] * 30 + [0.9] * 20 + [0.0] * frames(0.6)
    _, out = run_probs(probs)
    u = out[0]
    pre = int(0.3 * SR)
    assert u.audio.size == pre + 20 * W + int(0.1 * SR)
    start_sample = 30 * W
    assert u.audio[0] == pytest.approx((start_sample - pre) / 1e6)     # 시작 0.3초 전부터


def test_max_utterance_cut():
    probs = [0.9] * frames(7.0) + [0.0] * frames(0.6)
    _, out = run_probs(probs)
    assert out[0].reason == vad.MAX
    assert out[0].duration_s == pytest.approx(6.0, abs=WIN_S)
    assert len(out) == 2 and out[1].start_s == pytest.approx(out[0].end_s)


def test_flush_emits_open_utterance():
    seg, out = run_probs([0.9] * 20)
    assert out == [] and seg.in_speech
    assert len(seg.flush()) == 1


def test_bad_config_rejected():
    for kw in (dict(threshold=0.3, neg_threshold=0.4), dict(threshold=1.0), dict(min_silence_s=0),
               dict(max_utterance_s=0.2, min_speech_s=0.25)):
        with pytest.raises(ValueError):
            VadConfig(**kw)


def test_settings_defaults_and_env(monkeypatch, tmp_path):
    for k in ("VAD_THRESHOLD", "VAD_MIN_SPEECH_MS", "VAD_MODEL_PATH", "PD_DOG_MODEL_DIR", "VAD_STATE_RESET"):
        monkeypatch.delenv(k, raising=False)
    s = load_settings()
    c = VadConfig.from_settings(s)
    assert c.state_reset is True
    monkeypatch.setenv("VAD_STATE_RESET", "false")
    assert VadConfig.from_settings(load_settings()).state_reset is False
    monkeypatch.delenv("VAD_STATE_RESET")
    assert (c.threshold, c.neg_threshold, c.min_speech_s, c.min_silence_s, c.pre_roll_s, c.max_utterance_s) == \
        (0.5, 0.35, 0.25, 0.5, 0.3, 6.0)
    assert s.vad_model_path == s.model_dir / "silero_vad.onnx"
    monkeypatch.setenv("VAD_THRESHOLD", "0.4")
    monkeypatch.setenv("VAD_MIN_SPEECH_MS", "150")
    monkeypatch.setenv("PD_DOG_MODEL_DIR", str(tmp_path))
    monkeypatch.setenv("VAD_MODEL_PATH", "v/x.onnx")
    s = load_settings()
    c = VadConfig.from_settings(s, min_silence_s=0.8)
    assert (c.threshold, c.min_speech_s, c.min_silence_s) == (0.4, 0.15, 0.8)
    assert s.vad_model_path == tmp_path / "v" / "x.onnx"


# ── 모델 state 초기화 (발화 끝 + 조용한 동안, Discussion #791 · Pipecat PR #6207 조건) ──
def test_state_reset_after_utterance_end():
    probs = [0.0] * 5 + [0.9] * 20 + [0.0] * frames(0.6)
    seg, out = run_probs(probs)
    assert len(out) == 1 and seg.state_resets == 1 and seg.model.resets == 1
    seg, out = run_probs(probs, VadConfig(state_reset=False))
    assert len(out) == 1 and seg.state_resets == 0 and seg.model.resets == 0


def test_no_state_reset_while_speaking():
    probs = [0.9] * frames(5.0)          # 2초가 지나도 말하는 중이면 안 함
    seg, out = run_probs(probs)
    assert out == [] and seg.in_speech and seg.state_resets == 0
    probs = [0.9] * 20 + [0.05] * frames(0.4) + [0.9] * 20   # 말하는 중 짧은 무음 후보 (끝나기 전)
    seg, _ = run_probs([0.0] * frames(2.5) + probs)
    assert seg.state_resets == 1         # 앞 조용한 구간의 1번만


def test_no_state_reset_at_max_cut():
    seg, out = run_probs([0.9] * frames(6.5))
    assert len(out) == 1 and out[0].reason == vad.MAX and seg.state_resets == 0


def test_periodic_reset_only_in_clear_non_speech():
    seg, _ = run_probs([0.0] * frames(4.5))
    assert seg.state_resets == 2                       # 약 2초·4초
    seg, _ = run_probs([0.2] * frames(4.5))            # 말소리는 아니지만 0.1 이상 → 확실한 비발화 아님
    assert seg.state_resets == 0
    seg, _ = run_probs([0.2] * frames(2.5) + [0.0] * 4)   # 2초 지나도 낮은 창 4개뿐
    assert seg.state_resets == 0
    seg, _ = run_probs([0.2] * frames(2.5) + [0.0] * 5)
    assert seg.state_resets == 1


def test_state_reset_keeps_pre_roll_buffer():
    probs = [0.0] * frames(2.2) + [0.9] * 20 + [0.0] * frames(0.6)   # 시작 직전에 주기 초기화가 들어감
    seg, out = run_probs(probs)
    assert seg.state_resets >= 1
    assert out[0].audio.size == int(0.3 * SR) + 20 * W + int(0.1 * SR)   # 앞 여유 0.3초 유지


def test_discontinuity_reset_clears_counters():
    seg, _ = run_probs([0.0] * frames(1.9))
    seg.reset()
    seg.feed_samples(np.zeros(W * 10, np.float32))
    assert seg.state_resets == 0                        # 끊김 초기화 뒤 2초를 다시 셈


# ── Phase 1 마이크 입력 재사용·끊김 초기화 ──
def burst_signal(t):
    """1–2초에 0.2 진폭 소리, 나머지 조용 (48kHz 원본)."""
    return np.where((t >= 1.0) & (t < 2.0), 0.2 * np.sin(2 * np.pi * 300 * t), 0.0)


def test_mock_mic_pipeline_detects_burst():
    mic = mock.MockMicrophone(raw_rate=48000, signal=burst_signal)
    mic.start()
    seg = SpeechSegmenter(mock.MockSpeechProb(level=0.05))
    out = []
    for _ in range(40):                        # 4초
        out += seg.feed(mic.read())
    assert len(out) == 1
    assert out[0].start_s == pytest.approx(1.0, abs=0.05) and out[0].end_s == pytest.approx(2.0, abs=0.05)


@pytest.mark.parametrize("trouble", ["drop", "overflow", "reconnect"])
def test_discontinuity_resets_model_and_drops_open_utterance(trouble):
    mic = mock.MockMicrophone(raw_rate=48000, signal=lambda t: 0.2 * np.sin(2 * np.pi * 300 * t))
    mic.start()
    model = mock.MockSpeechProb(level=0.05)
    seg = SpeechSegmenter(model)
    for _ in range(5):
        seg.feed(mic.read())
    assert seg.in_speech
    assert seg.resets == 1                      # 연결 뒤 첫 덩어리(after_reconnect)도 초기화로 시작
    resets_before = model.resets
    if trouble == "drop":
        mic.drop_next(4800)
    elif trouble == "overflow":
        mic.overflow_next()
    else:
        mic.disconnect()
        mic.reconnect()
    out = seg.feed(mic.read())
    assert out == []
    assert model.resets == resets_before + 1 and seg.resets == 2 and seg.dropped_utterances == 1
    assert seg._rest.size < W                  # 버퍼는 이번 덩어리 나머지만


def test_cli_wav_with_mock_model(tmp_path, capsys):
    import wave
    p = tmp_path / "a.wav"
    t = np.arange(3 * SR) / SR
    x = np.where((t > 1) & (t < 2), 0.3 * np.sin(2 * np.pi * 200 * t), 0.0)
    with wave.open(str(p), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((x * 32767).astype("<i2").tobytes())
    assert vad_check.main(["--wav", str(p)], model=mock.MockSpeechProb(level=0.05)) == 0
    assert "발화 1개" in capsys.readouterr().out


# ── 실제 Silero ONNX 모델 ──
MODEL = load_settings().vad_model_path
SAMPLE = load_settings().model_dir / "samples" / "silero_test.wav"
real = pytest.mark.skipif(not (MODEL.is_file() and SAMPLE.is_file()),
                          reason=f"실제 모델·샘플 없음 ({MODEL}, {SAMPLE}) → 실제 검증 아님")


@pytest.fixture(scope="module")
def speech():
    return vad_check.read_wav_16k(SAMPLE)


def probs_of(model, x):
    return [model.prob(x[i:i + W]) for i in range(0, x.size - W + 1, W)]


@real
def test_real_model_silence_and_noise_low():
    pytest.importorskip("onnxruntime")
    m = SileroVadOnnx(MODEL)
    assert max(probs_of(m, np.zeros(3 * SR, np.float32))) < 0.1
    m.reset()
    noise = np.random.default_rng(0).normal(0, 0.003, 3 * SR).astype(np.float32)
    assert np.mean(np.array(probs_of(m, noise)) >= 0.5) < 0.05


@real
def test_real_model_speech_sample(speech):
    m = SileroVadOnnx(MODEL)
    p = np.array(probs_of(m, speech))
    assert np.mean(p >= 0.5) > 0.6                    # 60초 중 대부분이 말소리인 공개 샘플
    seg = SpeechSegmenter(SileroVadOnnx(MODEL))
    out = seg.feed_samples(speech) + seg.flush()
    assert len(out) >= 5
    assert out[0].start_s < 0.5
    assert 40 < sum(u.duration_s for u in out) < 60


@real
def test_real_model_streaming_equals_one_shot(speech):
    """0.1초(1600샘플, 512의 배수 아님) 덩어리로 넣어도 한 번에 넣은 것과 확률이 같다 (context·state·남은 샘플 이어짐)."""
    x = speech[:10 * SR]
    ref = probs_of(SileroVadOnnx(MODEL), x)
    m = SileroVadOnnx(MODEL)
    seg = SpeechSegmenter(m, VadConfig(state_reset=False))   # 이어 받기 자체를 확인 (초기화 끔)
    got = []
    orig = m.prob
    m.prob = lambda f: got.append(orig(f)) or got[-1]
    for i in range(0, x.size, 1600):
        seg.feed_samples(x[i:i + 1600])
    assert np.allclose(got, ref[:len(got)], atol=1e-6) and len(got) == len(ref)


@real
def test_real_model_reset_equals_fresh(speech):
    m = SileroVadOnnx(MODEL)
    probs_of(m, speech[:3 * SR])
    m.reset()
    assert np.allclose(probs_of(m, speech[5 * SR:7 * SR]), probs_of(SileroVadOnnx(MODEL), speech[5 * SR:7 * SR]),
                       atol=1e-6)


@real
def test_real_model_through_phase1_chunks(speech):
    """Phase 1 ChunkBuilder(48kHz → 16kHz, gain 1)를 거친 덩어리로도 말소리를 찾는다."""
    x16 = speech[:20 * SR]
    x48 = np.interp(np.arange(x16.size * 3) / 3, np.arange(x16.size), x16).astype(np.float32)
    builder = ChunkBuilder(48000, 1.0)
    seg = SpeechSegmenter(SileroVadOnnx(MODEL))
    out = []
    for i in range(0, x48.size, 4800):
        out += seg.feed(builder.build(x48[i:i + 4800], i / 48000))
    out += seg.flush()
    assert len(out) >= 3 and sum(u.duration_s for u in out) > 12
