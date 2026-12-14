# 일정관리기

구글 캘린더 · 할일 · 고객관리 시트를 한 화면에서 다루는 지점 업무 프로그램입니다.
PC 프로그램(Python + PySide6), 폰 웹(jyplanner), 그 뒤의 작은 서버들로 이루어져 있습니다.

| 폴더 | 내용 |
|---|---|
| [`python/`](python/README.md) | PC 프로그램(일정관리기.exe) — 자세한 설명은 `python/README.md` |
| `web/` | 폰 웹 jyplanner(정적 화면) |
| `api/` | 폰 웹의 서버 함수(Vercel) — 로그인 · 알림 · 회원 · 업데이트 우회 길 |
| `supabase/` | 숨은 게임 서버(Supabase Edge Function) |
| `tools/` | 빌드 · 검사 도구(`tools/verify/run_all.py`) |

- 실행파일: 저장소 **Releases** 의 최신 `일정관리기.exe`(켜 두면 저절로 업데이트됩니다).
- 바뀐 내용: [`CHANGELOG.md`](CHANGELOG.md)

예전 델파이 판(PlanManager · *.pas)은 v1.64.4 에서 저장소에서 지웠습니다. 필요하면 git 기록에서 꺼낼 수 있습니다.
