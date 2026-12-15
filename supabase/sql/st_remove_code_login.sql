-- 직원 정산(v1.69.0) 2단계 — 옛 개인코드 로그인을 지운다(지점장: "기존에 있던 로그인 코드를 삭제하고").
-- Supabase 'jaeyoung2' 에 migration 'st_remove_code_login' 으로 적용한다(이 파일이 원본 기록).
-- 정산 자료(st_employees 의 이름 · 직급 · 지급률 · 책상비 · st_settlements · st_items)는 건드리지 않는다.
drop function if exists public.st_login(text);
drop function if exists public.st_admin_set_code(text, uuid, text);
drop function if exists public.st_admin_reset_code(text, uuid);
drop function if exists public.st_gen_code();
drop function if exists public.st_norm_code(text);

create or replace function public.st_employee_json(e public.st_employees) returns jsonb
language sql stable set search_path to '' as $$
  select jsonb_build_object('id', e.id, 'name', e.name, 'rank', e.rank, 'role', e.role,
    'rate', coalesce(e.rate, public.st_rank_rate(e.rank)), 'rate_override', e.rate,
    'desk_fee', e.desk_fee, 'active', e.active, 'sort_order', e.sort_order, 'team', e.team)
$$;

alter table public.st_employees drop column if exists code;
alter table public.st_employees drop column if exists code_hash;

-- 개인코드로 열린 세션(30일짜리)도 닫는다 — 구글 로그인 세션은 12시간이라 남는다
delete from public.st_sessions where expires_at > now() + interval '13 hours';
