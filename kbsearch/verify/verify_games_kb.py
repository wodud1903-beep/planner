"""kb-v1.20 — 숨은 게임(오목 · 알까기)을 업무자료검색에도: 같은 파일 · 왼쪽 위 '🔎' 세 번 누르기 · 초대 알림."""
import pathlib as _pl
_HERE = _pl.Path(__file__).resolve().parent
_KB = _HERE.parent
_ROOT = _KB.parent
import sys as _sys
_sys.path.insert(0, str(_KB))
_sys.path.insert(0, str(_HERE))

import os  # noqa: E402
import tempfile  # noqa: E402

os.environ["APPDATA"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

FAIL = []


def ok(name, cond, extra=""):
    print(("  OK  " if cond else "  ** FAIL ** ") + name + (("  " + str(extra)) if extra else ""))
    if not cond:
        FAIL.append(name)


from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

app = QApplication.instance() or QApplication([])
from fake_google import FakeGoogle  # noqa: E402
from kbsearch import config, omok  # noqa: E402

KB = _KB / "kbsearch"
PL = _pl.Path(os.environ.get("PLANNER_SRC") or (_ROOT / "python" / "planner"))     # 견줄 일정관리기 사본

print("[1] 일정관리기와 같은 게임 파일(글자 하나 다르지 않다)")
for f in ("omok.py", "omok_window.py", "alkkagi.py", "alkkagi_board.py", "carom.py", "carom_board.py",
          "table_board.py", "reversi.py", "darts.py", "yut.py", "pairs.py", "desk_palette.py"):
    a, b = (KB / f).read_text(encoding="utf-8"), (PL / f).read_text(encoding="utf-8")
    ok(f"{f} — 일정관리기와 같다", a == b)
pc = (PL / "config.py").read_text(encoding="utf-8")
ok("게임 서버 주소 · 공개 열쇠가 일정관리기와 같다(같은 방 · 같은 초대함)",
   f'OMOK_URL = "{config.OMOK_URL}"' in pc and f'OMOK_KEY = "{config.OMOK_KEY}"' in pc
   and config.OMOK_RT_URL.startswith("wss://") and config.OMOK_KEY.startswith("sb_publishable_"))
spec = (_KB / "kbsearch.spec").read_text(encoding="utf-8")
ok("exe 에 웹소켓 · 네트워크(TLS) 부품", "'PySide6.QtWebSockets'" in spec and "'PySide6.QtNetwork'" in spec)

print("\n[2] 왼쪽 위 '🔎 업무자료검색' 을 세 번 누르면 열린다")
fg = FakeGoogle().install()
from kbsearch.main_window import MainWindow  # noqa: E402
from kbsearch.settings import Settings  # noqa: E402

infos = []
QMessageBox.information = staticmethod(lambda *a, **k: infos.append(a[2] if len(a) > 2 else ""))
w = MainWindow(Settings.load())
w.show()
app.processEvents()
ok("제목 글자에 세 번 누르기를 걸었다", isinstance(getattr(w, "_omok_click", None), omok.TripleClick)
   and w.lbl_title.text().startswith("🔎"))
for _ in range(3):
    QTest.mouseClick(w.lbl_title, Qt.LeftButton, Qt.NoModifier, QPoint(8, 8))
ok("로그인 전 — 열지 않고 로그인하라고 알린다", getattr(w, "_omok_win", None) is None and infos
   and "로그인" in infos[-1], infos)


class _Auth:
    email = "kb@example.com"

    def is_connected(self):
        return True

    def valid_token(self):
        return "tok"

    def _headers(self):
        return {"Authorization": "Bearer tok"}


real_auth = w.gauth
w.gauth = _Auth()
w.refresh_account()
ok("로그인돼 있으면 켤 때 초대함을 듣는다(게임 창을 안 열어도)", getattr(w, "_omok_hub", None) is not None)
QTest.qWait(3300)
app.processEvents()
ok("…서버에 인사 · 실시간 연결(검사에서는 가짜)", ("POST", "omok:hello") in fg.calls
   and any(c[0] == "WS" for c in fg.calls) and w._omok_hub.me == "kb@example.com", fg.calls[-4:])
QTest.qWait(800)
for _ in range(3):
    QTest.mouseClick(w.lbl_title, Qt.LeftButton, Qt.NoModifier, QPoint(8, 8))
app.processEvents()
ok("세 번 누르면 게임 창(오목 · 알까기)", getattr(w, "_omok_win", None) is not None and w._omok_win.isVisible()
   and w._omok_win.windowTitle() == "미니게임"
   and set(w._omok_win.table) == {"reversi", "darts", "yut", "pairs"})
hub = w._omok_hub
inv = {"id": "kr1", "host": "pl@example.com", "guest": None, "invited": ["kb@example.com"], "status": "waiting",
       "moves": [], "game": "alkkagi", "updated_at": "2026-12-10T05:00:00Z", "topic": "omok-room-kr1"}
hub.link.message.emit("omok-inbox-test", "room", inv)
app.processEvents()
pops = w.__dict__.get("_omok_pops", {})
ok("일정관리기 사람이 초대하면 — 맨 위 알림 창(알까기 한 판)", "kr1" in pops and "알까기 한 판" in pops["kr1"].lbl.text())
calls = []
hub.caller.run = lambda tag, action, **kw: calls.append((action, kw))
pops["kr1"].btn_accept.click()
app.processEvents()
ok("[참여] → 게임 창에서 그 방에 들어간다", ("accept", {"room": "kr1"}) in calls and w._omok_win.current == "kr1")
w.gauth = real_auth
w._omok_account("")
ok("로그아웃하면 연결을 끊고 창을 닫는다", getattr(w, "_omok_hub", None) is None and w._omok_win is None)
src = (KB / "main_window.py").read_text(encoding="utf-8")
ok("끌 때 연결을 닫는다", "self._omok_hub.stop()" in src and "self._omok_close_popups()" in src)
w._really_quit = True
w.close()

print("\n" + ("모두 통과" if not FAIL else f"실패 {len(FAIL)}건: {FAIL}"))
_sys.exit(1 if FAIL else 0)
