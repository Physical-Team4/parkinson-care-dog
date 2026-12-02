# 최신 ESP32 펌웨어 기준 Pi·Supabase·대시보드 통합 및 F3 실기기 검증

- 시험일: 2026-12-02 (시각은 KST)
- 목적: 최신 모듈형 ESP32 펌웨어로 Pi → Supabase → 대시보드 연동, ToF 거리 전달, F3 리듬 큐잉 보행(시작·정지·BPM·ToF 연동)을 실기기로 확인
- 시험 코드: ESP32·Pi·대시보드 모두 main `3fada4d` 기준 (Pi 체크아웃의 `pi/` 코드는 `3fada4d`와 같음)
- 변경 범위: 이 문서는 검증 기록만 추가한다. 시험 중 레포 코드·`.env`·공유 Supabase 설정(`settings`)은 바꾸지 않았다.
  시험 명령(`walk`·`bpm`·`stop`·ESP32 거리 제한)은 레포 밖 임시 스크립트가 Pi 앱의 시리얼 연결을 감싸서 보냈다 (2절).

**결론:** 펌웨어 부팅, Pi–ESP32 시리얼, Pi → Supabase → 대시보드 표시, ToF 거리 전달, F3 보행 시작·정지와 BPM 변경은 기대대로 동작했다.
**ToF 거리 제한에 따른 자동 정지·재개는 확인하지 못했다** (사람과의 거리가 계속 제한 안이어서 조건이 생기지 않음).
**레이저는 검증 보류**(배선 정보 확인 대기). 안전 관련 문제 2건을 발견했다: ToF 초기화 실패 시 사람을 기다리지 않고 바로 보행, Pi 연결이 끊겨도 보행 지속 (5절).

## 1. 시험 환경

| 항목 | 조건 |
|---|---|
| Pi | Raspberry Pi 5, Conda `pd-dog`, `python -m pi.main`, **`VISION_ENABLED=false`** (명령줄 환경변수, `.env` 수정 안 함) |
| 로봇 | Hiwonder MechDog Advanced, `esp32/` main `3fada4d` 업로드 (기존 `boot.py` 유지), 22개 파일 main과 동일 확인 |
| 연결 | Pi USB ↔ MechDog USB, CH340, `/dev/ttyUSB0`, 115200 |
| ToF | VL53L1X, 부팅 출력 `# tof ok bus 1 mem16` (Port 2 = I²C 버스 1) |
| 레이저 | 외부 레이저 모듈을 내부 포트에 연결해 봤으나 검증 보류 (4-6) |
| 미장착 | X1200 UPS → `pi_battery_pct`·`pi_charging` null (예상대로), 카메라 미사용 |
| Supabase | 공유 클라우드 프로젝트. 시험 전 `robot_status` 최근 24시간 0행, 복약 일정 전부 꺼짐 → 다른 로봇 기록·복약 알림과 겹치지 않음 |
| 대시보드 | Windows, `dashboard/server.py` (main `3fada4d`, Supabase 모드, 테스트 계정 자동 로그인), 브라우저 `127.0.0.1:8000` |

## 2. 시험 방법

- **명령 경로:** Pi 앱에는 `walk`를 보내는 경로가 없고(`pi/main.py` 음성 루프 미구현), 대시보드 Supabase 모드의 보행 버튼은 "원격 명령 미연동"이다.
  그래서 임시 스크립트가 `pi.main.run()`을 그대로 실행하면서 앱의 시리얼 연결에 명령만 끼워 넣었다. status·Supabase 전송·설정 전달은 앱 코드 그대로다.
- **거리 제한:** 공유 `settings.follow_limit_cm`(180)은 바꾸지 않고, ESP32에만 `settings` 메시지로 시험값을 보냈다.
  - ToF 거리 전달 시험: `-1` (어떤 거리도 "사람 찾음"이 안 됨 → `paused`만, 실제 보행 없음)
  - F3 보행 시험: `60` cm
- **종료 처리:** 정상 종료·예외·Ctrl+C·SIGTERM 모두 `stop` + 거리 제한 원래 값(180) 복구. 추가로 `walking` 합계 20초 상한, `robot_tipped=true`면 `stop`,
  `walk` 뒤 `paused` 없이 바로 `walking`이면(= ToF 꺼짐) 즉시 `stop`.
- 포트를 열 때마다 ESP32가 다시 시작된다 (2026-11-26·11-28 관찰과 같음). 실행마다 부팅 약 8초 뒤 시험 시작.

## 3. 결과 요약

| 항목 | 판정 | 근거 |
|---|---|---|
| 최신 펌웨어 부팅 (전원 재시작 후, 수신만) | **통과** | status 1.00초 간격, 키 7개, crash 없음 (PC·Pi 둘 다) |
| Pi–ESP32 시리얼 | **통과** | 앱 시작 후 약 6초 뒤 `esp32_ok=true`, `settings`(시계·bpm·거리 제한) 전달 → ESP32 시계 경고 해소 |
| Pi → Supabase → 대시보드 | **통과** | `robot_status` 약 2초, `robot_latest.connected=true`, 시험 중 새 알람 0 (아래 8절 1건 제외) |
| ToF 거리 전달 (보행 없음) | **통과** | 4-2 |
| F3 보행 시작·정지 | **통과** | 4-3 A |
| F3 BPM 변경 | **통과** | 4-3 B |
| F3 ToF 거리 제한 자동 정지·재개 | **미검증** | 4-3 C |
| `gait_sessions` 기록 | **통과** | 보행 종료마다 1행, 값이 ESP32 `gait_end`와 일치 |
| 대시보드 보행·거리 표시 | **통과** (시험자 화면 확인) | "보행 중 · N보/분", 따라오는 거리 숫자 |
| 레이저 ON/OFF | **미검증 (보류)** | 4-6 |
| MechDog 배터리 표시 | **문제 발견** | 4-5 |

## 4. 항목별 결과

### 4-1. 부팅·시리얼·대시보드 연동

- 부팅 출력: `# tof ok bus 1 mem16`, `# warn: no clock from Pi (settings.now) -> medication off`(앱 시작 전, 정상), 배터리 경고(4-5).
- 앱 시작 직후 Supabase: 처음 약 6초 `esp32_ok=false`(포트 열기로 ESP32 재시작) → 이후 `true`, `mode=charging`(4-5), `laser_on=false`, `robot_tipped=false`.
- 대시보드 예상 표시(`dashboard/static/js/model.js`)와 화면이 일치: 응답 중, 모드 "충전 중", MechDog 배터리 "외부 전원 연결 중이라 잔량 측정 불가", 20% 미만 경고 없음.

### 4-2. ToF 거리 전달 (거리 제한 `-1`, 보행 없음)

물체를 20 → 50 → 100 cm로 옮김 (구간당 10초). ESP32는 `paused`를 10초 뒤 스스로 끝내므로(`FOLLOW_LOST_END_MS`) 끝날 때마다 `walk`를 다시 보냄.

| 물체 위치 | ESP32 status (1초) | Supabase `robot_status` (2초) |
|---|---|---|
| 20 cm | 21.6–21.8 | 21.5–22.1 |
| 50 cm | 52.4–52.8 | 52.4–52.8 |
| 100 cm | 98.9–99.4 (물체 이동이 늦어 구간 끝에만) | 98.9 |

- 거리 변화가 ESP32 → Pi → Supabase → 대시보드까지 전달됨. 정밀도 평가는 목적이 아니어서 오차율은 계산하지 않음.
- `walking` 0회, `gait_sessions` 0행 (사람을 "찾은" 적이 없으면 `gait_end`를 보내지 않음).

### 4-3. F3 실제 보행 (바닥, 거리 제한 60 cm, 사람이 로봇 뒤를 따라 걸음)

| 단계 | 명령 | 결과 | `gait_sessions` |
|---|---|---|---|
| A 시작·정지 | `walk` 100 → 10초 뒤 `stop` | `paused`(뒤 39.5 cm) → 약 1초 뒤 `walking`, 약 9초 보행, 거리 27.7–47.0 cm, `stop` 직후 `gait_end` | id 3: 약 10초, avg·target 100, stop 0, restart 0 |
| B BPM | `walk` 80 → 8초 뒤 `bpm` 110 → 8초 뒤 `stop` | status·Supabase bpm 80 → 110, 걸음 빨라짐(시험자 관찰). **이 부팅에서는 ToF 미인식**(5-1) | id 4: 약 16초, target 80, avg 95 (시간 가중 평균) |
| C ToF 자동 정지·재개 | `walk` 100 → 사람이 멈췄다가 다시 따라붙기 | 3회 시도. 1회차: ToF 미인식 → 스크립트가 0.3초 만에 `stop`. 2회차: ToF는 인식됐으나 사람이 센서 시야 밖 → 거리 null, 출발 안 함. 3회차: 21초 `walking`, 거리 18.7–34.8 cm로 계속 60 cm 안 → `paused` 한 번도 없음, 20초 상한으로 `stop` | 1회차 id 5 (약 0.3초), 3회차 id 6 (약 21.5초, stop 0, restart 0) |

- 모든 `walk`·`bpm`·`stop`에 `ack ok`. 시험 중 `robot_tipped=true` 없음.
- **C 미검증 이유:** 사람이 멈춰 서도 거리가 줄거나 그대로였다 (27 → 19 cm). 로봇이 앞으로 충분히 나아가지 않았을 가능성(바닥 미끄러짐 등)이 있으나 확인하지 않았다.
  재시험은 사람이 직접 1 m 이상 물러났다가 다시 다가가는 방식을 제안한다.
- 대시보드: 보행 중 "보행 중 · 100보/분", 따라오는 거리 숫자 표시 확인 (시험자).

### 4-4. 시험 후 ESP32 상태

- 마지막 시험(C 3회차) 종료: `stop` ack, 거리 제한 180 복구 전송. 이어서 일반 앱이 시작하며 `settings`(`follow_limit_cm` 180, bpm 100)를 다시 보냄.
- 앱 종료 직전 `robot_latest`: `mode=charging`, `bpm=null`, `esp32_ok=true` (보행 중 아님). 이후 Pi 앱 정상 종료, 포트 해제.

### 4-5. MechDog 배터리 12600 mV → `charging` 오판정

- 충전기 없이 LiPo 전원만으로 `dog_battery_mv` 12600 고정 → `mode: "charging"`, `dog_battery_pct: null`.
  보드 출력 `# warn: battery pct off (external power? 12600mV > DOG_BATTERY_MAX_VALID_MV)`.
- `DOG_BATTERY_SATURATED_MV`(12660, 2026-12-01 다른 보드 실측)보다 60 mV 낮아 "측정 불가"가 아니라 "충전 중"으로 분류됨. 이 보드의 ADC raw 값은 확인하지 않음.
- 영향:
  - 대시보드에 "🔌 충전 중 (외부 전원 감지)"로 잘못 표시, 잔량 없음 → **MechDog 배터리 20% 미만 경고가 뜨지 않음** (실제 저전압을 놓칠 수 있음)
  - F3 `walk`는 막지 않음 (ESP32 `Rhythm.start()`는 보행 상태만 확인, `charging`은 status 표시용). 오늘 `charging` 상태에서 `walk` 전부 ack ok
  - F4 안내 시작 조건(`idle`·`charging`)에도 영향 없음
- 기존 항목: [todo.md](../todo.md) "MechDog 배터리 전압 읽기", "MechDog 충전기 없이 `charging` 표시".

### 4-6. 레이저 — 검증 보류

- 시험 중 레이저 모듈을 내부 포트에 연결해 봤으나, 당시 사용한 선 색 정보(어느 선이 신호·GND인지)가 잘못된 것으로 나중에 확인됐다.
  그래서 그때 본 "명령 없이 계속 켜짐"은 판단 근거로 쓰지 않는다. 시리얼 `laser` 명령 ON/OFF 시험은 실행하지 않았다.
- 팀에서 확인한 KY-008 운용 방식: 신호선 → GPIO23, GND 연결, **VCC는 상시 점등을 막기 위해 일부러 분리** (GPIO23 신호로 직접 켜고 끔, [D-002](../decisions.md) "IO23, 1 = 켜짐"과 일치).
- 미확인: GPIO23이 내부 포트의 몇 번 핀인지(2026-11-26 측정 임시 번호 3번·4번 중 하나, 1번 = 5.08V, 2번 = GND),
  다른 레이저 모듈(YwRobot 계열, IN·GND·VCC)이 VCC 없이 IN만으로 켜지는지.
- **검증 보류(미검증).** 제어 불가로 확정하지 않는다. 다음 시험 방법(제안): VCC를 빼고 IN → 3번, GND → 2번으로 연결해 `laser` ON/OFF 3회와 `laser_on` 일치 확인 → 반응 없으면 4번.
- 코드 확인(실기기 미시험): `laser` 강제 끄기를 한 번 보내면 `Rhythm._forced_laser=False`가 남아, ESP32 재시작 전까지 박자 깜빡임이 꺼진다.

## 5. 안전 관련 발견 사항

### 5-1. ToF 초기화 실패 시 사람을 기다리지 않고 바로 보행

- 관찰: 연속된 두 번의 부팅(16:15 B, 16:17 C 1회차)에서 ToF가 인식되지 않았다. 이때 `walk`를 받자 `paused` 없이 즉시 `walking`, `follow_distance_cm`는 계속 null.
  그 전(15:53–16:13)과 그 뒤(16:20–16:28) 시험·진단 부팅에서는 인식됨(`# tof ok bus 1` 또는 `paused` 진입). 실패 원인(I²C 초기화 시점, 배선 접촉 등)은 확인하지 못했다.
- 원인 코드: `drivers/vl53l1x.py`는 부팅 때만 센서를 찾고, 못 찾으면 `enabled=False` + `# warn: no tof - rhythm walks without waiting for the person`.
  `services/rhythm.py`는 ToF가 꺼져 있으면 사람을 기다리지 않고 바로 걷고, 사람이 멀어져도 멈추지 않는다.
- 위험: ToF 없이 부팅된 줄 모르고 F3를 시작하면 로봇이 사람과 상관없이 계속 걷는다 (자동 정지 없음).
- 알아차리기 어려움: Pi 앱은 `#` 디버그 줄을 버리므로(`serial_messages.decode`) Pi 로그·대시보드에 ToF 초기화 실패가 보이지 않는다. status의 `follow_distance_cm`는 대기 중에도 원래 null이다.
- 이번 시험에서는 임시 스크립트의 보호(`paused` 없이 `walking`이면 즉시 `stop`)로 0.3초 안에 멈췄다. **레포 코드에는 이 보호가 없다.**
- 당장의 운용: 시연·시험 전에 시리얼 부팅 출력에서 `# tof ok`를 확인한다.

### 5-2. Pi 연결이 끊겨도 보행 지속

- 코드 확인: ESP32 `Heartbeat.pi_alive()`는 `services/nav.py`·`medication.py`·`touch.py`에서만 쓰이고 `services/rhythm.py`(F3)는 확인하지 않는다.
  `robot_tipped`도 status 보고만 하고 보행을 멈추지 않는다.
- 위험: USB 분리·Pi 앱 종료·Pi 꺼짐으로 `stop`을 보낼 수 없어도 F3 보행은 계속된다. ToF가 켜져 있으면 사람이 멀어진 뒤 1초에 `paused`, 10초에 종료되지만,
  **5-1처럼 ToF가 꺼져 있으면 멈출 조건이 없다.**
- 기존 항목: [todo.md](../todo.md) "Pi 통신 끊김 시 ESP32 보행 안전 정지" (2026-11-28). 이번 시험에서 실제 끊김은 재현하지 않았다 (코드 확인).

## 6. 그 밖의 관찰 (원인 추정, 미확인)

| 관찰 | 추정 |
|---|---|
| 첫 ToF 시험에서 거리 3.0–3.5 cm 고정 | 센서 앞 전선이 렌즈를 가림. 정리 후 정상 |
| ToF 인식 상태에서도 거리 null (C 2회차, 진단 1회) | 뒤쪽에 측정 범위 안 물체 없음(뒤가 멀리까지 비어 있음). 같은 부팅 상태에서 물체를 두자 21 cm 정상, `tof read` 오류 출력 없음 |
| C 3회차에서 사람이 멈춰도 거리가 늘지 않음 | 로봇 전진량 부족 가능성, 미확인 |

## 7. 후속 사항 (이 문서에서 수정하지 않음)

1. ToF 초기화 실패 시 F3 시작 거부 또는 경고 전달 (5-1) — ESP32 `rhythm`·`vl53l1x` (C), Pi·대시보드 표시 여부 (B·D)
2. Pi 연결 끊김 시 F3 보행 정지 규칙 (5-2, 기존 todo) — C·D
3. 배터리 포화·충전 판정 기준 재확인 (4-5, 기존 todo) — D
4. F3 ToF 자동 정지·재개 재시험 (4-3 C) — 사람이 직접 물러났다 다가가는 방식
5. 레이저 배선 확인 후 ON/OFF·`laser_on` 일치 시험 (4-6) — C

## 8. 시험으로 생긴 공유 DB 데이터 (삭제 안 함)

| 표 | 데이터 |
|---|---|
| `gait_sessions` | id 3, 4, 5, 6 (2026-12-02 16:13–16:29, id 5는 약 0.3초) |
| `alerts` | id 1025 `disconnected` (16:20, ToF 확인을 위해 Pi 앱을 잠시 멈춰 status가 30초 넘게 끊김) |
| `robot_status` | 시험 중 약 2초 간격 행 (24시간 뒤 자동 삭제, `db/migrations/004_cron.sql`) |
