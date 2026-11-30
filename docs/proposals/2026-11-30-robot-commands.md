# 제안: 대시보드 → 로봇 명령 통로 (`robot_commands`)

> **상태: 제안 초안 (합의 전, 2026-11-30 D).** 마이그레이션 파일로 만들지 않았고 DB에 적용하지 않았다.
> Pi 쪽 조회·전달은 B(`pi/main.py`·UART), 보행 명령은 C, F4 안내는 B와 합의한 뒤 구현한다.

## 왜 필요한가
- 대시보드는 Supabase에서 **읽기만** 하고 로봇으로 명령을 보낼 길이 없다 (PROJECT_PLAN.md 1-3 #9).
  그래서 대시보드의 "로봇 보행 시작/정지", "발성 훈련 안내 시작" 버튼은 Supabase 모드에서 "원격 명령 미연동"으로 꺼져 있다.
- 요청 (2026-11-30): 대시보드에서 F4 발성 훈련을 시작하면 로봇 MP3에서 안내가 나와야 함, 리듬 큐잉 시작/정지 유지,
  여러 보호자가 동시에 눌러도 명령이 한 번만 실행돼야 함 (PR #45 다중 사용자 점검).

## 지금 준비된 것 (이번 작업)
| 위치 | 내용 |
|---|---|
| ESP32 `controllers/serial_cmd.py` | `sound`(track) 처리 → 기존 `drivers/mp3.py` 재사용. 보행 중 거절(`busy`) |
| Pi `views/serial_messages.py` | `sm.sound(track, id)` |
| Pi `services/voice/f4_guide.py` | F4 안내 순서(시작·준비·발성·쉬기·끝), 로봇 거절 시 멈춤, 안내 중 마이크 무시 구간 `mic_guard_active()`. **`pi/main.py`에는 연결 안 함** |
| 대시보드 | `store.sendVoiceGuideCommand(cmd)`, `sendRhythmCommand(cmd)` 인터페이스 + 버튼. Mock에서는 동작(중복 명령 거절 포함), Supabase는 `not_connected` |

## 제안 구조
```
대시보드 ──insert──▶ robot_commands (status='pending') ──Pi가 2초마다 조회 또는 Realtime──▶ Pi
   ▲                                                                                     │ UART walk/stop/sound
   └──── Realtime UPDATE (status: sent → done / failed + err) ◀── Pi가 결과 기록 ◀── ESP32 ack
```

### 표 (초안 SQL, 적용 안 함)
```sql
create table public.robot_commands (
    id           bigint generated always as identity primary key,
    kind         text not null check (kind in ('rhythm_start', 'rhythm_stop', 'voice_guide_start', 'voice_guide_stop')),
    status       text not null default 'pending' check (status in ('pending', 'sent', 'done', 'failed', 'expired')),
    error        text,                                  -- busy / robot_offline / timeout / rejected ...
    requested_by uuid references auth.users (id) on delete set null default auth.uid(),
    requested_at timestamptz not null default now(),
    expires_at   timestamptz not null default now() + interval '15 seconds',   -- 늦게 실행되지 않게 (TTL)
    finished_at  timestamptz
);
-- 중복 명령 방지: 같은 종류의 처리 중 명령은 1개만 (두 보호자가 동시에 눌러도 두 번째는 23505 → 대시보드 "duplicate")
create unique index robot_commands_one_open on public.robot_commands (kind) where status in ('pending', 'sent');

alter table public.robot_commands enable row level security;
grant select on public.robot_commands to authenticated;
grant insert (kind) on public.robot_commands to authenticated;          -- status·결과는 Pi(service_role)만
create policy read_commands   on public.robot_commands for select to authenticated using (public.is_care_team());
create policy insert_commands on public.robot_commands for insert to authenticated with check (public.is_care_team());
alter publication supabase_realtime add table public.robot_commands;
```

### 규칙 (합의할 것)
| 항목 | 제안 | 담당 |
|---|---|---|
| Pi 수신 방식 | 2초 조회(간단, status 전송과 같은 주기) vs Realtime 구독(빠름, 연결 관리 필요) | B |
| 만료 | `expires_at` 지난 pending은 실행하지 않고 `expired` (로봇이 꺼져 있다 켜졌을 때 예전 명령 실행 방지, T3 교훈과 같은 원칙) | B·D |
| 완료 판단 | ESP32 `ack ok` = `done`. 보행 시작은 다음 status `mode=walking`까지 확인할지 | B·C |
| 안전 | 보행 시작은 대시보드 안전 체크(보호자 곁에 있음) + 로봇 쪽 조건(넘어짐 아님·배터리·경보 중 아님) 둘 다 | C·D |
| F4 안내 상태 표시 | ESP32는 F4를 모르므로 status `mode`가 바뀌지 않는다. Pi가 안내 중이면 `robot_status.mode='voice'`로 덮어 보낼지(대시보드 "발성 훈련 안내 중" 표시) | B·D |
| 박자 | 시작 명령에 bpm을 넣지 않고 로봇 고정 박자 사용 (고정값 미정, [todo.md](../todo.md) "리듬 큐잉 고정 박자") | C |
| 볼륨 | 대시보드에 볼륨 조절 없음. 로봇 `MP3_VOLUME`/`RHYTHM_VOLUME` 그대로 | C·D |
