"""v1.49 — 숨은 오목: 규칙 · 서버 부르기 · 실시간 연결 · 살림(Hub) · 창 · 날짜 세 번 누르기(가짜 서버로)."""
import pathlib as _pl
_ROOT = _pl.Path(__file__).resolve().parents[2]
import sys as _sys
_sys.path.insert(0, str(_ROOT / "python"))
import json
import os
import tempfile

FAIL = []


def ok(name, cond, extra=""):
    print(("  OK  " if cond else "  ** FAIL ** ") + name + (("  " + str(extra)) if extra else ""))
    if not cond:
        FAIL.append(name)


os.environ["APPDATA"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QObject, QPoint, Qt, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402
app = QApplication.instance() or QApplication([])
from planner import config, desk_palette as pal, omok, theme  # noqa: E402

SRC = _ROOT / "python" / "planner"
A, B, C = "a@example.com", "b@example.com", "c@example.com"


def mv(*pts):
    return [{"x": x, "y": y, "c": c} for x, y, c in pts]


print("[1] 규칙")
ok("가로 다섯 — 이긴 줄", omok.win_line(mv((1, 1, "b"), (2, 1, "b"), (3, 1, "b"), (4, 1, "b"), (5, 1, "b")))
   == [(1, 1), (2, 1), (3, 1), (4, 1), (5, 1)])
ok("가운데에 놓아 다섯(양쪽으로 센다)", len(omok.win_line(mv((1, 1, "b"), (2, 2, "b"), (4, 4, "b"), (5, 5, "b"),
                                                     (3, 3, "b")))) == 5)
ok("여섯도 이긴다(자유룰)", len(omok.win_line(mv(*[(i, 7, "w") for i in (0, 1, 2, 4, 5)], (3, 7, "w")))) == 6)
ok("넷은 아니다 · 다른 색이 끼면 아니다",
   omok.win_line(mv((1, 1, "b"), (2, 1, "b"), (3, 1, "b"), (4, 1, "b"))) == []
   and omok.win_line(mv((1, 1, "b"), (2, 1, "b"), (3, 1, "w"), (4, 1, "b"), (5, 1, "b"), (6, 1, "b"))) == [])
ok("역대각선", len(omok.win_line(mv(*[(i, 10 - i, "b") for i in range(5)]))) == 5)
room = {"id": "r1", "host": A, "guest": B, "black": B, "white": A, "status": "playing", "turn": "b",
        "moves": [], "invited": [], "updated_at": "2026-11-30T01:00:00Z", "topic": "omok-room-r1"}
ok("내 색 · 상대", omok.my_color(room, A) == "w" and omok.my_color(room, B) == "b"
   and omok.opponent(room, A) == B and omok.opponent(room, B) == A)
ok("상태 글", omok.status_text(room, B) == "내 차례" and omok.status_text(room, A) == "상대 차례"
   and omok.status_text(dict(room, status="done", winner=A), A).startswith("내가 이겼")
   and omok.status_text(dict(room, status="done", winner=A), B) == "졌습니다"
   and omok.status_text(dict(room, status="done", winner="draw"), B) == "무승부"
   and omok.status_text({"status": "waiting", "host": A, "invited": [B]}, B) == f"{A} 님이 초대했습니다"
   and "초대함" in omok.status_text({"status": "waiting", "host": A, "invited": [B]}, A))
ok("이메일 나누기 · 확인", omok.split_emails("B@Example.com, c@example.com;b@example.com\nd@x.kr")
   == [B, C, "d@x.kr"] and omok.looks_email(B) and not omok.looks_email("b@x") and not omok.looks_email("a@@b.c"))
ok("서버 판단과 같은 규칙(서버도 다섯 이상 · 15칸 — rules.ts)", "n >= 5" in (_ROOT / "supabase/functions/omok/rules.ts")
   .read_text(encoding="utf-8") and omok.SIZE == 15)

print("\n[2] 서버 부르기")


class Auth:
    def valid_token(self):
        return "tok-123"


class Resp:
    def __init__(self, code, j):
        self.status_code, self._j = code, j

    def json(self):
        return self._j


sent = []


def post_ok(url, json=None, timeout=0, headers=None):
    sent.append((url, json, headers))
    return Resp(200, {"room": {"id": "x"}})


res = omok.call(Auth(), "move", post=post_ok, room="x", x=3, y=4)
ok("주소 · 몸 · 머리(구글 토큰 · 공개 열쇠)", sent[0][0] == config.OMOK_URL
   and sent[0][1] == {"room": "x", "x": 3, "y": 4, "action": "move"}
   and sent[0][2]["x-google-token"] == "tok-123" and sent[0][2]["apikey"] == config.OMOK_KEY and res["room"]["id"] == "x")
try:
    omok.call(Auth(), "move", post=lambda *a, **k: Resp(409, {"error": "turn"}))
    ok("오류 코드 → OmokError", False)
except omok.OmokError as e:
    ok("오류 코드 → OmokError(한국말)", e.code == "turn" and str(e) == "상대 차례입니다.")


def boom(*a, **k):
    raise OSError("down")


try:
    omok.call(Auth(), "hello", post=boom)
    ok("인터넷이 안 되면", False)
except omok.OmokError as e:
    ok("인터넷이 안 되면 '닿지 못했습니다'", e.code == "" and "닿지 못했" in str(e))
ok("주소 · 열쇠는 공개용(서비스 열쇠 아님)", config.OMOK_KEY.startswith("sb_publishable_")
   and config.OMOK_RT_URL.startswith("wss://tviswxsnhmsgwbujrlbk.supabase.co/realtime/v1/websocket?apikey=")
   and config.OMOK_URL.endswith("/functions/v1/omok"))

print("\n[3] 실시간 연결(가짜 웹소켓)")


class FakeWS(QObject):
    connected = Signal()
    disconnected = Signal()
    textMessageReceived = Signal(str)

    def __init__(self):
        super().__init__()
        self.opened, self.out, self.closed = [], [], 0

    def open(self, url):
        self.opened.append(url.toString())

    def sendTextMessage(self, t):
        self.out.append(json.loads(t))

    def close(self):
        self.closed += 1


socks = []
link = omok.RealtimeLink(socket_factory=lambda: socks.append(FakeWS()) or socks[-1])
link.join("omok-inbox-abc")
link.connect_now()
ws = socks[0]
ok("열 주소", ws.opened == [config.OMOK_RT_URL])
ok("열리기 전엔 보내지 않는다", ws.out == [])
states = []
link.state.connect(states.append)
ws.connected.emit()
ok("열리면 들어간다(phx_join · 공개 채널)", ws.out and ws.out[0]["topic"] == "realtime:omok-inbox-abc"
   and ws.out[0]["event"] == "phx_join" and ws.out[0]["payload"]["config"]["private"] is False
   and states == [True] and link.connected)
link.join("omok-room-r1")
ok("열린 뒤 들어가는 방도 바로", ws.out[-1]["topic"] == "realtime:omok-room-r1")
got = []
link.message.connect(lambda t, e, p: got.append((t, e, p)))
ws.textMessageReceived.emit(json.dumps({"topic": "realtime:omok-room-r1", "event": "broadcast", "ref": None,
                                        "payload": {"type": "broadcast", "event": "room", "payload": {"id": "r1"}}}))
ws.textMessageReceived.emit(json.dumps({"topic": "phoenix", "event": "phx_reply", "payload": {}}))
ws.textMessageReceived.emit("not json")
ok("방송을 받아 넘긴다(다른 것은 버린다)", got == [("omok-room-r1", "room", {"id": "r1"})])
link.broadcast("omok-room-r1", "here", {"who": A})
ok("상대에게 '보고 있음'", ws.out[-1]["event"] == "broadcast" and ws.out[-1]["payload"]["event"] == "here")
link._heartbeat()
ok("25초마다 심장박동", ws.out[-1]["topic"] == "phoenix" and ws.out[-1]["event"] == "heartbeat"
   and link._beat.interval() == 25000)
n = len(ws.out)
ws.disconnected.emit()
ok("끊기면 알리고 다시 붙을 준비(1초 남짓)", states[-1] is False and not link.connected
   and link._retry.isActive() and 900 <= link._retry.remainingTime() <= 2000)     # 1~2초(검사가 몇 ms 늦게 읽어도)
link.connect_now()
ws.connected.emit()
joined = [m["topic"] for m in ws.out[n:] if m["event"] == "phx_join"]
ok("다시 붙으면 방 · 초대함에 다시 들어간다", sorted(joined) == ["realtime:omok-inbox-abc", "realtime:omok-room-r1"])
link.leave("omok-room-r1")
ok("방을 나가면 phx_leave", ws.out[-1]["event"] == "phx_leave")
link.close()
ws.disconnected.emit()
ok("닫으면 다시 붙지 않는다", not link._retry.isActive() and ws.closed == 1)
for _ in range(10):
    link._on_close()
ok("다시 붙는 간격은 30초 남짓에서 멈춘다", link.BACKOFF[-1] == 30)

print("\n[4] 살림(Hub)")


class FakeCaller(QObject):
    done = Signal(str, object, str)

    def __init__(self):
        super().__init__()
        self.calls = []

    def run(self, tag, action, **kw):
        self.calls.append((tag, action, kw))


class FakeLink(QObject):
    message = Signal(str, str, object)
    state = Signal(bool)

    def __init__(self):
        super().__init__()
        self.topics, self.sent, self.connected, self.opened = set(), [], False, 0

    def connect_now(self):
        self.opened += 1

    def close(self):
        self.connected = False

    def join(self, t):
        if t:
            self.topics.add(t)

    def leave(self, t):
        self.topics.discard(t)

    def broadcast(self, t, e, p):
        self.sent.append((t, e, p))


clock = [100.0]
fc, fl = FakeCaller(), FakeLink()
hub = omok.Hub(Auth(), link=fl, caller=fc, clock=lambda: clock[0])
ev = {"ready": 0, "invited": [], "turn": [], "created": []}
hub.ready.connect(lambda: ev.__setitem__("ready", ev["ready"] + 1))
hub.invited.connect(lambda r: ev["invited"].append(r["id"]))
hub.my_turn.connect(lambda r: ev["turn"].append(r["id"]))
hub.created.connect(lambda r: ev["created"].append(r["id"]))
hub.start()
hub.start()
ok("시작 — 인사 한 번 · 연결 한 번", fc.calls == [("hello", "hello", {})] and fl.opened == 1)
waiting = {"id": "w1", "host": C, "guest": None, "invited": [A], "status": "waiting", "moves": [],
           "updated_at": "2026-11-30T00:00:00Z", "topic": "omok-room-w1"}
fc.done.emit("hello", {"email": A, "inbox": "omok-inbox-aaa", "rooms": [room, waiting]}, "")
ok("인사 — 나 · 초대함 · 방(내가 두는 방에만 들어간다)", hub.me == A and "omok-inbox-aaa" in fl.topics
   and "omok-room-r1" in fl.topics and "omok-room-w1" not in fl.topics and ev["ready"] == 1)
ok("처음 받은 목록으로는 알리지 않는다", ev["invited"] == [] and ev["turn"] == [])
ok("목록 순서 — 나를 초대한 방이 먼저", [r["id"] for r in hub.sorted_rooms()] == ["w1", "r1"])
new_inv = dict(waiting, id="w2", host=B, topic="omok-room-w2", updated_at="2026-11-30T02:00:00Z")
fl.message.emit("omok-inbox-aaa", "room", new_inv)
ok("초대함으로 새 초대 → 알림", ev["invited"] == ["w2"] and "w2" in hub.rooms)
fl.message.emit("omok-inbox-aaa", "room", dict(new_inv, updated_at="2026-11-30T02:00:01Z"))
ok("같은 초대를 또 알리지 않는다", ev["invited"] == ["w2"])
moved = dict(room, moves=mv((7, 7, "b")), turn="w", updated_at="2026-11-30T01:00:05Z")
fl.message.emit("omok-room-r1", "room", moved)
ok("상대가 두면 '내 차례' 알림", ev["turn"] == ["r1"] and hub.rooms["r1"]["turn"] == "w")
fl.message.emit("omok-room-r1", "room", dict(room, updated_at="2026-11-30T00:59:00Z"))
ok("늦게 온 옛 소식은 버린다", len(hub.rooms["r1"]["moves"]) == 1)
fl.message.emit("omok-room-r1", "room", dict(moved, moves=mv((7, 7, "b"), (8, 8, "w")), turn="b",
                                             updated_at="2026-11-30T01:00:06Z"))
ok("내가 둔 수로는 알리지 않는다", ev["turn"] == ["r1"])
taken = dict(new_inv, guest=C, invited=[], status="playing", updated_at="2026-11-30T03:00:00Z")
fl.message.emit("omok-inbox-aaa", "room", taken)
ok("다른 사람이 먼저 들어간 방은 목록에서 빠진다", "w2" not in hub.rooms)
fl.message.emit("omok-room-r1", "room", dict(moved, status="closed", updated_at="2026-11-30T04:00:00Z"))
ok("닫힌 방은 빠지고 채널도 나간다", "r1" not in hub.rooms and "omok-room-r1" not in fl.topics)
fc.done.emit("act:create", {"room": dict(waiting, id="n1", host=A, invited=[B], topic="omok-room-n1",
                                         updated_at="2026-11-30T05:00:00Z")}, "")
ok("내가 만든 방 — 목록 · 채널 · created", "n1" in hub.rooms and "omok-room-n1" in fl.topics
   and ev["created"] == ["n1"])
fails = []
hub.failed.connect(lambda t, e, c: fails.append((t, e, c)))
fc.done.emit("act:move", {"code": "turn"}, "상대 차례입니다.")
ok("실패는 failed 로", fails == [("act:move", "상대 차례입니다.", "turn")])
r1 = dict(moved, updated_at="2026-11-30T06:00:00Z")
hub.apply(r1, quiet=True)
ok("방금 둔 상대는 최근 상대로(초대 자동 완성)", hub.prefs["recent"][0] == B and B in hub.candidates()
   and A not in hub.candidates() and json.loads(omok.prefs_path().read_text(encoding="utf-8"))["recent"][0] == B)
ok("상대 신호가 없으면 '자리 비움'", not hub.online("r1"))
fl.message.emit("omok-room-r1", "broadcast-ignored", {})
fl.message.emit("omok-room-r1", "here", {"who": B, "ask": True})
ok("상대 신호 → 접속 중 · 물으면 답한다", hub.online("r1") and fl.sent[-1][1] == "here"
   and fl.sent[-1][2]["who"] == A)
fl.message.emit("omok-room-r1", "here", {"who": C})
clock[0] += 30
ok("25초 넘게 신호가 없으면 자리 비움(남의 신호는 안 센다)", not hub.online("r1"))
fc.calls.clear()
hub.me = A
fl.state.emit(True)
ok("다시 붙으면 목록을 새로 받는다(놓친 수)", fc.calls == [("hello", "hello", {})])
fc.done.emit("hello", {"email": A, "inbox": "omok-inbox-aaa", "rooms": [r1]}, "")
ok("새 목록에 없는 방은 지운다", set(hub.rooms) == {"r1"})
ok("한 번 열면 '봤음' 을 적어 둔다", not omok.load_prefs()["seen"] and (hub.mark_seen() or True)
   and omok.load_prefs()["seen"])

print("\n[5] 창")
from planner.omok_window import Board, OmokWindow  # noqa: E402

asked = []
win = OmokWindow(hub, ask_invite=lambda title: asked.append(title) or [B, "A@EXAMPLE.COM".lower()])
win.resize(900, 640)
win.show()
app.processEvents()
ok("목록에 방", win.list.count() == 1 and B in win.list.item(0).text())
win.list.setCurrentRow(0)
app.processEvents()
def _plain(html: str) -> str:
    from PySide6.QtGui import QTextDocument
    d = QTextDocument()
    d.setHtml(html)
    return " ".join(d.toPlainText().split())
ok("고른 방 — 상태 · 흑백 · 단추", win.current == "r1" and win.lbl_status.text().startswith("내 차례")
   and "● 흑 " + B in _plain(win.lbl_players.text()) and "○ 백 나" in _plain(win.lbl_players.text())
   and win.btn_resign.isVisibleTo(win) and not win.btn_rematch.isVisibleTo(win)
   and not win.btn_accept.isVisibleTo(win))
ok("내 차례면 판을 누를 수 있다(백)", win.board.can_play and win.board.color == "w")
fc.calls.clear()
bd = win.board
pt = bd.center(3, 4).toPoint()
from PySide6.QtTest import QTest  # noqa: E402
QTest.mouseClick(bd, Qt.LeftButton, Qt.NoModifier, pt)
ok("누르면 서버에 그 자리(놓는 동안 흐린 돌)", fc.calls == [("act:move", "move", {"room": "r1", "x": 3, "y": 4})]
   and bd.pending == (3, 4))
QTest.mouseClick(bd, Qt.LeftButton, Qt.NoModifier, bd.center(5, 5).toPoint())
ok("답을 기다리는 동안 또 두지 않는다", len(fc.calls) == 1)
fc.calls.clear()
fc.done.emit("act:move", {"code": "conflict"}, omok.error_text("conflict"))
ok("실패하면 흐린 돌을 치우고 판을 다시 받는다", bd.pending is None
   and fc.calls == [("act:state", "state", {"room": "r1"})] and "다시 불러" in win.lbl_err.text())
QTest.mouseClick(bd, Qt.LeftButton, Qt.NoModifier, bd.center(7, 7).toPoint())
ok("돌이 있는 자리는 누르지 않는다", len(fc.calls) == 1)
fl.message.emit("omok-room-r1", "room", dict(r1, moves=mv((7, 7, "b"), (3, 4, "w")), turn="b",
                                             updated_at="2026-11-30T07:00:00Z"))
ok("두고 나면 상대 차례 · 판을 못 누른다", win.lbl_status.text().startswith("상대 차례") and not bd.can_play)
five = mv((0, 0, "b"), (0, 1, "w"), (1, 0, "b"), (1, 1, "w"), (2, 0, "b"), (2, 1, "w"), (3, 0, "b"), (3, 1, "w"),
          (5, 5, "b"), (4, 1, "w"))
fl.message.emit("omok-room-r1", "room", dict(r1, moves=five, status="done", winner=A, turn="b",
                                             updated_at="2026-11-30T08:00:00Z"))
ok("이기면 — 이긴 줄 · 한 판 더", win.lbl_status.text().startswith("내가 이겼") and len(bd.win) == 5
   and win.btn_rematch.isVisibleTo(win) and not win.btn_resign.isVisibleTo(win))
fc.calls.clear()
win.btn_rematch.click()
ok("한 판 더 → 서버", fc.calls == [("act:rematch", "rematch", {"room": "r1"})])
fc.calls.clear()
win.btn_new.click()
ok("새 방 — 초대 이메일(나는 뺀다) · 게임(기본 오목)", asked and fc.calls == [("act:create", "create", {"invite": [B], "game": "omok"})],
   fc.calls)
inv = dict(waiting, id="w9", host=B, topic="omok-room-w9", updated_at="2026-11-30T09:00:00Z")
fl.message.emit("omok-inbox-aaa", "room", inv)
win.list.setCurrentRow([win.list.item(i).data(Qt.UserRole) for i in range(win.list.count())].index("w9"))
app.processEvents()
ok("초대받은 방 — [들어가기] · [거절]", win.btn_accept.isVisibleTo(win) and win.btn_decline.isVisibleTo(win)
   and not bd.can_play)
fc.calls.clear()
win.btn_accept.click()
ok("들어가기 → accept", fc.calls == [("act:accept", "accept", {"room": "w9"})])
fl.connected = False
fc.calls.clear()
fl.message.emit("omok-room-w9", "room", dict(inv, guest=A, invited=[], status="playing", black=A, white=B,
                                             turn="b", updated_at="2026-11-30T09:01:00Z"))
win._poll_tick()
ok("실시간이 끊긴 동안엔 판을 다시 받는다", [c for c in fc.calls if c[1] != "chat_list"]
   == [("act:state", "state", {"room": "w9"})]
   and "다시 연결" in win.lbl_conn.text())
fl.connected = True
fc.calls.clear()
win._poll_tick()
ok("연결돼 있으면 묻지 않는다", fc.calls == [])
win.grab().save(os.path.join(os.environ["APPDATA"], "omok.png"))

print("\n[6] 날짜 세 번 누르기")
t = [0.0]
hits = []
lbl = QLabel("11월 30일 (월)")
tc = omok.TripleClick(lbl, lambda: hits.append(1), clock=lambda: t[0])
for dt in (0, 0.2, 0.2):
    t[0] += dt
    tc.hit()
ok("빠르게 세 번 → 열린다", hits == [1])
for dt in (1.0, 1.0, 1.0):
    t[0] += dt
    tc.hit()
ok("천천히 누르면 안 열린다", hits == [1])
lbl.show()
t[0] += 5
for _ in range(3):
    QTest.mouseClick(lbl, Qt.LeftButton, Qt.NoModifier, QPoint(5, 5))
ok("실제 마우스 세 번(두 번째는 Qt 의 더블클릭)", hits == [1, 1])
QTest.mouseClick(lbl, Qt.RightButton, Qt.NoModifier, QPoint(5, 5))
ok("오른쪽 단추는 세지 않는다", tc._hits == [])
mw = (SRC / "main_window.py").read_text(encoding="utf-8")
ok("앱 — 오른쪽 위 날짜에 연결", "omok.TripleClick(self.lbl_today, self.open_omok)" in mw)
ok("앱 — 로그인해야 연다 · 처음 열면 '봤음'", "구글 로그인을 한 뒤에 열 수 있습니다." in mw and "hub.mark_seen()" in mw)
ok("앱 — 계정이 정해지면(로그인한 PC 모두) 초대함을 듣는다 · 로그아웃이면 끊는다",
   "self._omok_account(email)" in mw and 'self._omok_account("")' in mw and 'load_prefs().get("seen")' not in mw)
ok("앱 — 초대는 맨 위 알림 창 · 내 차례는 트레이로", "hub.invited.connect(self._omok_popup)" in mw
   and "hub.ready.connect(self._omok_pending_popups)" in mw and "hub.my_turn.connect" in mw)
ok("앱 — 끌 때 연결을 닫는다", "self._omok_hub.stop()" in mw)
spec = (_ROOT / "python" / "planner.spec").read_text(encoding="utf-8")
ok("exe 에 웹소켓 · 네트워크(TLS) 부품", "'PySide6.QtWebSockets'" in spec and "'PySide6.QtNetwork'" in spec)

print("\n[8] v1.50 — 회원 드롭다운으로 초대")
gets = []


class GA:
    def _headers(self):
        return {"Authorization": "Bearer t"}


def get_ok(url, params=None, headers=None, timeout=0):
    gets.append((url, params, headers))
    return Resp(200, {"emails": ["Kim@Example.com", "lee@example.com", "kim@example.com"]})


ok("회원 이메일 받기 — ?emails=1 · 소문자 · 겹침 없이", omok.member_emails(GA(), get=get_ok)
   == ["kim@example.com", "lee@example.com"] and gets[0][1] == {"emails": "1"}
   and gets[0][0].endswith("/api/members") and gets[0][2]["Authorization"] == "Bearer t")
try:
    omok.member_emails(GA(), get=lambda *a, **k: Resp(403, {"error": "blocked"}))
    ok("못 받으면 OmokError", False)
except omok.OmokError as e:
    ok("못 받으면 OmokError(members · 한국말)", e.code == "members" and "회원 목록" in str(e))
from planner.omok_window import InviteDialog, InvitePopup  # noqa: E402
import time as _t  # noqa: E402
fc2, fl2 = FakeCaller(), FakeLink()
hub2 = omok.Hub(Auth(), link=fl2, caller=fc2)
hub2.me = A
calls = []
hub2.member_fetch = lambda auth: calls.append(1) or [C, B, A]
got_ready = []
hub2.members_ready.connect(got_ready.append)
fc2.done.emit("hello", {"email": A, "inbox": "omok-inbox-a2", "rooms": []}, "")
t0 = _t.time()
while not got_ready and _t.time() - t0 < 5:
    app.processEvents()
ok("인사가 끝나면 회원 목록을 받는다(누구나)", got_ready == [""] and hub2.members == [C, B, A] and calls == [1])
hub2.prefs["recent"] = [B]
dlg = InviteDialog(hub2)
items = [dlg.cmb.itemData(i) for i in range(dlg.cmb.count())]
ok("드롭다운 — 최근 상대 먼저 · 회원 전체 · 나는 빼고", items == [B, C], items)
ok("직접 치는 칸이 아니라 고르는 칸(목록에 없는 값은 못 넣는다)", not dlg.cmb.isEditable()
   or getattr(dlg.cmb, "_combo_search", None) is not None)
dlg.cmb.setCurrentIndex(1)
dlg._ok()
ok("고른 한 사람을 초대", dlg.emails == [C] and dlg.result() == 1)
hub3 = omok.Hub(Auth(), link=FakeLink(), caller=FakeCaller())
hub3.me = A
hub3.prefs["recent"] = []                    # 앞 검사가 적어 둔 최근 상대를 비운다
hub3.member_fetch = lambda auth: (_ for _ in ()).throw(omok.OmokError("members"))
ready3 = []
hub3.members_ready.connect(ready3.append)
dlg3 = InviteDialog(hub3)
ok("목록을 받는 동안 — '불러오는 중' · 초대 단추 꺼짐", dlg3.cmb.itemText(0) == InviteDialog.LOADING
   and not dlg3.btn_ok.isEnabled())
t0 = _t.time()
while not ready3 and _t.time() - t0 < 5:
    app.processEvents()
ok("못 받으면 까닭을 보여 준다", "회원 목록" in dlg3.lbl_err.text() and not dlg3.btn_ok.isEnabled(), (ready3, dlg3.lbl_err.text(), dlg3.btn_ok.isEnabled()))

print("\n[9] v1.50 — 초대 알림 창(화면 맨 위 · 다른 창보다 위)")
inv_room = {"id": "p1", "host": B, "invited": [A], "status": "waiting", "topic": "omok-room-p1"}
pop = InvitePopup(inv_room)
fl_ = pop.windowFlags()
ok("맨 위에 · 테두리 없이 · 작업 표시줄에 안 뜨게", bool(fl_ & Qt.WindowStaysOnTopHint)
   and bool(fl_ & Qt.FramelessWindowHint) and (fl_ & Qt.Tool) == Qt.Tool)
ok("포커스를 빼앗지 않는다 · 닫으면 지운다", pop.testAttribute(Qt.WA_ShowWithoutActivating)
   and pop.testAttribute(Qt.WA_DeleteOnClose))
ok("누가 불렀는지 · 참여 / 거절 / 나중에", B in pop.lbl.text() and pop.btn_accept.text() == "참여"
   and pop.btn_decline.text() == "거절" and pop.btn_later.text() == "나중에")
scr = app.primaryScreen().availableGeometry()
ok("화면 맨 위 가운데", abs(pop.x() + pop.W // 2 - (scr.x() + scr.width() // 2)) <= 1
   and pop.y() == scr.y() + InvitePopup.TOP)
pop2 = InvitePopup(dict(inv_room, id="p2"), slot=1)
ok("여러 개면 아래로 쌓는다", pop2.y() > pop.y() + pop.height() - 1)
ans = []
pop.answered.connect(lambda rid, a: ans.append((rid, a)))
pop.show()
pop.btn_accept.click()
ok("[참여] → answered(방, accept) · 창 닫힘", ans == [("p1", "accept")] and not pop.isVisible())
pop2.close()

from planner.main_window import MainWindow  # noqa: E402


class FakeMW:
    _omok_popup = MainWindow._omok_popup
    _omok_pop_gone = MainWindow._omok_pop_gone
    _omok_pending_popups = MainWindow._omok_pending_popups
    _omok_prune_popups = MainWindow._omok_prune_popups
    _omok_answer = MainWindow._omok_answer
    _omok_close_popups = MainWindow._omok_close_popups

    def __init__(self, hub):
        self._omok_hub = hub
        self._omok_win = None
        self.opened = 0

    def open_omok(self):
        self.opened += 1


fc4, fl4 = FakeCaller(), FakeLink()
hub4 = omok.Hub(Auth(), link=fl4, caller=fc4)
hub4.member_fetch = lambda auth: []
fm = FakeMW(hub4)
hub4.invited.connect(fm._omok_popup)
hub4.ready.connect(fm._omok_pending_popups)
hub4.rooms_changed.connect(fm._omok_prune_popups)
pend = dict(inv_room, updated_at="2026-11-30T01:00:00Z")
fc4.done.emit("hello", {"email": A, "inbox": "omok-inbox-a4", "rooms": [pend]}, "")
ok("켤 때 이미 와 있던 초대도 띄운다", list(fm._omok_pops) == ["p1"] and fm._omok_pops["p1"].isVisible())
fc4.done.emit("hello", {"email": A, "inbox": "omok-inbox-a4", "rooms": [pend]}, "")
ok("다시 붙어도 같은 초대 창을 또 띄우지 않는다", len(fm._omok_pops) == 1)
new_p = dict(inv_room, id="p3", host=C, topic="omok-room-p3", updated_at="2026-11-30T02:00:00Z")
fl4.message.emit("omok-inbox-a4", "room", new_p)
ok("실시간 초대 → 바로 알림 창(두 번째는 아래에)", set(fm._omok_pops) == {"p1", "p3"}
   and fm._omok_pops["p3"].y() > fm._omok_pops["p1"].y())
fl4.message.emit("omok-inbox-a4", "room", dict(new_p, guest=B, invited=[], status="playing",
                                              updated_at="2026-11-30T02:00:05Z"))
app.processEvents()
ok("다른 사람이 먼저 들어가면 알림 창도 닫힌다", not fm._omok_pops["p3"].isVisible() if "p3" in fm._omok_pops
   else True)
from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
app.processEvents()
ok("…닫힌 창은 목록에서 빠지고 남은 창이 제자리로", list(fm._omok_pops) == ["p1"]
   and fm._omok_pops["p1"].y() == scr.y() + InvitePopup.TOP)
fc4.calls.clear()
fm._omok_pops["p1"].btn_accept.click()
ok("[참여] → 오목 창을 열고 들어간다", fm.opened == 1 and fc4.calls == [("act:accept", "accept", {"room": "p1"})])
fl4.message.emit("omok-inbox-a4", "room", dict(inv_room, id="p4", host=C, topic="omok-room-p4",
                                              updated_at="2026-11-30T03:00:00Z"))
fc4.calls.clear()
fm._omok_pops["p4"].btn_decline.click()
ok("[거절] → 서버에 알리고 목록에서 뺀다", fc4.calls == [("act:decline", "decline", {"room": "p4"})]
   and "p4" not in hub4.rooms)
fl4.message.emit("omok-inbox-a4", "room", dict(inv_room, id="p5", host=C, topic="omok-room-p5",
                                              updated_at="2026-11-30T04:00:00Z"))
fm._omok_pops["p5"].btn_later.click()
QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
fc4.done.emit("hello", {"email": A, "inbox": "omok-inbox-a4",
                        "rooms": [dict(inv_room, id="p5", host=C, topic="omok-room-p5",
                                       updated_at="2026-11-30T04:00:00Z")]}, "")
ok("[나중에] → 이번 실행 동안 다시 안 띄운다(목록에는 남는다)", "p5" not in fm._omok_pops and "p5" in hub4.rooms)

print("\n[10] v1.51 — 오목 창 투명도")
ok("기억해 둔 값 다듬기(30~100)", omok.clamp_opacity(10) == 30 and omok.clamp_opacity(250) == 100
   and omok.clamp_opacity("x") == 100 and omok.clamp_opacity(70) == 70)
hub5 = omok.Hub(Auth(), link=FakeLink(), caller=FakeCaller())
win5 = OmokWindow(hub5)
win5.show()
app.processEvents()
ok("처음엔 불투명(100%) · 막대 범위 30~100", win5.sld_opacity.value() == 100 and win5.windowOpacity() == 1.0
   and win5.sld_opacity.minimum() == 30 and win5.sld_opacity.maximum() == 100 and win5.lbl_opacity.text() == "100%")
win5.sld_opacity.setValue(60)
ok("막대를 옮기면 오목 창만 옅어진다", abs(win5.windowOpacity() - 0.6) < 0.01 and win5.lbl_opacity.text() == "60%")
pop5 = InvitePopup({"id": "o1", "host": B})
ok("…초대 알림 창은 그대로", pop5.windowOpacity() == 1.0)
pop5.close()
ok("이 PC 에 기억(최근 상대는 그대로)", omok.load_prefs()["opacity"] == 60 and omok.load_prefs()["recent"] == hub5.prefs["recent"])
hub6 = omok.Hub(Auth(), link=FakeLink(), caller=FakeCaller())
win6 = OmokWindow(hub6)
ok("다시 열면 그 투명도로", win6.sld_opacity.value() == 60 and abs(win6.windowOpacity() - 0.6) < 0.01)
hub6.apply(dict(room, id="o9", topic="omok-room-o9", updated_at="2026-12-01T00:00:00Z"), quiet=True)
ok("상대를 기억해도 투명도는 지워지지 않는다", omok.load_prefs()["opacity"] == 60)
win5.sld_opacity.setValue(100)
win5.close()
win6.close()
mwsrc = (SRC / "main_window.py").read_text(encoding="utf-8")
ok("앱 창 · 다른 창에는 투명도를 걸지 않는다", "setWindowOpacity" not in mwsrc)

print("\n[11] v1.53 — 승리 화면")
import base64 as _b64  # noqa: E402
from PySide6.QtGui import QImage as _QImage, QColor as _QColor  # noqa: E402
from PySide6.QtCore import QBuffer as _QBuffer, QByteArray as _QBA  # noqa: E402
_img = _QImage(60, 80, _QImage.Format_RGB32)
_img.fill(_QColor(128, 128, 128))
_ba = _QBA()
_buf = _QBuffer(_ba)
_buf.open(_QBuffer.WriteOnly)
_img.save(_buf, "JPG")
JPG = bytes(_ba)
tposts = []


def post_trophy(url, json=None, timeout=0, headers=None):
    tposts.append(json)
    return Resp(200, {"type": "image/jpeg", "image": _b64.b64encode(JPG).decode()})


try:
    omok.trophy_path().unlink()
except FileNotFoundError:
    pass
ok("사진이 없으면 빈 값", omok.cached_trophy() == b"")
got = omok.fetch_trophy(Auth(), post=post_trophy)
ok("서버에서 받아(로그인 토큰과 함께) 이 PC 에 둔다", got == JPG and tposts == [{"action": "trophy"}]
   and omok.cached_trophy() == JPG)
try:
    omok.fetch_trophy(Auth(), post=lambda *a, **k: Resp(200, {"image": "!!!"}))
    ok("깨진 사진은 OmokError", False)
except omok.OmokError as e:
    ok("깨진 사진은 OmokError(받아 둔 것은 그대로)", e.code == "trophy" and omok.cached_trophy() == JPG)
fc7, fl7 = FakeCaller(), FakeLink()
hub7 = omok.Hub(Auth(), link=fl7, caller=fc7)
hub7.member_fetch = lambda auth: []
fetched = []
hub7.trophy_fetch = lambda auth: fetched.append(1)
live = dict(room, id="g1", topic="omok-room-g1", updated_at="2026-12-01T00:00:00Z")
old_done = dict(room, id="g2", topic="omok-room-g2", status="done", winner=B, updated_at="2026-12-01T00:00:00Z")
fc7.done.emit("hello", {"email": A, "inbox": "omok-inbox-a7", "rooms": [live, old_done]}, "")
ok("사진이 이미 있으면 다시 받지 않는다", fetched == [])
win7 = OmokWindow(hub7)
win7.resize(900, 640)
win7.show()
win7.list.setCurrentRow([win7.list.item(i).data(Qt.UserRole) for i in range(win7.list.count())].index("g2"))
app.processEvents()
ok("이미 끝나 있던 판을 열면 띄우지 않는다", not win7.fx.isVisible())
win7.list.setCurrentRow([win7.list.item(i).data(Qt.UserRole) for i in range(win7.list.count())].index("g1"))
app.processEvents()
fl7.message.emit("omok-room-g1", "room", dict(live, moves=mv(*[(i, 7, "b") for i in range(5)]), status="done",
                                             winner=B, updated_at="2026-12-01T00:01:00Z"))
app.processEvents()
ok("두는 중이던 판이 끝나면 — 창 전체를 덮는 승리 화면", win7.fx.isVisible() and win7.fx.geometry() == win7.rect())
ok("…\"'이메일' 님이 이겼습니다\" — 이긴 사람 이메일(진 쪽 화면에도)", win7.fx.winner == B)
ok("…사진을 함께", win7.fx.pix is not None and not win7.fx.pix.isNull() and win7.fx.pix.width() == 60)
img7 = win7.fx.grab()
ok("…그려진다(어두운 막 위에)", not img7.isNull() and img7.width() == win7.width())
win7.fx._step()
ok("…꽃가루가 움직인다", len(win7.fx._pieces) == win7.fx.PIECES and win7.fx._tick.isActive())
QTest.mouseClick(win7.fx, Qt.LeftButton, Qt.NoModifier, QPoint(10, 10))
ok("누르면 닫힌다", not win7.fx.isVisible() and not win7.fx._tick.isActive())
ok("저절로도 닫힌다(7초)", win7.fx.SHOW_MS == 7000)
fl7.message.emit("omok-room-g1", "room", dict(live, status="playing", winner=None, moves=[], round=2,
                                             updated_at="2026-12-01T00:02:00Z"))
fl7.message.emit("omok-room-g1", "room", dict(live, status="done", winner="draw", round=2,
                                             updated_at="2026-12-01T00:03:00Z"))
ok("무승부면 띄우지 않는다", not win7.fx.isVisible())
fl7.message.emit("omok-room-g1", "room", dict(live, status="playing", winner=None, moves=[], round=3,
                                             updated_at="2026-12-01T00:04:00Z"))
omok.trophy_path().unlink()
fc7.calls.clear()
fl7.message.emit("omok-room-g1", "room", dict(live, status="done", winner=A, round=3,
                                             updated_at="2026-12-01T00:05:00Z"))
app.processEvents()
ok("기권 · 내가 이겨도 — 사진이 없으면 글씨부터 띄우고 사진을 받으러 간다", win7.fx.isVisible()
   and win7.fx.winner == A and win7.fx.pix is None)
t0 = _t.time()
while hub7._trophy_busy and _t.time() - t0 < 5:
    app.processEvents()
omok.trophy_path().write_bytes(JPG)
hub7.trophy_ready.emit()
ok("…사진이 도착하면 떠 있는 화면에 끼워 넣는다", win7.fx.pix is not None and not win7.fx.pix.isNull())
win7.fx.dismiss()
win7.close()
import subprocess as _sp  # noqa: E402
tracked = _sp.run(["git", "ls-files"], cwd=_ROOT, capture_output=True, text=True).stdout.split()
ok("승리 사진은 저장소 · 앱에 넣지 않는다(서버의 비공개 통에만)", not any(
   f.lower().endswith((".jpg", ".jpeg")) or "trophy" in f.lower() or "omok_win." in f for f in tracked))
fn2 = (_ROOT / "supabase/functions/omok/index.ts").read_text(encoding="utf-8")
ok("서버 — 로그인한 사람에게만 사진(비공개 통 omok/win.jpg)", 'act === "trophy"' in fn2
   and fn2.index('act === "trophy"') > fn2.index('if (!me) return json({ error: "auth" }, 401)')
   and 'storage.from("omok").download("win.jpg")' in fn2)

print("\n[12] v1.54 — 전적 · 뗄 때 놓기 · 기권 단추")
rr = dict(room, record={"wins": {A: 3, B: 2}, "draws": 1})
ok("전적 글 — 내 쪽에서 본 승 · 패 · 무", omok.record_text(rr, A) == "전적 3승 2패 1무"
   and omok.record_text(rr, B) == "전적 2승 3패 1무" and omok.record_of(rr, A) == (3, 2, 1))
ok("처음 만난 상대 · 전적을 모르면", omok.record_text(dict(room, record={"wins": {A: 0, B: 0}, "draws": 0}), A)
   == "첫 대결" and omok.record_text(dict(room, record=None), A) == "" and omok.record_text(
   dict(room, record={"wins": {A: 1, B: 0}, "draws": 0}), A) == "전적 1승 0패")
fc8, fl8 = FakeCaller(), FakeLink()
hub8 = omok.Hub(Auth(), link=fl8, caller=fc8)
hub8.member_fetch = lambda auth: []
hub8.trophy_fetch = lambda auth: None
g8 = dict(room, id="h1", topic="omok-room-h1", updated_at="2026-12-02T00:00:00Z", turn="w",
          record={"wins": {A: 3, B: 2}, "draws": 0})
fc8.done.emit("hello", {"email": A, "inbox": "omok-inbox-a8", "rooms": [g8]}, "")
win8 = OmokWindow(hub8)
win8.resize(900, 640)
win8.show()
win8.list.setCurrentRow(0)
app.processEvents()
ok("게임 중 화면에 전적(상대 · 승패)", win8.lbl_record.text() == f"vs {B}  ·  전적 3승 2패"
   and win8.lbl_record.isVisibleTo(win8), win8.lbl_record.text())
ok("…방 목록에도", "전적 3승 2패" in win8.list.item(0).text())
fl8.message.emit("omok-room-h1", "room", dict(g8, status="done", winner=A, updated_at="2026-12-02T00:01:00Z",
                                             record={"wins": {A: 4, B: 2}, "draws": 0}))
app.processEvents()
ok("판이 끝나면 전적이 바로 늘어난다(서버가 보낸 값)", win8.lbl_record.text().endswith("전적 4승 2패"))
win8.fx.dismiss()
fl8.message.emit("omok-room-h1", "room", dict(g8, status="playing", moves=[], turn="w", round=2,
                                             updated_at="2026-12-02T00:02:00Z", record={"wins": {A: 4, B: 2}, "draws": 0}))
app.processEvents()
bd8 = win8.board
fc8.calls.clear()
QTest.mousePress(bd8, Qt.LeftButton, Qt.NoModifier, bd8.center(4, 4).toPoint())
ok("누르기만 하면 두지 않는다(누른 자리를 진하게 보여 줄 뿐)", fc8.calls == [] and bd8.pressing and bd8.pending is None)
QTest.mouseMove(bd8, bd8.center(6, 5).toPoint())
QTest.mouseRelease(bd8, Qt.LeftButton, Qt.NoModifier, bd8.center(6, 5).toPoint())
ok("뗄 때 — 뗀 자리에 둔다(누른 채 옮겨 고칠 수 있다)", fc8.calls == [("act:move", "move", {"room": "h1", "x": 6, "y": 5})]
   and bd8.pending == (6, 5) and not bd8.pressing)
fc8.done.emit("act:move", {"code": "conflict"}, omok.error_text("conflict"))
fc8.calls.clear()
QTest.mousePress(bd8, Qt.LeftButton, Qt.NoModifier, bd8.center(4, 4).toPoint())
QTest.mouseRelease(bd8, Qt.LeftButton, Qt.NoModifier, QPoint(2, 2))
ok("판 밖에서 떼면 두지 않는다", fc8.calls == [] and not bd8.pressing)
QTest.mousePress(bd8, Qt.RightButton, Qt.NoModifier, bd8.center(4, 4).toPoint())
QTest.mouseRelease(bd8, Qt.RightButton, Qt.NoModifier, bd8.center(4, 4).toPoint())
ok("오른쪽 단추로는 두지 않는다", fc8.calls == [])
ok("기권 단추 — 판 위쪽 오른쪽 · 두는 중에 보인다", win8.btn_resign.isVisibleTo(win8)
   and "기권" in win8.btn_resign.text() and win8.btn_resign.mapTo(win8, QPoint(0, 0)).y() < win8.board.mapTo(win8, QPoint(0, 0)).y()
   and win8.btn_resign.mapTo(win8, QPoint(0, 0)).x() > win8.board.mapTo(win8, QPoint(0, 0)).x())
ok("…눈에 띄는 색(테마의 빨강)", theme.strong("red") in win8.btn_resign.styleSheet())
from PySide6.QtWidgets import QMessageBox  # noqa: E402
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.No)
win8.btn_resign.click()
ok("…묻고 '아니오' 면 그대로", fc8.calls == [])
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
win8.btn_resign.click()
ok("…'예' 면 기권", fc8.calls == [("act:resign", "resign", {"room": "h1"})])
fl8.message.emit("omok-room-h1", "room", dict(g8, status="done", winner=B, round=2, updated_at="2026-12-02T00:03:00Z",
                                             record={"wins": {A: 4, B: 3}, "draws": 0}))
app.processEvents()
ok("끝난 판에서는 기권 단추를 감춘다", not win8.btn_resign.isVisibleTo(win8) and win8.btn_rematch.isVisibleTo(win8))
win8.fx.dismiss()
win8.close()
fn3 = (_ROOT / "supabase/functions/omok/index.ts").read_text(encoding="utf-8")
ok("서버 — 판이 끝나면(이김 · 무승부 · 기권 · 알까기 · 당구) 전적 표에 한 번", fn3.count("await finish(n);") == 4
   and fn3.count('if (n.status === "done") await finish(n);') == 3 and 'onConflict: "room,round"' in fn3)
ok("서버 — 방을 보낼 때 두 사람 전적을 붙인다", "record: r.guest ?" in fn3 and "await viewOne(n)" in fn3
   and "return await viewAll(" in fn3)

print("\n[13] v1.58 — 오목 쌍삼(3·3) 금지")
ok("열린 삼 둘 → 금지", omok.forbidden_33(mv((7, 6, "b"), (7, 5, "b"), (6, 7, "b"), (5, 7, "b")), 7, 7, "b"))
ok("띈 삼(X·XX)도 삼", omok.forbidden_33(mv((7, 6, "b"), (7, 4, "b"), (6, 7, "b"), (4, 7, "b")), 7, 7, "b"))
ok("한쪽이 막힌 삼은 삼이 아니다", not omok.forbidden_33(mv((7, 6, "b"), (7, 5, "b"), (7, 4, "w"), (6, 7, "b"),
                                                      (5, 7, "b")), 7, 7, "b"))
ok("삼 하나 + 이(二)는 괜찮다", not omok.forbidden_33(mv((7, 6, "b"), (7, 5, "b"), (6, 7, "b")), 7, 7, "b"))
ok("백도 같은 규칙", omok.forbidden_33(mv((7, 6, "w"), (7, 5, "w"), (6, 7, "w"), (5, 7, "w")), 7, 7, "w"))
ok("다섯이 되는 수는 쌍삼이어도 둔다(이김)", not omok.forbidden_33(
   mv((3, 7, "b"), (4, 7, "b"), (5, 7, "b"), (6, 7, "b"), (7, 6, "b"), (7, 5, "b")), 7, 7, "b"))
ok("판 가장자리에 막힌 셋은 삼이 아니다", not omok.forbidden_33(mv((0, 1, "b"), (0, 2, "b"), (1, 0, "b"), (2, 0, "b")),
                                                       0, 0, "b"))
ok("서버도 같은 규칙으로 막는다", "doubleThree(moves, x, y, c)" in fn
   if (fn := (_ROOT / "supabase/functions/omok/index.ts").read_text(encoding="utf-8")) else False)
fc9, fl9 = FakeCaller(), FakeLink()
hub9 = omok.Hub(Auth(), link=fl9, caller=fc9)
hub9.member_fetch = lambda auth: []
hub9.trophy_fetch = lambda auth: None
r33 = dict(room, id="t1", topic="omok-room-t1", updated_at="2026-12-10T00:00:00Z", turn="w",
           moves=mv((7, 6, "w"), (7, 5, "w"), (6, 7, "w"), (5, 7, "w"), (0, 0, "b"), (0, 14, "b"), (14, 0, "b"),
                    (14, 14, "b")))
fc9.done.emit("hello", {"email": A, "inbox": "omok-inbox-a9", "rooms": [r33]}, "")
win9 = OmokWindow(hub9)
win9.resize(900, 640)
win9.show()
win9.list.setCurrentRow(0)
app.processEvents()
b9 = win9.board
fc9.calls.clear()
b9.hover = (7, 7)                       # (화면 없는 검사에서는 마우스 올림이 안 와서 직접)
img9 = b9.grab()
ok("쌍삼 자리에 마우스를 대면 빨간 ✕(그려진다)", not img9.isNull() and b9.hover == (7, 7))
QTest.mouseClick(b9, Qt.LeftButton, Qt.NoModifier, b9.center(7, 7).toPoint())
ok("쌍삼 자리에서는 두지 않고 알린다", fc9.calls == [] and b9.pending is None
   and "쌍삼(3·3)은 둘 수 없습니다" in win9.lbl_err.text(), (fc9.calls, win9.lbl_err.text()))
QTest.mouseClick(b9, Qt.LeftButton, Qt.NoModifier, b9.center(10, 10).toPoint())
ok("다른 자리는 그대로 둔다", fc9.calls == [("act:move", "move", {"room": "t1", "x": 10, "y": 10})])
fc9.done.emit("act:move", {"code": "double_three"}, omok.error_text("double_three"))
ok("서버가 막아도(double_three) 한국말 · 판을 다시 받는다", "쌍삼" in win9.lbl_err.text()
   and ("act:state", "state", {"room": "t1"}) in fc9.calls)
win9.close()

import shutil as _sh  # noqa: E402
import subprocess as _sp2  # noqa: E402
_npx = _sh.which("npx")
_node = _sh.which("node")
if _npx and _node:
    _rules_js = os.path.join(os.environ["APPDATA"], "rules.mjs")
    _b = _sp2.run([_npx, "-y", "esbuild@0.24.0", str(_ROOT / "supabase/functions/omok/rules.ts"), "--format=esm",
                   "--log-level=warning", "--outfile=" + _rules_js], capture_output=True, text=True, timeout=120)
    if _b.returncode == 0:
        import random as _rnd  # noqa: E402
        R_ = _rnd.Random(11)
        cases = []
        for _i in range(1500):
            x, y = R_.randint(0, 14), R_.randint(0, 14)
            near = [(a, b) for a in range(max(0, x - 4), min(15, x + 5)) for b in range(max(0, y - 4), min(15, y + 5))
                    if (a, b) != (x, y)]
            c = R_.choice("bw")
            cells = R_.sample(near, min(len(near), R_.randint(3, 9)))
            mvs = [{"x": a, "y": b, "c": c if R_.random() < 0.8 else ("w" if c == "b" else "b")} for a, b in cells]
            cases.append({"moves": mvs, "x": x, "y": y, "c": c, "py": omok.forbidden_33(mvs, x, y, c)})
        js = ("import {doubleThree, alkInit, ALK_MAXV, ALK_R, ALK_N} from " + json.dumps("file://" + _rules_js) +
              "; import fs from 'fs'; const cs = JSON.parse(fs.readFileSync(0,'utf8')); let bad=0, pos=0;"
              " for (const k of cs) { const t = doubleThree(k.moves,k.x,k.y,k.c); if (t!==k.py) bad++; if (t) pos++; }"
              " console.log(JSON.stringify({bad, pos, init: alkInit(), maxv: ALK_MAXV, r: ALK_R, n: ALK_N}));")
        _o = _sp2.run([_node, "--input-type=module", "-e", js], input=json.dumps(cases), capture_output=True,
                      text=True, timeout=60)
        res_ = json.loads(_o.stdout or "{}")
        ok("서버 rules.ts 와 PC 의 쌍삼 판단이 같다(무작위 1500판)", res_.get("bad") == 0 and res_.get("pos", 0) > 0,
           (res_.get("bad"), res_.get("pos")))
        from planner import alkkagi as _ak  # noqa: E402
        ok("알까기 처음 배치 · 크기가 서버와 같다 · 서버는 PC 가 쏘는 세기를 받아 준다(옛 판 1500 도)",
           [dict(t, x=float(t["x"]), y=float(t["y"])) for t in res_["init"]] == _ak.initial_stones()
           and res_["maxv"] >= _ak.MAXV and res_["maxv"] >= 1500 and res_["r"] == _ak.R and res_["n"] == _ak.N)
    else:
        print("  (건너뜀) esbuild 를 못 받아 서버 규칙 대조를 못 했습니다:", _b.stderr[:120])
else:
    print("  (건너뜀) node 가 없어 서버 규칙 대조를 못 했습니다")

print("\n[14] v1.58 — 알까기")
from planner import alkkagi as ak  # noqa: E402
from planner.alkkagi_board import AlkBoard  # noqa: E402
st0 = ak.initial_stones()
ok("처음 배치 — 흑 7알 아래 · 백 7알 위", ak.alive(st0, "b") == 7 and ak.alive(st0, "w") == 7
   and all(t["y"] == 800 for t in st0 if t["c"] == "b") and all(t["y"] == 200 for t in st0 if t["c"] == "w"))
vx, vy, pw = ak.shot_from_drag(0, 150)
ok("끌어당긴 반대쪽으로 · 반만 당기면 50%", vx == 0 and vy < 0 and abs(pw - 0.5) < 1e-9 and abs(vy + ak.MAXV / 2) < 1e-6)
ok("끝까지 당겨도 100% 까지", ak.shot_from_drag(0, 999)[2] == 1.0)
near = [dict(t, y=300.0) if t["id"] == 3 else dict(t) for t in st0]       # 가운데 흑을 백 바로 앞(100)에
fr, fin = ak.simulate(near, 3, *ak.shot_from_drag(0, 300)[:2])
w3 = next(t for t in fin if t["id"] == 10)
b3 = next(t for t in fin if t["id"] == 3)
ok("가까이서 세게 쳐 위의 백을 맞히면 — 백이 판 밖으로 떨어진다", not w3["a"] and ak.alive(fin, "w") == 6
   and ak.alive(fin, "b") == 7, w3)
ok("v1.60 — 가까이서 세게 정면으로 맞히면 친 알이 뒤로 밀린다", b3["a"] and b3["y"] > 300 - 100 + 2 * ak.R, b3)
fr_far, fin_far = ak.simulate(st0, 3, *ak.shot_from_drag(0, 250)[:2])       # v1.63 — 옛 최대(1000) = 83% 당김
ok("v1.60 — 멀리서(600) 옛 최대 세기로 치면 맞힌 백이 조금만 밀린다", next(t for t in fin_far if t["id"] == 10)["a"])
_fin_full = ak.simulate(st0, 3, *ak.shot_from_drag(0, 300)[:2], frames=False)[1]
ok("v1.63 — 끝까지 당기면(+20%) 멀리서도 더 세게 민다", next(t for t in _fin_full if t["id"] == 10)["y"]
   < next(t for t in fin_far if t["id"] == 10)["y"] - 30 or not next(t for t in _fin_full if t["id"] == 10)["a"])
_g, fin_g = ak.simulate([{"id": 0, "c": "b", "x": 500.0, "y": 560.0, "a": True},
                         {"id": 1, "c": "w", "x": 515.0, "y": 500.0, "a": True}], 0, 0.0, -ak.MAXV, frames=False)
ok("v1.60 — 빗맞으면 친 알은 옆으로 튕긴다(맞은 알과 반대쪽)", fin_g[0]["x"] < 500 - 40 and fin_g[1]["x"] > 515 + 40,
   fin_g)
_w, fin_w = ak.simulate([{"id": 0, "c": "b", "x": 500.0, "y": 560.0, "a": True},
                         {"id": 1, "c": "w", "x": 500.0, "y": 500.0, "a": True}], 0, 0.0, -ak.MAXV * 0.3, frames=False)
ok("v1.60 — 약하게 맞히면 거의 그 자리에 멈춘다(뒤로 밀림은 세기에 따라)", abs(fin_w[0]["y"] - (500 + 2 * ak.R)) < 6, fin_w)
import math as _m  # noqa: E402
_bad = []
for _tx, _ty in ((500, 500), (515, 500), (530, 480), (470, 470), (545, 505)):
    _st = [{"id": 0, "c": "b", "x": 500.0, "y": 650.0, "a": True}, {"id": 1, "c": "w", "x": float(_tx), "y": float(_ty), "a": True}]
    _pr = ak.predict(_st, 0, 0.0, -900.0)                    # v1.60 의 세기 90%(같은 빠르기로 본다)
    _f, _fin = ak.simulate(_st, 0, 0.0, -900.0, frames=False)
    if _pr.get("hit") != 1:
        _bad.append(("no hit", _tx, _ty))
        continue
    for _key, _i in (("me_after", 0), ("it_after", 1)):
        _from = _pr["contact"] if _i == 0 else (_st[1]["x"], _st[1]["y"])
        _travel = _m.hypot(_fin[_i]["x"] - _from[0], _fin[_i]["y"] - _from[1])
        if _m.hypot(_pr[_key][0] - _fin[_i]["x"], _pr[_key][1] - _fin[_i]["y"]) > max(15, 0.08 * _travel):
            _bad.append((_key, _tx, _ty, _pr[_key], (_fin[_i]["x"], _fin[_i]["y"])))
ok("v1.60 예상 — 부딪힌 뒤 두 알이 멈출 곳이 실제와 가깝다(15 또는 간 거리의 8% 안쪽 · 정면 · 빗맞음)", not _bad, _bad)
_pn = ak.predict(st0, 0, -ak.MAXV, 0.0)
ok("v1.60 예상 — 아무것도 안 맞으면 멈출 자리(판 밖이면 떨어짐)", _pn["hit"] is None and _pn["end"][0] < 0)
_pa = ak.predict(near, 3, *ak.shot_from_drag(0, 300)[:2])
ok("v1.60 예상 — 정면으로 세게 = 내 알은 뒤로 · 맞은 알은 판 밖", _pa["hit"] == 10 and _pa["me_after"][1] > _pa["contact"][1]
   and _pa["it_after"][1] < 0)
abp = AlkBoard()
abp.resize(500, 500)
abp.show()
abp.set_state(near, True, "b")
abp.aim_id, abp.aim_to = 3, (495.0, 560.0)
ok("v1.60 — 겨누는 동안 예상 길을 그린다", not abp.grab().isNull())
abp.close()
ok("v1.63 — 알까기 세기 최대 1200(v1.60 의 1000 에서 +20% · 혼자 미끄러지면 판 1개쯤)", ak.MAXV == 1200.0
   and 950 < ak.MAXV ** 2 / (2 * ak.DECEL) < 1100)
ok("그림은 60장/초 · 끝나면 멈춘다", 5 < len(fr) < 60 * ak.MAX_SEC)
ok("같은 수는 언제나 같은 결과(두 PC 가 같게 본다)", ak.simulate(near, 3, *ak.shot_from_drag(0, 300)[:2], frames=False)[1]
   == fin)
_fr2, fin2 = ak.simulate(st0, 0, *ak.shot_from_drag(300, 0)[:2])
s0 = next(t for t in fin2 if t["id"] == 0)
ok("판 밖으로 쏘면 내 알이 떨어진다", not s0["a"])
_fr3, fin3 = ak.simulate(st0, 0, *ak.shot_from_drag(0, 30)[:2])
s0b = next(t for t in fin3 if t["id"] == 0)
ok("살짝 치면 조금만 간다", s0b["a"] and 700 < s0b["y"] < 800, s0b)

ab = AlkBoard()
ab.resize(500, 500)
ab.show()
ab.set_state(st0, True, "b")
shots = []
ab.shot.connect(lambda i, x_, y_: shots.append((i, x_, y_)))
sp = ab.to_screen(500, 800).toPoint()
QTest.mousePress(ab, Qt.LeftButton, Qt.NoModifier, sp)
QTest.mouseMove(ab, ab.to_screen(500, 950).toPoint())
ok("내 알을 누르고 끌면 겨눈다(화살표 · 세기 %)", ab.aim() is not None and ab.aim()[0]["id"] == 3
   and abs(ab.aim()[3] - 0.5) < 0.02 and not ab.grab().isNull())
QTest.mouseRelease(ab, Qt.LeftButton, Qt.NoModifier, ab.to_screen(500, 950).toPoint())
ok("놓으면 쏜다 — 끈 반대쪽(위)으로 · 끈 만큼", len(shots) == 1 and shots[0][0] == 3 and shots[0][2] < 0
   and abs(shots[0][2] + ak.MAXV * 0.5) < ak.MAXV * 0.03, shots)
shots.clear()
QTest.mousePress(ab, Qt.LeftButton, Qt.NoModifier, ab.to_screen(500, 200).toPoint())
QTest.mouseRelease(ab, Qt.LeftButton, Qt.NoModifier, ab.to_screen(500, 350).toPoint())
ok("상대 알은 잡을 수 없다", shots == [])
QTest.mousePress(ab, Qt.LeftButton, Qt.NoModifier, sp)
QTest.mouseRelease(ab, Qt.LeftButton, Qt.NoModifier, ab.to_screen(500, 805).toPoint())
ok("아주 살짝 당겼다 놓으면 쏘지 않는다", shots == [])
ab.set_state(st0, False, "w")
ok("백이면 판을 돌려 내 알이 아래", ab.flip and ab.to_screen(500, 200).y() > ab.height() / 2
   and all(abs(a_ - b_) < 1e-6 for a_, b_ in zip(ab.to_board(*(lambda q: (q.x(), q.y()))(ab.to_screen(123, 456))),
                                                  (123, 456))))
ab.close()

fca, fla = FakeCaller(), FakeLink()
hubA = omok.Hub(Auth(), link=fla, caller=fca)
hubA.member_fetch = lambda auth: []
hubA.trophy_fetch = lambda auth: None
ga = dict(room, id="k1", topic="omok-room-k1", game="alkkagi", black=A, white=B, turn="b", moves=[],
          state={"stones": ak.initial_stones(), "shot": None, "seq": 0}, updated_at="2026-12-10T01:00:00Z",
          record={"wins": {A: 0, B: 0}, "draws": 0})
fca.done.emit("hello", {"email": A, "inbox": "omok-inbox-aa", "rooms": [ga]}, "")
winA = OmokWindow(hubA)
winA.resize(900, 640)
winA.show()
winA.list.setCurrentRow(0)
app.processEvents()
ok("알까기 방 — 알까기 판 · 남은 알 수", winA.stack.currentWidget() is winA.alk and "7알" in winA.lbl_players.text()
   and winA.alk.can_play and "[알까기]" in winA.list.item(0).text())
fca.calls.clear()
winA.on_shot(3, 0.0, -ak.MAXV)
call = fca.calls[-1]
ok("쏘면 바로 움직이고 · 끝 자리를 서버에", winA.alk.animating and call[0] == "act:alk_shot"
   and call[2]["stone"] == 3 and len(call[2]["result"]) == 14 and not winA.alk.can_play, call[2].get("stone"))
winA.alk.skip()
after = call[2]["result"]
app.processEvents()
ok("움직임이 끝나면 끝 자리 그대로(서버가 돌려주기 전에도 옛 자리로 돌아가지 않는다)",
   [(t["a"], t["y"]) for t in winA.alk.stones] == [(t["a"], t["y"]) for t in after] and not winA.alk.can_play)
fla.message.emit("omok-room-k1", "room", dict(ga, turn="w", state={"stones": after, "seq": 1,
                 "shot": {"id": 3, "vx": 0.0, "vy": -ak.MAXV, "by": "b", "from": ak.initial_stones()}},
                 updated_at="2026-12-10T01:01:00Z"))
ok("서버가 돌려준 내 수는 다시 움직이지 않는다", not winA.alk.animating and not winA.alk.can_play)
_fo, opp_after = ak.simulate(after, 10 if any(t["id"] == 10 and t["a"] for t in after) else 11, 0.0, ak.MAXV * 0.6)
fla.message.emit("omok-room-k1", "room", dict(ga, turn="b", state={"stones": opp_after, "seq": 2,
                 "shot": {"id": 11, "vx": 0.0, "vy": ak.MAXV * 0.6, "by": "w", "from": after}},
                 updated_at="2026-12-10T01:02:00Z"))
ok("상대가 치면 같은 움직임을 보여 준다", winA.alk.animating)
winA.alk.skip()
ok("…끝나면 서버 자리 · 내 차례", [t["a"] for t in winA.alk.stones] == [t["a"] for t in opp_after]
   and winA.alk.can_play)
last = [dict(t, a=(t["c"] == "b" or t["id"] == 13)) for t in opp_after]
only_w = next(t for t in last if t["id"] == 13)
fca.calls.clear()
winA.on_shot(6, 0.0, -ak.MAXV)
fla.message.emit("omok-room-k1", "room", dict(ga, turn="w", status="done", winner=A,
                 state={"stones": [dict(t, a=t["c"] == "b") for t in last], "seq": 3, "shot": {"id": 6, "vx": 0.0,
                        "vy": -ak.MAXV, "by": "b", "from": last}},
                 updated_at="2026-12-10T01:03:00Z", record={"wins": {A: 1, B: 0}, "draws": 0}))
ok("이기는 수 — 움직이는 동안은 승리 화면을 미룬다", winA.alk.animating and not winA.fx.isVisible())
winA.alk.skip()
app.processEvents()
ok("…움직임이 끝나면 승리 화면", winA.fx.isVisible() and winA.fx.winner == A)
winA.fx.dismiss()
fca.done.emit("act:alk_shot", {"code": "shot"}, omok.error_text("shot"))
ok("서버가 결과를 안 받으면 판을 다시 받는다", ("act:state", "state", {"room": "k1"}) in fca.calls)
winA.close()

dlg_g = InviteDialog(hub2, "게임 — 새 방 만들기", with_game=True)
ok("새 방 창 — 게임 고르기(오목 · 알까기 · 당구 4구, 처음엔 오목)", set(dlg_g.rb_game) == {"omok", "alkkagi", "carom"}
   and dlg_g.rb_game["omok"].isChecked())
dlg_g.rb_game["alkkagi"].setChecked(True)
dlg_g.cmb.setCurrentIndex(0)
dlg_g._ok()
ok("…알까기를 고르면 알까기", dlg_g.game == "alkkagi")
ok("초대 더 하기 창에는 게임 고르기가 없다", InviteDialog(hub2, "게임 — 초대 더 하기").rb_game == {})
popA = InvitePopup({"id": "z", "host": B, "game": "alkkagi"})
ok("초대 알림 — '알까기 한 판'", "알까기 한 판" in popA.lbl.text())
popA.close()
hubB = omok.Hub(Auth(), link=FakeLink(), caller=FakeCaller())
hubB.me = A
turns = []
hubB.my_turn.connect(lambda r_: turns.append(r_["id"]))
hubB.apply(dict(ga, turn="w", state={"stones": st0, "seq": 1}, updated_at="2026-12-10T02:00:00Z"), quiet=True)
hubB.apply(dict(ga, turn="b", state={"stones": st0, "seq": 2}, updated_at="2026-12-10T02:01:00Z"))
ok("알까기도 상대가 치면 '내 차례' 알림", turns == ["k1"])
fnA = (_ROOT / "supabase/functions/omok/index.ts").read_text(encoding="utf-8")
ok("서버 — 알까기 결과 검사(alkCheck) · 끝나면 전적(게임마다 따로)", "alkCheck(st, c, stone, vx, vy, b.result)" in fnA
   and 'game: r.game || "omok"' in fnA and "recKey(r)" in fnA)

print("\n[15] v1.61 — 당구 4구")
from planner import carom as cm  # noqa: E402
from planner.carom_board import CaromBoard  # noqa: E402
b0 = cm.initial_balls()
ok("공 넷 — 흰(먼저 하는 사람) · 노랑 · 빨강 둘", [t["c"] for t in b0] == ["white", "yellow", "red", "red"]
   and cm.CUE == {"b": 0, "w": 1})
ok("득점 · 파울 · 공타", cm.judge([2, 3], "b") == ("score", 1) and cm.judge([3, 2], "w") == ("score", 1)
   and cm.judge([2, 1, 3], "b") == ("foul", -1) and cm.judge([0], "w") == ("foul", -1)
   and cm.judge([2], "b") == ("miss", 0) and cm.judge([], "b") == ("miss", 0))
def _aim(frm, to, power):
    dx, dy = to[0] - frm[0], to[1] - frm[1]
    d = _m.hypot(dx, dy)
    return dx / d * cm.MAXV * power, dy / d * cm.MAXV * power
_fr, _fin, _hits = cm.simulate(b0, 0, *_aim((180, 330), (300, 250), 0.6))
ok("흰 공으로 빨간 공을 맞히면 맞힌 공에 그 빨간 공", _hits[:1] == [2] and len(_fr) > 10)
ok("같은 수는 같은 결과", cm.simulate(b0, 0, *_aim((180, 330), (300, 250), 0.6), frames=False)[1:] == (_fin, _hits))
_, _fw, _hw = cm.simulate(b0, 0, 0.0, -825.0)          # 끝 자리를 보므로 최대 세기와 상관없는 빠르기
_wb = next(t for t in _fw if t["id"] == 0)
ok("쿠션에 맞으면 튕겨 테이블 안에 남는다", _hw == [] and cm.R <= _wb["y"] <= cm.H - cm.R and _wb["y"] > 100, _wb)
ok("모든 공은 늘 테이블 안", all(cm.R - 0.5 <= t["x"] <= cm.W - cm.R + 0.5 and cm.R - 0.5 <= t["y"] <= cm.H - cm.R + 0.5
                              for t in _fin))
two = [{"id": 0, "c": "white", "x": 200.0, "y": 250.0, "a": True}, {"id": 1, "c": "yellow", "x": 950.0, "y": 450.0, "a": True},
       {"id": 2, "c": "red", "x": 400.0, "y": 250.0, "a": True}, {"id": 3, "c": "red", "x": 600.0, "y": 262.0, "a": True}]
lay = [{"id": 0, "c": "white", "x": 200.0, "y": 300.0, "a": True}, {"id": 1, "c": "yellow", "x": 950.0, "y": 450.0, "a": True},
       {"id": 2, "c": "red", "x": 420.0, "y": 250.0, "a": True}, {"id": 3, "c": "red", "x": 470.0, "y": 110.0, "a": True}]
_score_shot = None
for _deg10 in range(-600, 601, 5):                    # 빨간 공을 비껴 맞혀 옆의 빨간 공으로(각도 찾기)
    _a = _m.radians(_deg10 / 10)
    _sv = (cm.MAXV * 0.7 * _m.cos(_a), cm.MAXV * 0.7 * _m.sin(_a))
    if cm.judge(cm.simulate(lay, 0, *_sv, frames=False)[2], "b")[0] == "score":
        _score_shot = _sv
        break
_f2, _fin2, _h2 = cm.simulate(lay, 0, *(_score_shot or (cm.MAXV * 0.7, 0.0)))
ok("빨간 공 둘을 이어 맞히면 득점(비껴 맞히는 각도가 있다)", _score_shot is not None and cm.judge(_h2, "b") == ("score", 1), _h2)
_hd = cm.simulate(two, 0, cm.MAXV * 0.8, 0.0, frames=False)[2]
ok("정면으로 맞히면 흰 공이 멈춰 둘째 빨간 공에 못 간다(공타)", cm.judge(_hd, "b") == ("miss", 0), _hd)
_pr = cm.predict(two, 0, cm.MAXV * 0.8, 0.0)
ok("예상 — 처음 맞는 공 · 닿는 자리 · 두 공이 갈 길", _pr["hit"] == 2 and abs(_pr["contact"][0] - (400 - 2 * cm.R)) < 1
   and len(_pr["it_after"]) >= 2)
_pb = cm.predict(b0, 0, 0.0, -cm.MAXV * 0.6)
ok("예상 — 쿠션에서 꺾이는 길(위 쿠션에 맞고 내려온다)", _pb["hit"] is None and len(_pb["path"]) >= 3
   and abs(_pb["path"][1][1] - cm.R) < 1, _pb["path"][:3])

print("  · v1.62 당점")
ok("당점 — 원 밖은 원 위로 · 소수 둘째 자리 · 이상한 값은 가운데", cm.clamp_spin(3, 4) == (0.6, 0.8)
   and cm.clamp_spin(0.123, -0.456) == (0.12, -0.46) and cm.clamp_spin(float("nan"), 1) == (0.0, 0.0)
   and cm.clamp_spin("x", 1) == (0.0, 0.0))
ok("당점 이름", cm.spin_text(0, 0) == "가운데" and cm.spin_text(0, 0.8) == "밀어치기"
   and cm.spin_text(0.5, -0.5) == "끌어치기 · 오른쪽 회전" and cm.spin_text(-0.6, 0) == "왼쪽 회전")
_fd = [{"id": 0, "c": "white", "x": 200.0, "y": 250.0, "a": True}, {"id": 1, "c": "yellow", "x": 950.0, "y": 450.0, "a": True},
       {"id": 2, "c": "red", "x": 500.0, "y": 250.0, "a": True}, {"id": 3, "c": "red", "x": 900.0, "y": 60.0, "a": True}]
def _cue_x_after_hit(spin):
    fr, _f, _h = cm.simulate(_fd, 0, cm.MAXV * 0.5, 0.0, spin=spin)
    i = next(i for i, f in enumerate(fr) if f[2][0] > 520)              # 빨간 공이 맞아 나간 뒤
    return fr[min(i + 20, len(fr) - 1)][0][0]
_xc, _xf, _xd = _cue_x_after_hit((0, 0)), _cue_x_after_hit((0, 1)), _cue_x_after_hit((0, -1))
ok("정면 — 가운데는 그 자리 · 밀어치기는 따라가고 · 끌어치기는 되돌아온다", _xf > _xc + 60 and _xd < _xc - 60
   and abs(_xc - 472) < 15, (_xc, _xf, _xd))
_pf = cm.predict(_fd, 0, cm.MAXV * 0.5, 0.0, spin=(0, -1))
ok("예상 — 끌어치기면 맞은 뒤 수구가 뒤로 오는 길", _pf["me_after"][-1][0] < _pf["contact"][0] - 150, _pf["me_after"][-1])
_tb = [{"id": 0, "c": "white", "x": 500.0, "y": 400.0, "a": True}, {"id": 1, "c": "yellow", "x": 950.0, "y": 450.0, "a": True},
       {"id": 2, "c": "red", "x": 60.0, "y": 60.0, "a": True}, {"id": 3, "c": "red", "x": 60.0, "y": 440.0, "a": True}]
_r0 = cm.simulate(_tb, 0, 0.0, -660.0, frames=False, spin=(0, 0))[1][0]
_rr = cm.simulate(_tb, 0, 0.0, -660.0, frames=False, spin=(1, 0))[1][0]
_rl = cm.simulate(_tb, 0, 0.0, -660.0, frames=False, spin=(-1, 0))[1][0]
ok("쿠션 — 오른쪽 회전은 오른쪽으로 · 왼쪽 회전은 왼쪽으로 더 꺾인다(가운데는 곧게)", abs(_r0["x"] - 500) < 1
   and _rr["x"] > 600 and _rl["x"] < 400 and abs((_rr["x"] - 500) + (_rl["x"] - 500)) < 1, (_r0, _rr, _rl))
_pp = cm.predict(_tb, 0, 0.0, -660.0, spin=(1, 0))["path"]
ok("예상 길도 회전만큼 꺾인다(움직임과 거의 같은 자리)", len(_pp) >= 3 and abs(_pp[2][0] - _rr["x"]) < 15, _pp[:3])
_fm = cm.simulate(_tb, 0, 0.0, -cm.MAXV, spin=(1, 0))[0]
_pm = cm.predict(_tb, 0, 0.0, -cm.MAXV, spin=(1, 0))["path"]
ok("최대 세기에서도 예상 길의 꺾이는 점을 실제로 지난다", len(_pm) >= 4 and all(
    min(_m.hypot(f[0][0] - x_, f[0][1] - y_) for f in _fm) < cm.R for x_, y_ in _pm), _pm)
ok("회전은 같은 수면 같은 결과", cm.simulate(_tb, 0, 30.0, -cm.MAXV * 0.9, frames=False, spin=(0.4, -0.7))
   == cm.simulate(_tb, 0, 30.0, -cm.MAXV * 0.9, frames=False, spin=(0.4, -0.7)))
_lk = [cm.simulate(_tb, 0, vx_, -cm.MAXV, frames=False, spin=sp_)[1] for vx_ in (0.0, 700.0, -900.0)
       for sp_ in ((1, 0), (-1, 0), (0.7, 0.7), (-0.7, -0.7))]
ok("세게 회전을 줘도 공은 테이블 안", all(cm.R - 0.01 <= t["x"] <= cm.W - cm.R + 0.01 and cm.R - 0.01 <= t["y"]
                                     <= cm.H - cm.R + 0.01 for f_ in _lk for t in f_))

cb = CaromBoard()
cb.resize(700, 400)
cb.show()
cb.set_state(b0, True, "b")
cshots = []
cb.shot.connect(lambda i, x_, y_: cshots.append((i, x_, y_)))
ok("테이블은 가로로 길다 · 판을 돌리지 않는다", cb.to_screen(cm.W, cm.H).x() - cb.to_screen(0, 0).x()
   > 1.8 * (cb.to_screen(cm.W, cm.H).y() - cb.to_screen(0, 0).y()) and not cb.flip)
pa, pb_ = cb.to_screen(600, 100).toPoint(), cb.to_screen(500, 100).toPoint()
QTest.mousePress(cb, Qt.LeftButton, Qt.NoModifier, pa)
QTest.mouseMove(cb, pb_)
ok("테이블 어디를 눌러도 내 수구(흰 공)를 겨눈다", cb.aim() is not None and cb.aim()[0]["id"] == 0
   and not cb.grab().isNull())
QTest.mouseRelease(cb, Qt.LeftButton, Qt.NoModifier, pb_)
ok("…놓으면 끈 반대쪽(오른쪽)으로 · 끈 만큼", len(cshots) == 1 and cshots[0][0] == 0 and cshots[0][1] > 0
   and abs(cshots[0][1] - cm.MAXV * 100 / cm.MAXDRAG) < cm.MAXV * 0.03, cshots)
cb.set_state(b0, True, "w")
cshots.clear()
QTest.mousePress(cb, Qt.LeftButton, Qt.NoModifier, pa)
QTest.mouseRelease(cb, Qt.LeftButton, Qt.NoModifier, pb_)
ok("백이면 노란 공이 내 수구", cshots and cshots[0][0] == 1)
_tc, _trr, _tbtn = cb._tip_geom()
cshots.clear()
_reach = _trr * cb.TIP_REACH
QTest.mousePress(cb, Qt.LeftButton, Qt.NoModifier, QPoint(int(_tc.x()), int(_tc.y() - _reach)))
QTest.mouseRelease(cb, Qt.LeftButton, Qt.NoModifier, QPoint(int(_tc.x()), int(_tc.y() - _reach)))
ok("당점 — 오른쪽 큰 공 위쪽을 누르면 밀어치기(치지는 않는다)", cb.spin[1] > 0.9 and abs(cb.spin[0]) < 0.1
   and not cshots and cb.aim() is None, cb.spin)
QTest.mousePress(cb, Qt.LeftButton, Qt.NoModifier, QPoint(int(_tc.x()), int(_tc.y())))
QTest.mouseMove(cb, QPoint(int(_tc.x() + _reach), int(_tc.y() + _reach)))
QTest.mouseRelease(cb, Qt.LeftButton, Qt.NoModifier, QPoint(int(_tc.x() + _reach), int(_tc.y() + _reach)))
ok("…끌면 따라가고 원 밖은 원 위로(오른쪽 아래 = 끌어치기 · 오른쪽 회전)", cb.spin[0] > 0.6 and cb.spin[1] < -0.6
   and abs(_m.hypot(*cb.spin) - 1) < 0.02 and cm.spin_text(*cb.spin) == "끌어치기 · 오른쪽 회전", cb.spin)
_img = cb.grab()
QTest.mouseClick(cb, Qt.LeftButton, Qt.NoModifier, _tbtn.center().toPoint())
ok("[가운데] 를 누르면 가운데로 · 그림이 그려진다", cb.spin == (0.0, 0.0) and not _img.isNull())
cb.set_spin(0.5, 0.5)
QTest.mouseDClick(cb, Qt.LeftButton, Qt.NoModifier, QPoint(int(_tc.x()), int(_tc.y())))
ok("…큰 공을 두 번 눌러도 가운데로", cb.spin == (0.0, 0.0), cb.spin)
ok("테이블은 당점 자리 왼쪽에(겹치지 않는다)", cb.to_screen(cm.W, 0).x() + cb.RAIL < _tc.x() - _trr)
cb.close()

fcc, flc = FakeCaller(), FakeLink()
hubC = omok.Hub(Auth(), link=flc, caller=fcc)
hubC.member_fetch = lambda auth: []
hubC.trophy_fetch = lambda auth: None
gc_ = dict(room, id="c1", topic="omok-room-c1", game="carom", black=A, white=B, turn="b", moves=[],
           state={"balls": lay, "score": {"b": cm.TARGET - 1, "w": 3}, "shot": None, "seq": 4, "last": None},
           updated_at="2026-12-10T06:00:00Z", record={"wins": {A: 0, B: 0}, "draws": 0})
fcc.done.emit("hello", {"email": A, "inbox": "omok-inbox-ac", "rooms": [gc_]}, "")
winC = OmokWindow(hubC)
winC.resize(900, 640)
winC.show()
winC.list.setCurrentRow(0)
app.processEvents()
ok("당구 방 — 테이블 · 점수 · 목표 점수", winC.stack.currentWidget() is winC.car and f"{cm.TARGET - 1}점" in winC.lbl_players.text()
   and f"{cm.TARGET}점 먼저" in winC.lbl_players.text() and winC.car.can_play and "[당구 4구]" in winC.list.item(0).text())
fcc.calls.clear()
winC.car.set_spin(0.0, 0.0)
winC.on_shot(0, *_score_shot)
callC = fcc.calls[-1]
ok("v1.62 — 칠 때 당점도 서버에(가운데 = [0, 0])", callC[2].get("spin") == [0.0, 0.0], callC[2].get("spin"))
ok("치면 바로 움직이고 · 끝 자리 · 맞힌 공을 서버에", winC.car.animating and callC[1] == "bil_shot"
   and len(callC[2]["result"]) == 4 and set(callC[2]["hits"]) >= {2, 3}, callC[2].get("hits"))
winC.car.skip()
app.processEvents()
flc.message.emit("omok-room-c1", "room", dict(gc_, status="done", winner=A, turn="b",
                 state={"balls": callC[2]["result"], "score": {"b": cm.TARGET, "w": 3}, "seq": 5,
                        "last": {"by": "b", "kind": "score", "pts": 1},
                        "shot": {"id": 0, "vx": _score_shot[0], "vy": _score_shot[1], "by": "b", "from": lay}},
                 updated_at="2026-12-10T06:01:00Z", record={"wins": {A: 1, B: 0}, "draws": 0}))
app.processEvents()
ok(f"{cm.TARGET}점이면 끝 — 승리 화면 · 마지막 공 '득점'", winC.fx.isVisible() and "득점" in winC.lbl_players.text()
   and f"{cm.TARGET}점" in winC.lbl_players.text(), winC.lbl_players.text())
ok("v1.78 — 세기 최대 1980(v1.62 의 1650 에서 +20%) · 5점 먼저", cm.MAXV == 1980.0 and cm.TARGET == 5)
winC.fx.dismiss()
opp_from = callC[2]["result"]
flc.message.emit("omok-room-c1", "room", dict(gc_, status="playing", winner=None, turn="b",
                 state={"balls": opp_from, "score": {"b": 0, "w": 1}, "seq": 7,
                        "last": {"by": "w", "kind": "miss", "pts": 0},
                        "shot": {"id": 1, "vx": -cm.MAXV * 0.5, "vy": 0.0, "by": "w", "from": opp_from}},
                 updated_at="2026-12-10T06:05:00Z"))
ok("상대가 치면 같은 움직임을 보여 준다", winC.car.animating)
winC.car.skip()
winC.close()
fnC = (_ROOT / "supabase/functions/omok/index.ts").read_text(encoding="utf-8")
ok("서버 — 당구 결과 검사 · 득점이면 차례 유지 · 목표 점수면 승", "bilCheck(balls, c, vx, vy, b.result, b.hits)" in fnC
   and 'turn: j.kind === "score" && !won ? c : o' in fnC and "BIL_TARGET" in fnC)
if _npx and _node and os.path.exists(_rules_js):
    _b2 = _sp2.run([_npx, "-y", "esbuild@0.24.0", str(_ROOT / "supabase/functions/omok/rules.ts"), "--format=esm",
                    "--log-level=warning", "--outfile=" + _rules_js], capture_output=True, text=True, timeout=120)
    js2 = ("import {bilInit, bilJudge, BIL_R, BIL_W, BIL_H, BIL_TARGET, BIL_MAXV, bilCheck, bilSpin} from "
           + json.dumps("file://" + _rules_js) + "; const hs=[[2,3],[3,2],[2,1,3],[0],[2],[]];"
           " console.log(JSON.stringify({init: bilInit(), b: hs.map(h=>bilJudge(h,'b')), w: hs.map(h=>bilJudge(h,'w')),"
           " r: BIL_R, w_: BIL_W, h: BIL_H, t: BIL_TARGET, mv: BIL_MAXV,"
           " bad: bilCheck(bilInit(),'b',100,0,[{id:0,x:5000,y:1},{id:1,x:1,y:1},{id:2,x:1,y:1},{id:3,x:1,y:1}],[]),"
           " cue: bilCheck(bilInit(),'b',100,0,bilInit(),[0]),"
           " sp: [[3,4],[0.123,-0.456],[0.71,0.71],['x',1],[1],null,[-0.004,0.996]].map(bilSpin)}));")
    _o2 = _sp2.run([_node, "--input-type=module", "-e", js2], capture_output=True, text=True, timeout=60)
    rc = json.loads(_o2.stdout or "{}")
    hs_ = [[2, 3], [3, 2], [2, 1, 3], [0], [2], []]
    ok("서버 rules.ts 와 PC 의 당구 배치 · 판정 · 크기가 같다",
       [dict(t, x=float(t["x"]), y=float(t["y"])) for t in rc["init"]] == cm.initial_balls()
       and [(d["kind"], d["pts"]) for d in rc["b"]] == [cm.judge(h, "b") for h in hs_]
       and [(d["kind"], d["pts"]) for d in rc["w"]] == [cm.judge(h, "w") for h in hs_]
       and rc["r"] == cm.R and rc["w_"] == cm.W and rc["h"] == cm.H and rc["t"] == cm.TARGET and rc["mv"] >= cm.MAXV)
    ok("서버 — 테이블 밖 자리 · 내 수구를 맞혔다는 결과는 받지 않는다", rc["bad"] is None and rc["cue"] is None)
    _spc = [cm.clamp_spin(*v) for v in ((3, 4), (0.123, -0.456), (0.71, 0.71), ("x", 1))] + [(0.0, 0.0), (0.0, 0.0),
                                                                                          cm.clamp_spin(-0.004, 0.996)]
    ok("v1.62 — 서버 당점 정리(bilSpin)가 PC(clamp_spin)와 같다", [tuple(v) for v in rc["sp"]] == _spc, (rc["sp"], _spc))
ok("v1.62 — 서버가 당점을 shot 에 둔다(상대 PC 가 같은 회전으로 다시 그린다)", "spin: bilSpin(b.spin)" in fnC)

print("\n[16] v1.63 — 닉네임(이메일 대신)")
omok.NICKS.clear()
ok("닉네임 정리 — 빈칸 줄임 · 12자까지 · '@' '<' '>' 안 됨 · 빈 글은 지우기",
   omok.clean_nick("  길동  짱 ") == "길동 짱" and omok.clean_nick("") == "" and omok.clean_nick("   ") == ""
   and omok.clean_nick("가" * 12) == "가" * 12 and omok.clean_nick("가" * 13) is None
   and omok.clean_nick("a@b") is None and omok.clean_nick("<b>x</b>") is None and omok.clean_nick(5) is None)
ok("이름 — 닉네임이 없으면 이메일", omok.name(B) == B)
fcn, fln = FakeCaller(), FakeLink()
hubN = omok.Hub(Auth(), link=fln, caller=fcn)
hubN.member_fetch = lambda auth: []
hubN.trophy_fetch = lambda auth: None
gn = dict(room, id="n1", topic="omok-room-n1", game="omok", black=A, white=B, turn="b", moves=[],
          updated_at="2026-12-10T07:00:00Z", record={"wins": {A: 2, B: 1}, "draws": 0}, nicks={B: "번개"})
fcn.done.emit("hello", {"email": A, "inbox": "omok-inbox-an", "rooms": [gn], "nick": ""}, "")
winN = OmokWindow(hubN)
winN.show()
winN.list.setCurrentRow(0)
app.processEvents()
_l0 = winN.list.item(0).text().split("\n")
_pl = _plain(winN.lbl_players.text())
ok("방 목록 · 판 · 전적에 상대 닉네임 — v1.64 닉네임 바로 아래 줄에 이메일", _l0[:2] == ["번개", B]
   and "번개 " + B in _pl and "나 " + A in _pl and "vs 번개" in winN.lbl_record.text(),
   (_l0, _pl, winN.lbl_record.text()))
ok("[닉네임 설정] 은 [새로고침] 왼쪽", winN.btn_nick.isVisible()
   and winN.btn_nick.mapTo(winN, winN.btn_nick.rect().topLeft()).x()
   < winN.btn_refresh.mapTo(winN, winN.btn_refresh.rect().topLeft()).x())
ok("닉네임을 안 정했으면 — 나: 이메일 + 안내", A in winN.lbl_me.text() and "닉네임" in winN.lbl_me.text())
fcn.calls.clear()
winN._ask_nick = lambda cur: ("  달빛  ", True)
winN.on_nick()
ok("[닉네임 설정] — 정리한 이름을 서버에", fcn.calls and fcn.calls[-1][1] == "nick_set"
   and fcn.calls[-1][2] == {"nick": "달빛"}, fcn.calls[-1:])
fcn.done.emit("nick", {"nick": "달빛"}, "")
app.processEvents()
ok("서버가 받으면 — 나: 닉네임", hubN.nick == "달빛" and winN.lbl_me.text() == "나: 달빛\n" + A and omok.name(A) == "달빛")
fcn.calls.clear()
winN._ask_nick = lambda cur: ("a@b.c", True)
winN.on_nick()
ok("못 쓰는 이름은 보내지 않고 까닭을 보여 준다", not fcn.calls and "12자" in winN.lbl_err.text(), winN.lbl_err.text())
winN._ask_nick = lambda cur: ("아무개", False)
fcn.calls.clear()
winN.on_nick()
ok("[취소] 면 아무것도 안 한다", not fcn.calls)
fcn.done.emit("act:nick_set", {"code": "nick_taken"}, omok.error_text("nick_taken"))
hubN.failed.emit("nick", omok.error_text("nick_taken"), "nick_taken")
app.processEvents()
ok("다른 사람이 쓰는 이름이면 알려 준다", "다른 사람이 쓰는" in winN.lbl_err.text(), winN.lbl_err.text())
fln.message.emit("omok-room-n1", "room", dict(gn, nicks={A: "달빛", B: "천둥"}, updated_at="2026-12-10T07:01:00Z"))
app.processEvents()
ok("상대가 닉네임을 바꾸면 실시간으로 바뀐다", "천둥" in winN.list.item(0).text() and "천둥" in winN.lbl_players.text())
hubN.my_turn.emit(gn)
hubN.members = [C, B]
fcn.calls.clear()
dlgN = InviteDialog(hubN)
names = [dlgN.cmb.itemText(i) for i in range(dlgN.cmb.count())]
datas = [dlgN.cmb.itemData(i) for i in range(dlgN.cmb.count())]
ok("초대 고르기 — 닉네임(없으면 이메일)으로 보이고 · 고르면 이메일로 초대", "천둥" in names and C in names
   and B not in names and set(datas) == {B, C}, (names, datas))
ok("초대 창을 열면 닉네임을 다시 묻는다(아는 이메일만)", any(c[1] == "nicks" and set(c[2]["emails"]) >= {B, C}
                                                  for c in fcn.calls), fcn.calls)
fcn.done.emit("nicks", {"nicks": {C: "별"}}, "")
app.processEvents()
ok("…답이 오면 바로 이름이 바뀐다", "별" in [dlgN.cmb.itemText(i) for i in range(dlgN.cmb.count())])
dlgN.close()
popN = InvitePopup({"id": "pn", "host": C, "invited": [A], "status": "waiting"})
ok("초대 알림 — 닉네임으로", "별" in popN.lbl.text() and C not in popN.lbl.text(), popN.lbl.text())
popN.close()
omok.NICKS[C] = "<i>x"
popX = InvitePopup({"id": "px", "host": C, "invited": [A], "status": "waiting"})
ok("초대 알림 — 이름은 글자 그대로(꾸밈 글이 먹지 않는다)", "&lt;i&gt;" in popX.lbl.text())
popX.close()
winN.celebrate(B)
ok("승리 화면도 닉네임", winN.fx.winner == "천둥")
winN.fx.dismiss()
winN.close()
fnN = (_ROOT / "supabase/functions/omok/index.ts").read_text(encoding="utf-8")
ok("서버 — nick_set · nicks · 방마다 nicks · 겹치면 nick_taken", 'act === "nick_set"' in fnN and 'act === "nicks"' in fnN
   and "nicks: nk" in fnN and '"nick_taken"' in fnN and "cleanNick(b.nick)" in fnN)
if _npx and _node and os.path.exists(_rules_js):
    _sp2.run([_npx, "-y", "esbuild@0.24.0", str(_ROOT / "supabase/functions/omok/rules.ts"), "--format=esm",
              "--log-level=warning", "--outfile=" + _rules_js], capture_output=True, text=True, timeout=120)
    _samples = ["  길동  짱 ", "", "   ", "가" * 12, "가" * 13, "a@b", "<b>x</b>", "탭\t이름", "ab\u0001"]
    js3 = ("import {cleanNick, NICK_MAX} from " + json.dumps("file://" + _rules_js) + "; console.log(JSON.stringify("
           "{r: " + json.dumps(_samples) + ".map(cleanNick), n: cleanNick(5), m: NICK_MAX}));")
    _o3 = _sp2.run([_node, "--input-type=module", "-e", js3], capture_output=True, text=True, timeout=60)
    r3 = json.loads(_o3.stdout or "{}")
    ok("서버 cleanNick 과 PC clean_nick 이 같다", r3.get("r") == [omok.clean_nick(x) for x in _samples]
       and r3.get("n") is None and r3.get("m") == omok.NICK_MAX, (r3, [omok.clean_nick(x) for x in _samples]))
omok.NICKS.clear()

print("\n[17] v1.64 — 1:1 채팅 · 방 나가기 = 방과 채팅 지우기")
omok.NICKS.clear()
ok("채팅 정리 — 줄바꿈 · 제어 문자는 빈칸 하나 · 앞뒤 빈칸 · 1~300자",
   omok.clean_chat("  안녕\n\n하세요 ") == "안녕 하세요" and omok.clean_chat(" \n ") is None
   and omok.clean_chat("가" * 300) == "가" * 300 and omok.clean_chat("가" * 301) is None and omok.clean_chat(3) is None)
fct, flt = FakeCaller(), FakeLink()
hubT = omok.Hub(Auth(), link=flt, caller=fct)
hubT.member_fetch = lambda auth: []
hubT.trophy_fetch = lambda auth: None
rt1 = dict(room, id="t1", topic="omok-room-t1", game="omok", black=A, white=B, turn="b", moves=[],
           updated_at="2026-12-11T01:00:00Z", nicks={B: "번개"})
rt2 = dict(room, id="t2", topic="omok-room-t2", game="alkkagi", black=B, white=A, turn="b", moves=[],
           updated_at="2026-12-11T00:00:00Z")
rt3 = {"id": "t3", "host": A, "guest": None, "invited": [C], "status": "waiting", "topic": "omok-room-t3",
       "game": "omok", "updated_at": "2026-12-10T23:00:00Z"}
fct.done.emit("hello", {"email": A, "inbox": "omok-inbox-at", "rooms": [rt1, rt2, rt3], "nick": "달빛"}, "")
winT = OmokWindow(hubT)
winT.show()
for i in range(winT.list.count()):
    if winT.list.item(i).data(Qt.UserRole) == "t1":
        winT.list.setCurrentRow(i)
app.processEvents()
ok("1:1 방을 고르면 채팅을 받아 온다(한 번)", [c for c in fct.calls if c[1] == "chat_list"] == [("chat:t1", "chat_list", {"room": "t1"})]
   and winT.ed_chat.isEnabled() and "번개 님과 채팅" in winT.lbl_chat.text(), fct.calls)
fct.done.emit("chat:t1", {"room": "t1", "chat": [{"id": 1, "from": B, "text": "<b>안녕</b>", "at": "2026-12-11T01:00:05Z"},
                                                  {"id": 2, "from": A, "text": "반가워", "at": "2026-12-11T01:00:09Z"}]}, "")
app.processEvents()
_chat = winT.chat_view.toPlainText()
ok("채팅 — 상대는 닉네임 · 나는 '나' · 글은 글자 그대로(꾸밈 글이 먹지 않는다)", "번개" in _chat and "<b>안녕</b>" in _chat
   and "나" in _chat and "반가워" in _chat and _chat.index("안녕") < _chat.index("반가워"), _chat)
fct.calls.clear()
winT.ed_chat.setText("  한 판 더?  ")
QTest.keyClick(winT.ed_chat, Qt.Key_Return)
ok("Enter 로 보내기 — 정리한 글 · 칸은 비운다", fct.calls == [("chatsend", "chat_send", {"room": "t1", "text": "한 판 더?"})]
   and winT.ed_chat.text() == "", fct.calls)
fct.done.emit("chatsend", {"message": {"room": "t1", "id": 3, "from": A, "text": "한 판 더?", "at": "2026-12-11T01:01:00Z"}}, "")
_in = []
hubT.chat_in.connect(lambda rid, m: _in.append((rid, m.get("id"))))
flt.message.emit("omok-room-t1", "chat", {"room": "t1", "id": 3, "from": A, "text": "한 판 더?", "at": "2026-12-11T01:01:00Z"})
app.processEvents()
ok("내가 보낸 것이 방 채널로 다시 와도 한 번만 · 알림 없음", [m["id"] for m in hubT.chats["t1"]].count(3) == 1 and not _in)
flt.message.emit("omok-inbox-at", "chat", {"room": "t1", "id": 4, "from": B, "text": "좋아", "at": "2026-12-11T01:01:30Z"})
flt.message.emit("omok-room-t1", "chat", {"room": "t1", "id": 4, "from": B, "text": "좋아", "at": "2026-12-11T01:01:30Z"})
app.processEvents()
ok("상대 말 — 두 곳으로 와도 한 번 · 바로 보인다", [m["id"] for m in hubT.chats["t1"]].count(4) == 1 and _in == [("t1", 4)]
   and "좋아" in winT.chat_view.toPlainText())
flt.message.emit("omok-room-t2", "chat", {"room": "t2", "id": 9, "from": B, "text": "알까기 하자", "at": "2026-12-11T01:02:00Z"})
app.processEvents()
_t2 = next(winT.list.item(i) for i in range(winT.list.count()) if winT.list.item(i).data(Qt.UserRole) == "t2")
ok("다른 방에 온 말 — 목록에 💬 1", "💬 1" in _t2.text(), _t2.text())
winT.list.setCurrentItem(_t2)
app.processEvents()
ok("그 방을 고르면 💬 표시가 사라진다", "💬" not in _t2.text() and winT.current == "t2", _t2.text())
for i in range(winT.list.count()):
    if winT.list.item(i).data(Qt.UserRole) == "t3":
        winT.list.setCurrentRow(i)
app.processEvents()
ok("상대가 아직 없는 방은 채팅을 쓸 수 없다(안내)", not winT.ed_chat.isEnabled() and "상대가 들어오면" in winT.lbl_chat.text())
try:
    hubT.send_chat("t1", "   ")
    _bad = False
except omok.OmokError as e:
    _bad = e.code == "chat_bad"
ok("빈 글은 보내지 않는다", _bad)
# 방 나가기 — 묻고 · 서버에 leave · 목록 · 채팅에서 사라진다
for i in range(winT.list.count()):
    if winT.list.item(i).data(Qt.UserRole) == "t1":
        winT.list.setCurrentRow(i)
app.processEvents()
_asked = []
winT._confirm = lambda text: _asked.append(text) or True
fct.calls.clear()
winT.on_leave()
app.processEvents()
ok("방 나가기 — '방과 채팅이 지워집니다' 를 묻고 · 서버에 leave · 목록 · 채팅에서 바로 사라진다",
   _asked and "채팅이 지워집니다" in _asked[0] and ("act:leave", "leave", {"room": "t1"}) in fct.calls
   and "t1" not in hubT.rooms and "t1" not in hubT.chats, (_asked, fct.calls))
flt.message.emit("omok-inbox-at", "room", dict(rt2, status="closed", updated_at="2026-12-11T02:00:00Z"))
app.processEvents()
ok("상대가 나가면(서버가 '닫힘') 그 방 · 채팅도 사라진다", "t2" not in hubT.rooms and "t2" not in hubT.chats)
winT.close()
fnT = (_ROOT / "supabase/functions/omok/index.ts").read_text(encoding="utf-8")
_leave = fnT[fnT.index('if (act === "leave")'):fnT.index('if (act === "chat_list")')]
ok("서버 — 나가기는 방을 지운다(채팅은 방에 딸려 지워진다) · 닫힘을 알린다", '.delete().eq("id", r.id)' in _leave
   and 'status: "closed"' in _leave and "save(r" not in _leave)
ok("서버 — 채팅은 두 사람만 · 상대가 있어야 · 방 채널과 상대 초대함으로", 'act === "chat_send"' in fnT
   and '"chat_alone"' in fnT and 'event: "chat"' in fnT and "cleanChat(b.text)" in fnT
   and fnT.index('if (!isPlayer) return json({ error: "not_yours" }, 403);\n\n  if (act === "chat_list")') > 0)
_mw = (_ROOT / "python/planner/main_window.py").read_text(encoding="utf-8")
ok("게임 창을 안 보고 있으면 채팅이 알림으로", "hub.chat_in.connect(" in _mw)
if _npx and _node and os.path.exists(_rules_js):
    _sp2.run([_npx, "-y", "esbuild@0.24.0", str(_ROOT / "supabase/functions/omok/rules.ts"), "--format=esm",
              "--log-level=warning", "--outfile=" + _rules_js], capture_output=True, text=True, timeout=120)
    _cs = ["  안녕\n\n하세요 ", " \n ", "가" * 300, "가" * 301, "탭\t\t끝", "a\u0001\u0002b"]
    js4 = ("import {cleanChat, CHAT_MAX} from " + json.dumps("file://" + _rules_js) + "; console.log(JSON.stringify("
           "{r: " + json.dumps(_cs) + ".map(cleanChat), m: CHAT_MAX}));")
    _o4 = _sp2.run([_node, "--input-type=module", "-e", js4], capture_output=True, text=True, timeout=60)
    r4 = json.loads(_o4.stdout or "{}")
    ok("서버 cleanChat 과 PC clean_chat 이 같다", r4.get("r") == [omok.clean_chat(x) for x in _cs]
       and r4.get("m") == omok.CHAT_MAX, (r4, [omok.clean_chat(x) for x in _cs]))
omok.NICKS.clear()

print("\n[7] 서버 · 지킬 것")
fn = (_ROOT / "supabase/functions/omok/index.ts").read_text(encoding="utf-8")
ok("서버 — 구글에 직접 물어 사람을 정한다(우리 앱 토큰만 — v1.64.3)", "oauth2.googleapis.com/tokeninfo" in fn and "CLIENT_IDS" in fn and 'json({ error: "auth" }, 401)' in fn)
ok("서버 — 차례 · 빈칸 · 판 크기를 확인", '"turn"' in fn and '"taken_cell"' in fn and "x >= SIZE" in fn)
ok("서버 — 겹쳐 둔 수는 막는다(updated_at 이 같을 때만 저장)", '.eq("updated_at", r.updated_at)' in fn)
leak = [str(f) for f in list((_ROOT / "python").rglob("*.py")) + list((_ROOT / "supabase").rglob("*"))
        + list((_ROOT / "api").rglob("*.js"))
        if f.is_file() and "service_role" in f.read_text(encoding="utf-8", errors="ignore").replace(
            "SUPABASE_SERVICE_ROLE_KEY", "")]
ok("서비스 열쇠는 저장소에 없다(서버 환경 변수로만)", not leak, leak)
cron = (_ROOT / "api/push/cron.js").read_text(encoding="utf-8")
ok("서버가 잠들지 않게 — 아침 예약 작업이 하루 한 번 깨운다", 'action: "ping"' in cron and "pingOmok()" in cron)


def lum(h):
    h = h.lstrip("#")
    out = []
    for i in (0, 2, 4):
        c = int(h[i:i + 2], 16) / 255
        out.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * out[0] + 0.7152 * out[1] + 0.0722 * out[2]


def contrast(a, b):
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


ok("판 줄은 판 위에서 7:1 이상", contrast(pal.OMOK_LINE, pal.OMOK_BOARD) >= 7, round(contrast(pal.OMOK_LINE, pal.OMOK_BOARD), 1))
ok("흑돌 · 백돌이 판과 갈린다(3:1 이상)", contrast(pal.OMOK_BLACK, pal.OMOK_BOARD) >= 3
   and contrast(pal.OMOK_WHITE_EDGE, pal.OMOK_BOARD) >= 2 and contrast(pal.OMOK_WHITE, pal.OMOK_BLACK) >= 7)
ok("마지막 수 점이 흑돌 · 백돌 위에서 보인다", contrast(pal.OMOK_LAST, pal.OMOK_BLACK) >= 3
   and contrast(pal.OMOK_LAST, pal.OMOK_WHITE) >= 3)

print("\n" + ("모두 통과" if not FAIL else f"실패 {len(FAIL)}건: {FAIL}"))
_sys.exit(1 if FAIL else 0)
