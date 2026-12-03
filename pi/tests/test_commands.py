"""음성 Phase 5 명령 분류. 하드웨어 없이: `pytest pi/tests/test_commands.py`

실제 SenseVoice 테스트는 모델 폴더(SENSE_VOICE_MODEL_DIR, 기본 ~/pd-dog-models/sherpa-onnx-sense-voice-...-2024-07-17)와
sherpa-onnx가 있어야 돌고, 없으면 건너뛴다 (건너뛰면 실제 검증 아님).
"""
import wave
from types import SimpleNamespace

import numpy as np
import pytest

from pi.app.adapters import mock
from pi.app.adapters.base import Recognition
from pi.app.adapters.sense_voice import SenseVoiceRecognizer, normalize
from pi.app.config import load_settings
from pi.app.services.voice.commands import COMMANDS, CommandRecognizer, command_key, match_command
from pi.app.services.voice.vad import Utterance
from pi.scripts import vad_check

SR = 16000


def utt(t=1.0, seconds=0.5):
    return Utterance(t, t + seconds, np.zeros(int(seconds * SR), np.float32), "silence", 0.9, 0.8)


def test_documented_commands():
    assert COMMANDS == {"출발": "walk", "걷자": "walk", "멈춰": "stop", "멈춰 주세요": "stop",
                        "도와줘": "sos", "도와줘 도와줘": "sos", "잘게": "sleep",
                        "약 먹기 완료": "med", "약 먹기 완료요": "med"}


@pytest.mark.parametrize("text,command", [("출발", "walk"), ("걷자", "walk"), ("멈춰", "stop"),
                                          ("멈춰 주세요", "stop"), ("도와줘", "sos"), ("잘게", "sleep"),
                                          ("약 먹기 완료", "med"), ("약 먹기 완료요", "med")])
def test_command_mapping(text, command):
    r = CommandRecognizer(mock.MockRecognizer([text], conf=0.7)).handle(utt(2.0))
    assert r.event.command == command and r.event.word == text
    assert r.event.conf == pytest.approx(0.7) and r.event.start_s == 2.0


@pytest.mark.parametrize("text", ["멈춰주세요", "멈춰 주 세요", " 멈춰  주세요 "])
def test_spacing_differences_are_the_same_command(text):
    r = CommandRecognizer(mock.MockRecognizer([text])).handle(utt())
    assert r.event.command == "stop" and r.event.word == "멈춰 주세요"     # 이벤트 단어는 등록된 형태


@pytest.mark.parametrize("text", [
    "", "안녕 세요", "오늘 날씨 좋네", "하나 둘 셋넷 다섯", "출발해",
    "찰게", "살게", "엄춰", "톱",                                       # STT 오인식 결과는 별칭으로 받지 않음
    "멈추지 마", "출발하지 마", "출발 하지 마", "멈춰 주세요 제발",        # 명령어를 포함하거나 비슷한 말
    "멈춰 멈춰", "어 멈춰", "어 멈춰 출발", "멈춰 줘", "こった",          # 발화 전체가 같아야 함
    "약 먹기 완료 안 했어", "약 먹기 안 했어", "약 먹기 완료했어", "약 먹기 미완료",   # 복약: 부정형·다른 질문형 (D-025)
    "약 먹었어", "약 먹었어요", "복약 완료", "약 복용 완료", "약 먹기"])     # 채택 안 한 후보·일부만
def test_not_a_command(text):
    r = CommandRecognizer(mock.MockRecognizer([text])).handle(utt())
    assert r.event is None and r.text == text and not r.ignored


def test_match_command_and_key():
    assert command_key("멈춰 주세요!") == "멈춰주세요" and command_key(" . ") == ""
    assert match_command("멈춰주세요") == "멈춰 주세요" and match_command("출발") == "출발"
    assert match_command("") is None and match_command("  ") is None and match_command("출발 출발") is None


def test_conf_is_lowest_word_confidence_or_zero():
    class TwoWords:
        def recognize(self, audio):
            return Recognition(text="멈춰 주세요", words=(("멈춰", 0.9), ("주세요", 0.4)))
    assert CommandRecognizer(TwoWords()).handle(utt()).event.conf == pytest.approx(0.4)
    assert CommandRecognizer(SenseVoiceRecognizer("unused", recognizer=FakeSherpa("멈춰."))).handle(utt()).event.conf == 0.0


def test_guard_ignores_without_recognizing():
    rec = mock.MockRecognizer(["출발"])
    guard = [True]
    c = CommandRecognizer(rec, guard=lambda: guard[0])
    r = c.handle(utt())
    assert r.ignored and r.event is None and rec.calls == [] and c.ignored == 1
    guard[0] = False
    assert c.handle(utt()).event.command == "walk"


# ── adapter: 가짜 sherpa-onnx recognizer로 사용 방식 확인 ──
class FakeSherpa:
    def __init__(self, text):
        self.text = text
        self.streams = []

    def create_stream(self):
        outer = self

        class Stream:
            def __init__(self):
                self.result = SimpleNamespace(text=outer.text)
                outer.streams.append(self)

            def accept_waveform(self, rate, samples):
                self.rate, self.samples = rate, samples
        return Stream()

    def decode_stream(self, stream):
        stream.decoded = True


@pytest.mark.parametrize("raw,text", [("출발.", "출발"), ("하나 둘, 셋넷 다섯.", "하나 둘 셋넷 다섯"),
                                      ("멈춰!", "멈춰"), ("", ""), ("안녕 세요.", "안녕 세요")])
def test_normalize_punctuation(raw, text):
    assert normalize(raw) == text


def test_adapter_stream_and_normalize():
    fake = FakeSherpa("도와줘.")
    r = SenseVoiceRecognizer("unused", recognizer=fake)
    out = r.recognize(np.array([0.0, 2.0, -3.0], np.float32))
    st = fake.streams[0]
    assert out.text == "도와줘" and st.rate == 16000 and st.decoded
    assert st.samples.dtype == np.float32 and st.samples.max() == 1.0 and st.samples.min() == -1.0
    r.recognize(np.zeros(10, np.float32))
    assert len(fake.streams) == 2                                   # 발화마다 새 stream


def test_adapter_end_to_end_with_classifier():
    c = CommandRecognizer(SenseVoiceRecognizer("unused", recognizer=FakeSherpa("출발.")))
    assert c.handle(utt()).event.command == "walk"                  # 문장부호 정리 후 기존 기준으로 명령


def test_adapter_missing_model(tmp_path):
    with pytest.raises(FileNotFoundError):
        SenseVoiceRecognizer(tmp_path)


def test_settings_sense_voice_dir(monkeypatch, tmp_path):
    monkeypatch.delenv("SENSE_VOICE_MODEL_DIR", raising=False)
    monkeypatch.setenv("PD_DOG_MODEL_DIR", str(tmp_path))
    assert load_settings().sense_voice_model_dir == tmp_path / "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17"
    monkeypatch.setenv("SENSE_VOICE_MODEL_DIR", "k/m")
    assert load_settings().sense_voice_model_dir == tmp_path / "k" / "m"


def test_cli_wav_with_mock_recognizer(tmp_path, capsys):
    p = tmp_path / "a.wav"
    t = np.arange(3 * SR) / SR
    x = np.where((t > 1) & (t < 2), 0.3 * np.sin(2 * np.pi * 200 * t), 0.0)
    with wave.open(str(p), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((x * 32767).astype("<i2").tobytes())
    rc = vad_check.main(["--wav", str(p)], model=mock.MockSpeechProb(level=0.05),
                        recognizer=mock.MockRecognizer(["출발"]))
    assert rc == 0 and "명령 walk (출발" in capsys.readouterr().out


# ── 실제 SenseVoice 모델 ──
SV_DIR = load_settings().sense_voice_model_dir
try:
    import sherpa_onnx  # noqa: F401
    HAVE_SHERPA = True
except ImportError:
    HAVE_SHERPA = False
real = pytest.mark.skipif(not (HAVE_SHERPA and (SV_DIR / "model.int8.onnx").is_file()),
                          reason=f"sherpa-onnx·모델 없음 ({SV_DIR}) → 실제 검증 아님")


@pytest.fixture(scope="module")
def sense_voice():
    return SenseVoiceRecognizer(SV_DIR)


@real
def test_real_sense_voice_official_korean_sample(sense_voice):
    """모델에 들어 있는 공식 한국어 시험 음성: 한국어로 인식되고 명령은 아님 (광둥어 변형 모델을 잘못 받았으면 실패)."""
    with wave.open(str(SV_DIR / "test_wavs" / "ko.wav")) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768
    rec = sense_voice.recognize(x)
    assert "생각을" in rec.text and "편할" in rec.text
    assert CommandRecognizer(sense_voice).handle(Utterance(0, 4.6, x, "silence", 1, 1)).event is None


@real
def test_real_sense_voice_silence_and_noise_are_not_commands(sense_voice):
    c = CommandRecognizer(sense_voice)
    silence = Utterance(0, 1, np.zeros(SR, np.float32), "silence", 0, 0)
    noise = Utterance(0, 1, np.random.default_rng(0).normal(0, 0.003, SR).astype(np.float32), "silence", 0, 0)
    assert c.handle(silence).event is None
    assert c.handle(noise).event is None
