# 대시보드 API → Supabase 대응 (명세: D)

대시보드 팀원 명세의 **필드 이름·주기는 그대로** 지킨다. 다만 별도 HTTP 서버 대신 Supabase를 쓰므로
각 엔드포인트는 Supabase 표·RPC·Realtime으로 대응된다. 보안 구조는 [db.md](db.md#보안-구조-rls).

- Pi: `SUPABASE_URL` + `SUPABASE_SERVICE_ROLE_KEY` → `pi/app/adapters/supabase_rest.py`
- 대시보드: `SUPABASE_URL` + `SUPABASE_ANON_KEY` + 로그인 → `@supabase/supabase-js` 등

## 1. 기존 명세 대응

### 로봇 → 서버

| 원래 API | 주기 | 본문 | Supabase | 보내는 사람 | 대기열 |
|---|---|---|---|---|---|
| `POST /api/falls` | 발생 시 | `source`: camera / no_motion / touch / voice / medication_missed / nav_lost, `confidence` (0~1, camera만) | `rpc report_alert` (+ `p_occurred_at`, `p_client_id`) | A(camera, no_motion, nav_lost), B(voice, ESP32의 touch·복약) | ✓ |
| `POST /api/robot/status` | 2초 | `esp32_ok`(필수), `mode`, `dog_battery_pct`, `pi_battery_pct`, `pi_charging`, `pi_temp_c`, `follow_distance_cm`, `laser_on`, `bpm`, `robot_tipped` | `insert robot_status` | B | ✗ (버림) |
| `POST /api/robot/pose` | 약 0.4초 | `state`: none / standing / sitting / falling / lying, `keypoints`: COCO 17 × `[x, y, conf]` (0~1) | Realtime Broadcast `robot:pose` / `pose` | A | ✗ (버림) |
| `GET /api/settings` | 로봇이 가져감 | 아래 형식 | `select settings`, `medication_schedule` | B (→ ESP32 `settings`) | — |

- `pi_battery_pct`: X1200 잔량 칩(I²C 0x36), `pi_charging`: X1200 USB-C에 충전기 연결됨(GPIO6 전원 감지). 읽기 실패·미설정이면 `null`.
- "시각은 서버가 기록" → 대기열 때문에 바뀜: 알람은 Pi가 `occurred_at`을 보내고, 도착 시각은 `received_at`에 따로 남는다.
- "같은 종류 30초 내 중복은 1건으로" → `report_alert`가 처리 ([db.md](db.md#알람)).
- `nav_lost`(M6) `detail`: `reason`(`not_found` 7분 못 찾음 / `no_route` 지도에 없는 방·경로 없음 / `no_map` 지도 파일 없음), `goal`(방 키),
  `last_marker`(마지막으로 본 마커 번호 또는 null), `searched_s`. 영상·좌표·지도 구조는 넣지 않는다.
- Pi가 명령을 처리하는 쪽: `nav_go`·`nav_stop`, `rhythm_start`·`rhythm_stop` (2026-12-02), 2초마다 `rpc claim_robot_commands`, 결과는 `robot_commands` 행 update (service_role).
  - 리듬: `rhythm_start` → ESP32 `walk`(bpm = 설정 `target_bpm`, 음성 "출발"과 같은 값), `rhythm_stop` → `stop`(이동도 멈춤). ESP32 ack로 `done`/`failed`(err), 3초 응답 없으면 `failed timeout`.
    시작 안 함: ESP32 끊김(`esp32`), 넘어짐(`tipped`), 이동·경보·복약·발성 안내·충전 중(`busy`), 목표 박자 모름(`no_bpm`). 대시보드는 `done`/`failed`까지 기다린다.
  - F4 발성 안내: `voice_guide_start` → 첫 안내(MP3)를 ESP32가 받으면(`ack` ok) `done` (안내 몇 분), `voice_guide_stop` → 멈춤. 못 하면 `failed`:
    `no_sound`(Pi `.env` `F4_GUIDE_TRACK_*` MP3 번호 없음) / `esp32` / `busy`(대기·충전이 아님, 이동·지켜보기·이미 안내 중) /
    ESP32 거절 이유 그대로(예: `no mp3` = MP3 모듈 인식 안 됨) / `timeout`(첫 안내에 3초 안 응답 없음). 거절·timeout이면 안내도 멈춘다.
    첫 안내 응답 전에 안내가 멈추면 `stopped`(음성 "멈춰"·대시보드 멈춤·다른 동작 시작), ESP32가 끊기면 `esp32` (2026-12-03, 늦게 온 ack로 `done`이 되지 않게).
    안내 중에는 Pi가 status `mode`를 `voice`로 보낸다 (ESP32 대기·충전일 때만, 대시보드 "발성 훈련 안내 중").

settings 형식 (Pi `fetch_settings()` 반환):
```json
{ "medication_times": ["08:00", "12:30", "18:00", "22:00"],
  "target_bpm": 50, "target_db": 68, "follow_limit_cm": 150 }
```
범위: 복약 1~8개, `target_bpm` 50~110 (기본 50, D-023), `target_db` 50~90, `follow_limit_cm` 50~300 (DB 제약으로 강제).
`watch_after_arrival`(boolean, db 008, 기본 true): 방에 도착하면 제자리 지켜보기 (M5 줄인 버전). Pi는 settings를 `select=*`로 읽어 열이 없는 DB에서도 동작 (없으면 켬).
TODO(D): 원래 명세의 실제 키 이름 확인 ([todo.md](todo.md)).

### 서버 자동 규칙 → Supabase 안에서 처리

| 규칙 | 구현 |
|---|---|
| status 10초 없음 → 연결 끊김 | 006부터: 알람은 status **30초** 없음(`alert_rules.after_seconds`), 끊김 구간당 1건 (pg_cron 10초마다 `check_robot_disconnected()`). 대시보드는 `robot_latest.connected`(10초)·`age_seconds`로 연결됨 / 응답 지연(10~30초) / 끊김 표시 ([db.md](db.md#알람)) |
| 배터리 < 20% → 주의, 30분에 1번 | `robot_status` insert 트리거 → `report_alert('battery_low')` |
| `robot_tipped` → 주의, 5분에 1번 | 〃 `robot_tipped` |
| `pi_temp_c` ≥ 75 → 과열 경고 | 〃 `overheat` |
| 위급(빨강) / 주의(주황) | `alerts.severity` = critical / warning (`alert_rules`) |

### 사람 입력 (대시보드)

| 원래 기능 | Supabase |
|---|---|
| 알람 확인 메모 (200자, 처음 것만) | `rpc ack_alert({ p_alert_id, p_note })` → true(확인됨) / false(이미 확인) |
| 설정값 변경 | `update settings set target_bpm/target_db/follow_limit_cm where id=1` |
| 로봇 방으로 보내기·멈춤 (M6, 007) | `rpc request_robot_command({ p_kind: "nav_go", p_target: 방 키 })` / `{ p_kind: "nav_stop" }` → 명령 id. 진행은 `select robot_commands where id=…` (status pending → sent(이동 중) → done / failed, `error`). 같은 종류 처리 중이면 예외 `busy` |
| 방 목록 (M6, 007) | `select robot_rooms (key, label) order by sort` — Pi가 집 지도에서 방 이름만 올림 |
| 복약 시간 추가·수정·삭제 | `insert/update/delete medication_schedule` (1~8개는 DB가 막음) |

## 2. 새로 추가 (기존에 API 없던 F1·F3·F4·F5 기록)

### Pi → Supabase (모두 대기열 사용)

| 기록 | Supabase | 본문 | 중복 방지 |
|---|---|---|---|
| F1 복약 | pending: `insert medication_logs`(있으면 무시) · confirmed: `upsert` · missed: `rpc mark_medication_missed(p_due_at)` | `due_at`, `status`: pending / confirmed / missed, `confirmed_at`, `method`: touch / voice | `on_conflict=due_at`. **confirmed는 덮지 않음** (아래) |
| F3 보행 | `insert gait_sessions` | `client_id`, `started_at`, `ended_at`, `avg_bpm`, `target_bpm`, `stop_count`, `restart_count` | `client_id` |
| F4 발성 | `insert voice_sessions` | `client_id`, `started_at`, `ended_at`, `peak_db`, `target_db`, `attempts`, `success_count` | `client_id` |
| F5 인식 | `insert speaker_events` | `client_id`, `occurred_at`, `speaker_local_id`, `score`, `accepted` | `client_id` |
| F5 등록 수 | `update speaker_stats set registered_count` | — | — |

- 형식 정의: `pi/app/views/api_schemas.py` (`MedicationLog`, `GaitSession`, `VoiceSession`, `SpeakerEvent`).
- ESP32 `gait_end`의 `started_ms`/`ended_ms`(부팅 후 ms)는 Pi가 수신 시각 기준으로 실제 시각으로 바꾼다.
- 복약 미확인은 알람(`report_alert medication_missed`)과 기록(`mark_medication_missed`)을 **둘 다** 보낸다.
- F1 기록 규칙 (`pi/app/services/medication_sync.py`, 2026-11-27): 로봇이 재부팅되면 확인된 복약을 다시 알리고 30분 뒤 미확인을 보낼 수 있다.
  pending은 이미 기록이 있으면 무시, missed는 pending일 때만 바꾼다(db 005) → confirmed는 그대로.
  ESP32의 `due`("HH:MM")는 Pi 현지 날짜의 그 시각, 1시간 넘게 미래면 어제. 로봇이 잊어 30분+2분 지나도 pending이면 Pi가 missed 처리.
- 화자 임베딩·이름은 보내지 않는다.

### 대시보드 ← Supabase

| 용도 | Supabase |
|---|---|
| 알람 목록 | `select alerts order by occurred_at desc limit 50` |
| 알람 실시간 | Realtime `postgres_changes` on `alerts` (INSERT, UPDATE) |
| 최신 상태 + 연결 여부 | `select robot_latest` (2~5초 주기 조회). 006: `age_seconds` = 서버 기준 마지막 status 이후 초 |
| 따라오기 거리 1분 그래프 | `select received_at, follow_distance_cm from robot_status where received_at > now() - 1분` |
| 자세 | Realtime Broadcast `robot:pose` (private) |
| 7일 카드 | `rpc daily_stats({ p_days: 7 })` |

`daily_stats` 반환:
```json
{
  "registered_speakers": 2,
  "days": [
    { "day": "2026-11-26",
      "medication": {"scheduled": 4, "confirmed": 3},
      "gait": {"sessions": 2, "minutes": 18.5, "avg_bpm": 95.2, "restart_count": 3},
      "voice": {"peak_db": 71.4, "target_db": 68},
      "speaker": {"success_rate_pct": 92.0} }
  ]
}
```
기록 없는 날도 포함 (횟수는 0, 값은 null). 오래된 날짜부터 순서대로.
