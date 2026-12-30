// 업무자료검색 웹 — 위 메뉴 [직원 정산](kb-v1.28.0). 지점장이 정산 권한을 준 구글 계정에만 메뉴가 보인다
// (PC 업무자료검색 · 일정관리기와 같다). 보고 고치기 · 자동 저장은 settle.js(일정관리기 웹과 같은 파일).
// 로그인은 [구글 동기화] 와 같은 로그인(이메일 권한 포함) — 그 토큰을 정산 서버가 구글에 직접 물어 확인한다.
import * as settle from "./settle.js";
import * as sync from "./sync.js";

let api = null;
let acct = null;              // 지금 클라이언트의 표(바뀌면 늦게 온 답은 버린다)
let ok = null;                 // 이 계정이 정산을 쓸 수 있나 — 모르면 null
let asking = null;
let view = null;               // 붙인 화면

async function googleToken() {
  try {
    const t = await sync.token();
    return t ? t.access_token : null;
  } catch (e) { return null; }
}

// 계정이 바뀌면 app.js → views.accountChanged → 여기 accountChanged 가 새로 만들게 한다.
function client() {
  if (!api) { api = settle.client(googleToken); acct = {}; ok = null; }
  return api;
}

// 로그인한 계정(app.js 가 [구글 동기화] 로 받아 둔 것) — 없으면 서버에 묻지도 않는다(로그인 전엔 토큰을 부르지 않는다)
const ACCT_KEY = "kbsearch:acct:v1";
const signedIn = () => { try { return !!localStorage.getItem(ACCT_KEY); } catch (e) { return false; } };

/** 이 계정에 정산 권한이 있나 — 계정마다 한 번(서버에 못 닿으면 다음에 다시). */
export async function allowed() {
  if (!signedIn()) return false;
  const c = client();
  if (ok !== null) return ok;
  if (!asking) {
    const mine = acct;
    asking = c.check().then((v) => { if (mine === acct && v !== null) ok = v; return v === true; })
      .finally(() => { asking = null; });
  }
  return asking;
}

/** [직원 정산] 화면을 연다(처음 한 번 붙이고, 계정이 바뀌면 새로). 다시 열 때마다 조용히 최신으로 맞춘다
 *  (kb-v1.33.0 — 떠 있는 동안은 settle.js 가 저절로 새로고침한다. 다른 메뉴에 가 있는 동안은 쉰다). */
export function open(box, login) {
  if (!view || !box.firstChild) {
    box.innerHTML = "";
    view = settle.mount(box, { api: client(), signIn: login });
  } else view.peek(true);
}

/** 다른 화면으로 갈 때 — 고친 것은 저장을 보낸다. */
export function leave() { if (view) view.flush(); }

/** 로그인 · 로그아웃 · 계정이 바뀌었다. */
export function accountChanged() {
  if (view) { view.detach(); view = null; }
  api = null; ok = null; acct = null;
}
