"""구글 연동 (OAuth 2.0 Desktop / Loopback).

델파이 uGoogleTasks.pas 의 흐름을 그대로 파이썬으로 옮기되,
Client ID/Secret 을 앱에 내장(config)하여 직원이 [Google 로그인] 한 번으로
끝나도록 했다.  캘린더는 ICS 대신 Calendar API 로 실시간 조회한다.

핵심 흐름
---------
1. [Google 로그인] → 로컬 HTTP 서버(127.0.0.1:임의포트)를 띄운다.
2. 기본 브라우저로 구글 동의 화면을 연다.
3. 동의하면 구글이 http://127.0.0.1:PORT/?code=... 로 리다이렉트.
4. code 를 access_token / refresh_token 으로 교환.
5. refresh_token 을 저장하고 이후 자동 갱신.
"""

from __future__ import annotations

import http.server
import threading
import time
import urllib.parse
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

from . import config
from .net import http as _http


# ---------------------------------------------------------------------------
# 자료형
# ---------------------------------------------------------------------------
@dataclass
class CalEvent:
    start: datetime
    has_time: bool
    summary: str
    uid: str = ""
    # 수정/삭제하려면 '어느 캘린더의 어느 일정' 인지 알아야 한다.
    # uid(iCalUID)는 반복 일정에서 여러 건이 공유하므로 조작 키로 쓸 수 없다.
    cal_id: str = ""
    event_id: str = ""
    description: str = ""
    branch: bool = False        # 지점 공유 캘린더의 일정(v1.32) — 내 일정이 아니다(팔로업·중복 정리에서 뺀다)
    # 끝(v1.64.1) — 구글이 주는 그대로(종일이면 '다음 날 0시', 즉 마지막 날 뒤). 모르면 None.
    # 고칠 때 길이를 지키려고 받는다 — 없을 때는 고치면 '시작+1시간 / 하루' 로 줄어들었다.
    end: Optional[datetime] = None

    def time_text(self) -> str:
        return self.start.strftime("%H:%M") if self.has_time else "종일"


def ev_days(ev) -> tuple:
    """일정이 걸친 날 (첫날, 마지막 날)(v1.64.3). 끝을 모르면 시작한 날 하루.

    구글의 끝은 '그 바로 뒤' 다 — 종일 12/10~12/12 는 끝이 12/13 0시, 10:00~11:00 은 11:00.
    그래서 끝에서 아주 조금 뺀 날이 마지막 날이다(자정에 끝나는 시간 일정도 그 전날까지)."""
    first = ev.start.date()
    end = getattr(ev, "end", None)
    if end is None or end <= ev.start:
        return first, first
    return first, max(first, (end - timedelta(microseconds=1)).date())


def day_text(ev, d: date) -> str:
    """그 날 칸에 적을 시각(v1.81) — 첫날은 시작 시각, 마지막 날은 '~18:00', 그 사이와 종일은 ''."""
    if not ev.has_time:
        return ""
    first, last = ev_days(ev)
    if d <= first:
        return ev.start.strftime("%H:%M")
    if d >= last and getattr(ev, "end", None) is not None:
        t = ev.end.strftime("%H:%M")
        return "~24:00" if t == "00:00" else "~" + t
    return ""


def ev_overlaps(ev, start: date, end: date) -> bool:
    """[start, end) 안에 하루라도 걸치는가 — 여러 날 일정(휴가 등)이 첫날에만 보이지 않게."""
    first, last = ev_days(ev)
    return first < end and last >= start


@dataclass
class GoogleTask:
    id: str
    list_id: str
    title: str
    notes: str = ""
    due: Optional[date] = None
    has_due: bool = False
    list_name: str = ""


class PartialResult(Exception):
    """일부만 불러온 결과. data 는 가져온 만큼, message 는 사용자 안내."""

    def __init__(self, data, message: str, failed=None):
        super().__init__(message)
        self.data = data
        self.message = message
        self.failed = list(failed or [])     # 못 읽은 것(할일 목록 id 등) — 부르는 쪽이 예전 것을 남긴다


class GoogleError(Exception):
    pass


# ---------------------------------------------------------------------------
# 콜백 수신용 초경량 HTTP 핸들러
# ---------------------------------------------------------------------------
class _CallbackHandler(http.server.BaseHTTPRequestHandler):
    server_version = "PlannerOAuth/1.0"

    def do_GET(self):  # noqa: N802
        qs = urllib.parse.urlparse(self.path).query
        params = urllib.parse.parse_qs(qs)
        code = params.get("code", [""])[0]
        err = params.get("error", [""])[0]
        # ⚠️ 우리가 보낸 state 를 그대로 들고 온 응답만 받는다. 같은 PC 의 다른
        #    프로그램이 이 주소를 먼저 쳐서 엉뚱한 코드(남의 계정)를 끼워 넣지 못하게.
        #    (브라우저가 덤으로 보내는 /favicon.ico 같은 요청도 여기서 걸러진다)
        want = getattr(self.server, "expect_state", "")
        if want and params.get("state", [""])[0] != want:
            self.send_response(400)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write("잘못된 요청입니다.".encode("utf-8"))
            return
        self.server.auth_code = code  # type: ignore[attr-defined]
        self.server.auth_error = err  # type: ignore[attr-defined]

        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        if code:
            body = "<h2>인증 완료</h2><p>이 창을 닫고 프로그램으로 돌아가세요.</p>"
        else:
            import html as _html
            body = f"<h2>인증 실패</h2><p>{_html.escape(err)}</p>"   # 받은 글은 그대로 넣지 않는다(v1.64.3)
        self.wfile.write(
            ("<html><body style='font-family:sans-serif;text-align:center;"
             f"padding-top:60px'>{body}</body></html>").encode("utf-8")
        )

    def log_message(self, *args):  # 콘솔 로그 억제
        pass


def pkce_pair() -> tuple[str, str, str]:
    """(state, code_verifier, code_challenge) — 로그인 한 번에 한 벌씩 새로 만든다."""
    import base64
    import hashlib
    import secrets
    state = secrets.token_urlsafe(24)
    verifier = secrets.token_urlsafe(64)            # 86자 — 규격(43~128자) 안
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return state, verifier, challenge


def build_auth_url(redirect: str, extra_scopes, state: str, challenge: str) -> str:
    """구글 동의 화면 주소."""
    want = list(config.GOOGLE_SCOPES)
    for sc in (extra_scopes or []):
        if sc and sc not in want:
            want.append(sc)
    return config.AUTH_ENDPOINT + "?" + urllib.parse.urlencode({
        "client_id": config.GOOGLE_CLIENT_ID,
        "redirect_uri": redirect,
        "response_type": "code",
        "scope": " ".join(want),
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    })


class GoogleAuth:
    """토큰 보관 + OAuth 로그인 + 자동 갱신."""

    def __init__(self, cfg_file: Path):
        self.cfg_file = cfg_file
        self.refresh_token = ""
        self.access_token = ""
        self.token_expiry = datetime.min
        self.scopes: list[str] = []      # 실제로 부여받은 권한 목록
        self.expired = False             # 뒤에서 로그인이 풀렸다(v1.84) — 화면이 한 번 알린다
        self._refresh_lock = threading.Lock()
        self._load()

    # ---- 토큰 저장 ----
    def _load(self):
        if not self.cfg_file.exists():
            return
        try:
            import json
            o = json.loads(self.cfg_file.read_text(encoding="utf-8"))
            self.refresh_token = o.get("refresh_token", "")
            # 구버전 파일에는 scopes 가 없다 → 빈 목록(=알 수 없음)으로 둔다
            self.scopes = list(o.get("scopes", []) or [])
        except Exception:
            pass

    def _save(self):
        try:
            import json
            # 저장 중에 꺼져도 토큰 파일이 반쯤 잘리지 않게(그러면 다음 실행에 로그아웃된다)
            config.atomic_write(
                self.cfg_file,
                json.dumps({"refresh_token": self.refresh_token,
                            "scopes": list(self.scopes)}, ensure_ascii=False))
        except Exception:
            pass

    def has_scope(self, scope: str) -> bool:
        """저장된 권한 목록에 해당 scope 가 있는지.

        구버전에서 로그인해 목록이 비어 있으면 '알 수 없음'이므로 True 로 본다
        (섣불리 막지 않고, 실제 요청의 오류 메시지로 판단하게 한다).
        """
        if not self.scopes:
            return True
        return scope in self.scopes

    def missing_scopes(self, core_only: bool = False) -> list:
        """로그인할 때 빠진 권한(config.SCOPE_LABELS 의 열쇠). 권한 목록을 모르면(옛 토큰) 빈 목록.

        구글 동의 화면은 항목마다 체크를 받는다 — 빼고 [계속] 하면 로그인은 되는데 그 기능만 안 된다.
        """
        if not self.is_connected() or not self.scopes:
            return []
        have = set(self.scopes)
        want = config.SCOPES_CORE if core_only else tuple(config.SCOPE_LABELS)
        out = [sc for sc in want if sc not in have]
        if config.SCOPE_DRIVE_READ in have:          # 드라이브 읽기가 있으면 문서도 그것으로 읽는다
            out = [sc for sc in out if sc != config.SCOPE_DOCS_READ]
        return out

    def is_connected(self) -> bool:
        return bool(self.refresh_token)

    def disconnect(self):
        self.refresh_token = ""
        self.access_token = ""
        self.token_expiry = datetime.min
        self.scopes = []
        self.expired = False             # 스스로 로그아웃한 것 — '풀렸다' 고 알리지 않는다
        self._save()

    # ---- 로그인 ----
    def authorize(self, timeout_sec: int = 120,
                  extra_scopes: Optional[list] = None) -> None:
        """브라우저 동의 흐름. 실패 시 GoogleError.

        extra_scopes 는 기본 권한에 얹어 달라고 할 것 — '고객정보' 탭에서
        드라이브 직접 조회를 켠 사람만 drive.readonly 가 여기로 들어온다.
        기본 목록에 넣지 않는 이유는 config.SCOPE_DRIVE_READ 설명 참고.
        """
        httpd = None
        port = 0
        for p in config.REDIRECT_PORT_RANGE:
            try:
                httpd = http.server.HTTPServer(("127.0.0.1", p), _CallbackHandler)
                port = p
                break
            except OSError:
                continue
        if httpd is None:
            raise GoogleError("로컬 콜백 포트를 열 수 없습니다.")

        httpd.auth_code = ""      # type: ignore[attr-defined]
        httpd.auth_error = ""     # type: ignore[attr-defined]
        httpd.timeout = 1
        # 표준 보호 두 가지 — state(응답이 우리 요청의 것인지)와 PKCE(코드를 가로채도
        # 우리만 아는 verifier 없이는 토큰으로 못 바꾼다)
        state, verifier, challenge = pkce_pair()
        httpd.expect_state = state  # type: ignore[attr-defined]

        redirect = f"http://127.0.0.1:{port}/"
        auth_url = build_auth_url(redirect, extra_scopes, state, challenge)

        webbrowser.open(auth_url)

        # code 수신 대기
        waited = 0.0
        try:
            while not httpd.auth_code and not httpd.auth_error and waited < timeout_sec:  # type: ignore[attr-defined]
                httpd.handle_request()
                waited += 1.0
        finally:
            httpd.server_close()

        if httpd.auth_error:  # type: ignore[attr-defined]
            raise GoogleError(f"인증이 거부되었습니다: {httpd.auth_error}")  # type: ignore[attr-defined]
        if not httpd.auth_code:  # type: ignore[attr-defined]
            raise GoogleError("인증 시간이 초과되었습니다. 다시 시도하세요.")

        self._exchange_code(httpd.auth_code, redirect, verifier)  # type: ignore[attr-defined]

    def _exchange_code(self, code: str, redirect: str, verifier: str = "") -> None:
        data = {
            "code": code,
            "client_id": config.GOOGLE_CLIENT_ID,
            "client_secret": config.GOOGLE_CLIENT_SECRET,
            "redirect_uri": redirect,
            "grant_type": "authorization_code",
        }
        if verifier:
            data["code_verifier"] = verifier
        resp = _http().post(config.TOKEN_ENDPOINT, data=data, timeout=30)
        if resp.status_code != 200:
            raise GoogleError(f"토큰 교환 실패: {resp.text}")
        j = resp.json()
        self.access_token = j.get("access_token", "")
        self.refresh_token = j.get("refresh_token", "") or self.refresh_token
        self.token_expiry = datetime.now() + timedelta(seconds=int(j.get("expires_in", 3600)) - 60)
        # 실제로 부여된 권한을 기록해 둔다(요청한 것과 다를 수 있다)
        granted = (j.get("scope", "") or "").split()
        if granted:
            self.scopes = granted
        self.expired = False
        self._save()
        if not self.refresh_token:
            raise GoogleError("refresh_token 을 받지 못했습니다. 구글 계정 권한을 해제 후 다시 시도하세요.")

    def _refresh(self) -> None:
        if not self.refresh_token:
            raise GoogleError("연결되지 않았습니다. [Google 로그인]을 먼저 하세요.")
        resp = _http().post(config.TOKEN_ENDPOINT, data={
            "client_id": config.GOOGLE_CLIENT_ID,
            "client_secret": config.GOOGLE_CLIENT_SECRET,
            "refresh_token": self.refresh_token,
            "grant_type": "refresh_token",
        }, timeout=30)
        if resp.status_code != 200:
            if "invalid_grant" in resp.text:
                self.refresh_token = ""
                self.expired = True
                self._save()
                raise GoogleError("구글 연결이 만료되었습니다. 다시 로그인하세요.")
            raise GoogleError(f"access_token 갱신 실패: {resp.text}")
        j = resp.json()
        self.access_token = j.get("access_token", "")
        self.token_expiry = datetime.now() + timedelta(seconds=int(j.get("expires_in", 3600)) - 60)
        granted = (j.get("scope", "") or "").split()
        if granted and granted != self.scopes:
            self.scopes = granted
            self._save()

    def valid_token(self) -> str:
        if self.access_token and datetime.now() < self.token_expiry:
            return self.access_token
        # 병렬 요청이 동시에 갱신하지 않도록 잠금 (한 번만 refresh)
        with self._refresh_lock:
            if self.access_token and datetime.now() < self.token_expiry:
                return self.access_token
            self._refresh()
        return self.access_token

    def _headers(self) -> dict:
        return {"Authorization": "Bearer " + self.valid_token()}


# ---------------------------------------------------------------------------
# 데이터 조회/수정
# ---------------------------------------------------------------------------
def _parse_rfc3339(s: str) -> tuple[Optional[datetime], bool]:
    """캘린더 start/end 또는 task due 문자열 → (datetime, has_time)."""
    if not s:
        return None, False
    # 날짜만: 'YYYY-MM-DD'
    if len(s) == 10:
        try:
            return datetime.strptime(s, "%Y-%m-%d"), False
        except Exception:
            return None, False
    # 날짜+시간 (타임존 포함 가능)
    try:
        s2 = s.replace("Z", "+00:00")
        dt = datetime.fromisoformat(s2)
        if dt.tzinfo is not None:
            dt = dt.astimezone().replace(tzinfo=None)
        return dt, True
    except Exception:
        # 앞 10자만이라도
        try:
            return datetime.strptime(s[:10], "%Y-%m-%d"), False
        except Exception:
            return None, False


# 지점 공유 캘린더(v1.32) — [설정] 에서 정한 지점 공용 캘린더. 내 캘린더 목록에 없어도 함께 읽는다.
_BRANCH = {"id": "", "err": ""}
BRANCH_TAG = "[지점] "
MAX_TASK_PAGES = 50           # 한 할일 목록 5천 건까지
MAX_EVENT_PAGES = 20          # 한 캘린더 5만 건까지(2500 × 20) — 끝없이 돌지 않게


def set_branch_calendar(cal_id: str) -> None:
    _BRANCH["id"] = (cal_id or "").strip()
    _BRANCH["err"] = ""


def branch_calendar_error() -> str:
    """지점 캘린더를 못 읽은 까닭(없으면 "") — 연결 상태 점검이 보여 준다."""
    return _BRANCH["err"]


def plain_title(ev) -> str:
    """화면에만 붙이는 '[지점] ' 을 뗀 진짜 제목(v1.81) — 떼지 않고 고치면 꼬리표가 구글에 저장돼 쌓였다."""
    t = getattr(ev, "summary", "") or ""
    if getattr(ev, "branch", False):
        while t.startswith(BRANCH_TAG):
            t = t[len(BRANCH_TAG):]
    return t


def fetch_calendar_events(auth: GoogleAuth, back_days: int = 0,
                          forward_days: int = 7, start: date | None = None,
                          end: date | None = None) -> list[CalEvent]:
    """(오늘-back_days) ~ (오늘+forward_days) 구간의 캘린더 이벤트.
    start · end 를 주면 그 [start, end) 구간(v1.81 — 캘린더 창이 보이는 달을 받는다).

    - forward_days: 주간 뷰 표시용(기본 7일)
    - back_days: 계약 후 팔로업 스캔용 과거 구간(출고 일정이 과거이므로 필요)

    속도 최적화:
      - 보이는(선택된) 캘린더 + 기본 캘린더만 조회 (숨긴 구독/공휴일 제외)
      - 캘린더별 요청을 스레드풀로 병렬 처리
      - 필요한 필드만(fields) 받아 응답 크기 축소
    """
    token = auth.valid_token()  # 병렬 진입 전 토큰 준비(갱신 1회)
    headers = {"Authorization": "Bearer " + token}
    today = date.today()
    base = datetime(today.year, today.month, today.day)
    t0 = datetime(start.year, start.month, start.day) if start else base - timedelta(days=back_days)
    t1 = datetime(end.year, end.month, end.day) if end else base + timedelta(days=forward_days)
    time_min, time_max = t0.astimezone().isoformat(), t1.astimezone().isoformat()

    # 1) 캘린더 목록 (선택된 것 위주)
    r = _http().get(config.CALENDAR_LIST_URL, headers=headers, timeout=20,
                     params={"fields": "items(id,selected,primary)"})
    if r.status_code != 200:
        raise GoogleError(f"캘린더 목록 조회 실패 (HTTP {r.status_code})")
    cal_ids = [c["id"] for c in r.json().get("items", [])
               if c.get("id") and (c.get("selected") or c.get("primary"))]
    if not cal_ids:  # 선택 정보가 없으면 전부 조회
        cal_ids = [c["id"] for c in r.json().get("items", []) if c.get("id")]
    branch = _BRANCH["id"]
    if branch and branch not in cal_ids:
        cal_ids.append(branch)           # 내 목록에 안 넣었어도 공유만 돼 있으면 읽힌다
    _BRANCH["err"] = ""

    failed: list[str] = []

    def fetch_one(cal_id: str) -> list[CalEvent]:
        url = config.CALENDAR_EVENTS_URL.format(cal_id=urllib.parse.quote(cal_id))
        params = {
            "timeMin": time_min,
            "timeMax": time_max,
            "singleEvents": "true",
            "orderBy": "startTime",
            "maxResults": 2500,
            "fields": "items(start,end,summary,description,iCalUID,id),nextPageToken",
        }
        out = []
        # ⚠️ 다음 쪽까지 끝까지 받는다(v1.64.1). 예전엔 첫 쪽(250건 · 오래된 것부터)만 받아서, 지점 공유
        #    캘린더처럼 일정이 많으면 **가장 가까운 앞날(이번 주 · 다음 주) 일정부터** 잘렸다 — 대시보드에
        #    안 보이고 정각 알람도 안 울렸다.
        for _page in range(MAX_EVENT_PAGES):
            try:
                er = _http().get(url, headers=headers, params=params, timeout=20)
            except Exception:
                if cal_id == branch:
                    _BRANCH["err"] = "인터넷 연결"
                    return out
                failed.append(cal_id)      # 조용히 삼키면 일정이 통째로 사라진다
                return out
            if er.status_code != 200:
                if cal_id == branch:         # 지점 캘린더를 못 읽어도 내 일정은 그대로 보여 준다
                    _BRANCH["err"] = ("이 계정에 공유되지 않았습니다" if er.status_code in (403, 404)
                                      else f"HTTP {er.status_code}")
                    return out
                failed.append(cal_id)
                return out
            j = er.json() or {}
            for it in j.get("items", []):
                start = it.get("start", {})
                s = start.get("dateTime") or start.get("date") or ""
                dt, has_time = _parse_rfc3339(s)
                if dt is None:
                    continue
                end = it.get("end", {})
                edt, _t = _parse_rfc3339(end.get("dateTime") or end.get("date") or "")
                out.append(CalEvent(
                    start=dt,
                    has_time=has_time,
                    summary=(BRANCH_TAG if cal_id == branch else "") + it.get("summary", "(제목 없음)"),
                    uid=it.get("iCalUID", it.get("id", "")),
                    cal_id=cal_id,
                    event_id=it.get("id", ""),
                    description=it.get("description", "") or "",
                    branch=(cal_id == branch),
                    end=edt,
                ))
            tok = j.get("nextPageToken")
            if not tok:
                break
            params["pageToken"] = tok
        return out

    events: list[CalEvent] = []
    with ThreadPoolExecutor(max_workers=min(8, max(1, len(cal_ids)))) as ex:
        for res in ex.map(fetch_one, cal_ids):
            events.extend(res)
    events.sort(key=lambda e: e.start)
    if failed:
        # 부분 실패를 성공처럼 보여주면 안 된다 — 그 캘린더의 일정이 안 보이고
        # 정시 알람도 울리지 않는데 사용자는 '일정 없음' 으로 오해한다.
        raise PartialResult(events,
                            f"캘린더 {len(failed)}개를 불러오지 못했습니다. "
                            "잠시 후 [새로고침] 을 눌러주세요.", failed)
    return events


def fetch_tasks(auth: GoogleAuth) -> list[GoogleTask]:
    """모든 작업목록의 미완료 할일 (목록별 병렬 조회).

    v1.64.2 — 다음 쪽까지 끝까지 받는다(예전엔 목록마다 100개까지만). 목록 하나라도 못 읽으면
    PartialResult(받은 만큼, 안내, 못 읽은 목록 id) — 예전엔 조용히 빠져 할일이 통째로 안 보여도 몰랐다.
    """
    token = auth.valid_token()
    headers = {"Authorization": "Bearer " + token}
    lists = []
    lparams = {"fields": "items(id,title),nextPageToken", "maxResults": 100}
    for _page in range(10):
        r = _http().get(config.TASKLISTS_URL, headers=headers, timeout=20, params=lparams)
        if r.status_code != 200:
            raise GoogleError(f"작업목록 조회 실패 (HTTP {r.status_code})")
        j = r.json() or {}
        lists += [(l.get("id", ""), l.get("title", "")) for l in j.get("items", []) if l.get("id")]
        if not j.get("nextPageToken"):
            break
        lparams["pageToken"] = j["nextPageToken"]
    failed: list[str] = []

    def fetch_one(item):
        list_id, list_name = item
        params = {"showCompleted": "false", "maxResults": 100,
                  "fields": "items(id,title,notes,due),nextPageToken"}
        res = []
        for _page in range(MAX_TASK_PAGES):
            try:
                tr = _http().get(config.TASKS_URL.format(list_id=list_id), headers=headers,
                                 params=params, timeout=20)
            except Exception:
                failed.append(list_id)
                return res
            if tr.status_code != 200:
                failed.append(list_id)
                return res
            j = tr.json() or {}
            for t in j.get("items", []):
                title = (t.get("title") or "").strip()
                if not title:
                    continue
                due_dt, _ = _parse_rfc3339(t.get("due", ""))
                res.append(GoogleTask(
                    id=t.get("id", ""),
                    list_id=list_id,
                    title=title,
                    notes=t.get("notes", ""),
                    due=due_dt.date() if due_dt else None,
                    has_due=due_dt is not None,
                    list_name=list_name,
                ))
            if not j.get("nextPageToken"):
                break
            params["pageToken"] = j["nextPageToken"]
        return res

    out: list[GoogleTask] = []
    if lists:
        with ThreadPoolExecutor(max_workers=min(8, len(lists))) as ex:
            for res in ex.map(fetch_one, lists):
                out.extend(res)
    if failed:
        raise PartialResult(out, f"할일 목록 {len(failed)}개를 불러오지 못했습니다 — 잠시 후 [새로고침] 을 눌러주세요.",
                            failed=failed)
    return out


def insert_task(auth: GoogleAuth, list_id: str, title: str, notes: str,
                due: Optional[date]) -> GoogleTask:
    """할일 추가 후 **생성된 항목**을 돌려준다.

    실제 id 를 바로 알 수 있어야 화면에 미리 띄워 둔 임시 행을
    정확히 교체할 수 있다(제목으로 추측하지 않아도 된다).
    """
    headers = auth._headers()
    body = {"title": title}
    if notes.strip():
        body["notes"] = notes
    if due:
        body["due"] = due.strftime("%Y-%m-%dT00:00:00.000Z")
    lid = list_id or "@default"
    r = _http().post(config.TASKS_URL.format(list_id=lid), headers=headers, json=body, timeout=30)
    if r.status_code not in (200, 201):
        raise GoogleError(_task_write_error(r))
    try:
        j = r.json() or {}
    except Exception:
        j = {}
    due_dt, _ = _parse_rfc3339(j.get("due", ""))
    real_list = lid
    if lid == "@default":
        # selfLink: .../lists/<목록id>/tasks/<할일id> — 실제 목록 id 를 뽑아 둔다
        # (이후 수정/완료/삭제 요청에 '@default' 대신 실제 id 가 필요할 수 있음)
        try:
            real_list = j.get("selfLink", "").split("/lists/")[1].split("/")[0] or lid
        except Exception:
            real_list = lid
    return GoogleTask(
        id=j.get("id", ""),
        list_id=real_list,
        title=j.get("title", title),
        notes=j.get("notes", notes),
        due=due_dt.date() if due_dt else None,
        has_due=due_dt is not None,
    )


def update_task(auth: GoogleAuth, list_id: str, task_id: str, title: str,
                notes: str, due: Optional[date], has_due: bool) -> None:
    headers = auth._headers()
    body = {"title": title, "notes": notes}
    if has_due and due:
        body["due"] = due.strftime("%Y-%m-%dT00:00:00.000Z")
    else:
        body["due"] = None
    r = _http().patch(config.TASK_ITEM_URL.format(list_id=list_id, task_id=task_id),
                       headers=headers, json=body, timeout=30)
    if r.status_code != 200:
        raise GoogleError(_task_write_error(r))


def complete_task(auth: GoogleAuth, list_id: str, task_id: str) -> None:
    headers = auth._headers()
    r = _http().patch(config.TASK_ITEM_URL.format(list_id=list_id, task_id=task_id),
                       headers=headers, json={"status": "completed"}, timeout=30)
    if r.status_code != 200:
        raise GoogleError(_task_write_error(r))


def delete_task(auth: GoogleAuth, list_id: str, task_id: str) -> None:
    headers = auth._headers()
    r = _http().delete(config.TASK_ITEM_URL.format(list_id=list_id, task_id=task_id),
                        headers=headers, timeout=30)
    if r.status_code not in (200, 204):
        raise GoogleError(_task_write_error(r))


def _task_write_error(r) -> str:
    if r.status_code == 403:
        return ("쓰기 권한이 없습니다 (HTTP 403).\n"
                "[Google 로그아웃] 후 다시 [Google 로그인] 하세요.")
    return f"구글 요청 실패 (HTTP {r.status_code})"


# ---------------------------------------------------------------------------
# 계정 이메일
# ---------------------------------------------------------------------------
def granted_scopes(auth: GoogleAuth) -> list[str]:
    """구글에 직접 물어 이 토큰에 **실제로** 부여된 권한 목록을 확인한다.

    '동의는 했는데 왜 안 되지?' 를 확정적으로 가르는 유일한 방법:
      - 목록에 spreadsheets 가 없다 → 재로그인/동의화면 설정 문제
      - 있는데도 403 이다        → 클라우드에서 Sheets API 미사용설정
    """
    r = _http().get(config.TOKENINFO_URL,
                     params={"access_token": auth.valid_token()}, timeout=15)
    if r.status_code != 200:
        raise GoogleError(f"권한 확인 실패 (HTTP {r.status_code})")
    return ((r.json() or {}).get("scope", "") or "").split()


def get_user_email(auth: GoogleAuth, detail: bool = False):
    """로그인 계정 이메일. 실패하면 "".

    이 값으로 계정별 데이터 폴더가 정해지므로, 실패하면 앱이 엉뚱한(대개 빈)
    폴더를 쓰게 된다. PC 부팅 직후에는 앱이 네트워크보다 먼저 뜨는 일이 흔하므로
    몇 초 간격으로 몇 번 더 시도한다.

    detail=True 면 (이메일, 이유) — 이유는 "" 성공 · "auth" 권한 문제(기다려도 안 풀린다)
    · "net" 인터넷·서버 문제(조금 뒤 다시 하면 된다).
    """
    def out(email, why):
        return (email, why) if detail else email

    for wait in (0, 2, 5):
        if wait:
            time.sleep(wait)
        try:
            r = _http().get(config.USERINFO_URL, headers=auth._headers(), timeout=15)
            if r.status_code == 200:
                return out((r.json().get("email") or "").strip().lower(), "")
            if r.status_code in (401, 403):
                return out("", "auth")      # 권한 문제는 기다려도 안 풀린다
        except Exception:
            if not auth.is_connected():     # 갱신 토큰이 만료돼 지워졌다(invalid_grant)
                return out("", "auth")
    return out("", "net")


# ---------------------------------------------------------------------------
# 캘린더 목록 / 일정 추가(쓰기)
# ---------------------------------------------------------------------------
def fetch_calendar_list(auth: GoogleAuth) -> list[dict]:
    """캘린더 목록: [{id, name, primary, selected, color}] (기본 캘린더 먼저)."""
    r = _http().get(config.CALENDAR_LIST_URL, headers=auth._headers(), timeout=20,
                     params={"fields": "items(id,summary,primary,selected,backgroundColor)"})
    if r.status_code != 200:
        raise GoogleError(f"캘린더 목록 조회 실패 (HTTP {r.status_code})")
    out = []
    for c in r.json().get("items", []):
        out.append({
            "id": c.get("id", ""),
            "name": c.get("summary", c.get("id", "")),
            "primary": bool(c.get("primary")),
            "selected": bool(c.get("selected", True)),
            "color": c.get("backgroundColor", "#5B8FBF"),
        })
    out.sort(key=lambda x: (not x["primary"], x["name"]))
    return out


def tz_name() -> str:
    """이 PC 시간대의 이름(구글이 받는 꼴)(v1.81) — 시각 있는 '반복' 일정은 이것이 없으면 구글이 거절한다."""
    off = datetime.now().astimezone().utcoffset() or timedelta(hours=9)
    h, rest = divmod(int(off.total_seconds()), 3600)
    if h == 9 and not rest:
        return "Asia/Seoul"
    if rest or not -12 <= h <= 14:
        return "Asia/Seoul"
    return "Etc/GMT" + (f"{-h:+d}" if h else "")        # Etc 이름은 부호가 거꾸로다


def _patch_same_id(url: str, headers: dict, params: dict | None, body: dict):
    """새 일정을 같은 번호로 다시 넣었더니 이미 있다(HTTP 409)(v1.81).

    앞의 저장이 구글에는 됐는데 답만 못 받은 것 — 하나 더 만들지 않고 그 일정을 지금 내용으로 맞춘다."""
    b = {k: v for k, v in body.items() if k != "id"}
    b["status"] = "confirmed"
    return _http().patch(url + "/" + urllib.parse.quote(body["id"]), headers=headers,
                         params=params, json=b, timeout=20)


def insert_event(auth: GoogleAuth, calendar_id: str, summary: str,
                 day: date, start_time=None, end_time=None,
                 all_day: bool = True, description: str = "",
                 reminder_minutes: Optional[int] = None, new_id: str = "") -> CalEvent:
    """캘린더에 일정 추가 후 **생성된 일정**을 돌려준다.

    all_day=True면 종일, 아니면 start_time~end_time.
    reminder_minutes 를 주면 구글 캘린더 알림(리마인더)을 함께 설정한다.
    → PC 를 꺼 두어도 휴대폰 구글 캘린더 앱이 알림을 띄운다.
    """
    headers = auth._headers()
    headers["Content-Type"] = "application/json"
    body = {"summary": summary}
    if description:
        body["description"] = description
    if reminder_minutes is not None:
        body["reminders"] = {
            "useDefault": False,
            "overrides": [{"method": "popup", "minutes": int(reminder_minutes)}],
        }
    if all_day or start_time is None:
        body["start"] = {"date": day.strftime("%Y-%m-%d")}
        body["end"] = {"date": (day + timedelta(days=1)).strftime("%Y-%m-%d")}
    else:
        tz = datetime.now().astimezone().tzinfo
        sdt = datetime(day.year, day.month, day.day, start_time.hour, start_time.minute, tzinfo=tz)
        if end_time is not None:
            edt = datetime(day.year, day.month, day.day, end_time.hour, end_time.minute, tzinfo=tz)
        else:
            edt = sdt + timedelta(hours=1)
        body["start"] = {"dateTime": sdt.isoformat()}
        body["end"] = {"dateTime": edt.isoformat()}
    if new_id:
        body["id"] = new_id
    cid = urllib.parse.quote(calendar_id or "primary")
    url = config.CALENDAR_EVENTS_URL.format(cal_id=cid)
    r = _http().post(url, headers=headers, json=body, timeout=20)
    if new_id and r.status_code == 409:
        r = _patch_same_id(url, headers, None, body)
    if r.status_code not in (200, 201):
        raise GoogleError(_task_write_error(r) if r.status_code == 403
                          else f"일정 추가 실패 (HTTP {r.status_code})")
    try:
        j = r.json() or {}
    except Exception:
        j = {}
    st = j.get("start", {})
    dt, has_time = _parse_rfc3339(st.get("dateTime") or st.get("date") or "")
    if dt is None:  # 응답 파싱 실패 시 우리가 보낸 값으로 구성
        if all_day or start_time is None:
            dt, has_time = datetime(day.year, day.month, day.day), False
        else:
            dt = datetime(day.year, day.month, day.day, start_time.hour, start_time.minute)
            has_time = True
    return CalEvent(start=dt, has_time=has_time,
                    summary=j.get("summary", summary),
                    uid=j.get("iCalUID", j.get("id", "")),
                    cal_id=calendar_id or "primary",
                    event_id=j.get("id", ""),
                    description=description)


def _event_body(summary: str, day: date, start_time=None, end_time=None,
                all_day: bool = True, description=None, end_day=None) -> dict:
    """일정 본문(추가·수정 공용).

    end_day — 끝나는 날(여러 날 일정 · 자정을 넘는 일정). 없으면 시작한 날.
    description — None 이면 보내지 않는다(v1.64.1 — 고칠 때 구글에 적어 둔 메모를 지우지 않게).
    """
    body = {"summary": summary}
    if description is not None:
        body["description"] = description
    last = end_day if (end_day is not None and end_day >= day) else day
    if all_day or start_time is None:
        # 반대쪽 칸은 null 로 지운다(v1.81) — 고치기(PATCH)는 구글이 원래 일정과 합치므로, 시각 → 종일로
        # 바꿀 때 dateTime 이 남아 두 칸이 다 있는 일정이 되어 거절됐다.
        body["start"] = {"date": day.strftime("%Y-%m-%d"), "dateTime": None, "timeZone": None}
        body["end"] = {"date": (last + timedelta(days=1)).strftime("%Y-%m-%d"),
                       "dateTime": None, "timeZone": None}
    else:
        tz = datetime.now().astimezone().tzinfo
        sdt = datetime(day.year, day.month, day.day,
                       start_time.hour, start_time.minute, tzinfo=tz)
        edt = (datetime(last.year, last.month, last.day,
                        end_time.hour, end_time.minute, tzinfo=tz)
               if end_time is not None else sdt + timedelta(hours=1))
        if edt <= sdt:
            edt = sdt + timedelta(hours=1)
        body["start"] = {"dateTime": sdt.isoformat(), "timeZone": tz_name(), "date": None}
        body["end"] = {"dateTime": edt.isoformat(), "timeZone": tz_name(), "date": None}
    return body


def update_event(auth: GoogleAuth, calendar_id: str, event_id: str, summary: str,
                 day: date, start_time=None, end_time=None,
                 all_day: bool = True, description=None, end_day=None) -> CalEvent:
    """기존 일정 수정. 수정된 일정을 돌려준다.

    보낸 칸만 바뀐다(PATCH). description 을 주지 않으면 그 일정의 메모는 그대로 둔다.
    end_time · end_day 를 주지 않으면 끝은 '시작+1시간'(시간 일정) · '그날 하루'(종일)다.
    """
    if not event_id:
        raise GoogleError("이 일정은 수정할 수 없습니다 (일정 ID 없음).")
    headers = auth._headers()
    headers["Content-Type"] = "application/json"
    body = _event_body(summary, day, start_time, end_time, all_day, description, end_day)
    cid = urllib.parse.quote(calendar_id or "primary")
    url = config.CALENDAR_EVENTS_URL.format(cal_id=cid) + "/" + urllib.parse.quote(event_id)
    r = _http().patch(url, headers=headers, json=body, timeout=20)
    if r.status_code not in (200, 201):
        if r.status_code == 403:
            raise GoogleError(_task_write_error(r))
        if r.status_code == 404:
            raise GoogleError("일정을 찾을 수 없습니다. [새로고침] 후 다시 시도하세요.")
        raise GoogleError(f"일정 수정 실패 (HTTP {r.status_code})")
    try:
        j = r.json() or {}
    except Exception:
        j = {}
    st = j.get("start", {})
    dt, has_time = _parse_rfc3339(st.get("dateTime") or st.get("date") or "")
    if dt is None:
        dt = (datetime(day.year, day.month, day.day) if (all_day or start_time is None)
              else datetime(day.year, day.month, day.day,
                            start_time.hour, start_time.minute))
        has_time = not (all_day or start_time is None)
    return CalEvent(start=dt, has_time=has_time,
                    summary=j.get("summary", summary),
                    uid=j.get("iCalUID", j.get("id", "")),
                    cal_id=calendar_id or "primary",
                    event_id=j.get("id", event_id),
                    description=j.get("description", description or "") or "",
                    end=_parse_rfc3339((j.get("end") or {}).get("dateTime")
                                       or (j.get("end") or {}).get("date") or "")[0])


def move_event(auth: GoogleAuth, calendar_id: str, event_id: str, destination: str,
               notify: bool = False) -> dict:
    """일정을 다른 캘린더로 옮긴다 — 구글의 '옮기기' 한 번(v1.64.3). 옮겨진 일정(API 모양)을 돌려준다.

    예전엔 '새로 넣고 → 옛것 지우기' 두 번이라, 지우기가 실패하면 두 캘린더에 둘 다 남았다."""
    cid = urllib.parse.quote(calendar_id or "primary")
    url = config.CALENDAR_EVENTS_URL.format(cal_id=cid) + "/" + urllib.parse.quote(event_id) + "/move"
    r = _http().post(url, headers=auth._headers(), timeout=20,
                     params={"destination": destination, "sendUpdates": "all" if notify else "none"})
    if r.status_code not in (200, 201):
        why = _google_reason(r)
        raise GoogleError(f"일정 옮기기 실패 (HTTP {r.status_code})" + (f"\n구글: {why}" if why else ""))
    try:
        return r.json() or {}
    except Exception:
        return {}


def delete_event(auth: GoogleAuth, calendar_id: str, event_id: str) -> None:
    """일정 삭제."""
    if not event_id:
        raise GoogleError("이 일정은 삭제할 수 없습니다 (일정 ID 없음).")
    cid = urllib.parse.quote(calendar_id or "primary")
    url = config.CALENDAR_EVENTS_URL.format(cal_id=cid) + "/" + urllib.parse.quote(event_id)
    r = _http().delete(url, headers=auth._headers(), timeout=20)
    # 410 = 이미 지워짐 → 목적은 달성된 것이므로 성공으로 본다
    if r.status_code not in (200, 204, 410):
        if r.status_code == 403:
            raise GoogleError(_task_write_error(r))
        if r.status_code == 404:
            raise GoogleError("일정을 찾을 수 없습니다. 이미 삭제되었을 수 있습니다.")
        raise GoogleError(f"일정 삭제 실패 (HTTP {r.status_code})")


# ---------------------------------------------------------------------------
# 바탕화면 캘린더(v1.42) — 내 모든 캘린더 · 색 · 기간 · 반복 · 위치 · 참석자 · 알림
# ---------------------------------------------------------------------------
def fetch_calendars_full(auth: GoogleAuth) -> list[dict]:
    """내 캘린더 목록 전부 — [{id, name, primary, selected, color, access}] (기본 캘린더 먼저).

    access: owner · writer · reader · freeBusyReader — 일정을 넣을 수 있는 것은 앞의 둘.
    fetch_calendar_list 는 기존 창들이 쓰는 모양 그대로 두고 따로 만든다.
    """
    r = _http().get(config.CALENDAR_LIST_URL, headers=auth._headers(), timeout=20,
                     params={"fields": "items(id,summary,summaryOverride,primary,selected,"
                                       "backgroundColor,accessRole)"})
    if r.status_code != 200:
        raise GoogleError(f"캘린더 목록 조회 실패 (HTTP {r.status_code})")
    out = []
    for c in r.json().get("items", []):
        if not c.get("id"):
            continue
        out.append({
            "id": c["id"],
            "name": c.get("summaryOverride") or c.get("summary") or c["id"],
            "primary": bool(c.get("primary")),
            "selected": bool(c.get("selected", False)) or bool(c.get("primary")),
            "color": c.get("backgroundColor") or "",
            "access": c.get("accessRole", "reader"),
        })
    out.sort(key=lambda x: (not x["primary"], x["name"]))
    return out


def event_from_json(cal_id: str, it: dict) -> Optional[dict]:
    """일정 하나(API 모양) → 바탕화면 캘린더가 쓰는 dict. 읽을 수 없으면 None."""
    st, en = it.get("start", {}) or {}, it.get("end", {}) or {}
    sdt, has_time = _parse_rfc3339(st.get("dateTime") or st.get("date") or "")
    if sdt is None:
        return None
    edt, _t = _parse_rfc3339(en.get("dateTime") or en.get("date") or "")
    if edt is None or edt < sdt:
        edt = sdt + (timedelta(hours=1) if has_time else timedelta(days=1))
    rem = it.get("reminders") or {}
    return {
        "cal_id": cal_id,
        "id": it.get("id", ""),
        "recurring_id": it.get("recurringEventId", ""),
        "summary": it.get("summary") or "(제목 없음)",
        "start": sdt,
        "end": edt,                       # 종일이면 다음 날 0시(끝 날짜 + 1) — API 모양 그대로
        "all_day": not has_time,
        "color_id": str(it.get("colorId") or ""),
        "location": it.get("location", "") or "",
        "description": it.get("description", "") or "",
        "transparent": it.get("transparency") == "transparent",
        "visibility": it.get("visibility", "default") or "default",
        "attendees": [a.get("email", "") for a in (it.get("attendees") or [])
                      if a.get("email") and not a.get("self")],
        "rem_default": bool(rem.get("useDefault", True)),
        "reminders": [int(o.get("minutes", 0)) for o in (rem.get("overrides") or [])
                      if o.get("method", "popup") == "popup"],
        "recurrence": list(it.get("recurrence") or []),
        "link": it.get("htmlLink", "") or "",
    }


_EVENT_FIELDS = ("items(id,recurringEventId,summary,start,end,colorId,location,description,"
                 "transparency,visibility,attendees(email,self),reminders,htmlLink),nextPageToken")


def fetch_range_events(auth: GoogleAuth, cal_ids: list, start: date, end: date,
                       query: str = "") -> list[dict]:
    """[start, end) 사이 일정 — 여러 캘린더를 함께(반복 일정은 하나하나 펼쳐서).

    query 를 주면 그 글자가 든 일정만(구글 검색 — 제목 · 설명 · 위치 · 참석자).
    한 캘린더라도 못 읽으면 PartialResult(받은 만큼, 안내).
    """
    token = auth.valid_token()
    headers = {"Authorization": "Bearer " + token}
    tmin = datetime(start.year, start.month, start.day).astimezone().isoformat()
    tmax = datetime(end.year, end.month, end.day).astimezone().isoformat()
    failed: list[str] = []

    def fetch_one(cal_id: str) -> list[dict]:
        url = config.CALENDAR_EVENTS_URL.format(cal_id=urllib.parse.quote(cal_id))
        params = {"timeMin": tmin, "timeMax": tmax, "singleEvents": "true",
                  "orderBy": "startTime", "maxResults": 250, "fields": _EVENT_FIELDS}
        if query:
            params["q"] = query
        out: list[dict] = []
        for _page in range(8):                 # 한 캘린더 2000건까지
            try:
                er = _http().get(url, headers=headers, params=params, timeout=20)
            except Exception:
                failed.append(cal_id)
                return out
            if er.status_code != 200:
                failed.append(cal_id)
                return out
            j = er.json() or {}
            for it in j.get("items", []):
                ev = event_from_json(cal_id, it)
                if ev is not None:
                    out.append(ev)
            tok = j.get("nextPageToken")
            if not tok:
                break
            params["pageToken"] = tok
        return out

    events: list[dict] = []
    ids = [c for c in cal_ids if c]
    if ids:
        with ThreadPoolExecutor(max_workers=min(8, len(ids))) as ex:
            for res in ex.map(fetch_one, ids):
                events.extend(res)
    events.sort(key=lambda e: (e["start"], not e["all_day"]))
    if failed:
        raise PartialResult(events, f"캘린더 {len(failed)}개를 불러오지 못했습니다.", failed)
    return events


def _google_reason(r) -> str:
    """구글이 거절한 까닭(error.message) — 'HTTP 400' 만으로는 무엇이 문제인지 알 수 없었다(v1.57)."""
    try:
        e = (r.json() or {}).get("error") or {}
        msg = str(e.get("message") or "").strip()
        return msg[:200]
    except Exception:
        return ""


def save_event(auth: GoogleAuth, calendar_id: str, body: dict,
               event_id: str = "", notify: bool = False) -> dict:
    """일정 넣기(event_id 없음) · 고치기(있음 — 보낸 칸만 바뀐다). 저장된 일정(API 모양)을 돌려준다.

    notify — 참석자에게 초대·변경 메일을 보낸다(참석자를 넣었을 때만 True 로 부른다).
    """
    headers = auth._headers()
    headers["Content-Type"] = "application/json"
    cid = urllib.parse.quote(calendar_id or "primary")
    url = config.CALENDAR_EVENTS_URL.format(cal_id=cid)
    params = {"sendUpdates": "all" if notify else "none"}
    if event_id:
        r = _http().patch(url + "/" + urllib.parse.quote(event_id), headers=headers,
                          params=params, json=body, timeout=20)
    else:
        r = _http().post(url, headers=headers, params=params, json=body, timeout=20)
        if r.status_code == 409 and body.get("id"):
            r = _patch_same_id(url, headers, params, body)
    if r.status_code not in (200, 201):
        if r.status_code == 403:
            raise GoogleError("이 캘린더에는 일정을 쓸 권한이 없습니다 (HTTP 403).")
        if r.status_code == 404:
            raise GoogleError("일정을 찾을 수 없습니다. 새로고침 뒤 다시 해 주세요.")
        why = _google_reason(r)
        raise GoogleError(f"일정 저장 실패 (HTTP {r.status_code})" + (f"\n구글: {why}" if why else ""))
    try:
        return r.json() or {}
    except Exception:
        return {}


# ---------------------------------------------------------------------------
# Drive appDataFolder (다중 PC 동기화용 앱 전용 저장공간)
# ---------------------------------------------------------------------------
def drive_can_edit(auth: GoogleAuth, file_id: str):
    """이 계정이 그 파일(시트)을 고칠 수 있나 — True / False / None(알 수 없음, v1.32).

    드라이브 읽기 권한이 있을 때만 알 수 있다(없으면 그 파일이 안 보여 404 → None).
    """
    try:
        r = _http().get(f"{config.DRIVE_FILES_URL}/{file_id}", headers=auth._headers(), timeout=15,
                        params={"fields": "capabilities(canEdit)", "supportsAllDrives": "true"})
        if r.status_code != 200:
            return None
        v = ((r.json() or {}).get("capabilities") or {}).get("canEdit")
        return bool(v) if isinstance(v, bool) else None
    except Exception:
        return None


def _drive_fail(what: str, r) -> GoogleError:
    """드라이브 요청 실패 → 무엇을 하면 되는지까지 적은 오류(v1.31.3).

    401·403 은 거의 언제나 '로그인할 때 드라이브 권한을 뺐다(동의 화면 체크)' 또는 로그인 만료다 —
    예전엔 'Drive 조회 실패 (HTTP 403)' 뿐이라 무엇을 해야 하는지 알 수 없었다.
    """
    code = getattr(r, "status_code", 0)
    if code in (401, 403):
        return GoogleError(
            f"{what} (HTTP {code}) — 구글 로그인에 드라이브(동기화) 권한이 없습니다.\n"
            "[설정] 에서 [Google 로그아웃] 후 다시 로그인하면서, 동의 화면의 '모두 선택' 에 체크해 주세요.")
    return GoogleError(f"{what} (HTTP {code})")


def drive_find(auth: GoogleAuth, name: str) -> Optional[str]:
    r = _http().get(config.DRIVE_FILES_URL, headers=auth._headers(), timeout=20, params={
        "spaces": "appDataFolder",
        "q": f"name='{name}'",
        "fields": "files(id,name,modifiedTime)",
    })
    if r.status_code != 200:
        raise _drive_fail("Drive 조회 실패", r)
    files = r.json().get("files", [])
    return files[0]["id"] if files else None


def _note_clock(r) -> None:
    """구글 응답의 시각으로 이 PC 시계 차이를 잰다(v1.66.0, itemsync.SKEW)."""
    try:
        d = (getattr(r, "headers", None) or {}).get("Date")
        if d:
            from . import itemsync
            itemsync.note_server_date(d)
    except Exception:
        pass


def drive_read(auth: GoogleAuth, file_id: str) -> str:
    r = _http().get(f"{config.DRIVE_FILES_URL}/{file_id}", headers=auth._headers(),
                     timeout=20, params={"alt": "media"})
    if r.status_code != 200:
        raise _drive_fail("Drive 다운로드 실패", r)
    _note_clock(r)
    return r.text


def drive_revisions(auth: GoogleAuth, file_id: str) -> list:
    """앱 전용 공간 파일의 옛 판들(드라이브가 약 30일 · 100개까지 남긴다, v1.67.0) → [{id, modifiedTime}] 옛것부터."""
    r = _http().get(f"{config.DRIVE_FILES_URL}/{file_id}/revisions", headers=auth._headers(), timeout=20,
                    params={"fields": "revisions(id,modifiedTime,size)", "pageSize": 200})
    if r.status_code != 200:
        raise _drive_fail("Drive 기록 조회 실패", r)
    return [x for x in (r.json() or {}).get("revisions", []) if x.get("id")]


def drive_read_revision(auth: GoogleAuth, file_id: str, rev_id: str) -> str:
    r = _http().get(f"{config.DRIVE_FILES_URL}/{file_id}/revisions/{rev_id}", headers=auth._headers(),
                    timeout=30, params={"alt": "media"})
    if r.status_code != 200:
        raise _drive_fail("Drive 기록 받기 실패", r)
    return r.text


def drive_write(auth: GoogleAuth, name: str, content: str) -> str:
    """appDataFolder 에 name 파일을 만들거나 갱신. file_id 반환."""
    fid = drive_find(auth, name)
    if fid is None:
        meta = _http().post(config.DRIVE_FILES_URL, headers=auth._headers(), timeout=20,
                             json={"name": name, "parents": ["appDataFolder"]})
        if meta.status_code not in (200, 201):
            raise _drive_fail("Drive 파일 생성 실패", meta)
        fid = meta.json()["id"]
    hdr = auth._headers()
    hdr["Content-Type"] = "application/json; charset=UTF-8"
    up = _http().patch(f"{config.DRIVE_UPLOAD_URL}/{fid}", headers=hdr, timeout=30,
                        params={"uploadType": "media"}, data=content.encode("utf-8"))
    if up.status_code not in (200, 201):
        raise _drive_fail("Drive 업로드 실패", up)
    return fid



# ---- 앱 전용 공간의 그림 파일(명함 사진 — v1.36, bizcard) ----
def drive_find_meta(auth: GoogleAuth, name: str) -> Optional[dict]:
    """appDataFolder 의 name 파일 → {id, md5Checksum, modifiedTime, size} (없으면 None)."""
    r = _http().get(config.DRIVE_FILES_URL, headers=auth._headers(), timeout=20, params={
        "spaces": "appDataFolder",
        "q": f"name='{name}'",
        "fields": "files(id,name,modifiedTime,md5Checksum,size)",
    })
    if r.status_code != 200:
        raise _drive_fail("Drive 조회 실패", r)
    files = r.json().get("files", [])
    return files[0] if files else None


def drive_read_bytes(auth: GoogleAuth, file_id: str) -> bytes:
    r = _http().get(f"{config.DRIVE_FILES_URL}/{file_id}", headers=auth._headers(),
                     timeout=60, params={"alt": "media"})
    if r.status_code != 200:
        raise _drive_fail("Drive 다운로드 실패", r)
    return r.content


def drive_write_bytes(auth: GoogleAuth, name: str, data: bytes, mime: str) -> str:
    """appDataFolder 에 name 파일(그림 등)을 만들거나 갈아 끼운다 → file_id."""
    meta = drive_find_meta(auth, name)
    fid = meta["id"] if meta else None
    if fid is None:
        r = _http().post(config.DRIVE_FILES_URL, headers=auth._headers(), timeout=20,
                          json={"name": name, "parents": ["appDataFolder"], "mimeType": mime})
        if r.status_code not in (200, 201):
            raise _drive_fail("Drive 파일 생성 실패", r)
        fid = r.json()["id"]
    hdr = auth._headers()
    hdr["Content-Type"] = mime
    up = _http().patch(f"{config.DRIVE_UPLOAD_URL}/{fid}", headers=hdr, timeout=60,
                        params={"uploadType": "media"}, data=data)
    if up.status_code not in (200, 201):
        raise _drive_fail("Drive 업로드 실패", up)
    return fid


def drive_delete(auth: GoogleAuth, file_id: str) -> None:
    """앱 전용 공간의 파일을 지운다(없으면 그냥 넘어간다)."""
    r = _http().delete(f"{config.DRIVE_FILES_URL}/{file_id}", headers=auth._headers(), timeout=20)
    if r.status_code not in (200, 204, 404):
        raise _drive_fail("Drive 삭제 실패", r)

# ---------------------------------------------------------------------------
# 드라이브 '내 드라이브' 조회 ('고객정보' 탭)
#
# 여기 있는 셋은 drive.readonly 권한이 있어야 동작한다. 그 권한은 기본으로
# 요청하지 않으므로(config.SCOPE_DRIVE_READ 설명 참고), 부르는 쪽에서
# has_scope() 로 먼저 확인한다(customer_files.DriveSource.available).
# ---------------------------------------------------------------------------
DRIVE_FOLDER_MIME = "application/vnd.google-apps.folder"


def _drive_escape(name: str) -> str:
    """드라이브 q 문법의 작은따옴표 이스케이프."""
    return name.replace("\\", "\\\\").replace("'", "\\'")


def drive_folder_id(auth: GoogleAuth, folder: str) -> str:
    """폴더 이름(또는 id)으로 폴더 id 를 찾는다. 못 찾으면 빈 값.

    이름이 같은 폴더가 여럿이면 내 드라이브 바로 밑 것, 없으면 가장 최근 것을 쓴다.
    """
    folder = (folder or "").strip()
    if not folder:
        return ""
    # 이미 id 처럼 생겼으면 그대로 확인해 본다 (드라이브 id 에는 공백이 없다)
    if " " not in folder and len(folder) >= 20:
        r = _http().get(f"{config.DRIVE_FILES_URL}/{folder}",
                         headers=auth._headers(), timeout=20,
                         params={"fields": "id,mimeType"})
        if r.status_code == 200 and r.json().get("mimeType") == DRIVE_FOLDER_MIME:
            return folder
    # 이름이 같은 폴더가 여럿이면 **내 드라이브 바로 밑** 것이 먼저(v1.35.2). 폴더의 수정 시각은 안에 고객
    # 폴더를 넣어도 바뀌지 않아, '가장 최근' 만 보면 옛 복사본('계약고객' 하나 든 것)을 골랐다.
    for parent in ("root", ""):
        q = (f"name='{_drive_escape(folder)}'"
             f" and mimeType='{DRIVE_FOLDER_MIME}'"
             " and trashed=false" + (f" and '{parent}' in parents" if parent else ""))
        r = _http().get(config.DRIVE_FILES_URL, headers=auth._headers(), timeout=20,
                         params={"q": q, "fields": "files(id,name,modifiedTime)",
                                 "orderBy": "modifiedTime desc", "pageSize": 10})
        if r.status_code != 200:
            raise GoogleError(f"드라이브 폴더 조회 실패 (HTTP {r.status_code})")
        files = r.json().get("files", [])
        if files:
            return files[0]["id"]
    return ""


# 구글이 '너무 빨리 묻는다'(429)거나 잠깐 탈이 났을 때(5xx) 다시 물어보는 횟수.
#
# ⚠️ 이게 왜 필요해졌나: '고객정보' 의 검색 목록을 만들 때 한 겹의 폴더들을 한꺼번에
#    (8개씩) 묻도록 바꿨다. 빨라진 대신 구글이 속도를 제한할 여지가 생겼다.
#    그때 그냥 포기하면 그 폴더의 서류가 검색에서 **조용히** 빠져 버린다 —
#    찾는 사람은 서류가 없는 줄 알게 된다. 그래서 조금 쉬고 다시 묻는다.
DRIVE_RETRIES = 3
DRIVE_BACKOFF = 0.6            # 0.6초 → 1.2초 → 2.4초


def _retry_after(resp, attempt: int) -> float:
    """얼마나 쉬었다 다시 물을까. 구글이 알려 주면 그 값을 따른다."""
    hinted = (resp.headers or {}).get("Retry-After", "") if resp is not None else ""
    try:
        if hinted:
            return min(10.0, float(hinted))
    except ValueError:
        pass
    return DRIVE_BACKOFF * (2 ** attempt)


def _get_with_retry(url: str, auth: GoogleAuth, params: dict, timeout: int = 30):
    """구글에 묻는다. 속도제한·일시적 탈이면 조금 쉬고 다시 묻는다."""
    last = None
    for attempt in range(DRIVE_RETRIES):
        r = _http().get(url, headers=auth._headers(), timeout=timeout,
                        params=params)
        if r.status_code not in (429, 500, 502, 503, 504):
            return r
        last = r
        if attempt + 1 < DRIVE_RETRIES:
            time.sleep(_retry_after(r, attempt))
    return last


def drive_list_folder(auth: GoogleAuth, folder_id: str) -> list:
    """폴더 바로 밑의 폴더·파일 목록. 페이지가 나뉘면 끝까지 모은다."""
    out: list = []
    token = ""
    while True:
        params = {
            "q": f"'{folder_id}' in parents and trashed=false",
            "fields": ("nextPageToken,"
                       "files(id,name,mimeType,size,modifiedTime)"),
            # 구글이 허용하는 최대치. 200 이면 한 폴더에 파일이 1,000개일 때
            # 왕복을 다섯 번 해야 했다 — 네트워크를 타는 일이라 그게 곧 기다림이다.
            "pageSize": 1000,
            "orderBy": "folder,modifiedTime desc",
        }
        if token:
            params["pageToken"] = token
        r = _get_with_retry(config.DRIVE_FILES_URL, auth, params)
        if r is None or r.status_code != 200:
            code = "응답 없음" if r is None else f"HTTP {r.status_code}"
            raise GoogleError(f"드라이브 목록 조회 실패 ({code})")
        j = r.json()
        out.extend(j.get("files", []))
        token = j.get("nextPageToken", "")
        if not token:
            return out


def drive_download(auth: GoogleAuth, file_id: str) -> bytes:
    """파일 내용을 그대로 받는다(이미지·PDF 미리보기용)."""
    r = _http().get(f"{config.DRIVE_FILES_URL}/{file_id}",
                     headers=auth._headers(), timeout=60,
                     params={"alt": "media"})
    if r.status_code != 200:
        raise GoogleError(f"드라이브 파일 내려받기 실패 (HTTP {r.status_code})")
    return r.content
