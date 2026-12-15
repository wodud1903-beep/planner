// 직원 정산 조회(v1.69.1) — PC 일정관리기 · 업무자료검색의 [직원 정산] 을 웹에서 **보기만** 한다.
// 일정관리기 웹(jyplanner)과 업무자료검색 웹(kbsearch)이 **같은 파일**을 쓴다
// (kbsearch/web/public/settle.js 는 이 파일의 사본이다 — 고치면 둘 다. 검사가 같은지 본다).
//
// 지점장(v1.69.1): "kbsearch와 jyplanner 홈페이지에서도 모두 정산내역 조회가 가능하도록 만들어줘."
//   · 로그인: 웹의 구글 토큰을 정산 서버(Supabase 함수 settle)에 보낸다 → 서버가 구글에 직접 물어 이메일을 정하고,
//     지점장이 이어 둔 직원이면 정산 세션(12시간)을 준다. 아니면 no_access — 메뉴를 숨긴다(PC 와 같다).
//   · 그 뒤는 PC 와 같은 st_* 함수(rpc)를 **읽기만** 부른다(st_get_settlement · st_admin_month).
//     이 모듈에는 저장하는 함수가 없다 — 고치는 것은 PC 정산 창에서.
//   · 계산식은 PC settle.py(= 홈페이지 calc.ts)를 한 줄씩 옮겼다(검사가 PC 와 같은 값을 내는지 본다).
//   · 직원은 내 정산서, 관리자는 정산 현황(직원별 합계) + 직원을 눌러 그 사람 정산서.

export const SB_URL = "https://tviswxsnhmsgwbujrlbk.supabase.co";
export const LOGIN_URL = SB_URL + "/functions/v1/settle";
export const RPC_URL = SB_URL + "/rest/v1/rpc/";
export const KEY = "sb_publishable_RYwAEsQlsiGhAgy_rAnOOA_4e6K24un";   // 공개용 열쇠(PC settle.KEY 와 같다)

// ------------------------------------------------------------------ 계산(PC settle.py 그대로)
export const CARD_PAYMENT = { "미결제": 0, "1개월": -66000, "3개월": -198000, "6개월": -396000, "1년": -792000 };
export const STATUS_LABEL = { none: "미작성", draft: "작성중", submitted: "제출완료", confirmed: "확정" };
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
  const rows = (bundles || []).map((b) => {
    const s = b.settlement, e = b.employee || {};
    const c = calcSettlement(b.items || [], s && s.rate != null ? num(s.rate) : num(e.rate),
                             s ? num(s.desk_fee) : 0, num((s || {}).promo_amount), (s || {}).card_payment || "미결제");
    return { id: e.id, name: e.name || "", rank: e.rank || "", status: (s || {}).status || "none",
             updated_at: (s || {}).updated_at || null, support: c.support, ag: c.ag, expected: c.expected,
             final: s ? c.final : 0, avgPerCar: c.avgPerCar, rentLease: c.rentLease, installment: c.installment,
             cars: c.cars, dealFee: c.dealFee, memo: (s || {}).memo || "" };
  });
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

// ------------------------------------------------------------------ 서버(읽기만)
export const ERRORS = {
  no_access: "직원 정산 권한이 없는 계정입니다. 지점장에게 권한을 요청해 주세요.",
  unauthorized: "정산 로그인이 끝났습니다. 다시 열어 주세요.",
  forbidden: "이 작업을 할 권한이 없습니다.",
  not_found: "직원을 찾지 못했습니다.",
  auth: "구글 로그인을 확인하지 못했습니다. 다시 로그인해 주세요.",
  signin: "구글 로그인 후 볼 수 있습니다.",
  net: "서버에 닿지 못했습니다 — 인터넷 연결을 확인해 주세요.",
};
export class SettleError extends Error {
  constructor(code, text = "") {
    super(text || ERRORS[code] || `서버 오류(${code})`);
    this.code = code;
  }
}
const READ_FNS = new Set(["st_get_settlement", "st_admin_month", "st_logout"]);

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
  async function call(fn, args) {
    if (!READ_FNS.has(fn)) throw new SettleError("forbidden", "웹에서는 정산을 보기만 합니다.");   // 읽기 전용
    let r;
    try {
      r = await fetchFn(RPC_URL + fn, { method: "POST", headers: { apikey: KEY, Authorization: "Bearer " + KEY,
                                                                   "Content-Type": "application/json" },
                                        body: JSON.stringify({ p_token: token, ...args }) });
    } catch (e) { throw new SettleError("net"); }
    if (r.status >= 200 && r.status < 300) return r.json().catch(() => null);
    const j = await r.json().catch(() => ({}));
    const msg = String(j.message || "");
    const code = Object.keys(ERRORS).find((k) => new RegExp(`\\b${k}\\b`).test(msg));
    throw new SettleError(code || "http", code ? "" : `정산 서버 오류(HTTP ${r.status})`);
  }
  async function rpc(fn, args = {}) {
    if (!token) await login();
    try { return await call(fn, args); } catch (e) { if (e.code !== "unauthorized") throw e; }
    await login();                               // 세션이 끝났다(12시간) — 한 번만 다시
    return call(fn, args);
  }
  return {
    login,
    get me() { return me; },
    get isAdmin() { return !!me && me.role === "admin"; },
    get: async (eid, m) => (await rpc("st_get_settlement", { p_employee_id: eid, p_month: m })) || {},
    adminMonth: async (m) => (await rpc("st_admin_month", { p_month: m })) || [],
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

// ------------------------------------------------------------------ 화면(보기만)
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// 칸 — PC 정산서와 같은 순서(계산 상세 칸은 뺐다). 글자는 가운데 · 숫자는 오른쪽(v1.69.1 지점장 요청)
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
    <p class="stl-note">웹에서는 보기만 합니다. 고치는 것은 PC 일정관리기 · 업무자료검색의 [직원 정산] 에서 하세요(자동 저장).</p>`;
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
  let body = rows.map((x) => `<tr class="click" data-eid="${esc(x.id)}" title="${esc(x.memo ? x.memo + " · " : "")}누르면 정산서">
      <td>${esc(x.name)} ${esc(x.rank)}</td><td><span class="stl-badge ${esc(x.status)}">${esc(STATUS_LABEL[x.status] || x.status)}</span></td>
      ${nTd(x.support)}${nTd(x.ag)}${nTd(x.expected)}<td class="n${cls(x.final)}"><b>${esc(won(x.final))}</b></td>${nTd(x.avgPerCar)}
      <td class="n">${dash(x.rentLease)}</td><td class="n">${dash(x.installment)}</td><td class="n">${dash(x.cars)}</td>
      <td class="${isToday(x.updated_at, now) ? "today" : ""}"${isToday(x.updated_at, now) ? ' title="오늘 수정됨"' : ""}>${esc(updText(x.updated_at))}</td></tr>`).join("");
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
      <div class="stl-kpi"><i>제출</i><b>${sub}명</b><small>${rows.length}명 중</small></div>
    </div>
    <div class="stl-scroll"><table><thead><tr>${SUM_HEAD.map((h) => `<th>${h}</th>`).join("")}</tr></thead>
      <tbody>${body}</tbody></table></div>
    <p class="stl-note">직원 줄을 누르면 그 사람의 정산서가 열립니다. '최근 수정' 이 오늘이면 노랗게 칠합니다.</p>`;
}

/**
 * 정산 조회 화면을 el 에 붙인다.
 *   getToken()  구글 접근 토큰(문자열) | null(로그인 전)
 *   signIn()    (있으면) 로그인 단추
 * 돌려주는 것: {refresh()} — 계정이 바뀌면 refresh.
 */
export function mount(el, { getToken, signIn = null, api = null, now = () => new Date() } = {}) {
  addCss(el.ownerDocument || document);
  el.classList.add("stl");
  const c = api || client(getToken);
  const st = { month: thisMonth(now()), view: "", eid: null, sm: null, busy: false, err: "", data: null, seq: 0 };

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
          `<option value="${esc(x.id)}"${st.view === "sheet" && x.id === st.eid ? " selected" : ""}>${esc(x.name)} ${esc(x.rank)}</option>`).join("")}</select>` : ""}
      <button type="button" class="stl-b" data-k="reload"${st.busy ? " disabled" : ""}>${st.busy ? "불러오는 중…" : "새로고침"}</button></div>`;
  }

  function paint() {
    let main = "";
    if (st.err) {
      main = `<p class="stl-msg bad">${esc(st.err)}</p>`
        + (st.need && signIn ? '<p class="stl-msg"><button type="button" class="stl-b" data-k="signin">구글 로그인</button></p>' : "");
    } else if (!st.data) main = '<p class="stl-msg">불러오는 중…</p>';
    else if (st.view === "sum") main = summaryHtml(st.sm, st.month, now());
    else main = sheetHtml(st.data, st.month);
    el.innerHTML = (c.me ? bar() : "") + main;
    for (const b of el.querySelectorAll("button[data-k]")) b.onclick = () => act(b.dataset.k);
    const sel = el.querySelector("select[data-k=emp]");
    if (sel) sel.onchange = () => { if (sel.value) open("sheet", sel.value); };
    for (const tr of el.querySelectorAll("tr[data-eid]")) tr.onclick = () => open("sheet", tr.dataset.eid);
  }

  function act(k) {
    if (k === "prev") { st.month = shiftMonth(st.month, -1); load(); }
    else if (k === "next") { st.month = shiftMonth(st.month, 1); load(); }
    else if (k === "now") { st.month = thisMonth(now()); load(); }
    else if (k === "sum") open("sum", null);
    else if (k === "reload") load();
    else if (k === "signin" && signIn) signIn();
  }

  function open(view, eid) { st.view = view; st.eid = eid; load(); }

  async function load() {
    const my = ++st.seq;
    st.busy = true; st.err = ""; st.need = false;
    paint();
    try {
      if (!c.me) await c.login();
      if (!st.view) st.view = c.isAdmin ? "sum" : "sheet";
      if (c.isAdmin) {
        const bundles = await c.adminMonth(st.month);         // 관리자는 직원 목록도 여기서(고르기 칸)
        if (my !== st.seq) return;
        st.sm = summarize(bundles);
        if (st.view === "sum") st.data = bundles;
        else st.data = bundles.find((b) => (b.employee || {}).id === st.eid) || await c.get(st.eid, st.month);
      } else {
        st.data = await c.get((c.me || {}).id, st.month);
      }
    } catch (e) {
      if (my !== st.seq) return;
      st.err = e.message || String(e);
      st.need = e.code === "signin" || e.code === "auth";
      st.data = null;
    } finally {
      if (my === st.seq) { st.busy = false; paint(); }
    }
  }

  load();
  return { refresh() { c.reset(); st.view = ""; st.sm = null; st.data = null; load(); }, get state() { return st; } };
}
