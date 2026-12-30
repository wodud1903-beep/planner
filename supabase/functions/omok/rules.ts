// 숨은 게임 규칙(v1.58) — 오목 쌍삼 금지 · 알까기 · 당구 배치와 한 수 셈(물리). index.ts 가 불러 쓴다.
// PC 쪽 같은 셈: python/planner/omok.py(forbidden_33) · python/planner/alkkagi.py(initial_stones · simulate) · carom.py(simulate) —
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

/** 길이 — PC 와 마지막 자리까지 같은 셈(Math.hypot 은 끝자리가 다를 수 있다). */
const len = (x: number, y: number) => Math.sqrt(x * x + y * y);
const r1 = (v: number) => Math.round(v * 10) / 10;

// 물리(v1.84 — 서버가 직접 셈한다). ⚠️ PC alkkagi.simulate 와 상수 · 셈 순서가 한 글자도 다르면 안 된다.
const ALK_BOARD = 1000, ALK_DECEL = 700, ALK_REST = 0.9, ALK_RECOIL = 0.8, ALK_RECOIL_V = 900, ALK_SEC = 12;
const DT = 1.0 / 240.0;

function alkCollide(va: number[], vb: number[], nx: number, ny: number) {
  const rel = (va[0] - vb[0]) * nx + (va[1] - vb[1]) * ny;
  if (rel <= 0) return;
  let ma = 1.0, mb = 1.0;
  const heavy = 1.0 + ALK_RECOIL * Math.min(1.0, rel / ALK_RECOIL_V);
  if (vb[0] === 0 && vb[1] === 0) mb = heavy;
  else if (va[0] === 0 && va[1] === 0) ma = heavy;
  const imp = (1 + ALK_REST) * rel / (1.0 / ma + 1.0 / mb);
  va[0] -= imp / ma * nx;
  va[1] -= imp / ma * ny;
  vb[0] += imp / mb * nx;
  vb[1] += imp / mb * ny;
}

/** 튕기기 → 끝 자리(PC alkkagi.simulate 와 같은 셈). */
export function alkSim(stones: Stone[], shot: number, vx: number, vy: number): Stone[] {
  const st = stones.map((s) => ({ ...s, x: Number(s.x), y: Number(s.y) }));
  const vel = new Map<number, number[]>(st.map((s) => [s.id, s.id === shot ? [vx, vy] : [0, 0]]));
  const steps = Math.trunc(ALK_SEC / DT), dec = ALK_DECEL * DT;
  for (let k = 0; k < steps; k++) {
    const live = st.filter((s) => s.a);
    for (const s of live) {
      const v = vel.get(s.id)!;
      s.x += v[0] * DT;
      s.y += v[1] * DT;
    }
    for (let i = 0; i < live.length; i++) {
      const a = live[i];
      for (let j = i + 1; j < live.length; j++) {
        const b = live[j];
        const dx = b.x - a.x, dy = b.y - a.y, d2 = dx * dx + dy * dy;
        if (d2 >= (2 * ALK_R) * (2 * ALK_R) || d2 === 0) continue;
        const d = Math.sqrt(d2), nx = dx / d, ny = dy / d;
        alkCollide(vel.get(a.id)!, vel.get(b.id)!, nx, ny);
        const push = (2 * ALK_R - d) / 2;
        a.x -= nx * push;
        a.y -= ny * push;
        b.x += nx * push;
        b.y += ny * push;
      }
    }
    let moving = false;
    for (const s of live) {
      const v = vel.get(s.id)!, sp = len(v[0], v[1]);
      if (sp <= dec) {
        v[0] = v[1] = 0;
      } else {
        const f = (sp - dec) / sp;
        v[0] *= f;
        v[1] *= f;
        moving = true;
      }
      if (!(s.x >= 0 && s.x <= ALK_BOARD && s.y >= 0 && s.y <= ALK_BOARD)) {
        s.a = false;
        v[0] = v[1] = 0;
      }
    }
    if (!moving) break;
  }
  return st.map((s) => ({ id: s.id, c: s.c, x: r1(s.x), y: r1(s.y), a: s.a === true })).sort((p, q) => p.id - q.id);
}

/** 한 번 튕기기 — 내 돌 · 세기를 보고 서버가 셈한다(v1.84 — 쏜 사람이 보낸 끝 자리는 믿지 않는다). 못 치면 null. */
export function alkShot(old: Stone[], mine: string, stone: number, vx: number, vy: number): Stone[] | null {
  const s = old.find((t) => t.id === stone);
  if (!s || s.c !== mine || !s.a) return null;
  if (!Number.isFinite(vx) || !Number.isFinite(vy)) return null;
  const sp = len(vx, vy);
  if (sp > ALK_MAXV * 1.01 || sp < 1) return null;
  return alkSim(old, stone, vx, vy);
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

// 물리(v1.84 — 서버가 직접 셈한다). ⚠️ PC carom.simulate 와 상수 · 셈 순서가 한 글자도 다르면 안 된다.
const BIL_DECEL = 200, BIL_REST = 0.95, BIL_CUSHION = 0.75, BIL_SEC = 20, BIL_SIDE_K = 0.55, BIL_SIDE_KEEP = 0.6,
  BIL_FOLLOW_K = 0.65;
export const BIL_SIDE_FAC = 0.9989588756797245, BIL_FOLLOW_FAC = 0.998126756714382;      // PC carom.SIDE_FAC · FOLLOW_FAC

function bilCollide(va: number[], vb: number[], nx: number, ny: number): boolean {
  const rel = (va[0] - vb[0]) * nx + (va[1] - vb[1]) * ny;
  if (rel <= 0) return false;
  const imp = (1 + BIL_REST) / 2 * rel;
  va[0] -= imp * nx;
  va[1] -= imp * ny;
  vb[0] += imp * nx;
  vb[1] += imp * ny;
  return true;
}

function cushion(v: number[], nx: number, ny: number, spin: number[] | null) {
  const vn = v[0] * nx + v[1] * ny;
  if (vn >= 0) return;
  v[0] = (v[0] - 2 * vn * nx) * BIL_CUSHION;
  v[1] = (v[1] - 2 * vn * ny) * BIL_CUSHION;
  if (spin && spin[0]) {
    const k = BIL_SIDE_K * spin[0] * (-vn) * BIL_CUSHION;
    v[0] += k * ny;
    v[1] -= k * nx;
    spin[0] *= BIL_SIDE_KEEP;
  }
}

function walls(s: { x: number; y: number }, v: number[], spin: number[] | null) {
  const R = BIL_R, W = BIL_W, H = BIL_H;
  if (s.x < R) {
    s.x = R + (R - s.x);
    cushion(v, 1, 0, spin);
  } else if (s.x > W - R) {
    s.x = (W - R) - (s.x - (W - R));
    cushion(v, -1, 0, spin);
  }
  if (s.y < R) {
    s.y = R + (R - s.y);
    cushion(v, 0, 1, spin);
  } else if (s.y > H - R) {
    s.y = (H - R) - (s.y - (H - R));
    cushion(v, 0, -1, spin);
  }
}

/** 치기 → {balls 끝 자리, hits 수구가 맞힌 공(차례대로)} — PC carom.simulate 와 같은 셈. */
export function bilSim(balls: Ball[], cue: number, vx: number, vy: number, spin: number[]):
  { balls: Ball[]; hits: number[] } {
  const R = BIL_R;
  const st = balls.map((s) => ({ ...s, x: Number(s.x), y: Number(s.y), a: true })).sort((p, q) => p.id - q.id);
  const vel = new Map<number, number[]>(st.map((s) => [s.id, s.id === cue ? [vx, vy] : [0, 0]]));
  const hits: number[] = [];
  const dec = BIL_DECEL * DT;
  const [sx, sy] = bilSpin(spin);
  const side = [sx];
  let fol = sy;
  const steps = Math.trunc(BIL_SEC / DT);
  for (let k = 0; k < steps; k++) {
    for (const s of st) {
      const v = vel.get(s.id)!;
      s.x += v[0] * DT;
      s.y += v[1] * DT;
      walls(s, v, s.id === cue ? side : null);
    }
    for (let i = 0; i < st.length; i++) {
      const a = st[i];
      for (let j = i + 1; j < st.length; j++) {
        const b = st[j];
        const dx = b.x - a.x, dy = b.y - a.y, d2 = dx * dx + dy * dy;
        if (d2 >= (2 * R) * (2 * R) || d2 === 0) continue;
        const d = Math.sqrt(d2), nx = dx / d, ny = dy / d;
        const cv = vel.get(cue);
        const v0 = (a.id === cue || b.id === cue) && fol && cv ? [cv[0], cv[1]] : null;
        if (bilCollide(vel.get(a.id)!, vel.get(b.id)!, nx, ny)) {
          if (v0 && cv) {
            const sgn = a.id === cue ? 1 : -1;
            const fx = nx * sgn, fy = ny * sgn, sp = len(v0[0], v0[1]);
            if (sp > 0 && fol) {
              const cos = Math.max(0, Math.min(1, (v0[0] * fx + v0[1] * fy) / sp));
              const kk = BIL_FOLLOW_K * fol * cos;
              cv[0] += kk * v0[0];
              cv[1] += kk * v0[1];
            }
            fol = 0;
          }
          if (a.id === cue && !hits.includes(b.id)) hits.push(b.id);
          else if (b.id === cue && !hits.includes(a.id)) hits.push(a.id);
        }
        const push = (2 * R - d) / 2;
        a.x -= nx * push;
        a.y -= ny * push;
        b.x += nx * push;
        b.y += ny * push;
      }
    }
    side[0] *= BIL_SIDE_FAC;
    fol *= BIL_FOLLOW_FAC;
    let moving = false;
    for (const s of st) {
      const v = vel.get(s.id)!, sp = len(v[0], v[1]);
      if (sp <= dec) {
        v[0] = v[1] = 0;
      } else {
        const f = (sp - dec) / sp;
        v[0] *= f;
        v[1] *= f;
        moving = true;
      }
      s.x = Math.min(Math.max(s.x, R), BIL_W - R);
      s.y = Math.min(Math.max(s.y, R), BIL_H - R);
    }
    if (!moving) break;
  }
  return { balls: st.map((s) => ({ id: s.id, c: s.c, x: r1(s.x), y: r1(s.y), a: true })), hits };
}

/** 한 번 치기 — 세기를 보고 서버가 셈한다(v1.84 — 친 사람이 보낸 끝 자리 · 맞힌 공은 믿지 않는다). 못 치면 null. */
export function bilShot(old: Ball[], mine: string, vx: number, vy: number, spin: unknown):
  { balls: Ball[]; hits: number[] } | null {
  const cue = BIL_CUE[mine];
  if (cue === undefined || !Number.isFinite(vx) || !Number.isFinite(vy)) return null;
  const sp = len(vx, vy);
  if (sp < 1 || sp > BIL_MAXV) return null;
  return bilSim(old, cue, vx, vy, bilSpin(spin));
}

// ---------------------------------------------------------------------------
// 두는 중에 방을 나가면(v1.84) — 기권과 같이 상대 승으로 적는다. PC omok.leave_loses 와 같다.
// ---------------------------------------------------------------------------
export const LEAVE_IDLE_H = 24;            // 상대 차례인데 이만큼 두지 않은 판은 나가도 진 것이 아니다

/** 지금 이 사람이 나가면 진 것으로 적나 — 두는 중 · 한 수라도 둔 판 · 상대가 하루 넘게 안 두고 있는 판이 아닐 때. */
// deno-lint-ignore no-explicit-any
export function leaveLoses(r: Record<string, any>, me: string, now: number): boolean {
  if (r.status !== "playing" || !r.guest) return false;
  const n = (r.game || "omok") === "omok" ? (r.moves || []).length : Number(r.state?.seq || 0);
  if (!n) return false;
  const mine = me === r.black ? "b" : "w";
  const idle = now - Date.parse(String(r.updated_at || ""));
  return !(r.turn !== mine && idle > LEAVE_IDLE_H * 3600e3);
}
