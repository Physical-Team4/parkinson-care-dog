-- M6: 대시보드 → 로봇 명령 통로(robot_commands) + 방 이름 목록(robot_rooms) + "길 잃음" 알람(nav_lost).
-- 설명: docs/db.md "로봇 명령", docs/api.md, docs/proposals/2026-12-02-m6-nav-app.md (팀 합의 2026-12-02, A 구현)
-- 바탕: D 제안 docs/proposals/2026-11-30-robot-commands.md. 이번에 Pi가 처리하는 종류는 nav_go·nav_stop뿐.
--   rhythm_*·voice_guide_*는 표에 자리만 둔다 (Pi 처리 전까지 대시보드 버튼은 계속 "미연동").
-- 적용 전 확인: 001~006 적용됨.

-- ─────────────────────────────────────────────
-- 1. 명령 표
--   pending  : 대시보드가 넣음 (rpc request_robot_command)
--   sent     : Pi가 가져감 (rpc claim_robot_commands). 이동(nav_go)은 끝날 때까지 몇 분 동안 sent
--   done     : 성공 (도착, 정지 완료, 취소도 done + error 'cancelled')
--   failed   : 실패 (error: lost / no_route / no_map / busy / sleep_hours / esp32 / restarted / stale …)
--   expired  : 15초 안에 Pi가 가져가지 않음 → 실행하지 않음 (로봇이 꺼졌다 켜졌을 때 예전 명령 실행 방지)
-- ─────────────────────────────────────────────
create table public.robot_commands (
    id           bigint generated always as identity primary key,
    kind         text not null check (kind in ('nav_go', 'nav_stop',
                                               'rhythm_start', 'rhythm_stop', 'voice_guide_start', 'voice_guide_stop')),
    target       text check (target is null or char_length(target) between 1 and 40),   -- nav_go: 방 키 (robot_rooms.key)
    status       text not null default 'pending' check (status in ('pending', 'sent', 'done', 'failed', 'expired')),
    error        text check (error is null or char_length(error) <= 40),
    requested_by uuid references auth.users (id) on delete set null default auth.uid(),
    requested_at timestamptz not null default now(),
    expires_at   timestamptz not null default now() + interval '15 seconds',
    started_at   timestamptz,
    finished_at  timestamptz,
    constraint nav_go_needs_target check (kind <> 'nav_go' or target is not null)
);
-- 같은 종류의 처리 중 명령은 1개만 (보호자 두 명이 동시에 눌러도 한 번만 실행)
create unique index robot_commands_one_open on public.robot_commands (kind) where status in ('pending', 'sent');
create index robot_commands_recent on public.robot_commands (requested_at desc);

-- 대시보드가 명령을 넣는 유일한 길. 오래된 열린 명령을 먼저 정리해서, Pi가 꺼져 있던 동안 남은 명령이
-- 새 요청을 영원히 막지 않게 한다. 반환: 새 명령 id. 실패하면 예외 메시지: forbidden / busy / bad_kind / bad_target
create function public.request_robot_command(p_kind text, p_target text default null) returns bigint
language plpgsql
security definer
set search_path = public
as $$
declare
    v_id bigint;
begin
    if not public.is_care_team() then
        raise exception 'forbidden';
    end if;
    if p_kind not in ('nav_go', 'nav_stop', 'rhythm_start', 'rhythm_stop', 'voice_guide_start', 'voice_guide_stop') then
        raise exception 'bad_kind';
    end if;
    if p_kind = 'nav_go' and (p_target is null or char_length(p_target) not between 1 and 40) then
        raise exception 'bad_target';
    end if;
    update public.robot_commands set status = 'expired', finished_at = now()
     where status = 'pending' and expires_at < now();
    -- 이동이 30분 넘게 sent = Pi가 끝을 못 알림 (꺼짐·재부팅) → 실패로 닫는다
    update public.robot_commands set status = 'failed', error = 'stale', finished_at = now()
     where status = 'sent' and started_at < now() - interval '30 minutes';
    begin
        insert into public.robot_commands (kind, target, requested_by)
        values (p_kind, case when p_kind = 'nav_go' then p_target end, auth.uid())
        returning id into v_id;
    exception when unique_violation then
        raise exception 'busy';    -- 같은 종류가 이미 처리 중
    end;
    return v_id;
end $$;

-- Pi(service_role)가 2초마다 부른다: 만료 정리 후, 가져갈 종류의 pending을 sent로 바꾸며 돌려준다 (한 번만 실행 보장)
create function public.claim_robot_commands(p_kinds text[]) returns setof public.robot_commands
language plpgsql
security definer
set search_path = public
as $$
begin
    update public.robot_commands set status = 'expired', finished_at = now()
     where status = 'pending' and expires_at < now();
    return query
    update public.robot_commands set status = 'sent', started_at = now()
     where status = 'pending' and kind = any (p_kinds)
    returning *;
end $$;

-- ─────────────────────────────────────────────
-- 2. 방 이름 목록 (대시보드 "방으로 보내기" 버튼용)
--   집 지도(마커 번호·연결)는 Pi 로컬에만 둔다. 여기에는 지도 rooms의 키와 표시 이름만 (팀 합의 2026-12-02 ①).
--   Pi가 시작할 때 set_robot_rooms로 통째로 바꾼다.
-- ─────────────────────────────────────────────
create table public.robot_rooms (
    key        text primary key check (char_length(key) between 1 and 40),
    label      text not null check (char_length(label) between 1 and 40),
    sort       smallint not null default 0,
    updated_at timestamptz not null default now()
);

-- p_rooms: [{"key": "bedroom", "label": "안방"}, …] (순서 = 버튼 순서). Pi(service_role)만
create function public.set_robot_rooms(p_rooms jsonb) returns integer
language plpgsql
security definer
set search_path = public
as $$
declare
    v_n integer;
begin
    delete from public.robot_rooms where true;
    insert into public.robot_rooms (key, label, sort)
    select r->>'key', coalesce(nullif(r->>'label', ''), r->>'key'), (ord - 1)::smallint
      from jsonb_array_elements(coalesce(p_rooms, '[]'::jsonb)) with ordinality as t(r, ord)
     where coalesce(r->>'key', '') <> '';
    get diagnostics v_n = row_count;
    return v_n;
end $$;

-- ─────────────────────────────────────────────
-- 3. "길 잃음" 알람: 7분 못 찾음·경로 없음 → 로봇 정지 + 주의. 한 번 이동에 한 번 (Pi), 10분 합침
-- ─────────────────────────────────────────────
insert into public.alert_rules (source, severity, window_seconds, merge_into_acked, provisional, label)
values ('nav_lost', 'warning', 600, true, false, '길 잃음');

-- ─────────────────────────────────────────────
-- 4. RLS·권한 (003과 같은 원칙: Pi는 service_role, 대시보드는 care_team만)
-- ─────────────────────────────────────────────
alter table public.robot_commands enable row level security;
alter table public.robot_rooms    enable row level security;

revoke all on public.robot_commands, public.robot_rooms from anon, authenticated;
revoke all on sequence public.robot_commands_id_seq from anon, authenticated;
grant all on public.robot_commands, public.robot_rooms to service_role;
grant all on sequence public.robot_commands_id_seq to service_role;
grant select on public.robot_commands, public.robot_rooms to authenticated;   -- 쓰기는 request_robot_command로만

create policy read_robot_commands on public.robot_commands
    for select to authenticated using (public.is_care_team());
create policy read_robot_rooms on public.robot_rooms
    for select to authenticated using (public.is_care_team());

revoke execute on function public.request_robot_command(text, text) from public, anon;
revoke execute on function public.claim_robot_commands(text[])     from public, anon, authenticated;
revoke execute on function public.set_robot_rooms(jsonb)           from public, anon, authenticated;
grant execute on function public.request_robot_command(text, text) to authenticated;
grant execute on function public.claim_robot_commands(text[])      to service_role;
grant execute on function public.set_robot_rooms(jsonb)            to service_role;
