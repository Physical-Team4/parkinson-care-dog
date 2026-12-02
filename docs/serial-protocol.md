# Pi ↔ ESP32 시리얼 프로토콜 (초안 v0)

> **상태: 초안.** B(Pi 쪽)와 D(ESP32 쪽)가 합의 후 확정. C의 F3 명령 포함.
> 바꿀 때는 이 문서부터 수정하고 양쪽 담당자에게 알린다. 양쪽 코드의 메시지 정의:
> `pi/app/views/serial_messages.py`, `esp32/controllers/serial_cmd.py`.

## 물리 계층
- USB-C (ESP32 쪽 USB-시리얼 칩) ↔ Pi `/dev/ttyUSB0` 또는 `/dev/ttyACM0`. 고정 이름은 udev 규칙으로 (TODO).
- Baud: **115200 8N1** (제안. Hiwonder 펌웨어 REPL 기본값 확인 필요).
- 이 포트는 **MicroPython REPL과 같은 포트**다. 그래서:
  - ESP32 코드에서 `print()` 디버그 출력을 그대로 쓰면 Pi가 메시지로 오해한다 → 디버그 출력은 `#`로 시작하게 하고 Pi는 `#` 줄을 무시.
  - 메시지에 `0x03`(Ctrl-C), `0x04`(Ctrl-D) 바이트를 넣지 않는다 (REPL 인터럽트·리셋). JSON 텍스트는 해당 없음.
  - Pi에서 포트를 열 때 DTR/RTS가 바뀌면 ESP32가 **리셋**될 수 있다 → pyserial에서 `dtr=False`, `rts=False`로 설정 후 open (adapter에 반영).

## 프레임
- 한 줄 = 메시지 하나. UTF-8 JSON + `\n`. 최대 256바이트.
- 공통 필드: `t`(종류, 필수), `id`(정수, 응답이 필요한 명령에만).
- 응답: `{"t":"ack","id":<id>,"ok":true}` 또는 `{"t":"ack","id":<id>,"ok":false,"err":"..."}`.
- 모르는 `t`는 무시하고 `ack ok:false err:"unknown"`.

## Pi → ESP32

| t | 필드 | 설명 | 담당 |
|---|---|---|---|
| `hb` | — | 하트비트, 1초마다 | B |
| `walk` | `bpm` (50~110, 기본 50, D-023) | F3 박자 보행 시작 ("출발/걷자"). 음성으로 시작할 때 `bpm`은 대시보드 설정 `target_bpm` (2026-11-30 C 협의) | C |
| `stop` | — | 보행·박자 정지 ("멈춰", 보행 중에도 음성으로 수신). F4 dB 측정 전에도 보냄. `ack`는 명령 실행 확인이며 물리적 정지 완료가 아님 (완전 정지까지 약 1초 더, 2026-11-30 D) → F4 측정은 실제 정지 확인 후 (D-015) | C |
| `bpm` | `bpm` | 박자 변경 | C |
| `laser` | `on` (bool) | 레이저 강제 켜기/끄기 (기본은 박자 연동) | C |
| `settings` | `med_times` (["HH:MM", ...] 0~8개), `bpm`, `follow_limit_cm`, `now` ("HH:MM:SS", Pi 현지 시각) | 대시보드 설정 전달. 부팅·변경 시. **모든 필드 선택** — 있는 것만 반영. `med_times: []`이면 복약 알림 없음. `now`는 ESP32 시계 맞추기용(ESP32에는 시계가 없음) → 부팅 때 + **10분마다** `{"t":"settings","now":...}`만 보내도 됨 (2026-11-27 추가). Pi 구현 `pi/app/services/settings_sync.py`: ESP32 status가 끊겼다 다시 오면(로봇 재부팅) 바로 전체 재전송, 대시보드 설정은 20초마다 확인해 바뀌면 전송, 인터넷이 끊겨도 시계는 보냄 | D |
| `med_ack` | `due` ("HH:MM") | 음성으로 복약 확인됨. 또 Pi가 이미 확인을 받은 복약을 로봇이 다시 알리면(로봇 재부팅) Pi가 보내 바로 끝냄 | D |
| `sound` | `track` (int) | MP3 재생. F4 발성 훈련 안내에도 사용 (D-016, ESP32 처리 구현됨 2026-11-30) | D |
| `cue` | `what`: `"sos_again"` | 짧은 현장 신호 (2026-12-02 A). 음성 "도와줘"를 한 번 들음 → "한 번 더 말하면 위급 알람": MP3 `MP3_TRACK_SOS_AGAIN`, None이면 부저 삐삐 (`SOS_AGAIN_BEEP_TONES`). 모르는 `what`은 `err "bad cue"` | A |
| `pi_low` | `pct` (int) | Pi 배터리 20% 미만 (값은 `pi/app/config.py`). 한 번만 보내고, 회복·충전 후 다시 내려가면 또 보냄. ESP32는 "충전해 주세요" 소리 1번 (`MP3_TRACK_PI_LOW`, None이면 내장 부저) | B·D |
| `shutdown` | `reason` (`"battery"` / `"power_loss"`) | Pi가 곧 안전 종료. ESP32는 종료 소리 1번 (`MP3_TRACK_SHUTDOWN`, None이면 부저) + **받는 즉시 Pi 무응답으로 처리** → 이후 `touch_sos`·`med_missed`는 현장 경보 (D-001). 꺼지는 중에 `hb`가 더 와도 무응답 유지, `hb`가 5초 넘게 끊겼다가 다시 오면(재부팅) 정상 | B·D |

- `sound` 처리 (2026-11-30, D): ESP32 `controllers/serial_cmd.py` `play_sound` 구현, F4 발성 훈련 안내에 사용 (D-016). `track`은 1 이상 정수.
  보행 중이면 `ack ok:false err:"busy"`(박자음 보호), 정수가 아니면 `"bad track"`, MP3 모듈이 없으면 `"no mp3"`.
  `ack ok`는 재생 명령을 모듈에 보냈다는 뜻이고 재생이 끝났는지는 알 수 없다. Pi 형식 `sm.sound(track, id)`.

## ESP32 → Pi

| t | 필드 | 설명 | 주기 |
|---|---|---|---|
| `status` | `mode`, `dog_battery_pct`, `follow_distance_cm`, `laser_on`, `bpm`, `robot_tipped` (+ 진단용 `dog_battery_mv`) | Pi가 대시보드 `status`에 합쳐 보냄. `dog_battery_mv`(2026-11-30 추가)는 잔량·충전 판정에 쓴 전압 중앙값 — Pi는 아직 대시보드로 보내지 않음(DB 열 없음), 시리얼 모니터로 충전기 실측할 때 사용 | 1초 |
| `touch_sos` | — | F2 터치 3초 | 발생 시 |
| `med_due` | `due` | F1 복약 시간 도래 | 발생 시 |
| `med_ok` | `due`, `method`:"touch" | F1 터치로 확인 | 발생 시 |
| `med_missed` | `due` | F1 30분 미확인 | 발생 시 |
| `gait_end` | `started_ms`, `ended_ms`, `avg_bpm`, `target_bpm?`, `stop_count`, `restart_count` | F3 세션 종료 요약 | 발생 시 |
| `ack` | `id`, `ok`, `err?` | 명령 응답 | — |

- `mode`: `idle` / `walking` / `paused`(ToF 대기) / `medication` / `alarm` / `charging` (초안)
  - `charging` (2026-11-27 추가, D): 대기 중에 전원 전압이 `DOG_BATTERY_MAX_VALID_MV`보다 높음 = 충전기·외부 전원 연결. 이때 `dog_battery_pct`는 `null`.
    **2026-12-03 (D): 기본 꺼짐** — 실기기에서 전압 추정이 맞지 않아(충전기 없이 12600·12660 고정인데 `charging`) `esp32/config.py` `DOG_BATTERY_CHARGE_DETECT = False`. 지금은 ESP32가 `charging`을 보내지 않는다. 형식은 그대로라 Pi·대시보드 변경 없음 (받으면 지금처럼 처리).
    우선순위 보행 > 복약 알림 > 충전 > 대기. 멈춰 있는 모드라 F7 누적에는 영향 없음 (이동 모드 아님). 대시보드는 "충전 중"으로 표시.
- F3 리듬 큐잉 (`esp32/services/rhythm.py`, 2026-12-01 C):
  - `walk`를 받으면 뒤 ToF가 있을 때 먼저 `paused`로 사람을 기다린다 (박자음·레이저는 계속). 사람이 `follow_limit_cm` 안에 `FOLLOW_FOUND_CONFIRM_MS` 이어지면 `walking`.
  - 걷다가 `FOLLOW_LOST_CONFIRM_MS` 동안 사람이 없으면 `paused` (`stop_count` +1), 다시 나타나면 `walking` (`restart_count` +1). 처음 사람을 찾아 출발하는 것은 세지 않는다.
  - `FOLLOW_LOST_END_MS` 동안 계속 없으면 보행을 끝낸다. ToF가 없으면(`TOF_ENABLED = False`·센서 못 찾음) 시작할 때 한 번 더 찾고, 그래도 없으면 **시작을 거부**한다: `ack ok:false err:"no tof"` (`RHYTHM_REQUIRE_TOF`, 2026-12-03 C. 2026-12-02 검증 5-1: 부팅 때 ToF를 못 찾으면 사람과 상관없이 계속 걸었음). 박자가 범위 밖이면 `err:"bpm range"`.
  - 보행이 끝나면(`stop`·사람 놓침) `gait_end` 1번 (사람이 한 번도 안 와서 걷지 않고 끝나면 보내지 않음). Pi는 `gait_sessions`에 넣는다 (`robot_controller.gait_session_from_msg`). `started_ms`·`ended_ms`는 ESP32 `ticks_ms` (Pi는 받은 시각 − 길이로 시작 시각 계산), `avg_bpm`은 보행 동안 박자의 시간 가중 평균, `target_bpm`은 `walk`로 받은 박자 (2026-12-01 추가, 선택 필드).
  - 이미 보행 중에 `walk`가 또 오면 세션을 새로 시작하지 않고 박자만 바꾼다.
  - `follow_distance_cm`: 보행 중(`walking`·`paused`) 뒤 ToF 거리(최근 5개 중앙값), 못 재거나 보행 중이 아니면 `null`.
- F1 복약 (`esp32/services/medication.py`):
  - `now`를 한 번도 못 받았으면 복약 알림을 하지 않는다 (`# warn:` 출력). 시각을 추측하지 않는다.
  - 복약 시각이 되면 `med_due` 1번 + MP3 `MP3_TRACK_MEDICATION`. 시각을 막 맞췄을 때 30분 안에 지난 복약은 바로 알리고, 그보다 오래된 것은 건너뛴다.
  - 대기 중 짧은 터치 → `med_ok`(`method:"touch"`). Pi의 `med_ack`(음성)는 대기만 끝내고 `med_ok`는 보내지 않는다 (Pi가 이미 앎).
  - `MED_CONFIRM_TIMEOUT_MS`(30분) 안에 확인이 없거나 다음 복약 시각이 먼저 오면 `med_missed`. 이때 Pi 무응답이면 현장 경보.
- `dog_battery_pct`: MechDog 배터리 전압을 2S 기준 약 6.4V = 0%, 8.4V = 100%로 직선 변환 (두 값은 `esp32/config.py`).
  2026-11-30: 1초마다 읽어 최근 15초 값의 **중앙값**으로 계산하고, 2%p 이상 바뀔 때만 새 값 (`DOG_BATTERY_WINDOW_MS`·`_HYSTERESIS_PCT`).
  예전에는 5초마다 한 번 읽은 값을 그대로 써서 서보 순간 전압 강하·잡음에 10%p 넘게 흔들렸다. 15초 안에 읽은 값이 없으면 `null` (예전 값 유지 안 함).
  `charging`(외부 전원) 판정도 같은 중앙값으로 → 한 번 튄 값으로 깜빡이지 않음. **충전 신호선이 없어** 만충 LiPo(8.4V)와 충전 중은 구분 못 함 ([todo.md](todo.md) "MechDog 충전 감지").
  전압은 펌웨어 `Hiwonder.Battery_power()`(mV, 2026-11-27 확인). `DOG_BATTERY_MAX_VALID_MV`(8.9V)보다 높으면 LiPo가 아닌 외부 전원(보조배터리 등)으로 보고 `null` ([mechdog-motion.md](mechdog-motion.md#배터리-전압)).
  **측정 불가** (2026-12-01, D): 중앙값이 `DOG_BATTERY_SATURATED_MV`(12660) 이상이면 측정 회로(ADC Pin 34)가 최댓값(4095)에 걸린 것 → `dog_battery_pct` `null`이고 `charging`으로도 보내지 않는다 (`mode`는 `idle`).
  2026-12-03 (D): 포화값이 보드마다 달라(12660·12600) 기준을 **12000**으로 낮춤. 충전 추정을 끈 동안에는 8.9V를 넘는 값도 모두 측정 불가 (`charging` 아님).
  대시보드는 ESP32 응답 중 + 잔량 `null` + 충전 아님을 잔량·충전 모두 "측정 불가"로 표시. 메시지 형식은 그대로 (Pi·DB 변경 없음).
- `robot_tipped` (`esp32/services/tilt.py`): IMU `read_angle()` 기울기 X(좌우)나 Y(앞뒤)가 `TIP_ANGLE_DEG`(45°) 이상인 상태가
  `TIP_HOLD_MS`(1초) 이어지면 true, 둘 다 `TIP_CLEAR_DEG`(30°) 미만으로 `TIP_CLEAR_MS`(2초) 이어지면 false (잠깐 들거나 부딪힌 것은 무시).
  IMU를 못 쓰면 `null`. IMU는 기울기만 주고 방향(yaw)은 없음. true가 되면 Supabase 트리거가 `robot_tipped` 알람(warning)을 만든다.

## 로봇 이동 `nav_*` (확정 2026-12-02, 팀 합의 — M6 [제안서](proposals/2026-12-02-m6-nav-app.md) 7절)
- 아래 "시험 구현" 내용을 그대로 확정한다. `nav_blocked` 알림·`status.front_cm`은 만들지 않는다 (ack `err obstacle`·`front_cm`으로 대신).
  Pi 앱에서는 `controllers/nav_controller.py`가 대시보드 이동 명령으로 보낸다 (개발 스크립트 `nav_approach`도 같음).
- **로봇 이동** (A, 2026-11-27): `nav_move`(보폭 mm·각도 °·TTL)·`nav_stop`, `nav_blocked`, `status.front_cm`, `mode: navigating`,
  ESP32 안전 규칙(초음파 정지·TTL 정지·기울기 정지). 상세는 [navigation.md](navigation.md) §6. C·D 검토 후 위 표로 옮긴다.
  - **시험 구현 (2026-11-30, A, 합의 전)**: `nav_move {stride, angle, ttl_ms}` → `ack`(거절 `err`: `busy` F3 보행 중 / `no_pi` 하트비트 없음 / `tipped` / `obstacle` 앞 장애물 / `bad`),
    `nav_stop`, 기존 `stop`도 이동을 멈춤, `status.mode = "navigating"`. ESP32 정지: TTL 지남·하트비트 끊김·넘어짐·F3 시작·
    **앞 초음파 `NAV_STOP_CM`(25cm) 안 장애물 2번 연속** (앞으로 걸을 때만, 제자리 회전은 허용. 2026-11-30 추가).
    `nav_move`의 **`ack`에 `front_cm`**(앞 초음파 cm, 최근 1초 안 값, 없으면 필드 없음)을 덧붙인다 (2026-12-01): 제자리 회전 중에도 읽어
    Pi가 둘러보며 **가장 트인 쪽**을 고른다. 그래서 Pi는 nav_move에 id를 붙인다 (5Hz ack).
    **만들지 않음 (확정)**: `nav_blocked` 알림 메시지, `status.front_cm` (status는 256바이트 한도에 가까워 ack로 대신). 코드 `esp32/services/nav.py`, `pi/app/services/nav/`.

## 하트비트·장애 처리
- ESP32는 `hb`가 **5초**(제안, `esp32/config.py` `PI_TIMEOUT_MS`) 넘게 안 오면 Pi 무응답으로 판단 (`shutdown`을 받으면 바로).
  - **리듬 보행도 멈춘다** (2026-12-02 A, `Rhythm.guard_pi`): 보행은 Pi `walk`로만 시작하고 정지(대시보드·음성 "멈춰")도 Pi를 거쳐서,
    USB가 빠지거나 Pi가 멈추면 멈출 방법이 전원 스위치뿐이었다. `gait_end`는 만들지만 Pi가 다시 연결돼야 전달된다. 이동(`nav_move`)은 원래 ttl 0.6초로 멈춤.
  - 이때 `touch_sos`, `med_missed`가 발생하면 현장 경보 (원격 알림 불가, [decisions.md](decisions.md) D-001).
- 현장 소리 (`esp32/services/sounds.py`): MP3 트랙 번호(`MP3_TRACK_ALARM`·`_PI_LOW`·`_SHUTDOWN`)가 있으면 MP3, `None`이면 보드 내장 부저 (`ALARM_BEEP_*`, `PI_LOW_BEEP_TONES`, `SHUTDOWN_BEEP_TONES`).
- Pi는 ESP32 `status`가 3초 넘게 안 오면 대시보드 `esp32_ok=false`.

## 예
```
Pi  → {"t":"walk","id":7,"bpm":96}
ESP → {"t":"ack","id":7,"ok":true}
ESP → {"t":"status","mode":"walking","dog_battery_pct":82,"follow_distance_cm":120,"laser_on":true,"bpm":96,"robot_tipped":false}
ESP → # debug: tof=1203mm      (Pi는 무시)
```
