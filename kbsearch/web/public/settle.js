// 직원 정산(v1.70.0) — PC 일정관리기 · 업무자료검색의 [직원 정산] 을 웹에서도 보고 고친다(자동 저장).
// 일정관리기 웹(jyplanner)과 업무자료검색 웹(kbsearch)이 **같은 파일**을 쓴다
// (kbsearch/web/public/settle.js 는 이 파일의 사본이다 — 고치면 둘 다. 검사가 같은지 본다).
//
// 지점장(v1.70.0): "kbsearch와 jyplanner 홈페이지에서도 모두 정산내역 조회가 가능하도록 만들어줘."
//                   "웹에서 보기만 하는게 아니라 고칠수 있는 권한도 같이 줘."
//   · 로그인: 웹의 구글 토큰을 정산 서버(Supabase 함수 settle)에 보낸다 → 서버가 구글에 직접 물어 이메일을 정하고,
//     지점장이 이어 둔 직원이면 정산 세션(12시간)을 준다. 아니면 no_access — 메뉴를 숨긴다(PC 와 같다).
//   · 그 뒤는 PC 와 같은 st_* 함수(rpc)를 부른다 — 읽기(st_get_settlement · st_admin_month)와 정산서 저장
//     (st_save_settlement)만. 직원 관리 · 권한 주기는 PC 에서만. 확정 잠금 · 관리자만 지급률/책상비 같은 규칙은
//     서버 함수가 지킨다(여기서 막는 것은 보기 좋게 하려는 것뿐).
//   · 저장은 PC 처럼 자동 — 고치고 잠깐 멈추면 · 다른 달/직원으로 넘어갈 때 · 화면을 닫거나 숨길 때.
//   · 계산식은 PC settle.py(= 홈페이지 calc.ts)를 한 줄씩 옮겼다(검사가 PC 와 같은 값을 내는지 본다).
//   · 직원은 내 정산서, 관리자는 정산 현황(직원별 합계) + 직원을 눌러 그 사람 정산서.

export const SB_URL = "https://tviswxsnhmsgwbujrlbk.supabase.co";
export const LOGIN_URL = SB_URL + "/functions/v1/settle";
export const RPC_URL = SB_URL + "/rest/v1/rpc/";
export const KEY = "sb_publishable_RYwAEsQlsiGhAgy_rAnOOA_4e6K24un";   // 공개용 열쇠(PC settle.KEY 와 같다)

// ------------------------------------------------------------------ 계산(PC settle.py 그대로)
export const CARD_PAYMENT = { "미결제": 0, "1개월": -66000, "3개월": -198000, "6개월": -396000, "1년": -792000 };
export const STATUS_LABEL = { none: "미작성", draft: "작성중", submitted: "저장완료", confirmed: "확정" };
export const PROMO_LEVELS = ["미달성", "주임_5대이상", "과장_9대이상", "과장_12대이상", "과장_15대이상", "과장_18대이상",
  "과장_21대이상", "과장_24대이상"];
export const DB_ROUTES = ["에이원", "기존거래처", "소개건"];
export const PRODUCTS = ["렌트", "리스", "할부", "일시불", "중고할부"];
export const FINANCES = ["KB캐피탈", "현대캐피탈", "농협캐피탈", "하나캐피탈", "신한카드", "우리카드", "현대카드", "BNK캐피탈",
  "IM캐피탈", "MG캐피탈", "메리츠캐피탈", "롯데캐피탈", "롯데렌터카", "SK렌터카", "JB우리캐피탈", "우리금융캐피탈"];
// 팀(v1.71.0) — 1팀(관리자 → 팀원) · 2팀 … · 팀 미지정은 맨 아래. PC settle.py team_key 와 같다.
export const NO_TEAM = "팀 미지정";
export function teamOf(e) {
  const t = Number.parseInt((e || {}).team, 10);
  return Number.isInteger(t) && t >= 1 && t <= 9 ? t : null;
}
export const teamLabel = (t) => (t ? `${t}팀` : NO_TEAM);
const teamKey = (e) => [teamOf(e) || 99, (e || {}).role === "admin" ? 0 : 1];
/** 팀 차례로(같은 자리는 원래 차례 그대로 — 안정 정렬). */
export function sortTeam(rows) {
  return (rows || []).map((r, i) => [r, i]).sort(([a, i], [b, j]) => {
    const [x, y] = [teamKey(a), teamKey(b)];
    return x[0] - y[0] || x[1] - y[1] || i - j;
  }).map(([r]) => r);
}
/** '박진호 차장 · 관리자' — 관리자는 이름 뒤에 표시(팀 맨 위에 선다). */
export function personText(e) {
  const who = [...new Set([(e || {}).name || "", (e || {}).rank || ""])].filter(Boolean).join(" ");
  return who + ((e || {}).role === "admin" ? " · 관리자" : "");
}
export const RATES = [0.4, 0.5];                // 고를 수 있는 지급률(PC 와 같다 — 지점장: "40%, 50% 두가지만")
export const MIN_ROWS = 5;
export const AUTOSAVE_MS = 1200;
const TEXT_FIELDS = ["db_route", "finance", "product", "customer", "car_model"];
const NUM_FIELDS = ["car_price", "fee", "supplies", "payback", "deduction"];

export function num(v) {
  if (typeof v === "boolean") return 0;
  if (typeof v === "number") return Number.isFinite(v) ? v : 0;
  if (v == null || String(v).trim() === "") return 0;
  const s = String(v).trim();
  if (!/^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$/.test(s)) return 0;     // 파이썬 float() 처럼 — '1,000' 은 0
  const f = Number(s);
  return Number.isFinite(f) ? f : 0;
}
export const jsRound = (v) => Math.floor(num(v) + 0.5);
export const rankRate = (rank) => (["사원", "주임", "대리"].includes(rank) ? 0.4 : 0.5);
export function pct(rate) {
  const v = jsRound(num(rate) * 1000) / 10;
  return v.toFixed(1).replace(/0$/, "").replace(/\.$/, "") + "%";
}
export function won(v) {
  const r = jsRound(v);
  return r === 0 ? "-" : r.toLocaleString("en-US");
}
export function monthLabel(m) {
  const [y, mm] = String(m || "").split("-");
  return `${y}년 ${Number(mm)}월`;
}
export function thisMonth(d = new Date()) {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}
export function shiftMonth(m, k) {
  const [y, mm] = m.split("-").map(Number);
  const t = y * 12 + (mm - 1) + k;
  return `${String(Math.floor(t / 12)).padStart(4, "0")}-${String((t % 12) + 1).padStart(2, "0")}`;
}
export const validMonth = (m) => /^\d{4}-(0[1-9]|1[0-2])$/.test(String(m || ""));

/** 서버 항목 → 보기용(빈 글자 · 숫자로). 웹은 보기만 하므로 빈 줄을 채우지 않는다. */
export function cleanItems(items) {
  return (items || []).map((a) => {
    const it = {};
    for (const k of TEXT_FIELDS) it[k] = String(a[k] || "");
    for (const k of NUM_FIELDS) it[k] = num(a[k]);
    return it;
  });
}

export const blankItem = () => ({ db_route: "", finance: "", product: "", customer: "", car_model: "",
  car_price: 0, fee: 0, supplies: 0, payback: 0, deduction: 0 });
export const isBlank = (it) => !TEXT_FIELDS.some((k) => String(it[k] || "").trim())
  && !NUM_FIELDS.some((k) => num(it[k]));
/** 편집용 — 5줄은 채운다(PC clean_items). */
export function editItems(items) {
  const out = cleanItems(items);
  while (out.length < MIN_ROWS) out.push(blankItem());
  return out;
}
/** 입력칸 숫자 — '1,234' · '-50,000' · '' (PC parse_num 과 같다: 숫자 · 점 · 빼기만 본다). */
export function parseNum(text) {
  const c = String(text || "").replace(/[^0-9.\-]/g, "");
  const neg = c.startsWith("-");
  const body = c.replace(/-/g, "");
  const f = body ? Number(body) : 0;
  const v = Number.isFinite(f) ? f : 0;
  return neg ? -v : v;
}
/** 정산서의 부분들(v1.79.0) — 저장할 때 고친 부분만 보낸다(PC settle.PARTS 와 같다). 서버는 안 온 부분을 그대로 둔다.
 *  그래서 오래 열어 둔 화면이 다른 곳(직원 · 관리자 · 내 폰)에서 그새 고친 부분을 옛 내용으로 덮어쓰지 않는다. */
export const PARTS = ["items", "promo_level", "promo_amount", "card_payment", "memo", "rate", "desk_fee"];

/** 저장할 내용 — PC settle.payload 와 같다(빈 줄은 뺀다). parts 를 주면 그 부분만(null 이면 전부). */
export function payload(items, promoLevel, promoAmount, cardPayment, memo,
                        { status = null, rate = null, deskFee = null, parts = null } = {}) {
  let d = {
    promo_level: promoLevel || "미달성", promo_amount: num(promoAmount),
    card_payment: cardPayment in CARD_PAYMENT ? cardPayment : "미결제", memo: memo || "",
    items: items.filter((it) => !isBlank(it)).map((it) => {
      const o = {};
      for (const k of TEXT_FIELDS) o[k] = String(it[k] || "").trim();
      for (const k of NUM_FIELDS) o[k] = num(it[k]);
      return o;
    }),
  };
  if (rate != null) d.rate = num(rate);
  if (deskFee != null) d.desk_fee = num(deskFee);
  if (parts != null) {
    const keep = new Set(parts);
    d = Object.fromEntries(Object.entries(d).filter(([k]) => keep.has(k)));
  }
  if (status) d.status = status;
  return d;
}

export function calcRow(fee, supplies, payback, rate) {
  const e = num(fee), g = num(supplies), h = num(payback);
  const i = 1.1 * e, j = i - g, k = j / 1.1, l = k - h, m = l * rate, n = 0.033 * m, o = l * rate;
  return { I: i, K: j, L: k, N: l, O: m, P: n, Q: o, R: o - n };
}
const isCar = (it) => String(it.product || "").trim() !== "";
const isRent = (it) => /렌트|리스/.test(String(it.product || ""));

export function calcSettlement(items, rate, deskFee, promoAmount, cardPayment) {
  const g = num(rate);
  items = items || [];
  const rows = items.map((a) => calcRow(a.fee, a.supplies, a.payback, g));
  const promo = calcRow(promoAmount, 0, 0, 0.5);
  const sum = (arr, f) => arr.reduce((s, x) => s + f(x), 0);
  const sumQ = sum(rows, (r) => r.Q) + promo.Q;
  const sumR = sum(rows, (r) => r.R) + promo.R;
  const sumTax = sum(rows, (r) => r.P) + promo.P;
  const itemDeduction = sum(items, (a) => num(a.deduction));
  const cardDeduction = CARD_PAYMENT[cardPayment || ""] || 0;
  const sumS = itemDeduction + cardDeduction;
  const desk = num(deskFee);
  const support = sum(items, (a) => num(a.supplies) + num(a.payback));
  const ag = sum(items, (a) => num(a.fee)) + num(promoAmount);
  const cars = items.filter(isCar);
  const rentLease = cars.filter(isRent).length;
  const dealFee = sum(cars, (a) => num(a.fee));
  return { rows, promo, sumQ, sumR, sumTax, itemDeduction, cardDeduction, sumS, deskFee: desk,
           final: sumR - desk + 0.5 * sumS, support, ag, expected: ag - support, rentLease,
           installment: cars.length - rentLease, cars: cars.length, dealFee,
           avgPerCar: cars.length ? dealFee / cars.length : 0 };
}

export function bundleRate(b) {
  const s = (b && b.settlement) || {}, e = (b && b.employee) || {};
  return s.rate != null ? num(s.rate) : num(e.rate);
}
export function bundleDesk(b) {
  const s = (b && b.settlement) || {}, e = (b && b.employee) || {};
  return s.desk_fee != null ? num(s.desk_fee) : num(e.desk_fee);
}

/** 관리자 '정산 현황' — PC summarize 와 같다(정산서가 없는 직원의 실 지급액은 0). */
export function summarize(bundles) {
  let rows = (bundles || []).map((b) => {
    const s = b.settlement, e = b.employee || {};
    const c = calcSettlement(b.items || [], s && s.rate != null ? num(s.rate) : num(e.rate),
                             s ? num(s.desk_fee) : 0, num((s || {}).promo_amount), (s || {}).card_payment || "미결제");
    return { id: e.id, name: e.name || "", rank: e.rank || "", team: teamOf(e), role: e.role || "staff",
             status: (s || {}).status || "none",
             updated_at: (s || {}).updated_at || null, support: c.support, ag: c.ag, expected: c.expected,
             final: s ? c.final : 0, avgPerCar: c.avgPerCar, rentLease: c.rentLease, installment: c.installment,
             cars: c.cars, dealFee: c.dealFee, memo: (s || {}).memo || "" };
  });
  rows = sortTeam(rows);
  const tot = (k) => rows.reduce((a, r) => a + num(r[k]), 0);
  const n = rows.length || 1;
  const totals = {};
  for (const k of ["support", "ag", "expected", "final", "rentLease", "installment", "cars", "dealFee"]) totals[k] = tot(k);
  totals.avgPerCar = totals.cars ? totals.dealFee / totals.cars : 0;
  const averages = {};
  for (const k of ["support", "ag", "expected", "final", "cars"]) averages[k] = totals[k] / n;
  return { rows, totals, averages };
}

/** 그 시각이 오늘(이 기기 시계)인가 — 정산 현황 '최근 수정' 을 노랗게(PC 와 같다). */
export function isToday(iso, now = new Date()) {
  if (!iso) return false;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return false;
  return d.getFullYear() === now.getFullYear() && d.getMonth() === now.getMonth() && d.getDate() === now.getDate();
}

/** 정산서가 서버에서 바뀌었나 견줄 표(PC settle.stamp) — 저장할 때마다 서버가 updated_at 을 새로 찍는다.
 *  정산서가 아직 없으면 직원 기본값(지급률 · 책상비 · 이름 · 직급)이 화면을 정한다. */
export function stamp(b) {
  const s = (b && b.settlement) || {}, e = (b && b.employee) || {};
  if (Object.keys(s).length) return ["s", String(s.updated_at || ""), String(s.status || "")];
  return ["e", String(e.id || ""), num(e.rate), num(e.desk_fee), String(e.name || ""), String(e.rank || "")];
}
/** 정산서 묶음에서 화면에 보이는 내용만(PC settle.shape) — 화면과 서버가 같은 내용인가 견줄 때.
 *  빈 줄 · 앞뒤 공백 · 숫자 꼴(1000 · "1000") · 줄바꿈 꼴은 같은 것으로 본다. */
export function shape(b) {
  const s = (b && b.settlement) || {}, e = (b && b.employee) || {};
  const memo = String(s.memo || "").replace(/\r\n?/g, "\n");
  const d = payload((b && b.items) || [], s.promo_level, s.promo_amount, s.card_payment, memo,
    { rate: bundleRate(b), deskFee: bundleDesk(b) });
  d.status = String(s.status || "none");
  d.who = [String(e.name || ""), String(e.rank || "")];
  return d;
}

// ------------------------------------------------------------------ 서버
export const ERRORS = {
  conflict: "그 사이 다른 곳에서 같은 곳을 고쳤습니다.",
  no_access: "직원 정산 권한이 없는 계정입니다. 지점장에게 권한을 요청해 주세요.",
  unauthorized: "정산 로그인이 끝났습니다. 다시 열어 주세요.",
  forbidden: "이 작업을 할 권한이 없습니다.",
  locked: "관리자가 확정한 정산서라 고칠 수 없습니다. 수정이 필요하면 관리자에게 요청하세요.",
  not_found: "직원을 찾지 못했습니다.",
  auth: "구글 로그인을 확인하지 못했습니다. 다시 로그인해 주세요.",
  signin: "구글 로그인 후 볼 수 있습니다.",
  net: "서버에 닿지 못했습니다 — 인터넷 연결을 확인해 주세요.",
};
export class SettleError extends Error {
  constructor(code, text = "") {
    super(text || ERRORS[code] || `서버 오류(${code})`);
    this.code = code;
    this.parts = [];                 // conflict — 겹친 부분(PARTS 가운데)
    this.theirs = null;              // conflict — 지금 서버의 묶음(saveChecked 가 단다)
  }
}
const PART_LABEL = { items: "정산 줄", promo_level: "프로모션", promo_amount: "프로모션 금액", card_payment: "카판결제",
                     memo: "메모", rate: "지급률", desk_fee: "책상비" };
/** 두 묶음에서 다른 곳을 짧게 — "2번 줄(홍길동) · 메모"(PC settle.diff_text 와 같다). */
export function diffText(mine, theirs, parts) {
  const a = shape(mine), b = shape(theirs), out = [];
  const same = (x, y) => JSON.stringify(x) === JSON.stringify(y);
  for (const p of parts) {
    if (p !== "items") { if (!same(a[p], b[p])) out.push(PART_LABEL[p] || p); continue; }
    const x = a.items, y = b.items, rows = [];
    for (let i = 0; i < Math.max(x.length, y.length); i++) if (!same(x[i], y[i])) rows.push(i);
    for (const i of rows.slice(0, 3)) {
      const who = (y[i] || {}).customer || (x[i] || {}).customer || "";
      out.push(`${i + 1}번 줄${who ? `(${who})` : ""}`);
    }
    if (rows.length > 3) out.push(`그 밖에 ${rows.length - 3}줄`);
  }
  return out.join(" · ");
}
/** 서버 묶음 theirs 에 내 화면(mine)의 parts 만 얹는다(PC settle.overlay 와 같다). */
export function overlay(theirs, mine, parts) {
  const b = { ...(theirs || {}), settlement: { ...((theirs || {}).settlement || {}) } };
  const s = (mine || {}).settlement || {};
  for (const p of parts) {
    if (p === "items") b.items = ((mine || {}).items || []).map((x) => ({ ...x }));
    else if (p in s) b.settlement[p] = s[p];
  }
  return b;
}
/** 저장하되, 그 사이 다른 곳에서 **같은 부분** 을 고쳤으면 덮어쓰지 않고 SettleError("conflict") (v1.84.0).
 *  base — {부분: 고치기 전에 본 서버 표} · 저장되면 새 표로 바꾼다(저장은 한 줄로 보낸다).
 *  sent — {부분: 답을 못 받은 저장의 내용} · 서버 것이 이것과 같으면 내 것이다. (PC settle.save_checked 와 같다) */
export async function saveChecked(api, eid, month, data, base, sent, opt = {}) {
  const parts = PARTS.filter((p) => p in data);
  const send = async () => {
    const marks = {};
    for (const p of parts) if (base[p]) marks[p] = base[p];
    return (await api.save(eid, month, Object.keys(marks).length ? { ...data, base: marks } : data, opt)) || {};
  };
  let b;
  try {
    try { b = await send(); } catch (e) {
      if (!e || e.code !== "conflict") throw e;
      const cur = (await api.get(eid, month)) || {};
      const mine = shape(cur), marks = cur.marks || {};
      if (!e.parts.length || e.parts.some((p) => !(p in sent) || JSON.stringify(mine[p]) !== JSON.stringify(sent[p]))) {
        e.theirs = cur;
        throw e;
      }
      for (const p of e.parts) base[p] = marks[p];             // 답을 못 받은 내 저장이었다 — 그 위에 다시
      b = await send();
    }
  } catch (e) {
    if (e && (e.code === "net" || e.code === "http")) {
      const mine = shape({ items: data.items || [], settlement: data });
      for (const p of parts) sent[p] = mine[p];
    }
    throw e;
  }
  for (const p of parts) { delete sent[p]; if ((b.marks || {})[p]) base[p] = b.marks[p]; }
  return b;
}
// 웹이 부르는 함수 — 정산서 보기 · 저장만(직원 관리 · 권한은 PC 에서만)
const FNS = new Set(["st_get_settlement", "st_admin_month", "st_save_settlement", "st_logout"]);

/** 정산 세션 — getToken() 은 구글 접근 토큰(문자열)이나 null(로그인 전). */
export function client(getToken, fetchFn = (...a) => fetch(...a)) {
  let token = "", me = null;
  async function login() {
    const g = await getToken();
    if (!g) throw new SettleError("signin");
    let r;
    try {
      r = await fetchFn(LOGIN_URL, { method: "POST", headers: { "x-google-token": g, apikey: KEY,
                                                                "Content-Type": "application/json" },
                                     body: JSON.stringify({ action: "st_login" }) });
    } catch (e) { throw new SettleError("net"); }
    const j = await r.json().catch(() => ({}));
    if (r.status === 200 && j.token) { token = String(j.token); me = j.employee || {}; return me; }
    if (r.status === 403 || j.error === "no_access") throw new SettleError("no_access");
    if (r.status === 401) throw new SettleError("auth");
    throw new SettleError(j.error || "http", `정산 서버 오류(HTTP ${r.status})`);
  }
  async function call(fn, args, keepalive = false) {
    if (!FNS.has(fn)) throw new SettleError("forbidden");
    let r;
    try {
      r = await fetchFn(RPC_URL + fn, { method: "POST", headers: { apikey: KEY, Authorization: "Bearer " + KEY,
                                                                   "Content-Type": "application/json" },
                                        body: JSON.stringify({ p_token: token, ...args }), keepalive });
    } catch (e) { throw new SettleError("net"); }
    if (r.status >= 200 && r.status < 300) return r.json().catch(() => null);
    const j = await r.json().catch(() => ({}));
    const msg = String(j.message || "");
    const code = Object.keys(ERRORS).find((k) => new RegExp(`\\b${k}\\b`).test(msg));
    const err = new SettleError(code || "http", code ? "" : `정산 서버 오류(HTTP ${r.status})`);
    if (code === "conflict") {
      const names = (msg.split("conflict:")[1] || "").split(",");
      err.parts = PARTS.filter((p) => names.includes(p));
    }
    throw err;
  }
  async function rpc(fn, args = {}, keepalive = false) {
    if (!token) await login();
    try { return await call(fn, args, keepalive); } catch (e) { if (e.code !== "unauthorized") throw e; }
    await login();                               // 세션이 끝났다(12시간) — 한 번만 다시
    return call(fn, args, keepalive);
  }
  return {
    login,
    get me() { return me; },
    get isAdmin() { return !!me && me.role === "admin"; },
    get: async (eid, m) => (await rpc("st_get_settlement", { p_employee_id: eid, p_month: m })) || {},
    adminMonth: async (m) => (await rpc("st_admin_month", { p_month: m })) || [],
    /** 정산서 저장 — keepalive: 화면을 닫는 중에도 끝까지 보낸다. */
    save: async (eid, m, data, { keepalive = false } = {}) =>
      (await rpc("st_save_settlement", { p_employee_id: eid, p_month: m, p_data: data }, keepalive)) || {},
    /** 이 계정이 정산을 볼 수 있나 — true / false(권한 없음 · 로그인 전) / null(서버에 못 닿음). */
    async check() {
      try { await login(); return true; } catch (e) {
        if (["no_access", "auth", "signin"].includes(e.code)) { token = ""; me = null; return false; }
        return null;
      }
    },
    reset() { token = ""; me = null; },
  };
}

// ------------------------------------------------------------------ 화면
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// 칸 — PC 정산서와 같은 순서(계산 상세 칸은 뺐다). 글자는 가운데 · 숫자는 오른쪽(v1.70.0 지점장 요청)
const COLS = [
  ["no", "No", "t", 3], ["db_route", "DB경로", "t", 7], ["finance", "진행금융사", "t", 8], ["product", "상품", "t", 6],
  ["customer", "대표자명 / 사업자명", "t", 11], ["car_model", "차종", "t", 8], ["car_price", "차량가액", "n", 8],
  ["fee", "수수료<br>(VAT제외)", "n", 8], ["supplies", "계산서 발행<br>용품비", "n", 7],
  ["payback", "페이백/용품비<br>/보증금 등", "n", 8], ["deduction", "개인 차비/<br>실적이관", "n", 7],
  ["P", "소득세", "n", 6], ["Q", "원지급액", "n", 7], ["R", "최종", "n", 7],
];

const CSS = `
.stl{--stl-line:rgba(127,127,127,.28);--stl-head:rgba(127,127,127,.10);--stl-calc:rgba(127,127,127,.06);
  --stl-bad:#d1344a;--stl-today:rgba(255,213,0,.42);font-variant-numeric:tabular-nums}
.stl .stl-bar{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:0 0 12px}
.stl .stl-bar .stl-grow{flex:1}
.stl button.stl-b{min-height:34px;padding:0 12px;border-radius:999px;border:1px solid var(--stl-line);
  background:transparent;color:inherit;font:inherit;cursor:pointer}
.stl button.stl-b[aria-pressed="true"]{font-weight:700;background:var(--stl-head)}
.stl button.stl-b:disabled{opacity:.45;cursor:default}
.stl .stl-month{font-weight:700;font-size:16px;min-width:7.5em;text-align:center}
.stl select{min-height:34px;border-radius:8px;border:1px solid var(--stl-line);background:transparent;color:inherit;
  font:inherit;padding:0 8px}
.stl select option{color:#111}
.stl .stl-kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px;margin:0 0 12px}
.stl .stl-kpi{border:1px solid var(--stl-line);border-radius:10px;padding:10px 12px}
.stl .stl-kpi i{display:block;font-style:normal;font-size:12px;opacity:.72}
.stl .stl-kpi b{display:block;font-size:20px;margin:2px 0}
.stl .stl-kpi small{font-size:11px;opacity:.72}
.stl .stl-kpi.hero{border-width:2px}
.stl .stl-scroll{overflow-x:auto;-webkit-overflow-scrolling:touch;border:1px solid var(--stl-line);border-radius:10px}
.stl table{border-collapse:collapse;width:100%;min-width:max-content;font-size:13px}
.stl th,.stl td{border:1px solid var(--stl-line);padding:6px 8px;white-space:nowrap;text-align:center}
.stl th{background:var(--stl-head);font-weight:600;font-size:12px;line-height:1.3}
.stl td.n{text-align:right}
.stl td.c{background:var(--stl-calc)}
.stl td.neg{color:var(--stl-bad)}
.stl tr.sum td{font-weight:700;background:var(--stl-head)}
.stl tr.lbl td.l{font-weight:700}
.stl tr.click{cursor:pointer}
.stl tr.click:hover td{background:var(--stl-head)}
.stl td.today{background:var(--stl-today)}
.stl tr.team td{background:rgba(124,108,240,.13);color:#5b4bd6;font-weight:700;text-align:left;padding:7px 12px}
.stl tr.boss td:first-child{font-weight:700}
.stl .stl-badge{display:inline-block;border-radius:9px;padding:2px 10px;font-weight:700;font-size:12px;
  background:var(--stl-head)}
.stl .stl-badge.draft{color:#b86a0c}.stl .stl-badge.submitted{color:#2c6fb5}.stl .stl-badge.confirmed{color:#2e7d32}
.stl .stl-low{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:10px;margin-top:12px}
.stl .stl-box{border:1px solid var(--stl-line);border-radius:10px;padding:10px 12px}
.stl .stl-box h4{margin:0 0 6px;font-size:14px}
.stl .stl-pay{display:grid;grid-template-columns:1fr auto;gap:4px 12px;font-size:13.5px}
.stl .stl-pay .n{text-align:right}
.stl .stl-pay .fin{font-weight:700;font-size:15px}
.stl .stl-memo{white-space:pre-wrap;font-size:13.5px;min-height:1.4em}
.stl .stl-note{font-size:12.5px;opacity:.75;margin:8px 0 0}
.stl .stl-msg{padding:24px 8px;text-align:center;opacity:.8}
.stl .stl-msg.bad{color:var(--stl-bad);opacity:1}
.stl h3.stl-t{margin:0;font-size:16px}
.stl td.in{padding:0}
.stl td.in input,.stl td.in select{width:100%;min-width:0;box-sizing:border-box;border:0;background:transparent;
  color:inherit;font:inherit;padding:6px 6px;text-align:center;min-height:32px}
.stl td.in input.n{text-align:right}
.stl td.in input:focus,.stl td.in select:focus{outline:2px solid #7c6cf0;outline-offset:-2px;background:rgba(124,108,240,.06)}
.stl td.in input:disabled,.stl td.in select:disabled{opacity:1;-webkit-text-fill-color:currentColor}
.stl tr.cur td{background:rgba(124,108,240,.08)}
.stl .stl-edit table{table-layout:fixed}
.stl .stl-edit col.w3{width:42px}.stl .stl-edit col.w7{width:92px}.stl .stl-edit col.w8{width:104px}
.stl .stl-edit col.w6{width:86px}.stl .stl-edit col.w11{width:150px}
.stl .stl-rows{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:8px 0 0}
.stl .stl-hint{font-size:12px;opacity:.7}
.stl textarea{width:100%;box-sizing:border-box;min-height:64px;border:1px solid var(--stl-line);border-radius:8px;
  background:transparent;color:inherit;font:inherit;padding:6px 8px;resize:vertical}
.stl .stl-etc{display:grid;grid-template-columns:auto 1fr;gap:6px 10px;align-items:center;font-size:13.5px}
.stl .stl-etc input{min-height:32px;border:1px solid var(--stl-line);border-radius:8px;background:transparent;
  color:inherit;font:inherit;padding:0 8px;text-align:right}
.stl .stl-foot{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-top:12px}
.stl .stl-foot .stl-grow{flex:1}
.stl .stl-dirty{color:#b86a0c;font-weight:700;font-size:13px}
.stl .stl-ok{color:#2e7d32;font-size:13px}.stl .stl-err{color:var(--stl-bad);font-size:13px}
.stl .stl-notice{border-radius:8px;padding:8px 12px;margin:0 0 10px;background:var(--stl-head);font-size:13.5px}
.stl .stl-clash{display:flex;flex-wrap:wrap;gap:8px;align-items:center;border:2px solid var(--stl-bad);border-radius:8px;
  padding:8px 12px;margin:0 0 10px}
.stl .stl-clash[hidden]{display:none}.stl .stl-clash p{flex:1 1 260px;margin:0;font-weight:600}
.stl button.stl-b.pri{background:#2c6fb5;color:#fff;border-color:transparent;font-weight:700}
.stl button.stl-b.save{min-width:96px;min-height:38px;font-size:15px}
.stl .stl-live{font-size:12px;opacity:.65}
.stl .stl-news{border-radius:8px;padding:7px 12px;margin:0 0 10px;background:rgba(46,125,50,.12);color:#2e7d32;
  font-size:13.5px;font-weight:600}
`;

function addCss(doc) {
  if (doc.getElementById("stl-css")) return;
  const st = doc.createElement("style");
  st.id = "stl-css";
  st.textContent = CSS;
  doc.head.appendChild(st);
}

const cls = (v) => (num(v) < 0 ? " neg" : "");
const nTd = (v, calc = false, show = true) => `<td class="n${calc ? " c" : ""}${cls(v)}">${show ? esc(won(v)) : ""}</td>`;

/** 정산서 한 장 — 표 · KPI · 지급액 계산 · 메모(보기만). */
export function sheetHtml(b, month) {
  const s = (b && b.settlement) || null, e = (b && b.employee) || {};
  const items = cleanItems((b && b.items) || []);
  const rate = bundleRate(b), desk = bundleDesk(b);
  const promoAmount = num((s || {}).promo_amount), card = (s || {}).card_payment || "미결제";
  const w = calcSettlement(items, rate, desk, promoAmount, card);
  const status = (s || {}).status || "none";
  const head = COLS.map(([, t]) => `<th>${t}</th>`).join("");
  let body = "";
  items.forEach((it, r) => {
    const row = w.rows[r];
    body += "<tr>" + COLS.map(([k, , kind]) => {
      if (k === "no") return `<td>${r + 1}</td>`;
      if (kind === "t") return `<td>${esc(it[k])}</td>`;
      if (k in row) return nTd(row[k], true);
      return `<td class="n${cls(it[k])}">${it[k] ? esc(won(it[k])) : ""}</td>`;
    }).join("") + "</tr>";
  });
  if (!items.length) body += `<tr><td colspan="${COLS.length}">입력한 줄이 없습니다.</td></tr>`;
  const at = (k) => COLS.findIndex((c) => c[0] === k);
  const blank = (from, to, calc = false) => Array.from({ length: to - from }, () => `<td${calc ? ' class="c"' : ""}></td>`).join("");
  // P — 프로모션(50% 지급)
  body += `<tr class="lbl"><td>P</td><td class="l" colspan="2">프로모션 (50% 지급)</td>`
    + `<td colspan="3">${esc((s || {}).promo_level || "미달성")}</td>${blank(at("car_price"), at("fee"))}`
    + `<td class="n">${promoAmount ? esc(won(promoAmount)) : ""}</td>${blank(at("supplies"), at("P"))}`
    + nTd(w.promo.P, true) + nTd(w.promo.Q, true) + nTd(w.promo.R, true) + "</tr>";
  // C — 카판결제 여부
  body += `<tr class="lbl"><td>C</td><td class="l" colspan="2">카판결제 여부</td><td colspan="3">${esc(card)}</td>`
    + `${blank(at("car_price"), at("deduction"))}${nTd(w.cardDeduction)}${blank(at("P"), COLS.length, true)}</tr>`;
  const sumOf = (k) => items.reduce((a, x) => a + num(x[k]), 0);
  body += `<tr class="sum"><td colspan="${at("fee")}">합 계</td>${nTd(w.ag)}${nTd(sumOf("supplies"))}`
    + `${nTd(sumOf("payback"))}${nTd(w.sumS)}${nTd(w.sumTax)}${nTd(w.sumQ)}${nTd(w.sumR)}</tr>`;
  const cardTxt = w.cardDeduction ? ` + 카판 ${won(w.cardDeduction)}` : "";
  return `
    <div class="stl-kpis">
      <div class="stl-kpi"><i>차량 대수</i><b>${w.cars}대</b><small>렌트/리스 ${w.rentLease} · 할부/일시불 ${w.installment}</small></div>
      <div class="stl-kpi"><i>수수료 합계 (AG/대리점수당)</i><b>${esc(won(w.ag))}원</b><small>용품지원/페이백 ${esc(won(w.support))}원</small></div>
      <div class="stl-kpi"><i>원지급액 합계 (${esc(pct(rate))})</i><b>${esc(won(w.sumQ))}원</b><small>소득세 3.3% ${esc(won(w.sumTax))}원</small></div>
      <div class="stl-kpi hero"><i>최종 지급액</i><b>${esc(won(w.final))}원</b><small>책상비 · 차비 반영</small></div>
    </div>
    <div class="stl-bar"><h3 class="stl-t">수수료 지급 정산서</h3>
      <span>${esc(e.name || "")} ${esc(e.rank || "")} · 지급률 ${esc(pct(rate))} · ${esc(monthLabel(month))}</span>
      <span class="stl-grow"></span><span class="stl-badge ${esc(status)}">${esc(STATUS_LABEL[status] || status)}</span></div>
    <div class="stl-scroll"><table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>
    <div class="stl-low">
      <div class="stl-box"><h4>지급액 계산</h4><div class="stl-pay">
        <span>원지급액 합계</span><span class="n">${esc(won(w.sumQ))}</span>
        <span>소득세 (3.3%)</span><span class="n">−${esc(won(w.sumTax))}</span>
        <span>최종 합계 (세후)</span><span class="n">${esc(won(w.sumR))}</span>
        <span>책상비</span><span class="n">−${esc(won(w.deskFee))}</span>
        <span>차비/실적이관 ${esc(jsRound(w.itemDeduction).toLocaleString("en-US"))}${esc(cardTxt)} × 50%</span>
        <span class="n${cls(w.sumS)}">${esc(won(0.5 * w.sumS))}</span>
        <span class="fin">최종 지급액</span><span class="n fin">${esc(won(w.final))}원</span></div></div>
      <div class="stl-box"><h4>메모 (미 정산 &amp; 미 지급 대수 등)</h4>
        <div class="stl-memo">${esc((s || {}).memo || "") || '<span style="opacity:.6">메모 없음</span>'}</div></div>
    </div>
    <p class="stl-note">관리자가 확정한 정산서라 보기만 됩니다. 수정이 필요하면 관리자에게 요청하세요.</p>`;
}

const SUM_HEAD = ["이름", "상태", "용품지원<br>대납/페이백", "AG 수수료<br>대리점수당", "예상금액<br>&lt;공제전&gt;",
  "실 지급<br>급여액", "대당 평균<br>수수료", "렌트<br>/ 리스", "할부<br>/ 일시불", "총 대수", "최근 수정"];

function updText(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const p = (x) => String(x).padStart(2, "0");
  return `${p(d.getMonth() + 1)}/${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

/** 관리자 — 달마다 직원별 합계. 줄을 누르면 그 사람 정산서. '최근 수정' 이 오늘이면 노랗게. */
export function summaryHtml(sm, month, now = new Date()) {
  const { rows, totals: t, averages: a } = sm;
  const dash = (v) => (v ? String(v) : "-");
  // 팀마다 머리줄(v1.71.0) — 1팀(관리자 → 팀원) · 2팀 … · 팀 미지정. 팀이 하나도 없으면 머리줄 없이.
  const groups = [...new Set(rows.map((x) => x.team))];
  const heads = !(groups.length === 1 && groups[0] === null);
  let last;
  let body = rows.map((x, i) => {
    let hd = "";
    if (heads && (i === 0 || x.team !== last)) {
      hd = `<tr class="team"><td colspan="11">${esc(teamLabel(x.team))} · ${rows.filter((y) => y.team === x.team).length}명</td></tr>`;
    }
    last = x.team;
    return hd + `<tr class="click${x.role === "admin" ? " boss" : ""}" data-eid="${esc(x.id)}" title="${esc(x.memo ? x.memo + " · " : "")}누르면 정산서">
      <td>${esc(personText(x))}</td><td><span class="stl-badge ${esc(x.status)}">${esc(STATUS_LABEL[x.status] || x.status)}</span></td>
      ${nTd(x.support)}${nTd(x.ag)}${nTd(x.expected)}<td class="n${cls(x.final)}"><b>${esc(won(x.final))}</b></td>${nTd(x.avgPerCar)}
      <td class="n">${dash(x.rentLease)}</td><td class="n">${dash(x.installment)}</td><td class="n">${dash(x.cars)}</td>
      <td class="${isToday(x.updated_at, now) ? "today" : ""}"${isToday(x.updated_at, now) ? ' title="오늘 수정됨"' : ""}>${esc(updText(x.updated_at))}</td></tr>`;
  }).join("");
  if (!rows.length) body = `<tr><td colspan="11">직원이 없습니다.</td></tr>`;
  body += `<tr class="sum"><td>총 금액</td><td></td>${nTd(t.support)}${nTd(t.ag)}${nTd(t.expected)}${nTd(t.final)}`
    + `${nTd(t.avgPerCar)}<td class="n">${t.rentLease}</td><td class="n">${t.installment}</td><td class="n">${t.cars}</td><td></td></tr>`
    + `<tr class="sum"><td>평균 금액</td><td></td>${nTd(a.support)}${nTd(a.ag)}${nTd(a.expected)}${nTd(a.final)}`
    + `<td></td><td></td><td></td><td class="n">${Math.round(a.cars * 10) / 10}</td><td></td></tr>`;
  const sub = rows.filter((x) => x.status === "submitted").length;
  return `
    <div class="stl-kpis">
      <div class="stl-kpi hero"><i>실 지급 급여액 합계</i><b>${esc(won(t.final))}원</b><small>${esc(monthLabel(month))} · 직원 ${rows.length}명</small></div>
      <div class="stl-kpi"><i>AG 수수료 / 대리점수당 합계</i><b>${esc(won(t.ag))}원</b><small>예상금액&lt;공제전&gt; ${esc(won(t.expected))}원</small></div>
      <div class="stl-kpi"><i>총 대수</i><b>${t.cars}대</b><small>렌트/리스 ${t.rentLease} · 할부/일시불 ${t.installment}</small></div>
      <div class="stl-kpi"><i>저장완료</i><b>${sub}명</b><small>${rows.length}명 중</small></div>
    </div>
    <div class="stl-scroll"><table><thead><tr>${SUM_HEAD.map((h) => `<th>${h}</th>`).join("")}</tr></thead>
      <tbody>${body}</tbody></table></div>
    <p class="stl-note">직원 줄을 누르면 그 사람의 정산서가 열립니다. '최근 수정' 이 오늘이면 노랗게 칠합니다.</p>`;
}

// ---- 고치는 정산서(v1.70.0) — 표 칸에 바로 입력 · 자동 저장. 칸 · 계산은 PC 정산서와 같다.
const TEXT_LIST = { db_route: DB_ROUTES, finance: FINANCES, product: PRODUCTS };
const fmtIn = (v) => (num(v) ? jsRound(v).toLocaleString("en-US") : "");

function datalists(uid) {
  return Object.entries(TEXT_LIST).map(([k, arr]) =>
    `<datalist id="${uid}-${k}">${arr.map((x) => `<option value="${esc(x)}"></option>`).join("")}</datalist>`).join("");
}

function editTableHtml(E, uid) {
  const dis = E.locked ? " disabled" : "";
  const cols = COLS.map(([, , , w]) => `<col class="w${w}">`).join("");
  const head = COLS.map(([, t]) => `<th>${t}</th>`).join("");
  let body = "";
  E.items.forEach((it, r) => {
    body += `<tr data-r="${r}"${E.cur === r ? ' class="cur"' : ""}>` + COLS.map(([k, , kind]) => {
      if (k === "no") return `<td>${r + 1}</td>`;
      if (kind === "t") {
        return `<td class="in"><input data-r="${r}" data-f="${k}" value="${esc(it[k])}"${TEXT_LIST[k] ? ` list="${uid}-${k}"` : ""}`
          + ` aria-label="${r + 1}번 ${k}"${dis}></td>`;
      }
      if (["P", "Q", "R"].includes(k)) return `<td class="n c" data-c="${r}-${k}"></td>`;
      return `<td class="in"><input class="n" inputmode="decimal" data-r="${r}" data-f="${k}" value="${esc(fmtIn(it[k]))}"${dis}></td>`;
    }).join("") + "</tr>";
  });
  const at = (k) => COLS.findIndex((c) => c[0] === k);
  const blank = (from, to, calc = false) => Array.from({ length: to - from }, () => `<td${calc ? ' class="c"' : ""}></td>`).join("");
  const lv = PROMO_LEVELS.includes(E.promoLevel) ? PROMO_LEVELS : [...PROMO_LEVELS, E.promoLevel];
  body += `<tr class="lbl"><td>P</td><td class="l" colspan="2">프로모션 (50% 지급)</td>`
    + `<td class="in" colspan="3"><select data-f="promo_level" aria-label="프로모션"${dis}>${lv.map((x) =>
        `<option${x === E.promoLevel ? " selected" : ""}>${esc(x)}</option>`).join("")}</select></td>`
    + `${blank(at("car_price"), at("fee"))}<td class="in"><input class="n" inputmode="decimal" data-f="promo_amount"`
    + ` value="${esc(fmtIn(E.promoAmount))}" aria-label="프로모션 금액"${dis}></td>${blank(at("supplies"), at("P"))}`
    + `<td class="n c" data-c="p-P"></td><td class="n c" data-c="p-Q"></td><td class="n c" data-c="p-R"></td></tr>`;
  body += `<tr class="lbl"><td>C</td><td class="l" colspan="2">카판결제 여부</td>`
    + `<td class="in" colspan="3"><select data-f="card_payment" aria-label="카판결제"${dis}>${Object.keys(CARD_PAYMENT).map((x) =>
        `<option${x === E.card ? " selected" : ""}>${esc(x)}</option>`).join("")}</select></td>`
    + `${blank(at("car_price"), at("deduction"))}<td class="n" data-c="c-S"></td>${blank(at("P"), COLS.length, true)}</tr>`;
  body += `<tr class="sum"><td colspan="${at("fee")}">합 계</td>`
    + ["fee", "supplies", "payback", "deduction", "P", "Q", "R"].map((k) => `<td class="n" data-c="t-${k}"></td>`).join("") + "</tr>";
  return `<div class="stl-scroll stl-edit"><table><colgroup>${cols}</colgroup><thead><tr>${head}</tr></thead>`
    + `<tbody>${body}</tbody></table></div>${datalists(uid)}`;
}

function kpiHtml(w, rate) {
  return `<div class="stl-kpi"><i>차량 대수</i><b>${w.cars}대</b><small>렌트/리스 ${w.rentLease} · 할부/일시불 ${w.installment}</small></div>
    <div class="stl-kpi"><i>수수료 합계 (AG/대리점수당)</i><b>${esc(won(w.ag))}원</b><small>용품지원/페이백 ${esc(won(w.support))}원</small></div>
    <div class="stl-kpi"><i>원지급액 합계 (${esc(pct(rate))})</i><b>${esc(won(w.sumQ))}원</b><small>소득세 3.3% ${esc(won(w.sumTax))}원</small></div>
    <div class="stl-kpi hero"><i>최종 지급액</i><b>${esc(won(w.final))}원</b><small>책상비 · 차비 반영</small></div>`;
}

function payHtml(w) {
  const cardTxt = w.cardDeduction ? ` + 카판 ${won(w.cardDeduction)}` : "";
  return `<span>원지급액 합계</span><span class="n">${esc(won(w.sumQ))}</span>
    <span>소득세 (3.3%)</span><span class="n">−${esc(won(w.sumTax))}</span>
    <span>최종 합계 (세후)</span><span class="n">${esc(won(w.sumR))}</span>
    <span>책상비</span><span class="n">−${esc(won(w.deskFee))}</span>
    <span>차비/실적이관 ${esc(jsRound(w.itemDeduction).toLocaleString("en-US"))}${esc(cardTxt)} × 50%</span>
    <span class="n${cls(w.sumS)}">${esc(won(0.5 * w.sumS))}</span>
    <span class="fin">최종 지급액</span><span class="n fin">${esc(won(w.final))}원</span>`;
}

let _uid = 0;

/**
 * 직원 정산 화면을 el 에 붙인다(보고 고치기 · 자동 저장 · [저장] · 자동 새로고침).
 *   getToken()  구글 접근 토큰(문자열) | null(로그인 전)
 *   signIn()    (있으면) 로그인 단추
 *   pollMs      자동 새로고침 간격(0 이면 끈다) — 화면이 보이는 동안만 서버를 다시 본다
 * 돌려주는 것: {refresh(), flush(keepalive), peek(), tick()} — 계정이 바뀌면 refresh, 화면을 떠날 때 flush,
 *   peek 은 조용한 새로고침(바뀐 것만 다시 그린다), tick 은 자동 새로고침 한 번.
 */
export const POLL_MS = 10000;          // 화면을 보고 있을 때(PC settle_view.POLL_MS 와 같다)
export const POLL_BACK = 6;            // 다른 창을 쓰는 중이면 이만큼에 한 번(1분)
export const IDLE_MS = 30 * 60000;     // 화면을 이만큼 안 만졌으면 쉰다(만지면 바로 다시 본다)
const REFRESH_GAP = 2000;              // 방금 물었으면 또 묻지 않는다
const hhmm = (t) => `${String(t.getHours()).padStart(2, "0")}:${String(t.getMinutes()).padStart(2, "0")}`;

export function mount(el, { getToken, signIn = null, api = null, now = () => new Date(), autosaveMs = AUTOSAVE_MS,
                            pollMs = POLL_MS } = {}) {
  const doc = el.ownerDocument || document;
  addCss(doc);
  el.classList.add("stl");
  const uid = `stl${++_uid}`;
  const c = api || client(getToken);
  const st = { month: thisMonth(now()), view: "", eid: null, sm: null, busy: false, err: "", need: false, data: null,
               seq: 0, live: "", news: "" };
  let E = null;                      // 고치는 정산서 {eid, month, items, promoLevel, ...}
  let queue = Promise.resolve();     // 저장 · 읽기는 한 줄로(보낸 차례대로)
  let timer = 0;
  const later = (fn) => { queue = queue.then(fn, fn); return queue; };

  function bar() {
    const admin = c.isAdmin;
    const emps = (st.sm && st.sm.rows) || [];
    return `<div class="stl-bar">
      <button type="button" class="stl-b" data-k="prev" aria-label="이전 달">◀</button>
      <span class="stl-month">${esc(monthLabel(st.month))}</span>
      <button type="button" class="stl-b" data-k="next" aria-label="다음 달">▶</button>
      <button type="button" class="stl-b" data-k="now"${st.month === thisMonth(now()) ? " disabled" : ""}>이번 달</button>
      <span class="stl-grow"></span>
      ${admin ? `<button type="button" class="stl-b" data-k="sum" aria-pressed="${st.view === "sum"}">정산 현황</button>
        <select data-k="emp" aria-label="직원"><option value="">직원 정산서…</option>${emps.map((x) =>
          `<option value="${esc(x.id)}"${st.view === "sheet" && x.id === st.eid ? " selected" : ""}>${x.team ? esc(`[${teamLabel(x.team)}] `) : ""}${esc(personText(x))}</option>`).join("")}</select>` : ""}
      <span class="stl-live" data-c="live" title="화면이 떠 있는 동안 저절로 새로고침합니다 — 직원이 [저장] 을 누르면 바로 보입니다.">${esc(st.live)}</span>
      <button type="button" class="stl-b" data-k="reload"${st.busy ? " disabled" : ""}>${st.busy ? "불러오는 중…" : "다시 불러오기"}</button></div>`;
  }

  // ---------------------------------------------------------------- 고치는 정산서
  function startEdit(b) {
    const s = (b && b.settlement) || {}, e = (b && b.employee) || {};
    const status = s.status || "none";
    E = { eid: e.id || st.eid || (c.me || {}).id, month: st.month, emp: e, items: editItems(b.items || []),
          promoLevel: s.promo_level || "미달성", promoAmount: num(s.promo_amount),
          card: s.card_payment in CARD_PAYMENT ? s.card_payment : "미결제", memo: s.memo || "",
          rate: bundleRate(b), desk: bundleDesk(b), status, locked: status === "confirmed" && !c.isAdmin,
          dirty: false, rev: 0, deleted: [], cur: -1, msg: "", tone: "", saving: 0,
          parts: {},                 // 고친 부분 → 그때의 rev(저장되면 지운다)
          want: null,                // [저장] 으로 올리려던 상태 — 못 보냈으면 다시 보낼 때도 이 상태로
          base: { ...((b && b.marks) || {}) },   // 부분 → 고치기 전에 본 서버 표(saveChecked)
          sent: {},                  // 답을 못 받은 저장의 내용
          clash: null,               // 같은 곳을 다른 데서 먼저 고쳤다 {parts, theirs} — 고를 때까지 자동 저장을 멈춘다
          failed: false,             // 마지막 저장을 못 했다(넘어가기 전에 알린다)
          note: "",                  // '저장 중…' 옆에도 보일 글(줄을 지웠습니다 — 되살리기)
          tok: 0,                    // 저장을 보낼 때마다 +1 — 그 전에 물어 둔 답(자동 새로고침)은 버린다
          seen: JSON.stringify(stamp(b)) };
  }
  /** 내 정산서인가 — 직원은 늘 내 것, 관리자는 자기 정산서를 열었을 때만(PC is_mine). */
  const isMine = () => !c.isAdmin || (!!E && !!(c.me || {}).id && E.eid === c.me.id);

  function sheetEditHtml() {
    const dis = E.locked ? " disabled" : "";
    const rates = RATES.includes(E.rate) ? RATES : [...RATES, E.rate];
    const mine = isMine();
    const notice = mine && E.status === "submitted"
      ? '<p class="stl-notice">저장한 정산서입니다. 더 고쳐도 자동으로 저장되어 관리자 화면에 바로 반영됩니다.</p>'
      : mine && E.status === "draft"
        ? "<p class=\"stl-notice\">작성 중인 정산서입니다. 다 쓰면 아래 [저장] 을 눌러 주세요 — '저장완료' 로 바뀌어 관리자 화면에 올라갑니다.</p>"
        : "";
    return `${notice}<div class="stl-clash" data-c="clash" hidden><p></p>
      <button type="button" class="stl-b" data-k="theirs">다른 곳 내용 불러오기</button>
      <button type="button" class="stl-b pri" data-k="mine">내 내용으로 저장</button></div>
    <div class="stl-kpis" data-c="kpi"></div>
    <div class="stl-bar"><h3 class="stl-t">수수료 지급 정산서</h3>
      <span>${esc(E.emp.name || "")} ${esc(E.emp.rank || "")} · ${esc(monthLabel(E.month))}</span>
      <span class="stl-grow"></span><span class="stl-badge ${esc(E.status)}" data-c="badge">${esc(STATUS_LABEL[E.status] || E.status)}</span></div>
    ${editTableHtml(E, uid)}
    <div class="stl-rows">
      <button type="button" class="stl-b" data-k="add1"${dis}>+ 행 추가</button>
      <button type="button" class="stl-b" data-k="add5"${dis}>+ 5행 추가</button>
      <button type="button" class="stl-b" data-k="del"${dis}>고른 행 삭제</button>
      <button type="button" class="stl-b" data-k="undo"${E.deleted.length && !E.locked ? "" : " disabled"}>↶ 삭제 되돌리기</button>
      <span class="stl-hint">차량 건은 '상품' 을 꼭 입력(대수 집계 기준). 대리점수당 · 기본급 · 페이백 일괄은 상품을 비워 두세요.
        공제는 −(마이너스)로.</span></div>
    <div class="stl-low">
      <div class="stl-box"><h4>기타 / 메모</h4><div class="stl-etc">
        <span>지급률${c.isAdmin ? " (관리자)" : ""}</span>
        <select data-f="rate"${c.isAdmin && !E.locked ? "" : " disabled"}>${rates.map((r) =>
          `<option value="${r}"${r === E.rate ? " selected" : ""}>${esc(pct(r))}</option>`).join("")}</select>
        <span>책상비${c.isAdmin ? " (관리자)" : ""}</span>
        <input data-f="desk" inputmode="decimal" value="${esc(fmtIn(E.desk) || "0")}"${c.isAdmin && !E.locked ? "" : " disabled"}>
      </div>
      <p class="stl-hint" style="margin:8px 0 4px">메모 (미 정산 &amp; 미 지급 대수 등)</p>
      <textarea data-f="memo" placeholder="예) 미 정산 &amp; 미 지급 : 10대"${dis}>${esc(E.memo)}</textarea></div>
      <div class="stl-box"><h4>지급액 계산</h4><div class="stl-pay" data-c="pay"></div></div>
    </div>
    <div class="stl-foot"><span data-c="state"></span><span class="stl-grow"></span>
      ${c.isAdmin && E.status === "confirmed" ? '<button type="button" class="stl-b" data-k="unconfirm">확정 해제</button>' : ""}
      ${!E.locked ? '<button type="button" class="stl-b pri save" data-k="save" title="지금 바로 저장합니다 — 관리자 화면에 바로 보입니다">저장</button>' : ""}</div>`;
  }

  const q = (sel) => el.querySelector(sel);
  function setCell(key, v, show = true) {
    const td = q(`[data-c="${key}"]`);
    if (!td) return;
    td.textContent = show ? won(v) : "";
    td.classList.toggle("neg", num(v) < 0);
  }

  function recalc() {
    if (!E || !el.isConnected) return;
    const w = calcSettlement(E.items, E.rate, E.desk, E.promoAmount, E.card);
    E.items.forEach((_it, r) => { for (const k of ["P", "Q", "R"]) setCell(`${r}-${k}`, w.rows[r][k]); });
    for (const k of ["P", "Q", "R"]) setCell(`p-${k}`, w.promo[k]);
    setCell("c-S", w.cardDeduction);
    const sumOf = (k) => E.items.reduce((a, x) => a + num(x[k]), 0);
    setCell("t-fee", w.ag); setCell("t-supplies", sumOf("supplies")); setCell("t-payback", sumOf("payback"));
    setCell("t-deduction", w.sumS); setCell("t-P", w.sumTax); setCell("t-Q", w.sumQ); setCell("t-R", w.sumR);
    const k = q('[data-c="kpi"]'); if (k) k.innerHTML = kpiHtml(w, E.rate);
    const p = q('[data-c="pay"]'); if (p) p.innerHTML = payHtml(w);
    paintState();
  }

  function paintState() {
    const box = q('[data-c="state"]');
    if (!box || !E) return;
    const cl = q('[data-c="clash"]');
    if (cl) {
      cl.hidden = !E.clash;
      if (E.clash) {
        cl.querySelector("p").textContent = "그 사이 다른 곳(다른 PC · 폰)에서 같은 곳을 고쳤습니다 — 다른 곳: "
          + `${diffText(screen(), E.clash.theirs, E.clash.parts) || "정산서"}. 아직 저장하지 않았습니다. 어느 쪽을 남길지 골라 주세요.`;
      }
    }
    const note = E.note ? ` <span class="stl-hint">${esc(E.note)}</span>` : "";
    // 저장을 못 했다는 글은 고친 것이 남아 있어도 보인다(예전엔 '저장 중…' 에 가려 실패한 줄을 몰랐다 — v1.79.0)
    if (E.msg && E.tone === "bad") box.innerHTML = `<span class="stl-err">${esc(E.msg)}</span>`;
    else if (E.clash) box.innerHTML = '<span class="stl-err">저장하지 않았습니다 — 위에서 어느 쪽을 남길지 골라 주세요.</span>';
    else if (E.dirty) box.innerHTML = `<span class="stl-dirty">● 저장 중…</span>${note}`;
    else box.innerHTML = (E.msg ? `<span class="${E.tone === "bad" ? "stl-err" : "stl-ok"}">${esc(E.msg)}</span>` : "") + note;
    const b = q('[data-c="badge"]');
    if (b) { b.className = `stl-badge ${E.status}`; b.textContent = STATUS_LABEL[E.status] || E.status; }
  }

  /** 고쳤다 — part 는 고친 부분(PARTS 가운데 하나 · 모르면 전부). 잠깐 뒤 저절로 저장한다. */
  function markDirty(part = "") {
    E.dirty = true; E.rev++; E.msg = ""; E.note = "";
    for (const p of part ? [part] : PARTS) E.parts[p] = E.rev;
    touch();
    clearTimeout(timer);
    if (!E.clash) timer = setTimeout(() => save(), autosaveMs);      // 겹친 곳을 고를 때까지는 저장하지 않는다
    recalc();
  }
  const hasParts = (ed) => Object.keys(ed.parts).length > 0;

  /** 지금 저장을 보낸다(자동 저장 · [저장] · 넘어가기 · 닫기). status 를 주면 그 상태로. 고친 부분만 보낸다. */
  function save(status = null, { keepalive = false, done = "" } = {}) {
    clearTimeout(timer);
    if (!E || E.locked) return queue;
    if (status) E.want = status;              // 못 보내면 다시 보낼 때도 이 상태로
    if (!E.dirty && !E.want) return queue;
    if (E.clash) { E.dirty = true; paintState(); return queue; }        // 먼저 골라야 한다 — 덮어쓰지 않는다
    const ed = E;
    let st2 = status || ed.want;
    if (!st2 && ed.status === "none") st2 = "draft";
    const data = payload(ed.items, ed.promoLevel, ed.promoAmount, ed.card, ed.memo,
      { status: st2, rate: c.isAdmin ? ed.rate : null, deskFee: c.isAdmin ? ed.desk : null,
        parts: Object.keys(ed.parts) });
    const rev = ed.rev, was = ed.status;
    ed.saving++;
    ed.tok++;
    if (!status) ed.dirty = !keepalive;       // 닫는 중에 보낸 것은 다시 보내지 않는다
    const said = done || "자동 저장됨";
    return later(() => saveChecked(c, ed.eid, ed.month, data, ed.base, ed.sent, { keepalive }).then((b) => {
      ed.saving--;
      ed.failed = false;
      const sv = (b && b.settlement) || {};
      if (sv.status) ed.status = sv.status; else if (st2) ed.status = st2;
      if (st2 && ed.want === st2) ed.want = null;
      ed.locked = ed.status === "confirmed" && !c.isAdmin;
      for (const p of Object.keys(ed.parts)) if (ed.parts[p] <= rev) delete ed.parts[p];   // 보낸 부분은 저장됐다
      if (rev === ed.rev) ed.dirty = false;
      if (ed !== E) return;
      // 서버가 돌려준 정산서와 화면을 견준다 — 내가 안 고친 부분을 다른 곳에서 고쳤으면 받아 온다
      const more = !ed.saving && sv.status && sync(b) ? " · 다른 곳에서 고친 내용도 불러왔습니다" : "";
      E.msg = `${said}${more} (${hhmm(now())})`;
      E.tone = "";
      // 상태가 바뀌면 안내 · 단추가 달라진다 — 다만 입력칸을 쓰는 중(자동 저장)이면 칸이 날아가지 않게 글만 바꾼다
      if (!more && (E.status !== was || E.locked) && (status || !handsOn())) rebuild(); else paintState();
    }, (e) => {
      ed.saving--;
      ed.failed = true;
      if (e && e.code === "conflict" && e.theirs) {              // 같은 곳을 다른 데서 먼저 고쳤다 — 고를 때까지 멈춘다
        ed.dirty = true; ed.msg = ""; ed.tone = "";
        ed.clash = { parts: e.parts, theirs: e.theirs };
        if (ed === E) { clearTimeout(timer); paintState(); }
        return;
      }
      // 확정된 정산서 · 권한 없음은 다시 보내도 같다 — 다시 보내지 않는다
      const fatal = ["locked", "forbidden", "not_found", "no_access"].includes(e && e.code);
      if (fatal) ed.want = null; else ed.dirty = true;
      ed.msg = `저장하지 못했습니다${fatal ? "." : " — 잠시 뒤 다시 합니다."} (${(e && e.message) || e})`;
      ed.tone = "bad";
      if (ed === E) {
        paintState();
        clearTimeout(timer);
        if (!fatal) timer = setTimeout(() => save(), 15000);
      }
    }));
  }

  /** [저장](v1.79.0 · 예전 [제출하기] 자리) — 지금 바로 저장한다. 내 정산서면 '저장완료' 로 올린다(관리자 현황이
   *  저절로 새로고침돼 바로 보인다). 관리자가 다른 직원 것을 고칠 때는 상태는 그대로 두고 고친 것만 저장한다. */
  function commit() {
    if (!E || E.locked) return queue;
    if (isMine()) return save("submitted", { done: "저장했습니다 — 관리자 화면에 바로 보입니다" });
    if (E.dirty || hasParts(E)) return save(null, { done: "저장했습니다" });
    E.msg = `바뀐 것이 없습니다 — 이미 저장되어 있습니다. (${hhmm(now())})`; E.tone = "";
    paintState();
    return queue;
  }

  /** [내 내용으로 저장] — 본 것 위에 내 것을 쓴다(그새 또 바뀌었으면 다시 묻는다). */
  function keepMine() {
    const cl = E && E.clash;
    if (!cl) return queue;
    for (const p of cl.parts) E.base[p] = (cl.theirs.marks || {})[p];
    E.clash = null; E.dirty = true;
    paintState();
    return save(null, { done: "내 내용으로 저장했습니다" });
  }
  /** [다른 곳 내용 불러오기] — 겹친 곳은 서버 것으로, 겹치지 않은 내 고침은 그대로 두고 저장한다. */
  function takeTheirs() {
    const cl = E && E.clash;
    if (!cl) return queue;
    const rest = Object.keys(E.parts).filter((p) => !cl.parts.includes(p)), want = E.want, n = E.items.length;
    const b = overlay(cl.theirs, screen(), rest);
    st.data = b;
    startEdit(b);
    while (E.items.length < n) E.items.push(blankItem());
    for (const p of rest) { E.dirty = true; E.parts[p] = ++E.rev; }
    E.want = want;
    E.msg = "다른 곳 내용을 불러왔습니다"; E.tone = "";
    rebuild();
    return E.dirty || E.want ? save(null, { done: "다른 곳 내용을 불러왔습니다 · 저장됨" }) : queue;
  }

  /** 다른 달 · 직원 · 화면으로 넘어가도 되나 — 고친 것을 저장하고, 못 했으면 묻는다(v1.84.0 — 예전엔 마지막에 고친
   *  것이 조용히 사라졌다). 그만두면 false. */
  let leaving = false;
  async function leave() {
    if (!E || E.locked || !(E.dirty || E.want)) return true;
    if (leaving) return false;
    leaving = true;
    const ed = E;
    try {
      for (let i = 0; i < 3 && (ed.dirty || ed.want) && !ed.clash; i++) { await flush(); if (ed.failed) break; }
      if (ed !== E || !(ed.dirty || ed.want)) return true;
      if (ed.clash) {
        paintState();
        const box = q('[data-c="clash"]');
        if (box && box.scrollIntoView) box.scrollIntoView({ block: "center" });
        return false;
      }
      if (!confirm(`정산서를 저장하지 못했습니다.\n${ed.msg}\n\n저장하지 않고 넘어갈까요?`)) return false;
      ed.dirty = false; ed.want = null; ed.parts = {};
      clearTimeout(timer);
      return true;
    } finally { leaving = false; }
  }
  /** 고친 것이 남았으면 저장을 보낸다(화면을 닫을 때 · 앱이 다른 메뉴로 갈 때). */
  function flush(keepalive = false) {
    if (E && (E.dirty || E.want) && !E.locked) return save(null, { keepalive });
    return queue;
  }

  // ---------------------------------------------------------------- 자동 새로고침(v1.79.0)
  /** 입력칸을 쓰는 중인가 — 이럴 때는 화면을 바꾸지 않는다(다음에). */
  function handsOn() {
    const a = doc.activeElement;
    return !!(a && a !== el && el.contains(a) && /^(INPUT|SELECT|TEXTAREA)$/.test(a.tagName));
  }
  /** 지금 화면의 내용을 서버 묶음 꼴로(shape 로 견주려고). */
  const screen = () => ({ employee: E.emp, items: E.items,
    settlement: { status: E.status, rate: E.rate, desk_fee: E.desk, promo_level: E.promoLevel,
                  promo_amount: E.promoAmount, card_payment: E.card, memo: E.memo } });
  /** 서버가 준 정산서 b 에 화면을 맞춘다 → 화면을 바꿨으면 true. 화면에 고친 것이 남았거나(곧 보낸다) 입력칸을
   *  쓰는 중이면 그대로 두고 다음에 본다. 내용이 같으면(내가 방금 저장한 것) 표만 새로 적는다. */
  function sync(b) {
    if (!E || !b) return false;
    const key = JSON.stringify(stamp(b));
    if (key === E.seen) return false;
    if (E.dirty || hasParts(E) || E.want || handsOn()) return false;   // 보낼 것이 남았다 — 그것부터
    if (JSON.stringify(shape(b)) === JSON.stringify(shape(screen()))) {
      E.seen = key; st.data = b; E.base = { ...(b.marks || {}) };
      return false;
    }
    const keep = E.items.length, cur = E.cur;        // 늘려 둔 줄 수 · 고른 줄은 그대로
    st.data = b;
    startEdit(b);
    while (E.items.length < keep) E.items.push(blankItem());
    E.cur = cur < E.items.length ? cur : -1;
    rebuild();
    return true;
  }
  /** 앞서 그린 현황과 견줘 정산서가 바뀐 직원 이름들. */
  function changedNames(old, bundles) {
    const by = new Map((old || []).map((b) => [((b || {}).employee || {}).id, b]));
    const out = [];
    for (const b of bundles) {
      const e = (b || {}).employee || {}, o = by.get(e.id);
      if (o && (JSON.stringify(o.settlement) !== JSON.stringify(b.settlement)
                || JSON.stringify(o.items) !== JSON.stringify(b.items))) out.push(personText(e));
    }
    return out;
  }
  let asking = false, asked = 0, ticks = 0, moved = Date.now();
  function setLive(text) {
    st.live = text;
    const box = q('[data-c="live"]');
    if (box) box.textContent = text;
  }
  /** 조용한 새로고침 — 서버에 바뀐 것이 있나 보고, 있을 때만 다시 그린다(보던 자리 그대로). */
  async function peek(force = false) {
    if (asking || st.busy || st.err || !c.me || !st.data || !shown()) return false;
    if (!force && Date.now() - asked < REFRESH_GAP) return false;
    const my = st.seq, m = st.month, view = st.view;
    const stale = () => my !== st.seq || m !== st.month || view !== st.view;
    const stampLive = () => { const t = now(); setLive(`자동 새로고침 · ${hhmm(t)}:${String(t.getSeconds()).padStart(2, "0")}`); };
    try {
      if (view === "sum") {
        asking = true; asked = Date.now();
        await queue;
        const bundles = await c.adminMonth(m);
        if (stale()) return false;
        stampLive();
        if (JSON.stringify(bundles) === JSON.stringify(st.data)) return false;
        const names = changedNames(st.data, bundles);
        st.sm = summarize(bundles); st.data = bundles;
        st.news = names.length ? `방금 바뀜 — ${names.join(", ")} (${hhmm(now())})` : "";
        rebuild();
        return true;
      }
      if (view === "sheet" && E) {
        // 화면에 고친 것이 남았으면 그것을 보내는 게 먼저다(묻지도 않는다)
        if (E.dirty || E.saving || hasParts(E) || E.want || handsOn()) return false;
        const ed = E, tok = ed.tok;
        asking = true; asked = Date.now();
        await queue;
        const b = await c.get(ed.eid, ed.month);
        if (stale() || ed !== E || tok !== ed.tok) return false;
        stampLive();
        if (!sync(b)) return false;
        E.msg = `다른 곳에서 고친 내용을 불러왔습니다 (${hhmm(now())})`; E.tone = "";
        paintState();
        return true;
      }
    } catch (e) {
      setLive("자동 새로고침 — 서버에 닿지 못했습니다");      // 조용히 — 보던 화면은 그대로 · 다음에 다시
    } finally { asking = false; }
    return false;
  }
  /** 화면이 실제로 보이나(다른 메뉴로 가 숨겨 두었거나 떼어 냈으면 묻지 않는다). */
  const shown = () => el.isConnected && doc.visibilityState !== "hidden" && el.getClientRects().length > 0;
  function tick() {
    if (!shown()) return false;
    if (Date.now() - moved > IDLE_MS) return false;         // 오래 안 만졌다 — 쉰다(만지면 바로 다시 본다)
    ticks++;
    const front = typeof doc.hasFocus !== "function" || doc.hasFocus();
    if (!front && ticks % POLL_BACK) return false;          // 다른 창을 쓰는 중이면 드문드문
    peek();
    return true;
  }
  function touch() {
    const idle = Date.now() - moved > IDLE_MS;
    moved = Date.now();
    if (idle) peek();
  }

  function onInput(ev) {
    const t = ev.target;
    const f = t && t.dataset && t.dataset.f;
    if (!f || !E || E.locked) return;
    if (t.dataset.r != null) {
      const r = +t.dataset.r, it = E.items[r];
      if (!it) return;
      it[f] = TEXT_FIELDS.includes(f) ? t.value : parseNum(t.value);
    } else if (f === "promo_amount") E.promoAmount = parseNum(t.value);
    else if (f === "promo_level") E.promoLevel = t.value;
    else if (f === "card_payment") E.card = t.value;
    else if (f === "memo") E.memo = t.value;
    else if (f === "rate" && c.isAdmin) E.rate = Number(t.value);
    else if (f === "desk" && c.isAdmin) E.desk = parseNum(t.value);
    else return;
    markDirty(t.dataset.r != null ? "items" : f === "desk" ? "desk_fee" : f);   // 고친 부분만 보낸다
  }
  function onChange(ev) {                 // 숫자 칸 — 칸을 떠나면 쉼표를 넣어 보인다
    const t = ev.target;
    if (t && t.classList && t.classList.contains("n") && t.tagName === "INPUT") t.value = fmtIn(parseNum(t.value));
    else if (t && t.dataset && t.dataset.f === "desk") t.value = fmtIn(parseNum(t.value)) || "0";
  }
  function onFocus(ev) {
    const tr = ev.target && ev.target.closest && ev.target.closest("tr[data-r]");
    if (!tr || !E) return;
    E.cur = +tr.dataset.r;
    for (const x of el.querySelectorAll("tr.cur")) x.classList.remove("cur");
    tr.classList.add("cur");
  }
  function onKey(ev) {                    // Enter — 아래 칸 · 마지막 줄이면 한 줄 더(PC 와 같다)
    const t = ev.target;
    if (ev.key !== "Enter" || !t || t.dataset.r == null || ev.isComposing) return;
    ev.preventDefault();
    const r = +t.dataset.r + (ev.shiftKey ? -1 : 1), f = t.dataset.f;
    if (r >= E.items.length && !ev.shiftKey) { addRows(1); }
    const nx = q(`input[data-r="${r}"][data-f="${f}"]`);
    if (nx) nx.focus();
  }
  el.addEventListener("input", onInput);
  el.addEventListener("change", onChange);
  el.addEventListener("focusin", onFocus);
  el.addEventListener("keydown", onKey);

  function rebuild() {                    // 줄 수가 바뀔 때만 표를 새로 그린다(입력 중인 칸이 날아가지 않게)
    const y = window.scrollY;
    paint();
    window.scrollTo(0, y);
  }
  function addRows(k) {
    if (!E || E.locked) return;
    for (let i = 0; i < k; i++) E.items.push(blankItem());
    rebuild();                              // 빈 줄만 늘린 것은 저장할 것이 아니다(v1.79.0)
  }
  function delRow() {
    if (!E || E.locked) return;
    const r = E.cur;
    if (!(r >= 0 && r < E.items.length)) { E.msg = "지울 행의 칸을 먼저 눌러 주세요."; E.tone = "bad"; paintState(); return; }
    const row = E.items.splice(r, 1)[0];
    let pad = 0;
    while (E.items.length < MIN_ROWS) { E.items.push(blankItem()); pad++; }
    E.deleted.push([r, row, pad]);
    E.cur = -1;
    if (!isBlank(row)) markDirty("items");  // 빈 줄을 지운 것은 저장할 것이 아니다
    rebuild();
    E.note = `${r + 1}번 행을 지웠습니다 — [↶ 삭제 되돌리기] 로 되살릴 수 있습니다.`; E.msg = ""; E.tone = ""; paintState();
  }
  function undo() {
    if (!E || E.locked || !E.deleted.length) return;
    const [r, row, pad] = E.deleted.pop();
    for (let i = 0; i < pad; i++) if (E.items.length && isBlank(E.items[E.items.length - 1])) E.items.pop();
    E.items.splice(Math.min(r, E.items.length), 0, row);
    E.cur = r;
    E.note = "";
    if (!isBlank(row)) markDirty("items");
    rebuild();
  }

  // ---------------------------------------------------------------- 그리기 · 불러오기
  function paint() {
    let main = "";
    if (st.err) {
      main = `<p class="stl-msg bad">${esc(st.err)}</p>`
        + (st.need && signIn ? '<p class="stl-msg"><button type="button" class="stl-b" data-k="signin">구글 로그인</button></p>' : "");
    } else if (!st.data) main = '<p class="stl-msg">불러오는 중…</p>';
    else if (st.view === "sum") main = (st.news ? `<p class="stl-news">${esc(st.news)}</p>` : "") + summaryHtml(st.sm, st.month, now());
    else if (E && E.locked) main = sheetHtml(st.data, st.month);
    else if (E) main = sheetEditHtml();
    el.innerHTML = (c.me ? bar() : "") + main;
    for (const b of el.querySelectorAll("button[data-k]")) b.onclick = () => act(b.dataset.k);
    const sel = el.querySelector("select[data-k=emp]");
    if (sel) sel.onchange = () => { if (sel.value) open("sheet", sel.value); };
    for (const tr of el.querySelectorAll("tr[data-eid]")) tr.onclick = () => open("sheet", tr.dataset.eid);
    if (E && st.view === "sheet" && !E.locked) recalc();
  }

  function act(k) {
    if (k === "prev") go(shiftMonth(st.month, -1));
    else if (k === "next") go(shiftMonth(st.month, 1));
    else if (k === "now") go(thisMonth(now()));
    else if (k === "sum") open("sum", null);
    else if (k === "reload") leave().then((yes) => { if (yes) load(); });
    else if (k === "mine") keepMine();
    else if (k === "theirs") takeTheirs();
    else if (k === "signin" && signIn) signIn();
    else if (k === "add1") addRows(1);
    else if (k === "add5") addRows(5);
    else if (k === "del") delRow();
    else if (k === "undo") undo();
    else if (k === "save") commit();
    else if (k === "unconfirm") save("submitted", { done: "확정을 해제했습니다" });
  }

  async function go(m) { if (await leave()) { st.month = m; load(); } }
  async function open(view, eid) { if (await leave()) { st.view = view; st.eid = eid; load(); } else paint(); }

  async function load() {
    const my = ++st.seq;
    clearTimeout(timer);
    st.busy = true; st.err = ""; st.need = false; st.news = "";
    paint();
    try {
      await queue;                                       // 보낸 저장이 끝난 뒤에 읽는다(방금 고친 것이 보이게)
      if (!c.me) await c.login();
      if (!st.view) st.view = c.isAdmin ? "sum" : "sheet";
      let b = null;
      if (c.isAdmin) {
        const bundles = await c.adminMonth(st.month);        // 관리자는 직원 목록도 여기서(고르기 칸)
        if (my !== st.seq) return;
        st.sm = summarize(bundles);
        if (st.view === "sum") st.data = bundles;
        else b = await c.get(st.eid, st.month);
      } else {
        b = await c.get((c.me || {}).id, st.month);
      }
      if (my !== st.seq) return;
      if (b) { st.data = b; startEdit(b); } else E = null;
    } catch (e) {
      if (my !== st.seq) return;
      st.err = e.message || String(e);
      st.need = e.code === "signin" || e.code === "auth";
      st.data = null; E = null;
    } finally {
      if (my === st.seq) { st.busy = false; paint(); }
    }
  }

  // 화면을 닫거나 다른 앱으로 가면 고친 것을 끝까지 보낸다(keepalive)
  const bye = () => { flush(true); };
  // 화면으로 돌아오면(다른 앱 · 다른 탭에서) 바로 최신으로 — 떠 있는 동안은 pollMs 마다
  const back = () => { moved = Date.now(); peek(); };
  const vis = () => { if (doc.visibilityState === "hidden") flush(true); else back(); };
  const ACTS = ["pointerdown", "keydown", "touchstart", "wheel"];
  addEventListener("pagehide", bye);
  addEventListener("focus", back);
  doc.addEventListener("visibilitychange", vis);
  for (const k of ACTS) doc.addEventListener(k, touch, { passive: true, capture: true });
  const poll = pollMs > 0 ? setInterval(tick, pollMs) : 0;

  load();
  return {
    refresh() { flush(); c.reset(); st.view = ""; st.sm = null; st.data = null; E = null; load(); },
    flush,
    peek,
    tick,
    detach() {
      flush(true);
      clearInterval(poll);
      removeEventListener("pagehide", bye);
      removeEventListener("focus", back);
      doc.removeEventListener("visibilitychange", vis);
      for (const k of ACTS) doc.removeEventListener(k, touch, { capture: true });
    },
    get state() { return st; },
    get editor() { return E; },
  };
}
