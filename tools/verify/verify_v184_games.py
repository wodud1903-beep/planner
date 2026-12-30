"""v1.84.0 — 숨은 게임 바로잡기(점검 차-2 ~ 차-7).

  [1] 서버 — 알까기 · 당구를 서버가 직접 셈한다 · 두는 중에 나가면 진 것으로 적는다(index.ts 를 가짜 DB 위에서 진짜로 돌린다)
  [2] 서버와 PC 의 셈이 마지막 자리까지 같다(무작위로 친 판들)
  [3] 첫 인사가 실패하면 다시 인사한다 · 죽은 연결을 알아챈다
  [4] 친 방 기준으로 정리 — 답이 오기 전에 다른 방으로 옮겨도 그 방에서 다시 칠 수 있다
  [5] '한 판 더' 뒤 첫 수도 움직인다 · 다른 방에 다녀와도 지난 수를 다시 보여 주지 않는다 · 겨누던 것이 남지 않는다
  [6] 상대 차례가 길어지면 판을 다시 받는다 · 나간 상대에게서 이긴 것을 알린다
  [7] 로그아웃하면 바로 '나감' 을 알린다
"""
import pathlib as _pl
_ROOT = _pl.Path(__file__).resolve().parents[2]
import sys as _sys
_sys.path.insert(0, str(_ROOT / "python"))
_sys.path.insert(0, str(_ROOT / "tools" / "verify" / "omok_server"))
import os as _os
_os.chdir(_ROOT / "python")

import json
import math
import os
import random
import tempfile
import time
from datetime import datetime, timedelta, timezone

os.environ["APPDATA"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, Qt, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

import run as srv  # noqa: E402
from planner import alkkagi as ak  # noqa: E402
from planner import carom as cm  # noqa: E402
from planner import members, omok  # noqa: E402
from planner.omok_window import OmokWindow  # noqa: E402

FAIL = []


def ok(name, cond, info=""):
    print(("  OK  " if cond else "  FAIL ") + name + ("" if cond or info == "" else f"  → {info}"))
    if not cond:
        FAIL.append(name)


A, B = "a@example.com", "b@example.com"

print("[1] 서버")
D = srv.build()
if D:
    good, out = srv.run(D, "v184.mjs")
    print(out.rstrip())
    ok("서버 검사", good)

    print("\n[2] 서버와 PC 의 셈")
    R = random.Random(184)
    st, cases, want = ak.initial_stones(), [], []
    while len(cases) < 250:
        live = [s for s in st if s["a"] and s["c"] == R.choice("bw")]
        if not live or sum(s["a"] for s in st) < 5:
            st = ak.initial_stones()
            continue
        a, v = R.random() * 2 * math.pi, R.uniform(50, ak.MAXV)
        c = {"st": st, "id": R.choice(live)["id"], "vx": round(v * math.cos(a), 3), "vy": round(v * math.sin(a), 3)}
        st = ak.simulate(c["st"], c["id"], c["vx"], c["vy"], frames=False)[1]
        cases.append(c)
        want.append([[s["id"], s["a"], s["x"], s["y"]] for s in st])
    got = srv.js(D, "D.map(c => R.alkSim(c.st, c.id, c.vx, c.vy).map(s => [s.id, s.a, s.x, s.y]))", cases)
    ok("알까기 250번 — 끝 자리 · 떨어진 알이 똑같다", got == want, [i for i in range(250) if got[i] != want[i]][:5])
    balls, cases, want = cm.initial_balls(), [], []
    for _i in range(250):
        a, v = R.random() * 2 * math.pi, R.uniform(50, cm.MAXV)
        c = {"b": balls, "cue": R.choice((0, 1)), "vx": round(v * math.cos(a), 3), "vy": round(v * math.sin(a), 3),
             "sp": cm.clamp_spin(R.uniform(-1, 1), R.uniform(-1, 1))}
        _f, balls, hits = cm.simulate(c["b"], c["cue"], c["vx"], c["vy"], frames=False, spin=c["sp"])
        cases.append(c)
        want.append([[[s["x"], s["y"]] for s in balls], hits])
    got = srv.js(D, "D.map(c => { const r = R.bilSim(c.b, c.cue, c.vx, c.vy, c.sp); "
                    "return [r.balls.map(s => [s.x, s.y]), r.hits]; })", cases)
    ok("당구 250번(당점 포함) — 끝 자리 · 맞힌 공이 똑같다", got == want, [i for i in range(250) if got[i] != want[i]][:5])
    now = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc)
    rooms = []
    for g, st_, mv in (("omok", None, [{"x": 1, "y": 1, "c": "b"}]), ("omok", None, []), ("carom", {"seq": 3}, []),
                       ("alkkagi", {"seq": 0}, [])):
        for turn in "bw":
            for hours in (1, 23.9, 24.1, 80):
                for status in ("playing", "done"):
                    rooms.append({"game": g, "state": st_, "moves": mv, "turn": turn, "status": status, "guest": B, "host": A,
                                  "black": A, "white": B, "updated_at": (now - timedelta(hours=hours)).isoformat()})
    got = srv.js(D, f"D.map(r => R.leaveLoses(r, {json.dumps(A)}, {int(now.timestamp() * 1000)}))", rooms)
    want = [omok.leave_loses(r, A, now) for r in rooms]
    ok("나가면 진 것인가 — 서버와 PC 가 같다", got == want and True in want and False in want)
else:
    print("  (건너뜀) node 가 없어 서버를 돌려 보지 못했습니다")


class Auth:
    access_token = "tok"

    def valid_token(self):
        return "tok"

    def is_connected(self):
        return True

    def _headers(self):
        return {"Authorization": "Bearer " + self.access_token}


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
        self.topics, self.connected = set(), True

    def connect_now(self):
        pass

    def close(self):
        pass

    def join(self, t):
        self.topics.add(t)

    def leave(self, t):
        self.topics.discard(t)

    def broadcast(self, *a):
        pass


def make(rooms=None):
    clock = [1000.0]
    fc, fl = FakeCaller(), FakeLink()
    hub = omok.Hub(Auth(), link=fl, caller=fc, clock=lambda: clock[0])
    hub.member_fetch = lambda auth: []
    hub.trophy_fetch = lambda auth: None
    hub.started = True
    if rooms is not None:
        fc.done.emit("hello", {"email": A, "inbox": "in", "rooms": rooms}, "")
    return hub, fc, fl, clock


def room(rid, game="alkkagi", at="2026-12-30T01:00:00Z", **kw):
    r = {"id": rid, "host": A, "guest": B, "invited": [], "status": "playing", "moves": [], "turn": "b", "winner": None,
         "black": A, "white": B, "round": 1, "topic": "omok-room-" + rid, "game": game, "updated_at": at, "nicks": {},
         "state": {"stones": ak.initial_stones(), "shot": None, "seq": 0} if game == "alkkagi" else
                  {"balls": cm.initial_balls(), "score": {"b": 0, "w": 0}, "shot": None, "seq": 0, "last": None}
                  if game == "carom" else None,
         "record": {"wins": {A: 0, B: 0}, "draws": 0}}
    r.update(kw)
    return r


def pick(win, rid):
    for i in range(win.list.count()):
        if win.list.item(i).data(Qt.UserRole) == rid:
            win.list.setCurrentRow(i)
    app.processEvents()


print("\n[3] 첫 인사 · 연결")
hub, fc, fl, clock = make()
hub.started = False
hub.start()
win = OmokWindow(hub)
win.show()
fc.done.emit("hello", {"code": ""}, "서버에 닿지 못했습니다.")
ok("첫 인사가 실패하면 잠시 뒤 다시 하기로 한다(5초)", hub._hello_timer.isActive() and hub._hello_timer.interval() == 5000)
ok("…창에도 알린다", "저절로 다시 연결" in win.lbl_err.text(), win.lbl_err.text())
fc.calls.clear()
hub._hello_timer.timeout.emit()
ok("…다시 인사한다", fc.calls == [("hello", "hello", {})])
for _ in range(9):
    fc.done.emit("hello", {"code": ""}, "서버에 닿지 못했습니다.")
ok("계속 안 되면 간격이 늘어 5분에서 멈춘다", hub._hello_timer.isActive() and hub._hello_timer.interval() == 300_000)
fc.calls.clear()
fl.state.emit(True)
ok("실시간이 붙으면 기다리지 않고 바로 인사한다", fc.calls == [("hello", "hello", {})] and not hub._hello_timer.isActive())
fl.state.emit(True)
ok("답을 기다리는 중이면 겹쳐 묻지 않는다", len(fc.calls) == 1)
fc.done.emit("hello", {"email": A, "inbox": "in", "rooms": []}, "")
ok("되면 — 안내를 지우고 초대함을 듣는다", win.lbl_err.text() == "" and "in" in fl.topics and hub._hello_tries == 0)
fc.done.emit("hello", {"code": ""}, "서버에 닿지 못했습니다.")
ok("한 번 된 뒤 저절로 하는 인사가 실패하면 조용히 다시", win.lbl_err.text() == "" and hub._hello_timer.isActive())
win.on_refresh()
fc.done.emit("hello", {"code": ""}, "서버에 닿지 못했습니다.")
ok("[새로고침] 을 눌러 실패하면 알린다", "닿지 못했습니다" in win.lbl_err.text())
hub.stop()
ok("끄면 더 인사하지 않는다", not hub._hello_timer.isActive())
win.close()


class FakeWS(QObject):
    connected = Signal()
    disconnected = Signal()
    textMessageReceived = Signal(str)

    def __init__(self):
        super().__init__()
        self.out, self.opened, self.aborted = [], 0, 0

    def open(self, url):
        self.opened += 1

    def sendTextMessage(self, t):
        self.out.append(json.loads(t))

    def close(self):
        pass

    def abort(self):
        self.aborted += 1


ws = FakeWS()
link = omok.RealtimeLink(socket_factory=lambda: ws)
link.join("omok-room-1")
link.connect_now()
ws.connected.emit()
link._heartbeat()
ws.textMessageReceived.emit(json.dumps({"topic": "phoenix", "event": "phx_reply", "payload": {}}))
link._heartbeat()
ok("심장박동에 답이 오면 그대로 이어 간다", link.connected and ws.aborted == 0)
link._heartbeat()
ok("답이 없으면 죽은 연결 — 끊고 다시 붙는다(절전에서 깬 뒤)", ws.aborted == 1 and not link.connected and link._retry.isActive())
link.connect_now()
ws.connected.emit()
n = len(ws.out)
link._rejoin("omok-room-1")
ok("서버가 채널만 닫으면 다시 들어간다", ws.out[-1]["event"] == "phx_join" and len(ws.out) == n + 1)
link.close()

print("\n[4] 친 방 기준")
hub, fc, fl, clock = make([room("r1"), room("r2", at="2026-12-30T00:59:00Z")])
win = OmokWindow(hub)
win.show()
pick(win, "r1")
win.on_shot(3, 0.12345, -700.98765)
call = [c for c in fc.calls if c[0] == "act:alk_shot"][-1]
fin = ak.simulate(ak.initial_stones(), 3, call[2]["vx"], call[2]["vy"], frames=False)[1]
ok("보내는 세기와 셈한 세기가 같다(끝에 공이 튀지 않게)", call[2]["vx"] == 0.123 and call[2]["vy"] == -700.988
   and call[2]["result"] == fin)
pick(win, "r2")
ok("다른 방으로 옮기면 앞 방의 움직임이 따라오지 않는다", not win.alk.animating and win.alk.can_play
   and win.alk.stones == ak.initial_stones())
fc.calls.clear()
fc.done.emit("act:alk_shot", {"code": "", "asked": "r1"}, "서버에 닿지 못했습니다.")
ok("그 수가 실패하면 친 방의 판을 다시 받는다(보고 있는 방이 아니라)", fc.calls == [("act:state", "state", {"room": "r1"})], fc.calls)
ok("…보고 있는 방에 엉뚱한 오류를 띄우지 않는다", win.lbl_err.text() == "")
pick(win, "r1")
ok("…돌아가면 다시 칠 수 있다", win.alk.can_play and win.alk.stones == ak.initial_stones())
win.on_shot(3, 0.0, -700.0)
win.alk.skip()
ok("(친 뒤 답을 기다리는 동안은 못 친다)", not win.alk.can_play)
fc.done.emit("act:alk_shot", {"code": "", "asked": "r1"}, "서버에 닿지 못했습니다.")
ok("그 방을 보고 있을 때 실패해도 바로 옛 판으로 돌아가 다시 칠 수 있다", win.alk.can_play
   and win.alk.stones == ak.initial_stones() and "닿지 못했습니다" in win.lbl_err.text())

print("\n[5] 움직임")
shot = {"id": 10, "vx": 0.0, "vy": 500.0, "by": "w", "from": ak.initial_stones()}
aft = ak.simulate(ak.initial_stones(), 10, 0.0, 500.0, frames=False)[1]
over = room("r1", at="2026-12-30T01:10:00Z", status="done", winner=A, turn="w", state={"stones": aft, "shot": shot, "seq": 9})
fl.message.emit("t", "room", over)
win.alk.skip()
fl.message.emit("t", "room", room("r1", at="2026-12-30T01:11:00Z", round=2, black=B, white=A, turn="b"))
ok("(한 판 더 — 이번엔 내가 백)", win.alk.color == "w" and not win.alk.can_play)
first = {"id": 3, "vx": 0.0, "vy": -500.0, "by": "b", "from": ak.initial_stones()}
aft1 = ak.simulate(ak.initial_stones(), 3, 0.0, -500.0, frames=False)[1]
r2nd = room("r1", at="2026-12-30T01:12:00Z", round=2, black=B, white=A, turn="w", state={"stones": aft1, "shot": first, "seq": 1})
fl.message.emit("t", "room", r2nd)
ok("'한 판 더' 뒤 상대의 첫 수도 움직임으로 보인다(순간이동 아님)", win.alk.animating)
win.alk.skip()
ok("…끝나면 내 차례", win.alk.can_play and win.alk.stones == aft1)
fl.message.emit("t", "room", dict(r2nd))
ok("같은 소식이 또 와도 다시 움직이지 않는다", not win.alk.animating)
pick(win, "r2")
sh2 = {"id": 10, "vx": 30.0, "vy": 400.0, "by": "w", "from": aft}
aft2 = ak.simulate(aft, 10, 30.0, 400.0, frames=False)[1]
pick(win, "r1")
pick(win, "r2")
in_r1 = dict(r2nd, updated_at="2026-12-30T01:13:00Z", turn="w", state={"stones": aft2, "shot": sh2, "seq": 3})
fl.message.emit("t", "room", in_r1)
ok("안 보고 있던 방의 수는 지금 방을 건드리지 않는다", not win.alk.animating and win.current == "r2")
pick(win, "r1")
ok("돌아오면 끝 자리가 바로 보인다", win.alk.stones == aft2 and win.alk.can_play)
win.alk.aim_id, win.alk.aim_to = 10, (500.0, 100.0)
fl.message.emit("t", "room", dict(in_r1))
ok("그 뒤 판을 다시 받아도 — 지난 수를 되풀이하지 않고 겨누던 것이 남는다", not win.alk.animating and win.alk.aim_id == 10)
pick(win, "r2")
ok("방을 옮기면 겨누던 것을 그만둔다", win.alk.aim_id is None)

print("\n[6] 상대 차례가 길어질 때 · 나간 상대")
pick(win, "r1")
fl.message.emit("t", "room", dict(in_r1, updated_at="2026-12-30T01:14:00Z", turn="b",
                                  state={"stones": aft2, "shot": None, "seq": 4}))
fc.calls.clear()
win._poll_tick()
clock[0] += 20
win._poll_tick()
ok("20초까지는 묻지 않는다", fc.calls == [])
clock[0] += 6
win._poll_tick()
win._poll_tick()
ok("상대 차례가 25초 넘게 조용하면 판을 한 번 다시 받는다", fc.calls == [("act:state", "state", {"room": "r1"})], fc.calls)
clock[0] += 26
win._poll_tick()
ok("…25초마다 다시", len(fc.calls) == 2)
fl.message.emit("t", "room", dict(in_r1, updated_at="2026-12-30T01:15:00Z", state={"stones": aft2, "shot": None, "seq": 5}))
fc.calls.clear()
clock[0] += 60
win._poll_tick()
ok("내 차례면 묻지 않는다", fc.calls == [])
asked = []
win._confirm = lambda t: asked.append(t) or False
win.on_leave()
ok("두는 중에 [방 나가기] — '1패로 남는다' 고 미리 알린다", asked and "1패" in asked[0] and "채팅" in asked[0], asked)
fl.message.emit("t", "room", dict(in_r1, updated_at="2026-12-30T01:16:00Z", status="closed", winner=A))
ok("상대가 두다가 나가면 — 이긴 것으로 적혔다고 알린다", "이긴 것으로" in win.lbl_err.text() and "r1" not in hub.rooms, win.lbl_err.text())
hub.apply(room("r3", at="2026-12-30T02:00:00Z", status="done", winner=A), quiet=True)
pick(win, "r3")
fl.message.emit("t", "room", room("r3", at="2026-12-30T02:01:00Z", status="closed", winner=A))
ok("끝난 판에서 나가면 그냥 '방이 닫혔습니다'", win.lbl_err.text().startswith("방이 닫혔습니다"))
win.close()

print("\n[7] 로그아웃")
sent = []


class Rsp:
    status_code = 200


auth = Auth()
members.ENABLED, was = True, members.ENABLED
real = members.requests.post
members.requests.post = lambda url, json=None, headers=None, timeout=0: sent.append((json, headers["x-google-token"])) or Rsp()
ok("'나감' 을 뒤에서 보낸다", members.bye_async(auth, "planner") is True)
auth.access_token = ""                          # 바로 토큰이 지워진다
for _ in range(100):
    if sent:
        break
    time.sleep(0.01)
ok("…지워지기 전의 토큰으로", sent and sent[0][0]["bye"] is True and sent[0][0]["app"] == "planner" and sent[0][1] == "tok", sent)
ok("토큰이 없으면 보내지 않는다", members.bye_async(auth, "planner") is False)
members.requests.post, members.ENABLED = real, was
sd = (_ROOT / "python/planner/settings_dialog.py").read_text(encoding="utf-8")
ok("[Google 로그아웃] — 토큰을 지우기 전에 알린다", sd.index('members.bye_async(self.gauth, "planner")') < sd.index("self.gauth.disconnect()"))

print("\n" + ("모두 통과" if not FAIL else f"실패 {len(FAIL)}건: {FAIL}"))
_sys.exit(1 if FAIL else 0)
