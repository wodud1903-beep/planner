// v1.85 — 판 놀이 넷(리버시 · 다트 · 윷놀이 · 같은 그림 찾기)을 처음부터 끝까지 서버로 둔다.
import { call, done, newRoom, ok, row, sent, tables } from "./harness.mjs";
import * as G from "./games.js";

const results = () => tables.get("omok_results") || [];
const side = (g, c) => c === "b" ? g.black : g.white;
const play = (g, c, kw) => call(side(g, c), "play", { room: g.id, ...kw });

console.log("[서버] 리버시");
{
  const g = await newRoom("reversi");
  ok("새 판 — 가운데 넷 · 흑 먼저", g.room.state.board === G.revStart() && g.room.turn === "b" && g.room.state.seq === 0);
  ok("남의 차례에는 못 둔다", (await play(g, "w", { x: 2, y: 3 })).error === "turn");
  ok("뒤집을 돌이 없으면 못 둔다", (await play(g, "b", { x: 0, y: 0 })).error === "no_flip");
  ok("판 밖 · 이상한 값", (await play(g, "b", { x: 8, y: 0 })).error === "cell" && (await play(g, "b", { x: "3" })).error === "cell");
  const r = await play(g, "b", { x: 3, y: 2, seq: 0 });
  ok("한 수 — 하나 뒤집고 상대 차례", r.http === 200 && r.room.turn === "w" && r.room.state.seq === 1
    && G.revCount(r.room.state.board, "b") === 4 && r.room.state.last.flips.length === 1, r);
  ok("같은 수를 두 번 보내도 한 번만", (await play(g, "b", { x: 3, y: 2, seq: 0 })).error === "turn");
  ok("보고 있는 판이 옛 것이면 안 받는다", (await play(g, "w", { x: 2, y: 2, seq: 0 })).error === "conflict");
  let n = 0;
  while (row(g.id).status === "playing" && n++ < 80) {
    const q = row(g.id), m = G.revMoves(q.state.board, q.turn);
    const z = await play(g, q.turn, { x: m[(n * 7) % m.length] % 8, y: Math.floor(m[(n * 7) % m.length] / 8), seq: q.state.seq });
    if (z.http !== 200) { ok("끝까지 두기", false, z); break; }
  }
  const q = row(g.id), B = G.revCount(q.state.board, "b"), W = G.revCount(q.state.board, "w");
  ok("끝까지 — 둘 곳이 없으면 끝 · 많은 쪽 승", q.status === "done" && !G.revMoves(q.state.board, "b").length
    && !G.revMoves(q.state.board, "w").length && q.winner === (B === W ? "draw" : B > W ? g.black : g.white), [B, W, q.winner]);
  ok("전적에 게임 이름으로 남는다", results().at(-1).game === "reversi");
  ok("끝난 판에는 못 둔다", (await play(g, "b", { x: 0, y: 0 })).error === "not_playing");
  const re = await call(g.black, "rematch", { room: g.id });
  ok("한 판 더 — 새 판 · 흑백 바꿈", re.room.state.board === G.revStart() && re.room.round === 2 && re.room.black === g.white, re);
}

console.log("[서버] 다트");
{
  const g = await newRoom("darts");
  ok("새 판 — 301 · 세 발", g.room.state.score.b === 301 && g.room.state.score.w === 301);
  ok("이상한 자리", (await play(g, "b", { x: "a", y: 0 })).error === "aim" && (await play(g, "b", { x: 9999, y: 0 })).error === "aim");
  const r1 = await play(g, "b", { x: 0, y: -103 });
  ok("한 발 — 겨눈 곳 가까이 · 내 차례 그대로", r1.http === 200 && r1.room.turn === "b" && r1.room.state.darts.length === 1
    && Math.hypot(r1.room.state.last.x, r1.room.state.last.y + 103) < 20, r1);
  await play(g, "b", { x: 0, y: -103 });
  const r3 = await play(g, "b", { x: 0, y: -103 });
  ok("세 발 뒤 상대 차례 · 앞 차례 셋이 남는다", r3.room.turn === "w" && r3.room.state.prev.darts.length === 3
    && r3.room.state.score.b === 301 - r3.room.state.prev.sum && r3.room.state.darts.length === 0, r3);
  const st = row(g.id).state;
  st.score.w = st.base = 5;
  const bust = await play(g, "w", { x: 0, y: 0 });
  ok("넘치면 버스트 — 점수 그대로 · 차례 넘김", bust.room.state.last.bust === true && bust.room.state.score.w === 5
    && bust.room.turn === "b" && bust.room.state.base === bust.room.state.score.b, bust);
  row(g.id).state.score.b = row(g.id).state.base = 50;
  let w = null;
  for (let i = 0; i < 40 && row(g.id).status === "playing"; i++) {
    const q = row(g.id);
    if (q.turn === "b") { q.state.score.b = 50; q.state.base = 50; q.state.darts = []; w = await play(g, "b", { x: 0, y: 0 }); }
    else await play(g, "w", { x: 390, y: 0 });
  }
  ok("정확히 0 이면 이긴다", w.room.status === "done" && w.room.winner === g.black && w.room.state.score.b === 0, w);
}

console.log("[서버] 윷놀이");
{
  const g = await newRoom("yut");
  ok("던지기 전에는 못 움직인다", (await play(g, "b", { do: "move", k: 0, n: 0 })).error === "yut_throw");
  const r = await play(g, "b", { do: "throw", v: 5 });
  ok("윷은 서버가 던진다(끝수를 보내도 안 본다)", r.http === 200 && r.room.state.last.do === "throw"
    && r.room.state.last.sticks.length === 4, r);
  let n = 0, catches = 0, bad = "";
  while (row(g.id).status === "playing" && n++ < 3000) {
    const q = row(g.id), st = q.state;
    let kw = { do: "throw" };
    if (!st.throws) {
      const can = [];
      st.pend.forEach((v, k) => st.pc[q.turn].forEach((p, i) => { if (G.yutStep(p, v)) can.push([k, i]); }));
      const [k, i] = can[(n * 5) % can.length] || [0, 0];
      kw = { do: "move", k, n: i };
    }
    const z = await play(g, q.turn, { ...kw, seq: st.seq });
    if (z.http !== 200) { bad = JSON.stringify([z, st]); break; }
    if (z.room.state.last.caught?.length) {
      catches++;
      if (z.room.status === "playing" && (z.room.turn !== q.turn || z.room.state.throws !== 1)) bad = "잡았는데 한 번 더가 없다";
    }
    const both = ["b", "w"].map((c) => z.room.state.pc[c].map(G.yutNode).filter((v) => v >= 0));
    if (both[0].some((v) => both[1].includes(v))) bad = "한 자리에 두 편 말";
  }
  const q = row(g.id);
  ok(`끝까지 — 말 넷이 먼저 나면 이긴다(${n}번 · 잡기 ${catches}번)`, !bad && q.status === "done"
    && q.state.pc[q.winner === g.black ? "b" : "w"].every((p) => p[1] === G.YUT_OUT), bad);
  ok("전적에 남는다", results().at(-1).game === "yut" && results().at(-1).winner === q.winner);
}

console.log("[서버] 같은 그림 찾기");
{
  sent.length = 0;
  const g = await newRoom("pairs");
  const deck = row(g.id).state.deck;
  ok("30장 · 15쌍", deck.length === G.PAIR_N && new Set(deck).size === 15 && deck.every((f) => deck.filter((x) => x === f).length === 2));
  ok("덮인 그림은 내보내지 않는다(들어올 때)", !("deck" in g.room.state) && g.room.state.face.every((f) => f === -1));
  const i = 0, j = deck.indexOf(deck[0], 1), k = deck.findIndex((f) => f !== deck[0]);
  const r1 = await play(g, "b", { i });
  ok("첫 장 — 뒤집은 것만 보인다 · 내 차례 그대로", r1.room.turn === "b" && r1.room.state.open.length === 1
    && r1.room.state.open[0][1] === deck[0], r1);
  ok("같은 카드를 두 번은 안 된다", (await play(g, "b", { i })).error === "card_taken");
  const r2 = await play(g, "b", { i: k });
  ok("다르면 덮고 상대 차례", r2.room.turn === "w" && !r2.room.state.last.hit && r2.room.state.open.length === 0
    && r2.room.state.last.cards.length === 2 && r2.room.state.own.every((v) => !v), r2);
  await play(g, "w", { i });
  const r3 = await play(g, "w", { i: j });
  ok("같으면 가져가고 한 번 더", r3.room.turn === "w" && r3.room.state.score.w === 1 && r3.room.state.own[j] === "w"
    && r3.room.state.face[i] === deck[0], r3);
  ok("가져간 카드는 못 뒤집는다", (await play(g, "w", { i: j })).error === "card_taken");
  for (let a = 0; a < 30 && row(g.id).status === "playing"; a++) {
    if (row(g.id).state.own[a]) continue;
    await play(g, "w", { i: a });
    await play(g, "w", { i: deck.indexOf(deck[a], a + 1) });
  }
  const q = row(g.id);
  ok("다 찾으면 끝 — 많이 모은 쪽 승", q.status === "done" && q.winner === g.white && q.state.score.w === 15, q);
  const state = await call(g.black, "state", { room: g.id });
  const hello = await call(g.black, "hello");
  const re = await call(g.black, "rematch", { room: g.id });
  ok("한 판 더 — 새로 섞는다", JSON.stringify(row(g.id).state.deck) !== JSON.stringify(deck));
  ok("어느 길로도 덮인 그림이 새지 않는다(알림 · 다시 받기 · 처음 받기 · 한 판 더)", !JSON.stringify([sent, state, hello, re]).includes('"deck"')
    && sent.length > 10);
}

console.log("[서버] 게임 이름");
{
  const r = await call("a@example.com", "create", { invite: ["b@example.com"], game: "chess" });
  ok("모르는 게임은 오목으로 바꾸지 않고 알려 준다", r.http === 400 && r.error === "game", r);
  const g = await newRoom("omok");
  ok("오목 방에는 play 가 안 된다", (await play(g, "b", { x: 3, y: 2 })).error === "action");
  const v = await newRoom("reversi");
  ok("리버시 방에는 오목 수가 안 된다", (await call(v.black, "move", { room: v.id, x: 7, y: 7 })).http >= 400);
  await play(v, "b", { x: 3, y: 2 });
  const n0 = results().length;
  await call(v.white, "leave", { room: v.id });
  ok("두는 중에 나가면 진 것으로", results().length === n0 + 1 && results().at(-1).winner === v.black);
}
done();
