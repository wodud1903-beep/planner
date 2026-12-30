"""회원 목록(v1.37) — 이 PC 앱에 구글 로그인한 계정을 서버(api/members)에 알리고, 관리자는 목록을 받아 본다.

지점장: "일정관리기 및 자료검색 앱에서 로그인한 목록은 내 관리자 계정으로 회원 리스트를 이메일로 알고 싶어."
  · 알리기: 로그인(계정 확인)이 끝나면 하루 한 번 — 앱 이름 · 판만 보낸다. 이메일은 서버가 그 토큰으로 구글에 직접
    물어 정한다(여기서 보낸 이메일을 믿지 않게 — 보내지도 않는다). 실패해도 조용히 넘어간다(다음에 다시).
  · 보기: 관리자 계정만 — 서버가 관리자인지 확인한다(PC 에서 막는 것이 아니다).
  · 사용 제한 · 관리자 지정(v1.40 지점장): 지점장이 회원 목록에서 계정을 '사용 제한'(앱 전체) 하거나 '관리자'
    (지점장과 같은 자료 수정 권한)로 정한다. 앱은 켤 때 · 30분마다 서버에 내 상태를 묻고(status), 이 PC 에
    마지막 답을 적어 둔다(StatusCache — 인터넷이 없어도 제한된 계정은 잠기게, 관리자는 바로 관리자 화면).
    답을 못 받으면 아무것도 바꾸지 않는다(서버가 탈나도 직원이 갑자기 못 쓰게 되지 않게).
일정관리기(planner/members.py)와 업무자료검색(kbsearch/members.py)이 같은 파일을 쓴다. Qt 를 모른다.
"""

from __future__ import annotations

import json
import os
import sys
import threading
from datetime import date, datetime, timezone
from pathlib import Path

import requests

URL = "https://jyplanner.vercel.app/api/members"
OWNER = "wodud1903@gmail.com"         # 지점장 — 서버 api/_members.js OWNER · 두 앱 config.OWNER_EMAIL 과 같다
ENABLED = sys.platform == "win32"     # 직원 PC(윈도)에서만 알린다 — 검사(리눅스)가 진짜 서버로 보내지 않게
APP_NAMES = {"planner": "일정관리기", "kb": "업무자료검색"}

_sent: dict = {}                      # (계정, 앱) → 알린 날
_lock = threading.Lock()


class MembersError(Exception):
    """목록을 못 받은 까닭 — 그대로 화면에 보인다."""


def _due(account: str, app: str, today=None) -> bool:
    key = ((account or "").strip().lower(), app)
    d = (today or date.today()).isoformat()
    with _lock:
        if _sent.get(key) == d:
            return False
        _sent[key] = d
        return True


def report(auth, app: str, ver: str, post=None) -> bool:
    """서버에 '이 계정이 이 앱을 쓴다' 를 알린다 — 성공하면 True(실패는 조용히)."""
    try:
        hdr = dict(auth._headers())
        hdr["Content-Type"] = "application/json"
        r = (post or requests.post)(URL, json={"app": app, "ver": ver}, headers=hdr, timeout=15)
        return getattr(r, "status_code", 0) == 200
    except Exception:
        return False


NOTIFY_URL = "https://jyplanner.vercel.app/api/push/notify"


def notify(auth, title: str, body: str, post=None) -> bool:
    """내 폰으로 바로 알림(v1.41 — 카톡 매크로가 끝나거나 저절로 멈췄을 때). 서버가 이 토큰으로 계정을 확인해
    그 계정이 폰 웹에서 [알림 켜기] 한 폰에만 보낸다(남의 폰으로는 못 보낸다). 실패해도 조용히 False."""
    if post is None and not ENABLED:
        return False
    try:
        hdr = dict(auth._headers())
        hdr["Content-Type"] = "application/json"
        r = (post or requests.post)(NOTIFY_URL, json={"title": str(title or "")[:80], "body": str(body or "")[:300]},
                                    headers=hdr, timeout=15)
        return getattr(r, "status_code", 0) == 200
    except Exception:
        return False


def report_async(auth, account: str, app: str, ver: str) -> bool:
    """하루 한 번만(같은 계정 · 같은 앱) 뒤에서 알린다. 이번에 보냈으면 True."""
    if not ENABLED or auth is None or not auth.is_connected() or not account:
        return False
    if not _due(account, app):
        return False

    def run():
        if not report(auth, app, ver):
            with _lock:                 # 못 보냈다 — 다음 기회에 다시
                _sent.pop(((account or "").strip().lower(), app), None)
    threading.Thread(target=run, daemon=True).start()
    return True


# ---------------------------------------------------------------------------
# 접속 표시(v1.68.0 · kb-v1.26.0) — 회원 목록에서 '지금 켜 있는' 사람 옆에 초록 O
# ---------------------------------------------------------------------------
# 켜 있는 앱이 PING_SEC 마다 '나 여기 있다' 를 알리고(끌 때는 '나간다'), 지점장 회원 목록이 그것을 묻는다.
# 게임 서버(Supabase 함수 omok — 이미 구글 토큰을 확인한다)의 표 하나에 사람 · 앱마다 한 줄만 고쳐 쓴다.
# 서버는 10분 안에 알린 사람만 '접속 중' 으로 본다(알림을 한두 번 놓쳐도 깜빡이지 않게).
ONLINE_URL = "https://tviswxsnhmsgwbujrlbk.supabase.co/functions/v1/omok"
ONLINE_KEY = "sb_publishable_RYwAEsQlsiGhAgy_rAnOOA_4e6K24un"    # 공개용 열쇠(두 앱 config.OMOK_KEY 와 같다)
PING_SEC = 240


def _bearer(auth) -> str:
    a = str(dict(auth._headers()).get("Authorization") or "")
    return a[7:].strip() if a.startswith("Bearer ") else ""


def ping(auth, app: str, ver: str = "", bye: bool = False, post=None, timeout: float = 10) -> bool:
    """'이 계정이 이 앱을 켜 두었다'(bye 면 '껐다') — 실패해도 조용히 False."""
    if post is None and not ENABLED:
        return False
    try:
        tok = _bearer(auth)
        if not tok:
            return False
        r = (post or requests.post)(ONLINE_URL, json={"action": "seen", "app": app, "ver": ver, "bye": bool(bye)},
                                    headers={"x-google-token": tok, "apikey": ONLINE_KEY,
                                             "Content-Type": "application/json"}, timeout=timeout)
        return getattr(r, "status_code", 0) == 200
    except Exception:
        return False


def ping_async(auth, app: str, ver: str = "") -> bool:
    if not ENABLED or auth is None or not auth.is_connected():
        return False
    threading.Thread(target=ping, args=(auth, app, ver), daemon=True).start()
    return True


def bye(auth, app: str, wait: float = 3.0) -> None:
    """앱을 끌 때 — 바로 '접속 중' 에서 빠지게. 끄는 것을 오래 붙잡지 않는다(wait 초까지만)."""
    if not ENABLED or auth is None or not auth.is_connected():
        return
    t = threading.Thread(target=ping, args=(auth, app, "", True), kwargs={"timeout": wait}, daemon=True)
    t.start()
    t.join(wait)


def bye_async(auth, app: str) -> bool:
    """로그아웃하기 바로 전에(v1.84) — 회원 목록에 10분 동안 '접속 중' 으로 남지 않게. 화면을 붙잡지 않는다.

    ⚠️ 토큰을 지우기 **전에** 부른다 — 누구의 '나감' 인지는 지금 토큰으로만 알 수 있어 미리 꺼내 둔다."""
    if not ENABLED or auth is None:
        return False
    try:
        tok = str(getattr(auth, "access_token", "") or "") or _bearer(auth)
    except Exception:
        tok = ""
    if not tok:
        return False

    class _Was:                                   # 지워지기 전의 토큰만 들고 있는다
        @staticmethod
        def _headers():
            return {"Authorization": "Bearer " + tok}
    threading.Thread(target=ping, args=(_Was, app, "", True), daemon=True).start()
    return True


class Online(dict):
    """지금 접속 중인 사람 {이메일: {"planner", "kb"}} — .last 는 모두의 마지막 접속 {이메일: (시각, 앱)}, .now 는 서버 시각(v1.84)."""

    def __init__(self, *a):
        super().__init__(*a)
        self.last: dict = {}
        self.now = ""


def online(auth, post=None) -> dict:
    """지점장 — 지금 접속 중인 사람(Online). 못 받으면 MembersError."""
    try:
        tok = _bearer(auth)
        r = (post or requests.post)(ONLINE_URL, json={"action": "online"},
                                    headers={"x-google-token": tok, "apikey": ONLINE_KEY,
                                             "Content-Type": "application/json"}, timeout=15)
    except Exception as e:
        raise MembersError(f"접속 정보를 받지 못했습니다 ({type(e).__name__}).")
    if getattr(r, "status_code", 0) != 200:
        raise MembersError(f"접속 정보를 받지 못했습니다 (HTTP {getattr(r, 'status_code', 0)}).")
    out = Online()
    try:
        j = r.json() or {}
        for x in j.get("online") or []:
            e = str(x.get("email") or "").strip().lower()
            if e:
                out.setdefault(e, set()).add(str(x.get("app") or ""))
        out.now = str(j.get("now") or "")
        for x in j.get("last") or []:
            e, at = str(x.get("email") or "").strip().lower(), str(x.get("seen_at") or "")
            if e and at > out.last.get(e, ("", ""))[0]:
                out.last[e] = (at, str(x.get("app") or ""))
    except Exception:
        raise MembersError("접속 정보를 읽지 못했습니다.")
    return out


def fetch(auth, get=None) -> list:
    """관리자 — 회원 목록 [{email, apps: {planner|kb: {first, last, ver, n}}}]. 못 받으면 MembersError."""
    try:
        r = (get or requests.get)(URL, headers=dict(auth._headers()), timeout=20)
    except Exception as e:
        raise MembersError(f"서버에 닿지 못했습니다 — 인터넷 연결을 확인해 주세요. ({type(e).__name__})")
    code = getattr(r, "status_code", 0)
    if code == 200:
        try:
            return list((r.json() or {}).get("members") or [])
        except Exception:
            raise MembersError("서버 답을 읽지 못했습니다.")
    if code == 403:
        raise MembersError("관리자 계정만 볼 수 있습니다.")
    if code == 401:
        raise MembersError("구글 로그인이 풀렸습니다 — 다시 로그인해 주세요.")
    if code == 503:
        raise MembersError("서버 저장소가 아직 준비되지 않았습니다.")
    raise MembersError(f"목록을 받지 못했습니다 (HTTP {code}).")


def short(iso: str) -> str:
    """'2026-11-27T01:00:00.000Z' → 한국 시각 '11/27 10:00'. 없으면 ''."""
    from datetime import datetime, timedelta
    try:
        t = datetime.strptime(str(iso)[:19], "%Y-%m-%dT%H:%M:%S") + timedelta(hours=9)
    except ValueError:
        return ""
    return f"{t.month}/{t.day} {t.hour:02d}:{t.minute:02d}"


def ago(iso: str, now: str = "") -> str:
    """마지막 접속 → '방금' · '3분 전' · '2시간 전' · '5일 전' · 한 달이 넘으면 날짜(v1.84). 없으면 ''.
    now 는 서버 시각 — 이 PC 시계가 틀려도 맞게."""
    from datetime import datetime, timezone
    def at(s):
        return datetime.strptime(str(s)[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    try:
        t = at(iso)
        n = at(now) if now else datetime.now(timezone.utc)
    except ValueError:
        return ""
    s = max(0, int((n - t).total_seconds()))
    if s < 60:
        return "방금"
    if s < 3600:
        return f"{s // 60}분 전"
    if s < 86400:
        return f"{s // 3600}시간 전"
    if s < 31 * 86400:
        return f"{s // 86400}일 전"
    return short(iso)


# ---------------------------------------------------------------------------
# 사용 제한 · 관리자 지정(v1.40)
# ---------------------------------------------------------------------------
ACTION_TEXT = {"block": "사용 제한", "unblock": "제한 풀기", "admin": "관리자로 지정", "unadmin": "관리자 해제"}


def status(auth, get=None):
    """내 상태 {email, owner, admin, blocked} — 못 물으면 None(그때는 아무것도 바꾸지 않는다)."""
    try:
        r = (get or requests.get)(URL, params={"me": "1"}, headers=dict(auth._headers()), timeout=15)
    except Exception:
        return None
    if getattr(r, "status_code", 0) != 200:
        return None
    try:
        j = r.json() or {}
    except Exception:
        return None
    if not isinstance(j, dict):
        return None
    return {"email": str(j.get("email") or "").strip().lower(), "owner": bool(j.get("owner")),
            "admin": bool(j.get("admin")), "blocked": bool(j.get("blocked"))}


def manage(auth, action: str, email: str, post=None) -> dict:
    """지점장 — 사용 제한 · 제한 풀기 · 관리자로 지정 · 관리자 해제. 바뀐 상태 dict, 못 하면 MembersError."""
    if action not in ACTION_TEXT:
        raise MembersError("모르는 일입니다.")
    try:
        hdr = dict(auth._headers())
        hdr["Content-Type"] = "application/json"
        r = (post or requests.post)(URL, json={"action": action, "email": (email or "").strip().lower()},
                                    headers=hdr, timeout=20)
    except Exception as e:
        raise MembersError(f"서버에 닿지 못했습니다 — 인터넷 연결을 확인해 주세요. ({type(e).__name__})")
    code = getattr(r, "status_code", 0)
    try:
        j = r.json() or {}
    except Exception:
        j = {}
    if code == 200:
        return dict(j.get("status") or {})
    if code == 403:
        raise MembersError("지점장 계정만 할 수 있습니다.")
    if code == 400 and j.get("error") == "owner":
        raise MembersError("지점장 계정은 제한하거나 관리자를 해제할 수 없습니다.")
    if code == 400:
        raise MembersError("이메일을 확인해 주세요.")
    if code == 401:
        raise MembersError("구글 로그인이 풀렸습니다 — 다시 로그인해 주세요.")
    if code == 503:
        raise MembersError("서버 저장소가 아직 준비되지 않았습니다.")
    raise MembersError(f"바꾸지 못했습니다 (HTTP {code}).")


def _base() -> Path:
    root = os.environ.get("APPDATA") or str(Path.home())
    return Path(root) / "JYMembers"


class StatusCache:
    """이 PC 가 마지막으로 들은 계정 상태 {이메일: {blocked, admin, at}} — 두 프로그램이 같은 파일을 쓴다.

    인터넷이 없어도 제한된 계정은 켜자마자 잠기고, 관리자는 켜자마자 관리자 화면이 된다."""

    def __init__(self, path=None):
        self.path = Path(path) if path else _base() / "member_status.json"
        self._lock = threading.Lock()

    def _load(self) -> dict:
        try:
            o = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return o if isinstance(o, dict) else {}

    def get(self, email: str):
        e = (email or "").strip().lower()
        if not e:
            return None
        r = self._load().get(e)
        if not isinstance(r, dict):
            return None
        return {"blocked": bool(r.get("blocked")), "admin": bool(r.get("admin"))}

    def put(self, email: str, st: dict) -> None:
        e = (email or "").strip().lower()
        if not e or not isinstance(st, dict):
            return
        with self._lock:
            o = self._load()
            o[e] = {"blocked": bool(st.get("blocked")), "admin": bool(st.get("admin")),
                    "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_name(f"{self.path.name}.{os.getpid()}.tmp")
                tmp.write_text(json.dumps(o, ensure_ascii=False, indent=1), encoding="utf-8")
                os.replace(tmp, self.path)
            except OSError:
                pass

    def blocked_email(self) -> str:
        """이 PC 에서 마지막으로 '제한됨' 이라고 들은 계정(없으면 "") — 로그아웃으로 비켜 가지 못하게."""
        for e, r in self._load().items():
            if isinstance(r, dict) and r.get("blocked"):
                return str(e)
        return ""

