// 웹앱을 진짜 브라우저(headless Chromium)로 띄워 확인한다.
//   NODE_PATH=/opt/node22/lib/node_modules PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers \
//     node web/verify/verify_web.mjs
import { createRequire } from "node:module";

// ⚠️ ESM 의 import 는 NODE_PATH 를 보지 않는다. 이 컨테이너의 playwright 는
//    전역(/opt/node22/lib/node_modules)에만 있어서 `import "playwright"` 가 죽는다.
//    CommonJS 의 require 는 NODE_PATH 를 보므로 이 길로 부른다.
//    (저장소에 npm 으로 깔아도 그대로 동작한다 — 그쪽이 먼저 잡힌다)
const { chromium } = createRequire(import.meta.url)("playwright");
// ⚠️ 검사는 늘 한국 시각으로 — 날짜를 만드는 이 검사(노드)와 브라우저의 '오늘' 이 달라지면
//    (UTC 에서 돌리면 한국 자정~오전 9시 사이) 날짜 검사가 하루씩 어긋나 빨개졌다.
//    브라우저는 이 프로세스의 TZ 를 물려받는다(따로 timezoneId 를 준 곳은 그대로).
process.env.TZ = "Asia/Seoul";
import { serve } from "./serve.mjs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { readFileSync, readdirSync, statSync, existsSync, mkdirSync } from "node:fs";
import { execFileSync, spawn } from "node:child_process";

const WEB = join(dirname(fileURLToPath(import.meta.url)), "..");
let fails = 0;
const ok = (name, cond, extra = "") => {
  console.log((cond ? "  OK  " : "  ** FAIL **  ") + name + (extra ? "  " + extra : ""));
  if (!cond) fails++;
};

// ---------------------------------------------------------------- 나눠 돌리기(v1.80)
// 절이 서른이 넘어 한 줄로 돌리면 3분이 넘는다. 서로 상관없는 절을 다섯 묶음으로 나눠 함께 돌린다 —
// 묶음마다 브라우저 · 서버(포트)가 따로다. 절을 하나만 보고 싶으면 WEB_ONLY=21,23 처럼 적는다.
const PARTS = 5;
// 재 본 시간(초) — 안 적은 절은 3 으로 본다. WEB_TIME=1 이면 절마다 걸린 시간을 적는다
const HEAVY = { 28: 75, 27: 16, 9: 8, 11: 9, "11-2": 9, 14: 9, 21: 13, "4-4": 9, "4-5": 6, 32: 9, 19: 8, 24: 6, 20: 5, 30: 9, 34: 10, 35: 22 };
const MAIN = ["3", "4", "4-2", "5", "6", "7", "8"];
const PART = Number(process.env.WEB_PART || 0);
if (!PART && !process.env.WEB_ONLY) {
  const me = fileURLToPath(import.meta.url);
  const runs = await Promise.all(Array.from({ length: PARTS }, (_, k) => new Promise((done) => {
    const c = spawn(process.execPath, [me], { env: { ...process.env, WEB_PART: String(k + 1) } });
    let out = "";
    c.stdout.on("data", (d) => { out += d; });
    c.stderr.on("data", (d) => { out += d; });
    c.on("close", (code) => done({ code, out }));
  })));
  for (const x of runs) console.log(x.out);
  const bad = runs.reduce((n, x) => n + (x.out.match(/\*\* (FAIL|페이지 오류) \*\*/g) || []).length, 0);
  const died = runs.filter((x) => x.code).length;
  console.log(bad || died ? `${bad}건 실패${died ? ` · ${died}묶음이 끝까지 못 갔거나 실패` : ""}` : "전부 통과 (묶음마다)");
  process.exit(bad || died ? 1 : 0);
}
const PORT = 8123 + PART;
const SECTIONS = [...readFileSync(fileURLToPath(import.meta.url), "utf-8").matchAll(/^if \(mine\("([\d-]+)"\)\)/gm)]
  .map((m) => m[1]);
const TEAM = new Map();                       // 절 → 묶음. 무거운 절부터 가장 한가한 묶음에
{
  const load = Array(PARTS).fill(0);
  const w = (n) => HEAVY[n] || 3;
  for (const n of MAIN) { TEAM.set(n, 1); load[0] += w(n); }
  for (const n of SECTIONS.filter((x) => !MAIN.includes(x)).sort((a, b) => w(b) - w(a))) {
    const k = load.indexOf(Math.min(...load));
    TEAM.set(n, k + 1);
    load[k] += w(n);
  }
}
let _t = Date.now(), _sec = "";
const lap = (n) => { if (_sec && process.env.WEB_TIME) console.log(`  @${_sec} ${((Date.now() - _t) / 1000).toFixed(1)}`); _sec = n; _t = Date.now(); };
const ONLY = (process.env.WEB_ONLY || "").split(",").filter(Boolean);
function mine(n) {
  const go = ONLY.length ? ONLY.includes(n) || (MAIN.includes(n) && ONLY.some((x) => MAIN.includes(x))) : TEAM.get(n) === PART;
  if (go) lap(n);
  return go;
}

// ---------------------------------------------------------------- 정적 검사
console.log("\n[1] 경로 — Pages 는 /planner/ 하위다");
const files = [];
(function walk(d, base = "") {
  for (const n of readdirSync(d)) {
    if (n === "verify" || n === "node_modules") continue;
    const p = join(d, n);
    if (statSync(p).isDirectory()) walk(p, base + n + "/");
    else files.push(base + n);
  }
})(WEB);
const texts = files.filter((f) => /\.(html|js|css|webmanifest|json)$/.test(f));
let absBad = [];
for (const f of texts) {
  const s = readFileSync(join(WEB, f), "utf-8");
  for (const m of s.matchAll(/(?:src|href)="(\/[^/][^"]*)"/g)) absBad.push(`${f}: ${m[1]}`);
}
ok("절대경로(src=\"/…\")가 없다", absBad.length === 0, absBad.join(", "));
const mani = JSON.parse(readFileSync(join(WEB, "manifest.webmanifest"), "utf-8"));
ok("매니페스트 start_url/scope 가 상대경로", mani.start_url === "./" && mani.scope === "./");
ok("아이콘 192·512·maskable 이 다 있다",
   mani.icons.length === 3 && mani.icons.some((i) => i.purpose === "maskable"));
ok("한국어로 표시된다", mani.lang === "ko" && mani.display === "standalone");

console.log("\n[2] 프리캐시 목록이 실제 파일과 맞는지");
const sw = readFileSync(join(WEB, "sw.js"), "utf-8");
const pre = [...sw.matchAll(/"(\.\/[^"]+)"/g)].map((m) => m[1].slice(2)).filter((x) => x);
const onDisk = new Set(files);
const missing = pre.filter((p) => p && p !== "" && p !== "CHANGELOG.md" && !onDisk.has(p));
ok("프리캐시에 적힌 파일이 전부 있다", missing.length === 0, missing.join(", "));
// sw.js 와 version.json 은 일부러 뺀다.
//   sw.js  — 서비스워커 자신. 브라우저가 캐시를 거치지 않고 직접 받아야
//            새 판으로 갈아탈 수 있다. 캐시에 넣으면 영영 옛 워커에 갇힌다.
//   version.json — 매번 no-store 로 찍어 보는 파일이라 캐시하면 뜻이 없다.
const SELF = new Set(["sw.js", "version.json"]);
const notPre = texts.filter((f) => !pre.includes(f) && !SELF.has(f));
ok("모든 파일이 프리캐시에 올라 있다", notPre.length === 0, notPre.join(", "));

// ---------------------------------------------------------------- 브라우저
const s = await serve(WEB, { port: PORT, build: "A" });
let ctx, p, s2 = s;             // [3]~[8] 은 한 화면을 이어 쓴다(그래서 늘 같은 묶음에서 돈다)
const browser = await chromium.launch();
// 물리지 않은 구글 API 는 빈 답(200 {})으로 — 진짜 구글로 나가면 가짜 토큰이라 401 이
// 오고, 앱은 401 을 받으면 **토큰을 버리고** 새로 받으므로(그래야 맞다) 검사가 엉뚱하게
// 로그아웃된다. 맨 먼저 걸어 두므로 각 절이 건 것이 늘 이긴다(나중에 건 것이 먼저).
{
  const open = browser.newContext.bind(browser);
  browser.newContext = async (o) => {
    const c = await open(o);
    await c.route(/^https:\/\/[a-z]+\.googleapis\.com\//, (r) => r.fulfill({ json: {} }));
    return c;
  };
}

// 앱이 뜨기 전에 IndexedDB 에 미리 넣어 둔다(시트 주소·서류 폴더·계정).
// 기본 시트 주소를 없앴으므로 검사도 '정해 둔 상태' 를 만들어야 한다.
function seed(ctx, rec) {
  return ctx.addInitScript((r) => {
    const req = indexedDB.open("planner", 1);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains("meta")) db.createObjectStore("meta");
      if (!db.objectStoreNames.contains("data")) db.createObjectStore("data");
      if (!db.objectStoreNames.contains("recent")) db.createObjectStore("recent", { keyPath: "uid" });
    };
    req.onsuccess = () => {
      const t = req.result.transaction("meta", "readwrite").objectStore("meta");
      for (const [k, v] of Object.entries(r)) t.put(v, k);
    };
  }, rec);
}

async function page(ctx) {
  const p = await ctx.newPage();
  p.on("pageerror", (e) => { console.log("  ** 페이지 오류 **", e.message); fails++; });
  return p;
}

if (mine("3")) {
console.log("\n[3] 뜬다 · 화면이 그려진다");
ctx = await browser.newContext();
// 진짜 구글 로그인 스크립트는 막는다 — 받아지는 날엔 조용한 로그인 시도가 창을
// 띄우고 몇 초씩 잡아먹어 화면 검사가 들쭉날쭉했다(다른 절들도 이렇게 막는다).
await ctx.route("**/accounts.google.com/**", (r) => r.abort());
p = await page(ctx);
const reqs = [];
p.on("request", (r) => reqs.push(r.url()));
await p.goto(s.url, { waitUntil: "networkidle" });
ok("탭 여섯 개가 보인다(v1.35 — [정보] 는 오른쪽 위 단추로)", (await p.locator("nav.tabs a").count()) === 6);
ok("아래 메뉴에 [정보] 가 없다", (await p.locator('nav.tabs a[data-tab="/about"]').count()) === 0);
ok("로그인 전 — 오른쪽 위 (i) 단추가 정보 화면으로", (await p.locator("#infobtn").getAttribute("href")) === "#/about"
   && await p.locator("#infobtn").isVisible());
ok("주소만 치면 일정 화면이다",
   (await p.locator('nav.tabs a[data-tab="/agenda"][aria-current="page"]').count()) === 1,
   await p.evaluate(() => location.hash));
ok("제목이 나온다", (await p.locator("header h1").textContent()).includes("일정관리기"));
// 로그인 서버(/api/)는 검사 서버에서 일부러 503(설정 전)으로 답한다 — 파일이 아니다
const b404 = reqs.filter((u) => u.startsWith("http://localhost") && !u.includes("gsi")
                              && !u.includes("/api/"));
const statuses = await Promise.all(b404.map(async (u) => (await p.request.get(u)).status()));
ok("불러온 파일이 전부 200 이다",
   statuses.every((x) => x === 200), statuses.filter((x) => x !== 200).join(","));
}

if (mine("4")) {
console.log("\n[4] 로그인 없이도 화면이 산다");
await p.click("#infobtn");
await p.waitForTimeout(400);
ok("정보 화면이 열린다", (await p.locator("#clog").count()) === 1);
await p.waitForFunction(() => document.querySelector("#clog details"), null, { timeout: 4000 })
  .catch(() => {});
const nsec = await p.locator("#clog details").count();
ok("변경 이력을 읽어 절로 나눈다", nsec > 50, nsec + "개 버전");
ok("첫 절이 펼쳐져 있다", await p.locator("#clog details[open]").count() === 1);
// 변경 이력은 "· 한 줄에 한 가지" 형식이다(■ 소제목은 쓰지 않는다 — CHANGELOG 맨 위 규칙).
ok("첫 절에 한 줄 요약이 보인다",
   ((await p.locator("#clog details[open]").textContent()) || "").includes("·"));
}

if (mine("4-2")) {
  console.log("\n[4-2] 주소만 치면 늘 일정 화면 — 마지막에 보던 화면으로 가지 않는다");
  const pR = await page(ctx);
  await pR.goto(s.url, { waitUntil: "networkidle" });
  ok("정보 화면을 본 뒤에도 주소만 치면 일정 화면이다",
     (await pR.locator('nav.tabs a[data-tab="/agenda"][aria-current="page"]').count()) === 1,
     await pR.evaluate(() => location.hash));
  await pR.goto(s.url + "#/calc", { waitUntil: "networkidle" });
  ok("#/calc 로 열면 그 화면 그대로",
     (await pR.locator('nav.tabs a[data-tab="/calc"][aria-current="page"]').count()) === 1);
  await pR.reload({ waitUntil: "networkidle" });
  ok("다시 불러와도 보던 화면 그대로(업데이트 때와 같다)",
     (await pR.locator('nav.tabs a[data-tab="/calc"][aria-current="page"]').count()) === 1);
  await pR.close();
}

if (mine("4-3")) {
  console.log("\n[4-3] 테마 — 정보 탭에서 고른다");
  // 폰이 다크 설정인 경우로 연다 — 자동/직접 고름의 차이가 드러난다
  const cT = await browser.newContext({ colorScheme: "dark", viewport: { width: 412, height: 900 } });
  const pT = await page(cT);
  await pT.goto(s.url + "#/about", { waitUntil: "networkidle" });
  ok("정보 화면 — PC 앱 내려받기 링크(v1.47)",
     (await pT.locator("#pcdl").getAttribute("href")) ===
       "https://github.com/wodud1903-beep/planner/releases/latest/download/default.exe");
  const bg = () => pT.evaluate(() =>
    getComputedStyle(document.documentElement).getPropertyValue("--bg").trim().toLowerCase());
  const attr = () => pT.evaluate(() => document.documentElement.dataset.theme || "");
  const pick = async (k) => {
    await pT.click(`#themes button[data-theme-pick="${k}"]`);
    await pT.waitForTimeout(100);
  };
  ok("테마 단추 네 개", (await pT.locator("#themes button").count()) === 4);
  ok("처음엔 자동이 골라져 있다",
     (await pT.locator('#themes button[data-theme-pick=""][aria-pressed="true"]').count()) === 1);
  ok("자동 + 폰 다크 → 다크 색(PC 다크와 같은 #0a0a0a)", (await bg()) === "#0a0a0a", await bg());
  await pick("light");
  ok("기본을 고르면 폰이 다크여도 밝은 색(PC 기본 #f3f4f9)", (await bg()) === "#f3f4f9" && (await attr()) === "light",
     await bg());
  await pick("warm");
  ok("따뜻한", (await bg()) === "#fbf3ea" && (await attr()) === "warm", await bg());
  ok("고른 단추만 눌린 표시",
     (await pT.locator('#themes button[aria-pressed="true"]').count()) === 1
     && (await pT.locator('#themes button[data-theme-pick="warm"][aria-pressed="true"]').count()) === 1);
  ok("위 막대 색도 바뀐다",
     (await pT.evaluate(() => document.querySelector('meta[name="theme-color"]').content)) === "#fffbf6");
  await pT.reload({ waitUntil: "networkidle" });
  ok("다시 열어도 그대로", (await bg()) === "#fbf3ea" && (await attr()) === "warm");
  await pick("dark");
  ok("다크", (await bg()) === "#0a0a0a" && (await attr()) === "dark");
  await pick("");
  ok("자동으로 되돌리면 속성이 빠진다", (await attr()) === "");
  // 세 테마 모두 본문·보조 글자가 읽힌다
  const lum = (h) => {
    const c = [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16) / 255)
      .map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
  };
  const cr = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((m, n) => n - m); return (x + 0.05) / (y + 0.05); };
  for (const k of ["light", "warm", "dark"]) {
    await pick(k);
    const v = await pT.evaluate(() => {
      const st = getComputedStyle(document.documentElement);
      return Object.fromEntries(["--bg", "--card", "--text", "--sub"].map((n) => [n, st.getPropertyValue(n).trim()]));
    });
    const six = (h) => h.length === 4 ? "#" + [...h.slice(1)].map((c) => c + c).join("") : h;
    const t = cr(six(v["--text"]), six(v["--bg"])), u = cr(six(v["--sub"]), six(v["--card"]));
    ok(`${k}: 본문 ≥ 7 · 보조 ≥ 4`, t >= 7 && u >= 4, `본문 ${t.toFixed(2)} 보조 ${u.toFixed(2)}`);
    if (process.env.SHOT_DIR)   // 눈으로 볼 때만: SHOT_DIR=폴더 node verify_web.mjs
      await pT.screenshot({ path: join(process.env.SHOT_DIR, `theme_${k}.png`) });
  }
  await cT.close();
}

if (mine("4-4")) {
  console.log("\n[4-4] 예전 방식(로그인 서버 설정 전·503) — 1시간마다 끊기지 않게");
  const cL = await browser.newContext({ viewport: { width: 412, height: 900 } });
  // 구글 로그인 라이브러리를 가짜로 끼운다 — 부를 때 어떤 prompt 를 줬는지 적어 둔다
  await cL.addInitScript(() => {
    window.__prompts = [];
    window.__fail = sessionStorage.getItem("__fail") === "1";   // 새로고침해도 이어진다
    window.google = { accounts: { oauth2: { initTokenClient(cfg) {
      const c = { callback: cfg.callback, requestAccessToken(o) {
        window.__prompts.push(o ? o.prompt : undefined);
        sessionStorage.setItem("__last_prompt", o ? o.prompt : "");   // 새로고침 뒤에도 본다
        setTimeout(() => c.callback(window.__fail
          ? { error: "interaction_required" }
          : { access_token: "fresh-" + window.__prompts.length, expires_in: 3600 }), 10);
      } };
      return c;
    } } } };
  });
  await cL.route("**/accounts.google.com/**", (r) => r.abort());
  await cL.route("**/oauth2/v3/userinfo", (r) => r.fulfill({ json: { email: "me@example.com" } }));
  await cL.route("**/*.googleapis.com/**", (r) => r.fulfill({ json: {} }));
  const pL = await page(cL);
  // 4분 뒤 만료되는 토큰을 들고 시작한다
  await cL.addInitScript(() => {
    if (!sessionStorage.getItem("__seeded")) {
      sessionStorage.setItem("__seeded", "1");
      sessionStorage.setItem("planner.tok", JSON.stringify({
        token: "old-tok", expiresAt: Date.now() + 4 * 60e3, email: "me@example.com" }));
    }
  });
  await pL.goto(s.url + "#/agenda", { waitUntil: "networkidle" });
  const tok = () => pL.evaluate(() => JSON.parse(sessionStorage.getItem("planner.tok") || "{}").token);
  ok("시작은 들고 있던 토큰", (await tok()) === "old-tok", await tok());
  // 화면이 앞으로 올 때(=폰을 다시 켰을 때) 곧 만료될 토큰을 미리 갈아 끼운다
  await pL.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await pL.waitForTimeout(300);
  ok("만료 전에 미리 갈아 끼운다(예전엔 아무 일도 안 했다)",
     String(await tok()).startsWith("fresh-"), await tok());
  ok("미리 갱신은 조용히(prompt 빈 값)",
     (await pL.evaluate(() => window.__prompts)).every((x) => x === ""),
     JSON.stringify(await pL.evaluate(() => window.__prompts)));

  // 미리 갱신이 실패해도 지금 토큰은 그대로 쓰고 '다시 로그인' 으로 바꾸지 않는다
  await pL.evaluate(() => {
    window.__fail = true;
    const t = JSON.parse(sessionStorage.getItem("planner.tok"));
    t.expiresAt = Date.now() + 3 * 60e3;
    sessionStorage.setItem("planner.tok", JSON.stringify(t));
  });
  await pL.reload({ waitUntil: "networkidle" });
  await pL.evaluate(() => { window.__fail = true; document.dispatchEvent(new Event("visibilitychange")); });
  await pL.waitForTimeout(300);
  ok("미리 갱신이 실패해도 '다시 로그인' 이 안 뜬다(토큰이 아직 유효)",
     await pL.locator("#statechip").isHidden());

  // 진짜로 끊겼을 때 — [다시 로그인] 은 동의 화면을 강제하지 않고, 새로고침도 안 한다
  await pL.evaluate(() => {
    sessionStorage.removeItem("planner.tok");
    sessionStorage.setItem("__fail", "1");     // 다시 켜도 조용한 로그인은 실패한다
  });
  await pL.reload({ waitUntil: "networkidle" });
  await pL.waitForTimeout(4500);              // 조용한 시도(4초)가 실패하길 기다린다
  ok("끊기면 '다시 로그인' 이 보인다", await pL.locator("#statechip").isVisible());
  await pL.evaluate(() => {
    window.__fail = false; sessionStorage.removeItem("__fail");
    window.__prompts = []; window.__mark = "그대로";
  });
  await pL.click("#statechip");
  await pL.waitForTimeout(500);
  const pr = await pL.evaluate(() => window.__prompts);
  ok("다시 로그인은 동의 화면을 강제하지 않는다(prompt 빈 값)", pr[0] === "", JSON.stringify(pr));
  ok("새로고침하지 않는다(보던 화면 그대로)",
     (await pL.evaluate(() => window.__mark)) === "그대로");
  ok("다시 로그인 뒤 칩이 사라진다", await pL.locator("#statechip").isHidden());
  // 계정 바꾸기는 계정 고르는 화면
  await pL.evaluate(() => { location.hash = "#/about"; window.__prompts = []; });
  await pL.waitForSelector("#relogin");
  await pL.click("#relogin");
  await pL.waitForTimeout(300);
  ok("계정 바꾸기는 select_account",
     (await pL.evaluate(() => sessionStorage.getItem("__last_prompt"))) === "select_account",
     await pL.evaluate(() => sessionStorage.getItem("__last_prompt")));
  await cL.close();
}

if (mine("4-5")) {
  console.log("\n[4-5] 서버 로그인(jyplanner) — 한 번 로그인하면 팝업 없이 계속");
  // 로그인 서버(api/auth/*)를 가짜로 물린다. 실제 서버 함수는 verify_api.mjs 가 본다.
  const cS = await browser.newContext({ viewport: { width: 412, height: 900 } });
  const calls = [];
  let tokenReply = { status: 200, json: { access_token: "srv-1", expires_in: 3600,
                                          email: "me@example.com", missing: [] } };
  let n = 0;
  await cS.route("**/api/auth/token", (r) => {
    calls.push(["token", r.request().method()]);
    const rep = typeof tokenReply === "function" ? tokenReply() : tokenReply;
    if (rep.json && rep.json.access_token) rep.json.access_token = "srv-" + (++n);
    return r.fulfill({ status: rep.status, json: rep.json });
  });
  await cS.route("**/api/auth/logout", (r) => {
    calls.push(["logout", r.request().method()]);
    return r.fulfill({ json: { ok: true } });
  });
  await cS.route("**/api/auth/start**", (r) => {
    calls.push(["start", r.request().url()]);
    return r.fulfill({ contentType: "text/html", body: "<p>구글 로그인 화면(가짜)</p>" });
  });
  const gis = [];
  await cS.route("**/accounts.google.com/**", (r) => { gis.push(r.request().url()); return r.abort(); });
  const pS = await page(cS);
  const t0 = Date.now();
  await pS.goto(s.url + "#/agenda");
  await pS.waitForSelector("#aghello", { timeout: 5000 });
  const firstPaint = Date.now() - t0;
  await pS.waitForLoadState("networkidle");
  ok("첫 화면이 빨리 뜬다(예전엔 로그인 팝업을 4초 기다렸다)", firstPaint < 2500, firstPaint + "ms");
  const tk0 = await pS.evaluate(() => JSON.parse(sessionStorage.getItem("planner.tok") || "{}").token);
  ok("켤 때 쿠키로 토큰을 받는다(팝업 없음) — 한 번만 묻는다", tk0 === "srv-1",
     tk0 + " · " + calls.filter(([k]) => k === "token").length + "번");
  ok("구글 로그인 스크립트를 아예 안 받는다(가볍다)", gis.length === 0, gis.join(" "));
  ok("로그인 단추가 안 보인다", await pS.locator("#statechip").isHidden());
  ok("누구로 로그인했는지 보인다", (await pS.locator("#whochip").textContent()) === "me@example.com");
  ok("토큰은 POST 로만 묻는다", calls.every(([k, m]) => k !== "token" || m === "POST"));

  // 만료 5분 전 — 화면이 앞으로 오면 쿠키로 조용히 갈아 끼운다
  await pS.evaluate(() => {
    const t = JSON.parse(sessionStorage.getItem("planner.tok"));
    t.expiresAt = Date.now() + 3 * 60e3;
    sessionStorage.setItem("planner.tok", JSON.stringify(t));
  });
  await pS.reload({ waitUntil: "networkidle" });
  await pS.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await pS.waitForTimeout(400);
  const tk = await pS.evaluate(() => JSON.parse(sessionStorage.getItem("planner.tok") || "{}").token);
  ok("만료 전에 쿠키로 새 토큰(팝업 없음)", tk && tk !== "srv-1", tk);

  // 쿠키가 없다(처음 쓰는 기기) — 단추 한 번에 구글 화면으로 넘어간다
  tokenReply = { status: 401, json: { error: "signin" } };
  await pS.evaluate(() => sessionStorage.clear());
  await pS.reload({ waitUntil: "networkidle" });
  ok("처음이면 '로그인' 단추", (await pS.locator("#statechip").textContent()) === "로그인",
     await pS.locator("#statechip").textContent());
  ok("기다리지 않는다(예전 방식처럼 팝업을 시도하지 않는다)", gis.length === 0);
  await Promise.all([pS.waitForURL("**/api/auth/start**"), pS.click("#statechip")]);
  const st = new URL(calls.filter(([k]) => k === "start").at(-1)[1]);
  ok("한 번 누르면 바로 구글 로그인 화면으로(화면 이동 — 막힐 팝업이 없다)",
     st.pathname.endsWith("/api/auth/start"), st.pathname);
  ok("돌아올 화면을 들고 간다", st.searchParams.get("r") === "#/agenda", st.searchParams.get("r"));

  // 돌아왔는데 동의 화면에서 항목을 덜 체크했다 → '모두 선택' 안내
  tokenReply = { status: 200, json: { access_token: "x", expires_in: 3600, email: "me@example.com",
                                      missing: ["https://www.googleapis.com/auth/tasks"] } };
  await pS.goto(s.url + "?auth=partial#/agenda", { waitUntil: "networkidle" });
  ok("빠진 항목이 있으면 '모두 선택' 을 안내한다",
     (await pS.locator("#toast").isVisible())
     && (await pS.locator("#toast").textContent()).includes("모두 선택"),
     await pS.locator("#toast").textContent());
  ok("다시 로그인 단추도 보인다", (await pS.locator("#statechip").textContent()) === "다시 로그인");
  ok("주소의 ?auth= 는 지운다(새로고침해도 또 안 뜬다)",
     !(await pS.evaluate(() => location.search)).includes("auth="), await pS.evaluate(() => location.href));

  // 계정 바꾸기 — 앞 계정 토큰이 남아 있어도 돌아오면 새 계정 것으로
  tokenReply = { status: 200, json: { access_token: "x", expires_in: 3600, email: "new@example.com",
                                      missing: [] } };
  await pS.evaluate(() => sessionStorage.setItem("planner.tok", JSON.stringify({
    token: "old-account-token", expiresAt: Date.now() + 3000e3, email: "me@example.com" })));
  await pS.goto(s.url + "?auth=ok#/about", { waitUntil: "networkidle" });
  ok("로그인하고 돌아오면 이 탭에 남은 앞 계정 토큰을 버린다",
     (await pS.locator("#whochip").textContent()) === "new@example.com",
     await pS.locator("#whochip").textContent());
  ok("로그인했다고 알려 준다", (await pS.locator("#toast").textContent()).includes("로그인했어요"));
  await Promise.all([pS.waitForURL("**/api/auth/start**"), pS.click("#relogin")]);
  const sw = new URL(calls.filter(([k]) => k === "start").at(-1)[1]);
  ok("계정 바꾸기는 계정 고르는 화면부터", sw.searchParams.get("prompt") === "select_account",
     sw.search);

  // 로그아웃 — 쿠키도, 이 기기에 받은 자료도 지운다
  await pS.goto(s.url + "#/about", { waitUntil: "networkidle" });
  pS.once("dialog", (d) => d.accept());
  tokenReply = () => (calls.some(([k]) => k === "logout")
    ? { status: 401, json: { error: "signin" } }
    : { status: 200, json: { access_token: "x", expires_in: 3600, email: "new@example.com", missing: [] } });
  await pS.click("#signout");
  await pS.waitForTimeout(800);
  await pS.waitForLoadState("networkidle");
  ok("로그아웃은 서버 쿠키를 지운다(POST)", calls.some(([k, m]) => k === "logout" && m === "POST"));
  ok("로그아웃하면 다시 '로그인'", (await pS.locator("#statechip").textContent()) === "로그인",
     await pS.locator("#statechip").textContent());
  ok("계정 표시도 지운다", await pS.locator("#whochip").isHidden());
  await cS.close();
}

if (mine("5")) {
console.log("\n[5] 자료검색 — 로그인 전에도 빈 화면이 아니다");
await p.click('nav.tabs a[data-tab="/kb"]');
await p.waitForTimeout(300);
ok("검색창이 있다", (await p.locator("#kbq").count()) === 1);
ok("탭 표시가 자료로 옮겨간다",
   (await p.locator('nav.tabs a[data-tab="/kb"][aria-current="page"]').count()) === 1);
}

if (mine("6")) {
console.log("\n[6] 서비스워커 — 켤 때 자동으로 새 판을 집는다");
await p.waitForFunction(() => navigator.serviceWorker.controller !== null, null, { timeout: 8000 })
  .catch(() => {});
const swOn = await p.evaluate(() => !!navigator.serviceWorker.controller);
ok("서비스워커가 화면을 맡는다", swOn);
const cachesA = await p.evaluate(() => caches.keys());
ok("빌드 이름이 붙은 캐시가 하나다",
   cachesA.length === 1 && cachesA[0] === "app-A", cachesA.join(","));
// 배포를 바꾼 척하고 다시 연다
await s.close();
s2 = await serve(WEB, { port: PORT, build: "B" });
const reqB = [];
p.on("request", (r) => reqB.push(r.url()));
await p.evaluate(() => { /* 만진 적 없음으로 되돌린다 */ });
await p.reload({ waitUntil: "networkidle" });
await p.waitForFunction(async () => (await caches.keys()).includes("app-B"),
                        null, { timeout: 10000 }).catch(() => {});
const cachesB = await p.evaluate(() => caches.keys());
ok("새 빌드 캐시로 갈아탄다", cachesB.includes("app-B"), cachesB.join(","));
ok("옛 캐시는 지워진다", !cachesB.includes("app-A"), cachesB.join(","));
}

if (mine("7")) {
console.log("\n[7] 오프라인에서도 뜬다");
await ctx.setOffline(true);
await p.reload({ waitUntil: "domcontentloaded" }).catch(() => {});
await p.waitForTimeout(600);
ok("오프라인에서 화면이 그려진다",
   (await p.locator("nav.tabs a").count()) === 6);
await ctx.setOffline(false);
}

if (mine("9")) {
  console.log("\n[9] 고객관리 — 가짜 시트를 물려 화면 전체를 돌려 본다");
  // 구글에 실제로 못 가므로 (a) 토큰을 미리 넣어 두고 (b) 시트 API 를 가로챈다.
  // 그래야 목록 → 검색 → 상세 → 멘트 복사까지 진짜 코드로 확인할 수 있다.
  const ctx3 = await browser.newContext({ viewport: { width: 412, height: 900 } });
  await seed(ctx3, { account: "me@example.com",
                     sheet: { id: "1L6UwkuywIEAffPvQX9GWwsP8Ix_6fP8uakNFfV1iAm8",
                              tab: "미출고차량" } });
  await ctx3.addInitScript(() => {
    sessionStorage.setItem("planner.tok", JSON.stringify({
      // ⚠️ 토큰은 반드시 ASCII 여야 한다. HTTP 헤더 값은 Latin-1 만 되므로
      //    한글을 넣으면 fetch 가 요청을 보내기도 전에 예외를 던지고,
      //    앱은 그걸 '오프라인' 으로 읽는다. 가짜 시트가 안 물려서 한참 헤맸다.
      token: "test-token-ascii-only", expiresAt: Date.now() + 3600e3,
      email: "me@example.com" }));
  });
  const HDR = ["순번", "고객명/사업자", "금융사", "차종", "차량가격", "금융수수료",
               "대리점 수당", "합계", "특판/대리점", "계약일(발주)", "출고일", "진행현황",
               "계약조건", "내용", "출고유형", "고객센터 번호", "사고접수연락처"];
  const SHEET = [
    ["", "", "", "", "", "", "", "", "", "", "", "", "", "이번달 대수", "3"],
    HDR,
    ["1", "김상현", "우리금융캐피탈", "쏘나타 디 엣지", "35,000,000", "300,000",
     "200,000", "500,000", "대리점", "2026. 8. 1", "2026. 8. 20", "출고완료",
     "60/2만", "메모1", "신차", "1588-1111", "1588-2222"],
    ["2", "박영희", "KB캐피탈", "아이오닉5", "52,000,000", "", "", "", "특판",
     "2026. 8. 5", "", "심사중", "48/3만", "", "신차", "1599-3333", "1599-4444"],
    ["3", "", "", ""],                                    // 지운 줄 — 안 나와야 한다
    ["4", "최민수", "BNK캐피탈", "쏘렌토", "45,000,000", "", "", "", "대리점",
     "2026. 8. 9", "", "심사중", "", "", "신차", "", ""],
  ];
  const MENT = "김상현 고객님 안녕하세요.\n계약이 정상 접수되었습니다.\n감사합니다.";
  const seen = [];
  const docDl = [];
  const QPNG = Buffer.from(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==",
    "base64");
  const p3 = await page(ctx3);
  await ctx3.route("**/www.googleapis.com/drive/v3/**", (r) => {
    const u = decodeURIComponent(r.request().url());
    if (u.includes("QUOTE1") && u.includes("alt=media")) {
      docDl.push(u);
      return r.fulfill({ body: QPNG, contentType: "image/png" });
    }
    if (u.includes("REG1") && u.includes("alt=media")) {   // PC v1.33 첨부 서류(내 계정 — 링크 공개 없음)
      docDl.push(u);
      return r.fulfill({ body: QPNG, contentType: "image/jpeg" });
    }
    return r.fulfill({ json: { files: [] } });
  });
  await ctx3.route("**/accounts.google.com/**", (r) => r.abort());
  await ctx3.route("**/oauth2/v3/userinfo", (r) =>
    r.fulfill({ json: { email: "me@example.com" } }));
  await ctx3.route("**/sheets.googleapis.com/**", (r) => {
    const u = decodeURIComponent(r.request().url());
    seen.push(u);
    if (/!R\d+:R\d+/.test(u)) {                 // 안내멘트 — 고객명(B)과 같이 읽는다(v1.80)
      const rn = Number(u.match(/!R(\d+):/)[1]);
      return r.fulfill({ json: { valueRanges: [{ values: [[(SHEET[rn - 1] || [])[1] || ""]] }, { values: [[MENT]] }] } });
    }
    if (u.includes("batchGet")) {
      return r.fulfill({ json: { valueRanges: [
        { values: SHEET.map((x) => x.slice(0, 17)) },
        { values: SHEET.map(() => []) },
      ] } });
    }
    // V열 — PC 가 적은 첨부 서류 목록(앱 전용 숨김 칸)
    if (/!V\d+:V\d+/.test(u)) {
      return r.fulfill({ json: { values: [[JSON.stringify({ uid: "", files: [
        { id: "REG1", name: "자동차등록증.jpg", mime: "image/jpeg", size: 10 },
        { id: "CONF1", name: "계약확인서.pdf", mime: "application/pdf", size: 20 }] })]] } });
    }
    // S열은 수식으로 물어봐야 =IMAGE(...) 가 온다
    if (/!S\d+:S\d+/.test(u)) {
      return r.fulfill({ json: { values: [[u.includes("FORMULA")
        ? '=IMAGE("https://drive.google.com/uc?export=view&id=QUOTE1", 1)'
        : ""]] } });
    }
    if (u.includes("A1:F")) return r.fulfill({ json: { values: [
      ["심사서류", "KB캐피탈", "개인 심사서류", "서류", "■ 준비물\n· 신분증", "신분증"] ] } });
    return r.fulfill({ json: { values: [] } });
  });

  await p3.goto(s.url + "#/customers", { waitUntil: "networkidle" });
  await p3.waitForSelector("#clist button.row", { timeout: 10000 });
  const names = await p3.locator("#clist .t").allTextContents();
  ok("고객 목록이 그려진다", names.length === 3, names.join(", "));
  ok("고객명 없는 줄(지운 행)은 안 나온다", !names.includes(""), names.join(", "));

  // ⚠️ R열은 목록에서 받으면 안 된다 — 한 건당 20줄이라 폰에서 제일 큰 낭비다.
  ok("목록을 받을 때 R열(안내멘트)은 안 받는다",
     !seen.some((u) => /!R\d+:R\d+/.test(u)), seen.filter((u) => /!R/.test(u)).join(" "));
  ok("목록을 받을 때 U열(고객ID)도 안 받는다",
     !seen.some((u) => /!U/.test(u)));

  const chips = await p3.locator("#cchips button").allTextContents();
  ok("진행현황 칩을 시트 값에서 뽑는다",
     JSON.stringify(chips) === JSON.stringify(["전체", "심사중", "출고완료"]), chips.join("|"));

  // 초성 검색
  await p3.fill("#cq", "ㄱㅅㅎ");
  await p3.waitForTimeout(300);
  ok("초성으로 걸러진다",
     JSON.stringify(await p3.locator("#clist .t").allTextContents()) === '["김상현"]');
  await p3.fill("#cq", "아이오닉");
  await p3.waitForTimeout(300);
  ok("차종으로도 걸러진다",
     JSON.stringify(await p3.locator("#clist .t").allTextContents()) === '["박영희"]');
  await p3.fill("#cq", "");
  await p3.waitForTimeout(300);

  // 칩으로 거르기
  await p3.click('#cchips button[data-st="심사중"]');
  await p3.waitForTimeout(200);
  ok("진행현황 칩으로 걸러진다",
     (await p3.locator("#clist button.row").count()) === 2);
  await p3.click('#cchips button[data-st=""]');
  await p3.waitForTimeout(200);

  // 상세
  await p3.locator("#clist button.row").first().click();
  await p3.waitForSelector("#cment .bigcopy", { timeout: 10000 });
  ok("상세에 이름이 나온다", (await p3.locator("#cdetail h2").textContent()) === "김상현");
  ok("금액이 서식대로 나온다",
     (await p3.locator("#cdetail .kv").first().innerText()).includes("35,000,000"));
  ok("멘트는 열 때 그 한 칸만 받는다",
     seen.filter((u) => /!R\d+:R\d+/.test(u)).length === 1);

  // ⚠️ 견적서는 S열의 =IMAGE() **수식**이다. 표시값으로 읽으면 빈 문자열이라
  //    '견적서 없음' 과 구분되지 않는다 — 폰에서 안 보이던 이유가 이것이었다.
  // PC v1.33 — 고객마다 서류 여러 개(V열 목록). 옛 견적서 그림(S열)은 첫 서류로 함께 보인다.
  await p3.waitForSelector("#cdocs .attcard", { timeout: 10000 });
  ok("견적서를 수식으로 읽는다",
     seen.some((u) => /!S\d+:S\d+/.test(u) && /FORMULA/.test(u)),
     seen.filter((u) => /!S\d+:S/.test(u)).map((u) => u.slice(-40)).join(" "));
  ok("첨부 서류 목록(V열)을 그 고객 한 칸만 읽는다", seen.filter((u) => /!V\d+:V\d+/.test(u)).length === 1);
  const docNames = await p3.locator("#cdocs .attname").allTextContents();
  ok("옛 견적서 그림 + PC 에서 올린 서류가 모두 보인다",
     JSON.stringify(docNames) === JSON.stringify(["견적서(시트 그림).png", "자동차등록증.jpg", "계약확인서.pdf"]),
     docNames.join(" | "));
  await p3.waitForFunction(() => [...document.querySelectorAll("#cdocs img.attimg")]
    .every((i) => (i.getAttribute("src") || "").startsWith("blob:")), null, { timeout: 10000 });
  ok("그림 서류는 작은 그림으로 — 드라이브 API 로 받아 온다(링크 공개 아님)",
     docDl.length === 2 && (await p3.locator('#cdocs .attcard[data-k="2"] .attpdf').count()) === 1, docDl.length + "건");
  await p3.locator('#cdocs .attcard[data-k="1"] button[data-act="open"]').last().click();
  await p3.waitForSelector("#cdocview .vimg", { timeout: 10000 });
  ok("[크게] — 같은 고객의 다른 서류로 넘길 수 있다(2 / 3)",
     (await p3.locator("#cdocview #vpos").textContent()).trim() === "2 / 3");
  ok("이미 받은 것은 다시 받지 않는다", docDl.length === 2, docDl.length + "건");
  await p3.click("#cdocview #vclose");
  ok("멘트 본문이 그려진다", (await p3.locator("pre.ment").textContent()).includes("정상 접수"));
  const tels = await p3.locator("#cdetail a.tel").evaluateAll((a) => a.map((x) => x.href));
  ok("연락처가 눌러서 걸리는 tel: 링크다",
     tels.length === 2 && tels[0] === "tel:15881111" && tels[1] === "tel:15882222",
     tels.join(" "));
  const copyH = await p3.locator("#cmentcopy").evaluate((b) => b.getBoundingClientRect().height);
  ok("복사 단추가 엄지로 누를 만큼 크다", copyH >= 48, Math.round(copyH) + "px");

  // 뒤로 → 목록
  await p3.click("#cback");
  await p3.waitForTimeout(300);
  ok("목록으로 돌아온다", (await p3.locator("#clist button.row").count()) === 3);

  // 껐다 켜도 캐시로 바로 뜨는지 (시트를 아예 막아 둔다)
  await ctx3.route("**/sheets.googleapis.com/**", (r) => r.abort());
  const p4 = await page(ctx3);
  await p4.goto(s.url + "#/customers");
  await p4.waitForSelector("#clist button.row", { timeout: 10000 });
  ok("시트를 못 읽어도 캐시로 목록이 뜬다",
     (await p4.locator("#clist button.row").count()) === 3);
  ok("시트를 못 읽어도 빈 화면이 되지 않는다",
     (await p4.locator("nav.tabs a").count()) === 6);
  await ctx3.close();
}

if (mine("10")) {
  console.log("\n[10] 탭 이름이 틀렸을 때 — 400 을 사람이 고칠 수 있게 알려 주나");
  const ctx4 = await browser.newContext({ viewport: { width: 412, height: 900 } });
  await seed(ctx4, { account: "me@example.com",
                     sheet: { id: "1L6UwkuywIEAffPvQX9GWwsP8Ix_6fP8uakNFfV1iAm8",
                              tab: "미출고차량" } });
  await ctx4.addInitScript(() => {
    sessionStorage.setItem("planner.tok", JSON.stringify({
      token: "test-token-ascii-only", expiresAt: Date.now() + 3600e3, email: "me@example.com" }));
  });
  const p5 = await page(ctx4);
  await ctx4.route("**/accounts.google.com/**", (r) => r.abort());
  // 설정을 계정에서 읽으므로 드라이브도 막아 둬야 한다. 안 막으면 진짜 구글로
  // 나가려다 networkidle 이 영영 안 온다.
  await ctx4.route("**/www.googleapis.com/**", (r) => r.fulfill({ json: { files: [] } }));
  await ctx4.route("**/tasks.googleapis.com/**", (r) => r.fulfill({ json: { items: [] } }));
  await ctx4.route("**/sheets.googleapis.com/**", (r) => {
    const u = decodeURIComponent(r.request().url());
    // 구글이 실제로 돌려주는 모양 그대로
    if (u.includes("batchGet")) return r.fulfill({ status: 400, json: { error: {
      code: 400, status: "INVALID_ARGUMENT",
      message: "Unable to parse range: '미출고차량'!A1:Q" } } });
    if (u.includes("fields=properties.title")) return r.fulfill({ json: {
      properties: { title: "고객관리리스트" },
      sheets: [{ properties: { title: "출고완료차량" } },
               { properties: { title: "미출고차량(신)" } }] } });
    return r.fulfill({ json: { values: [] } });
  });
  await p5.goto(s.url + "#/customers", { waitUntil: "networkidle" });
  await p5.waitForTimeout(1200);
  const emptyTxt = await p5.locator("#clist .empty").first().textContent();
  ok("400 을 그냥 'HTTP 400' 으로 흘리지 않는다", !/^시트를 읽지 못했습니다 \(HTTP 400\)$/.test(emptyTxt.trim()));
  ok("탭 이름 문제라고 짚어 준다", emptyTxt.includes("탭"), emptyTxt.slice(0, 60));

  // 설정 → 진짜 탭 목록을 받아 눌러 고른다
  await p5.click("#cconf");
  await p5.waitForSelector("#sload");
  await p5.click("#sload");
  await p5.waitForTimeout(800);
  const tabs = await p5.locator("#stabs button").allTextContents();
  ok("시트에 실제로 있는 탭 목록을 보여 준다",
     JSON.stringify(tabs) === JSON.stringify(["출고완료차량", "미출고차량(신)"]), tabs.join("|"));
  ok("스프레드시트 이름을 알려 준다",
     (await p5.locator("#smsg").textContent()).includes("고객관리리스트"));
  await ctx4.close();
}

if (mine("11")) {
  console.log("\n[11] 서류 — 드라이브를 물려 폴더·파일·보기를 돌려 본다");
  const ctx5 = await browser.newContext({ viewport: { width: 412, height: 900 } });
  await ctx5.addInitScript(() => {
    sessionStorage.setItem("planner.tok", JSON.stringify({
      token: "test-token-ascii-only", expiresAt: Date.now() + 3600e3, email: "me@example.com" }));
  });
  const F = "application/vnd.google-apps.folder";
  const TOP = [
    { id: "f1", name: "김상현", mimeType: F, modifiedTime: "2026-08-01T00:00:00Z" },
    { id: "f2", name: "박영희", mimeType: F, modifiedTime: "2026-08-02T00:00:00Z" },
    { id: "f3", name: "쏘나타 견적", mimeType: F, modifiedTime: "2026-08-03T00:00:00Z" },
  ];
  const INSIDE = [
    { id: "d1", name: "계약서.pdf", mimeType: "application/pdf", size: "204800" },
    { id: "d2", name: "신분증.jpg", mimeType: "image/jpeg", size: "51200" },
    { id: "d3", name: "팩스.tif", mimeType: "image/tiff", size: "102400" },
  ];
  // 1x1 PNG
  const PNG = Buffer.from(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==",
    "base64");
  const p6 = await page(ctx5);
  const dl = [];
  await ctx5.route("**/accounts.google.com/**", (r) => r.abort());
  await ctx5.route("**/upload/drive/v3/**", (r) => r.fulfill({ json: { id: "W" } }));
  await ctx5.route("**/tasks.googleapis.com/**", (r) => r.fulfill({ json: { items: [] } }));
  await ctx5.route("**/www.googleapis.com/drive/v3/**", (r) => {
    const u = decodeURIComponent(r.request().url());
    // 앱 전용 폴더(설정 보관소) 조회는 서류 조회와 갈라 둔다. 안 그러면
    // 아래 name= 가지에 걸려 설정 파일을 서류인 줄 알고 내려받는다.
    if (u.includes("appDataFolder")) return r.fulfill({ json: { files: [] } });
    if (u.includes("alt=media")) { dl.push(u); return r.fulfill({ body: PNG, contentType: "image/png" }); }
    if (/files\/1AbCdEfGhIjKlMnOpQrStUvWxYz01234\?/.test(u)) return r.fulfill({ json: { id: "1AbCdEfGhIjKlMnOpQrStUvWxYz01234", mimeType: F } });
    if (u.includes("'1AbCdEfGhIjKlMnOpQrStUvWxYz01234' in parents")) return r.fulfill({ json: { files: TOP } });
    if (u.includes("'f1' in parents")) return r.fulfill({ json: { files: INSIDE } });
    if (u.includes("in parents")) return r.fulfill({ json: { files: [] } });
    if (u.includes("name=")) return r.fulfill({ json: { files: [{ id: "1AbCdEfGhIjKlMnOpQrStUvWxYz01234", name: "고객정보" }] } });
    return r.fulfill({ json: { files: [] } });
  });
  await ctx5.route("**/sheets.googleapis.com/**", (r) => r.fulfill({ json: { values: [] } }));

  await p6.goto(s.url + "#/docs", { waitUntil: "networkidle" });
  await p6.waitForSelector("#dsave", { timeout: 8000 });
  ok("폴더를 안 정했으면 정하는 화면부터 나온다", true);

  // 주소를 붙여넣어도 알아들어야 한다 — 폰에서 긴 id 를 손으로 치는 건 무리다
  await p6.fill("#dref", "https://drive.google.com/drive/folders/1AbCdEfGhIjKlMnOpQrStUvWxYz01234?usp=sharing");
  await p6.click("#dsave");
  await p6.waitForSelector("#dlist button.row", { timeout: 8000 });
  const names = await p6.locator("#dlist .t").allTextContents();
  ok("드라이브 링크를 붙여넣어도 폴더를 찾는다", names.length === 3, names.join(", "));

  await p6.fill("#dq", "ㅂㅇㅎ");
  await p6.waitForTimeout(300);
  ok("고객 폴더를 초성으로 찾는다",
     (await p6.locator("#dlist .t").allTextContents()).join("").includes("박영희"));
  await p6.fill("#dq", "");
  await p6.waitForTimeout(300);

  await p6.locator("#dlist button.row").first().click();
  await p6.waitForSelector("#dlist button.row", { timeout: 8000 });
  await p6.waitForTimeout(400);
  const files = await p6.locator("#dlist .t").allTextContents();
  ok("폴더에 들어가면 파일이 보인다", files.length === 3, files.join(", "));

  // 그림 보기
  await p6.locator('#dlist button.row', { hasText: "신분증" }).click();
  await p6.waitForSelector(".vimg", { timeout: 8000 });
  ok("그림을 앱 안에서 연다", (await p6.locator(".vimg").getAttribute("src")).startsWith("blob:"));
  ok("파일 내용을 실제로 받아 온다", dl.length === 1, dl.length + "건");

  // ⚠️ 예전엔 .vimg 에 touch-action:pinch-zoom 을 걸어 두어 **한 손가락 스크롤이
  //    막혔다**. 그림 위에서 굴려도 아무 일도 안 나던 게 그 때문이다.
  const ta = await p6.locator(".vscroll").evaluate((e) => getComputedStyle(e).touchAction);
  ok("그림 위에서 스크롤을 막지 않는다", ta === "auto", ta);
  ok("그림 칸이 스크롤된다",
     (await p6.locator(".vscroll").evaluate((e) => getComputedStyle(e).overflow)) === "auto");

  // 눌러서 확대 → 다시 누르면 더 확대 → 끝까지 가면 처음으로
  const pctOf = () => p6.locator(".vpct").textContent();
  ok("처음엔 100%", (await pctOf()) === "100%");
  await p6.locator("#vin").click();
  ok("＋ 로 확대된다", (await pctOf()) === "150%", await pctOf());
  // ⚠️ 눌러서 확대되면 안 된다. 서류를 짚거나 스크롤하려고 손을 댈 때마다
  //    확대돼서 오히려 방해가 됐다. 확대는 ＋ − 와 두 손가락으로만.
  await p6.locator(".vimg").click({ position: { x: 5, y: 5 } });
  await p6.waitForTimeout(200);
  ok("그림을 눌러도 확대되지 않는다", (await pctOf()) === "150%", await pctOf());
  await p6.locator(".vimg").dblclick({ position: { x: 5, y: 5 } });
  await p6.waitForTimeout(200);
  ok("두 번 눌러도 확대되지 않는다", (await pctOf()) === "150%", await pctOf());
  await p6.locator("#vout").click();
  ok("− 로 축소된다", (await pctOf()) === "100%", await pctOf());
  await p6.locator("#vin").click();
  ok("확대하면 그림 폭이 커진다",
     (await p6.locator(".vpages").evaluate((e) => e.style.width)) === "150%");

  // 좁은 화면에서는 보는 동안 목록을 감춘다 — 412px 에 둘을 나란히 두면 둘 다 못 쓴다
  ok("좁은 화면에서는 보는 동안 목록을 감춘다",
     !(await p6.locator("#dlist").isVisible()));
  ok("서류 보기에는 첨부 넘기기(◀ ▶)가 없다 — 자료검색 첨부에만", (await p6.locator(".vnav").count()) === 0);
  await p6.click("#vclose");
  await p6.waitForTimeout(300);
  ok("닫으면 목록으로 돌아온다", await p6.locator("#dlist").isVisible());

  // TIFF — 브라우저가 못 그린다. 팩스가 이 형식으로 오므로 안내가 정확해야 한다.
  await p6.locator('#dlist button.row', { hasText: "팩스" }).click();
  await p6.waitForTimeout(400);
  const tifTxt = await p6.locator("#dview").innerText();
  ok("TIFF 는 못 그린다고 정확히 말하고 드라이브로 넘긴다",
     tifTxt.includes("TIF") && tifTxt.includes("드라이브"), tifTxt.slice(0, 70));
  ok("TIFF 는 내려받지 않는다", dl.length === 1, dl.length + "건");

  // 최근 본 고객
  await p6.goto(s.url + "#/docs", { waitUntil: "networkidle" });
  await p6.waitForSelector("#drecent button", { timeout: 8000 });
  ok("최근 본 고객이 위에 남는다",
     (await p6.locator("#drecent button").allTextContents()).includes("김상현"));
  await ctx5.close();
}

if (mine("11-2")) {
  console.log("\n[11-2] 자료 첨부(그림·PDF) — 보이고, 크게 보고, 폰 공유 창으로 보낸다");
  const cK = await browser.newContext({ viewport: { width: 412, height: 900 } });
  await cK.addInitScript(() => {
    sessionStorage.setItem("planner.tok", JSON.stringify({
      token: "test-token-ascii-only", expiresAt: Date.now() + 3600e3, email: "me@example.com" }));
    // 폰 공유 창을 가짜로 — 무엇을 넘겼는지 적어 둔다
    window.__shared = [];
    navigator.canShare = () => true;
    navigator.share = async (d) => { window.__shared.push((d.files || []).map((f) => f.name)); };
  });
  const PNG = Buffer.from(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==",
    "base64");
  let gBad = false;
  await cK.route("**/accounts.google.com/**", (r) => r.abort());
  await cK.route("**/sheets.googleapis.com/**", (r) => {
    const u = decodeURIComponent(r.request().url());
    if (u.includes("!A1:F")) {
      return r.fulfill({ json: { values: [
        ["카테고리", "금융사", "제목", "태그", "본문", "체크리스트(줄바꿈)"],
        ["전자약정", "신한", "신한 전자약정", "", "■ 진행 순서\n1. 링크 발송", ""],
        ["심사서류", "", "개인 심사서류", "", "신분증", "신분증\n주민등록등본"]] } });
    }
    if (u.includes("!G1:G")) {
      if (gBad) return r.fulfill({ status: 400, json: { error: { message: "exceeds grid limits" } } });
      return r.fulfill({ json: { values: [["첨부"], [JSON.stringify({ title: "신한 전자약정",
        files: [{ id: "IMG1", name: "링크 화면.png", mime: "image/png" },
                { id: "PDF1", name: "약정 안내.pdf", mime: "application/pdf" }] })],
        [JSON.stringify({ title: "다른 제목", files: [{ id: "X", name: "남의것.png" }] })]] } });
    }
    return r.fulfill({ json: { values: [] } });
  });
  await cK.route("**/www.googleapis.com/drive/v3/files/**", (r) => {
    const u = r.request().url();
    if (u.includes("/IMG1")) return r.fulfill({ body: PNG, contentType: "image/png" });
    if (u.includes("/PDF1")) return r.fulfill({ body: "%PDF-1.4 test", contentType: "application/pdf" });
    return r.fulfill({ status: 404, json: { error: { message: "not found" } } });
  });
  await cK.route("**/www.googleapis.com/**", (r) => r.fulfill({ json: { files: [], items: [] } }));
  const pK = await page(cK);
  await pK.goto(s.url + "#/kb", { waitUntil: "networkidle" });
  await pK.waitForSelector("#kblist button.row", { timeout: 8000 });
  await pK.locator("#kblist button.row", { hasText: "신한 전자약정" }).click();
  await pK.waitForSelector("#kbatt .attcard", { timeout: 8000 });
  ok("첨부 둘이 카드로 보인다", (await pK.locator("#kbatt .attcard").count()) === 2);
  ok("첨부 이름", (await pK.locator("#kbatt").innerText()).includes("약정 안내.pdf"));
  await pK.waitForFunction(() => {
    const i = document.querySelector("#kbatt .attimg");
    return i && i.src.startsWith("blob:") && i.complete;
  }, null, { timeout: 8000 }).catch(() => {});
  ok("그림은 바로 그려진다", (await pK.locator("#kbatt .attimg").first().getAttribute("src") || "")
     .startsWith("blob:"));
  ok("PDF 는 PDF 표시", (await pK.locator("#kbatt .attpdf").count()) === 1);
  await pK.locator('#kbatt .attcard[data-k="0"] button[data-act="send"]').click();
  await pK.waitForTimeout(300);
  ok("[보내기] 는 폰 공유 창에 그 파일을 넘긴다(카카오톡 고르기)",
     JSON.stringify(await pK.evaluate(() => window.__shared)) === JSON.stringify([["링크 화면.png"]]),
     JSON.stringify(await pK.evaluate(() => window.__shared)));
  await pK.locator('#kbatt .attcard[data-k="0"] button.chip[data-act="open"]').click();
  await pK.waitForSelector("#kbview .vhead", { timeout: 5000 }).catch(() => {});
  ok("[크게] 는 확대 보기", (await pK.locator("#kbview .vhead").count()) === 1);
  // 같은 자료의 다른 첨부로 닫지 않고 넘긴다(PC v1.25.1 · 업무자료검색과 같게)
  const vName = async () => (await pK.locator("#kbview .vhead b").innerText()).trim();
  const vPos = async () => (await pK.locator("#vpos").innerText()).trim();
  ok("첨부가 둘이면 '1 / 2' · ◀ 는 꺼짐",
     (await vPos()) === "1 / 2" && (await pK.locator("#vprev").isDisabled())
     && !(await pK.locator("#vnext").isDisabled()), await vPos());
  if (process.env.SHOT_DIR) {
    await pK.locator("#kbview").scrollIntoViewIfNeeded();
    await pK.screenshot({ path: join(process.env.SHOT_DIR, "kb_viewer_nav.png") });
  }
  await pK.locator("#vnext").click();
  await pK.waitForFunction(() => (document.querySelector("#vpos") || {}).textContent === "2 / 2",
    null, { timeout: 5000 }).catch(() => {});
  ok("[▶] 로 다음 첨부(PDF) — 창을 닫지 않는다",
     (await vName()) === "약정 안내.pdf" && (await vPos()) === "2 / 2"
     && (await pK.locator("#vnext").isDisabled()), `${await vName()} ${await vPos()}`);
  await pK.evaluate(() => document.activeElement && document.activeElement.blur());
  await pK.keyboard.press("ArrowLeft");
  await pK.waitForTimeout(300);
  ok("키보드 ← 로 앞 첨부", (await vName()) === "링크 화면.png" && (await vPos()) === "1 / 2",
     `${await vName()} ${await vPos()}`);
  await pK.keyboard.press("ArrowRight");
  await pK.waitForTimeout(300);
  ok("키보드 → 로 다음 첨부", (await vPos()) === "2 / 2", await vPos());
  await pK.keyboard.press("ArrowRight");
  await pK.waitForTimeout(200);
  ok("마지막에서 → 는 그대로", (await vPos()) === "2 / 2", await vPos());
  // 좁은 화면은 보는 동안 검색 칸이 감춰진다 — 보이는 글 칸을 하나 두고 그 안에서 친다
  await pK.evaluate(() => {
    const t = document.createElement("input");
    t.id = "__typing";
    t.value = "글자";
    document.querySelector("#kbview").before(t);
    t.focus();
  });
  await pK.keyboard.press("ArrowLeft");
  await pK.waitForTimeout(200);
  ok("글 칸에서 ← 는 글자 옮기기 — 첨부는 그대로", (await vPos()) === "2 / 2", await vPos());
  await pK.evaluate(() => document.querySelector("#__typing").remove());
  // 폰 — 옆으로 밀기(오른쪽으로 밀면 앞 첨부)
  const swiped = await pK.evaluate(() => {
    const el = document.querySelector("#vscroll");
    if (!el || typeof Touch !== "function") return "no-touch";
    const t = (x) => new Touch({ identifier: 1, target: el, clientX: x, clientY: 300 });
    el.dispatchEvent(new TouchEvent("touchstart", { touches: [t(100)], changedTouches: [t(100)], bubbles: true }));
    el.dispatchEvent(new TouchEvent("touchend", { touches: [], changedTouches: [t(320)], bubbles: true }));
    return "ok";
  });
  await pK.waitForTimeout(300);
  ok("폰은 옆으로 밀어서 넘긴다", swiped === "no-touch" || (await vPos()) === "1 / 2",
     `${swiped} ${await vPos()}`);
  await pK.locator("#vin").click();
  await pK.evaluate(() => {
    const el = document.querySelector("#vscroll");
    if (!el || typeof Touch !== "function") return;
    const t = (x) => new Touch({ identifier: 1, target: el, clientX: x, clientY: 300 });
    el.dispatchEvent(new TouchEvent("touchstart", { touches: [t(320)], changedTouches: [t(320)], bubbles: true }));
    el.dispatchEvent(new TouchEvent("touchend", { touches: [], changedTouches: [t(100)], bubbles: true }));
  });
  await pK.waitForTimeout(300);
  ok("확대해 둔 동안 밀기는 그림 옮기기 — 넘기지 않는다", (await vPos()) === "1 / 2", await vPos());
  await pK.keyboard.press("Escape");
  await pK.waitForTimeout(200);
  ok("Esc 로 닫는다", (await pK.locator("#kbview .vhead").count()) === 0);
  // 다른 자료(제목이 다른 G 칸)는 첨부가 안 붙는다
  await pK.goto(s.url + "#/kb", { waitUntil: "networkidle" });
  await pK.locator("#kblist button.row", { hasText: "개인 심사서류" }).click();
  await pK.waitForTimeout(400);
  ok("제목이 다른 첨부는 붙지 않는다", (await pK.locator("#kbatt").count()) === 0);
  ok("자료검색에 체크리스트·[체크리스트 복사] 가 없다(PC 와 같게)",
     (await pK.locator("#kbcopyc").count()) === 0
     && !(await pK.locator("#kbdetail").innerText()).includes("체크리스트"));
  // 첨부 이름으로도 찾는다
  await pK.goto(s.url + "#/kb", { waitUntil: "networkidle" });
  await pK.fill("#kbq", "약정 안내");
  await pK.waitForTimeout(400);
  ok("첨부 이름으로도 찾는다",
     (await pK.locator("#kblist button.row").allTextContents()).some((t) => t.includes("신한 전자약정")));
  // G 열이 없는 시트(400)여도 자료 목록은 산다
  gBad = true;
  await pK.evaluate(async () => {
    const db = await new Promise((ok) => { const q = indexedDB.open("planner", 1); q.onsuccess = () => ok(q.result); });
    await new Promise((ok) => { const t = db.transaction("data", "readwrite"); t.objectStore("data").clear(); t.oncomplete = ok; });
  });
  await pK.reload({ waitUntil: "networkidle" });
  await pK.fill("#kbq", "");
  await pK.waitForSelector("#kblist button.row", { timeout: 8000 }).catch(() => {});
  ok("G 열이 격자 밖(400)이어도 자료 목록은 뜬다",
     (await pK.locator("#kblist button.row").count()) === 2);
  await cK.close();
}

if (mine("12")) {
  console.log("\n[12] 펼친 화면 — 머리말이 옆으로 서지 않는다 · 경계선을 끌 수 있다");
  const ctx6 = await browser.newContext({ viewport: { width: 1000, height: 1100 } });
  await ctx6.addInitScript(() => {
    sessionStorage.setItem("planner.tok", JSON.stringify({
      token: "test-token-ascii-only", expiresAt: Date.now() + 3600e3, email: "me@example.com" }));
  });
  const p7 = await page(ctx6);
  await ctx6.route("**/accounts.google.com/**", (r) => r.abort());
  await ctx6.route("**/sheets.googleapis.com/**", (r) => r.fulfill({ json: { values: [] } }));
  await ctx6.route("**/www.googleapis.com/drive/v3/**", (r) => r.fulfill({ json: { files: [] } }));
  await ctx6.route("**/upload/drive/v3/**", (r) => r.fulfill({ json: { id: "W" } }));
  await p7.goto(s.url + "#/kb", { waitUntil: "networkidle" });
  await p7.waitForSelector("#kbsplit .gutter", { timeout: 8000 });

  // ⚠️ 이게 이번에 잡은 진짜 버그다. #app 을 flex row 로 눕히면 자식이 셋
  //    (머리말·본문·탭) 이라 **머리말까지 오른쪽에 세로 띠로 선다.**
  //    제목 '일정관리기' 가 오른쪽 절반을 먹고 본문이 눌려 있었다.
  const box = await p7.evaluate(() => {
    const g = (s) => { const r = document.querySelector(s).getBoundingClientRect();
                       return { x: Math.round(r.x), w: Math.round(r.width), h: Math.round(r.height) }; };
    return { app: g("#app"), head: g("header"), body: g("#body"), tabs: g("nav.tabs") };
  });
  ok("머리말이 본문 위에 가로로 눕는다", box.head.w > box.app.w * 0.7,
     `머리말 ${box.head.w}px / 전체 ${box.app.w}px`);
  ok("머리말이 오른쪽 세로 띠가 아니다", box.head.h < 120, box.head.h + "px");
  ok("탭 레일은 맨 왼쪽에 세로로 선다",
     box.tabs.x === 0 && box.tabs.w < 200, `x=${box.tabs.x} w=${box.tabs.w}`);
  ok("본문이 레일 오른쪽을 다 쓴다",
     box.body.x === box.tabs.w && box.body.w > box.app.w * 0.7,
     `x=${box.body.x} w=${box.body.w}`);

  // 경계선 끌기
  const w0 = await p7.locator("#kbsplit > .left").evaluate((e) => e.getBoundingClientRect().width);
  const g = await p7.locator("#kbsplit > .gutter").boundingBox();
  await p7.mouse.move(g.x + g.width / 2, g.y + g.height / 2);
  await p7.mouse.down();
  await p7.mouse.move(g.x + g.width / 2 + 140, g.y + g.height / 2, { steps: 8 });
  await p7.mouse.up();
  const w1 = await p7.locator("#kbsplit > .left").evaluate((e) => e.getBoundingClientRect().width);
  ok("경계선을 끌면 목록이 넓어진다", Math.abs(w1 - (w0 + 140)) < 12, `${Math.round(w0)} → ${Math.round(w1)}`);

  // 너무 좁히면 이름이 잘려 쓸모가 없다 → 하한이 있어야 한다
  await p7.mouse.move(g.x + g.width / 2 + 140, g.y + g.height / 2);
  await p7.mouse.down();
  await p7.mouse.move(10, g.y + g.height / 2, { steps: 8 });
  await p7.mouse.up();
  const w2 = await p7.locator("#kbsplit > .left").evaluate((e) => e.getBoundingClientRect().width);
  ok("아무리 좁혀도 하한을 지킨다", w2 >= 219, Math.round(w2) + "px");

  // 정한 너비는 기억한다 — 탭마다 따로.
  // 저장은 손을 뗀 뒤에 하므로 새로고침 전에 잠깐 기다린다. (실제로 쓸 때는
  // 탭만 옮기지 새로고침을 하지 않아서 문제가 안 된다)
  await p7.waitForTimeout(400);
  await p7.reload({ waitUntil: "networkidle" });
  await p7.waitForSelector("#kbsplit .gutter");
  await p7.waitForTimeout(300);
  const w3 = await p7.locator("#kbsplit > .left").evaluate((e) => e.getBoundingClientRect().width);
  ok("다시 열어도 그 너비를 기억한다", Math.abs(w3 - w2) < 3, `${Math.round(w2)} → ${Math.round(w3)}`);

  await p7.click('nav.tabs a[data-tab="/customers"]');
  await p7.waitForSelector("#csplit .gutter", { timeout: 8000 });
  const wc = await p7.locator("#csplit > .left").evaluate((e) => e.getBoundingClientRect().width);
  ok("탭마다 너비를 따로 기억한다", Math.abs(wc - 340) < 3, Math.round(wc) + "px");

  // 세 탭 모두에 경계선이 있어야 한다
  // 서류는 폴더를 정해야 목록이 나온다
  await ctx6.unroute("**/www.googleapis.com/drive/v3/**");
  await ctx6.route("**/www.googleapis.com/drive/v3/**", (r) => {
    const u = decodeURIComponent(r.request().url());
    if (u.includes("files/1AbCdEfGhIjKlMnOpQrStUvWxYz01234?")) {
      return r.fulfill({ json: { id: "1AbCdEfGhIjKlMnOpQrStUvWxYz01234",
        mimeType: "application/vnd.google-apps.folder" } });
    }
    return r.fulfill({ json: { files: [] } });
  });
  await p7.click('nav.tabs a[data-tab="/docs"]');
  await p7.waitForSelector("#dsave", { timeout: 8000 });
  await p7.fill("#dref", "https://drive.google.com/drive/folders/1AbCdEfGhIjKlMnOpQrStUvWxYz01234");
  await p7.click("#dsave");
  await p7.waitForSelector("#dsplit .gutter", { timeout: 8000 });
  ok("서류 탭에도 경계선이 있다", (await p7.locator("#dsplit .gutter").count()) === 1);
  ok("서류 탭 경계선도 끌리는 모양이다",
     (await p7.locator("#dsplit .gutter").evaluate((e) => getComputedStyle(e).cursor))
     === "col-resize");
  // 홈 — 넓으면 두 줄(왼쪽 할일·일정, 오른쪽 이번 주·다음 주)
  await p7.click('nav.tabs a[data-tab="/agenda"]');
  await p7.waitForSelector("#cardthis");
  const [ct, cw] = await Promise.all(["#cardtodo", "#cardthis"].map((q) =>
    p7.locator(q).evaluate((e) => { const r = e.getBoundingClientRect(); return { x: r.x, y: r.y }; })));
  ok("넓으면 홈 카드가 두 줄로", cw.x > ct.x + 200 && Math.abs(cw.y - ct.y) < 4,
     `할일 x=${Math.round(ct.x)} · 이번 주 x=${Math.round(cw.x)}`);
  await ctx6.close();
}

if (mine("13")) {
  console.log("\n[13] PDF — 한 장씩 그림으로 그려 아래로 이어 붙이는지");
  // pdf.js 는 CDN 에서 받는다. 이 컨테이너의 크로미움은 바깥으로 TLS 를 못 맺으므로
  // 미리 받아 둔 같은 파일을 물려서 **진짜 pdf.js 로** 그려 본다.
  // (없으면 이 묶음은 건너뛴다 — 검사가 통신에 매달리면 안 된다)
  // 두 장짜리 PDF 는 저장소에 넣어 뒀다(844바이트). pdf.js 는 없으면 한 번 받아
  // 옆에 둔다 — 그다음부터는 통신 없이 돈다.
  const PDF = process.env.TEST_PDF || join(WEB, "verify", "fixtures", "two.pdf");
  const CDN = process.env.PDFJS_DIR || join(WEB, "verify", ".pdfjs");
  if (!existsSync(join(CDN, "pdf.min.mjs"))) {
    try {
      mkdirSync(CDN, { recursive: true });
      for (const f of ["pdf.min.mjs", "pdf.worker.min.mjs"]) {
        execFileSync("curl", ["-sS", "-f", "-o", join(CDN, f),
          `https://cdnjs.cloudflare.com/ajax/libs/pdf.js/4.10.38/${f}`]);
      }
    } catch (e) { /* 통신이 안 되면 아래에서 건너뛴다 */ }
  }
  if (!existsSync(join(CDN, "pdf.min.mjs")) || !existsSync(PDF)) {
    console.log("  (건너뜀) pdf.js 를 받지 못했다 — 통신이 되는 곳에서 다시 돌려 주세요");
  } else {
    const F = "application/vnd.google-apps.folder";
    const ctx7 = await browser.newContext({ viewport: { width: 412, height: 900 } });
    await ctx7.addInitScript(() => {
      sessionStorage.setItem("planner.tok", JSON.stringify({
        token: "test-token-ascii-only", expiresAt: Date.now() + 3600e3, email: "me@example.com" }));
    });
    const p8 = await page(ctx7);
    await ctx7.route("**/accounts.google.com/**", (r) => r.abort());
  await ctx7.route("**/upload/drive/v3/**", (r) => r.fulfill({ json: { id: "W" } }));
    await ctx7.route("**/cdnjs.cloudflare.com/**", (r) => {
      const f = r.request().url().split("/").pop();
      const file = join(CDN, f);
      if (!existsSync(file)) return r.abort();
      return r.fulfill({ body: readFileSync(file),
                         contentType: "text/javascript; charset=utf-8" });
    });
    await ctx7.route("**/www.googleapis.com/drive/v3/**", (r) => {
      const u = decodeURIComponent(r.request().url());
      if (u.includes("alt=media")) {
        return r.fulfill({ body: readFileSync(PDF), contentType: "application/pdf" });
      }
      if (u.includes("files/PDFROOT0000000000000000000000?")) {
        return r.fulfill({ json: { id: "PDFROOT0000000000000000000000", mimeType: F } });
      }
      if (u.includes("in parents")) {
        return r.fulfill({ json: { files: [
          { id: "pp", name: "계약서.pdf", mimeType: "application/pdf", size: "844" }] } });
      }
      return r.fulfill({ json: { files: [] } });
    });
    await ctx7.route("**/sheets.googleapis.com/**", (r) => r.fulfill({ json: { values: [] } }));

    await p8.goto(s.url + "#/docs", { waitUntil: "networkidle" });
    await p8.waitForSelector("#dsave", { timeout: 8000 });
    await p8.fill("#dref",
      "https://drive.google.com/drive/folders/PDFROOT0000000000000000000000");
    await p8.click("#dsave");
    await p8.waitForSelector("#dlist button.row", { timeout: 8000 });
    await p8.locator('#dlist button.row', { hasText: "계약서" }).click();

    // ⚠️ 여기가 핵심이다. 예전엔 <iframe> 에 맡겼는데 안드로이드에서는 내장 뷰어가
    //    있기도 없기도 해서 빈 칸이 나왔다. 이제 장마다 <img> 로 그린다.
    await p8.waitForSelector(".vpage", { timeout: 30000 });
    await p8.waitForFunction(() => document.querySelectorAll(".vpage").length >= 2,
                             null, { timeout: 30000 });
    const n = await p8.locator(".vpage").count();
    ok("두 장짜리 PDF 가 두 장으로 그려진다", n === 2, n + "장");
    ok("iframe 을 쓰지 않는다", (await p8.locator("iframe").count()) === 0);
    ok("장마다 그림이다", (await p8.locator(".vpage").first().getAttribute("src")).startsWith("blob:"));

    // 아래로 이어 붙었는지 — 둘째 장이 첫 장 아래에 있어야 한다
    const ys = await p8.locator(".vpage").evaluateAll(
      (els) => els.map((e) => Math.round(e.getBoundingClientRect().top)));
    ok("장이 아래로 이어 붙는다", ys[1] > ys[0], ys.join(" → "));
    const w = await p8.locator(".vpage").first().evaluate((e) => e.getBoundingClientRect().width);
    ok("장이 화면 폭에 맞는다", w > 300 && w <= 412, Math.round(w) + "px");

    // 그림과 똑같이 확대·스크롤된다 — 조작이 하나여야 한다
    await p8.locator("#vin").click();
    ok("PDF 도 확대된다", (await p8.locator(".vpct").textContent()) === "150%");
    ok("PDF 칸도 스크롤을 막지 않는다",
       (await p8.locator(".vscroll").evaluate((e) => getComputedStyle(e).touchAction)) === "auto");
    await ctx7.close();
  }
}

if (mine("14")) {
  console.log("\n[14] 일정 / 할일");
  // ⚠️ 한국 시간으로 돌린다. 이 컨테이너는 UTC 라 그냥 두면 14:30(+09:00) 이
  //    05:30 으로 보이고, 종일 일정이 전날로 밀리는지도 확인할 수 없다.
  const ctx8 = await browser.newContext({
    viewport: { width: 412, height: 900 },
    timezoneId: "Asia/Seoul", locale: "ko-KR" });
  await ctx8.addInitScript(() => {
    sessionStorage.setItem("planner.tok", JSON.stringify({
      token: "test-token-ascii-only", expiresAt: Date.now() + 3600e3, email: "me@example.com" }));
  });
  const p9 = await page(ctx8);
  const d = (n) => { const x = new Date(); x.setDate(x.getDate() + n);
    return `${x.getFullYear()}-${String(x.getMonth()+1).padStart(2,"0")}-${String(x.getDate()).padStart(2,"0")}`; };
  const patched = [];
  const posted = [];
  const deleted = [];
  await ctx8.route("**/accounts.google.com/**", (r) => r.abort());
  await ctx8.route("**/sheets.googleapis.com/**", (r) => r.fulfill({ json: { values: [] } }));
  await ctx8.route("**/www.googleapis.com/calendar/v3/**", (r) => {
    const u = decodeURIComponent(r.request().url());
    if (u.includes("calendarList")) return r.fulfill({ json: { items: [
      { id: "primary", summary: "내 캘린더", primary: true },
      { id: "bad@g", summary: "탈난 캘린더", selected: true }] } });
    if (u.includes("calendars/bad%40g") || u.includes("calendars/bad@g")) {
      return r.fulfill({ status: 500, json: { error: { message: "boom" } } });
    }
    return r.fulfill({ json: { items: [
      // 종일 일정 — UTC 로 읽으면 한국에서 전날로 밀린다
      { id: "e1", start: { date: d(0) }, summary: "오늘 종일건" },
      { id: "e2", start: { dateTime: d(1) + "T14:30:00+09:00" }, summary: "내일 출고" },
      { id: "e3", start: { dateTime: d(5) + "T09:00:00+09:00" }, summary: "다음주 계약" },
    ] } });
  });
  await ctx8.route("**/tasks.googleapis.com/**", (r) => {
    const u = decodeURIComponent(r.request().url());
    if (r.request().method() === "PATCH") { patched.push(u); return r.fulfill({ json: {} }); }
    if (r.request().method() === "DELETE") { deleted.push(u); return r.fulfill({ status: 204, body: "" }); }
    if (r.request().method() === "POST") {
      posted.push({ url: u, body: r.request().postDataJSON() });
      return r.fulfill({ json: { id: "t9", title: "서류 챙기기" } });
    }
    if (u.includes("users/@me/lists")) return r.fulfill({ json: { items: [
      { id: "L1", title: "업무" }] } });
    return r.fulfill({ json: { items: [
      { id: "t1", title: "심사서류 받기", notes: "김상현", due: d(1) + "T00:00:00.000Z" },
      { id: "t2", title: "기한없는 할일" },
    ] } });
  });
  await ctx8.route("**/www.googleapis.com/drive/v3/**", (r) => r.fulfill({ json: { files: [] } }));

  await p9.goto(s.url + "#/agenda", { waitUntil: "networkidle" });
  await p9.waitForSelector("#agevents .evrow", { timeout: 10000 });
  const evs = await p9.locator("#agevents .evrow .t").allTextContents();
  ok("일정이 날짜순으로 나온다",
     JSON.stringify(evs) === '["오늘 종일건","내일 출고","다음주 계약"]', evs.join(", "));
  ok("종일 일정은 '종일' 로 나온다",
     (await p9.locator("#agevents .evtime").first().textContent()) === "종일");
  ok("시각이 있는 일정은 시각이 나온다",
     (await p9.locator("#agevents .evtime").nth(1).textContent()) === "14:30");

  // ⚠️ 종일 일정을 new Date("2026-08-14") 로 읽으면 UTC 자정이라 한국에서 전날이 된다
  const seps = await p9.locator("#agevents .daysep").allTextContents();
  ok("종일 일정이 전날로 밀리지 않는다", seps[0].startsWith("오늘"), seps.join(" | "));
  ok("오늘·내일을 말로 알려 준다",
     seps[0].startsWith("오늘") && seps[1].startsWith("내일"), seps.join(" | "));

  // 캘린더 하나가 탈났으면 조용히 넘어가면 안 된다
  ok("못 불러온 캘린더가 있으면 알려 준다",
     (await p9.locator("#agwarn .notice").textContent()).includes("탈난 캘린더"));

  const tks = await p9.locator("#agtasks .taskbody .t").allTextContents();
  ok("할일이 나온다 (기한 있는 것 먼저)",
     JSON.stringify(tks) === '["심사서류 받기","기한없는 할일"]', tks.join(", "));
  ok("기한을 '내일' 로 알려 준다",
     (await p9.locator("#agtasks .tag").first().textContent()).startsWith("내일"));

  // 체크 — 밖에서 엄지로 누르는 게 이 화면의 쓸모다
  const h = await p9.locator(".tickbtn").first().evaluate((e) => e.getBoundingClientRect().height);
  ok("체크 단추가 엄지로 누를 만큼 크다", h >= 40, Math.round(h) + "px");
  await p9.locator(".tickbtn").first().click();
  await p9.waitForTimeout(500);
  ok("체크하면 목록에서 바로 빠진다",
     (await p9.locator("#agtasks .taskbody .t").allTextContents()).length === 1);
  ok("구글에 '했다' 고 보낸다", patched.length === 1, patched.length + "건");

  // 홈 = PC 대시보드와 같은 카드 — 인사 · 내 할일 · 다가오는 일정 · 이번 주 · 다음 주
  ok("홈 첫머리에 인사말", (await p9.locator("#aghello").textContent()).startsWith("안녕하세요!"));
  ok("카드 네 장", (await p9.locator(".dashgrid .card").count()) === 4);
  ok("탭 이름은 '홈'", (await p9.locator('nav.tabs a[data-tab="/agenda"]').textContent()).includes("홈"));
  // 할일 추가 — 구글 할일 기본 목록에 넣는다(PC 앱에도 뜬다)
  await p9.click("#agadd");
  ok("[할일 추가] 를 누르면 적는 칸이 열린다", await p9.locator("#agform").isVisible());
  await p9.fill("#agtitle", "서류 챙기기");
  await p9.fill("#agdue", d(2));
  await p9.click("#agsave");
  await p9.waitForTimeout(600);
  ok("구글 할일에 제목·기한을 넣는다",
     posted.length === 1 && posted[0].url.includes("lists/@default/tasks")
     && posted[0].body.title === "서류 챙기기" && posted[0].body.due === d(2) + "T00:00:00.000Z",
     JSON.stringify(posted));
  ok("넣고 나면 칸이 닫힌다", await p9.locator("#agform").isHidden());

  // 할일을 누르면 그 자리에서 고친다 · 지운다(플로우처럼)
  const nPatch = patched.length;
  await p9.locator("#agtasks .taskbody[data-edit]").first().click();
  await p9.waitForSelector("#agedit", { timeout: 4000 });
  ok("할일을 누르면 그 자리에서 고치는 칸", (await p9.locator("#etitle").inputValue()).length > 0);
  await p9.fill("#etitle", "기한없는 할일 — 고침");
  await p9.fill("#edue", d(3));
  await p9.click("#esave2");
  await p9.waitForTimeout(500);
  ok("고친 제목·기한을 구글에 보낸다", patched.length === nPatch + 1, patched.length - nPatch);
  ok("화면에 바로 반영", (await p9.locator("#agtasks .taskbody .t").allTextContents())
     .includes("기한없는 할일 — 고침"));
  await p9.locator("#agtasks .taskbody[data-edit]").first().click();
  await p9.waitForSelector("#edel");
  p9.once("dialog", (dl) => dl.accept());
  await p9.click("#edel");
  await p9.waitForTimeout(500);
  ok("지우기는 구글에서 지운다(DELETE)", deleted.length === 1, deleted.join(" "));
  ok("목록에서 바로 빠진다", !(await p9.locator("#agedit").count()));

  // 껐다 켜도 캐시로 뜬다
  await ctx8.route("**/www.googleapis.com/calendar/v3/**", (r) => r.abort());
  await ctx8.route("**/tasks.googleapis.com/**", (r) => r.abort());
  const p10 = await page(ctx8);
  await p10.goto(s.url + "#/agenda");
  await p10.waitForSelector("#agevents .evrow", { timeout: 10000 });
  ok("구글이 안 되어도 캐시로 일정이 뜬다",
     (await p10.locator("#agevents .evrow").count()) === 3);
  await ctx8.close();
}

if (mine("15")) {
  console.log("\n[15] 수당계산기");
  const ctx9 = await browser.newContext({
    viewport: { width: 412, height: 900 },
    timezoneId: "Asia/Seoul", locale: "ko-KR" });
  await ctx9.addInitScript(() => {
    sessionStorage.setItem("planner.tok", JSON.stringify({
      token: "test-token-ascii-only", expiresAt: Date.now() + 3600e3, email: "me@example.com" }));
  });
  const p11 = await page(ctx9);
  await ctx9.route("**/accounts.google.com/**", (r) => r.abort());
  await ctx9.route("**/www.googleapis.com/**", (r) => r.fulfill({ json: { files: [] } }));
  await ctx9.route("**/tasks.googleapis.com/**", (r) => r.fulfill({ json: { items: [] } }));
  await ctx9.route("**/sheets.googleapis.com/**", (r) => {
    const u = decodeURIComponent(r.request().url());
    if (u.includes("수당율")) return r.fulfill({ json: { values: [
      ["브랜드", "차종", "수당율(%)", "화물차"],
      ["현대", "쏘나타 / HEV", "6.0", "FALSE"],
      ["현대", "GV80", "4.1", "FALSE"],
      ["현대", "포터", "7.0", "TRUE"],
      ["기아", "카니발", "6.0", "FALSE"],
    ] } });
    return r.fulfill({ json: { values: [] } });
  });

  await p11.goto(s.url + "#/calc", { waitUntil: "networkidle" });
  await p11.waitForSelector("#ccars button.carrow", { timeout: 10000 });
  ok("현대 차종이 나온다", (await p11.locator("#ccars .t").count()) === 3);

  await p11.click('#cbrand button[data-b="kia"]');
  await p11.waitForTimeout(200);
  ok("기아로 바꾸면 기아 차종만 나온다",
     JSON.stringify(await p11.locator("#ccars .t").allTextContents()) === '["카니발"]');
  await p11.click('#cbrand button[data-b="hyundai"]');
  await p11.waitForTimeout(200);

  await p11.fill("#ccar", "ㅅㄴㅌ");
  await p11.waitForTimeout(200);
  ok("차종을 초성으로 찾는다",
     JSON.stringify(await p11.locator("#ccars .t").allTextContents()) === '["쏘나타 / HEV"]');
  await p11.fill("#ccar", "");
  await p11.waitForTimeout(200);

  // 차량가는 치는 동안 1,000 단위가 붙어야 한다
  await p11.locator("#cprice").pressSequentially("57035000", { delay: 8 });
  ok("차량가에 1,000 단위가 붙는다",
     (await p11.locator("#cprice").inputValue()) === "57,035,000",
     await p11.locator("#cprice").inputValue());

  await p11.locator('#ccars button.carrow', { hasText: "GV80" }).click();
  await p11.waitForTimeout(150);
  // 파이썬 정답: calc(57035000, 4.1, False, 70, False) = 1,367,859
  ok("PC 앱과 같은 금액이 나온다",
     (await p11.locator("#cres").textContent()) === "₩ 1,367,859",
     await p11.locator("#cres").textContent());
  ok("적용한 수당율을 보여 준다",
     (await p11.locator("#crate").textContent()).includes("4.1%"));

  await p11.check("#cfree");
  await p11.waitForTimeout(150);
  // calc(57035000, 4.1, False, 70, True) = 1,298,641
  ok("면세를 켜면 금액이 바뀐다",
     (await p11.locator("#cres").textContent()) === "₩ 1,298,641",
     await p11.locator("#cres").textContent());
  await p11.uncheck("#cfree");

  await p11.fill("#cpay", "100");
  await p11.waitForTimeout(150);
  const want100 = (57035000 / 1.1572) * 0.041 * 1.0 * 0.967;
  ok("지급율을 바꾸면 반영된다",
     (await p11.locator("#cres").textContent())
     === "₩ " + Math.trunc(want100).toLocaleString("ko-KR"),
     await p11.locator("#cres").textContent());

  // 시트에 '수당율' 탭이 없어도 앱에 든 기본 표로 계산돼야 한다 —
  // PC 앱이 그렇게 동작한다. 폰만 못 쓰면 안 된다.
  ok("어느 표로 계산하는지 알려 준다",
     (await p11.locator("#csrc").textContent()).includes("공용 시트"),
     await p11.locator("#csrc").textContent());

  // v1.83 — 결과 바로 아래 조건 한 줄 · 지급율 오타 · 면세 체크 되살리기
  ok("결과 아래에 무엇으로 계산했는지 한 줄로", (await p11.locator("#crate").textContent())
     === "GV80 · 지급율 100% · 수당율 4.1% (승용차)", await p11.locator("#crate").textContent());
  await p11.fill("#cpay", "100%");
  await p11.waitForTimeout(80);
  ok('"100%" 처럼 % 를 붙여도 읽는다', (await p11.locator("#cres").textContent())
     === "₩ " + Math.trunc(want100).toLocaleString("ko-KR"));
  await p11.fill("#cpay", "5,5");
  await p11.waitForTimeout(80);
  ok('"5,5" 는 조용히 70% 로 계산하지 않고 알린다', (await p11.locator("#cres").textContent()) === "₩ 0"
     && (await p11.locator("#crate").textContent()).includes("숫자로만")
     && (await p11.locator("#cpay").getAttribute("aria-invalid")) === "true" && await p11.locator("#ccopy").isDisabled());
  await p11.fill("#cpay", "70");
  await p11.check("#cfree");
  await p11.goto(s.url + "#/about");
  await p11.waitForSelector("#pushcard");
  await p11.goto(s.url + "#/calc");
  await p11.waitForSelector("#ccars button.carrow");
  ok("다른 탭에 다녀와도 면세 체크 · 고른 차종 · 금액이 그대로", await p11.locator("#cfree").isChecked()
     && (await p11.locator("#cres").textContent()) === "₩ 1,298,641"
     && (await p11.locator('#ccars button[aria-pressed="true"] .t').textContent()) === "GV80",
     await p11.locator("#cres").textContent());

  await p11.click("#creset");
  await p11.waitForTimeout(200);
  ok("초기화하면 0 으로 돌아온다", (await p11.locator("#cres").textContent()) === "₩ 0");
  ok("초기화하면 지급율이 70 으로 돌아온다",
     (await p11.locator("#cpay").inputValue()) === "70");
  await ctx9.close();
}

if (mine("16")) {
  console.log("\n[16] 수당율 탭이 없을 때 — 앱에 든 기본 표로 계산되나");
  const ctxA = await browser.newContext({
    viewport: { width: 412, height: 900 }, timezoneId: "Asia/Seoul", locale: "ko-KR" });
  await ctxA.addInitScript(() => {
    sessionStorage.setItem("planner.tok", JSON.stringify({
      token: "test-token-ascii-only", expiresAt: Date.now() + 3600e3, email: "me@example.com" }));
  });
  const pA = await page(ctxA);
  await ctxA.route("**/accounts.google.com/**", (r) => r.abort());
  await ctxA.route("**/www.googleapis.com/**", (r) => r.fulfill({ json: { files: [] } }));
  await ctxA.route("**/tasks.googleapis.com/**", (r) => r.fulfill({ json: { items: [] } }));
  await ctxA.route("**/sheets.googleapis.com/**", (r) => r.fulfill({ status: 400, json: {
    error: { code: 400, message: "Unable to parse range: '수당율'!A1:D" } } }));

  await pA.goto(s.url + "#/calc", { waitUntil: "networkidle" });
  await pA.waitForSelector("#ccars button.carrow", { timeout: 10000 });
  const n = await pA.locator("#ccars .t").count();
  ok("탭이 없어도 차종이 나온다", n === 42, n + "종");
  ok("기본 표를 쓰고 있다고 알려 준다",
     (await pA.locator("#csrc").textContent()).includes("기본"),
     await pA.locator("#csrc").textContent());
  ok("PC 앱에서 저장하라고 일러 준다",
     (await pA.locator("#cerr").textContent()).includes("PC 앱"));

  await pA.locator("#cprice").pressSequentially("57035000", { delay: 5 });
  await pA.locator('#ccars button.carrow', { hasText: "GV80" }).first().click();
  await pA.waitForTimeout(150);
  ok("기본 표로도 PC 와 같은 금액이 나온다",
     (await pA.locator("#cres").textContent()) === "₩ 1,367,859",
     await pA.locator("#cres").textContent());
  await ctxA.close();
}

if (mine("17")) {
  console.log("\n[17] 시트 주소를 안 정했을 때 · 계정이 바뀌었을 때");
  // (가) 기본 주소를 없앴으므로, 아무것도 안 정한 상태면 넣으라고 해야 한다.
  //      예전엔 여기에 특정인의 시트 주소가 박혀 있어서, 다른 직원이 자기
  //      계정으로 로그인해도 남의 고객 목록이 그대로 열렸다.
  const ctxB = await browser.newContext({ viewport: { width: 412, height: 900 } });
  await ctxB.addInitScript(() => {
    sessionStorage.setItem("planner.tok", JSON.stringify({
      token: "test-token-ascii-only", expiresAt: Date.now() + 3600e3, email: "me@example.com" }));
  });
  const pB = await page(ctxB);
  const asked = [];
  await ctxB.route("**/accounts.google.com/**", (r) => r.abort());
  await ctxB.route("**/oauth2/v3/userinfo", (r) => r.fulfill({ json: { email: "me@example.com" } }));
  await ctxB.route("**/sheets.googleapis.com/**", (r) => {
    asked.push(decodeURIComponent(r.request().url()));
    return r.fulfill({ json: { values: [] } });
  });
  await ctxB.route("**/www.googleapis.com/**", (r) => r.fulfill({ json: { files: [] } }));
  await ctxB.route("**/tasks.googleapis.com/**", (r) => r.fulfill({ json: { items: [] } }));

  await pB.goto(s.url + "#/customers", { waitUntil: "networkidle" });
  await pB.waitForTimeout(1200);
  const msg = await pB.locator("#clist .empty").first().textContent();
  ok("시트를 안 정했으면 정하라고 한다", msg.includes("시트 설정"), msg.slice(0, 40));
  ok("시트가 없으면 [고객관리 시트 만들기] 단추(v1.47)", await pB.locator("#cmake").count() === 1);
  await pB.click("#cmake");
  await pB.waitForTimeout(300);
  ok("누르면 시트 설정 화면의 만들기 칸으로", await pB.locator("#smake").count() === 1
     && (await pB.locator("#smakemsg").count()) === 1);
  await pB.goto(s.url + "#/customers", { waitUntil: "networkidle" });
  await pB.waitForTimeout(600);
  // ⚠️ 남의 시트 주소가 박혀 있으면 안 된다 — 안 정했는데 조회를 시도하면 그 뜻이다
  ok("정하지 않았으면 고객 시트를 아예 조회하지 않는다",
     !asked.some((u) => u.includes("미출고차량")), asked.join(" "));
  ok("로그인한 계정을 화면에 보여 준다",
     (await pB.locator("#whochip").textContent()) === "me@example.com");
  await ctxB.close();

  // (나) 계정이 바뀌면 앞사람 자료가 남으면 안 된다.
  const ctxC = await browser.newContext({ viewport: { width: 412, height: 900 } });
  await seed(ctxC, {
    account: "앞사람@example.com",
    sheet: { id: "SECRETSHEET", tab: "미출고차량" },
    driveFolder: "앞사람 서류함",
    "split:kb": 300,
  });
  await ctxC.addInitScript(() => {
    sessionStorage.setItem("planner.tok", JSON.stringify({
      token: "test-token-ascii-only", expiresAt: Date.now() + 3600e3, email: "" }));
  });
  const pC = await page(ctxC);
  const touched = [];
  await ctxC.route("**/accounts.google.com/**", (r) => r.abort());
  await ctxC.route("**/oauth2/v3/userinfo", (r) =>
    r.fulfill({ json: { email: "새사람@example.com" } }));
  await ctxC.route("**/sheets.googleapis.com/**", (r) => {
    touched.push(decodeURIComponent(r.request().url()));
    return r.fulfill({ json: { values: [] } });
  });
  await ctxC.route("**/www.googleapis.com/drive/v3/**", (r) => {
    touched.push(decodeURIComponent(r.request().url()));
    return r.fulfill({ json: { files: [] } });
  });
  await ctxC.route("**/tasks.googleapis.com/**", (r) => r.fulfill({ json: { items: [] } }));
  await ctxC.route("**/www.googleapis.com/calendar/v3/**", (r) => r.fulfill({ json: { items: [] } }));

  await pC.goto(s.url + "#/customers", { waitUntil: "networkidle" });
  await pC.waitForTimeout(2000);
  const left = await pC.evaluate(() => new Promise((res) => {
    const q = indexedDB.open("planner", 1);
    q.onsuccess = () => {
      const t = q.result.transaction("meta", "readonly").objectStore("meta");
      const a = t.getAllKeys();
      a.onsuccess = () => {
        const g = q.result.transaction("meta", "readonly").objectStore("meta").get("account");
        g.onsuccess = () => res({ keys: a.result, account: g.result });
      };
    };
  }));
  ok("계정이 바뀌면 앞사람 계정을 새 계정으로 바꾼다",
     left.account === "새사람@example.com", String(left.account));
  ok("앞사람의 시트 주소를 지운다", !left.keys.includes("sheet"), left.keys.join(","));
  ok("앞사람의 서류 폴더도 지운다", !left.keys.includes("driveFolder"), left.keys.join(","));
  ok("화면 설정(목록 너비)은 남긴다", left.keys.includes("split:kb"), left.keys.join(","));
  ok("앞사람 시트를 조회하지 않는다",
     !touched.some((u) => u.includes("SECRETSHEET")),
     touched.filter((u) => u.includes("SECRET")).join(" "));
  const m2 = await pC.locator("#clist .empty").first().textContent();
  ok("새 계정에는 시트를 다시 정하라고 한다", m2.includes("시트 설정"), m2.slice(0, 40));
  await ctxC.close();
}

if (mine("18")) {
  console.log("\n[18] 넓은 화면에서 서류가 지나치게 커지지 않는다");
  const ctxD = await browser.newContext({ viewport: { width: 1600, height: 1000 } });
  await seed(ctxD, { account: "me@example.com", driveFolder: "1AbCdEfGhIjKlMnOpQrStUvWxYz01234" });
  await ctxD.addInitScript(() => {
    sessionStorage.setItem("planner.tok", JSON.stringify({
      token: "test-token-ascii-only", expiresAt: Date.now() + 3600e3, email: "me@example.com" }));
  });
  const F = "application/vnd.google-apps.folder";
  const PNG2 = Buffer.from(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==",
    "base64");
  const pD = await page(ctxD);
  await ctxD.route("**/accounts.google.com/**", (r) => r.abort());
  await ctxD.route("**/upload/drive/v3/**", (r) => r.fulfill({ json: { id: "W" } }));
  await ctxD.route("**/sheets.googleapis.com/**", (r) => r.fulfill({ json: { values: [] } }));
  await ctxD.route("**/tasks.googleapis.com/**", (r) => r.fulfill({ json: { items: [] } }));
  await ctxD.route("**/www.googleapis.com/calendar/v3/**", (r) => r.fulfill({ json: { items: [] } }));
  await ctxD.route("**/www.googleapis.com/drive/v3/**", (r) => {
    const u = decodeURIComponent(r.request().url());
    if (u.includes("alt=media")) return r.fulfill({ body: PNG2, contentType: "image/png" });
    if (u.includes("files/1AbCdEfGhIjKlMnOpQrStUvWxYz01234?")) {
      return r.fulfill({ json: { id: "1AbCdEfGhIjKlMnOpQrStUvWxYz01234", mimeType: F } });
    }
    if (u.includes("in parents")) return r.fulfill({ json: { files: [
      { id: "z1", name: "계약서.jpg", mimeType: "image/jpeg", size: "1000" }] } });
    return r.fulfill({ json: { files: [] } });
  });

  await pD.goto(s.url + "#/docs", { waitUntil: "networkidle" });
  await pD.waitForSelector("#dlist button.row", { timeout: 10000 });
  await pD.locator("#dlist button.row").first().click();
  await pD.waitForSelector(".vimg", { timeout: 10000 });
  const box = await pD.evaluate(() => {
    const i = document.querySelector(".vimg").getBoundingClientRect();
    const v = document.querySelector(".vscroll").getBoundingClientRect();
    return { img: Math.round(i.width), imgX: Math.round(i.x),
             pane: Math.round(v.width), paneX: Math.round(v.x) };
  });
  // ⚠️ PC 처럼 넓은 화면에서 width:100% 만 두면 서류 한 장이 화면 전체로 늘어나
  //    오히려 읽기 어렵다. 종이가 편히 읽히는 폭까지만 키운다.
  ok("넓은 화면에서 서류가 화면 전체로 늘어나지 않는다",
     box.img <= 820, box.img + "px (칸 " + box.pane + "px)");
  ok("서류가 가운데에 온다",
     Math.abs((box.imgX - box.paneX) - (box.pane - box.img) / 2) < 3,
     `img x=${box.imgX} pane x=${box.paneX}`);
  await ctxD.close();
}

if (mine("19")) {
  console.log("\n[19] 설정이 계정을 따라다니는지 (드라이브 앱 전용 폴더)");
  // 이 기기에는 아무것도 없다. 그런데 PC 앱이 올려 둔 설정이 계정에 있다.
  // → 폰에서 아무것도 입력하지 않아도 그대로 쓸 수 있어야 한다.
  const ctxE = await browser.newContext({ viewport: { width: 412, height: 900 } });
  await ctxE.addInitScript(() => {
    sessionStorage.setItem("planner.tok", JSON.stringify({
      token: "test-token-ascii-only", expiresAt: Date.now() + 3600e3, email: "me@example.com" }));
  });
  const pE = await page(ctxE);
  let PCCFG = JSON.stringify({ sheetId: "PCSHEET123", sheetName: "미출고차량(PC)",
                               filesDriveFolder: "PC 서류함" });
  let PCTIMES = {};
  const wrote = [];
  await ctxE.route("**/accounts.google.com/**", (r) => r.abort());
  await ctxE.route("**/tasks.googleapis.com/**", (r) => r.fulfill({ json: { items: [] } }));
  await ctxE.route("**/www.googleapis.com/calendar/v3/**", (r) => r.fulfill({ json: { items: [] } }));
  await ctxE.route("**/upload/drive/v3/**", async (r) => {
    wrote.push(r.request().postData() || "");
    return r.fulfill({ json: { id: "W1" } });
  });
  await ctxE.route("**/www.googleapis.com/drive/v3/**", (r) => {
    const u = decodeURIComponent(r.request().url());
    if (u.includes("appDataFolder") && u.includes("planner_web.json")) {
      return r.fulfill({ json: { files: [] } });          // 웹앱 파일은 아직 없다
    }
    if (u.includes("appDataFolder") && u.includes("planner_sync.json")) {
      return r.fulfill({ json: { files: [{ id: "SYNC1", name: "planner_sync.json" }] } });
    }
    if (u.includes("files/SYNC1") && u.includes("alt=media")) {
      return r.fulfill({ body: JSON.stringify({ files: { "plan_cfg.json": PCCFG }, times: PCTIMES }),
                         contentType: "application/json" });
    }
    return r.fulfill({ json: { files: [] } });
  });
  const asked = [];
  await ctxE.route("**/sheets.googleapis.com/**", (r) => {
    asked.push(decodeURIComponent(r.request().url()));
    return r.fulfill({ json: { values: [] } });
  });

  await pE.goto(s.url + "#/customers", { waitUntil: "networkidle" });
  await pE.waitForTimeout(2000);
  // ⚠️ 이게 핵심이다. 폰에서 시트 주소를 한 번도 넣지 않았는데, PC 에 넣어 둔
  //    값을 계정에서 물려받아 바로 조회해야 한다.
  ok("PC 에 넣어 둔 시트를 그대로 물려받는다",
     asked.some((u) => u.includes("PCSHEET123")),
     asked.filter((u) => u.includes("spreadsheets/")).map((u) => u.slice(46, 60)).join(" "));
  ok("탭 이름도 물려받는다",
     asked.some((u) => u.includes("미출고차량(PC)")),
     asked.filter((u) => u.includes("!A1:Q")).map((u) => u.slice(-60)).join(" "));

  await pE.click('nav.tabs a[data-tab="/docs"]');
  await pE.waitForTimeout(800);
  ok("서류 폴더도 물려받아 설정 화면이 안 뜬다",
     (await pE.locator("#dsave").count()) === 0);

  // 폰에서 바꾸면 계정에도 올라가야 한다 — 다음에 PC 나 다른 기기에서 쓰게
  await pE.click('nav.tabs a[data-tab="/customers"]');
  await pE.waitForSelector("#cconf", { timeout: 8000 });
  await pE.click("#cconf");
  await pE.waitForSelector("#sid");
  await pE.fill("#sid", "PHONESHEET9");
  await ctxE.route("**/sheets.googleapis.com/**", (r) => {
    const u = decodeURIComponent(r.request().url());
    asked.push(u);
    if (u.includes("fields=properties.title")) return r.fulfill({ json: {
      properties: { title: "폰에서 바꾼 시트" }, sheets: [{ properties: { title: "미출고차량" } }] } });
    return r.fulfill({ json: { values: [] } });
  });
  await pE.click("#sload");
  await pE.waitForTimeout(900);
  ok("폰에서 바꾼 설정을 계정에 올린다",
     wrote.some((b) => b.includes("PHONESHEET9")), wrote.join(" | ").slice(0, 120));

  // v1.29 — 그 뒤 PC 에서 시트·서류 폴더를 바꾸면, 이 기기에 이미 설정이 있어도 로그인만 돼 있으면 따라간다
  PCCFG = JSON.stringify({ sheetId: "PCSHEET2", sheetName: "새 시트(PC)", filesDriveFolder: "PC 새 서류함" });
  PCTIMES = { "plan_cfg.json": new Date(Date.now() + 60e3).toISOString().replace(/\.\d{3}Z$/, "Z") };
  asked.length = 0;
  await ctxE.route("**/sheets.googleapis.com/**", (r) => {
    asked.push(decodeURIComponent(r.request().url()));
    return r.fulfill({ json: { values: [] } });
  });
  await pE.reload({ waitUntil: "networkidle" });
  await pE.waitForTimeout(2500);
  ok("PC 에서 나중에 바꾼 시트를 따라간다(이 기기에 설정이 있어도)",
     asked.some((u) => u.includes("PCSHEET2")) && asked.some((u) => u.includes("새 시트(PC)")),
     asked.filter((u) => u.includes("spreadsheets/")).map((u) => u.slice(46, 60)).join(" "));
  const folderNow = await pE.evaluate(async () => (await import("./js/store.js")).get("meta", "driveFolder"));
  ok("서류 폴더도 PC 의 새 것으로", JSON.stringify(folderNow).includes("PC 새 서류함"), JSON.stringify(folderNow));
  // 어느 쪽을 쓸지 — 나중에 바꾼 쪽(웹에서 나중에 바꿨으면 웹)
  const pick = await pE.evaluate(async () => {
    const m = await import("./js/appdata.js");
    const pc = { files: { "plan_cfg.json": JSON.stringify({ sheetId: "P", sheetName: "PT", filesDriveFolder: "PF" }) },
                 times: { "plan_cfg.json": "2026-11-09T01:00:00Z" } };
    return {
      pcNewer: m.pickSettings({ sheetId: "W", sheetTab: "WT", updatedAt: "2026-11-08T00:00:00.000Z" }, pc),
      webNewer: m.pickSettings({ sheetId: "W", sheetTab: "WT", updatedAt: "2026-11-10T00:00:00.000Z" }, pc),
      webFolderOnly: m.pickSettings({ driveFolder: "WF", updatedAt: "2026-11-10T00:00:00.000Z" }, pc),
      none: m.pickSettings(null, null),
    };
  });
  ok("고르는 규칙 — PC 가 나중이면 PC · 웹이 나중이면 웹 · 칸마다 따로 · 없으면 null",
     pick.pcNewer.sheetId === "P" && pick.pcNewer.sheetTab === "PT"
     && pick.webNewer.sheetId === "W" && pick.webNewer.driveFolder === "PF"
     && pick.webFolderOnly.sheetId === "P" && pick.webFolderOnly.driveFolder === "WF" && pick.none === null,
     JSON.stringify(pick));
  await ctxE.close();
}

if (mine("20")) {
  console.log("\n[20] 주간 요약 — 폰에서");
  const ctxF = await browser.newContext({
    viewport: { width: 412, height: 900 }, timezoneId: "Asia/Seoul", locale: "ko-KR",
    permissions: ["clipboard-read", "clipboard-write"] });
  await seed(ctxF, { account: "me@example.com",
                     sheet: { id: "WKSHEET", tab: "미출고차량" } });
  await ctxF.addInitScript(() => {
    sessionStorage.setItem("planner.tok", JSON.stringify({
      token: "test-token-ascii-only", expiresAt: Date.now() + 3600e3, email: "me@example.com" }));
  });
  const pF = await page(ctxF);
  // 오늘을 기준으로 이번 주 안의 날짜를 만든다(실행하는 날에 따라 안 흔들리게)
  const now = new Date();
  const wd = (now.getDay() + 6) % 7;
  const monday = new Date(now.getFullYear(), now.getMonth(), now.getDate() - wd);
  const fmt = (d) => `${d.getFullYear()}. ${d.getMonth() + 1}. ${d.getDate()}`;
  const plus = (n) => { const x = new Date(monday); x.setDate(x.getDate() + n); return x; };
  const HDR = ["순번", "고객명/사업자", "금융사", "차종", "차량가격", "금융수수료",
               "대리점 수당", "합계", "특판/대리점", "계약일(발주)", "출고일", "진행현황",
               "계약조건", "내용", "출고유형", "고객센터 번호", "사고접수연락처"];
  const SHEET = [
    HDR,
    ["1", "김상현", "우리금융캐피탈", "쏘나타", "", "", "", "500,000", "",
     fmt(plus(0)), fmt(plus(2)), "출고완료", "60개월", "", "", "", ""],
    ["2", "박영희", "KB캐피탈", "아이오닉5", "", "", "", "300,000", "",
     fmt(plus(1)), "", "심사중", "48개월", "", "", "", ""],
    ["3", "한지민", "IM캐피탈", "G70", "", "", "", "900,000", "",
     fmt(plus(1)), fmt(plus(3)), "취소", "60개월", "", "", "", ""],
  ];
  await ctxF.route("**/accounts.google.com/**", (r) => r.abort());
  await ctxF.route("**/www.googleapis.com/**", (r) => r.fulfill({ json: { files: [] } }));
  await ctxF.route("**/tasks.googleapis.com/**", (r) => r.fulfill({ json: { items: [] } }));
  const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-`
                   + `${String(d.getDate()).padStart(2, "0")}`;
  await ctxF.route("**/www.googleapis.com/calendar/v3/**", (r) => {
    const u = decodeURIComponent(r.request().url());
    if (u.includes("calendarList")) {
      return r.fulfill({ json: { items: [{ id: "primary", summary: "내 캘린더", primary: true }] } });
    }
    return r.fulfill({ json: { items: [
      { id: "n1", start: { dateTime: iso(plus(8)) + "T10:00:00+09:00" }, summary: "다음주 미팅" }] } });
  });
  await ctxF.route("**/sheets.googleapis.com/**", (r) => {
    const u = decodeURIComponent(r.request().url());
    if (u.includes("batchGet")) {
      return r.fulfill({ json: { valueRanges: [
        { values: SHEET.map((x) => x.slice(0, 17)) }, { values: SHEET.map(() => []) }] } });
    }
    return r.fulfill({ json: { values: [] } });
  });

  await pF.goto(s.url + "#/customers", { waitUntil: "networkidle" });
  await pF.waitForSelector("#clist button.row", { timeout: 10000 });
  await pF.click("#cweek");
  await pF.waitForSelector(".wksec", { timeout: 8000 });

  const heads = await pF.locator(".wkhead").allTextContents();
  ok("이번 주 출고·계약 칸이 있다",
     heads.some((h) => h.includes("이번 주 출고")) && heads.some((h) => h.includes("이번 주 계약")),
     heads.join(" | "));
  const body = await pF.locator("#body").innerText();
  const names = await pF.locator(".wkitem .t").allTextContents();
  ok("이번 주 출고에 그 고객이 뜬다", names.includes("김상현"), names.join(", "));
  // ⚠️ 취소 건은 실적에도 예정에도 들어가면 안 된다
  ok("취소된 계약은 안 들어간다", !names.includes("한지민"), names.join(", "));
  ok("수수료 합계를 적는다",
     (await pF.locator(".wknote").first().textContent()).includes("수수료 합계"),
     await pF.locator(".wknote").first().textContent());
  ok("몇 명으로 계산했는지 알려 준다", body.includes("명으로 계산"));

  // 고객을 누르면 그 고객 상세로
  await pF.locator(".wkitem").first().click();
  await pF.waitForTimeout(600);
  ok("고객을 누르면 상세로 간다",
     (await pF.locator("#cdetail h2").count()) === 1
     || (await pF.locator("#cment").count()) === 1,
     await pF.evaluate(() => location.hash));

  await pF.goBack();
  await pF.waitForTimeout(400);
  ok("뒤로 오면 주간 요약이 그대로", (await pF.locator(".wksec").count()) > 0);
  // 금요일 주간 보고 알림을 누르면 여기로 온다 — [복사] 로 본사 보고방에(v1.26)
  await pF.locator("#wkcopy").click();
  await pF.waitForTimeout(300);
  const wkClip = await pF.evaluate(() => navigator.clipboard.readText());
  ok("주간 요약 [복사] — PC 와 같은 글", wkClip.includes("주간 요약") && wkClip.includes("[이번 주 출고]")
     && wkClip.includes("김상현"), wkClip.slice(0, 80));
  // 알림으로 처음 열면(고객 줄이 아직 없다) — 줄이 오면 저절로 다시 그린다
  await pF.goto(s.url + "#/customers/week", { waitUntil: "domcontentloaded" });
  await pF.waitForFunction(() => {
    const b = document.querySelector("#wkcopy");
    return b && !b.disabled && document.querySelectorAll(".wkitem").length > 0;
  }, null, { timeout: 8000 }).catch(() => {});
  ok("주간 요약으로 바로 열어도 고객 줄이 오면 채워진다",
     (await pF.locator(".wkitem").count()) > 0 && !(await pF.locator("#wkcopy").isDisabled()));

  // 홈의 이번 주·다음 주 요약 — 고객 탭이 받아 둔 줄로 계산한다(새로 켜도 캐시로)
  await pF.goto(s.url + "#/agenda", { waitUntil: "networkidle" });
  await pF.waitForFunction(() => (document.querySelector("#dthis") || {}).textContent
    && document.querySelector("#dthis").textContent.includes("김상현"), null, { timeout: 8000 })
    .catch(() => {});
  ok("홈 '이번 주 요약' 에 이번 주 출고 고객", (await pF.locator("#dthis").textContent()).includes("김상현"));
  const nh = await pF.locator("#dnext .wkhead").allTextContents();
  ok("'다음 주 요약' — 일정·할일·출고 예정·계약 (PC 와 같다)",
     ["다음 주 일정", "다음 주 할일", "다음 주 출고 예정", "다음 주 계약"]
       .every((w) => nh.some((h) => h.includes(w))), nh.join(" | "));
  ok("다음 주 일정이 들어간다", (await pF.locator("#dnext").textContent()).includes("다음주 미팅"));
  ok("이번 주 일은 다음 주 칸에 안 들어간다", !(await pF.locator("#dnext").textContent()).includes("김상현"));
  await pF.click('#cardthis [data-copy="this"]');
  await pF.waitForTimeout(300);
  const clip = await pF.evaluate(() => navigator.clipboard.readText());
  ok("[복사] 는 PC 와 같은 글(카톡용)", clip.includes("주간 요약") && clip.includes("[이번 주 출고]")
     && clip.includes("김상현"), clip.slice(0, 60));
  await ctxF.close();
}

if (mine("21")) {
  console.log("\n[21] 폰에서 고객 고치기 — 시트를 망가뜨리지 않는지");
  const ctxG = await browser.newContext({
    viewport: { width: 412, height: 900 }, timezoneId: "Asia/Seoul", locale: "ko-KR" });
  await seed(ctxG, { account: "me@example.com",
                     sheet: { id: "EDSHEET", tab: "미출고차량" } });
  await ctxG.addInitScript(() => {
    sessionStorage.setItem("planner.tok", JSON.stringify({
      token: "test-token-ascii-only", expiresAt: Date.now() + 3600e3, email: "me@example.com" }));
  });
  const pG = await page(ctxG);
  const HDR = ["순번", "고객명/사업자", "금융사", "차종", "차량가격", "금융수수료",
               "대리점 수당", "합계", "특판/대리점", "계약일(발주)", "출고일", "진행현황",
               "계약조건", "내용", "출고유형", "고객센터 번호", "사고접수연락처"];
  // 머리글이 1행 → 김상현은 **2행**이다 (parseRows 의 row = i+1)
  let SHEET = [
    HDR,
    ["1", "김상현", "우리금융캐피탈", "쏘나타", "35,000,000", "300,000", "200,000",
     "500,000", "대리점", "2026. 8. 1", "2026. 8. 20", "심사중", "60/2만", "메모",
     "신차", "1588-1111", "1588-2222"],
  ];
  const writes = [];
  let mentRow = ["", ""];
  let rowNow = () => SHEET[1];
  await ctxG.route("**/accounts.google.com/**", (r) => r.abort());
  await ctxG.route("**/www.googleapis.com/**", (r) => r.fulfill({ json: { files: [] } }));
  await ctxG.route("**/tasks.googleapis.com/**", (r) => r.fulfill({ json: { items: [] } }));
  await ctxG.route("**/sheets.googleapis.com/**", async (r) => {
    const u = decodeURIComponent(r.request().url());
    if (r.request().method() === "POST" && u.includes("values:batchUpdate")) {
      writes.push(JSON.parse(r.request().postData() || "{}"));
      return r.fulfill({ json: { totalUpdatedCells: 1 } });
    }
    if (u.includes("batchGet")) {
      // 한 줄만 묻는 경우(저장 직전 확인)와 전체 목록을 갈라 준다
      const mr = /!R\d+:R\d+/.test(u);
      if (mr) return r.fulfill({ json: { valueRanges: [{ values: [[mentRow[0]]] }, { values: [[mentRow[1]]] }] } });
      const one = /!A\d+:Q\d+/.test(u);
      if (one && !rowNow()) return r.fulfill({ status: 503, json: { error: { message: "unavailable" } } });
      const rows = one ? [rowNow()] : SHEET;
      return r.fulfill({ json: { valueRanges: [
        { values: rows.map((x) => x.slice(0, 17)) }, { values: rows.map(() => []) }] } });
    }
    if (/!S\d+:S\d+/.test(u)) return r.fulfill({ json: { values: [[""]] } });
    return r.fulfill({ json: { values: [] } });
  });

  await pG.goto(s.url + "#/customers", { waitUntil: "networkidle" });
  await pG.waitForSelector("#clist button.row", { timeout: 10000 });
  await pG.locator("#clist button.row").first().click();
  await pG.waitForSelector("#cedit", { timeout: 8000 });
  await pG.click("#cedit");
  await pG.waitForSelector("#esave", { timeout: 8000 });

  ok("견적서 칸은 아예 없다", (await pG.locator("#e_doc").count()) === 0);
  ok("고칠 수 있는 칸이 다 있다",
     (await pG.locator("#e_customer").count()) === 1
     && (await pG.locator("#e_status").count()) === 1
     && (await pG.locator("#e_price").count()) === 1
     && (await pG.locator("#e_contract_date").count()) === 1);
  ok("금융사 후보를 시트 값에서 뽑는다",
     (await pG.locator("#dl_finance option").first().getAttribute("value")) === "우리금융캐피탈");

  // 안 고치고 저장 → 아무것도 안 보낸다
  await pG.click("#esave");
  await pG.waitForTimeout(400);
  ok("바뀐 게 없으면 시트를 안 건드린다", writes.length === 0,
     JSON.stringify(writes).slice(0, 80));
  ok("바뀐 게 없다고 말해 준다",
     (await pG.locator("#emsg").textContent()).includes("바뀐 것이 없"));

  // 진행현황·금액·출고일을 고친다
  await pG.fill("#e_status", "출고완료");
  await pG.fill("#e_price", "36500000");
  await pG.fill("#e_deliver_date", "2026-09-05");
  await pG.click("#esave");
  await pG.waitForTimeout(900);

  ok("저장을 한 번 보낸다", writes.length === 1, writes.length);
  const body = writes[0] || {};
  const data = body.data || [];
  const ranges = data.map((d) => d.range);
  const val = (r) => (data.find((d) => d.range.endsWith("!" + r)) || {}).values?.[0]?.[0];

  ok("USER_ENTERED 로 보낸다", body.valueInputOption === "USER_ENTERED",
     body.valueInputOption);

  // ⚠️ 이 검사가 이 판에서 제일 중요하다. 수식 칸이 값으로 덮이면 시트가 망가진다.
  const FORMULA = ["A2", "H2", "P2", "Q2", "R2", "T2"];
  const hit = FORMULA.filter((c) => ranges.some((r) => r.endsWith("!" + c)));
  ok("수식 칸(A·H·P·Q·R·T)을 하나도 안 건드린다", hit.length === 0, hit.join(","));
  ok("견적서(S열)도 안 건드린다", !ranges.some((r) => /!S\d+$/.test(r)), ranges.join(" "));

  ok("고친 칸만 보낸다", data.length === 3, ranges.join(" "));
  ok("진행현황은 L열", val("L2") === "출고완료", val("L2"));
  // 금액은 콤마를 떼고 숫자로 — 안 그러면 시트 통화 서식이 깨진다
  ok("금액에 콤마가 없다", val("E2") === "36500000", val("E2"));
  // 날짜는 시트 서식으로, 0 을 안 채운다
  ok("날짜가 시트 서식이다", val("K2") === "2026. 9. 5", val("K2"));

  ok("저장하면 상세로 돌아간다",
     (await pG.evaluate(() => location.hash)) === "#/customers/2",
     await pG.evaluate(() => location.hash));
  await pG.waitForTimeout(400);
  ok("화면에도 바로 반영된다",
     (await pG.locator("#cdetail").innerText()).includes("출고완료"));

  // 미정으로 되돌리면 빈 문자열
  writes.length = 0;
  await pG.click("#cedit");
  await pG.waitForSelector("#esave");
  await pG.check("#u_deliver_date");
  await pG.click("#esave");
  await pG.waitForTimeout(800);
  const d2 = (writes[0] || {}).data || [];
  ok("'미정' 은 빈 문자열로 보낸다",
     d2.length === 1 && d2[0].range.endsWith("!K2") && d2[0].values[0][0] === "",
     JSON.stringify(d2));

  // 그 사이 누가 고쳤으면 묻는다
  writes.length = 0;
  SHEET[1][11] = "다른곳에서바꿈";        // 시트 쪽 진행현황이 바뀌었다
  rowNow = () => SHEET[1];
  pG.once("dialog", (d) => d.dismiss());   // [취소] 를 누른다
  await pG.click("#cedit");
  await pG.waitForSelector("#esave");
  await pG.fill("#e_status", "내가바꾼값");
  await pG.click("#esave");
  await pG.waitForTimeout(900);
  ok("그 사이 바뀌었으면 묻고, 취소하면 안 쓴다", writes.length === 0, writes.length);
  ok("왜 안 썼는지 말해 준다",
     (await pG.locator("#emsg").textContent()).includes("저장하지 않았"),
     await pG.locator("#emsg").textContent());

  // 그 줄에 **다른 고객**이 와 있으면(정렬·추가·삭제) 묻지도 않고 멈춘다
  writes.length = 0;
  let asked = false;
  pG.once("dialog", (d) => { asked = true; d.accept(); });
  rowNow = () => ["9", "박다른", ...SHEET[1].slice(2)];
  // 앞 검사에서 [취소] 해 고치기 화면에 머물러 있다 → 상세로 돌아가 다시 연다
  await pG.evaluate(() => { location.hash = "#/customers/2"; });
  await pG.waitForSelector("#cedit");
  await pG.click("#cedit");
  await pG.waitForSelector("#esave");
  await pG.fill("#e_status", "또바꾼값");
  await pG.click("#esave");
  await pG.waitForTimeout(900);
  ok("줄에 다른 고객이 있으면 쓰지 않는다", writes.length === 0, writes.length);
  ok("덮어쓸지 묻지도 않는다(눌러도 안 되는 일)", !asked);
  ok("다시 불러오라고 말해 준다",
     (await pG.locator("#emsg").textContent()).includes("새로 불러온 뒤"),
     await pG.locator("#emsg").textContent());

  // v1.80 — 못 읽는 날짜 · 글로 적힌 금액 · 여러 줄 계약조건은 손대지 않으면 그대로(바-1 · 바-2 · 제-2)
  SHEET = [HDR,
    ["1", "이예정", "KB캐피탈", "카니발", "₩45,000,000", "미정", "5,700만", "", "대리점", "12/30", "8/14 예정",
     "발주", "60개월\n2만km\n선납 30%", "메모 하나", "신차"],
    ["2", "박다음", "KB캐피탈", "모닝", "", "", "", "", "", "", "", "발주", "", "", ""]];
  rowNow = () => SHEET[1];
  writes.length = 0;
  await pG.goto(s.url + "#/today");
  await pG.reload({ waitUntil: "networkidle" });
  await pG.goto(s.url + "#/customers", { waitUntil: "networkidle" });
  await pG.waitForFunction(() => document.querySelector("#clist")?.innerText.includes("이예정"), null, { timeout: 10000 });
  await pG.evaluate(() => { location.hash = "#/customers/2"; });
  await pG.waitForSelector("#cedit");
  await pG.click("#cedit");
  await pG.waitForSelector("#esave");
  ok("못 읽는 날짜는 시트에 적힌 글을 보여 준다",
     (await pG.locator("#k_deliver_date").textContent()).includes("8/14 예정")
     && (await pG.locator("#k_contract_date").textContent()).includes("12/30"));
  ok("금액의 글은 숫자로 바꾸지 않고 흐리게 보여만 준다",
     (await pG.inputValue("#e_fee")) === "" && (await pG.getAttribute("#e_fee", "placeholder")).includes("미정")
     && (await pG.getAttribute("#e_incentive", "placeholder")).includes("5,700만"));
  ok("계약조건은 여러 줄 칸", (await pG.inputValue("#e_terms")) === "60개월\n2만km\n선납 30%");
  await pG.click("#esave");
  await pG.waitForTimeout(400);
  ok("안 고치고 저장하면 아무것도 안 보낸다", writes.length === 0
     && (await pG.locator("#emsg").textContent()).includes("바뀐 것이 없"), JSON.stringify(writes));
  await pG.fill("#e_status", "심사중");
  ok("저장하기 전에 무엇이 바뀌는지 보여 준다(제-2)",
     (await pG.locator("#ediff").innerText()).replace(/\s+/g, " ").includes("발주 → 심사중"),
     await pG.locator("#ediff").innerText());
  if (process.env.SHOT_DIR) await pG.screenshot({ path: join(process.env.SHOT_DIR, "edit_diff.png"), fullPage: true });
  await pG.click("#esave");
  await pG.waitForTimeout(900);
  const d3 = (writes[0] || {}).data || [];
  ok("고친 칸만 보낸다 — 날짜 · 금액 · 계약조건은 그대로",
     d3.length === 1 && d3[0].range.endsWith("!L2"), JSON.stringify(d3));

  // 일부러 비우면 — 무엇이 지워지는지 보이고, 그대로 보낸다
  writes.length = 0;
  rowNow = () => { const r = [...SHEET[1]]; r[11] = "심사중"; return r; };
  await pG.waitForSelector("#cedit");
  await pG.click("#cedit");
  await pG.waitForSelector("#esave");
  await pG.uncheck("#u_deliver_date");
  await pG.check("#u_deliver_date");
  await pG.fill("#e_fee", "350000");
  const df = (await pG.locator("#ediff").innerText()).replace(/\s+/g, " ");
  ok("비워지는 칸이 눈에 띈다", df.includes("8/14 예정 → (빈칸)") && df.includes("미정 → 350,000")
     && (await pG.locator("#ediff p.gone").count()) === 1, df);
  await pG.click("#esave");
  await pG.waitForTimeout(900);
  const d4 = ((writes[0] || {}).data || []).map((d) => d.range.split("!")[1] + "=" + d.values[0][0]).sort();
  ok("일부러 바꾼 것은 보낸다", d4.join("|") === "F2=350000|K2=", d4.join("|"));

  // 다시 읽지 못하면 쓰지 않는다(예전엔 확인 없이 썼다)
  writes.length = 0;
  await pG.waitForSelector("#cedit");
  await pG.click("#cedit");
  await pG.waitForSelector("#esave");
  rowNow = () => null;                      // 그 줄 읽기만 거절
  await pG.fill("#e_status", "출고");
  await pG.click("#esave");
  await pG.waitForTimeout(900);
  ok("저장 직전 확인을 못 하면 쓰지 않고 알린다", writes.length === 0
     && (await pG.locator("#emsg").textContent()).includes("저장하지 못"), await pG.locator("#emsg").textContent());

  // 안내멘트 — 줄에 다른 고객이 와 있으면 그 멘트를 보여 주지 않는다(바-3)
  mentRow = ["박다음", "박다음 고객님 안내멘트입니다"];
  await pG.evaluate(() => { location.hash = "#/customers"; });
  await pG.waitForSelector("#clist button.row");
  await pG.evaluate(() => { location.hash = "#/customers/2"; });
  await pG.waitForTimeout(700);
  const m1 = await pG.locator("#cment").innerText();
  ok("다른 고객의 멘트는 보여 주지 않는다", !m1.includes("안내멘트입니다") && m1.includes("새로 불러와"), m1);
  mentRow = ["이예정", "이예정 고객님 안내멘트입니다"];
  await pG.evaluate(() => { location.hash = "#/customers"; });
  await pG.waitForSelector("#clist button.row");
  await pG.evaluate(() => { location.hash = "#/customers/2"; });
  await pG.waitForTimeout(700);
  ok("그 고객의 멘트는 보여 준다", (await pG.locator("#cment").innerText()).includes("이예정 고객님"));
  await ctxG.close();
}

if (mine("23")) {
  console.log("\n[23] 고객 피드 — 폰에서 메모를 남기면 PC 고객 이력에도(같은 동기화 묶음)");
  const ctxH = await browser.newContext({
    viewport: { width: 412, height: 900 }, timezoneId: "Asia/Seoul", locale: "ko-KR" });
  await seed(ctxH, { account: "me@example.com", sheet: { id: "FDSHEET", tab: "미출고차량" } });
  await ctxH.addInitScript(() => {
    sessionStorage.setItem("planner.tok", JSON.stringify({
      token: "test-token-ascii-only", expiresAt: Date.now() + 3600e3, email: "me@example.com" }));
  });
  const HDR = ["순번", "고객명/사업자", "금융사", "차종", "차량가격", "금융수수료",
               "대리점 수당", "합계", "특판/대리점", "계약일(발주)", "출고일", "진행현황",
               "계약조건", "내용", "출고유형", "고객센터 번호", "사고접수연락처"];
  const SHEET = [HDR,
    ["1", "김상현", "우리금융캐피탈", "쏘나타", "", "", "", "500,000", "", "2026. 8. 1",
     "2026. 8. 20", "출고완료", "60개월", "", "", "", ""],
    ["2", "박영희", "KB캐피탈", "아이오닉5", "", "", "", "", "", "2026. 9. 1", "", "심사중",
     "", "", "", "", ""]];
  const UIDS = { 2: "uid0000000000001", 3: "" };
  const uidWrites = [];
  await ctxH.route("**/accounts.google.com/**", (r) => r.abort());
  await ctxH.route("**/tasks.googleapis.com/**", (r) => r.fulfill({ json: { items: [] } }));
  await ctxH.route("**/sheets.googleapis.com/**", (r) => {
    const u = decodeURIComponent(r.request().url());
    if (r.request().method() === "POST" && u.includes("values:batchUpdate")) {
      const b = JSON.parse(r.request().postData() || "{}");
      uidWrites.push(b);
      for (const d of b.data || []) {
        const m = d.range.match(/!U(\d+)$/);
        if (m) UIDS[m[1]] = d.values[0][0];
      }
      return r.fulfill({ json: {} });
    }
    const one = u.match(/!B(\d+):B\d+/);
    if (u.includes("batchGet") && one) {
      const row = Number(one[1]);
      return r.fulfill({ json: { valueRanges: [
        { values: [[SHEET[row - 1][1]]] }, { values: UIDS[row] ? [[UIDS[row]]] : [] }] } });
    }
    if (u.includes("batchGet")) {
      return r.fulfill({ json: { valueRanges: [
        { values: SHEET.map((x) => x.slice(0, 17)) }, { values: SHEET.map(() => []) }] } });
    }
    return r.fulfill({ json: { values: [] } });
  });
  // 드라이브 앱 폴더 — PC 가 올려 둔 동기화 묶음
  let bundle = { updatedAt: "2026-10-30T01:00:00Z",
    files: { "customer_notes.json": JSON.stringify({ uid0000000000001: [
      { date: "2026-10-20", text: "PC에서 남긴 메모" },
      { date: "2026-10-21", text: "지운 메모" },
      { date: "2026-10-21", text: "지운 메모", del: 1 }] }),
      "todos.json": "[{\"title\":\"PC 할일\"}]" },
    times: { "customer_notes.json": "2026-10-30T01:00:00Z", "todos.json": "2026-10-30T01:00:00Z" } };
  const uploads = [];
  await ctxH.route("**/www.googleapis.com/drive/v3/files**", (r) => {
    const u = decodeURIComponent(r.request().url());
    if (u.includes("SYNC1") && u.includes("alt=media")) return r.fulfill({ json: bundle });
    if (u.includes("planner_sync.json")) return r.fulfill({ json: { files: [{ id: "SYNC1" }] } });
    return r.fulfill({ json: { files: [] } });
  });
  await ctxH.route("**/upload/drive/v3/files/**", (r) => {
    uploads.push(r.request().url());
    bundle = JSON.parse(r.request().postData());
    return r.fulfill({ json: { id: "SYNC1" } });
  });
  const pH = await page(ctxH);
  await pH.goto(s.url + "#/customers", { waitUntil: "networkidle" });
  await pH.waitForSelector("#clist button.row", { timeout: 10000 });
  await pH.locator("#clist button.row").first().click();
  await pH.waitForFunction(() => document.querySelector("#flist")
    && document.querySelector("#flist").textContent.includes("PC에서"), null, { timeout: 8000 }).catch(() => {});
  const feed = () => pH.locator("#flist").innerText();
  ok("PC 에서 남긴 메모가 폰 피드에 보인다", (await feed()).includes("PC에서 남긴 메모"), await feed());
  ok("지운 메모(표식)는 안 보인다", !(await feed()).includes("지운 메모"));
  ok("시트가 아는 이력도 같이(계약 · 출고)", (await feed()).includes("계약(발주)")
     && (await feed()).includes("차량 출고"));
  ok("만기는 맨 아래(앞날이라)", (await pH.locator("#flist .ftag").last().textContent()) === "만기");
  await pH.fill("#fnote", "통화함 — 보증금 문의");
  await pH.click("#fsave");
  await pH.waitForTimeout(700);
  const nm = JSON.parse(bundle.files["customer_notes.json"]).uid0000000000001;
  const mine = nm.find((n) => n.text === "통화함 — 보증금 문의");
  ok("남긴 메모가 PC 묶음의 customer_notes.json 에(📱 표시용 via:web)", mine && mine.via === "web"
     && /^\d{4}-\d\d-\d\d$/.test(mine.date), JSON.stringify(mine));
  ok("그 파일 시각을 지금으로 — PC 가 '원격이 최신' 으로 보고 합친다",
     bundle.times["customer_notes.json"] > "2026-10-30T01:00:00Z", bundle.times["customer_notes.json"]);
  ok("묶음의 다른 파일은 그대로", bundle.files["todos.json"] === "[{\"title\":\"PC 할일\"}]"
     && bundle.times["todos.json"] === "2026-10-30T01:00:00Z");
  ok("피드 맨 위에 바로 뜬다", (await pH.locator("#flist .ftext").first().textContent()) === "통화함 — 보증금 문의");
  pH.once("dialog", (dl) => dl.accept());
  await pH.locator("#flist .fdel").first().click();
  await pH.waitForTimeout(700);
  const nm2 = JSON.parse(bundle.files["customer_notes.json"]).uid0000000000001;
  ok("지우면 표식을 남긴다(동기화가 합쳐도 되살아나지 않게)",
     nm2.some((n) => n.del && n.text === "통화함 — 보증금 문의"));
  ok("피드에서도 사라진다", !(await feed()).includes("보증금 문의"));

  // 고객ID 가 아직 없는 고객 — 처음 메모를 남길 때 만들어 시트 U열에 적는다
  await pH.evaluate(() => { location.hash = "#/customers"; });
  await pH.waitForSelector("#clist button.row");
  await pH.locator("#clist button.row").nth(1).click();
  await pH.waitForSelector("#fnote");
  await pH.waitForTimeout(400);
  await pH.fill("#fnote", "첫 메모");
  await pH.click("#fsave");
  await pH.waitForTimeout(700);
  const wroteU = uidWrites.find((b) => (b.data || []).some((d) => /!U3$/.test(d.range)));
  ok("고객ID 를 새로 만들어 그 줄의 U열에(RAW)", wroteU && wroteU.valueInputOption === "RAW"
     && /^[0-9a-f]{16}$/.test(UIDS[3]), JSON.stringify(wroteU));
  ok("그 ID 로 메모가 붙는다", (JSON.parse(bundle.files["customer_notes.json"])[UIDS[3]] || [])
     .some((n) => n.text === "첫 메모"));
  await ctxH.close();
}

if (mine("24")) {
  console.log("\n[24] 진행 보드 — 진행현황별 칸 · [옮기기] 로 시트 L열만");
  const ctxB = await browser.newContext({
    viewport: { width: 412, height: 900 }, timezoneId: "Asia/Seoul", locale: "ko-KR" });
  await seed(ctxB, { account: "me@example.com", sheet: { id: "BDSHEET", tab: "미출고차량" } });
  await ctxB.addInitScript(() => {
    sessionStorage.setItem("planner.tok", JSON.stringify({
      token: "test-token-ascii-only", expiresAt: Date.now() + 3600e3, email: "me@example.com" }));
  });
  const HDR = ["순번", "고객명/사업자", "금융사", "차종", "차량가격", "금융수수료",
               "대리점 수당", "합계", "특판/대리점", "계약일(발주)", "출고일", "진행현황",
               "계약조건", "내용", "출고유형", "고객센터 번호", "사고접수연락처"];
  const now = new Date();
  const f = (n) => { const d = new Date(now); d.setDate(d.getDate() + n);
    return `${d.getFullYear()}. ${d.getMonth() + 1}. ${d.getDate()}`; };
  const SHEET = [HDR,
    ["1", "김상현", "KB캐피탈", "쏘나타", "", "", "", "", "", f(-40), "", "발주", "", "", "", "", ""],
    ["2", "박영희", "KB캐피탈", "아이오닉5", "", "", "", "", "", f(-3), "", "발주", "", "", "", "", ""],
    ["3", "최민수", "BNK캐피탈", "쏘렌토", "", "", "", "", "", f(-50), f(-4), "출고", "", "", "", "", ""],
    ["4", "정해나", "하나캐피탈", "GV80", "", "", "", "", "", f(-60), "", "진행보류", "", "", "", "", ""],
    ["5", "한지민", "IM캐피탈", "G70", "", "", "", "", "", f(-9), "", "취소", "", "", "", "", ""]];
  const writes = [];
  await ctxB.route("**/accounts.google.com/**", (r) => r.abort());
  await ctxB.route("**/sheets.googleapis.com/**", (r) => {
    const u = decodeURIComponent(r.request().url());
    if (r.request().method() === "POST" && u.includes("values:batchUpdate")) {
      writes.push(JSON.parse(r.request().postData() || "{}"));
      return r.fulfill({ json: {} });
    }
    const one = u.match(/!A(\d+):Q\d+/);
    if (u.includes("batchGet")) {
      const rows = one ? [SHEET[Number(one[1]) - 1]] : SHEET;
      return r.fulfill({ json: { valueRanges: [
        { values: rows.map((x) => x.slice(0, 17)) }, { values: rows.map(() => []) }] } });
    }
    return r.fulfill({ json: { values: [] } });
  });
  const pB = await page(ctxB);
  await pB.goto(s.url + "#/customers", { waitUntil: "networkidle" });
  await pB.waitForSelector("#clist button.row", { timeout: 10000 });
  await pB.click("#cboard");
  await pB.waitForSelector(".bcol", { timeout: 6000 });
  const cols = await pB.locator(".bcol .bhead b").allTextContents();
  ok("칸 = 시트의 진행현황(흐름 순서), 취소는 숨김", JSON.stringify(cols) === '["발주","출고","진행보류"]',
     cols.join(" | "));
  const first = await pB.locator('.bcol[data-status="발주"] .bcard .t').allTextContents();
  ok("오래 묵은 건이 위로", JSON.stringify(first) === '["김상현","박영희"]', first.join(","));
  ok("40일째는 빨강", (await pB.locator('.bcol[data-status="발주"] .bchip.red').first().textContent())
     === "계약 40일째");
  await pB.check("#bcancel");
  ok("취소·부결 보기", (await pB.locator(".bcol .bhead b").allTextContents()).includes("취소"));
  await pB.uncheck("#bcancel");
  // [옮기기] → 진행보류
  await pB.locator('.bcol[data-status="발주"] .bmove').nth(1).click();
  await pB.waitForSelector("#bsheet:not([hidden]) .bto");
  const opts = await pB.locator("#bsheet .bto").allTextContents();
  ok("옮길 곳 = 다른 칸들(지금 칸 빼고, 숨긴 취소도)", !opts.includes("발주") && opts.includes("진행보류")
     && opts.includes("취소"), opts.join(","));
  await pB.locator('#bsheet .bto[data-to="진행보류"]').click();
  await pB.waitForTimeout(800);
  const wr = writes.at(-1) || {};
  ok("시트에는 그 고객 줄의 L열(진행현황)만", wr.data && wr.data.length === 1
     && wr.data[0].range === "'미출고차량'!L3" && wr.data[0].values[0][0] === "진행보류",
     JSON.stringify(wr.data));
  ok("보드에서 바로 옮겨 간다", (await pB.locator('.bcol[data-status="진행보류"] .bcard .t').allTextContents())
     .includes("박영희"));
  // 카드를 누르면 상세
  await pB.locator('.bcol[data-status="발주"] .bopen').first().click();
  await pB.waitForTimeout(500);
  ok("카드를 누르면 고객 상세", (await pB.evaluate(() => location.hash)) === "#/customers/2");
  // 그 사이 그 줄에 다른 고객이 오면 쓰지 않는다
  await pB.goto(s.url + "#/customers/board", { waitUntil: "networkidle" });
  await pB.waitForSelector(".bcol");
  SHEET[1] = ["1", "다른고객", "", "", "", "", "", "", "", "", "", "발주", "", "", "", "", ""];
  const n0 = writes.length;
  await pB.locator('.bcol[data-status="발주"] .bmove').first().click();
  await pB.locator('#bsheet .bto[data-to="출고"]').click();
  await pB.waitForTimeout(800);
  ok("줄이 바뀌었으면 쓰지 않고 알린다", writes.length === n0
     && (await pB.locator("#toast").textContent()).includes("줄이 달라졌습니다"),
     await pB.locator("#toast").textContent());
  if (process.env.SHOT_DIR) await pB.screenshot({ path: join(process.env.SHOT_DIR, "board_web.png") });
  await ctxB.close();
}

if (mine("25")) {
  console.log("\n[25] 아침 브리핑 알림 — [정보] 에서 켜기 · 받아 보기 · 끄기");
  const cP = await browser.newContext({ viewport: { width: 412, height: 900 },
                                        permissions: ["notifications"] });
  // 진짜 푸시 서비스(FCM)는 검사 브라우저에 없다 — 구독 창구만 가짜로
  await cP.addInitScript(() => {
    let sub = null;
    const fake = {
      async getSubscription() { return sub; },
      async subscribe(o) {
        window.__appKeyLen = o.applicationServerKey.length;
        sub = { endpoint: "https://fcm.googleapis.com/fcm/send/TEST",
                toJSON() { return { endpoint: this.endpoint, keys: { p256dh: "P", auth: "A" } }; },
                async unsubscribe() { sub = null; return true; } };
        return sub;
      },
    };
    Object.defineProperty(ServiceWorkerRegistration.prototype, "pushManager", { get: () => fake });
  });
  const calls = [];
  await cP.route("**/api/auth/token", (r) => r.fulfill({ json: { access_token: "srv", expires_in: 3600,
                                                                   email: "me@example.com", missing: [] } }));
  await cP.route("**/api/push/**", (r) => {
    const u = r.request().url();
    calls.push([u.split("/api/push/")[1], r.request().method(), r.request().postData() || ""]);
    if (u.endsWith("/key")) {
      return r.fulfill({ json: { publicKey: "BOrK3xQ2b0Rj1oP5Q0Z5w7oGQm9-0Ck5c4uEo2f9k0sXqxvQe4aKq3x8M3pYd0gq1Y2Wc9q7h6d5n4m3l2k1j0i" } });
    }
    if (u.endsWith("/test")) return r.fulfill({ json: { ok: true, title: "☀️ 오늘 브리핑", body: "일정 1" } });
    if (u.endsWith("/subscribe")) return r.fulfill({ json: { ok: true, email: "me@example.com" } });
    return r.fulfill({ json: { ok: true } });
  });
  await cP.route("**/accounts.google.com/**", (r) => r.abort());
  const pP = await page(cP);
  await pP.goto(s.url + "#/about", { waitUntil: "networkidle" });
  await pP.waitForSelector("#pushon", { timeout: 6000 });
  ok("꺼져 있으면 [알림 켜기]", await pP.locator("#pushon").isVisible());
  await pP.click("#pushon");
  await pP.waitForSelector("#pushtest", { timeout: 6000 });
  const sc = calls.find((c) => c[0] === "subscribe");
  ok("켜면 서버에 이 폰의 알림 주소를 맡긴다", sc && sc[1] === "POST"
     && JSON.parse(sc[2]).subscription.endpoint.endsWith("/TEST"), sc && sc[2]);
  ok("서명 공개키(65바이트)로 구독한다", (await pP.evaluate(() => window.__appKeyLen)) === 65);
  ok("켜졌다고 알려 준다", (await pP.locator("#pushmsg").textContent()).includes("켰어요"));
  await pP.click("#pushtest");
  await pP.waitForTimeout(400);
  ok("[지금 한 번 받아 보기] 는 서버에 보내 달라고 한다", calls.some((c) => c[0] === "test"
     && JSON.parse(c[2]).endpoint.endsWith("/TEST")));
  ok("보냈다고 알려 준다", (await pP.locator("#pushmsg").textContent()).includes("보냈어요"));
  ok("이 폰이 누구 계정의 알림을 받는지 보인다", (await pP.locator("#pushwho").textContent()).includes("me@example.com"));
  await pP.click("#pushoff");
  await pP.waitForSelector("#pushon", { timeout: 6000 });
  ok("[알림 끄기] — 서버 기록도 지운다", calls.some((c) => c[0] === "unsubscribe"));
  // 서비스워커 — 서버가 보낸 것을 알림으로(헤드리스는 알림 권한이 없어 띄우는 함수만 가로챈다)
  const sw = cP.serviceWorkers()[0] || await cP.waitForEvent("serviceworker");
  const shown = await sw.evaluate(async () => {
    const got = [];
    self.registration.showNotification = async (t, o) => { got.push([t, o.body, o.tag, o.data.url]); };
    const ev = new PushEvent("push", { data: JSON.stringify({
      title: "☀️ 11/2(월) 오늘 브리핑", body: "일정 1", tag: "brief-2026-11-02", url: "./#/agenda" }) });
    const w = [];
    ev.waitUntil = (pr) => w.push(pr);
    self.dispatchEvent(ev);
    await Promise.all(w);
    return got;
  });
  ok("서비스워커가 받은 브리핑을 알림으로(같은 날은 같은 꼬리표)",
     JSON.stringify(shown) === JSON.stringify([["☀️ 11/2(월) 오늘 브리핑", "일정 1", "brief-2026-11-02", "./#/agenda"]]),
     JSON.stringify(shown));
  await cP.close();
}

if (mine("26")) {
  console.log("\n[26] 통신이 잠깐 끊겼다 붙으면 '오프라인' 이 걷힌다 · 구글이 잠깐 탈나면 알리고 다시 받는다");
  const cO = await browser.newContext({ viewport: { width: 412, height: 900 } });
  await cO.addInitScript(() => {
    sessionStorage.setItem("planner.tok", JSON.stringify({
      token: "test-token-ascii-only", expiresAt: Date.now() + 3600e3, email: "me@example.com" }));
  });
  const mode = { v: "abort" };
  let sheetCalls = 0;
  await cO.route("**/accounts.google.com/**", (r) => r.abort());
  await cO.route("**/sheets.googleapis.com/**", (r) => {
    sheetCalls += 1;
    if (mode.v === "abort") return r.abort();
    if (mode.v === "503") return r.fulfill({ status: 503, json: { error: { message: "backend" } } });
    return r.fulfill({ json: { values: [["카테고리", "금융사", "제목", "태그", "본문"],
                                        ["캐피탈", "KB", "KB 연락처", "", "1588"]] } });
  });
  await cO.route("**/www.googleapis.com/**", (r) => r.fulfill({ json: { files: [], items: [] } }));
  await cO.route("**/tasks.googleapis.com/**", (r) => r.fulfill({ json: { items: [] } }));
  const pO = await page(cO);
  await pO.goto(s.url + "#/kb", { waitUntil: "networkidle" });
  await pO.waitForTimeout(600);
  const chip = async () => pO.evaluate(() => {
    const e = document.querySelector("#statechip");
    return e && !e.hidden ? e.textContent.trim() : "";
  });
  ok("통신이 끊기면 '오프라인'", (await chip()) === "오프라인", await chip());
  // 다시 붙었다 — 브라우저가 online 을 알린다(예전엔 토큰이 바뀔 때까지 최대 1시간 남았다)
  mode.v = "ok";
  await pO.evaluate(() => dispatchEvent(new Event("online")));
  await pO.waitForTimeout(800);
  ok("다시 붙으면 바로 걷힌다", (await chip()) === "", await chip());
  ok("붙자마자 보던 화면의 자료를 다시 받는다",
     (await pO.locator("#kblist button.row").allTextContents()).some((t) => t.includes("KB 연락처")));
  // 구글이 잠깐 탈났다(503) — 빈 화면 대신 알리고 조금 뒤 다시
  mode.v = "503";
  await pO.evaluate(async () => {
    const m = await import("./js/sheets.js");
    try { await m.values("X", "업무자료", "A1:A2"); } catch (e) { window.__err = e.message; }
  });
  await pO.waitForTimeout(300);
  const tmsg = await pO.evaluate(() => {
    const t = document.querySelector("#toast");
    return t && !t.hidden ? t.textContent : "";
  });
  ok("구글이 5xx 면 알린다(잠시 뒤 다시)", tmsg.includes("구글 서버가 잠시 응답하지 않아요"), tmsg);
  ok("'오프라인' 으로 잘못 알리지 않는다", (await chip()) === "", await chip());
  ok("[지금 다시] 단추", tmsg.includes("지금 다시"));
  mode.v = "ok";
  const before = sheetCalls;
  await pO.locator("#toast .act").click();
  await pO.waitForTimeout(800);
  ok("[지금 다시] 로 다시 받는다", sheetCalls > before, `${before} → ${sheetCalls}`);
  await cO.close();
}

if (mine("22")) {
  console.log("\n[22] 옛 주소(github.io) → 새 주소로 옮긴다 · 첫 로딩 미리 받기");
  const tmp = join(WEB, "..", ".verify_build");
  execFileSync("bash", [join(WEB, "..", "tools", "build_web.sh"), tmp + "/v", "verify12345678"]);
  execFileSync("bash", [join(WEB, "..", "tools", "build_web.sh"), tmp + "/p", "verify12345678", "pages"]);
  const vi = readFileSync(join(tmp, "v", "index.html"), "utf-8");
  const mods = [...vi.matchAll(/rel="modulepreload" href="\.\/([^"]+)"/g)].map((m) => m[1]);
  const jsAll = files.filter((f) => /^js\/.*\.js$/.test(f));
  ok("배포판은 모든 모듈을 한꺼번에 미리 받는다(modulepreload)",
     jsAll.every((f) => mods.includes(f)) && mods.length === jsAll.length, mods.length + "개");
  ok("구글 로그인 스크립트를 처음부터 받지 않는다", !vi.includes("accounts.google.com/gsi"));
  const sp = await serve(join(tmp, "p"), { port: PORT + 20, build: "P" });
  const cM = await browser.newContext();
  await cM.route("https://jyplanner.vercel.app/**", (r) =>
    r.fulfill({ contentType: "text/html", body: "<p id=new>새 주소</p>" }));
  const pM = await page(cM);
  // 예전 판을 쓰던 폰처럼 — 서비스워커·캐시가 남아 있다
  await pM.goto(sp.url + "verify.html").catch(() => {});
  await pM.evaluate(async () => { await caches.open("app-old"); }).catch(() => {});
  await pM.goto(sp.url + "#/customers/12");
  await pM.waitForURL("https://jyplanner.vercel.app/**", { timeout: 6000 }).catch(() => {});
  ok("옛 주소로 열면 새 주소로 간다(보던 화면 그대로)",
     pM.url() === "https://jyplanner.vercel.app/#/customers/12", pM.url());
  const back = await page(cM);
  await back.goto(sp.url + "nothing-here").catch(() => {});
  ok("옛 주소의 캐시를 지운다(옛 판이 다시 안 뜬다)",
     (await back.evaluate(() => caches.keys()).catch(() => ["?"])).length === 0);
  await cM.close();
  await sp.close();
  execFileSync("rm", ["-rf", tmp]);
}

if (mine("27")) {
  console.log("\n[27] v1.30 — PC 설정·고친 자료를 내 계정으로 실시간 따라가기");
  const cA = await browser.newContext({ viewport: { width: 412, height: 900 }, timezoneId: "Asia/Seoul" });
  await cA.addInitScript(() => {
    sessionStorage.setItem("planner.tok", JSON.stringify({
      token: "test-token-ascii-only", expiresAt: Date.now() + 3600e3, email: "me@example.com" }));
  });
  const iso = () => new Date().toISOString();
  // 앱 전용 공간(appDataFolder) — 이름 → {id, mod, body}
  const app = {
    "account_settings.json": { id: "ACC1", mod: "2026-11-09T01:00:00.000Z", body: { v: 1,
      sheet: { id: "ACCSHEET1", tab: "미출고차량", at: "2026-11-09T01:00:00Z", by: "pc" },
      folder: { ref: "영업/고객정보", at: "2026-11-09T01:00:00Z", by: "pc" } } },
    "kb_edits.json": { id: "KBE1", mod: "2026-11-09T01:00:00.000Z", body: { v: 1, edits: {
      "KB 연락처": { item: { title: "KB 연락처", category: "캐피탈", finance: "KB", body: "팩스 0504-111-2222" },
                     base: { title: "KB 연락처", body: "1588" }, at: "2026-11-09T01:00:00Z" } } } },
  };
  const byId = (id) => Object.values(app).find((f) => f.id === id);
  const uploads = [], folderQs = [], asked = [];
  await cA.route("**/accounts.google.com/**", (r) => r.abort());
  await cA.route("**/tasks.googleapis.com/**", (r) => r.fulfill({ json: { items: [] } }));
  await cA.route("**/www.googleapis.com/calendar/v3/**", (r) => r.fulfill({ json: { items: [] } }));
  await cA.route("**/sheets.googleapis.com/**", (r) => {
    const u = decodeURIComponent(r.request().url());
    asked.push(u);
    if (u.includes("업무자료")) {
      return r.fulfill({ json: { values: [["카테고리", "금융사", "제목", "태그", "본문"],
                                          // 시트 칸에 줄 끝 공백·빈 줄이 섞여 있다(손으로 고친 시트에 흔하다)
                                          ["캐피탈", "KB", "KB 연락처", "", "1588  \n\n"],
                                          ["캐피탈", "현대", "현대캐피탈", "", "1577"]] } });
    }
    return r.fulfill({ json: { values: [] } });
  });
  await cA.route("**/upload/drive/v3/**", async (r) => {
    const id = (r.request().url().match(/files\/([^?]+)/) || [])[1];
    const body = r.request().postData() || "";
    uploads.push({ id, body });
    const f = byId(id);
    if (f) { f.body = JSON.parse(body); f.mod = iso(); }
    return r.fulfill({ json: { id } });
  });
  await cA.route("**/www.googleapis.com/drive/v3/**", (r) => {
    const u = decodeURIComponent(r.request().url());
    if (u.includes("spaces=appDataFolder")) {
      const name = (u.match(/name='([^']+)'/) || [])[1];
      const f = app[name];
      return r.fulfill({ json: { files: f ? [{ id: f.id, name, modifiedTime: f.mod }] : [] } });
    }
    const m = u.match(/files\/([A-Za-z0-9_]+)\?alt=media/);
    if (m && byId(m[1])) return r.fulfill({ body: JSON.stringify(byId(m[1]).body), contentType: "application/json" });
    if (u.includes("application/vnd.google-apps.folder")) {
      folderQs.push(u);
      if (u.includes("name='영업'") && u.includes("'root' in parents")) return r.fulfill({ json: { files: [{ id: "F_SALES" }] } });
      if (u.includes("name='고객정보'") && u.includes("'F_SALES' in parents")) return r.fulfill({ json: { files: [{ id: "F_CUST" }] } });
      if (u.includes("name='새 서류함'")) return r.fulfill({ json: { files: [{ id: "F_NEW" }] } });
      return r.fulfill({ json: { files: [] } });
    }
    if (u.includes("'F_CUST' in parents")) return r.fulfill({ json: { files: [
      { id: "C1", name: "홍길동", mimeType: "application/vnd.google-apps.folder" }] } });
    if (u.includes("'F_NEW' in parents")) return r.fulfill({ json: { files: [
      { id: "C2", name: "김철수", mimeType: "application/vnd.google-apps.folder" }] } });
    return r.fulfill({ json: { files: [] } });
  });
  const pA = await page(cA);
  await pA.goto(s.url + "#/customers", { waitUntil: "networkidle" });
  await pA.waitForTimeout(1500);
  ok("계정 설정 파일의 시트를 쓴다(PC 가 설정 창에서 바로 올린 것)", asked.some((u) => u.includes("ACCSHEET1")),
     asked.filter((u) => u.includes("spreadsheets/")).map((u) => u.slice(46, 60)).join(" "));
  await pA.click('nav.tabs a[data-tab="/docs"]');
  await pA.waitForTimeout(1200);
  ok("PC 의 서류 폴더(내 드라이브\\영업\\고객정보)를 경로로 찾아 연다",
     folderQs.some((u) => u.includes("'root' in parents")) && (await pA.locator("text=홍길동").count()) > 0,
     folderQs.map((u) => u.slice(-90)).join(" | "));

  // 켜 둔 채로 PC 에서 시트·서류 폴더를 바꾼다 → 화면으로 돌아오면(또는 30초 안에) 따라간다
  asked.length = 0;
  app["account_settings.json"].body = { v: 1,
    sheet: { id: "ACCSHEET2", tab: "새 탭(PC)", at: "2026-11-09T02:00:00Z", by: "pc" },
    folder: { ref: "새 서류함", at: "2026-11-09T02:00:00Z", by: "pc" } };
  app["account_settings.json"].mod = iso();
  await pA.evaluate(() => {
    Object.defineProperty(document, "visibilityState", { value: "hidden", configurable: true });
    document.dispatchEvent(new Event("visibilitychange"));
    Object.defineProperty(document, "visibilityState", { value: "visible", configurable: true });
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await pA.waitForTimeout(1500);
  const meta = await pA.evaluate(async () => {
    const st = await import("./js/store.js");
    return { sheet: await st.get("meta", "sheet"), folder: await st.get("meta", "driveFolder") };
  });
  ok("다시 열지 않아도 PC 에서 바꾼 시트를 따라간다", meta.sheet && meta.sheet.id === "ACCSHEET2"
     && meta.sheet.tab === "새 탭(PC)" && asked.some((u) => u.includes("ACCSHEET2")), JSON.stringify(meta));
  ok("서류 폴더도 따라가고 옛 폴더를 계속 보이지 않는다",
     meta.folder === "새 서류함" && (await pA.locator("text=김철수").count()) > 0
     && (await pA.locator("text=홍길동").count()) === 0, JSON.stringify(meta.folder));
  const tmsg = await pA.evaluate(() => { const t = document.querySelector("#toast"); return t ? t.textContent : ""; });
  ok("바꿨다고 알려 준다", tmsg.includes("내 계정 설정이 바뀌어"), tmsg);
  const fetchesBefore = asked.length;
  await pA.evaluate(() => {
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await pA.waitForTimeout(800);
  ok("안 바뀌었으면 다시 받지 않는다(목록 한 번만 본다)", asked.length === fetchesBefore, `${fetchesBefore} → ${asked.length}`);

  // 웹에서 바꾸면 계정 설정 파일에 '웹 · 지금 시각' 으로 쓴다(PC 가 덮지 않게)
  uploads.length = 0;
  await pA.evaluate(async () => {
    const m = await import("./js/appdata.js");
    const st = await import("./js/store.js");
    await st.put("meta", "driveFolder", "폰에서 고른 폴더");     // 화면에서 고르면 이 기기에 먼저 둔다(docs.js)
    await m.saveSettings({ driveFolder: "폰에서 고른 폴더" });
  });
  const acc = uploads.find((x) => x.id === "ACC1");
  const accBody = acc ? JSON.parse(acc.body) : {};
  ok("웹에서 바꾼 것은 계정 설정 파일에 웹·시각과 함께(다른 칸은 그대로)",
     accBody.folder && accBody.folder.ref === "폰에서 고른 폴더" && accBody.folder.by === "web"
     && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/.test(accBody.folder.at) && accBody.sheet && accBody.sheet.id === "ACCSHEET2",
     acc ? acc.body.slice(0, 160) : "올리지 않음");
  const pick = await pA.evaluate(async () => {
    const m = await import("./js/appdata.js");
    const pc = { files: { "plan_cfg.json": JSON.stringify({ sheetId: "P", sheetName: "PT", filesDriveFolder: "PF" }) },
                 times: { "plan_cfg.json": "2026-11-09T01:00:00Z" } };
    return {
      acct: m.pickSettings({ sheetId: "W", updatedAt: "2026-12-01T00:00:00.000Z" }, pc,
                           { sheet: { id: "A", tab: "AT", at: "2026-11-01T00:00:00Z" } }),
      none: m.pickSettings(null, null, {}),
    };
  });
  ok("계정 설정 파일에 있는 칸이 먼저 · 없는 칸만 예전 곳에서",
     pick.acct.sheetId === "A" && pick.acct.sheetTab === "AT" && pick.acct.driveFolder === "PF" && pick.none === null,
     JSON.stringify(pick));

  // 자료검색 — PC 에서 '내 계정에서만' 고친 것이 웹에도 보인다
  await pA.click('nav.tabs a[data-tab="/kb"]');
  await pA.waitForTimeout(1500);
  const rows = await pA.locator("#kblist button.row").allTextContents();
  ok("PC 에서 내 계정에서 고친 자료가 목록에 표시된다", rows.some((t) => t.includes("KB 연락처") && t.includes("내 계정에서 고침"))
     && rows.some((t) => t.includes("현대캐피탈") && !t.includes("내 계정에서 고침")), rows.join(" | "));
  await pA.locator("#kblist button.row", { hasText: "KB 연락처" }).click();
  await pA.waitForTimeout(500);
  const det = await pA.locator("#kbdetail").innerText();
  ok("열면 고친 내용(팩스번호)이 보인다 · 나만 보인다는 표시", det.includes("0504-111-2222") && !det.includes("1588")
     && det.includes("내 계정에서 고침"), det.slice(0, 120));
  ok("시트 칸의 줄 끝 공백·빈 줄 때문에 '회사가 또 고쳤다' 로 잘못 알리지 않는다(PC 와 같게 다듬어 견준다)",
     !det.includes("회사에서 이 자료를 새로 고쳤습니다"), det.slice(0, 160));
  // 고친 것 없이 [저장] 하면 계정에 쓰지 않는다
  uploads.length = 0;
  await pA.click("#kbedit");
  await pA.click("#kbsave");
  await pA.waitForTimeout(500);
  ok("바뀐 것 없이 저장하면 계정에 쓰지 않는다", !uploads.some((x) => x.id === "KBE1")
     && (await pA.locator("#kbeditor").count()) === 0, uploads.map((x) => x.id).join(","));
  // 웹에서 고친다 → 내 계정(kb_edits.json)에 저장
  uploads.length = 0;
  await pA.click("#kbedit");
  await pA.fill("#kbbody", "팩스 0504-999-8888");
  await pA.click("#kbsave");
  await pA.waitForTimeout(800);
  const ke = uploads.find((x) => x.id === "KBE1");
  const keBody = ke ? JSON.parse(ke.body) : {};
  const rec = ((keBody.edits || {})["KB 연락처"]) || {};
  ok("웹에서 고친 것을 내 계정에 저장한다(PC 와 같은 모양 · 지금 시각)",
     rec.item && rec.item.body === "팩스 0504-999-8888" && rec.base && rec.base.body === "1588"
     && rec.at > "2026-11-09T01:00:00Z", ke ? ke.body.slice(0, 200) : "올리지 않음");
  ok("바꾼 칸만 싣는다(회사 원본의 체크리스트·첨부를 PC 에서 빈 값으로 덮지 않게)",
     rec.item && !("checklist" in rec.item) && !("files" in rec.item) && !("tags" in rec.item)
     && rec.item.finance === "KB",                     // PC 에서 고쳐 둔 칸은 그대로 이어 간다
     JSON.stringify(rec.item));
  ok("저장한 내용이 바로 보인다", (await pA.locator("#kbdetail").innerText()).includes("0504-999-8888"));
  // 되돌리기 → item=null (PC 에도 되돌림이 전해진다)
  uploads.length = 0;
  await pA.click("#kbrevert");
  await pA.waitForTimeout(800);
  const rv = uploads.find((x) => x.id === "KBE1");
  const rvRec = rv ? (JSON.parse(rv.body).edits || {})["KB 연락처"] : null;
  ok("[회사 자료로 되돌리기] — 내 계정에 되돌림(item=null)을 적고 회사 원본이 보인다",
     rvRec && rvRec.item === null && (await pA.locator("#kbdetail").innerText()).includes("1588"),
     rv ? rv.body.slice(0, 160) : "올리지 않음");
  // 켜 둔 채 PC 에서 다시 고친다 → 돌아오면 바로 보인다
  app["kb_edits.json"].body = { v: 1, edits: { "현대캐피탈": {
    item: { title: "현대캐피탈", body: "팩스 0504-777-6666" }, base: { title: "현대캐피탈", body: "1577" },
    at: "2099-01-01T00:00:00Z" } } };
  app["kb_edits.json"].mod = iso();
  await pA.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await pA.waitForTimeout(5000);
  await pA.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await pA.waitForTimeout(1200);
  const rows2 = await pA.locator("#kblist button.row").allTextContents();
  ok("PC 에서 새로 고친 것이 다시 열지 않아도 보인다", rows2.some((t) => t.includes("현대캐피탈") && t.includes("내 계정에서 고침")),
     rows2.join(" | "));
  const overlay = await pA.evaluate(async () => {
    const m = await import("./js/kbedits.js");
    const items = [{ title: "A", body: "1" }, { title: "A", body: "2" }, { title: "B", body: "3" }];
    const out = m.overlay(items, { A: { item: { body: "X", files: null }, base: { body: "0" }, at: "t" },
                                   B: { item: null, base: null, at: "t" } });
    return out.map((x) => [x.body, !!x._local, !!x._stale]);
  });
  ok("겹치는 규칙 — 같은 제목은 첫 번째만 · 되돌림은 원본 · 회사가 또 고쳤으면 표시",
     JSON.stringify(overlay) === JSON.stringify([["X", true, true], ["2", false, false], ["3", false, false]]),
     JSON.stringify(overlay));
  await cA.close();
}

if (mine("28")) {
  console.log("\n[28] v1.32 — 내 정보 자리 · 체크리스트 고치기 · 내가 고친 것만 · 인증번호 화면 · 지점 캘린더");
  const cB = await browser.newContext({ viewport: { width: 412, height: 900 }, timezoneId: "Asia/Seoul" });
  await cB.addInitScript(() => {
    sessionStorage.setItem("planner.tok", JSON.stringify({
      token: "test-token-ascii-only", expiresAt: Date.now() + 3600e3, email: "me@example.com" }));
  });
  const iso = () => new Date().toISOString();
  const kst = (off = 0) => {
    const d = new Date(Date.now() + 9 * 3600e3 + off * 86400e3);
    return `${d.getUTCFullYear()}. ${d.getUTCMonth() + 1}. ${d.getUTCDate()}`;
  };
  const BR = "branch1@group.calendar.google.com";
  const OTPID = "1krhRICtrYbDKtkLa7RC6RZ8IxrEUGm2ZhfbUtYl5_hw";
  const app = {
    "kb_edits.json": { id: "KBE2", mod: "2026-11-10T01:00:00.000Z", body: { v: 1, edits: {},
      me: { fax: "0504-111-2222", name: "", phone: "", email: "", at: "2026-11-10T01:00:00Z" } } },
    "planner_sync.json": { id: "PCS2", mod: "2026-11-10T01:00:00.000Z", body: {
      updatedAt: "2026-11-10T01:00:00Z", times: { "plan_cfg.json": "2026-11-10T01:00:00Z" },
      files: { "plan_cfg.json": JSON.stringify({ branchCal: BR, otpSheet: "", otpTab: "" }) } } },
  };
  const byId = (id) => Object.values(app).find((f) => f.id === id);
  const uploads = [], asked = [], calAsked = [];
  let otpRows = [["일시", "", "인증번호", "맨위가 최신입니다"],
                 [kst(0), "수신문자", "[Web발신]\n[우리카드] 로그인 인증번호 (123456) 입니다"],
                 [kst(-1), "수신문자", "[Web발신]\n어제 인증번호 (999999)"]];
  let otpStatus = 200, branchOk = true;
  await cB.route("**/accounts.google.com/**", (r) => r.abort());
  await cB.route("**/tasks.googleapis.com/**", (r) => r.fulfill({ json: { items: [] } }));
  await cB.route("**/www.googleapis.com/calendar/v3/**", (r) => {
    const u = decodeURIComponent(r.request().url());
    calAsked.push(u);
    if (u.includes("calendarList")) return r.fulfill({ json: { items: [{ id: "me@x", summary: "내 캘린더", primary: true }] } });
    const at = new Date(Date.now() + 3600e3).toISOString();
    if (u.includes("/calendars/me@x/")) return r.fulfill({ json: { items: [{ id: "m1", summary: "내 상담", start: { dateTime: at } }] } });
    if (u.includes(`/calendars/${BR}/`)) {
      return branchOk ? r.fulfill({ json: { items: [{ id: "b1", summary: "지점 회의", start: { dateTime: at } }] } })
                      : r.fulfill({ status: 404, json: { error: { message: "Not Found" } } });
    }
    return r.fulfill({ json: { items: [] } });
  });
  await cB.route("**/sheets.googleapis.com/**", (r) => {
    const u = decodeURIComponent(r.request().url());
    asked.push(u);
    if (u.includes(OTPID)) {
      return otpStatus === 200 ? r.fulfill({ json: { values: otpRows } })
        : r.fulfill({ status: otpStatus, json: { error: { message: "The caller does not have permission" } } });
    }
    if (u.includes("업무자료") && u.includes("A1:F")) {
      return r.fulfill({ json: { values: [["카테고리", "금융사", "제목", "태그", "본문", "체크리스트"],
        ["심사서류", "", "개인 심사서류", "", "1. 신분증\n팩스 {내 팩스|0504-214-5287}\n담당 {내 이름}", "신분증\n등본"],
        ["캐피탈", "현대", "현대캐피탈", "", "1577", ""]] } });
    }
    return r.fulfill({ json: { values: [] } });
  });
  await cB.route("**/upload/drive/v3/**", async (r) => {
    const id = (r.request().url().match(/files\/([^?]+)/) || [])[1];
    const body = r.request().postData() || "";
    uploads.push({ id, body });
    const f = byId(id);
    if (f) { f.body = JSON.parse(body); f.mod = iso(); }
    return r.fulfill({ json: { id } });
  });
  await cB.route("**/www.googleapis.com/drive/v3/**", (r) => {
    const u = decodeURIComponent(r.request().url());
    if (u.includes("spaces=appDataFolder")) {
      const name = (u.match(/name='([^']+)'/) || [])[1];
      const f = app[name];
      return r.fulfill({ json: { files: f ? [{ id: f.id, name, modifiedTime: f.mod }] : [] } });
    }
    const m = u.match(/files\/([A-Za-z0-9_]+)\?alt=media/);
    if (m && byId(m[1])) return r.fulfill({ body: JSON.stringify(byId(m[1]).body), contentType: "application/json" });
    return r.fulfill({ json: { files: [] } });
  });
  const pB = await page(cB);
  await pB.goto(s.url + "#/kb", { waitUntil: "networkidle" });
  await pB.waitForTimeout(1800);

  // ---- 내 정보 자리
  await pB.locator("#kblist button.row", { hasText: "개인 심사서류" }).click();
  await pB.waitForTimeout(400);
  let det = await pB.locator("#kbdetail").innerText();
  ok("본문의 {내 팩스|기본값} 자리에 내 정보가 들어가 보인다", det.includes("팩스 0504-111-2222") && !det.includes("{내 ")
     && !det.includes("0504-214-5287"), det.slice(0, 160));
  ok("안 적은 자리는 '미입력' 으로 알리고 [내 정보 적기] 를 보인다", det.includes("〔내 이름 미입력〕")
     && (await pB.locator("#kbmego").count()) === 1);
  ok("내 정보만 채운 자료는 '내 계정에서 고침' 이 아니다", !det.includes("내 계정에서 고침")
     && (await pB.locator('#kbcats button[data-cat="__mine"]').count()) === 0);
  // 폰 너비에서는 상세를 열면 목록이 가려진다 — 목록으로 돌아가 찾는다
  await pB.click("#kbback");
  await pB.waitForTimeout(400);          // 목록 화면을 다시 그린 뒤에 친다
  await pB.fill("#kbq", "0504-111");
  await pB.waitForTimeout(400);
  ok("채운 글(내 팩스번호)로도 찾아진다", (await pB.locator("#kblist button.row").allTextContents()).some((t) => t.includes("개인 심사서류")));
  await pB.fill("#kbq", "");
  await pB.waitForTimeout(300);
  await pB.locator("#kblist button.row", { hasText: "개인 심사서류" }).click();
  await pB.waitForTimeout(400);
  uploads.length = 0;
  await pB.click("#kbmego");
  ok("[내 정보] — 지금 값이 들어 있다", (await pB.inputValue("#kbme_fax")) === "0504-111-2222" && (await pB.inputValue("#kbme_name")) === "");
  await pB.fill("#kbme_name", "홍길동");
  await pB.click("#kbmesave");
  await pB.waitForTimeout(900);
  const mu = uploads.find((x) => x.id === "KBE2");
  const muBody = mu ? JSON.parse(mu.body) : {};
  ok("저장 — 내 계정(kb_edits.json 의 me)에 · 고친 시각 · 고친 자료는 그대로",
     muBody.me && muBody.me.name === "홍길동" && muBody.me.fax === "0504-111-2222" && muBody.me.at > "2026-11-10T01:00:00Z"
     && JSON.stringify(muBody.edits) === "{}", mu ? mu.body.slice(0, 200) : "올리지 않음");
  det = await pB.locator("#kbdetail").innerText();
  ok("저장하면 보던 자료로 돌아오고 그 자리에 바로 들어간다", det.includes("담당 홍길동") && !det.includes("미입력"), det.slice(0, 160));

  // ---- 고치기: 자리는 그대로 · 체크리스트
  await pB.click("#kbedit");
  ok("고칠 때는 자리 그대로({내 팩스|…}) 보인다 — 채운 글을 저장하지 않는다",
     (await pB.inputValue("#kbbody")).includes("{내 팩스|0504-214-5287}") && (await pB.inputValue("#kbcheck")) === "신분증\n등본");
  uploads.length = 0;
  await pB.click("#kbsave");
  await pB.waitForTimeout(500);
  ok("바뀐 것 없이 저장하면 계정에 쓰지 않는다(내 정보를 채운 글과 견주지 않는다)", !uploads.length);
  await pB.click("#kbedit");
  await pB.fill("#kbcheck", "신분증\n등본\n\n 인감증명서 ");
  await pB.click("#kbsave");
  await pB.waitForTimeout(900);
  const cu = uploads.find((x) => x.id === "KBE2");
  const cuBody = cu ? JSON.parse(cu.body) : {};
  const crec = ((cuBody.edits || {})["개인 심사서류"]) || {};
  ok("체크리스트를 고쳐 저장 — 줄 목록으로 · 본문의 자리는 그대로 · 내 정보도 그대로",
     crec.item && JSON.stringify(crec.item.checklist) === JSON.stringify(["신분증", "등본", "인감증명서"])
     && crec.item.body.includes("{내 팩스|0504-214-5287}") && cuBody.me && cuBody.me.name === "홍길동",
     cu ? cu.body.slice(0, 260) : "올리지 않음");
  // 체크리스트를 회사 것으로 되돌리면 그 칸은 싣지 않는다 → 원본과 같아져 '되돌림'
  await pB.click("#kbedit");
  await pB.fill("#kbbody", "1. 신분증\n팩스 {내 팩스|0504-214-5287}\n담당 {내 이름}\n2. 등본");
  await pB.click("#kbsave");
  await pB.waitForTimeout(900);
  const rows = await pB.locator("#kblist button.row").allTextContents();
  const mineBtn = pB.locator('#kbcats button[data-cat="__mine"]');
  ok("[내가 고친 것 1] 단추가 생긴다", (await mineBtn.count()) === 1 && (await mineBtn.innerText()).includes("1"),
     (await pB.locator("#kbcats").innerText()));
  await pB.click("#kbback");
  await pB.waitForTimeout(200);
  await mineBtn.click();
  await pB.waitForTimeout(300);
  const mineRows = await pB.locator("#kblist button.row").allTextContents();
  ok("누르면 내 계정에서 고친 자료만 보인다", mineRows.length === 1 && mineRows[0].includes("개인 심사서류") && rows.length === 2,
     mineRows.join(" | ") + " // 전체 " + rows.length);
  await pB.locator('#kbcats button[data-cat=""]').click();
  await pB.waitForTimeout(300);

  // ---- 예전 판(다른 프로그램)이 파일을 쓰며 me 를 빼먹었다 → 이 기기 것을 다시 올린다
  uploads.length = 0;
  app["kb_edits.json"].body = { v: 1, edits: app["kb_edits.json"].body.edits };
  app["kb_edits.json"].mod = iso();
  await pB.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await pB.waitForTimeout(5000);
  await pB.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await pB.waitForTimeout(1500);
  const ru = uploads.find((x) => x.id === "KBE2");
  ok("계정 파일에서 내 정보가 빠졌으면 이 기기 것을 다시 올린다(화면도 그대로)",
     ru && JSON.parse(ru.body).me && JSON.parse(ru.body).me.name === "홍길동"
     && Object.keys(JSON.parse(ru.body).edits).length === 1, ru ? ru.body.slice(0, 160) : "올리지 않음");
  // 다른 기기(PC)에서 내 정보를 나중에 고쳤다 → 따라간다
  app["kb_edits.json"].body.me = { fax: "0504-333-4444", name: "홍길동", phone: "", email: "", at: "2099-01-01T00:00:00Z" };
  app["kb_edits.json"].mod = iso();
  await pB.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await pB.waitForTimeout(5000);
  await pB.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await pB.waitForTimeout(1500);
  await pB.locator("#kblist button.row", { hasText: "개인 심사서류" }).click();
  await pB.waitForTimeout(400);
  ok("PC 에서 내 정보를 고치면 다시 열지 않아도 따라간다", (await pB.locator("#kbdetail").innerText()).includes("0504-333-4444"));

  const unit = await pB.evaluate(async () => {
    const m = await import("./js/kbedits.js");
    const o = await import("./js/otp.js");
    const me = { fax: "F", name: "", phone: "", email: "", at: "2026-11-10T00:00:00Z" };
    return {
      fill: [m.fillMe("{내 팩스} {내 이름|기본} {내 이메일} {내 주소} {고객}", me), m.fillMe("그대로", me), m.fillMe(null, me)],
      merge: [m.mergeMe(me, null).push, m.mergeMe({}, null).push,
              m.mergeMe(me, { fax: "R", at: "2026-11-11T00:00:00Z" }).me.fax,
              m.mergeMe(me, { fax: "R", at: "2026-11-09T00:00:00Z" }).push,
              m.mergeMe(me, { fax: "", at: "2026-11-11T00:00:00Z" }).me.fax,
              m.mergeMe(me, { fax: "F", at: "2020-01-01T00:00:00Z" }).push],
      codes: ["[Web발신]\n로그인 인증번호 (111111)", "인증번호 [123456] 입니다", "승인번호: 4821 입니다",
              "010-1234-5678 로 전화 주세요", "결제 12,000원 승인", "보안코드 87654321"].map(o.extractCode),
      sender: [o.senderOf("[Web발신]\n[우리카드] 인증"), o.senderOf("[Web발신] 인증")],
      day: [o.parseDay("2026. 11. 9"), o.parseDay("2026-02-30"), o.parseDay("메모")],
      where: [o.whereOf(null), o.whereOf({ otpSheet: "X", otpTab: "" }), o.whereOf({ otpSheet: "", otpTab: "탭" })],
      items: o.itemsOf(o.rowsOf([["일시", "", "인증번호", "맨위가 최신입니다"], ["2026. 11. 11", "수신문자", "인증번호 111111"],
                                 ["2026. 11. 10", "수신문자", "인증번호 222222"], ["", "", ""], ["메모", "", "코드 333333"],
                                 ["2026. 11. 11", "수신문자", "안녕하세요"]]), "2026-11-11").map((x) => x.code),
    };
  });
  ok("내 정보 채우기 규칙(PC kb.fill_me 와 같다)", JSON.stringify(unit.fill)
     === JSON.stringify(["F 기본 〔내 이메일 미입력〕 {내 주소} {고객}", "그대로", ""]), JSON.stringify(unit.fill));
  ok("내 정보 맞추기 — 없으면 올림 · 나중 것 · 지운 것도 나중이면 따른다 · 같으면 가만히",
     JSON.stringify(unit.merge) === JSON.stringify([true, false, "R", true, "", false]), JSON.stringify(unit.merge));
  ok("인증번호 뽑기(PC otp.extract_code 와 같다)", JSON.stringify(unit.codes)
     === JSON.stringify(["111111", "123456", "4821", "", "", "87654321"]), JSON.stringify(unit.codes));
  ok("보낸 곳 · 날짜 · 어느 시트", JSON.stringify(unit.sender) === JSON.stringify(["우리카드", ""])
     && JSON.stringify(unit.day) === JSON.stringify(["2026-11-09", "", ""])
     && unit.where[0].id === OTPID && unit.where[0].tab === "시트1" && unit.where[1].id === "X" && unit.where[1].tab === ""
     && unit.where[2].id === OTPID && unit.where[2].tab === "탭", JSON.stringify([unit.sender, unit.day, unit.where]));
  ok("오늘 것만 · 머리글·빈 줄·번호 없는 문자는 뺀다 · 날짜를 못 읽는 줄은 둔다",
     JSON.stringify(unit.items) === JSON.stringify(["111111", "333333"]), JSON.stringify(unit.items));

  // ---- 홈: 지점 캘린더 · 인증번호
  await pB.click('nav.tabs a[data-tab="/agenda"]');
  await pB.waitForTimeout(1500);
  const evs = await pB.locator("#agevents").innerText();
  ok("PC 설정의 지점 공유 캘린더를 함께 읽는다(내 목록에 없어도) — [지점] 표시",
     evs.includes("내 상담") && evs.includes("[지점] 지점 회의") && calAsked.some((u) => u.includes(`/calendars/${BR}/`)), evs.slice(0, 120));
  ok("홈에 [인증번호] 가 있다", (await pB.locator("#agotp").count()) === 1);
  await pB.click("#agotp");
  await pB.waitForTimeout(1200);
  let otpTxt = await pB.locator("#otplist").innerText();
  ok("인증번호 화면 — 오늘 온 번호를 크게 · 보낸 곳 · 어제 것은 안 보인다",
     otpTxt.includes("123456") && otpTxt.includes("우리카드") && !otpTxt.includes("999999"), otpTxt.slice(0, 120));
  ok("지점 기본 시트의 맨 위 몇 줄만 읽는다", asked.some((u) => u.includes(OTPID) && u.includes("'시트1'!A1:F12")),
     asked.filter((u) => u.includes(OTPID)).slice(0, 1).join(""));
  ok("처음 열 때 있던 것은 '방금' 이 아니다", !otpTxt.includes("방금"));
  otpRows = [otpRows[0], [kst(0), "수신문자", "[Web발신]\n[국민은행] 인증번호 [654321]"], ...otpRows.slice(1)];
  await pB.waitForTimeout(5500);
  otpTxt = await pB.locator("#otplist").innerText();
  ok("보고 있으면 새 문자가 저절로 맨 위에 — '방금' 표시", otpTxt.indexOf("654321") >= 0 && otpTxt.indexOf("654321") < otpTxt.indexOf("123456")
     && otpTxt.includes("국민은행 · 방금"), otpTxt.slice(0, 160));
  await pB.locator("#otplist .otpcode").first().click();
  await pB.waitForTimeout(300);
  const tmsg = await pB.locator("#toast").innerText();
  ok("번호를 누르면 복사를 시도하고 알린다", /654321 복사했어요|복사하지 못했습니다/.test(tmsg), tmsg);
  otpStatus = 403;
  await pB.waitForTimeout(5000);
  otpTxt = await pB.locator(".pane").innerText();
  ok("읽다가 권한이 없어지면 까닭을 알리고 보던 번호는 그대로", otpTxt.includes("이 계정으로는 인증문자 시트를 볼 수 없습니다")
     && otpTxt.includes("654321") && otpTxt.includes("멈춤"), otpTxt.slice(0, 200));
  const nAsk = asked.filter((u) => u.includes(OTPID)).length;
  await pB.waitForTimeout(9000);
  ok("권한이 없으면 4초마다 조르지 않는다", asked.filter((u) => u.includes(OTPID)).length === nAsk,
     `${nAsk} → ${asked.filter((u) => u.includes(OTPID)).length}`);
  await pB.click("#otpback");
  await pB.waitForTimeout(600);
  const nAsk2 = asked.filter((u) => u.includes(OTPID)).length;
  otpStatus = 200;
  await pB.waitForTimeout(9000);
  ok("다른 화면으로 가면 읽기를 멈춘다", asked.filter((u) => u.includes(OTPID)).length === nAsk2);

  // ---- 지점 캘린더를 공유받지 못한 계정 — 내 일정은 그대로, 경고 없이
  branchOk = false;
  await pB.evaluate(async () => { const m = await import("./js/ui/agenda.js"); await m.load(); });
  await pB.waitForTimeout(600);
  const evs2 = await pB.locator("#agevents").innerText();
  ok("지점 캘린더를 못 읽어도 내 일정은 보이고 경고를 띄우지 않는다",
     evs2.includes("내 상담") && !evs2.includes("지점 회의") && (await pB.locator("#agwarn").innerText()).trim() === "",
     evs2.slice(0, 80) + " / " + (await pB.locator("#agwarn").innerText()));
  await cB.close();
}

if (mine("29")) {
  console.log("\n[29] v1.34.2 — 수입차 프로모션(읽기 전용) · 좁은 폰에서 메뉴 일곱 칸");
  const FX = JSON.parse(readFileSync(join(WEB, "verify", "fixtures", "promo.json"), "utf-8"));
  const PID = "1W8maHjHzkyEf2QgAPi5agvHp08OLYRvMa-A9TPRl6-M";
  const ctxP = await browser.newContext({ viewport: { width: 360, height: 800 },
                                          permissions: ["clipboard-read", "clipboard-write"] });
  await seed(ctxP, { account: "me@example.com" });
  await ctxP.addInitScript(() => {
    sessionStorage.setItem("planner.tok", JSON.stringify({
      token: "test-token-ascii-only", expiresAt: Date.now() + 3600e3, email: "me@example.com" }));
  });
  await ctxP.route("**/accounts.google.com/**", (r) => r.abort());
  await ctxP.route("**/oauth2/v3/userinfo", (r) => r.fulfill({ json: { email: "me@example.com" } }));
  await ctxP.route("**/www.googleapis.com/**", (r) => r.fulfill({ json: { files: [], items: [] } }));
  const promoReqs = [];
  await ctxP.route("**/sheets.googleapis.com/**", (r) => {
    const u = decodeURIComponent(r.request().url());
    if (u.includes(PID)) promoReqs.push([r.request().method(), u]);
    if (u.includes(PID) && u.includes("/values/")) return r.fulfill({ json: { values: FX.values } });
    if (u.includes(PID)) {
      return r.fulfill({ json: { sheets: [{ properties: { title: "수입차 프로모션", sheetId: 1350310028 },
        merges: FX.merges.map(([a, b, c, d]) => ({ startRowIndex: a, endRowIndex: b,
                                                    startColumnIndex: c, endColumnIndex: d })) }] } });
    }
    return r.fulfill({ json: { values: [] } });
  });
  const pp = await page(ctxP);
  await pp.goto(s.url + "#/promo", { waitUntil: "networkidle" });
  await pp.waitForSelector("#promolist .prow", { timeout: 10000 });
  ok("브랜드마다 카드(벤츠·BMW·아우디)", (await pp.locator("#promolist .promoblk").count()) === 3);
  const chips = await pp.locator("#promobrands button").allTextContents();
  ok("브랜드 단추 — 전체·벤츠·BMW·아우디", JSON.stringify(chips) === JSON.stringify(["전체", "벤츠", "BMW", "아우디"]),
     chips.join(","));
  const grp = await pp.locator("#promolist .pgroups").first().textContent();
  ok("묶음 제목(기본값 변동 X | 11월 프로모션)", /기본값 변동 X/.test(grp) && /11월 프로모션/.test(grp), grp);
  ok("구역 이름 · 안내 글도 보인다", (await pp.locator("#promolist .psec").count()) >= 4
     && (await pp.locator("#promolist .pnote").count()) === 2);
  const lab = await pp.locator("#promolist .prow").first().locator(".pv i").allTextContents();
  ok("칸 이름 = 시트 4행 제목", lab.includes("차량가격") && lab.includes("프로모션"), lab.join(","));
  await pp.fill("#promoq", "e300");
  await pp.waitForTimeout(400);
  const ms = await pp.locator("#promolist .prow .pm").allTextContents();
  ok("'e300' → 벤츠 E300 두 줄", JSON.stringify(ms) === JSON.stringify(["E300 4M+ AMG Line [26MY]", "E300 4M+ EX [27MY]"]),
     ms.join(" | "));
  const chips2 = await pp.locator("#promobrands button").allTextContents();
  ok("단추에 브랜드별 건수", chips2.join(",") === "전체 2,벤츠 2,BMW 0,아우디 0", chips2.join(","));
  await pp.locator("#promolist .prow").first().click();
  await pp.waitForTimeout(200);
  const clipP = await pp.evaluate(() => navigator.clipboard.readText());
  ok("줄을 누르면 한 줄로 복사", clipP === "E300 4M+ AMG Line [26MY] · 차량가격 90,000,000 · MBF 9,000,000 · 프로모션 8,000,000",
     clipP);
  await pp.fill("#promoq", "ㅅㅍㅌㅂ");
  await pp.waitForTimeout(400);
  ok("초성으로도 찾는다", (await pp.locator("#promolist .prow .pm").allTextContents()).join("") .includes("스포트백"));
  // 읽기 전용 — 이 앱 어디에서도 이 시트에 쓰지 못한다(보내기 전에 막는다)
  const before = promoReqs.length;
  const guard = await pp.evaluate(async (pid) => {
    const sh = await import("./js/sheets.js");
    try { await sh.writeCells(pid, "수입차 프로모션", 5, { price: "1" }, [[4, "price"]], ["price"]); return "보냄"; }
    catch (e) { return e.constructor.name; }
  }, PID);
  ok("프로모션 시트에 쓰기는 보내기 전에 막힌다", guard === "ReadOnlySheet" && promoReqs.length === before, guard);
  ok("프로모션 시트로는 GET 말고 아무것도 안 나갔다", promoReqs.every(([m]) => m === "GET") && promoReqs.length >= 2,
     promoReqs.map(([m]) => m).join(","));
  // 좁은 폰(360px)에서 메뉴 일곱 칸이 넘치지 않는다
  const over = await pp.evaluate(() => [...document.querySelectorAll("nav.tabs a")]
    .filter((a) => a.getBoundingClientRect().right > innerWidth + 1 || a.scrollWidth > a.clientWidth + 1).length);
  ok("360px 폰에서 메뉴 일곱 칸이 다 보인다", over === 0, over);
  ok("메뉴의 '프로모션' 이 골라져 있다",
     (await pp.locator('nav.tabs a[aria-current="page"]').getAttribute("data-tab")) === "/promo");
  await ctxP.close();
}

if (mine("30")) {
  console.log("\n[30] v1.35 — 폰 목록이 화면을 다 쓴다 · 메뉴 여섯 칸 · 자료 즐겨찾기 · 프로모션 바뀐 곳");
  const FX = JSON.parse(readFileSync(join(WEB, "verify", "fixtures", "promo.json"), "utf-8"));
  const VT = JSON.parse(readFileSync(join(WEB, "verify", "vectors.json"), "utf-8")).promo_track;
  const PID = "1W8maHjHzkyEf2QgAPi5agvHp08OLYRvMa-A9TPRl6-M";
  const ctxV = await browser.newContext({ viewport: { width: 412, height: 900 } });
  await seed(ctxV, { account: "me@example.com" });
  await ctxV.addInitScript(() => {
    sessionStorage.setItem("planner.tok", JSON.stringify({
      token: "test-token-ascii-only", expiresAt: Date.now() + 3600e3, email: "me@example.com" }));
  });
  await ctxV.route("**/accounts.google.com/**", (r) => r.abort());
  await ctxV.route("**/oauth2/v3/userinfo", (r) => r.fulfill({ json: { email: "me@example.com" } }));
  await ctxV.route("**/www.googleapis.com/**", (r) => r.fulfill({ json: { files: [], items: [] } }));
  let promoStep = 0;
  await ctxV.route("**/sheets.googleapis.com/**", (r) => {
    const u = decodeURIComponent(r.request().url());
    if (u.includes(PID) && u.includes("/values/")) return r.fulfill({ json: { values: VT.steps[promoStep].values } });
    if (u.includes(PID)) {
      return r.fulfill({ json: { sheets: [{ properties: { title: "수입차 프로모션", sheetId: 1350310028 },
        merges: FX.merges.map(([a, b, c, d]) => ({ startRowIndex: a, endRowIndex: b,
                                                    startColumnIndex: c, endColumnIndex: d })) }] } });
    }
    if (u.includes("업무자료") && u.includes("A1:F")) {
      return r.fulfill({ json: { values: [["카테고리", "금융사", "제목", "태그", "본문", "체크리스트"],
        ["심사서류", "", "개인 심사서류", "", "1. 신분증", ""],
        ["캐피탈", "현대", "현대캐피탈", "", "1577", ""],
        ["캐피탈", "KB", "KB캐피탈", "", "1588", ""]] } });
    }
    return r.fulfill({ json: { values: [] } });
  });
  const pv = await page(ctxV);
  // ---- B3 폰 목록 반쪽
  await pv.goto(s.url + "#/kb", { waitUntil: "networkidle" });
  await pv.waitForSelector("#kblist button.row", { timeout: 10000 });
  const lw = await pv.evaluate(() => [document.querySelector("#kbsplit > .left").getBoundingClientRect().width,
                                      document.querySelector("#kbsplit").getBoundingClientRect().width]);
  ok("폰(412px) 자료 목록이 화면 폭을 다 쓴다(예전 220px 로 반쪽)", lw[0] >= lw[1] - 2 && lw[0] > 360, lw.join(" / "));
  await pv.setViewportSize({ width: 900, height: 900 });
  await pv.waitForTimeout(300);
  const lw2 = await pv.evaluate(() => parseFloat(document.querySelector("#kbsplit > .left").style.width) || 0);
  ok("펼친 화면에서는 목록 너비가 다시 정해진다(끌어서 조절)", lw2 >= 220, lw2);
  await pv.setViewportSize({ width: 412, height: 900 });
  await pv.waitForTimeout(300);
  const lw3 = await pv.evaluate(() => document.querySelector("#kbsplit > .left").getBoundingClientRect().width);
  ok("다시 접으면 또 화면 폭을 다 쓴다", lw3 > 360, lw3);
  // ---- W1 [정보] 는 오른쪽 위 계정 단추
  ok("메뉴 여섯 칸", (await pv.locator("nav.tabs a").count()) === 6);
  ok("로그인하면 계정 단추가 정보 화면으로", (await pv.locator("#whochip").getAttribute("href")) === "#/about"
     && await pv.locator("#whochip").isVisible() && await pv.locator("#infobtn").isHidden());
  // ---- W2 자료 즐겨찾기 · 최근 본 자료
  const rows = async () => pv.locator("#kblist button.row .t").allTextContents();
  const first = (await rows()).map((t) => t.trim());
  const idxOf = (list, t) => list.findIndex((x) => x.endsWith(t));
  await pv.locator("#kblist button.row").nth(idxOf(first, "KB캐피탈")).click();
  await pv.waitForSelector("#kbfav");
  await pv.click("#kbfav");
  await pv.waitForFunction(() => document.querySelector("#kbfav").textContent.startsWith("★"), null, { timeout: 3000 })
    .catch(() => {});
  ok("☆ → ★ 즐겨찾기", (await pv.locator("#kbfav").textContent()).startsWith("★"));
  await pv.click("#kbback");
  await pv.waitForTimeout(200);
  await pv.locator("#kblist button.row").nth(idxOf((await rows()).map((t) => t.trim()), "현대캐피탈")).click();
  await pv.waitForTimeout(200);
  await pv.click("#kbback");
  await pv.waitForTimeout(300);
  const after = (await rows()).map((t) => t.trim());
  ok("검색어 없이 보면 즐겨찾기가 맨 위 · 본 자료는 올리지 않는다(최근 본 자료 없앰 — v1.35.3)",
     after[0] === "★KB캐피탈" && !after.some((t) => t.includes("🕘"))
     && JSON.stringify(after.slice(1)) === JSON.stringify(first.filter((t) => t !== "KB캐피탈")), after.join(" | "));
  ok("최근 본 자료를 기기에 적지 않는다", (await pv.evaluate(() => new Promise((res) => {
    const r = indexedDB.open("planner");
    r.onsuccess = () => { const g = r.result.transaction("meta").objectStore("meta").get("kbRecent");
                          g.onsuccess = () => res(g.result === undefined); };
  }))));
  // ---- v1.35.3 업무자료검색 웹과 같은 모양
  ok("목록 줄 — 분류 글자 · 제목 · 아래 금융사·분류", (await pv.locator("#kblist button.row .av").count()) > 0
     && (await pv.locator("#kblist button.row .tx .s").count()) > 0);
  ok("분류 칩에 건수", /전체\s*\d+/.test(await pv.locator('#kbcats button[data-cat=""]').innerText()),
     await pv.locator("#kbcats").innerText());
  ok("목록 아래 자료 건수", (await pv.locator("#kbfoottext").innerText()).includes("건"));
  ok("[내 정보] 단추는 그대로", await pv.locator("#kbme").isVisible());
  await pv.setViewportSize({ width: 1366, height: 800 });
  await pv.goto(s.url + "#/kb", { waitUntil: "networkidle" });
  await pv.waitForSelector("#kblist button.row", { timeout: 8000 });
  ok("PC 폭 — 고르기 전 오른쪽은 '찾을 자료를 골라 주세요'", (await pv.locator("#kbdetail .hello").isVisible())
     && (await pv.locator("#kbdetail").innerText()).includes("찾을 자료를 골라 주세요"));
  await pv.locator("#kblist button.row").first().click();
  await pv.waitForSelector("#kbdetail .dhead", { timeout: 5000 });
  ok("고르면 머리(분류 글자·제목·꼬리표) · 본문 상자 · 본문 복사(주 단추)",
     (await pv.locator("#kbdetail .dhead .tags .tag").count()) >= 1 && (await pv.locator("#kbdetail .kbbody").count()) === 1
     && (await pv.locator("#kbcopy.primary").count()) === 1);
  ok("고른 줄을 칠한다", (await pv.locator('#kblist button.row[aria-current="true"]').count()) === 1);
  await pv.locator("body").click({ position: { x: 5, y: 5 } }).catch(() => {});
  await pv.keyboard.press("/");
  ok("'/' 를 누르면 검색칸으로", await pv.evaluate(() => document.activeElement && document.activeElement.id === "kbq"));
  const ov = await pv.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
  ok("가로로 넘치지 않는다", ov);
  await pv.setViewportSize({ width: 412, height: 900 });
  // ---- P1 프로모션 바뀐 곳(같은 달 판끼리만)
  await pv.goto(s.url + "#/promo", { waitUntil: "networkidle" });
  await pv.waitForSelector("#promolist .prow", { timeout: 10000 });
  ok("처음 읽으면 바뀐 곳 표시 없음", (await pv.locator("#promolist .pv.chg, #promolist .pchg").count()) === 0);
  promoStep = 1;
  await pv.evaluate(async () => { const m = await import("./js/ui/promo.js"); await m.load({ refresh: true }); });
  await pv.waitForSelector("#promolist .pchg", { timeout: 5000 }).catch(() => {});
  const chgLine = await pv.locator("#promolist .pchg").allTextContents();
  ok("11/20 판 — 벤츠 카드에 '11/03 → 11/20 바뀐 모델 3개 · 빠진 모델'", chgLine.length === 1
     && chgLine[0].includes("11/03 → 11/20 바뀐 모델 3개") && chgLine[0].includes("GLC300"), chgLine.join(" | "));
  const hot = await pv.locator("#promolist .pv.chg").allTextContents();
  ok("바뀐 칸만 노랗게(차량가격 91,000,000 · 프로모션 7,500,000)", hot.length === 2
     && hot.some((t) => t.includes("91,000,000")) && hot.some((t) => t.includes("7,500,000")), hot.join(" | "));
  ok("새 모델은 '신규'", (await pv.locator("#promolist .prow.new .pnew").count()) === 1
     && (await pv.locator("#promolist .prow.new .pm").textContent()).includes("C200 New"));
  await pv.reload({ waitUntil: "networkidle" });
  await pv.waitForSelector("#promolist .prow", { timeout: 10000 });
  ok("다시 열어도(저장본·같은 판) 표시가 남는다", (await pv.locator("#promolist .pchg").count()) === 1);
  promoStep = 3;
  await pv.evaluate(async () => { const m = await import("./js/ui/promo.js"); await m.load({ refresh: true }); });
  await pv.waitForTimeout(400);
  const after12 = await pv.locator("#promolist .promoblk h3").allTextContents();
  ok("12월 판 — 벤츠·BMW 는 달이 바뀌어 표시 없음",
     (await pv.locator("#promolist .promoblk").nth(0).locator(".pchg, .pv.chg").count()) === 0
     && (await pv.locator("#promolist .promoblk").nth(1).locator(".pchg, .pv.chg").count()) === 0, after12.join(" | "));
  await ctxV.close();
}

if (mine("8")) {
console.log("\n[8] 폴드 — 접었다 펴기");
await p.setViewportSize({ width: 412, height: 900 });
await p.click('nav.tabs a[data-tab="/kb"]');
await p.waitForTimeout(300);
const narrow = await p.evaluate(() =>
  getComputedStyle(document.querySelector("#app")).flexDirection);
ok("좁으면 세로로 쌓인다(아래 탭바)", narrow === "column", narrow);
await p.setViewportSize({ width: 880, height: 1100 });
await p.waitForTimeout(300);
// 펼치면 격자로 바뀐다 — 왼쪽 한 줄은 탭 레일이 통째로 쓰고,
// 오른쪽은 위에 머리말, 아래에 본문이다.
// (예전엔 flex row 로 눕혔는데, 그러면 머리말까지 오른쪽에 세로 띠로 섰다 —
//  제목 '일정관리기' 가 화면 절반을 먹던 그 버그다. 자세한 건 [12] 에서 본다)
const wide = await p.evaluate(() => {
  const cs = getComputedStyle(document.querySelector("#app"));
  const g = (sel) => { const r = document.querySelector(sel).getBoundingClientRect();
                       return { x: r.x, y: r.y, w: r.width, h: r.height }; };
  return { display: cs.display, head: g("header"), body: g("#body"), tabs: g("nav.tabs") };
});
ok("넓으면 격자로 바뀐다", wide.display === "grid", wide.display);
ok("머리말은 가로로 눕고 본문 위에 있다",
   wide.head.w > 600 && wide.head.h < 120 && wide.head.y < wide.body.y,
   `머리말 ${Math.round(wide.head.w)}x${Math.round(wide.head.h)}`);
const rail = { w: wide.tabs.w, x: wide.tabs.x, bodyX: wide.body.x };
ok("레일이 세로로 선다", rail.w < 200, Math.round(rail.w) + "px");
// 세로로 서 있기만 보면 #app 이 안 눕는 버그를 놓친다(실제로 놓쳤다).
// 레일이 본문 **왼쪽**에 있는지까지 봐야 잡힌다.
ok("레일이 본문 왼쪽에 붙는다", rail.x < rail.bodyX,
   `rail=${Math.round(rail.x)} body=${Math.round(rail.bodyX)}`);
}

if (mine("31")) {
  console.log("\n[31] v1.35.2 — 이름이 같은 '고객정보' 가 여럿: 내 드라이브 바로 밑 것 · 예전에 잘못 찾아 둔 것은 버린다");
  // 지점장: "모바일에서는 고객서류가 잘 나오는데 PC 웹에서는 폴더가 안 나와." — 드라이브에 '고객정보' 가 다섯 개.
  // 예전 규칙(가장 최근 수정)은 '계약고객' 하나 든 옛 복사본을 골랐고, 그 결과를 저장본(driveTop)에 두고 계속 썼다.
  const F = "application/vnd.google-apps.folder";
  for (const [ref, label] of [["고객정보", "이름"], ["G:\\내 드라이브\\고객정보", "PC 경로(G:\\내 드라이브\\…)"]]) {
    const c = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    await c.addInitScript(([ref]) => {
      sessionStorage.setItem("planner.tok", JSON.stringify({
        token: "test-token-ascii-only", expiresAt: Date.now() + 3600e3, email: "me@example.com" }));
      if (sessionStorage.getItem("seeded31")) return;
      sessionStorage.setItem("seeded31", "1");
      const req = indexedDB.open("planner", 1);
      req.onupgradeneeded = () => {
        const db = req.result;
        for (const n of ["meta", "data"]) if (!db.objectStoreNames.contains(n)) db.createObjectStore(n);
        if (!db.objectStoreNames.contains("recent")) db.createObjectStore("recent", { keyPath: "uid" });
      };
      req.onsuccess = () => {
        const t = req.result.transaction(["meta", "data"], "readwrite");
        t.objectStore("meta").put(ref, "driveFolder");
        // 예전 판이 잘못 찾아 둔 것(규칙 표시 없음)
        t.objectStore("data").put({ rootId: "OLD_COPY", ref, at: 1,
          items: [{ id: "K1", name: "계약고객", mimeType: "application/vnd.google-apps.folder" }] }, "driveTop");
      };
    }, [ref]);
    const qs = [];
    await c.route("**/accounts.google.com/**", (r) => r.abort());
    await c.route("**/sheets.googleapis.com/**", (r) => r.fulfill({ json: { values: [] } }));
    await c.route("**/www.googleapis.com/drive/v3/**", (r) => {
      const u = decodeURIComponent(r.request().url());
      if (u.includes("appDataFolder")) return r.fulfill({ json: { files: [] } });
      if (u.includes("name='고객정보'")) {
        qs.push(u);
        return r.fulfill({ json: { files: u.includes("'root' in parents") ? [{ id: "REAL" }]
                                                                         : [{ id: "OLD_COPY" }, { id: "REAL" }] } });
      }
      if (u.includes("'REAL' in parents")) return r.fulfill({ json: { files: [
        { id: "C1", name: "진정진 120i", mimeType: F }, { id: "C2", name: "최정현", mimeType: F }] } });
      if (u.includes("'OLD_COPY' in parents")) return r.fulfill({ json: { files: [{ id: "K1", name: "계약고객", mimeType: F }] } });
      return r.fulfill({ json: { files: [] } });
    });
    const pq = await page(c);
    await pq.goto(s2.url + "#/docs", { waitUntil: "networkidle" });
    await pq.waitForFunction(() => document.querySelector("#dlist") &&
      document.querySelector("#dlist").textContent.includes("최정현"), null, { timeout: 8000 }).catch(() => {});
    const t = await pq.locator("#dlist").innerText();
    ok(`${label}: PC 웹에서 내 드라이브\\고객정보 의 고객 폴더가 나온다`, t.includes("진정진 120i") && t.includes("최정현"), t.replace(/\s+/g, " "));
    ok(`${label}: 옛 복사본('계약고객' 하나)은 안 나온다`, !t.includes("계약고객"));
    ok(`${label}: 내 드라이브 바로 밑에서 먼저 찾는다`, qs.length > 0 && qs[0].includes("'root' in parents"), qs.length + "번");
    const saved = await pq.evaluate(() => new Promise((res) => {
      const req = indexedDB.open("planner");
      req.onsuccess = () => {
        const g = req.result.transaction("data").objectStore("data").get("driveTop");
        g.onsuccess = () => res(g.result || null);
      };
    }));
    ok(`${label}: 새 규칙으로 다시 저장한다`, saved && saved.rootId === "REAL" && saved.rule === 2, JSON.stringify(saved && { id: saved.rootId, rule: saved.rule }));
    await c.close();
  }
  const segs = await (async () => {
    const c = await browser.newContext();
    const pq = await page(c);
    await pq.goto(s2.url + "#/docs");
    const r = await pq.evaluate(async () => {
      const m = await import("./js/drive.js");
      return [m.driveSegs(["G:", "내 드라이브", "영업", "고객정보"]), m.driveSegs(["My Drive", "고객정보"]),
              m.driveSegs(["영업", "고객정보"]), m.driveSegs(["G:", "고객정보"])];
    });
    await c.close();
    return r;
  })();
  ok("경로 앞머리(G: · 내 드라이브 · My Drive)를 뗀다", JSON.stringify(segs) ===
     JSON.stringify([["영업", "고객정보"], ["고객정보"], ["영업", "고객정보"], ["고객정보"]]), JSON.stringify(segs));
}

if (mine("32")) {
  console.log("\n[32] v1.37 — 폰에서 멘트 · 명함 보내기(PC 멘트복사와 같은 글 · 같은 명함) · 홈 화면 바로가기");
  const { createHash } = await import("node:crypto");
  const key = (n) => createHash("sha1").update(String(n).trim(), "utf8").digest("hex").slice(0, 16);
  // 진짜 PNG(1×1) — 공유 파일의 크기 · 형식을 본다
  const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==", "base64");
  const greet = [{ name: "에이원오토", after: "상담후 인사 — 에이원오토", miss: "부재중 인사 — 에이원오토", at: "2026-11-02T00:00:00Z" },
                 { name: "우리금융", after: "상담후 인사 — 우리금융", miss: "부재중 인사 — 우리금융" },
                 { name: "지운채널", after: "x", miss: "y", at: "2026-10-01T00:00:00Z" }];
  const app = {
    "planner_sync.json": { id: "PCS32", mod: "2026-11-10T01:00:00.000Z", body: { updatedAt: "2026-11-10T01:00:00Z",
      files: { "greetings.json": JSON.stringify(greet), "deleted.json": JSON.stringify({ "greetings.json": { "지운채널": "2026-10-05T00:00:00Z" } }) },
      times: {} } },
  };
  const cardName = `bizcard_${key("에이원오토")}.png`;
  let media = 0, listed = 0;
  const c32 = await browser.newContext({ viewport: { width: 400, height: 860 }, timezoneId: "Asia/Seoul" });
  await c32.addInitScript(() => {
    sessionStorage.setItem("planner.tok", JSON.stringify({
      token: "test-token-ascii-only", expiresAt: Date.now() + 3600e3, email: "me@example.com" }));
    // 폰 공유 창 · 클립보드 흉내 — 무엇을 넘겼는지 적는다
    window.__shared = []; window.__copied = []; window.__shareErr = "";
    const share = async (d) => {
      const files = (d.files || []).map((f) => ({ name: f.name, type: f.type, size: f.size }));
      window.__shared.push({ text: d.text || "", files });
      if (window.__shareErr) { const e = new Error("x"); e.name = window.__shareErr; throw e; }
    };
    Object.defineProperty(navigator, "share", { value: share, configurable: true });
    Object.defineProperty(navigator, "canShare", { value: (d) => !!(d && d.files && d.files.length), configurable: true });
    Object.defineProperty(navigator, "clipboard", { value: {
      writeText: async (t) => { window.__copied.push(t); },
      write: async (items) => { window.__copied.push("[그림]"); },
    }, configurable: true });
  });
  await c32.route("**/accounts.google.com/**", (r) => r.abort());
  await c32.route("**/www.googleapis.com/drive/v3/**", (r) => {
    const u = decodeURIComponent(r.request().url());
    if (u.includes("spaces=appDataFolder") && u.includes("name contains 'bizcard_'")) {
      listed++;
      return r.fulfill({ json: { files: [{ id: "BC1", name: cardName, md5Checksum: "md5-1", modifiedTime: "2026-11-10T00:00:00Z" },
                                         { id: "BC9", name: "bizcard_ffffffffffffffff.png", md5Checksum: "z" }] } });
    }
    if (u.includes("spaces=appDataFolder")) {
      const name = (u.match(/name='([^']+)'/) || [])[1];
      const f = app[name];
      return r.fulfill({ json: { files: f ? [{ id: f.id, name, modifiedTime: f.mod }] : [] } });
    }
    if (u.includes("files/BC1?alt=media")) { media++; return r.fulfill({ body: PNG, contentType: "image/png" }); }
    const m = u.match(/files\/([A-Za-z0-9_]+)\?alt=media/);
    const f = m && Object.values(app).find((x) => x.id === m[1]);
    if (f) return r.fulfill({ body: JSON.stringify(f.body), contentType: "application/json" });
    return r.fulfill({ json: { files: [] } });
  });
  const p32 = await page(c32);
  await p32.goto(s2.url + "#/agenda", { waitUntil: "networkidle" });
  await p32.waitForTimeout(600);
  ok("홈 위쪽에 [멘트·명함]", (await p32.locator("#agment").count()) === 1
     && (await p32.locator("#agment").getAttribute("href")) === "#/ment");
  await p32.click("#agment");
  await p32.waitForTimeout(1200);
  const names = (await p32.locator(".mentrow .mentname").allTextContents()).map((x) => x.trim());
  ok("PC 멘트복사의 채널 그대로(지운 채널은 빠진다)", JSON.stringify(names) === JSON.stringify(["에이원오토", "우리금융"]), names.join(","));
  const btns = await p32.locator(".mentrow").first().locator("button").allTextContents();
  ok("채널마다 [상담후] [부재중] [명함]", JSON.stringify(btns.map((x) => x.trim())) === JSON.stringify(["상담후", "부재중", "명함"]));
  const cardBtn = (i) => p32.locator(".mentrow").nth(i).locator('button[data-act="card"]');
  ok("명함을 올린 채널만 [명함] 켜짐(PC 와 같다)", await cardBtn(0).isEnabled() && !(await cardBtn(1).isEnabled()));
  ok("명함은 열 때 미리 받아 둔다(누르면 바로)", media === 1, `받기 ${media}번`);
  await p32.locator(".mentrow").nth(0).locator('button[data-act="after"]').click();
  await p32.waitForTimeout(300);
  let sh = await p32.evaluate(() => ({ shared: window.__shared, copied: window.__copied }));
  ok("[상담후] → 공유 창에 그 글 · 클립보드에도", sh.shared.length === 1 && sh.shared[0].text === "상담후 인사 — 에이원오토"
     && sh.copied.includes("상담후 인사 — 에이원오토"), JSON.stringify(sh).slice(0, 200));
  await cardBtn(0).click();
  await p32.waitForTimeout(300);
  sh = await p32.evaluate(() => window.__shared);
  const last = sh[sh.length - 1];
  ok("[명함] → 그림 파일로 공유('명함_에이원오토.png' · PNG)", last.files.length === 1 && last.files[0].name === "명함_에이원오토.png"
     && last.files[0].type === "image/png" && last.files[0].size === PNG.length, JSON.stringify(last));
  await p32.evaluate(() => { window.__shareErr = "AbortError"; });
  await p32.locator(".mentrow").nth(1).locator('button[data-act="miss"]').click();
  await p32.waitForTimeout(300);
  ok("공유 창을 그냥 닫으면 아무 말 없다(클립보드엔 있다)", !(await p32.locator("#toast").isVisible())
     && (await p32.evaluate(() => window.__copied)).includes("부재중 인사 — 우리금융"));
  await p32.evaluate(() => { window.__shareErr = ""; delete Navigator.prototype.share; Object.defineProperty(navigator, "share", { value: undefined, configurable: true }); });
  await p32.locator(".mentrow").nth(1).locator('button[data-act="after"]').click();
  await p32.waitForTimeout(300);
  const t32 = await p32.locator("#toast").innerText().catch(() => "");
  ok("공유 창이 없는 기기 → 복사하고 알린다", t32.includes("복사했어요"), t32);
  await p32.goto(s2.url + "#/agenda");
  await p32.waitForTimeout(400);
  await p32.goto(s2.url + "#/ment");
  await p32.waitForTimeout(1200);
  ok("다시 열면 — 바뀌지 않은 명함은 다시 받지 않는다", media === 1 && listed >= 2, `받기 ${media}번 · 목록 ${listed}번`);
  delete app["planner_sync.json"];
  await p32.evaluate(async () => (await import("./js/ui/ment.js")).load());
  await p32.waitForTimeout(800);
  const dn = (await p32.locator(".mentrow .mentname").allTextContents()).map((x) => x.trim());
  ok("PC 에서 고친 적 없으면 PC 기본 문구의 채널", dn.length === 6 && dn[0] === "에이원오토" && dn.includes("KB캐피탈"), dn.join(","));
  await c32.close();

  // ---- H5 홈 화면 바로가기(안드로이드: 앱 아이콘을 길게 누르면)
  const man = JSON.parse(readFileSync(join(WEB, "manifest.webmanifest"), "utf-8"));
  const sc = man.shortcuts || [];
  ok("바로가기 넷 — 멘트 보내기 · 고객 찾기 · 자료 찾기 · 수당 계산",
     JSON.stringify(sc.map((x) => [x.name, x.url])) === JSON.stringify([["멘트 보내기", "./#/ment"], ["고객 찾기", "./#/customers"],
                                                                     ["자료 찾기", "./#/kb"], ["수당 계산", "./#/calc"]]));
  const dims = sc.map((x) => {
    const f = join(WEB, x.icons[0].src.replace(/^\.\//, ""));
    if (!existsSync(f)) return "없음";
    const b = readFileSync(f);
    return `${b.readUInt32BE(16)}x${b.readUInt32BE(20)}`;
  });
  ok("바로가기마다 96×96 아이콘", dims.every((d) => d === "96x96") && sc.every((x) => x.icons[0].sizes === "96x96"), dims.join(","));
  const pS = await page(await browser.newContext());
  const hits = [];
  for (const x of sc) {
    await pS.goto(s2.url + x.url.slice(1), { waitUntil: "domcontentloaded" });
    await pS.waitForTimeout(500);
    hits.push(await pS.evaluate(() => location.hash));
  }
  ok("바로가기 주소가 그 화면으로 열린다", JSON.stringify(hits) === JSON.stringify(["#/ment", "#/customers", "#/kb", "#/calc"]), hits.join(","));
}

if (mine("33")) {
  console.log("\n[33] v1.40 — 지점장이 사용을 제한한 계정: 화면 전체 잠금 · 예전 팝업 로그인으로 비켜 가지 못함");
  const c33 = await browser.newContext({ viewport: { width: 412, height: 900 } });
  const gis = [], outs = [];
  await c33.route("**/api/auth/token", (r) => r.fulfill({ status: 403, json: { error: "blocked", email: "bad@example.com" } }));
  await c33.route("**/api/auth/logout", (r) => { outs.push(1); return r.fulfill({ json: { ok: true } }); });
  await c33.route("**/accounts.google.com/**", (r) => { gis.push(r.request().url()); return r.abort(); });
  const p33 = await page(c33);
  await p33.goto(s2.url + "#/agenda");
  await p33.waitForSelector("#blockedwrap", { timeout: 6000 }).catch(() => {});
  const txt = (await p33.locator("#blockedwrap").textContent().catch(() => "")) || "";
  ok("토큰 403 blocked → 화면 전체를 덮는 '사용이 제한된 계정' · 그 이메일", txt.includes("사용이 제한된 계정")
     && txt.includes("bad@example.com") && txt.includes("지점장에게 문의"), txt.slice(0, 80));
  ok("예전 방식(구글 팝업 로그인)으로 넘어가지 않는다", gis.length === 0, gis.join(" "));
  ok("[다른 계정으로 로그인] · [로그아웃] 만", await p33.locator("#blockedswitch").isVisible()
     && await p33.locator("#blockedout").isVisible());
  await p33.locator("#blockedout").click();
  await p33.waitForTimeout(500);
  ok("[로그아웃] → 로그인 서버에 로그아웃", outs.length >= 1);
  await c33.close();

  // 받아 둔 토큰(1시간)으로 쓰는 중에 제한됐다 — 켤 때 · 30분마다 묻는다(?me=1)
  const c34 = await browser.newContext({ viewport: { width: 412, height: 900 } });
  await c34.route("**/api/auth/token", (r) => r.fulfill({ json: { access_token: "srv-ok", expires_in: 3600,
                                                                  email: "late@example.com", missing: [] } }));
  const asked = [];
  await c34.route("**/api/members**", (r) => {
    asked.push(r.request().headers().authorization || "");
    return r.fulfill({ json: { email: "late@example.com", owner: false, admin: false, blocked: true } });
  });
  const p34 = await page(c34);
  await p34.goto(s2.url + "#/agenda");
  await p34.waitForSelector("#blockedwrap", { timeout: 6000 }).catch(() => {});
  ok("토큰은 받았어도 내 상태가 blocked 면 잠금(토큰을 들고 묻는다)", await p34.locator("#blockedwrap").isVisible()
     && asked.some((a) => a === "Bearer srv-ok"), asked.join(","));
  const left = await p34.evaluate(() => sessionStorage.getItem("planner.tok"));
  ok("잠그면 받아 둔 토큰도 버린다", !left, String(left).slice(0, 40));
  await c34.close();
}

if (mine("34")) {
  console.log("\n[34] v1.70.0 — 직원 정산(보고 고치기 · 자동 저장) · 권한 준 계정만 홈에 [직원 정산]");
  const today = new Date().toISOString();
  const emp = (id, name, rank, role = "staff") => ({ id, name, rank, role, rate: 0.5, desk_fee: 0, active: true });
  const it = (product, fee, customer, deduction = 0) => ({ db_route: "기존거래처", finance: "IM캐피탈", product, customer,
    car_model: "그랜저", car_price: 63890000, fee, supplies: 0, payback: 0, deduction });
  const mine = { employee: emp("e1", "박진호", "차장"), items: [it("리스", 1605053, "지종혁", -50000), it("할부", 134400, "심규철", -50000)],
                 settlement: { status: "draft", rate: 0.5, desk_fee: 0, promo_level: "과장_9대이상", promo_amount: 0,
                               card_payment: "미결제", memo: "미 정산 1대", updated_at: today } };
  const other = { employee: emp("e2", "김대엽", "과장"), items: [],
                  settlement: { status: "submitted", rate: 0.5, desk_fee: 0, promo_amount: 0, card_payment: "1개월",
                                updated_at: "2026-01-02T00:00:00Z" } };
  async function ctxFor(role) {
    const c = await browser.newContext({ viewport: { width: 1280, height: 900 }, timezoneId: "Asia/Seoul" });
    await c.addInitScript(() => sessionStorage.setItem("planner.tok", JSON.stringify({
      token: "test-token-ascii-only", expiresAt: Date.now() + 3600e3, email: "me@example.com" })));
    await c.route("**/accounts.google.com/**", (r) => r.abort());
    const log = [];
    // 서버 흉내 — 진짜처럼 보낸 부분만 바꾸고(안 온 부분은 그대로) 저장할 때마다 updated_at 을 새로 찍는다(v1.79.0)
    const db = { e1: structuredClone(mine), e2: structuredClone(other), n: 0 };
    await c.route("**/functions/v1/settle", (r) => {
      log.push(["login", r.request().headers()["x-google-token"]]);
      if (role === "none") return r.fulfill({ status: 403, json: { error: "no_access" } });
      return r.fulfill({ json: { token: "ST", employee: role === "admin" ? emp("a1", "관리자", "관리자", "admin")
                                                                             : mine.employee } });
    });
    await c.route("**/rest/v1/rpc/**", (r) => {
      const fn = r.request().url().split("/rpc/")[1];
      const body = JSON.parse(r.request().postData() || "{}");
      log.push([fn, body.p_token, body.p_employee_id || "", body.p_month || ""]);
      if (fn === "st_admin_month") return r.fulfill({ json: [db.e1, db.e2] });
      if (fn === "st_get_settlement") return r.fulfill({ json: body.p_employee_id === "e2" ? db.e2 : db.e1 });
      if (fn === "st_save_settlement") {
        const d = body.p_data;
        log.at(-1).push(d);
        const base = body.p_employee_id === "e2" ? db.e2 : db.e1;
        if ("items" in d) base.items = d.items;
        for (const k of ["promo_level", "promo_amount", "card_payment", "memo", "rate", "desk_fee", "status"]) {
          if (k in d) base.settlement[k] = d[k];
        }
        base.settlement.updated_at = new Date(Date.now() + ++db.n).toISOString();
        return r.fulfill({ json: base });
      }
      return r.fulfill({ status: 400, json: { message: "nope" } });
    });
    return [c, log];
  }
  // 권한 없는 계정 — 홈에 칩이 없다
  const [cN, logN] = await ctxFor("none");
  const pN = await page(cN);
  await pN.goto(s2.url + "#/agenda");
  for (let i = 0; i < 50 && !logN.length; i++) await pN.waitForTimeout(100);
  await pN.waitForTimeout(300);
  ok("권한 없는 계정 — 홈에 [직원 정산] 없음", !(await pN.locator("#agsettle").isVisible()) && logN.some((x) => x[0] === "login"),
     JSON.stringify(logN));
  await cN.close();

  // 직원 — 내 정산서
  const [cS, logS] = await ctxFor("staff");
  const pS = await page(cS);
  await pS.goto(s2.url + "#/agenda");
  await pS.waitForSelector("#agsettle:not([hidden])", { timeout: 6000 }).catch(() => {});
  ok("권한 준 계정 — 홈에 [직원 정산]", await pS.locator("#agsettle").isVisible());
  ok("구글 토큰으로 정산 로그인", logS.some((x) => x[0] === "login" && x[1] === "test-token-ascii-only"));
  await pS.locator("#agsettle").click();
  await pS.waitForSelector(".stl table", { timeout: 6000 }).catch(() => {});
  const txt = await pS.locator("#settlebox").innerText();
  const vals = await pS.evaluate(() => [...document.querySelectorAll(".stl input, .stl textarea")].map((x) => x.value));
  ok("내 정산서 — 줄 · 최종 · 메모(입력칸에)", vals.includes("지종혁") && vals.includes("1,605,053")
     && vals.includes("미 정산 1대") && txt.includes("박진호 차장") && txt.includes("791,026"), txt.slice(0, 160));
  ok("내 것만 묻는다(직원 id · 이번 달)", logS.some((x) => x[0] === "st_get_settlement" && x[1] === "ST" && x[2] === "e1"));
  ok("프로모션 · 카판 줄은 한 번씩 · 드롭다운도 한 번씩", (txt.match(/프로모션 \(50% 지급\)/g) || []).length === 1
     && (txt.match(/카판결제 여부/g) || []).length === 1 && await pS.locator(".stl select[data-f=promo_level]").count() === 1
     && await pS.locator(".stl select[data-f=card_payment]").count() === 1);
  const al = await pS.evaluate(() => {
    const tds = [...document.querySelectorAll(".stl tbody tr:first-child td")];
    return tds.map((t) => getComputedStyle(t.querySelector("input") || t).textAlign);
  });
  ok("글자는 가운데 · 숫자는 오른쪽", al[4] === "center" && al[5] === "center" && al[7] === "right" && al[13] === "right", al.join(","));
  ok("[저장] 단추 있음(v1.79.0 · 예전 [제출하기] 자리) · 확정 · 제출하기 단추 없음",
     !(await pS.locator(".stl button", { hasText: /확정|제출/ }).count())
     && await pS.locator(".stl button[data-k=save]").count() === 1
     && (await pS.locator(".stl button[data-k=save]").innerText()).trim() === "저장"
     && !(await pS.locator(".stl button[data-k=submit]").count()));
  ok("작성 중 안내 — 다 쓰면 [저장]", (await pS.locator(".stl .stl-notice").innerText()).includes("[저장]"));
  ok("직원은 지급률 · 책상비를 못 고친다", await pS.locator(".stl select[data-f=rate]").isDisabled()
     && await pS.locator(".stl input[data-f=desk]").isDisabled());
  // 고치면 잠깐 뒤 자동 저장
  const cust = pS.locator('.stl input[data-r="1"][data-f="customer"]');
  await cust.fill("심규철2");
  await pS.locator('.stl input[data-r="1"][data-f="fee"]').fill("200000");
  ok("고치자마자 다시 계산", (await pS.locator('[data-c="t-fee"]').innerText()) === "1,805,053");
  for (let i = 0; i < 40 && !logS.some((x) => x[0] === "st_save_settlement"); i++) await pS.waitForTimeout(100);
  const sv = logS.filter((x) => x[0] === "st_save_settlement");
  ok("잠깐 뒤 한 번 자동 저장 · 고친 값", sv.length === 1 && sv[0][2] === "e1" && sv[0][4].items[1].customer === "심규철2"
     && sv[0][4].items[1].fee === 200000 && !("rate" in sv[0][4]), JSON.stringify(sv.map((x) => x[4] && x[4].items.length)));
  ok("고친 부분(줄)만 보낸다 — 메모 · 프로모션 · 상태는 서버 것 그대로(v1.79.0)",
     sv.length === 1 && JSON.stringify(Object.keys(sv[0][4])) === '["items"]', sv.length && JSON.stringify(Object.keys(sv[0][4])));
  await pS.waitForTimeout(200);
  ok("자동 저장됐다는 글", (await pS.locator('[data-c="state"]').innerText()).includes("자동 저장됨"));
  // 행 지우기 · 되돌리기
  await pS.locator('.stl input[data-r="0"][data-f="car_model"]').click();
  await pS.locator(".stl button[data-k=del]").click();
  const firstAfterDel = await pS.locator('.stl input[data-r="0"][data-f="customer"]').inputValue();
  await pS.locator(".stl button[data-k=undo]").click();
  const firstAfterUndo = await pS.locator('.stl input[data-r="0"][data-f="customer"]').inputValue();
  ok("고른 행 삭제 → 되돌리기로 제자리", firstAfterDel === "심규철2" && firstAfterUndo === "지종혁", firstAfterDel + "/" + firstAfterUndo);
  for (let i = 0; i < 30 && logS.filter((x) => x[0] === "st_save_settlement").length < 2; i++) await pS.waitForTimeout(100);
  const nAdd = logS.filter((x) => x[0] === "st_save_settlement").length;
  await pS.locator(".stl button[data-k=add1]").click();
  ok("+ 행 추가", await pS.locator(".stl tr[data-r]").count() === 6);
  await pS.waitForTimeout(1600);
  ok("빈 줄만 늘린 것은 저장하지 않는다(v1.79.0)", logS.filter((x) => x[0] === "st_save_settlement").length === nAdd);
  // 다른 달로 넘어가면 고친 것을 먼저 보낸다
  await pS.locator('.stl input[data-r="0"][data-f="car_model"]').fill("모델 Y");
  const nSave = logS.filter((x) => x[0] === "st_save_settlement").length;
  await pS.locator(".stl button[data-k=prev]").click();
  await pS.waitForTimeout(500);
  const sv2 = logS.filter((x) => x[0] === "st_save_settlement");
  ok("다른 달로 넘어가면 먼저 저장(이번 달로)", sv2.length === nSave + 1 && sv2.at(-1)[4].items[0].car_model === "모델 Y"
     && sv2.at(-1)[3] !== "" && logS.findIndex((x) => x === sv2.at(-1)) < logS.length - 1);
  const prevM = (() => { const d = new Date(); d.setDate(1); d.setMonth(d.getMonth() - 1);
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`; })();
  ok("◀ 이전 달", logS.some((x) => x[0] === "st_get_settlement" && x[3] === prevM));
  // 화면을 닫아도(숨겨도) 고친 것은 끝까지 보낸다
  await pS.waitForSelector('.stl input[data-r="0"][data-f="memo"], .stl textarea[data-f=memo]');
  await pS.locator(".stl textarea[data-f=memo]").fill("닫기 전 메모");
  const nClose = logS.filter((x) => x[0] === "st_save_settlement").length;
  await pS.evaluate(() => dispatchEvent(new Event("pagehide")));
  for (let i = 0; i < 20 && logS.filter((x) => x[0] === "st_save_settlement").length === nClose; i++) await pS.waitForTimeout(100);
  ok("화면을 닫으면 바로 저장", logS.filter((x) => x[0] === "st_save_settlement").at(-1)[4].memo === "닫기 전 메모");
  // [저장] — 묻지 않고 바로 저장 + 저장완료(v1.79.0)
  const asked = [];
  pS.on("dialog", (d) => { asked.push(d.message()); d.accept(); });
  await pS.waitForTimeout(300);
  await pS.locator(".stl button[data-k=save]").click();
  for (let i = 0; i < 20 && !logS.some((x) => x[0] === "st_save_settlement" && x[4].status === "submitted"); i++) await pS.waitForTimeout(100);
  const sub = logS.filter((x) => x[0] === "st_save_settlement" && x[4].status === "submitted");
  ok("[저장] → 묻지 않고 바로 submitted(저장완료) · 상태만 보낸다", sub.length === 1 && !asked.length
     && JSON.stringify(sub[0][4]) === '{"status":"submitted"}', JSON.stringify([asked, sub.map((x) => x[4])]));
  await pS.waitForTimeout(300);
  ok("저장했다는 글 · 저장완료 표시 · 안내", (await pS.locator('[data-c="state"]').innerText()).includes("관리자 화면에 바로")
     && (await pS.locator('.stl [data-c="badge"]').innerText()).trim() === "저장완료"
     && (await pS.locator(".stl .stl-notice").innerText()).includes("저장한 정산서"),
     await pS.locator('[data-c="state"]').innerText());
  ok("[저장] 은 제출한 뒤에도 그대로 · 화면의 값도 그대로", await pS.locator(".stl button[data-k=save]").count() === 1
     && (await pS.locator(".stl textarea[data-f=memo]").inputValue()) === "닫기 전 메모");
  await cS.close();

  // 관리자 — 정산 현황 · 직원 정산서
  const [cA, logA] = await ctxFor("admin");
  const pA = await page(cA);
  await pA.goto(s2.url + "#/settle");
  await pA.waitForSelector(".stl tr[data-eid]", { timeout: 6000 }).catch(() => {});
  ok("관리자 — 정산 현황(직원별)", await pA.locator(".stl tr[data-eid]").count() === 2);
  const yellow = await pA.evaluate(() => [...document.querySelectorAll(".stl tr[data-eid]")].map((tr) =>
    tr.lastElementChild.classList.contains("today")));
  ok("오늘 고친 줄만 '최근 수정' 노랑", JSON.stringify(yellow) === "[true,false]", JSON.stringify(yellow));
  await pA.locator(".stl tr[data-eid=e2]").click();
  await pA.waitForTimeout(400);
  const t2 = await pA.locator("#settlebox").innerText();
  ok("직원 줄을 누르면 그 사람 정산서", t2.includes("김대엽 과장") && t2.includes("-66,000"), t2.slice(0, 120));
  ok("관리자 — 지급률(40% · 50%) · 책상비를 고칠 수 있다", !(await pA.locator(".stl select[data-f=rate]").isDisabled())
     && JSON.stringify(await pA.locator(".stl select[data-f=rate] option").allInnerTexts()) === '["40%","50%"]');
  await pA.locator(".stl select[data-f=rate]").selectOption("0.4");
  for (let i = 0; i < 30 && !logA.some((x) => x[0] === "st_save_settlement"); i++) await pA.waitForTimeout(100);
  const sa = logA.find((x) => x[0] === "st_save_settlement");
  ok("관리자 — 그 직원 정산서로 저장 · 고친 지급률만 보낸다(직원이 그새 고친 줄을 덮어쓰지 않게 · v1.79.0)",
     sa && sa[2] === "e2" && JSON.stringify(sa[4]) === '{"rate":0.4}', sa && JSON.stringify(sa[4]));
  await pA.waitForTimeout(300);
  const nA = logA.filter((x) => x[0] === "st_save_settlement").length;
  await pA.locator(".stl button[data-k=save]").click();
  await pA.waitForTimeout(400);
  ok("관리자가 다른 직원 것에서 [저장] — 고친 것이 없으면 보내지 않는다(최근 수정이 바뀌지 않게)",
     logA.filter((x) => x[0] === "st_save_settlement").length === nA
     && (await pA.locator('[data-c="state"]').innerText()).includes("바뀐 것이 없습니다"),
     await pA.locator('[data-c="state"]').innerText());
  ok("부른 함수는 보기 · 정산서 저장만", logA.every((x) => ["login", "st_admin_month", "st_get_settlement",
                                                        "st_save_settlement"].includes(x[0])));
  await cA.close();
}

if (mine("35")) {
  console.log("\n[35] v1.79.0 — 직원 정산 [저장] · 자동 새로고침 · 고친 부분만 보내기(직원 · 관리자 두 화면이 한 서버를 본다)");
  const c = await browser.newContext({ viewport: { width: 1500, height: 1000 }, timezoneId: "Asia/Seoul" });
  await c.route("**/accounts.google.com/**", (r) => r.abort());
  const p = await page(c);
  await p.goto(s2.url + "#/agenda");
  const month = await p.evaluate(async () => {
    const m = await import("./js/settle.js");
    // 서버 흉내 — 진짜 st_save_settlement 처럼 보낸 부분만 바꾸고 저장할 때마다 updated_at 을 새로 찍는다
    const emp = (id, name, rank, role = "staff") => ({ id, name, rank, role, rate: 0.5, desk_fee: 400000, active: true, team: 1 });
    const db = { n: 0, down: false, saved: [], gets: 0, months: 0,
                 emps: { a1: emp("a1", "박팀장", "차장", "admin"), e1: emp("e1", "홍길동", "주임"), e2: emp("e2", "김민수", "과장") },
                 sheets: {} };
    const copy = (x) => JSON.parse(JSON.stringify(x));
    const bundle = (eid, mo) => {
      const sh = db.sheets[eid + mo];
      return copy({ employee: db.emps[eid], settlement: sh ? sh.s : null, items: sh ? sh.items : [] });
    };
    const fail = () => { if (db.down) throw new m.SettleError("net"); };
    const write = (admin, eid, mo, d) => {
      const e = db.emps[eid];
      const sh = db.sheets[eid + mo] || (db.sheets[eid + mo] = { items: [], s: { status: "draft", rate: e.rate,
        desk_fee: e.desk_fee, promo_level: "미달성", promo_amount: 0, card_payment: "미결제", memo: "" } });
      for (const k of ["promo_level", "promo_amount", "card_payment", "memo", ...(admin ? ["rate", "desk_fee"] : [])]) {
        if (k in d) sh.s[k] = d[k];
      }
      if (d.status) sh.s.status = d.status;
      if ("items" in d) sh.items = copy(d.items);
      sh.s.updated_at = new Date(Date.UTC(2026, 11, 30, 5, 0, ++db.n)).toISOString();
      return bundle(eid, mo);
    };
    const api = (id) => ({
      me: db.emps[id], isAdmin: db.emps[id].role === "admin",
      login: async () => db.emps[id], reset() {}, check: async () => true,
      get: async (eid, mo) => { db.gets++; fail(); return bundle(eid || id, mo); },
      adminMonth: async (mo) => { db.months++; fail(); return ["a1", "e1", "e2"].map((x) => bundle(x, mo)); },
      save: async (eid, mo, d) => { db.saved.push([id, eid, copy(d)]); fail(); return write(db.emps[id].role === "admin", eid || id, mo, d); },
    });
    // 앱 화면 위에 검사용 상자를 덮는다(앱은 밑에서 그대로 돈다)
    const box = document.createElement("div");
    box.style.cssText = "position:absolute;left:0;top:0;z-index:99999;width:1450px;min-height:100vh;background:#fff;color:#111";
    box.innerHTML = '<button id="away">밖</button><div id="vs" style="width:1400px"></div><hr><div id="va" style="width:1400px"></div>';
    document.body.appendChild(box);
    const opt = { autosaveMs: 80, pollMs: 150 };
    window.T = { m, db, write, staff: m.mount(document.getElementById("vs"), { api: api("e1"), ...opt }),
                 boss: m.mount(document.getElementById("va"), { api: api("a1"), ...opt }) };
    window.confirmed = [];
    window.confirm = (t) => { window.confirmed.push(t); return true; };
    return m.thisMonth();
  });
  const wait = async (fn, arg, ms = 4000) => p.waitForFunction(fn, arg, { timeout: ms }).then(() => true, () => false);
  const saved = () => p.evaluate(() => window.T.db.saved);
  const sheet = (eid) => p.evaluate(([e, mo]) => window.T.db.sheets[e + mo], [eid, month]);
  const away = () => p.locator("#away").click();
  await p.waitForSelector("#vs table");
  await p.waitForSelector("#va tr[data-eid]");
  const sumRow = (eid) => p.locator(`#va tr[data-eid=${eid}]`).innerText();
  ok("직원 — [저장] 단추 · 관리자 — 정산 현황(세 사람 모두 미작성)", (await p.locator("#vs button[data-k=save]").innerText()).trim() === "저장"
     && await p.locator("#va tr[data-eid]").count() === 3 && (await sumRow("e1")).includes("미작성"), await sumRow("e1"));
  ok("미작성일 때는 안내 없음", await p.locator("#vs .stl-notice").count() === 0);

  // 직원이 쓰면(자동 저장) 관리자 현황에 저절로 넘어온다 — 작성중이어도
  await p.locator('#vs input[data-r="0"][data-f="customer"]').fill("가나상사");
  await p.locator('#vs input[data-r="0"][data-f="fee"]').fill("1000000");
  await wait(() => window.T.db.saved.length >= 1);
  let sv = await saved();
  ok("자동 저장 — 고친 줄 + 작성중만 보낸다", sv.length === 1 && JSON.stringify(Object.keys(sv[0][2])) === '["items","status"]'
     && sv[0][2].status === "draft" && sv[0][2].items[0].customer === "가나상사", JSON.stringify(sv.map((x) => Object.keys(x[2]))));
  ok("관리자 현황 — 누르지 않아도 '작성중' · 금액이 넘어온다(자동 새로고침)",
     await wait((t) => { const r = document.querySelector("#va tr[data-eid=e1]"); return r && r.innerText.includes("작성중") && r.innerText.includes("1,000,000"); }),
     await sumRow("e1"));
  ok("방금 바뀐 사람을 알린다 · 자동 새로고침 시각", (await p.locator("#va .stl-news").innerText()).includes("방금 바뀜 — 홍길동 주임")
     && /자동 새로고침 · \d\d:\d\d:\d\d/.test(await p.locator('#va [data-c="live"]').innerText()),
     await p.locator('#va [data-c="live"]').innerText());

  // [저장] — 묻지 않고 바로 · 저장완료 · 관리자에게 바로
  await p.locator("#vs button[data-k=save]").click();
  await wait(() => window.T.db.saved.some((x) => x[2].status === "submitted"));
  sv = await saved();
  ok("[저장] — 묻지 않고 바로 · 상태(저장완료)만 보낸다", JSON.stringify(sv.at(-1)[2]) === '{"status":"submitted"}'
     && (await p.evaluate(() => window.confirmed.length)) === 0, JSON.stringify(sv.at(-1)[2]));
  ok("저장했다는 글 · 저장완료 · 안내 · [저장] 은 그대로",
     await wait(() => document.querySelector('#vs [data-c="state"]').innerText.includes("관리자 화면에 바로"))
     && (await p.locator('#vs [data-c="badge"]').innerText()).trim() === "저장완료"
     && (await p.locator("#vs .stl-notice").innerText()).includes("저장한 정산서")
     && await p.locator("#vs button[data-k=save]").count() === 1, await p.locator('#vs [data-c="state"]').innerText());
  ok("저장한 뒤에도 쓴 값은 그대로", (await p.locator('#vs input[data-r="0"][data-f="customer"]').inputValue()) === "가나상사"
     && (await p.locator('#vs input[data-r="0"][data-f="fee"]').inputValue()) === "1,000,000");
  ok("관리자 현황 — 바로 '저장완료' 로", await wait(() => document.querySelector("#va tr[data-eid=e1]").innerText.includes("저장완료")),
     await sumRow("e1"));
  const t1 = (await sheet("e1")).s.updated_at;
  await p.locator("#vs button[data-k=save]").click();
  ok("바뀐 것 없이 또 눌러도 저장 — 최근 수정이 지금으로", await wait(([e, t]) => window.T.db.sheets[e].s.updated_at > t, ["e1" + month, t1]));

  // 바뀐 것이 없으면 다시 그리지 않는다
  await wait(([k]) => window.T.boss.state.data.find((b) => b.employee.id === "e1").settlement.updated_at
                      === window.T.db.sheets[k].s.updated_at, ["e1" + month]);
  await p.evaluate(() => { document.querySelector("#va tr[data-eid=e2]").dataset.keep = "1"; });
  const m0 = await p.evaluate(() => window.T.db.months);
  await wait((n) => window.T.db.months >= n + 3, m0);
  ok("바뀐 것이 없으면 묻기만 하고 다시 그리지 않는다", await p.evaluate(() => document.querySelector("#va tr[data-eid=e2]").dataset.keep === "1"));

  // 관리자가 그 직원 정산서를 연다 — 직원이 그새 고친 것을 받아 오고, 옛 화면이 덮어쓰지 않는다
  await p.locator("#va tr[data-eid=e1]").click();
  await p.waitForSelector('#va input[data-r="0"][data-f="customer"]');
  await p.locator('#vs input[data-r="1"][data-f="customer"]').fill("다라");
  await wait(() => window.T.db.saved.some((x) => x[2].items && x[2].items.length === 2));
  await away();
  ok("관리자 화면 — 직원이 그새 쓴 줄을 받아 온다(자동 새로고침)",
     await wait(() => { const x = document.querySelector('#va input[data-r="1"][data-f="customer"]'); return x && x.value === "다라"; }),
     await p.locator('#va input[data-r="1"][data-f="customer"]').inputValue());
  ok("받아 왔다는 글", (await p.locator('#va [data-c="state"]').innerText()).includes("다른 곳에서 고친 내용을 불러왔습니다"));
  await p.locator('#vs input[data-r="2"][data-f="customer"]').fill("마바");      // 직원이 또 쓴다(관리자 화면은 아직 옛 줄)
  await wait(() => window.T.db.saved.some((x) => x[2].items && x[2].items.length === 3));
  await p.evaluate(() => { const s = document.querySelector("#va select[data-f=rate]"); s.focus(); s.value = "0.4";
                           s.dispatchEvent(new Event("input", { bubbles: true })); });
  await wait(() => window.T.db.saved.some((x) => x[0] === "a1"));
  sv = (await saved()).filter((x) => x[0] === "a1");
  ok("관리자가 지급률만 바꾸면 지급률만 보낸다", sv.length === 1 && sv[0][1] === "e1" && JSON.stringify(sv[0][2]) === '{"rate":0.4}',
     JSON.stringify(sv.map((x) => x[2])));
  const sh1 = await sheet("e1");
  ok("직원이 그새 쓴 줄은 서버에 그대로(옛 화면이 덮어쓰지 않는다) · 지급률도 바뀜",
     sh1.items.length === 3 && sh1.items[2].customer === "마바" && sh1.s.rate === 0.4 && sh1.s.status === "submitted", JSON.stringify(sh1.s));
  await away();
  ok("직원 화면 — 관리자가 바꾼 지급률을 받아 온다", await wait(() => document.querySelector("#vs select[data-f=rate]").value === "0.4")
     && (await p.locator('#vs [data-c="kpi"]').innerText()).includes("40%"));
  ok("관리자 화면 — 직원이 쓴 셋째 줄도 받아 온다",
     await wait(() => { const x = document.querySelector('#va input[data-r="2"][data-f="customer"]'); return x && x.value === "마바"; }));

  // 입력칸을 쓰는 중이면 건드리지 않는다
  await p.locator('#vs input[data-r="3"][data-f="customer"]').focus();
  const g0 = await p.evaluate(() => window.T.db.gets);
  await p.evaluate(([mo]) => window.T.write(true, "e1", mo, { memo: "관리자 메모" }), [month]);
  await p.waitForTimeout(600);
  ok("입력칸을 쓰는 중이면 묻지도 · 바꾸지도 않는다", (await p.locator("#vs textarea[data-f=memo]").inputValue()) === ""
     && await p.evaluate((g) => window.T.db.gets === g, g0)
     && await p.evaluate(() => document.activeElement.dataset.f === "customer"));
  await p.locator('#vs input[data-r="3"][data-f="customer"]').fill("사아");
  await wait(() => window.T.db.saved.some((x) => x[2].items && x[2].items.length === 4));
  sv = await saved();
  ok("내 줄을 보내도 관리자가 고친 메모는 그대로(줄만 보낸다)", JSON.stringify(Object.keys(sv.at(-1)[2])) === '["items"]'
     && (await sheet("e1")).s.memo === "관리자 메모", JSON.stringify(Object.keys(sv.at(-1)[2])));
  await away();
  ok("칸에서 나오면 메모를 받아 온다 · 내가 쓴 줄은 그대로",
     await wait(() => document.querySelector("#vs textarea[data-f=memo]").value === "관리자 메모")
     && (await p.locator('#vs input[data-r="3"][data-f="customer"]').inputValue()) === "사아");

  // 빈 줄만 늘리거나 지운 것은 저장할 것이 아니다
  let n0 = (await saved()).length;
  await p.locator("#vs button[data-k=add5]").click();
  await p.locator('#vs input[data-r="8"][data-f="customer"]').click();
  await p.locator("#vs button[data-k=del]").click();
  await p.locator("#vs button[data-k=undo]").click();
  await p.waitForTimeout(500);
  ok("빈 줄만 늘리고 지운 것은 보내지 않는다", (await saved()).length === n0 && await p.locator("#vs tr[data-r]").count() === 10);
  await p.evaluate(([mo]) => window.T.write(true, "e1", mo, { promo_amount: 70000 }), [month]);
  await away();
  ok("받아 와도 늘려 둔 줄 수는 그대로", await wait(() => document.querySelector("#vs input[data-f=promo_amount]").value === "70,000")
     && await p.locator("#vs tr[data-r]").count() === 10);

  // 관리자 — 다른 직원 것은 상태를 건드리지 않는다 · 내 정산서는 [저장] → 저장완료
  n0 = (await saved()).length;
  await p.locator("#va button[data-k=save]").click();
  await p.waitForTimeout(300);
  ok("관리자가 다른 직원 것에서 [저장] — 바뀐 것이 없으면 보내지 않는다", (await saved()).length === n0
     && (await p.locator('#va [data-c="state"]').innerText()).includes("바뀐 것이 없습니다"));
  await p.locator('#va input[data-r="0"][data-f="car_model"]').fill("쏘렌토");
  await p.locator("#va button[data-k=save]").click();
  await wait((n) => window.T.db.saved.length > n, n0);
  sv = await saved();
  ok("고치고 [저장] — 바로 보내되 상태는 건드리지 않는다", JSON.stringify(Object.keys(sv.at(-1)[2])) === '["items"]'
     && sv.at(-1)[2].items[0].car_model === "쏘렌토" && (await sheet("e1")).s.status === "submitted", JSON.stringify(Object.keys(sv.at(-1)[2])));
  await p.locator("#va select[data-k=emp]").selectOption("a1");
  await p.waitForFunction(() => /박팀장/.test(document.querySelector("#va").innerText) && document.querySelector('#va input[data-r="0"]'));
  await p.locator('#va input[data-r="0"][data-f="customer"]').fill("팀장 고객");
  await p.locator("#va button[data-k=save]").click();
  ok("관리자(팀장) 본인 정산서 — [저장] 하면 저장완료(예전엔 단추가 없어 늘 작성중)",
     await wait(([k]) => window.T.db.sheets[k] && window.T.db.sheets[k].s.status === "submitted", ["a1" + month])
     && (await sheet("a1")).items[0].customer === "팀장 고객");

  // 저장을 못 했을 때 — 다시 보낼 때도 제출 상태로
  await p.evaluate(([mo]) => { window.T.db.sheets["e1" + mo].s.status = "draft"; window.T.db.sheets["e1" + mo].s.updated_at = "2026-12-30T09:00:00.000Z"; }, [month]);
  await away();
  await wait(() => document.querySelector('#vs [data-c="badge"]').innerText.trim() === "작성중");
  await p.evaluate(() => { window.T.db.down = true; });
  await p.locator('#vs input[data-r="0"][data-f="car_model"]').fill("K9");
  await p.locator("#vs button[data-k=save]").click();
  ok("서버에 못 닿으면 알린다 — 잠시 뒤 다시", await wait(() => document.querySelector('#vs [data-c="state"]').innerText.includes("저장하지 못했습니다"))
     && (await p.locator('#vs [data-c="state"]').innerText()).includes("잠시 뒤 다시"), await p.locator('#vs [data-c="state"]').innerText());
  await p.evaluate(() => { window.T.db.down = false; });
  await p.evaluate(() => window.T.staff.flush());
  ok("다시 보낼 때도 고친 줄 + 제출 상태로", await wait(([k]) => window.T.db.sheets[k].s.status === "submitted"
     && window.T.db.sheets[k].items[0].car_model === "K9", ["e1" + month]));

  // 숨기거나 떼면 묻지 않는다
  await p.waitForTimeout(400);
  await p.evaluate(() => { document.querySelector("#va").style.display = "none"; document.querySelector("#vs").style.display = "none"; });
  await p.waitForTimeout(300);
  const q0 = await p.evaluate(() => [window.T.db.gets, window.T.db.months]);
  await p.waitForTimeout(600);
  ok("화면을 숨겨 두면(다른 메뉴) 묻지 않는다", JSON.stringify(await p.evaluate(() => [window.T.db.gets, window.T.db.months])) === JSON.stringify(q0)
     && await p.evaluate(() => window.T.boss.tick() === false));
  await p.evaluate(() => { document.querySelector("#va").style.display = ""; });
  ok("다시 보이면 다시 묻는다", await wait((q) => window.T.db.gets + window.T.db.months > q[0] + q[1], q0));
  await p.evaluate(() => { window.T.boss.detach(); window.T.staff.detach(); });
  await p.waitForTimeout(300);
  const q1 = await p.evaluate(() => [window.T.db.gets, window.T.db.months]);
  await p.waitForTimeout(600);
  ok("떼면(detach) 멈춘다", JSON.stringify(await p.evaluate(() => [window.T.db.gets, window.T.db.months])) === JSON.stringify(q1));
  await c.close();
}

if (mine("38")) {
  console.log("\n[38] v1.84 — 인터넷이 끊기면 한글로(브라우저의 'Failed to fetch' 를 그대로 보이지 않는다)");
  const c = await browser.newContext({ viewport: { width: 390, height: 800 } });
  await c.route("**/accounts.google.com/**", (r) => r.abort());
  const p = await page(c);
  await p.goto(s2.url + "#/agenda");
  await p.waitForFunction(() => window.fetch.readable === true);
  await c.route("**/zz-none", (r) => r.abort());
  const say = () => p.evaluate(() => fetch("/zz-none").then(() => "됨", (e) => `${e.name}|${e.offline}|${e.message}`));
  const a = await say();
  ok("연결 오류 → 한글 안내", a.startsWith("TypeError|true|인터넷 연결이 끊기거나") && !/fetch/i.test(a), a);
  await c.setOffline(true);
  const b = await say();
  ok("인터넷이 아예 없으면 '인터넷에 연결되지 않았습니다'", b === "TypeError|true|인터넷에 연결되지 않았습니다.", b);
  await c.setOffline(false);
  const d = await p.evaluate(() => { const k = new AbortController(); const r = fetch("./js/net.js", { signal: k.signal }); k.abort();
    return r.then(() => "됨", (e) => e.name); });
  ok("스스로 멈춘 것(중단)은 그대로", d === "AbortError", d);
  const e = await p.evaluate(() => fetch("./js/net.js").then((r) => r.ok));
  ok("되는 요청은 그대로", e === true);
  await c.close();
}

if (mine("37")) {
  console.log("\n[37] v1.84 — 직원 정산: 같은 곳을 두 곳에서 고쳤을 때 · 넘어갈 때 저장 실패 · 지운 줄 글");
  const c = await browser.newContext({ viewport: { width: 1500, height: 1000 }, timezoneId: "Asia/Seoul" });
  await c.route("**/accounts.google.com/**", (r) => r.abort());
  const p = await page(c);
  await p.goto(s2.url + "#/agenda");
  const month = await p.evaluate(async () => {
    const m = await import("./js/settle.js");
    const emp = (id, name, rank, role = "staff") => ({ id, name, rank, role, rate: 0.5, desk_fee: 400000, active: true, team: 1 });
    const db = { n: 0, down: false, lost: false, saved: [], sheets: {},
                 emps: { a1: emp("a1", "박팀장", "차장", "admin"), e1: emp("e1", "홍길동", "주임"), e2: emp("e2", "김민수", "과장") } };
    const copy = (x) => JSON.parse(JSON.stringify(x));
    const raw = (eid, mo) => { const sh = db.sheets[eid + mo];
      return copy({ employee: db.emps[eid], settlement: sh ? sh.s : null, items: sh ? sh.items : [] }); };
    const marks = (eid, mo) => { const d = m.shape(raw(eid, mo)); return Object.fromEntries(m.PARTS.map((k) => [k, JSON.stringify(d[k])])); };
    const bundle = (eid, mo) => ({ ...raw(eid, mo), marks: marks(eid, mo) });
    const write = (admin, eid, mo, d) => {                 // st_conflict.sql 처럼
      const was = marks(eid, mo), old = db.sheets[eid + mo] ? copy(db.sheets[eid + mo]) : null, e = db.emps[eid];
      const sh = db.sheets[eid + mo] || (db.sheets[eid + mo] = { items: [], s: { status: "draft", rate: e.rate,
        desk_fee: e.desk_fee, promo_level: "미달성", promo_amount: 0, card_payment: "미결제", memo: "" } });
      for (const k of ["promo_level", "promo_amount", "card_payment", "memo", ...(admin ? ["rate", "desk_fee"] : [])]) if (k in d) sh.s[k] = d[k];
      if (d.status) sh.s.status = d.status;
      if ("items" in d) sh.items = copy(d.items);
      const fin = marks(eid, mo);
      const bad = Object.keys(d.base || {}).filter((k) => d.base[k] !== was[k] && fin[k] !== was[k]);
      if (bad.length) {
        if (old) db.sheets[eid + mo] = old; else delete db.sheets[eid + mo];
        const err = new m.SettleError("conflict"); err.parts = m.PARTS.filter((k) => bad.includes(k)); throw err;
      }
      sh.s.updated_at = new Date(Date.UTC(2026, 11, 30, 5, 0, ++db.n)).toISOString();
      if (db.lost) { db.lost = false; throw new m.SettleError("net"); }
      return bundle(eid, mo);
    };
    const api = (id) => ({
      me: db.emps[id], isAdmin: db.emps[id].role === "admin",
      login: async () => db.emps[id], reset() {}, check: async () => true,
      get: async (eid, mo) => { if (db.down) throw new m.SettleError("net"); return bundle(eid || id, mo); },
      adminMonth: async (mo) => { if (db.down) throw new m.SettleError("net"); return ["a1", "e1", "e2"].map((x) => bundle(x, mo)); },
      save: async (eid, mo, d) => { db.saved.push([id, eid, copy(d)]); if (db.down) throw new m.SettleError("net");
        await new Promise((r) => setTimeout(r, db.slow || 0));
        return write(db.emps[id].role === "admin", eid || id, mo, d); },
    });
    const box = document.createElement("div");
    box.style.cssText = "position:absolute;left:0;top:0;z-index:99999;width:1450px;min-height:100vh;background:#fff;color:#111";
    box.innerHTML = '<button id="away">밖</button><div id="va" style="width:1400px"></div>';
    document.body.appendChild(box);
    window.T = { m, db, write, boss: m.mount(document.getElementById("va"), { api: api("a1"), autosaveMs: 80, pollMs: 0 }) };
    window.confirmed = []; window.answer = false;
    window.confirm = (t) => { window.confirmed.push(t); return window.answer; };
    return m.thisMonth();
  });
  const wait = async (fn, arg, ms = 4000) => p.waitForFunction(fn, arg, { timeout: ms }).then(() => true, () => false);
  const sheet = (eid) => p.evaluate(([e, mo]) => window.T.db.sheets[e + mo], [eid, month]);
  const cus = (r) => p.locator(`#va input[data-r="${r}"][data-f="customer"]`);
  const row = (x) => ({ db_route: "", finance: "", product: "", customer: x, car_model: "", car_price: 0, fee: 0, supplies: 0, payback: 0, deduction: 0 });
  const other = (d) => p.evaluate(([mo, x]) => { window.T.write(true, "e1", mo, x); }, [month, d]);
  await p.waitForSelector("#va tr[data-eid=e1]");
  await p.locator("#va tr[data-eid=e1]").click();
  await p.waitForSelector('#va input[data-r="0"][data-f="customer"]');
  await cus(0).fill("가나상사");
  await wait(([k]) => window.T.db.sheets[k], ["e1" + month]);
  ok("처음 저장 — 본 표(base)를 고친 부분만 같이 보낸다", JSON.stringify(Object.keys((await p.evaluate(() => window.T.db.saved))[0][2].base)) === '["items"]');
  await cus(1).fill("다라");
  ok("내가 잇달아 저장하는 것은 다투지 않는다", await wait(([k]) => window.T.db.sheets[k].items.length === 2, ["e1" + month])
     && await p.locator('#va [data-c="clash"]').isHidden());

  await other({ items: [row("직원이 고침")] });
  await other({ promo_amount: 5000 });
  await p.locator("#va textarea[data-f=memo]").fill("내 메모");
  await cus(2).fill("마바");
  ok("다른 곳에서 같은 줄을 고쳤으면 저장하지 않고 묻는다", await wait(() => !document.querySelector('#va [data-c="clash"]').hidden)
     && (await p.locator('#va [data-c="clash"] p').innerText()).includes("1번 줄(직원이 고침)")
     && (await sheet("e1")).items[0].customer === "직원이 고침" && await cus(0).inputValue() === "가나상사",
     await p.locator('#va [data-c="clash"] p').innerText());
  let n = await p.evaluate(() => window.T.db.saved.length);
  await cus(3).fill("사아");
  await p.waitForTimeout(300);
  await p.locator("#va button[data-k=sum]").click();
  await p.waitForTimeout(200);
  ok("고를 때까지 저장도 · 넘어가기도 멈춘다", await p.evaluate(() => window.T.db.saved.length) === n && await cus(3).inputValue() === "사아");
  await p.locator('#va button[data-k="mine"]').click();
  ok("[내 내용으로 저장] — 내 줄 · 메모 · 다른 곳의 프로모션은 그대로",
     await wait(([k]) => window.T.db.sheets[k].items.length === 4, ["e1" + month]) && (await sheet("e1")).items[0].customer === "가나상사"
     && (await sheet("e1")).s.memo === "내 메모" && (await sheet("e1")).s.promo_amount === 5000
     && await p.locator('#va [data-c="clash"]').isHidden());
  await other({ items: [row("또 고침")] });
  await p.locator("#va textarea[data-f=memo]").fill("새 메모");
  await cus(0).fill("내 것");
  await wait(() => !document.querySelector('#va [data-c="clash"]').hidden);
  await p.locator('#va button[data-k="theirs"]').click();
  ok("[다른 곳 내용 불러오기] — 줄은 서버 것 · 겹치지 않은 내 메모는 저장된다",
     await wait(([k]) => window.T.db.sheets[k].s.memo === "새 메모", ["e1" + month]) && await cus(0).inputValue() === "또 고침"
     && (await sheet("e1")).items.length === 1 && await p.locator('#va [data-c="clash"]').isHidden());

  // 답을 못 받은 내 저장
  await p.evaluate(() => { window.T.db.lost = true; });
  await p.locator("#va textarea[data-f=memo]").fill("답 없음");
  await wait(() => document.querySelector('#va [data-c="state"]').innerText.includes("저장하지 못했습니다"));
  await p.locator("#va textarea[data-f=memo]").fill("답 없음 더 씀");
  ok("답을 못 받은 내 저장과는 다투지 않는다", await wait(([k]) => window.T.db.sheets[k].s.memo === "답 없음 더 씀", ["e1" + month])
     && await p.locator('#va [data-c="clash"]').isHidden());

  // 지운 줄 글 — 저장 중에도 · 저장된 뒤에도 보인다
  await p.evaluate(() => { window.T.db.slow = 400; });
  await cus(0).click();
  await p.locator("#va button[data-k=del]").click();
  const st1 = await p.locator('#va [data-c="state"]').innerText();
  ok("줄을 지우면 '저장 중' 옆에도 되돌리는 법이 보인다", st1.includes("저장 중") && st1.includes("1번 행을 지웠습니다"), st1);
  await wait(() => document.querySelector('#va [data-c="state"]').innerText.includes("자동 저장됨"));
  ok("저장된 뒤에도 남아 있다", (await p.locator('#va [data-c="state"]').innerText()).includes("삭제 되돌리기"));
  await p.locator("#va button[data-k=undo]").click();
  await wait(([k]) => window.T.db.sheets[k].items.length === 1, ["e1" + month]);
  ok("되돌리면 글도 사라진다", !(await p.locator('#va [data-c="state"]').innerText()).includes("지웠습니다"));
  await p.evaluate(() => { window.T.db.slow = 0; });
  await p.waitForTimeout(500);

  // 넘어갈 때 저장 실패
  await p.evaluate(() => { window.T.db.down = true; });
  await cus(1).fill("마지막 줄");
  await p.locator("#va button[data-k=next]").click();
  ok("저장하지 못하면 넘어가지 않고 묻는다 · 고친 것은 그대로", await wait(() => window.confirmed.length === 1)
     && (await p.evaluate(() => window.confirmed[0])).includes("넘어갈까요") && await cus(1).inputValue() === "마지막 줄"
     && await p.evaluate((mo) => window.T.boss.state.month === mo, month));
  await p.evaluate(() => { window.T.db.down = false; });
  await p.locator("#va select[data-k=emp]").selectOption("e2");
  ok("서버가 돌아오면 저장하고 넘어간다", await wait(() => window.T.boss.editor && window.T.boss.editor.eid === "e2")
     && (await sheet("e1")).items.some((x) => x.customer === "마지막 줄") && await p.evaluate(() => window.confirmed.length) === 1);
  await p.evaluate(() => { window.T.db.down = true; window.answer = true; });
  await cus(0).fill("버릴 줄");
  await p.locator("#va button[data-k=next]").click();
  ok("버리고 넘어가겠다고 하면 넘어간다", await wait((mo) => window.T.boss.state.month !== mo, month));
  await p.evaluate(() => { window.T.boss.detach(); });
  await c.close();
}

if (mine("36")) {
  console.log("\n[36] v1.83 — 로그아웃하면 알림도 끈다 · 쓰는 중엔 새 판을 미룬다 · 자료를 번호로 기억하지 않는다 · 옛 아이폰");
  // (1) 옛 아이폰(iOS 16.3 이하)이 못 읽는 뒤돌아보기 정규식이 한 줄이라도 있으면 앱 전체가 흰 화면이 된다
  const { readdirSync } = await import("node:fs");
  const js = [];
  (function walk(d) { for (const f of readdirSync(d, { withFileTypes: true })) {
    if (f.isDirectory()) walk(join(d, f.name)); else if (/\.(js|html)$/.test(f.name)) js.push(join(d, f.name)); } })(join(WEB, "js"));
  js.push(join(WEB, "sw.js"), join(WEB, "index.html"));
  const code = (f) => readFileSync(f, "utf-8").split("\n").filter((l) => !/^\s*(\/\/|\*|\/\*)/.test(l)).join("\n");
  const bad = js.filter((f) => /\(\?<[!=]/.test(code(f)));
  ok("뒤돌아보기 정규식을 쓰는 파일이 없다", js.length > 30 && !bad.length, bad.join(", "));

  const c = await browser.newContext({ viewport: { width: 412, height: 900 }, permissions: ["notifications"] });
  await c.addInitScript(() => {
    let sub = localStorage.getItem("t.sub") ? true : null;
    const obj = () => ({ endpoint: "https://fcm.googleapis.com/fcm/send/T36",
      toJSON() { return { endpoint: this.endpoint, keys: { p256dh: "P", auth: "A" } }; },
      async unsubscribe() { sub = null; localStorage.removeItem("t.sub"); return true; } });
    Object.defineProperty(ServiceWorkerRegistration.prototype, "pushManager", { get: () => ({
      async getSubscription() { return sub ? obj() : null; }, async subscribe() { sub = true; return obj(); } }) });
  });
  let mail = "old@example.com", out36 = false;
  const calls = [];
  await c.route("**/api/auth/token", (r) => (out36 ? r.fulfill({ status: 401, json: { error: "signin" } })
    : r.fulfill({ json: { access_token: "srv", expires_in: 3600, email: mail, missing: [] } })));
  await c.route("**/api/auth/logout", (r) => { calls.push(["logout"]); out36 = true; return r.fulfill({ json: { ok: true } }); });
  await c.route("**/api/push/**", (r) => {
    calls.push([r.request().url().split("/api/push/")[1], r.request().postData() || "", mail]);
    return r.fulfill({ json: { ok: true, email: mail } });
  });
  await c.route(/googleapis\.com/, (r) => r.abort());
  await c.route("**/accounts.google.com/**", (r) => r.abort());
  const p = await page(c);
  await p.goto(s.url + "#/about", { waitUntil: "networkidle" });
  await p.evaluate(() => localStorage.setItem("t.sub", "1"));
  await p.reload({ waitUntil: "networkidle" });
  await p.waitForFunction(() => localStorage.getItem("planner.push.owner") === "old@example.com", null, { timeout: 6000 }).catch(() => {});
  const subs = () => calls.filter((x) => x[0] === "subscribe").length;
  ok("알림을 켜 둔 폰은 열 때 서버에 알리고 누구 것인지 적어 둔다", subs() === 1, JSON.stringify(calls));
  mail = "new@example.com";
  await p.reload({ waitUntil: "networkidle" });
  await p.waitForFunction(() => localStorage.getItem("planner.push.owner") === "new@example.com", null, { timeout: 6000 }).catch(() => {});
  ok("같은 날이라도 계정이 바뀌면 바로 새 계정 것으로", subs() >= 2 && calls.at(-1)[2] === "new@example.com", JSON.stringify(calls));
  await p.reload({ waitUntil: "networkidle" });
  const n = subs();
  await p.waitForTimeout(400);
  ok("같은 계정이면 하루 한 번만", subs() === n);

  // (2) 자료검색 — 보는 사이 · 고치는 사이 목록이 바뀌어도 그 자료 그대로
  const setKb = (titles) => p.evaluate(async (ts) => {
    const store = await import("./js/store.js"), kb = await import("./js/ui/kb.js");
    await store.put("data", "kb", ts.map((t) => ({ title: t, category: "기타", finance: "", body: t + " 본문", checklist: [], files: [] })));
    await kb.load({ refresh: false });
  }, titles);
  await setKb(["가 자료", "나 자료", "다 자료"]);
  await p.goto(s.url + "#/kb/1");
  await p.waitForSelector("#kbback");
  ok("둘째 자료를 연다", (await p.locator("#kbdetail h2").textContent()) === "나 자료");
  await setKb(["새 자료", "가 자료", "나 자료", "다 자료"]);
  ok("위에 자료가 하나 생겨도 보던 자료 그대로(주소만 새 번호로)", (await p.locator("#kbdetail h2").textContent()) === "나 자료"
     && (await p.evaluate(() => location.hash)) === "#/kb/2"
     && (await p.locator('#kblist button[aria-current="true"] .t').textContent()) === "나 자료", await p.evaluate(() => location.hash));
  await p.click("#kbedit");
  await p.fill("#kbbody", "고치던 글");
  await setKb(["새 자료", "나 자료", "다 자료"]);
  ok("고치는 중에는 쓰던 글이 남는다", (await p.inputValue("#kbbody")) === "고치던 글");
  await p.click("#kbcancel");
  ok("[취소] 하면 고치던 그 자료로(번호가 바뀌었어도)", (await p.locator("#kbdetail h2").textContent()) === "나 자료"
     && (await p.evaluate(() => location.hash)) === "#/kb/1");
  await setKb(["새 자료", "다 자료"]);
  ok("보던 자료가 없어지면 목록으로(다른 자료를 대신 열지 않는다)", (await p.evaluate(() => location.hash)) === "#/kb"
     && (await p.locator("#kbdetail h2").textContent()).includes("골라 주세요"), await p.locator("#kbdetail").textContent());

  // (3) 수당계산기 — 표가 바뀌어도 고른 차종 그대로
  await p.goto(s.url + "#/calc");
  await p.waitForSelector("#ccars button.carrow");
  await p.locator("#ccars button.carrow", { hasText: "GV80" }).click();
  await p.evaluate(async () => {
    const store = await import("./js/store.js"), calc = await import("./js/ui/calc.js");
    await store.put("data", "rates", { rates: { hyundai: [["새 차", 9, false], ["GV80", 4.1, false]], kia: [["K5", 6, false]] } });
    await calc.load({ refresh: false });
  });
  ok("수당율 표가 바뀌어도 고른 차종 그대로", (await p.locator("#crate").textContent()).startsWith("GV80")
     && (await p.locator('#ccars button[aria-pressed="true"] .t').textContent()) === "GV80", await p.locator("#crate").textContent());

  // (4) 로그아웃 — 이 기기의 알림도 끈다
  await p.goto(s.url + "#/about");
  await p.waitForSelector("#pushwho");
  let asked = "";
  p.once("dialog", (d) => { asked = d.message(); d.accept(); });
  await p.click("#signout");
  await p.waitForFunction(() => !localStorage.getItem("t.sub"), null, { timeout: 6000 }).catch(() => {});
  await p.waitForTimeout(500);
  const names = calls.map((x) => x[0]);
  ok("로그아웃하면 이 기기 알림도 끈다(서버 기록까지) — 미리 알려 준다", names.includes("unsubscribe")
     && names.indexOf("unsubscribe") < names.indexOf("logout") && asked.includes("알림도 함께"), names.join(",") + " | " + asked);
  await c.close();

  // (5) 쓰는 중이면 새 판을 미룬다 — 카톡에 다녀와도(화면이 다시 보여도)
  const port = PORT + 30;
  let sv = await serve(WEB, { port, build: "A" });
  const c2 = await browser.newContext();
  await c2.route(/googleapis\.com|accounts\.google\.com/, (r) => r.abort());
  const p2 = await page(c2);
  await p2.goto(sv.url + "#/calc", { waitUntil: "networkidle" });
  await p2.waitForFunction(() => navigator.serviceWorker.controller, null, { timeout: 8000 });
  await p2.reload({ waitUntil: "networkidle" });      // 처음 온 방문은 새로고침하지 않는다 — 두 번째부터 본다
  await p2.waitForSelector("#cprice");
  await p2.locator("#cprice").pressSequentially("5000");
  await p2.evaluate(() => { window.__mark = 1; });
  await sv.close();
  sv = await serve(WEB, { port, build: "B" });
  const back = () => p2.evaluate(async () => {
    document.dispatchEvent(new Event("visibilitychange"));
    await (await navigator.serviceWorker.getRegistration()).update();
  });
  await back();
  await p2.waitForFunction(async () => !!(await navigator.serviceWorker.getRegistration()).waiting, null, { timeout: 8000 });
  await p2.waitForTimeout(700);
  ok("적던 것이 있으면 새 판이 와도 화면을 다시 불러오지 않는다", (await p2.evaluate(() => window.__mark)) === 1
     && (await p2.inputValue("#cprice")) === "5,000");
  await p2.fill("#cprice", "");
  await p2.evaluate(() => document.dispatchEvent(new Event("visibilitychange"))).catch(() => {});
  ok("다 쓴 뒤 다시 돌아오면 새 판으로 바꾼다", await p2.waitForFunction(() => !window.__mark, null, { timeout: 8000 }).then(() => true, () => false));
  await c2.close();
  await sv.close();

  // (6) 앱이 못 뜨면 흰 화면 대신 안내
  const c3 = await browser.newContext({ serviceWorkers: "block" });
  await c3.route("**/js/boot.js", (r) => r.fulfill({ contentType: "text/javascript", body: "const x = /(?<bad/;" }));
  const p3 = await c3.newPage();
  await p3.goto(s.url, { waitUntil: "load" });
  await p3.waitForSelector("#nostart", { timeout: 5000 }).catch(() => {});
  ok("앱 글이 안 읽히는 브라우저면 까닭과 할 일을 보여 준다", (await p3.locator("#nostart").count()) === 1
     && (await p3.locator("#nostart").textContent()).includes("업데이트"));
  await c3.close();
}

lap("");
await browser.close();
await s2.close();
console.log("\n" + (fails ? `${fails}건 실패` : "전부 통과"));
process.exit(fails ? 1 : 0);
