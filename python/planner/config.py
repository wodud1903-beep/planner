"""전역 설정·상수.

델파이 원본(uPlanData/uDash)의 값들을 그대로 옮겨왔다.
저장 위치는 %APPDATA%\\Planner (없으면 홈 디렉터리 하위).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

APP_NAME = "일정관리기"
APP_ID = "Planner"
APP_VERSION = "1.67.0"

# 자동 업데이트: 이 저장소의 최신 릴리스를 확인
UPDATE_REPO = "wodud1903-beep/planner"
# 저장소가 공개라 토큰 없이 업데이트를 확인·내려받는다.
# ⚠️ exe 안에 토큰을 넣지 않는다 — 공개 릴리스에 든 토큰은 누구나 꺼낼 수 있다.
#    (빌드 워크플로가 _secret.py 가 있으면 빌드를 멈춘다)
#    비공개로 바꿔야 한다면 그 PC 의 %APPDATA%\Planner\gh_token.txt 에 **읽기 전용** 토큰을 둔다.
try:
    from ._secret import UPDATE_TOKEN as GITHUB_TOKEN  # noqa: F401
except Exception:
    GITHUB_TOKEN = ""
UPDATE_ASSET_NAME = "일정관리기.exe"
# 업데이트 우회 길(v1.32) — 저장소를 비공개로 돌리면 깃허브 릴리스가 404 가 된다. 그때 여기로 묻는다
# (웹 서버가 읽기 전용 토큰으로 대신 읽어 준다 — api/update.js). 서버에 토큰을 넣기 전에는 503 이라 쓰지 않는다.
UPDATE_PROXY_URL = "https://jyplanner.vercel.app/api/update?app=planner"

# ---------------------------------------------------------------------------
# 구글 OAuth (데스크톱 앱 클라이언트 내장)
#
# 데스크톱 앱에서 client_secret 은 완전한 비밀이 아니다(구글도 이를 전제로 함).
# 이 값을 앱에 내장해 두면 직원은 [Google 로그인] 버튼만 누르면 되고,
# Client ID/Secret 을 직접 입력할 필요가 없다.  ← 이번 개편의 핵심
#
# ⚠️ 이 클라이언트가 속한 구글 클라우드 프로젝트에서
#    - Google Calendar API
#    - Google Tasks API
#    두 가지가 '사용 설정'되어 있어야 하고, OAuth 동의 화면에 직원 계정이
#    테스트 사용자로 등록(또는 앱이 게시)되어 있어야 로그인할 수 있다.
# ---------------------------------------------------------------------------
GOOGLE_CLIENT_ID = "593737105209-fs5uf4btuvckv697uhnol9j6f36rj1ae.apps.googleusercontent.com"
GOOGLE_CLIENT_SECRET = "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"

# 권한(scope):
#  - openid/email : 로그인 계정 이메일 식별(계정별 저장/동기화)
#  - calendar     : 캘린더 목록 + 일정 읽기/쓰기(캘린더 창에서 일정 추가)
#  - tasks        : 할일 읽기/쓰기
#  - drive.appdata: 다중 PC 동기화용 앱 전용 저장공간(사용자 눈에 안 보임)
#  - spreadsheets : 고객관리 스프레드시트 읽기/쓰기
# ⚠️ 구글 클라우드 프로젝트에서 Calendar / Tasks / Drive / Sheets API 사용설정 필요.
# ⚠️ spreadsheets 권한은 나중에 추가되었다. 기존 사용자는 [설정] → Google 다시 로그인을
#    한 번 해야 시트 기능을 쓸 수 있다(다른 기능은 재로그인 없이 그대로 동작).
GOOGLE_SCOPES = [
    "openid",
    "email",
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/tasks",
    "https://www.googleapis.com/auth/drive.appdata",
    "https://www.googleapis.com/auth/spreadsheets",
    # 견적서/계약서 이미지 업로드 — 앱이 만든 파일에만 접근하는 최소 권한
    "https://www.googleapis.com/auth/drive.file",
    # 오늘의 뉴스 — 구글 문서 읽기(제한됨이 아니라 '민감' 등급). 드라이브 읽기 권한을
    # 켠 사람은 그것으로 읽으므로 이 권한이 없어도 된다(news.fetch)
    "https://www.googleapis.com/auth/documents.readonly",
]
SCOPE_DOCS_READ = "https://www.googleapis.com/auth/documents.readonly"
# 권한이 빠졌을 때 사람에게 보여 줄 이름(v1.31.3) — 구글 동의 화면은 항목마다 체크를 받는다.
# 하나라도 빼고 로그인하면 그 기능만 조용히 안 됐다(일반 직원이 가장 자주 겪는 일).
SCOPE_LABELS = {
    "https://www.googleapis.com/auth/calendar": "캘린더(일정)",
    "https://www.googleapis.com/auth/tasks": "할일",
    "https://www.googleapis.com/auth/drive.appdata": "동기화(드라이브 앱 저장공간)",
    "https://www.googleapis.com/auth/spreadsheets": "구글 시트(고객관리·업무자료·인증번호)",
    "https://www.googleapis.com/auth/drive.file": "첨부 올리기(드라이브 파일)",
    "https://www.googleapis.com/auth/documents.readonly": "오늘의 뉴스(문서 읽기)",
}
# 늘 살피는 것(상태 줄). 뉴스 문서 읽기는 뉴스 창이 따로 알린다.
SCOPES_CORE = tuple(k for k in SCOPE_LABELS if not k.endswith("documents.readonly"))
# 오늘의 뉴스 문서 — 제미나이가 매일 아침(8:40) 새로 쓴다. [설정] 에서 바꿀 수 있다.
# 문서 id 만으로는 열 수 없다(그 계정에 있거나 공유된 문서만 읽힌다).
DEF_NEWS_DOC = "1KhvgFvtETklf2wAoJjSzCJLh3iyKCYB19LaH_j03rqI"

AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
TOKENINFO_URL = "https://oauth2.googleapis.com/tokeninfo"
USERINFO_URL = "https://www.googleapis.com/oauth2/v3/userinfo"

# 클라우드 프로젝트 번호 (클라이언트 ID 앞부분) — API 사용설정 안내에 쓴다
GOOGLE_PROJECT_NUMBER = GOOGLE_CLIENT_ID.split("-")[0]
SHEETS_ENABLE_URL = (
    "https://console.developers.google.com/apis/api/sheets.googleapis.com/overview"
    f"?project={GOOGLE_PROJECT_NUMBER}"
)
SCOPE_SHEETS = "https://www.googleapis.com/auth/spreadsheets"

# 드라이브 전체 읽기 — '고객정보' 탭이 드라이브를 직접 조회할 때만 쓴다.
#
# ⚠️ 구글이 'restricted(제한됨)' 로 묶어 둔 권한이다. 기본 목록(GOOGLE_SCOPES)에
#    넣으면 **모든 사용자**가 로그인할 때 '확인되지 않은 앱' 경고를 보게 되고,
#    배포하려면 앱 인증과 매년 유료 보안심사(CASA)를 통과해야 한다.
#    그래서 기본에서 빼 두고, 설정에서 켠 사람만 로그인 때 함께 요청한다.
#    안 켜도 '고객정보' 탭은 드라이브 데스크톱이 내려받아 둔 로컬 폴더를 읽으므로
#    이 권한 없이 그대로 쓸 수 있다 — 그쪽이 기본이다.
SCOPE_DRIVE_READ = "https://www.googleapis.com/auth/drive.readonly"

CALENDAR_LIST_URL = "https://www.googleapis.com/calendar/v3/users/me/calendarList"
CALENDAR_EVENTS_URL = "https://www.googleapis.com/calendar/v3/calendars/{cal_id}/events"
TASKLISTS_URL = "https://tasks.googleapis.com/tasks/v1/users/@me/lists"
TASKS_URL = "https://tasks.googleapis.com/tasks/v1/lists/{list_id}/tasks"
TASK_ITEM_URL = "https://tasks.googleapis.com/tasks/v1/lists/{list_id}/tasks/{task_id}"

# Drive appDataFolder (앱 전용 숨김 폴더) — 동기화용
DRIVE_FILES_URL = "https://www.googleapis.com/drive/v3/files"
DRIVE_UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files"

# Google Sheets (고객관리 리스트 연동)
SHEETS_BASE_URL = "https://sheets.googleapis.com/v4/spreadsheets/{sheet_id}"
SHEETS_VALUES_URL = SHEETS_BASE_URL + "/values/{rng}"
SHEETS_BATCH_GET_URL = SHEETS_BASE_URL + "/values:batchGet"
SHEETS_BATCH_UPDATE_VALUES_URL = SHEETS_BASE_URL + "/values:batchUpdate"
SHEETS_BATCH_UPDATE_URL = SHEETS_BASE_URL + ":batchUpdate"

# 고객관리 시트 — **기본값을 두지 않는다.**
#
# ⚠️ 예전에는 여기에 실제 시트 주소가 박혀 있었다. 그런데 이 저장소는 공개고,
#    무엇보다 **다른 직원이 자기 계정으로 로그인해도 이 주소가 그대로 들어가
#    있어서** 남의 고객 목록을 바로 열 수 있었다(실제로 그렇게 드러났다).
#    시트 주소는 쓰는 사람이 [설정] 에서 직접 넣는다.
#    탭 이름은 주소가 아니라 그냥 이름이라 기본값을 둬도 된다.
DEF_SHEET_ID = ""
DEF_SHEET_NAME = "미출고차량"
# 빈 고객관리리스트(지점장이 정한 틀, v1.47) — [고객관리 시트 만들기] 가 이것을 내 드라이브에 새로 만든다(sheet_maker).
# 읽기만 한다(탭을 새 시트로 복사) — 이 틀에는 쓰지 않는다.
CUSTOMER_TEMPLATE_ID = "1GjtujnaQyeQebO3ppNG-snNR_rmTXHNY-BjGuj7IeTE"
# 숨은 오목(v1.49, omok.py) — Supabase 'jaeyoung2' 프로젝트의 Edge Function 과 실시간(Realtime) 주소.
# 아래 열쇠는 '공개용(publishable)' 이다 — 앱에 넣어 배포하라고 만든 것(표는 RLS 로 막혀 이 열쇠로는 못 읽는다).
OMOK_URL = "https://tviswxsnhmsgwbujrlbk.supabase.co/functions/v1/omok"
OMOK_KEY = "sb_publishable_RYwAEsQlsiGhAgy_rAnOOA_4e6K24un"
OMOK_RT_URL = ("wss://tviswxsnhmsgwbujrlbk.supabase.co/realtime/v1/websocket?apikey=" + OMOK_KEY
               + "&vsn=1.0.0")
# 휴대폰 인증번호 받기(v1.31.1, otp.py) — 지점 공용 '인증문자' 시트(지점장 폰의 MacroDroid 가 쌓는다).
# 지점장 결정: 모든 직원 PC 의 기본값으로 고정하고, 다른 시트는 각자 설정에서 바꾼다.
# ⚠️ 저장소·exe 가 공개라 이 ID 도 공개다. 시트가 '링크가 있는 모든 사용자' 공유이면 누구나 열 수 있다는 것을
#    지점장께 알렸고, 그대로 두기로 하셨다(2026-11-09). 공유를 '제한됨'으로 바꾸면 직원 계정만 열린다.
OTP_DEF_SHEET_ID = "1krhRICtrYbDKtkLa7RC6RZ8IxrEUGm2ZhfbUtYl5_hw"
OTP_DEF_TAB = "시트1"
# 수입차 프로모션(v1.34) — 회사 프로모션 시트의 조건표 탭. 읽기만 한다. 볼 권한은 시트 공유(뷰어)로 정한다 —
# 주소만으로는 아무도 못 연다(비공개 시트). 설정 창에서 바꿀 수 있고, 비우면 이리로 돌아온다.
PROMO_DEF_SHEET_ID = "1W8maHjHzkyEf2QgAPi5agvHp08OLYRvMa-A9TPRl6-M"
PROMO_DEF_TAB = "수입차 프로모션"
# 지점 공유 캘린더(v1.32) — 지점 공용 구글 캘린더의 ID. 비어 있으면 각자 [설정] 에서 넣는다.
# (지점장이 캘린더 ID 를 정해 주면 여기에 넣어 모든 PC 의 기본값으로 한다)
DEF_BRANCH_CAL = ""

# 차종별 수당율 전용 스프레드시트 — **고정**.
# 수당율은 회사가 한 곳에서 관리하는 값이라, 각 PC 가 어떤 고객관리 시트를 쓰든
# 항상 이 파일 하나만 바라본다. (고객관리 시트에 두면 시트를 바꾼 PC 끼리
# 서로 다른 수당율을 쓰게 된다)
RATES_SHEET_ID = "1PSjqA7wvIBHusjYHFfD9cLKP-EbtdFrCkNqlZHz2jm0"

# 수당율을 고칠 수 있는 계정. 모두가 같은 값을 쓰는 회사 기준값이라,
# 직원이 실수로 바꾸지 못하도록 관리자 계정에서만 편집을 허용한다.
RATES_ADMINS = ("wodud1903@gmail.com",)

# 회사 공통 업무자료(자료검색 '회사 공통')를 고칠 수 있는 계정 — 수당율과 따로 둔다(v1.28.3).
# 업무자료만 맡길 사람을 더할 수 있게(수당율 편집 권한은 주지 않는다). 업무자료검색 프로그램의
# kbsearch/config.py KB_ADMINS 와 **같아야 한다**(검사가 대조한다).
# ⚠️ 여기에 더한 계정은 '수당연동용' 구글 시트에 편집자로 공유돼 있어야 시트로 올릴 수 있다.
KB_ADMINS = ("wodud1903@gmail.com", "qkrwlsgh7303@gmail.com")


# 지점장(v1.40) — 회원 목록 · 사용 제한 · 관리자 지정은 이 계정만. 서버 api/_members.js OWNER ·
# members.OWNER · 업무자료검색 config.OWNER_EMAIL 과 같아야 한다(검사가 대조한다).
OWNER_EMAIL = "wodud1903@gmail.com"

# 지점장이 회원 목록에서 '관리자로 지정' 한 계정(v1.40) — 서버에 묻거나 이 PC 에 적어 둔 답으로 켜는 동안 채운다.
# 관리자는 지점장과 같은 자료 수정 권한(수당율 · 회사 공통 업무자료 · 인증문자 정리)을 갖는다.
# ⚠️ 시트로 올리려면 그 계정이 '수당연동용' · 인증문자 시트에 편집자로 공유돼 있어야 한다(회원 목록 창이 안내한다).
_GRANTED: set = set()


def grant_admin(email: str, on: bool) -> None:
    e = (email or "").strip().lower()
    if not e:
        return
    if on:
        _GRANTED.add(e)
    else:
        _GRANTED.discard(e)


def is_owner(email: str) -> bool:
    return (email or "").strip().lower() == OWNER_EMAIL


def is_rates_admin(email: str) -> bool:
    e = (email or "").strip().lower()
    return e in RATES_ADMINS or e in _GRANTED


def is_kb_admin(email: str) -> bool:
    e = (email or "").strip().lower()
    return e in KB_ADMINS or e in _GRANTED

# 콜백 서버가 시도할 포트 범위 (델파이 원본과 동일)
REDIRECT_PORT_RANGE = range(49200, 49231)

# ---------------------------------------------------------------------------
# 색상 (델파이 TColor 값을 RGB 로 환산)
# ---------------------------------------------------------------------------
# --- 델파이 스킨 'Tablet Light' 톤 (밝은 청회색 계열) ---
COLOR_TOPBAR = "#DCE6F0"       # 상단바 (연한 청회색)
COLOR_TOPBAR_TEXT = "#2C3E50"  # 상단바 글자 (짙은 남회색)
COLOR_WINDOW_BG = "#F5F7FA"    # 전체 배경
COLOR_ACCENT = "#5B8FBF"       # 포인트(선택/포커스) 색
COLOR_SELECT_BG = "#CFE0F4"    # 표 선택 행 배경
COLOR_BORDER = "#C6D3E0"       # 테두리
COLOR_HEADER_BG = "#E4ECF4"    # 표 헤더 배경

COLOR_TODAY = "#FFC98A"        # 오늘 강조 (Tablet Light 톤에 맞춘 부드러운 주황)
COLOR_TOMORROW = "#FFF2A8"     # 내일 강조 (부드러운 노랑)

# 알람 팝업: 사이렌은 주목도를 위해 진한 색 유지, 조용한 안내는 밝은 톤
COLOR_ALARM_RED = "#E05A5A"    # 알람 사이렌 빨강
COLOR_ALARM_DARK = "#3A4656"   # 알람 사이렌 어두운 배경(남회색)
COLOR_ALARM_YELLOW = "#FFE27A"  # 알람 제목 노랑
COLOR_BRIEF_BG = "#EDF2F8"     # 조용한 브리핑 배경(밝은 청회색)
COLOR_BRIEF_TEXT = "#2C3E50"   # 브리핑 글자

DAY_NAMES = ["", "일", "월", "화", "수", "목", "금", "토"]  # 1=일 .. 7=토


def kdow(d) -> str:
    """한국어 요일 한 글자(일~토). strftime("%a") 는 윈도에서 'Sun' 처럼 영어로 나온다.

    DAY_NAMES 는 1=일 … 7=토 이고 isoweekday() 는 월=1 … 일=7 이라 %7+1 로 자리를 맞춘다.
    """
    return DAY_NAMES[d.isoweekday() % 7 + 1]

DEF_FOLLOW_MENT = (
    "%s 고객님, 안녕하세요.\n"
    "차량 출고 후 한 달이 지났는데 이용에 불편한 점은 없으신지요?\n"
    "필요하신 부분 있으시면 언제든 편하게 연락 주세요."
)


def atomic_write(path, text: str) -> None:
    """임시파일에 쓴 뒤 교체 — 도중에 죽어도 원본이 깨지지 않는다.

    예전엔 write_text 로 바로 덮어써서, 저장 중 강제종료/정전이 나면 파일이
    반쯤 잘린 채 남았다. 읽는 쪽은 예외를 삼키고 빈 목록을 돌려주므로
    다음 저장에서 그 빈 상태가 확정돼 할일이 통째로 사라졌다.
    """
    p = Path(path)
    # 임시 파일 이름은 저장마다 다르게(v1.64.3) — 두 스레드가 같은 파일을 동시에 저장해도 서로의
    # 임시 파일을 옮겨 버리지 않게.
    import threading
    tmp = p.with_name(f"{p.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        # 백신 · 원드라이브가 그 파일을 잠깐 붙잡고 있으면 바꾸기가 PermissionError — 몇 번 다시 해 본다
        for i in range(6):
            try:
                os.replace(tmp, p)      # 같은 볼륨이면 원자적으로 교체된다
                break
            except PermissionError:
                if i == 5:
                    raise
                import time as _t
                _t.sleep(0.05 * (i + 1))
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def base_dir() -> Path:
    """앱 최상위 폴더 (%APPDATA%\\Planner)."""
    base = os.environ.get("APPDATA") or str(Path.home())
    d = Path(base) / APP_ID
    d.mkdir(parents=True, exist_ok=True)
    return d


# 현재 로그인 계정(이메일) — 로그인 후 설정됨. 계정별로 데이터를 분리 저장한다.
_current_account: str = ""


def set_account(email: str) -> None:
    global _current_account
    _current_account = (email or "").strip().lower()


def current_account() -> str:
    return _current_account


# 지난번에 확인한 계정 — 켜자마자 그 계정 폴더를 연다(v1.26).
# 예전엔 켤 때마다 인터넷으로 계정을 확인한 뒤에야 폴더를 정해서, 확인이 늦으면 그동안
# 공용 폴더(대개 빈)를 보여 줬고, PC 를 켠 직후처럼 인터넷이 늦게 붙으면 하루 종일
# 공용 폴더로 지냈다. 이 기록은 **보여 주기·자동 불러오기에만** 쓴다 — 동기화(올리기)는
# 인터넷으로 계정을 다시 확인한 다음에만 한다(main_window._account_verified).
_LAST_ACCOUNT = "last_account.json"


def last_account() -> str:
    try:
        d = json.loads((base_dir() / _LAST_ACCOUNT).read_text(encoding="utf-8"))
        return str(d.get("email") or "").strip().lower()
    except Exception:
        return ""


def remember_account(email: str) -> None:
    email = (email or "").strip().lower()
    if not email or email == last_account():
        return
    try:
        atomic_write(base_dir() / _LAST_ACCOUNT, json.dumps({"email": email}, ensure_ascii=False))
    except OSError:
        pass


def forget_account() -> None:
    try:
        (base_dir() / _LAST_ACCOUNT).unlink()
    except OSError:
        pass


def _safe(email: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "._-@" else "_" for ch in email)


def data_dir() -> Path:
    """데이터 저장 폴더.

    로그인 계정이 있으면 계정별 하위 폴더(accounts/<email>)에 저장해
    한 PC에서 계정을 바꿔도 데이터가 섞이지 않게 한다.
    로그인 전이나 미연결이면 공용 폴더를 쓴다.
    """
    d = base_dir()
    if _current_account:
        d = d / "accounts" / _safe(_current_account)
    d.mkdir(parents=True, exist_ok=True)
    return d


def data_file(name: str) -> Path:
    return data_dir() / name


def account_file(email: str, name: str) -> Path:
    """그 계정 폴더의 파일 경로 — 지금 계정을 바꾸지 않고 본다(폴더를 만들지 않는다).

    켤 때 계정이 정해지기 전에 '지난번 계정' 의 테마를 미리 읽는 데 쓴다(app.py, v1.28).
    """
    email = (email or "").strip().lower()
    return (base_dir() / "accounts" / _safe(email) / name) if email else (base_dir() / name)


SCOPE_DRIVE_FILE = "https://www.googleapis.com/auth/drive.file"
