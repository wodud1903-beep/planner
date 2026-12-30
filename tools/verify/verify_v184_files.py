"""v1.84.0 — 고객정보 탭 바로잡기.

  [1] 검색 결과 화면에서 붙여넣기 · 끌어 놓기 · 새 폴더가 '검색 전에 보던 폴더' 로 들어가지 않는다
  [2] 옮기기 확인의 기본 단추는 '아니오' · 알림에 넣은 폴더 이름
  [3] 그림 이름의 마침표 · 이름 바꾸기에서 확장자 지키기
  [4] 폴더를 못 읽으면 '빈 폴더' 가 아니라 까닭을 알린다 · 뒤에서 되풀이해 읽는 것은 창을 띄우지 않는다
  [5] 드라이브 맨 위(Z:\\)를 서류 폴더로 써도 '안' 으로 본다
  [6] 미리보기 맞춤 — 아주 긴 그림도 칸 안에
  [7] 글자 + 초성("김ㅅㅎ")
  [8] 큰 파일은 뒤에서 옮기고 [취소] 하면 반쯤 옮긴 것을 남기지 않는다
"""
import pathlib as _pl
_ROOT = _pl.Path(__file__).resolve().parents[2]
import sys as _sys
_sys.path.insert(0, str(_ROOT / "python"))
import os as _os
_os.chdir(_ROOT / "python")

import os
import shutil
import tempfile
import time

tmp = tempfile.mkdtemp()
os.environ["APPDATA"] = tmp
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
FAIL = []


def ok(name, cond, extra=""):
    print(("  OK  " if cond else "  ** FAIL ** ") + name + (("  " + str(extra)) if extra else ""))
    if not cond:
        FAIL.append(name)


root = os.path.join(tmp, "고객정보")
for nm in ("김가상", "홍길순", "김상현"):
    os.makedirs(os.path.join(root, nm))
open(os.path.join(root, "홍길순", "계약서.pdf"), "wb").write(b"%PDF")
out = os.path.join(tmp, "바깥")
os.makedirs(out)
SRC = os.path.join(out, "등본.jpg")
open(SRC, "wb").write(b"x" * 1000)

from PySide6.QtCore import QMimeData, QUrl  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox as MB  # noqa: E402
from planner import customer_files as cf, file_ops as fo, hangul, theme  # noqa: E402
app = QApplication.instance() or QApplication([])
theme.apply_to_app(app)
import planner.customer_files_tab as cft  # noqa: E402

SAID, ASKED, YES = [], [], [True]
cft.QMessageBox.warning = staticmethod(lambda *a, **k: SAID.append(("warn", a[2])))
cft.QMessageBox.information = staticmethod(lambda *a, **k: SAID.append(("info", a[2])))
cft.QMessageBox.question = staticmethod(
    lambda *a, **k: (ASKED.append((a[2], a[4] if len(a) > 4 else k.get("defaultButton"))), MB.Yes if YES[0] else MB.No)[1])


class S:
    files_dir = root
    drive_api_on = False
    files_drive_folder = ""


class Auth:
    def has_drive_scope(self):
        return False


def wait(cond, sec=5):
    t = time.time() + sec
    while time.time() < t and not cond():
        app.processEvents()
        time.sleep(0.01)
    return cond()


t = cft.CustomerFilesTab(S(), Auth())
TOAST = []
t._toast = TOAST.append
t.show()
t.reload()
wait(lambda: len(t.rows) == 3 and t.index is not None)
t._enter(next(n for n in t.rows if n.name == "김가상"))
wait(lambda: t.path[-1].name == "김가상" and not t._listing)
A, B = os.path.join(root, "김가상"), os.path.join(root, "홍길순")

print("[1] 검색 결과 화면")
t.ed_search.setText("홍길순")
wait(lambda: any(n.name == "홍길순" for n in t._view if n is not cft.UP_ROW))
md = QMimeData()
md.setUrls([QUrl.fromLocalFile(SRC)])
QGuiApplication.clipboard().setMimeData(md)
t.tbl.clearSelection()
t.tbl.setCurrentCell(-1, -1)
SAID.clear()
t.paste_clipboard()
ok("고른 폴더가 없으면 넣지 않고 안내한다", not os.listdir(A) and len(os.listdir(B)) == 1
   and SAID and "검색 결과 화면에서는" in SAID[-1][1], SAID)
SAID.clear()
t._drop_paths([SRC], None)
ok("빈 자리에 끌어 놓아도 이전 폴더로 가지 않는다", not os.listdir(A) and SAID and "검색 결과" in SAID[-1][1])
SAID.clear()
made = []
cft.QInputDialog.getText = staticmethod(lambda *a, **k: (made.append(a), ("새것", True))[1])
t.new_folder()
ok("새 폴더도 막고 안내", not made and SAID and not os.listdir(A))
row = next(i for i, n in enumerate(t._view) if n is not cft.UP_ROW and n.is_dir and n.name == "홍길순")
t.tbl.selectRow(row)
ASKED.clear()
t.paste_clipboard()
ok("폴더 하나를 고르고 붙이면 그 폴더로 — 묻고 넣는다", ASKED and "홍길순" in ASKED[0][0]
   and os.path.exists(os.path.join(B, "등본.jpg")) and not os.listdir(A))
ok("알림에 폴더 이름", TOAST and "'홍길순' 폴더에 1건" in TOAST[-1], TOAST)
wait(lambda: not t._listing and t.index is not None)
row = next(i for i, n in enumerate(t._view) if n is not cft.UP_ROW and n.is_dir and n.name == "홍길순")
t._drop_paths([SRC], row)
ok("폴더 줄 위에 놓는 것은 그대로 된다", os.path.exists(os.path.join(B, "등본 (2).jpg")))

print("[2] 옮기기")
wait(lambda: not t._listing)
t.ed_search.setText("")
wait(lambda: not t._listing)
YES[0] = False
ASKED.clear()
t._move_into([os.path.join(B, "등본 (2).jpg")], A)
ok("기본 단추는 '아니오' · 아니오면 그대로", ASKED[0][1] == MB.No and os.path.exists(os.path.join(B, "등본 (2).jpg")))
YES[0] = True
t._drop_paths([SRC], None)
ok("검색 중이 아니면 지금 폴더로 · 알림에 폴더 이름", os.path.exists(os.path.join(A, "등본.jpg"))
   and "'김가상' 폴더에 1건" in TOAST[-1], TOAST[-1])

print("[3] 이름")
ok("마침표가 든 이름을 자르지 않는다", fo.with_ext("2026.12.30 신분증", ".png") == "2026.12.30 신분증.png"
   and fo.with_ext("신분증.JPG", ".png") == "신분증.JPG" and fo.with_ext("메모.", ".png") == "메모.png")
wait(lambda: not t._listing)
img = QImage(4, 4, QImage.Format_RGB32)
img.fill(0)
QGuiApplication.clipboard().setImage(img)
cft.QInputDialog.getText = staticmethod(lambda *a, **k: ("2026.12.30 신분증", True))
t.paste_clipboard()
ok("그림 붙여넣기도", os.path.exists(os.path.join(A, "2026.12.30 신분증.png")), os.listdir(A))
ok("확장자를 빼면 붙여 준다 · 같은 것은 그대로 · 다른 종류는 '일부러'",
   fo.keep_ext("a.jpg", "신분증") == ("신분증.jpg", False) and fo.keep_ext("a.jpg", "신분증.JPG") == ("신분증.JPG", False)
   and fo.keep_ext("a.jpg", "2026.12.30") == ("2026.12.30.jpg", False)
   and fo.keep_ext("a.jpg", "b.png") == ("b.png", True) and fo.keep_ext("메모", "새 메모") == ("새 메모", False))
wait(lambda: not t._listing and any(n.name == "등본.jpg" for n in t.rows))
t.tbl.selectRow(next(i for i, n in enumerate(t._view) if n is not cft.UP_ROW and n.name == "등본.jpg"))
cft.QInputDialog.getText = staticmethod(lambda *a, **k: ("주민등록등본", True))
t.rename_selected()
ok("F2 — 확장자를 빼고 적어도 열리는 이름으로", os.path.exists(os.path.join(A, "주민등록등본.jpg")), os.listdir(A))

print("[4] 폴더를 못 읽을 때")
wait(lambda: not t._listing)
n_rows = len(t.rows)
shutil.move(root, root + "_빠짐")
SAID.clear()
t._list_current(quiet=True)
wait(lambda: not t._listing)
ok("뒤에서 읽다 실패하면 창을 띄우지 않는다 — 위 줄에만", not SAID and "읽을 수 없습니다" in t.lbl_where.text(), t.lbl_where.text())
ok("보던 목록은 그대로(없어진 것처럼 보이지 않게)", len(t.rows) == n_rows and t.tbl.rowCount() >= n_rows)
t._cache_clear()
t._list_current(quiet=False)
wait(lambda: not t._listing)
ok("직접 누른 것이면 까닭을 알린다", any("닿지 않습니다" in x[1] for x in SAID), SAID)
shutil.move(root + "_빠짐", root)
t._list_current(quiet=True)
wait(lambda: not t._listing)
ok("다시 붙으면 저절로 돌아온다", "읽을 수 없습니다" not in t.lbl_where.text() and len(t.rows) == n_rows)
try:
    cf.LocalSource(root).children(cf.Node("x", True, key=os.path.join(root, "없는폴더")))
    ok("없어진 폴더는 '없어졌습니다'", False)
except OSError as e:
    ok("없어진 폴더는 '없어졌습니다'", "없어졌습니다" in str(e))

print("[5] 드라이브 맨 위")
ok("Z:\\ 안의 것은 안이다", fo._under("z:\\", "z:\\김가상\\a.pdf", "\\") and fo._under("z:\\", "z:\\", "\\"))
ok("이름이 앞부분만 같은 폴더는 밖", not fo._under("z:\\고객", "z:\\고객정보\\a", "\\") and fo._under("z:\\고객", "z:\\고객\\a", "\\"))

print("[6] 미리보기 맞춤")
from PySide6.QtCore import QBuffer  # noqa: E402
from planner.file_preview import FilePreview  # noqa: E402
pv = FilePreview()
pv.resize(360, 420)
pv.show()
app.processEvents()
tall = QImage(1080, 14000, QImage.Format_RGB32)
tall.fill(0xffffff)
buf = QBuffer()
buf.open(QBuffer.WriteOnly)
tall.save(buf, "PNG")
pv.show_image(bytes(buf.data()), "tall", "긴 캡처")
app.processEvents()
box = pv.scroll.viewport().size()
ph = pv.view.pixmap().height()
ok("아주 긴 캡처도 칸 안에 다 들어온다", ph <= box.height() + 1, (ph, box.height(), pv.zoom))
pv.zoom_by(1 / 1.25)
ok("거기서 줄이면 더 커지지 않는다", pv.view.pixmap().height() <= ph)

print("[7] 글자 + 초성")
ok("김ㅅㅎ → 김상현", hangul.matches("김상현", "김ㅅㅎ") and not hangul.matches("박상현", "김ㅅㅎ")
   and hangul.matches("더 뉴 쏘나타", "뉴ㅅㄴㅌ") and hangul.matches("김상현", "ㄱ상ㅎ") and not hangul.matches("김성현", "ㄱ상ㅎ"))
pool = [hangul.prepare(f"고객{i} 김상{chr(0xAC00 + i % 9000)}") for i in range(20000)]
t0 = time.perf_counter()
sum(hangul.matches_prepared(p, "김ㅅㅎ") for p in pool)
ok("2만 건도 금방", time.perf_counter() - t0 < 0.4, f"{(time.perf_counter() - t0) * 1000:.0f}ms")

print("[8] 큰 파일")
big = os.path.join(out, "동영상.mp4")
open(big, "wb").write(b"\0" * (12 * 1024 * 1024))
cft.CustomerFilesTab.BIG_COPY = 1024 * 1024
wait(lambda: not t._listing)
t._drop_paths([big], None)
ok("뒤에서 옮겨도 끝까지 · 크기 그대로", os.path.getsize(os.path.join(A, "동영상.mp4")) == os.path.getsize(big))
n = [0]


def tick(k):
    n[0] += k
    if n[0] > 5 * 1024 * 1024:
        raise fo.Cancelled()


done, failed = fo.copy_in([big, SRC], root, tick)
ok("[취소] 하면 반쯤 옮긴 것을 남기지 않는다", not done and "취소" in failed[-1] and not os.path.exists(os.path.join(root, "동영상.mp4")))
os.makedirs(os.path.join(out, "묶음", "안"))
shutil.copy(big, os.path.join(out, "묶음", "안", "b.mp4"))
n[0] = 0
done, failed = fo.copy_in([os.path.join(out, "묶음")], root, tick)
ok("폴더도 마찬가지", not done and not os.path.exists(os.path.join(root, "묶음")))
ok("크기 세기", fo.total_size([os.path.join(out, "묶음"), SRC]) == 12 * 1024 * 1024 + 1000)

print("\n[9] 끌 수 없을 때 알림은 누른 동안 한 번만")
from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
hits = []
w = cft._FileTable(1, lambda: (hits.append(1), [])[1])
w.setRowCount(3)
w.resize(300, 200)
w.show()
app.processEvents()


def mouse(kind, x, y, btn, btns):
    p = QPointF(x, y)
    e = QMouseEvent(kind, p, w.viewport().mapToGlobal(p), btn, btns, Qt.NoModifier)
    {QEvent.MouseButtonPress: w.mousePressEvent, QEvent.MouseMove: w.mouseMoveEvent,
     QEvent.MouseButtonRelease: w.mouseReleaseEvent}[kind](e)


mouse(QEvent.MouseButtonPress, 20, 10, Qt.LeftButton, Qt.LeftButton)
for i in range(12):
    mouse(QEvent.MouseMove, 40 + i * 5, 20, Qt.NoButton, Qt.LeftButton)
mouse(QEvent.MouseButtonRelease, 100, 20, Qt.LeftButton, Qt.NoButton)
ok("움직일 때마다 묻지 않는다", len(hits) == 1, hits)

print("\n실패:", FAIL or "없음")
_sys.exit(1 if FAIL else 0)
