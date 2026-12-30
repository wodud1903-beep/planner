"""구글 스프레드시트 고객관리 리스트 연동 (읽기 + 쓰기).

대상: '고객관리리스트' 파일의 '미출고차량' 시트.

설계 원칙 — **함수 칸은 절대 건드리지 않는다.**
  시트에는 사용자가 손으로 적는 칸과 수식으로 자동 계산되는 칸이 섞여 있다.
  한 줄을 통째로 쓰면 수식이 값으로 덮여 망가지므로,
  이 모듈은 '직접기재' 열만 **칸 단위 range** 로 기록한다.

열 구성 (헤더 행은 실행 시 자동 탐지 — 위쪽 요약행 개수가 바뀌어도 안전):
  A 순번            (자동/수식)
  B 고객명/사업자    C 금융사      D 차종        E 차량가격
  F 금융수수료       G 대리점 수당
  H 합계            (자동/수식 — 시트에 '합계 수정금지' 명시)
  I 특판/대리점      J 계약일(발주) K 출고일      L 진행현황
  M 계약조건         N 내용        O 출고유형
  P 고객센터 번호    (자동/수식)
  Q 사고접수연락처   (자동/수식)
  R 고객안내멘트     (자동/수식)
  S 견적서/계약서    T 등록완료
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.parse
from dataclasses import dataclass, field

from . import config, net
from .google_client import GoogleAuth, GoogleError


# ---------------------------------------------------------------------------
# 구글 시트 읽기 한도(429) — v1.34
# ---------------------------------------------------------------------------
# 구글 시트는 계정마다 **1분에 읽기 60번**(쓰기도 60번)까지다. 이 PC 의 일정관리기(인증번호 4초마다 ·
# 고객 목록 · 저장 뒤 다시 읽기 · 프로모션 …)와 같은 계정의 다른 PC·폰 웹이 함께 쓴다. 넘으면 그 분이
# 지날 때까지 429 가 온다 — 예전엔 "시트 요청 실패 (HTTP 429) Quota exceeded …" 영어 창이 떴다.
# 이제: ① 429 면 조금 쉬었다 저절로 다시 묻는다(_Patient) ② 그래도 안 되면 '한도' 라고 알리고(QuotaError)
#      ③ 이 PC 의 다른 읽기(인증번호 등)는 1분 동안 쉬게 한다(quota_left).
QUOTA_COOL_SEC = 60
QUOTA_WAITS = (4, 10, 20)        # 429 뒤 쉬는 초 — 모두 34초. 분 단위 한도라 대개 두세 번째에 풀린다
_QUOTA_UNTIL = 0.0
_sleep = time.sleep              # 검사가 바꿔 끼운다


class QuotaError(GoogleError):
    """구글 시트 읽기·쓰기 한도(1분)를 넘었다 — 잠시 뒤 다시 하면 된다."""


QUOTA_MSG = ("구글 시트 사용 한도(계정마다 1분에 60번)를 잠깐 넘었습니다.\n"
             "1분쯤 뒤 저절로 다시 읽습니다 — 같은 계정의 다른 PC·폰에서 많이 쓰면 생길 수 있습니다.")


def note_quota(sec: float = QUOTA_COOL_SEC) -> None:
    """한도에 걸렸다 — 이 PC 의 시트 읽기를 잠깐 쉬게 한다."""
    global _QUOTA_UNTIL
    _QUOTA_UNTIL = max(_QUOTA_UNTIL, time.time() + sec)


def quota_left() -> float:
    """한도 때문에 더 쉬어야 하는 초(0 = 괜찮다)."""
    return max(0.0, _QUOTA_UNTIL - time.time())


class _Patient:
    """요청이 429(한도)면 조금 쉬었다 다시 묻는 연결. 다른 응답은 그대로 돌려준다.

    429 는 구글이 **받지 않은** 요청이라 쓰기도 다시 보내도 두 번 적히지 않는다.
    모든 시트 요청은 작업 스레드에서 나가므로 쉬는 동안 화면은 멈추지 않는다.
    """

    _METHODS = ("get", "post", "put", "patch", "delete", "request")

    def __init__(self, session):
        self._s = session

    def __getattr__(self, name):
        fn = getattr(self._s, name)
        if name not in self._METHODS:
            return fn

        def call(*a, **k):
            # 읽기 전용 시트(수입차 프로모션)로 가는 쓰기는 보내지 않는다(v1.34.2 — net.check_write)
            if name == "request":
                net.check_write(a[0] if a else k.get("method", ""), a[1] if len(a) > 1 else k.get("url", ""))
            else:
                net.check_write(name, a[0] if a else k.get("url", ""))
            r = None
            for wait in QUOTA_WAITS + (None,):
                r = fn(*a, **k)
                if getattr(r, "status_code", 0) != 429:
                    return r
                note_quota()
                if wait is None:
                    break
                _sleep(wait)
            return r
        return call


def _http():
    # ⚠️ net.http 를 **부를 때** 찾는다(검사가 net.http 를 바꿔 끼워도 따라가게 — otp._http 와 같은 이유)
    return _Patient(net.http())

# 열 인덱스(0=A) → (필드키, 화면표시 이름)
FIELDS: list[tuple[int, str, str]] = [
    (1, "customer", "고객명 / 사업자 / (실차주)"),
    (2, "finance", "금융사"),
    (3, "model", "차종"),
    (4, "price", "차량가격"),
    (5, "fee", "금융수수료"),
    (6, "incentive", "대리점 수당"),
    (8, "channel", "특판 / 대리점"),
    (9, "contract_date", "계약일(발주)"),
    (10, "deliver_date", "출고일"),
    (11, "status", "진행현황"),
    (12, "terms", "계약조건"),
    (13, "note", "내용"),
    (14, "kind", "출고유형"),
    (18, "doc", "견적서/계약서"),        # 셀 안 이미지(=IMAGE 수식)로 넣는다
]

# 수식(자동 계산) 열 — 절대 쓰지 않는다
# A 순번, H 합계, P 고객센터, Q 사고접수, R 안내멘트, T 등록완료
FORMULA_COLS = [0, 7, 15, 16, 17, 19]
FORMULA_NAMES = ["순번", "합계", "고객센터 번호", "사고접수연락처", "고객안내멘트", "등록완료"]

# 메모(내용) 칸 — 시트가 날짜 · 숫자 · 수식으로 바꾸지 않게 **적은 그대로** 저장한다(v1.64.4).
# 예전엔 '3-5' 가 3월 5일로, '+82 10…' · '=…' 가 수식으로 바뀌었다. 앞에 작은따옴표(')를 붙여 보내면
# 시트는 그 글을 글자 그대로 두고 작은따옴표는 보이지 않는다(한 번에 같이 쓰려고 RAW 대신 이 방법).
# ⚠️ web/js/sheets.js TEXT_KEYS 와 같아야 한다(검사가 대조).
TEXT_FIELDS = ["note"]


def as_text(v) -> str:
    """적은 그대로 저장할 글 — 비었으면 빈 칸, 아니면 앞에 작은따옴표."""
    v = "" if v is None else str(v)
    return "'" + v if v else ""


# 콤보박스로 제공할 필드 (기존 시트 값에서 후보를 뽑는다)
CHOICE_FIELDS = ["finance", "channel", "status", "kind"]

# 날짜 열 (시트 서식: 2026. 8. 14)
DATE_FIELDS = ["contract_date", "deliver_date"]

COL_CENTER = 15      # P 고객센터 번호 (읽기 전용, 시트가 금융사로 계산)
COL_ACCIDENT = 16    # Q 사고접수 연락처 (읽기 전용)
COL_MENT = 17        # R 고객안내멘트 (읽기 전용, 복사용)
COL_DOC = 18         # S 견적서/계약서 (이미지)

# 금액 열 — 화면에서는 1,000 단위로 보여주고 시트에는 숫자로 넣는다
MONEY_FIELDS = ["price", "fee", "incentive"]

LAST_COL = 19                           # T

# U 고객ID — 앱이 쓰는 숨김 열.
# 고객명·순번은 언제든 바뀌므로(이름 수정, 브라우저에서 행 삭제 시 순번 밀림)
# 메모/이력을 붙들어 둘 불변 키가 필요하다. 사람이 볼 값이 아니라 열을 숨겨 둔다.
COL_UID = 20
UID_HEADER = "고객ID(앱 전용 · 지우지 마세요)"

# V 서류 첨부 — 앱이 쓰는 숨김 열(v1.33). 견적서·등록증·계약확인서 등 여러 개.
#   {"uid": 고객ID, "files": [{id, name, mime, size}]} — 자료검색 첨부(G열)와 같은 모양.
#   파일 본체는 **내 구글 드라이브 '고객서류' 폴더**(링크 공개 안 함 — 이 계정만 본다).
#   uid 가 이 줄의 고객ID 와 다르면 쓰지 않는다 — 줄이 밀려 남의 서류가 붙지 않게.
COL_FILES = 21
FILES_HEADER = "서류 첨부(앱 전용 · 지우지 마세요)"

# 고객 추가는 한 번에 하나씩 (행 번호가 겹쳐 앞 고객이 덮어써지는 것을 막는다)
_APPEND_LOCK = threading.Lock()

# 상단 요약(발주 현황) 범위 — N1:O4 (라벨, 값)
SUMMARY_RANGE = "N1:O4"
_A1 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def col_letter(idx: int) -> str:
    """0=A, 1=B ... 25=Z, 26=AA"""
    s = ""
    n = idx
    while True:
        s = _A1[n % 26] + s
        n = n // 26 - 1
        if n < 0:
            break
    return s


def parse_sheet_id(url_or_id: str) -> str:
    """스프레드시트 URL 을 붙여넣어도 ID 만 뽑아낸다."""
    s = (url_or_id or "").strip()
    m = re.search(r"/spreadsheets/d/([a-zA-Z0-9-_]+)", s)
    return m.group(1) if m else s


def digits_only(s: str) -> str:
    """'₩57,035,000' → '57035000'.

    소수점과 음수를 제대로 다룬다.
      - '₩1,234.56'  → '1235'   (예전엔 점을 그냥 지워 123456, 즉 100배가 됐다)
      - '₩-1,000'    → '-1000'  (예전엔 부호가 앞에 없으면 잃어버렸다)
      - '(₩1,000)'   → '-1000'  (회계 표기의 괄호 = 음수)
    """
    t = (s or "").strip()
    if not t:
        return ""
    neg = False
    if t.startswith("(") and t.endswith(")"):
        neg, t = True, t[1:-1]
    # 맨 앞(통화 기호 뒤)의 '-' 만 음수다(v1.64.3). 예전엔 어디든 '-' 가 있으면 음수로 봐서
    # '5,700,000 (부가세-포함)' 이 -5,700,000 이 됐다.
    if re.match(r"^[\s₩￦$€¥]*[-−]", t) or t.endswith("-"):
        neg = True
    kept = "".join(ch for ch in t if ch.isdigit() or ch == ".")
    if not kept.strip("."):
        return ""
    try:
        n = int(round(float(kept)))
    except Exception:
        return ""
    if n == 0:
        return "0"
    return ("-" if neg else "") + str(n)


def fmt_money(s: str) -> str:
    """'57035000' → '57,035,000'. 숫자가 없으면 빈 문자열."""
    if (s or "").strip() == "-":
        return "-"        # 마이너스를 막 입력한 상태 — 지우면 음수를 못 적는다
    d = digits_only(s)
    if not d:
        return ""
    neg = d.startswith("-")
    n = d.lstrip("-")
    return ("-" if neg else "") + f"{int(n):,}"


def money_note(s: str) -> str:
    """금액 칸에 숫자 말고 **뜻이 있는 글**이 적혀 있으면 그 글('미정' · '5,700만' · '1.2억'), 아니면 "".

    이런 칸은 숫자로 읽으면 값이 달라진다('5,700만' → 5700, '1.2억' → 1). 고치기 창은 이 글을 숫자로
    바꿔 채우지 않고 '시트에 적힌 글' 로 보여 주기만 한다(v1.80 — 손대지 않으면 시트 그대로).
    """
    t = (s or "").strip()
    if not t:
        return ""
    if not any(ch.isdigit() for ch in t):
        return "" if t in ("-", "₩", "₩-", "₩ -") else t
    return t if re.search(r"\d\s*[십백천만억]", t) else ""


def same_value(key: str, a: str, b: str) -> bool:
    """시트의 두 값이 같은 뜻인가 — 금액의 콤마 · 통화 기호, 날짜의 적는 꼴, 줄바꿈 꼴은 다르다고 보지 않는다."""
    x = "\n".join(ln.rstrip() for ln in str(a or "").replace("\r\n", "\n").strip().split("\n"))
    y = "\n".join(ln.rstrip() for ln in str(b or "").replace("\r\n", "\n").strip().split("\n"))
    if x == y:
        return True
    if key in MONEY_FIELDS:
        return not money_note(x) and not money_note(y) and digits_only(x) == digits_only(y)
    if key in DATE_FIELDS:
        dx, dy = parse_date(x), parse_date(y)
        return dx is not None and dx == dy
    return False


def fmt_date(d) -> str:
    """시트 서식(2026. 8. 14)으로. None 이면 빈 문자열."""
    if d is None:
        return ""
    return f"{d.year}. {d.month}. {d.day}"


def parse_date(s: str):
    """'2026. 8. 14' / '2026-08-14' / '2026년 8월 14일' 등을 date 로. 못 읽으면 None.

    시트에 사람이 손으로 적은 값은 형식이 제각각이다. 못 읽는 형식을 '빈 값' 으로
    오해하면 저장할 때 날짜가 지워지므로(과거 실제 버그), 최대한 넓게 받아들인다.
    """
    from datetime import date as _date
    t = (s or "").strip()
    if not t:
        return None
    # '2026-08-14 0:00:00' · '2026-08-14 14:30' · '2026. 8. 14 오후 3:30:00' 처럼 시각이 붙은 경우 앞부분만 본다.
    # (v1.64.3 — 예전엔 0시만 떼어 내 10시 · 오후 시각이 붙으면 못 읽었고, 그 고객이 출고 · 만기 목록에서 빠졌다)
    t = t.split("T")[0].strip()
    t = re.sub(r"\s+(?:오전|오후|AM|PM|am|pm)?\s*\d{1,2}:\d{2}(?::\d{2})?\s*(?:AM|PM|am|pm)?$", "", t).strip()

    def _mk(y, mo, d):
        try:
            y = int(y)
            if y < 100:                    # '26. 8. 14' → 2026
                y += 2000
            return _date(y, int(mo), int(d))
        except Exception:
            return None

    # 2026. 8. 14 / 2026-08-14 / 2026.8.14 / 26. 8. 14
    m = re.match(r"^(\d{2,4})\s*[.\-/]\s*(\d{1,2})\s*[.\-/]\s*(\d{1,2})\s*\.?$", t)
    if m:
        return _mk(m.group(1), m.group(2), m.group(3))
    # 2026년 8월 14일
    m = re.match(r"^(\d{2,4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일?$", t)
    if m:
        return _mk(m.group(1), m.group(2), m.group(3))
    # 20260814
    m = re.match(r"^(\d{4})(\d{2})(\d{2})$", t)
    if m:
        return _mk(m.group(1), m.group(2), m.group(3))
    return None


@dataclass
class CustomerRow:
    """시트 한 줄. row 는 실제 시트 행 번호(1부터)."""
    row: int = 0
    seq: str = ""            # 순번 (자동)
    total: str = ""          # 합계 (자동)
    ment: str = ""           # R 고객안내멘트 (자동, 복사용)
    # P·Q 는 시트가 금융사에 맞춰 계산해 두는 연락처다. 읽기만 한다.
    center: str = ""         # P 고객센터 번호
    accident: str = ""       # Q 사고접수 연락처
    uid: str = ""            # U 고객ID (앱 전용 숨김 열 — 메모/이력을 붙들어 두는 키)
    files_cell: str = ""     # V 서류 첨부 글(앱 전용 숨김 열, v1.33) — files() 로 읽는다
    values: dict = field(default_factory=dict)   # 직접기재 필드키 → 값

    def files(self) -> list:
        """이 고객의 서류 첨부 [{id, name, mime, size}] — 고객ID 가 맞는 것만."""
        return files_from(self.files_cell, self.uid)

    def get(self, key: str) -> str:
        return self.values.get(key, "")


def _headers(auth: GoogleAuth) -> dict:
    return {"Authorization": "Bearer " + auth.valid_token()}


def _error_detail(r) -> tuple[str, str]:
    """구글 오류 응답에서 (사람이 읽는 메시지, reason 코드) 를 뽑는다."""
    msg, reason = "", ""
    try:
        j = r.json() or {}
        err = j.get("error", {})
        if isinstance(err, dict):
            msg = err.get("message", "") or ""
            reason = err.get("status", "") or ""
            for d in err.get("details", []) or []:
                if isinstance(d, dict) and d.get("reason"):
                    reason = d["reason"]
                    break
        elif isinstance(err, str):
            msg = err
            reason = j.get("error_description", "") or ""
    except Exception:
        pass
    if not msg:
        try:
            msg = (r.text or "")[:300]
        except Exception:
            msg = ""
    return msg, reason


def _check(r) -> None:
    if r.status_code in (200, 201):
        return
    txt = ""
    try:
        txt = r.text or ""
    except Exception:
        pass
    msg, reason = _error_detail(r)
    low = (msg + " " + reason + " " + txt).lower()

    # ① 클라우드 프로젝트에 Sheets API 가 꺼져 있음 — 재로그인으로는 절대 안 풀린다
    if "service_disabled" in low or "has not been used in project" in low:
        raise GoogleError(
            "구글 클라우드 프로젝트에서 'Google Sheets API' 가 켜져 있지 않습니다.\n"
            "아래 주소를 브라우저에 붙여넣고 [사용] 버튼을 누른 뒤,\n"
            "1~2분 기다렸다가 다시 [불러오기] 하세요.\n\n"
            f"{config.SHEETS_ENABLE_URL}\n\n"
            f"(구글 응답: {msg[:300]})")

    # ② 토큰에 스프레드시트 권한이 안 붙음 — 재로그인이 맞는 처방
    if ("access_token_scope_insufficient" in low or "insufficient" in low
            or "request had insufficient authentication scopes" in low):
        raise GoogleError(
            "로그인 토큰에 스프레드시트 권한이 없습니다.\n"
            "[설정] → [Google 로그아웃] 후 다시 [Google 로그인] 을 해주세요.\n"
            "(고객관리 시트 기능을 위해 스프레드시트 권한이 새로 추가되었습니다.)")

    if r.status_code == 401:
        raise GoogleError("구글 로그인이 만료되었습니다. [설정]에서 다시 로그인하세요.")

    if r.status_code == 429 or "quota exceeded" in low or "rate_limit_exceeded" in low:
        note_quota()
        raise QuotaError(QUOTA_MSG)

    if r.status_code == 403:
        # 구글 원문도 그대로 보여 준다. 가장 흔한 경우(이 계정에 그 시트의 권한이 없다 — 일반 직원이
        # 남의 시트 주소를 넣었거나 '보기' 로만 공유받았다)는 무엇을 하면 되는지도 적는다(v1.31.3).
        hint = ""
        if "permission" in low or "permission_denied" in low:
            hint = ("이 구글 계정에는 이 시트의 권한이 없습니다(또는 '보기' 만 됩니다).\n"
                    "시트 주인에게 '편집자' 로 공유해 달라고 하거나, [설정] 의 시트 주소가 내 시트가 맞는지 확인하세요.\n")
        raise GoogleError(
            "시트 접근이 거부되었습니다 (403).\n" + hint
            + f"구글 응답: {msg[:300]}")

    if r.status_code == 404:
        raise GoogleError("시트를 찾을 수 없습니다. 설정의 시트 주소/시트명을 확인하세요.")
    raise GoogleError(f"시트 요청 실패 (HTTP {r.status_code})\n{msg[:300]}")


def _rng(sheet_name: str, a1: str) -> str:
    """시트명에 공백·한글이 있어도 안전하게 A1 표기를 만든다."""
    return urllib.parse.quote(f"'{sheet_name}'!{a1}", safe="")


def read_rows(auth: GoogleAuth, sheet_id: str, sheet_name: str):
    """시트를 읽어 (헤더행번호, [CustomerRow]) 반환.

    속도 최적화:
      - 요청 1회(batchGet)로 목록 + 상단 요약을 한꺼번에 받는다.
      - 분량이 가장 큰 R열(고객안내멘트, 한 건당 20줄 가까이)은 **빼고** 받는다.
        멘트는 목록이 뜬 뒤 read_ments() 로 뒤이어 채운다.
    헤더 행은 A열 '순번' + B열에 '고객명' 이 들어간 행으로 자동 탐지한다.
    """
    url = config.SHEETS_BATCH_GET_URL.format(sheet_id=sheet_id)
    r = _http().get(url, headers=_headers(auth), timeout=30, params=[
        ("ranges", f"'{sheet_name}'!A1:Q"),
        ("ranges", f"'{sheet_name}'!S1:T"),
        ("valueRenderOption", "FORMATTED_VALUE"),
        ("dateTimeRenderOption", "FORMATTED_STRING"),
    ])
    _check(r)
    ranges = (r.json() or {}).get("valueRanges", [])
    left = (ranges[0].get("values", []) if len(ranges) > 0 else [])    # A~Q
    right = (ranges[1].get("values", []) if len(ranges) > 1 else [])   # S~T
    # 받은 그대로를 잠깐 들고 있는다 — 고객 목록 저장본(sheet_cache)이 가져간다
    with _RAW_LOCK:
        _LAST_RAW[(sheet_id, sheet_name)] = (left, right)
    return parse_rows(left, right, sheet_name)


_LAST_RAW: dict = {}
_RAW_LOCK = threading.Lock()


def take_raw(sheet_id: str, sheet_name: str):
    """read_rows 가 마지막으로 받은 (A~Q, S~T) 값 — 한 번 가져가면 비운다. 없으면 None."""
    with _RAW_LOCK:
        return _LAST_RAW.pop((sheet_id, sheet_name), None)


def parse_rows(left: list, right: list, sheet_name: str = ""):
    """받아 온 두 범위를 (헤더행번호, [CustomerRow], 요약) 으로 푼다.

    통신에서 떼어 낸 순수 계산이다. 이유가 둘 있다.
      · 모바일 웹앱이 같은 규칙을 JS 로 다시 쓰는데, 여기 답을 정답표로 뽑아
        두 쪽이 조용히 어긋나지 않게 못 박는다(tools/gen_vectors.py).
      · 헤더 탐지·빈 줄 판정 같은 까다로운 규칙을 시트 없이 시험할 수 있다.
    """
    # A~Q 와 S~T 를 한 줄로 합친다 (R 자리는 빈칸으로 채워 열 번호를 맞춘다)
    values = []
    for i in range(max(len(left), len(right))):
        a = list(left[i]) if i < len(left) else []
        b = list(right[i]) if i < len(right) else []
        a += [""] * (17 - len(a))      # A..Q = 17칸
        a.append("")                   # R 자리(멘트는 뒤에서 채움)
        b += [""] * (2 - len(b))       # S, T
        a += b
        values.append(a)

    header_idx = -1
    for i, row in enumerate(values[:30]):     # 위쪽 요약행은 몇 줄 안 된다
        a = (row[0] if len(row) > 0 else "").strip()
        b = (row[1] if len(row) > 1 else "").strip()
        if a.startswith("순번") and "고객명" in b:
            header_idx = i
            break
    if header_idx < 0:
        raise GoogleError(
            f"'{sheet_name}' 시트에서 헤더(순번/고객명…)를 찾지 못했습니다.\n"
            "설정에서 시트명이 맞는지 확인하세요.")

    out: list[CustomerRow] = []
    for i in range(header_idx + 1, len(values)):
        row = values[i]
        if not any((c or "").strip() for c in row):
            continue
        def cell(idx: int) -> str:
            return (row[idx] if len(row) > idx else "") or ""
        # P·Q 는 이미 받아 온 A~Q 안에 들어 있다 — 요청을 더 보내지 않는다
        cr = CustomerRow(row=i + 1, seq=cell(0).strip(), total=cell(7).strip(),
                         ment=cell(COL_MENT).rstrip(),
                         center=cell(COL_CENTER).strip(),
                         accident=cell(COL_ACCIDENT).strip())
        for ci, key, _label in FIELDS:
            cr.values[key] = cell(ci).strip()
        if not cr.get("customer"):
            # 고객명이 없으면 빈 줄로 본다.
            # (삭제한 행은 순번이 수식이라 A열이 남는데, 예전엔 '순번도 비어야'
            #  건너뛰어서 삭제할 때마다 빈 줄이 하나씩 쌓였다)
            continue
        out.append(cr)

    # 상단 요약(N1:O4)은 이미 받은 데이터에서 뽑는다 — 요청을 더 보내지 않는다
    summary = []
    for i in range(min(4, header_idx)):
        row = values[i] if i < len(values) else []
        label = (row[13] if len(row) > 13 else "").strip()
        value = (row[14] if len(row) > 14 else "").strip()
        if label:
            summary.append((label, value))
    return header_idx + 1, out, summary


def read_ments(auth: GoogleAuth, sheet_id: str, sheet_name: str) -> dict:
    """R열(고객안내멘트)만 따로 읽는다 → {행번호: 멘트}.

    목록을 먼저 띄운 뒤 뒤이어 부르는 용도(분량이 커서 첫 로딩을 느리게 만든다).
    """
    url = config.SHEETS_VALUES_URL.format(
        sheet_id=sheet_id, rng=_rng(sheet_name, "R1:R"))
    r = _http().get(url, headers=_headers(auth), timeout=30,
                     params={"valueRenderOption": "FORMATTED_VALUE"})
    _check(r)
    out = {}
    for i, row in enumerate((r.json() or {}).get("values", [])):
        v = (row[0] if row else "") or ""
        if v.strip():
            out[i + 1] = v.rstrip()
    return out


def new_uid() -> str:
    """새 고객ID."""
    import uuid
    return uuid.uuid4().hex[:16]


def read_uids(auth: GoogleAuth, sheet_id: str, sheet_name: str) -> dict:
    """U열(고객ID)을 읽는다 → {행번호: uid}.

    **목록 조회(batchGet)에 넣으면 안 된다.** 시트가 T열까지만 있으면 U 범위가
    문법적으로는 맞아도 격자 밖이라 400 이 나고, 그러면 요청에 묶인 고객 목록까지
    통째로 실패한다(실제로 그렇게 시트 전체가 안 열렸다).
    그래서 따로 읽는다. **U열이 정말 없을 때만** 빈 값이고, 못 읽었으면(한도 · 인터넷) 오류를 낸다(v1.80) —
    예전엔 둘을 똑같이 빈 값으로 봐서, 그 순간 연 고객에게 새 ID 를 발급해 메모 · 서류 · 이력이 끊겼다.
    """
    url = config.SHEETS_VALUES_URL.format(
        sheet_id=sheet_id, rng=_rng(sheet_name, f"{col_letter(COL_UID)}1:{col_letter(COL_UID)}"))
    r = _http().get(url, headers=_headers(auth), timeout=20)
    if r.status_code == 400 and not _has_col(auth, sheet_id, sheet_name, COL_UID):
        return {}                     # U열이 아직 없는 시트 — 조용히 넘어간다
    _check(r)
    out = {}
    for i, row in enumerate((r.json() or {}).get("values", [])):
        v = (row[0] if row else "") or ""
        if str(v).strip():
            out[i + 1] = str(v).strip()
    return out


def _has_col(auth: GoogleAuth, sheet_id: str, sheet_name: str, col: int) -> bool:
    """시트 격자에 그 열이 있나(0=A). 크기를 모르면 있다고 본다 — '없다' 고 잘못 보는 쪽이 위험하다."""
    cols = _sheet_props(auth, sheet_id, sheet_name)["cols"]
    return cols <= 0 or cols > col


def claim_uid(auth: GoogleAuth, sheet_id: str, sheet_name: str, header_row: int,
              row: int, name: str, new: str = "") -> tuple:
    """이 고객의 고객ID → (줄 번호, ID). 시트를 **지금 다시 읽어** 정말 비었을 때만 새로 적는다(v1.80).

    앱이 ID 를 모르는 까닭은 둘이다 — 아직 없거나(옛 고객), 아직 못 읽었거나. 뒤의 경우에 새로 적으면
    시트에 있던 ID 가 덮여 그 고객의 메모 · 서류 · 이력이 모두 끊긴다. 못 읽으면 오류로 멈춘다.
    """
    live = read_live(auth, sheet_id, sheet_name, row, name, "")
    if live["uid"]:
        return live["row"], live["uid"]
    if header_row:
        ensure_uid_column(auth, sheet_id, sheet_name, header_row)
    uid = new or new_uid()
    write_uid(auth, sheet_id, sheet_name, live["row"], uid)
    return live["row"], uid


def write_uid(auth: GoogleAuth, sheet_id: str, sheet_name: str,
              row: int, uid: str) -> None:
    """U열에 고객ID 를 적는다 (다른 칸은 건드리지 않는다)."""
    url = config.SHEETS_VALUES_URL.format(
        sheet_id=sheet_id, rng=_rng(sheet_name, f"{col_letter(COL_UID)}{row}"))
    r = _http().put(url, headers=_headers(auth), timeout=20,
                     params={"valueInputOption": "RAW"},
                     json={"values": [[uid]]})
    _check(r)


def _sheet_props(auth: GoogleAuth, sheet_id: str, sheet_name: str) -> dict:
    """시트(탭)의 gid 와 격자 크기."""
    url = config.SHEETS_BASE_URL.format(sheet_id=sheet_id)
    r = _http().get(url, headers=_headers(auth), timeout=30,
                     params={"fields": "sheets(properties(sheetId,title,gridProperties))"})
    _check(r)
    for sh in (r.json() or {}).get("sheets", []):
        p = sh.get("properties", {})
        if p.get("title") == sheet_name:
            g = p.get("gridProperties", {}) or {}
            return {"gid": int(p.get("sheetId", 0)),
                    "cols": int(g.get("columnCount", 0)),
                    "rows": int(g.get("rowCount", 0))}
    raise GoogleError(f"'{sheet_name}' 시트를 찾지 못했습니다.")


def _ensure_app_column(auth: GoogleAuth, sheet_id: str, sheet_name: str,
                       header_row: int, col: int, header: str) -> None:
    """앱 전용 숨김 열을 쓸 수 있게 준비한다 (열 확보 → 머리글 → 숨김).

    시트가 T열까지만 있으면 U·V 는 아예 존재하지 않아 읽기·쓰기 모두 400 이 난다.
    그럴 땐 먼저 열을 늘린다. 사람이 볼 값이 아니라 숨기지만, 열을 펼쳐 봤을 때
    무엇인지 알 수 있도록 머리글은 남긴다.
    """
    props = _sheet_props(auth, sheet_id, sheet_name)
    gid = props["gid"]
    if props["cols"] <= col:
        # 격자에 그 열이 없다 → 필요한 만큼 열을 추가한다
        rb = _http().post(config.SHEETS_BATCH_UPDATE_URL.format(sheet_id=sheet_id),
                          headers=_headers(auth), timeout=30, json={"requests": [{"appendDimension": {
                              "sheetId": gid, "dimension": "COLUMNS", "length": col + 1 - props["cols"]}}]})
        _check(rb)

    a1 = f"{col_letter(col)}{header_row}"
    url = config.SHEETS_VALUES_URL.format(sheet_id=sheet_id, rng=_rng(sheet_name, a1))
    r = _http().get(url, headers=_headers(auth), timeout=20)
    cur = ""
    if r.status_code == 200:
        vals = (r.json() or {}).get("values", [])
        cur = str(vals[0][0]) if (vals and vals[0]) else ""
    if cur.strip():
        return                                   # 이미 준비됨
    rp = _http().put(url, headers=_headers(auth), timeout=20,
                     params={"valueInputOption": "RAW"},
                     json={"values": [[header]]})
    _check(rp)
    # 열 숨기기
    rb = _http().post(
        config.SHEETS_BATCH_UPDATE_URL.format(sheet_id=sheet_id),
        headers=_headers(auth), timeout=30,
        json={"requests": [{"updateDimensionProperties": {
            "range": {"sheetId": gid, "dimension": "COLUMNS",
                      "startIndex": col, "endIndex": col + 1},
            "properties": {"hiddenByUser": True},
            "fields": "hiddenByUser",
        }}]})
    _check(rb)


def ensure_uid_column(auth: GoogleAuth, sheet_id: str, sheet_name: str,
                      header_row: int) -> None:
    """U열(고객ID)을 쓸 수 있게 준비한다."""
    _ensure_app_column(auth, sheet_id, sheet_name, header_row, COL_UID, UID_HEADER)


# ---------------------------------------------------------------------------
# 서류 첨부(V열, v1.33)
# ---------------------------------------------------------------------------
def clean_files(files) -> list:
    """첨부 목록을 저장 형식으로 — [{id, name, mime, size}]. 아직 안 올린 것(id 없음)은 뺀다."""
    out = []
    for f in files if isinstance(files, list) else []:
        if not isinstance(f, dict):
            continue
        fid, name = str(f.get("id") or "").strip(), str(f.get("name") or "").strip()
        if not fid or not name:
            continue
        try:
            size = max(0, int(f.get("size") or 0))
        except (TypeError, ValueError):
            size = 0
        out.append({"id": fid, "name": name, "mime": str(f.get("mime") or "").strip(), "size": size})
    return out


def files_cell(uid: str, files) -> str:
    """V열에 적을 글. 첨부가 없으면 "" (칸을 비운다)."""
    fl = clean_files(files)
    if not fl:
        return ""
    return json.dumps({"uid": str(uid or ""), "files": fl}, ensure_ascii=False, separators=(",", ":"))


def files_from(cell: str, uid: str = "") -> list:
    """V열 글 → 첨부 목록. 고객ID 가 서로 있는데 다르면 [] (줄이 밀려 남의 것이 붙지 않게)."""
    t = str(cell or "").strip()
    if not t:
        return []
    try:
        o = json.loads(t)
    except Exception:
        return []
    if not isinstance(o, dict):
        return []
    owner = str(o.get("uid") or "").strip()
    if owner and str(uid or "").strip() and owner != str(uid).strip():
        return []
    return clean_files(o.get("files"))


def read_files(auth: GoogleAuth, sheet_id: str, sheet_name: str) -> dict:
    """V열(서류 첨부)을 읽는다 → {행번호: 글}. V열이 아직 없는 시트면 {}, 못 읽었으면 오류(v1.80)."""
    c = col_letter(COL_FILES)
    url = config.SHEETS_VALUES_URL.format(sheet_id=sheet_id, rng=_rng(sheet_name, f"{c}1:{c}"))
    r = _http().get(url, headers=_headers(auth), timeout=20)
    if r.status_code == 400 and not _has_col(auth, sheet_id, sheet_name, COL_FILES):
        return {}
    _check(r)
    out = {}
    for i, row in enumerate((r.json() or {}).get("values", [])):
        v = (row[0] if row else "") or ""
        if str(v).strip().startswith("{"):
            out[i + 1] = str(v).strip()
    return out


def merge_files(now, base, mine) -> list:
    """시트의 지금 목록(now) + 창을 열 때 목록(base) + 내가 고친 목록(mine) → 적을 목록(v1.80).

    내가 넣고 뺀 것만 반영한다. 창을 열 때 아직 도착하지 않았던 서류(base 에 없는 것)나 그 사이 다른 PC 가
    넣은 서류는 남긴다 — 예전엔 내 목록으로 통째로 덮어, 기존 서류가 앱에서 사라졌다.
    """
    now, base, mine = clean_files(now), clean_files(base), clean_files(mine)
    now_ids, base_ids, mine_ids = ({f["id"] for f in x} for x in (now, base, mine))
    out = [f for f in mine if f["id"] in now_ids or f["id"] not in base_ids]     # 다른 곳에서 뺀 것은 뺀 채로
    out += [f for f in now if f["id"] not in base_ids and f["id"] not in mine_ids]
    return out


def write_files(auth: GoogleAuth, sheet_id: str, sheet_name: str, row: int,
                uid: str, files, header_row: int = 0, base=None) -> list:
    """V열에 서류 목록을 적고, 적은 목록을 돌려준다. 고객ID 를 주면 그 줄의 U열이 같은지 먼저 확인한다.

    base(창을 열 때의 목록)를 주면 쓰기 직전에 그 칸을 다시 읽어 **합친다**(merge_files).
    """
    if header_row:
        _ensure_app_column(auth, sheet_id, sheet_name, header_row, COL_FILES, FILES_HEADER)
    if uid:
        url = config.SHEETS_VALUES_URL.format(
            sheet_id=sheet_id, rng=_rng(sheet_name, f"{col_letter(COL_UID)}{row}"))
        r = _http().get(url, headers=_headers(auth), timeout=20)
        if r.status_code == 200:
            vals = (r.json() or {}).get("values", [])
            cur = str(vals[0][0]).strip() if (vals and vals[0]) else ""
            if cur and cur != uid:
                raise GoogleError("서류를 적으려던 줄에 다른 고객이 있습니다(시트가 바뀌었습니다).\n"
                                  "[불러오기] 한 뒤 다시 해 주세요.")
    url = config.SHEETS_VALUES_URL.format(
        sheet_id=sheet_id, rng=_rng(sheet_name, f"{col_letter(COL_FILES)}{row}"))
    files = clean_files(files)
    if base is not None:
        r = _http().get(url, headers=_headers(auth), timeout=20)
        _check(r)                         # 못 읽었으면 덮지 않는다
        vals = (r.json() or {}).get("values", [])
        files = merge_files(files_from(str(vals[0][0]) if (vals and vals[0]) else "", uid), base, files)
    r = _http().put(url, headers=_headers(auth), timeout=20,
                    params={"valueInputOption": "RAW"},
                    json={"values": [[files_cell(uid, files)]]})
    _check(r)
    return files


def doc_file_id(cell: str) -> str:
    """S열(=IMAGE("…uc?export=view&id=…")) → 드라이브 파일 id. 없으면 ""."""
    m = re.search(r"[?&]id=([\w-]+)", doc_url(cell) or "")
    return m.group(1) if m else ""


def read_docs(auth: GoogleAuth, sheet_id: str, sheet_name: str) -> dict:
    """S열(견적서/계약서)을 **수식 그대로** 읽는다 → {행번호: '=IMAGE(...)'}.

    셀 안 그림은 =IMAGE() 수식이라 표시값(FORMATTED_VALUE)이 빈 문자열이다.
    그래서 목록을 읽을 때는 '이미지가 없다' 와 구분되지 않았고, 고객을 수정해
    저장하면 S열이 빈 값으로 덮여 그림이 사라졌다(과거 실제 버그).
    여기서 수식을 따로 읽어 '이미 등록된 이미지가 있음' 을 알 수 있게 한다.
    """
    url = config.SHEETS_VALUES_URL.format(
        sheet_id=sheet_id, rng=_rng(sheet_name, "S1:S"))
    r = _http().get(url, headers=_headers(auth), timeout=30,
                     params={"valueRenderOption": "FORMULA"})
    _check(r)
    out = {}
    for i, row in enumerate((r.json() or {}).get("values", [])):
        v = (row[0] if row else "") or ""
        if str(v).strip():
            out[i + 1] = str(v).strip()
    return out


def read_extras(auth: GoogleAuth, sheet_id: str, sheet_name: str) -> tuple:
    """S열 수식(견적서 그림) · U열 고객ID · V열 서류 첨부를 **한 번에** 읽는다 → (docs, uids, files).

    v1.34: 예전엔 셋을 따로 읽어 고객 목록 한 번에 읽기 요청이 7~8번이었다(시트 한도 1분 60번을 빨리 먹었다).
    셋 다 '수식 그대로'(FORMULA)로 읽어도 되는 칸이라 한 요청에 묶는다. 시트가 U·V 열까지 없으면
    격자 밖이라 통째로 400 이 난다 — 그때만 예전처럼 하나씩(없는 열은 빈 값).
    """
    u, v = col_letter(COL_UID), col_letter(COL_FILES)
    r = _http().get(config.SHEETS_BATCH_GET_URL.format(sheet_id=sheet_id), headers=_headers(auth), timeout=30,
                    params=[("ranges", f"'{sheet_name}'!S1:S"), ("ranges", f"'{sheet_name}'!{u}1:{u}"),
                            ("ranges", f"'{sheet_name}'!{v}1:{v}"), ("valueRenderOption", "FORMULA")])
    if r.status_code == 400:
        try:
            docs = read_docs(auth, sheet_id, sheet_name)
        except QuotaError:
            raise
        except Exception:
            docs = {}
        return docs, read_uids(auth, sheet_id, sheet_name), read_files(auth, sheet_id, sheet_name)
    _check(r)
    vrs = (r.json() or {}).get("valueRanges", []) or []

    def col(i, keep):
        out = {}
        rows = (vrs[i].get("values", []) if i < len(vrs) else []) or []
        for n, row in enumerate(rows):
            x = str((row[0] if row else "") or "").strip()
            if x and keep(x):
                out[n + 1] = x
        return out
    return (col(0, lambda x: True), col(1, lambda x: True), col(2, lambda x: x.startswith("{")))


SEQ_AUTO = "\x00auto"        # append_row 에 주면 쓰기 직전에 순번을 정한다(v1.64.4)


def next_seq(auth: GoogleAuth, sheet_id: str, sheet_name: str,
             last_row: int, rows: list, header_row: int = 0) -> str:
    """새 행에 넣을 순번. A열이 수식이면 "" (건드리지 않고 수식에 맡긴다).

    A열이 그냥 숫자면 **시트 A열 전체의** 최대값 + 1 을 돌려준다(v1.64.4 — 예전엔 불러올 때의 목록만
    봐서, 폰 · 다른 PC 가 그사이 고객을 넣었으면 순번이 겹쳤다). 못 읽으면 rows 로 센다.

    고객이 아직 없는 새 시트(last_row 가 머리글 줄)면 새 줄의 A 를 본다 — 수식이 미리 걸려
    있으면 "", 아니면 "1"(v1.28.4 — 예전엔 머리글 '순번' 을 보고 비워 둬 순번이 영영 안 붙었다).
    """
    empty = bool(header_row) and last_row <= header_row
    probe = last_row + 1 if empty else last_row
    col: list = []
    got = False
    try:
        url = config.SHEETS_VALUES_URL.format(sheet_id=sheet_id, rng=_rng(sheet_name, "A1:A"))
        r = _http().get(url, headers=_headers(auth), timeout=20,
                        params={"valueRenderOption": "FORMULA"})
        if r.status_code == 200:
            col = [str(v[0]) if v else "" for v in ((r.json() or {}).get("values", []) or [])]
            got = True
    except Exception:
        pass
    prev = col[probe - 1] if 0 < probe <= len(col) else ""
    if prev.strip().startswith("="):
        return ""            # 수식이 알아서 계산한다
    if empty:
        return "1"
    mx = 0
    for v in col[header_row:] if got else []:
        if v.strip().isdigit():
            mx = max(mx, int(v.strip()))
    for cr in rows or []:
        s2 = (cr.seq or "").strip()
        if s2.isdigit():
            mx = max(mx, int(s2))
    return str(mx + 1) if mx else ""


def contract_months(terms: str) -> int | None:
    """계약조건 텍스트에서 계약기간(개월)을 뽑는다.

    '60개월 / 2만km / 무보증' → 60.  시트에 계약기간 열이 따로 없어서
    자유 입력인 계약조건에서 읽어낸다. 표기가 없으면 None (그 고객은 만기 계산에서 제외).
    """
    t = (terms or "").strip()
    if not t:
        return None
    m = re.search(r"(\d{1,3})\s*개\s*월", t)
    if not m:
        return None
    try:
        n = int(m.group(1))
    except Exception:
        return None
    return n if 1 <= n <= 120 else None


def expiry_date(row: CustomerRow):
    """계약 만기일. 계산할 수 없으면 None.

    리스 개시는 보통 출고 시점이라 **출고일 + 계약기간**으로 본다.
    아직 출고 전이면 계약일로 잠정 계산한다.
    """
    n = contract_months(row.get("terms"))
    if not n:
        return None
    base = parse_date(row.get("deliver_date")) or parse_date(row.get("contract_date"))
    if base is None:
        return None
    from .followup import add_months      # 말일 보정이 이미 검증돼 있어 재사용
    return add_months(base, n)


def parse_terms_presets(text: str) -> dict:
    """설정에서 직접 적은 계약조건 목록을 읽는다.

    한 줄에 하나씩 `금융사 | 계약조건` 형식. 금융사를 안 적으면 모든 금융사에
    공통으로 보여줄 조건(``*``)으로 본다.
    """
    out: dict = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "|" in line:
            fin, terms = line.split("|", 1)
        else:
            fin, terms = "*", line
        fin, terms = fin.strip() or "*", terms.strip()
        if not terms:
            continue
        out.setdefault(fin, [])
        if terms not in out[fin]:
            out[fin].append(terms)
    return out


def format_terms_presets(presets: dict) -> str:
    """저장된 목록을 설정 화면에 보여줄 텍스트로."""
    lines = []
    for fin in sorted(presets or {}):
        for t in presets[fin]:
            lines.append(f"{fin} | {t}")
    return "\n".join(lines)


def merge_terms(presets: dict, from_sheet: dict) -> dict:
    """직접 적은 목록을 앞에, 시트에서 뽑은 목록을 뒤에 붙인다.

    직접 적은 것이 우선이지만, 그동안 실제로 써 온 조건도 계속 쓸 수 있게 남긴다.
    ``*`` 로 적은 공통 조건은 모든 금융사에 붙는다.
    """
    common = list((presets or {}).get("*", []))
    fins = set(presets or {}) | set(from_sheet or {})
    fins.discard("*")
    out = {}
    for fin in fins:
        seen, items = set(), []
        for t in list((presets or {}).get(fin, [])) + common + list((from_sheet or {}).get(fin, [])):
            if t and t not in seen:
                seen.add(t)
                items.append(t)
        if items:
            out[fin] = items
    return out


def all_terms(presets: dict, from_sheet: dict | None = None) -> list:
    """계약조건을 금융사 구분 없이 **한 줄로** 모은다.

    고객 등록 창이 쓰는 목록이다. 금융사별로 갈라 두면 금융사를 고르기 전에는
    목록이 비어 있고, 같은 조건을 여러 금융사에 쓰는데도 금융사마다 또 적어
    둬야 보였다.

    차례: 설정에 직접 적은 것(공통 ``*`` 먼저) → 시트에서 실제로 써 온 것.
    """
    seen, out = set(), []

    def take(items):
        for t in items or []:
            t = str(t or "").strip()
            if t and t not in seen:
                seen.add(t)
                out.append(t)

    presets = presets or {}
    take(presets.get("*", []))
    for fin in sorted(k for k in presets if k != "*"):
        take(presets[fin])
    for fin in sorted(from_sheet or {}):
        take((from_sheet or {})[fin])
    return out


def terms_by_finance(rows: list[CustomerRow]) -> dict:
    """금융사 → 그 금융사로 쓴 계약조건 목록(자주 쓴 순).

    실제 입력해 온 값에서 뽑으므로 조건을 코드에 박아 둘 필요가 없다.
    """
    bucket: dict = {}
    for r in rows or []:
        fin = r.get("finance").strip()
        t = r.get("terms").strip()
        if not fin or not t:
            continue
        bucket.setdefault(fin, {})
        bucket[fin][t] = bucket[fin].get(t, 0) + 1
    return {fin: [t for t, _n in sorted(d.items(), key=lambda kv: -kv[1])]
            for fin, d in bucket.items()}


def month_stats(rows: list[CustomerRow], today) -> dict:
    """이번달/지난달 출고 실적 집계 (출고일 기준).

    진행현황이 '취소' 인 건은 제외한다 — 출고일이 적혀 있어도 실제 실적이 아니라서
    포함하면 건수와 수수료가 부풀고 지난달 대비 증감까지 어긋난다.
    """
    def ym(d):
        return (d.year, d.month)

    cur = ym(today)
    prev_month = today.month - 1 or 12
    prev_year = today.year - (1 if today.month == 1 else 0)
    prev = (prev_year, prev_month)

    res = {"cur_cnt": 0, "cur_fee": 0, "prev_cnt": 0, "prev_fee": 0, "by_finance": {}}
    for r in rows or []:
        if r.get("status").strip() == "취소":
            continue
        d = parse_date(r.get("deliver_date"))
        if d is None:
            continue
        fee = 0
        try:
            fee = int(digits_only(r.total) or 0)
        except Exception:
            fee = 0
        if ym(d) == cur:
            res["cur_cnt"] += 1
            res["cur_fee"] += fee
            fin = r.get("finance").strip() or "기타"
            res["by_finance"][fin] = res["by_finance"].get(fin, 0) + 1
        elif ym(d) == prev:
            res["prev_cnt"] += 1
            res["prev_fee"] += fee
    return res


# ---------------------------------------------------------------------------
# 시트의 드롭다운(데이터 확인) — 새로 만든 시트라 고객이 아직 없어도 금융사 등을 고를 수 있게(v1.28.4)
#
# 예전엔 후보를 **이미 적힌 고객 값**에서만 뽑아(choices), 고객이 없는 새 시트에서는 금융사
# 드롭다운이 비었다. 이제 시트 칸에 걸린 드롭다운 목록(직접 적은 목록 / 다른 범위를 가리키는
# 목록 둘 다)을 읽어 후보에 더한다.
# ---------------------------------------------------------------------------
DROPDOWN_ROWS = 300          # 머리글 아래 몇 줄의 드롭다운을 볼지(새 시트도 보통 미리 걸어 둔다)
FINANCE_FALLBACK = "='고객센터'!$A$3:$A$60"   # 기존 시트의 금융사 드롭다운이 가리키는 곳


def dropdown_rules(grid: dict) -> list:
    """GridData 한 덩어리 → 그 안의 드롭다운 규칙들 [("list", [값…]) | ("range", "=목록!A2:A")].

    통신에서 떼어 낸 순수 계산(검사용). 같은 규칙은 한 번만.
    """
    out, seen = [], set()
    for rd in (grid or {}).get("rowData", []) or []:
        for v in (rd or {}).get("values", []) or []:
            dv = (v or {}).get("dataValidation") or {}
            cond = dv.get("condition") or {}
            typ = cond.get("type", "")
            vals = [str((x or {}).get("userEnteredValue", "")).strip() for x in cond.get("values", []) or []]
            vals = [x for x in vals if x]
            if typ == "ONE_OF_LIST" and vals:
                key = ("list", tuple(vals))
            elif typ == "ONE_OF_RANGE" and vals:
                key = ("range", vals[0])
            else:
                continue
            if key not in seen:
                seen.add(key)
                out.append((key[0], list(key[1]) if key[0] == "list" else key[1]))
    return out


def _range_a1(ref: str, sheet_name: str) -> str:
    """'=목록!$A$2:$A' · '=$Z$2:$Z$40' → API 범위 글자. 시트 이름이 없으면 그 탭."""
    r = (ref or "").strip().lstrip("=").replace("$", "")
    if "!" not in r:
        r = f"'{sheet_name}'!{r}"
    return r


def read_dropdowns(auth: GoogleAuth, sheet_id: str, sheet_name: str, header_row: int) -> dict:
    """고르는 칸(금융사·특판/대리점·진행현황·출고유형)에 걸린 드롭다운 목록 → {key: [값…]}.

    읽지 못하면 GoogleError — 부르는 쪽은 그냥 넘어간다(후보가 시트 값만큼만 나올 뿐).
    """
    if header_row <= 0:
        return {}
    cols = {key: ci for ci, key, _l in FIELDS if key in CHOICE_FIELDS}
    first, last = header_row + 1, header_row + DROPDOWN_ROWS
    keys = list(cols)
    params = [("ranges", f"'{sheet_name}'!{col_letter(cols[k])}{first}:{col_letter(cols[k])}{last}") for k in keys]
    params.append(("fields", "sheets(data(rowData(values(dataValidation))))"))
    url = config.SHEETS_BASE_URL.format(sheet_id=sheet_id)
    r = _http().get(url, headers=_headers(auth), timeout=30, params=params)
    _check(r)
    sheets_ = (r.json() or {}).get("sheets", []) or []
    grids = (sheets_[0].get("data", []) if sheets_ else []) or []
    rules = {k: dropdown_rules(grids[i] if i < len(grids) else {}) for i, k in enumerate(keys)}
    # 고객 줄이 아직 없는 새 시트는 드롭다운이 걸린 칸이 없을 수 있다 — 금융사는 기존 시트가
    # 가리키는 '고객센터' 탭 목록(='고객센터'!$A$3:$A$30)을 대신 본다(탭이 없으면 그냥 넘어간다)
    if not rules.get("finance"):
        rules["finance"] = [("range", FINANCE_FALLBACK)]
    # 다른 범위를 가리키는 목록은 한 번에 읽는다
    refs = sorted({ref for rs in rules.values() for kind, ref in rs if kind == "range"})
    ref_vals: dict = {}
    if refs:
        r2 = _http().get(config.SHEETS_BATCH_GET_URL.format(sheet_id=sheet_id), headers=_headers(auth),
                         timeout=30, params=[("ranges", _range_a1(x, sheet_name)) for x in refs]
                         + [("valueRenderOption", "FORMATTED_VALUE")])
        if r2.status_code == 200:
            for ref, vr in zip(refs, (r2.json() or {}).get("valueRanges", []) or []):
                ref_vals[ref] = [str(c).strip() for row in vr.get("values", []) or [] for c in row if str(c).strip()]
        elif len(refs) > 1:
            # 하나라도 없는 탭이면 통째로 400 — 하나씩 다시(없는 것만 빠진다)
            for ref in refs:
                r3 = _http().get(config.SHEETS_BATCH_GET_URL.format(sheet_id=sheet_id), headers=_headers(auth),
                                 timeout=20, params=[("ranges", _range_a1(ref, sheet_name)),
                                                     ("valueRenderOption", "FORMATTED_VALUE")])
                if r3.status_code == 200:
                    vrs = (r3.json() or {}).get("valueRanges", []) or [{}]
                    ref_vals[ref] = [str(c).strip() for row in vrs[0].get("values", []) or []
                                     for c in row if str(c).strip()]
    out = {}
    for k, rs in rules.items():
        got: list = []
        for kind, val in rs:
            for x in (val if kind == "list" else ref_vals.get(val, [])):
                if x not in got:
                    got.append(x)
        if got:
            out[k] = got
    return out


def merge_choices(used: dict, drops: dict) -> dict:
    """시트 값에서 뽑은 후보(자주 쓴 순) 뒤에 드롭다운에만 있는 값을 드롭다운 차례대로 붙인다."""
    out = {k: list(v) for k, v in (used or {}).items()}
    for k, vals in (drops or {}).items():
        cur = out.setdefault(k, [])
        for x in vals:
            if x not in cur:
                cur.append(x)
    return out


def choices(rows: list[CustomerRow]) -> dict:
    """기존 데이터에서 콤보박스 후보를 모은다(하드코딩하지 않기 위해)."""
    res: dict = {}
    for key in CHOICE_FIELDS:
        seen: list[str] = []
        for r in rows:
            v = r.get(key).strip()
            if v and v not in seen:
                seen.append(v)
        # 자주 쓰는 값이 위로 오도록 빈도순 정렬
        seen.sort(key=lambda v: -sum(1 for r in rows if r.get(key).strip() == v))
        res[key] = seen
    return res


def _write_cells(auth: GoogleAuth, sheet_id: str, sheet_name: str,
                 row: int, values: dict, extra: dict | None = None) -> None:
    """직접기재 열만 **칸 단위**로 기록 → 수식 칸은 손대지 않는다.

    extra: {열인덱스: 값} — 순번처럼 앱이 직접 계산해 넣는 칸.
    """
    data = []
    for ci, val in (extra or {}).items():
        data.append({"range": f"'{sheet_name}'!{col_letter(ci)}{row}",
                     "values": [[val]]})
    for ci, key, _label in FIELDS:
        if key not in values:
            continue
        val = values.get(key, "")
        if key in MONEY_FIELDS:
            # 콤마를 떼고 숫자로 보내야 시트의 통화 서식이 그대로 적용된다
            val = digits_only(val)
        elif key in TEXT_FIELDS:
            val = as_text(val)               # 적은 그대로(날짜 · 수식으로 바뀌지 않게)
        a1 = f"'{sheet_name}'!{col_letter(ci)}{row}"
        data.append({"range": a1, "values": [[val]]})
    if not data:
        return
    url = config.SHEETS_BATCH_UPDATE_VALUES_URL.format(sheet_id=sheet_id)
    r = _http().post(url, headers=_headers(auth), timeout=30,
                      json={"valueInputOption": "USER_ENTERED", "data": data})
    _check(r)


def _copy_row_style(auth: GoogleAuth, sheet_id: str, gid: int,
                    src_row: int, dst_row: int) -> None:
    """직전 행의 서식·드롭다운·조건부서식·수식을 새 행으로 복사.

    값만 써 넣으면 새 행에는 **드롭다운(데이터 확인)과 색상 규칙이 없어서**
    '대리점' 을 넣어도 시트에서 색이 안 입혀진다. 통화 서식도 마찬가지다.
    그래서 값을 쓰기 전에 직전 행의 '겉모습'을 통째로 물려받게 한다.

      - PASTE_FORMAT                : 글꼴/색/통화 서식
      - PASTE_DATA_VALIDATION       : 드롭다운 목록(색상 칩 포함)
      - PASTE_CONDITIONAL_FORMATTING: 조건부 색상 규칙
      - PASTE_FORMULA (수식 열만)    : 순번/합계/안내멘트/등록완료 등

    실패해도 값 입력은 계속 진행한다.
    """
    def rng(c0: int, c1: int, row: int):
        return {"sheetId": gid, "startRowIndex": row - 1, "endRowIndex": row,
                "startColumnIndex": c0, "endColumnIndex": c1}

    reqs = []
    # 1) 행 전체의 겉모습(서식/드롭다운/조건부서식)
    for ptype in ("PASTE_FORMAT", "PASTE_DATA_VALIDATION", "PASTE_CONDITIONAL_FORMATTING"):
        reqs.append({"copyPaste": {
            "source": rng(0, LAST_COL + 1, src_row),
            "destination": rng(0, LAST_COL + 1, dst_row),
            "pasteType": ptype,
        }})
    # 2) 수식은 수식 열에만 (값 열에 수식이 들어가면 안 된다)
    for ci in FORMULA_COLS:
        reqs.append({"copyPaste": {
            "source": rng(ci, ci + 1, src_row),
            "destination": rng(ci, ci + 1, dst_row),
            "pasteType": "PASTE_FORMULA",
        }})
    url = config.SHEETS_BATCH_UPDATE_URL.format(sheet_id=sheet_id)
    r = _http().post(url, headers=_headers(auth), timeout=30, json={"requests": reqs})
    _check(r)


class RowMoved(GoogleError):
    """고친·지울 고객이 그 줄에 없다 — 시트가 그 사이 바뀌었다."""


MOVED_MSG = ("시트가 그 사이 바뀌어 이 고객의 줄을 확실히 찾지 못했습니다.\n"
             "[불러오기] 로 목록을 새로 받은 뒤 다시 해 주세요.\n"
             "(엉뚱한 고객을 고치지 않도록 이번에는 저장하지 않았습니다)")


def _read_col(auth: GoogleAuth, sheet_id: str, sheet_name: str, ci: int) -> list:
    """한 열 전체 → [1행 값, 2행 값, …] (빈 칸은 "")."""
    c = col_letter(ci)
    url = config.SHEETS_VALUES_URL.format(
        sheet_id=sheet_id, rng=_rng(sheet_name, f"{c}1:{c}"))
    r = _http().get(url, headers=_headers(auth), timeout=20,
                     params={"valueRenderOption": "FORMATTED_VALUE"})
    _check(r)
    return [str((row[0] if row else "") or "").strip()
            for row in (r.json() or {}).get("values", [])]


def _at(col: list, row: int) -> str:
    return col[row - 1] if 0 < row <= len(col) else ""


def locate_row(auth: GoogleAuth, sheet_id: str, sheet_name: str,
               row: int, name: str, uid: str = "") -> int:
    """고치거나 지우기 **직전에** 그 고객이 아직 그 줄에 있는지 확인한다.

    앱은 불러올 때의 줄 번호를 들고 있다. 그 사이 시트를 정렬하거나, 폰·다른 PC
    에서 고객을 넣고 빼면 그 줄에는 **다른 고객**이 있다. 확인 없이 쓰면 엉뚱한
    고객이 고쳐지거나 지워진다.

    고객ID(U열)가 있으면 그것으로, 없으면 고객명(B열)으로 찾는다. 줄이 옮겨졌으면
    새 줄 번호를 돌려주고, 못 찾거나 같은 이름이 여럿이면 RowMoved 로 멈춘다.
    """
    name = (name or "").strip()
    uid = (uid or "").strip()
    uids: list = []
    if uid:
        try:
            uids = _read_col(auth, sheet_id, sheet_name, COL_UID)
        except GoogleError:
            uids = []                   # U열이 아직 없는 시트 — 이름으로 본다
        if _at(uids, row) == uid:
            return row
        hits = [i + 1 for i, v in enumerate(uids) if v == uid]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            raise RowMoved(MOVED_MSG)
    if not name:
        raise RowMoved(MOVED_MSG)

    def other_customer(r: int) -> bool:
        # 이름이 같아도 **다른 고객ID** 가 적힌 줄은 동명이인이다
        return bool(uid) and bool(_at(uids, r)) and _at(uids, r) != uid

    names = _read_col(auth, sheet_id, sheet_name, 1)       # B 고객명
    if _at(names, row) == name and not other_customer(row):
        return row
    hits = [i + 1 for i, v in enumerate(names) if v == name and not other_customer(i + 1)]
    if len(hits) == 1:
        return hits[0]
    raise RowMoved(MOVED_MSG)


def read_live(auth: GoogleAuth, sheet_id: str, sheet_name: str,
              row: int, name: str, uid: str = "") -> dict:
    """이 고객의 줄을 **지금** 다시 읽는다 → {"row", "values", "uid", "files_cell"} (v1.80).

    앱이 들고 있는 목록은 켤 때 · [불러오기] · 저장 직후에만 새로 읽는다. 창을 열 때와 저장 직전에 이것으로
    그 줄만 다시 봐서, 폰 · 다른 PC 가 고친 칸을 아침 값으로 되돌리지 않는다. 줄이 옮겨졌으면 찾아간다
    (locate_row — 확실하지 않으면 RowMoved).
    """
    name, uid = (name or "").strip(), (uid or "").strip()
    u, v = col_letter(COL_UID), col_letter(COL_FILES)

    def get(r_no: int) -> dict:
        def ask(*rngs):
            return _http().get(
                config.SHEETS_BATCH_GET_URL.format(sheet_id=sheet_id), headers=_headers(auth), timeout=20,
                params=[("ranges", f"'{sheet_name}'!{x}") for x in rngs]
                + [("valueRenderOption", "FORMATTED_VALUE"), ("dateTimeRenderOption", "FORMATTED_STRING")])
        r = ask(f"A{r_no}:Q{r_no}", f"{u}{r_no}:{v}{r_no}")
        if r.status_code == 400:                  # U · V 열이 아직 없는 시트일 수 있다 — 있는 열까지만
            cols = _sheet_props(auth, sheet_id, sheet_name)["cols"]
            if 0 < cols <= COL_FILES:
                r = ask(f"A{r_no}:Q{r_no}", *([f"{u}{r_no}"] if cols > COL_UID else []))
        _check(r)
        vrs = (r.json() or {}).get("valueRanges", []) or []

        def cells(i):
            vals = (vrs[i].get("values", []) if i < len(vrs) else []) or []
            return [str(x if x is not None else "") for x in (vals[0] if vals else [])]
        a, b = cells(0), cells(1)
        fc = b[1].strip() if len(b) > 1 else ""
        return {"row": r_no,
                "values": {k: (a[ci].strip() if ci < len(a) else "") for ci, k, _l in FIELDS if ci < 17},
                "uid": b[0].strip() if b else "", "files_cell": fc if fc.startswith("{") else ""}

    if row > 0:
        got = get(row)
        same = got["values"]["customer"] == name if name else False
        if (uid and got["uid"] == uid) or (same and not (uid and got["uid"] and got["uid"] != uid)):
            return got
    return get(locate_row(auth, sheet_id, sheet_name, row, name, uid))


class RowChanged(GoogleError):
    """고치려는 칸을 그 사이 다른 곳(폰 · 다른 PC)에서 고쳤다 — 덮기 전에 묻는다(v1.80).

    keys: 겹친 칸 · live: 지금 시트의 그 줄(read_live)
    """

    def __init__(self, keys: list, live: dict):
        super().__init__("그 사이 다른 곳에서 이 고객을 고쳤습니다 ("
                         + ", ".join(field_label(k) for k in keys) + ").")
        self.keys, self.live = list(keys), live


def field_label(key: str) -> str:
    return next((lab for _c, k, lab in FIELDS if k == key), key)


def clashes(expect: dict, live: dict, values: dict) -> list:
    """내가 고치려는 칸 중 — 내가 본 값(expect)과 지금 시트 값(live)이 달라졌고, 내 값과도 다른 것."""
    return [k for _c, k, _l in FIELDS
            if k in values and k in live and k in expect
            and not same_value(k, live[k], expect[k]) and not same_value(k, live[k], values[k])]


def last_customer_row(auth: GoogleAuth, sheet_id: str, sheet_name: str) -> int:
    """지금 시트에서 고객명(B)이 적힌 마지막 줄(없으면 0). **못 읽으면 오류**를 낸다.

    v1.80 — 예전엔 못 읽어도 0 을 돌려줘, 앱이 들고 있던 옛 마지막 줄 다음에 썼다. 그 사이 폰에서 넣은
    고객이 그 자리에 있으면 덮였다."""
    names = _read_col(auth, sheet_id, sheet_name, 1)
    for i in range(len(names), 0, -1):
        if names[i - 1]:
            return i
    return 0


def append_row(auth: GoogleAuth, sheet_id: str, sheet_name: str,
               values: dict, last_row: int, seq: str = "", uid: str = "",
               header_row: int = 0) -> int:
    """맨 아래에 고객 한 줄 추가. 새 행 번호를 반환.

    순서: (1) 직전 행의 서식·드롭다운·수식 복사 → (2) 직접기재 칸 + 순번 기록.

    추가는 API 왕복이 여러 번이라 몇 초가 걸린다. 그 사이 두 번째 추가가 끼어들면
    같은 행에 겹쳐 써서 앞 고객이 지워지므로(과거 실제 버그) 한 번에 하나씩 처리한다.
    행 번호 자체는 호출자가 미리 예약해서 넘긴다.
    """
    with _APPEND_LOCK:
        # 앱이 들고 있는 마지막 줄은 불러올 때의 것이다. 그 사이 폰·다른 PC 가
        # 고객을 더 넣었으면 그 줄 다음에 써야 한다 — 안 그러면 방금 넣은 고객을
        # 덮어쓴다. 쓰기 직전에 실제 마지막 줄을 다시 본다.
        last_row = max(last_row, last_customer_row(auth, sheet_id, sheet_name))
        new_row = last_row + 1
        # 고객이 아직 없는 새 시트 — 직전 줄이 머리글이다. 머리글 서식(굵은 글씨·색)을 첫 고객
        # 줄에 덮어쓰면 그 줄에 미리 걸어 둔 드롭다운·수식이 지워지므로 복사하지 않는다(v1.28.4).
        props = _ensure_row(auth, sheet_id, sheet_name, new_row)
        if props and not (header_row and last_row <= header_row):
            try:
                _copy_row_style(auth, sheet_id, props["gid"], last_row, new_row)
            except Exception:
                # 서식/수식 복사가 안 되어도(권한/구조 문제) 값 입력은 진행한다
                pass
        if seq == SEQ_AUTO:
            # 순번은 쓰기 직전에 — 실제 마지막 줄을 다시 본 뒤 시트 A열 전체에서 센다(겹치지 않게)
            seq = next_seq(auth, sheet_id, sheet_name, last_row, [], header_row=header_row)
        extra = {0: seq} if seq else None   # A열 순번 (수식이면 seq="" 라 건너뜀)
        _write_cells(auth, sheet_id, sheet_name, new_row, values, extra)
        if uid:
            # 고객ID 는 별도로 쓴다 — _write_cells 는 FIELDS(직접기재 칸)만 다루고,
            # U 는 사람이 만지는 칸이 아니라서 그 목록에 넣지 않았다.
            for wait in (1, 3, None):
                try:
                    write_uid(auth, sheet_id, sheet_name, new_row, uid)
                    break
                except Exception:
                    if wait is None:
                        break  # ID 를 못 적어도 고객 등록 자체는 성공시킨다
                    _sleep(wait)
        return new_row


def _ensure_row(auth: GoogleAuth, sheet_id: str, sheet_name: str, row: int) -> dict | None:
    """그 줄이 시트 격자 안에 있게 — 맨 아랫줄까지 찼으면 줄을 늘린다(v1.80). 시트 크기를 못 읽으면 None."""
    try:
        props = _sheet_props(auth, sheet_id, sheet_name)
    except Exception:
        return None                       # 크기를 몰라도 값 입력은 해 본다(예전과 같다)
    if 0 < props["rows"] < row:
        r = _http().post(config.SHEETS_BATCH_UPDATE_URL.format(sheet_id=sheet_id),
                         headers=_headers(auth), timeout=30, json={"requests": [{"appendDimension": {
                             "sheetId": props["gid"], "dimension": "ROWS",
                             "length": row - props["rows"] + 50}}]})
        _check(r)
    return props


def update_row(auth: GoogleAuth, sheet_id: str, sheet_name: str,
               row: int, values: dict, name: str = "", uid: str = "", expect: dict | None = None) -> int:
    """기존 고객 줄 수정 — 직접기재 칸만 갱신(수식 칸 보존). 실제로 쓴 줄을 돌려준다.

    name·uid 는 **고치기 전** 고객명과 고객ID. 주면 쓰기 직전에 그 고객이 그 줄에
    있는지 확인한다(locate_row). 줄이 옮겨졌으면 옮겨 간 줄에 쓴다.
    expect(내가 보고 고친 값)를 주면, 고치려는 칸이 그 사이 다른 곳에서 바뀌었을 때 쓰지 않고 RowChanged.
    """
    if expect is not None and (name or uid):
        live = read_live(auth, sheet_id, sheet_name, row, name, uid)
        keys = clashes(expect, live["values"], values)
        if keys:
            raise RowChanged(keys, live)
        row = live["row"]
    elif name or uid:
        row = locate_row(auth, sheet_id, sheet_name, row, name, uid)
    _write_cells(auth, sheet_id, sheet_name, row, values)
    return row


def clear_row(auth: GoogleAuth, sheet_id: str, sheet_name: str, row: int,
              name: str = "", uid: str = "") -> int:
    """고객 한 줄 삭제 — 직접 입력한 칸만 비우고 **수식 칸은 그대로 둔다**.

    줄 자체를 지우면 아래 행이 밀려 다른 사람의 순번까지 바뀌므로,
    내용만 비워 빈 줄로 만든다. 순번(A)은 값일 때만 함께 비운다
    (수식이면 시트가 알아서 계산하도록 손대지 않는다).

    name·uid 를 주면 지우기 직전에 그 고객이 그 줄에 있는지 확인한다 —
    정렬된 시트에서 **다른 고객을 지우는 일**이 없게. 실제로 지운 줄을 돌려준다.
    """
    if name or uid:
        row = locate_row(auth, sheet_id, sheet_name, row, name, uid)
    blank = {key: "" for _ci, key, _label in FIELDS}
    extra = None
    try:
        url = config.SHEETS_VALUES_URL.format(
            sheet_id=sheet_id, rng=_rng(sheet_name, f"A{row}"))
        r = _http().get(url, headers=_headers(auth), timeout=20,
                         params={"valueRenderOption": "FORMULA"})
        if r.status_code == 200:
            vals = (r.json() or {}).get("values", [])
            cur = str(vals[0][0]) if (vals and vals[0]) else ""
            if not cur.strip().startswith("="):
                extra = {0: ""}      # 순번이 그냥 숫자면 같이 비운다
    except Exception:
        pass
    _write_cells(auth, sheet_id, sheet_name, row, blank, extra)
    # 고객ID 도 비운다 — 이 행을 새 고객이 재사용할 때 지운 고객의 이력이
    # 그대로 따라붙으면 안 된다.
    try:
        write_uid(auth, sheet_id, sheet_name, row, "")
    except Exception:
        pass
    # 서류 첨부(V열)도 비운다 — 같은 까닭(v1.33). V열이 없는 시트면 그냥 넘어간다.
    try:
        url = config.SHEETS_VALUES_URL.format(
            sheet_id=sheet_id, rng=_rng(sheet_name, f"{col_letter(COL_FILES)}{row}"))
        _http().put(url, headers=_headers(auth), timeout=20,
                    params={"valueInputOption": "RAW"}, json={"values": [[""]]})
    except Exception:
        pass
    return row


def sheet_url(sheet_id: str) -> str:
    return f"https://docs.google.com/spreadsheets/d/{sheet_id}/edit"


# ---------------------------------------------------------------------------
# 견적서/계약서 이미지 — 드라이브 업로드 후 셀에 =IMAGE() 로 표시
#
# ⚠️ 구글 시트가 셀 안에 그림을 그리려면 이미지를 '링크가 있는 누구나 열람' 으로
#    공개해야 한다(시트 서버가 사용자 인증 없이 이미지를 가져오기 때문).
#    주소를 아는 사람은 볼 수 있으므로, 앱에서 최초 1회 확인을 받는다.
# ---------------------------------------------------------------------------
IMAGE_FOLDER_NAME = "견적서"


def _find_or_create_folder(auth: GoogleAuth, name: str) -> str:
    """드라이브에 전용 폴더를 찾거나 만든다(앱이 만든 파일만 접근하는 권한)."""
    q = (f"name='{name}' and mimeType='application/vnd.google-apps.folder'"
         " and trashed=false")
    r = _http().get(config.DRIVE_FILES_URL, headers=_headers(auth), timeout=20,
                     params={"q": q, "fields": "files(id,name)", "pageSize": 1})
    if r.status_code == 200:
        files = (r.json() or {}).get("files", [])
        if files:
            return files[0].get("id", "")
    r = _http().post(config.DRIVE_FILES_URL, headers=_headers(auth), timeout=20,
                      json={"name": name,
                            "mimeType": "application/vnd.google-apps.folder"})
    _check(r)
    return (r.json() or {}).get("id", "")


def upload_image(auth: GoogleAuth, data: bytes, filename: str) -> str:
    """PNG 이미지를 드라이브 '견적서' 폴더에 올리고 '링크 공개' 후 URL 을 돌려준다.

    이미지가 아닌 데이터는 올리지 않는다(PNG 시그니처로 확인).
    """
    if not data or data[:8] != b"\x89PNG\r\n\x1a\n":
        raise GoogleError("이미지 파일이 아닙니다. 사진만 등록할 수 있습니다.")

    # 폴더를 못 만들면 업로드를 중단한다 — 드라이브 최상위가 지저분해지지 않게
    folder = _find_or_create_folder(auth, IMAGE_FOLDER_NAME)
    if not folder:
        raise GoogleError(
            f"드라이브에 '{IMAGE_FOLDER_NAME}' 폴더를 만들지 못했습니다.")

    meta = {"name": filename, "parents": [folder], "mimeType": "image/png"}

    # multipart 업로드 (메타데이터 + 파일 본문)
    boundary = "planner-img-boundary"
    body = (
        f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n"
        + json.dumps(meta) + f"\r\n--{boundary}\r\nContent-Type: image/png\r\n\r\n"
    ).encode("utf-8") + data + f"\r\n--{boundary}--\r\n".encode("utf-8")

    h = _headers(auth)
    h["Content-Type"] = f"multipart/related; boundary={boundary}"
    r = _http().post(config.DRIVE_UPLOAD_URL, headers=h, data=body, timeout=120,
                      params={"uploadType": "multipart", "fields": "id"})
    _check(r)
    file_id = (r.json() or {}).get("id", "")
    if not file_id:
        raise GoogleError("이미지 업로드에 실패했습니다.")

    # 시트가 이미지를 가져올 수 있도록 '링크가 있는 누구나 보기' 로 공개
    pr = _http().post(f"{config.DRIVE_FILES_URL}/{file_id}/permissions",
                       headers=_headers(auth), timeout=20,
                       json={"role": "reader", "type": "anyone"})
    if pr.status_code not in (200, 201):
        raise GoogleError(
            "이미지를 올렸지만 공개 설정에 실패해 셀에 표시할 수 없습니다.\n"
            f"(HTTP {pr.status_code})")
    return image_url(file_id)


def image_url(file_id: str) -> str:
    return f"https://drive.google.com/uc?export=view&id={file_id}"


def doc_url(cell: str) -> str:
    """'=IMAGE("https://...", 1)' 에서 주소만 뽑는다. 없으면 "".

    S열은 수식으로 읽어 오므로(read_docs) 여기서 주소를 되찾아
    견적서 원본을 다시 볼 수 있다.

    ⚠ 이름을 image_url 로 지으면 안 된다 — 바로 위의 '파일 id → 주소' 함수와
      겹쳐 그쪽을 덮어써 버린다(실제로 그렇게 견적서 저장이 통째로 망가졌다).
    """
    t = (cell or "").strip()
    if not t:
        return ""
    m = re.search(r'=\s*IMAGE\s*\(\s*"([^"]+)"', t, re.IGNORECASE)
    if m:
        return m.group(1).strip()
    if t.lower().startswith("http"):
        return t.split()[0]
    return ""


def image_formula(url: str) -> str:
    """셀 안에 그림으로 보이게 하는 수식 (4 = 원본비율 유지하며 셀에 맞춤)."""
    return f'=IMAGE("{url}", 1)'


# ---------------------------------------------------------------------------
# 수당율 공유 — 전용 스프레드시트(config.RATES_SHEET_ID)의 '수당율' 탭
#
# ⚠️ 예전 주석은 '고객관리 스프레드시트' 라고 적혀 있었는데 사실과 다르다.
#    부르는 쪽(main_window.fetch_rates_async / settings_dialog)이 언제나
#    config.RATES_SHEET_ID 를 넘긴다 — 업무자료와 같은 파일이다.
#
# 구글 드라이브 동기화는 계정별 개인 저장소라 다른 계정 PC 에는 전달되지 않는다.
# 반면 고객관리 시트는 이미 여럿이 함께 보는 파일이므로, 수당율을 그 안에 두면
# 어느 계정으로 로그인하든 같은 값을 쓰게 된다.
# ---------------------------------------------------------------------------
RATES_TAB = "수당율"
_RATE_HEADER = ["브랜드", "차종", "수당율(%)", "화물차"]
_BRAND_KO = {"hyundai": "현대", "kia": "기아"}
_KO_BRAND = {v: k for k, v in _BRAND_KO.items()}


def read_rates(auth: GoogleAuth, sheet_id: str, tab: str = RATES_TAB):
    """공유 수당율 표를 읽는다. 탭이 없으면 None (아직 아무도 안 올린 상태)."""
    url = config.SHEETS_VALUES_URL.format(
        sheet_id=sheet_id, rng=_rng(tab, "A1:D"))
    r = _http().get(url, headers=_headers(auth), timeout=20)
    if r.status_code != 200:
        return None
    rows = (r.json() or {}).get("values", [])
    out: dict = {"hyundai": [], "kia": []}
    for row in rows:
        if not row or len(row) < 3:
            continue
        brand = str(row[0]).strip()
        if brand in ("브랜드", ""):
            continue                      # 머리글
        key = _KO_BRAND.get(brand, brand.strip().lower())
        if key not in out:
            continue
        name = str(row[1]).strip()
        if not name:
            continue
        try:
            rate = float(str(row[2]).replace("%", "").strip())
        except Exception:
            continue
        truck = str(row[3]).strip().upper() in ("TRUE", "Y", "예", "1", "O") \
            if len(row) > 3 else False
        out[key].append((name, rate, truck))
    if not (out["hyundai"] or out["kia"]):
        return None
    return out


def _overwrite(auth, sheet_id: str, tab: str, values: list, last_col: str, max_rows: int) -> None:
    """탭을 새 값으로 바꾼다 — **먼저 쓰고, 남는 칸만 지운다**(v1.64.2).

    예전엔 '먼저 다 지우고 → 새로 쓰기' 라, 지운 뒤 쓰기가 실패하면(인터넷 · 한도) 회사 공용
    수당율 · 업무자료 탭이 빈 채로 남아 모든 직원이 빈 표를 봤다. 이제 새 값을 먼저 쓰고(실패하면 옛 표가
    그대로), 그다음 새 표보다 아래 · 오른쪽에 남은 옛 칸만 지운다(실패해도 옛 줄이 몇 개 남을 뿐 표는 있다).
    시트 읽기는 하지 않는다(읽기 한도를 아낀다).
    """
    maxw = ord(last_col) - ord("A") + 1
    width = min(maxw, max([len(r) for r in values] + [1]))
    rows = [(list(r) + [""] * width)[:width] for r in values] or [[""] * width]
    n = len(rows)
    end = chr(ord("A") + width - 1)
    url = config.SHEETS_VALUES_URL.format(sheet_id=sheet_id, rng=_rng(tab, f"A1:{end}{n}"))
    r = _http().put(url, headers=_headers(auth), timeout=30,
                    params={"valueInputOption": "RAW"}, json={"values": rows})
    _check(r)
    q = "'" + tab.replace("'", "''") + "'!"
    ranges = [f"{q}A{n + 1}:{last_col}{max_rows}"]
    if width < maxw:
        ranges.append(f"{q}{chr(ord('A') + width)}1:{last_col}{n}")
    rc = _http().post(config.SHEETS_BASE_URL.format(sheet_id=sheet_id) + "/values:batchClear",
                      headers=_headers(auth), timeout=30, json={"ranges": ranges})
    _check(rc)


def write_rates(auth: GoogleAuth, sheet_id: str, rates: dict,
                tab: str = RATES_TAB) -> None:
    """공유 수당율 표를 덮어쓴다. 탭이 없으면 만든다."""
    # 1) 탭 확보
    meta = _http().get(config.SHEETS_BASE_URL.format(sheet_id=sheet_id),
                        headers=_headers(auth), timeout=30,
                        params={"fields": "sheets(properties(sheetId,title))"})
    _check(meta)
    titles = [(sh.get("properties", {}) or {}).get("title")
              for sh in (meta.json() or {}).get("sheets", [])]
    if tab not in titles:
        r = _http().post(config.SHEETS_BATCH_UPDATE_URL.format(sheet_id=sheet_id),
                          headers=_headers(auth), timeout=30,
                          json={"requests": [{"addSheet": {
                              "properties": {"title": tab}}}]})
        _check(r)

    # 2) 새 값으로 한 번에 바꾼다 — 차종을 지웠으면 남는 줄은 빈칸으로(_overwrite)
    values = [list(_RATE_HEADER)]
    for key in ("hyundai", "kia"):
        for name, rate, truck in (rates.get(key) or []):
            values.append([_BRAND_KO.get(key, key), name, rate,
                           "TRUE" if truck else "FALSE"])
    _overwrite(auth, sheet_id, tab, values, "D", 10000)


def write_tab(auth: GoogleAuth, sheet_id: str, tab: str, values: list, guard: str = "") -> None:
    """그 탭을 통째로 새로 적는다(없으면 만든다) — 월 마감 리포트(v1.26, monthly.py).

    ⚠️ 고객 줄이 있는 탭에는 절대 쓰지 않는다 — 부르는 쪽이 전용 탭 이름만 넘긴다.
       guard 를 주면, 그 이름의 탭이 이미 있는데 A1 에 그 말이 없을 때(사람이 만든 다른 표)
       **덮어쓰지 않고** 멈춘다. 숫자는 숫자로(RAW) 적어 시트에서 더하고 그래프를 그릴 수 있게.
    """
    meta = _http().get(config.SHEETS_BASE_URL.format(sheet_id=sheet_id),
                       headers=_headers(auth), timeout=30,
                       params={"fields": "sheets(properties(sheetId,title))"})
    _check(meta)
    titles = [(sh.get("properties", {}) or {}).get("title")
              for sh in (meta.json() or {}).get("sheets", [])]
    if tab not in titles:
        r = _http().post(config.SHEETS_BATCH_UPDATE_URL.format(sheet_id=sheet_id),
                         headers=_headers(auth), timeout=30,
                         json={"requests": [{"addSheet": {"properties": {"title": tab}}}]})
        _check(r)
    elif guard:
        g = _http().get(config.SHEETS_VALUES_URL.format(sheet_id=sheet_id, rng=_rng(tab, "A1")),
                        headers=_headers(auth), timeout=30)
        _check(g)
        a1 = str((((g.json() or {}).get("values") or [[""]])[0] or [""])[0] or "")
        if a1.strip() and guard not in a1:
            raise GoogleError(f"'{tab}' 탭에 다른 내용이 있어 덮어쓰지 않았습니다(A1: {a1[:30]}).\n"
                              "그 탭 이름을 바꾸거나 지운 뒤 다시 해 주세요.")
    _overwrite(auth, sheet_id, tab, values, "Z", 5000)


# ---------------------------------------------------------------------------
# 업무자료 공유 — 수당율과 같은 전용 스프레드시트의 '업무자료' 탭
#
# 전자약정 절차·심사서류 목록은 회사가 한 곳에서 관리하는 지식이다.
# 수당율과 똑같이 전용 스프레드시트 한 곳만 바라보게 해서, 어느 계정으로
# 로그인하든 같은 최신본을 본다. (편집은 관리자 계정에서만)
# ---------------------------------------------------------------------------
KB_TAB = "업무자료"
_KB_HEADER = ["카테고리", "금융사", "제목", "태그", "본문", "체크리스트(줄바꿈)",
              "첨부(앱 전용 · 지우지 마세요)"]
KB_COLS = "A1:F"
# G 첨부 — {"title": 제목, "files": [{id, name, mime, size}]} JSON.
# ⚠️ A:F 와 **따로** 읽는다. 탭이 F 열까지만 있으면 G 범위는 격자 밖이라 400 이 나고,
#    같이 묶어 읽으면 자료 목록까지 통째로 실패한다(고객 시트 U열에서 겪은 그 사고).
#    제목을 같이 적어 두는 것은, 옛 버전 PC 가 A:F 만 다시 써서 줄이 밀려도 엉뚱한
#    자료에 그림이 붙지 않게 하려는 것이다 — 제목이 같을 때만 붙인다.
KB_FILES_COL = "G"


def _kb_files_cell(title: str, files: list) -> str:
    from . import kb
    files = kb.clean_files(files)     # 편집 창 안의 것(그림 바이트 등)은 싣지 않는다
    if not files:
        return ""
    return json.dumps({"title": title, "files": files}, ensure_ascii=False)


def _kb_files_from(cell: str, title: str) -> list:
    """G 칸 → 첨부 목록. 제목이 다르거나 못 읽으면 []."""
    from . import kb
    try:
        o = json.loads(cell) if (cell or "").strip() else None
    except Exception:
        return []
    if not isinstance(o, dict) or str(o.get("title", "")).strip() != title:
        return []
    return kb.clean_files(o.get("files"))


def read_kb(auth: GoogleAuth, sheet_id: str, tab: str = KB_TAB):
    """공유 업무자료를 읽는다. 탭이 없거나 비었거나 못 읽었으면 None(보여 주기용 — 저장 전에는 read_kb_now).

    반환: [{"category","finance","title","tags","body","checklist":[...]}]
    """
    try:
        return read_kb_now(auth, sheet_id, tab) or None
    except Exception:
        return None


def read_kb_now(auth: GoogleAuth, sheet_id: str, tab: str = KB_TAB) -> list:
    """공유 업무자료를 읽는다. 탭이 없거나 비었으면 [], **못 읽었으면 오류**(v1.80).

    첨부(G) 칸만 못 읽은 것도 오류다 — 첨부 없이 받아 두면, 관리자가 저장할 때 모든 자료의 첨부가 지워진다.
    """
    url = config.SHEETS_VALUES_URL.format(
        sheet_id=sheet_id, rng=_rng(tab, KB_COLS))
    r = _http().get(url, headers=_headers(auth), timeout=20)
    if r.status_code == 400 and _tab_cols(auth, sheet_id, tab) < 0:
        return []                             # 탭이 아직 없다
    _check(r)
    rows = (r.json() or {}).get("values", [])
    # 첨부(G) — 따로 묻는다(위 KB_FILES_COL 설명). 탭이 F 열까지만 있으면 400 — 그때만 첨부 없이 간다
    rg = _http().get(config.SHEETS_VALUES_URL.format(
        sheet_id=sheet_id, rng=_rng(tab, f"{KB_FILES_COL}1:{KB_FILES_COL}")),
        headers=_headers(auth), timeout=20)
    gcol: list = []
    if not (rg.status_code == 400 and _tab_cols(auth, sheet_id, tab) < 7):
        _check(rg)
        gcol = [str((x[0] if x else "") or "") for x in (rg.json() or {}).get("values", [])]
    out = []
    for i, row in enumerate(rows):
        vals = [str(x).strip() for x in row] + [""] * 6
        category, finance, title, tags, body, checks = vals[:6]
        if not title or title == "제목":       # 빈 줄·머리글
            continue
        it = {
            "category": category,
            "finance": finance,
            "title": title,
            "tags": tags,
            "body": body,
            "checklist": [c.strip() for c in checks.splitlines() if c.strip()],
        }
        files = _kb_files_from(gcol[i] if i < len(gcol) else "", title)
        if files:
            it["files"] = files
        out.append(it)
    return out


def _tab_cols(auth: GoogleAuth, sheet_id: str, tab: str) -> int:
    """그 탭의 열 수. 탭이 없으면 -1, 크기를 모르면 1000(있다고 본다)."""
    r = _http().get(config.SHEETS_BASE_URL.format(sheet_id=sheet_id), headers=_headers(auth), timeout=20,
                    params={"fields": "sheets(properties(sheetId,title,gridProperties(columnCount)))"})
    _check(r)
    for sh in (r.json() or {}).get("sheets", []):
        p = sh.get("properties", {}) or {}
        if p.get("title") == tab:
            return int((p.get("gridProperties") or {}).get("columnCount") or 1000)
    return -1


def write_kb(auth: GoogleAuth, sheet_id: str, items: list,
             tab: str = KB_TAB) -> None:
    """공유 업무자료를 덮어쓴다. 탭이 없으면 만든다."""
    meta = _http().get(config.SHEETS_BASE_URL.format(sheet_id=sheet_id),
                        headers=_headers(auth), timeout=30,
                        params={"fields": "sheets(properties(sheetId,title,"
                                          "gridProperties(columnCount)))"})
    _check(meta)
    props = {(sh.get("properties", {}) or {}).get("title"): (sh.get("properties", {}) or {})
             for sh in (meta.json() or {}).get("sheets", [])}
    if tab not in props:
        r = _http().post(config.SHEETS_BATCH_UPDATE_URL.format(sheet_id=sheet_id),
                          headers=_headers(auth), timeout=30,
                          json={"requests": [{"addSheet": {
                              "properties": {"title": tab}}}]})
        _check(r)
    else:
        # 첨부(G)를 쓰려면 열이 7개는 있어야 한다 — 모자라면 늘린다
        p = props[tab]
        ncol = int(((p.get("gridProperties") or {}).get("columnCount")) or 26)
        if ncol < 7:
            r = _http().post(config.SHEETS_BATCH_UPDATE_URL.format(sheet_id=sheet_id),
                             headers=_headers(auth), timeout=30,
                             json={"requests": [{"appendDimension": {
                                 "sheetId": p.get("sheetId", 0), "dimension": "COLUMNS",
                                 "length": 7 - ncol}}]})
            _check(r)

    # 지운 자료까지 반영되도록 — 새 값으로 한 번에 바꾼다(남는 줄은 빈칸, _overwrite)
    values = [list(_KB_HEADER)]
    for it in (items or []):
        title = (it.get("title") or "").strip()
        if not title:
            continue
        values.append([
            it.get("category", ""), it.get("finance", ""), it.get("title", ""),
            it.get("tags", ""), it.get("body", ""),
            "\n".join(it.get("checklist") or []),
            _kb_files_cell(title, it.get("files") or []),
        ])
    _overwrite(auth, sheet_id, tab, values, "G", 10000)
