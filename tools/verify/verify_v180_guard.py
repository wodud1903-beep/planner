"""v1.80 — 고객 · 공통 자료를 덮어쓰지 않는지(점검 묶음 1: 가-1~8 · 자-1 · 자-2 · 자-4 · 제-1 · 제-16 · 제-20).

가짜 구글로 메인 창을 실제로 띄워 밟는다.
"""
import pathlib as _pl
_ROOT = _pl.Path(__file__).resolve().parents[2]
import sys as _sys
_sys.path.insert(0, str(_ROOT / "python"))
_sys.path.insert(0, str(_pl.Path(__file__).resolve().parent))
import os as _os
_os.chdir(_ROOT / "python")

import json
import os
import tempfile
import threading
import time
import traceback

os.environ["APPDATA"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
tempfile.tempdir = tempfile.mkdtemp()

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

import fake_google as fg  # noqa: E402

FAIL, ERRS, BOXES = [], [], []
_sys.excepthook = lambda t, v, tb: (ERRS.append("".join(traceback.format_exception(t, v, tb))),
                                    traceback.print_exception(t, v, tb))
threading.excepthook = lambda a: ERRS.append("".join(traceback.format_exception(a.exc_type, a.exc_value, a.exc_traceback)))


def ok(name, cond, extra=""):
    print(("  OK  " if cond else "  ** FAIL ** ") + name + (("  " + str(extra)[:400]) if (extra and not cond) else ""))
    if not cond:
        FAIL.append(name)


from planner import (busy, config, customer_dialog, google_client, kb, kb_files, kb_shared, kb_tab,  # noqa: E402
                     net, otp, sheets, theme)
from planner import startup_dialog as _sd  # noqa: E402

EMAIL = config.KB_ADMINS[0]
W = fg.World(EMAIL)
_sd.StartupDialog.show_for = staticmethod(lambda *a, **k: None)
ANSWER = {"warning": QMessageBox.No, "question": QMessageBox.Yes}
for _n in ("information", "warning", "critical", "question"):
    setattr(QMessageBox, _n, staticmethod(
        lambda *a, _k=_n, **k: (BOXES.append((_k, a[2] if len(a) > 2 else "")), ANSWER.get(_k, QMessageBox.Ok))[1]))
CLICK = {"text": ""}
QMessageBox.exec = lambda self: BOXES.append(("box", self.text())) or 0
QMessageBox.clickedButton = lambda self: next((b for b in self.buttons() if b.text() == CLICK["text"]), None)
for mod in (net, google_client, sheets, kb_files):
    for attr in ("http", "_http"):
        if hasattr(mod, attr):
            setattr(mod, attr, lambda: fg.Session(W))
sheets._sleep = lambda s: None
google_client.GoogleAuth.valid_token = lambda self: "AT"
otp.claim = lambda *a, **k: True
UPS, TRASHED, EVENTS = [], [], []


def fake_upload(auth, data, name, public, folder_name=kb_files.FOLDER_NAME):
    time.sleep(0.25)
    att = {"id": f"UP{len(UPS) + 1}", "name": name, "mime": kb_files.mime_of(name), "size": len(data)}
    UPS.append(name)
    return att


kb_files.upload = fake_upload
kb_files.fetch = lambda auth, att: (_ for _ in ()).throw(RuntimeError("없음"))
kb_files.trash = lambda auth, ids: TRASHED.extend(ids)
google_client.insert_event = lambda auth, cal, summary, day, **kw: (EVENTS.append((summary, day.isoformat())), google_client.CalEvent(
    start=__import__("datetime").datetime(day.year, day.month, day.day), has_time=False, summary=summary, uid=f"U{len(EVENTS)}",
    cal_id=cal, event_id=f"E{len(EVENTS)}"))[1]


def row(seq, name, fin="", model="", price="", fee="", inc="", cd="", dd="", st="", terms="", note="", u="", v=""):
    r = [seq, name, fin, model, price, fee, inc, "", "", cd, dd, st, terms, note, ""] + [""] * 7
    r[20], r[21] = u, v
    return r


TAB = "미출고차량"
F1 = {"id": "F1", "name": "등록증.png", "mime": "image/png", "size": 10}
W.sheets["S1"] = {TAB: [
    ["순번", "고객명 / 사업자", "금융사", "차종"],
    row("1", "홍길동", "KB캐피탈", "쏘렌토", "57,000,000", "미정", "5,700만", "2026. 8. 1", "8/14 예정", "발주", "60개월\n2만km", "메모", u="UID-HONG",
        v=json.dumps({"uid": "UID-HONG", "files": [F1]}, ensure_ascii=False)),
    row("2", "김철수", "현대캐피탈", "카니발", st="발주", u="UID-KIM"),
    row("3", "옛고객", "", "모닝"),
]}
CELLS = W.sheets["S1"][TAB]
(config.base_dir() / "google_token.json").write_text(
    json.dumps({"refresh_token": "RT", "scopes": list(config.SCOPE_LABELS)}), encoding="utf-8")
config.remember_account(EMAIL)
config.set_account(EMAIL)
from planner.models import AppSettings  # noqa: E402
_s = AppSettings()
_s.sheet_on, _s.sheet_id, _s.sheet_name = True, "S1", TAB
_s.save(config.data_file("plan_cfg.json"))

app = QApplication.instance() or QApplication([])
theme.apply_to_app(app)


def pump(sec=0.3):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def wait(cond, sec=10.0):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return bool(cond())


# ------------------------------------------------------------------ 순수 계산
print("[1] 금액 글 · 같은 값인지 · 겹친 칸")
ok("글이 있는 금액만 가린다", [sheets.money_note(x) for x in ("미정", "5,700만", "1.2억", "57,000,000", "₩-", "")]
   == ["미정", "5,700만", "1.2억", "", "", ""])
ok("같은 값", sheets.same_value("price", "₩57,000,000", "57000000") and sheets.same_value("deliver_date", "2026-08-14", "2026. 8. 14")
   and sheets.same_value("terms", "a\r\nb ", "a\nb"))
ok("다른 값", not sheets.same_value("price", "미정", "") and not sheets.same_value("deliver_date", "8/14 예정", "")
   and not sheets.same_value("status", "발주", "출고"))
ok("내가 안 고친 칸은 겹친 것이 아니다", sheets.clashes({"status": "발주", "note": "a"}, {"status": "출고", "note": "b"}, {"note": "c"}) == ["note"])
ok("둘이 같게 고쳤으면 묻지 않는다", sheets.clashes({"status": "발주"}, {"status": "출고"}, {"status": "출고"}) == [])
ok("서류 합치기 — 남이 넣은 것은 남고, 내가 뺀 것만 빠진다", [f["id"] for f in sheets.merge_files(
    [F1, {"id": "X", "name": "x"}, {"id": "Y", "name": "y"}], [F1, {"id": "X", "name": "x"}], [F1, {"id": "N", "name": "n"}])]
   == ["F1", "N", "Y"])
ok("서류 합치기 — 목록을 못 본 채 넣어도 기존 것이 남는다", [f["id"] for f in sheets.merge_files([F1], [], [{"id": "N", "name": "n"}])] == ["N", "F1"])

A = {"title": "가", "body": "1", "files": [F1]}
B = {"title": "나", "body": "2"}
C = {"title": "다", "body": "3"}
base = [A, B]
mine = kb_shared.tag(base)
mine[1]["body"] = "내가 고침"
got, clash = kb_shared.merge([A, B, C], base, mine)
ok("공통 자료 — 다른 관리자가 넣은 자료가 남고 내가 고친 것만 바뀐다", [x["title"] for x in got] == ["가", "나", "다"]
   and got[1]["body"] == "내가 고침" and not clash and "_skey" not in got[1], got)
got, clash = kb_shared.merge([{**A, "body": "남이 고침"}, B], base, kb_shared.tag(base)[1:])
ok("내가 지웠는데 남이 고쳤으면 지우지 않고 알린다", [x["title"] for x in got] == ["가", "나"] and clash == ["가"])
got, clash = kb_shared.merge([A, {**B, "body": "남"}], base, mine)
ok("둘 다 고쳤으면 겹친 것으로(내 것)", clash == ["나"] and got[1]["body"] == "내가 고침")
ok("겹친 것은 시트 것으로도", kb_shared.merge([A, {**B, "body": "남"}], base, mine, prefer_mine=False)[0][1]["body"] == "남")
ren = kb_shared.tag(base)
ren[0]["title"] = "가 (새 이름)"
ok("제목을 바꿔도 원본을 찾는다", [x["title"] for x in kb_shared.merge([C, A, B], base, ren)[0]] == ["다", "가 (새 이름)", "나"])
got, _c = kb_shared.merge([A, B, C], kb.SAMPLE, kb_shared.tag(kb.SAMPLE) + [{"title": "새것", "body": "n"}])
ok("받은 적 없는 PC — 예시로 시트를 바꾸지 않는다", [x["title"] for x in got] == ["가", "나", "다", "새것"], [x["title"] for x in got])
ok("시트가 비었으면 내 목록 그대로", [x["title"] for x in kb_shared.merge([], base, kb_shared.tag(base))[0]] == ["가", "나"])

# ------------------------------------------------------------------ 고객
from planner.main_window import MainWindow  # noqa: E402
w = MainWindow()
w.show()
w._reload_after_save = lambda ms=0: None      # 저장 뒤 저절로 다시 읽기는 끈다(검사 차례가 흔들리지 않게)
ok("시트를 읽는다", wait(lambda: len(w.sheet_rows) == 3 and w._files_ready), len(w.sheet_rows))
t = w.tbl_cust


def cust(name):
    return next(cr for cr in w.sheet_rows if cr.get("customer") == name)


def edit(name, script):
    customer_dialog.CustomerDialog.exec = lambda self: script(self)
    w._edit_customer(cust(name))


def written(since):
    out = {}
    for kind, path, body in W.writes[since:]:
        if kind == "sheet" and "values:batchUpdate" in path:
            for d in body["data"]:
                out[d["range"].split("!")[1]] = d["values"][0][0]
    return out


print("[2] 목록이 언제 것인지 (제-1)")
ok("'○○:○○ 기준'", "기준" in w.lbl_cust.text(), w.lbl_cust.text())

print("[3] 고객 고치기 — 바꾼 칸만, 폰이 고친 칸은 그대로 (가-1 · 가-2)")
CELLS[1][11], CELLS[1][13] = "출고", "폰에서 적음"        # 아침에 읽은 뒤 폰이 고쳤다
SEEN = {}


def s_date(d):
    wait(lambda: d.live is not None)
    SEEN["live"] = d.lbl_live.text()
    SEEN["status"] = d.widgets["status"][0].currentText()
    SEEN["fee"] = (d.widgets["fee"][0].text(), d.widgets["fee"][0].placeholderText())
    d.widgets["model"][0].setText("쏘렌토 하이브리드")
    d._ok()
    return d.result()


n = len(W.writes)
edit("홍길동", s_date)
ok("창을 여는 동안 시트를 다시 읽어 새 값을 채운다", SEEN["status"] == "출고" and "진행현황" in SEEN["live"], SEEN)
ok("금액의 글은 숫자로 바꾸지 않고 보여만 준다", SEEN["fee"][0] == "" and "미정" in SEEN["fee"][1], SEEN["fee"])
ok("바꾼 칸(차종)만 쓴다", wait(lambda: CELLS[1][3] == "쏘렌토 하이브리드") and written(n) == {"D2": "쏘렌토 하이브리드"}, written(n))
ok("폰이 고친 진행현황 · 비고 · 금액 글 · 못 읽는 날짜가 그대로", CELLS[1][11] == "출고" and CELLS[1][13] == "폰에서 적음"
   and CELLS[1][5:7] == ["미정", "5,700만"] and CELLS[1][10] == "8/14 예정" and CELLS[1][12] == "60개월\n2만km", CELLS[1])
n = len(W.writes)
edit("홍길동", lambda d: (wait(lambda: d.live is not None), d._ok(), d.result())[2])
pump(0.3)
ok("안 고치고 저장하면 시트를 건드리지 않는다", written(n) == {})


def s_money(d):
    wait(lambda: d.live is not None)
    e = d.widgets["fee"][0]
    e.setText("350000")
    e.touched = True
    d._ok()
    return d.result()


edit("홍길동", s_money)
ok("글이 있던 금액 칸도 숫자를 적으면 바뀐다", wait(lambda: CELLS[1][5] == "350000"), CELLS[1][5])

print("[4] 같은 칸을 둘이 고쳤다 — 묻는다")


def s_clash(d):
    wait(lambda: d.live is not None)
    d.widgets["status"][0].setCurrentText("취소")
    CELLS[1][11] = "진행보류"                 # 창을 띄운 사이 폰이 또 고쳤다
    d._ok()
    return d.result()


BOXES.clear()
CLICK["text"] = "저장하지 않기"
n = len(W.writes)
edit("홍길동", s_clash)
ok("겹친 칸을 보여 주고 묻는다", wait(lambda: any(k == "box" for k, _t in BOXES)) and "진행현황" in BOXES[-1][1]
   and "진행보류" in BOXES[-1][1] and "취소" in BOXES[-1][1], BOXES[-1:])
ok("[저장하지 않기] — 시트 그대로, 화면은 시트 값", written(n) == {} and cust("홍길동").get("status") == "진행보류")
CLICK["text"] = "덮어쓰기"
CELLS[1][11] = "출고"
w.sheet_rows[0].values["status"] = "출고"
edit("홍길동", s_clash)
ok("[덮어쓰기] — 내 값으로", wait(lambda: CELLS[1][11] == "취소"), CELLS[1][11])

DRAFTS = []


def s_again(d):
    if not DRAFTS:
        DRAFTS.append(None)
        return s_clash(d)
    wait(lambda: d.live is not None)
    DRAFTS.append((d.widgets["status"][0].currentText(), d.base["status"]))
    return 0


CLICK["text"] = "창 다시 열기"
CELLS[1][11] = "출고"
edit("홍길동", s_again)
wait(lambda: len(DRAFTS) == 2)
ok("[창 다시 열기] — 내가 고친 내용이 살아 있고, 기준은 지금 시트 값", DRAFTS[1:] == [("취소", "진행보류")], DRAFTS)

print("[5] 저장이 실패하면 — 되돌리고, 쓴 내용으로 다시 열기를 묻는다")
BOXES.clear()
CELLS[1][11] = "발주"
w.sheet_rows[0].values["status"] = "발주"
_ur = sheets.update_row
sheets.update_row = lambda *a, **k: (_ for _ in ()).throw(sheets.GoogleError("시트 요청 실패 (HTTP 500)"))


def s_status(d):
    wait(lambda: d.live is not None)
    d.widgets["status"][0].setCurrentText("출고")
    dd, chk, _h = d.widgets["deliver_date"][0]
    chk.setChecked(False)
    d._ok()
    return d.result()


EVENTS.clear()
edit("홍길동", s_status)
ok("알리고 화면을 되돌린다", wait(lambda: any(k == "warning" for k, _t in BOXES)) and cust("홍길동").get("status") == "발주", BOXES)
pump(0.3)
ok("시트 저장이 안 됐으면 출고 일정도 만들지 않는다 (가-5)", EVENTS == [], EVENTS)
sheets.update_row = _ur

print("[6] 고객ID — 시트에 있는데 못 읽었을 뿐이면 새로 발급하지 않는다 (가-3)")
hong, old = cust("홍길동"), cust("옛고객")
hong.uid = ""                                 # U열을 아직 못 읽은 순간
n = len(W.writes)
ok("시트의 ID 를 쓴다", w._ensure_uid(hong) == "UID-HONG" and CELLS[1][20] == "UID-HONG" and hong.uid == "UID-HONG")
ok("시트에 쓰지 않는다", len(W.writes) == n)
hong.uid = ""
W.fail_get = lambda u, p: True
BOXES.clear()
ok("못 읽으면 발급하지 않고 알린다", w._ensure_uid(hong) == "" and BOXES and "고객ID" in BOXES[-1][1] and len(W.writes) == n, BOXES)
W.fail_get = None
hong.uid = "UID-HONG"
new = w._ensure_uid(old)
ok("정말 없는 옛 고객에게만 발급하고 적는다", len(new) == 16 and CELLS[3][20] == new, (new, CELLS[3][20:21]))
W.fail_get = lambda u, p: "U1:U" in str(p) or "V1:V" in str(p)
w._extras_retry = 0
w.load_sheet_async()
ok("U · V 열을 못 읽으면 상태 줄에 알린다 (제-3)", wait(lambda: "고객ID · 첨부 서류를 읽지 못했습니다" in w.lbl_cust.text()), w.lbl_cust.text())
ok("그동안 서류 칸은 잠근다", not w._files_ready)

print("[7] 서류 — 목록이 오기 전에 열어도 기존 서류가 지워지지 않는다 (가-7)")


def s_locked(d):
    SEEN["lock"] = (d.files_box._locked, d.files_box.lst.isEnabled(), d.files_box.btn_add.isEnabled())
    GO.set()
    wait(lambda: d.live is not None)
    SEEN["open"] = (d.files_box._locked, [a["name"] for a in d.files_box.atts()])
    d.files_box.lst.fill(d.files_box.atts() + [{"id": "new-abc", "name": "계약서.pdf", "mime": "application/pdf",
                                               "size": 5, "_sha": "abc", "_data": b"%PDF-"}])
    CELLS[1][21] = json.dumps({"uid": "UID-HONG", "files": [F1, {"id": "PHONE", "name": "다른PC.pdf"}]}, ensure_ascii=False)
    d._ok()
    return d.result()


GO = threading.Event()                        # 구글이 늦게 답하는 순간
W.fail_get = lambda u, p: "A2:Q2" in str(p) and not GO.wait(5)
cust("홍길동").files_cell = ""
edit("홍길동", s_locked)
ok("읽기 전에는 잠그고, 읽히면 연다", SEEN["lock"][0] and SEEN["lock"][1:] == (False, False), SEEN["lock"])
W.fail_get = None
ok("창에 기존 서류가 보인다", SEEN["open"] == ("", ["등록증.png"]), SEEN["open"])
ok("기존 서류 + 다른 PC 가 넣은 것 + 내가 넣은 것이 다 남는다", wait(
    lambda: {f["name"] for f in json.loads(CELLS[1][21])["files"]} == {"등록증.png", "다른PC.pdf", "계약서.pdf"}), CELLS[1][21])

print("[8] 올리는 동안 창이 잠기고 두 번 올라가지 않는다 (가-8 · 자-4)")
UPS.clear()


def s_twice(d):
    wait(lambda: d.live is not None)
    d.files_box.lst.fill(d.files_box.atts() + [{"id": "new-xyz", "name": "두번.pdf", "mime": "application/pdf",
                                               "size": 5, "_sha": "xyz", "_data": b"%PDF-"}])
    QTimer.singleShot(60, d._ok)                          # 올리는 중에 [저장] 을 또
    QTimer.singleShot(90, lambda: SEEN.__setitem__("modal", QApplication.activeModalWidget()))
    d._ok()
    return d.result()


edit("홍길동", s_twice)
ok("한 번만 올라간다", UPS == ["두번.pdf"], UPS)
ok("올리는 동안 앱 전체를 막는 창이 뜬다", isinstance(SEEN["modal"], busy._Progress), SEEN["modal"])
p = busy.progress("검사")
p.show()
p.reject()
p.close()
ok("그 창은 Esc · X 로 닫히지 않는다(닫힌 척하지 않는다)", p.isVisible())
p.finish()

print("[9] 고객 추가 — 마지막 줄을 못 읽으면 멈춘다 · 줄이 꽉 차면 늘린다 (가-4 · 가-6)")


def s_add(name):
    def go(d):
        SEEN.setdefault("adds", []).append(d.widgets["customer"][0].text())
        if d.widgets["customer"][0].text() == "":
            d.widgets["customer"][0].setText(name)
            dd, chk, _h = d.widgets["deliver_date"][0]
            chk.setChecked(False)
            d._ok()
            return d.result()
        return 0
    return go


CELLS.append(row("4", "폰에서넣음", st="발주", u="UID-PHONE"))       # 앱은 아직 모른다
w._sheet_last_row = 4
W.fail_get = lambda u, p: "/values/" in u and "!B1:B" in u
BOXES.clear()
EVENTS.clear()
ANSWER["warning"] = QMessageBox.Yes
customer_dialog.CustomerDialog.exec = lambda self: s_add("새고객")(self)
w._add_customer()
ok("넣지 않고 알린다", wait(lambda: any("넣지 못했습니다" in x for _k, x in BOXES)), BOXES)
ok("폰이 넣은 고객이 그대로", CELLS[4][1] == "폰에서넣음" and len(CELLS) == 5, CELLS[4][:3])
pump(0.3)
ok("쓴 내용으로 창을 다시 연다", SEEN["adds"] == ["", "새고객"], SEEN["adds"])
ok("출고 일정도 만들지 않는다 (가-5)", EVENTS == [], EVENTS)
ANSWER["warning"] = QMessageBox.No
W.fail_get = None
W.grid_rows["S1"] = 5                          # 시트가 5줄까지 — 꽉 찼다
SEEN["adds"] = []
w._add_customer()
ok("꽉 찼으면 줄을 늘려 다음 줄에 넣는다", wait(lambda: len(CELLS) >= 6 and CELLS[5][1] == "새고객") and W.grid_rows["S1"] > 5,
   (len(CELLS), W.grid_rows))
ok("시트에 들어간 뒤 출고 일정을 만든다", wait(lambda: len(EVENTS) == 1 and EVENTS[0][0] == "새고객 출고"), EVENTS)

# ------------------------------------------------------------------ 회사 공통 자료
print("[10] 공통 업무자료 저장 — 시트를 다시 읽어 내가 고친 것만 (자-1 · 자-2 · 제-16)")
RATES = config.RATES_SHEET_ID
HEAD = list(sheets._KB_HEADER)


def kbrow(title, body, files=None):
    return ["심사서류", "", title, "", body, "", sheets._kb_files_cell(title, files or [])]


W.sheets[RATES] = {sheets.KB_TAB: [HEAD, kbrow("가", "1", [F1]), kbrow("나", "2")]}
KB = W.sheets[RATES][sheets.KB_TAB]


def titles():
    return [(r[2], r[4]) for r in W.sheets[RATES][sheets.KB_TAB][1:] if len(r) > 2 and r[2]]


kb.save_shared(sheets.read_kb_now(w.gauth, RATES))
ok("첨부까지 읽는다", kb.load_shared()[0].get("files", [{}])[0].get("id") == "F1")


def kb_edit(change, before_save=None):
    def go(self):
        change(self)
        if before_save:
            before_save()
        self._ok()
        return self.result()
    kb_tab.KbEditDialog.exec = go
    w.tab_kb.set_account(EMAIL)
    w.tab_kb._edit()


def ch_body(d):
    d.cmb_src.setCurrentIndex(d.cmb_src.findData(kb.SRC_SHARED))
    d.lst.setCurrentRow([x["title"] for x in d.shared].index("나"))
    d.txt_body.setPlainText("내가 고친 본문")


kb_edit(ch_body, lambda: KB.append(kbrow("낮에 넣은 자료", "3")))
ok("다른 관리자가 넣은 자료가 남고 내 것만 바뀐다", titles() == [("가", "1"), ("나", "내가 고친 본문"), ("낮에 넣은 자료", "3")], titles())
ok("첨부 연결도 그대로", '"F1"' in W.sheets[RATES][sheets.KB_TAB][1][6])
ok("이 PC 에도 합친 목록", [x["title"] for x in kb.load_shared()] == ["가", "나", "낮에 넣은 자료"])
n = len(W.writes)
kb_edit(lambda d: (d.cmb_src.setCurrentIndex(d.cmb_src.findData(kb.SRC_MINE)), d._add(), d.ed_title.setText("내 메모")))
ok("내 메모만 고치면 시트에 쓰지 않는다", not [x for x in W.writes[n:] if x[0] == "sheet" and RATES in x[1]], W.writes[n:])

config.data_file(kb.SHARED_FILE).unlink()      # 한 번도 못 받은 PC
W.fail_get = lambda u, p: RATES in u
res = {}


def try_ok(d):
    ch = d.cmb_src.findData(kb.SRC_SHARED)
    d.cmb_src.setCurrentIndex(ch)
    d.lst.setCurrentRow(0)
    d.txt_body.setPlainText("예시를 고침")
    BOXES.clear()
    d._ok()
    res["closed"] = d.result()
    res["kept"] = d.txt_body.toPlainText()
    res["box"] = list(BOXES)
    ANSWER["question"] = QMessageBox.Yes
    d.reject()
    return 0


kb_tab.KbEditDialog.exec = lambda self: try_ok(self)
w.tab_kb._edit()
ok("시트를 못 읽으면 저장하지 않고 창이 남는다(예시로 덮지 않는다)", res["closed"] == 0 and res["kept"] == "예시를 고침"
   and any("저장하지 못했습니다" in x for _k, x in res["box"]) and len(titles()) == 3, res)
W.fail_get = lambda u, p: RATES in u and "!G1:G" in u
try:
    sheets.read_kb_now(w.gauth, RATES)
    e = None
except sheets.GoogleError as ex:
    e = ex
ok("첨부 칸만 못 읽어도 오류다('첨부 없음' 으로 받지 않는다)", e is not None and sheets.read_kb(w.gauth, RATES) is None)
W.fail_get = None

ANSWER["question"] = QMessageBox.No
BOXES.clear()
kb.save_shared(sheets.read_kb_now(w.gauth, RATES))
base = kb.load_shared()
ok("자료가 줄어들면 한 번 더 묻는다 — 아니오면 그대로", w._push_kb_shared(base, kb_shared.tag(base)[:1]) is None
   and any("줄어듭니다" in x for _k, x in BOXES) and len(titles()) == 3, BOXES)
ANSWER["question"] = QMessageBox.Yes
ok("예면 지운다", len(w._push_kb_shared(base, kb_shared.tag(base)[:1]) or []) == 1 and len(titles()) == 1, titles())

print("[11] 자료 편집 창 — 쓰던 내용이 있으면 닫기 전에 묻는다 (제-20)")
d = kb_tab.KbEditDialog(EMAIL, w.tab_kb)
BOXES.clear()
d.reject()
ok("안 고쳤으면 그냥 닫는다", BOXES == [])
d = kb_tab.KbEditDialog(EMAIL, w.tab_kb)
d.show()
d.lst.setCurrentRow(0)
d.txt_body.setPlainText("길게 쓰던 내용")
ANSWER["question"] = QMessageBox.No
d.reject()
ok("고쳤으면 묻고, 아니오면 남는다", d.isVisible() and any("저장하지 않고 닫을까요" in x for _k, x in BOXES))
d.close()
ok("X 도 같다", d.isVisible())
ANSWER["question"] = QMessageBox.Yes
d.reject()
ok("예면 닫는다", not d.isVisible())

ok("오류 없이 돌았다", not ERRS, "\n".join(ERRS)[:1500])
print("\n" + (f"{len(FAIL)}건 실패: {FAIL}" if FAIL else "전부 통과"))
_os._exit(1 if FAIL else 0)
