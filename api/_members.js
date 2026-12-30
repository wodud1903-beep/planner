// 회원 목록(v1.37) — 일정관리기 · 업무자료검색 PC 앱에 구글 로그인한 계정을 관리자만 본다.
//
// ⚠️ 밑줄(_) 파일이라 따로 서버 함수가 되지 않는다 — Vercel 무료(Hobby)는 한 배포에 함수 12개까지라
//    (13개째에서 배포가 통째로 실패했다), /api/members 는 vercel.json 주소 연결로 api/update.js 가 받아 여기로 넘긴다.
//
// 지점장: "일정관리기 및 자료검색 앱에서 로그인한 목록은 내 관리자 계정으로 회원 리스트를 이메일로 알고 싶어."
//
//   POST /api/members  {app: "planner"|"kb", ver}   Authorization: Bearer <그 앱의 구글 접근 토큰>
//   웹 로그인(v1.72.0 지점장: "프로그램을 설치 안하고 웹에서만 동기화 한 사람은 회원목록에 안나와"):
//        일정관리기 웹(auth/token → app "web") · 업무자료검색 웹(auth/kb-token → app "kbweb") 이 토큰을 받을 때마다
//        이 서버가 직접 기록한다(touch — 웹은 따로 알리지 않는다 · 켤 때 · 1시간마다 · 지점장 [새로고침] 에 바로 보인다).
//        → 200 {ok}        서버가 그 토큰으로 구글에 '누구냐' 를 직접 물어 이메일을 정한다(앱이 보낸 이메일은 믿지 않는다)
//   GET  /api/members                                Authorization: Bearer <지점장 계정 토큰>
//        → 200 {owner, members: [{email, apps: {planner|kb: {first, last, ver, n}}, blocked, admin}]}  아니면 403
//   GET  /api/members?emails=1                       Authorization: Bearer <아무 로그인 토큰>(제한된 계정은 403)
//        → 200 {emails: [...]}  일정관리기 · 업무자료검색 회원 이메일(나 · 제한된 계정 빼고) — 숨은 게임 초대(v1.50 · v1.59)
//   GET  /api/members?me=1                           Authorization: Bearer <아무 로그인 토큰>
//        → 200 {email, owner, admin, blocked}       PC 앱이 켤 때 · 30분마다 묻는다(v1.40)
//   POST /api/members  {action: block|unblock|admin|unadmin, email}   지점장만(v1.40)
//        → 200 {ok, status}   지점장 계정은 제한 · 관리자 해제할 수 없다(400 owner)
//   503 {error: "not_configured" | "no_store"}       서버 설정 · 저장소(Blob)가 아직이면
//
// 사용 제한 · 관리자 지정(v1.40 지점장: "로그인했던 사용자 중에 계정 리스트를 보고 그 이메일에 사용 제한" ·
// "내가 관리자로 지정할 이메일도 — 관리자는 지금 내가 자료 수정할 수 있는 권한을 모두"):
//   members/_roles.json(잠금) = {admins: {이메일: 시각}, blocked: {이메일: 시각}}. 제한하면 관리자도 풀린다.
//   제한된 계정은 웹 로그인 토큰도 받지 못한다(auth/token · auth/kb-token → 403 blocked — check()).
//
// 저장: 비공개 Blob members/<이메일 해시>.<앱>.json — 앱마다 따로(v1.38). 한 파일에 두 앱을 담으면 PC 를 켤 때
//       두 프로그램이 같은 순간 알려 나중 것이 앞 것을 덮어 한 앱이 목록에서 빠졌다. v1.37 의 members/<해시>.json
//       (앱 묶음)도 그대로 읽는다. 내용은 로그인 쿠키와 같은 열쇠로 한 번 더 잠근다(_session.seal).
// 토큰은 저장하지 않는다. 지점장(OWNER) = python/planner/config.py OWNER_EMAIL 과 같다(검사가 대조한다).
const crypto = require("node:crypto");
const s = require("./_session.js");

const OWNER = "wodud1903@gmail.com";
const ACTIONS = new Set(["block", "unblock", "admin", "unadmin"]);
const ROLES = "_roles";                                    // members/_roles.json — 회원 기록과 섞이지 않게 밑줄
const APPS = new Set(["planner", "kb", "web", "kbweb"]);   // 회원 기록의 앱(웹 둘은 서버가 직접 — touch)
const PC_APPS = new Set(["planner", "kb"]);                 // POST 로 알릴 수 있는 앱(PC 프로그램)
const TOKENINFO = "https://oauth2.googleapis.com/tokeninfo";
// 우리 앱이 받은 토큰만 믿는다(v1.64.3) — PC 앱(일정관리기 · 업무자료검색)과 웹(jyplanner · 업무자료검색 웹)의
// 클라이언트 ID. 예전엔 구글에 '누구냐' 만 물어, 아무 구글 계정이나 다른 곳(예: 구글 OAuth 놀이터)에서 받은
// 토큰으로 회원 이메일 목록을 받아 가거나 스스로 회원으로 올릴 수 있었다.
// ⚠️ python/planner/config.py GOOGLE_CLIENT_ID · web/js/config.js · supabase/functions/omok/index.ts 와 같아야 한다(검사가 대조).
const CLIENT_IDS = new Set([
  "593737105209-fs5uf4btuvckv697uhnol9j6f36rj1ae.apps.googleusercontent.com",   // PC 앱
  "593737105209-o24o5moa3k2lo3hqivkgl6stpogpqgnf.apps.googleusercontent.com",   // 웹
]);

let _who = null;
let _store = null;
let _clock = null;
const now = () => (_clock ? _clock() : new Date());

/** 토큰의 주인(구글이 확인한 이메일, 소문자). 우리 앱의 토큰이 아니거나 모르면 "". */
async function who(token) {
  if (_who) return _who(token);
  if (!token) return "";
  try {
    const r = await fetch(`${TOKENINFO}?access_token=${encodeURIComponent(token)}`);
    if (!r.ok) return "";
    const j = await r.json();
    if (!CLIENT_IDS.has(String(j.azp || j.aud || ""))) return "";        // 남의 앱에서 받은 토큰
    if (String(j.email_verified) === "false") return "";
    return String(j.email || "").trim().toLowerCase();
  } catch (e) {
    return "";
  }
}

// 저장소 — Supabase(kv 함수, 2026-12-15). 예전 Vercel Blob 은 무료 한도를 다 써서 30일 멈췄다(_kv.js 머리말).
// Vercel 위에서는 늘 준비돼 있다(VERCEL=1). 검사는 setStore 로 바꿔 끼운다.
const storeReady = () => !!(_store || process.env.VERCEL);
const idOf = (email) => crypto.createHash("sha256").update(email).digest("hex").slice(0, 32);

function store() {
  if (_store) return _store;
  const kv = require("./_kv.js");
  _store = {
    async get(id) {
      const { val } = await kv.get("members", id);
      return val === null ? null : s.unseal(val);
    },
    async put(id, rec) { await kv.put("members", id, s.seal(rec)); },
    async list() { return kv.list("members"); },
  };
  return _store;
}

function bearer(req) {
  const h = String((req.headers || {}).authorization || "");
  return h.startsWith("Bearer ") ? h.slice(7).trim() : "";
}

function body(req) {
  const b = req.body;
  if (b && typeof b === "object") return b;
  try { return JSON.parse(String(b || "{}")); } catch (e) { return {}; }
}

const looksEmail = (e) => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(e) && e.length <= 200;

// 저장소를 못 읽는다(예: Vercel 무료 요금제 한도 초과로 저장소가 30일 멈춤 — 2026-12-14).
// ⚠️ 예전엔 못 읽어도 '아무도 없음' 으로 답해서, 회원 목록이 텅 비고 관리자가 관리자에서 풀리고 사용 제한이
//    풀렸다. 이제 503(store_down)으로 알리고, PC 앱은 마지막으로 받은 상태를 그대로 쓴다(members.status → None).
class StoreDown extends Error {}
const notFound = (e) => e && (e.statusCode === 404 || /not.?found/i.test(String(e.message || e.name || "")));

async function readRoles(st) {
  let r = null;
  try { r = await st.get(ROLES); } catch (e) { if (!notFound(e)) throw new StoreDown(String(e && e.message || e)); }
  r = r || {};
  return { admins: { ...(r.admins || {}) }, blocked: { ...(r.blocked || {}) } };
}

/** 이 계정의 지금 상태 — 지점장은 늘 관리자 · 제한 없음. */
function statusOf(rl, email) {
  const owner = email === OWNER;
  const blocked = !owner && !!rl.blocked[email];
  return { email, owner, blocked, admin: owner || (!blocked && !!rl.admins[email]) };
}

/** 웹 로그인 서버(auth/token · auth/kb-token)가 토큰을 주기 전에 묻는다. 저장소가 없거나 못 읽으면 막지 않는다. */
async function check(email) {
  const who = String(email || "").trim().toLowerCase();
  if (!who || !storeReady()) return statusOf({ admins: {}, blocked: {} }, who);
  try { return statusOf(await readRoles(store()), who); } catch (e) { return statusOf({ admins: {}, blocked: {} }, who); }
}

/** 여럿을 한 번에 물을 때 — 명단을 한 번만 읽어 {막힌 계정인가} 를 답하는 함수. 못 읽으면 막지 않는다. */
async function blockedList() {
  if (!storeReady()) return () => false;
  try {
    const rl = await readRoles(store());
    return (email) => statusOf(rl, String(email || "").trim().toLowerCase()).blocked;
  } catch (e) { return () => false; }
}

function query(req) {
  try { return new URL(req.url || "/", "http://x").searchParams; } catch (e) { return new URLSearchParams(); }
}

module.exports = async (req, res) => {
  try {
    await handle(req, res);
  } catch (e) {
    if (!(e instanceof StoreDown)) throw e;
    console.error("members store down:", e.message);
    s.send(res, 503, { error: "store_down" });
  }
};

async function handle(req, res) {
  if (req.method !== "POST" && req.method !== "GET") { s.send(res, 405, { error: "method" }); return; }
  if (!s.configured()) { s.send(res, 503, { error: "not_configured" }); return; }
  if (!storeReady()) { s.send(res, 503, { error: "no_store" }); return; }
  if (req.method === "GET" && query(req).get("health")) {       // 저장소가 닿는가(로그인 없이 — 답에 기록은 없다)
    let up = false;
    try { up = await require("./_kv.js").ping(); } catch (e) { up = false; }
    s.send(res, up ? 200 : 503, { ok: up });
    return;
  }
  const email = await who(bearer(req));
  if (!email) { s.send(res, 401, { error: "auth" }); return; }
  const st = store();
  if (req.method === "GET" && query(req).get("me")) {          // 내 상태(제한 · 관리자) — 누구나 자기 것만
    s.send(res, 200, statusOf(await readRoles(st), email));
    return;
  }
  if (req.method === "POST" && body(req).action !== undefined) {
    if (email !== OWNER) { s.send(res, 403, { error: "owner" }); return; }
    const b = body(req);
    const action = String(b.action || "");
    const target = String(b.email || "").trim().toLowerCase();
    if (!ACTIONS.has(action) || !looksEmail(target)) { s.send(res, 400, { error: "bad" }); return; }
    if (target === OWNER) { s.send(res, 400, { error: "owner" }); return; }
    const rl = await readRoles(st);
    const at = now().toISOString();
    if (action === "block") { rl.blocked[target] = at; delete rl.admins[target]; }
    if (action === "unblock") delete rl.blocked[target];
    if (action === "admin") { rl.admins[target] = at; delete rl.blocked[target]; }
    if (action === "unadmin") delete rl.admins[target];
    await st.put(ROLES, rl);
    s.send(res, 200, { ok: true, status: statusOf(rl, target) });
    return;
  }
  if (req.method === "POST") {
    const b = body(req);
    const app = String(b.app || "");
    if (!PC_APPS.has(app)) { s.send(res, 400, { error: "app" }); return; }
    await record(st, email, app, String(b.ver || "").slice(0, 20));
    s.send(res, 200, { ok: true, ...statusOf(await readRoles(st), email) });
    return;
  }
  if (query(req).get("emails")) {
    // 숨은 게임(v1.50 · v1.59) 초대 고르기 — 로그인한 회원이면 누구나. 일정관리기 · 업무자료검색 어느 쪽이든
    // 로그인한 회원 이메일(제한된 계정 · 나는 뺀다) — 두 앱 모두에 숨은 게임이 있다(kb-v1.20)
    const rl0 = await readRoles(st);
    if (statusOf(rl0, email).blocked) { s.send(res, 403, { error: "blocked" }); return; }
    const all = await allMembers(st, rl0);
    const emails = all.filter((m) => (m.apps.planner || m.apps.kb) && !m.blocked && m.email !== email)
      .map((m) => m.email);
    s.send(res, 200, { emails });
    return;
  }
  if (email !== OWNER) { s.send(res, 403, { error: "admin" }); return; }
  const rl = await readRoles(st);
  s.send(res, 200, { owner: OWNER, members: await allMembers(st, rl) });
}

/** 한 계정 · 한 앱의 기록을 고쳐 쓴다(처음 날 · 마지막 · 판 · 횟수). */
async function record(st, email, app, ver) {
  const id = idOf(email);
  const at = now().toISOString();
  let a;
  try { a = await st.get(`${id}.${app}`); } catch (e) { if (!notFound(e)) throw new StoreDown(String(e && e.message || e)); }
  if (!a) {                                      // 이 앱은 처음 — v1.37 묶음 파일에 있던 처음 날 · 횟수를 이어 받는다
    const old = await st.get(id).catch(() => null);
    a = (old && old.apps && old.apps[app]) || { first: at, n: 0 };
  }
  await st.put(`${id}.${app}`, { email, app, first: a.first || at, last: at, ver: ver || a.ver || "", n: (a.n || 0) + 1 });
}

/** 웹 로그인 기록(v1.72.0) — auth/token(일정관리기 웹) · auth/kb-token(업무자료검색 웹)이 토큰을 줄 때마다.
 *  실패해도 조용히(토큰 주는 일을 막지 않는다). */
async function touch(email, app) {
  const who = String(email || "").trim().toLowerCase();
  if (!who || !looksEmail(who) || !APPS.has(app) || PC_APPS.has(app) || !storeReady()) return false;
  try { await record(store(), who, app, ""); return true; } catch (e) { return false; }
}

/** 회원 기록 전부 → [{email, apps, owner, admin, blocked}] (최근 쓴 사람 먼저). */
async function allMembers(st, rl) {
  let all;
  try { all = await st.list(); } catch (e) { throw new StoreDown(String(e && e.message || e)); }
  const ids = all.filter((id) => !id.startsWith("_"));
  let bad = 0;
  const recs = (await Promise.all(ids.map((id) => st.get(id).catch((e) => { if (!notFound(e)) bad++; return null; }))))
    .filter((r) => r && r.email);
  if (ids.length && bad >= Math.max(1, Math.ceil(ids.length / 2))) {
    throw new StoreDown(`${bad}/${ids.length} unreadable`);     // 거의 다 못 읽었다 — 빈 목록 대신 오류로
  }
  // 이메일마다 하나로 — 앱마다 파일(v1.38)과 예전 묶음 파일(v1.37)을 합친다(같은 앱이면 나중에 알린 것)
  const by = new Map();
  const add = (email, app, x) => {
    if (!APPS.has(app) || !x) return;
    const m = by.get(email) || { email, apps: {} };
    const had = m.apps[app];
    if (!had || String(x.last || "") > String(had.last || "")) {
      m.apps[app] = { first: x.first || "", last: x.last || "", ver: x.ver || "", n: x.n || 0 };
    }
    by.set(email, m);
  };
  for (const r of recs) {
    if (r.app) add(r.email, r.app, r);
    else for (const [app, x] of Object.entries(r.apps || {})) add(r.email, app, x);
  }
  // 로그인 기록이 없어도 제한 · 관리자로 정해 둔 계정은 목록에 보인다
  for (const e of [...Object.keys(rl.blocked), ...Object.keys(rl.admins)]) {
    if (!by.has(e)) by.set(e, { email: e, apps: {} });
  }
  const out = [...by.values()].map((m) => ({ ...m, ...statusOf(rl, m.email), email: m.email }));
  const last = (r) => Object.values(r.apps || {}).map((x) => x.last || "").sort().pop() || "";
  out.sort((x, y) => (last(y) > last(x) ? 1 : last(y) < last(x) ? -1 : 0));
  return out;
}

module.exports.check = check;
module.exports.blockedList = blockedList;
module.exports.touch = touch;
module.exports.who = who;
module.exports.CLIENT_IDS = CLIENT_IDS;            // 폰 알림(_notify.js)도 같은 방법으로 계정을 확인한다

module.exports._test = {
  OWNER,
  setWho: (fn) => { _who = fn; },
  setStore: (st) => { _store = st; },
  setClock: (fn) => { _clock = fn; },
};
