// 직원 정산(v1.70.0) — PC [직원 정산] 을 폰 · 웹에서도 보고 고친다(자동 저장). 계산 · 서버 · 화면은 ../settle.js
// (업무자료검색 웹과 같은 파일). 홈의 [직원 정산] 칩은 지점장이 정산 권한을 준 계정에만 보인다(PC 메뉴와 같다).
import { html, $ } from "./dom.js";
import { setBody, markTab, signIn } from "./chrome.js";
import * as router from "../router.js";
import * as auth from "../auth.js";
import * as settle from "../settle.js";

let _api = null;
let _email = null;
let _ok = null;            // 이 계정이 볼 수 있나(true/false) — 모르면 null
let _asking = null;
let _view = null;          // 붙어 있는 정산 화면 — 다른 화면으로 가면 고친 것을 보내고 뗀다

function api() {
  const e = auth.email();
  if (!_api || e !== _email) {                     // 계정이 바뀌면 앞사람 세션은 버린다
    _api = settle.client(() => auth.token());
    _email = e;
    _ok = null;
  }
  return _api;
}

/** 이 계정에 정산 권한이 있나 — 한 번 물어 두고 계정이 바뀔 때만 다시(서버에 못 닿으면 다음에). */
export async function allowed() {
  const a = api();
  if (_ok !== null) return _ok;
  if (!_asking) {
    const mine = _email;
    _asking = a.check().then((v) => { if (mine === _email && v !== null) _ok = v; return v === true; })
      .finally(() => { _asking = null; });
  }
  return _asking;
}

/** 홈의 [직원 정산] 칩 — 권한이 있을 때만 보인다. */
export function paintChip(el) {
  if (!el) return;
  el.hidden = _ok !== true;
  allowed().then((v) => { el.hidden = !v; }).catch(() => {});
}

export function screen() {
  markTab("/agenda");
  setBody(html`
    <div class="pane">
      <button class="chip backbtn2" id="stlback">← 홈</button>
      <section class="card" style="margin-top:10px">
        <div class="cardhead"><h3 class="cardtitle">직원 정산</h3><span class="grow"></span></div>
        <div id="settlebox"></div>
      </section>
    </div>`);
  $("#stlback").onclick = () => router.go("/agenda");
  if (_view) _view.detach();
  _view = settle.mount($("#settlebox"), { api: api(), signIn: () => signIn() });
  addEventListener("hashchange", function off() {      // 다른 화면으로 — 고친 것은 저장을 보낸다
    if (location.hash !== "#/settle" && _view) { _view.flush(); removeEventListener("hashchange", off); }
  });
}
