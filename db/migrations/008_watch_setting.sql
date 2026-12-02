-- M5 줄인 버전: 방에 도착하면 제자리에서만 돌며 사람 지켜보기 (걷지 않음). 보호자가 대시보드 설정에서 끌 수 있게.
-- 설명: docs/navigation.md M5, docs/api.md 설정. Pi는 settings 전체(select=*)를 읽으므로 열이 없을 때도 실패하지 않는다 (없으면 켬).
-- 적용 전 확인: 001~007 적용됨.

alter table public.settings add column watch_after_arrival boolean not null default true;
comment on column public.settings.watch_after_arrival is
    '방에 도착하면 로봇이 제자리 회전으로 사람을 지켜봄 (M5 줄인 버전, 걷지 않음). false면 도착 후 그대로 멈춤';

-- 003과 같은 방식: 대시보드(care_team)는 이 열만 추가로 바꿀 수 있다
grant update (watch_after_arrival) on public.settings to authenticated;
