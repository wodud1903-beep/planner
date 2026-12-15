-- 직원 정산(v1.69.0) — 개인코드 로그인 대신 일정관리기 · 업무자료검색의 구글 로그인으로.
-- Supabase 'jaeyoung2' 에 migration 'st_google_login' 으로 적용했다(이 파일이 원본 기록).
--   · st_employees.email — 지점장이 회원 목록에서 이 구글 계정을 이 직원(이름 · 직급)에 잇는다.
--   · st_login_email(email) — 함수 settle 의 st_login 이 구글에 직접 물어 확인한 이메일로만 부른다(anon 은 못 부른다).
--     세션은 12시간 — 앱이 켤 때마다 다시 받는다.
--   · 이메일을 잇고 끊는 것은 지점장만(다른 관리자는 이름 · 직급 · 지급률 · 책상비만).
--   · 기존 직원 9명 · 정산서 · 항목은 그대로 둔다(열 하나 더할 뿐).
alter table public.st_employees add column if not exists email text;
create unique index if not exists st_employees_email_key on public.st_employees (lower(email)) where email is not null;

-- 지점장 = 기존 '관리자' 줄(관리자 권한)
update public.st_employees set email = 'wodud1903@gmail.com'
 where role = 'admin' and name = '관리자' and email is null
   and not exists (select 1 from public.st_employees where lower(email) = 'wodud1903@gmail.com');

create or replace function public.st_login_email(p_email text) returns jsonb
language plpgsql security definer set search_path to '' as $$
declare e public.st_employees; t text;
begin
  select * into e from public.st_employees
   where email is not null and lower(email) = lower(trim(coalesce(p_email, ''))) and active;
  if e.id is null then raise exception 'no_access' using errcode = '28000'; end if;
  delete from public.st_sessions where expires_at < now();
  t := encode(extensions.gen_random_bytes(32), 'hex');
  insert into public.st_sessions(token_hash, employee_id, expires_at)
  values (public.st_hash(t), e.id, now() + interval '12 hours');
  return jsonb_build_object('token', t, 'employee', public.st_employee_json(e) || jsonb_build_object('email', e.email));
end $$;
revoke all on function public.st_login_email(text) from public, anon, authenticated;
-- (서버 역할의 실행 권한은 Supabase 기본 권한 그대로 남는다 — 함수 settle 만 부른다)

create or replace function public.st_admin_employees(p_token text) returns jsonb
language plpgsql security definer set search_path to '' as $$
declare me public.st_employees;
begin
  me := public.st_auth(p_token);
  if me.role <> 'admin' then raise exception 'forbidden' using errcode = '42501'; end if;
  return coalesce((select jsonb_agg(public.st_employee_json(e) || jsonb_build_object('email', e.email)
                                    order by e.role desc, e.active desc, e.sort_order, e.name)
                     from public.st_employees e), '[]'::jsonb);
end $$;

create or replace function public.st_admin_save_employee(p_token text, p_data jsonb) returns jsonb
language plpgsql security definer set search_path to '' as $$
declare me public.st_employees; e public.st_employees; eid uuid; em text; owner boolean;
begin
  me := public.st_auth(p_token);
  if me.role <> 'admin' then raise exception 'forbidden' using errcode = '42501'; end if;
  owner := lower(coalesce(me.email, '')) = 'wodud1903@gmail.com';
  if p_data ? 'email' and not owner then raise exception 'owner_only' using errcode = '42501'; end if;
  em := nullif(lower(trim(coalesce(p_data->>'email', ''))), '');
  eid := nullif(p_data->>'id', '')::uuid;
  begin
    if eid is null then
      if coalesce(trim(p_data->>'name'), '') = '' then raise exception 'name_required'; end if;
      insert into public.st_employees(name, rank, role, rate, desk_fee, sort_order, email)
      values (trim(p_data->>'name'), coalesce(p_data->>'rank', '주임'), coalesce(p_data->>'role', 'staff'),
              nullif(p_data->>'rate_override', '')::numeric, coalesce(nullif(p_data->>'desk_fee', '')::numeric, 400000),
              coalesce(nullif(p_data->>'sort_order', '')::int, (select coalesce(max(sort_order), 0) + 1 from public.st_employees)),
              case when p_data ? 'email' then em else null end)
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
        email = case when p_data ? 'email' then em else email end
      where id = eid returning * into e;
      if e.id is null then raise exception 'not_found'; end if;
      -- 사용 해제 · 다른 계정으로 바꾸거나 끊으면 지금 열린 세션도 닫는다
      if not e.active or (p_data ? 'email') then
        delete from public.st_sessions where employee_id = e.id and e.id <> me.id;
      end if;
    end if;
  exception when unique_violation then
    raise exception 'email_taken';
  end;
  return public.st_employee_json(e) || jsonb_build_object('email', e.email);
end $$;
