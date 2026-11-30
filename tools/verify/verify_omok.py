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
ok("서버 판단과 같은 규칙(서버도 다섯 이상 · 15칸)", "n >= 5" in (_ROOT / "supabase/functions/omok/index.ts")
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
   and link._retry.isActive() and 1000 <= link._retry.remainingTime() <= 2000)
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
ok("고른 방 — 상태 · 흑백 · 단추", win.current == "r1" and win.lbl_status.text().startswith("내 차례")
   and "● 흑 " + B in win.lbl_players.text() and "○ 백 나" in win.lbl_players.text()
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
ok("새 방 — 초대 이메일(나는 뺀다)", asked and fc.calls == [("act:create", "create", {"invite": [B]})])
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
ok("실시간이 끊긴 동안엔 판을 다시 받는다", fc.calls == [("act:state", "state", {"room": "w9"})]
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
   and "기권" in win8.btn_resign.text() and win8.btn_resign.y() < win8.board.y()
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
ok("서버 — 판이 끝나면(이김 · 무승부 · 기권) 전적 표에 한 번", fn3.count("await finish(n);") == 2
   and 'if (n.status === "done") await finish(n);' in fn3 and 'onConflict: "room,round"' in fn3)
ok("서버 — 방을 보낼 때 두 사람 전적을 붙인다", "record: r.guest ?" in fn3 and "await viewOne(n)" in fn3
   and "return await viewAll(" in fn3)

print("\n[7] 서버 · 지킬 것")
fn = (_ROOT / "supabase/functions/omok/index.ts").read_text(encoding="utf-8")
ok("서버 — 구글에 직접 물어 사람을 정한다", "oauth2/v3/userinfo" in fn and 'json({ error: "auth" }, 401)' in fn)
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
