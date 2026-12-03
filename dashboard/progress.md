# 대시보드 수정 진행 기록 (담당: D 신효섭)

# 2026-12-02 대시보드 화면 개편 (멘토링 피드백)

- 관제 센터(로봇 상태·알람) / 돌봄·재활 기능 두 화면, 관제 센터 테마, 실시간 상태 어휘, 명령 기록, 기능 구현 단계, 시연 데이터 구분. 리포트·설정 같은 테마.
- API·DB·Pi·ESP32 변경 없음. 자세한 내용: [redesign/](redesign/) (분석·레퍼런스·계획·진행·테스트·변경·연동 가이드).
- **테스트**: ✅ node 40, unittest 17, 브라우저 Mock 시나리오 20개, 반응형. 🤖 Supabase·실기기 화면은 통합 테스트 때 ([redesign/INTEGRATION_GUIDE.md](redesign/INTEGRATION_GUIDE.md)).

# 2026-12-01 MechDog 배터리 "측정 불가" 표시

- **실기기 관찰 (COM10 보드)**: 11-30 업로드 후 status가 계속 `dog_battery_mv` 12660, `mode` `charging`, `dog_battery_pct` null. 전원 스위치를 켜도, 재시작해도 같음.
- **원인 확인**: REPL에서 `Hiwonder.Battery_power()` 20번 모두 12660. 펌웨어가 쓰는 ADC(Pin 34)를 직접 읽으니 `read()` 4095(최댓값), `read_uv()` 3,165,000 → 3.165V × 4 = 12660.
  → 실제 전압이 아니라 측정 회로가 포화된 값. 11-30 중앙값 필터는 원인이 아님. 하드웨어 원인(3S 배터리 / 측정선 미연결 / 외부 전원)은 **미확인**.
- **수정**: 12660 이상(`esp32/config.py` `DOG_BATTERY_SATURATED_MV`)은 측정 불가 → 잔량 null, `charging`으로 보내지 않음 (`esp32/drivers/battery.py` `saturated()`).
  대시보드 `connectionRows`: ESP32 응답 중 + 잔량 null + 충전 아님 → 잔량 "측정 불가 (배터리 전압을 읽지 못함)", 충전 "확인 불가 (배터리 전압 측정 불가)". 시리얼·DB·Pi 형식 변경 없음.
- **테스트**: ✅ esp32 pytest 68, 대시보드 node 33 통과. 🤖 보드 재업로드 후 대시보드 표시 확인 필요, 하드웨어 원인 확인 필요 (배터리 라벨·멀티미터).

# 2026-11-30 기능 수정·오류 개선 (요청 1~11)

기준 커밋: main `1c7679a` (PR #65까지). 작업 브랜치 `feat/dashboard-1130-fixes` (push 안 함).
**표시 규칙**: ✅ 소프트웨어 테스트로 확인 / 🤖 실기기 확인 필요 / 🗣️ 팀 협의 필요. 이번 작업에서 **실기기(Pi·MechDog) 시험은 하지 않았다.**

## 진행 상황

| # | 요청 | 상태 | 소프트웨어 테스트 | 실기기 |
|---|---|---|---|---|
| 1 | 연결 끊김 알림 오류 | 수정함 (DB 006 클라우드 적용 + 대시보드 + Pi 진단 로그) | ✅ PGlite 13/13, 클라우드 적용 확인, node, 브라우저 Mock | 🤖 Pi 연결 상태로 확인 |
| 2 | 알림 5개 표시 | 수정함 | ✅ node, 브라우저 Mock | 해당 없음 |
| 3 | 배터리 잔량 흔들림 | 수정함 (ESP32 필터) + 대시보드 표시 | ✅ pytest, 시뮬레이션 비교 | 🤖 LiPo로 확인 |
| 4 | 충전 상태 표시 | 부분 수정 (끊김 시 잘못된 표시 제거, 판정 안정화). **근본 해결엔 데이터 부족** | ✅ | 🤖 + 필요한 데이터 명시 |
| 5 | 발성 훈련 그래프·목표 설정 | D-016 안내형 기준으로 수정 (사용자 결정 2026-11-30) | ✅ | 해당 없음 |
| 6 | MP3 안내 음성 연동 | ESP32 `sound` + Pi 안내 순서 서비스까지 (사용자 결정). 대시보드→로봇 통로는 제안 문서만 | ✅ pytest | 🤖 MP3 파일 없음 |
| 7 | 리듬 큐잉 박자 조절 제거 | 수정함. 고정값은 미정으로 둠 (사용자 결정) | ✅ | 🗣️ 고정값 |
| 8 | 다중 사용자 | 확인 + 설정·복약 동시 저장 충돌 감지 추가 | ✅ node | — |
| 9 | 복약 알림 ON/OFF | 확인, 기능 코드 변경 없음. 회귀 테스트 4개 추가 | ✅ pytest, 브라우저 Mock | 🤖 (기존 PC 중계 확인 있음) |
| 10 | 쓰러짐 감지 문구 | 수정함 (화면 문구만, API·DB 이름 그대로) | ✅ 브라우저 | — |
| 11 | 통합 테스트 | node 31, 서버 17, pytest 269, PGlite 13, 브라우저 Mock 흐름 | ✅ | 🤖 |

## 1. 로봇 연결 끊김 알림
**발견한 문제와 원인**
- 서버 규칙 `check_robot_disconnected()`(002)는 status가 **10초** 없으면 끊김. status는 2초 주기지만 Pi 메인 루프는 한 스레드에서
  status 전송·자세 Broadcast(0.4초마다, PR #61부터)·설정 조회·대기열 재전송을 차례로 하고, 요청마다 최대 3초(`SupabaseRest` timeout)까지 기다린다.
  네트워크가 잠깐 느려지면 status 사이가 10초를 넘어 **로봇이 연결돼 있어도 알람**이 날 수 있다 (코드 분석 기반 추정, 실측 전 → 아래 진단 로그로 확인).
- 같은 끊김이 이어지면 `report_alert`가 **첫 발생 시각 기준 5분 창**에서만 합쳐 5분마다 새 알람 → 시간당 12건.
  PGlite 재현: 수정 전 1시간 끊김 = 알람 12건(각 ×30), 12초 지연 = 알람 1건. (T4–T8 검증 4-3의 실측 "9건 각 merged 30"과 일치)
- Pi의 status 전송 실패는 DEBUG 로그라 실기기에서 원인을 볼 수 없었다.
- 대시보드는 이 PC 시계로 경과 시간을 계산 → PC 시계가 서버와 다르면 연결 상태가 틀릴 수 있었다.

**수정**
| 파일 | 내용 |
|---|---|
| `db/migrations/006_disconnect_episode.sql` (새) | 끊김 기준 30초(`alert_rules.after_seconds`, 값만 바꾸면 조정), **끊김 구간당 알람 1건**(다시 연결된 뒤 끊기면 새 알람, 5분 안 재끊김은 합쳐 `merged_count`=끊김 횟수), `robot_latest.age_seconds`(서버 시계) |
| `dashboard/static/js/model.js` `robotView` | 연결됨(≤10초) / **응답 지연**(10~30초, 끊김으로 보지 않음) / 끊김(>30초). 서버 `age_seconds` 우선 |
| `dashboard/static/index.html` | 응답 지연 표시, "연결 끊김" 알람 카드에 "✓ 지금은 다시 연결됨", 재연결 시 자동 새로고침 유지 |
| `pi/app/controllers/robot_controller.py` `send_status` | 실패 WARNING(60초에 1번)·복구 INFO·전송 간격 6초 초과 WARNING. 전송 동작은 그대로 |

**전후**: 12초 지연 → 알람 1건 ⇒ 0건, 1시간 끊김 → 12건 ⇒ 1건, 확인 후 같은 끊김 → 새 알람 없음 (PGlite).
**006은 2026-11-30 클라우드 `pd-dog`에 적용함** (Supabase MCP). 적용 후 확인 결과는 docs/decisions.md DB 적용 기록. 예전 규칙으로 쌓인 `disconnected` 알람 1012건(미확인 83)은 지우지 않았다.

## 2. 알림 표시 개수
- 원인: 확인 안 한 알람을 모두 큰 카드(메모 칸 포함)로, 기록 표도 50건+미확인 전부를 그렸다 → 끊김 알람이 쌓이면 화면이 계속 길어짐.
- 수정 (`index.html` `render`, `model.js` `firstN`): 알람 카드·기록 표 모두 **최신 5개**, "N건 더 보기"로 펼치면 높이 420px 상자 안에서 스크롤.
  "모두 확인"(삭제가 아니라 확인 처리, 기록 보존) 그대로. 오늘 요약·경보음은 전체 기준. 지난 기록 전체는 리포트 링크. Realtime + 5초 조회 그대로.

## 3. 배터리 잔량
- 확인: Supabase 모드는 `robot_latest` 실제 값만 씀. 임의 값은 Mock 모드(“예시 데이터” 표시)의 가상 로봇뿐.
- 원인: ESP32가 5초마다 전압을 **한 번** 읽어 그대로 %로 변환 → 서보 순간 전압 강하·잡음이 그대로 (실측 "2초 사이 10%p 이상").
- 수정 `esp32/drivers/battery.py`, `esp32/config.py`: 1초마다 읽어 최근 15초 **중앙값**, 2%p 이상 바뀔 때만 갱신, 15초 안에 읽은 값이 없으면 `null`(예전 값 안 보냄).
  시뮬레이션(같은 잡음 입력): 수정 전 48~75%(1초 사이 최대 27%p) ⇒ 수정 후 50% 고정. **실기기 값 아님.**
- 대시보드: 끊긴 동안은 잔량을 "알 수 없음"으로, 마지막 값은 "마지막으로 받은 잔량 (시각, n초 전)"으로 따로. 응답 지연 중엔 "· 신호 n초 지연".
- 배터리 부족 알림: 트리거(002) 그대로 동작 확인 (PGlite), 실기기는 T0–T3에서 확인된 바 있음. 필터로 순간 강하 오알람은 줄어든다.

## 4. 충전 상태
- 원인: MechDog에는 충전 신호가 없어 ESP32가 전압 > 8.9V면 `mode=charging`으로 **추정**. 만충 LiPo(8.4V)와 충전 중은 전압으로 구분 불가 →
  충전기 연결해도 표시 안 됨(11-28), 충전기 없이 표시됨(11-28) 둘 다 관찰됨. 대시보드는 끊긴 뒤에도 마지막 "충전 중"을 계속 보여 줬다.
- 수정: 판정을 중앙값으로(한 번 튄 값 무시), 대시보드 "MechDog 충전"·"라즈베리파이 충전기" 줄 분리, 끊김·ESP32 무응답 시 "알 수 없음",
  보행·복약 중엔 ESP32가 충전 여부를 안 보내므로 "확인 불가"로 (단정하지 않음). status에 진단용 `dog_battery_mv` 추가(Pi는 무시).
- **필요한 데이터 (임의 구현 안 함)**: ① 충전기 연결·분리·만충 때 `dog_battery_mv` 실측 ② MechDog 충전 회로의 충전 상태 신호(충전 IC STAT 핀 등)를 ESP32가 읽을 수 있는지 회로도 확인
  ③ 있으면 `status.dog_charging` 필드 + `robot_status` 열 (시리얼·DB·Pi 함께, B와 합의).

## 5. 발성 훈련 (F4)
- 기존 구조: 7일 하루 최고 `voice_sessions.peak_db` 그래프 + `settings.target_db` 목표선·달성 일수, 설정 화면 목표 dB 슬라이더(50~90).
  실제로는 Pi가 `voice_sessions`를 쓰지 않음 (측정 모듈 없음, PR #64 Draft 보류).
- 요청과 팀 결정 충돌: 요청은 실시간 음량 그래프, PR #66(D-016, A·B 11-30 협의)은 **측정 없는 MP3 안내형**. 사용자 결정: D-016 기준 + 측정 자리 보존.
- 수정: `model.js` `F4 = {mode: "guide", calibrated: false}` 한 곳에서 전환. 안내형이면 안내 순서·안내 시작 상자(원격 통로 생기기 전 "미연동"),
  측정형이면 기존 그래프(실제 기록만, 보정 전이면 "dB, 보정 전 추정"). 설정 화면 목표 dB는 안내형에서 숨김, DB 값(68)은 보존. 리포트도 같은 방식.
- 단위 확인: 측정형 코드(PR #64)는 **dBFS**(보정 안 된 상대값)이고 `peak_db`는 dB SPL 추정 자리 → 소음계 보정 전 값을 dB SPL처럼 쓰면 안 됨 (PR #64도 기록 보류).
- 목표 dB·유지 시간·횟수·성공 기준: 확정하지 않음. 측정형을 되살릴 때 `settings`에 `target_hold_s` 등을 추가하는 마이그레이션이 필요 (협의 후).

## 6. MP3 안내 음성 연동
- 기존 MP3: `esp32/drivers/mp3.py` (`Hiwonder_IIC.MP3`, IIC1, play/volume/pause, C 실기기 확인). 시리얼 `sound`는 문서에만 있고 ESP32는 `TODO(D)`였음.
- 수정: ESP32 `serial_cmd.play_sound` (기존 Mp3 재사용, 보행 중 거절 `busy`, 잘못된 번호 `bad track`), Pi `sm.sound`,
  `pi/app/services/voice/f4_guide.py`(시작→[준비→발성 안내→발성 대기→쉬기]×N→끝, 로봇 거절 시 멈춤, 중복 시작 거절).
- 안내 음성 재입력 방지: 안내를 보낸 순간부터 (안내 길이 추정 + 1초) 동안 `mic_guard_active()` = True → 음성 인식 루프(B)가 그 구간 소리를 버리도록.
  F4 자체는 마이크를 쓰지 않으므로(D-016) 대상은 음성 명령 인식(Phase 5). MP3 모듈이 재생 끝을 알려 주지 않아 길이는 설정값.
- **`pi/main.py`에는 연결하지 않았다** (B 담당, 시작 트리거 미정). 대시보드→로봇 명령 통로 제안: [docs/proposals/2026-11-30-robot-commands.md](../docs/proposals/2026-11-30-robot-commands.md).

**확정되지 않은 사항 (MP3 안내)**
| 항목 | 지금 값 | 정할 사람 |
|---|---|---|
| 파일 번호 `F4_GUIDE_TRACK_START/READY/PHONATE/REST/END` | 비어 있음 → 안내 끔 | D·C (SD 카드) |
| 문구 (제안, features.md D-016 절) | 시작 "발성 훈련을 시작합니다. 편하게 앉아 주세요" / 준비 "숨을 크게 들이쉬세요" / 발성 "'아' 소리를 크고 길게 내 주세요" / 쉬기 "잠시 쉬세요" / 끝 "발성 훈련을 마칩니다. 수고하셨습니다" | B·C·D |
| 성공·실패·재시도 문구 | 쓰지 않음 (판정 없음, D-016). 측정형에서만 | 팀 |
| 횟수·발성 대기·쉬기 | 3회·10초·5초 (임시) | B (+치료 근거) |
| 안내 음성 길이 (마이크 무시 구간) | 5초 + 1초 (임시) → 파일 만든 뒤 실측 | B·D |
| 시작 트리거 | 음성(Phase 5)·대시보드(명령 통로 필요)·터치 중 | B·D |
| 안내 중 대시보드 표시 | ESP32는 F4를 모름 → Pi가 status `mode='voice'`로 보낼지 | B·D |
| 볼륨 | ESP32 `MP3_VOLUME` 25 (박자음과 같은 모듈) | C·D |

## 7. 리듬 큐잉
- 제거: 설정 화면 목표 박자 슬라이더, 메인 "목표 박자 N보/분". 대신 "로봇에 고정 (값 팀 확정 전)". 시작 명령에 bpm을 넣지 않음. DB `target_bpm`은 건드리지 않음.
- 고정값 미정 (사용자 결정): `esp32/mainboard.py`(C) `RHYTHM_BPM=50` vs `esp32/config.py`·DB 기본 96, DB CHECK·Pi `sm.walk` 80~110. 50은 DB·Pi 범위 밖.
  확정되면 `model.js` `RHYTHM_FIXED_BPM`과 로봇 값을 같게.
- 유지: 시작·정지 버튼(원격 통로 생기기 전 "미연동"), 안전 조건, 레이저·박자음·보행은 로봇 코드 그대로. **대시보드에는 원래 볼륨 조절이 없었다** (로봇 `MP3_VOLUME`/`RHYTHM_VOLUME`).
- 트리거 확인 (코드 기준): 터치 — `mainboard.py` IO33 탭 시작/정지(모듈형 `main.py`의 터치는 SOS·복약만), 음성 — `mainboard.py`는 별도 UART(GPIO16/17)
  `CMD:START_WALK` 형식인데 Pi는 USB JSON `walk`를 씀 → **두 방식이 다름, Pi 쪽 음성 보행 코드 없음**, 대시보드 — 통로 없음(BLE `CMD|7`은 앱용). 🗣️ C·B 확인 필요.

## 8. 다중 사용자 (PR #45 및 음성 PR)
- 알람 중복: 알람은 서버(`report_alert`, 같은 source 직렬화·합치기)만 만들고 대시보드는 만들지 않음 → 보호자 수와 무관. 끊김 알람은 006으로 구간당 1건.
- 알람 확인: `ack_alert`는 처음 1번만 → 두 번째 보호자는 "이미 다른 보호자가 확인" (기존).
- 상태 동기화: 각 화면이 `robot_latest`를 2초마다 조회 → 같은 값. 설정은 15초.
- **충돌 수정**: 설정·복약 일정 저장을 `updated_at` 조건부로 → 다른 보호자가 먼저 저장했으면 덮어쓰지 않고 최신 값을 다시 불러와 알림 (`PD_CONFLICT`).
- 중복 명령: Supabase에는 명령 통로가 없어 해당 없음. Mock·제안 설계에 "같은 종류 처리 중 명령 1개" 규칙 (제안: 부분 unique index).
- PR #45의 다중 **로봇** 문제(`robot_status`에 로봇 id 없음, 끊김 판정이 전체 최신 기준)는 구조적 한계로 그대로. 006도 로봇 구분은 하지 않는다.
- PR #52/#54/#56(마이크 입력): 해당 파일(`microphone.py`, `audio_dsp.py`, `base.py`, `voice_check.py`, `MIC_*`)은 건드리지 않음.
  `F4_GUIDE_*` 설정·`f4_guide.py`는 PR #64(`F4_*`, `f4_session.py`)와 이름이 다르고, 열린 브랜치 #64·#66·`feat/nav-approach`와 merge 충돌 0건(`git merge-tree`).

## 9. 복약 알림 ON/OFF
- 흐름: 설정 화면 토글 → `medication_schedule.enabled` 즉시 저장 → Pi `fetch_settings`(`enabled=eq.true`만) 20초마다 → 바뀌면 ESP32 `settings.med_times`
  → ESP32는 그 목록 시각에만 알림. 모두 끄면 빈 목록을 보내 알림 없음.
- 확인: 새 테스트 `pi/tests/test_medication_onoff.py` 4개(OFF는 로봇에 안 감, 전부 OFF → 빈 목록 → 하루 종일 알림 0, 다시 켜면 20초 주기 안에 반영·다음 날 알림),
  기존 ESP32 복약 테스트 통과, 브라우저 Mock 토글 저장 메시지. **기능 코드는 바꾸지 않았다.**
- 경계 상황 (🗣️ todo.md): 알림 중인 회차를 OFF로 바꾸면 그 회차는 30분 뒤 미확인이 될 수 있음 / Pi가 부팅 때 인터넷이 없으면 ESP32 기본 4개 시각으로 알림.

## 10. 쓰러짐 감지 문구
- 바꾼 곳: 메인 F6·F7 카드 제목·흐름·설명("관절 점(YOLOv8 Pose)으로 서 있거나 앉아 있다가 쓰러지는 동작 감지, 이미 누워 있는 사람의 실신 여부는 판단하지 못함"),
  알람 이름 "낙상 감지 (넘어지는 동작)", 시연 버튼, 주의 범례. 없앤 표현: "쓰러진 자세 감지", "다가가서 '괜찮으세요?' → 대답 없으면 알림"(로봇 이동·응답 확인 미구현).
- 그대로: source `camera`·`no_motion`, `alerts` 필드, Pi 비전 코드·알림 연동.
- 참고: Pi 비전에는 "넘어지는 과정을 못 봤는데 오래 누워 있음"(60초) 알람도 있다 (`fall_lying_only_s`). 화면 문구는 이것을 실신 판단으로 표현하지 않는다.

## 11. 테스트 결과
| 항목 | 방법 | 결과 |
|---|---|---|
| 대시보드 모델·Mock | `node --test dashboard/tests/*.test.mjs` | 31/31 (기존 22 + 새 9, 기존 2개는 새 동작 기준으로 기대값 수정) |
| 대시보드 서버 | `python -m unittest test_server.py` | 17/17 |
| Pi·ESP32 | `pytest pi/tests esp32/tests` (Windows) | 269 passed (기존 236) |
| DB 006 | PGlite(PostgreSQL WASM)에 stub+001·002·003·005·006 적용 후 13개 시나리오 | 13/13 (004는 Supabase 전용이라 제외) |
| 브라우저 Mock | Chrome, `server.py --mock` | 알람 8건 → 카드 5·기록 5, 펼치기 8(420px 스크롤), 모두 확인 후 기록 유지, F4 안내 시작·멈춤, 안내 중 보행 시작 막힘, 가상 로봇 끔 → 15·25초 "응답 지연" → 37초 "연결 끊김"(잔량·충전 "알 수 없음", 마지막 값 따로) → 재연결 복구, 설정(박자 없음·목표 dB 숨김·저장), 리포트 F4, 콘솔 오류 0 |
| pre-commit | 커밋 훅 (gitleaks 등 6개) | 통과 |
| 실기기 | — | **하지 않음** |

## 실제 로봇에서 추가 검증할 것
1. 006 적용 후 Pi 연결 상태로 1시간 이상: `disconnected` 알람 0건인지, Pi 로그에 "status 전송 간격"·"전송 실패" 경고가 나오는지(원인 확정).
2. Pi 앱 정지 → 30초 뒤 알람 1건, 오래 꺼 둬도 1건, 다시 켜고 끄면 새 1건. 대시보드 10~30초 "응답 지연".
3. ESP32 새 `battery.py` 업로드 → LiPo로 대기·보행 중 % 변화, 멀티미터 비교, 20% 미만 `battery_low`.
4. 충전기 연결·분리·만충에서 `dog_battery_mv`(시리얼 모니터) 기록 → 8.9V 기준이 맞는지.
5. `sound` 명령: `{"t":"sound","id":1,"track":<번호>}` → MP3 재생·ack, 보행 중 `busy`.
6. 안내 음성 길이 실측 → `F4_GUIDE_PROMPT_S`, 스피커 소리가 마이크에 얼마나 들어가는지(음성 명령 오인식).
7. 설정·복약을 두 브라우저에서 동시에 바꿔 `PD_CONFLICT` 문구 확인 (Supabase 모드).

## 팀원과 협의할 것
- D(본인): 006 클라우드 적용 시점, `after_seconds` 30초 값, 끊김 알람 심각도.
- B: F4 안내 서비스 `pi/main.py` 연결·시작 트리거, 마이크 무시 구간을 음성 인식 루프에 반영, 메인 루프 블로킹(자세 Broadcast 동기 HTTP) 개선 여부, 명령 통로 제안.
- C: 고정 BPM 값, `mainboard.py`와 모듈형 `main.py` 중 실제 올릴 펌웨어·트리거 방식(UART 핀·명령 형식) 통일, 볼륨.
- B·C·D: F4 MP3 문구·파일 번호·횟수 (위 표).
- 팀: MechDog 충전 감지에 필요한 하드웨어 신호, 복약 OFF 경계 상황.

## 아직 해결되지 않은 문제
- 예전 규칙으로 쌓인 `disconnected` 알람 1012건(미확인 83) — 정리 여부는 D 결정 (지우지 않음).
- 대시보드→로봇 명령 통로 없음 → 원격 보행·F4 안내 버튼은 Supabase 모드에서 "미연동".
- MechDog 충전 상태는 여전히 전압 추정 (만충과 충전 중 구분 불가).
- F4 안내 MP3 파일 없음, Pi 메인 루프 미연결.
- 고정 BPM 미정, 펌웨어 두 종류(mainboard.py / main.py)의 음성 보행 트리거 형식 불일치.
- PR #45 다중 로봇 구조 한계 (로봇 id 없음).
- 레포 루트 `CLAUDE.md`·`pi/CLAUDE.md`의 F4 규칙은 PR #66이 병합되면 안내형으로 바뀜 (이번 작업은 건드리지 않음).

---

# 이전 기록: 2026-11-26~27 Supabase 이관

기준 커밋: main `1abe5da` + 이관 커밋. 작업 브랜치 `feat/dashboard-supabase`. 날짜 2026-11-26~27.
분석·계획 원문은 [PROJECT_PLAN.md](PROJECT_PLAN.md).

## 1. 기존 프로젝트 분석 결과 (요약)
- 기존 대시보드는 **자체 Python 서버 + SQLite + 자체 로그인**, 팀 설계는 **Supabase 직접 연결 + Auth + RLS** → 데이터 계층을 바꿔야 했음.
- 필드 이름이 다름: `created_at/status/note` ↔ `occurred_at/received_at/acknowledged_at/ack_note/severity/merged_count`, 설정 `walk_bpm` ↔ `target_bpm` 등.
- 자세는 0.4초마다 **항상** 받고 있었음 (화면을 안 봐도).
- 회의 요청 중 팀 규칙과 충돌하는 것:
  - 요청 3 "실시간 카메라 영상" → 팀 규칙상 **영상 전송 금지, 키포인트만**. 영상은 만들지 않고 자세(키포인트)에 같은 원칙 적용.
  - 요청 7 "ESP32-S3" → 하드웨어 문서상 **ESP32-S3 비전 모듈 사용 안 함**, 본체는 MechDog ESP32. S3 항목은 만들지 않음.
  - 요청 5 "복용 요일·사용자별" → 스키마에 없음. 임의로 표를 바꾸지 않음 (제안으로 기록).
  - 요청 6 "원격 시작/중지" → 대시보드→로봇 명령 통로 없음. 인터페이스 + Mock만 (사용자 결정).

## 2. 수정 작업 계획
[PROJECT_PLAN.md](PROJECT_PLAN.md) 3장 단계 0~11. 사용자 결정 3가지:
1. 서버 구조: **Supabase + 브라우저 Mock** (server.py는 정적 파일·설정만)
2. 테스트 DB: **클라우드 새 프로젝트** `pd-dog` (서울, 무료)
3. 리듬 시작/중지: **인터페이스 + Mock만**, 실제 통로는 팀 합의

## 3. 수정한 기능
| 요청 | 결과 |
|---|---|
| 2 DB 구조 | 모든 화면이 팀 스키마(001~004)로 읽고 씀. 알람 확인은 `rpc ack_alert`, 7일 통계는 `rpc daily_stats`, 상태는 `robot_latest`. 로그인은 Supabase Auth, `care_team` 아닌 계정은 경고 띠 |
| 3 자세(영상 대신) | 버튼을 눌렀을 때만 private Broadcast 구독. 탭 숨김 → 일시 멈춤(돌아오면 재개), 페이지 이동 → 중단, 5분 → 자동 종료. 상태: 꺼짐·연결 중·신호 기다리는 중·실시간·신호 없음(5초)·연결 실패, "다시 연결" 버튼. 저장 없음 |
| 4 오프라인 | 로봇 온라인/오프라인(`connected` 10초), 마지막 통신 시각, 동기화 상자(정상·로봇 오프라인·대시보드 오프라인·신호 없음), **늦게 도착 표시**(발생→도착 60초 넘으면 "📶 늦게 도착"), 재연결(브라우저 online·로봇 복귀·DB 복구) 시 전체 새로고침, Realtime+폴링 결과를 id로 합쳐 **중복 없음**, 끊겨도 마지막 기록 유지 + "몇 시까지 받은 내용" 표시 |
| 5 복약 | 추가·수정(시각·약 이름)·삭제(줄 안 확인 메시지)·켜기/끄기 즉시 저장, 1~8개·시각 중복은 화면과 DB 둘 다 막음, 오늘 복용 상태는 `medication_logs` 기록대로(없으면 "기록 없음", 지어내지 않음), 리포트에 7일 복약 이력 표. "의사·약사가 정한 시간만" 안내 |
| 6 리듬 큐잉 | 목표 박자·거리 한도는 `settings`에 저장 → Pi가 가져가 ESP32로 전달(팀 설계). 대시보드에 "로봇 보행" 상자: 목표값·로봇 지금 상태·안전 확인 체크·시작/정지·전달 성공/실패 문구. Supabase 모드는 "원격 명령 미연동"으로 버튼 꺼짐(실제처럼 꾸미지 않음), Mock에서 성공·로봇 오프라인·시간 초과·범위 거절 확인. 안전 조건: 80~110보/분, 로봇 연결, ESP32 응답, 넘어짐 아님, 경보·복약 중 아님, MechDog 배터리 20% 이상(값 있을 때) |
| 7 로봇 연결 | Pi(인터넷)·MechDog/ESP32(USB 통신, 하나의 신호로 판단함을 표시)·모드·MechDog/Pi 배터리·충전·마지막 통신. 없는 값은 "미연동 (ESP32가 아직 안 보냄)", "측정 안 됨 (X1200 미연결)", "데이터 없음" |
| 8 기존 기능 | 알람·메모·빠른 메모·경보음·오늘 요약·낙상/위급 카드·박자 미리보기·ToF 거리 그래프·발성 그래프·리포트·인쇄 유지. 예시 데이터 → 실제 `daily_stats` 값 |
| 9 디자인 | 색·카드·메뉴·그래프 그대로. 추가: 자세 버튼, 로봇 보행 상자, 충전·마지막 통신 줄, 동기화 상자, 늦게 도착·합침(×n) 표시, 복약 편집 칸 |
| 시연 | 시연 패널·가상 로봇은 **Mock 모드에서만** (+ 로봇 인터넷 끊기·대시보드 인터넷 끊기·명령 실패 흉내 버튼) |

## 4. 변경된 파일
| 파일 | 변경 |
|---|---|
| `dashboard/server.py` | 다시 작성: 정적 파일 + `/config.js`. SQLite·로그인·로봇 키·`/api/*` 제거. secret 키 거부, CSP·보안 헤더 |
| `dashboard/static/js/model.js` | 새 파일 (Model) |
| `dashboard/static/js/store.js`, `store-supabase.js`, `store-mock.js` | 새 파일 (데이터 소스) |
| `dashboard/static/index.html` | 데이터 계층 교체 + 요청 3·4·6·7 UI |
| `dashboard/static/settings.html` | 복약 CRUD, settings 저장 |
| `dashboard/static/report.html` | 실제 기록, 복약 이력 |
| `dashboard/static/login.html` | Supabase Auth |
| `dashboard/static/demo-data.js` | 주석 (Mock 전용) |
| `dashboard/test_server.py` | 다시 작성 (15개) |
| `dashboard/tests/*.test.mjs` | 새 파일 (node 22개) |
| `dashboard/simulate_fall.py` | **삭제** — 없어진 `/api/falls`로 보내는 도구. 로봇 쪽 알람은 Pi `supabase_rest.py`(`report_alert`)가 담당 |
| `dashboard/README.md`, `PROJECT_PLAN.md`, `progress.md` | 문서 |
| `.env.example` | `DASHBOARD_DATA_SOURCE` 이름만 추가 |
| `docs/decisions.md` | DB 적용 기록 1줄 |
| `docs/todo.md` | 합의 필요 항목 4개 추가, 2개 갱신 |
- 다른 팀원 폴더(`pi/`, `esp32/`)와 `db/migrations/`는 바꾸지 않음. `CLAUDE.md`도 바꾸지 않음 (아래 6번 참고).

## 5. DB·API 연동 사항
- 프로젝트 `pd-dog` (`uydylirzdacakdrfyeep`, 서울). 001~004 적용 (004는 Realtime 초기화 뒤).
- 화면별 표·RPC·주기: [README.md](README.md) "화면 ↔ Supabase".
- 대시보드는 publishable(anon) 키 + 로그인 세션만. 로그인 전 조회는 `permission denied`로 막히는 것 확인.
- 테스트 계정 `pd-dog-test@example.com` (care_team guardian, 비밀번호는 레포·문서에 없음). **실제 운영 전에 삭제**하고 보호자 계정은 초대로 추가.
- 테스트 데이터가 들어 있음: 알람 3, robot_status 1, 복약 기록(어제), 보행 2, 발성 2, 인식 2, 복약 일정·설정 변경(21:15 일정 추가·꺼짐, 박자 100, 거리 180). 남은 robot_status 1줄 때문에 24시간 동안 5분마다 "연결 끊김" 알람이 생김 → 정리 SQL은 아래 9번.

## 6. 테스트 결과
| # | 항목 | 방법 | 결과 |
|---|---|---|---|
| 1 | 대시보드 실행 | 서버 테스트, 브라우저(Mock·Supabase) | ✅ |
| 2 | 기존 기능 (알람·메모·합침·경보·카드·리포트·로그인/로그아웃) | 브라우저 Mock·Supabase | ✅ |
| 3 | 복약 추가·수정·삭제 (확인 메시지, 중복·최대 8개·최소 1개) | node + 브라우저 Mock·Supabase + DB 조회 | ✅ |
| 4 | 복약 저장·조회 (새로고침 후 유지) | 브라우저 Supabase + DB 조회 | ✅ |
| 5 | 자세 시작·중단·탭 숨김·신호 없음·다시 연결 | 브라우저 Mock·Supabase (`realtime.send`로 실제 Broadcast) | ✅ |
| 6 | 인터넷 끊김 표시 (로봇·대시보드) | Mock 흉내 + Supabase(요청 차단, 로봇 신호 중단) | ✅ |
| 7 | 재연결 시 갱신, 늦게 도착 표시 | Mock(대기열 재전송) + Supabase(6분 전 발생 알람) | ✅ |
| 8 | 리듬 명령 성공·실패·미연동 | Mock(성공·시간 초과·오프라인·범위) + Supabase(미연동, 버튼 꺼짐) | ✅ |
| 9 | 로봇 연결 상태, 미연동 구분 | 브라우저 Mock·Supabase | ✅ |
| 10 | DB 연동 (RLS·컬럼 권한·RPC·Realtime·pg_cron) | 브라우저 + SQL 확인 | ✅ |
| 11 | API 오류 처리 (권한·범위·중복·네트워크 → 쉬운 문장) | node | ✅ |
| 12 | 기존·새 기능 충돌 | 전체 E2E 한 흐름, 콘솔 오류 0건 | ✅ |
| 13 | 모바일 375px·PC 1280px | 브라우저, 가로 스크롤 없음 + 스크린샷 확인 | ✅ |
- 자동 테스트: node 22/22, 서버 15/15, Pi `pytest pi/tests` 27/27 (영향 없음 확인), pre-commit 통과.
- 브라우저 E2E (헤드리스 Chrome + DevTools Protocol, 스크립트는 레포 밖 임시 폴더):
  - Mock 23/23 (콘솔 오류 0건 포함, 마지막 수정 뒤 다시 실행).
  - Supabase 기능 검사 26/26 (A 로그인·복약·설정 13, B 상태·알람·자세 6, C 오프라인·리포트·로그아웃 5, D 자세 반복 2).
    콘솔: A의 400 1건은 일부러 넣은 틀린 비밀번호, B의 재귀 오류 1건은 아래 7번에서 고친 뒤 C·D 0건.
- 수동 확인 권장: 실제 휴대폰에서 경보음(브라우저 자동재생 정책), 고령 사용자 글자 크기 체감.

## 7. 발견된 오류와 해결
| 오류 | 원인 | 해결 |
|---|---|---|
| 004 적용 실패 `relation "realtime.messages" does not exist` | 새 프로젝트는 Realtime이 첫 접속 때 초기화됨 | 대시보드 첫 접속 뒤 다시 적용 (decisions.md 기록) |
| 자세 멈춤 때 `Maximum call stack size exceeded` | 채널을 닫으면 Supabase가 곧바로 `CLOSED`를 알림 → 다시 멈춤 함수 호출 | 구독 변수를 먼저 비운 뒤 닫기. 3회 반복 테스트로 확인 |
| 모바일에서 약 이름 칸이 너무 좁음 | 한 줄에 시각·이름·체크·버튼 | 이름 칸 기본 너비 150px, 좁으면 다음 줄 |
| favicon 404 콘솔 오류 | 아이콘 파일 없음 | 빈 아이콘 지정 |
| (테스트) 늦게 도착 표시 안 뜸 | 테스트에서 14초만 끊음 (기준 60초) | 테스트를 60초 넘게 끊도록 수정 |

## 8. 다른 팀원의 협조가 필요한 부분
| 누구 | 내용 |
|---|---|
| A (영상) | 자세를 "보는 사람이 있을 때만" 보내려면 Pi가 Presence로 시청자 수를 확인해야 함 → `realtime.messages` presence 정책 마이그레이션(D) + Pi 송신 조건(A). 지금은 대시보드만 열었을 때 구독 |
| B (Pi 통합) | ① 대기열 길이를 status에 포함하면 "동기화 대기 N건" 표시 가능 (스키마 변경 필요, D와 함께) ② 설정을 부팅 때만 가져옴 → 대시보드에서 바꾼 복약·박자가 반영되는 주기 결정 ③ 복약 요일을 넣으려면 `fetch_settings`·ESP32 F1 수정 |
| B·C (명령) | 리듬 큐잉 원격 시작/정지 통로 (명령 표 + Pi 조회 또는 Broadcast) 와 안전 조건 합의. 대시보드 `sendRhythmCommand(cmd, {bpm})` 인터페이스는 준비됨 |
| D (본인) | ESP32 `dog_battery_pct`(MechDog 배터리) 전송 → 대시보드 "미연동"이 실제 값으로 바뀜 |
| 팀 | `docs/todo.md`의 Supabase 항목 확인 |

## 9. 실제 하드웨어 연동 후 확인할 것
- Pi `robot_status` 2초 전송 → 연결·배터리·모드·ToF 거리 표시, 10초 끊김 → 오프라인.
- Pi 인터넷을 끊었다 다시 연결 → 그동안 알람이 "늦게 도착"으로, 기록이 7일 통계에 반영되는지 (Pi 시계 NTP 정확도 포함).
- Pi `broadcast("robot:pose")` → 자세 보기 지연·끊김, 무료 플랜 Realtime 메시지 사용량.
- ESP32 `status`의 `mode` 값이 화면 이름표(MODE_LABEL)와 맞는지, `dog_battery_pct`·`robot_tipped` 실제 값.
- 복약 일정 변경 → Pi `fetch_settings` → ESP32 `settings` → 실제 알림 시각.
- 휴대폰(같은 와이파이, `--host 0.0.0.0`)에서 경보음·화면.

테스트 데이터 정리 SQL (D가 SQL Editor에서, 실행 전 확인):
```sql
delete from public.robot_status; delete from public.alerts; delete from public.medication_logs;
delete from public.gait_sessions; delete from public.voice_sessions; delete from public.speaker_events;
update public.speaker_stats set registered_count = 0 where id = 1;
update public.settings set target_bpm = 96, follow_limit_cm = 150 where id = 1;
delete from public.medication_schedule where time_of_day = '21:15';
-- 테스트 계정: Authentication → Users에서 pd-dog-test@example.com 삭제 (care_team은 자동 삭제)
```

## 10. 남은 작업
- [ ] Supabase Auth: 공개 가입 끄기, 유출 비밀번호 검사 켜기, Realtime "Allow public access" 끄기 (대시보드 설정 화면, setup.md 3번)
- [ ] 보호자·치료사 계정 초대 + `care_team` 등록, 테스트 계정·테스트 데이터 정리
- [ ] `dashboard/CLAUDE.md` 첫 줄(실행 명령)을 새 구조로 갱신 — CLAUDE.md는 임의 수정 금지라 이번에 바꾸지 않음. 승인 후 수정
- [ ] 8번 협조 항목 합의 → 리듬 명령 통로 연결, Presence, 대기열 길이, 복약 요일 (필요하면 005 마이그레이션)
- [ ] 트리거 함수 `search_path` 지정 (보안 점검 경고) — 005 후보
- [ ] 실제 하드웨어 연동 확인 (9번)
