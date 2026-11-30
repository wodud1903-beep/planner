"""고객관리 시트 만들기(v1.47) — 빈 고객관리리스트(지점장이 정한 틀)를 내 구글 드라이브에 새로 만든다.

지점장: "비로그인 및 처음 로그인한 사람은 고객관리 시트 기본 주소는 그대로 두고 '고객관리시트 만들기' 를 추가해 줘.
빈 고객관리리스트 파일의 사본을 만들어 개개인의 고객관리리스트 파일을 만들고, 만들면 일정관리기 고객관리시트
주소를 자동으로 넣어 줘."

드라이브의 '사본 만들기' 는 드라이브 전체 권한이 있어야 한다(우리는 그 권한을 받지 않는다 — sheet_backup 과 같다).
그래서 Sheets 로 만든다.
  1. 틀의 탭 · 수식 · 보호 범위를 읽는다.
  2. 새 스프레드시트를 만들고(지역 · 시간대도 틀과 같게) 탭을 하나씩 복사(sheets.copyTo)한 뒤 바로 원래 이름으로
     바꾼다 — 다른 탭을 참조받는 탭(고객센터 등)부터.
  3. 처음 생긴 빈 탭을 지우고 탭 순서 · 숨김을 틀과 같게, '수정 금지' 경고 보호도 다시 건다.
  4. 수식을 틀 그대로 다시 적는다 — 탭을 하나씩 옮기는 동안 아직 없던 탭을 참조한 수식이 #REF! 로 바뀌었을 수 있다.
서식 · 드롭다운 · 조건부 서식 · 열 너비 · 고정 줄은 copyTo 가 그대로 옮긴다.
"""

from __future__ import annotations

import re

from . import config, sheets

TITLE = "고객관리리스트"
CHUNK = 400                      # 수식 다시 적기 — 한 번에 보내는 칸 수


def _http():
    from . import net
    return net.http()


def col_letter(c: int) -> str:
    """0 → A, 25 → Z, 26 → AA."""
    s = ""
    c += 1
    while c:
        c, r = divmod(c - 1, 26)
        s = chr(65 + r) + s
    return s


def a1(title: str, row: int, col: int) -> str:
    """'탭'!B7 — 탭 이름의 작은따옴표는 두 번 적는다."""
    return "'" + title.replace("'", "''") + "'!" + col_letter(col) + str(row + 1)


def formulas_of(grid: dict) -> dict:
    """spreadsheets.get(includeGridData) 결과 → {탭 이름: [(줄, 칸, 수식)]}."""
    out: dict = {}
    for sh in (grid or {}).get("sheets", []) or []:
        title = ((sh.get("properties") or {}).get("title") or "")
        cells = []
        for blk in sh.get("data", []) or []:
            r0, c0 = int(blk.get("startRow", 0) or 0), int(blk.get("startColumn", 0) or 0)
            for i, row in enumerate(blk.get("rowData", []) or []):
                for j, v in enumerate((row or {}).get("values", []) or []):
                    f = ((v or {}).get("userEnteredValue") or {}).get("formulaValue")
                    if f:
                        cells.append((r0 + i, c0 + j, f))
        out[title] = cells
    return out


def refers_to(formula: str, title: str) -> bool:
    """수식이 그 탭을 참조하는가 — '탭'!… 또는 탭!…"""
    if ("'" + title.replace("'", "''") + "'!") in formula:
        return True
    return bool(re.search(r"(?<![\w가-힣.])" + re.escape(title) + r"!", formula))


def copy_order(titles: list, formulas: dict) -> list:
    """다른 탭이 참조하는 탭을 먼저 — 나머지는 원래 순서대로."""
    used = [t for t in titles
            if any(refers_to(f, t) for o, cells in formulas.items() if o != t for _r, _c, f in cells)]
    return used + [t for t in titles if t not in used]


def make(auth, title: str = "", progress=None) -> dict:
    """새 고객관리 시트를 만든다 → {id, tab, url, title}. 실패하면 sheets.GoogleError.

    progress(글) — 단계마다 알린다(일꾼 스레드에서 불린다 — 화면에는 신호로 넘길 것).
    """
    def say(t):
        if progress is not None:
            try:
                progress(t)
            except Exception:
                pass

    h = sheets._headers(auth)
    base = config.SHEETS_BASE_URL
    tpl = config.CUSTOMER_TEMPLATE_ID
    say("빈 고객관리 틀을 읽는 중…")
    meta = _http().get(base.format(sheet_id=tpl), headers=h, timeout=30, params={
        "fields": "properties(title,locale,timeZone),"
                  "sheets(properties(sheetId,title,index,hidden),protectedRanges(range,warningOnly,description))"})
    sheets._check(meta)
    mj = meta.json() or {}
    props = [x.get("properties", {}) for x in mj.get("sheets", []) or []]
    props.sort(key=lambda p: int(p.get("index", 0) or 0))
    if not props:
        raise sheets.GoogleError("빈 고객관리 틀에 탭이 없습니다.")
    titles = [p.get("title", "") for p in props]
    grid = _http().get(base.format(sheet_id=tpl), headers=h, timeout=60, params={
        "includeGridData": "true",
        "fields": "sheets(properties(title),data(startRow,startColumn,rowData(values(userEnteredValue(formulaValue)))))"})
    sheets._check(grid)
    forms = formulas_of(grid.json() or {})

    say("내 구글 드라이브에 새 시트를 만드는 중…")
    tp = mj.get("properties") or {}
    body = {"properties": {"title": (title or TITLE).strip() or TITLE}}
    for k in ("locale", "timeZone"):
        if tp.get(k):
            body["properties"][k] = tp[k]
    made = _http().post(base.format(sheet_id="").rstrip("/"), headers=h, timeout=30, json=body)
    sheets._check(made)
    nj = made.json() or {}
    new_id = nj.get("spreadsheetId", "")
    if not new_id:
        raise sheets.GoogleError("새 시트를 만들지 못했습니다.")
    first_gid = ((nj.get("sheets") or [{}])[0].get("properties") or {}).get("sheetId", 0)

    by_title = {p.get("title", ""): p for p in props}
    gid = {}                                              # 틀 sheetId → 새 sheetId
    order = copy_order(titles, forms)
    for k, t in enumerate(order, 1):
        say(f"탭 옮기는 중… ({k}/{len(order)}) {t}")
        src = by_title[t]
        cp = _http().post(base.format(sheet_id=tpl) + f"/sheets/{int(src.get('sheetId', 0))}:copyTo",
                          headers=h, timeout=60, json={"destinationSpreadsheetId": new_id})
        sheets._check(cp)
        ng = (cp.json() or {}).get("sheetId", 0)
        gid[int(src.get("sheetId", 0))] = ng
        rn = _http().post(config.SHEETS_BATCH_UPDATE_URL.format(sheet_id=new_id), headers=h, timeout=30, json={
            "requests": [{"updateSheetProperties": {"properties": {"sheetId": ng, "title": t},
                                                    "fields": "title"}}]})
        sheets._check(rn)

    say("탭 순서 · 보호 설정을 맞추는 중…")
    reqs = [{"deleteSheet": {"sheetId": first_gid}}]
    for p in props:
        reqs.append({"updateSheetProperties": {"properties": {
            "sheetId": gid[int(p.get("sheetId", 0))], "index": int(p.get("index", 0) or 0),
            "hidden": bool(p.get("hidden", False))}, "fields": "index,hidden"}})
    seen = set()
    for sh in mj.get("sheets", []) or []:
        for pr in sh.get("protectedRanges", []) or []:
            rg = dict(pr.get("range") or {})
            if not pr.get("warningOnly") or int(rg.get("sheetId", -1)) not in gid:
                continue                          # 편집자를 정해 막는 보호는 옮기지 않는다(사본 주인은 새 사람이다)
            rg["sheetId"] = gid[int(rg["sheetId"])]
            key = tuple(sorted(rg.items()))
            if key in seen:
                continue                          # 틀에 같은 보호가 두 번 걸려 있다
            seen.add(key)
            reqs.append({"addProtectedRange": {"protectedRange": {
                "range": rg, "warningOnly": True, "description": pr.get("description", "")}}})
    fx = _http().post(config.SHEETS_BATCH_UPDATE_URL.format(sheet_id=new_id), headers=h, timeout=30,
                      json={"requests": reqs})
    sheets._check(fx)

    data = [{"range": a1(t, r, c), "values": [[f]]}
            for t in titles for r, c, f in forms.get(t, [])]
    for i in range(0, len(data), CHUNK):
        say(f"수식 맞추는 중… ({min(i + CHUNK, len(data))}/{len(data)})")
        wr = _http().post(config.SHEETS_BATCH_UPDATE_VALUES_URL.format(sheet_id=new_id), headers=h, timeout=60,
                          json={"valueInputOption": "USER_ENTERED", "data": data[i:i + CHUNK]})
        sheets._check(wr)

    say("다 만들었습니다")
    return {"id": new_id, "tab": titles[0], "title": body["properties"]["title"],
            "url": f"https://docs.google.com/spreadsheets/d/{new_id}/edit"}
