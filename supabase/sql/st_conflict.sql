-- 직원 정산 — 같은 곳을 동시에 고쳤나 · 지점장만 할 수 있는 일(v1.84.0, 점검 아-1 · 아-2)
-- Supabase 'jaeyoung2' 에 migration 'st_conflict' 로 적용했다(이 파일이 원본 기록). 정산 자료는 건드리지 않는다.
--   · st_marks(직원, 달) — 정산서의 부분마다 표(md5): items · promo_level · promo_amount · card_payment · memo · rate · desk_fee
--   · 정산서를 줄 때 'marks' 를 같이 준다(예전 앱은 모르는 칸이라 그냥 지나간다)
--   · 저장할 때 앱이 'base'(고치기 전에 본 표)를 보내면, 그 사이 다른 곳에서 **같은 부분** 을 다르게 고쳤을 때
--     저장하지 않고 'conflict:items,memo' 오류를 낸다. base 가 없으면(예전 앱 · [내 내용으로 저장]) 예전처럼 덮어쓴다.
--     보낸 내용이 이미 서버와 같으면(답을 못 받아 다시 보낸 것) 충돌이 아니다.
--   · 직원 관리 — 지점장 줄은 지점장만 바꾼다(owner_row) · 관리자 지정 · 해제 · 관리자의 사용 끄기도 지점장만(owner_role)
create or replace function public.st_marks(p_employee_id uuid, p_month text) returns jsonb
language sql stable set search_path to '' as $$
  with e as (select * from public.st_employees where id = p_employee_id),
       s as (select * from public.st_settlements where employee_id = p_employee_id and month = p_month)
  select jsonb_build_object(
    'items', md5(coalesce((
        select string_agg(concat_ws(E'\x1f', i.db_route, i.finance, i.product, i.customer, i.car_model,
                                    trim_scale(i.car_price), trim_scale(i.fee), trim_scale(i.supplies),
                                    trim_scale(i.payback), trim_scale(i.deduction)), E'\x1e' order by i.position)
          from public.st_items i join s on s.id = i.settlement_id), '')),
    'promo_level',  md5(coalesce((select promo_level from s), '미달성')),
    'promo_amount', md5(trim_scale(coalesce((select promo_amount from s), 0))::text),
    'card_payment', md5(coalesce((select card_payment from s), '미결제')),
    'memo',         md5(coalesce((select memo from s), '')),
    'rate',         md5(trim_scale(coalesce((select rate from s), (select coalesce(rate, public.st_rank_rate(rank)) from e), 0))::text),
    'desk_fee',     md5(trim_scale(coalesce((select desk_fee from s), (select desk_fee from e), 0))::text))
$$;
revoke all on function public.st_marks(uuid, text) from public, anon, authenticated;

create or replace function public.st_settlement_json(p_employee_id uuid, p_month text) returns jsonb
language sql stable set search_path to '' as $$
  select jsonb_build_object(
    'employee', (select public.st_employee_json(e) from public.st_employees e where e.id = p_employee_id),
    'settlement', (select to_jsonb(s) - 'employee_id' from public.st_settlements s where s.employee_id = p_employee_id and s.month = p_month),
    'items', coalesce((select jsonb_agg(to_jsonb(i) - 'settlement_id' order by i.position)
                         from public.st_items i join public.st_settlements s on s.id = i.settlement_id
                        where s.employee_id = p_employee_id and s.month = p_month), '[]'::jsonb),
    'months', coalesce((select jsonb_agg(s.month order by s.month desc) from public.st_settlements s where s.employee_id = p_employee_id), '[]'::jsonb),
    'marks', public.st_marks(p_employee_id, p_month)
  )
$$;

create or replace function public.st_save_settlement(p_token text, p_employee_id uuid, p_month text, p_data jsonb) returns jsonb
language plpgsql security definer set search_path to '' as $$
declare me public.st_employees; emp public.st_employees; target uuid; s public.st_settlements; is_admin boolean; new_status text;
        was jsonb; fin jsonb; bad text;
begin
  me := public.st_auth(p_token);
  is_admin := me.role = 'admin';
  target := coalesce(p_employee_id, me.id);
  if target <> me.id and not is_admin then raise exception 'forbidden' using errcode = '42501'; end if;
  select * into emp from public.st_employees where id = target;
  if emp.id is null then raise exception 'not_found'; end if;

  select * into s from public.st_settlements where employee_id = target and month = p_month for update;
  if s.id is not null and s.status = 'confirmed' and not is_admin then
    raise exception 'locked' using errcode = '42501';
  end if;
  if jsonb_typeof(p_data->'base') = 'object' then was := public.st_marks(target, p_month); end if;
  if s.id is null then
    insert into public.st_settlements(employee_id, month, rate, desk_fee)
    values (target, p_month, coalesce(emp.rate, public.st_rank_rate(emp.rank)), emp.desk_fee)
    returning * into s;
  end if;

  new_status := coalesce(p_data->>'status', s.status);
  if not is_admin and new_status not in ('draft','submitted') then new_status := s.status; end if;

  update public.st_settlements set
    promo_level  = coalesce(p_data->>'promo_level', promo_level),
    promo_amount = coalesce((p_data->>'promo_amount')::numeric, promo_amount),
    card_payment = coalesce(p_data->>'card_payment', card_payment),
    memo         = coalesce(p_data->>'memo', memo),
    rate         = case when is_admin then coalesce((p_data->>'rate')::numeric, rate) else rate end,
    desk_fee     = case when is_admin then coalesce((p_data->>'desk_fee')::numeric, desk_fee) else desk_fee end,
    status       = new_status,
    submitted_at = case when new_status = 'submitted' and status <> 'submitted' then now() else submitted_at end,
    confirmed_at = case when new_status = 'confirmed' and status <> 'confirmed' then now() when new_status <> 'confirmed' then null else confirmed_at end,
    updated_at   = now()
  where id = s.id;

  if p_data ? 'items' then
    delete from public.st_items where settlement_id = s.id;
    insert into public.st_items(settlement_id, position, db_route, finance, product, customer, car_model, car_price, fee, supplies, payback, deduction)
    select s.id, x.ord::int,
      coalesce(x.v->>'db_route',''), coalesce(x.v->>'finance',''), coalesce(x.v->>'product',''),
      coalesce(x.v->>'customer',''), coalesce(x.v->>'car_model',''),
      coalesce(nullif(x.v->>'car_price','')::numeric,0), coalesce(nullif(x.v->>'fee','')::numeric,0),
      coalesce(nullif(x.v->>'supplies','')::numeric,0), coalesce(nullif(x.v->>'payback','')::numeric,0),
      coalesce(nullif(x.v->>'deduction','')::numeric,0)
    from jsonb_array_elements(p_data->'items') with ordinality as x(v, ord)
    where coalesce(x.v->>'db_route','') || coalesce(x.v->>'finance','') || coalesce(x.v->>'product','')
       || coalesce(x.v->>'customer','') || coalesce(x.v->>'car_model','') <> ''
       or coalesce(nullif(x.v->>'car_price','')::numeric,0) <> 0 or coalesce(nullif(x.v->>'fee','')::numeric,0) <> 0
       or coalesce(nullif(x.v->>'supplies','')::numeric,0) <> 0 or coalesce(nullif(x.v->>'payback','')::numeric,0) <> 0
       or coalesce(nullif(x.v->>'deduction','')::numeric,0) <> 0;
  end if;

  if was is not null then
    fin := public.st_marks(target, p_month);
    select string_agg(k, ',' order by k) into bad from jsonb_object_keys(p_data->'base') k
     where was ? k and (p_data->'base'->>k) is distinct from (was->>k) and (fin->>k) is distinct from (was->>k);
    if bad is not null then raise exception 'conflict:%', bad; end if;     -- 통째로 되돌린다(아무것도 저장하지 않는다)
  end if;

  return public.st_settlement_json(target, p_month);
end $$;

create or replace function public.st_admin_save_employee(p_token text, p_data jsonb) returns jsonb
language plpgsql security definer set search_path to '' as $$
declare me public.st_employees; e public.st_employees; old public.st_employees; eid uuid; em text; owner boolean; tm int;
begin
  me := public.st_auth(p_token);
  if me.role <> 'admin' then raise exception 'forbidden' using errcode = '42501'; end if;
  owner := lower(coalesce(me.email, '')) = 'wodud1903@gmail.com';
  if p_data ? 'email' and not owner then raise exception 'owner_only' using errcode = '42501'; end if;
  em := nullif(lower(trim(coalesce(p_data->>'email', ''))), '');
  tm := nullif(p_data->>'team', '')::int;
  if tm is not null and (tm < 1 or tm > 9) then raise exception 'bad_team'; end if;
  eid := nullif(p_data->>'id', '')::uuid;
  if not owner then
    if eid is null then
      if coalesce(p_data->>'role', 'staff') <> 'staff' then raise exception 'owner_role' using errcode = '42501'; end if;
    else
      select * into old from public.st_employees where id = eid;
      if lower(coalesce(old.email, '')) = 'wodud1903@gmail.com' then
        raise exception 'owner_row' using errcode = '42501';
      end if;
      if coalesce(p_data->>'role', old.role) is distinct from old.role
         or (old.role = 'admin' and eid <> me.id and coalesce((p_data->>'active')::boolean, old.active) is distinct from old.active) then
        raise exception 'owner_role' using errcode = '42501';
      end if;
    end if;
  end if;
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
