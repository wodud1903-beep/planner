# 일정관리기(planner) 작업 규칙

지점장에게 알리는 말(답장 · 진행 상황 · CHANGELOG · 커밋)은 **한국어로** 쓴다.

## 고칠 때마다(PC 앱 `python/`)
1. `python/planner/config.py` 의 `APP_VERSION` 을 올린다(고침 = 끝자리, 기능 = 가운데).
2. 루트 `CHANGELOG.md` 맨 위에 `## vX.Y.Z — 제목 (날짜)` 절 — **최대한 짧게**: 한 판에 네 줄 안쪽, 한 줄에 한 가지를
   'OO 기능 추가 · 제거 · 변경' 이나 'OO 오류 수정' 으로(한 줄 40자 안쪽 · 문장체 · ⚠️ 안내 없이). 까닭은 커밋 메시지에.
   (v1.41 지점장: "업데이트 이력 로그는 현재 너무 긴데, 최대한 간결하게 — OO기능 추가/제거/변경 정도로만")
3. `DISPLAY=:99 QT_QPA_PLATFORM=offscreen python tools/verify/run_all.py` 가 모두 통과해야 낸다.
   웹(`web/`)을 고쳤으면 `web/verify/verify_logic.mjs` · `verify_api.mjs` · `verify_web.mjs` 도.
4. main 에 push → `build-exe.yml` 을 `release_tag` 로 돌려 릴리스(exe) — 웹은 main 에서 저절로 배포된다.

## 카톡 매크로(`kakao_*.py`)
- **고칠 때마다 `kakao_macro.CHANGE_LOG` 맨 위에 한 절을 더한다**(날짜 · 판 · CHANGELOG 와 같은 짧은 꼴 네 줄 안쪽).
  매크로 화면 도구 → 수정로그에 그대로 보인다(지점장 v1.38 요청: "수정로그는 앞으로 너가 직접 업데이트해서 올려줘").
- `kakao_win.py` · `kakao_macro.py` · `kakao_history.py` · `kakao_macro_view.py` · `members.py` · `member_lock.py` 는 업무자료검색
  (`kbsearch/kbsearch/`)과 **글자 하나 다르지 않은 사본**이다 — 고치면 그쪽에도 옮기고 업무자료검색도 낸다.
  (`settle*.py` · `omok*.py` · `alkkagi*.py` · `carom*.py` · `table_board.py` · `reversi.py` · `darts.py` · `yut.py` · `pairs.py` · `kb_shared.py` · `busy.py` 도 같은 사본이다.)
- A1Auto 동작(키 순서 · 기다리는 시간 · 로그 줄 · customers.tsv 모양)은 바꾸지 않는다. 바꾼 것은 kakao_macro 맨 위
  'A1Auto 와 다른 것' 에 적는다.

## 지킬 것
- **시트 · 공통 자료를 쓸 때는 바뀐 칸만, 쓰기 직전에 다시 읽고**(v1.80): 고객은 `sheets.update_row(expect=)` ·
  `claim_uid`(고객ID 는 시트에 정말 없을 때만 새로), 공통 업무자료는 `kb_shared.merge`. '못 읽음' 을 '없음' 으로 보지 않는다.
- **설정(plan_cfg.json)은 칸마다 바꾼 때(`keyAt`)로 맞춘다**(v1.82): 저장은 `AppSettings.save` 만 쓴다(이 화면에서 바꾼 칸만
  적고 파일의 다른 칸은 지킨다). 동기화 뒤 화면 다시 읽기는 `MainWindow._when_free` 로 — 고치는 창이 열려 있으면 닫힌 뒤에.
- 폰 웹(web/js)에는 정규식 뒤돌아보기 `(?<!…)` · `(?<=…)` 를 쓰지 않는다(v1.83) — 아이폰 iOS 16.3 이하에서 앱 전체가 흰 화면이 된다.
  목록의 것은 번호가 아니라 자료 · 이름으로 기억한다. 알림 서버가 볼 시트는 `appdata.js pickSettings` 한 곳에서만 고른다.
- 직원 정산 저장은 처음 받은 때의 판을 함께 보내는 길로만(v1.84 — 남이 먼저 고쳤으면 서버가 'conflict', 묻고 나서 덮는다).
- 미니게임 결과는 **서버가 셈한다**(v1.84): 규칙 · 물리를 고치면 PC(`omok.py` · `alkkagi.py` · `carom.py`)와 서버
  `supabase/functions/omok/rules.ts` 를 같이 고친다 — `verify_v184_games.py` 가 두 쪽 셈을 견주고, `omok_server/` 가 서버를 가짜 DB 로 돌린다.
- 판 놀이 넷(리버시 · 다트 · 윷놀이 · 같은 그림 찾기, v1.85)은 규칙 · 운을 서버 `functions/omok/games.ts` 가 정하고 PC 는 'play' 로
  누른 것만 보낸다. **같은 그림 찾기의 덮인 그림(`deck`)은 서버 밖으로 내보내지 않는다**(`hideState`). 게임을 더하면 `omok.GAMES` ·
  `index.ts` GAMES · 표 제약(`omok_games_four.sql`)을 같이 고친다 — `verify_v185_games.py` 가 견준다.
- `kbsearch/web/vercel.json` 은 main 과 업무자료검색 브랜치에 **똑같이** 둔다 — main 에서 업무자료검색 웹이 배포되지 않게 막는 파일이다
  (지우면 일정관리기를 올릴 때마다 Vercel 실패 메일이 온다. main 의 `kbsearch/web` 에는 이 파일만 둔다).
- 저장소는 공개 — 토큰 · 비밀번호 · 개인 정보는 넣지 않는다. 검사 자료는 지어낸 것만.
- 수입차 프로모션 시트는 읽기만 한다(쓰기 권한 · 쓰는 코드를 넣지 않는다).
- **인증문자 시트의 공유 설정 · 회사 시트(수입차 프로모션 탭)의 보호 설정은 지금 그대로 둔다** — 바꾸지도, 바꾸자고
  제안하지도 않는다(지점장 결정 2026-11-29: "앞으로도 절대 고치지 말고 그냥 놔두면 돼").
- 오늘의 뉴스는 Claude 예약 작업 '오늘의 뉴스 쓰기 (매일 아침)'(매일 7:40)이 daily_news 문서에 JSON 으로 쓴다
  (`news.json_items` · 서버 `_push.js jsonNews` 가 읽는다 — 모양을 바꾸면 셋을 같이).
- 바탕화면 캘린더(`desk_calendar.py` · 색은 `desk_palette.py`)는 늘 맨 아래(바탕화면 위)에만 둔다 — 다른 창 위로
  올리지 않는다(지점장 v1.42: "다른 프로그램을 켜면 후순위, 항상 바탕화면에만"). 설정은 PC 마다(앱 폴더 desk_calendar.json).
- 지점장(`config.OWNER_EMAIL` = `members.OWNER` = 서버 `api/_members.js` OWNER)만 회원 목록 · 사용 제한 · 관리자 지정.
  관리자 권한은 코드에 박은 목록(RATES_ADMINS · KB_ADMINS) + 서버가 정한 관리자(`config.grant_admin`)다.
