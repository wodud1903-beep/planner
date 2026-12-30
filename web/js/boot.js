// 켤 때 하는 일.
//
// 순서가 중요하다: **캐시로 먼저 그리고**, 그 다음에 조용히 새로 받는다.
// 로그인이나 네트워크를 기다리며 빈 화면을 보여 주지 않는다.
import "./net.js";          // 맨 먼저 — 인터넷 오류를 한글로(v1.84)
import { shell, paintState, toast, signIn } from "./ui/chrome.js";
import * as router from "./router.js";
import * as theme from "./theme.js";
import * as auth from "./auth.js";
import * as store from "./store.js";
import * as appdata from "./appdata.js";
import * as kbui from "./ui/kb.js";
import * as cust from "./ui/customers.js";
import * as docs from "./ui/docs.js";
import * as agenda from "./ui/agenda.js";
import * as calc from "./ui/calc.js";
import * as weeklyui from "./ui/weekly.js";
import * as about from "./ui/about.js";
import * as boardui from "./ui/board.js";
import * as otpui from "./ui/otp.js";
import * as promoui from "./ui/promo.js";
import * as mentui from "./ui/ment.js";
import * as settleui from "./ui/settle.js";
import * as push from "./push.js";

const BUILD_CHECK_MS = 5 * 60 * 1000;
let _lastCheck = 0;
let _touched = false;          // 사용자가 이 화면을 만졌나 (갱신을 미룰지 판단)

document.getElementById("app").innerHTML = shell();
// ⚠️ 한 번만(once) 듣지 않는다 — 다른 앱에 다녀오면 _touched 를 풀기 때문에, 그 뒤에 쓰는 것도 알아야 한다(v1.83)
addEventListener("pointerdown", () => { _touched = true; }, { capture: true, passive: true });
addEventListener("keydown", () => { _touched = true; }, { capture: true });

/** 무언가 적는 중인가 — 고치기 화면이거나, 처음과 달라진 입력칸이 보인다(검색칸은 뺀다). */
function writing() {
  const cur = router.current();
  if (cur && /\/edit$/.test(cur.path)) return true;
  for (const e of document.querySelectorAll("textarea, input")) {
    if (/^(search|checkbox|radio|button|submit|file|hidden)$/.test(e.type)) continue;
    if (e.value !== e.defaultValue && e.getClientRects().length) return true;
  }
  return false;
}

// 로그인 화면에서 돌아왔으면 결과(?auth=…)를 먼저 읽는다 — init() 이 이 탭에 남은
// 앞 토큰을 집기 전에(계정을 바꿨으면 그 토큰은 앞사람 것이다)
const _authFlag = auth.takeReturn();
auth.init();
auth.onChange(() => {
  paintState();
  // 로그인 전/후로 홈의 빈 칸 안내가 달라진다
  if (router.current() && router.current().path === "/agenda") agenda.repaint();
});
// 계정이 바뀌면 앞사람 자료를 지우고 화면을 다시 그린다.
// (저장한 것은 기기에 딸린 것이라 계정이 바뀌어도 그냥 남는다 — 그게 새어 나갔다)
auth.onEmail(async (mail) => {
  if (await store.useAccount(mail)) {
    for (const m of [kbui, cust, docs, agenda, calc, otpui, promoui, mentui]) {
      try { await m.load({ refresh: false }); } catch (e) { /* 지운 뒤라 비어 있다 */ }
    }
    push.touch();                       // 켜 둔 알림도 새 계정 것으로 — 앞사람 브리핑이 오지 않게(v1.83)
    router.handle();                 // 지금 화면을 다시 그린다
    for (const m of [kbui, cust, docs, agenda, calc]) {
      try { m.load(); } catch (e) { /* 새 계정으로 다시 받는다 */ }
    }
  }
  paintState();
});
paintState();
// [다시 로그인] 이 끝나면 — 새로고침 없이 보던 화면의 자료만 다시 받는다
addEventListener("planner:reauthed", async () => {
  paintState();
  await pullSettings(true);
  for (const m of [kbui, cust, docs, agenda, calc]) {
    try { m.load(); } catch (e) { /* 하나가 탈나도 나머지는 받는다 */ }
  }
});

// 지점장이 이 계정의 사용을 제한했다(v1.40) — 이 기기에 받아 둔 자료를 지우고 화면 전체를 잠근다.
// 다른 계정으로 로그인하거나 로그아웃만 할 수 있다.
addEventListener("planner:blocked", async (e) => {
  try { await store.wipe(); } catch (x) { /* 지울 것이 없거나 막힘 */ }
  showBlocked(String((e && e.detail) || ""));
});
auth.onChange((st) => { if (st === auth.STATE.AUTHED) auth.checkBlocked(); });
setInterval(() => { auth.checkBlocked(); }, 30 * 60 * 1000);
function showBlocked(mail) {
  if (document.getElementById("blockedwrap")) return;
  const wrap = document.createElement("div");
  wrap.id = "blockedwrap";
  wrap.className = "blockedwrap";
  wrap.setAttribute("role", "alertdialog");
  wrap.innerHTML = `<div class="blockedcard">
      <h2>사용이 제한된 계정입니다</h2>
      <p class="blockedmail"></p>
      <p>관리자(지점장)가 이 계정의 사용을 제한했습니다.<br>지점장에게 문의해 주세요.</p>
      <div class="blockedbtns">
        <button class="primary" id="blockedswitch">다른 계정으로 로그인</button>
        <button class="chip" id="blockedout">로그아웃</button>
      </div>
    </div>`;
  wrap.querySelector(".blockedmail").textContent = mail;
  document.body.appendChild(wrap);
  wrap.querySelector("#blockedswitch").onclick = () => auth.switchAccount();
  wrap.querySelector("#blockedout").onclick = async () => {
    try { await push.disable(); } catch (e) { /* 그래도 나간다 */ }
    await auth.signOut();
    location.reload();
  };
}

// 구글·로그인 서버가 잠깐 탈났다(5xx) — 빈 화면 대신 알리고 조금 뒤 저절로 다시 받는다(v1.26).
// 예전엔 화면이 빈 채로 아무 말이 없었다.
const MODS = () => [kbui, cust, docs, agenda, calc];
let _busyTimer = 0, _busyTries = 0, _busyLast = 0;
async function retryLoads() {
  clearTimeout(_busyTimer);
  _busyTimer = 0;
  await auth.token();
  paintState();
  for (const m of MODS()) {
    // 하나가 탈나도 나머지는 받는다 — 비동기 실패도 여기서 삼킨다(처리 안 된 거절이 콘솔에 남지 않게)
    try { Promise.resolve(m.load()).catch(() => {}); } catch (e) { /* 동기 실패 */ }
  }
}
addEventListener("planner:busy", () => {
  if (_busyTimer) return;                       // 이미 다시 받기로 했다
  if (Date.now() - _busyLast > 30 * 60 * 1000) _busyTries = 0;   // 한참 지났으면 새로 센다
  _busyLast = Date.now();
  if (_busyTries >= 4) return;                  // 계속 탈나면 더 조르지 않는다(끝없이 알리지 않게)
  _busyTries += 1;
  const wait = 15 * _busyTries;                 // 15초 · 30초 · 45초 · 60초
  toast(`구글 서버가 잠시 응답하지 않아요. ${wait}초 뒤 다시 불러옵니다.`,
        { action: "지금 다시", onAction: retryLoads, tone: "bad" });
  _busyTimer = setTimeout(retryLoads, wait * 1000);
});
// 통신이 다시 붙었다 — '오프라인' 표시를 걷고 보던 화면의 자료를 다시 받는다
addEventListener("online", () => {
  if (auth.state() !== auth.STATE.OFFLINE) return;
  auth.reached();
  paintState();
  retryLoads();
});

router.on(/^\/kb\/(\d+)$/, (m) => kbui.screen(m));
router.on(/^\/kb$/, () => kbui.screen(null));
router.on(/^\/about$/, () => about.screen());
router.on(/^\/agenda$/, () => agenda.screen());
router.on(/^\/otp$/, () => otpui.screen());
router.on(/^\/ment$/, () => mentui.screen());      // 멘트 · 명함 보내기(v1.37) — 홈 [멘트·명함] · 바로가기
router.on(/^\/calc$/, () => calc.screen());
router.on(/^\/promo$/, () => promoui.screen());
router.on(/^\/settle$/, () => settleui.screen());  // 직원 정산 조회(v1.70.0) — 홈 [직원 정산] · 권한 준 계정만
router.on(/^\/customers\/settings$/, () => cust.settingsScreen());
router.on(/^\/customers\/week$/, () => weeklyui.screen());
router.on(/^\/customers\/board$/, () => boardui.screen());
router.on(/^\/customers\/(\d+)\/edit$/, (m) => cust.editScreen(m));
router.on(/^\/customers\/(\d+)$/, (m) => cust.screen(m));
router.on(/^\/customers$/, () => cust.screen(null));
router.on(/^\/docs\/([^/]+)$/, (m) => docs.screen(m));
router.on(/^\/docs$/, () => docs.screen(null));


(async function start() {
  theme.paintBar();                   // 고른 테마(index.html 이 먼저 넣음)에 위 막대 색을 맞춘다
  try {
    matchMedia("(prefers-color-scheme: dark)").addEventListener("change", theme.paintBar);
  } catch (e) { /* 옛 브라우저 */ }
  // ⚠️ 누구로 로그인했는지 **먼저** 알아낸다. 모르는 채로 그리면 앞사람 자료를
  //    그대로 보여 주고, 앞사람 시트를 조회하기까지 한다(실제로 그랬다).
  //    서버 쿠키 방식은 한 번 묻기(보통 0.3~0.6초)라 빠르다. 늦으면 2.5초에
  //    포기하고 이 기기의 마지막 사람으로 본다(예전엔 팝업을 4초씩 기다렸다).
  try {
    const who = await auth.ensureEmail({ timeoutMs: 2500 });
    if (who) await store.useAccount(who);
  } catch (e) { /* 못 알아내면 마지막 사람으로 본다 */ }

  // 이 기기에 아직 없는 설정은 **계정에 저장된 것**으로 채운다.
  // PC 앱이 올려 둔 것도 그대로 읽으므로, PC 에서 쓰시던 분은 폰에서
  // 시트 주소나 서류 폴더를 따로 넣을 일이 없다.
  // ⚠️ 토큰이 이미 있을 때만 기다린다. 없으면(예전 방식) 조용한 로그인 팝업을
  //    4초씩 기다리느라 첫 화면이 늦게 뜬다 — 그때는 화면을 띄운 뒤 뒤에서 한다.
  if (auth.state() === auth.STATE.AUTHED) await pullSettings();

  await cust.loadSettings();          // 시트 주소·탭은 라우팅 전에 읽어 둔다
  // 주소만 치거나 홈 화면 아이콘으로 열면 늘 일정 화면이다(router 기본값).
  // 마지막에 보던 화면으로 가지 않는다 — 업데이트로 다시 불러올 때는 주소의
  // #… 가 그대로 남으므로 보던 화면은 그대로 유지된다.
  router.start();
  tellAuth(_authFlag);

  // 화면이 뜬 다음에 조용히 로그인·자료 받기
  setTimeout(async () => {
    await auth.token();                 // 조용한 시도 (실패해도 화면은 그대로)
    paintState();
    await pullSettings(true);           // PC 에서 바꾼 시트·폴더도 따라간다
    kbui.load();
    cust.load();
    docs.load();
    agenda.load();
    calc.load();
    // 어느 로그인 방식인지 알아 두고(예전 방식이면 로그인 스크립트를 미리 받는다),
    // 동의 화면에서 빠진 항목이 있으면 알려 준다
    await auth.preload();
    paintState();
    push.touch();                       // 알림을 켜 둔 폰이면 하루 한 번 로그인을 새로 맡긴다
    if (auth.missing().length && !_authFlag) tellAuth("partial");
  }, 0);

  registerSW();
  watchAccount();
})();

// ---------------------------------------------------------------- 계정 따라가기(v1.30)
// PC 앱에서 시트·서류 폴더를 바꾸거나 자료를 '내 계정에서만' 고치면 그 자리에서 내 계정에 올린다.
// 웹은 **화면으로 돌아올 때와 켜 둔 동안 30초마다** 계정을 들여다보고(작은 파일 · 바뀌었을 때만 받는다)
// 바로 따라간다. 예전엔 켤 때 한 번만 봐서, 켜 둔 채 PC 에서 바꾸면 다시 열기 전엔 그대로였다.
const WATCH_MS = 30 * 1000;
let _watching = false, _watchedAt = 0;
async function checkAccount() {
  if (_watching || document.visibilityState !== "visible") return;
  if (auth.state() !== auth.STATE.AUTHED) return;
  if (Date.now() - _watchedAt < 4000) return;      // 돌아오기·타이머가 겹쳐도 한 번만
  _watching = true;
  _watchedAt = Date.now();
  try {
    const ch = await pullSettings(true, { light: true });
    if (ch.sheet) Promise.resolve(cust.load()).catch(() => {});
    if (ch.folder) Promise.resolve(docs.load()).catch(() => {});
    if (ch.sheet || ch.folder) {
      const what = ch.sheet && ch.folder ? "고객관리 시트·서류 폴더" : ch.sheet ? "고객관리 시트" : "서류 폴더";
      toast(`내 계정 설정이 바뀌어 ${what}를 새로 맞췄어요.`);
      // 목록 화면이면 다시 그린다(서류 폴더 설정 화면 → 목록). 고치는 화면은 건드리지 않는다(쓰던 것이 날아간다).
      const cur = router.current();
      if (cur && (cur.path === "/customers" || cur.path === "/docs")) router.handle();
    }
    await kbui.refreshEdits();                        // 내 계정에서 고친 자료(PC·업무자료검색)
  } catch (e) {
    /* 다음에 다시 본다 */
  } finally {
    _watching = false;
  }
}
function watchAccount() {
  setInterval(checkAccount, WATCH_MS);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") { _watchedAt = 0; checkAccount(); }
  });
  addEventListener("focus", () => { if (Date.now() - _watchedAt > 10000) checkAccount(); });
}

// 로그인 화면에서 돌아온 결과를 한 줄로 알린다.
function tellAuth(flag) {
  const again = { action: "로그인", onAction: () => signIn(), sticky: true };
  const say = {
    ok: ["로그인했어요. 이제 이 기기에서는 다시 로그인하지 않아도 됩니다.", {}],
    // 구글은 동의 화면에서 항목마다 체크를 받는다. 하나라도 빼면 그 화면이 안 열린다.
    partial: ["구글 동의 화면에서 빠진 항목이 있어요. [다시 로그인] 을 누르고 "
              + "'모두 선택' 에 체크해 주세요.", { ...again, action: "다시 로그인", tone: "bad" }],
    denied: ["로그인을 취소했어요.", again],
    expired: ["로그인 시간이 지났어요. 한 번만 더 눌러 주세요.", again],
    norefresh: ["로그인을 마무리하지 못했어요. 한 번만 더 로그인해 주세요.", again],
    error: ["로그인 중 문제가 생겼어요. 잠시 뒤 다시 해 주세요.", { ...again, tone: "bad" }],
    unconfigured: ["로그인 서버를 아직 설정하지 않아 예전 방식(팝업)으로 로그인합니다.", again],
  }[flag];
  if (say) toast(say[0], say[1]);
}

/** 계정의 설정(계정 설정 파일 · PC 앱 · 웹앱 중 나중에 바꾼 것)으로 이 기기를 맞춘다. 바뀐 것 {sheet, folder}.
 *
 * force=false(첫 화면 전): 이 기기에 없는 것만 채운다 — 이미 있으면 통신 없이 바로 넘어간다.
 * force=true(화면이 뜬 뒤): 이미 있어도 계정 것과 다르면 바꾼다 — PC 에서 시트·서류 폴더를 바꾸면 따라온다.
 * light=true(30초마다 · 돌아올 때): 계정 설정 파일만, 바뀌었을 때만 본다(v1.30).
 * 시트가 바뀌면 옛 시트의 고객 목록을, 폴더가 바뀌면 옛 폴더 기억을 버린다(예전엔 옛 것을 계속 보였다). */
async function pullSettings(force = false, { light = false } = {}) {
  const ch = { sheet: false, folder: false };
  try {
    const have = await store.get("meta", "sheet");
    const folder = await store.get("meta", "driveFolder");
    if (!force && have && have.id && folder) return ch;   // 이 기기에 이미 다 있다
    if (auth.state() !== auth.STATE.AUTHED) return ch;
    const got = await appdata.loadSettings({ light });
    if (!light) await adoptPcExtras();
    if (!got) return ch;
    const tab = got.sheetTab || "미출고차량";
    if (got.sheetId && (!have || have.id !== got.sheetId || (have.tab || "미출고차량") !== tab)) {
      await cust.adoptSheet(got.sheetId, tab);
      ch.sheet = true;
    }
    if (got.driveFolder && folder !== got.driveFolder) {
      await docs.adoptFolder(got.driveFolder);
      ch.folder = true;
    }
  } catch (e) {
    // 권한이 아직 없거나(다시 로그인 전) 통신이 안 되면 그냥 넘어간다.
    // 이 기기에 저장된 값이 있으면 그것으로 계속 쓴다.
  }
  return ch;
}

/** PC 설정의 인증문자 시트 · 지점 공유 캘린더를 이 기기에 적어 둔다(v1.32). 지점 캘린더가 바뀌면 일정을 다시 받는다. */
async function adoptPcExtras() {
  const ex = appdata.lastPcExtras();
  if (!ex) return;
  const had = (await store.get("meta", "pcCfg")) || {};
  if (JSON.stringify(had) === JSON.stringify(ex)) return;
  await store.put("meta", "pcCfg", ex);
  if ((had.branchCal || "") !== (ex.branchCal || "")) Promise.resolve(agenda.load()).catch(() => {});
  // PC 에서 프로모션 시트를 바꿨다 — 보고 있으면 그 시트로 다시 읽는다(안 보고 있으면 열 때 읽는다)
  if ((had.promoSheet || "") !== (ex.promoSheet || "") || (had.promoTab || "") !== (ex.promoTab || "")) {
    Promise.resolve(promoui.load({ refresh: promoui.isHere() })).catch(() => {});
  }
}

// ---------------------------------------------------------------- 자동 갱신
async function registerSW() {
  // ⚠️ `"serviceWorker" in navigator` 만 보면 안 된다. 속성은 있는데 값이 undefined
  //    이거나 손대면 예외가 나는 곳이 실제로 있다 — 카카오톡 인앱 브라우저,
  //    삼성 인터넷 시크릿 모드, https 가 아닌 주소. 카톡으로 링크를 받아 여는 게
  //    가장 흔한 경로라 여기서 죽으면 앱이 통째로 안 뜬다.
  //    자동 갱신만 못 할 뿐 앱은 멀쩡히 돌아야 한다.
  let swc;
  try { swc = navigator.serviceWorker; } catch (e) { return; }
  if (!swc || typeof swc.register !== "function") return;

  let reg;
  try { reg = await swc.register("./sw.js", { scope: "./" }); }
  catch (e) { return; }
  if (!reg) return;

  const applyIfSafe = () => {
    const w = reg.waiting;
    if (!w) return;
    // 방금 켰거나 방금 앞으로 돌아온 때만 바꾼다. 쓰는 중이면 미룬다.
    if (_touched && document.visibilityState === "visible") return;
    if (writing()) return;             // 카톡에 다녀온 사이에도 쓰던 글은 그대로 — 다 쓴 뒤에(v1.83)
    w.postMessage({ type: "SKIP_WAITING" });
  };
  // 새 판이 화면을 넘겨받으면 다시 불러온다. ⚠️ 처음 설치될 때(맡은 워커가 없던 때)도
  // 이 알림이 오는데, 그때 다시 불러오면 첫 방문이 두 번 뜬다 — 그건 건너뛴다.
  const hadController = !!swc.controller;
  const reload = () => {
    if (writing()) { setTimeout(reload, 5000); return; }    // 다른 창이 새 판으로 바꿨다 — 쓰던 것이 끝난 뒤에
    location.reload();
  };
  swc.addEventListener("controllerchange", () => { if (hadController) reload(); });
  reg.addEventListener("updatefound", () => {
    const sw = reg.installing;
    if (sw) sw.addEventListener("statechange", () => {
      if (sw.state === "installed" && reg.waiting) applyIfSafe();
    });
  });

  // GitHub Pages 는 10분 캐시라 서비스워커 자동 확인이 늦다.
  // version.json 을 no-store 로 직접 찍어 보고 다르면 바로 확인시킨다.
  const probe = async () => {
    if (Date.now() - _lastCheck < BUILD_CHECK_MS) return;
    _lastCheck = Date.now();
    try {
      const r = await fetch("./version.json", { cache: "no-store" });
      if (!r.ok) return;
      const { build } = await r.json();
      const cur = (await caches.keys()).find((k) => k.startsWith("app-"));
      if (cur && build && cur !== "app-" + build) { await reg.update(); applyIfSafe(); }
    } catch (e) {}
  };
  probe();
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") { _touched = false; applyIfSafe(); probe(); }
  });
}
