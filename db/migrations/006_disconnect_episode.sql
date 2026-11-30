-- 로봇 연결 끊김 알람: 오감지·중복 방지 + 대시보드용 서버 기준 경과 시간. 설명: docs/db.md "알람"
-- 배경 (2026-11-30, D):
--   - 002의 check_robot_disconnected()는 status가 10초 없으면 끊김. status는 2초마다지만 Pi 메인 루프가
--     네트워크 지연(요청 하나당 최대 3초 대기)으로 잠깐 멈추면 10초를 넘겨, 로봇이 연결돼 있는데도 알람이 날 수 있다.
--   - report_alert()는 첫 발생 시각 기준 300초 안에서만 합친다 → 끊김이 이어지면 5분마다 새 알람 (시간당 약 12건,
--     validation/2026-11-29-t4-t8-integration-validation.md 4-3).
-- 바꾸는 것:
--   1. 알람 기준 시간을 alert_rules.after_seconds로 (disconnected = 30초, 2초 주기 15번 연속 누락). 값만 바꾸면 조정 가능.
--   2. 같은 끊김 구간(마지막 status 이후)에는 알람을 한 번만 만든다. 다시 연결(status 수신)된 뒤 끊기면 새 구간.
--      5분 안에 끊김·연결이 반복되면 report_alert 합치기로 한 알람의 merged_count(끊김 횟수)만 늘어난다.
--   3. robot_latest에 age_seconds(서버 시계 기준 마지막 status 이후 초)를 덧붙인다 → 대시보드 PC 시계가 틀려도 정확.
--      기존 열(connected 10초 포함)은 그대로라 Pi·대시보드 기존 코드에 영향 없음.
-- 적용 전 확인: 001~005 적용됨. pg_cron 작업(004)은 함수 이름이 같아 다시 등록하지 않아도 된다.

alter table public.alert_rules add column after_seconds integer check (after_seconds > 0);
comment on column public.alert_rules.after_seconds is
    'disconnected 전용: robot_status가 이 초 동안 없으면 끊김으로 본다 (임시값, docs/todo.md)';
update public.alert_rules set after_seconds = 30 where source = 'disconnected';

create or replace function public.check_robot_disconnected() returns void
language plpgsql
security definer
set search_path = public
as $$
declare
    v_after integer := coalesce(
        (select after_seconds from public.alert_rules where source = 'disconnected'), 30);
    v_last  timestamptz;
begin
    select max(received_at) into v_last from public.robot_status;
    if v_last is null or v_last >= now() - make_interval(secs => v_after) then
        return;   -- 기록 없음(로봇 처음) 또는 아직 연결 중
    end if;
    -- 이 끊김 구간을 이미 알린 알람이 있으면 새로 만들지 않는다 (확인했어도 같은 구간이면 다시 울리지 않음).
    -- last_seen_at: 새 알람이면 발생 시각, 5분 안 재끊김으로 합쳐졌으면 합친 시각 → 둘 다 마지막 status 뒤.
    if exists (select 1 from public.alerts
               where source = 'disconnected' and last_seen_at > v_last) then
        return;
    end if;
    perform public.report_alert('disconnected', null, now(),
        jsonb_build_object('last_status_at', v_last, 'after_seconds', v_after));
end $$;

-- 기존 열 순서 유지, 끝에 age_seconds만 추가 (create or replace view는 열 추가만 허용)
create or replace view public.robot_latest with (security_invoker = true) as
select s.*,
       s.received_at > now() - interval '10 seconds'           as connected,
       round(extract(epoch from (now() - s.received_at))::numeric, 1) as age_seconds
from public.robot_status s
order by s.received_at desc
limit 1;
