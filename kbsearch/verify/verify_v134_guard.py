"""kb-v1.34 — 공통 자료를 덮어쓰지 않는지(화면 쪽): [시트로 올리기] 안내 글 · 편집 창 닫기 확인 · 창 잠그기.

합치는 계산 · 올리기는 verify_sync [10-2] [10-3] 이 본다.
"""
import os
import pathlib as _pl
import sys as _sys
import tempfile
import faulthandler
import threading
import time

_HERE = _pl.Path(__file__).resolve().parent
_sys.path.insert(0, str(_HERE.parent))
_sys.path.insert(0, str(_HERE))
os.environ["APPDATA"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from fake_google import FakeAuth, FakeGoogle  # noqa: E402
from kbsearch import busy, config, google_auth, kb, main_window, sheets_kb, sync  # noqa: E402
from kbsearch.kb_view import KbEditDialog  # noqa: E402

FAIL = []
faulthandler.dump_traceback_later(40, exit=True)      # 어디서 멈췄는지


def ok(name, cond, extra=""):
    print(("  OK  " if cond else "  ** FAIL ** ") + name + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAIL.append(name)


app = QApplication.instance() or QApplication([])
g = FakeGoogle().install()
ADMIN = config.KB_ADMINS[0]
FX = {"id": "FX1", "name": "표.png", "mime": "image/png", "size": 3}


def put_sheet(*rows):
    g.kb_rows = [["심사서류", "", t, "", b, ""] for t, b, _f in rows]
    g.kb_g = [sheets_kb._files_cell(t, f or []) for t, _b, f in rows]


print("[1] 올리기 전에 보여 주는 글")
put_sheet(("가", "1", [FX]), ("나", "2", None))
sync.run(FakeAuth(ADMIN))
mine = [x for x in kb.load_shared() if x["title"] == "나"]
mine[0]["body"] = "내 것"
kb.save_shared(mine, edited=True)
put_sheet(("가", "1", [FX]), ("나", "남의 것", None))
t = main_window.MainWindow._push_text(sync.plan_push(FakeAuth(ADMIN)))
ok("건수 · 없어지는 자료 · 겹친 자료 · 첨부 줄어듦", "없어지는 자료:\n  · 가" in t and "다른 관리자도 고친 자료" in t and "  · 나" in t
   and "첨부가 줄어듭니다" in t, t)

print("[2] [동기화] → 물어보고 고른 대로")
CLICK, BOX, RUN = {"t": ""}, [], []
QMessageBox.exec = lambda self: BOX.append((self.text(), [b.text() for b in self.buttons()],
                                            self.defaultButton().text() if self.defaultButton() else "")) or 0
QMessageBox.clickedButton = lambda self: next((b for b in self.buttons() if b.text() == CLICK["t"]), None)
QMessageBox.warning = staticmethod(lambda *a, **k: BOX.append((a[2], [], "")) or QMessageBox.Ok)
google_auth.GoogleAuth.is_connected = lambda self: True
google_auth.GoogleAuth.email = ADMIN
google_auth.GoogleAuth.valid_token = lambda self: "AT"
w = main_window.MainWindow()
w.gauth.email = ADMIN
sync_run = sync.run


def fake_run(auth, push_shared=False, prefer_mine=True):
    RUN.append((push_shared, prefer_mine))
    r = sync.Result()
    return r


sync.run = fake_run


def pump(cond, sec=6):
    end = time.time() + sec
    while time.time() < end and not cond():
        app.processEvents()
        time.sleep(0.01)
    return cond()


def press(text):
    CLICK["t"] = text
    BOX.clear()
    RUN.clear()
    w._syncing = False
    w._begin_sync()
    pump(lambda: RUN or (BOX and text == "취소"), 3)


press("시트로 올리기")
ok("네 갈래로 묻고, 기본 단추는 [취소]", BOX and BOX[0][1] and "겹친 것은 시트 것 그대로 두고 올리기" in BOX[0][1]
   and BOX[0][2] == "취소", BOX)
ok("올리기", RUN == [(True, True)], RUN)
press("겹친 것은 시트 것 그대로 두고 올리기")
ok("겹친 것은 시트 것으로", RUN == [(True, False)], RUN)
press("올리지 않고 시트 내용 받기")
ok("받기만", RUN == [(False, True)], RUN)
press("취소")
ok("취소면 아무것도 안 한다", RUN == [], RUN)
g.sheet_code = 500
press("시트로 올리기")
ok("시트를 확인하지 못하면 올리지 않고 알린다", RUN == [] and BOX and "그대로 있습니다" in BOX[-1][0], BOX)
g.sheet_code = 200
sync.run = sync_run

print("[3] 편집 창 — 쓰던 내용이 있으면 닫기 전에 묻는다")
ASK, ANS = [], {"v": QMessageBox.No}
QMessageBox.question = staticmethod(lambda *a, **k: ASK.append(a[2]) or ANS["v"])
d = KbEditDialog(ADMIN, w)
d.show()
d.reject()
ok("안 고쳤으면 그냥 닫는다", ASK == [] and not d.isVisible())
d = KbEditDialog(ADMIN, w)
d.show()
d.lst.setCurrentRow(0)
d.txt_body.setPlainText("길게 쓰던 내용")
d.reject()
ok("고쳤으면 묻고, 아니오면 남는다", len(ASK) == 1 and d.isVisible())
d.close()
ok("X 도 같다", len(ASK) == 2 and d.isVisible())
ANS["v"] = QMessageBox.Yes
d.reject()
ok("예면 닫는다", not d.isVisible())

print("[4] 기다리는 창은 Esc 로 닫히지 않는다")
p = busy.progress("검사")
QTimer.singleShot(0, p.reject)
app.processEvents()
ok("그대로 떠 있다", p.isVisible())
p.finish()
ok("화면 스레드를 막지 않고 뒤에서 돈다", busy.call(lambda: threading.current_thread() is not threading.main_thread(), "검사"))

print("\n" + (f"{len(FAIL)}건 실패: {FAIL}" if FAIL else "전부 통과"))
os._exit(1 if FAIL else 0)
