-- 회원 목록 '마지막 접속'(v1.84) — 앱을 끄면 줄을 지우는 대신 '나간 시각' 을 적는다.
-- 예전엔 끄는 순간 줄이 없어져 언제까지 켜 있었는지 알 수 없었다. 켜 있는 동안(left_at 이 빈 줄)만 '접속 중' 이다.
alter table public.app_online add column if not exists left_at timestamptz;
