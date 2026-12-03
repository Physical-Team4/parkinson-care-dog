# MechDog ESP32 설정. 핀·주소·타이밍은 여기에만 둔다.
# None = 미확정 → 해당 기능 비활성 (docs/todo.md). 추측으로 채우지 말 것.

# ── 시리얼 (docs/serial-protocol.md) ──
HEARTBEAT_EXPECT_MS = 1000
PI_TIMEOUT_MS = 5000        # 이 시간 hb 없으면 Pi 무응답 → MP3 경보로 대체
STATUS_INTERVAL_MS = 1000

# ── 포트 3: 터치 ──
TOUCH_PIN = 33              # 확인됨 (2026-11-26, D): 핀 찾기 테스트에서 IO33만 반응
TOUCH_ACTIVE_LEVEL = 0      # 누르면 0, 떼면 1 (내부 PULL_UP)
TOUCH_SOS_HOLD_MS = 3000    # F2: 3초 누르기
TOUCH_MIN_TAP_MS = 80       # 이보다 짧은 접촉은 스침·신호 튐으로 무시. 실측: 정상 톡 100ms~, 스침 53ms (todo.md)
TOUCH_TAP_FEEDBACK_MS = 500 # 짧은 터치 인식 후 눈 초록 불 켜 두는 시간

# ── 내부 포트: 레이저 (D-002 방법 4) ──
# 꺼둠 (2026-12-03 A): IO23은 IIC1(뒤 ToF·내장 초음파 버스)과 겹친다. 레이저 드라이버가 IO23을 출력으로 되찾을 때마다
# ToF가 OSError 116(I2C 시간 초과) → 리듬 보행이 사람을 못 봐서 걷지 않음. 실기기: 레이저 None이면 사람 찾고 walking,
# IO23이면 계속 시간 초과 (docs/todo.md 하드웨어). 레이저를 빈 핀으로 옮기면 그 번호를 넣는다 (C 확인 후).
LASER_PIN = None            # 원래 23 (2026-11-27 C: IO23으로 켜짐 확인)

# ── 내장: 머리 발광 초음파 RGB 눈 (IIC1). 터치 피드백 ──
EYES_I2C_BUS = 1
EYES_MIN_GAP_MS = 20        # 눈 쓰기 사이 최소 간격. 더 빨리 오면 미뤘다가 tick에서 씀 (2026-12-03 주황 고착 대응, 효과 미검증)
EYES_RETRY_MS = 200         # 눈 쓰기 실패 뒤 다시 쓰는 간격
EYES_RETRY_MAX = 25         # 연속 실패가 이 횟수면 다음 색 요청까지 그만 씀 (약 5초. 실패가 느리게 나도 메인 루프를 오래 막지 않게)
EYES_REOPEN_AFTER = 5       # 연속 실패가 이 횟수의 배수일 때마다 눈 장치를 다시 연다

# ── 포트 2: VL53L1X 뒤 ToF (drivers/vl53l1x.py, docs/mechdog-tof.md) ──
TOF_I2C_BUS = 1             # 먼저 찾을 버스. 실기기 scan()에서 버스 1에 0x29 (C, Tof_test.py). 없으면 다른 버스도 찾음
TOF_ADDR = 0x29
TOF_ENABLED = True          # 켬 (2026-12-01 C): Tof_test.py로 거리 읽기 확인. False면 사람을 기다리지 않고 바로 걷는다
TOF_READ_MS = 50            # 새 측정 확인 간격
TOF_STALE_MS = 500          # 이 시간 새 측정이 없으면 값 버림 (센서 멈춤)
TOF_MEDIAN_N = 5            # 최근 몇 개의 중앙값을 쓸지
RHYTHM_REQUIRE_TOF = True   # True: ToF가 없으면 리듬 보행 시작 거부 (ack err "no tof"). False면 사람을 기다리지 않고 바로 걷는다

# ── 포트 1: MP3 (IIC2) ──
MP3_I2C_BUS = 2             # 확인됨 (2026-12-03, C): MP3는 포트 1 = 버스 2 (WonderEcho도 포트 1에서 버스 2). 없으면 다른 버스도 찾음
MP3_VOLUME = 25             # F3 테스트에서 쓴 값
MP3_TRACK_BEAT = 25         # 확인됨 (2026-12-03, C): SD카드 박수 소리 트랙
# 팀 공통 음원 26~29: SD 카드 MP3/0026~0029.mp3. 실기기 재생 확인 (2026-12-03 A: 25·26·27·28·29·31 번호대로 재생)
MP3_TRACK_ALARM = 26        # 경보음 (Pi 무응답 때 touch_sos·med_missed 현장 경보)
MP3_TRACK_MEDICATION = 27   # 복약 안내 ("약 드실 시간이에요")
MP3_TRACK_PI_LOW = 28       # "로봇 배터리를 충전해 주세요" (pi_low)
MP3_TRACK_SHUTDOWN = 29     # "로봇을 끕니다" (shutdown)
MP3_TRACK_SOS_AGAIN = None  # "도와줘"를 한 번 들음 → "한 번 더 말씀해 주세요" (Pi cue sos_again). None이면 부저 삐삐
# F4 발성 훈련 안내(D-016)는 Pi가 `sound`로 트랙 번호를 보낸다 → 번호는 pi/app/config.py F4_GUIDE_TRACK_* 에서만.
# ESP32는 받은 번호를 그대로 재생 (controllers/serial_cmd.py play_sound). F4 안내는 SD 카드 0031~0035 (B, 2026-12-03)

# ── MP3 트랙이 None일 때 내장 부저로 대신 (services/sounds.py). (Hz, ms), Hz 0 = 쉼 ──
# 2026-11-27 D 실기기에서 세 소리 모두 확인 (PC 중계로 pi_low·shutdown 흉내, Pi 꺼짐 중 터치 SOS → 경보). 음량 기준: 복약 "삐빅" 100(작게), 펌웨어 기본 500
ALARM_BEEP_TONES = [(2000, 150), (0, 100)] * 10        # Pi 무응답 위급 경보: 빠른 삐삐삐 약 2.5초
ALARM_BEEP_VOLUME = 300
PI_LOW_BEEP_TONES = [(1200, 200), (900, 300), (0, 400)] * 3   # 배터리 부족: 내려가는 "띠-리" 3번
SOS_AGAIN_BEEP_TONES = [(1800, 120), (0, 80), (1800, 120)]   # "도와줘" 한 번 들음 → 짧게 삐삐 (한 번 더 말하면 SOS)
SHUTDOWN_BEEP_TONES = [(1000, 300), (800, 300), (600, 600)]   # 꺼짐: 낮아지는 3음 1번
NOTICE_BEEP_VOLUME = 150

# ── MechDog 배터리 → status.dog_battery_pct (docs/serial-protocol.md, drivers/battery.py) ──
# Hiwonder.Battery_power() = mV. 2S LiPo 기준 6.4V = 0%, 8.4V = 100% (serial-protocol.md에 정한 값)
DOG_BATTERY_EMPTY_MV = 6400
DOG_BATTERY_FULL_MV = 8400
# 이보다 높으면 2S LiPo 전압이 아님 → %는 None. DOG_BATTERY_CHARGE_DETECT가 False면 "측정 불가", True면 mode "charging"
DOG_BATTERY_MAX_VALID_MV = 8900
# 전압으로 충전기 연결을 추정할지. False (2026-12-03, D): 실기기에서 이 추정이 한 번도 맞지 않았다.
#   - 11-28: 충전기를 꽂았는데 idle, 충전기 없이 charging (validation 2026-11-28)
#   - 12-01·12-03: 충전기 없이 12660·12600 고정(ADC 포화)인데 charging → 리듬 보행·이동 명령도 "바쁨"으로 거절됨
#   충전기 연결·분리·만충 때 dog_battery_mv를 실측해 기준이 생기면 True로 (docs/todo.md "MechDog 충전 감지").
DOG_BATTERY_CHARGE_DETECT = False
# 이 값 이상 = 측정 회로 포화 → "측정 불가" (충전 중으로 보지 않음, %도 None). None이면 이 판정을 끔.
#   ADC(Pin 34) read()=4095(최댓값)일 때 Battery_power() 값은 보드(칩 보정값)마다 다르다:
#   2026-12-01 COM10 보드 12660 (read_uv 3,165,000 × 분압 4), 2026-12-03 보고 12600 → 한 보드 값에 맞추지 않고 여유를 둠.
#   2S LiPo(최대 8.4V)·충전기에서 나올 수 없는 값이라 낮춰도 실제 배터리 값을 가리지 않는다.
DOG_BATTERY_SATURATED_MV = 12000
DOG_BATTERY_READ_MS = 1000          # 전압 읽는 간격 (2026-11-30: 5000 → 1000, 중앙값 필터에 쓸 값을 모으려고)
DOG_BATTERY_WINDOW_MS = 15000       # 최근 이 시간 안의 값들의 중앙값으로 판단 (서보 움직임 순간 전압 강하·잡음 무시)
DOG_BATTERY_HYSTERESIS_PCT = 2      # %가 이만큼 이상 바뀔 때만 새 값 (1%p 깜빡임 방지). 임시값, 실기기 확인 후 조정

# ── 넘어짐 → status.robot_tipped (services/tilt.py). IMU read_angle() 기울기 ──
# 실측 2026-11-27 (D, 정지·서 있는 자세): 바닥 ±0.5°, 옆으로 눕힘 -60°, 앞뒤 34°/-42°, 뒤집기 ±178°.
# 보행 중 흔들림은 아직 안 잼 → C와 F3 보행하며 확인 후 조정 (todo.md)
TIP_ANGLE_DEG = 45          # X나 Y가 이 이상이면 넘어짐 후보
TIP_HOLD_MS = 1000          # 그 상태가 이만큼 이어져야 넘어짐 (들거나 부딪힌 순간 무시)
TIP_CLEAR_DEG = 30          # 둘 다 이 미만으로
TIP_CLEAR_MS = 2000         # 이만큼 이어지면 해제
TIP_READ_MS = 100

# ── F1 복약 (Pi가 settings로 덮어씀) ──
MED_TIMES_DEFAULT = ["08:00", "12:30", "18:00", "22:00"]
MED_CONFIRM_TIMEOUT_MS = 30 * 60 * 1000
MED_EYES_COLOR = (0x00, 0x40, 0xFF)   # 복약 대기 중 눈 깜빡임 색 (파랑. 터치 주황·SOS 빨강·확인 초록과 구분)
MED_BLINK_MS = 500                    # 켜짐/꺼짐 간격
# 복약 대기 중 내장 부저 "삐빅" (MP3 안내음 트랙이 정해지기 전에도 소리로 알림). None이면 소리 끔
MED_BEEP_TONES = [(1500, 120), (1800, 120)]   # (Hz, ms). 2026-11-27 실기기에서 음량 100으로 시험
MED_BEEP_VOLUME = 100         # 부저 음량 (펌웨어 기본 500). 작게
MED_BEEP_GAP_MS = 80
MED_BEEP_COUNT = 5            # 한 번 알릴 때 "삐빅"을 몇 번 (2026-11-27 D 요청: 5번)
MED_BEEP_PAUSE_MS = 300       # "삐빅"과 "삐빅" 사이 쉼
MED_BEEP_REPEAT_MS = 60 * 1000   # 확인할 때까지 이 간격으로 다시 울림. None이면 처음 1번만

# ── F3 박자 보행 ──
BPM_MIN = 50                # D-023: 50~110, 기본 50 (mainboard.py에서 실기기로 맞춘 값)
BPM_MAX = 110
BPM_DEFAULT = 50
FOLLOW_LIMIT_CM_DEFAULT = 150   # 뒤 사람이 이보다 멀면(또는 안 보이면) 놓침. Pi settings.follow_limit_cm로 덮어씀
FOLLOW_FOUND_CONFIRM_MS = 700   # 사람이 이만큼 이어서 보이면 출발·다시 출발 (mainboard.py 실기기 값)
FOLLOW_LOST_CONFIRM_MS = 1000   # 걷다가 이만큼 안 보이면 멈춰 기다림 (stop_count)
FOLLOW_LOST_END_MS = 10000      # 이만큼 계속 안 보이면 보행 끝 (gait_end)
LASER_BLINK_MS = 100        # 박자마다 켜지는 시간
LASER_GUARD_MS = 100        # 이 간격으로 레이저 꺼짐을 다시 확인 (보드 펌웨어가 IO23을 켜는 문제, drivers/laser.py)

# ── F3 보행 (services/gait.py). 실기기 테스트 값 ──
GAIT_SPEED = 25             # move() 첫 번째 값 (보폭)
GAIT_STEP_BEAT_RATIO = 1    # 걸음 1번 시간 = 박자 간격 × 이 값. 발이 박자보다 2배 자주 닿으면 2, 절반이면 0.5
GAIT_LIFT_MS = 150          # 다리가 공중에 있는 시간 (짧을수록 덜 흔들림)
GAIT_LIFT_HEIGHT_MM = 25    # 다리 드는 높이 (낮을수록 안정적)
GAIT_START_DELAY_MS = 100   # 걸음 설정 후 출발까지 대기
GAIT_STOP_POSE_DELAY_MS = 1000  # 정지 후 기본 자세로 돌아가기까지
# 로봇 이동(길찾기·지켜보기, services/nav.py)의 걸음 타이밍 = Hiwonder 기본값 (들기ms, 착지ms, 다리높이mm, docs/mechdog-rhythm.md 4절).
# 리듬 보행이 BPM에 맞춰 바꾼 값(set_tempo)이 끝나도 남아 있어서, 이동 시작 때 이 값으로 되돌린다 (A, 2026-12-03).
# 길찾기 실측(회전 한 바퀴 약 47~49초, 보폭 40 ≈ 6cm/s)이 이 값에서 이뤄졌다.
NAV_GAIT_PARAMS = (150, 500, 40)

# ── 로봇 이동 nav_move·nav_stop (services/nav.py, docs/navigation.md §6, 합의 전 시험 구현, A) ──
NAV_STRIDE_LIMIT_MM = 100   # move() 보폭 범위 (위키: -100~100 mm). 넘으면 잘라서 씀
NAV_ANGLE_LIMIT_DEG = 30    # move() 각도 범위 (위키: -30~30°, 양수 = 왼쪽)
NAV_TTL_MAX_MS = 1500       # ttl_ms 상한. Pi가 이 안에 다시 안 보내면 스스로 멈춤
NAV_STOP_CM = 25            # 앞으로 걸을 때 초음파가 이 cm 안이면 정지·거절 ("obstacle"). None이면 끔.
                            # M0 1차(2026-11-30 A): 단위 cm, 20cm에 21.0. 30cm·낮은 장애물은 재측정 필요 (docs/navigation.md §11)
SONAR_READ_MS = 100         # 초음파 읽는 간격 (이동 중에만)
SONAR_NEAR_COUNT = 2        # 연속 이 횟수만큼 가까우면 장애물 (한 번 튀는 값 무시)
