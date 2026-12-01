"""v1.52 — 멘트 복사: 한 줄에 1개 / 2개 배치 고르기 · 문구 편집에서 끌어서 순서 바꾸기."""
import pathlib as _pl
_ROOT = _pl.Path(__file__).resolve().parents[2]
import sys as _sys
_sys.path.insert(0, str(_ROOT / "python"))
import json
import os
import tempfile

FAIL = []


def ok(name, cond, extra=""):
    print(("  OK  " if cond else "  ** FAIL ** ") + name + (("  " + str(extra)) if extra else ""))
    if not cond:
        FAIL.append(name)


os.environ["APPDATA"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QModelIndex, Qt  # noqa: E402
from PySide6.QtWidgets import QAbstractItemView, QApplication, QDialog  # noqa: E402
app = QApplication.instance() or QApplication([])
from planner import config, greetings, theme  # noqa: E402
theme.apply_to_app(app)
from planner.greeting_tab import GreetingEditDialog, GreetingTab  # noqa: E402


def positions(tab):
    out = []
    for c in tab.cards:
        r, col, _rs, _cs = tab.grid.getItemPosition(tab.grid.indexOf(c))
        out.append((r, col))
    return out


print("[1] 배치 — 1개씩 / 2개씩")
ok("처음엔 2개씩(지금과 같게)", greetings.load_cols() == 2)
tab = GreetingTab()
tab.resize(900, 700)
tab.show()
app.processEvents()
n = len(tab.cards)
ok("화면 위에 [1개씩] [2개씩] — 2개씩이 골라져 있다", tab.rb_cols[2].isChecked() and not tab.rb_cols[1].isChecked()
   and tab.rb_cols[1].text() == "1개씩" and tab.rb_cols[2].text() == "2개씩")
ok("2개씩 — 한 줄에 둘", n >= 4 and positions(tab) == [(i // 2, i % 2) for i in range(n)], positions(tab))
w2 = tab.cards[0].width()
tab.rb_cols[1].click()
app.processEvents()
ok("1개씩 누르면 — 한 줄에 하나(같은 순서)", positions(tab) == [(i, 0) for i in range(n)], positions(tab))
def no_overlap(tab):
    g = [c.geometry() for c in tab.cards]
    return all(not g[i].intersects(g[j]) for i in range(len(g)) for j in range(i + 1, len(g)))


ok("…카드끼리 겹치지 않는다(높이가 모자라면 스크롤)", no_overlap(tab)
   and all(c.height() >= c.sizeHint().height() for c in tab.cards)
   and tab.scroll.widget().height() >= tab.scroll.widget().minimumSizeHint().height(),
   [c.geometry().getRect() for c in tab.cards[:3]])
ok("…카드가 한 줄을 다 쓴다(두 번째 칸 자리가 남지 않는다)", tab.cards[0].width() > w2 * 1.6,
   (w2, tab.cards[0].width()))
ok("…이 PC 에 기억(계정 동기화 파일이 아니다)", greetings.load_cols() == 1
   and json.loads((config.base_dir() / greetings.LAYOUT_FILE).read_text(encoding="utf-8")) == {"cols": 1})
tab2 = GreetingTab()
ok("다시 열면 1개씩", tab2.cols == 1 and tab2.rb_cols[1].isChecked() and positions(tab2) == [(i, 0) for i in range(n)])
tab.rb_cols[2].click()
app.processEvents()
ok("2개씩으로 되돌리기", positions(tab) == [(i // 2, i % 2) for i in range(n)] and greetings.load_cols() == 2
   and abs(tab.cards[0].width() - w2) <= 2)
ok("…되돌려도 겹치지 않는다", no_overlap(tab))
ok("둘 중 하나만 골라진다", sum(rb.isChecked() for rb in tab.rb_cols.values()) == 1)
(config.base_dir() / greetings.LAYOUT_FILE).write_text("{\"cols\": 7}", encoding="utf-8")
ok("이상한 값이면 2개씩", greetings.load_cols() == 2)

print("\n[2] 문구 편집 — 끌어서 순서 바꾸기")
items = [{"name": f"채널{i}", "after": f"상담{i}", "miss": f"부재{i}"} for i in range(4)]
d = GreetingEditDialog(items)
ok("목록을 끌어 옮길 수 있다(안에서만)", d.lst.dragDropMode() == QAbstractItemView.InternalMove
   and d.lst.defaultDropAction() == Qt.MoveAction)
d.lst.setCurrentRow(1)
d.ed_after.setPlainText("고친 상담1")
moved = d.lst.model().moveRow(QModelIndex(), 1, QModelIndex(), 4)          # 채널1 을 맨 아래로
app.processEvents()
ok("끌어 놓으면 그 순서대로", moved and [it["name"] for it in d.items] == ["채널0", "채널2", "채널3", "채널1"],
   [it["name"] for it in d.items])
ok("…옮기기 전에 고치던 글이 그 채널에 남는다", next(it for it in d.items if it["name"] == "채널1")["after"] == "고친 상담1")
cur = d.lst.currentItem().text()
ok("…편집 칸은 여전히 같은 채널", cur == "채널1" and d.ed_name.text() == "채널1"
   and d.ed_after.toPlainText() == "고친 상담1", (cur, d.ed_name.text()))
d.lst.setCurrentRow(0)
ok("다른 줄을 누르면 그 채널(옮긴 뒤에도 맞는 채널)", d.ed_name.text() == "채널0" and d.ed_after.toPlainText() == "상담0")
d.lst.setCurrentRow(3)
ok("…옮긴 채널을 다시 누르면 고친 글", d.ed_name.text() == "채널1" and d.ed_after.toPlainText() == "고친 상담1")
d.ed_name.setText("채널1-새이름")
d._name_edited("채널1-새이름")
ok("이름을 고치면 목록 글자도", d.lst.item(3).text() == "채널1-새이름")
d.lst.model().moveRow(QModelIndex(), 3, QModelIndex(), 0)                   # 다시 맨 위로
ok("맨 위로도 옮겨진다(고친 이름 그대로)", [it["name"] for it in d.items] == ["채널1-새이름", "채널0", "채널2", "채널3"],
   [it["name"] for it in d.items])
d.lst.setCurrentRow(2)
from PySide6.QtWidgets import QMessageBox  # noqa: E402
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
d._del()
ok("옮긴 뒤 지워도 맞는 채널이 지워진다", [it["name"] for it in d.items] == ["채널1-새이름", "채널0", "채널3"],
   [it["name"] for it in d.items])
d._add()
ok("추가는 맨 아래", d.items[-1]["name"] == "새 채널" and d.lst.currentRow() == 3)

# 저장까지 — 실제 [문구 편집] 흐름(run → 탭이 저장 · 다시 그림)
orig_exec = GreetingEditDialog.exec


def fake_exec(self):
    self.lst.setCurrentRow(0)
    self.lst.model().moveRow(QModelIndex(), 0, QModelIndex(), self.lst.count())   # 첫 채널을 맨 아래로
    return QDialog.Accepted


GreetingEditDialog.exec = fake_exec
before = [it["name"] for it in tab.items]
tab._edit()
GreetingEditDialog.exec = orig_exec
after = before[1:] + before[:1]
ok("저장하면 멘트 복사 화면도 그 순서", [c.name for c in tab.cards] == after, [c.name for c in tab.cards])
saved = json.loads(config.data_file(greetings.FILE).read_text(encoding="utf-8"))
ok("…파일(다른 PC 로 동기화되는 것)에도 그 순서 · 속 번호(_key)는 남지 않는다",
   [x["name"] for x in saved] == after and not any("_key" in x or "_orig" in x for x in saved))
ok("…다시 읽어도 그 순서", [x["name"] for x in greetings.load()] == after)

print("\n" + ("모두 통과" if not FAIL else f"실패 {len(FAIL)}건: {FAIL}"))
_sys.exit(1 if FAIL else 0)
