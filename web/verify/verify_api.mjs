// 로그인 서버 함수(api/auth/*) — 가짜 요청·가짜 구글로 돌려 본다.
//   node web/verify/verify_api.mjs
//
// 지키는 것: 한 번 로그인하면 쿠키의 갱신 토큰으로 팝업 없이 계속 토큰을 받는다 ·
// 쿠키는 화면 코드가 못 읽고(HttpOnly) 잠겨 있다 · 이 주소에서 온 요청만 받는다 ·
// 위조된 로그인 귀환은 거절한다 · 설정 전이면 503(앱은 예전 방식).
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { readdirSync, statSync, readFileSync } from "node:fs";
import { randomBytes } from "node:crypto";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const require = createRequire(import.meta.url);
let fails = 0;
const ok = (name, cond, extra = "") => {
  console.log((cond ? "  OK  " : "  ** FAIL **  ") + name + (extra ? "  " + extra : ""));
  if (!cond) fails++;
};

const load = (p) => {
  const full = join(ROOT, "api", p);
  delete require.cache[require.resolve(full)];
  return require(full);
};

function req({ method = "GET", url = "/", origin = "https://jyplanner.vercel.app", cookie = "" } = {}) {
  return { method, url, headers: { origin, cookie, host: "jyplanner.vercel.app" } };
}
function res() {
  const r = { statusCode: 200, headers: {}, body: "" };
  r.setHeader = (k, v) => { r.headers[k.toLowerCase()] = v; };
  r.end = (b) => { r.body = b || ""; r.done = true; };
  r.json = () => JSON.parse(r.body || "{}");
  r.cookies = () => [].concat(r.headers["set-cookie"] || []);
  r.cookieHeader = () => r.cookies().map((c) => c.split(";")[0]).join("; ");
  return r;
}
// 구글 토큰 창구를 가짜로 — 무엇을 보냈는지 적고, 정해 둔 답을 준다
let googleReply = null;
const sent = [];
globalThis.fetch = async (url, init) => {
  sent.push({ url, body: Object.fromEntries(new URLSearchParams(init.body)) });
  const { status = 200, json = {} } = googleReply || {};
  return { ok: status < 400, status, json: async () => json };
};
const idToken = (email) => "x." + Buffer.from(JSON.stringify({ email })).toString("base64url") + ".y";

// web/js/config.js 의 SCOPES(웹앱이 쓰는 권한)
const cfg = readFileSync(join(ROOT, "web", "js", "config.js"), "utf-8");
const WEB_SCOPES = [...cfg.slice(cfg.indexOf("SCOPES = [")).split("].join")[0]
  .matchAll(/"([^"]+)"/g)].map((m) => m[1]);

console.log("\n[1] 설정 전 — 503 · 앱은 예전 방식으로");
delete process.env.GOOGLE_CLIENT_SECRET;
delete process.env.SESSION_KEY;
let S = load("_session.js");
ok("설정 안 됨", !S.configured());
let r = res();
await load("auth/token.js")(req({ method: "POST" }), r);
ok("토큰 요청은 503", r.statusCode === 503 && r.json().error === "not_configured", r.statusCode);
r = res();
load("auth/start.js")(req({ url: "/api/auth/start?r=%23%2Fkb" }), r);
ok("[로그인] 은 앱으로 돌려보낸다(unconfigured)",
   r.statusCode === 302 && r.headers.location === "https://jyplanner.vercel.app/?auth=unconfigured#/kb",
   r.headers.location);

console.log("\n[2] 권한 목록이 웹앱과 같다");
ok("서버 SCOPES = web/js/config.js SCOPES", JSON.stringify(S.SCOPES) === JSON.stringify(WEB_SCOPES),
   WEB_SCOPES.join(" "));

console.log("\n[2-2] 클라이언트 비밀 하나만 넣어도 된다(열쇠는 비밀에서 뽑는다)");
process.env.GOOGLE_CLIENT_SECRET = "secret-for-test";
S = load("_session.js");
ok("비밀만 있어도 설정 끝", S.configured());
const viaSecret = S.seal({ rt: "rt-x" });
ok("그 열쇠로 잠그고 연다", S.unseal(viaSecret).rt === "rt-x");
process.env.GOOGLE_CLIENT_SECRET = "other-secret";
ok("비밀이 바뀌면 옛 쿠키는 못 연다(모두 다시 로그인)", S.unseal(viaSecret) === null);
process.env.GOOGLE_CLIENT_SECRET = "secret-for-test";

process.env.SESSION_KEY = randomBytes(32).toString("base64");
S = load("_session.js");
const start = load("auth/start.js");
const callback = load("auth/callback.js");
const token = load("auth/token.js");
const logout = load("auth/logout.js");

console.log("\n[3] 쿠키 잠금");
const sealed = S.seal({ rt: "rt-1", email: "me@x.com" });
ok("열면 그대로", S.unseal(sealed).rt === "rt-1");
ok("갱신 토큰이 쿠키 글자에 그대로 보이지 않는다", !sealed.includes("rt-1"));
ok("한 글자라도 고치면 못 연다", S.unseal(sealed.slice(0, -2) + (sealed.endsWith("A") ? "BB" : "AA")) === null);
const k0 = process.env.SESSION_KEY;
process.env.SESSION_KEY = randomBytes(32).toString("base64");
ok("열쇠가 다르면 못 연다", S.unseal(sealed) === null);
process.env.SESSION_KEY = k0;

console.log("\n[4] [로그인] — 구글 화면으로(팝업 아님)");
r = res();
start(req({ url: "/api/auth/start?r=%23%2Fcustomers&hint=me%40x.com" }), r);
const loc = new URL(r.headers.location || "http://x/");
ok("구글 로그인 화면으로 보낸다", r.statusCode === 302 && loc.host === "accounts.google.com", loc.host);
const P = loc.searchParams;
ok("갱신 토큰을 받게(access_type=offline · prompt=consent)",
   P.get("access_type") === "offline" && P.get("prompt") === "consent", P.get("prompt"));
ok("돌아올 곳", P.get("redirect_uri") === "https://jyplanner.vercel.app/api/auth/callback");
ok("권한 전부", P.get("scope") === WEB_SCOPES.join(" "));
ok("지난 계정을 알려 줘 계정 고르기를 건너뛴다", P.get("login_hint") === "me@x.com");
const stC = r.cookies().find((c) => c.startsWith("__Host-jyp_st="));
ok("위조 방지 값을 쿠키로(HttpOnly·Secure)", stC && /HttpOnly/.test(stC) && /Secure/.test(stC), stC);
const state = P.get("state");
const stCookie = r.cookieHeader();
r = res();
start(req({ url: "/api/auth/start?prompt=select_account&hint=me%40x.com" }), r);
const P2 = new URL(r.headers.location).searchParams;
ok("계정 바꾸기는 계정 고르는 화면부터", P2.get("prompt") === "select_account consent"
   && !P2.get("login_hint"), P2.get("prompt"));
ok("엉뚱한 돌아갈 곳은 받지 않는다", S.safeReturn("https://evil.com") === "#/agenda"
   && S.safeReturn("#/kb/3") === "#/kb/3" && S.safeReturn("#/a?x=<s>") === "#/agenda");

console.log("\n[5] 구글에서 돌아옴 — 코드 → 토큰 → 쿠키");
const FULL = WEB_SCOPES.filter((x) => x.startsWith("https://")).join(" ") + " openid";
googleReply = { json: { access_token: "at-1", expires_in: 3599, refresh_token: "rt-1",
                        id_token: idToken("me@x.com"), scope: FULL } };
r = res();
await callback(req({ url: `/api/auth/callback?code=c1&state=${state}`, cookie: stCookie }), r);
ok("앱으로 돌아간다(ok, 보던 화면)",
   r.headers.location === "https://jyplanner.vercel.app/?auth=ok#/customers", r.headers.location);
const exch = sent.at(-1).body;
ok("코드를 비밀과 함께 바꾼다", exch.code === "c1" && exch.client_secret === "secret-for-test"
   && exch.grant_type === "authorization_code");
const sess = r.cookies().find((c) => c.startsWith("__Host-jyp="));
ok("갱신 토큰 쿠키 — HttpOnly·Secure·오래(400일)", sess && /HttpOnly/.test(sess) && /Secure/.test(sess)
   && /Max-Age=34560000/.test(sess), sess);
ok("로그인 도중 쿠키는 지운다", r.cookies().some((c) => c.startsWith("__Host-jyp_st=;")));
const sessCookie = sess.split(";")[0];
r = res();
await callback(req({ url: `/api/auth/callback?code=c1&state=WRONG`, cookie: stCookie }), r);
ok("위조 값이 다르면 거절(expired)", /auth=expired/.test(r.headers.location), r.headers.location);
r = res();
await callback(req({ url: `/api/auth/callback?error=access_denied&state=${state}`, cookie: stCookie }), r);
ok("[취소] 는 denied", /auth=denied/.test(r.headers.location));
googleReply = { json: { access_token: "at-2", refresh_token: "rt-2", id_token: idToken("me@x.com"),
                        scope: "openid https://www.googleapis.com/auth/spreadsheets" } };
r = res();
await callback(req({ url: `/api/auth/callback?code=c2&state=${state}`, cookie: stCookie }), r);
ok("동의 화면에서 항목을 덜 체크했으면 partial(앱이 다시 안내)", /auth=partial/.test(r.headers.location));
googleReply = { json: { access_token: "at-3", id_token: idToken("me@x.com"), scope: FULL } };
r = res();
await callback(req({ url: `/api/auth/callback?code=c3&state=${state}`, cookie: stCookie }), r);
ok("갱신 토큰을 안 주면 norefresh", /auth=norefresh/.test(r.headers.location));
r = res();
await callback(req({ url: `/api/auth/callback?code=c3&state=${state}`,
                     cookie: stCookie + "; " + sessCookie }), r);
ok("같은 계정이 다시 로그인했으면 갖고 있던 갱신 토큰으로", /auth=ok/.test(r.headers.location));

console.log("\n[6] 쓸 토큰 — 팝업 없이 쿠키로");
googleReply = { json: { access_token: "fresh-1", expires_in: 3599, scope: FULL } };
r = res();
await token(req({ method: "POST", cookie: sessCookie }), r);
const tj = r.json();
ok("200 + 새 토큰 + 이메일", r.statusCode === 200 && tj.access_token === "fresh-1"
   && tj.email === "me@x.com" && tj.missing.length === 0, JSON.stringify(tj));
ok("구글에 갱신 토큰으로 묻는다", sent.at(-1).body.refresh_token === "rt-1"
   && sent.at(-1).body.grant_type === "refresh_token");
ok("쓸 때마다 쿠키 수명을 다시 늘린다", r.cookies().some((c) => c.startsWith("__Host-jyp=") && /Max-Age=34560000/.test(c)));
r = res();
await token(req({ method: "POST" }), r);
ok("쿠키 없으면 401(로그인)", r.statusCode === 401 && r.json().error === "signin");
r = res();
await token(req({ method: "POST", cookie: "__Host-jyp=garbage" }), r);
ok("고친 쿠키는 401", r.statusCode === 401);
r = res();
await token(req({ method: "POST", cookie: sessCookie, origin: "https://evil.com" }), r);
ok("다른 사이트에서 온 요청은 403", r.statusCode === 403);
r = res();
await token(req({ method: "GET", cookie: sessCookie }), r);
ok("GET 은 405", r.statusCode === 405);
googleReply = { status: 400, json: { error: "invalid_grant" } };
r = res();
await token(req({ method: "POST", cookie: sessCookie }), r);
ok("구글에서 권한을 뺐으면 401 + 쿠키 지움", r.statusCode === 401
   && r.cookies().some((c) => c.startsWith("__Host-jyp=;")));
googleReply = { status: 500, json: { error: "backend" } };
r = res();
await token(req({ method: "POST", cookie: sessCookie }), r);
ok("구글이 잠깐 탈났으면 502(로그인을 지우지 않는다)", r.statusCode === 502 && r.cookies().length === 0);

console.log("\n[7] 로그아웃");
r = res();
logout(req({ method: "POST", cookie: sessCookie }), r);
ok("쿠키를 지운다", r.statusCode === 200 && r.cookies().some((c) => c.startsWith("__Host-jyp=;")));

console.log("\n[7-2] 업무자료검색 웹 로그인 대신 받기(app=kb)");
const kbTok = load("auth/kb-token.js");
r = res();
start(req({ url: "/api/auth/start?app=kb&n=short" }), r);
ok("위조 방지 값이 이상하면 그쪽으로 돌려보낸다", r.headers.location === "https://kbsearch.vercel.app/?auth=error",
   r.headers.location);
const NONCE = "nonce-abcdefghijklmnop";
r = res();
start(req({ url: `/api/auth/start?app=kb&n=${NONCE}&hint=me%40x.com`, origin: "" }), r);
const KL = new URL(r.headers.location || "http://x/");
const KP = KL.searchParams;
ok("구글 화면으로 · 드라이브 앱 공간 + 시트 보기(읽기 전용)만", KL.host === "accounts.google.com"
   && KP.get("scope") === "openid email https://www.googleapis.com/auth/drive.appdata https://www.googleapis.com/auth/spreadsheets.readonly"
   && !/auth\/spreadsheets(\s|$)/.test(KP.get("scope"))
   && KP.get("include_granted_scopes") === "false", KP.get("scope"));
ok("돌아올 곳은 이미 등록된 일정관리기 주소", KP.get("redirect_uri") === "https://jyplanner.vercel.app/api/auth/callback");
ok("갱신 토큰 받게(offline · consent) · 지난 계정", KP.get("access_type") === "offline"
   && KP.get("prompt") === "consent" && KP.get("login_hint") === "me@x.com");
const kbSt = r.cookieHeader();
const KST = KP.get("state");
googleReply = { json: { access_token: "at-k", refresh_token: "rt-kb", id_token: idToken("me@x.com"),
                        scope: "openid https://www.googleapis.com/auth/drive.appdata https://www.googleapis.com/auth/spreadsheets.readonly" } };
r = res();
await callback(req({ url: `/api/auth/callback?code=ck&state=${KST}`, cookie: kbSt + "; " + sessCookie }), r);
const html = String(r.body);
ok("폼으로 업무자료검색 서버에 건넨다(주소창에 싣지 않음)", r.statusCode === 200
   && html.includes('action="https://kbsearch.vercel.app/api/auth/accept"') && html.includes('method="post"'));
const hVal = (html.match(/name="h" value="([^"]+)"/) || [])[1] || "";
ok("위조 방지 값(n)도 함께 · 결과 ok", html.includes(`name="n" value="${NONCE}"`) && html.includes('name="f" value="ok"'));
ok("쪽지에 갱신 토큰이 그대로 보이지 않는다", hVal && !hVal.includes("rt-kb"));
ok("일정관리기 로그인 쿠키는 건드리지 않는다", !r.cookies().some((c) => c.startsWith("__Host-jyp=")));
ok("방문 기록에 주소를 남기지 않게(no-referrer · no-store)", r.headers["referrer-policy"] === "no-referrer"
   && r.headers["cache-control"] === "no-store");
ok("쪽지는 일정관리기 쿠키로 쓸 수 없다", S.unseal(hVal) === null && S.unsealKb(sessCookie.split("=")[1]) === null);
r = res();
await callback(req({ url: `/api/auth/callback?error=access_denied&state=${KST}`, cookie: kbSt }), r);
ok("[취소] 는 그쪽으로 denied", r.headers.location === "https://kbsearch.vercel.app/?auth=denied", r.headers.location);
r = res();
await callback(req({ url: `/api/auth/callback?code=ck&state=BAD`, cookie: kbSt }), r);
ok("위조된 귀환은 expired", r.headers.location === "https://kbsearch.vercel.app/?auth=expired");
googleReply = { json: { access_token: "at-k", refresh_token: "rt-kb", id_token: idToken("me@x.com"), scope: "openid" } };
r = res();
await callback(req({ url: `/api/auth/callback?code=ck&state=${KST}`, cookie: kbSt }), r);
ok("앱 공간 체크를 안 했으면 partial", String(r.body).includes('name="f" value="partial"'));
googleReply = { json: { access_token: "kb-fresh", expires_in: 3599, scope: "https://www.googleapis.com/auth/drive.appdata" } };
r = res();
await kbTok({ method: "POST", url: "/api/auth/kb-token", headers: {}, body: { h: hVal } }, r);
ok("쪽지로 쓸 토큰을 받는다", r.statusCode === 200 && r.json().access_token === "kb-fresh"
   && r.json().email === "me@x.com" && r.json().missing.length === 0, r.body);
ok("예전 로그인(시트 보기 권한 없음)도 동기화는 그대로 — 시트만 없다고 알린다", r.json().sheets === false, r.body);
googleReply = { json: { access_token: "kb-fresh2", expires_in: 3599,
                        scope: "https://www.googleapis.com/auth/drive.appdata https://www.googleapis.com/auth/spreadsheets.readonly" } };
r = res();
await kbTok({ method: "POST", url: "/api/auth/kb-token", headers: {}, body: { h: hVal } }, r);
ok("새 로그인 — 시트 보기 권한이 있다", r.statusCode === 200 && r.json().sheets === true && r.json().missing.length === 0, r.body);
ok("구글에 그 갱신 토큰으로 묻는다", sent.at(-1).body.refresh_token === "rt-kb");
r = res();
await kbTok({ method: "POST", headers: {}, body: { h: sessCookie.split("=")[1] } }, r);
ok("일정관리기 쿠키를 들고 오면 401", r.statusCode === 401);
r = res();
await kbTok({ method: "POST", headers: {}, body: JSON.stringify({ h: "garbage" }) }, r);
ok("엉터리 쪽지는 401", r.statusCode === 401);
r = res();
await kbTok({ method: "GET", headers: {}, body: {} }, r);
ok("GET 은 405", r.statusCode === 405);
googleReply = { status: 400, json: { error: "invalid_grant" } };
r = res();
await kbTok({ method: "POST", headers: {}, body: { h: hVal } }, r);
ok("권한을 뺐으면 401(revoked)", r.statusCode === 401 && r.json().reason === "revoked");

console.log("\n[8] 아침 브리핑 알림 — 열쇠 · 구독 · 하루 한 번 · 내용");
const PU = load("_push.js");
const keyA = PU.vapid(), keyB = PU.vapid();
ok("알림 서명 열쇠는 클라이언트 비밀에서 늘 같게(설정할 값 없음)",
   keyA && keyA.publicKey === keyB.publicKey && Buffer.from(keyA.publicKey, "base64url").length === 65);
const webpush = require(join(ROOT, "node_modules", "web-push"));
const ecdh = (await import("node:crypto")).createECDH("prime256v1");
ecdh.generateKeys();
const SUB = { endpoint: "https://fcm.googleapis.com/fcm/send/abc123",
              keys: { p256dh: ecdh.getPublicKey().toString("base64url"),
                      auth: randomBytes(16).toString("base64url") } };
const det = webpush.generateRequestDetails(SUB, "{}", { vapidDetails: {
  subject: "https://jyplanner.vercel.app", publicKey: keyA.publicKey, privateKey: keyA.privateKey } });
ok("web-push 가 이 열쇠로 서명한다(VAPID)", String(det.headers.Authorization).includes("k=" + keyA.publicKey));
r = res();
load("push/key.js")(req({ method: "GET" }), r);
ok("저장소(Blob)를 연결하기 전이면 '준비 전'(503)", r.statusCode === 503 && r.json().error === "no_store");
process.env.VERCEL = "1";                    // 2026-12-15 — 저장소는 Supabase kv(Vercel 위에서는 늘 준비)
r = res();
load("push/key.js")(req({ method: "GET" }), r);
delete process.env.VERCEL;
ok("공개키를 준다", r.statusCode === 200 && r.json().publicKey === keyA.publicKey);

// 가짜 저장소(비공개 Blob 대신)
const mem = new Map();
let tag = 0;
PU._setStore({
  async put(id, rec, etag) {
    if (etag && (mem.get(id) || {}).etag !== etag) throw new Error("precondition");
    mem.set(id, { rec: JSON.parse(JSON.stringify(rec)), etag: "e" + (++tag), sealed: S.seal(rec) });
  },
  async get(id) { const x = mem.get(id); return x ? { rec: JSON.parse(JSON.stringify(x.rec)), etag: x.etag } : null; },
  async list() { return [...mem.keys()]; },
  async del(id) { mem.delete(id); },
});
const pushed = [];
let pushFail = null;
PU._setSend(async (sub, payload) => {
  if (pushFail) { const e = new Error("push"); e.statusCode = pushFail; throw e; }
  pushed.push({ sub, payload });
});
const subscribe = load("push/subscribe.js");
r = res();
await subscribe({ ...req({ method: "POST" }), body: { subscription: SUB } }, r);
ok("로그인 전이면 구독 못 함(401)", r.statusCode === 401);
r = res();
await subscribe({ ...req({ method: "POST", origin: "https://evil.com", cookie: sessCookie }),
                  body: { subscription: SUB } }, r);
ok("다른 사이트에서는 못 함(403)", r.statusCode === 403);
r = res();
await subscribe({ ...req({ method: "POST", cookie: sessCookie }), body: { subscription: { endpoint: "x" } } }, r);
ok("이상한 알림 주소는 거절(400)", r.statusCode === 400);
r = res();
await subscribe({ ...req({ method: "POST", cookie: sessCookie }), body: { subscription: SUB } }, r);
const id = PU.subId(SUB.endpoint);
ok("구독 — 알림 주소와 로그인(갱신 토큰)을 묶어 둔다", r.statusCode === 200 && mem.get(id)
   && mem.get(id).rec.rt === "rt-1" && mem.get(id).rec.sub.endpoint === SUB.endpoint);
ok("저장소에는 잠근 글로(갱신 토큰이 그대로 안 보인다)", !mem.get(id).sealed.includes("rt-1"));

// 가짜 구글 — 오늘 일정 · 할일 · 시트 · 뉴스
const CLOCK = new Date("2026-11-02T00:10:00Z");            // 한국 09:10 (월)
PU._setClock(() => CLOCK);
const HDR = ["순번", "고객명/사업자", "금융사", "차종", "차량가격", "금융수수료", "대리점 수당", "합계",
             "특판/대리점", "계약일(발주)", "출고일", "진행현황", "계약조건", "내용", "출고유형",
             "고객센터 번호", "사고접수연락처"];
const SHEETV = [HDR,
  ["1", "김상현", "KB캐피탈", "쏘나타", "", "", "", "300,000", "", "2026. 9. 1", "2026. 11. 2", "출고", "", "", "", "", ""],
  ["2", "박영희", "KB캐피탈", "아이오닉5", "", "", "", "", "", "2026. 11. 2", "", "발주", "", "", "", "", ""],
  ["3", "한지민", "IM캐피탈", "G70", "", "", "", "", "", "", "2026. 11. 2", "취소", "", "", "", "", ""],
  // v1.26 — 내일 출고 · 안내멘트 미발송 · 30일 넘게 멈춤 · 이번 달 만기(재계약 정리 건은 뺀다)
  ["4", "이수진", "우리캐피탈", "아반떼", "", "", "", "200,000", "", "2026. 10. 1", "2026. 11. 3", "출고대기", "", "", "", "", ""],
  ["5", "최민수", "BNK캐피탈", "K5", "", "", "", "", "", "2026. 9. 1", "2026. 10. 31", "출고", "", "", "", "", ""],
  ["6", "정해나", "KB캐피탈", "스포티지", "", "", "", "", "", "2026. 9. 20", "", "발주", "", "", "", "", ""],
  ["7", "오래된", "현대캐피탈", "그랜저", "", "", "", "", "", "2023. 11. 1", "2023. 11. 20", "출고", "36개월 / 2만", "", "", "", ""],
  ["8", "재계약됨", "현대캐피탈", "투싼", "", "", "", "", "", "2023. 11. 1", "2023. 11. 25", "출고", "36개월", "", "", "", ""]];
// 고객ID(U열) — 김상현·재계약됨만 있다. 김상현은 안내멘트를 이미 보냈다(PC 묶음 ment_copied.json).
const UIDS = [["고객ID"], ["U-KIM"], [""], [""], [""], [""], [""], [""], ["U-RE"]];
const PCB = { files: {
  "plan_cfg.json": JSON.stringify({ sheetId: "SHEETX", sheetName: "미출고차량" }),
  "ment_copied.json": JSON.stringify(["uid:U-KIM"]),
  "renewals.json": JSON.stringify({ "uid:U-RE|2026-11-25": { s: "재계약", at: "2026-10-20T00:00:00Z" } }),
} };
let revoked = false;
const calUrls = [];
const NEWS = "# **주요 뉴스**\n|  **호재** | **SK하이닉스, 3분기 영업익 83조 돌파**[원문](https://x)*08:30* 본문 |\n"
  + "|  **악재** | **기업 경기 전망 2개월 연속 부정적**[원문](https://y) |";
const J = (o) => ({ ok: true, status: 200, headers: new Map([["content-type", "application/json"]]),
                    json: async () => o, text: async () => JSON.stringify(o) });
const T = (t) => ({ ok: true, status: 200, headers: new Map([["content-type", "text/plain"]]),
                    json: async () => ({}), text: async () => t });
const omokPings = [];
globalThis.fetch = async (url, init = {}) => {
  const u = decodeURIComponent(String(url));
  if (u.startsWith("https://oauth2.googleapis.com/token")) {
    return revoked ? { ok: false, status: 400, json: async () => ({ error: "invalid_grant" }) }
                   : { ok: true, status: 200, json: async () => ({ access_token: "at-push" }) };
  }
  if (u.includes("calendarList")) return J({ items: [{ id: "primary", primary: true }] });
  if (u.includes("/calendar/v3/calendars/")) {
    calUrls.push(u);
    return J({ items: [{ summary: "김상현 고객 출고 안내 전화", start: { dateTime: "2026-11-02T01:30:00Z" } },
                       { summary: "지점 회의", start: { date: "2026-11-02" } }] });
  }
  if (u.includes("users/@me/lists")) return J({ items: [{ id: "L1" }] });
  if (u.includes("/lists/L1/tasks")) return J({ items: [
    { title: "박영희 심사서류 받기", due: "2026-11-02T00:00:00.000Z" },
    { title: "지난 할일", due: "2026-10-30T00:00:00.000Z" },
    { title: "다음 주 할일", due: "2026-11-09T00:00:00.000Z" }] });
  if (u.includes("spaces=appDataFolder") && u.includes("planner_web.json")) return J({ files: [{ id: "W1" }] });
  if (u.includes("spaces=appDataFolder") && u.includes("planner_sync.json")) return J({ files: [{ id: "P1" }] });
  if (u.includes("spaces=appDataFolder")) return J({ files: [] });
  if (u.includes("/files/W1?alt=media")) return T(JSON.stringify({ sheetId: "SHEETX", sheetTab: "미출고차량" }));
  if (u.includes("/files/P1?alt=media")) return T(JSON.stringify(PCB));
  if (u.includes("values:batchGet")) return J({ valueRanges: [{ values: SHEETV }, { values: SHEETV.map(() => []) }] });
  if (u.includes("/values/'미출고차량'!U1:U")) return J({ values: UIDS });
  if (u.includes("fields=modifiedTime")) return J({ modifiedTime: "2026-11-01T23:40:00Z" });   // 한국 08:40
  if (u.includes("/export?mimeType=text/plain")) return T(NEWS);
  if (u.includes("/functions/v1/omok")) { omokPings.push(String(init.body || "")); return J({ ok: true }); }
  return { ok: false, status: 404, headers: new Map(), json: async () => ({}), text: async () => "" };
};

const cron = load("push/cron.js");
const cronReq = () => ({ ...req({ method: "GET" }), headers: { "user-agent": "vercel-cron/1.0" } });
r = res();
await cron({ ...cronReq(), url: "/api/push/cron?check=1" }, r);
ok("?check=1 — 저장소에 닿는지만 본다(보내지 않음)", r.statusCode === 200 && r.json().store === "ok"
   && r.json().subscriptions === 1 && pushed.length === 0, JSON.stringify(r.json()));
r = res();
await cron({ ...req({ method: "GET" }), headers: { "user-agent": "curl" } }, r);
ok("예약 작업이 아니면 거절(403)", r.statusCode === 403);
ok("예약 작업이 돌면 오목 서버를 깨운다(ping · 남이 부르면 안 함)", omokPings.length === 1
   && JSON.parse(omokPings[0]).action === "ping", JSON.stringify(omokPings));
PU._setClock(() => new Date("2026-11-01T23:30:00Z"));      // 한국 08:30 — 아직
r = res();
await cron(cronReq(), r);
ok("8:50 전이면 안 보낸다", r.json().skipped === "time" && pushed.length === 0);
PU._setClock(() => CLOCK);
r = res();
await cron(cronReq(), r);
ok("8:50 이 지난 첫 예약 작업에 보낸다", r.json().sent === 1 && pushed.length === 1, JSON.stringify(r.json()));
ok("일정은 한국 시각 오늘 하루만", calUrls[0].includes("timeMin=2026-11-02T00:00:00+09:00")
   && calUrls[0].includes("timeMax=2026-11-03T00:00:00+09:00"), calUrls[0]);
const msg = pushed[0].payload;
ok("제목 — 날짜와 요일", msg.title === "☀️ 11/2(월) 오늘 브리핑", msg.title);
const lines = msg.body.split("\n");
ok("첫 줄 — 일정·할일·출고 건수", lines[0] === "일정 2 · 할일 2 · 출고 1", lines[0]);
ok("일정 — 시각 순(종일은 앞)", lines.some((l) => l.startsWith("📅 지점 회의 / 10:30 김상현")));
ok("할일 — 오늘·지난 기한만(다음 주 것은 빼고)", lines.some((l) => l.startsWith("✅ 박영희 심사서류 받기 외 1 (지난 기한 1)")));
ok("오늘 출고 — 취소는 빼고", lines.includes("🚗 오늘 출고: 김상현(쏘나타)"));
ok("오늘 계약", lines.includes("📝 오늘 계약: 박영희"));
ok("내일 출고 — 전날 준비", lines.includes("🚚 내일 출고(준비 확인): 이수진(아반떼)"), msg.body);
ok("안내멘트 안 보냄 — 출고 0~2일째, 이미 보낸 고객(고객ID)은 뺀다",
   lines.includes("💬 안내멘트 안 보냄: 최민수"), msg.body);
ok("30일 넘게 멈춘 건 — 보드의 빨간 카드(출고 대기·출고는 아니다)",
   lines.includes("⏳ 30일 넘게 멈춤 1: 정해나 43일"), msg.body);
ok("이번 달 만기 — 재계약으로 정리한 건은 뺀다", lines.includes("🔔 이번 달 만기 1: 오래된 11/20"), msg.body);
ok("오늘 뉴스 — 첫 기사 제목", lines.includes("📰 [호재] SK하이닉스, 3분기 영업익 83조 돌파 외 1"));
ok("누르면 홈으로 · 같은 날은 같은 꼬리표(알림이 겹치면 하나만)", msg.url === "./#/agenda" && msg.tag === "brief-2026-11-02");
r = res();
await cron(cronReq(), r);
ok("같은 날 두 번째 예약 작업은 건너뛴다", r.json().sent === 0 && pushed.length === 1);
PU._setClock(() => new Date("2026-11-03T03:30:00Z"));      // 한국 12:30 — 늦었다
r = res();
await cron(cronReq(), r);
ok("한낮이 지나면 그날은 안 보낸다", r.json().skipped === "time");
PU._setClock(() => new Date("2026-11-03T00:20:00Z"));
pushFail = 500;
r = res();
await cron(cronReq(), r);
ok("잠깐 탈났으면 다음 예약 작업이 다시 해 보게 둔다", r.json().failed === 1 && mem.get(id).rec.last !== "2026-11-03");
pushFail = 410;
r = res();
await cron(cronReq(), r);
ok("폰이 알림 주소를 버렸으면(410) 기록을 지운다", r.json().removed === 1 && !mem.has(id));
pushFail = null;
r = res();
await subscribe({ ...req({ method: "POST", cookie: sessCookie }), body: { subscription: SUB } }, r);
revoked = true;
PU._setClock(() => new Date("2026-11-04T00:20:00Z"));
r = res();
await cron(cronReq(), r);
ok("구글에서 권한을 뺐으면 기록을 지운다(토큰도 함께)", r.json().removed === 1 && !mem.has(id));
revoked = false;

// 지금 한 번 받아 보기 · 끄기
r = res();
await subscribe({ ...req({ method: "POST", cookie: sessCookie }), body: { subscription: SUB } }, r);
const tst = load("push/test.js");
r = res();
await tst({ ...req({ method: "POST", cookie: sessCookie }), body: { endpoint: SUB.endpoint } }, r);
ok("[지금 받아 보기] — 바로 보내고 내용도 돌려준다", r.statusCode === 200 && r.json().title.includes("오늘 브리핑")
   && pushed.at(-1).payload.tag === "brief-test");
r = res();
await load("push/unsubscribe.js")({ ...req({ method: "POST" }), body: { endpoint: SUB.endpoint } }, r);
ok("[알림 끄기] — 기록을 지운다", r.statusCode === 200 && !mem.has(id));
const empty = PU.compose(PU.kst(CLOCK), { events: [], tasks: [], sheet: null, news: null });
ok("아무것도 없는 날은 인사 한 줄", empty.body.endsWith("좋은 하루 보내세요!"), empty.body);

console.log("\n[8-1b] v1.41 — 뉴스 문서가 JSON(매일 아침 Claude 예약 작업이 쓰는 모양)");
const NEWS_J = { title: "오늘의 뉴스 · 2026-11-30 (월)", date: "2026-11-30", items: [
  { title: "가상 뉴스 A", sentiment: "호재" }, { title: "가상 뉴스 B", sentiment: "중립" },
  { title: "가상 뉴스 C", sentiment: "?" }, { title: "", sentiment: "악재" }] };
const newsT = PU.titlesFrom("﻿" + JSON.stringify(NEWS_J, null, 2).replace(/\n/g, "\r\n"));
ok("문서 글이 JSON 이면 그 항목들(문서 내보내기의 BOM · 줄바꿈 그대로)", newsT.length === 2 && newsT[0].tone === "호재"
   && newsT[0].title === "가상 뉴스 A" && newsT[1].tone === "중립", JSON.stringify(newsT));
ok("배열만 있어도(제미나이가 11/2 에 쓴 모양)", PU.titlesFrom(JSON.stringify(NEWS_J.items)).length === 2);
ok("예전 표 문서는 예전처럼", PU.titlesFrom("**호재**\n**제목 X**\n본문").length === 1);
ok("깨진 JSON 은 예전 방식으로 읽는다(제목 없음)", PU.titlesFrom("{\"items\": [").length === 0);

console.log("\n[8-2] 금요일 주간 보고 알림 — 금 17시대 한 번 · 누르면 주간 요약에서 [복사]");
r = res();
await subscribe({ ...req({ method: "POST", cookie: sessCookie }), body: { subscription: SUB } }, r);
const weekly = load("push/weekly.js");
const sentBefore = pushed.length;
PU._setClock(() => new Date("2026-11-05T08:10:00Z"));      // 한국 목 17:10 — 금요일이 아니다
r = res();
await weekly(cronReq(), r);
ok("금요일이 아니면 안 보낸다", r.json().skipped === "time" && pushed.length === sentBefore);
PU._setClock(() => new Date("2026-11-06T07:30:00Z"));      // 한국 금 16:30 — 아직
r = res();
await weekly(cronReq(), r);
ok("16:50 전이면 안 보낸다", r.json().skipped === "time");
PU._setClock(() => new Date("2026-11-06T08:10:00Z"));      // 한국 금 17:10
r = res();
await weekly(cronReq(), r);
ok("금요일 17시대 첫 예약 작업에 보낸다", r.json().sent === 1 && pushed.length === sentBefore + 1,
   JSON.stringify(r.json()));
const wk = pushed.at(-1).payload;
ok("제목 — 날짜와 '이번 주 실적'", wk.title === "📊 11/6(금) 이번 주 실적", wk.title);
const wl = wk.body.split("\n");
ok("첫 줄 — 이번 주 출고·계약·수수료", wl[0] === "출고 2 · 계약 1 · 수수료 500,000원", wl[0]);
ok("출고한 고객", wl.includes("🚗 김상현, 이수진"), wk.body);
ok("누르면 주간 요약 화면 · 주마다 꼬리표", wk.url === "./#/customers/week" && wk.tag === "weekly-2026-11-02",
   wk.url + " " + wk.tag);
ok("[복사] 안내", wl.at(-1).includes("[복사]"));
PU._setClock(() => new Date("2026-11-06T09:20:00Z"));      // 한국 금 18:20 — 두 번째 예약 작업
r = res();
await weekly(cronReq(), r);
ok("같은 주 두 번째는 건너뛴다", r.json().sent === 0 && pushed.length === sentBefore + 1);
ok("아침 브리핑 기록(하루 한 번)과 따로 센다", mem.get(id).rec.lastWeekly === "2026-11-02");
PU._setClock(() => new Date("2026-11-07T00:10:00Z"));      // 한국 토 09:10 — 아침 브리핑은 그대로 간다
r = res();
await cron(cronReq(), r);
ok("주간 보고를 보낸 뒤에도 아침 브리핑은 따로 간다", r.json().sent === 1);

console.log("\n[8-3] v1.83 — 화면과 같은 시트 · 못 읽음 알림 · 사용 제한 · 여러 폰 함께 · 보냄 기록");
{
  const M = require(join(ROOT, "api", "_members.js"));     // 알림 서버가 쓰는 바로 그것(새로 읽지 않는다)
  const roles = { admins: {}, blocked: {} };
  M._test.setStore({ async get(k) { return k === "_roles" ? roles : null; }, async put() {}, async list() { return []; } });
  const base = globalThis.fetch;
  let F = {}, sheetFail = false, cfgFail = "", slow = 0;
  const seen = [];
  globalThis.fetch = async (url, init = {}) => {
    const u = decodeURIComponent(String(url));
    const m = u.match(/name='([^']+)'/);
    if (u.includes("spaces=appDataFolder") && m) {
      if (cfgFail === m[1]) return { ok: false, status: 500, headers: new Map(), json: async () => ({}), text: async () => "" };
      return J({ files: F[m[1]] ? [{ id: "X-" + m[1] }] : [] });
    }
    const f = u.match(/\/files\/X-([^?]+)\?alt=media/);
    if (f) return T(JSON.stringify(F[f[1]]));
    if (u.includes("values:batchGet")) {
      seen.push(u.match(/spreadsheets\/([^/]+)\//)[1] + "|" + u.match(/ranges='([^']+)'/)[1]);
      if (sheetFail) return { ok: false, status: 500, headers: new Map(), json: async () => ({}), text: async () => "" };
      if (slow) await new Promise((ok2) => setTimeout(ok2, slow));
    }
    return base(url, init);
  };
  const pcf = (id, at) => ({ updatedAt: at, times: { "plan_cfg.json": at }, files: { "plan_cfg.json": JSON.stringify({ sheetId: id, sheetName: "피시탭" }) } });
  const web = (id, at) => ({ sheetId: id, sheetTab: "웹탭", updatedAt: at });
  F = { "planner_web.json": web("OLD", "2026-10-01T00:00:00Z"), "planner_sync.json": pcf("NEW", "2026-10-30T00:00:00Z") };
  let b = await PU.buildBrief("at", CLOCK);
  ok("시트를 PC 에서 나중에 바꿨으면 그 시트로(예전엔 웹앱 파일이 늘 먼저)", seen.at(-1) === "NEW|피시탭", seen.at(-1));
  F["account_settings.json"] = { v: 1, sheet: { id: "ACCT", tab: "계정탭" } };
  b = await PU.buildBrief("at", CLOCK);
  ok("계정 설정 파일이 언제나 먼저 — 웹에서만 정한 계정도", seen.at(-1) === "ACCT|계정탭", seen.at(-1));
  ok("다 읽었으면 '못 읽음' 줄이 없다", !b.body.includes("못 읽음"), b.body);
  sheetFail = true;
  b = await PU.buildBrief("at", CLOCK);
  ok("고객 시트를 못 읽었으면 그렇다고 알린다", b.body.includes("⚠️ 고객 시트 못 읽음") && !b.body.includes("출고 0"), b.body);
  sheetFail = false;
  F = { "planner_sync.json": pcf("NEW", "2026-10-30T00:00:00Z") };
  cfgFail = "planner_sync.json";
  b = await PU.buildBrief("at", CLOCK);
  ok("설정을 못 읽은 것도 '시트를 안 정함' 으로 보지 않는다", b.body.includes("고객 시트 못 읽음"), b.body);
  let threw = false;
  try { await PU.buildWeekly("at", CLOCK); } catch (e) { threw = true; }
  ok("주간 보고는 설정을 못 읽으면 보내지 않고 다음 예약 작업에 다시", threw);
  cfgFail = "";
  F = {};
  b = await PU.buildBrief("at", CLOCK);
  ok("시트를 정하지 않은 계정에는 '못 읽음' 을 붙이지 않는다", !b.body.includes("못 읽음"), b.body);

  // 구독 — '보냄' 기록 · 계정 바뀜 · 사용 제한
  mem.clear();
  r = res();
  await subscribe({ ...req({ method: "POST", cookie: sessCookie }), body: { subscription: SUB } }, r);
  const who = mem.get(id).rec.email;
  ok("구독하면 누구 계정의 알림인지 답한다", r.json().email === who && who.length > 3, r.json().email);
  mem.get(id).rec.last = "2026-11-06"; mem.get(id).rec.lastWeekly = "2026-11-02";
  r = res();
  await subscribe({ ...req({ method: "POST", cookie: sessCookie }), body: { subscription: SUB } }, r);
  ok("앱을 다시 열어 새로 알려도 '보냄' 기록이 남는다(주간 보고 두 번 방지)",
     mem.get(id).rec.last === "2026-11-06" && mem.get(id).rec.lastWeekly === "2026-11-02");
  mem.get(id).rec.email = "before@example.com";
  r = res();
  await subscribe({ ...req({ method: "POST", cookie: sessCookie }), body: { subscription: SUB } }, r);
  ok("폰의 계정이 바뀌면 새 계정 것으로(보냄 기록은 새로)", mem.get(id).rec.email === who && !mem.get(id).rec.last);
  roles.blocked[who.toLowerCase()] = { at: "x" };
  PU._setClock(() => new Date("2026-11-09T00:10:00Z"));
  const n0 = pushed.length;
  r = res();
  await cron(cronReq(), r);
  ok("사용 제한된 계정에는 보내지 않는다(기록은 남겨 풀면 다시)", r.json().sent === 0 && pushed.length === n0 && mem.has(id)
     && !mem.get(id).rec.last, JSON.stringify(r.json()));
  r = res();
  await tst({ ...req({ method: "POST", cookie: sessCookie }), body: { endpoint: SUB.endpoint } }, r);
  ok("[지금 받아 보기] 도 막는다(403)", r.statusCode === 403 && pushed.length === n0);
  r = res();
  await subscribe({ ...req({ method: "POST", cookie: sessCookie }), body: { subscription: SUB } }, r);
  ok("새로 켜는 것도 막고 남은 기록을 지운다", r.statusCode === 403 && !mem.has(id));
  roles.blocked = {};

  // 여러 폰 — 함께 보낸다
  for (let i = 0; i < 14; i++) {
    mem.set("many" + i, { rec: { sub: SUB, rt: "rt-1", email: `p${i}@example.com`, last: "" }, etag: "m" + i });
  }
  F = { "account_settings.json": { v: 1, sheet: { id: "S", tab: "미출고차량" } } };
  slow = 120;
  const t0 = Date.now();
  r = res();
  await cron(cronReq(), r);
  const took = Date.now() - t0;
  ok("폰 14대 — 모두 한 번씩, 몇 대씩 함께(한 대씩이면 1.7초)", r.json().sent === 14 && took < 1200, took + "ms " + JSON.stringify(r.json()));
  // 한 폰이 너무 오래 걸리면 그 폰만 다음으로
  for (const k of [...mem.keys()]) mem.delete(k);
  mem.set("late", { rec: { sub: SUB, rt: "rt-1", email: "l@example.com", last: "" }, etag: "z" });
  cron._itemMs(60);
  const n1 = pushed.length;
  r = res();
  await cron(cronReq(), r);
  await new Promise((ok2) => setTimeout(ok2, 300));
  ok("오래 걸리는 폰은 멈추고 다음 예약 작업에(뒤늦게 보내지도 않는다)", r.json().failed === 1 && pushed.length === n1
     && !mem.get("late").rec.last, JSON.stringify(r.json()));
  cron._itemMs(15000);
  slow = 0;
  mem.clear();
  globalThis.fetch = base;
  M._test.setStore(null);
  const vj = JSON.parse(readFileSync(join(ROOT, "vercel.json"), "utf-8"));
  ok("배포 건너뛰기 — 지난 배포 이후 전체를 본다(여러 커밋을 한 번에 올려도)",
     vj.ignoreCommand.includes("${VERCEL_GIT_PREVIOUS_SHA:-HEAD^}") && vj.ignoreCommand.length <= 256);
}

console.log("\n[업데이트 우회 길] 저장소가 비공개가 돼도 PC 가 새 판을 받는다(api/update.js — v1.32)");
{
  const TOKEN = "t-" + randomBytes(8).toString("hex");
  const rels = [
    { tag_name: "kb-v1.9.0", name: "업무자료검색 1.9.0", body: "kb", assets: [{ name: "kbsearch.exe", url: "https://api.github.com/repos/x/assets/22", size: 20 }] },
    { tag_name: "v9.9.9-rc", name: "시험판", prerelease: true, assets: [{ name: "a.exe", url: "u" }] },
    { tag_name: "v1.32.0", name: "일정관리기 1.32.0", body: "· 고침", assets: [
      { name: "notes.txt", url: "n" }, { name: "default.exe", label: "일정관리기.exe", url: "https://api.github.com/repos/x/assets/11", size: 10 }] },
    { tag_name: "v1.31.3", name: "옛 판", assets: [{ name: "p.exe", url: "https://api.github.com/repos/x/assets/10" }] },
    { tag_name: "v1.0.0", draft: true, assets: [] },
  ];
  const seen = [];
  let listStatus = 200;
  const realFetch = globalThis.fetch;
  globalThis.fetch = async (url, init = {}) => {
    seen.push({ url: String(url), headers: init.headers || {}, redirect: init.redirect });
    if (String(url).includes("/releases?")) {
      return { ok: listStatus === 200, status: listStatus, json: async () => rels, headers: new Map() };
    }
    return { ok: false, status: 302, headers: new Map([["location", "https://objects.example/signed?sig=abc"]]) };
  };
  const call = async (url, method = "GET") => {
    const r = res();
    await load("update.js")(req({ method, url }), r);
    return r;
  };
  delete process.env.GITHUB_UPDATE_TOKEN;
  let u = await call("/api/update?app=planner");
  ok("토큰을 안 넣었으면 503 not_configured(PC 는 예전 안내 그대로) · 깃허브에 묻지 않는다",
     u.statusCode === 503 && u.json().error === "not_configured" && seen.length === 0);
  process.env.GITHUB_UPDATE_TOKEN = TOKEN;
  u = await call("/api/update?app=planner");
  const j = u.json();
  ok("일정관리기 — kb-v… · 시험판 · 초안을 빼고 가장 새 판", u.statusCode === 200 && j.tag === "v1.32.0" && j.notes === "· 고침", u.body);
  ok("내려받기 주소는 이 서버(판 번호까지 못 박아)", j.asset_url === "https://jyplanner.vercel.app/api/update?app=planner&dl=1&tag=v1.32.0", j.asset_url);
  ok("응답에 토큰이 없다 · 저장하지 않게(no-store)", !u.body.includes(TOKEN) && u.headers["cache-control"] === "no-store");
  ok("깃허브에는 토큰을 실어 묻는다", seen[0].headers.Authorization === "Bearer " + TOKEN && seen[0].url.includes("wodud1903-beep/planner/releases"));
  u = await call("/api/update?app=kb");
  ok("업무자료검색 — kb-v… 만", u.json().tag === "kb-v1.9.0" && u.json().asset_url.includes("app=kb&dl=1&tag=kb-v1.9.0"), u.body);
  u = await call("/api/update?app=이상한값");
  ok("모르는 app 은 일정관리기로", u.json().tag === "v1.32.0");
  seen.length = 0;
  u = await call("/api/update?app=planner&dl=1&tag=v1.32.0");
  ok("dl=1 — exe 자산(이름이 default.exe 여도 label 로 찾는다)을 깃허브가 서명한 주소로 302",
     u.statusCode === 302 && u.headers.location === "https://objects.example/signed?sig=abc"
     && seen[1].url.endsWith("/assets/11") && seen[1].headers.Accept === "application/octet-stream" && seen[1].redirect === "manual",
     JSON.stringify([u.statusCode, u.headers.location, seen[1] && seen[1].url]));
  ok("302 응답에도 토큰이 없다", !JSON.stringify(u.headers).includes(TOKEN) && !u.body.includes(TOKEN));
  u = await call("/api/update?app=planner&dl=1&tag=v1.31.3");
  ok("판을 못 박으면 그 판을(물어본 뒤 새 판이 나와도 본 것과 같은 파일)", seen.at(-1).url.endsWith("/assets/10"));
  u = await call("/api/update?app=planner&dl=1&tag=kb-v1.9.0");
  ok("다른 프로그램의 판은 주지 않는다", u.statusCode === 404 && u.json().error === "no_release");
  u = await call("/api/update?app=planner&tag=v0.0.1");
  ok("없는 판은 404", u.statusCode === 404);
  u = await call("/api/update?app=planner", "POST");
  ok("GET 만 받는다", u.statusCode === 405);
  listStatus = 401;
  u = await call("/api/update?app=planner");
  ok("토큰이 만료·잘못됐으면 502(PC 는 '확인 실패' 로 알고 다음에 다시)", u.statusCode === 502, String(u.statusCode));
  globalThis.fetch = async () => { throw new Error("net"); };
  u = await call("/api/update?app=planner");
  ok("깃허브에 못 닿으면 502", u.statusCode === 502 && u.json().error === "github");
  const src = readFileSync(join(ROOT, "api", "update.js"), "utf-8");
  ok("토큰은 환경 변수에서만 읽는다(소스·저장소에 없다)", src.includes("process.env.GITHUB_UPDATE_TOKEN")
     && !/ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}/.test(src));
  delete process.env.GITHUB_UPDATE_TOKEN;
  globalThis.fetch = realFetch;
}

console.log("\n[저장소] Supabase kv(2026-12-15) — 회원 · 폰 알림 구독을 잠근 글로만 보낸다");
{
  process.env.GOOGLE_CLIENT_SECRET = "test-secret";
  const KV = load("_kv.js");
  const db = new Map();                      // "ns/id" → {val, etag}
  const seen = [];
  let n = 0;
  KV._test.setCall(async (b) => {
    seen.push(b);
    const k = `${b.ns}/${b.id}`;
    if (b.op === "ping") return { ok: true };
    if (b.op === "get") return db.has(k) ? db.get(k) : { val: null, etag: "" };
    if (b.op === "put") {
      if (b.etag && (db.get(k) || {}).etag !== b.etag) throw new KV.KvError("kv 412 etag", 412);
      const etag = "E" + (++n); db.set(k, { val: b.val, etag }); return { etag };
    }
    if (b.op === "list") return { ids: [...db.keys()].filter((x) => x.startsWith(b.ns + "/")).map((x) => x.slice(b.ns.length + 1)) };
    if (b.op === "del") { db.delete(k); return { ok: true }; }
    throw new Error("op");
  });
  process.env.VERCEL = "1";
  const M = load("_members.js");
  M._test.setStore(null);
  M._test.setWho(async (t) => ({ "T-admin": "wodud1903@gmail.com", "T-staff": "staff@example.com" })[t] || "");
  const call = async (method, tok, body, qs = "") => {
    const r = res();
    await M({ method, url: "/api/members" + qs, headers: { authorization: tok ? "Bearer " + tok : "" }, body }, r);
    return r;
  };
  let r = await call("POST", "T-staff", { app: "planner", ver: "1.68.0" });
  ok("로그인 알림 → Supabase 에 한 줄", r.statusCode === 200 && [...db.keys()].some((k) => k.startsWith("members/")), r.statusCode);
  ok("보내는 글은 잠근 글 — 이메일이 그대로 안 보인다", [...db.values()].every((v) => !v.val.includes("staff@example.com")));
  r = await call("POST", "T-admin", { action: "admin", email: "staff@example.com" });
  ok("관리자 지정도 저장", r.statusCode === 200);
  r = await call("GET", "T-admin");
  const body = JSON.parse(r.body);
  ok("회원 목록에 보인다(관리자 표시까지)", r.statusCode === 200 && body.members.length === 1
     && body.members[0].email === "staff@example.com" && body.members[0].admin === true, r.body);
  // 웹 로그인(v1.72.0) — 프로그램 없이 웹에서만 쓰는 사람도 회원 목록에(토큰을 줄 때마다 서버가 직접)
  ok("웹 로그인 기록(touch) — 일정관리기 웹 · 업무자료검색 웹", await M.touch("Web@Example.com", "web") === true
     && await M.touch("web@example.com", "kbweb") === true);
  ok("touch 는 웹 둘만(PC 앱 이름 · 이상한 이메일은 안 쓴다)", await M.touch("web@example.com", "planner") === false
     && await M.touch("not-an-email", "web") === false && await M.touch("", "web") === false);
  r = await call("GET", "T-admin");
  const wm = JSON.parse(r.body).members.find((m) => m.email === "web@example.com");
  ok("…지점장 [새로고침] 에 바로 보인다(웹 · 업무자료검색 웹 따로)", r.statusCode === 200 && wm && wm.apps.web
     && wm.apps.kbweb && wm.apps.web.n === 1 && !wm.apps.planner, r.body);
  await M.touch("web@example.com", "web");
  r = await call("GET", "T-admin");
  ok("…다시 받으면 횟수 · 마지막이 갱신", JSON.parse(r.body).members.find((m) => m.email === "web@example.com").apps.web.n === 2);
  r = await call("POST", "T-staff", { app: "web", ver: "x" });
  ok("웹 이름으로 직접 알리기는 막는다(서버만 기록 — 400)", r.statusCode === 400);
  r = await call("GET", "T-admin", undefined, "?emails=1");
  ok("웹만 쓰는 사람은 숨은 게임 초대 목록에 없다(게임은 PC 에만)", r.statusCode === 200
     && !JSON.parse(r.body).emails.includes("web@example.com"), r.body);
  {
    const tk = readFileSync(join(ROOT, "api", "auth", "token.js"), "utf-8");
    const kt = readFileSync(join(ROOT, "api", "auth", "kb-token.js"), "utf-8");
    ok("토큰을 줄 때 기록 — token.js(web) · kb-token.js(kbweb) · 막힌 계정 확인 뒤",
       /await members\.touch\(sess\.email, "web"\)/.test(tk) && tk.indexOf("members.touch") > tk.indexOf(".blocked")
       && /await members\.touch\(sess\.email, "kbweb"\)/.test(kt) && kt.indexOf("members.touch") > kt.indexOf(".blocked"));
  }
  r = await call("GET", "T-staff", undefined, "?me=1");
  ok("내 상태도 Supabase 에서", r.statusCode === 200 && JSON.parse(r.body).admin === true);
  r = await call("GET", "", undefined, "?health=1");
  ok("저장소 확인(로그인 없이 · 기록은 안 내보낸다)", r.statusCode === 200 && r.body === JSON.stringify({ ok: true }));
  // 폰 알림 구독 — 같은 저장소 · 판(etag)이 다르면 쓰지 않는다
  const P = load("_push.js");
  const st = P.store();
  await st.put("sub1", { ep: "https://push.example/abc", last: "" });
  const cur = await st.get("sub1");
  ok("폰 알림 구독 읽기 · 쓰기", cur && cur.rec.ep === "https://push.example/abc" && cur.etag);
  let refused = false;
  try { await st.put("sub1", { ...cur.rec, last: "x" }, "옛판"); } catch (e) { refused = e.statusCode === 412; }
  ok("판이 다르면 쓰지 않는다(예약 작업이 두 번 보내지 않게)", refused);
  await st.put("sub1", { ...cur.rec, last: "y" }, cur.etag);
  ok("맞는 판이면 쓴다", (await st.get("sub1")).rec.last === "y");
  ok("목록 · 지우기", (await st.list()).includes("sub1") && (await st.del("sub1"), !(await st.list()).includes("sub1")));
  KV._test.setCall(async () => { throw new KV.KvError("kv 500 db", 500); });
  r = await call("GET", "T-admin");
  ok("Supabase 가 탈나면 빈 목록이 아니라 503", r.statusCode === 503);
  r = await call("GET", "", undefined, "?health=1");
  ok("저장소 확인도 503", r.statusCode === 503);
  KV._test.setCall(null);
  delete process.env.VERCEL;
  const kvSrc = readFileSync(join(ROOT, "supabase", "functions", "kv", "index.ts"), "utf-8");
  ok("kv 함수는 Vercel OIDC(이 프로젝트 · production)만 받는다",
     /owner:\$\{TEAM\}:project:\$\{PROJECT\}:environment:production/.test(kvSrc) && /jwtVerify/.test(kvSrc)
     && /const PROJECT = "jyplanner"/.test(kvSrc));
  const kvJs = readFileSync(join(ROOT, "api", "_kv.js"), "utf-8");
  ok("토큰은 부를 때마다 받는다(모듈 맨 위에서 받지 않는다)", /async function call[\s\S]*getVercelOidcToken\(\)/.test(kvJs));
}

console.log("\n[회원] 저장소가 멈추면(무료 한도 초과 · 2026-12-14) 빈 목록 · 권한 없음이 아니라 503");
{
  process.env.GOOGLE_CLIENT_SECRET = "test-secret";
  const M = load("_members.js");
  const T = M._test;
  const forbidden = () => Object.assign(new Error("Vercel Blob: Failed to fetch blob: 403 Forbidden"), { name: "BlobError" });
  T.setStore({ async get() { throw forbidden(); }, async put() { throw forbidden(); },
               async list() { return ["aaa.planner", "bbb.kb", "_roles"]; } });
  T.setWho(async (t) => ({ "T-admin": "wodud1903@gmail.com", "T-staff": "staff@example.com" })[t] || "");
  const call = async (method, tok, body, qs = "") => {
    const r = res();
    await M({ method, url: "/api/members" + qs, headers: { authorization: "Bearer " + tok }, body }, r);
    return r;
  };
  let r = await call("GET", "T-admin");
  ok("회원 목록 — 빈 목록이 아니라 503(store_down)", r.statusCode === 503 && /store_down/.test(r.body), r.statusCode);
  r = await call("GET", "T-staff", undefined, "?me=1");
  ok("내 상태 — '관리자 아님 · 제한 없음' 으로 답하지 않고 503(앱은 마지막 상태를 지킨다)", r.statusCode === 503);
  r = await call("POST", "T-staff", { app: "planner", ver: "1.68.0" });
  ok("로그인 알림도 503(500 으로 터지지 않는다)", r.statusCode === 503);
  ok("웹 로그인 확인은 막지 않는다(못 읽으면 통과 — 예전 그대로)", (await M.check("staff@example.com")).blocked === false);
  T.setStore({ async get(id) { const e = new Error("not found"); e.statusCode = 404; if (id === "_roles") throw e; return null; },
               async put() {}, async list() { return []; } });
  r = await call("GET", "T-admin");
  ok("처음(아무 기록 없음)은 그대로 빈 목록 200", r.statusCode === 200, r.statusCode);
  T.setStore(null);
}

console.log("\n[회원] v1.37 — PC 앱에 로그인한 계정 목록 · 관리자만 본다");
{
  process.env.GOOGLE_CLIENT_SECRET = "test-secret";
  const M = load("_members.js");
  const T = M._test;
  const box = new Map();
  T.setStore({ async get(id) { return box.has(id) ? JSON.parse(box.get(id)) : null; },
               async put(id, rec) { box.set(id, JSON.stringify(rec)); },
               async list() { return [...box.keys()]; } });
  const tokens = { "T-staff": "staff@example.com", "T-admin": "wodud1903@gmail.com", "T-other": "kim@example.com" };
  T.setWho(async (t) => tokens[t] || "");
  let clock = Date.parse("2026-11-27T01:00:00Z");
  T.setClock(() => new Date(clock));
  const call = async (method, tok, body) => {
    const r = res();
    await M({ method, url: "/api/members", headers: { authorization: tok ? "Bearer " + tok : "" }, body }, r);
    return r;
  };
  let r = await call("POST", "", { app: "planner", ver: "1.37.0" });
  ok("토큰이 없으면 401(기록 안 함)", r.statusCode === 401 && box.size === 0);
  r = await call("POST", "T-bad", { app: "planner" });
  ok("구글이 모르는 토큰도 401", r.statusCode === 401 && box.size === 0);
  r = await call("POST", "T-staff", { app: "planner", ver: "1.37.0", email: "fake@evil.com" });
  ok("로그인 기록 — 이메일은 구글이 확인한 것(보낸 이메일은 무시)", r.statusCode === 200 && box.size === 1
     && [...box.values()][0].includes("staff@example.com") && ![...box.values()][0].includes("fake@evil.com"));
  clock += 3600e3;
  await call("POST", "T-staff", { app: "kb", ver: "1.10.0" });
  await call("POST", "T-staff", { app: "planner", ver: "1.37.0" });
  await call("POST", "T-other", { app: "kb", ver: "1.10.0" });
  r = await call("POST", "T-staff", { app: "hack" });
  ok("모르는 앱 이름은 400", r.statusCode === 400);
  r = await call("GET", "T-staff");
  ok("관리자가 아니면 목록을 못 본다(403)", r.statusCode === 403);
  r = await call("GET", "T-admin");
  const m = r.json().members || [];
  const st = m.find((x) => x.email === "staff@example.com");
  ok("관리자는 목록을 본다 — 앱마다 처음 · 마지막 · 판 · 횟수",
     r.statusCode === 200 && m.length === 2 && st.apps.planner.n === 2 && st.apps.kb.ver === "1.10.0"
     && st.apps.planner.first === "2026-11-27T01:00:00.000Z" && st.apps.planner.last === "2026-11-27T02:00:00.000Z",
     JSON.stringify(m).slice(0, 200));
  // PC 를 켜면 두 프로그램이 같은 순간 알린다 — 한쪽이 다른 쪽을 덮어 목록에서 빠지면 안 된다(v1.38)
  const slow = new Map();
  T.setStore({ async get(id) { await new Promise((ok_) => setTimeout(ok_, 5)); return slow.has(id) ? JSON.parse(slow.get(id)) : null; },
               async put(id, rec) { await new Promise((ok_) => setTimeout(ok_, 5)); slow.set(id, JSON.stringify(rec)); },
               async list() { return [...slow.keys()]; } });
  // v1.37 에 쓴 묶음 파일(앱 둘을 한 파일에)
  const crypto = await import("node:crypto");
  const hid = (e) => crypto.createHash("sha256").update(e).digest("hex").slice(0, 32);
  slow.set(hid("kim@example.com"), JSON.stringify({ email: "kim@example.com",
    apps: { planner: { first: "2026-11-20T00:00:00.000Z", last: "2026-11-26T00:00:00.000Z", ver: "1.37.0", n: 4 } } }));
  await Promise.all([call("POST", "T-staff", { app: "planner", ver: "1.38.0" }), call("POST", "T-staff", { app: "kb", ver: "1.11.0" })]);
  await call("POST", "T-other", { app: "planner", ver: "1.38.0" });
  r = await call("GET", "T-admin");
  const m2 = r.json().members || [];
  const st2 = m2.find((x) => x.email === "staff@example.com");
  const kim = m2.find((x) => x.email === "kim@example.com");
  ok("같은 순간 두 앱이 알려도 둘 다 남는다(앱마다 따로 저장)", st2 && st2.apps.planner && st2.apps.kb
     && st2.apps.kb.ver === "1.11.0", JSON.stringify(m2).slice(0, 300));
  ok("예전(v1.37) 묶음 파일도 읽고 · 처음 날 · 횟수를 이어 받는다", m2.length === 2 && kim.apps.planner.first === "2026-11-20T00:00:00.000Z"
     && kim.apps.planner.n === 5 && kim.apps.planner.ver === "1.38.0", JSON.stringify(kim));
  ok("지점장 = PC config.OWNER_EMAIL · members.OWNER(두 앱 같은 파일)", (() => {
    const cfg = readFileSync(join(ROOT, "python", "planner", "config.py"), "utf-8");
    const mem = readFileSync(join(ROOT, "python", "planner", "members.py"), "utf-8");
    const a = (cfg.match(/OWNER_EMAIL = "([^"]+)"/) || [])[1];
    const b = (mem.match(/OWNER = "([^"]+)"/) || [])[1];
    return a === T.OWNER && b === T.OWNER;
  })());

  console.log("\n[회원-2] v1.40 — 사용 제한 · 관리자 지정(지점장만) · 내 상태 · 웹 토큰 막기");
  const box2 = new Map();
  T.setStore({ async get(id) { return box2.has(id) ? JSON.parse(box2.get(id)) : null; },
               async put(id, rec) { box2.set(id, JSON.stringify(rec)); },
               async list() { return [...box2.keys()]; } });
  const call2 = async (method, tok, body, qs = "") => {
    const rr = res();
    await M({ method, url: "/api/members" + qs, headers: { authorization: tok ? "Bearer " + tok : "" }, body }, rr);
    return rr;
  };
  await call2("POST", "T-staff", { app: "planner", ver: "1.40.0" });
  r = await call2("GET", "T-staff", undefined, "?me=1");
  ok("내 상태(?me=1) — 누구나 자기 것만", r.statusCode === 200
     && JSON.stringify(r.json()) === JSON.stringify({ email: "staff@example.com", owner: false, blocked: false, admin: false }),
     r.body);
  r = await call2("GET", "T-admin", undefined, "?me=1");
  ok("지점장은 늘 관리자 · 제한 없음", r.json().owner === true && r.json().admin === true && r.json().blocked === false);
  r = await call2("POST", "T-staff", { action: "block", email: "kim@example.com" });
  ok("지점장이 아니면 제한 · 지정을 못 한다(403)", r.statusCode === 403 && !box2.has("_roles"));
  r = await call2("POST", "T-admin", { action: "block", email: "Staff@Example.com " });
  ok("사용 제한 — 이메일은 소문자로 · 결과 상태", r.statusCode === 200 && r.json().status.blocked === true
     && r.json().status.email === "staff@example.com", r.body);
  ok("제한 목록은 회원 기록처럼 잠가서 저장(진짜 저장소는 put 에서 s.seal)", box2.has("_roles")
     && /async put\(id, rec\) \{ await kv\.put\("members", id, s\.seal\(rec\)\); \}/
       .test(readFileSync(join(ROOT, "api", "_members.js"), "utf-8")));
  r = await call2("GET", "T-staff", undefined, "?me=1");
  ok("제한된 계정 — 내 상태 blocked", r.json().blocked === true && r.json().admin === false);
  r = await call2("POST", "T-staff", { app: "kb", ver: "1.13.0" });
  ok("제한돼도 로그인 기록은 남고 답에 blocked", r.statusCode === 200 && r.json().blocked === true);
  for (const [act, em, want] of [["block", "wodud1903@gmail.com", "owner"], ["unadmin", "wodud1903@gmail.com", "owner"],
                                  ["block", "not-an-email", "bad"], ["hack", "kim@example.com", "bad"]]) {
    r = await call2("POST", "T-admin", { action: act, email: em });
    ok(`${act} ${em} → 400 ${want}`, r.statusCode === 400 && r.json().error === want, r.body);
  }
  r = await call2("POST", "T-admin", { action: "admin", email: "kim@example.com" });
  ok("관리자로 지정", r.statusCode === 200 && r.json().status.admin === true);
  r = await call2("GET", "T-other", undefined, "?me=1");
  ok("…그 계정의 내 상태 admin", r.json().admin === true && r.json().blocked === false);
  await call2("POST", "T-admin", { action: "block", email: "kim@example.com" });
  r = await call2("GET", "T-other", undefined, "?me=1");
  ok("관리자를 제한하면 관리자도 풀린다", r.json().blocked === true && r.json().admin === false);
  await call2("POST", "T-admin", { action: "admin", email: "kim@example.com" });
  r = await call2("GET", "T-other", undefined, "?me=1");
  ok("다시 관리자로 지정하면 제한도 풀린다", r.json().blocked === false && r.json().admin === true);
  await call2("POST", "T-admin", { action: "unadmin", email: "kim@example.com" });
  r = await call2("GET", "T-other", undefined, "?me=1");
  ok("관리자 해제", r.json().admin === false);
  await call2("POST", "T-admin", { action: "block", email: "never@example.com" });
  r = await call2("GET", "T-admin");
  const ml = r.json().members || [];
  ok("목록 — 지점장 표시 · 줄마다 제한 · 관리자 · 로그인 기록이 없는 제한 계정도 · 제한 목록 파일은 빠진다",
     r.json().owner === "wodud1903@gmail.com" && ml.some((x) => x.email === "staff@example.com" && x.blocked)
     && ml.some((x) => x.email === "never@example.com" && x.blocked && JSON.stringify(x.apps) === "{}")
     && !ml.some((x) => !x.email || x.email.startsWith("_")), JSON.stringify(ml).slice(0, 300));
  // 숨은 오목(v1.50) 초대 고르기 — 로그인한 회원 누구나 · 일정관리기 회원만 · 나 · 제한된 계정은 뺀다
  await call2("POST", "T-admin", { app: "planner", ver: "1.50.0" });
  await call2("POST", "T-other", { app: "kb", ver: "1.18.0" });
  r = await call2("GET", "T-other", undefined, "?emails=1");
  ok("회원 이메일(?emails=1) — 지점장이 아니어도 · 제한된 계정 빼고", r.statusCode === 200
     && JSON.stringify(r.json()) === JSON.stringify({ emails: ["wodud1903@gmail.com"] }), r.body);
  r = await call2("GET", "T-admin", undefined, "?emails=1");
  ok("…업무자료검색만 쓰는 회원도 초대할 수 있다(두 앱 모두 숨은 게임, v1.59)", r.statusCode === 200
     && r.json().emails.includes("kim@example.com"), r.body);
  r = await call2("GET", "T-admin", undefined, "?emails=1");
  ok("…나는 목록에 없다", r.statusCode === 200 && !r.json().emails.includes("wodud1903@gmail.com"), r.body);
  r = await call2("GET", "T-staff", undefined, "?emails=1");
  ok("…제한된 계정은 못 받는다(403)", r.statusCode === 403, r.body);
  r = await call2("GET", "", undefined, "?emails=1");
  ok("…로그인 없이는 401", r.statusCode === 401);
  ok("check() — 웹 로그인 서버가 쓰는 판단", (await M.check("STAFF@example.com")).blocked === true
     && (await M.check("kim@example.com")).blocked === false && (await M.check("wodud1903@gmail.com")).owner === true);
  // 웹 토큰 — 제한된 계정은 토큰을 받지 못한다(구글에 묻기 전에 막는다)
  const TK = load("auth/token.js");
  r = res();
  await TK(req({ method: "POST", cookie: `${S.SESSION}=${S.seal({ rt: "rt-z", email: "staff@example.com" })}` }), r);
  ok("일정관리기 웹 토큰 → 403 blocked(로그인 쿠키는 그대로)", r.statusCode === 403 && r.json().error === "blocked"
     && r.json().email === "staff@example.com" && !r.cookies().length, r.body);
  const KT = load("auth/kb-token.js");
  r = res();
  await KT({ method: "POST", url: "/api/auth/kb-token", headers: {}, body: { h: S.sealKb({ rt: "rt-z", email: "staff@example.com" }) } }, r);
  ok("업무자료검색 웹 토큰(kb-token) → 403 blocked", r.statusCode === 403 && r.json().error === "blocked", r.body);
  await call2("POST", "T-admin", { action: "unblock", email: "staff@example.com" });
  ok("제한 풀기", (await M.check("staff@example.com")).blocked === false);
  T.setStore(null);
  delete process.env.BLOB_READ_WRITE_TOKEN; delete process.env.BLOB_STORE_ID;
  const M2 = load("_members.js");
  r = res();
  await M2({ method: "GET", url: "/api/members", headers: {} }, r);
  ok("저장소가 아직이면 503 no_store", r.statusCode === 503 && r.json().error === "no_store");
  // 함수 한도 — Vercel 무료는 한 배포에 서버 함수 12개까지(13개째에서 v1.37.0 웹 배포가 통째로 실패했다)
  const fnFiles = [];
  (function walk(d, base) {
    for (const n of readdirSync(d)) {
      const p = join(d, n);
      if (statSync(p).isDirectory()) walk(p, base + n + "/");
      else if (n.endsWith(".js") && !n.startsWith("_")) fnFiles.push(base + n);
    }
  })(join(ROOT, "api"), "");
  ok("서버 함수 12개 이하(무료 요금제 한도)", fnFiles.length <= 12, `${fnFiles.length}개: ${fnFiles.join(", ")}`);
  const vj = JSON.parse(readFileSync(join(ROOT, "vercel.json"), "utf-8"));
  ok("/api/members 는 api/update 로 이어 준다", (vj.rewrites || []).some((x) => x.source === "/api/members"
     && x.destination === "/api/update?route=members"));
  process.env.GOOGLE_CLIENT_SECRET = "test-secret";
  const MM = load("_members.js");
  MM._test.setStore({ async get() { return null; }, async put() {}, async list() { return []; } });
  MM._test.setWho(async (t) => (t === "T-admin" ? "wodud1903@gmail.com" : ""));
  const U = load("update.js");
  for (const url of ["/api/members", "/api/update?route=members"]) {
    const rr = res();
    await U({ method: "GET", url, headers: { authorization: "Bearer T-admin" } }, rr);
    ok(`update.js 가 회원 목록도 받는다(${url})`, rr.statusCode === 200 && Array.isArray(rr.json().members), rr.body);
  }
  MM._test.setStore(null);
  delete process.env.GOOGLE_CLIENT_SECRET;
}

console.log("\n[폰 알림] v1.41 — 카톡 매크로가 끝나거나 멈추면 PC 가 내 폰으로(/api/push/notify)");
{
  process.env.GOOGLE_CLIENT_SECRET = "test-secret";
  const PN = load("_push.js");
  const MN = load("_members.js");
  const NT = load("_notify.js");                  // 위 둘을 그대로 쓴다(require 캐시)
  const roles = new Map();
  MN._test.setStore({ async get(id) { return roles.has(id) ? JSON.parse(roles.get(id)) : null; },
                      async put(id, rec) { roles.set(id, JSON.stringify(rec)); }, async list() { return [...roles.keys()]; } });
  const toks = { "T-me": "me@example.com", "T-bad": "bad@example.com" };
  MN._test.setWho(async (t) => toks[t] || "");
  const subs = new Map([
    ["a1", { rec: { email: "me@example.com", sub: { endpoint: "https://push.example/a1" } } }],
    ["a2", { rec: { email: "ME@example.com", sub: { endpoint: "https://push.example/a2" } } }],
    ["b1", { rec: { email: "other@example.com", sub: { endpoint: "https://push.example/b1" } } }],
    ["gone", { rec: { email: "me@example.com", sub: { endpoint: "https://push.example/gone" } } }],
  ]);
  PN._setStore({ async get(id) { return subs.get(id) || null; }, async list() { return [...subs.keys()]; },
                 async del(id) { subs.delete(id); }, async put() {} });
  const pushedN = [];
  PN._setSend(async (sub, payload) => {
    if (sub.endpoint.endsWith("/gone")) { const e = new Error("gone"); e.statusCode = 410; throw e; }
    pushedN.push({ to: sub.endpoint, payload });
  });
  const callN = async (tok, body, method = "POST") => {
    const rr = res();
    await NT({ method, url: "/api/push/notify", headers: { authorization: tok ? "Bearer " + tok : "" }, body }, rr);
    return rr;
  };
  let rn = await callN("", { title: "x" });
  ok("토큰이 없으면 401 — 아무에게도 안 보낸다", rn.statusCode === 401 && pushedN.length === 0);
  rn = await callN("T-zzz", { title: "x" });
  ok("구글이 모르는 토큰도 401", rn.statusCode === 401 && pushedN.length === 0);
  rn = await callN("T-me", {}, "GET");
  ok("POST 만", rn.statusCode === 405);
  rn = await callN("T-me", { title: "카톡 매크로 — 정상 종료", body: "성공 48 · 건너뜀 2 · 처리 50건 · 사무실PC" });
  const to = pushedN.map((x) => x.to).sort();
  ok("내 계정 폰에만(대소문자 상관없이) — 남의 폰엔 안 간다", rn.statusCode === 200 && rn.json().sent === 2
     && to.join() === "https://push.example/a1,https://push.example/a2", JSON.stringify(rn.json()) + " " + to.join());
  ok("알림 글 · 묶음표(macro) · 누르면 앱 첫 화면", pushedN[0].payload.title === "카톡 매크로 — 정상 종료"
     && pushedN[0].payload.body.startsWith("성공 48") && pushedN[0].payload.tag === "macro"
     && pushedN[0].payload.url === "#/agenda");
  ok("폰이 버린 알림 주소(410)는 지운다", !subs.has("gone"));
  pushedN.length = 0;
  rn = await callN("T-me", { title: "가".repeat(200), body: "나\n\n다   라" });
  ok("너무 긴 제목은 자르고 줄바꿈은 한 칸으로", rn.statusCode === 200 && pushedN[0].payload.title.length === 60
     && pushedN[0].payload.body === "나 다 라");
  pushedN.length = 0;
  roles.set("_roles", JSON.stringify({ admins: {}, blocked: { "bad@example.com": "2026-11-29T00:00:00Z" } }));
  rn = await callN("T-bad", { title: "x" });
  ok("사용 제한된 계정은 403", rn.statusCode === 403 && pushedN.length === 0, rn.body);
  PN._setStore(null);
  const env = { ...process.env };
  delete process.env.BLOB_READ_WRITE_TOKEN; delete process.env.BLOB_STORE_ID;
  rn = await callN("T-me", { title: "x" });
  ok("저장소 준비 전이면 503", rn.statusCode === 503, rn.body);
  Object.assign(process.env, env);
  const U2 = load("update.js");
  for (const url of ["/api/push/notify", "/api/update?route=notify"]) {
    const rr = res();
    await U2({ method: "POST", url, headers: { authorization: "" }, body: {} }, rr);
    ok(`update.js 가 폰 알림도 받는다(${url})`, rr.statusCode === 401, rr.body);
  }
  const vj2 = JSON.parse(readFileSync(join(ROOT, "vercel.json"), "utf-8"));
  ok("/api/push/notify 는 api/update 로 이어 준다", (vj2.rewrites || []).some((x) => x.source === "/api/push/notify"
     && x.destination === "/api/update?route=notify"));
  ok("함수 파일을 새로 만들지 않았다(_notify.js 는 밑줄)", !readdirSync(join(ROOT, "api", "push")).includes("notify.js"));
  MN._test.setStore(null);
  MN._test.setWho(null);
  delete process.env.GOOGLE_CLIENT_SECRET;
}

// ---------------------------------------------------------------- v1.64.3 우리 앱 토큰만
{
  const req = createRequire(import.meta.url);
  const MW = req(join(ROOT, "api", "_members.js"));
  MW._test.setWho(null);
  const realFetch = globalThis.fetch;
  const infos = {
    "T-pc": { azp: "593737105209-fs5uf4btuvckv697uhnol9j6f36rj1ae.apps.googleusercontent.com", email: "Staff@Example.com", email_verified: "true" },
    "T-web": { aud: "593737105209-o24o5moa3k2lo3hqivkgl6stpogpqgnf.apps.googleusercontent.com", email: "web@example.com", email_verified: "true" },
    "T-other": { azp: "407408718192.apps.googleusercontent.com", email: "stranger@example.com", email_verified: "true" },
    "T-unverified": { azp: "593737105209-fs5uf4btuvckv697uhnol9j6f36rj1ae.apps.googleusercontent.com", email: "x@example.com", email_verified: "false" },
  };
  let asked = "";
  globalThis.fetch = async (url) => {
    asked = String(url);
    const t = new URL(url).searchParams.get("access_token");
    const j = infos[t];
    return { ok: !!j, json: async () => j || { error: "invalid_token" } };
  };
  ok("[aud] 구글 tokeninfo 에 묻는다", (await MW.who("T-pc")) === "staff@example.com" && asked.startsWith("https://oauth2.googleapis.com/tokeninfo"));
  ok("[aud] 웹 토큰도 받는다", (await MW.who("T-web")) === "web@example.com");
  ok("[aud] 남의 앱 토큰은 받지 않는다", (await MW.who("T-other")) === "");
  ok("[aud] 확인 안 된 이메일은 받지 않는다", (await MW.who("T-unverified")) === "");
  ok("[aud] 틀린 토큰", (await MW.who("T-bad")) === "");
  globalThis.fetch = realFetch;
  const pyId = (readFileSync(join(ROOT, "python", "planner", "config.py"), "utf-8").match(/GOOGLE_CLIENT_ID = "([^"]+)"/) || [])[1];
  const webId = (readFileSync(join(ROOT, "web", "js", "config.js"), "utf-8").match(/"(\d+-[\w]+\.apps\.googleusercontent\.com)"/) || [])[1];
  const omok = readFileSync(join(ROOT, "supabase", "functions", "omok", "index.ts"), "utf-8");
  ok("[aud] 클라이언트 ID 가 PC · 웹 설정과 같다", MW.CLIENT_IDS.has(pyId) && MW.CLIENT_IDS.has(webId) && MW.CLIENT_IDS.size === 2);
  ok("[aud] 게임 서버도 같은 ID 만 받는다", omok.includes(pyId) && omok.includes(webId) && omok.includes("tokeninfo"));
}

console.log(fails ? `\n${fails}건 실패` : "\n전부 통과");
process.exit(fails ? 1 : 0);
