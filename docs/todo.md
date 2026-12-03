# 미확정 항목

확정되면 이 표에서 지우고 [decisions.md](decisions.md)에 결정 기록을 남기세요.
미확정 값은 코드에 하드코딩하지 말고 설정(`esp32/config.py`, `pi/app/config.py`, `.env`, `alert_rules` 표)으로 둡니다.

## D와 정할 것 (DB·API)

| 항목 | 현재 상태 | 영향 |
|---|---|---|
| settings 키 이름 | 원래 명세의 JSON 키 확인 필요. 지금은 DB 컬럼 이름(`medication_times`, `target_bpm`, `target_db`, `follow_limit_cm`) 가정 | `fetch_settings()`, 대시보드 |
| 알림 합침 기준 | 제안: 같은 source 최근 알람의 `occurred_at`부터 창 안이면 합침. 낙상류는 확인 안 된 알람에만, "N분에 1번"류는 확인된 알람에도 | `report_alert()` |
| 과열·연결 끊김 알람 심각도 | 임시 warning, 재알림 5분 (`alert_rules.provisional=true`). 연결 끊김은 006부터 기준 30초(`after_seconds`)·끊김 구간당 1건 (2026-11-30) | `alert_rules` 값만 수정 |
| 006 실기기 확인 | 클라우드 `pd-dog`에 적용함 (2026-11-30, [decisions.md](decisions.md) DB 적용 기록). 남은 것: Pi 연결 상태로 장시간 오알람 0건, 앱 정지 30초 뒤 1건만 생기는지 실기기 확인. 예전 규칙으로 쌓인 `disconnected` 알람 1012건(미확인 83) 정리 여부 | 연결 끊김 오알람·중복 |
| 대시보드→로봇 명령 통로 | **2026-12-02 해결 (A)**: db 007 `robot_commands` 적용, Pi가 이동(`nav_*`)·리듬 보행(`rhythm_*`) 처리. F4 안내 시작(`voice_guide_*`)도 2026-12-02 연결 (A). 이전: 없음 (리듬 큐잉 시작/정지, F4 안내 시작). 제안 초안 [proposals/2026-11-30-robot-commands.md](proposals/2026-11-30-robot-commands.md) (`robot_commands` 표 + Pi 조회). 마이그레이션·Pi 연결은 B·C 합의 후 | 대시보드 원격 버튼 (지금 "미연동") |
| F5 제외 후 화자 데이터 정리 | F5 제외 (D-021, 2026-12-02): Pi는 화자 인식을 하지 않아 `speaker_events`·`speaker_stats`·`daily_speaker`에 쓰지 않는다. DB 구조는 그대로 둔다. **2026-12-03 대시보드 정리 (B)**: F4 카드의 "등록된 환자 목소리에만 반응"·인식 성공률 표시를 지우고 "목소리를 구분하지 않음 (D-021)"으로, 데모 "도와줘" 버튼 설명을 "10초 안에 두 번"(D-022)으로 바꿈. 데이터 읽기(`model.js` `speakerRate`·`registeredSpeakers`, 데모 데이터)는 DB와 맞춰 그대로 둠 (D에 알림 필요). (이전 항목: F5 인식 성공률 정의, F5 등록 시작·등록 수) | `daily_speaker`, 대시보드 |

## Supabase 관련

| 항목 | 현재 상태 | 담당 | 영향 |
|---|---|---|---|
| 포즈 Broadcast 메시지 수 | 24시간 0.4초 전송 시 월 약 650만 건 → 무료 한도 초과 가능. **대시보드는 자세 보기를 열었을 때만 구독하도록 바꿈 (2026-11-26).** Pi는 `.env POSE_BROADCAST=false`로 끌 수 있음 (2026-11-30, 알람은 그대로). Pi(A)가 "보는 사람 있을 때만" 보내려면 Presence 정책(`realtime.messages` presence insert/select) 마이그레이션 필요 → A·D 합의 | A·D | [db.md](db.md#포즈-realtime-broadcast-검토-결과), dashboard/progress.md |
| Supabase 요금제 | 무료 플랜은 1주 미사용 시 프로젝트 일시정지 가능, DB 500MB 등 → 시연 일정에 맞춰 확인 | D | 운영 |
| 대시보드 로그인 방식 | Supabase Auth (이메일 초대 제안), 공개 가입 끄기 | D | RLS (`care_team`) |
| 004 적용 확인 | 클라우드 `pd-dog`에 적용함 (2026-11-26). pg_cron 동작 확인(연결 끊김 알람 생성). 새 프로젝트는 Realtime이 첫 접속 뒤 초기화돼야 004가 성공 | D | 완료 |
| 대시보드 → 로봇 명령 통로 | **2026-12-02 해결 (A)**: 리듬 시작·정지 연결 (위 행). 이전: 리듬 큐잉 원격 시작/정지 통로 없음 (설정값만 DB로 전달). 대시보드는 인터페이스+Mock만 있음. 방식(명령 표 + Pi 조회 / Broadcast) 과 안전 조건 합의 필요 | B·C·D | F3, dashboard/progress.md |
| Pi 대기열 상태 보고 | 대시보드에 "동기화 대기 N건"을 보이려면 Pi가 `outbox` 길이를 status에 보내야 함 (`robot_status`에 컬럼 추가 필요) | B·D | 오프라인 표시 |
| 복약 요일·Pi 설정 반영 | `medication_schedule`에 요일 없음 (요청됨). 추가 시 Pi `fetch_settings`·ESP32 F1도 수정. Pi가 설정을 부팅 때만 가져옴 → 변경 반영 주기 결정 (B) | B·D | F1 |
| Supabase 보안 점검 경고 | 트리거 함수 3개 `search_path` 미지정(경고), 유출 비밀번호 검사 꺼짐(Auth 설정). 나머지 경고는 설계상 의도 | D | 005 마이그레이션 후보 |
| Pi 시계 | 대기열 알람은 Pi `occurred_at` 사용 → NTP 필수. 오프라인 부팅 시 Pi 5 RTC 배터리 필요 여부 | B | 알람 시각 |

## 하드웨어·환경

| 항목 | 현재 상태 | 담당 | 영향 |
|---|---|---|---|
| **레이저 IO23 ↔ ToF(IIC1) 충돌** | 2026-12-03 A 실기기: 레이저 드라이버가 IO23을 출력으로 되찾을 때마다 뒤 ToF 읽기가 `OSError 116`(I2C 시간 초과) → 리듬 보행이 사람을 못 봐서 paused로만 있다 끝남. 레이저 없이 같은 코드는 사람 찾고 walking. IO23이 IIC1 선과 겹치는 것으로 추정 (예전 "펌웨어가 IO23을 건드려 레이저가 저절로 깜빡임"도 같은 원인 추정). **지금: `esp32/config.py` `LASER_PIN = None`(레이저 끔, 리듬은 박자음 + 사람 따라 걷기)**. 근본 해결: 레이저를 빈 핀(예: 포트 3 IO32, pinmap상 비어 있음)으로 옮기고 핀 찾기 테스트로 확인 후 `LASER_PIN` 설정 | C | F3 레이저 |
| ESP32 포트 2(IIC1) 핀 순서·VCC 전압 | 멀티미터 확인 예정. 2026-12-03: ToF는 포트 2(버스 1), MP3가 포트 1로 정리 (pinmap) | C | VL53L1X 배선 |
| ESP32 포트 3 핀 순서·VCC 전압 | 실측(2026-11-26, B): 1=GPIO32, 2=GPIO33, 3=GND, 4=5.08V (관찰 방향 기준 임시 번호, [기록](validation/2026-11-26-mechdog-port-validation.md)). 2026-11-28 키트 터치 센서를 포트 3에 연결해 IO33 터치 복약 확인 동작 확인 ([기록](validation/2026-11-28-esp32-serial-reconnection-validation.md) 4-6). 남은 것: 공식 핀맵·커넥터 방향 (레이저는 내부 포트 IO23으로 옮김, D-002) | D | 터치 |
| 터치 최소 시간 `TOUCH_MIN_TAP_MS` | 잠정 80ms. 실측(2026-11-26, D): 1차 정상 톡 100ms 이상·스침 53ms, 2차 무시된 접촉 19~72ms(7번). 60~72ms가 의도한 톡인지 → 어르신 사용 테스트로 재확인 | D | F1 오인식·누락 |
| ESP32 내부 포트 나머지 핀 용도 | 레이저는 IO23 확정(D-002). 3.62V 핀 1개는 용도 미확인 → 다른 장치 연결 전 확인 | C·B | 내부 포트 |
| ESP32 내장 Wi-Fi 사용 가능 여부 | `import network` 테스트 예정 | D | Pi 꺼짐 시 알림 경로 |
| Model Zoo hailo8l pose 모델 벤치마크 | yolov8s_pose, yolov8m_pose 등으로 FPS·지연·누운 자세 인식·전력 측정 → [benchmarks.md](benchmarks.md). 10fps 이상 중 가장 정확한 모델 선택 (D-010) | A | `hailo` adapter, F6·F7 |
| Model Zoo 버전 (HailoRT 4.23) | 공식 대응표 없음. `download_models.sh --probe`로 열리는 버전 확인 후 [setup.md](setup.md) 2-3-2에 기록 | A | `.hef` 출처 |
| pose 검출 점수·NMS 임계값 | 임시 0.5 / 0.7 (`pi/app/config.py`). 누운 자세 측정 후 조정 | A | `hailo` adapter |
| picamera2 채널 순서 | `BGR888` = numpy RGB로 가정 (picamera2 문서). Pi에서 빨간 물체로 확인 필요 | A | 모델 입력 색 |
| 카메라 각도·거리 조정 테스트 | 학습 전에 카메라 각도, 사용자 거리 2~3m, 입력 해상도로 누운 자세 인식률 확인 ([features.md](features.md#f6f7-비전-계획)) | A | F6·F7, 카메라 장착 위치 |
| F6·F7 판정 임계값 | 구현됨, 값은 임시 (`pi/app/config.py`의 `fall_*`·`no_motion_*`·`vision_*`). 뷰어로 서기·앉기·눕기·넘어짐(매트) 연기하며 조정 | A | F6·F7 |
| 로봇 카메라 기울기·사람과 거리 | 서 있을 때 머리가 잘리면 느린 낙상을 놓침 (2026-11-29, 기울이자 2/2 감지). MechDog에 달 때 위로 기울일 각도, 로봇이 유지할 거리(바닥까지 보이게) 결정. 보완 후보: 머리가 잘린 큰 박스(서 있던 사람)를 기억해 누운 채 발견되면 10초 알람 (`fall_unseen_after_standing_s` 확대) | A·C | F6, 로봇 이동 |
| 앉기 기준 시간 (`fall_settle_s` 5초) | 서 있다가 5초 안 되게 앉고 바로 누우면 느린 낙상 알람 (2026-11-29 재현: 2초 앉기 → 알람, 10초 → 없음). 놓치지 않는 쪽으로 둔 값. 실제 생활에서 오알람이 잦으면 3초로 줄이는 것 검토 (천천히 무너지다 잠깐 웅크리는 경우와 균형) | A | F6 |
| F6 알려진 한계 | 카메라 방향으로 누움(몸통 짧게 보임 — 2026-11-29 일직선 규칙 추가, Pi 재시험 필요), 엉덩방아 낙상(앉음으로 끝남), 로봇 보행 중 카메라 흔들림 → 실측 후 대응 결정 | A | F6 |
| `lying_only` 알람 | 눕는 과정을 **못 본** 경우만 60초 후 알람 (본 경우는 엉덩이 높이로 느린 낙상/스스로 눕기 구분). 낮잠 오알람 가능성 남음 → 가구 검출·확인 질문으로 보완 | A | F6 오알람 |
| 느린 낙상 엉덩이 기준 | 엉덩이 하강 0.5×몸통 길이, 기준 자세 유지 5초 → 소파 눕기·의자 미끄러짐·서서 무너짐을 매트 위에서 연기해 조정 | A | F6 |
| 확인 질문 ("괜찮으세요?") | 2026-11-27 A 결정: **터치 응답은 쓰지 않음**, **밤(요 위 잠)에 작은 소리로 묻는 것도 안 함**. 낮 F7 무움직임 등에 음성 응답으로만 쓸지는 미정 | A·B·D | F6·F7 오알람 |
| 취침 선언 입력 | 판단 로직은 구현됨 (`VisionMonitor.set_sleep_mode`). 입력: 음성 "잘게"(B) 또는 대시보드 버튼(D) → controller가 호출. 시험은 pose_viewer 버튼 | A·B·D | 요 위 잠 오알람 |
| 밤 카메라 | 지금 카메라(일반형)는 어두우면 사람을 거의 못 찾음 → 밤 낙상(자다 깨서 쓰러짐) 감지 불가. NoIR 카메라 + 적외선 조명 또는 취침등 → 팀 결정 | A·전원 | F6·F7 밤 동작, 하드웨어 |
| 잠자리 마커 | 구현됨 (`SLEEP_MARKER_IDS`·`SLEEP_HOURS`). 집에서: 마커 붙일 위치(가려지지 않게), 근처 범위(`sleep_marker_margin`) 실측. 취침 시간대를 대시보드에서 정하려면 D와 협의 | A·D | F6 "발견 시 이미 누움" 판단 |
| 취침 시간대 설정 | 잠자리 마커·F7과 함께 사용. 대시보드 설정이면 DB 변경 필요 | A·D | F6·F7 |
| 로봇 이동 (마커 길찾기) | 설계 초안 [navigation.md](navigation.md), D-012 제안. 다음: M0 실측(§11, 스크립트 `esp32/m0/`, `pi/scripts/marker_test.py`), `nav_move`·`nav_stop` 시리얼 메시지 C·D 검토 | A·C·D | 이동, 카메라 공유(이동 중 마커 / 도착 후 사람) |
| MechDog 배터리 전압 읽기 | 구현됨 (2026-11-27, `esp32/drivers/battery.py`): `Hiwonder.Battery_power()`(mV) → 6.4V=0%, 8.4V=100%, 8.9V 초과는 외부 전원으로 보고 `null`. 보조배터리로만 시험함(12660 고정) → **LiPo로 켜고 값·변화 확인**, 배터리 스티커(2S/3S) 확인, 멀티미터와 비교. **2026-12-01 (D)**: 전원 스위치를 켠 상태에서도 12660 고정 — ADC(Pin 34) `read()`=4095, `read_uv()`=3,165,000 → 측정 회로 포화. 12660 이상은 "측정 불가"로 표시하도록 수정(`DOG_BATTERY_SATURATED_MV`). 원인(3S 배터리 / 측정선 미연결 / 외부 전원) 미확인 → 배터리 라벨 전압, 멀티미터 값, 배터리 단자 연결 확인 | D | 대시보드 배터리 |
| 복약 터치 뒤 눈 LED 주황 고착 | 2026-12-03 B 장비 실기기: 복약 중 머리 터치로 확인하면 `med_ok`·DB는 정상인데 눈이 주황으로 남음 (3/3), 그 뒤 터치해도 색 안 바뀜, 전원 재시작으로 복구 ([기록](validation/2026-12-03-voice-med-m5-device-validation.md) 7-2). 터치·복약 로직은 초록 → 꺼짐을 씀 (PC 시뮬레이션) → 눈 쓰기가 장치에 반영되지 않은 것으로 봄. 원인 미확정 (눈 I²C 쓰기 실패 추정. 같은 날 MP3 드라이버가 MP3 없는 장비에서 버스 1도 시도하도록 바뀜 → 관련 여부 미확인). **2026-12-03 대응 (`esp32/drivers/eyes.py`)**: 쓰기 실패를 로그로 남김(`# warn: eyes write failed ...`), 바라는 색을 200ms마다 다시 씀(최대 25번), 5번 연속 실패마다 장치를 다시 엶, 연달아 쓰기는 20ms 간격. **ESP32 업로드 후 B 장비에서 다시 확인 필요**: 고착이 남는지, REPL 로그에 `eyes write failed`가 나오는지(나오면 그 예외 내용으로 원인 좁힘, 안 나오면 예외 없이 반영 안 되는 경우라 다른 원인). 참고: 다시 연 뒤에도 앞 초음파(`drivers/sonar.py`)는 처음 객체를 씀. **유력한 원인 (2026-12-03, 실기기 미확인)**: 위 "레이저 IO23 ↔ ToF(IIC1) 충돌"과 같은 원인으로 봄. IO23은 IIC1(눈·ToF 버스)의 선인데, `f4af423`(12-03 01:31)부터 리듬 서비스가 대기 중에도 `LASER_GUARD_MS`(100ms)마다 `laser.guard()`로 IO23을 GPIO 출력으로 되찾았다 → 정상이던 11-29 시험(T5 "노랑 → 초록 → 꺼짐")과 고착된 12-03 시험 사이에 들어온 변경이고, 전원 재시작으로만 복구되는 증상과 맞음. #114에서 `LASER_PIN = None`이 되어 이 경로는 빠짐 (#115 눈 재시도·로그는 방어·진단용으로 유지). **확인**: main `esp32/` 업로드 후 복약 터치 → 초록 → 꺼짐이면 해결로 닫음. 레이저를 빈 핀으로 옮길 때(C)도 같은 시험을 다시 할 것. | D (+C) | F1 터치 확인 표시 |
| MechDog 충전기 없이 `charging` 표시 | 2026-11-28 T3 재검증 중 충전기를 연결하지 않았는데 17:31–17:41 `mode=charging` (17:17에는 `idle`). 외부 전원 판정(8.9V 초과) 실측 전압 미확인. PR #42 "MechDog 충전 감지"(충전기 연결해도 `idle`)와 반대 증상 → 함께 확인. [기록](validation/2026-11-28-esp32-serial-reconnection-validation.md) 5절 **2026-12-03 (D)**: 충전기 없이 12600mV 고정 + `charging` 다시 보고됨 → 원인: 포화 기준이 12660(한 보드 값)이라 12600 보드는 "8.9V 초과 = 충전"에 걸림. 포화 기준 12000으로 낮추고 전압 충전 추정을 끔(`DOG_BATTERY_CHARGE_DETECT = False`) → 대시보드 "측정 불가". **ESP32에 다시 업로드 후 실기기 확인 필요**. | D | 대시보드 모드·충전 표시 |
| Pi 통신 끊김 시 ESP32 보행 안전 정지 | **2026-12-02 해결 (A)**: `hb` 5초 끊김·`shutdown` → 리듬 보행 정지 (`esp32/services/rhythm.py` `guard_pi`, 실기기 확인 필요: 보행 중 USB 뽑기). 이전: ESP32는 `hb` 5초 끊김 시 알람만 현장 소리로 바꾸고 보행(`rhythm`)은 계속함. USB만 빠지고 전원이 켜져 있으면 걷던 동작 유지 가능 → 정지 규칙 또는 이동 명령 TTL 결정 ([navigation.md](navigation.md)). [기록](validation/2026-11-28-esp32-serial-reconnection-validation.md) 8절 | C·D | F3 보행·이동 안전 |
| 시리얼 끊긴 동안 Pi → ESP32 메시지 | 2026-11-28 수정(B)으로 끊긴 동안 보내는 `med_ack`·`pi_low`·`shutdown`·`settings`는 버림 (재연결 뒤 예전 명령 실행 방지). `settings`는 재연결 때 재전송, `shutdown`은 ESP32 `hb` 끊김 판단으로 대체. 음성 복약 확인 구현 시 `med_ack` 재전송 여부 결정 | B·D | F1 음성 확인, Pi 전원 경보 |
| `robot_tipped` 임계값 | 구현됨 (2026-11-27, `esp32/services/tilt.py`): 45° 이상 1초 → 넘어짐, 30° 미만 2초 → 해제. 정지 자세 실측(바닥 ±0.5°, 옆 -60~-77°, 앞뒤 34°/-42°, 뒤집기 ±178°)으로 정함, 실기기에서 대시보드 알람까지 확인. **보행 중 흔들림은 아직 안 잼** → C와 F3 보행하며 각도 기록 후 조정 | C·D | 넘어짐, 이동 안전 정지 |
| `move()` 범위 밖 각도 | 위키 범위 -30~30, 원본 코드는 ±40·±50 사용 → 잘림/오류 확인 (M0) | A·C | 걷기 값 |
| E-FPDS (넘어진 사람 데이터셋) | 바닥에 쓰러짐 vs 쓰러지지 않음(소파·침대에 누움 포함) 2클래스, 6,982장. 공식 페이지에 라이선스 없음 → 저자 문의 후 사용. 제공 가중치는 YOLOv3 → YOLOv8 재학습 + DFC 변환 필요. pose 모델이 누운 사람을 잘 못 잡을 때 검토 | A | F6 보조 모델 |
| 가구 검출 확인 | `MZ_VERSION=v2.20.0 bash pi/scripts/download_models.sh yolov8s` → `python -m pi.scripts.furniture_check --inspect`(출력 형식 확인) → `--seconds 20`을 로봇 위치·각도별로. 사람이 person(0)으로 잡히는지로 종류 번호 확인. 결과로 본격 구현 여부 결정. pose와 같이 쓰려면 VDevice 공유 필요 | A | F6 "발견 시 이미 누움" |
| 가구 검출 (bed·couch) | 눕는 과정을 못 본 경우 바닥/소파 구분용 COCO 검출 모델(hailo8l yolov8s). 낮은 카메라 시점에서 인식되는지 확인 필요 | A | F6 |
| 여러 사람이 보일 때 | 구현됨 (사람별 추적·F6, 2명 이상이면 F7 멈춤). 가짜 사람은 `track_confirm_s`(임시 0.5초) 연속 확인으로 거름 (2026-11-29, `--log`로 효과 확인: 4분 번호 3개). 화면 끝 조각은 사람 수에서 빼고 가로채기 막음. 남은 것: **걸린 옷이 사람(서기·앉기)으로 잡힘** (점수 0.6~0.88, 진짜 사람 0.83~0.95와 겹침, "안 움직임"으로는 구분 불가) → yolov8m_pose는 같은 장면 빈 방에서 가짜 0 (2026-11-29, [D-013](decisions.md) 제안). 남은 것: m으로 누운 자세·발열·다른 방 확인 후 확정, 겹침·엇갈림 때 번호 뒤바뀜 실측, 대시보드에 여러 명 표시가 필요하면 api.md 변경(D와 협의). 환자 본인 구분(얼굴 등)은 하지 않음 | A·D | F6·F7 |
| 비전 루프 main.py 연결 | 구현됨 (2026-11-30, `controllers/vision_controller.py`): 카메라·Hailo는 작업 스레드, 판정·알람(대기열)·포즈 Broadcast(0.4초)는 메인 루프. 카메라·모델을 못 열면 비전만 끄고 앱 계속. `main.py`는 몇 줄만 추가(B 확인 요청). 남은 것: Pi 실기기에서 `pi.main`으로 알람이 대시보드까지 가는지, 음성 루프(B)와 동시 실행 CPU | A·B | F6·F7 동작 |
| 로봇 이동 모드 목록 | F7은 이동 중 모드에서 누적 중단. 지금 프로토콜 이동 모드는 `walking`뿐. `approaching` 등 추가되면 [serial-protocol.md](serial-protocol.md) `mode`와 `pi/app/config.py` 목록에 같이 반영 | A·C·D | F7 |
| 대시보드 기술 스택 | 이관 완료(2026-11-26): 지금은 Python 서버 + 정적 HTML + SQLite. Supabase 직접 연결로 바꿀 때 프론트 방식(정적 HTML + supabase-js CDN / 빌드 도구) 결정 | D | Supabase 클라이언트 |
| environment.yml 새 패키지의 aarch64 + Python 3.13 설치 | 지금 목록은 Pi에서 설치 확인됨 (2026-11-26). 앞으로 추가할 패키지(onnxruntime, ultralytics 등)는 추가할 때 Pi에서 `conda env update` 확인 | A·B | `environment.yml` |
| YOLO11·YOLO26 pose의 hailo8l `.hef` | 기성 `.hef` 존재 여부 확인. 없으면 DFC 변환 환경 준비 (x86 Linux/WSL2, 공용 conda와 분리, 대상 `hailo8l`) | A | F6·F7, [setup.md](setup.md) 2-3-1 |
| 시리얼 baud·메시지 형식 | 초안 작성됨 | B·D | [serial-protocol.md](serial-protocol.md) |
| 보호자 메신저 종류 (Telegram 등) | 미정 | D | `.env` 변수, notifier adapter |
| 라이선스 | 미정 | 전원 | `LICENSE` |
| X1200 `PSU_MAX_CURRENT=5000` | 위키 재확인 필요 | D | Pi EEPROM |
| X1200 v1.2가 GPIO6 외에 쓰는 핀 | 미확정 (충전 제어 핀 등). 위키·회로도 확인 후 [pinmap.md](pinmap.md)에 기록 | D | Pi GPIO 배정 |
| X1200 GPIO6 극성 | 충전기 연결 시 0/1 실측 → `.env` `X1200_PLD_POWER_OK_LEVEL` ([setup.md](setup.md) 2-6) | D·B | `pi_charging`, 전원 차단 감지 |
| X1200 잔량 칩 값 | SOC(0x04)·VCELL(0x02) 형식이 맞는지 멀티미터 전압과 비교 | D·B | `pi_battery_pct` |
| 충전 중 여부 | 지금 `pi_charging` = 충전기 연결 여부 (실제 충전 중인지와 다를 수 있음, 만충 후에도 true) | D | 대시보드 표시 |
| 외부 전원 차단 시 종료 여부 | 로봇은 평소 배터리로 주행 → 충전기 뽑을 때마다 종료되면 안 됨. 기본 꺼짐(`PI_SHUTDOWN_ON_POWER_LOSS=false`), 팀 합의 필요 | D·B | `services/power.py` |
| Pi 안전 종료 잔량 기준 | 임시 10% (5~10% 사이). 부하 테스트 결과로 `pi/app/config.py` 조정 | D·B | 종료 시점 |
| AI 추론 중 부하 테스트 | 배터리 2개를 따로 본다. **Pi(X1200)**: Hailo 추론 + 카메라 + 마커 인식 10~20분, `vcgencmd get_throttled` 저전압(0x50005 등)·X1200 잔량 감소 속도. **MechDog(LiPo)**: 걷기 시간당 잔량 감소 (서보는 Pi 배터리와 무관). **Pi 결과 (2026-12-02, A, `load_test` 20분)**: CPU 18%, throttled 없음, 그러나 **최고 78°C, 잔량 시간당 약 95%p (≈ 1시간)** ([체크리스트 6절](home-test-checklist.md)). **남은 것**: ① 비전 FPS 25 → **20으로 제한** (`VISION_MAX_FPS`, 2026-12-02 A, 판정 규칙은 시간 기준이라 그대로) — 전력·온도 개선 폭은 실기기 미측정 ② 냉각: 케이스 바람길이 막혀 있었음 → 통풍구 뚫기 (A) ③ 완충→앱 종료(10%)까지 실제 사용 시간 ④ 18650 셀 실제 용량 (D-008 사양 대비) ⑤ MechDog 걷기 | A·D | 전원, 배터리 정책 |
| 마이크 입력 볼륨 | 원인 확인됨 (2026-11-27): ALSA Mic Capture Volume이 낮았음 → 80% + `sudo alsactl store` ([setup.md](setup.md) 2-7). B 쪽 Pi에서도 같은 설정 적용·확인. 녹음 후 숫자 증폭은 쓰지 않음. **B 장비 확인 (2026-11-27–29)**: 100%(8191)에서도 입력이 작고 고주파 잡음 (PR #30) → 2026-11-27 미팅에서 B는 새 마이크를 받고, 그 전까지 임시 소프트웨어 증폭으로 개발하기로 함 ([D-014](decisions.md)). 지금 B Pi 믹서는 100%. 증폭을 공통 코드에 설정으로 둘지는 **제안(합의 전)**. **2026-11-30 교체 개체 검증**: 교체받은 AB13X도 개선 없음 → B는 기존 AB13X·ALSA 100%·개인 `.env`의 `MIC_GAIN=5`로 개발, 추가 마이크 구매·실험 안 함 ([검증 기록](validation/2026-11-30-mic-replacement-validation.md)). 최종 기준 볼륨은 A 장비에서 정함 | B | 음성 명령, F4 |
| 마이크 거리별 인식 | 30cm 목소리·잡음 차이 약 20dB(양호). 1~2m는 예상 5~15dB로 부족할 수 있음 → 1m·2m 실측 + Vosk 인식률 시험. 부족하면 ① 마이크를 팬·서보에서 떨어뜨리기 ② 원거리용 마이크(회의용 USB·마이크 배열) ③ 음성 명령 때 로봇이 1m 안으로 다가가기. **미완료.** B 장비는 수음이 약해 거리별 평가가 어려움 (2026-11-30 검증) → 최종 A 장비에서 실측 (D-014) | B (+A 이동) | 음성 명령, 장비 |
| F4 dB 보정 순서 | **보류 (D-016, F4 안내형으로 변경)**. 이전 내용: 입력 볼륨(80%)을 고정한 **뒤에** 소음계로 `calibration_offset_db` 결정. 볼륨을 바꾸면 다시 보정 → 마이크·장비가 바뀌면 다시 보정. 제안(D-014): 측정은 증폭·잡음 제거·AGC **전** 원본 신호로. 소음계 확보 미정 | B | F4 발성 훈련 |
| 최종 장비 음성 검증 | 확정(D-014): 최종 전체 통합·시연은 A 장비. **미정**: A 장비에서 음성 성능을 검증하는 방법(담당, 원격·대면 등)·세부 기준·일정 | A·B | 시연, 음성 전체 |
| 음성 장비 의존 설정값 | 제안(D-014, 합의 전): 마이크 장치, 샘플레이트, 증폭 배율, 잡음 제거 사용·강도, VAD 임계값, F4 보정값을 `pi/app/config.py`·`.env`로. 공통 기본값은 정상 마이크 기준(증폭 배율 1). A 장비 값 정하는 순서: [voice-final-device-guide.md](voice-final-device-guide.md) 3절 | B (팀 합의) | 음성 명령, F4 |
| 음성 전처리 기술 | **현재 추가 잡음 제거 필터는 적용하지 않음** (2026-12-01, [검증 기록](validation/2026-12-01-voice-denoise-resource-validation.md)). GTCRN: VAD 이후 발화 단위 적용 조건에서 같은 발화 A/B 결과 인식 개선 없음 → 미채택. VoxLock(목표 화자 분리): 연산 부담(1초 음성에 약 1.5초)과 등록 음성을 WAV 파일로만 받는 제약으로 보류, 메모리 기반 등록 방식과 TV·주변 사람 억제 성능은 미검증. 기존 주파수 필터(고역 통과 80–150Hz·Notch): R1+P 적용 후 미검증, Phase 7 통합 시 저주파 잡음과 VAD 성능 저하가 함께 확인될 경우 조건부 재검증. RNNoise·AFFTDN·300Hz 이상 고역 통과는 재검증 안 함. 도입하면 설정으로 켜고 끔(기본 = 끔) | B | 음성 명령 |
| VAD·F5 실행 방식 | **VAD 결정 (2026-11-30, B)**: onnxruntime 1.32.0 + Silero v6.2.3 ONNX ([setup.md](setup.md#silero-vad-모델-음성-phase-4-b-2026-11-30)). **F5는 제외 (D-021) → 정할 것 없음, `environment.yml` TODO 지움**. 이전 내용: onnxruntime / torch 중 미정 (`environment.yml` TODO). 정하면 `environment.yml` 추가·팀 공지, Pi는 필요한 패키지만 개별 설치 | B | Silero VAD, Pi 메모리 |
| 보행 중 "멈춰" 인식 | **결정 (2026-11-30, C 협의, [D-015](decisions.md))**: 보행 중에도 "출발"·"멈춰"를 수신한다. 정지 조건은 F4 dB 측정에만 적용. 음성 "출발"의 BPM은 `target_bpm`. **남은 것**: 보행 중 "출발" 재수신 처리 방식(Phase 5 검토, C와), 보행 중 소음에서 인식률·오인식 검증. 안전 명령은 오인식 검증 전 동작 연결 안 함 (D-014 원칙 유지). (이전 기록: "음성 인식은 서보 정지 상태에서만" 규칙과 충돌, 허용 여부 미정) | A·B·C·D | F3, 안전 규칙 |
| 음성 듣는 방식 | 항상 듣기 / 호출어 / 특정 상황에서만 미정. 비전(Hailo)과 동시 실행 시 CPU 부담·오인식 위험 확인 필요 | A·B | 음성 명령, Pi 부하 |
| 음성 명령 → 동작 연결 | 명령어는 지금 문서의 "도와줘"·"출발/걷자"·"멈춰/멈춰 주세요"·"잘게"만. 연결 대상: "도와줘" → `voice` 알람과 오인식 대책(D), "출발/걷자"·"멈춰" → `walk`·`stop`(C), "잘게" → 위 "취침 선언 입력"(A). 음성 복약 확인 단어는 D-025로 확정(2026-12-03)·`med_ack` 재전송은 위 "시리얼 끊긴 동안" 행(D). 안전 명령은 오인식 검증 전 연결하지 않음 (PR #30 §11). **2026-12-02 (B, 팀장 요청)**: "출발/걷자"→`walk`·"멈춰"→`stop` 코드 연결, `VOICE_COMMANDS_ENABLED` 기본 false라 켜기 전엔 동작 없음. "멈춰" 오인식·미인식 검증 기준과 켜는 시점은 C·D 협의 필요, SOS 미연결 ([기록](validation/2026-12-02-voice-command-actions-validation.md)). **2026-12-02 (A)**: "잘게" → `vision.set_sleep_mode(True)` 연결, `SLEEP_HOURS` 안에서만 (비면 무시). 대시보드 "취침 선언됨" 표시는 D 협의 **2026-12-02 (A)**: "도와줘" → **10초 안 두 번**이면 위급 알람 `voice` (첫 번째에 ESP32 `cue sos_again` 부저 삐삐, "도와줘 도와줘" 한 발화는 바로). `VOICE_COMMANDS_ENABLED`가 켜져 있어야 동작. **2026-12-03 (B)**: "약 먹기 완료"·"약 먹기 완료요" → 복약 확인 (D-025, 복약 대기 중만, 질문형 오수락 한계). 지켜보기 중 "출발"은 지켜보기를 끝내고 보행 (D-024). **보류**: 보행 거절 시 사용자 알림, PC STT 서버 자동 실행. | B·A·C·D | F2·F3·F1, 취침 선언 |
| F4 안내형 준비 | D-016. **완료 (2026-11-30, D)**: ESP32 `sound` 처리, Pi 안내 서비스 `services/voice/f4_guide.py`, 대시보드 F4 카드. **2026-12-03 음원 제작 완료 (B)**: 안내 MP3 5개(edge-tts SunHi)를 SD 카드 31–35번에 넣음 (팀 공통 음원 25–29와 분리, 26–29 용도는 각 담당자 확정). 예정 설정 `F4_GUIDE_TRACK_START`–`END` = 31–35, `F4_GUIDE_PROMPT_S` = 5.0 ([voice-final-device-guide.md](voice-final-device-guide.md) 4·5절). **남은 것 (실기기 검증 대기)**: B 장비 MP3 모듈 미인식으로 실제 재생 미확인 → A 장비에서 트랙별 재생·대시보드 F4 전체 흐름 확인, 결과에 따라 `F4_GUIDE_PROMPT_S` 조정. 시작 트리거·`pi.main` 연결·안내 중 마이크 무시는 2026-12-02 연결 (A) | D·C (+B) | F4, 대시보드 |
| F4 시도·성공 정의 | **보류 (D-016)**. 이전 내용: 지속 발성 시간, 시도 1회·성공(`target_db` 도달 기준) 정의 미정. 대시보드 표시 방식이 바뀌면 D와 협의 | B (+D) | `voice_sessions`, `daily_voice` |
| 개발용 음성 녹음 | "음성 원본 저장 금지" 규칙과 개발·검증용 녹음(PR #30은 레포 밖에 녹음 보관)의 허용 범위 미정. 정하기 전에는 저장 없이 메모리에서만 처리 | 전원 | 음성 검증 방법 |
| F1 Pi 쪽 연결 | 구현됨 (2026-11-27, D): `pi/app/services/settings_sync.py`(설정·시계 전달, 로봇 재부팅 시 재전송), `medication_sync.py`(med_* → `medication_logs`, 로봇이 잊은 pending → missed, 확인된 복약 재알림 → `med_ack`), db 005(confirmed 보호). PC 중계로 실기기 확인. 음성 확인 함수 준비됨 (2026-11-30, D): `ctrl.medication.confirm_voice()` → 대기 중인 가장 최근 복약을 confirmed(`method: voice`)로 기록 + 로봇에 `med_ack`, 반환 "HH:MM"(대기 없으면 None). 남은 것: Pi 실기기에서 한 번 더, 음성 명령(B)에서 확인 단어 인식 시 `confirm_voice()` 호출 (단어 미정), Pi 재부팅 후 DB에 남은 pending은 다음 med_due까지 그대로 | B·D |
| F1 복약 안내음·반복 | **트랙 2026-12-03 확정 (A)**: 복약 27·경보 26 (실기기 재생 확인). 남은 것: 반복 여부. 이전: `MP3_TRACK_MEDICATION`·`MP3_TRACK_ALARM` 트랙 번호 미정 (None → 소리 없이 메시지만). 안내음을 1번만 낼지, 확인 전까지 몇 분마다 반복할지 결정 | D | F1 어르신이 못 들을 때 |
| ESP32 `pi_low`·`shutdown` 소리 | **트랙 2026-12-03 확정 (A)**: pi_low 28·shutdown 29·경보 26. 이전: 구현됨 (2026-11-27, `esp32/services/sounds.py`): MP3 트랙이 None이면 내장 부저로 대신 (Pi 무응답 경보 포함). 남은 것: SD 카드 안내 음성 트랙 번호(`MP3_TRACK_ALARM`·`_PI_LOW`·`_SHUTDOWN`), 부저 경보 음량 실사용 확인 | D | F1·F2 경보 |
| ESP32 USB 분리 시 Pi 앱 종료 | 2026-11-28 실기기 확인: USB 분리·MechDog 전원 끔 → `esp32_serial.read_message()`의 `SerialException`이 `pi/main.py`에서 처리되지 않아 앱 종료 (재현 2회). 기대: 앱 유지 + `esp32_ok=false` 보고 + 재연결. [검증 기록](validation/2026-11-28-dashboard-integration-validation.md) 5-1·6-1 | B | 대시보드 연결 표시, Pi 기능 전체 |
| MechDog 충전 감지 | 2026-11-28 실기기 확인: 충전기 연결해도 `mode=idle`·잔량 숫자 유지 → #40 "충전 중" 표시 안 됨. 8900mV 기준 미달 추정(mV 미측정). 배터리 %가 2초 사이 10%p 이상 흔들림. [검증 기록](validation/2026-11-28-dashboard-integration-validation.md) 4-3·6-2. **2026-11-30 (D)**: % 흔들림은 중앙값·히스테리시스로 수정(실기기 재확인 필요). 충전은 전압으로만 추정 중이라 근본적으로 불확실 → **필요한 데이터**: ① 충전기 연결 시·분리 시·만충 시 `status.dog_battery_mv` 실측 (진단 필드 추가함), ② 충전 회로의 충전 상태 신호(충전 IC STAT 핀 또는 충전 단자 전압 감지)를 읽을 수 있는지 Hiwonder 회로도·위키 확인, ③ 가능하면 `status.dog_charging`(bool) 별도 필드 + `robot_status` 열 (serial·DB·Pi 함께 변경, B와 합의). 그 전까지 대시보드는 "충전 중 (외부 전원 감지)"로만 표시 **2026-12-03**: 전압 충전 추정은 기본 꺼짐 (`DOG_BATTERY_CHARGE_DETECT`). 위 ①~③으로 기준이 생기면 켠다. | D | 대시보드 충전·배터리 표시, `battery_low` |
| F4 안내 MP3 문구·번호 | **2026-12-03 해결**: B가 31~35 제작, Pi 기본값 31~35 (A, 31 재생 확인). 이전: 정할 것: 파일 번호(`F4_GUIDE_TRACK_*`), 문구, 횟수·발성 대기·쉬기 시간, 안내 음성 길이(`F4_GUIDE_PROMPT_S`, 마이크 무시 구간), 시작 트리거(음성·대시보드·터치). 성공·재시도 문구는 측정형(보류)에서만. 목록: [dashboard/progress.md](../dashboard/progress.md) 2026-11-30 절 | B·C·D | F4 |
| 복약 OFF 경계 상황 | ① 알림 중(pending)인 복약을 OFF로 바꿔도 그 회차는 30분 뒤 미확인이 될 수 있음 (ESP32가 진행 중 대기를 유지). ② Pi가 부팅 때 인터넷이 없어 설정을 못 받으면 ESP32는 기본 시각(`MED_TIMES_DEFAULT` 4개)으로 알림 → 대시보드에서 OFF여도 울릴 수 있음. 동작 방식 결정 필요 | D (+B) | F1 |
