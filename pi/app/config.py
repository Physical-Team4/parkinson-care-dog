"""설정 읽기. .env와 환경변수에서만 읽고, 값을 하드코딩하지 않는다.

다른 모듈은 os.environ을 직접 읽지 말고 load_settings()로 받은 Settings를 쓴다.
새 변수가 필요하면 .env.example에 이름을 추가하고 여기에 필드를 추가한다.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import time
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - dotenv 없는 환경에서도 동작
    load_dotenv = None

REPO_ROOT = Path(__file__).resolve().parents[2]


def _bool(value: str | None, default: bool = False) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _int(value: str | None, default: int) -> int:
    return int(value) if value else default


def _float(value: str | None, default: float) -> float:
    return float(value) if value not in (None, "") else default


def _opt_int(value: str | None) -> int | None:
    return int(value) if value not in (None, "") else None


def _track(value: str | None, default: int) -> int | None:
    """MP3 트랙 번호: 비우면 기본값, 0이면 None(그 안내 끔)."""
    if value is None or value.strip() == "":
        return default
    n = int(value)
    return n if n > 0 else None


def _opt_float(value: str | None) -> float | None:
    return float(value) if value not in (None, "") else None


def _int_tuple(value: str | None) -> tuple[int, ...]:
    """"10,11" → (10, 11). 비어 있으면 ()."""
    return tuple(int(v) for v in (value or "").replace(" ", "").split(",") if v)


def _hours(value: str | None) -> tuple[time, time] | None:
    """"22:00-07:00" → (22:00, 07:00). 자정을 넘어도 됨. "24:00"은 하루 끝. 비어 있으면 None."""
    if not value:
        return None
    a, b = value.replace(" ", "").split("-")

    def t(x: str) -> time:
        h, m = (int(v) for v in x.split(":"))
        return time.max if (h, m) == (24, 0) else time(h, m)
    return t(a), t(b)


@dataclass(frozen=True)
class Settings:
    mock_hardware: bool
    supabase_url: str | None
    # Pi 전용 service_role(secret) 키. RLS를 우회하므로 로그·예외 메시지에 절대 출력 금지
    supabase_service_key: str | None = field(repr=False)
    esp32_serial_port: str | None
    esp32_serial_baud: int
    queue_path: Path          # 오프라인 대기열 SQLite (Supabase 재전송용)
    log_dir: Path
    model_dir: Path

    # ── X1200 UPS (docs/hardware.md, docs/setup.md 2-6) ──
    # GPIO6 전원 차단 감지(PLD)에서 "외부 전원 있음"일 때 읽히는 값 (0 또는 1).
    # 미확정 → None이면 전원 차단 감지·pi_charging 끔 (경고). setup.md 2-6에서 실측 후 .env에.
    x1200_pld_power_ok_level: int | None = None
    # 외부 전원이 빠지면 종료할지. 로봇은 평소 배터리로 다니므로 기본 False (docs/todo.md)
    pi_shutdown_on_power_loss: bool = False
    x1200_i2c_bus: int = 1          # GPIO 2·3 (I²C1)
    x1200_i2c_addr: int = 0x36      # 잔량 칩
    x1200_pld_gpio: int = 6         # ⚠️ 다른 용도 금지

    # ── Pi 배터리 정책 (services/power.py) ──
    pi_battery_low_pct: float = 20.0        # 미만 → ESP32에 pi_low (대시보드 battery_low 기준과 같음)
    pi_battery_low_clear_pct: float = 25.0  # 이 이상으로 회복하면 pi_low 다시 보낼 수 있음
    pi_battery_shutdown_pct: float = 10.0   # 미만 → 안전 종료. 5~10 사이에서 부하 테스트 후 조정 (todo.md)
    pi_shutdown_confirm_checks: int = 3     # 연속 N번 확인돼야 종료 (순간 전압 강하 무시)
    power_check_interval_s: float = 5.0

    # ── 마이크 입력 (음성 명령·F4·F5 공통, adapters/microphone.py, docs/setup.md 2-7) ──
    # 장치 이름 일부(예: AB13X) 또는 PortAudio 번호. 카드 번호는 바뀔 수 있어 이름 권장. None이면 마이크 끔 (경고)
    mic_device: str | None = None
    # 입력 샘플레이트. None이면 장치 기본값 (AB13X 48000). 인식용 출력은 항상 16kHz로 변환
    mic_sample_rate: int | None = None
    # 인식 경로(speech_16k)에만 쓰는 임시 소프트웨어 증폭. F4 원본(raw)·record()에는 쓰지 않는다.
    # 기본 1.0 = 끔 (정상 마이크 기준). 장비별 값은 각자 .env에만 (D-014 제안·PR #52, 새 마이크 수령 후 재검증)
    mic_gain: float = 1.0
    mic_block_s: float = 0.1                # 덩어리 길이
    mic_queue_max_s: float = 2.0            # 안 읽힌 입력이 이보다 쌓이면 오래된 것부터 버림 (dropped_frames로 표시)
    mic_reconnect_interval_s: float = 2.0   # 장치 없음·끊김 → 이 간격으로 다시 열기
    # 음성 Phase 4 VAD (services/voice/vad.py, adapters/silero_vad.py). 초기값은 제안값, 작은 목소리·짧은 명령·느린 발화에 맞게 .env로
    vad_model_path: Path | None = None      # 기본 model_dir/silero_vad.onnx (.env VAD_MODEL_PATH, 상대 경로면 model_dir 기준)
    vad_threshold: float = 0.5              # 말 시작 확률
    vad_neg_threshold: float = 0.35         # 말하는 중 무음 후보 확률 (시작보다 낮게)
    vad_min_speech_ms: int = 250            # 이보다 짧은 발화는 버림
    vad_min_silence_ms: int = 500           # 무음이 이만큼 이어지면 발화 끝 (느린 발화면 늘림)
    vad_pre_roll_ms: int = 300              # 발화 앞에 붙이는 소리
    vad_max_utterance_s: float = 6.0        # 한 발화 최대
    # 음성 Phase 5 명령 인식 (adapters/sense_voice.py). 기본 model_dir/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17
    # (.env SENSE_VOICE_MODEL_DIR, 상대 경로면 model_dir 기준)
    sense_voice_model_dir: Path | None = None
    vad_state_reset: bool = True            # 발화 끝·조용한 동안 모델 state 초기화 (services/voice/vad.py 설명)
    # 음성 명령 인식 위치 (adapters/remote_stt.py create_recognizer). local = Pi SenseVoice (기본),
    # remote = PC STT 서버 (pc/stt_server/README.md). remote 실패 시 명령 미실행, Pi 모델로 바꾸지 않음
    stt_backend: str = "local"
    stt_server_url: str | None = None      # remote 서버 주소 (.env STT_SERVER_URL, 예: ws://192.168.0.10:6006)
    stt_timeout_s: float = 2.0             # remote 연결·응답 각각의 최대 대기
    # 음성 명령 → ESP32 walk·stop 연결 (controllers/voice_controller.py, Phase 7 일부). 기본 false = 마이크를 열지 않음.
    # 켜도 "출발/걷자"→walk, "멈춰/멈춰 주세요"→stop만. 담당자 협의·안전 조건 확인 전에는 켜지 않는다 (docs/features.md Phase 7)
    voice_commands_enabled: bool = False
    mic_stall_timeout_s: float = 1.0        # 스트림이 열려 있어도 이 시간 동안 입력이 없으면 끊김으로 봄 (USB 분리 직후 CPU 100% 구간을 줄이려고 짧게)

    # ── 비전 F6·F7 (docs/features.md "F6·F7 비전 계획") ──
    # pose 모델 .hef 경로 (.env POSE_HEF, 상대 경로면 model_dir 기준. 예: hailo8l/yolov8s_pose.hef).
    # 모델은 벤치마크 후 선택(D-010) → 미정이면 None, 비전 기능 끔 (경고).
    pose_hef: Path | None = None
    camera_width: int = 640     # 640×480이면 모델 입력 640×640에 축소 없이 패딩만
    camera_height: int = 480
    # 카메라 장착 방향 보정 (.env CAMERA_HFLIP / CAMERA_VFLIP). 거꾸로 달았으면 둘 다 true = 180° 회전
    camera_hflip: bool = False
    camera_vflip: bool = False
    # 검출 후처리. 임시값 (Ultralytics 기본에 가까움) → 벤치마크·누운 자세 측정 후 조정 (docs/todo.md)
    pose_score_threshold: float = 0.5
    pose_iou_threshold: float = 0.7
    pose_max_people: int = 3

    # ── 로봇 이동: 마커 (docs/navigation.md) ──
    marker_dict: str = "DICT_4X4_50"
    # 인쇄한 마커 한 변(cm), 카메라 초점거리(px). M0 실측(marker_test --at-cm) 후 .env에. None이면 거리·방향 추정 끔
    marker_size_cm: float | None = None
    camera_focal_px: float | None = None

    # ── 잠자리 마커 (F6, docs/features.md) ──
    # 요를 펴는 자리 머리맡에 붙인 마커 번호 (.env SLEEP_MARKER_IDS=10,11). 취침 시간대(.env SLEEP_HOURS=22:00-07:00)도
    # 있어야 동작한다 (시간대 없이 쓰면 낮에 잠자리 근처에서 쓰러진 경우까지 잠으로 넘길 수 있음). 항상: 00:00-24:00
    sleep_marker_ids: tuple[int, ...] = ()
    sleep_hours: tuple[time, time] | None = None
    sleep_marker_margin: float = 0.5        # 누운 사람 bbox를 가로·세로 크기의 이 비율만큼 넓힌 범위 안에 마커 중심이 있으면 "근처"

    # ── F6·F7 판정 (services/vision/). ⚠️ 전부 임시값 → 집에서 실측 후 조정 (docs/todo.md) ──
    # 비율은 모두 "사람 bbox 높이 대비" (거리와 무관). 각도는 몸통(어깨 중점→엉덩이 중점)과 수직선 사이.
    vision_kpt_min_conf: float = 0.5        # 이 이상이어야 "보이는 관절"
    # 여러 사람 추적: 박스 겹침(IoU) ≥ 이 값이면 같은 사람. 아니면 중심 거리/이전 박스 높이 ≤ center_max_ratio
    track_iou_min: float = 0.3
    track_center_max_ratio: float = 0.8
    # 새로 나타난 사람은 이 시간 동안 연속으로 보여야 인정 (잠깐씩 잡히는 가짜 사람 거르기). 0=바로 인정
    # 프레임 수가 아니라 시간 → fps가 달라도 같음 (집 시험 30fps에서 0.3초짜리 가짜가 5프레임 기준을 통과함)
    track_confirm_s: float = 0.5
    # "한 명뿐이면 그냥 이음"은 박스 넓이가 이 배수 이내일 때만 (서기 0.16x0.82 ↔ 누움 0.77x0.14는 거의 같음,
    # 화면 끝 조각 0.03x0.18은 사람 박스의 1/25). None=안 봄
    track_fallback_max_area_ratio: float | None = 4.0
    # 공통: 어깨 1개 이상 + 엉덩이 1개 이상 보여야 판정. 아니면 "판정 불가" (팔만 보이는 경우 등)
    vision_lost_tolerance_s: float = 2.0    # 판정 불가 프레임이 이 시간 이내면 직전 상태 유지
    # F6 자세
    fall_lying_angle_deg: float = 60.0      # 몸통 각도 ≥ 이 값 → 누움 후보
    fall_lying_min_aspect: float | None = 1.0   # 누움은 bbox 가로/세로 ≥ 이 값도 필요 (숙인 자세 제외). None=안 봄
    sit_thigh_max_ratio: float = 0.5        # |무릎y-엉덩이y| / 몸통 길이 < 이 값 → 앉음 (허벅지가 수평)
    # 카메라와 일직선으로 누움 (낮은 카메라에서 몸통이 짧게·뒤집혀 보여 각도로 못 잡음, 집 시험 2026-11-29 2/2 놓침):
    # 기준 자세보다 엉덩이가 slow_fall_hip_drop_ratio 이상 내려갔고, 몸통 길이가 기준의 이 비율 미만이거나 뒤집혔고,
    # bbox가 fall_lying_min_aspect 이상 가로로 넓으면 "누움". None=끔
    fall_axial_torso_ratio: float | None = 0.5
    # F6 쓰러짐
    fall_descent_window_s: float = 1.0      # 이 시간 안에
    fall_descent_ratio: float = 0.4         # 머리가 (서 있을 때 키의) 이 비율 이상 내려가면 "쓰러지는 중"
    fall_confirm_window_s: float = 10.0     # 쓰러지는 중 시작 후 이 시간 안에
    fall_confirm_lying_s: float = 3.0       # 누운 자세가 이만큼 이어지면 낙상 확정
    # F6 느린 낙상 vs 스스로 눕기 (엉덩이 높이). 앉기·서기를 settle_s 이상 유지한 자세가 "기준 자세"
    fall_settle_s: float = 5.0
    fall_onset_max_gap_s: float = 15.0      # 기준 자세 → 누움까지 이 시간 안이어야 "눕는 과정을 봄"
    # 짧은 기준: settle_s를 못 채웠어도(화면에 막 들어옴) 눕기 직전 short_ref_window_s 동안 앉기·서기를
    # short_ref_min_s 이상 봤으면 그중 가장 높은 엉덩이를 기준으로 쓴다 (집 시험 2026-11-29: 들어와 바닥에 앉았다 눕기 → 오알람)
    fall_short_ref_window_s: float = 3.0
    fall_short_ref_min_s: float = 1.0
    # 기준 자세 대비 엉덩이 하강 / 기준 몸통 길이 ≥ 이 값 → 느린 낙상 (소파에 눕기는 엉덩이 높이가 거의 그대로)
    slow_fall_hip_drop_ratio: float = 0.5
    slow_fall_confirm_s: float = 5.0        # 느린 낙상: 누운 자세가 이만큼 이어지면 알람
    fall_conf_slow: float = 0.9
    # 눕는 과정을 못 봤는데 누운 자세가 이만큼 이어지면 알람 (낮은 confidence). None=끔
    fall_lying_only_s: float | None = 60.0
    # 마지막 상태 기억: 사람을 놓쳐도 이 시간 동안 마지막 상태(쉬며 누움/서 있음 등)를 기억
    vision_context_memory_s: float = 1800.0
    # 마지막에 서 있던 사람이 (과정을 못 봤는데) 누워 있으면 → 이 시간 후 알람 (넘어졌을 가능성 높음)
    fall_unseen_after_standing_s: float = 10.0
    fall_conf_unseen_standing: float = 0.8
    # 이불 단서: 눕는 과정을 못 봤고 상체만 보이며 무릎·발목이 계속 안 보이면 (이불 덮음) 대기를 이만큼으로. None=안 씀
    fall_lying_only_covered_s: float | None = 300.0
    fall_covered_min_ratio: float = 0.8     # 누운 프레임 중 하체가 안 보인 비율이 이 이상이면 "덮음"
    # 취침 선언("잘게" 음성·대시보드): 선언 후 이 시간 안에 눕지 않으면 선언 취소
    sleep_declared_timeout_s: float = 1800.0
    fall_conf_descent: float = 1.0          # confidence = 이 가중치 × 핵심 관절 평균 신뢰도
    fall_conf_lying_only: float = 0.6
    fall_rearm_upright_s: float = 5.0       # 알람 후 이만큼 일어서/앉아 있어야 다음 낙상 알람 가능
    # F7 무움직임
    # 자세별: 이 시간 동안 움직임이 없으면 알람. None=그 자세에서는 알람 안 함
    no_motion_minutes: float = 10.0                 # 그 외 (누움 등, 쉬는 중이 아닌 경우)
    no_motion_minutes_standing: float = 5.0         # 서서 굳어 있음은 짧게
    no_motion_minutes_sitting: float = 30.0         # TV·독서 고려
    no_motion_minutes_resting: float | None = None  # 스스로 누워 쉬는 중(잠) → 끔
    no_motion_pause_multi: bool = True              # 2명 이상 보이면 F7 멈춤 (다른 사람이 같이 있음)
    no_motion_threshold: float = 0.05       # 기준 자세 대비 관절 평균 이동 (bbox 높이 비율) > 이 값 → 움직임
    no_motion_absent_reset_s: float = 10.0  # 사람 없음/판정 불가가 이보다 길면 누적 초기화
    no_motion_min_common_kpts: int = 4      # 이동량 계산에 필요한 공통 관절 수
    # ESP32 status.mode 중 로봇이 움직이는 모드 → F7 누적 멈춤·초기화 (docs/serial-protocol.md)
    robot_moving_modes: tuple[str, ...] = ("walking", "navigating")

    # ── 로봇 이동: 마커 하나로 다가가기 (services/nav/approach.py, scripts/nav_approach.py). ⚠️ 전부 임시값 ──
    nav_hz: float = 5.0                 # nav_move 다시 보내는 주기
    nav_ttl_ms: int = 600               # 이 안에 다음 명령이 없으면 ESP32가 스스로 정지
    nav_stride_mm: int = 40             # 마커가 가운데일 때 보폭. M0(2026-11-30): 25 ≈ 3cm/s, 40 ≈ 6cm/s. 흔들리면 --stride 25
    nav_align_stride_mm: int = 0        # 마커가 옆에 있을 때 보폭. M0: move(0, ±30) ≈ 9°/s 거의 제자리 회전 → 0
    nav_align_turn_deg: float | None = 30.0   # 정렬 중 고정 회전 각도 (None이면 아래 gain 비례)
    nav_turn_gain_deg: float = 60.0     # 각도 = -gain × (마커 가로 위치 - 0.5). 오른쪽에 있으면 오른쪽(-)으로
    nav_align_tol: float = 0.12         # 가로 위치가 가운데에서 이만큼 밖이면 정렬(제자리 회전), 절반 안으로 오면 다시 직진
    nav_coast_s: float = 0.0            # 마커를 잠깐 못 봐도 이 시간까지 직전 명령으로 계속 걷기. 1.0은 더 튀어서 끔 (2026-11-30 실기기)
    nav_angle_step_deg: int = 5        # 각도를 5° 단위로 (0.2초마다 1°씩 바뀌면 걸음이 흔들림, 2026-11-30 실기기)
    nav_stop_side_px: float = 200.0     # 마커 한 변이 이 px 이상이면 도착 (15cm 마커 약 60cm, B 측정 기준 추정)
    nav_stop_cm: float = 60.0           # MARKER_SIZE_CM·CAMERA_FOCAL_PX가 있으면 거리로 도착 판단
    nav_near_done: float = 0.85         # 도착 크기의 85%(200px → 170px) 이상에서 놓치면 도착으로 봄. 0이면 끔
                                        # 실기기 2026-12-02: 178·183·200px에서 놓친 뒤 뒤로·비켜 가기·한 바퀴 반복
    nav_lost_s: float = 1.5             # 마커를 이만큼 못 보면 "놓침" (그동안은 멈춰서 기다림)
    nav_search_turn_deg: float | None = 30.0   # 마커를 1.5초 못 보면 제자리에서 이 각도로 돌며 찾기 (마지막으로 본 쪽으로). None = 끔
    nav_search_s: float = 47.0          # 한 번 둘러보기(제자리 회전) 시간 = 한 바퀴. 실측 2026-12-01 A: move(0, ±30) 한 바퀴 47초 (≈ 7.7°/s)
    nav_explore_walk_s: float = 15.0    # 둘러봐도 없으면 앞으로 걷는 최대 시간 (보폭 40 ≈ 6cm/s → 약 90cm). 막히면 그 전에 뒤로·돌기. 0이면 걷지 않음
                                        # 2026-12-01: 8초는 3분에 1.5m밖에 못 감 → 15초
    nav_explore_avoid_s: float = 12.0   # 막혔을 때 제자리 회전 시간 (7.7°/s × 12초 ≈ 90°) 후 다시 걷기 / 비켜 가기
    nav_explore_s: float = 180.0        # 찾기 전체 시간 제한 (3분). 못 찾으면 멈춤
    # 막혔을 때 (2026-12-01 실기기: 벽에 붙어 제자리 회전하다 부딪힘, 마커로 가다 막히면 40초 넘게 제자리)
    nav_back_s: float = 2.0             # 앞 25cm 장애물이면 먼저 뒤로 걷기 (보폭 40 ≈ 12cm). 뒤에는 센서 없음
    nav_detour_s: float = 8.0           # 마커로 가다 막히면: 뒤로 → 약 90° 돌기 → 이만큼 옆으로 걷기 (≈ 48cm) → 다시 마커 쪽
                                        # 실기기 2026-12-01: 4초(24cm)는 상자 뒤 마커가 계속 가려짐 → 8초
    nav_post_detour_scan_s: float = 18.0  # 비켜 간 뒤 마커 쪽으로 이만큼(≈ 140°)만 둘러보고 없으면 같은 쪽으로 한 번 더 비켜 가기
    nav_clear_cm: float | None = 30.0   # 둘러보기(제자리 회전) 전 앞이 이보다 가까우면 먼저 뒤로
    nav_block_cm: float | None = 48.0   # 다가가다 마커를 놓쳤을 때 앞이 이보다 가까우면 물체가 가린 것 → 둘러보지 않고 비켜 가기
                                        # 실기기 2026-12-01: 47.2cm에서 가려졌는데 40이라 놓침 → 48 (초음파는 50 이상 = 아무것도 없음)
    nav_blind_s: float = 12.0           # 거의 정면의 마커를 놓치면(50cm 밖 물체가 가림) 둘러보기 전에 그 방향으로 더 걷기 (≈ 70cm).
                                        # 물체가 30cm 안이면 비켜 가기. 실기기 2026-12-01: 바로 둘러보기로 110초 손해
    nav_avoid_cm: float | None = 30.0   # 앞으로 걷다 초음파가 이 안을 2번 연속이면 Pi가 먼저 비켜 가기 (ESP32 25cm 정지 전에).
                                        # 50cm 밖 물체도 다가가다 30cm가 되면 비켜 간다 (A 요청 2026-12-01). None이면 ESP32 정지만
    nav_home_map: Path | None = None    # 집 지도(마커 연결표, services/nav/home_map.py). 기본 ~/pd-dog-data/home_map.yaml (.env NAV_HOME_MAP)
    nav_find_s: float = 10.0           # 시작 후 마커를 한 번도 못 봤을 때 이만큼 기다림 ("찾는 중")
    # M6 앱 이동 (대시보드 robot_commands, controllers/nav_controller.py). false면 명령을 가져오지 않음 (.env NAV_APP_ENABLED)
    nav_app_enabled: bool = True
    # M5 줄인 버전: 방에 도착하면 제자리에서만 돌며 사람 지켜보기 (걷지 않음). 대시보드 설정 watch_after_arrival로도 끔
    nav_watch_enabled: bool = True          # .env NAV_WATCH_ENABLED (false면 기능 자체를 끔)
    nav_watch_max_deg: float = 90.0         # 마커 방향 기준 좌우 최대 회전 (다음 길찾기 때 마커를 빨리 다시 찾게)
    nav_watch_rescan_s: float = 300.0       # 사람이 안 보이면 이만큼마다 한 번 둘러보기 (계속 돌면 서보 열·배터리)
    voice_guide_commands_enabled: bool = True   # 대시보드 F4 발성 안내 시작·멈춤 (robot_commands voice_guide_*). MP3 번호 없으면 no_sound
    rhythm_commands_enabled: bool = True   # 대시보드 리듬 보행 시작·정지 (robot_commands rhythm_*). .env RHYTHM_COMMANDS_ENABLED
    nav_poll_s: float = 2.0             # 대시보드 명령 가져오기 주기 (별도 스레드)
    nav_lost_alert_s: float = 420.0     # 지도 마커를 이만큼(7분) 못 보면 멈춤 + "길 잃음" 알람 (A 결정 2026-12-02, .env NAV_LOST_ALERT_S)

    # 주기 (docs/api.md)
    status_interval_s: float = 2.0
    pose_interval_s: float = 0.4
    pose_topic: str = "robot:pose"
    # 비전 루프 (pi/main.py → controllers/vision_controller.py). false면 카메라·Hailo를 열지 않음 (.env VISION_ENABLED)
    vision_enabled: bool = True
    # 비전 처리 최대 FPS (.env VISION_MAX_FPS, 0이면 제한 없음 = 카메라 속도 약 25). 판정 규칙은 모두 시간 기준이라 FPS와 무관.
    # 2026-12-02 A: load_test 20분 25 FPS에서 최고 78°C·배터리 시간당 약 95%p → 20으로 낮춤 (전력·발열 감소)
    vision_max_fps: float = 20.0
    # 자세 Realtime Broadcast (0.4초). Broadcast 메시지 수가 무료 한도를 넘을 수 있어 끌 수 있게 (.env POSE_BROADCAST,
    # docs/todo.md "포즈 Broadcast 메시지 수"). 꺼도 낙상·무움직임 알람은 그대로 감
    pose_broadcast: bool = True
    # ESP32 status가 이 시간 넘게 없으면 esp32_ok=false (docs/serial-protocol.md)
    esp32_status_timeout_s: float = 3.0
    heartbeat_interval_s: float = 1.0
    # 대시보드 설정 → ESP32 settings (services/settings_sync.py). 시계는 ESP32에 없어서 주기적으로 맞춤
    settings_poll_interval_s: float = 20.0
    esp32_clock_sync_interval_s: float = 600.0
    # F1: ESP32 MED_CONFIRM_TIMEOUT_MS(30분)와 같게. 로봇이 잊은 pending을 이만큼 + 여유 뒤 missed로
    medication_confirm_timeout_s: float = 1800.0
    medication_missed_grace_s: float = 120.0
    medication_check_interval_s: float = 30.0
    # 대기열 재전송
    queue_flush_interval_s: float = 5.0
    queue_max_backoff_s: float = 300.0

    # ── F4 발성 훈련 음성 안내 (D-016, services/voice/f4_guide.py). 측정 없음, 마이크 안 씀 ──
    # MP3 트랙 번호 = MechDog SD 카드 파일 번호. 문구 파일이 아직 없어 미정 → None이면 안내 끔 (경고).
    # 시작·발성 안내·쉬기·끝은 필수, 준비(숨 들이쉬기)는 선택. 횟수·시간은 임시값 (팀 협의, docs/todo.md "F4 안내형 준비")
    # SD 카드 MP3/0031~0035 (B 제작 2026-12-03, docs/validation/2026-12-03-f4-guide-audio-sd-card.md).
    # 2026-12-03 A: 실기기에서 번호대로 재생 확인 (31). .env F4_GUIDE_TRACK_*로 바꿀 수 있음, 0이면 끔
    f4_guide_track_start: int | None = 31
    f4_guide_track_ready: int | None = 32
    f4_guide_track_phonate: int | None = 33
    f4_guide_track_rest: int | None = 34
    f4_guide_track_end: int | None = 35
    f4_guide_reps: int = 3
    f4_guide_phonate_s: float = 10.0
    f4_guide_rest_s: float = 5.0
    f4_guide_prompt_s: float = 5.0          # 안내 음성 한 개 길이 추정 (MP3 모듈이 재생 끝을 안 알려 줌) → 파일 만든 뒤 실측
    f4_guide_mic_guard_tail_s: float = 1.0  # 안내가 끝난 뒤에도 마이크 입력을 무시하는 여유 (방 울림)


SENSE_VOICE_MODEL_NAME = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17"


def load_settings(env_file: Path | None = None) -> Settings:
    if load_dotenv is not None:
        load_dotenv(env_file or REPO_ROOT / ".env", override=False)
    env = os.environ
    data_dir = Path.home() / "pd-dog-data"
    model_dir = Path(env.get("PD_DOG_MODEL_DIR") or Path.home() / "pd-dog-models")
    pose_hef = Path(env["POSE_HEF"]) if env.get("POSE_HEF") else None
    if pose_hef is not None and not pose_hef.is_absolute():
        pose_hef = model_dir / pose_hef
    vad_model_path = Path(env.get("VAD_MODEL_PATH") or "silero_vad.onnx")
    if not vad_model_path.is_absolute():
        vad_model_path = model_dir / vad_model_path
    sense_voice_model_dir = Path(env.get("SENSE_VOICE_MODEL_DIR") or SENSE_VOICE_MODEL_NAME)
    if not sense_voice_model_dir.is_absolute():
        sense_voice_model_dir = model_dir / sense_voice_model_dir
    return Settings(
        mock_hardware=_bool(env.get("PD_DOG_MOCK_HARDWARE"), default=False),
        supabase_url=env.get("SUPABASE_URL") or None,
        supabase_service_key=env.get("SUPABASE_SERVICE_ROLE_KEY") or None,
        esp32_serial_port=env.get("ESP32_SERIAL_PORT") or None,
        esp32_serial_baud=_int(env.get("ESP32_SERIAL_BAUD"), 115200),
        queue_path=Path(env.get("PD_DOG_QUEUE_PATH") or data_dir / "outbox.db"),
        log_dir=Path(env.get("PD_DOG_LOG_DIR") or data_dir / "logs"),
        nav_home_map=Path(env.get("NAV_HOME_MAP") or data_dir / "home_map.yaml"),
        nav_app_enabled=_bool(env.get("NAV_APP_ENABLED"), default=True),
        rhythm_commands_enabled=_bool(env.get("RHYTHM_COMMANDS_ENABLED"), default=True),
        voice_guide_commands_enabled=_bool(env.get("VOICE_GUIDE_COMMANDS_ENABLED"), default=True),
        nav_watch_enabled=_bool(env.get("NAV_WATCH_ENABLED"), default=True),
        nav_lost_alert_s=_float(env.get("NAV_LOST_ALERT_S"), 420.0),
        model_dir=model_dir,
        pose_hef=pose_hef,
        marker_size_cm=_opt_float(env.get("MARKER_SIZE_CM")),
        sleep_marker_ids=_int_tuple(env.get("SLEEP_MARKER_IDS")),
        sleep_hours=_hours(env.get("SLEEP_HOURS")),
        camera_focal_px=_opt_float(env.get("CAMERA_FOCAL_PX")),
        camera_hflip=_bool(env.get("CAMERA_HFLIP"), default=False),
        camera_vflip=_bool(env.get("CAMERA_VFLIP"), default=False),
        vision_enabled=_bool(env.get("VISION_ENABLED"), default=True),
        vision_max_fps=_float(env.get("VISION_MAX_FPS"), 20.0),
        pose_broadcast=_bool(env.get("POSE_BROADCAST"), default=True),
        mic_device=(env.get("MIC_DEVICE") or "").strip() or None,
        mic_sample_rate=_opt_int(env.get("MIC_SAMPLE_RATE")),
        mic_gain=_float(env.get("MIC_GAIN"), 1.0),
        vad_model_path=vad_model_path,
        vad_threshold=_float(env.get("VAD_THRESHOLD"), 0.5),
        vad_neg_threshold=_float(env.get("VAD_NEG_THRESHOLD"), 0.35),
        vad_min_speech_ms=_int(env.get("VAD_MIN_SPEECH_MS"), 250),
        vad_min_silence_ms=_int(env.get("VAD_MIN_SILENCE_MS"), 500),
        vad_pre_roll_ms=_int(env.get("VAD_PRE_ROLL_MS"), 300),
        vad_max_utterance_s=_float(env.get("VAD_MAX_UTTERANCE_S"), 6.0),
        vad_state_reset=_bool(env.get("VAD_STATE_RESET"), default=True),
        sense_voice_model_dir=sense_voice_model_dir,
        stt_backend=(env.get("STT_BACKEND") or "local").strip().lower(),
        stt_server_url=(env.get("STT_SERVER_URL") or "").strip() or None,
        stt_timeout_s=_float(env.get("STT_TIMEOUT_S"), 2.0),
        voice_commands_enabled=_bool(env.get("VOICE_COMMANDS_ENABLED"), default=False),
        x1200_pld_power_ok_level=_opt_int(env.get("X1200_PLD_POWER_OK_LEVEL")),
        pi_shutdown_on_power_loss=_bool(env.get("PI_SHUTDOWN_ON_POWER_LOSS"), default=False),
        f4_guide_track_start=_track(env.get("F4_GUIDE_TRACK_START"), 31),
        f4_guide_track_ready=_track(env.get("F4_GUIDE_TRACK_READY"), 32),
        f4_guide_track_phonate=_track(env.get("F4_GUIDE_TRACK_PHONATE"), 33),
        f4_guide_track_rest=_track(env.get("F4_GUIDE_TRACK_REST"), 34),
        f4_guide_track_end=_track(env.get("F4_GUIDE_TRACK_END"), 35),
        f4_guide_reps=_int(env.get("F4_GUIDE_REPS"), 3),
        f4_guide_phonate_s=_float(env.get("F4_GUIDE_PHONATE_S"), 10.0),
        f4_guide_rest_s=_float(env.get("F4_GUIDE_REST_S"), 5.0),
        f4_guide_prompt_s=_float(env.get("F4_GUIDE_PROMPT_S"), 5.0),
    )
