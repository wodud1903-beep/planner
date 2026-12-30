// 판 놀이 넷(v1.85) — 리버시 · 다트 · 윷놀이 · 같은 그림 찾기. index.ts 의 'play' 가 불러 쓴다.
// 규칙은 물론 운(윷 던지기 · 다트 흔들림 · 카드 섞기)도 여기(서버)서 정한다 — PC 는 보여 주기만 한다.
// PC 쪽 같은 셈(미리 보여 주기용): python/planner/reversi.py · darts.py · yut.py — verify_v185_games 가 두 쪽을 견준다.
//
//   playGame(게임, state, 'b'|'w', 보낸 값, 난수) → {state, turn, winner} | 오류 글자
//   state 에는 늘 seq(몇 번째 일)와 last(방금 한 일 — PC 가 움직임을 그린다)가 있다.
//   ⚠️ 같은 그림 찾기의 deck(덮인 그림)은 이 서버만 안다 — hideState 로 뺀 것만 내보낸다.

export type Side = "b" | "w";
export type Rnd = () => number;
// deno-lint-ignore no-explicit-any
type Any = any;
export type Out = { state: Any; turn: Side; winner: Side | "draw" | null };

export const PLAY = new Set(["reversi", "darts", "yut", "pairs"]);
const foe = (c: Side): Side => c === "b" ? "w" : "b";
const r1 = (v: number) => Math.round(v * 10) / 10 + 0;
const isInt = (v: unknown, lo: number, hi: number) => Number.isInteger(v) && (v as number) >= lo && (v as number) <= hi;

// ---------------------------------------------------------------------------
// 리버시 — 8×8. 상대 돌을 내 돌 사이에 끼우면 뒤집힌다. 둘 곳이 없으면 차례가 넘어가고, 둘 다 없으면 많은 쪽이 이긴다.
// board = 64글자('.' 빈칸 · 'b' · 'w'), 칸 번호 = y*8+x
// ---------------------------------------------------------------------------
export const REV = 8;
const DIRS = [[1, 0], [-1, 0], [0, 1], [0, -1], [1, 1], [1, -1], [-1, 1], [-1, -1]];

export function revStart(): string {
  const a = Array(REV * REV).fill(".");
  a[27] = a[36] = "w";
  a[28] = a[35] = "b";
  return a.join("");
}

/** 여기 두면 뒤집히는 칸들(없으면 못 두는 자리). */
export function revFlips(bd: string, x: number, y: number, c: string): number[] {
  if (bd[y * REV + x] !== ".") return [];
  const out: number[] = [];
  for (const [dx, dy] of DIRS) {
    const line: number[] = [];
    let px = x + dx, py = y + dy;
    while (px >= 0 && py >= 0 && px < REV && py < REV && bd[py * REV + px] !== "." && bd[py * REV + px] !== c) {
      line.push(py * REV + px);
      px += dx;
      py += dy;
    }
    if (line.length && px >= 0 && py >= 0 && px < REV && py < REV && bd[py * REV + px] === c) out.push(...line);
  }
  return out;
}

export function revMoves(bd: string, c: string): number[] {
  const out: number[] = [];
  for (let i = 0; i < REV * REV; i++) if (revFlips(bd, i % REV, Math.floor(i / REV), c).length) out.push(i);
  return out;
}
export const revCount = (bd: string, c: string) => [...bd].filter((v) => v === c).length;

function reversi(st: Any, c: Side, b: Any): Out | string {
  if (!isInt(b.x, 0, REV - 1) || !isInt(b.y, 0, REV - 1)) return "cell";
  const fl = revFlips(st.board, b.x, b.y, c);
  if (!fl.length) return "no_flip";
  const a = [...st.board];
  for (const i of [b.y * REV + b.x, ...fl]) a[i] = c;
  const board = a.join(""), o = foe(c);
  let turn: Side = o, passed: Side | null = null, winner: Out["winner"] = null;
  if (!revMoves(board, o).length) {
    if (revMoves(board, c).length) {
      turn = c;
      passed = o;
    } else {
      const m = revCount(board, c), t = revCount(board, o);
      winner = m === t ? "draw" : m > t ? c : o;
    }
  }
  return { state: { board, passed, seq: st.seq + 1, last: { by: c, x: b.x, y: b.y, flips: fl } }, turn, winner };
}

// ---------------------------------------------------------------------------
// 다트 — 301 에서 시작해 정확히 0 을 먼저 만들면 이긴다. 한 차례에 세 발, 넘치면(버스트) 그 차례 점수는 없던 일.
// 자리는 mm(가운데 0,0 · x 오른쪽 · y 아래) — 실제 다트판 치수.
// ---------------------------------------------------------------------------
export const DART_NUM = [20, 1, 18, 4, 13, 6, 10, 15, 2, 17, 3, 19, 7, 16, 8, 11, 14, 9, 12, 5];
export const DART_START = 301;
export const DART_N = 3;
export const DART_SD = 3.2;                 // 손 떨림 — 겨눈 자리에서 이만큼(mm) 흩어진다(서버가 정한다)

/** 꽂힌 자리 → {n 숫자, m 배수, pts 점수}. 바깥이면 0점. */
export function dartScore(x: number, y: number): { n: number; m: number; pts: number } {
  const r = Math.sqrt(x * x + y * y);
  if (r <= 6.35) return { n: 25, m: 2, pts: 50 };
  if (r <= 15.9) return { n: 25, m: 1, pts: 25 };
  if (r > 170) return { n: 0, m: 0, pts: 0 };
  const a = (Math.atan2(x, -y) * 180 / Math.PI + 369) % 360;
  const n = DART_NUM[Math.floor(a / 18) % 20];
  const m = r >= 162 ? 2 : r >= 99 && r <= 107 ? 3 : 1;
  return { n, m, pts: n * m };
}

function darts(st: Any, c: Side, b: Any, rnd: Rnd): Out | string {
  if (typeof b.x !== "number" || typeof b.y !== "number" || !Number.isFinite(b.x) || !Number.isFinite(b.y)
    || Math.abs(b.x) > 400 || Math.abs(b.y) > 400) return "aim";
  const u = Math.sqrt(-2 * Math.log(1 - rnd())), t = 2 * Math.PI * rnd();
  const x = r1(b.x + u * Math.cos(t) * DART_SD), y = r1(b.y + u * Math.sin(t) * DART_SD);
  const hit = dartScore(x, y), o = foe(c);
  const left = st.score[c] - hit.pts, bust = left < 0, won = left === 0;
  const score = { ...st.score, [c]: bust ? st.base : left };
  const thrown = [...st.darts, { x, y, ...hit }];
  const end = bust || won || thrown.length >= DART_N;
  const last = { by: c, x, y, ...hit, bust, won };
  if (!end) return { state: { ...st, score, darts: thrown, seq: st.seq + 1, last }, turn: c, winner: null };
  const prev = { by: c, darts: thrown, sum: bust ? 0 : st.base - left, bust };
  return { state: { score, base: score[o], darts: [], prev, seq: st.seq + 1, last }, turn: o, winner: won ? c : null };
}

// ---------------------------------------------------------------------------
// 윷놀이(2인 · 말 넷) — 업기 · 잡기(한 번 더) · 지름길 · 빽도. 네 개 먼저 나면 이긴다.
// 말 = [길, 칸]. 칸 0 = 아직 안 나감 · 99 = 났음. 참먹이(시작점)에 딱 멈추면 아직 나지 않은 것(한 칸이라도 더 가면 난다).
// 자리 번호: 0 참먹이 · 1~4 · 5 모 · 6~9 · 10 뒷모 · 11~14 · 15 찌모 · 16~19 (바깥) ·
//            21 22 (모→방) · 23 방 · 24 25 (방→찌모) · 26 27 (뒷모→방) · 28 29 (방→참먹이)
// ---------------------------------------------------------------------------
export const YUT_ROUTES = [
  [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 0],
  [0, 1, 2, 3, 4, 5, 21, 22, 23, 24, 25, 15, 16, 17, 18, 19, 0],
  [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 26, 27, 23, 28, 29, 0],
  [0, 1, 2, 3, 4, 5, 21, 22, 23, 28, 29, 0],
];
export const YUT_OUT = 99;
export const YUT_FLAT = 0.6;                 // 윷가락이 배(납작한 쪽)를 보일 확률 — 진짜 윷처럼 걸 · 개가 잦고 모가 드물다
type Mal = [number, number];

export const yutNode = (p: Mal) => p[1] === 0 || p[1] === YUT_OUT ? -1 : YUT_ROUTES[p[0]][p[1]];

/** 갈림길에 딱 멈췄으면 지름길로 갈아탄다(모 · 뒷모 · 방). 빽도로 갈림길 앞에 물러났으면 다시 본디 길로 — 다음에 지나치면 돌아간다. */
function turnIn(p: Mal): Mal {
  if ((p[0] === 1 && p[1] < 5) || (p[0] === 2 && p[1] < 10)) return [0, p[1]];
  if (p[0] === 3 && p[1] < 8) return [1, p[1]];
  if (p[0] === 0 && p[1] === 5) return [1, 5];
  if (p[0] === 0 && p[1] === 10) return [2, 10];
  if (p[0] === 1 && p[1] === 8) return [3, 8];
  return p;
}

/** 말 하나를 v 칸(빽도 = -1) → {to, path(지나는 자리들 · 나면 끝이 -1)}. 못 움직이면 null. */
export function yutStep(p: Mal, v: number): { to: Mal; path: number[] } | null {
  const [r, i] = p;
  if (i === YUT_OUT) return null;
  if (v < 0) {
    if (i === 0) return null;
    if (i === 1) return { to: [0, 20], path: [0] };          // 도 자리에서 빽도 — 참먹이에 선다
    const to = turnIn([r, i - 1]);
    return { to, path: [yutNode(to)] };
  }
  const path: number[] = [];
  for (let k = 1; k <= v; k++) {
    if (i + k >= YUT_ROUTES[r].length) return { to: [0, YUT_OUT], path: [...path, -1] };
    path.push(YUT_ROUTES[r][i + k]);
  }
  return { to: turnIn([r, i + v]), path };
}

/** 윷 던지기 → 가락 넷(1 = 배) · 끝수(도 1 · 개 2 · 걸 3 · 윷 4 · 모 5 · 빽도 -1). 첫 가락이 빽도 표시. */
export function yutThrow(rnd: Rnd): { sticks: number[]; v: number } {
  const sticks = [0, 0, 0, 0].map(() => rnd() < YUT_FLAT ? 1 : 0);
  const n = sticks.reduce((a, s) => a + s, 0);
  return { sticks, v: n === 0 ? 5 : n === 1 && sticks[0] ? -1 : n };
}

function yut(st: Any, c: Side, b: Any, rnd: Rnd): Out | string {
  const pc: Record<Side, Mal[]> = { b: st.pc.b.map((p: Mal) => [...p]), w: st.pc.w.map((p: Mal) => [...p]) };
  const o = foe(c);
  let throws = st.throws, pend: number[] = [...st.pend], last: Any;
  if (b.do === "throw") {
    if (throws < 1) return "yut_move";
    const t = yutThrow(rnd);
    throws += t.v >= 4 ? 0 : -1;                               // 윷 · 모는 한 번 더
    pend.push(t.v);
    last = { by: c, do: "throw", v: t.v, sticks: t.sticks };
  } else if (b.do === "move") {
    if (throws > 0) return "yut_throw";
    if (!isInt(b.k, 0, pend.length - 1) || !isInt(b.n, 0, 3)) return "yut_pick";
    const v = pend[b.k], p = pc[c][b.n], s = yutStep(p, v);
    if (!s) return "yut_pick";
    const from = yutNode(p);
    const who = from < 0 ? [b.n] : [0, 1, 2, 3].filter((i) => yutNode(pc[c][i]) === from);      // 업힌 말은 함께
    for (const i of who) pc[c][i] = [...s.to];
    const at = yutNode(s.to);
    const caught = at < 0 ? [] : [0, 1, 2, 3].filter((i) => yutNode(pc[o][i]) === at);
    for (const i of caught) pc[o][i] = [0, 0];
    if (at >= 0) for (let i = 0; i < 4; i++) if (yutNode(pc[c][i]) === at) pc[c][i] = [...s.to];   // 업기 — 길을 같게
    pend = pend.filter((_v, i) => i !== b.k);
    if (caught.length) throws = 1;
    last = { by: c, do: "move", v, who, from, path: s.path, caught, out: s.to[1] === YUT_OUT };
  } else return "yut_pick";
  if (pc[c].every((p) => p[1] === YUT_OUT)) {
    return { state: { pc, throws: 0, pend: [], seq: st.seq + 1, last }, turn: o, winner: c };
  }
  if (!throws && pend.length && !pend.some((v) => pc[c].some((p) => yutStep(p, v)))) {
    last.lost = pend;                                          // 쓸 말이 없다(나간 말이 없는데 빽도) — 버린다
    pend = [];
  }
  const turn = throws || pend.length ? c : o;
  return { state: { pc, throws: turn === c ? throws : 1, pend, seq: st.seq + 1, last }, turn, winner: null };
}

// ---------------------------------------------------------------------------
// 같은 그림 찾기 — 카드 30장(그림 15쌍). 두 장을 뒤집어 같으면 가져가고 한 번 더, 다르면 다시 덮고 차례가 넘어간다.
// ---------------------------------------------------------------------------
export const PAIR_N = 30;
export const PAIR_FACES = 40;                 // 그림 가짓수 — PC pairs.FACES 와 같아야 한다

function shuffle<T>(a: T[], rnd: Rnd): T[] {
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(rnd() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
}

function pairs(st: Any, c: Side, b: Any): Out | string {
  const i = b.i;
  if (!isInt(i, 0, PAIR_N - 1)) return "cell";
  if (st.own[i] || (st.open.length && st.open[0][0] === i)) return "card_taken";
  const f = st.deck[i], seq = st.seq + 1;
  if (!st.open.length) {
    return { state: { ...st, open: [[i, f]], seq, last: { by: c, cards: [[i, f]], done: false } }, turn: c, winner: null };
  }
  const [j, g] = st.open[0], hit = f === g;
  const last = { by: c, cards: [[j, g], [i, f]], done: true, hit };
  if (!hit) return { state: { ...st, open: [], seq, last }, turn: foe(c), winner: null };
  const own = [...st.own], face = [...st.face], score = { ...st.score, [c]: st.score[c] + 1 };
  own[i] = own[j] = c;
  face[i] = face[j] = f;
  const over = score.b + score.w >= PAIR_N / 2;
  return { state: { ...st, own, face, score, open: [], seq, last }, turn: c,
    winner: !over ? null : score.b === score.w ? "draw" : score.b > score.w ? "b" : "w" };
}

// ---------------------------------------------------------------------------
/** 새 판. */
export function startGame(game: string, rnd: Rnd): Any {
  if (game === "reversi") return { board: revStart(), passed: null, seq: 0, last: null };
  if (game === "darts") {
    return { score: { b: DART_START, w: DART_START }, base: DART_START, darts: [], prev: null, seq: 0, last: null };
  }
  if (game === "yut") {
    const four = () => [[0, 0], [0, 0], [0, 0], [0, 0]];
    return { pc: { b: four(), w: four() }, throws: 1, pend: [], seq: 0, last: null };
  }
  if (game === "pairs") {
    const pick = shuffle(Array.from({ length: PAIR_FACES }, (_, i) => i), rnd).slice(0, PAIR_N / 2);
    return { deck: shuffle([...pick, ...pick], rnd), own: Array(PAIR_N).fill(""), face: Array(PAIR_N).fill(-1), open: [],
      score: { b: 0, w: 0 }, seq: 0, last: null };
  }
  return null;
}

/** 내보내도 되는 것만 — 덮인 그림(deck)은 뺀다. */
export function hideState(st: Any): Any {
  if (!st || typeof st !== "object" || !("deck" in st)) return st || null;
  const { deck: _deck, ...rest } = st;
  return rest;
}

export function playGame(game: string, st: Any, c: Side, b: Any, rnd: Rnd): Out | string {
  if (game === "reversi") return reversi(st, c, b);
  if (game === "darts") return darts(st, c, b, rnd);
  if (game === "yut") return yut(st, c, b, rnd);
  if (game === "pairs") return pairs(st, c, b);
  return "action";
}
