"""v1.70.0 — 직원 정산서 고침(지점장 신고 · 요청).

  [1] 행을 늘려도 프로모션 · 카판 드롭다운이 일반 줄에 두 벌로 남지 않는다
  [2] [↶ 삭제 되돌리기] — 지운 행을 제자리에 · 여러 번 · Ctrl+Z · 다른 정산서로 가면 비운다
  [3] 창을 넓히면 칸도 같이 넓어진다 · 좁으면 기본 너비
  [4] 글자는 가운데 · 숫자는 오른쪽
  [5] 정산 현황 — '최근 수정' 이 오늘이면 노랗게
  [6] 자동 저장 — 고치면 잠깐 뒤 저절로 · X 를 눌러도 저장 · 다른 달로 가도 저장 · [저장] [확정하기] 단추 없음
  [7] 지급률은 40% · 50% 둘만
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
from datetime import datetime, timedelta, timezone

os.environ["APPDATA"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QComboBox, QMessageBox  # noqa: E402

app = QApplication.instance() or QApplication([])

from planner import settle as st, settle_view as sv, theme  # noqa: E402

FAIL = []


def ok(name, cond, extra=""):
    print(("  OK  " if cond else "  ** FAIL ** ") + name + (("  " + str(extra)) if extra else ""))
    if not cond:
        FAIL.append(name)


def item(product, fee, customer=""):
    d = st.blank_item()
    d.update(product=product, fee=fee, customer=customer)
    return d


E1 = {"id": "e1", "name": "홍길동", "rank": "주임", "role": "staff", "rate": 0.4, "desk_fee": 400000, "active": True}
E2 = {"id": "e2", "name": "김민수", "rank": "과장", "role": "staff", "rate": 0.5, "desk_fee": 400000, "active": True}
ITEMS = [item("렌트", 1000000, "가나상사"), item("할부", 500000, "다라"), item("리스", 700000, "마바")]
NOW = datetime.now(timezone.utc)


class Fake:
    def __init__(self, me):
        self.me = me
        self.token = "T"
        self.saved = []

    @property
    def is_admin(self):
        return self.me.get("role") == "admin"

    def check(self):
        return True

    def get(self, eid, m):
        return {"employee": E1, "settlement": {"status": "draft", "rate": 0.4, "desk_fee": 400000,
                                               "promo_level": "미달성", "promo_amount": 0, "card_payment": "미결제",
                                               "memo": "", "updated_at": NOW.isoformat()},
                "items": [dict(x) for x in ITEMS]}

    def save(self, eid, m, data):
        self.saved.append((eid, m, data))
        b = self.get(eid, m)
        b["settlement"]["status"] = data.get("status") or "draft"
        return b

    def admin_month(self, m):
        old = (NOW - timedelta(days=3)).isoformat()
        return [self.get("e1", m),
                {"employee": E2, "settlement": {"status": "submitted", "rate": 0.5, "desk_fee": 400000,
                                                "promo_level": "미달성", "promo_amount": 0, "card_payment": "미결제",
                                                "memo": "", "updated_at": old}, "items": []}]

    def employees(self):
        return [E1, E2]

    def save_employee(self, d):
        return d


def pump(cond=lambda: False, ms=3000):
    t = time.time()
    while time.time() - t < ms / 1000:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return cond()


QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
QMessageBox.information = staticmethod(lambda *a, **k: None)
w = sv.SettleWindow(Fake(E1))
ed = w.editor
ok("불러온다", pump(lambda: ed.loaded))


def combos():
    """(줄, 칸) → 칸 위젯이 드롭다운인 곳."""
    out = []
    for r in range(ed.tbl.rowCount()):
        for c in range(ed.tbl.columnCount()):
            if isinstance(ed.tbl.cellWidget(r, c), QComboBox):
                out.append((r, c))
    return out


print("[1] 프로모션 · 카판 드롭다운이 두 벌로 남지 않는다")
n = len(ed.items)
ok("처음 — P · C 줄에만", combos() == [(n, 3), (n + 1, 3)], combos())
ed.add_rows(1)
ed.add_rows(5)
n = len(ed.items)
ok("행을 늘려도 P · C 줄에만(일반 줄에 미달성 · 미결제가 남지 않는다)", combos() == [(n, 3), (n + 1, 3)], combos())
ed.tbl.setCurrentCell(n - 1, 1)
ed.delete_row()
n = len(ed.items)
ok("행을 지워도 P · C 줄에만", combos() == [(n, 3), (n + 1, 3)], combos())
ok("P · C 드롭다운이 지금 값", ed.cb_promo.currentText() == "미달성" and ed.cb_card.currentText() == "미결제")

print("[2] 삭제 되돌리기")
ed.reload()
pump(lambda: ed.loaded and len(ed.items) == 5 and not ed.dirty)
ok("처음엔 [되돌리기] 가 꺼져 있다", not ed.btn_undo.isEnabled())
ed.tbl.setCurrentCell(1, 1)
ed.delete_row()
ok("2번 행 삭제 — 다섯 줄 유지 · [되돌리기] 켜짐",
   len(ed.items) == 5 and ed.items[1]["customer"] == "마바" and ed.btn_undo.isEnabled())
ed.tbl.setCurrentCell(0, 1)
ed.delete_row()
ok("1번 행도 삭제", ed.items[0]["customer"] == "마바")
ed.undo_delete()
ok("되돌리기 1 — 마지막에 지운 1번 행이 제자리", [x["customer"] for x in ed.items[:2]] == ["가나상사", "마바"]
   and len(ed.items) == 5)
ed.undo_delete()
ok("되돌리기 2 — 2번 행도 제자리 · 줄 수는 지우기 전과 같다",
   [x["customer"] for x in ed.items[:3]] == ["가나상사", "다라", "마바"] and len(ed.items) == 5, len(ed.items))
ok("다 되돌리면 [되돌리기] 꺼짐", not ed.btn_undo.isEnabled())
ok("되살린 값이 표에도", ed.tbl.item(1, sv.COL["customer"]).text() == "다라"
   and ed.tbl.item(1, sv.COL["fee"]).text() == "500,000")
ed.add_rows(3)
ed.tbl.setCurrentCell(7, 1)
ed.delete_row()
ed.undo_delete()
ok("빈 줄이 많을 때도 줄 수 그대로", len(ed.items) == 8)
ed.tbl.setCurrentCell(0, 1)
ed.delete_row()
ed.reload()
ok("다시 불러오면 되돌릴 것은 비운다", pump(lambda: not ed.deleted) and not ed.btn_undo.isEnabled())

print("[3] 창을 넓히면 칸도 넓어진다")
base = [80, 100, 120]
ok("좁으면 기본 너비", sv.fit_widths(base, 200) == base)
wide = sv.fit_widths(base, 600)
ok("넓으면 비율대로 · 합이 창 너비", sum(wide) == 600 and wide[0] == 160 and wide[1] == 200, wide)
w.resize(1000, 800)
w.show()
pump(ms=200)
small = ed.tbl.columnWidth(sv.COL["customer"])
w.resize(2400, 900)
pump(ms=300)
big = ed.tbl.columnWidth(sv.COL["customer"])
vis = [i for i in range(ed.tbl.columnCount()) if not ed.tbl.isColumnHidden(i)]
ok("창을 넓히니 칸이 넓어졌다", big > small, (small, big))
ok("보이는 칸 합 = 표 너비(오른쪽 빈틈 없음)",
   abs(sum(ed.tbl.columnWidth(i) for i in vis) - ed.tbl.viewport().width()) <= 1)
ed.chk_detail.setChecked(True)
pump(ms=100)
vis = [i for i in range(ed.tbl.columnCount()) if not ed.tbl.isColumnHidden(i)]
ok("계산 상세 칸을 켜도 다시 맞춘다",
   sum(ed.tbl.columnWidth(i) for i in vis) >= ed.tbl.viewport().width() - 1)
ed.chk_detail.setChecked(False)

print("[4] 글자는 가운데 · 숫자는 오른쪽")


def align(r, c):
    return int(ed.tbl.item(r, c).textAlignment()) & int(Qt.AlignHorizontal_Mask)


H, R = int(Qt.AlignHCenter), int(Qt.AlignRight)
n = len(ed.items)
ok("글자 칸(상품 · 대표자명 · 차종 · DB경로 · No) 가운데",
   all(align(0, sv.COL[k]) == H for k in ("no", "db_route", "finance", "product", "customer", "car_model")))
ok("숫자 칸(차량가액 · 수수료 · 공제 · 소득세 · 최종) 오른쪽",
   all(align(0, sv.COL[k]) == R for k in ("car_price", "fee", "supplies", "payback", "deduction", "P", "Q", "R")))
ok("P · C · 합계 이름도 가운데", align(n, 0) == H and align(n, 1) == H and align(n + 1, 1) == H
   and align(n + 2, 0) == H)
ok("합계 숫자는 오른쪽", align(n + 2, sv.COL["R"]) == R and align(n + 2, sv.COL["fee"]) == R)
ok("머리글 가운데", int(ed.tbl.horizontalHeader().defaultAlignment()) & int(Qt.AlignHCenter))

print("[5] 정산 현황 — 오늘 고친 정산서는 노랗게")
wa = sv.SettleWindow(Fake({"id": "a1", "role": "admin"}))
sp = wa.summary
sp.load(st.this_month())
ok("현황을 불러온다", pump(lambda: sp.tbl.rowCount() == 4 and sp.tbl.item(0, 10) is not None))
yellow = theme.row_tint("yellow").lower()
c_today = sp.tbl.item(0, 10).background().color().name().lower()
c_old = sp.tbl.item(1, 10).background().color().name().lower() if sp.tbl.item(1, 10).background().style() else ""
ok("오늘 고친 줄의 '최근 수정' 은 노랑", c_today == yellow, c_today)
ok("3일 전 줄은 칠하지 않는다", c_old != yellow, c_old)
ok("이름 · 상태는 가운데 · 금액은 오른쪽",
   int(sp.tbl.item(0, 0).textAlignment()) & int(Qt.AlignHCenter)
   and int(sp.tbl.item(0, 5).textAlignment()) & int(Qt.AlignRight))

print("[6] 자동 저장")
fs = Fake(E1)
w6 = sv.SettleWindow(fs)
e6 = w6.editor
pump(lambda: e6.loaded)
ok("[확정하기] · [제출하기] 단추가 없다 · [저장] 은 있다(v1.79.0 — 예전 [제출하기] 자리)", e6.btn_save.text() == "저장"
   and not hasattr(e6, "btn_confirm") and not hasattr(e6, "btn_submit")
   and not any(b.text() in ("확정하기", "제출하기") for b in w6.findChildren(sv.QPushButton)))
e6.tbl.item(0, sv.COL["car_model"]).setText("그랜저")
ok("고치자마자는 아직 보내지 않는다(잠깐 기다린다)", not fs.saved and e6.dirty)
ok("잠깐 뒤 저절로 저장", pump(lambda: fs.saved and not e6.dirty, 4000)
   and fs.saved[-1][2]["items"][0]["car_model"] == "그랜저")
ok("자동 저장됐다는 글", "자동 저장" in e6.lbl_msg.text(), e6.lbl_msg.text())
n_before = len(fs.saved)
for k in range(5):                                         # 연달아 고치면 한 번만
    e6.tbl.item(1, sv.COL["car_model"]).setText(f"쏘나타{k}")
pump(lambda: len(fs.saved) > n_before and not e6.dirty, 4000)
ok("연달아 고치면 멈춘 뒤 한 번만 저장", len(fs.saved) == n_before + 1
   and fs.saved[-1][2]["items"][1]["car_model"] == "쏘나타4", len(fs.saved) - n_before)
e6.tbl.item(2, sv.COL["car_model"]).setText("레이")
m0 = e6.month
w6.nav.go(st.shift_month(m0, -1))
ok("다른 달로 넘어가면 고친 것을 먼저 저장(묻지 않는다)", e6.month != m0
   and pump(lambda: any(x[1] == m0 and x[2]["items"][2]["car_model"] == "레이" for x in fs.saved)))
pump(lambda: e6.loaded and not e6.dirty)
e6.tbl.item(0, sv.COL["car_model"]).setText("모델 Y")
n_before = len(fs.saved)
w6.close()
ok("X 로 닫아도 바로 저장", len(fs.saved) == n_before + 1 and fs.saved[-1][2]["items"][0]["car_model"] == "모델 Y"
   and fs.saved[-1][1] == st.shift_month(m0, -1))
ok("닫으면서 저장했으니 남은 것 없음", not e6.dirty)


menu = sv.SettleMenu.__new__(sv.SettleMenu)
menu.win = sv.SettleWindow(fs)
pump(lambda: menu.win.editor.loaded)
menu.win.editor.tbl.item(0, sv.COL["car_model"]).setText("아반떼")
n_before = len(fs.saved)
menu.shutdown()
ok("프로그램을 꺼도 열린 정산서는 저장", len(fs.saved) == n_before + 1
   and fs.saved[-1][2]["items"][0]["car_model"] == "아반떼")


class Down(Fake):
    def save(self, eid, m, data):
        raise st.SettleError("net", "서버에 닿지 못했습니다")


fd = Down(E1)
w7 = sv.SettleWindow(fd)
e7 = w7.editor
pump(lambda: e7.loaded)
e7.tbl.item(0, sv.COL["car_model"]).setText("K5")
asked = []
QMessageBox.question = staticmethod(lambda *a, **k: (asked.append(a[2]), QMessageBox.No)[1])
w7.show()
w7.close()
ok("저장을 못 하면 닫을지 묻고 · '아니오' 면 창은 그대로", asked and "저장하지 못했습니다" in asked[-1] and w7.isVisible())
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
w7.close()
ok("'예' 면 닫는다", not w7.isVisible())

print("[7] 지급률은 40% · 50% 둘만")
ok("고를 수 있는 지급률", st.RATES == [0.4, 0.5])
wa.tabs.setCurrentIndex(1)
pump(lambda: wa.editor.loaded)
ok("정산서 지급률 목록", [wa.editor.cb_rate.itemText(i) for i in range(wa.editor.cb_rate.count())] == ["40%", "50%"])
wa.tabs.setCurrentIndex(2)
ok("직원 관리 — 지급률은 자동 · 40% · 50%", pump(lambda: wa.staff.tbl.rowCount() == 2)
   and [wa.staff.tbl.cellWidget(0, 3).itemText(i) for i in range(3)] == ["자동(40%)", "40%", "50%"])
cb = wa.staff.tbl.cellWidget(1, 3)
cb.setCurrentIndex(2)
ok("50% 를 고르면 0.5 로 보낸다", wa.staff._row_data(1)["rate_override"] == 0.5)
cb.setCurrentIndex(0)
ok("자동이면 비워 보낸다(직급 기준)", wa.staff._row_data(1)["rate_override"] == "")
wa.staff.tbl.cellWidget(0, 2).setCurrentText("과장")
ok("직급을 바꾸면 '자동' 글이 따라간다", wa.staff.tbl.cellWidget(0, 3).itemText(0) == "자동(50%)")
wa.close()

print()
print("실패 %d개" % len(FAIL) if FAIL else "모두 통과")
sys_exit = 1 if FAIL else 0
raise SystemExit(sys_exit)
