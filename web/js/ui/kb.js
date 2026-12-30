// 자료검색 — 캐피탈 정보·심사서류. 회사 공용 시트의 '업무자료' 탭 하나를 읽는다.
import { html, raw, render, $, $$, topIndex, scrollToIndex } from "./dom.js";
import * as store from "../store.js";
import * as sheets from "../sheets.js";
import * as kb from "../kb.js";
import { RATES_SHEET_ID, KB_TAB } from "../config.js";
import { setBody, markTab, paintState } from "./chrome.js";
import * as router from "../router.js";
import * as drive from "../drive.js";
import * as viewer from "./viewer.js";
import { attach } from "./split.js";
import * as kbedits from "../kbedits.js";
import { toast } from "./chrome.js";

let _shared = [];        // 회사 공통 자료(시트 그대로)
let _edits = {};         // 내 계정에서 고친 것 {제목: 기록} — kb_edits.json(v1.30)
let _me = {};            // 내 정보(팩스·이름·연락처·이메일) — 본문의 {내 팩스} 자리에 넣는다(v1.32)
let _items = [];         // 화면에 보이는 것 = 회사 자료 + 내가 고친 것 + 내 정보를 채운 본문(_src = 채우기 전)
const MINE = "__mine";   // 분류 단추 '내가 고친 것'
let _idx = [];
let _q = "";
let _cat = "";
let _timer = 0;

const SEARCH_DELAY = 130;   // 타자가 멎으면 찾는다. 한 자마다 훑으면 밀린다.

// 즐겨찾기(v1.35 — PC 자료검색과 같은 모양). 이 기기에 둔다(자료 제목으로 가리킨다).
// 검색어 없이 '전체' 를 볼 때 즐겨찾기(★) → 나머지 차례로 보여 준다.
// (v1.35.3 — 지점장: 맨 위의 '최근 본 자료(🕘)' 는 없앤다. 예전에 적어 둔 kbRecent 는 쓰지 않는다)
let _favs = [];
let _marksLoaded = false;
async function loadMarks() {
  const f = await store.get("meta", "kbFavs");
  _favs = Array.isArray(f) ? f.filter((x) => typeof x === "string") : [];
  _marksLoaded = true;
}
export const markOf = (it) => (_favs.includes(it.title) ? "★" : "");
/** 즐겨찾기(고른 차례) → 나머지(원래 차례). */
export function arrange(hits) {
  const byTitle = new Map();
  for (const it of hits) if (!byTitle.has(it.title)) byTitle.set(it.title, it);
  const head = [], seen = new Set();
  for (const t of _favs) {
    const it = byTitle.get(t);
    if (it && !seen.has(it)) { head.push(it); seen.add(it); }
  }
  return [...head, ...hits.filter((it) => !seen.has(it))];
}
async function toggleFav(it) {
  const on = !_favs.includes(it.title);
  _favs = on ? [..._favs, it.title] : _favs.filter((t) => t !== it.title);
  await store.put("meta", "kbFavs", _favs);
  return on;
}

export async function load({ refresh = true } = {}) {
  const cached = await store.get("data", "kb");
  _edits = (await store.get("data", "kbEdits")) || {};
  _me = kbedits.cleanMe(await store.get("data", "kbMe"));
  if (cached && cached.length) { _shared = cached; setItems(); }
  else if (!refresh) { _shared = []; setItems(); }   // 계정이 바뀌어 지운 뒤 — 앞사람 것을 남기지 않는다
  if (!refresh) return;
  let ok = false, cut = false;
  try {
    const got = await sheets.readKb(RATES_SHEET_ID, KB_TAB);
    if (got && got.length) {
      await store.put("data", "kb", got);
      await store.put("meta", "kbSyncedAt", Date.now());
      _shared = got;
      setItems();
      ok = true;
    }
  } catch (e) {
    cut = e instanceof sheets.Offline || e instanceof sheets.NeedSignIn;
    paintState();               // 로그인·오프라인 상태만 바꾸고 화면은 그대로 둔다
  }
  // 통신이 끊겼거나 로그인 전이면 건너뛴다 — 다시 붙으면 처음부터 다시 받는다(boot.js)
  if (!cut) await refreshEdits();
  return ok;
}

/** 내 계정에서 고친 자료를 다시 본다(바뀌었을 때만 받는다 — 30초마다 · 돌아올 때 boot.js). 바뀌면 true. */
export async function refreshEdits() {
  try {
    const { edits, me, changed } = await kbedits.read();
    if (!changed) return false;
    // 내 정보 — 나중에 고친 쪽. 예전 판이 계정 파일에서 빼먹었으면 이 기기 것을 다시 올린다
    const mm = kbedits.mergeMe(_me, me);
    const meCh = JSON.stringify(mm.me) !== JSON.stringify(_me);
    if (meCh) { _me = mm.me; await store.put("data", "kbMe", _me); }
    if (mm.push) kbedits.saveMe(_me, _me.at || null).catch(() => {});
    if (JSON.stringify(edits) === JSON.stringify(_edits) && !meCh) return false;
    _edits = edits;
    await store.put("data", "kbEdits", edits);
    setItems();                 // 보고 있던 자료도 새 내용으로(고치는 중이면 그대로)
    return true;
  } catch (e) {
    return false;               // 로그인 전 · 오프라인 — 저장본으로 계속 보인다
  }
}

// 자료의 열쇠 — 제목(같은 제목이 둘이면 몇 번째인지). 주소 #/kb/N 의 N 은 목록이 바뀌면 다른 자료가 되므로,
// 열어 둔 자료 · 고치는 자료는 이 열쇠로 기억한다(v1.83 — 여는 사이 목록이 바뀌면 다른 자료가 열리거나 고쳐졌다).
const keyAt = (i) => {
  const it = _items[i];
  return it ? `${it.title}\u0000${_items.slice(0, i).filter((x) => x.title === it.title).length}` : "";
};
const indexOfKey = (key) => (key ? _items.findIndex((_x, i) => keyAt(i) === key) : -1);
const faceOf = (it) => (it ? JSON.stringify([it.title, it.category, it.finance, it.body, !!it._local, !!it._stale,
                                             (it.files || []).map((f) => f.id)]) : "");

function setItems() {
  const openKey = keyAt(curIndex()), was = faceOf(_items[curIndex()]);
  // 본문의 {내 팩스|기본값} 자리를 내 정보로 채워 보여 준다 — 찾기·복사도 채운 글로. 고칠 때는 _src(자리 그대로).
  const items = kbedits.overlay(_shared, _edits).map((it) => {
    const body = kbedits.fillMe(it.body, _me);
    return body === it.body ? { ...it, _src: it } : { ...it, body, _src: it, _filled: true };
  });
  _items = items;
  _idx = kb.index(items);
  if (!(router.current() && router.current().path.startsWith("/kb"))) return;
  const busy = !!($("#kbeditor") || $("#kbmeform"));
  if (openKey) {
    const i = indexOfKey(openKey);
    if (i < 0) {                             // 보던 자료가 없어졌다 — 고치는 중이면 화면은 그대로 둔다
      router.replace("/kb");
      if (!busy && $("#kbdetail")) {
        releaseAttachments();
        render($("#kbdetail"), HELLO);
        if ($("#kbsplit")) $("#kbsplit").classList.remove("detail");
      }
    } else {
      if (i !== curIndex()) router.replace("/kb/" + i);
      if (!busy && $("#kbback") && faceOf(_items[i]) !== was) showDetail(i);
    }
  }
  paintCats();
  paintList();
}

export async function screen(m) {
  markTab("/kb");
  const ui = await store.ui();
  _q = ui.kbQuery || "";
  _cat = ui.kbCat || "";
  // 모양은 업무자료검색 웹(kbsearch)과 같게(v1.35.3) — 왼쪽 흰 카드(검색칸 · 분류 칩(건수) · 두 줄 목록 · 아래 건수),
  // 오른쪽 흰 카드(고르기 전엔 안내 · 고르면 머리(분류 글자) · 꼬리표 · 본문 상자 · 단추).
  setBody(html`
    <div class="split kbv" id="kbsplit">
      <div class="left">
        <div class="kbcard">
          <label class="kbsearch">
            ${raw(SEARCH_ICON)}
            <input id="kbq" type="search" placeholder="캐피탈·서류·연락처 검색 (초성도 됩니다)"
                   value="${_q}" autocomplete="off" enterkeyhint="search" aria-label="검색">
            <kbd class="hotkey" aria-hidden="true">/</kbd>
          </label>
          <div class="kbchips" id="kbcats" role="toolbar" aria-label="분류"></div>
          <ul class="kblist" id="kblist" aria-live="polite"></ul>
          <div class="kbfoot" id="kbfoot"><span class="dot"></span><span id="kbfoottext">자료를 받는 중…</span>
            <button class="kbmebtn" id="kbme" title="자료 본문의 '내 팩스' 자리에 들어갈 내 정보">내 정보</button></div>
        </div>
      </div>
      <div class="right"><div class="pane kbright" id="kbdetail">${raw(HELLO)}</div></div>
    </div>`);
  attach($("#kbsplit"), "kb");

  const input = $("#kbq");
  const run = () => {
    _q = input.value;
    store.ui({ kbQuery: _q });
    paintList();
  };
  input.addEventListener("input", () => {
    clearTimeout(_timer);
    _timer = setTimeout(run, SEARCH_DELAY);
  });
  input.addEventListener("compositionend", () => { clearTimeout(_timer); run(); });

  $("#kbme").onclick = () => openMe();
  // PC 에서 '/' 를 누르면 검색칸으로(업무자료검색 웹과 같다) — 다른 칸에 쓰는 중이면 그대로
  if (!_slashBound) {
    _slashBound = true;
    document.addEventListener("keydown", (e) => {
      if (e.key !== "/" || e.ctrlKey || e.metaKey || e.altKey) return;
      const t = e.target;
      if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return;
      const q = $("#kbq");
      if (!q) return;
      e.preventDefault();
      q.focus();
      q.select();
    });
  }
  if (!_marksLoaded) await loadMarks();
  paintCats();
  paintList();
  if (!_items.length) await load();
  // 상세 경로면 그 항목을 연다
  const i = m && m[1] !== undefined ? parseInt(m[1], 10) : -1;
  if (i >= 0) showDetail(i);
}

function paintCats() {
  const box = $("#kbcats");
  if (!box) return;
  const count = (c) => _items.filter((it) => (it.category || "") === c).length;
  const used = kb.CATEGORIES.filter((c) => count(c));
  // 정해 둔 분류 밖의 것도 칩으로(업무자료검색 웹과 같다 — 예전엔 빠져서 그 자료는 '전체' 에서만 보였다)
  const extra = [...new Set(_items.map((it) => it.category || "").filter((c) => c && !used.includes(c)))];
  const cats = ["", ...used, ...extra];
  // 내 계정에서 고친 자료가 있으면 그것만 모아 보는 단추(v1.32)
  const mine = _items.filter((it) => it._local).length;
  if (mine) cats.push(MINE);
  else if (_cat === MINE) _cat = "";
  if (_cat && !cats.includes(_cat)) _cat = "";
  render(box, cats.map((c) =>
    html`<button data-cat="${c}" aria-pressed="${String(c === _cat)}"${raw(c === MINE ? ' class="mine"' : "")}>${
      c === MINE ? "내가 고친 것" : c || "전체"}<span class="n">${String(
      c === MINE ? mine : c ? count(c) : _items.length)}</span></button>`
  ).join(""));
  for (const b of $$("#kbcats button")) {
    b.onclick = () => {
      _cat = b.dataset.cat;
      store.ui({ kbCat: _cat });
      paintCats();
      paintList();
    };
  }
}

function paintList() {
  const el = $("#kblist");
  if (!el) return;
  let hits = _cat === MINE ? kb.search(_idx, _q, "").filter((it) => it._local) : kb.search(_idx, _q, _cat);
  if (!_q.trim() && !_cat) hits = arrange(hits);
  paintFoot();
  if (!hits.length) {
    render(el, html`<li class="empty-row">${raw(_items.length
      ? "찾는 자료가 없습니다.<br>다른 말이나 초성으로 찾아 보세요." : "자료를 불러오는 중입니다…")}</li>`);
    return;
  }
  const cur = curIndex();
  render(el, hits.map((it) => {
    const i = _items.indexOf(it);
    const fin = (it.finance || "").trim() === (it.title || "").trim() ? "" : it.finance;
    const sub = [fin, it.category].filter(Boolean).join(" · ");
    const mk = markOf(it);
    const clip = (it.files || []).length ? `<span class="clip" title="첨부 있음">${CLIP_ICON}</span>` : "";
    return html`<li><button class="row" data-i="${i}" aria-current="${String(i === cur)}">
        <span class="av ${colorOf(it.category)}" aria-hidden="true">${initial(it.category)}</span>
        <span class="tx"><span class="t">${raw(mk ? `<span class="mk fav">${mk}</span>` : "")}${it.title}</span>${raw(
          sub || it._local ? `<span class="s">${esc2(sub)}${it._local ? '<i class="minepill">내 계정에서 고침</i>' : ""}</span>` : "")}</span>
        ${raw(clip)}</button></li>`;
  }).join(""));
  for (const b of $$("#kblist button.row")) {
    b.onclick = () => router.go("/kb/" + b.dataset.i);
  }
}
const esc2 = (s) => String(s).replace(/[&<>"]/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

// 분류마다 색 — 업무자료검색 웹과 같은 짝(v1.35.3)
const COLORS = { "심사서류": "violet", "캐피탈": "blue", "전자약정": "green",
                 "연락처": "orange", "진행절차": "pink", "기타": "gray" };
const colorOf = (cat) => "c-" + (COLORS[cat] || "gray");
const initial = (cat) => (cat || "자").trim().charAt(0) || "자";
const SEARCH_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6"/><path d="M15 15l5 5"/></svg>';
const CLIP_ICON = '<svg viewBox="0 0 24 24"><path d="M20 11.5 12.2 19.3a5 5 0 0 1-7.1-7.1l8.1-8.1a3.3 3.3 0 0 1 4.7 4.7l-8 8a1.7 1.7 0 0 1-2.4-2.4l7.3-7.3"/></svg>';
const COPY_ICON = '<svg viewBox="0 0 24 24"><rect x="8.5" y="8.5" width="11" height="11" rx="2.5"/><path d="M15.5 8.5V6a1.5 1.5 0 0 0-1.5-1.5H6A1.5 1.5 0 0 0 4.5 6v8A1.5 1.5 0 0 0 6 15.5h2.5"/></svg>';
const EDIT_ICON = '<svg viewBox="0 0 24 24"><path d="M4 20h4L19 9a2.8 2.8 0 0 0-4-4L4 16v4Z"/><path d="m13.5 6.5 4 4"/></svg>';
const HELLO = `<div class="hello">
  <span class="hello-icon" aria-hidden="true">${SEARCH_ICON}</span>
  <h2>찾을 자료를 골라 주세요</h2>
  <p>왼쪽 목록에서 고르면 본문과 첨부가 여기에 보입니다.<br>초성으로도 찾을 수 있어요 — 예: <b>ㄱㅇ ㅅㅅㅅㄹ</b></p>
</div>`;
let _slashBound = false;

/** 지금 열어 둔 자료(주소 #/kb/N) — 목록에서 그 줄을 칠한다. */
function curIndex() {
  const c = router.current();
  const m = c && c.path.match(/^\/kb\/(\d+)$/);
  return m ? parseInt(m[1], 10) : -1;
}

/** 목록 아래 한 줄 — 자료 몇 건 · 언제 받았는지. */
async function paintFoot() {
  const el = $("#kbfoot");
  if (!el) return;
  const at = await store.get("meta", "kbSyncedAt");
  const t = $("#kbfoottext");
  if (!t) return;
  if (!_items.length) { el.classList.remove("live"); t.textContent = "자료를 받는 중…"; return; }
  const when = at ? new Date(at).toLocaleTimeString("ko-KR", { hour: "numeric", minute: "2-digit" }) : "";
  el.classList.add("live");
  t.textContent = `업무자료 ${_items.length}건` + (when ? ` · ${when} 받음` : "");
}

export function showDetail(i) {
  const it = _items[i];
  const box = $("#kbdetail");
  const split = $("#kbsplit");
  if (!it || !box) return;
  const key = keyAt(i);
  const again = () => { const j = indexOfKey(key); if (j >= 0) showDetail(j); };
  if (split) split.classList.add("detail");
  const fin = (it.finance || "").trim() === (it.title || "").trim() ? "" : it.finance;
  for (const b of $$("#kblist button.row")) b.setAttribute("aria-current", String(+b.dataset.i === i));
  render(box, html`
    <button class="chip backbtn" id="kbback">← 목록</button>
    <div class="dhead">
      <span class="av ${colorOf(it.category)}" aria-hidden="true">${initial(it.category)}</span>
      <div>
        <h2>${it.title}</h2>
        <div class="tags">
          ${raw(it.category ? `<span class="tag ${colorOf(it.category)}">${esc2(it.category)}</span>` : "")}
          ${raw(fin ? `<span class="tag plain">${esc2(fin)}</span>` : "")}
          ${raw(it._local ? '<span class="tag edited">공통 · 내 계정에서 고침</span>' : '<span class="tag plain">회사 공통</span>')}
        </div>
      </div>
    </div>
    ${raw(it._local ? `<p class="note" id="kbmine">회사 공통 · 내 계정에서 고침 — 나만 보입니다</p>` : "")}
    ${raw(it._stale ? `<p class="note">회사에서 이 자료를 새로 고쳤습니다. 새 내용으로 바꾸려면 [회사 자료로 되돌리기] 를 누르세요.</p>` : "")}
    ${raw(it.body.includes("〔내 ") ? `<p class="note">내 정보가 비어 있는 자리가 있어요.
      <button class="chip" id="kbmego">내 정보 적기</button></p>` : "")}
    <div id="kbbodybox">${raw(kb.bodyToHtml(it.body))}</div>
    <div class="kbacts">
      <button class="kbbtn primary" id="kbcopy" ${(it.body || "").trim() ? "" : "disabled"}>${raw(COPY_ICON)}<span>본문 복사</span></button>
      <button class="kbbtn" id="kbfav" aria-pressed="${String(_favs.includes(it.title))}"
              title="즐겨찾기에 넣으면 검색어 없이 볼 때 목록 맨 위에 둡니다">${_favs.includes(it.title) ? "★ 즐겨찾기" : "☆ 즐겨찾기"}</button>
      <button class="kbbtn" id="kbedit" title="회사 자료는 그대로 두고 내 계정에서만 고칩니다">${raw(EDIT_ICON)}<span>내 계정에서만 고치기</span></button>
      ${raw(it._local ? `<button class="kbbtn" id="kbrevert">회사 자료로 되돌리기</button>` : "")}
    </div>
    ${raw(attachHtml(it.files || []))}
    <div id="kbview"></div>`);
  paintAttachments(it.files || []);
  const fv = $("#kbfav");
  if (fv) fv.onclick = async () => {
    const on = await toggleFav(it);
    fv.textContent = on ? "★ 즐겨찾기" : "☆ 즐겨찾기";
    fv.setAttribute("aria-pressed", String(on));
    paintList();
  };
  const ed = $("#kbedit");
  if (ed) ed.onclick = () => openEditor(it, again);
  const mg = $("#kbmego");
  if (mg) mg.onclick = () => openMe(again);
  const rv = $("#kbrevert");
  if (rv) rv.onclick = () => saveMine(it, again, null);
  const back = $("#kbback");
  if (back) back.onclick = () => { split.classList.remove("detail"); router.go("/kb"); };
  const copy = (text, btn) => {
    navigator.clipboard.writeText(text).then(() => {
      btn.textContent = "복사됨 ✓";
      setTimeout(() => { btn.textContent = btn.dataset.t; }, 1200);
    }).catch(() => { btn.textContent = "복사 실패"; });
  };
  const c1 = $("#kbcopy");
  if (c1) {
    const lb = $("span", c1) || c1;
    lb.dataset.t = lb.textContent;
    c1.onclick = () => copy(it.body, lb);
  }
  // 체크리스트는 자료검색에 보여 주지 않는다(PC 와 같게) — 고객관리 서류 체크의 재료로만 쓴다
}

// ---------------------------------------------------------------- 내 계정에서만 고치기(v1.30)
//
// 회사 공통 자료를 나만 바꿔 쓴다(예: 팩스번호를 내 것으로). 이 기기가 아니라 **내 구글 계정**에
// 저장되어(kb_edits.json) PC 일정관리기·업무자료검색에도 그대로 보인다. 회사 자료·다른 사람 화면은 그대로다.
async function openEditor(it, again) {
  const box = $("#kbbodybox");
  if (!it || !box) return;
  const who = (await store.account()) || "";
  const src = it._src || it;          // 고칠 때는 {내 팩스} 자리를 채우기 전의 글
  render(box, html`
    <div id="kbeditor">
      <p class="kbhead">내 계정에서만 고치기 — 나만 보입니다</p>
      <textarea id="kbbody" class="bigin" rows="14" style="width:100%;box-sizing:border-box">${src.body || ""}</textarea>
      ${raw(String(src.body || "").includes("{내 ") ? `<p class="s" style="color:var(--sub)">{내 팩스} 같은 자리는
        [내 정보] 에 적은 값으로 바뀌어 보입니다 — 그대로 두면 됩니다.</p>` : "")}
      <p class="kbhead" style="margin-top:12px">체크리스트 <span class="s" style="color:var(--sub);font-weight:400">— 한 줄에
        하나(고객관리 서류 체크에 쓰입니다)</span></p>
      <textarea id="kbcheck" class="bigin" rows="5" style="width:100%;box-sizing:border-box">${(src.checklist || []).join("\n")}</textarea>
      <p class="s" style="color:var(--sub)">저장하면 내 구글 계정${who ? `(${who})` : ""}으로 PC 일정관리기·업무자료검색에도
        반영됩니다. 회사 자료와 다른 사람 화면은 그대로입니다.</p>
      <p><button class="chip" id="kbsave">저장</button> <button class="chip" id="kbcancel">취소</button>
         <span class="s" id="kbmsg" style="color:var(--sub)"></span></p>
    </div>`);
  const ta = $("#kbbody");
  if (ta) ta.focus();
  $("#kbcancel").onclick = again;
  $("#kbsave").onclick = () => saveMine(it, again, $("#kbbody").value, $("#kbcheck").value);
}

// ---------------------------------------------------------------- 내 정보(v1.32)
//
// 회사 자료 본문에 관리자가 {내 팩스|0504-…} 같은 자리를 넣어 두면, 여기 적은 값이 그 자리에 들어가 보인다
// (직원마다 팩스번호가 달라 자료마다 따로 고치던 것을 한 번에). 내 구글 계정에 저장되어 PC 에도 똑같이 보인다.
async function openMe(again = null) {
  const box = $("#kbdetail");
  const split = $("#kbsplit");
  if (!box) return;
  if (split) split.classList.add("detail");
  const who = (await store.account()) || "";
  const types = { fax: "tel", phone: "tel", email: "email", name: "text" };
  render(box, html`
    <button class="chip backbtn" id="kbback">← 목록</button>
    <div id="kbmeform">
      <h2 style="margin:10px 0 2px">내 정보</h2>
      <p class="s" style="color:var(--sub);margin:0 0 12px">여기 적어 두면 자료 본문의 '내 팩스' 같은 자리에
        저절로 들어갑니다. 나만 보이고, 내 구글 계정${who ? `(${who})` : ""}으로 PC 에도 반영됩니다.</p>
      ${raw(kbedits.ME_FIELDS.map(([k, label]) => `<p style="margin:0 0 10px"><label class="flab" for="kbme_${k}">${label}</label>
        <input id="kbme_${k}" class="bigin" type="${types[k]}" maxlength="80" autocomplete="off"
               style="width:100%;box-sizing:border-box" value="${esc2(_me[k] || "")}"></p>`).join(""))}
      <p><button class="primary" id="kbmesave">저장</button> <button class="chip" id="kbmecancel">취소</button>
         <span class="s" id="kbmemsg" style="color:var(--sub)"></span></p>
    </div>`);
  const done = () => {
    if (again) again();
    else { if (split) split.classList.remove("detail"); render(box, ""); }
  };
  $("#kbback").onclick = done;
  $("#kbmecancel").onclick = done;
  $("#kbmesave").onclick = async () => {
    const vals = {};
    for (const [k] of kbedits.ME_FIELDS) vals[k] = $("#kbme_" + k).value;
    const btn = $("#kbmesave");
    const msg = $("#kbmemsg");
    btn.disabled = true;
    msg.textContent = "내 계정에 저장하는 중…";
    try {
      _me = await kbedits.saveMe(vals);
      await store.put("data", "kbMe", _me);
      setItems();
      done();
      toast("내 정보를 저장했어요 — 자료 본문과 PC 에도 반영됩니다.");
    } catch (e) {
      btn.disabled = false;
      msg.textContent = "저장하지 못했습니다 — " + (e instanceof sheets.NeedSignIn ? "구글 로그인이 필요합니다."
        : e instanceof sheets.Offline ? "인터넷에 연결되지 않았습니다." : (e && e.message) || "잠시 뒤 다시 해 주세요.");
    }
  };
}

async function saveMine(it, again, body, checklist = undefined) {
  if (!it) return;
  const src = it._src || it;          // 내 정보를 채우기 전의 것(채운 글을 원본으로 삼으면 자리가 사라진다)
  const msg = $("#kbmsg");
  const lines = (v) => (Array.isArray(v) ? v : String(v || "").split("\n")).map((x) => String(x).trim()).filter(Boolean);
  const sameCheck = checklist === undefined || JSON.stringify(lines(checklist)) === JSON.stringify(lines(src.checklist));
  // 고친 것이 없으면 계정에 쓰지 않는다(v1.31.3) — 예전엔 그대로 [저장] 해도 '되돌림' 기록을 계정에 남겼다
  if (body !== null && kbedits.norm(body) === kbedits.norm(src.body) && sameCheck) {
    again();
    toast("바뀐 내용이 없어요.");
    return;
  }
  const btns = [$("#kbsave"), $("#kbrevert")].filter(Boolean);
  for (const b of btns) b.disabled = true;
  if (msg) msg.textContent = "내 계정에 저장하는 중…";
  try {
    _edits = body === null ? await kbedits.revert(src) : await kbedits.save(src, body, sameCheck ? undefined : checklist);
    await store.put("data", "kbEdits", _edits);
    setItems();
    again();
    toast(body === null ? "회사 자료로 되돌렸어요 — PC 에도 반영됩니다."
                        : "내 계정에 저장했어요 — PC 일정관리기·업무자료검색에도 반영됩니다.");
  } catch (e) {
    for (const b of btns) b.disabled = false;
    const why = e instanceof sheets.NeedSignIn ? "구글 로그인이 필요합니다."
      : e instanceof sheets.Offline ? "인터넷에 연결되지 않았습니다."
      : (e && e.message) || "저장하지 못했습니다.";
    if (msg) msg.textContent = "저장하지 못했습니다 — " + why;
    else toast("저장하지 못했습니다 — " + why, { tone: "bad" });
  }
}

// ---------------------------------------------------------------- 첨부(그림·PDF)
//
// PC 앱이 자료에 붙여 둔 그림·PDF. 그림은 바로 보이고, [크게] 로 확대·PDF 장 넘기기,
// [보내기] 로 폰의 공유 창(카카오톡 고르기)에 넘긴다. 공유를 못 하는 브라우저면
// [저장] 으로 내려받는다.
let _att = { urls: [], blobs: new Map(), view: null };

function releaseAttachments() {
  for (const u of _att.urls) URL.revokeObjectURL(u);
  if (_att.view) _att.view.close();
  _att = { urls: [], blobs: new Map(), view: null };
}

export function attachHtml(files) {
  if (!files.length) return "";
  const cards = files.map((f, i) => {
    const pdf = drive.isPdf(f.name);
    return `<div class="attcard" data-k="${i}">
        <button class="attthumb" data-act="open" aria-label="${esc2(f.name)} 크게 보기">${pdf
          ? '<span class="attpdf">PDF</span>'
          : `<img class="attimg" alt="${esc2(f.name)}">`}</button>
        <span class="attname">${esc2(f.name)}</span>
        <span class="attbtns">
          <button class="chip" data-act="open">크게</button>
          <button class="chip" data-act="send">보내기</button>
        </span>
      </div>`;
  }).join("");
  return `<p class="kbhead">첨부 (${files.length})</p><div class="kbatt" id="kbatt">${cards}</div>`;
}

const canShareFiles = () => {
  try {
    return typeof navigator.share === "function" && typeof navigator.canShare === "function"
      && navigator.canShare({ files: [new File(["x"], "x.png", { type: "image/png" })] });
  } catch (e) { return false; }
};

async function blobOf(f) {
  if (_att.blobs.has(f.id)) return _att.blobs.get(f.id);
  // 받는 중이면 그 받기를 같이 기다린다(작은 그림을 받는 사이 [크게] 를 눌러도 두 번 받지 않게)
  const att = _att;
  if (!att.wait) att.wait = new Map();
  if (att.wait.has(f.id)) return att.wait.get(f.id);
  const p = (async () => {
    let b = null;
    try { b = await drive.download(f.id); } catch (e) { b = null; }
    if (b) att.blobs.set(f.id, b);
    att.wait.delete(f.id);
    return b;
  })();
  att.wait.set(f.id, p);
  return p;
}

function paintAttachments(files) {
  releaseAttachments();
  const box = $("#kbatt");
  if (!box || !files.length) return;
  if (!canShareFiles()) {
    for (const b of $$('button[data-act="send"]', box)) b.textContent = "저장";
  }
  files.forEach(async (f, i) => {
    const card = $(`.attcard[data-k="${i}"]`, box);
    if (!card) return;
    card.onclick = (e) => {
      const act = e.target.closest("[data-act]");
      if (!act) return;
      if (act.dataset.act === "open") openViewer(files, i, true);
      else onAttach(f, act.dataset.act, act);
    };
    if (drive.isPdf(f.name)) return;
    const img = $(".attimg", card);
    const b = await blobOf(f);
    if (b) {
      const u = URL.createObjectURL(b);
      _att.urls.push(u);
      img.src = u;
    } else {
      // 로그인이 안 됐거나 못 받으면 — 공개 첨부는 드라이브 작은 그림으로라도 보여 준다
      img.src = `https://drive.google.com/thumbnail?id=${encodeURIComponent(f.id)}&sz=w800`;
    }
  });
}

// [크게] — 확대 보기. 같은 자료의 첨부가 여럿이면 그 안에서 ◀ ▶ · ← → · 밀기로 넘긴다
// (예전엔 닫고 다음 카드의 [크게] 를 다시 눌러야 했다).
let _navSeq = 0;

function mountAt(files, i, blob, pending) {
  const box = $("#kbview");
  if (!box) return;
  const f = files[i];
  if (_att.view) _att.view.close();
  _att.view = viewer.mount(box, {
    blob, pending, name: f.name, isPdf: drive.isPdf(f.name), driveUrl: drive.openInDrive(f.id),
    nav: { pos: i, count: files.length, go: (j) => openViewer(files, j, false) },
  });
  _att.view.onClose(() => {
    _navSeq++;                       // 받는 중이던 것이 뒤늦게 다시 열지 않게
    if (_att.view) _att.view.close();
    _att.view = null;
    render(box, "");
  });
}

async function openViewer(files, i, first) {
  const f = files[i];
  if (!f || !$("#kbview")) return;
  const seq = ++_navSeq;
  const gen = _att;                  // 다른 자료로 옮기면 _att 가 새것이 된다
  let b = _att.blobs.get(f.id) || null;
  if (!b) {
    if (!first) mountAt(files, i, null, true);      // '받는 중' — 다 받으면 그 자리에 뜬다
    b = await blobOf(f);
    if (seq !== _navSeq || gen !== _att) return;   // 그사이 다른 첨부·자료로 옮겼다
  }
  if (!b && first) { window.open(drive.openInDrive(f.id), "_blank", "noopener"); return; }
  mountAt(files, i, b, false);
  if (first) $("#kbview").scrollIntoView({ block: "start", behavior: "smooth" });
  // 옆 첨부를 미리 받아 둔다(그림은 카드가 이미 받는다 — PDF 도 기다리지 않게)
  for (const j of [i + 1, i - 1]) if (files[j]) blobOf(files[j]);
}

async function onAttach(f, act, btn) {
  const b = await blobOf(f);
  // 보내기 — 폰의 공유 창으로(카카오톡을 고르면 그 대화로 간다)
  if (!b) {
    btn.textContent = "받지 못함";
    setTimeout(() => { btn.textContent = canShareFiles() ? "보내기" : "저장"; }, 1500);
    return;
  }
  const type = b.type || f.mime || (drive.isPdf(f.name) ? "application/pdf" : "image/png");
  const file = new File([b], f.name, { type });
  if (canShareFiles() && navigator.canShare({ files: [file] })) {
    try { await navigator.share({ files: [file], title: f.name }); } catch (e) { /* 닫음 */ }
    return;
  }
  const a = document.createElement("a");
  const u = URL.createObjectURL(b);
  _att.urls.push(u);
  a.href = u;
  a.download = f.name;
  document.body.appendChild(a);
  a.click();
  a.remove();
}
