"""숨은 오목(v1.49) — 규칙 · 서버 부르기 · 실시간 연결.

지점장: "여기 로그인되어 있는 사용자들 간에 히든게임으로 오목 — 게임방을 만들고 원하는 가입자 이메일을 초대,
대시보드 오른쪽 위 날짜를 3번 연속 누르면 열리게, 실시간으로 끊김 없이."

서버는 Supabase 'jaeyoung2' 프로젝트의 Edge Function 'omok'(저장소 supabase/functions/omok/index.ts).
  · 부를 때마다 구글 접근 토큰(x-google-token)을 함께 보내고, 서버가 구글에 직접 물어 누구인지 정한다.
  · 차례 · 빈칸 · 이기고 짐은 서버가 정한다(이 PC 는 보여 주기만) — 두 PC 가 다른 판을 보지 않게.
  · 판이 바뀌면 서버가 실시간 채널(방 · 내 초대함)로 바로 보낸다 → 여기서는 웹소켓으로 받는다(RealtimeLink).
    연결이 끊기면 저절로 다시 붙고, 다시 붙으면 판을 새로 받아 놓친 수가 없게 한다.
"""

from __future__ import annotations

import json
import random
import threading
import time

from PySide6.QtCore import QEvent, QObject, QTimer, QUrl, Signal

from . import config

SIZE = 15
OPACITY_MIN = 30          # 오목 창 투명도 — 가장 옅게(%)
# 게임 이름 — 방을 만들 때 이 차례로 보인다. 서버 index.ts GAMES · 표 omok_rooms 의 game 제약과 같아야 한다
GAMES = (("omok", "오목"), ("alkkagi", "알까기"), ("carom", "당구 4구"),
         ("reversi", "리버시"), ("darts", "다트"), ("yut", "윷놀이"), ("pairs", "같은 그림 찾기"))      # 뒤 넷은 v1.85
GAME_NAME = dict(GAMES)

NETWORK_ERRORS = {
    "auth": "구글 로그인을 확인하지 못했습니다 — 일정관리기에서 다시 로그인해 주세요.",
    "turn": "상대 차례입니다.",
    "taken_cell": "이미 돌이 있는 자리입니다.",
    "not_playing": "지금은 둘 수 없는 판입니다.",
    "conflict": "그사이 판이 바뀌었습니다 — 다시 불러옵니다.",
    "full": "이미 상대가 들어온 방입니다.",
    "taken": "다른 사람이 먼저 들어왔습니다.",
    "not_invited": "초대가 끝난 방입니다.",
    "host_only": "방장만 초대할 수 있습니다.",
    "email": "이메일 주소를 확인해 주세요.",
    "no_room": "없어진 방입니다.",
    "not_yours": "내 방이 아닙니다.",
    "not_done": "판이 끝나야 한 판 더 할 수 있습니다.",
    "members": "회원 목록을 받지 못했습니다 — [새로고침] 을 눌러 다시 받아 주세요.",
    "trophy": "승리 사진을 받지 못했습니다.",
    "double_three": "쌍삼(3·3)은 둘 수 없습니다.",
    "shot": "알까기 결과를 서버가 받아 주지 않았습니다 — 판을 다시 불러옵니다.",
    "cell": "판 밖입니다 — 다시 눌러 주세요.",
    "no_flip": "뒤집을 돌이 없는 자리입니다.",
    "aim": "던진 자리를 알 수 없습니다 — 다시 던져 주세요.",
    "yut_move": "먼저 나온 윷으로 말을 움직여 주세요.",
    "yut_throw": "먼저 윷을 던져 주세요.",
    "yut_pick": "그 말은 움직일 수 없습니다.",
    "card_taken": "이미 뒤집힌 카드입니다.",
    "game": "서버가 아직 모르는 게임입니다 — 잠시 뒤 다시 해 주세요.",
    "nick_taken": "다른 사람이 쓰는 닉네임입니다 — 다른 이름을 골라 주세요.",
    "nick_bad": "닉네임은 12자까지, '@' · '<' · '>' 없이 써 주세요.",
    "nick": "닉네임을 저장하지 못했습니다.",
    "chat_alone": "상대가 들어온 뒤에 채팅할 수 있습니다.",
    "chat_bad": "채팅은 1~300자로 써 주세요.",
    "chat": "채팅을 보내지 못했습니다.",
    "leave": "방을 지우지 못했습니다 — 잠시 뒤 다시 해 주세요.",
}


# ---------------------------------------------------------------------------
# 닉네임(v1.63) — 게임 화면에는 이메일 대신 닉네임을 보인다(정하지 않은 사람은 이메일)
# ---------------------------------------------------------------------------
NICK_MAX = 12
NICKS: dict = {}                     # 이메일 → 닉네임(서버가 알려 준 것)


def clean_nick(v):
    """닉네임 정리 — 서버 rules.ts cleanNick 과 같다. 빈 글이면 ""(지우기), 쓸 수 없으면 None."""
    if not isinstance(v, str):
        return None
    s = " ".join(v.split())
    if not s:
        return ""
    if len(s) > NICK_MAX or any(ch in s for ch in "@<>") or any(ord(ch) < 32 or ord(ch) == 127 for ch in s):
        return None
    return s


CHAT_MAX = 300


def clean_chat(v):
    """채팅 한 줄 정리 — 서버 rules.ts cleanChat 과 같다. 비었거나 300자를 넘으면 None."""
    if not isinstance(v, str):
        return None
    out, run = [], False
    for ch in v:                               # 제어 문자(줄바꿈 포함)는 이어진 것을 빈칸 하나로
        if ord(ch) < 32 or ord(ch) == 127:
            if not run:
                out.append(" ")
            run = True
        else:
            out.append(ch)
            run = False
    s = "".join(out).strip()
    if not s or len(s) > CHAT_MAX:
        return None
    return s


def name(email: str) -> str:
    """화면에 보일 이름 — 닉네임, 없으면 이메일."""
    e = (email or "").strip().lower()
    return NICKS.get(e) or email or ""


def note_nicks(m) -> bool:
    """서버가 준 {이메일: 닉네임} 을 기억한다 → 바뀐 게 있으면 True."""
    changed = False
    if isinstance(m, dict):
        for e, n in m.items():
            e = str(e or "").strip().lower()
            n = clean_nick(n) if isinstance(n, str) else None
            if e and n and NICKS.get(e) != n:
                NICKS[e] = n
                changed = True
    return changed


# ---------------------------------------------------------------------------
# 규칙(서버와 같은 셈 — 화면이 이긴 줄을 그릴 때 쓴다)
# ---------------------------------------------------------------------------
def grid(moves: list) -> dict:
    """{(x, y): 'b'|'w'}"""
    return {(int(m["x"]), int(m["y"])): m["c"] for m in moves or []}


def win_line(moves: list):
    """마지막 수로 다섯(이상)이 되었으면 그 줄의 칸들, 아니면 []. 자유룰(여섯 이상도 이김)."""
    if not moves:
        return []
    last = moves[-1]
    x, y, c = int(last["x"]), int(last["y"]), last["c"]
    g = grid(moves)
    for dx, dy in ((1, 0), (0, 1), (1, 1), (1, -1)):
        line = [(x, y)]
        for s in (1, -1):
            i = 1
            while g.get((x + dx * i * s, y + dy * i * s)) == c:
                line.append((x + dx * i * s, y + dy * i * s))
                i += 1
        if len(line) >= 5:
            return sorted(line)
    return []


def _open_three(line: list) -> bool:
    """한 방향에 '열린 삼' 이 있나 — 한 수 더 두면 양끝이 빈 사(四)가 되는 셋(서버 rules.ts 와 같은 셈).

    line: 놓은 자리를 가운데(5)로 앞뒤 5칸 — 1 = 내 돌, 0 = 빈칸, 2 = 상대 돌 · 판 밖.
    """
    for e in range(1, 10):
        if line[e] != 0:
            continue
        line[e] = 1
        lo = hi = 5
        while lo - 1 >= 0 and line[lo - 1] == 1:
            lo -= 1
        while hi + 1 <= 10 and line[hi + 1] == 1:
            hi += 1
        ok = (lo <= e <= hi and hi - lo + 1 == 4 and lo - 1 >= 0 and hi + 1 <= 10
              and line[lo - 1] == 0 and line[hi + 1] == 0)
        line[e] = 0
        if ok:
            return True
    return False


def forbidden_33(moves: list, x: int, y: int, c: str) -> bool:
    """쌍삼(3·3, v1.58) — 이 수로 열린 삼이 두 방향 이상 생기면 둘 수 없다(흑백 모두).

    이 수로 다섯(이상)이 되면 이기는 수라 괜찮다. 서버가 최종으로 막고(double_three), 화면은 미리 알려 준다.
    """
    g = grid(moves)
    if (x, y) in g:
        return False
    g[(x, y)] = c
    if win_line(list(moves or []) + [{"x": x, "y": y, "c": c}]):
        return False
    threes = 0
    for dx, dy in ((1, 0), (0, 1), (1, 1), (1, -1)):
        line = []
        for k in range(-5, 6):
            px, py = x + dx * k, y + dy * k
            if not (0 <= px < SIZE and 0 <= py < SIZE):
                line.append(2)
                continue
            v = g.get((px, py))
            line.append(0 if v is None else 1 if v == c else 2)
        if _open_three(line):
            threes += 1
    return threes >= 2


def my_color(room: dict, me: str) -> str:
    if me and me == room.get("black"):
        return "b"
    if me and me == room.get("white"):
        return "w"
    return ""


def opponent(room: dict, me: str) -> str:
    if me == room.get("host"):
        return room.get("guest") or ""
    return room.get("host") or ""


def status_text(room: dict, me: str) -> str:
    """방 목록 · 판 위에 쓰는 한 줄."""
    st = room.get("status")
    if st == "waiting":
        if me == room.get("host"):
            inv = room.get("invited") or []
            return "상대를 기다리는 중" + (f" — {', '.join(name(e) for e in inv)} 초대함" if inv else " — 아직 초대 안 함")
        return f"{name(room.get('host'))} 님이 초대했습니다"
    if st == "playing":
        mine = my_color(room, me)
        if not mine:
            return "두는 중"
        return "내 차례" if room.get("turn") == mine else "상대 차례"
    if st == "done":
        w = room.get("winner")
        if w == "draw":
            return "무승부"
        return "내가 이겼습니다 🎉" if w == me else "졌습니다"
    if st == "closed":
        return "닫힌 방"
    return st or ""


def progress(room: dict) -> int:
    """이 판에서 둔 수 — 오목은 수 개수, 다른 게임은 서버가 세는 번호(state.seq, v1.58 · v1.61)."""
    room = room or {}
    if (room.get("game") or "omok") == "omok":
        return len(room.get("moves") or [])
    st = room.get("state")
    try:
        return int(st.get("seq", 0) or 0) if isinstance(st, dict) else 0
    except Exception:
        return 0


def last_by(room: dict) -> str:
    """방금 한 사람 'b' · 'w' (모르면 "") — 한 번 더 하는 게임에서 내가 한 것을 '상대가 두었다' 고 알리지 않게(v1.85)."""
    st = (room or {}).get("state")
    last = st.get("last") if isinstance(st, dict) else None
    return str(last.get("by") or "") if isinstance(last, dict) else ""


def game_name(room: dict) -> str:
    return GAME_NAME.get((room or {}).get("game") or "omok", GAME_NAME["omok"])


def stamp(room: dict) -> tuple:
    """(몇 판째, 그 판에서 몇 번째 수) — '한 판 더' 를 하면 수 번호가 0 부터 다시라 판 번호까지 봐야 앞뒤를 안다(v1.84)."""
    try:
        rnd = int((room or {}).get("round") or 0)
    except Exception:
        rnd = 0
    return rnd, progress(room)


LEAVE_IDLE_H = 24          # 상대 차례인데 이만큼 두지 않은 판은 나가도 진 것이 아니다


def leave_loses(room: dict, me: str, now=None) -> bool:
    """지금 방을 나가면 진 것으로 적히나(v1.84) — 서버 rules.ts leaveLoses 와 같다(정하는 것은 서버)."""
    room = room or {}
    if room.get("status") != "playing" or not room.get("guest") or not progress(room):
        return False
    if room.get("turn") == my_color(room, me):
        return True
    from datetime import datetime, timezone
    try:
        at = datetime.fromisoformat(str(room.get("updated_at") or "").replace("Z", "+00:00"))
        if at.tzinfo is None:
            at = at.replace(tzinfo=timezone.utc)
        idle = ((now or datetime.now(timezone.utc)) - at).total_seconds()
    except Exception:
        return True
    return idle <= LEAVE_IDLE_H * 3600


def record_of(room: dict, me: str):
    """두 사람 사이 전적(v1.54) → (내 승, 내 패, 무) — 서버가 방에 붙여 보낸다. 모르면 None."""
    rec = room.get("record") if isinstance(room, dict) else None
    opp = opponent(room or {}, me)
    if not isinstance(rec, dict) or not me or not opp:
        return None
    wins = rec.get("wins") or {}
    try:
        return int(wins.get(me, 0) or 0), int(wins.get(opp, 0) or 0), int(rec.get("draws", 0) or 0)
    except Exception:
        return None


def record_text(room: dict, me: str) -> str:
    """'전적 3승 2패' (무승부가 있으면 '· 1무'). 처음 만난 상대면 '첫 대결'."""
    r = record_of(room, me)
    if r is None:
        return ""
    w, l, d = r
    if w == l == d == 0:
        return "첫 대결"
    return f"전적 {w}승 {l}패" + (f" {d}무" if d else "")


def error_text(code: str) -> str:
    return NETWORK_ERRORS.get(code, f"서버 오류({code})" if code else "서버에 닿지 못했습니다")


# ---------------------------------------------------------------------------
# 서버 부르기
# ---------------------------------------------------------------------------
class OmokError(Exception):
    def __init__(self, code: str):
        super().__init__(error_text(code))
        self.code = code


def call(auth, action: str, post=None, **kw) -> dict:
    """오목 서버에 한 번 묻는다(일꾼 스레드에서). 실패하면 OmokError."""
    if post is None:
        from . import net
        post = net.http().post
    token = auth.valid_token()
    body = dict(kw, action=action)
    try:
        r = post(config.OMOK_URL, json=body, timeout=15,
                 headers={"x-google-token": token, "apikey": config.OMOK_KEY,
                          "Content-Type": "application/json"})
    except Exception:
        raise OmokError("")
    try:
        j = r.json() or {}
    except Exception:
        j = {}
    if r.status_code != 200 or j.get("error"):
        raise OmokError(str(j.get("error") or r.status_code))
    return j


class Caller(QObject):
    """서버 부르기를 뒤에서 하고 결과를 화면 스레드로 — done(이름표, 결과 dict, 오류 글)."""

    done = Signal(str, object, str)

    def __init__(self, auth, parent=None):
        super().__init__(parent)
        self.auth = auth

    def run(self, tag: str, action: str, **kw):
        rid = str(kw.get("room") or "")            # 어느 방에 시킨 것인지(실패했을 때 그 방을 고친다, v1.84)

        def work():
            try:
                self.done.emit(tag, call(self.auth, action, **kw), "")
            except OmokError as e:
                self.done.emit(tag, {"code": e.code, "asked": rid}, str(e))
            except Exception as e:                 # 토큰 갱신 실패 등
                self.done.emit(tag, {"code": "", "asked": rid}, str(e) or "서버에 닿지 못했습니다")
        threading.Thread(target=work, daemon=True).start()


# ---------------------------------------------------------------------------
# 실시간 연결(Supabase Realtime — 피닉스 채널 웹소켓)
# ---------------------------------------------------------------------------
class RealtimeLink(QObject):
    """채널에 들어가 서버가 보내는 'room' 을 받는다. 끊기면 저절로 다시 붙는다.

    message(채널, 이벤트, 내용) · state('연결됨' / '다시 연결하는 중…')
    """

    message = Signal(str, str, object)
    state = Signal(bool)
    BACKOFF = (1, 2, 4, 8, 15, 30)

    def __init__(self, parent=None, socket_factory=None):
        super().__init__(parent)
        self._factory = socket_factory
        self._ws = None
        self._topics: set = set()
        self._ref = 0
        self._tries = 0
        self._open = False
        self._closing = False
        self._unheard = False                     # 심장박동을 보내고 아직 아무 말도 못 들었다(v1.84)
        self._beat = QTimer(self)
        self._beat.timeout.connect(self._heartbeat)
        self._retry = QTimer(self)
        self._retry.setSingleShot(True)
        self._retry.timeout.connect(self.connect_now)

    @property
    def connected(self) -> bool:
        return self._open

    def _new_socket(self):
        if self._factory is not None:
            return self._factory()
        from PySide6.QtNetwork import QNetworkProxyFactory
        from PySide6.QtWebSockets import QWebSocket
        QNetworkProxyFactory.setUseSystemConfiguration(True)     # 회사 PC 의 프록시 설정을 따른다
        return QWebSocket()

    def connect_now(self):
        if self._ws is not None and self._open:
            return
        self._closing = False
        if self._ws is None:
            ws = self._new_socket()
            ws.connected.connect(self._on_open)
            ws.disconnected.connect(self._on_close)
            ws.textMessageReceived.connect(self._on_text)
            self._ws = ws
        self._ws.open(QUrl(config.OMOK_RT_URL))

    def close(self):
        self._closing = True
        self._beat.stop()
        self._retry.stop()
        if self._ws is not None:
            try:
                self._ws.close()
            except Exception:
                pass

    def join(self, topic: str):
        if not topic or topic in self._topics:
            return
        self._topics.add(topic)
        if self._open:
            self._send_join(topic)

    def leave(self, topic: str):
        if topic in self._topics:
            self._topics.discard(topic)
            if self._open:
                self._send("realtime:" + topic, "phx_leave", {})

    def _next_ref(self) -> str:
        self._ref += 1
        return str(self._ref)

    def _send(self, topic: str, event: str, payload) -> None:
        if self._ws is None:
            return
        self._ws.sendTextMessage(json.dumps({"topic": topic, "event": event, "payload": payload,
                                             "ref": self._next_ref()}, ensure_ascii=False))

    def _send_join(self, topic: str):
        self._send("realtime:" + topic, "phx_join", {"config": {
            "broadcast": {"self": False, "ack": False}, "presence": {"key": ""}, "private": False}})

    def broadcast(self, topic: str, event: str, payload) -> None:
        """같은 채널의 상대에게 바로(서버를 거치지 않는다 — '접속 중' 신호처럼 저장할 필요 없는 것만)."""
        if self._open and topic in self._topics:
            self._send("realtime:" + topic, "broadcast", {"type": "broadcast", "event": event, "payload": payload})

    def _on_open(self):
        self._open = True
        self._unheard = False
        self._tries = 0
        for t in sorted(self._topics):
            self._send_join(t)
        self._beat.start(25 * 1000)
        self.state.emit(True)

    def _on_close(self):
        was = self._open
        self._open = False
        self._beat.stop()
        if was:
            self.state.emit(False)
        if self._closing:
            return
        wait = self.BACKOFF[min(self._tries, len(self.BACKOFF) - 1)] + random.random()
        self._tries += 1
        self._retry.start(int(wait * 1000))

    def _heartbeat(self):
        """25초마다 — 지난번에 보낸 것에 답이 없었으면 죽은 연결이다(절전에서 깬 뒤 등) → 끊고 다시 붙는다(v1.84)."""
        if self._unheard and self._open:
            self._unheard = False
            ws = self._ws
            try:
                (getattr(ws, "abort", None) or ws.close)()
            except Exception:
                pass
            if self._open:                        # 끊겼다는 신호가 안 오면 여기서
                self._on_close()
            return
        self._unheard = True
        self._send("phoenix", "heartbeat", {})

    def _rejoin(self, topic: str):
        if self._open and topic in self._topics:
            self._send_join(topic)

    def _on_text(self, text: str):
        self._unheard = False
        try:
            m = json.loads(text)
        except Exception:
            return
        topic = str(m.get("topic") or "")
        if not topic.startswith("realtime:"):
            return
        topic = topic[len("realtime:"):]
        if m.get("event") in ("phx_error", "phx_close") and topic in self._topics:
            QTimer.singleShot(3000, lambda t=topic: self._rejoin(t))     # 서버가 채널만 닫았다 — 다시 들어간다
        if m.get("event") == "broadcast":
            p = m.get("payload") or {}
            self.message.emit(topic, str(p.get("event") or ""), p.get("payload"))


# ---------------------------------------------------------------------------
# 이 PC 에 적어 두는 것 — 한 번이라도 열어 봤나(그 뒤로는 켤 때 초대함을 듣는다) · 최근 상대
# ---------------------------------------------------------------------------
def prefs_path():
    return config.base_dir() / "omok.json"


def load_prefs() -> dict:
    try:
        o = json.loads(prefs_path().read_text(encoding="utf-8")) or {}
    except Exception:
        o = {}
    recent = [str(e).strip().lower() for e in (o.get("recent") or []) if str(e).strip()]
    return {"seen": bool(o.get("seen")), "recent": recent[:20], "opacity": clamp_opacity(o.get("opacity", 100))}


def clamp_opacity(v) -> int:
    """오목 창 투명도(v1.51) — 불투명도 % (OPACITY_MIN~100). 너무 옅으면 창을 잃어버린다."""
    try:
        v = int(v)
    except Exception:
        v = 100
    return max(OPACITY_MIN, min(100, v))


def save_prefs(p: dict) -> None:
    try:
        prefs_path().write_text(json.dumps({"seen": bool(p.get("seen")), "recent": list(p.get("recent") or [])[:20],
                                            "opacity": clamp_opacity(p.get("opacity", 100))},
                                           ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def split_emails(text: str) -> list:
    """'a@x.com, b@y.com; c@z.com' → 소문자 · 겹침 없이."""
    out = []
    for part in (text or "").replace(";", ",").replace("\n", ",").replace(" ", ",").split(","):
        e = part.strip().lower()
        if e and e not in out:
            out.append(e)
    return out


def looks_email(e: str) -> bool:
    if not e or len(e) > 200 or e.count("@") != 1:
        return False
    user, dom = e.split("@")
    return bool(user) and "." in dom and not dom.startswith(".") and not dom.endswith(".")


def member_emails(auth, get=None) -> list:
    """초대 고르기 — 일정관리기를 쓰는 회원 이메일(나 · 제한된 계정 빼고, v1.50). 못 받으면 OmokError("members")."""
    from . import members
    try:
        if get is None:
            from . import net
            get = net.http().get
        r = get(members.URL, params={"emails": "1"}, headers=dict(auth._headers()), timeout=20)
        if getattr(r, "status_code", 0) != 200:
            raise ValueError(r.status_code)
        out = []
        for e in (r.json() or {}).get("emails") or []:
            e = str(e or "").strip().lower()
            if e and e not in out:
                out.append(e)
        return out
    except Exception:
        raise OmokError("members")


def trophy_path():
    """승리 화면 사진(v1.53) — 서버에서 한 번 받아 이 PC 에 둔다(앱 · 저장소에는 넣지 않는다)."""
    return config.base_dir() / "omok_win.jpg"


def fetch_trophy(auth, post=None) -> bytes:
    """오목 서버에서 승리 사진을 받아 저장한다 → 그림 바이트. 못 받으면 OmokError."""
    import base64
    j = call(auth, "trophy", post=post)
    try:
        data = base64.b64decode(str(j.get("image") or ""), validate=True)
    except Exception:
        raise OmokError("trophy")
    if len(data) < 100:
        raise OmokError("trophy")
    try:
        trophy_path().write_bytes(data)
    except Exception:
        pass
    return data


def cached_trophy() -> bytes:
    try:
        b = trophy_path().read_bytes()
        return b if len(b) >= 100 else b""
    except Exception:
        return b""


# ---------------------------------------------------------------------------
# 날짜 글자 세 번 누르기(숨은 메뉴)
# ---------------------------------------------------------------------------
class TripleClick(QObject):
    """위젯을 짧은 사이(WINDOW 초)에 세 번 누르면 callback().

    Qt 는 두 번째 누름을 '더블클릭' 으로 보낸다 — 누름 · 더블클릭을 모두 센다.
    """

    WINDOW = 0.7

    def __init__(self, widget, callback, clock=None):
        super().__init__(widget)
        self._cb = callback
        self._clock = clock or time.monotonic
        self._hits: list = []
        widget.installEventFilter(self)

    def hit(self) -> bool:
        now = self._clock()
        self._hits = [t for t in self._hits if now - t <= self.WINDOW] + [now]
        if len(self._hits) >= 3:
            self._hits = []
            self._cb()
            return True
        return False

    def eventFilter(self, obj, ev):
        if ev.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick):
            try:
                from PySide6.QtCore import Qt
                if ev.button() != Qt.LeftButton:
                    return False
            except Exception:
                pass
            self.hit()
        return False


# ---------------------------------------------------------------------------
# 오목 살림(창을 닫아도 남는다 — 초대 · 내 차례를 트레이로 알린다)
# ---------------------------------------------------------------------------
class Hub(QObject):
    """내 방 목록 · 실시간 연결 · 서버 부르기를 한곳에서.

    ready()                  — 처음 인사(hello)가 끝났다(me · 방 목록이 찼다)
    rooms_changed()          — 목록이 바뀌었다
    room_changed(방)         — 한 방이 바뀌었다(판 · 상태)
    invited(방)              — 새로 초대받았다
    my_turn(방)              — 상대가 두어 내 차례가 됐다
    failed(이름표, 오류 글, 코드)
    presence(방 id)          — 상대가 '접속 중' 신호를 보냈다
    created(방)              — 내가 만든 방(창이 그 방을 고른다)
    members_ready(오류 글)   — 초대 고르기용 회원 목록을 받았다(빈 글이면 성공)
    """

    ready = Signal()
    rooms_changed = Signal()
    room_changed = Signal(object)
    invited = Signal(object)
    my_turn = Signal(object)
    failed = Signal(str, str, str)
    presence = Signal(str)
    link_state = Signal(bool)
    created = Signal(object)
    members_ready = Signal(str)              # 회원 목록을 받았다(오류면 그 글)
    nicks_changed = Signal()                 # 닉네임을 새로 알았다(v1.63) — 이름을 다시 그린다
    chat_changed = Signal(str)               # 방 id — 그 방 채팅이 바뀌었다(v1.64)
    chat_in = Signal(str, object)            # 방 id, 메시지 — 상대가 채팅을 보냈다(v1.64)
    trophy_ready = Signal()                  # 승리 사진을 받았다(v1.53)
    ONLINE_SEC = 25
    HELLO_RETRY = (5, 10, 20, 40, 60, 120, 300)     # 첫 인사가 실패하면 이만큼씩 쉬고 다시(초, v1.84)

    def __init__(self, auth, parent=None, link=None, caller=None, clock=None):
        super().__init__(parent)
        self.auth = auth
        self.me = ""
        self.nick = ""                         # 내 닉네임(v1.63)
        self.chats: dict = {}                  # 방 id → [{id, from, text, at}](v1.64 — 오래된 것부터)
        self.inbox = ""
        self.rooms: dict = {}
        self.members: list = []                # 일정관리기 회원 이메일(초대 고르기, v1.50 — 누구나)
        self._members_busy = False
        self.member_fetch = member_emails      # 검사가 바꿔 끼운다
        self.trophy_fetch = fetch_trophy       # 검사가 바꿔 끼운다
        self._trophy_busy = False
        self.prefs = load_prefs()
        self._seen: dict = {}                  # 방 id → 상대 신호를 받은 때
        self._clock = clock or time.monotonic
        self.started = False
        self.fail_room = ""                    # 방금 실패한 일이 어느 방 것이었나(failed 를 받는 동안만 본다)
        self._hello_out = False                # 인사를 보내고 답을 기다리는 중
        self._hello_tries = 0
        self._hello_timer = QTimer(self)
        self._hello_timer.setSingleShot(True)
        self._hello_timer.timeout.connect(self.refresh)
        self.link = link if link is not None else RealtimeLink(self)
        self.caller = caller if caller is not None else Caller(auth, self)
        self.caller.done.connect(self._on_done)
        self.link.message.connect(self._on_message)
        self.link.state.connect(self._on_link)

    # ---- 시작 · 멈춤
    def start(self):
        if self.started:
            return
        self.started = True
        self.refresh()
        self.link.connect_now()

    def stop(self):
        self.started = False
        self._hello_timer.stop()
        self.link.close()

    def mark_seen(self):
        if not self.prefs.get("seen"):
            self.prefs["seen"] = True
            save_prefs(self.prefs)

    # ---- 서버에 시키기
    def act(self, action: str, **kw):
        self.caller.run("act:" + action, action, **kw)

    def refresh(self):
        self._hello_timer.stop()
        self._hello_out = True
        self.caller.run("hello", "hello")

    def _hello_failed(self):
        """인사가 실패했다 — 조금 쉬고 다시(켠 직후 인터넷이 아직이어도 초대를 받게, v1.84)."""
        self._hello_out = False
        if not self.started:
            return
        wait = self.HELLO_RETRY[min(self._hello_tries, len(self.HELLO_RETRY) - 1)]
        self._hello_tries += 1
        self._hello_timer.start(wait * 1000)

    def set_nick(self, nick: str):
        """내 닉네임을 정한다(빈 글이면 지운다) → 서버 답이 오면 nicks_changed. 못 쓰는 글이면 OmokError 를 바로."""
        n = clean_nick(nick)
        if n is None:
            raise OmokError("nick_bad")
        self.caller.run("nick", "nick_set", nick=n)

    # ---- 채팅(v1.64)
    def load_chat(self, rid: str):
        """그 방 채팅(최근 100)을 받는다 → chat_changed."""
        if rid:
            self.caller.run("chat:" + rid, "chat_list", room=rid)

    def send_chat(self, rid: str, text: str):
        """채팅 보내기 — 못 쓰는 글이면 OmokError 를 바로."""
        t = clean_chat(text)
        if t is None:
            raise OmokError("chat_bad")
        self.caller.run("chatsend", "chat_send", room=rid, text=t)

    def _add_chat(self, rid: str, m) -> bool:
        if not rid or not isinstance(m, dict) or m.get("id") is None:
            return False
        lst = self.chats.setdefault(rid, [])
        if any(x.get("id") == m.get("id") for x in lst):
            return False                         # 방 채널 · 초대함 두 곳으로 와서 같은 것이 두 번
        lst.append({"id": m.get("id"), "from": str(m.get("from") or "").lower(), "text": str(m.get("text") or ""),
                    "at": str(m.get("at") or "")})
        lst.sort(key=lambda x: (str(x.get("at")), int(x.get("id") or 0)))
        del lst[:-200]
        return True

    def load_nicks(self, emails=None):
        """초대 고르기에 보일 사람들의 닉네임을 묻는다(이미 아는 이메일만)."""
        es = [e for e in (emails if emails is not None else self.candidates()) if looks_email(e)][:300]
        if es:
            self.caller.run("nicks", "nicks", emails=es)

    # ---- 목록
    def sorted_rooms(self) -> list:
        def rank(r):
            st = r.get("status")
            mine = my_color(r, self.me)
            if st == "waiting" and self.me in (r.get("invited") or []):
                return 0                        # 나를 초대한 방
            if st == "playing" and mine and r.get("turn") == mine:
                return 1                        # 내 차례
            return {"playing": 2, "waiting": 3, "done": 4}.get(st, 5)
        rows = sorted(self.rooms.values(), key=lambda r: str(r.get("updated_at") or ""), reverse=True)
        return sorted(rows, key=rank)

    def load_members(self, force: bool = False):
        """회원 이메일을 뒤에서 받는다 → members_ready."""
        if self._members_busy or (self.members and not force):
            return
        self._members_busy = True

        def work():
            err = ""
            try:
                self.members = list(self.member_fetch(self.auth))
            except OmokError as e:
                err = str(e)
            except Exception:
                err = error_text("members")
            self._members_busy = False
            self.members_ready.emit(err)
            if not err:
                self.load_nicks()
        threading.Thread(target=work, daemon=True).start()

    def trophy(self) -> bytes:
        """승리 사진(없으면 b"" — 그때는 뒤에서 받아 두고 trophy_ready)."""
        b = cached_trophy()
        if not b:
            self.load_trophy()
        return b

    def load_trophy(self):
        if self._trophy_busy or cached_trophy():
            return
        self._trophy_busy = True

        def work():
            try:
                self.trophy_fetch(self.auth)
                ok = True
            except Exception:
                ok = False
            self._trophy_busy = False
            if ok:
                self.trophy_ready.emit()
        threading.Thread(target=work, daemon=True).start()

    def invites(self) -> list:
        """나를 초대해 둔(아직 아무도 안 들어온) 방."""
        return [r for r in self.sorted_rooms()
                if r.get("status") == "waiting" and self.me in (r.get("invited") or [])]

    def candidates(self) -> list:
        out = []
        for e in list(self.prefs.get("recent") or []) + list(self.members or []):
            e = (e or "").strip().lower()
            if e and e != self.me and e not in out:
                out.append(e)
        return out

    def online(self, room_id: str) -> bool:
        t = self._seen.get(room_id)
        return t is not None and self._clock() - t <= self.ONLINE_SEC

    def say_here(self, room: dict, ask: bool = False):
        """이 방을 보고 있다고 상대에게(저장하지 않는 신호)."""
        if room and room.get("topic"):
            self.link.broadcast(room["topic"], "here", {"who": self.me, "ask": bool(ask)})

    # ---- 방 하나 반영
    def _plays(self, room: dict) -> bool:
        return self.me in (room.get("host"), room.get("guest"))

    def apply(self, room: dict, quiet: bool = False):
        if not isinstance(room, dict) or not room.get("id"):
            return
        rid = room["id"]
        old = self.rooms.get(rid)
        if old and str(old.get("updated_at") or "") > str(room.get("updated_at") or ""):
            return                               # 늦게 온 옛 소식
        mine_now = self._plays(room) or self.me in (room.get("invited") or [])
        if room.get("status") == "closed" or not mine_now:
            self.chats.pop(rid, None)
            if old is not None:
                self.rooms.pop(rid, None)
                self.link.leave(room.get("topic") or "")
                self.room_changed.emit(room)
                self.rooms_changed.emit()
            return
        self.rooms[rid] = room
        named = note_nicks(room.get("nicks"))
        if self._plays(room):
            self.link.join(room.get("topic") or "")
            opp = opponent(room, self.me)
            if opp and opp not in (self.prefs.get("recent") or [])[:1]:
                rec = [opp] + [e for e in (self.prefs.get("recent") or []) if e != opp]
                self.prefs["recent"] = rec[:20]
                save_prefs(self.prefs)
        if not quiet:
            was_inv = bool(old) and self.me in (old.get("invited") or [])
            if room.get("status") == "waiting" and self.me in (room.get("invited") or []) and not was_inv:
                self.invited.emit(room)
            mine = my_color(room, self.me)
            if (room.get("status") == "playing" and mine and room.get("turn") == mine
                    and progress(room) and last_by(room) != mine and (old is None or stamp(old) != stamp(room))):
                self.my_turn.emit(room)
        self.room_changed.emit(room)             # 움직임부터(이름을 다시 그리면 창이 이 수를 '이미 본 것' 으로 안다)
        if named:
            self.nicks_changed.emit()
        self.rooms_changed.emit()

    def drop(self, rid: str):
        self.chats.pop(rid, None)
        r = self.rooms.pop(rid, None)
        if r is not None:
            if self._plays(r):
                self.link.leave(r.get("topic") or "")
            r = dict(r, status="closed")
            self.room_changed.emit(r)
            self.rooms_changed.emit()

    # ---- 서버 답
    def _on_done(self, tag: str, res, err: str):
        res = res or {}
        if err:
            if tag == "hello":
                self._hello_failed()
            self.fail_room = str(res.get("asked") or "")
            self.failed.emit(tag, err, str(res.get("code") or ""))
            self.fail_room = ""
            return
        if tag == "nick":
            n = clean_nick(res.get("nick")) or ""
            self.nick = n
            if n:
                NICKS[self.me] = n
            else:
                NICKS.pop(self.me, None)
            self.nicks_changed.emit()
            self.rooms_changed.emit()
            return
        if tag.startswith("chat:"):
            rid = tag[5:]
            if rid in self.rooms:
                self.chats[rid] = []
                for m in res.get("chat") or []:
                    self._add_chat(rid, m)
                self.chat_changed.emit(rid)
            return
        if tag == "chatsend":
            m = res.get("message")
            if isinstance(m, dict) and self._add_chat(str(m.get("room") or ""), m):
                self.chat_changed.emit(str(m.get("room")))
            return
        if tag == "nicks":
            if note_nicks(res.get("nicks")):
                self.nicks_changed.emit()
            return
        if tag == "hello":
            self._hello_out = False
            self._hello_tries = 0
            self._hello_timer.stop()
            self.me = str(res.get("email") or "").lower()
            self.nick = clean_nick(res.get("nick")) or ""
            if self.nick:
                NICKS[self.me] = self.nick
            else:
                NICKS.pop(self.me, None)
            self.inbox = str(res.get("inbox") or "")
            fresh = {r["id"]: r for r in (res.get("rooms") or []) if isinstance(r, dict) and r.get("id")}
            for rid in [k for k in self.rooms if k not in fresh]:
                self.drop(rid)
            for r in fresh.values():
                self.apply(r, quiet=True)
            if self.inbox:
                self.link.join(self.inbox)
            self.rooms_changed.emit()
            self.ready.emit()
            self.load_members()
            self.load_trophy()                   # 승리 화면 사진 — 처음 한 번만 받아 둔다
            return
        if isinstance(res.get("room"), dict):
            self.apply(res["room"], quiet=True)
            if tag == "act:create":
                self.created.emit(res["room"])

    def _on_message(self, topic: str, event: str, payload):
        if event == "room" and isinstance(payload, dict):
            self.apply(payload)
        elif event == "chat" and isinstance(payload, dict):
            rid = str(payload.get("room") or "")
            if rid in self.rooms and self._add_chat(rid, payload):
                self.chat_changed.emit(rid)
                if str(payload.get("from") or "").lower() != self.me:
                    self.chat_in.emit(rid, payload)
        elif event == "here" and isinstance(payload, dict):
            who = str(payload.get("who") or "").lower()
            for r in self.rooms.values():
                if r.get("topic") == topic and who and who != self.me and who == opponent(r, self.me):
                    self._seen[r["id"]] = self._clock()
                    self.presence.emit(r["id"])
                    if payload.get("ask"):
                        self.say_here(r)
                    break

    def _on_link(self, up: bool):
        self.link_state.emit(up)
        if up and self.started and not self._hello_out:
            self.refresh()                       # 끊긴 사이 놓친 수를 다시 받는다(첫 인사가 실패했으면 그것도)
