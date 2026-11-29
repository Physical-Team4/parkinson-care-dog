"""개발용 마이크 입력 확인 (담당 B). 음성은 저장하지 않는다 (메모리에서 숫자만 계산하고 버림).

pi.main·Supabase·ESP32 시리얼을 쓰지 않는다. 마이크만 연다.

    python -m pi.scripts.voice_check --list                      # 입력 장치 목록
    python -m pi.scripts.voice_check --device AB13X --gain 5     # 20초 동안 0.25초마다 레벨 출력
    python -m pi.scripts.voice_check --seconds 60                # .env의 MIC_DEVICE·MIC_GAIN 사용

--device·--gain·--rate는 이번 실행에만 쓰고 .env는 바꾸지 않는다.
출력: 원본(raw, 증폭 없음 = F4 기준) dBFS, 증폭 후(speech_16k) dBFS, 클리핑 비율, 버퍼 초과·overflow, 연결 상태.
"""
from __future__ import annotations

import argparse
import logging
import sys
import time

import numpy as np

from pi.app.adapters.audio_dsp import SPEECH_SAMPLE_RATE
from pi.app.adapters.base import AudioChunk
from pi.app.adapters.microphone import UsbMicrophone, _load_sounddevice
from pi.app.config import load_settings


def db(v: float) -> float:
    return 20.0 * float(np.log10(max(v, 1e-10)))


class Window:
    """출력 한 줄(interval) 동안의 덩어리를 모은다."""

    def __init__(self) -> None:
        self.raw: list[np.ndarray] = []
        self.speech: list[np.ndarray] = []
        self.raw_clip = 0.0
        self.gain_clip = 0.0
        self.dropped = 0
        self.overflow = 0
        self.reconnected = False

    def add(self, c: AudioChunk) -> None:
        self.raw.append(c.raw)
        self.speech.append(c.speech_16k)
        self.raw_clip += c.raw_clip_ratio * c.raw.size
        self.gain_clip += c.gain_clip_ratio * c.speech_16k.size
        self.dropped += c.dropped_frames
        self.overflow += int(c.overflow)
        self.reconnected |= c.after_reconnect and c.seq == 0

    def line(self, connected: bool) -> str:
        if not self.raw:
            return "입력 없음" + ("" if connected else " (끊김, 다시 연결 시도 중)")
        r = np.concatenate(self.raw)
        s = np.concatenate(self.speech)
        flags = []
        if self.dropped:
            flags.append(f"버림 {self.dropped}샘플")
        if self.overflow:
            flags.append(f"overflow {self.overflow}")
        if self.reconnected:
            flags.append("연결됨")
        return (f"원본 RMS {db(np.sqrt(np.mean(r * r))):6.1f} 최고 {db(np.max(np.abs(r))):6.1f} | "
                f"증폭 RMS {db(np.sqrt(np.mean(s * s))):6.1f} 최고 {db(np.max(np.abs(s))):6.1f} | "
                f"클리핑 원본 {100 * self.raw_clip / r.size:5.2f}% 증폭 {100 * self.gain_clip / s.size:5.2f}%"
                + (f"  [{', '.join(flags)}]" if flags else ""))


def list_devices() -> None:
    sd = _load_sounddevice()
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] > 0:
            print(f"{i:3d}  {d['name']}  (입력 {d['max_input_channels']}ch, 기본 {int(d['default_samplerate'])}Hz)")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="마이크 입력 확인 (저장 안 함)")
    ap.add_argument("--list", action="store_true", help="입력 장치 목록")
    ap.add_argument("--device", help="장치 이름 일부 또는 번호 (기본: .env MIC_DEVICE)")
    ap.add_argument("--gain", type=float, help="이번 실행의 증폭 배율 (기본: .env MIC_GAIN, 없으면 1.0)")
    ap.add_argument("--rate", type=int, help="입력 샘플레이트 (기본: 장치 기본값)")
    ap.add_argument("--seconds", type=float, default=20.0)
    ap.add_argument("--interval", type=float, default=0.25, help="출력 간격(초)")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    if args.list:
        list_devices()
        return 0
    mic = UsbMicrophone.from_settings(load_settings(), device=args.device, gain=args.gain,
                                      sample_rate=args.rate)
    if mic is None:
        print("장치를 정하세요: --device AB13X 또는 .env MIC_DEVICE (목록: --list)", file=sys.stderr)
        return 2

    mic.start()
    print(f"장치 {mic.device_name or mic.device} · 입력 {mic.raw_rate}Hz → {SPEECH_SAMPLE_RATE}Hz · gain {mic.gain:g}"
          f" · {args.seconds:g}초 (Ctrl+C로 중지, 저장 안 함)")
    total_raw = total_16k = 0
    gain_clip_sum = raw_clip_sum = 0.0
    worst_gain_clip = 0.0
    t0 = time.monotonic()
    try:
        while time.monotonic() - t0 < args.seconds:
            w = Window()
            t_end = time.monotonic() + args.interval
            while time.monotonic() < t_end:
                c = mic.read(timeout_s=max(0.01, t_end - time.monotonic()))
                if c is None:
                    continue
                w.add(c)
                total_raw += c.raw.size
                total_16k += c.speech_16k.size
                raw_clip_sum += c.raw_clip_ratio * c.raw.size
                gain_clip_sum += c.gain_clip_ratio * c.speech_16k.size
                worst_gain_clip = max(worst_gain_clip, c.gain_clip_ratio)
            print(f"{time.monotonic() - t0:6.2f}s  {w.line(mic.connected)}", flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        elapsed = time.monotonic() - t0
        st = mic.stats()
        mic.close()

    rate = mic.raw_rate or 0
    print("\n── 요약 ──")
    print(f"시간 {elapsed:.1f}s · 원본 {total_raw}샘플 ({total_raw / rate if rate else 0:.2f}s) · "
          f"16kHz {total_16k}샘플 ({total_16k / SPEECH_SAMPLE_RATE:.2f}s)")
    if total_raw:
        print(f"변환 비율 {total_16k / total_raw:.5f} (기대 {SPEECH_SAMPLE_RATE / rate:.5f})")
        print(f"클리핑: 원본 {100 * raw_clip_sum / total_raw:.3f}% · 증폭 후 {100 * gain_clip_sum / max(total_16k, 1):.3f}%"
              f" (덩어리 최대 {100 * worst_gain_clip:.2f}%)")
    print(f"버퍼 초과로 버린 샘플 {st.queue_dropped_frames} · overflow {st.overflow_count} · "
          f"재연결 {st.reconnects} · 열기 실패 {st.open_failures} · 장치 목록 갱신 {st.device_refreshes}"
          f" (실패 {st.refresh_failures})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
