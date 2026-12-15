-- 직원 정산 팀(v1.71.0) — 지점장: "팀원과 관리자에 팀을 지정하고싶어. 1팀이면 1팀관리자가 최상단, 아래에 1팀 팀원,
-- 2팀이면 2팀관리자가 1팀 아래에 최상단, 아래에 2팀 팀원."
-- Supabase 'jaeyoung2' 에 migration 'st_team' 으로 적용했다(이 파일이 원본 기록). 정산 자료는 건드리지 않는다.
--   · st_employees.team — 1~9 팀(비우면 '팀 미지정' · 맨 아래)
--   · 정렬: 팀 → 그 팀 관리자 먼저 → 팀원(sort_order · 이름)
--   · 정산 현황(st_admin_month)에 관리자도 — 팀이 있거나 그 달 정산서가 있으면(예전엔 직원만이라, 관리자로 바꾼
--     사람의 정산서가 현황에서 빠졌다)
alter table public.st_employees add column if not exists team int;
do $$ begin
  alter table public.st_employees add constraint st_employees_team_chk check (team between 1 and 9);
exception when duplicate_object then null; end $$;

create or replace function public.st_employee_json(e public.st_employees) returns jsonb
language sql stable set search_path to '' as $$
  select jsonb_build_object('id', e.id, 'name', e.name, 'rank', e.rank, 'role', e.role,
    'rate', coalesce(e.rate, public.st_rank_rate(e.rank)), 'rate_override', e.rate,
    'desk_fee', e.desk_fee, 'active', e.active, 'sort_order', e.sort_order, 'team', e.team,
    'has_code', e.code_hash is not null)
$$;

create or replace function public.st_admin_employees(p_token text) returns jsonb
language plpgsql security definer set search_path to '' as $$
declare me public.st_employees;
begin
  me := public.st_auth(p_token);
  if me.role <> 'admin' then raise exception 'forbidden' using errcode = '42501'; end if;
  return coalesce((select jsonb_agg(public.st_employee_json(e) || jsonb_build_object('email', e.email)
                                    order by e.team nulls last, (e.role = 'admin') desc, e.active desc,
                                             e.sort_order, e.name)
                     from public.st_employees e), '[]'::jsonb);
end $$;

create or replace function public.st_admin_month(p_token text, p_month text) returns jsonb
language plpgsql security definer set search_path to '' as $$
declare me public.st_employees;
begin
  me := public.st_auth(p_token);
  if me.role <> 'admin' then raise exception 'forbidden' using errcode = '42501'; end if;
  return coalesce((
    select jsonb_agg(public.st_settlement_json(e.id, p_month) - 'months'
                     order by e.team nulls last, (e.role = 'admin') desc, e.sort_order, e.name)
      from public.st_employees e
     where exists (select 1 from public.st_settlements s where s.employee_id = e.id and s.month = p_month)
        or (e.active and (e.role = 'staff' or e.team is not null))
  ), '[]'::jsonb);
end $$;

create or replace function public.st_admin_save_employee(p_token text, p_data jsonb) returns jsonb
language plpgsql security definer set search_path to '' as $$
declare me public.st_employees; e public.st_employees; eid uuid; em text; owner boolean; tm int;
begin
  me := public.st_auth(p_token);
  if me.role <> 'admin' then raise exception 'forbidden' using errcode = '42501'; end if;
  owner := lower(coalesce(me.email, '')) = 'wodud1903@gmail.com';
  if p_data ? 'email' and not owner then raise exception 'owner_only' using errcode = '42501'; end if;
  em := nullif(lower(trim(coalesce(p_data->>'email', ''))), '');
  tm := nullif(p_data->>'team', '')::int;
  if tm is not null and (tm < 1 or tm > 9) then raise exception 'bad_team'; end if;
  eid := nullif(p_data->>'id', '')::uuid;
  begin
    if eid is null then
      if coalesce(trim(p_data->>'name'), '') = '' then raise exception 'name_required'; end if;
      insert into public.st_employees(name, rank, role, rate, desk_fee, sort_order, email, team)
      values (trim(p_data->>'name'), coalesce(p_data->>'rank', '주임'), coalesce(p_data->>'role', 'staff'),
              nullif(p_data->>'rate_override', '')::numeric, coalesce(nullif(p_data->>'desk_fee', '')::numeric, 400000),
              coalesce(nullif(p_data->>'sort_order', '')::int, (select coalesce(max(sort_order), 0) + 1 from public.st_employees)),
              case when p_data ? 'email' then em else null end, tm)
      returning * into e;
    else
      if eid = me.id and (coalesce(p_data->>'role', 'admin') <> 'admin' or coalesce((p_data->>'active')::boolean, true) = false
                          or (p_data ? 'email' and em is distinct from lower(me.email))) then
        raise exception 'cannot_demote_self';
      end if;
      update public.st_employees set
        name = coalesce(nullif(trim(p_data->>'name'), ''), name),
        rank = coalesce(p_data->>'rank', rank),
        role = coalesce(p_data->>'role', role),
        rate = case when p_data ? 'rate_override' then nullif(p_data->>'rate_override', '')::numeric else rate end,
        desk_fee = coalesce(nullif(p_data->>'desk_fee', '')::numeric, desk_fee),
        active = coalesce((p_data->>'active')::boolean, active),
        sort_order = coalesce(nullif(p_data->>'sort_order', '')::int, sort_order),
        email = case when p_data ? 'email' then em else email end,
        team = case when p_data ? 'team' then tm else team end
      where id = eid returning * into e;
      if e.id is null then raise exception 'not_found'; end if;
      if not e.active or (p_data ? 'email') then
        delete from public.st_sessions where employee_id = e.id and e.id <> me.id;
      end if;
    end if;
  exception when unique_violation then
    raise exception 'email_taken';
  end;
  return public.st_employee_json(e) || jsonb_build_object('email', e.email);
end $$;
