-- v1.85 — 판 놀이 넷(리버시 · 다트 · 윷놀이 · 같은 그림 찾기). 게임 서버(functions/omok) GAMES 와 같아야 한다.
alter table public.omok_rooms drop constraint if exists omok_rooms_game_check;
alter table public.omok_rooms add constraint omok_rooms_game_check
  check (game = any (array['omok', 'alkkagi', 'carom', 'reversi', 'darts', 'yut', 'pairs']));
