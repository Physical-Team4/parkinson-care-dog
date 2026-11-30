"""음성 Phase 5 명령 분류. 하드웨어 없이: `pytest pi/tests/test_commands.py`

실제 Vosk 테스트는 모델 폴더(VOSK_MODEL_PATH, 기본 ~/pd-dog-models/vosk/vosk-model-small-ko-0.22)와 vosk가 있어야 돌고,
없으면 건너뛴다 (건너뛰면 실제 검증 아님).
"""
import json
from types import SimpleNamespace

import numpy as np
import pytest

from pi.app.adapters import mock
from pi.app.adapters.vosk_recognizer import VoskRecognizer
from pi.app.config import load_settings
from pi.app.services.voice.commands import COMMANDS, GRAMMAR, UNKNOWN, CommandRecognizer
from pi.app.services.voice.vad import Utterance
from pi.scripts import vad_check

SR = 16000


def utt(t=1.0, seconds=0.5):
    return Utterance(t, t + seconds, np.zeros(int(seconds * SR), np.float32), "silence", 0.9, 0.8)


def test_grammar_has_documented_commands_and_unk():
    assert set(COMMANDS) == {"출발", "걷자", "멈춰", "도와줘", "잘게"}
    assert GRAMMAR[-1] == UNKNOWN == "<UNK>"      # 한국어 small 모델은 [unk] 대신 <UNK> (vosk-api Issue 2041)


@pytest.mark.parametrize("text,command", [("출발", "walk"), ("걷자", "walk"), ("멈춰", "stop"),
                                          ("도와줘", "sos"), ("잘게", "sleep")])
def test_command_mapping(text, command):
    r = CommandRecognizer(mock.MockRecognizer([text], conf=0.7)).handle(utt(2.0))
    assert r.event.command == command and r.event.word == text
    assert r.event.conf == pytest.approx(0.7) and r.event.start_s == 2.0


@pytest.mark.parametrize("text", ["<UNK>", "", "<UNK> <UNK>", "안녕"])
def test_not_a_command(text):
    r = CommandRecognizer(mock.MockRecognizer([text])).handle(utt())
    assert r.event is None and r.text == text and not r.ignored


def test_first_command_in_utterance_wins():
    r = CommandRecognizer(mock.MockRecognizer(["<UNK> 멈춰 출발"])).handle(utt())
    assert r.event.command == "stop"


def test_guard_ignores_without_recognizing():
    rec = mock.MockRecognizer(["출발"])
    guard = [True]
    c = CommandRecognizer(rec, guard=lambda: guard[0])
    r = c.handle(utt())
    assert r.ignored and r.event is None and rec.calls == [] and c.ignored == 1
    guard[0] = False
    assert c.handle(utt()).event.command == "walk"


# ── adapter: 가짜 vosk 모듈로 공식 API 사용 방식 확인 ──
class FakeVosk:
    def __init__(self):
        self.created = []

    def Model(self, path):
        return SimpleNamespace(path=path)

    def KaldiRecognizer(self, model, rate, grammar=None):
        outer = self

        class Rec:
            def __init__(self):
                self.data = b""
                outer.created.append((rate, grammar, self))

            def SetWords(self, on):
                self.words = on

            def AcceptWaveform(self, data):
                self.data += data
                return True

            def FinalResult(self):
                return json.dumps({"text": "멈춰", "result": [{"word": "멈춰", "conf": 0.42}]}, ensure_ascii=False)
        return Rec()


def test_adapter_grammar_pcm_and_fresh_recognizer(tmp_path):
    fake = FakeVosk()
    r = VoskRecognizer(tmp_path, GRAMMAR, vosk_module=fake)
    audio = np.array([0.0, 0.5, -1.0, 2.0], np.float32)
    out = r.recognize(audio)
    r.recognize(audio)
    assert out.text == "멈춰" and out.words == (("멈춰", 0.42),)
    rate, grammar, rec = fake.created[0]
    assert rate == 16000 and json.loads(grammar) == GRAMMAR and rec.words is True
    assert np.array_equal(np.frombuffer(rec.data, "<i2"), [0, 16383, -32767, 32767])   # 자르고 int16
    assert len(fake.created) == 2                                  # 발화마다 새 recognizer


def test_adapter_missing_model(tmp_path):
    with pytest.raises(FileNotFoundError):
        VoskRecognizer(tmp_path / "none", GRAMMAR, vosk_module=FakeVosk())


def test_settings_vosk_path(monkeypatch, tmp_path):
    monkeypatch.delenv("VOSK_MODEL_PATH", raising=False)
    monkeypatch.setenv("PD_DOG_MODEL_DIR", str(tmp_path))
    assert load_settings().vosk_model_path == tmp_path / "vosk" / "vosk-model-small-ko-0.22"
    monkeypatch.setenv("VOSK_MODEL_PATH", "k/m")
    assert load_settings().vosk_model_path == tmp_path / "k" / "m"


def test_cli_wav_with_mock_recognizer(tmp_path, capsys):
    import wave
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


# ── 실제 Vosk 모델 ──
VOSK_DIR = load_settings().vosk_model_path
try:
    import vosk  # noqa: F401
    HAVE_VOSK = True
except ImportError:
    HAVE_VOSK = False
real = pytest.mark.skipif(not (HAVE_VOSK and VOSK_DIR.is_dir()), reason=f"vosk·모델 없음 ({VOSK_DIR}) → 실제 검증 아님")


@real
def test_real_vosk_silence_and_noise_are_not_commands():
    c = CommandRecognizer(VoskRecognizer(VOSK_DIR, GRAMMAR))
    silence = Utterance(0, 1, np.zeros(SR, np.float32), "silence", 0, 0)
    noise = Utterance(0, 1, np.random.default_rng(0).normal(0, 0.003, SR).astype(np.float32), "silence", 0, 0)
    assert c.handle(silence).event is None
    assert c.handle(noise).event is None
