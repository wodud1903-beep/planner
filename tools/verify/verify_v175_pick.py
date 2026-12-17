"""v1.75.0 — 정산 불러오기 고치기(지점장: "정산내역 불러올 때 대리점수당 및 금융수수료 둘 다 옮겨지도록 해줘.
자동 불러오기 외에 수동 불러오기 버튼을 추가해서, 고객관리에 있는 리스트 중에 체크해서 불러오기가 가능하도록").

  [1] 목록 — 고객명 있는 줄 모두(취소 · 다른 달 · 출고일 없음도) · 출고일 늦은 차례 · 금융수수료 · 대리점수당
  [2] 창 — 출고월(기본 = 정산서 달) · 검색 · 체크는 좁혀도 남는다 · 이미 있는 고객은 못 고른다 · 셈 글
  [3] 넣기 — 체크한 고객만(출고일 빠른 차례) · 한 고객 한 줄(v1.77.0 수수료 = 금융수수료 + 대리점수당) · 자동 저장
  [4] v1.77.0 예전(v1.75~1.76)에 따로 들어간 '차종 (대리점수당)' 줄 — 불러오기를 누르면 고객 줄 수수료에 합친다
  [5] v1.76.0 출고일 '미정' 고객 — 어느 달을 골라도 함께 보이고 체크해 넣을 수 있다
  [6] v1.76.0 표에서 오른쪽 단추 → '한 줄 삭제'(누른 줄 전체) · 되돌리기
검사 자료는 모두 지어낸 것이다.
"""
import pathlib as _pl
_ROOT = _pl.Path(__file__).resolve().parents[2]
import sys as _sys
_sys.path.insert(0, str(_ROOT / "python"))
import os as _os
_os.chdir(_ROOT / "python")

import os
import tempfile
import time

os.environ["APPDATA"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox  # noqa: E402

app = QApplication.instance() or QApplication([])

from planner import settle as st, settle_view as sv, sheets  # noqa: E402

FAIL = []


def ok(name, cond, extra=""):
    print(("  OK  " if cond else "  ** FAIL ** ") + name + (("  " + str(extra)) if extra else ""))
    if not cond:
        FAIL.append(name)


def pump(cond=lambda: False, ms=3000):
    t = time.time()
    while time.time() - t < ms / 1000:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return cond()


CUST = [
    {"customer": "가나상사", "model": "BMW 520i", "finance": "KB캐피탈", "price": "72,000,000", "fee": "1,200,000",
     "incentive": "300,000", "deliver_date": "2026. 12. 3", "status": "출고", "kind": "렌트"},
    {"customer": "이순신", "model": "벤츠 E300", "finance": "현대캐피탈", "price": "85000000", "fee": "850,000",
     "deliver_date": "2026-12-01", "status": "출고", "kind": "리스"},
    {"customer": "지난달", "model": "아반떼", "finance": "하나캐피탈", "fee": "400,000", "incentive": "100,000",
     "deliver_date": "2026-11-28", "status": "출고", "kind": "할부"},
    {"customer": "취소고객", "model": "K5", "deliver_date": "2026-12-05", "status": "취소"},
    {"customer": "미정고객", "model": "EV3", "deliver_date": "", "status": "발주", "fee": "200,000"},
    {"customer": "", "model": "빈이름", "deliver_date": "2026-12-02"},
]

print("[1] 목록")
ch = st.customer_choices(CUST, parse_date=sheets.parse_date)
ok("고객명 있는 줄 모두 · 출고일 늦은 차례 · 출고일 없는 줄은 맨 뒤",
   [c["customer"] for c in ch] == ["취소고객", "가나상사", "이순신", "지난달", "미정고객"], [c["customer"] for c in ch])
g = ch[1]
ok("금융수수료 · 대리점수당 · 출고월", g["fee"] == 1200000 and g["incentive"] == 300000 and g["month"] == "2026-12"
   and ch[-1]["month"] == "" and ch[-1]["date"] is None)
ok("넣을 줄 — 한 고객 한 줄 · 수수료 = 금융수수료 + 대리점수당(v1.77.0)",
   [(i["car_model"], i["fee"], i["product"]) for i in g["items"]] == [("BMW 520i", 1500000, "렌트")])
ok("대리점수당이 없으면 금융수수료만", [i["fee"] for i in ch[2]["items"]] == [850000])
ok("이상한 날짜도 멈추지 않는다", st.customer_choices([{"customer": "x", "deliver_date": "모름"}])[0]["date"] is None)

print("[2] 창")
items = st.clean_items([{"customer": "이순신", "car_model": "벤츠 E300", "fee": 900000, "product": "리스"}])
d = sv.CustomerPickDialog(ch, items, "2026-12")
shown = lambda: [d.tbl.item(r, 2).text() for r in range(d.tbl.rowCount())]  # noqa: E731
ok("출고월 기본 = 정산서 달(2026년 12월) · 출고일 미정 고객도 아래에 함께(v1.76.0)", d.cb_month.currentData() == "2026-12"
   and shown() == ["취소고객", "가나상사", "이순신", "미정고객"], shown())
ok("미정 고객의 출고일 칸 = '미정'", d.tbl.item(3, 1).text() == "미정" and bool(d.tbl.item(3, 0).flags() & Qt.ItemIsUserCheckable))
ok("출고월 고르기 — 전체 · 달마다 · 출고일 없음", [d.cb_month.itemText(i) for i in range(d.cb_month.count())]
   == ["전체", "2026년 12월", "2026년 11월", "출고일 미정만"])
r_have = shown().index("이순신")
it = d.tbl.item(r_have, 0)
ok("이미 정산서에 있는 고객 — '이미 있음' · 체크 못 함", it.text() == "이미 있음"
   and not (it.flags() & Qt.ItemIsUserCheckable))
ok("처음엔 아무도 안 고름 · [불러오기] 꺼짐", not d.checked and not d.btn_ok.isEnabled())
d.tbl.item(shown().index("가나상사"), 0).setCheckState(Qt.Checked)
ok("체크하면 셈 글 · 단추 글", d.checked == {1} and "1명 고름" in d.lbl_count.text() and "대리점수당 합산 1명" in d.lbl_count.text()
   and d.tbl.item(shown().index("가나상사"), 9).text() == "1,500,000"
   and d.btn_ok.isEnabled() and d.btn_ok.text() == "불러오기 (1명)", d.lbl_count.text())
d.cb_month.setCurrentIndex(d.cb_month.findData("2026-11"))
ok("다른 달로 바꾸면 그 달 + 미정", shown() == ["지난달", "미정고객"])
d.tbl.item(0, 0).setCheckState(Qt.Checked)
d.cb_month.setCurrentIndex(0)
ok("전체 — 체크는 그대로 남는다", d.checked == {1, 3} and d.tbl.item(shown().index("가나상사"), 0).checkState() == Qt.Checked)
d.ed_find.setText("아반")
ok("검색 — 차종으로도", shown() == ["지난달"])
d.ed_find.setText("")
d.uncheck_all()
ok("체크 모두 풀기", not d.checked and not d.btn_ok.isEnabled())
d.cb_month.setCurrentIndex(d.cb_month.findData("2026-12"))
d.check_shown()
ok("그 달 고객 모두 체크 — 이미 있는 고객 · 미정 고객은 빼고", d.checked == {0, 1}
   and d.btn_all.text() == "2026년 12월 고객 모두 체크", d.btn_all.text())
d._toggle_row(shown().index("취소고객"))
ok("두 번 누르면 체크 바뀜", d.checked == {1})
d.set_checked(2)
ok("이미 있는 고객은 억지로도 안 됨", d.checked == {1})
d.cb_month.setCurrentIndex(d.cb_month.findData(""))
ok("출고일 미정만", shown() == ["미정고객"] and d.btn_all.text() == "보이는 고객 모두 체크")
d.check_shown()
ok("미정만 볼 때는 모두 체크에 든다", d.checked == {1, 4})
d.set_checked(4, False)
d.cb_month.setCurrentIndex(d.cb_month.findData("2026-12"))
d.set_checked(3)
ok("넣을 줄 — 출고일 빠른 차례(11월 → 12월) · 한 고객 한 줄",
   [(i["customer"], i["car_model"], i["fee"]) for i in d.chosen_items()]
   == [("지난달", "아반떼", 500000), ("가나상사", "BMW 520i", 1500000)])
d.close()


class Fake:
    def __init__(self, me, items):
        self.me = me
        self.token = "T"
        self.saved = []
        self.items = items

    @property
    def is_admin(self):
        return self.me.get("role") == "admin"

    def get(self, eid, m):
        e = {"id": eid, "name": "홍길동", "rank": "주임", "role": "staff", "rate": 0.4, "desk_fee": 400000}
        return {"employee": e, "settlement": {"status": "draft", "rate": 0.4, "desk_fee": 400000,
                                              "promo_amount": 0, "card_payment": "미결제", "memo": ""},
                "items": list(self.items)}

    def save(self, eid, m, data):
        self.saved.append((eid, m, data))
        b = self.get(eid, m)
        b["items"] = data["items"]
        return b

    def admin_month(self, m):
        return []

    def employees(self):
        return []


told = []
QMessageBox.information = staticmethod(lambda *a, **k: told.append(a[2] if len(a) > 2 else ""))
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
plan = {"pick": [], "result": QDialog.Accepted, "seen": None}


def fake_exec(self):
    plan["seen"] = self
    for i, c in enumerate(self.choices):
        if c["customer"] in plan["pick"]:
            self.set_checked(i)
    return plan["result"]


sv.CustomerPickDialog.exec = fake_exec

print("[3] 넣기")
staff = Fake({"id": "e1", "role": "staff"}, [{"customer": "이순신", "car_model": "벤츠 E300", "fee": 900000,
                                              "product": "리스"}])
w = sv.SettleWindow(staff, customer_source=lambda: CUST, parse_date=sheets.parse_date)
ed = w.editor
ed.month = "2026-12"
ed.load("e1", "2026-12")
pump(lambda: ed.loaded)
plan["result"] = QDialog.Rejected
plan["pick"] = ["지난달"]
before = [dict(x) for x in ed.items]
ed.pick_customers()
ok("[취소] 면 그대로", ed.items == before and plan["seen"] is not None)
plan["result"] = QDialog.Accepted
ed.pick_customers()
names = [(x["customer"], x["car_model"], x["fee"]) for x in ed.items if not st.is_blank(x)]
ok("체크한 고객만(다른 달도) · 한 줄 · 수수료 합산", names == [("이순신", "벤츠 E300", 900000), ("지난달", "아반떼", 500000)],
   names)
ok("넣었다는 글", "1명을 넣었습니다" in ed.lbl_msg.text(), ed.lbl_msg.text())
ok("대수 2대 · 수수료 합계에 대리점수당도", ed.calc["cars"] == 2 and ed.calc["ag"] == 1400000, ed.calc["ag"])
ok("자동 저장", pump(lambda: staff.saved, ms=5000) and len(staff.saved[-1][2]["items"]) == 2)
ed.pick_customers()
ok("다시 열면 넣은 고객은 '이미 있음'", plan["seen"].have[[c["customer"] for c in plan["seen"].choices].index("지난달")])
plan["pick"] = []
told.clear()
n0 = len(ed.items)
ed.pick_customers()
ok("아무도 안 고르면 그대로", len(ed.items) == n0)
w.close()

print("[4] 예전에 따로 들어간 대리점수당 줄 합치기(v1.77.0)")
TWO = [{"customer": "가나상사", "car_model": "BMW 520i", "fee": 1200000, "supplies": 50000, "product": "렌트"},
       {"customer": "가나상사", "car_model": "BMW 520i (대리점수당)", "fee": 300000},
       {"customer": "기타", "car_model": "", "fee": 70000},
       {"customer": "짝없음", "car_model": "K3 (대리점수당)", "fee": 10000}]
out, n = st.fold_incentive_rows(st.clean_items(TWO))
rows = [(x["customer"], x["car_model"], x["fee"], x["supplies"]) for x in out if not st.is_blank(x)]
ok("고객 줄 수수료에 더하고 대리점수당 줄은 지운다 · 고쳐 둔 용품비 그대로 · 짝 없는 줄 · 다른 줄은 그대로",
   n == 1 and rows == [("가나상사", "BMW 520i", 1500000, 50000), ("기타", "", 70000, 0), ("짝없음", "K3 (대리점수당)", 10000, 0)],
   rows)
ok("다섯 줄 유지", len(out) == 5)
ok("두 번 해도 그대로", st.fold_incentive_rows(out) == (out, 0))
up = st.clean_items([{"customer": "가나상사", "car_model": "BMW 520i (대리점수당)", "fee": 300000, "payback": 20000},
                     {"customer": "가나상사", "car_model": "BMW520i", "fee": 1200000, "product": "렌트"}])
o2, n2 = st.fold_incentive_rows(up)
ok("대리점수당 줄이 위에 있어도 · 띄어쓰기 달라도 · 그 줄에 적은 페이백도 더한다", n2 == 1
   and [(x["car_model"], x["fee"], x["payback"]) for x in o2 if not st.is_blank(x)] == [("BMW520i", 1500000, 20000)])
ok("상품이 적힌 줄은 대리점수당 줄로 보지 않는다", st.fold_incentive_rows(st.clean_items(
    [TWO[0], dict(TWO[1], product="렌트")]))[1] == 0)

old = Fake({"id": "e1", "role": "staff"}, TWO[:2])
w2 = sv.SettleWindow(old, customer_source=lambda: CUST, parse_date=sheets.parse_date)
e2 = w2.editor
e2.month = "2026-12"
e2.load("e1", "2026-12")
pump(lambda: e2.loaded)
ok("열기만 해서는 바꾸지 않는다", len([x for x in e2.items if not st.is_blank(x)]) == 2)
e2.import_customers()
rows = [(x["customer"], x["car_model"], x["fee"], x["supplies"]) for x in e2.items if not st.is_blank(x)]
ok("[자동 불러오기] — 두 줄이 한 줄로(수수료 합산 · 용품비 그대로) · 새 고객(이순신)은 빈 줄에",
   rows == [("가나상사", "BMW 520i", 1500000, 50000), ("이순신", "벤츠 E300", 850000, 0)], rows)
ok("글에 합친 것도", "대리점수당 1줄은 고객 줄에 합침" in e2.lbl_msg.text(), e2.lbl_msg.text())
ok("자동 저장", pump(lambda: old.saved, ms=5000) and len(old.saved[-1][2]["items"]) == 2)
w2.close()
old2 = Fake({"id": "e1", "role": "staff"}, TWO[:2])
w4 = sv.SettleWindow(old2, customer_source=lambda: CUST, parse_date=sheets.parse_date)
e4 = w4.editor
e4.month = "2026-12"
e4.load("e1", "2026-12")
pump(lambda: e4.loaded)
plan["pick"], plan["result"] = [], QDialog.Rejected
e4.pick_customers()
ok("[수동 불러오기] 를 눌러도 합친다(창을 닫아도)", [(x["fee"]) for x in e4.items if not st.is_blank(x)] == [1500000])
plan["result"] = QDialog.Accepted
w4.close()

print("[5] 미정 고객 넣기(v1.76.0)")
staff3 = Fake({"id": "e1", "role": "staff"}, [])
w3 = sv.SettleWindow(staff3, customer_source=lambda: CUST, parse_date=sheets.parse_date)
e3 = w3.editor
e3.month = "2026-12"
e3.load("e1", "2026-12")
pump(lambda: e3.loaded)
plan["pick"] = ["미정고객"]
e3.pick_customers()
ok("출고일 미정 고객도 체크해 넣는다", [(x["customer"], x["fee"]) for x in e3.items if not st.is_blank(x)]
   == [("미정고객", 200000)])

print("[6] 오른쪽 단추 — 한 줄 삭제(v1.76.0)")
e3.items = st.clean_items([{"customer": f"고객{i}", "fee": i + 1} for i in range(6)])
e3._rebuild()
m = e3.tbl.row_menu(2)
acts = [a.text() for a in m.actions()] if m else []
ok("입력 줄에서 메뉴 — '한 줄 삭제 (3번 행)' · 되돌리기(아직 꺼짐)", acts == ["한 줄 삭제 (3번 행)", "↶ 삭제 되돌리기"]
   and not m.actions()[1].isEnabled(), acts)
m.actions()[0].trigger()
ok("누른 줄 전체가 지워진다(고른 줄이 아니라 누른 줄)", [x["customer"] for x in e3.items] ==
   ["고객0", "고객1", "고객3", "고객4", "고객5"], [x["customer"] for x in e3.items])
m2 = e3.tbl.row_menu(0)
ok("지운 뒤엔 되돌리기가 켜진다", m2.actions()[1].isEnabled())
m2.actions()[1].trigger()
ok("되돌리면 제자리", [x["customer"] for x in e3.items][2] == "고객2")
ok("프로모션 · 합계 줄 · 빈 곳에서는 메뉴 없음", e3.tbl.row_menu(len(e3.items)) is None and e3.tbl.row_menu(-1) is None)
e3.tbl.setCurrentCell(4, 1)
e3.delete_row()
ok("[고른 행 삭제] 단추는 예전처럼 고른 줄", "고객4" not in [x["customer"] for x in e3.items])
e3.btn_del.click()
ok("단추 눌림 값(False)을 줄 번호로 잘못 읽지 않는다", "고객0" in [x["customer"] for x in e3.items])
e3.locked = True
ok("확정(잠김)이면 메뉴 없음", e3.tbl.row_menu(0) is None)
w3.close()

print()
if FAIL:
    print(f"{len(FAIL)}건 실패")
    os._exit(1)
print("전부 통과")
os._exit(0)
