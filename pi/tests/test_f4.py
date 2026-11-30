"""F4 지속 발성 측정 (services/voice/phonation.py, f4_session.py). 가짜 마이크 합성 신호로, 하드웨어 없음."""
from dataclasses import asdict

import numpy as np
import pytest

from pi.app.adapters.mock import MockMicrophone
from pi.app.config import load_settings
from pi.app.services.voice import f4_session as f4
from pi.app.services.voice.f4_session import F4Config, F4Session, MockStopConfirmer, power_mean_db
from pi.app.services.voice.phonation import EnergyPhonationDetector, Frame

RATE = 48000
NOISE = 0.001          # 바닥 잡음 약 -60dBFS
AMP = 0.1              # "아~" 사인파 → RMS 약 -23dBFS
VOICE_DB = 20 * np.log10(AMP / np.sqrt(2))

# 세션 시작 = 0초. 연결 직후 0.5초 버림 + 바닥 잡음 2초 → 시도 1 안내는 2.5초부터
T1 = 2.5


def make_signal(segments, *, amp=AMP, spike=None):
    """segments: [(시작초, 끝초)] 동안 사인파. spike: (끝초, 진폭) 이면 0초부터 그때까지 큰 신호."""
    def sig(t):
        x = np.zeros_like(t)
        for a, b, *rest in segments:
            on = (t >= a) & (t < b)
            x[on] = (rest[0] if rest else amp) * np.sin(2 * np.pi * 220 * t[on])
        if spike is not None:
            x[t < spike[0]] = spike[1]
        return x
    return sig


def session(segments=(), *, gain=1.0, cfg=None, stopped=True, events=None, mic=None, **kw):
    mic = mic or MockMicrophone(raw_rate=RATE, gain=gain, noise=NOISE, seed=1, signal=make_signal(segments, **kw))
    mic.start()
    stop = MockStopConfirmer(stopped)
    on_event = (lambda k, i: events.append(k)) if events is not None else None
    return F4Session(mic, stop, cfg or F4Config(), on_event=on_event), mic, stop


def trial_times(n, cfg=F4Config()):
    """시도 n(1부터) 안내 시각. 앞 시도가 모두 onset_wait_s를 다 쓰지 않았다면 실제보다 늦을 수 있어 테스트에선 1회만."""
    return T1 + (n - 1) * (cfg.onset_wait_s + cfg.rest_s)


# ── 기본 측정 ──
def test_six_second_phonation_meets_duration_goal():
    s, _, stop = session([(T1 + 1.0, T1 + 7.0)], cfg=F4Config(trials=1))
    r = s.run()
    assert r.status == f4.COMPLETED and stop.calls
    t = r.trials[0]
    assert t.status == f4.MEASURED
    assert t.duration_s == pytest.approx(6.0, abs=0.2)
    assert t.duration_goal_met is True
    assert t.mean_dbfs == pytest.approx(VOICE_DB, abs=0.5)
    assert t.max_dbfs == pytest.approx(VOICE_DB, abs=0.5)
    assert t.stability_sd_db < 0.5
    assert r.noise_floor_dbfs == pytest.approx(-60, abs=1.5)
    assert r.attempts == 1 and r.duration_goal_met_count == 1


def test_short_phonation_is_measured_but_duration_goal_not_met():
    r = session([(T1 + 1.0, T1 + 4.0)], cfg=F4Config(trials=1))[0].run()
    t = r.trials[0]
    assert t.status == f4.MEASURED and t.duration_goal_met is False
    assert t.duration_s == pytest.approx(3.0, abs=0.2)
    assert r.attempts == 1 and r.duration_goal_met_count == 0


def test_loudness_is_never_judged_without_calibration():
    """dB SPL·target_db 판정은 항상 미판정. 결과에 SPL·target 값이 없다."""
    r = session([(T1 + 1.0, T1 + 7.0)], cfg=F4Config(trials=1))[0].run()
    assert r.loudness_judgement == f4.UNCALIBRATED
    assert all(t.loudness_judgement == f4.UNCALIBRATED for t in r.trials)
    keys = set(asdict(r.trials[0])) | set(asdict(r))
    assert not any("spl" in k or "target_db" in k or "peak_db" in k for k in keys)


def test_gain_does_not_change_f4_results():
    seg = [(T1 + 1.0, T1 + 7.0)]
    r1 = session(seg, gain=1.0, cfg=F4Config(trials=1))[0].run()
    r5 = session(seg, gain=5.0, cfg=F4Config(trials=1))[0].run()
    assert r1.trials == r5.trials
    assert r1.noise_floor_dbfs == r5.noise_floor_dbfs


def test_default_three_trials_with_rest():
    cfg = F4Config()
    segs = [(trial_times(1) + 1, trial_times(1) + 7)]
    # 시도 1이 끝난 시각(≈T1+7)부터 쉬는 시간 5초 → 시도 2 안내 ≈ T1+12.3
    segs.append((T1 + 14, T1 + 20))
    segs.append((T1 + 33, T1 + 39))
    events = []
    r = session(segs, cfg=cfg, events=events)[0].run()
    assert len(r.trials) == 3
    assert [t.status for t in r.trials] == [f4.MEASURED] * 3
    assert r.attempts == 3 and r.duration_goal_met_count == 3
    assert events.count("trial_start") == 3 and events.count("rest") == 2
    assert r.best_duration_s == pytest.approx(6.0, abs=0.2)


# ── 시도 아님 ──
def test_no_sound_is_no_attempt():
    r = session([], cfg=F4Config(trials=1))[0].run()
    assert r.trials[0].status == f4.NO_ATTEMPT
    assert r.attempts == 0 and r.best_duration_s is None and r.max_dbfs is None


def test_short_blip_is_ignored_then_real_phonation_counts():
    r = session([(T1 + 1.0, T1 + 1.5), (T1 + 3.0, T1 + 9.0)], cfg=F4Config(trials=1))[0].run()
    t = r.trials[0]
    assert t.status == f4.MEASURED
    assert t.duration_s == pytest.approx(6.0, abs=0.2)


def test_blip_only_is_no_attempt():
    r = session([(T1 + 1.0, T1 + 1.5)], cfg=F4Config(trials=1))[0].run()
    assert r.trials[0].status == f4.NO_ATTEMPT


def test_brief_dip_does_not_end_phonation():
    """숨 고르기 같은 0.2초 끊김은 confirm_s(0.3초)보다 짧아 이어진 것으로 본다."""
    r = session([(T1 + 1.0, T1 + 3.0), (T1 + 3.2, T1 + 7.0)], cfg=F4Config(trials=1))[0].run()
    assert r.trials[0].duration_s == pytest.approx(6.0, abs=0.2)


def test_max_trial_length_cuts_long_phonation():
    cfg = F4Config(trials=1, max_trial_s=10.0)
    t = session([(T1 + 1.0, T1 + 30.0)], cfg=cfg)[0].run().trials[0]
    assert t.status == f4.MEASURED and t.hit_max
    assert t.duration_s == pytest.approx(10.0, abs=0.01)


# ── 연결 직후 신호 튐 ──
def test_connect_spike_is_discarded():
    r = session([(T1 + 1.0, T1 + 7.0)], cfg=F4Config(trials=1), spike=(0.25, 0.9))[0].run()
    assert r.noise_floor_dbfs == pytest.approx(-60, abs=1.5)
    assert r.trials[0].max_dbfs == pytest.approx(VOICE_DB, abs=0.5)


# ── 측정 오류 → 미판정 ──
def test_clipping_is_invalid():
    t = session([(T1 + 1.0, T1 + 7.0, 1.5)], cfg=F4Config(trials=1))[0].run().trials[0]
    assert t.status == f4.INVALID and t.invalid_reason == f4.CLIPPING
    assert t.duration_goal_met is None and t.mean_dbfs is None


class FlaggingMic(MockMicrophone):
    """at_s(오디오 시각)에 끊김 흉내."""

    def __init__(self, at_s, kind, **kw):
        super().__init__(**kw)
        self.at_s, self.kind, self.done = at_s, kind, False

    def read(self, timeout_s=0.0):
        if not self.done and self._pos / self.raw_rate >= self.at_s:
            self.done = True
            if self.kind == "drop":
                self.drop_next(RATE // 10)
            elif self.kind == "overflow":
                self.overflow_next()
            else:
                self.reconnect()
        return super().read(timeout_s)


@pytest.mark.parametrize("kind,reason", [("drop", f4.DROPPED), ("overflow", f4.OVERFLOW),
                                         ("reconnect", f4.RECONNECT)])
def test_gap_during_phonation_is_invalid(kind, reason):
    mic = FlaggingMic(T1 + 4.0, kind, raw_rate=RATE, noise=NOISE, seed=1,
                      signal=make_signal([(T1 + 1.0, T1 + 9.0)]))
    r = session(cfg=F4Config(trials=1), mic=mic)[0].run()
    t = r.trials[0]
    assert t.status == f4.INVALID and t.invalid_reason == reason
    assert r.attempts == 0 and r.invalid_count == 1


def test_gap_before_phonation_does_not_invalidate():
    mic = FlaggingMic(T1 + 0.5, "reconnect", raw_rate=RATE, noise=NOISE, seed=1,
                      signal=make_signal([(T1 + 2.0, T1 + 8.0)]))
    t = session(cfg=F4Config(trials=1), mic=mic)[0].run().trials[0]
    assert t.status == f4.MEASURED and t.duration_s == pytest.approx(6.0, abs=0.2)


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        self.t += 0.25
        return self.t


def test_no_input_ends_session():
    mic = MockMicrophone(raw_rate=RATE, noise=NOISE)
    mic.start()
    mic.disconnect()
    r = F4Session(mic, MockStopConfirmer(), F4Config(trials=1), clock=FakeClock()).run()
    assert r.status == f4.NO_INPUT and r.trials == [] and r.ended_at is not None


class DisconnectingMic(MockMicrophone):
    def __init__(self, at_s, **kw):
        super().__init__(**kw)
        self.at_s = at_s

    def read(self, timeout_s=0.0):
        if self._pos / self.raw_rate >= self.at_s:
            self.disconnect()
        return super().read(timeout_s)


def test_disconnect_during_phonation_is_invalid():
    mic = DisconnectingMic(T1 + 4.0, raw_rate=RATE, noise=NOISE, seed=1, signal=make_signal([(T1 + 1.0, T1 + 9.0)]))
    mic.start()
    r = F4Session(mic, MockStopConfirmer(), F4Config(trials=1), clock=FakeClock()).run()
    assert r.trials[0].status == f4.INVALID and r.trials[0].invalid_reason == f4.NO_INPUT


# ── 로봇 정지 확인 ──
def test_robot_not_stopped_means_no_measurement():
    s, mic, stop = session([(T1 + 1.0, T1 + 7.0)], stopped=False)
    r = s.run()
    assert r.status == f4.ROBOT_NOT_STOPPED and r.trials == []
    assert stop.calls == [F4Config().stop_timeout_s]
    assert mic.stats().chunks == 0


# ── 감지기 ──
def frames(levels, dur=0.1):
    return [Frame(i * dur, dur, v, None) for i, v in enumerate(levels)]


def test_detector_hysteresis_and_backdated_times():
    d = EnergyPhonationDetector(10, 6, confirm_s=0.3)
    d.reset(-60)
    seq = [-60, -45, -45, -45, -45, -52, -52, -45, -56, -56, -56, -60]
    out = [(f.t, tr) for f in frames(seq) if (tr := d.update(f))]
    assert [tr.voiced for _, tr in out] == [True, False]
    assert out[0][1].at == pytest.approx(0.1)      # 처음 큰 프레임
    assert out[1][1].at == pytest.approx(0.8)      # 처음 작은 프레임 (-52는 끝 기준 -54보다 커서 이어짐)


def test_detector_rejects_bad_margins():
    with pytest.raises(ValueError):
        EnergyPhonationDetector(5, 8)
    with pytest.raises(ValueError):
        F4Config(onset_margin_db=5, offset_margin_db=8)


def test_onset_margin_is_device_setting():
    """B 마이크처럼 목소리가 바닥보다 7dB만 크면 기본(10dB)으로는 못 잡고, 개인 설정(5dB)으로는 잡는다."""
    amp = NOISE * np.sqrt(2) * 10 ** (7 / 20)       # 바닥 + 7dB
    seg = [(T1 + 1.0, T1 + 7.0)]
    r = session(seg, amp=amp, cfg=F4Config(trials=1))[0].run()
    assert r.trials[0].status == f4.NO_ATTEMPT
    r = session(seg, amp=amp, cfg=F4Config(trials=1, onset_margin_db=5, offset_margin_db=3))[0].run()
    assert r.trials[0].status == f4.MEASURED


def test_stability_reflects_level_changes():
    steady = session([(T1 + 1.0, T1 + 7.0)], cfg=F4Config(trials=1))[0].run().trials[0]
    wobble = session([(T1 + 1.0, T1 + 2.5, 0.1), (T1 + 2.5, T1 + 4.0, 0.05),
                      (T1 + 4.0, T1 + 5.5, 0.1), (T1 + 5.5, T1 + 7.0, 0.05)],
                     cfg=F4Config(trials=1))[0].run().trials[0]
    assert wobble.stability_sd_db > steady.stability_sd_db + 2


def test_power_mean_db():
    assert power_mean_db([-20.0, -20.0]) == pytest.approx(-20.0)
    assert power_mean_db([-20.0, -200.0]) == pytest.approx(-20 - 10 * np.log10(2), abs=1e-6)


# ── 설정 ──
def test_settings_from_env(monkeypatch):
    monkeypatch.setenv("F4_TARGET_DURATION_S", "7")
    monkeypatch.setenv("F4_TRIALS_PER_SESSION", "5")
    monkeypatch.setenv("F4_ONSET_MARGIN_DB", "5")
    monkeypatch.setenv("F4_OFFSET_MARGIN_DB", "3")
    monkeypatch.setenv("F4_REST_S", "10")
    monkeypatch.setenv("F4_MAX_TRIAL_S", "30")
    cfg = F4Config.from_settings(load_settings())
    assert (cfg.target_duration_s, cfg.trials, cfg.onset_margin_db, cfg.offset_margin_db) == (7, 5, 5, 3)
    assert (cfg.rest_s, cfg.max_trial_s) == (10, 30)


def test_settings_defaults(monkeypatch):
    for k in ("F4_TARGET_DURATION_S", "F4_TRIALS_PER_SESSION", "F4_ONSET_MARGIN_DB", "F4_OFFSET_MARGIN_DB",
              "F4_REST_S", "F4_MAX_TRIAL_S"):
        monkeypatch.setenv(k, "")
    cfg = F4Config.from_settings(load_settings(), trials=2)
    assert (cfg.target_duration_s, cfg.trials, cfg.onset_margin_db, cfg.offset_margin_db) == (5, 2, 10, 6)
    assert (cfg.rest_s, cfg.max_trial_s) == (5, 40)


def test_invalid_rest_and_max_trial_rejected():
    with pytest.raises(ValueError):
        F4Config(rest_s=-1)
    with pytest.raises(ValueError):
        F4Config(max_trial_s=3)          # 시간 목표(5초)보다 짧음


def test_rest_setting_changes_next_trial_timing():
    """쉬는 시간을 0으로 하면 시도 2가 더 일찍 시작해 같은 발성을 잡는다."""
    segs = [(T1 + 1, T1 + 7), (T1 + 8, T1 + 14)]
    r = session(segs, cfg=F4Config(trials=2, rest_s=0))[0].run()
    assert [t.status for t in r.trials] == [f4.MEASURED, f4.MEASURED]
    r = session(segs, cfg=F4Config(trials=2, rest_s=10))[0].run()
    assert r.trials[1].status == f4.NO_ATTEMPT


# ── 개발용 CLI ──
def test_f4_check_cli_runs_with_mock_mic(monkeypatch, capsys):
    from pi.scripts import f4_check

    mic = MockMicrophone(raw_rate=RATE, gain=5.0, noise=NOISE, seed=1, signal=make_signal([(T1 + 1.0, T1 + 7.0)]))
    mic.device_name, mic.device = "mock", "mock"
    monkeypatch.setattr(f4_check.UsbMicrophone, "from_settings", classmethod(lambda cls, s, **kw: mic))
    assert f4_check.main(["--trials", "1"]) == 0
    out = capsys.readouterr().out
    assert "시도 1: 측정" in out and "시간 목표 달성" in out
    assert "측정된 시도 1 / 안내 1" in out and "미판정 (소음계 보정 없음" in out


def test_format_trial_invalid():
    from pi.scripts.f4_check import format_trial

    line = format_trial(f4.TrialResult(2, f4.INVALID, invalid_reason=f4.CLIPPING, duration_s=3.0))
    assert "미판정(클리핑)" in line and "시간 목표 -" in line
