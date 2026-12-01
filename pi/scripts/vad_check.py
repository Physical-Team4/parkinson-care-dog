"""개발용 VAD·음성 명령 확인 (담당 B, 음성 Phase 4·5). 음성은 저장하지 않는다 (발화 구간의 시각·길이·확률·인식 결과만 출력).

pi.main·Supabase·ESP32를 쓰지 않는다. 마이크와 Silero 모델(--asr면 SenseVoice도)만 쓴다. 로봇 동작과 연결하지 않는다.

    python -m pi.scripts.vad_check --device AB13X --gain 5       # 마이크 30초, 발화마다 한 줄
    python -m pi.scripts.vad_check --seconds 60 --show-prob      # 0.5초마다 최근 확률도 출력
    python -m pi.scripts.vad_check --wav ~/pd-dog-models/samples/silero_test.wav   # 파일로 모델 확인 (16kHz 모노 WAV)
    python -m pi.scripts.vad_check --threshold 0.4 --min-silence-ms 800            # 이번 실행만 기준 변경
    python -m pi.scripts.vad_check --asr                        # 발화마다 음성 명령 인식 결과도 출력 (Phase 5, SenseVoice)
    STT_BACKEND=remote STT_SERVER_URL=ws://<PC>:6006 python -m pi.scripts.vad_check --asr   # PC STT 서버로 인식

옵션은 이번 실행에만 쓰고 .env는 바꾸지 않는다.
"""
from __future__ import annotations

import argparse
import logging
import sys
import time
import wave
from pathlib import Path

import numpy as np

from pi.app.config import load_settings
from pi.app.services.voice.vad import SpeechSegmenter, Utterance, VadConfig


def read_wav_16k(path: Path) -> np.ndarray:
    """16kHz 모노 16bit PCM WAV → float32 -1~1."""
    with wave.open(str(path)) as w:
        if w.getframerate() != 16000 or w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise ValueError(f"16kHz 모노 16bit WAV만 지원: {w.getframerate()}Hz {w.getnchannels()}ch "
                             f"{w.getsampwidth() * 8}bit")
        data = w.readframes(w.getnframes())
    return np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0


def format_utt(u: Utterance) -> str:
    return (f"발화 {u.start_s:7.2f}-{u.end_s:7.2f}s  길이 {u.duration_s:5.2f}s  "
            f"확률 최대 {u.max_prob:.2f} 평균 {u.mean_prob:.2f}  {'최대 길이에서 자름' if u.reason == 'max' else ''}")


def format_cmd(r) -> str:
    if r is None:
        return ""
    if r.event is not None:
        return f"  → 명령 {r.event.command} ({r.event.word}, conf {r.event.conf:.2f})"
    return f"  → 명령 아님 (인식: {r.text or '없음'!s})"


def main(argv: list[str] | None = None, *, model=None, mic=None, recognizer=None) -> int:
    ap = argparse.ArgumentParser(description="VAD 확인 (개발용, 저장 안 함)")
    ap.add_argument("--wav", type=Path, help="마이크 대신 16kHz 모노 WAV 파일")
    ap.add_argument("--device", help="장치 이름 일부 또는 번호 (기본: .env MIC_DEVICE)")
    ap.add_argument("--gain", type=float, help="인식 경로 증폭 (기본: .env MIC_GAIN)")
    ap.add_argument("--rate", type=int, help="입력 샘플레이트 (기본: 장치 기본값)")
    ap.add_argument("--seconds", type=float, default=30.0)
    ap.add_argument("--show-prob", action="store_true", help="0.5초마다 최근 확률 출력")
    ap.add_argument("--model", type=Path, help="모델 경로 (기본: .env VAD_MODEL_PATH)")
    ap.add_argument("--threshold", type=float)
    ap.add_argument("--neg-threshold", type=float)
    ap.add_argument("--min-speech-ms", type=int)
    ap.add_argument("--min-silence-ms", type=int)
    ap.add_argument("--pre-roll-ms", type=int)
    ap.add_argument("--max-utterance", type=float)
    ap.add_argument("--no-state-reset", action="store_true", help="모델 state 초기화 끄기 (비교용)")
    ap.add_argument("--asr", action="store_true",
                    help="발화마다 음성 명령 인식 (SenseVoice, .env STT_BACKEND local=Pi 모델 / remote=PC 서버)")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    s = load_settings()
    ms = lambda v: None if v is None else v / 1000   # noqa: E731
    cfg = VadConfig.from_settings(s, threshold=args.threshold, neg_threshold=args.neg_threshold,
                                  min_speech_s=ms(args.min_speech_ms), min_silence_s=ms(args.min_silence_ms),
                                  pre_roll_s=ms(args.pre_roll_ms), max_utterance_s=args.max_utterance,
                                  state_reset=False if args.no_state_reset else None)
    if model is None:
        from pi.app.adapters.silero_vad import SileroVadOnnx
        path = args.model or s.vad_model_path
        try:
            model = SileroVadOnnx(path)
        except (FileNotFoundError, ImportError) as e:
            print(f"모델을 열 수 없음: {e}", file=sys.stderr)
            return 2
    seg = SpeechSegmenter(model, cfg)
    cmd = None
    if args.asr or recognizer is not None:
        from pi.app.services.voice.commands import CommandRecognizer
        if recognizer is None:
            from pi.app.adapters.remote_stt import create_recognizer
            try:
                recognizer = create_recognizer(s)   # .env STT_BACKEND: local(기본) / remote
            except (FileNotFoundError, ImportError, ValueError) as e:
                print(f"음성 인식기를 만들 수 없음: {e}", file=sys.stderr)
                return 2
            print(f"음성 인식: {s.stt_backend}" + (f" ({s.stt_server_url})" if s.stt_backend == "remote" else ""))
        cmd = CommandRecognizer(recognizer)
    describe = lambda u: format_utt(u) + format_cmd(cmd.handle(u) if cmd else None)   # noqa: E731
    print(f"VAD · 시작 {cfg.threshold:g} / 끝 {cfg.neg_threshold:g} · 최소 발화 {cfg.min_speech_s:g}s · "
          f"무음 {cfg.min_silence_s:g}s · 앞 여유 {cfg.pre_roll_s:g}s · 최대 {cfg.max_utterance_s:g}s · "
          f"state 초기화 {'켬' if cfg.state_reset else '끔'} · 저장 안 함")

    utts: list[Utterance] = []
    if args.wav is not None:
        audio = read_wav_16k(args.wav)
        t0 = time.perf_counter()
        utts = seg.feed_samples(audio) + seg.flush()
        took = time.perf_counter() - t0
        for u in utts:
            print("  " + describe(u))
        print(f"\n── 요약: 파일 {audio.size / 16000:.1f}초 · 발화 {len(utts)}개 · 말소리 합계 "
              f"{sum(u.duration_s for u in utts):.1f}초 · 처리 {took:.2f}초 (실시간의 {took / max(audio.size / 16000, 1e-9):.3f}배)")
        return 0

    own_mic = mic is None
    if own_mic:
        from pi.app.adapters.microphone import UsbMicrophone
        mic = UsbMicrophone.from_settings(s, device=args.device, gain=args.gain, sample_rate=args.rate)
        if mic is None:
            print("장치를 정하세요: --device AB13X 또는 .env MIC_DEVICE", file=sys.stderr)
            return 2
    mic.start()
    fed = 0.0
    next_show = 0.5
    try:
        while fed < args.seconds:
            chunk = mic.read(timeout_s=0.5)
            if chunk is None:
                continue
            fed += chunk.speech_16k.size / 16000
            if not chunk.continuous:
                print(f"  {fed:7.2f}s  입력 끊김 → VAD 초기화", flush=True)
            for u in seg.feed(chunk):
                utts.append(u)
                print("  " + describe(u), flush=True)
            if args.show_prob and fed >= next_show:
                p = seg.last_prob
                print(f"  {fed:7.2f}s  확률 {'-' if p is None else f'{p:.2f}'} {'말하는 중' if seg.in_speech else ''}",
                      flush=True)
                next_show += 0.5
    except KeyboardInterrupt:
        print("\n중지함")
    finally:
        if own_mic:
            mic.close()
    print(f"\n── 요약: {fed:.1f}초 · 발화 {len(utts)}개 · 끊김 초기화 {seg.resets}회 (버린 발화 {seg.dropped_utterances})"
          f" · 모델 state 초기화 {seg.state_resets}회")
    st = getattr(recognizer, "stats", None)
    if st is not None:
        print(f"원격 STT: 요청 {st.requests} · 실패 {st.failures} · 연결 {st.connects}회"
              + (f" · 마지막 오류 {st.last_error}" if st.last_error else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
