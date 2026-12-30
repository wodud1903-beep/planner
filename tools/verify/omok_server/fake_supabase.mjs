// 게임 서버(supabase/functions/omok/index.ts)를 진짜로 돌려 보기 위한 가짜 Supabase — 표를 메모리에만 둔다.
// index.ts 가 쓰는 만큼만 흉내 낸다(select · insert · update · upsert · delete · eq · neq · gte · in · contains …).
export const tables = new Map();
const rows = (t) => { if (!tables.has(t)) tables.set(t, []); return tables.get(t); };
const clone = (v) => v === undefined ? v : JSON.parse(JSON.stringify(v));
let seq = 0;
const DEFAULTS = {
  omok_rooms: () => ({ id: crypto.randomUUID(), guest: null, invited: [], status: "waiting", black: null, white: null,
    moves: [], turn: "b", winner: null, round: 1, state: null, game: "omok",
    created_at: new Date().toISOString(), updated_at: new Date().toISOString() }),
  omok_chat: () => ({ id: ++seq, created_at: new Date().toISOString() }),
  omok_results: () => ({ id: ++seq, created_at: new Date().toISOString() }),
};

class Q {
  constructor(t) { this.t = t; this.f = []; this.op = "select"; this.one = ""; this.ret = false; this.lim = 0; this.ord = null; }
  select() { if (this.op === "select") return this; this.ret = true; return this; }
  insert(v) { this.op = "insert"; this.v = v; return this; }
  update(v) { this.op = "update"; this.v = v; return this; }
  upsert(v, o = {}) { this.op = "upsert"; this.v = v; this.o = o; return this; }
  delete() { this.op = "delete"; return this; }
  eq(k, v) { this.f.push((r) => r[k] === v); return this; }
  neq(k, v) { this.f.push((r) => r[k] !== v); return this; }
  gte(k, v) { this.f.push((r) => String(r[k]) >= String(v)); return this; }
  in(k, v) { this.f.push((r) => v.includes(r[k])); return this; }
  contains(k, v) { this.f.push((r) => v.every((x) => (r[k] || []).includes(x))); return this; }
  order(k, o = {}) { this.ord = [k, o.ascending !== false]; return this; }
  limit(n) { this.lim = n; return this; }
  single() { this.one = "single"; return this; }
  maybeSingle() { this.one = "maybe"; return this; }
  run() {
    const all = rows(this.t);
    const hit = (r) => this.f.every((g) => g(r));
    let out = [];
    if (this.op === "select") {
      out = all.filter(hit);
      if (this.ord) out = [...out].sort((a, b) => (a[this.ord[0]] < b[this.ord[0]] ? -1 : 1) * (this.ord[1] ? 1 : -1));
      if (this.lim) out = out.slice(0, this.lim);
    } else if (this.op === "insert") {
      const n = { ...(DEFAULTS[this.t] ? DEFAULTS[this.t]() : {}), ...clone(this.v) };
      all.push(n);
      out = [n];
    } else if (this.op === "update") {
      out = all.filter(hit);
      for (const r of out) Object.assign(r, clone(this.v));
    } else if (this.op === "upsert") {
      const keys = String(this.o.onConflict || "id").split(",").map((s) => s.trim());
      const old = all.find((r) => keys.every((k) => r[k] === this.v[k]));
      if (old) { if (!this.o.ignoreDuplicates) Object.assign(old, clone(this.v)); out = [old]; }
      else { const n = { ...(DEFAULTS[this.t] ? DEFAULTS[this.t]() : {}), ...clone(this.v) }; all.push(n); out = [n]; }
    } else if (this.op === "delete") {
      out = all.filter(hit);
      tables.set(this.t, all.filter((r) => !hit(r)));
    }
    out = clone(out);
    if (this.one) return { data: out[0] || null, error: out[0] || this.one === "maybe" ? null : { code: "none" } };
    return { data: out, error: null };
  }
  then(ok, no) { return Promise.resolve().then(() => this.run()).then(ok, no); }
}
export const createClient = () => ({
  from: (t) => new Q(t),
  storage: { from: () => ({ download: async () => ({ data: null, error: { message: "none" } }) }) },
});
