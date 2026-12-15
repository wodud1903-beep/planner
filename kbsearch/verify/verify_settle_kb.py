"""직원 정산(kb-v1.27.0) — 업무자료검색 쪽. 화면 · 계산은 일정관리기와 같은 파일(settle · settle_view — verify_macro [6]).

  · 위쪽 [직원 정산] 단추는 처음엔 숨김 — 권한 있는 계정만(서버가 확인)
  · 로그인하면 묻고 · 로그아웃이면 숨긴다
"""
import pathlib as _pl
import sys as _sys

_HERE = _pl.Path(__file__).resolve().parent
_sys.path.insert(0, str(_HERE.parent))
_sys.path.insert(0, str(_HERE))

import os  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402

os.environ["APPDATA"] = tempfile.mkdtemp()
tempfile.tempdir = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from fake_google import FakeGoogle  # noqa: E402
from kbsearch import settle as st  # noqa: E402
from kbsearch.main_window import MainWindow  # noqa: E402
from kbsearch.settings import Settings  # noqa: E402

FAIL = []


def ok(name, cond, extra=""):
    print(("  OK  " if cond else "  ** FAIL ** ") + name + (("  " + str(extra)) if extra else ""))
    if not cond:
        FAIL.append(name)


def wait(cond, sec=3.0):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return cond()


print("[1] 계산 — 홈페이지와 같은 값(한 사례)")
items = [dict(st.blank_item(), product="렌트", fee=1200000, supplies=110000, payback=200000),
         dict(st.blank_item(), product="할부", fee=850000, deduction=-50000),
         dict(st.blank_item(), fee=300000),
         dict(st.blank_item(), product="리스", fee=990000, supplies=55000, payback=150000, deduction=-30000)]
c = st.calc_settlement(items, 0.4, 400000, 500000, "3개월")
ok("최종 지급액 801,262원 · 3대", st.js_round(c["final"]) == 801262 and c["cars"] == 3, c["final"])

print("[2] 위쪽 [직원 정산] 단추")
g = FakeGoogle().install()
w = MainWindow(Settings.load())
ok("처음엔 숨김", w.btn_settle.isHidden())
ok("정산 메뉴가 그 단추를 맡는다", w.settle_menu.btn is w.btn_settle)

st.ENABLED = True
answers = {}


class _S:
    def __init__(self, auth):
        self.token, self.me, self.is_admin = "", {}, False

    def check(self):
        self.token = "T"
        return answers.get(w.settle_menu.email, False)


st.Session = _S
answers["hong@example.com"] = True
w.settle_menu.account("hong@example.com")
ok("권한 있는 계정 → 보인다", wait(lambda: not w.btn_settle.isHidden()))
w.settle_menu.account("")
ok("로그아웃 → 숨김", w.btn_settle.isHidden())
src = (_HERE.parent / "kbsearch" / "main_window.py").read_text(encoding="utf-8")
ok("로그인하면 묻고 · 로그아웃이면 숨긴다(refresh_account)",
   "self.settle_menu.account(self.gauth.email)" in src and 'self.settle_menu.account("")' in src)

print()
print(f"{len(FAIL)}건 실패" if FAIL else "전부 통과", flush=True)
os._exit(1 if FAIL else 0)
