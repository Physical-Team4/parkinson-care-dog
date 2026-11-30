"""개발용 F4 지속 발성 측정 (담당 B). 음성은 저장하지 않는다 (프레임별 dB 숫자만 메모리에서 계산).

pi.main·Supabase·ESP32 시리얼을 쓰지 않는다. 로봇 정지 확인도 하지 않으므로 **로봇이 멈춘(또는 꺼진) 상태에서만** 쓴다.

    python -m pi.scripts.f4_check --device AB13X              # .env 설정 + 이번 실행 장치
    python -m pi.scripts.f4_check --trials 1 --target 5        # 시도 수·시간 목표를 이번 실행만 바꿈
    python -m pi.scripts.f4_check --onset-margin 5 --offset-margin 3   # 감지 임계값을 이번 실행만 바꿈

옵션은 이번 실행에만 쓰고 .env는 바꾸지 않는다.
음량은 증폭 전 원본 기준 dBFS(상대값)다. --gain을 바꿔도 F4 결과는 같다 (인식 경로에만 쓰임).
dB SPL·target_db 판정은 소음계 보정이 없어 미판정으로 나온다.
"""
from __future__ import annotations

import argparse
import logging
import sys
from typing import Any

from pi.app.adapters.microphone import UsbMicrophone
from pi.app.config import load_settings
from pi.app.services.voice import f4_session as f4
from pi.app.services.voice.f4_session import F4Config, F4Session, TrialResult, UncheckedStopConfirmer

_STATUS = {f4.MEASURED: "측정", f4.NO_ATTEMPT: "시도 없음", f4.INVALID: "미판정"}
_REASON = {f4.CLIPPING: "클리핑", f4.DROPPED: "데이터 누락", f4.OVERFLOW: "입력 overflow",
           f4.RECONNECT: "재연결", f4.NO_INPUT: "입력 없음"}


def _num(v: float | None, fmt: str) -> str:
    return "-" if v is None else format(v, fmt)


def format_trial(t: TrialResult) -> str:
    status = _STATUS.get(t.status, t.status)
    if t.invalid_reason:
        status += f"({_REASON.get(t.invalid_reason, t.invalid_reason)})"
    goal = {True: "달성", False: "미달", None: "-"}[t.duration_goal_met]
    return (f"시도 {t.index}: {status:<12} 시간 {_num(t.duration_s, '5.1f')}초{' (최대에서 끊음)' if t.hit_max else ''}"
            f" · 시간 목표 {goal} · 평균 {_num(t.mean_dbfs, '6.1f')} 최고 {_num(t.max_dbfs, '6.1f')} dBFS"
            f" · 안정성(표준편차) {_num(t.stability_sd_db, '4.1f')}dB")


def print_event(kind: str, info: dict[str, Any]) -> None:
    if kind == "noise_floor_start":
        print(f"\n조용히 해 주세요. 주변 소리를 {info['seconds']:g}초 동안 잽니다...", flush=True)
    elif kind == "noise_floor":
        print(f"바닥 잡음 {info['floor_dbfs']:.1f} dBFS → 이보다 큰 {info['onset_dbfs']:.1f} dBFS 이상이면 발성으로 봅니다")
    elif kind == "trial_start":
        print(f"\n▶ 시도 {info['index']}: 숨을 크게 들이쉬고 \"아~\"를 길게 내 주세요 ({info['wait_s']:g}초 안에 시작)",
              flush=True)
    elif kind == "trial_end":
        print("  " + format_trial(info["result"]), flush=True)
    elif kind == "rest":
        print(f"\n{info['seconds']:g}초 쉬세요...", flush=True)
    elif kind == "robot_not_stopped":
        print("로봇 정지를 확인하지 못해 측정하지 않았습니다.")
    elif kind == "no_input":
        print("마이크 입력이 들어오지 않습니다 (연결 확인).")


def print_summary(r: f4.F4SessionResult) -> None:
    print("\n── 요약 ──")
    print(f"상태 {r.status} · 바닥 잡음 {_num(r.noise_floor_dbfs, '.1f')} dBFS · 시간 목표 {r.target_duration_s:g}초 (MVP 임시값)")
    print(f"측정된 시도 {r.attempts} / 안내 {len(r.trials)} · 시간 목표 달성 {r.duration_goal_met_count}"
          f" · 미판정 {r.invalid_count} · 최장 {_num(r.best_duration_s, '.1f')}초 · 최고 {_num(r.max_dbfs, '.1f')} dBFS")
    print("음량(dB SPL)·target_db 판정: 미판정 (소음계 보정 없음, dBFS는 같은 장비·거리에서만 비교 가능)")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="F4 지속 발성 측정 (개발용, 저장 안 함, 로봇 정지 확인 안 함)")
    ap.add_argument("--device", help="장치 이름 일부 또는 번호 (기본: .env MIC_DEVICE)")
    ap.add_argument("--gain", type=float, help="인식 경로 증폭 (F4 결과에는 영향 없음)")
    ap.add_argument("--rate", type=int, help="입력 샘플레이트 (기본: 장치 기본값)")
    ap.add_argument("--trials", type=int, help="시도 수 (기본: .env F4_TRIALS_PER_SESSION, 없으면 3)")
    ap.add_argument("--target", type=float, help="시간 목표 초 (기본: .env F4_TARGET_DURATION_S, 없으면 5)")
    ap.add_argument("--onset-margin", type=float, help="바닥 잡음 + 몇 dB부터 발성 시작 (기본: .env, 없으면 10)")
    ap.add_argument("--offset-margin", type=float, help="바닥 잡음 + 몇 dB 아래면 발성 끝 (기본: .env, 없으면 6)")
    ap.add_argument("--rest", type=float, help="시도 사이 쉬는 시간 초 (기본: .env F4_REST_S, 없으면 5)")
    ap.add_argument("--max-trial", type=float, help="한 시도 최대 측정 초 (기본: .env F4_MAX_TRIAL_S, 없으면 40)")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    s = load_settings()
    cfg = F4Config.from_settings(s, trials=args.trials, target_duration_s=args.target,
                                 onset_margin_db=args.onset_margin, offset_margin_db=args.offset_margin,
                                 rest_s=args.rest, max_trial_s=args.max_trial)
    mic = UsbMicrophone.from_settings(s, device=args.device, gain=args.gain, sample_rate=args.rate)
    if mic is None:
        print("장치를 정하세요: --device AB13X 또는 .env MIC_DEVICE (목록: python -m pi.scripts.voice_check --list)",
              file=sys.stderr)
        return 2
    print(f"F4 측정 · 시도 {cfg.trials}회 · 시간 목표 {cfg.target_duration_s:g}초 · 감지 +{cfg.onset_margin_db:g}/"
          f"+{cfg.offset_margin_db:g}dB · 저장 안 함 · Ctrl+C로 중지")
    print("로봇 정지 확인을 하지 않습니다. 로봇이 멈춘 상태에서만 쓰세요. 입과 마이크 거리를 매번 같게 (권장 30cm).")
    mic.start()
    try:
        result = F4Session(mic, UncheckedStopConfirmer(), cfg, on_event=print_event).run()
    except KeyboardInterrupt:
        print("\n중지함")
        return 130
    finally:
        mic.close()
    print(f"장치 {mic.device_name or mic.device} · 입력 {mic.raw_rate}Hz · gain {mic.gain:g} (F4는 원본 사용)")
    print_summary(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
