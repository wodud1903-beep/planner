"""v1.68.0 — 회원 목록의 '지금 접속 중' 초록 O(지점장).

  · 켜 있는 앱이 4분마다 '나 여기 있다' · 끌 때 '나간다' 를 게임 서버(Supabase 함수 omok)에 알린다
  · 지점장만 접속 중인 사람을 받는다(서버가 확인) · 못 받아도 목록 창은 그대로(verify_members [3-2])
  · 서버(supabase/functions/omok/index.ts)와 앱이 같은 약속(seen · online · 앱 이름 · 지점장)을 쓴다
"""
import pathlib as _pl
_ROOT = _pl.Path(__file__).resolve().parents[2]
import sys as _sys
_sys.path.insert(0, str(_ROOT / "python"))
import os as _os
_os.chdir(_ROOT / "python")

import os
import re
import tempfile

os.environ["APPDATA"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from planner import config, members  # noqa: E402

FAIL = []


def ok(name, cond, extra=""):
    print(("  OK  " if cond else "  ** FAIL ** ") + name + (("  " + str(extra)) if extra else ""))
    if not cond:
        FAIL.append(name)


class Auth:
    def __init__(self, tok="TOK"):
        self.tok = tok

    def _headers(self):
        return {"Authorization": "Bearer " + self.tok} if self.tok else {}

    def is_connected(self):
        return True


class R:
    def __init__(self, code, body=None):
        self.status_code = code
        self._b = body or {}

    def json(self):
        return self._b


sent = []


def post(url, json=None, headers=None, timeout=None):
    sent.append((url, json, headers, timeout))
    return R(200, {"ok": True})


print("[1] 알리기")
ok("켜 있음을 알린다", members.ping(Auth(), "planner", "1.68.0", post=post))
url, body, hdr, _t = sent[-1]
ok("게임 서버 함수 · 'seen' · 앱 이름 · 판", url == members.ONLINE_URL and body == {
    "action": "seen", "app": "planner", "ver": "1.68.0", "bye": False}, body)
ok("구글 토큰은 x-google-token 으로 · 공개 열쇠", hdr.get("x-google-token") == "TOK"
   and hdr.get("apikey") == config.OMOK_KEY == members.ONLINE_KEY)
ok("주소도 게임 서버와 같다", members.ONLINE_URL == config.OMOK_URL)
members.ping(Auth(), "kb", bye=True, post=post, timeout=3)
ok("끌 때는 bye · 짧게 기다린다", sent[-1][1]["bye"] is True and sent[-1][3] == 3)
ok("로그인 안 했으면 보내지 않는다", not members.ping(Auth(""), "planner", post=post) and len(sent) == 2)
ok("서버가 안 받아도 조용히 False", not members.ping(Auth(), "planner", post=lambda *a, **k: R(500)))
ok("인터넷이 끊겨도 조용히 False", not members.ping(Auth(), "planner",
                                             post=lambda *a, **k: (_ for _ in ()).throw(OSError("x"))))
ok("검사 PC(리눅스)에서는 진짜 서버로 안 보낸다", not members.ENABLED and not members.ping_async(Auth(), "planner"))
ok("4분마다", members.PING_SEC == 240)

print("[2] 지점장 — 누가 접속 중인가")
got = members.online(Auth(), post=lambda *a, **k: R(200, {"online": [
    {"email": "Kim@Example.com", "app": "planner"}, {"email": "kim@example.com", "app": "kb"},
    {"email": "lee@example.com", "app": "kb"}, {"email": "", "app": "kb"}]}))
ok("이메일마다 켜 둔 앱들(소문자)", got == {"kim@example.com": {"planner", "kb"}, "lee@example.com": {"kb"}}, got)
for code in (403, 401, 500):
    try:
        members.online(Auth(), post=lambda *a, _c=code, **k: R(_c))
        ok(f"HTTP {code} → 오류", False)
    except members.MembersError:
        ok(f"HTTP {code} → 오류(목록 창이 '받지 못했습니다' 로)", True)

print("[3] 서버와 같은 약속")
ts = (_ROOT / "supabase/functions/omok/index.ts").read_text(encoding="utf-8")
ok("서버에 seen · online", 'act === "seen"' in ts and 'act === "online"' in ts)
ok("online 은 지점장만", 'if (me !== OWNER) return json({ error: "owner" }, 403);' in ts
   and re.search(r'const OWNER = "([^"]+)"', ts).group(1) == members.OWNER)
ok("앱 이름이 같다", set(re.findall(r'"(\w+)"', re.search(r"ONLINE_APPS = new Set\(\[([^\]]*)\]", ts).group(1)))
   == set(members.APP_NAMES))
mins = int(re.search(r"ONLINE_MIN = (\d+)", ts).group(1))
ok("서버는 알림 두 번을 놓쳐도 '접속 중' 으로 둔다", mins * 60 >= 2 * members.PING_SEC, mins)

print("[4] 일정관리기 — 계정 확인 뒤 알리고 · 끌 때 bye")
mw = (_ROOT / "python/planner/main_window.py").read_text(encoding="utf-8")
ok("계정 확인 뒤 바로 · 타이머로 4분마다", 'members.ping_async(self.gauth, "planner", config.APP_VERSION)' in mw
   and "members.PING_SEC * 1000" in mw)
ok("끌 때 bye", 'members.bye(self.gauth, "planner")' in mw)

print()
if FAIL:
    print(f"{len(FAIL)}건 실패")
    raise SystemExit(1)
print("전부 통과")
