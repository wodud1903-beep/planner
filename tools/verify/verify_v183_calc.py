"""v1.83 — 수당계산기: 지급율 · 수당율 오타를 조용히 넘기지 않는다 · 1원 오차 · 조건 한 줄."""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["APPDATA"] = os.environ["HOME"] = tempfile.mkdtemp(prefix="v183_")
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "python"))

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from planner import commission, commission_tab, rate_dialog  # noqa: E402

app = QApplication.instance() or QApplication([])
FAIL = []


def ok(name, cond, extra=""):
    print(("  OK  " if cond else "  ** FAIL ** ") + name + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAIL.append(name)


print("[1] 계산")
ok("정수로 떨어지는 금액이 소수 오차로 1원 적지 않다", commission.calc(89100000, 4.1, True, 100) == 3211407,
   commission.calc(89100000, 4.1, True, 100))
ok("원래 버리던 소수점 아래는 그대로 버린다", commission.calc(57035000, 4.1, False, 70) == 1367859)
for s, want in (("80%", 80.0), (" 5.5 ", 5.5), ("80％", 80.0), ("5,5", None), ("칠십", None), ("", None), ("-3", None), ("nan", None)):
    ok(f"% 칸 읽기 {s!r}", commission.percent_of(s) == want, commission.percent_of(s))

print("[2] 수당계산기 탭")
commission.load_rates = lambda: {"hyundai": [("가차", 5.0, False), ("나차", 4.1, True)], "kia": [("다차", 6.0, False)]}
tab = commission_tab.CommissionTab()
pg = tab.pages["hyundai"]
pg.cmb_car.setCurrentIndex(1)
pg.ed_price.setText("30,000,000")
pg.recalc()
base = pg._value
ok("조건 한 줄", pg.lbl_cond.text() == "가차 · 지급율 70% · 수당율 5% (승용차)", pg.lbl_cond.text())
pg.chk_tax.setChecked(True)
ok("면세도 적힌다", "면세" in pg.lbl_cond.text())
pg.chk_tax.setChecked(False)
pg.ed_pay.setText("80%")
pg.recalc()
ok('"80%" 는 80 으로(예전엔 조용히 70)', pg._value == commission.calc(30000000, 5.0, False, 80) != base and "80%" in pg.lbl_cond.text())
pg._copy()
ok("복사하면 알린다", "복사" in pg.lbl_cap.text() and QApplication.clipboard().text() == str(pg._value))
pg.ed_pay.setText("5,5")
pg.recalc()
ok('"5,5" 는 계산하지 않고 알린다', pg._value == 0 and "숫자로만" in pg.lbl_need.text() and not pg.btn_copy.isEnabled()
   and pg.lbl_cond.text() == "" and pg.ed_pay.property("bad") is True, pg.lbl_need.text())
ok("값이 바뀌면 '(복사했습니다)' 가 남지 않는다", "복사" not in pg.lbl_cap.text())
pg.ed_pay.setText("")
pg.recalc()
ok("비우면 기본 70", pg._value == base and pg.ed_pay.property("bad") is False)

print("[3] 수당율 관리 창 — 오타가 있는 줄을 말없이 빼고 저장하지 않는다")
saved, msgs = [], []
commission.save_rates = lambda r: saved.append(r)
QMessageBox.warning = staticmethod(lambda *a, **k: msgs.append(a[2]))
QMessageBox.information = staticmethod(lambda *a, **k: msgs.append(a[2]))
d = rate_dialog.RateDialog()
t = d.pages["hyundai"].tbl
t.item(0, 1).setText("5,5")
d.tabs.setCurrentIndex(1)
d._ok()
ok("저장을 멈추고 어느 차종인지 알린다", not saved and msgs and "가차" in msgs[-1] and "5,5" in msgs[-1], msgs)
ok("그 줄 · 그 칸으로 데려간다", d.tabs.currentIndex() == 0 and (t.currentRow(), t.currentColumn()) == (0, 1))
t.item(0, 1).setText("5.5%")
t.insertRow(t.rowCount())                       # 빈 줄은 괜찮다
d._ok()
ok("고치면 저장된다(빈 줄은 건너뛴다)", len(saved) == 1 and saved[0]["hyundai"] == [("가차", 5.5, False), ("나차", 4.1, True)], saved)
d = rate_dialog.RateDialog()
d.pages["kia"].tbl.item(0, 0).setText("")
d._ok()
ok("이름 없이 수당율만 있는 줄도 알린다", len(saved) == 1 and "이름이 없습니다" in msgs[-1], msgs[-1])

print("\n" + (f"{len(FAIL)}건 실패" if FAIL else "전부 통과"))
sys.exit(1 if FAIL else 0)
