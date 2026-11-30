"""v1.47 — 고객관리 시트 만들기(sheet_maker): 빈 틀을 내 드라이브에 새 시트로(가짜 구글로 돌려 본다)."""
import pathlib as _pl
_ROOT = _pl.Path(__file__).resolve().parents[2]
import sys as _sys
_sys.path.insert(0, str(_ROOT / "python"))
import os
import tempfile

FAIL = []


def ok(name, cond, extra=""):
    print(("  OK  " if cond else "  ** FAIL ** ") + name + (("  " + str(extra)) if extra else ""))
    if not cond:
        FAIL.append(name)


os.environ["APPDATA"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from planner import config, sheet_maker as sm, sheets  # noqa: E402

TPL = config.CUSTOMER_TEMPLATE_ID
SRC = _ROOT / "python" / "planner"

print("[1] 작은 도우미")
ok("틀 주소", TPL == "1GjtujnaQyeQebO3ppNG-snNR_rmTXHNY-BjGuj7IeTE")
ok("칸 이름", [sm.col_letter(c) for c in (0, 7, 25, 26, 27, 51, 52)] == ["A", "H", "Z", "AA", "AB", "AZ", "BA"])
ok("A1 — 탭 이름은 따옴표", sm.a1("고객관리", 6, 7) == "'고객관리'!H7" and sm.a1("it's", 0, 0) == "'it''s'!A1")
ok("다른 탭 참조 알아보기", sm.refers_to("=VLOOKUP($C7, '고객센터'!$A:$D, 2)", "고객센터")
   and sm.refers_to("=SUM(월마감!A1:A3)", "월마감") and not sm.refers_to("=SUM(A1:A3)", "월마감")
   and not sm.refers_to("=SUM(지난월마감!A1)", "월마감"))
titles = ["고객관리", "만기예정", "정체건", "대리점 수당", "_정리기록", "고객센터", "월마감"]
forms = {"고객관리": [(6, 15, "=IFERROR(VLOOKUP($C7, '고객센터'!$A:$D, 2, FALSE), \"\")")],
         "대리점 수당": [(5, 6, "=VLOOKUP(C6,J2:M42,3,FALSE)")], "고객센터": []}
ok("참조받는 탭(고객센터)을 먼저 옮긴다", sm.copy_order(titles, forms)[0] == "고객센터"
   and sorted(sm.copy_order(titles, forms)) == sorted(titles))

print("\n[2] 가짜 구글로 만들기")


class R:
    def __init__(self, j, code=200):
        self._j, self.status_code = j, code
        self.text = ""

    def json(self):
        return self._j


META = {"properties": {"title": "고객관리리스트의 사본", "locale": "ko_KR", "timeZone": "Asia/Seoul"},
        "sheets": [
            {"properties": {"sheetId": 788360654, "title": "고객관리", "index": 0},
             "protectedRanges": [
                 {"range": {"sheetId": 788360654, "startColumnIndex": 7, "endColumnIndex": 8}, "warningOnly": True},
                 {"range": {"sheetId": 788360654, "startColumnIndex": 7, "endColumnIndex": 8}, "warningOnly": True},
                 {"range": {"sheetId": 788360654, "startRowIndex": 0, "endRowIndex": 1}, "warningOnly": False}]},
            {"properties": {"sheetId": 668025034, "title": "만기예정", "index": 1, "hidden": True}},
            {"properties": {"sheetId": 584232416, "title": "고객센터", "index": 2}},
        ]}
GRID = {"sheets": [
    {"properties": {"title": "고객관리"}, "data": [{"rowData": [
        {"values": [{}, {}, {"userEnteredValue": {"formulaValue": "=COUNTIF(L:L,\"발주\")"}}]},
        {},
        {"values": [{}, {"userEnteredValue": {"formulaValue": "=VLOOKUP($C3, '고객센터'!$A:$D, 2, FALSE)"}}]}]}]},
    {"properties": {"title": "만기예정"}, "data": [{"rowData": [{"values": [{"userEnteredValue": {}}]}]}]},
    {"properties": {"title": "고객센터"}, "data": [{}]},
]}
CALLS = []
NEXT = {"gid": 9000}


class FakeHttp:
    def get(self, url, headers=None, timeout=0, params=None):
        CALLS.append(("GET", url, params, None))
        assert TPL in url
        return R(GRID if (params or {}).get("includeGridData") else META)

    def post(self, url, headers=None, timeout=0, json=None, params=None):
        CALLS.append(("POST", url, params, json))
        if url.rstrip("/").endswith("/spreadsheets"):
            return R({"spreadsheetId": "NEWSHEET123", "sheets": [{"properties": {"sheetId": 0, "title": "시트1"}}]})
        if ":copyTo" in url:
            NEXT["gid"] += 1
            return R({"sheetId": NEXT["gid"], "title": "사본"})
        return R({})


sm._http = lambda: FakeHttp()
sheets._headers = lambda auth: {"Authorization": "Bearer x"}
steps = []
res = sm.make(object(), "고객관리리스트 (hong)", progress=steps.append)
ok("결과 — 주소 · 첫 탭 · 이름", res["id"] == "NEWSHEET123" and res["tab"] == "고객관리"
   and res["url"].endswith("/NEWSHEET123/edit") and res["title"] == "고객관리리스트 (hong)", res)
create = next(c for c in CALLS if c[0] == "POST" and c[1].rstrip("/").endswith("/spreadsheets"))
ok("새 시트 — 이름 · 지역 · 시간대가 틀과 같다", create[3]["properties"] == {
    "title": "고객관리리스트 (hong)", "locale": "ko_KR", "timeZone": "Asia/Seoul"})
copies = [c for c in CALLS if ":copyTo" in c[1]]
ok("탭 셋을 새 시트로 복사(틀은 읽기만)", len(copies) == 3 and all(c[3] == {"destinationSpreadsheetId": "NEWSHEET123"}
                                                         for c in copies))
ok("고객센터(참조받는 탭)부터", "/sheets/584232416:copyTo" in copies[0][1])
renames = [c[3]["requests"][0]["updateSheetProperties"]["properties"] for c in CALLS
           if c[0] == "POST" and c[3] and "requests" in c[3] and len(c[3]["requests"]) == 1]
ok("복사하자마자 원래 이름으로", [r["title"] for r in renames] == ["고객센터", "고객관리", "만기예정"], renames)
fix = next(c for c in CALLS if c[0] == "POST" and c[3] and "requests" in c[3] and len(c[3]["requests"]) > 1)[3]
rq = fix["requests"]
ok("처음 생긴 빈 탭을 지운다", rq[0] == {"deleteSheet": {"sheetId": 0}})
upd = {r["updateSheetProperties"]["properties"]["index"]: r["updateSheetProperties"]["properties"]
       for r in rq if "updateSheetProperties" in r}
ok("탭 순서 · 숨김이 틀과 같다", upd[0]["sheetId"] == 9002 and upd[1]["hidden"] is True and upd[2]["sheetId"] == 9001
   and upd[0]["hidden"] is False, upd)
prot = [r["addProtectedRange"]["protectedRange"] for r in rq if "addProtectedRange" in r]
ok("'수정 금지' 경고 보호 하나만(겹친 것 · 사람을 정한 보호는 빼고)", len(prot) == 1 and prot[0]["warningOnly"]
   and prot[0]["range"]["sheetId"] == 9002 and prot[0]["range"]["startColumnIndex"] == 7, prot)
vals = [c for c in CALLS if c[1].endswith("/values:batchUpdate")]
ok("수식을 틀 그대로 다시 적는다(새 시트에)", len(vals) == 1 and "NEWSHEET123" in vals[0][1]
   and vals[0][3]["valueInputOption"] == "USER_ENTERED"
   and vals[0][3]["data"] == [{"range": "'고객관리'!C1", "values": [["=COUNTIF(L:L,\"발주\")"]]},
                              {"range": "'고객관리'!B3",
                               "values": [["=VLOOKUP($C3, '고객센터'!$A:$D, 2, FALSE)"]]}], vals[0][3]["data"])
ok("틀에는 쓰지 않는다", not any(c[0] == "POST" and TPL in c[1] and ":copyTo" not in c[1] for c in CALLS))
ok("진행 안내", steps[0].startswith("빈 고객관리 틀") and steps[-1] == "다 만들었습니다")
CALLS.clear()
sm.CHUNK = 1
sm.make(object(), "")
ok("수식이 많으면 나눠 보낸다", len([c for c in CALLS if c[1].endswith("/values:batchUpdate")]) == 2)
ok("이름이 없으면 '고객관리리스트'", next(c for c in CALLS if c[1].rstrip("/").endswith("/spreadsheets"))[3]
   ["properties"]["title"] == "고객관리리스트")

print("\n[3] 화면 · 연결")
mw = (SRC / "main_window.py").read_text(encoding="utf-8")
sd = (SRC / "settings_dialog.py").read_text(encoding="utf-8")
ok("고객관리 탭 — 시트가 없을 때만 단추", 'self.btn_make_sheet = QPushButton("고객관리 시트 만들기")' in mw
   and "self.btn_make_sheet.setVisible(not (self.settings.sheet_id or \"\").strip())" in mw)
ok("설정 — 시트 주소 옆 단추", 'self.btn_make_sheet = QPushButton("고객관리 시트 만들기")' in sd
   and "on_make_sheet=self.make_customer_sheet" in mw)
ok("만들면 주소 · 탭 · 사용을 저장하고 내 계정에도 올린다(웹이 따라온다)",
   "self.settings.sheet_id = sid" in mw and "self.settings.sheet_name = tab" in mw
   and "self.settings.sheet_on = True" in mw and "self._push_account_settings(announce=False)" in mw)
ok("로그인 전엔 만들지 않는다", "먼저 [Google 로그인] 을 해 주세요 — 내 구글 드라이브에 만듭니다." in mw)
ok("기본 시트 주소는 그대로(빈 값)", config.DEF_SHEET_ID == "")

from PySide6.QtWidgets import QApplication  # noqa: E402
app = QApplication.instance() or QApplication([])
from planner.models import AppSettings  # noqa: E402
from planner.settings_dialog import SettingsDialog  # noqa: E402


class _A:
    def is_connected(self):
        return True


got = []
d = SettingsDialog(_A(), AppSettings(), None, on_make_sheet=lambda parent: got.append(parent) or (
    "https://docs.google.com/spreadsheets/d/NEW/edit", "고객관리"))
ok("설정 창에 단추가 보인다", not d.btn_make_sheet.isHidden())
d.btn_make_sheet.click()
ok("누르면 앱이 만들고, 칸에 주소 · 탭이 들어간다", got == [d] and d.ed_sheet_id.text().endswith("/NEW/edit")
   and d.ed_sheet_name.text() == "고객관리" and d.chk_sheet.isChecked())
d2 = SettingsDialog(_A(), AppSettings(), None)
ok("앱이 안 넘기면 단추를 감춘다", d2.btn_make_sheet.isHidden())

print("\n" + ("모두 통과" if not FAIL else f"실패 {len(FAIL)}건: {FAIL}"))
_sys.exit(1 if FAIL else 0)
