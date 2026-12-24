// 숨은 게임 규칙(v1.58) — 오목 쌍삼 금지 · 알까기 처음 배치와 한 수 검사. index.ts 가 불러 쓴다.
// PC 쪽 같은 셈: python/planner/omok.py(forbidden_33) · python/planner/alkkagi.py(initial_stones) —
// 검사(verify_omok)가 같은 판들을 두 쪽에 돌려 답이 같은지 본다.

export const SIZE = 15;

// ---------------------------------------------------------------------------
// 닉네임(v1.63) — 게임 화면에 이메일 대신 보인다. PC omok.clean_nick 과 같다.
// ---------------------------------------------------------------------------
export const NICK_MAX = 12;

/** 닉네임 정리 — 앞뒤 빈칸 · 겹친 빈칸을 줄인다. 빈 글이면 ""(지우기), 쓸 수 없으면 null
 *  (12자 넘음 · '@' · '<' '>' · 제어 문자). */
export function cleanNick(v: unknown): string | null {
  if (typeof v !== "string") return null;
  const s = v.replace(/\s+/g, " ").trim();
  if (!s) return "";
  if ([...s].length > NICK_MAX) return null;
  if (/[@<>\u0000-\u001f\u007f]/.test(s)) return null;
  return s;
}

// 채팅(v1.64) — 1:1 방의 두 사람만. PC omok.clean_chat 과 같다.
export const CHAT_MAX = 300;

/** 채팅 한 줄 정리 — 제어 문자는 빈칸으로 · 앞뒤 빈칸 정리. 비었거나 CHAT_MAX 자를 넘으면 null. */
export function cleanChat(v: unknown): string | null {
  if (typeof v !== "string") return null;
  const s = v.replace(/[\u0000-\u001f\u007f]+/g, " ").trim();
  if (!s || [...s].length > CHAT_MAX) return null;
  return s;
}
type Mv = { x: number; y: number; c: string };

/** 마지막 수로 다섯(이상)이 되었나 — 자유룰. */
export function five(moves: Mv[], x: number, y: number, c: string): boolean {
  const g = new Set(moves.filter((m) => m.c === c).map((m) => m.x * 100 + m.y));
  for (const [dx, dy] of [[1, 0], [0, 1], [1, 1], [1, -1]]) {
    let n = 1;
    for (const s of [1, -1]) {
      let i = 1;
      while (g.has((x + dx * i * s) * 100 + (y + dy * i * s))) { n++; i++; }
    }
    if (n >= 5) return true;
  }
  return false;
}

/** 한 방향에 '열린 삼'(한 수 더 두면 양끝이 빈 사(四) — 열린 사가 되는 셋)이 생겼나. */
function openThree(line: number[]): boolean {
  // line: 놓은 자리를 가운데(5)로 앞뒤 5칸 — 1 = 내 돌, 0 = 빈칸, 2 = 상대 돌 · 판 밖
  for (let e = 1; e <= 9; e++) {
    if (line[e] !== 0) continue;
    line[e] = 1;
    let l = 5, r = 5;
    while (l - 1 >= 0 && line[l - 1] === 1) l--;
    while (r + 1 <= 10 && line[r + 1] === 1) r++;
    const ok = e >= l && e <= r && r - l + 1 === 4 && l - 1 >= 0 && r + 1 <= 10 &&
      line[l - 1] === 0 && line[r + 1] === 0;
    line[e] = 0;
    if (ok) return true;
  }
  return false;
}

/** 쌍삼(3·3) — 이 수로 열린 삼이 두 방향 이상 생기면 금지. 이 수로 다섯이 되면(이김) 괜찮다. */
export function doubleThree(moves: Mv[], x: number, y: number, c: string): boolean {
  const g = new Map<number, string>();
  for (const m of moves) g.set(m.x * 100 + m.y, m.c);
  g.set(x * 100 + y, c);
  if (five([...moves, { x, y, c }], x, y, c)) return false;
  let threes = 0;
  for (const [dx, dy] of [[1, 0], [0, 1], [1, 1], [1, -1]]) {
    const line: number[] = [];
    for (let k = -5; k <= 5; k++) {
      const px = x + dx * k, py = y + dy * k;
      if (px < 0 || py < 0 || px >= SIZE || py >= SIZE) { line.push(2); continue; }
      const v = g.get(px * 100 + py);
      line.push(v === undefined ? 0 : v === c ? 1 : 2);
    }
    if (openThree(line)) threes++;
  }
  return threes >= 2;
}

// ---------------------------------------------------------------------------
// 알까기 — 판 0~1000(정사각), 돌 반지름 ALK_R. 흑이 아래(y 큰 쪽), 백이 위. 한 사람 ALK_N 알.
// ---------------------------------------------------------------------------
export const ALK_N = 7;
export const ALK_R = 24;
export const ALK_MAXV = 1500;            // 받아 주는 가장 센 빠르기 — PC(v1.60~)는 1000 까지만 쏜다(옛 판은 1500)
export type Stone = { id: number; c: string; x: number; y: number; a: boolean };

export function alkInit(): Stone[] {
  const out: Stone[] = [];
  for (let i = 0; i < ALK_N; i++) out.push({ id: i, c: "b", x: 200 + i * 100, y: 800, a: true });
  for (let i = 0; i < ALK_N; i++) out.push({ id: ALK_N + i, c: "w", x: 200 + i * 100, y: 200, a: true });
  return out;
}

/** 한 번 튕긴 결과 검사 — 쏜 사람 PC 가 셈한 끝 자리를 받는다(같은 돌 · 떨어진 돌은 다시 살지 않음).
 *  맞으면 새 돌 목록, 아니면 null. */
export function alkCheck(old: Stone[], mine: string, stone: number, vx: number, vy: number,
  result: unknown): Stone[] | null {
  const s = old.find((t) => t.id === stone);
  if (!s || s.c !== mine || !s.a) return null;
  if (!Number.isFinite(vx) || !Number.isFinite(vy) || Math.hypot(vx, vy) > ALK_MAXV * 1.01 ||
    Math.hypot(vx, vy) < 1) return null;
  if (!Array.isArray(result) || result.length !== old.length) return null;
  const by = new Map<number, Stone>(old.map((t) => [t.id, t]));
  const out: Stone[] = [];
  const seen = new Set<number>();
  for (const r of result as Record<string, unknown>[]) {
    const id = Number(r?.id), x = Number(r?.x), y = Number(r?.y), a = r?.a === true;
    const o = by.get(id);
    if (!o || seen.has(id) || !Number.isFinite(x) || !Number.isFinite(y)) return null;
    if (x < -300 || x > 1300 || y < -300 || y > 1300) return null;
    if (a && !o.a) return null;                    // 떨어진 돌이 살아나지 않는다
    seen.add(id);
    out.push({ id, c: o.c, x: Math.round(x * 10) / 10, y: Math.round(y * 10) / 10, a });
  }
  return out.sort((p, q) => p.id - q.id);
}

export const alive = (st: Stone[], c: string) => st.filter((t) => t.a && t.c === c).length;

// ---------------------------------------------------------------------------
// 당구 4구(v1.61) — 테이블 1000×500, 공 넷(0 흰 · 1 노랑 · 2·3 빨강). 흑(먼저 하는 사람) 수구 = 흰 공.
// PC: python/planner/carom.py(initial_balls · judge) 와 같다.
// ---------------------------------------------------------------------------
export const BIL_W = 1000;
export const BIL_H = 500;
export const BIL_R = 14;
export const BIL_MAXV = 2000;            // 받아 주는 가장 센 빠르기(PC 는 v1.78~ 1980 · v1.62~ 1650 · 옛 판 1100)
export const BIL_TARGET = 5;             // v1.62 — 10 → 5
export const BIL_CUE: Record<string, number> = { b: 0, w: 1 };
export type Ball = { id: number; c: string; x: number; y: number; a: boolean };

export function bilInit(): Ball[] {
  return [
    { id: 0, c: "white", x: 180, y: 330, a: true },
    { id: 1, c: "yellow", x: 870, y: 250, a: true },
    { id: 2, c: "red", x: 300, y: 250, a: true },
    { id: 3, c: "red", x: 750, y: 250, a: true },
  ];
}

/** 당점(v1.62) — [sx, sy] 를 반지름 1 원 안 · 소수 둘째 자리로(PC carom.clamp_spin 과 같다). 이상하면 [0, 0]. */
export function bilSpin(v: unknown): number[] {
  if (!Array.isArray(v) || v.length !== 2) return [0, 0];
  let sx = Number(v[0]), sy = Number(v[1]);
  if (!Number.isFinite(sx) || !Number.isFinite(sy)) return [0, 0];
  const d = Math.hypot(sx, sy);
  if (d > 1) { sx /= d; sy /= d; }
  return [Math.round(sx * 100) / 100 + 0, Math.round(sy * 100) / 100 + 0];
}

/** 맞힌 공(수구 빼고) → 득점 +1 · 파울 −1(상대 수구) · 공타 0. */
export function bilJudge(hits: number[], mine: string): { kind: string; pts: number } {
  const opp = BIL_CUE[mine === "b" ? "w" : "b"];
  const hs = new Set(hits);
  if (hs.has(opp)) return { kind: "foul", pts: -1 };
  if (hs.has(2) && hs.has(3)) return { kind: "score", pts: 1 };
  return { kind: "miss", pts: 0 };
}

/** 한 번 친 결과 검사 — 끝 자리(테이블 안) · 맞힌 공(수구 아닌 공, 겹침 없이). 맞으면 {balls, hits}, 아니면 null. */
export function bilCheck(old: Ball[], mine: string, vx: number, vy: number, result: unknown, hits: unknown):
  { balls: Ball[]; hits: number[] } | null {
  const cue = BIL_CUE[mine];
  if (cue === undefined) return null;
  if (!Number.isFinite(vx) || !Number.isFinite(vy)) return null;
  const sp = Math.hypot(vx, vy);
  if (sp < 1 || sp > BIL_MAXV) return null;
  if (!Array.isArray(result) || result.length !== 4 || !Array.isArray(hits) || hits.length > 3) return null;
  const by = new Map<number, Ball>(old.map((t) => [t.id, t]));
  const out: Ball[] = [];
  const seen = new Set<number>();
  for (const r of result as Record<string, unknown>[]) {
    const id = Number(r?.id), x = Number(r?.x), y = Number(r?.y);
    const o = by.get(id);
    if (!o || seen.has(id) || !Number.isFinite(x) || !Number.isFinite(y)) return null;
    if (x < BIL_R - 2 || x > BIL_W - BIL_R + 2 || y < BIL_R - 2 || y > BIL_H - BIL_R + 2) return null;
    seen.add(id);
    out.push({ id, c: o.c, x: Math.round(x * 10) / 10, y: Math.round(y * 10) / 10, a: true });
  }
  const hs: number[] = [];
  for (const h of hits as unknown[]) {
    const n = Number(h);
    if (!Number.isInteger(n) || n < 0 || n > 3 || n === cue || hs.includes(n)) return null;
    hs.push(n);
  }
  return { balls: out.sort((p, q) => p.id - q.id), hits: hs };
}
