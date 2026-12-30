// v1.84 — 서버가 물리를 직접 셈한다 · 두는 중에 나가면 진 것으로 적는다.
import { call, done, newRoom, ok, row, sent, tables } from "./harness.mjs";

console.log("[서버] 알까기 · 당구 — 보낸 끝 자리를 믿지 않는다");
{
  const g = await newRoom("alkkagi");
  const lie = row(g.id).state.stones.map((s) => ({ ...s, a: s.c === "b" }));           // '상대 알이 다 떨어졌다' 고 속인다
  const r = await call(g.black, "alk_shot", { room: g.id, stone: 3, vx: 0, vy: -300, result: lie });
  ok("속인 결과를 보내도 서버가 셈한 자리만 남는다(이긴 것이 되지 않는다)", r.http === 200 && r.room.status === "playing"
    && r.room.state.stones.filter((s) => s.a).length === 14 && r.room.turn === "w", r);
  const again = await call(g.black, "alk_shot", { room: g.id, stone: 3, vx: 0, vy: -300 });
  ok("내 차례가 아니면 못 친다", again.error === "turn");
  const other = await call(g.white, "alk_shot", { room: g.id, stone: 3, vx: 0, vy: 300 });
  ok("남의 알은 못 친다", other.error === "shot");
  const none = await call(g.white, "alk_shot", { room: g.id, stone: 10, vx: 0, vy: 300 });
  ok("끝 자리를 안 보내도 된다(새 판 PC)", none.http === 200 && none.room.state.seq === 2 && none.room.state.shot.from.length === 14);
  const hard = await call(g.black, "alk_shot", { room: g.id, stone: 3, vx: 0, vy: -99999 });
  ok("너무 세게는 못 친다", hard.error === "shot");
}
{
  const g = await newRoom("carom");
  const r = await call(g.black, "bil_shot", { room: g.id, vx: 5, vy: 0, hits: [2, 3], result: row(g.id).state.balls, spin: [0, 0] });
  ok("당구 — 맞힌 공을 속여도 점수가 오르지 않는다", r.http === 200 && r.room.state.score.b === 0
    && r.room.state.last.kind === "miss" && r.room.turn === "w", r);
}

console.log("[서버] 방 나가기");
const results = () => tables.get("omok_results") || [];
{
  const g = await newRoom("omok");
  const n0 = results().length;
  await call(g.black, "leave", { room: g.id });
  ok("한 수도 두지 않은 판은 나가도 전적에 안 남는다", results().length === n0 && !row(g.id));
}
{
  const g = await newRoom("omok");
  const n0 = results().length;
  await call(g.black, "move", { room: g.id, x: 7, y: 7 });
  await call(g.white, "move", { room: g.id, x: 8, y: 8 });
  sent.length = 0;
  await call(g.black, "leave", { room: g.id });
  const last = results().at(-1);
  ok("두는 중에 나가면 상대 승으로 적는다", results().length === n0 + 1 && last.winner === g.white && last.game === "omok");
  const closed = sent.find((m) => m.event === "room" && m.payload.id === g.id)?.payload;
  ok("닫힘 알림에 이긴 사람 · 전적이 있다", closed?.status === "closed" && closed.winner === g.white
    && closed.record.wins[g.white] >= 1, closed);
}
{
  const g = await newRoom("alkkagi");
  await call(g.black, "alk_shot", { room: g.id, stone: 3, vx: 0, vy: -300 });
  const n0 = results().length;
  row(g.id).updated_at = new Date(Date.now() - 25 * 3600e3).toISOString();
  await call(g.black, "leave", { room: g.id });
  ok("상대가 하루 넘게 두지 않은 판은 나가도 진 것이 아니다", results().length === n0);
}
{
  const g = await newRoom("omok");
  await call(g.black, "move", { room: g.id, x: 7, y: 7 });
  await call(g.white, "resign", { room: g.id });
  const n0 = results().length;
  await call(g.white, "leave", { room: g.id });
  ok("끝난 판에서 나가면 한 번 더 적지 않는다", results().length === n0);
}
done();
