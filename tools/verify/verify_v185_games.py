"""v1.85.0 — 판 놀이 넷(리버시 · 다트 · 윷놀이 · 같은 그림 찾기).

  [1] 서버 — 네 게임을 가짜 DB 위에서 처음부터 끝까지 둔다(운은 서버가 정한다 · 덮인 그림은 새지 않는다)
  [2] 서버와 PC 의 셈이 같다(뒤집힐 돌 · 다트 점수 · 말이 가는 길)
  [3] 창 — 서버가 만든 판을 차례로 받아 그린다 · 움직임 · 승리 화면은 마지막 수 뒤에
  [4] 누르기 — 내 차례에만 · 한 번만 · 서버가 안 받으면 다시 누를 수 있다
  [5] 다른 방으로 옮기면 앞 방 것이 남지 않는다 · '내 차례' 알림은 상대가 한 것만
"""
import pathlib as _pl
_ROOT = _pl.Path(__file__).resolve().parents[2]
import sys as _sys
_sys.path.insert(0, str(_ROOT / "python"))
_sys.path.insert(0, str(_ROOT / "tools" / "verify" / "omok_server"))
import os as _os
_os.chdir(_ROOT / "python")

import os
import random
import re
import tempfile

os.environ["APPDATA"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, QPointF, Qt, Signal  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

import run as srv  # noqa: E402
from planner import darts, omok, pairs, reversi, yut  # noqa: E402
from planner.omok_window import GAMES, TABLE, InviteDialog, OmokWindow  # noqa: E402

FAIL = []


def ok(name, cond, info=""):
    print(("  OK  " if cond else "  FAIL ") + name + ("" if cond or info == "" else f"  → {info}"))
    if not cond:
        FAIL.append(name)


A, B = "a@example.com", "b@example.com"
random.seed(185)

print("[1] 서버")
D = srv.build()
if D:
    good, out = srv.run(D, "v185.mjs")
    print(out.rstrip())
    ok("서버 검사", good)
else:
    print("  (node · esbuild 가 없어 건너뜁니다)")
FN = _ROOT / "supabase/functions/omok"
gts, its = (FN / "games.ts").read_text(encoding="utf-8"), (FN / "index.ts").read_text(encoding="utf-8")
sql = (_ROOT / "supabase/sql/omok_games_four.sql").read_text(encoding="utf-8")
keys = [k for k, _n in GAMES]
ok("게임 이름이 세 곳(PC · 서버 · 표)에서 같다",
   set(re.findall(r'"(\w+)"', re.search(r"const GAMES = new Set\(\[(.*?)\]", its).group(1))) | set(
       re.findall(r'"(\w+)"', re.search(r"PLAY = new Set\(\[(.*?)\]", gts).group(1))) == set(keys)
   and set(re.findall(r"'(\w+)'", sql.split("array[")[1])) == set(keys) and set(TABLE) < set(keys), keys)
ok("그림 가짓수 · 카드 수가 서버와 같다", f"PAIR_FACES = {len(pairs.FACES)};" in gts and f"PAIR_N = {pairs.N};" in gts
   and len(set(pairs.FACES)) == len(pairs.FACES))

if D:
    print("\n[2] 서버와 PC 의 셈")
    bds = []
    for _ in range(60):
        bd, c = reversi.start(), "b"
        for _k in range(random.randint(0, 50)):
            m = reversi.legal(bd, c)
            if m:
                i = random.choice(m)
                a = list(bd)
                for j in [i] + reversi.flips(bd, i % 8, i // 8, c):
                    a[j] = c
                bd = "".join(a)
            c = "w" if c == "b" else "b"
        bds.append([bd, c])
    got = srv.js(D, "D.map(([b, c]) => G.revMoves(b, c).map(i => [i, G.revFlips(b, i % 8, Math.floor(i / 8), c)]))", bds)
    ok("리버시 — 둘 수 있는 자리 · 뒤집히는 돌(60판)", got == [
        [[i, reversi.flips(b, i % 8, i // 8, c)] for i in reversi.legal(b, c)] for b, c in bds])
    pts = [[round(random.uniform(-190, 190), 1), round(random.uniform(-190, 190), 1)] for _ in range(4000)]
    pts += [[0, 0], [6.35, 0], [0, 15.9], [0, -103], [0, -165], [170, 0], [170.1, 0], [0, 170], [-103, 0], [-0.0, -50]]
    got = srv.js(D, "D.map(([x, y]) => { const s = G.dartScore(x, y); return [s.n, s.m, s.pts]; })", pts)
    diff = [(p, g, darts.score(*p)) for p, g in zip(pts, got) if list(darts.score(*p)) != g]
    ok("다트 — 점수(4010곳)", not diff, diff[:3])
    steps = [[[r, i], v] for r in range(4) for i in [*range(len(yut.ROUTES[r])), yut.OUT] for v in (-1, 1, 2, 3, 4, 5)]
    got = srv.js(D, "D.map(([p, v]) => { const s = G.yutStep(p, v); return s && [s.to, s.path]; })", steps)
    mine = [(lambda s: list(s) if s else None)(yut.step(p, v)) for p, v in steps]
    ok(f"윷놀이 — 말이 가는 길({len(steps)}가지)", got == mine, [x for x in zip(steps, got, mine) if x[1] != x[2]][:3])
ok("다트 — 위 20 · 오른쪽 6 · 아래 3 · 왼쪽 11 · 세 배 띠 · 두 배 띠 · 가운데", [
   darts.score(0, -60)[0], darts.score(60, 0)[0], darts.score(0, 60)[0], darts.score(-60, 0)[0]] == [20, 6, 3, 11]
   and darts.score(0, -103) == (20, 3, 60) and darts.score(0, 165) == (3, 2, 6) and darts.score(0, 0)[2] == 50)
ok("다트 — 누르고 있으면 흔들림이 줄고, 너무 오래면 다시 커진다", darts.sway_size(1.2) < darts.sway_size(0.3)
   < darts.sway_size(None) < darts.sway_size(9))
ok("윷 — 모에 멈추면 지름길 · 지나치면 바깥길", yut.step([0, 3], 2) == ([1, 5], [4, 5]) and yut.step([1, 5], 3) == ([3, 8], [21, 22, 23])
   and yut.step([0, 4], 2) == ([0, 6], [5, 6]))
ok("윷 — 방에 멈추면 곧장 나는 길 · 지나치면 찌모 쪽", yut.step([3, 8], 1)[1] == [28] and yut.step([1, 7], 2)[1] == [23, 24])
ok("윷 — 갈림길에서 빽도로 물러나면 다음에 지나칠 때 지름길로 가지 않는다", yut.step([1, 5], -1)[0] == [0, 4]
   and yut.step(yut.step([1, 5], -1)[0], 2)[1] == [5, 6] and yut.step(yut.step([3, 8], -1)[0], 2)[1] == [23, 24]
   and yut.step(yut.step([2, 10], -1)[0], 2)[1] == [10, 11])
ok("윷 — 참먹이에 멈추면 아직 · 한 칸 더 가면 난다", yut.step([0, 19], 1) == ([0, 20], [0]) and yut.step([0, 20], 1) == ([0, 99], [-1])
   and yut.step([0, 18], 5) == ([0, 99], [19, 0, -1]))
ok("윷 — 빽도: 안 나간 말은 못 · 첫 칸에서는 참먹이로", yut.step([0, 0], -1) is None and yut.step([0, 1], -1) == ([0, 20], [0]))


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
    connected = True

    def connect_now(self):
        pass

    def close(self):
        pass

    def join(self, t):
        pass

    def leave(self, t):
        pass

    def broadcast(self, t, e, p):
        pass


class Auth:
    pass


STAMP = [0]


def room_of(game, st, turn="b", winner=None, rid="g1", rnd=1):
    STAMP[0] += 1
    return {"id": rid, "host": A, "guest": B, "invited": [], "status": "done" if winner else "playing", "black": A, "white": B,
            "moves": [], "turn": turn, "winner": {"b": A, "w": B}.get(winner, winner), "round": rnd, "game": game, "state": st,
            "topic": "omok-room-" + rid, "updated_at": f"2026-12-30T00:{STAMP[0] // 60:02d}:{STAMP[0] % 60:02d}Z",
            "record": {"wins": {A: 1, B: 0}, "draws": 0}}


def world(first):
    fc, fl = FakeCaller(), FakeLink()
    hub = omok.Hub(Auth(), link=fl, caller=fc)
    hub.member_fetch = hub.trophy_fetch = lambda auth: None
    fc.done.emit("hello", {"email": A, "inbox": "omok-inbox-a", "rooms": first}, "")
    w = OmokWindow(hub)
    w.resize(980, 760)
    w.show()
    w.list.setCurrentRow(0)
    app.processEvents()
    return fc, fl, hub, w


# 서버의 규칙으로 처음부터 끝까지 둔 판들(운도 서버 셈 · 정해 둔 난수) → 게임마다 [{state(내보내는 것), turn, winner}]
GAME_JS = """D.map(([game, seed]) => {
  let s = seed; const rnd = () => (s = (s * 1103515245 + 12345) % 2147483648) / 2147483648;
  let st = G.startGame(game, rnd), turn = "b", winner = null; const out = [{ state: G.hideState(st), turn, winner }];
  const know = {};
  while (!winner && out.length < 900) {
    let b = {};
    if (game === "reversi") { const m = G.revMoves(st.board, turn), i = m[Math.floor(rnd() * m.length)]; b = { x: i % 8, y: Math.floor(i / 8) }; }
    if (game === "darts") b = st.score[turn] <= 60 && st.score[turn] === 50 ? { x: 0, y: 0 } : { x: rnd() * 200 - 100, y: rnd() * 200 - 100 };
    if (game === "yut") { b = { do: "throw" };
      if (!st.throws) { const c = []; st.pend.forEach((v, k) => st.pc[turn].forEach((p, n) => G.yutStep(p, v) && c.push([k, n])));
        const [k, n] = c[Math.floor(rnd() * c.length)]; b = { do: "move", k, n }; } }
    if (game === "pairs") { const free = st.own.map((o, i) => i).filter(i => !st.own[i] && !(st.open[0] && st.open[0][0] === i));
      const mate = st.open[0] && rnd() < .5 ? free.find(i => st.deck[i] === st.open[0][1]) : undefined;
      b = { i: mate ?? free[Math.floor(rnd() * free.length)] }; }
    const r = G.playGame(game, st, turn, b, rnd);
    if (typeof r === "string") return r + JSON.stringify(b);
    ({ state: st, turn, winner } = r); out.push({ state: G.hideState(st), turn, winner });
  }
  return out;
})"""


def finish(bd):
    """움직임을 끝까지(시계를 앞으로 돌려) — 그 사이사이 그려 본다."""
    n = 0
    while bd.animating and n < 60:
        for f in (0.0, .2, .5, .8, .97):
            bd._t0 = bd._clock() - bd._ms * f / 1000
            bd.grab()
        bd.skip()
        n += 1


if D:
    print("\n[3] 창 — 서버가 만든 판을 차례로")
    order = ["reversi", "darts", "yut", "pairs"]
    films = dict(zip(order, srv.js(D, GAME_JS, [[g, 77 + i] for i, g in enumerate(order)])))
    if __name__ == "__main__" and os.environ.get("V185_FILMS"):
        import json
        open(os.environ["V185_FILMS"], "w").write(json.dumps(films))
    for g, film in films.items():
        name = omok.GAME_NAME[g]
        ok(f"{name} — 서버 규칙으로 끝까지 둔 판({len(film)}수)", isinstance(film, list) and film[-1]["winner"], str(film)[:200])
        fc, fl, hub, w = world([room_of(g, film[0]["state"])])
        bd = w.table[g]
        ok(f"{name} — 방을 고르면 그 판이 보인다 · 하는 법 한 줄", w.stack.currentWidget() is bd and bd.ready
           and w.lbl_tip.text() == TABLE[g][0].TIP and w.lbl_tip.isVisibleTo(w))
        w.resize(w.minimumSizeHint())
        app.processEvents()
        ok(f"{name} — 가장 작은 창에서도 판이 잘리지 않는다", w.stack.height() >= w.stack.minimumSizeHint().height() and bd.height() == w.stack.height(),
           (w.stack.height(), w.stack.minimumSizeHint().height(), bd.height()))
        w.resize(980, 760)
        app.processEvents()
        moved, last_i, early = 0, len(film) - 1, False
        for i, f in enumerate(film[1:], 1):
            fl.message.emit("omok-room-g1", "room", room_of(g, f["state"], f["turn"], f["winner"]))
            moved += bd.animating
            if i == last_i:
                early = w.fx.isVisible()
            if i % 9 == 0 or i > last_i - 3 or i < 12:
                finish(bd)
            else:
                bd.skip()
            if bd.ready != (f["turn"] == "b" and not f["winner"]) or bd.state != f["state"]:
                ok(f"{name} — {i}번째 수 뒤 판", False, (bd.ready, f["turn"]))
                break
        ok(f"{name} — 수마다 움직임을 보여 준다", moved >= last_i * .98, (moved, last_i))
        win = film[-1]["winner"]
        ok(f"{name} — 승리 화면은 마지막 움직임 뒤에", not early and w.fx.isVisible() == (win in ("b", "w")), (early, win))
        w.fx.dismiss()
        lines = re.sub(r"<[^>]+>|&nbsp;", " ", w.lbl_players.text())
        ok(f"{name} — 점수 줄", TABLE[g][0].head(room_of(g, film[-1]["state"]), "b")[0][1] in lines, lines)
        w.close()

print("\n[4] 누르기")


def click(bd, pt):
    QTest.mouseMove(bd, pt.toPoint())
    QTest.mousePress(bd, Qt.LeftButton, Qt.NoModifier, pt.toPoint())
    QTest.mouseRelease(bd, Qt.LeftButton, Qt.NoModifier, pt.toPoint())


r0 = room_of("reversi", {"board": reversi.start(), "passed": None, "seq": 0, "last": None})
fc, fl, hub, w = world([r0])
bd = w.table["reversi"]
fc.calls.clear()
click(bd, bd.center(0, 0))
ok("리버시 — 뒤집을 돌이 없는 자리는 눌러도 안 보낸다", fc.calls == [])
click(bd, bd.center(3, 2))
click(bd, bd.center(3, 2))
ok("리버시 — 누르면 한 번만 보낸다(보고 있는 수 번호와 함께)", fc.calls == [("act:play", "play", {"room": "g1", "x": 3, "y": 2, "seq": 0})], fc.calls)
fc.calls.clear()
fc.done.emit("act:play", {"code": "conflict", "asked": "g1"}, omok.error_text("conflict"))
ok("…서버가 안 받으면 다시 누를 수 있고 판을 다시 받는다", bd.ready and ("act:state", "state", {"room": "g1"}) in fc.calls)
fc.calls.clear()
click(bd, bd.center(3, 2))
fc.done.emit("act:play", {"code": "", "asked": "g1"}, "서버에 닿지 못했습니다")
ok("…답을 못 받아도(끊김) 판을 다시 받는다 — 서버에는 됐을 수 있다", ("act:state", "state", {"room": "g1"}) in fc.calls and bd.ready)
bd.set_room(room_of("reversi", r0["state"], "w"), "b", False)
fc.calls.clear()
click(bd, bd.center(3, 2))
ok("리버시 — 상대 차례에는 안 보낸다", fc.calls == [])
w.close()

r1 = room_of("darts", {"score": {"b": 301, "w": 301}, "base": 301, "darts": [], "prev": None, "seq": 0, "last": None})
fc, fl, hub, w = world([r1])
bd = w.table["darts"]
fc.calls.clear()
at = bd.to_screen(0, -103)
now = [50.0]
bd._clock = lambda: now[0]
QTest.mouseMove(bd, at.toPoint())
QTest.mousePress(bd, Qt.LeftButton, Qt.NoModifier, at.toPoint())
now[0] += 1.2
ok("다트 — 누르고 있는 동안은 안 던진다", fc.calls == [] and bd.press_at is not None and bd._sway.isActive())
QTest.mouseRelease(bd, Qt.LeftButton, Qt.NoModifier, at.toPoint())
sent = fc.calls[0][2] if fc.calls else {}
ok("다트 — 떼면 조준점 자리로(겨눈 곳에서 흔들린 만큼만)", len(fc.calls) == 1 and abs(sent["x"]) <= 9 and abs(sent["y"] + 103) <= 9
   and sent["seq"] == 0, fc.calls)
click(bd, at)
ok("다트 — 답이 오기 전에는 또 못 던진다", len(fc.calls) == 1)
w.close()

four = [[0, 0]] * 4
s2 = {"pc": {"b": four, "w": four}, "throws": 1, "pend": [], "seq": 4, "last": None}
fc, fl, hub, w = world([room_of("yut", s2)])
bd = w.table["yut"]
fc.calls.clear()
click(bd, bd.where(0))
size0 = bd.size()
ok("윷 — 던지기 전에는 말을 못 움직인다", fc.calls == [])
click(bd, bd.toss_box().center())
ok("윷 — [윷 던지기]", fc.calls == [("act:play", "play", {"room": "g1", "do": "throw", "seq": 4})], fc.calls)
fc.calls.clear()
s3 = {"pc": {"b": [[0, 3], [0, 3], [0, 0], [0, 0]], "w": four}, "throws": 0, "pend": [-1, 4, 2], "seq": 5,
      "last": {"by": "b", "do": "throw", "v": 2, "sticks": [1, 1, 0, 0]}}
fl.message.emit("omok-room-g1", "room", room_of("yut", s3))
ok("윷 — 떨어지는 동안은 못 누른다 · 결과 줄도 아직", bd.animating and not bd.ready and w.lbl_say.text() == "")
finish(bd)
ok("윷 — 떨어진 뒤 결과 줄 · 판이 밀리지 않는다", w.lbl_say.text() == "나: 개" and (app.processEvents(), bd.size())[1] == size0,
   (w.lbl_say.text(), bd.size(), size0))
ok("윷 — 쓸 수 있는 첫 윷을 골라 둔다 · 빽도는 나간 말만", bd.pick == 0 and bd.movable(0) == [0, 1] and bd.movable(1) == [0, 1, 2, 3])
click(bd, bd.chip_box(1).center())
click(bd, bd.where(2))
ok("윷 — 고른 윷으로 안 나간 말을 내보낸다", fc.calls == [("act:play", "play", {"room": "g1", "do": "move", "k": 1, "n": 2, "seq": 5})], fc.calls)
w.close()

s4 = {"own": [""] * 30, "face": [-1] * 30, "open": [], "score": {"b": 0, "w": 0}, "seq": 0, "last": None}
fc, fl, hub, w = world([room_of("pairs", s4)])
bd = w.table["pairs"]
fc.calls.clear()
click(bd, bd.card_box(7).center())
s5 = dict(s4, open=[[7, 3]], seq=1, last={"by": "b", "cards": [[7, 3]], "done": False})
fl.message.emit("omok-room-g1", "room", room_of("pairs", s5))
finish(bd)
click(bd, bd.card_box(7).center())
click(bd, bd.card_box(8).center())
ok("같은 그림 — 뒤집은 카드는 다시 못 누르고 다른 카드를 누른다", [c[2]["i"] for c in fc.calls] == [7, 8], fc.calls)
s6 = dict(s4, seq=2, last={"by": "b", "cards": [[7, 3], [8, 5]], "done": True, "hit": False})
fl.message.emit("omok-room-g1", "room", room_of("pairs", s6, "w"))
ok("같은 그림 — 다른 그림이면 잠깐 보여 준다", bd.animating and bd._ms == bd.MISS_MS)
w.close()

print("\n[5] 방 옮기기 · 알림")
ra, rb = room_of("yut", dict(s2, seq=1), rid="g1"), room_of("yut", dict(s2, seq=1), rid="g2")
fc, fl, hub, w = world([ra, rb])
turns = []
hub.my_turn.connect(lambda r: turns.append(r["id"]))
w.select("g1")
bd = w.table["yut"]
fl.message.emit("omok-room-g1", "room", room_of("yut", dict(s3, seq=2), rid="g1"))
ok("내가 한 번 더 하는 것은 '상대가 두었습니다' 로 알리지 않는다", turns == [] and bd.animating)
w.select("g2")
ok("다른 방으로 옮기면 움직임이 멈추고 그 방 판이 보인다", not bd.animating and bd.rid == "g2" and bd.state["pend"] == [] and bd.pick == -1)
fl.message.emit("omok-room-g1", "room", room_of("yut", dict(s2, seq=3, last={"by": "w", "do": "move", "v": 1, "who": [0], "from": -1,
                                                            "path": [1], "caught": [], "out": False}), rid="g1"))
ok("안 보고 있는 방의 수는 알림만 · 지금 판은 그대로", turns == ["g1"] and bd.rid == "g2" and not bd.animating)
fl.message.emit("omok-room-g2", "room", room_of("yut", dict(s2, seq=4), rid="g2"))
ok("그사이 여러 수가 지났으면 끝 판만", not bd.animating and bd.state["seq"] == 4)
won = dict(s2, seq=5, last={"by": "w", "do": "move", "v": 1, "who": [0], "from": 0, "path": [-1], "caught": [], "out": True})
fl.message.emit("omok-room-g2", "room", room_of("yut", won, "b", "w", rid="g2"))
fl.message.emit("omok-room-g2", "room", room_of("yut", dict(s2, seq=0), "b", rid="g2", rnd=2))
finish(bd)
ok("움직임 중에 '한 판 더' 를 하면 앞 판 승리 화면은 뜨지 않는다", not w.fx.isVisible() and w._pending_win is None)
w.close()
dlg = InviteDialog(hub, "게임 — 새 방 만들기", with_game=True)
ok("새 방 창 — 게임 일곱 · 처음엔 오목", list(dlg.rb_game) == keys and dlg.rb_game["omok"].isChecked())
dlg.close()

print("\n" + ("모두 통과" if not FAIL else f"실패 {len(FAIL)}건: {FAIL}"))
_sys.exit(1 if FAIL else 0)
