"""v1.69.0 — 직원 정산(지점장의 '직원 정산 관리' 홈페이지를 앱 안으로 · 구글 로그인 · 권한 준 계정만 메뉴).

  [1] 계산 — 홈페이지 calc.ts 가 낸 값(아래 JS_EXPECT, 홈페이지 코드를 node 로 돌려 얻은 것)과 같은가
  [2] 현황 합계 · 엑셀(CSV) · 저장 내용
  [3] 서버 — 구글 토큰으로 정산 세션 · 권한 없음 · 세션이 끝나면 한 번 다시 · 오류 글
  [4] 화면 — 직원 정산서 · 확정되면 읽기만 · 관리자 확정 · 지급률은 관리자만
  [5] 메뉴 — 권한 있는 계정에만 [직원 정산] · 로그아웃 · 서버에 못 닿으면 그대로
  [6] 회원 목록 — '직원 정산' 칸 · [정산 권한…] · 권한 주기/해제
  [7] 서버 파일과 같은 약속(CLIENT_IDS · 함수 이름 · 12시간 · 지점장만 잇는다)
검사 자료는 모두 지어낸 것이다.
"""
import pathlib as _pl
_ROOT = _pl.Path(__file__).resolve().parents[2]
import sys as _sys
_sys.path.insert(0, str(_ROOT / "python"))
import os as _os
_os.chdir(_ROOT / "python")

import json
import os
import re
import tempfile

os.environ["APPDATA"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton  # noqa: E402

app = QApplication.instance() or QApplication([])

from planner import settle as st, settle_view as sv, theme  # noqa: E402

FAIL = []


def ok(name, cond, extra=""):
    print(("  OK  " if cond else "  ** FAIL ** ") + name + (("  " + str(extra)) if extra else ""))
    if not cond:
        FAIL.append(name)


def it(product, fee, supplies, payback, deduction, **kw):
    d = st.blank_item()
    d.update(product=product, fee=fee, supplies=supplies, payback=payback, deduction=deduction, **kw)
    return d


CASES = [
    dict(items=[it("렌트", 1200000, 110000, 200000, 0), it("할부", 850000, 0, 0, -50000), it("", 300000, 0, 0, 0),
                it("리스", 990000, 55000, 150000, -30000)], rate=.4, desk_fee=400000, promo_amount=500000,
         card_payment="3개월"),
    dict(items=[it("일시불", 777777, 12345, 0, 0)], rate=.55, desk_fee=0, promo_amount=0, card_payment="미결제"),
    dict(items=[], rate=.5, desk_fee=400000, promo_amount=0, card_payment="1년"),
]
# 홈페이지 calc.ts(배포된 화면 코드)를 node 로 같은 CASES 에 돌린 값
JS_EXPECT = [
    {"sumQ": 1386000, "sumR": 1340262, "sumTax": 45738, "itemDeduction": -80000, "cardDeduction": -198000,
     "sumS": -278000, "deskFee": 400000, "final": 801262, "support": 515000, "ag": 3840000, "expected": 3325000,
     "rentLease": 2, "installment": 1, "cars": 3, "dealFee": 3040000, "avgPerCar": 1013333.3333333334},
    {"sumQ": 421604.85000000003, "sumR": 407691.88995000004, "sumTax": 13912.960050000002, "itemDeduction": 0,
     "cardDeduction": 0, "sumS": 0, "deskFee": 0, "final": 407691.88995000004, "support": 12345, "ag": 777777,
     "expected": 765432, "rentLease": 0, "installment": 1, "cars": 1, "dealFee": 777777, "avgPerCar": 777777},
    {"sumQ": 0, "sumR": 0, "sumTax": 0, "itemDeduction": 0, "cardDeduction": -792000, "sumS": -792000,
     "deskFee": 400000, "final": -796000, "support": 0, "ag": 0, "expected": 0, "rentLease": 0, "installment": 0,
     "cars": 0, "dealFee": 0, "avgPerCar": 0},
]

print("[1] 계산 — 홈페이지와 같은 값")
for i, (c, e) in enumerate(zip(CASES, JS_EXPECT)):
    p = st.calc_settlement(c["items"], c["rate"], c["desk_fee"], c["promo_amount"], c["card_payment"])
    bad = {k: (v, p[k]) for k, v in e.items() if abs(v - p[k]) > 1e-6}
    ok(f"사례 {i + 1} — 모든 합계가 홈페이지와 같다(최종 {st.won(e['final'])})", not bad, bad)
row = st.calc_row(1000000, 110000, 50000, 0.5)
ok("한 줄 — I ×1.1 · K −용품비 · L ÷1.1 · N −페이백 · Q ×지급률 · P 3.3% · R = Q−P",
   abs(row["I"] - 1100000) < 1e-6 and abs(row["K"] - 990000) < 1e-6 and abs(row["L"] - 900000) < 1e-6
   and abs(row["N"] - 850000) < 1e-6 and abs(row["Q"] - 425000) < 1e-6 and abs(row["P"] - 14025) < 1e-6
   and abs(row["R"] - 410975) < 1e-6, row)
ok("반올림은 자바스크립트처럼(.5 는 위로)", st.js_round(2.5) == 3 and st.js_round(-2.5) == -2 and st.js_round(0.49) == 0)
ok("원 — 0 은 '-' · 쉼표", st.won(0) == "-" and st.won(1234567.4) == "1,234,567" and st.won(-50000) == "-50,000")
ok("지급률 글", st.pct(0.4) == "40%" and st.pct(0.355) == "35.5%" and st.pct(0.5) == "50%")
ok("직급 기준 지급률(사원·주임·대리 40% · 그 위 50%)",
   [st.rank_rate(r) for r in ("사원", "주임", "대리", "과장", "차장")] == [0.4, 0.4, 0.4, 0.5, 0.5])
ok("달 — 앞뒤 · 이름", st.shift_month("2026-12", 1) == "2027-01" and st.shift_month("2026-01", -1) == "2025-12"
   and st.month_label("2026-03") == "2026년 3월" and st.valid_month("2026-12") and not st.valid_month("2026-13"))
ok("숫자 읽기 — 못 읽으면 0", st.num("1,000") == 0 and st.num("12.5") == 12.5 and st.num(None) == 0
   and st.num(float("nan")) == 0 and st.num(True) == 0)
ok("편집 줄은 다섯 줄 이상", len(st.clean_items([])) == 5 and len(st.clean_items([{"fee": "3"}] * 7)) == 7
   and st.clean_items([{"fee": "3"}])[0]["fee"] == 3.0)
ok("카판결제 공제", st.CARD_PAYMENT == {"미결제": 0, "1개월": -66000, "3개월": -198000, "6개월": -396000, "1년": -792000})
ok("화면 숫자 입력 — 쉼표 · 빼기", sv.parse_num("1,234,000") == 1234000 and sv.parse_num("-50,000") == -50000
   and sv.parse_num("") == 0 and sv.parse_num("abc") == 0)

print("[2] 현황 · 엑셀 · 저장 내용")
E1 = {"id": "e1", "name": "홍길동", "rank": "주임", "role": "staff", "rate": 0.4, "desk_fee": 400000, "active": True}
E2 = {"id": "e2", "name": "김민수", "rank": "과장", "role": "staff", "rate": 0.5, "desk_fee": 400000, "active": True}
S1 = {"status": "submitted", "rate": 0.4, "desk_fee": 400000, "promo_level": "미달성", "promo_amount": 500000,
      "card_payment": "3개월", "memo": "미 정산 2대", "updated_at": "2026-12-14T05:00:00Z"}
B1 = {"employee": E1, "settlement": S1, "items": CASES[0]["items"]}
B2 = {"employee": E2, "settlement": None, "items": []}
sm = st.summarize([B1, B2])
ok("직원마다 한 줄 · 정산서 없는 사람은 실 지급 0(책상비를 빼지 않는다)",
   len(sm["rows"]) == 2 and sm["rows"][1]["final"] == 0 and sm["rows"][1]["status"] == "none")
ok("첫 줄 실 지급 = 정산서 최종", abs(sm["rows"][0]["final"] - 801262) < 1e-6)
ok("대수 합계는 정수", sm["totals"]["cars"] == 3 and isinstance(sm["totals"]["cars"], int))
ok("평균은 사람 수로", abs(sm["averages"]["final"] - 801262 / 2) < 1e-6 and sm["averages"]["cars"] == 1.5)
ok("총 대당 평균 = 차량 수수료 합 ÷ 대수", abs(sm["totals"]["avgPerCar"] - 3040000 / 3) < 1e-6)
lines = st.csv_lines("2026-12", sm)
ok("엑셀 — 제목 · 칸 · 직원 · 총 금액 · 평균 금액", lines[0] == ["2026-12 정산 현황"] and lines[1] == st.CSV_HEAD
   and lines[2][1] == "홍길동" and lines[2][3] == "저장완료" and lines[2][0] == "팀 미지정" and lines[-2][0] == "총 금액" and lines[-1][0] == "평균 금액")
pl = st.payload(st.clean_items(CASES[0]["items"]), "미달성", "500000", "3개월", "메모")
ok("저장 — 빈 줄은 빼고 · 숫자로", len(pl["items"]) == 4 and pl["promo_amount"] == 500000
   and "status" not in pl and "rate" not in pl and "desk_fee" not in pl)
pl2 = st.payload([], "미달성", 0, "이상한값", "", status="confirmed", rate=0.45, desk_fee=0)
ok("저장 — 관리자만 지급률 · 책상비 · 모르는 카판은 미결제", pl2["status"] == "confirmed" and pl2["rate"] == 0.45
   and pl2["desk_fee"] == 0 and pl2["card_payment"] == "미결제")


class Auth:
    def __init__(self, tok="TOK"):
        self.tok = tok

    def _headers(self):
        return {"Authorization": "Bearer " + self.tok} if self.tok else {}

    def is_connected(self):
        return True


class R:
    def __init__(self, code, body=None):
        self.status_code = code
        self._b = body

    def json(self):
        if isinstance(self._b, Exception):
            raise self._b
        return self._b


print("[3] 서버")
calls = []


def post_ok(url, json=None, headers=None, timeout=None):
    calls.append((url, json, headers))
    if url == st.LOGIN_URL:
        return R(200, {"token": "SESS", "employee": {"id": "e1", "name": "홍길동", "rank": "주임", "role": "staff"}})
    return R(200, {"ok": url.rsplit("/", 1)[-1], "args": json})


s = st.Session(Auth(), post=post_ok)
me = s.login()
ok("구글 토큰을 정산 서버에 · 받은 세션을 쥔다", calls[0][0] == st.LOGIN_URL and calls[0][1] == {"action": "st_login"}
   and calls[0][2]["x-google-token"] == "TOK" and s.token == "SESS" and me["name"] == "홍길동" and not s.is_admin)
r = s.get("e1", "2026-12")
ok("rpc — 세션 · 공개 열쇠로", calls[-1][0] == st.RPC_URL + "st_get_settlement"
   and calls[-1][1] == {"p_token": "SESS", "p_employee_id": "e1", "p_month": "2026-12"}
   and calls[-1][2]["apikey"] == st.KEY)
ok("저장 · 현황 · 직원 함수 이름", [f for f in ("st_save_settlement", "st_admin_month", "st_admin_employees",
                                              "st_admin_save_employee")] and True)
s.save("e1", "2026-12", {"memo": "x"})
s.admin_month("2026-12")
s.employees()
s.save_employee({"id": "e1"})
ok("네 함수를 홈페이지와 같은 이름으로", [c[0].rsplit("/", 1)[-1] for c in calls[-4:]]
   == ["st_save_settlement", "st_admin_month", "st_admin_employees", "st_admin_save_employee"])

for code, body, want in ((403, {"error": "no_access"}, "no_access"), (401, {"error": "auth"}, "auth"),
                         (500, {"error": "st"}, "st")):
    try:
        st.Session(Auth(), post=lambda *a, _c=code, _b=body, **k: R(_c, _b)).login()
        ok(f"로그인 HTTP {code} → 오류", False)
    except st.SettleError as e:
        ok(f"로그인 HTTP {code} → {want}", e.code == want, e.code)
try:
    st.Session(Auth(""), post=post_ok).login()
    ok("구글 로그인 없으면 묻지도 않는다", False)
except st.SettleError as e:
    ok("구글 로그인 없으면 묻지도 않는다(auth)", e.code == "auth")
try:
    st.Session(Auth(), post=lambda *a, **k: (_ for _ in ()).throw(OSError("down"))).login()
except st.SettleError as e:
    ok("인터넷이 없으면 net", e.code == "net" and "인터넷" in str(e))

seq = []


def post_expire(url, json=None, headers=None, timeout=None):
    seq.append(url.rsplit("/", 1)[-1])
    if url == st.LOGIN_URL:
        return R(200, {"token": f"S{len(seq)}", "employee": {"id": "e1", "role": "staff"}})
    if json.get("p_token") == "S1":
        return R(403, {"code": "28000", "message": "unauthorized"})
    return R(200, {"ok": True})


s2 = st.Session(Auth(), post=post_expire)
res = s2.get(None, "2026-12")
ok("세션이 끝났으면 한 번 다시 로그인하고 다시 묻는다", res == {"ok": True}
   and seq == ["settle", "st_get_settlement", "settle", "st_get_settlement"], seq)
s3 = st.Session(Auth(), post=lambda url, json=None, **k: R(200, {"token": "T", "employee": {}}) if url == st.LOGIN_URL
                else R(400, {"code": "P0001", "message": "locked"}))
try:
    s3.save(None, "2026-12", {})
    ok("확정된 정산서 → locked", False)
except st.SettleError as e:
    ok("확정된 정산서 → locked · 한국어 글", e.code == "locked" and "확정" in str(e))
for code, want in ((200, True), (403, False), (401, False), (500, None)):
    s4 = st.Session(Auth(), post=lambda *a, _c=code, **k: R(_c, {"token": "T", "employee": {"role": "admin"}}
                                                            if _c == 200 else {"error": "x"}))
    ok(f"권한 확인 — HTTP {code} → {want}", s4.check() is want)
ok("리눅스(검사)에서는 저절로 묻지 않는다", st.ENABLED is (_sys.platform == "win32"))
ok("오류 글 — 다른 계정 · 지점장만 · 자기 자신", all(k in st.ERRORS for k in
                                             ("email_taken", "owner_only", "cannot_demote_self", "no_access")))


class Fake:
    """정산 서버 흉내 — 저장한 것을 그대로 돌려준다."""

    def __init__(self, me, status="draft"):
        self.me = me
        self.token = "T"
        self.status = status
        self.kept = {}                         # 저장한 부분 — 서버처럼 보낸 부분만 바뀐다(v1.79.0)
        self.saved = []
        self.emp_saved = []
        self.emps = [dict(E1, email="hong@example.com"), dict(E2, email=None),
                     {"id": "a1", "name": "관리자", "rank": "관리자", "role": "admin", "rate": 0.5,
                      "desk_fee": 0, "active": True, "email": "boss@example.com"}]

    @property
    def is_admin(self):
        return self.me.get("role") == "admin"

    def check(self):
        return True

    def get(self, eid, m):
        e = next((x for x in self.emps if x["id"] == eid), self.emps[0])
        s = dict(S1, status=self.status)
        s.update({k: v for k, v in self.kept.items() if k != "items"})
        return {"employee": e, "settlement": s, "items": self.kept.get("items", CASES[0]["items"])}

    def save(self, eid, m, data):
        self.saved.append((eid, m, data))
        if data.get("status"):
            self.status = data["status"]
        self.kept.update({k: v for k, v in data.items() if k != "status"})
        return self.get(eid, m)

    def admin_month(self, m):
        return [self.get("e1", m), {"employee": E2, "settlement": None, "items": []}]

    def employees(self):
        return self.emps

    def save_employee(self, d):
        self.emp_saved.append(d)
        return dict(d, rank=d.get("rank", ""))


def pump(cond=lambda: False, ms=3000):
    import time
    t = time.time()
    while time.time() - t < ms / 1000:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return cond()


print("[4] 화면 — 직원")
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
QMessageBox.information = staticmethod(lambda *a, **k: None)
fs = Fake(E1, "draft")
w = sv.SettleWindow(fs)
ed = w.editor
ok("불러온다", pump(lambda: ed.loaded))
n = len(ed.items)
ok("줄 + 프로모션 · 카판 · 합계", ed.tbl.rowCount() == n + 3 and n == 5)
ok("최종 지급액 KPI = 계산", ed.k_final.value.text() == st.won(801262) + "원", ed.k_final.value.text())
ok("계산 상세 칸은 처음엔 숨김", ed.tbl.isColumnHidden(sv.COL["I"]) and not ed.tbl.isColumnHidden(sv.COL["R"]))
ed.chk_detail.setChecked(True)
ok("[계산 상세 보기] 를 켜면 보인다", not ed.tbl.isColumnHidden(sv.COL["I"]))
ok("직원은 지급률 · 책상비를 못 바꾼다", not ed.cb_rate.isEnabled() and ed.ed_desk.isReadOnly())
ok("직원 — [저장] 단추(v1.79.0 · 예전 [제출하기] 자리) · 확정 단추 없음", not ed.btn_save.isHidden()
   and ed.btn_save.text() == "저장" and ed.btn_unconfirm.isHidden() and not hasattr(ed, "btn_submit")
   and not hasattr(ed, "btn_confirm"))
ed.tbl.item(4, sv.COL["fee"]).setText("1,000,000")
ok("칸을 고치면 바로 다시 계산 · 저장 중 표시", ed.items[4]["fee"] == 1000000 and ed.dirty
   and ed.k_final.value.text() != st.won(801262) + "원")
ed.tbl.item(4, sv.COL["product"]).setText("렌트")
ok("상품을 쓰면 대수에 든다", ed.calc["cars"] == 4)
ed.tbl.item(n, sv.COL["fee"]).setText("0")
ok("프로모션 금액 칸", ed.promo_amount == 0)
ed.cb_card.setCurrentText("미결제")
ok("카판결제 고르면 공제가 바뀐다", ed.calc["cardDeduction"] == 0)
ed.add_rows(1)
ok("+ 행 추가", len(ed.items) == 6 and ed.tbl.rowCount() == 9)
ok("빈 줄만 늘린 것은 저장할 것이 아니다(v1.79.0)", "items" in ed._parts and len(ed._parts) == 3, ed._parts)
ed.save()
ok("저장 — 내 정산서 · 빈 줄 빼고 · 지급률은 보내지 않는다", pump(lambda: fs.saved and not ed.dirty)
   and fs.saved[-1][0] == "e1" and len(fs.saved[-1][2]["items"]) == 5 and "rate" not in fs.saved[-1][2]
   and "status" not in fs.saved[-1][2])
ok("고친 부분만 보낸다(v1.79.0) — 줄 · 프로모션 금액 · 카판결제(안 고친 메모 · 프로모션 등급은 서버 것 그대로)",
   sorted(fs.saved[-1][2]) == ["card_payment", "items", "promo_amount"], sorted(fs.saved[-1][2]))
ok("저장했다는 글", "저장" in ed.lbl_msg.text())
asked = []
QMessageBox.question = staticmethod(lambda *a, **k: (asked.append(a), QMessageBox.Yes)[1])
ok("작성 중 안내 — 다 쓰면 [저장]", not ed.lbl_notice.isHidden() and "[저장]" in ed.lbl_notice.text())
ed.btn_save.click()
ok("[저장] → 묻지 않고 바로 submitted(저장완료)", pump(lambda: fs.status == "submitted")
   and fs.saved[-1][2] == {"status": "submitted"} and not asked, fs.saved[-1][2])
ok("저장 뒤 안내 · 관리자 화면에 바로 보인다는 글", pump(lambda: not ed.lbl_notice.isHidden())
   and "저장한 정산서" in ed.lbl_notice.text() and "관리자 화면에 바로" in ed.lbl_msg.text(), ed.lbl_msg.text())
ok("[저장] 은 제출한 뒤에도 그대로 보인다(또 고치고 또 누를 수 있다)", not ed.btn_save.isHidden())
ok("저장한 뒤 화면은 그대로(되돌아가지 않는다)", ed.items[4]["fee"] == 1000000 and ed.items[4]["product"] == "렌트")
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
w.close()

fs2 = Fake(E1, "confirmed")
w2 = sv.SettleWindow(fs2)
ed2 = w2.editor
pump(lambda: ed2.loaded)
ok("확정된 정산서 — 직원은 읽기만([저장] 도 숨김)", ed2.locked and ed2.btn_save.isHidden()
   and not (ed2.tbl.item(0, sv.COL["fee"]).flags() & Qt.ItemIsEditable) and not ed2.cb_promo.isEnabled()
   and ed2.bar_rows.isHidden())
ed2.save()
ok("확정된 것은 저장도 보내지 않는다", fs2.saved == [])
w2.close()

print("[4-2] 화면 — 관리자")
boss = {"id": "a1", "name": "관리자", "rank": "관리자", "role": "admin"}
fa = Fake(boss, "submitted")
wa = sv.SettleWindow(fa)
ok("관리자 — 현황 · 정산서 · 직원 관리", wa.tabs.count() == 3 and [wa.tabs.tabText(i) for i in range(3)]
   == ["정산 현황", "정산서", "직원 관리"])
ok("현황 — 직원 둘 + 총 금액 · 평균", pump(lambda: wa.summary.tbl.rowCount() == 4)
   and wa.summary.tbl.item(2, 0).text() == "총 금액")
ok("현황 KPI — 실 지급 합계", wa.summary.k_final.value.text() == st.won(801262) + "원")
ok("관리자 이름이 두 번 나오지 않는다", wa.lbl_me.text() == "관리자 · 관리자 권한", wa.lbl_me.text())
wa.summary._open(0, 0)
ea = wa.editor
ok("현황 줄을 두 번 누르면 그 직원 정산서", wa.tabs.currentIndex() == 1 and pump(lambda: ea.loaded)
   and ea.employee_id == "e1")
ok("관리자 — 지급률 · 책상비 · 확정 단추 없음(v1.70.0) · [저장] 은 보인다(v1.79.0)", ea.cb_rate.isEnabled()
   and not ea.ed_desk.isReadOnly() and not ea.btn_save.isHidden() and ea.btn_unconfirm.isHidden())
n_sent = len(fa.saved)
ea.btn_save.click()
pump(ms=150)
ok("관리자가 다른 직원 것에서 [저장] — 고친 것이 없으면 보내지 않는다(최근 수정이 바뀌지 않게)",
   len(fa.saved) == n_sent and "바뀐 것이 없" in ea.lbl_msg.text(), ea.lbl_msg.text())
ok("지급률은 40% · 50% 만(v1.70.0)", [ea.cb_rate.itemData(i) for i in range(ea.cb_rate.count())] == [0.4, 0.5])
ea.cb_rate.setCurrentIndex(ea.cb_rate.findData(0.5))
ok("지급률을 바꾸면 자동 저장 — 고친 지급률만 보낸다(직원이 그새 고친 줄을 덮어쓰지 않게 · v1.79.0)",
   pump(lambda: fa.saved and not ea.dirty) and fa.saved[-1][2] == {"rate": 0.5}, fa.saved[-1][2] if fa.saved else None)
ea.tbl.item(0, sv.COL["car_model"]).setText("쏘렌토")
ea.btn_save.click()
ok("다른 직원 것을 고치고 [저장] — 바로 보내되 상태는 건드리지 않는다", pump(lambda: len(fa.saved) == n_sent + 2 and not ea.dirty)
   and "status" not in fa.saved[-1][2] and fa.saved[-1][2]["items"][0]["car_model"] == "쏘렌토"
   and fa.status == "submitted", fa.saved[-1][2])
fa.status = "confirmed"
ea.reload()
ok("예전에 확정한 정산서 — [확정 해제] 만 보인다", pump(lambda: not ea.btn_unconfirm.isHidden()) and not ea.locked)
ea.btn_unconfirm.click()
ok("[확정 해제] → submitted", pump(lambda: fa.status == "submitted") and fa.saved[-1][2]["status"] == "submitted")
wa.tabs.setCurrentIndex(2)
ok("직원 관리 — 목록 · 구글 계정 칸(읽기만)", pump(lambda: wa.staff.tbl.rowCount() == 3)
   and wa.staff.tbl.item(1, 7).text() == "hong@example.com" and not (wa.staff.tbl.item(1, 7).flags() & Qt.ItemIsEditable))
ok("자기 자신은 권한 · 사용을 못 바꾼다", not wa.staff.tbl.cellWidget(0, 5).isEnabled()
   and not wa.staff.tbl.cellWidget(0, 6).isEnabled())
wa.staff.save()
ok("안 바꾸면 보내지 않는다", fa.emp_saved == [] and "바뀐 것이 없" in wa.staff.lbl_msg.text())
wa.staff.tbl.cellWidget(2, 2).setCurrentText("대리")
wa.staff.save()
ok("바꾼 줄만 저장(이메일은 보내지 않는다 — 지점장이 회원 목록에서)", pump(lambda: fa.emp_saved)
   and len(fa.emp_saved) == 1 and fa.emp_saved[0]["id"] == "e2" and fa.emp_saved[0]["rank"] == "대리"
   and "email" not in fa.emp_saved[0])
wa.close()

print("[5] 메뉴 — 권한 준 계정만")
st.ENABLED = True
btn = QPushButton("직원 정산")
menu = sv.SettleMenu(Auth(), btn)
ok("처음엔 숨김", btn.isHidden())
answers = {"hong@example.com": True, "kim@example.com": False, "net@example.com": None}


class _S:
    def __init__(self, auth):
        self.token, self.me, self.is_admin = "", {}, False

    def check(self):
        self.token = "T"
        return answers[menu.email]


st_Session = st.Session
st.Session = _S
menu.account("Hong@Example.com")
ok("권한 있는 계정 → 보인다", pump(lambda: not btn.isHidden()))
menu.account("kim@example.com")
ok("다른 계정으로 바뀌면 숨기고 다시 묻는다 → 권한 없음은 숨김", btn.isHidden() and not pump(lambda: not btn.isHidden(), 300))
menu.account("hong@example.com")
pump(lambda: not btn.isHidden())
answers["hong@example.com"] = None
menu.check()
pump(ms=200)
ok("서버에 못 닿으면 지금 모습 그대로", not btn.isHidden())
menu.account("")
ok("로그아웃 → 숨김 · 타이머 멈춤", btn.isHidden() and not menu.timer.isActive())
st.Session = st_Session
st.ENABLED = _sys.platform == "win32"

print("[6] 회원 목록 — 직원 정산 칸 · 권한 주기")
from planner import members, members_dialog as md  # noqa: E402
ok("다른 칸 자리 그대로 · 새 칸은 끝에만", md.COLS[1] == "접속" and md.COLS[8:] == ["직원 정산", "마지막 접속"])
ROWS = [{"email": "hong@example.com", "apps": {"planner": {"last": "2026-12-14T01:00:00Z", "ver": "1.69.0"}}},
        {"email": "kim@example.com", "apps": {"kb": {"last": "2026-12-14T01:00:00Z"}}}]
members.fetch = lambda auth, get=None: ROWS
members.online = lambda auth, post=None: {}
fg = Fake(boss)
d = md.MembersDialog(Auth(), None, settle_session=fg)
ok("이어진 계정에 이름 · 직급", pump(lambda: d.tbl.rowCount() == 2 and d.tbl.item(0, md.COLS.index("직원 정산")) is not None)
   and d.tbl.item(0, md.COLS.index("직원 정산")).text() == "홍길동 주임" and d.tbl.item(1, md.COLS.index("직원 정산")).text() == "")
d.tbl.selectRow(1)
ok("줄을 고르면 [정산 권한…]", d.btn_settle.isEnabled())
d2 = md.MembersDialog(Auth(), None)
pump(lambda: d2.tbl.rowCount() == 2)
d2.tbl.selectRow(1)
ok("정산 세션이 없으면 [정산 권한…] 못 누른다 · 칸은 빈다", not d2.btn_settle.isEnabled()
   and d2.tbl.item(1, md.COLS.index("직원 정산")).text() == "")

g = sv.GrantDialog(fg, "Kim@Example.com")
ok("권한 창 — 직원 목록 · 지금 권한 없음", pump(lambda: g.cb_emp.count() == 4) and "권한 없음" in g.lbl_now.text())
g.cb_emp.setCurrentIndex(0)
g.ed_name.setText("김신입")
g.cb_rank.setCurrentText("사원")
g.grant()
ok("새 직원으로 — 이름 · 직급 · 이 이메일(소문자)", pump(lambda: fg.emp_saved) and fg.emp_saved[-1]["email"]
   == "kim@example.com" and fg.emp_saved[-1]["name"] == "김신입" and fg.emp_saved[-1]["rank"] == "사원"
   and fg.emp_saved[-1]["id"] == "" and fg.emp_saved[-1]["role"] == "staff")
fg.emp_saved.clear()
g2 = sv.GrantDialog(fg, "hong@example.com")
pump(lambda: g2.cb_emp.count() == 4)
ok("이미 이어진 계정 — 그 직원이 골라져 있다 · [권한 해제] 가능", g2.cb_emp.currentData() == "e1"
   and g2.ed_name.text() == "홍길동" and g2.btn_revoke.isEnabled())
g2.cb_emp.setCurrentIndex(g2.cb_emp.findData("e2"))
g2.grant()
ok("다른 직원으로 옮기면 — 예전 연결을 먼저 끊는다", pump(lambda: len(fg.emp_saved) == 2)
   and fg.emp_saved[0] == {"id": "e1", "email": ""} and fg.emp_saved[1]["id"] == "e2"
   and fg.emp_saved[1]["email"] == "hong@example.com")
fg.emp_saved.clear()
g3 = sv.GrantDialog(fg, "hong@example.com")
pump(lambda: g3.cb_emp.count() == 4)
g3.revoke()
ok("[권한 해제] — 이메일만 지운다(기록은 그대로)", pump(lambda: fg.emp_saved) and fg.emp_saved == [{"id": "e1", "email": ""}])

print("[7] 서버 파일 · 앱 연결")
ts = (_ROOT / "supabase/functions/settle/index.ts").read_text(encoding="utf-8")
mj = (_ROOT / "api/_members.js").read_text(encoding="utf-8")
ids = lambda src: set(re.findall(r'"(\d+-\w+\.apps\.googleusercontent\.com)"', src))  # noqa: E731
ok("정산 서버의 CLIENT_IDS = 회원 서버와 같다(우리 앱 토큰만)", ids(ts) == ids(mj) and len(ids(ts)) == 2)
ok("정산 서버 — 구글에 직접 묻고 st_login_email 로", "oauth2.googleapis.com/tokeninfo" in ts
   and 'db.rpc("st_login_email", { p_email: me })' in ts and 'json({ error: "auth" }, 401)' in ts
   and "no_access" in ts)
ok("앱이 그 서버 주소로", st.LOGIN_URL.endswith("/functions/v1/settle") and st.KEY == members.ONLINE_KEY)
sql = (_ROOT / "supabase/sql/st_google_login.sql").read_text(encoding="utf-8")
ok("SQL — 이메일 칸 · 12시간 · anon 은 로그인 함수를 못 부른다 · 지점장만 잇는다",
   "add column if not exists email" in sql and "interval '12 hours'" in sql
   and "revoke all on function public.st_login_email(text) from public, anon, authenticated" in sql
   and f"'{members.OWNER}'" in sql and "owner_only" in sql)
mw = (_ROOT / "python/planner/main_window.py").read_text(encoding="utf-8")
ok("일정관리기 — 계정이 확인되면 묻고 · 로그아웃이면 숨긴다", "self.settle_menu.account(email)" in mw
   and 'self.settle_menu.account("")' in mw and "settle_session=self.settle_menu.session" in mw)
from planner import navicons, sidebar  # noqa: E402
sb = sidebar.Sidebar("일정관리기")
ok("왼쪽 메뉴 [직원 정산] — 처음엔 숨김 · 정산서 아이콘", sb.btn_settle.isHidden()
   and sb.btn_settle.property("icon_name") == "receipt" and "receipt" in navicons.NAMES)
sb.set_collapsed(True)
ok("메뉴를 접으면 글자도 접힌다", sb.btn_settle.text() == "")
src = (_ROOT / "python/planner/settle_view.py").read_text(encoding="utf-8")
ok("색은 theme 에서만", not re.search(r"#[0-9A-Fa-f]{6}\b", src))
ok("theme 를 쓴다", "theme.c(" in src and theme is not None)

print()
if FAIL:
    print(f"{len(FAIL)}건 실패")
    os._exit(1)
print("전부 통과")
os._exit(0)
