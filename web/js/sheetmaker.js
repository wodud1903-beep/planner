// 고객관리 시트 만들기(v1.47) — 빈 고객관리리스트(틀)를 내 구글 드라이브에 새 시트로. PC 의 planner/sheet_maker.py 와 같다.
// 드라이브 '사본 만들기' 대신 시트 API 로: 새 시트를 만들고 → 탭을 하나씩 복사(copyTo)해 바로 원래 이름으로 →
// 빈 첫 탭 지우기 · 순서 · 숨김 · '수정 금지' 경고 보호 → 수식을 틀 그대로 다시 적기(아직 없던 탭을 참조해 #REF! 가 된 것 바로잡기).
import { SHEETS_API, CUSTOMER_TEMPLATE_ID } from "./config.js";
import { request } from "./sheets.js";

export const TITLE = "고객관리리스트";
export const CHUNK = 400;

export function colLetter(c) {
  let s = "";
  c += 1;
  while (c) { const r = (c - 1) % 26; s = String.fromCharCode(65 + r) + s; c = Math.floor((c - 1) / 26); }
  return s;
}
export const a1 = (title, row, col) => `'${title.replace(/'/g, "''")}'!${colLetter(col)}${row + 1}`;

/** spreadsheets.get(includeGridData) → {탭: [[줄, 칸, 수식]]} */
export function formulasOf(grid) {
  const out = {};
  for (const sh of (grid && grid.sheets) || []) {
    const title = (sh.properties || {}).title || "";
    const cells = [];
    for (const blk of sh.data || []) {
      const r0 = blk.startRow || 0, c0 = blk.startColumn || 0;
      (blk.rowData || []).forEach((row, i) => ((row && row.values) || []).forEach((v, j) => {
        const f = ((v || {}).userEnteredValue || {}).formulaValue;
        if (f) cells.push([r0 + i, c0 + j, f]);
      }));
    }
    out[title] = cells;
  }
  return out;
}

const escRe = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
export function refersTo(formula, title) {
  if (formula.includes(`'${title.replace(/'/g, "''")}'!`)) return true;
  return new RegExp(`(?:^|[^\\w가-힣.])${escRe(title)}!`).test(formula);   // 뒤돌아보기는 옛 아이폰이 못 읽는다
}
/** 다른 탭이 참조하는 탭을 먼저 — 나머지는 원래 순서대로. */
export function copyOrder(titles, forms) {
  const used = titles.filter((t) => Object.entries(forms)
    .some(([o, cells]) => o !== t && cells.some(([, , f]) => refersTo(f, t))));
  return used.concat(titles.filter((t) => !used.includes(t)));
}

const q = (o) => Object.entries(o).map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join("&");

/** 새 고객관리 시트를 만든다 → {id, tab, title, url}. step(글) 로 단계마다 알린다. */
export async function make(title = "", step = () => {}, req = request) {
  const T = CUSTOMER_TEMPLATE_ID;
  step("빈 고객관리 틀을 읽는 중…");
  const meta = await req(`${SHEETS_API}/${T}?` + q({ fields:
    "properties(title,locale,timeZone),sheets(properties(sheetId,title,index,hidden),protectedRanges(range,warningOnly,description))" }));
  const props = ((meta && meta.sheets) || []).map((s) => s.properties || {})
    .sort((a, b) => (a.index || 0) - (b.index || 0));
  if (!props.length) throw new Error("빈 고객관리 틀에 탭이 없습니다.");
  const titles = props.map((p) => p.title || "");
  const grid = await req(`${SHEETS_API}/${T}?` + q({ includeGridData: "true", fields:
    "sheets(properties(title),data(startRow,startColumn,rowData(values(userEnteredValue(formulaValue)))))" }));
  const forms = formulasOf(grid);

  step("내 구글 드라이브에 새 시트를 만드는 중…");
  const tp = (meta && meta.properties) || {};
  const name = (title || TITLE).trim() || TITLE;
  const body = { properties: { title: name } };
  if (tp.locale) body.properties.locale = tp.locale;
  if (tp.timeZone) body.properties.timeZone = tp.timeZone;
  const made = await req(SHEETS_API, body);
  const id = made && made.spreadsheetId;
  if (!id) throw new Error("새 시트를 만들지 못했습니다.");
  const firstGid = (((made.sheets || [])[0] || {}).properties || {}).sheetId || 0;

  const byTitle = Object.fromEntries(props.map((p) => [p.title || "", p]));
  const gid = {};
  const order = copyOrder(titles, forms);
  for (let k = 0; k < order.length; k++) {
    const t = order[k];
    step(`탭 옮기는 중… (${k + 1}/${order.length}) ${t}`);
    const src = byTitle[t];
    const cp = await req(`${SHEETS_API}/${T}/sheets/${src.sheetId || 0}:copyTo`, { destinationSpreadsheetId: id });
    gid[src.sheetId || 0] = cp.sheetId;
    await req(`${SHEETS_API}/${id}:batchUpdate`, { requests: [{ updateSheetProperties: {
      properties: { sheetId: cp.sheetId, title: t }, fields: "title" } }] });
  }

  step("탭 순서 · 보호 설정을 맞추는 중…");
  const reqs = [{ deleteSheet: { sheetId: firstGid } }];
  for (const p of props) {
    reqs.push({ updateSheetProperties: { properties: { sheetId: gid[p.sheetId || 0], index: p.index || 0,
      hidden: !!p.hidden }, fields: "index,hidden" } });
  }
  const seen = new Set();
  for (const sh of (meta.sheets || [])) {
    for (const pr of sh.protectedRanges || []) {
      const rg = { ...(pr.range || {}) };
      if (!pr.warningOnly || !(rg.sheetId in gid)) continue;      // 편집자를 정한 보호는 옮기지 않는다
      rg.sheetId = gid[rg.sheetId];
      const key = JSON.stringify(Object.keys(rg).sort().map((k) => [k, rg[k]]));
      if (seen.has(key)) continue;
      seen.add(key);
      reqs.push({ addProtectedRange: { protectedRange: { range: rg, warningOnly: true,
        description: pr.description || "" } } });
    }
  }
  await req(`${SHEETS_API}/${id}:batchUpdate`, { requests: reqs });

  const data = [];
  for (const t of titles) for (const [r, c, f] of forms[t] || []) data.push({ range: a1(t, r, c), values: [[f]] });
  for (let i = 0; i < data.length; i += CHUNK) {
    step(`수식 맞추는 중… (${Math.min(i + CHUNK, data.length)}/${data.length})`);
    await req(`${SHEETS_API}/${id}/values:batchUpdate`,
      { valueInputOption: "USER_ENTERED", data: data.slice(i, i + CHUNK) });
  }
  step("다 만들었습니다");
  return { id, tab: titles[0], title: name, url: `https://docs.google.com/spreadsheets/d/${id}/edit` };
}
