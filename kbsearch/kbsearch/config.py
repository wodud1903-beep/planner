"""전역 설정·상수 — 업무자료검색.

일정관리기(python/planner)에서 '자료검색' 화면만 떼어 낸 가벼운 프로그램이다.
데이터는 이 PC 의 %APPDATA%\\KbSearch 에만 둔다. 로그인은 [동기화] 를 누를 때만 한다.
"""

from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "업무자료검색"
APP_ID = "KbSearch"
APP_VERSION = "1.22.0"

# ---------------------------------------------------------------------------
# 서비스 스위치 — **자동 업데이트로 끄고 켠다.**
#
# 업데이트는 건너뛸 수 없다(updater.py). 그래서 이 값을 바꿔 새 판을 내면
# 모든 PC 가 그 판으로 바뀌면서 그대로 따른다.
#   SERVICE_ON = False : 프로그램이 안내만 띄우고 끝난다(업데이트 확인은 계속 한다 —
#                        다시 켜는 판을 내면 그 판으로 바뀌며 살아난다).
#   SYNC_ON    = False : 검색·편집은 그대로, [동기화](구글 로그인·시트·드라이브)만 사라진다.
#                        구글 쪽(시트·클라우드 프로젝트)을 닫기 전에 이 판을 먼저 낸다.
# ---------------------------------------------------------------------------
SERVICE_ON = True
SERVICE_OFF_MESSAGE = (
    "업무자료검색 서비스가 종료되었습니다.\n"
    "그동안 이용해 주셔서 감사합니다.")
SYNC_ON = True

# 웹 스위치 — kbsearch.vercel.app 의 [관리] 에서 관리자 비밀번호로 켜고 끈다(kbsearch/web).
# 새 판을 내지 않아도 된다: 켤 때와 켜 둔 동안 SWITCH_CHECK_MINUTES 마다 본다.
# 확실히 '꺼짐' 일 때만 끈다 — 못 읽으면 켜짐(switch.py). "" 이면 보지 않는다.
SWITCH_URL = "https://kbsearch.vercel.app/api/status"
SWITCH_CHECK_MINUTES = 5

# ---------------------------------------------------------------------------
# 자동 업데이트 — 일정관리기와 같은 저장소의 릴리스를 쓰되, 태그 머리말로 가른다.
#   일정관리기: v1.21.1         업무자료검색: kb-v1.0.0
# ⚠️ 릴리스는 '최신(latest)' 으로 표시하지 않는다(워크플로의 make_latest: false).
#    일정관리기 업데이트는 releases/latest 를 보므로, 이 프로그램 릴리스가 latest 가
#    되면 일정관리기 PC 들이 새 판을 못 찾는다.
# ---------------------------------------------------------------------------
UPDATE_REPO = "wodud1903-beep/planner"
UPDATE_TAG_PREFIX = "kb-v"
UPDATE_ASSET_NAME = "업무자료검색.exe"
# 저장소를 비공개로 돌렸을 때의 우회 길(kb-v1.9.0) — 웹 서버가 읽기 전용 토큰으로 대신 읽어 준다(api/update.js).
# 깃허브가 401/403/404 를 주고 이 PC 에 토큰이 없을 때만 쓴다. 지금(공개 저장소)은 쓰지 않는다.
UPDATE_PROXY_URL = "https://jyplanner.vercel.app/api/update?app=kb"
UPDATE_CHECK_HOURS = 3          # 켜 둔 채로 지내도 이 간격으로 다시 확인한다

# ---------------------------------------------------------------------------
# 구글 OAuth — 일정관리기와 **같은 클라이언트**.
#   · 클라우드 프로젝트·동의 화면·테스트 사용자 설정을 그대로 쓴다.
#   · 드라이브 앱 전용 공간(appDataFolder)이 클라이언트(프로젝트)별이라, 같은
#     클라이언트여야 일정관리기의 '내 메모' 를 같이 볼 수 있다(sync.py).
# 권한은 동기화에 필요한 것만 묻는다(캘린더·할일은 묻지 않는다).
# ---------------------------------------------------------------------------
GOOGLE_CLIENT_ID = "593737105209-fs5uf4btuvckv697uhnol9j6f36rj1ae.apps.googleusercontent.com"
GOOGLE_CLIENT_SECRET = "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"
GOOGLE_SCOPES = [
    "openid",
    "email",
    # 회사 공통 자료 — 스프레드시트 '업무자료' 탭 읽기(관리자는 쓰기)
    "https://www.googleapis.com/auth/spreadsheets",
    # 내 메모 — 일정관리기와 같은 동기화 묶음(planner_sync.json)
    "https://www.googleapis.com/auth/drive.appdata",
    # 첨부(그림·PDF) — 앱이 올린 파일에만 접근하는 최소 권한
    "https://www.googleapis.com/auth/drive.file",
]

# 권한이 빠졌을 때 사람에게 보여 줄 이름(kb-v1.8.1) — 구글 동의 화면은 항목마다 체크를 받는다.
SCOPE_SHEETS = "https://www.googleapis.com/auth/spreadsheets"
SCOPE_LABELS = {
    SCOPE_SHEETS: "구글 시트(회사 자료 올리기·인증번호 받기)",
    "https://www.googleapis.com/auth/drive.appdata": "내 메모·고친 자료 동기화(드라이브 앱 저장공간)",
    "https://www.googleapis.com/auth/drive.file": "첨부 올리기(드라이브 파일)",
}

AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://www.googleapis.com/oauth2/v3/userinfo"

# 숨은 게임(오목 · 알까기 — kb-v1.20, 일정관리기 v1.49~ 와 같은 서버) — Supabase 'jaeyoung2' 의 Edge Function ·
# 실시간 주소. 열쇠는 '공개용(publishable)' 이다(표는 RLS 로 막혀 이 열쇠로는 못 읽는다). 일정관리기 config 와 같다.
OMOK_URL = "https://tviswxsnhmsgwbujrlbk.supabase.co/functions/v1/omok"
OMOK_KEY = "sb_publishable_RYwAEsQlsiGhAgy_rAnOOA_4e6K24un"
OMOK_RT_URL = ("wss://tviswxsnhmsgwbujrlbk.supabase.co/realtime/v1/websocket?apikey=" + OMOK_KEY
               + "&vsn=1.0.0")
# 일정관리기와 같은 범위 — 동시에 로그인해도 비어 있는 다음 포트를 쓴다
REDIRECT_PORT_RANGE = range(49200, 49231)

GOOGLE_PROJECT_NUMBER = GOOGLE_CLIENT_ID.split("-")[0]
SHEETS_ENABLE_URL = (
    "https://console.developers.google.com/apis/api/sheets.googleapis.com/overview"
    f"?project={GOOGLE_PROJECT_NUMBER}"
)

DRIVE_FILES_URL = "https://www.googleapis.com/drive/v3/files"
DRIVE_UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files"
SHEETS_BASE_URL = "https://sheets.googleapis.com/v4/spreadsheets/{sheet_id}"
SHEETS_VALUES_URL = SHEETS_BASE_URL + "/values/{rng}"
SHEETS_BATCH_UPDATE_URL = SHEETS_BASE_URL + ":batchUpdate"

# 회사 공통 업무자료 — 일정관리기와 **같은 스프레드시트·같은 탭**.
# (일정관리기 config.RATES_SHEET_ID — 수당율과 업무자료가 같이 든 전용 파일)
KB_SHEET_ID = "1PSjqA7wvIBHusjYHFfD9cLKP-EbtdFrCkNqlZHz2jm0"
# 휴대폰 인증번호 받기(kb-v1.8.0, otp.py) — 일정관리기와 같은 지점 공용 '인증문자' 시트(지점장 폰의 MacroDroid 가 쌓는다).
# 주소·탭은 저절로 채워 두고, 쓰는 사람이 설정에서 켠다(처음 설치하면 꺼짐 — 지점장 결정).
# ⚠️ 저장소·exe 가 공개라 이 ID 도 공개다(일정관리기 config 와 같은 설명 — 지점장이 그대로 두기로 했다).
OTP_DEF_SHEET_ID = "1krhRICtrYbDKtkLa7RC6RZ8IxrEUGm2ZhfbUtYl5_hw"
OTP_DEF_TAB = "시트1"
KB_TAB = "업무자료"

# 회사 공통 자료를 **로그인 없이** 저절로 받는 간격(분). 켤 때 한 번, 그 뒤로 이 간격마다.
# 시트가 '링크가 있는 모든 사용자 — 뷰어' 로 열려 있어야 한다(지금 그렇다).
KB_AUTO_MINUTES = 10

# 회사 공통 자료를 고칠 수 있는 계정 — 일정관리기 config.KB_ADMINS 와 **같아야 한다**(검사가 대조한다).
# ⚠️ 여기에 더한 계정은 '수당연동용' 구글 시트에 편집자로 공유돼 있어야 시트로 올릴 수 있다.
KB_ADMINS = ("wodud1903@gmail.com", "qkrwlsgh7303@gmail.com")

# 일정관리기의 드라이브 동기화 묶음 — '내 메모'(kb_mine.json) 칸만 같이 쓴다
PLANNER_SYNC_FILE = "planner_sync.json"
PLANNER_APP_ID = "Planner"      # 처음 켤 때 이 PC 의 일정관리기 공통 자료를 가져온다


# 지점장(kb-v1.13) — 일정관리기 config.OWNER_EMAIL · members.OWNER 와 같다(검사가 대조한다).
OWNER_EMAIL = "wodud1903@gmail.com"

# 지점장이 일정관리기 회원 목록에서 '관리자로 지정' 한 계정 — 켜는 동안 서버 답(또는 이 PC 에 적어 둔 답)으로 채운다.
_GRANTED: set = set()


def grant_admin(email: str, on: bool) -> None:
    e = (email or "").strip().lower()
    if not e:
        return
    if on:
        _GRANTED.add(e)
    else:
        _GRANTED.discard(e)


def is_admin(email: str) -> bool:
    e = (email or "").strip().lower()
    return e in KB_ADMINS or e in _GRANTED


def atomic_write(path, text: str) -> None:
    """임시파일에 쓴 뒤 교체 — 도중에 죽어도 원본이 깨지지 않는다."""
    p = Path(path)
    tmp = p.with_name(p.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, p)


def appdata() -> Path:
    return Path(os.environ.get("APPDATA") or str(Path.home()))


def base_dir() -> Path:
    """데이터 폴더 (%APPDATA%\\KbSearch). 계정별로 나누지 않는다 — 이 PC 의 것이다."""
    d = appdata() / APP_ID
    d.mkdir(parents=True, exist_ok=True)
    return d


def data_file(name: str) -> Path:
    return base_dir() / name
