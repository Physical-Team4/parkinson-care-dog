-- D-023 (2026-12-03, C): 리듬 큐잉 기본 박자 50 BPM, 허용 범위 80~110 → 50~110.
-- 설명: docs/decisions.md D-023, docs/api.md 설정. Pi(sm.BPM_MIN)·ESP32(config.BPM_MIN)·대시보드(LIMITS.BPM_MIN)도 50으로 같이 바꿈.
-- 적용 전 확인: 001~008 적용됨.

alter table public.settings drop constraint if exists settings_target_bpm_check;
alter table public.settings add constraint settings_target_bpm_check check (target_bpm between 50 and 110);
alter table public.settings alter column target_bpm set default 50;

-- 대시보드에서 박자를 조절하지 않으므로(2026-11-30) 공유 행 값이 곧 로봇 박자 → 결정한 기본값으로 맞춘다
update public.settings set target_bpm = 50, updated_at = now() where id = 1;
