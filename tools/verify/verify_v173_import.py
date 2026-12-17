"""v1.73.0 — 정산 불러오기(지점장: "일정관리기를 쓰는 사람은 고객관리에 있는 고객들을 자동으로 넘겨줄 수 있어?
출고일 기준으로 해당 월에 맞게 고객명, 차종, 금융사, 차량가, 수수료 정도만 — 나머지 용품비 등은 별도 입력.
개인정산서에 '정산 불러오기' 버튼").

  [1] 고르기 — 출고일이 그 달 · 취소 · 고객명 없는 줄 빼고 · 출고일 차례 · 다섯 칸만(용품비 · 페이백 · 차비는 0)
  [2] 넣기 — 이미 있는 고객(이름 · 차종)은 건너뛴다(고쳐 둔 값을 지킨다) · 빈 줄부터 채우고 뒤에 붙인다
  [3] 단추 — 일정관리기 · 내 정산서 · 고칠 수 있을 때만(업무자료검색 · 관리자가 남의 정산서 · 확정된 것은 없음)
  [4] 누르면 — 묻고 넣는다 · 자동 저장 · 고객 목록이 없거나 그 달 출고가 없으면 알려 준다
  [5] 일정관리기 연결 — 고객관리 목록(sheet_rows) · sheets.parse_date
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

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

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
    {"customer": "가나상사", "model": "BMW 520i", "finance": "KB캐피탈", "price": "₩72,000,000", "fee": "1,200,000",
     "incentive": "300,000", "deliver_date": "2026. 12. 3", "status": "출고", "kind": "렌트"},
    {"customer": "이순신", "model": "벤츠 E300", "finance": "현대캐피탈", "price": "85000000", "fee": "850,000",
     "deliver_date": "2026-12-01", "status": "", "kind": "신차"},
    {"customer": "홍길동", "model": "쏘렌토", "finance": "하나캐피탈", "price": "42,000,000", "fee": "500,000",
     "deliver_date": "2026년 12월 20일 오후 3:00", "status": "출고", "kind": "할부"},
    {"customer": "취소고객", "model": "K5", "deliver_date": "2026-12-05", "status": "취소"},
    {"customer": "다음달", "model": "ev3", "deliver_date": "2027-01-02", "status": "발주"},
    {"customer": "미정고객", "model": "ev3", "deliver_date": "", "status": "발주"},
    {"customer": "", "model": "빈이름", "deliver_date": "2026-12-02"},
]

print("[1] 고르기")
new = st.customers_for_month(CUST, "2026-12", parse_date=sheets.parse_date)
ok("그 달 출고만 · 취소 · 다음 달 · 미정 · 이름 없는 줄은 빼고 · 출고일 차례",
   [x["customer"] for x in new] == ["이순신", "가나상사", "가나상사", "홍길동"], [x["customer"] for x in new])
g = new[1]
ok("다섯 칸 — 고객명 · 차종 · 금융사 · 차량가 · 수수료(금융수수료)", g["customer"] == "가나상사"
   and g["car_model"] == "BMW 520i" and g["finance"] == "KB캐피탈" and g["car_price"] == 72000000 and g["fee"] == 1200000)
ok("나머지(용품비 · 페이백 · 차비 · DB경로)는 비워 둔다", g["supplies"] == 0 and g["payback"] == 0
   and g["deduction"] == 0 and g["db_route"] == "")
gi = new[2]
ok("v1.75.0 대리점 수당 — 바로 아래 따로 한 줄(상품 빈칸 · 차종 뒤 표시 · 수수료 칸에 수당)", gi["customer"] == "가나상사"
   and gi["car_model"] == "BMW 520i (대리점수당)" and gi["product"] == "" and gi["fee"] == 300000 and gi["car_price"] == 0, gi)
ok("출고유형이 렌트 · 할부면 상품에(대수 집계) · 아니면 빈칸", g["product"] == "렌트" and new[3]["product"] == "할부"
   and new[0]["product"] == "")
ok("기본 날짜 읽기도 같은 결과(업무자료검색 등 sheets 없는 곳)",
   [x["customer"] for x in st.customers_for_month(CUST, "2026-12")] == ["이순신", "가나상사", "가나상사", "홍길동"])
ok("다른 달 — 그 달 것만", [x["customer"] for x in st.customers_for_month(CUST, "2027-01")] == ["다음달"])
ok("돈 읽기 — ₩ · 쉼표 · 원 · 괄호", st._money("₩1,234,000") == 1234000 and st._money("50,000원") == 50000
   and st._money("(1,000)") == -1000 and st._money("") == 0 and st._money(None) == 0)

print("[2] 넣기")
items = st.clean_items([{"customer": "이순신", "car_model": "벤츠E300", "fee": 900000, "supplies": 50000,
                         "product": "리스"}])
out, added, skipped = st.merge_customers(items, new)
ok("이미 있는 고객(이름 · 차종, 띄어쓰기 무시)은 건너뛰고 고쳐 둔 값을 그대로", skipped == 1 and out[0]["fee"] == 900000
   and out[0]["supplies"] == 50000 and out[0]["product"] == "리스")
ok("빈 줄부터 채운다(다섯 줄 안에서)", added == 3 and len(out) == 5 and [x["customer"] for x in out[:4]]
   == ["이순신", "가나상사", "가나상사", "홍길동"])
full = [dict(st.blank_item(), customer=f"고객{i}", fee=1) for i in range(5)]
out2, a2, _s2 = st.merge_customers(full, new)
ok("빈 줄이 없으면 뒤에 붙인다", a2 == 4 and len(out2) == 9 and out2[-1]["customer"] == "홍길동")
out3, a3, s3 = st.merge_customers(out2, new)
ok("두 번 눌러도 두 번 들어가지 않는다(대리점수당 줄도)", a3 == 0 and s3 == 4 and len(out3) == 9)


class Fake:
    def __init__(self, me, status="draft"):
        self.me = me
        self.token = "T"
        self.status = status
        self.saved = []

    @property
    def is_admin(self):
        return self.me.get("role") == "admin"

    def get(self, eid, m):
        e = {"id": eid, "name": "홍길동" if eid == "e1" else "김민수", "rank": "주임", "role": "staff", "rate": 0.4,
             "desk_fee": 400000}
        return {"employee": e, "settlement": {"status": self.status, "rate": 0.4, "desk_fee": 400000,
                                              "promo_amount": 0, "card_payment": "미결제", "memo": ""},
                "items": [{"customer": "이순신", "car_model": "벤츠 E300", "fee": 900000, "product": "리스"}]}

    def save(self, eid, m, data):
        self.saved.append((eid, m, data))
        b = self.get(eid, m)
        b["items"] = data["items"]
        return b

    def admin_month(self, m):
        return []

    def employees(self):
        return []


asked = []
QMessageBox.question = staticmethod(lambda *a, **k: asked.append(a[2] if len(a) > 2 else "") or QMessageBox.Yes)
told = []
QMessageBox.information = staticmethod(lambda *a, **k: told.append(a[2] if len(a) > 2 else ""))
src = {"rows": CUST}

print("[3] 단추")
staff = Fake({"id": "e1", "role": "staff", "name": "홍길동", "rank": "주임"})
w = sv.SettleWindow(staff, customer_source=lambda: src["rows"], parse_date=sheets.parse_date)
ed = w.editor
ed.month = "2026-12"
ed.load("e1", "2026-12")
ok("일정관리기 · 내 정산서 → [정산 자동 불러오기] · [정산 수동 불러오기] 가 보인다", pump(lambda: ed.loaded)
   and not ed.btn_import.isHidden() and not ed.btn_pick.isHidden())
w_kb = sv.SettleWindow(staff)
w_kb.editor.load("e1", "2026-12")
ok("업무자료검색(고객관리 없음) → 단추 없음", pump(lambda: w_kb.editor.loaded) and w_kb.editor.btn_import.isHidden()
   and w_kb.editor.btn_pick.isHidden())
w_kb.close()
locked = Fake({"id": "e1", "role": "staff"}, status="confirmed")
w_l = sv.SettleWindow(locked, customer_source=lambda: CUST)
w_l.editor.load("e1", "2026-12")
ok("확정된 정산서(직원) → 단추 없음", pump(lambda: w_l.editor.loaded) and w_l.editor.btn_import.isHidden())
w_l.close()
boss = Fake({"id": "a1", "role": "admin"})
w_a = sv.SettleWindow(boss, customer_source=lambda: CUST)
w_a.editor.load("e2", "2026-12")
ok("관리자가 남의 정산서를 볼 때 → 단추 없음(고객관리는 내 것)", pump(lambda: w_a.editor.loaded)
   and w_a.editor.btn_import.isHidden() and not w_a.editor.can_import())
w_a.editor.load("a1", "2026-12")
ok("관리자 자신의 정산서 → 단추가 보인다", pump(lambda: w_a.editor.loaded and w_a.editor.employee_id == "a1")
   and not w_a.editor.btn_import.isHidden())
w_a.close()

print("[4] 누르면")
ed.import_customers()
ok("묻는다 — 몇 명 · 이름 · 이미 있는 사람 · 다섯 칸만이라는 안내", asked and "2명" in asked[-1]
   and "가나상사" in asked[-1] and "홍길동" in asked[-1] and "이미 있는 1명" in asked[-1] and "용품비" in asked[-1]
   and "대리점수당" in asked[-1] and "(1줄)" in asked[-1], asked[-1:])
ok("넣었다는 글(곧 자동 저장 글로 바뀐다)", "2명을 넣었습니다" in ed.lbl_msg.text() and "1명은 이미 있어" in ed.lbl_msg.text(), ed.lbl_msg.text())
ok("넣었다 — 기존 줄 그대로 + 새 고객 둘(대리점수당 줄 포함 세 줄)", [it["customer"] for it in ed.items[:4]] == ["이순신", "가나상사", "가나상사", "홍길동"]
   and ed.items[0]["fee"] == 900000 and ed.items[1]["car_price"] == 72000000 and ed.items[2]["fee"] == 300000)
ok("표 · 합계가 다시 계산된다(차량 3대)", ed.calc["cars"] == 3 and ed.tbl.item(1, sv.COL["customer"]).text() == "가나상사")
ok("자동 저장된다", pump(lambda: staff.saved, ms=5000) and [x["customer"] for x in staff.saved[-1][2]["items"]]
   == ["이순신", "가나상사", "가나상사", "홍길동"])
told.clear()
ed.import_customers()
ok("다시 누르면 — 모두 이미 있다고 알린다(두 번 넣지 않음)", told and "모두 이미" in told[-1]
   and len([x for x in ed.items if x["customer"] == "가나상사"]) == 2)
src["rows"] = []
ed.import_customers()
ok("고객 목록이 비었으면 — 고객관리를 먼저 열라고", "고객관리 목록이 비어" in told[-1])
src["rows"] = [c for c in CUST if c["customer"] == "다음달"]
ed.import_customers()
ok("그 달 출고가 없으면 — 그렇다고", "출고일이 2026년 12월인 고객이 없습니다" in told[-1], told[-1])
asked.clear()
QMessageBox.question = staticmethod(lambda *a, **k: asked.append(1) or QMessageBox.No)
src["rows"] = CUST + [{"customer": "새고객", "model": "K8", "deliver_date": "2026-12-28", "fee": "1"}]
before = [dict(x) for x in ed.items]
ed.import_customers()
ok("[아니요] 면 그대로", asked and ed.items == before)
w.close()

print("[5] 일정관리기 연결")
mw = (_ROOT / "python/planner/main_window.py").read_text(encoding="utf-8")
ok("메뉴에 고객관리 목록 · 날짜 읽기를 넘긴다", "customer_source=self._settle_customers, parse_date=sheets.parse_date" in mw
   and "return [dict(cr.values) for cr in (self.sheet_rows or [])]" in mw)
ok("고객관리 시트 칸 이름과 같다", {k for _c, k, _n in sheets.FIELDS} >= {"customer", "model", "finance", "price", "fee",
                                                                    "deliver_date", "status", "kind"})

print()
if FAIL:
    print(f"{len(FAIL)}건 실패")
    os._exit(1)
print("전부 통과")
os._exit(0)
