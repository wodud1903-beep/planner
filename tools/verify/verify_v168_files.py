"""v1.68.0 — 고객정보 폴더를 옮겨 다닐 때 기다리지 않게.

  [1] 폴더를 옮겨도 검색 목록을 버리지 않는다(예전엔 옮길 때마다 고객정보 전체를 처음부터 다시 훑었다)
  [2] 새 훑기가 시작되면 앞의 훑기는 그만둔다 · 화면이 폴더를 여는 동안 훑기는 비켜 준다
  [3] 다녀온 폴더(상위로 · 다시 들어가기)는 읽기를 기다리지 않고 바로 보인다 — 바뀐 것은 뒤에서 반영
  [4] 한 번 눌러 고른 폴더는 미리 읽어 둔다
  [5] 같은 폴더 안이 바뀌면 여전히 알아채고 검색 목록도 새로 만든다
  [6] 동기화로 다른 PC 의 변경을 받아도 고객정보 탭을 처음 상태로 돌리지 않는다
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

tmp = tempfile.mkdtemp()
os.environ["APPDATA"] = tmp
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

FAIL = []


def ok(name, cond, extra=""):
    print(("  OK  " if cond else "  ** FAIL ** ") + name + (("  " + str(extra)) if extra else ""))
    if not cond:
        FAIL.append(name)


root = os.path.join(tmp, "고객정보")
for i in range(30):
    d = os.path.join(root, f"고객{i:02d}")
    os.makedirs(os.path.join(d, "추가서류"), exist_ok=True)
    for j in range(3):
        open(os.path.join(d, f"서류{j}.pdf"), "wb").write(b"%PDF")

from PySide6.QtWidgets import QApplication  # noqa: E402
from planner import customer_files as cf, theme  # noqa: E402
app = QApplication.instance() or QApplication([])
theme.apply_to_app(app)
import planner.customer_files_tab as cft  # noqa: E402
cft.QMessageBox.warning = staticmethod(lambda *a, **k: None)
from planner.customer_files_tab import CustomerFilesTab  # noqa: E402


class S:
    files_dir = root
    drive_api_on = False
    files_drive_folder = ""


class Auth:
    def is_connected(self):
        return False

    def has_scope(self, s):
        return False


def settle(tab, secs=8.0, idx=False):
    end = time.time() + secs
    while time.time() < end:
        app.processEvents()
        if not tab._listing and (not idx or not tab._indexing):
            return True
        time.sleep(0.02)
    return False


tab = CustomerFilesTab(S(), Auth())
tab.resize(1000, 600)
tab.show()
tab.reload()
settle(tab, idx=True)
ok("첫 목록 · 검색 목록이 만들어진다", tab.rows and tab.index is not None)

print("[1] 폴더를 옮겨도 검색 목록은 그대로")
gen0, index0 = tab._index_gen, tab.index
c3 = next(n for n in tab.rows if n.name == "고객03")
tab._enter(c3)
settle(tab)
c3_kids = sorted(n.name for n in tab.rows)
tab.go_up()
settle(tab)
c5 = next(n for n in tab.rows if n.name == "고객05")
tab._enter(c5)
settle(tab)
ok("세 번 옮겨도 다시 훑지 않는다", tab._index_gen == gen0 and tab.index is index0,
   (gen0, tab._index_gen))

print("[2] 앞의 훑기는 그만두고 · 폴더 여는 동안 비켜 준다")
src = cf.LocalSource(root)
calls = {"n": 0}


def stop_after_two():
    calls["n"] += 1
    return calls["n"] > 2


part = src.scan(stop=stop_after_two)
full = src.scan()
ok("그만두라면 바로 그만둔다", len(part) < len(full), (len(part), len(full)))
waits = {"n": 0}
src.scan(wait=lambda: waits.__setitem__("n", waits["n"] + 1))
ok("폴더마다 비켜 줄 기회를 준다", waits["n"] >= 30, waits["n"])
ok("드라이브(인터넷) 쪽도 같은 약속", "stop" in cf.DriveSource.scan.__code__.co_varnames
   and "wait" in cf.DriveSource.scan.__code__.co_varnames)

print("[3] 다녀온 폴더는 기다리지 않고 바로")
real_children = tab.source.children


def slow_children(node):
    time.sleep(1.5)                                  # 느린 드라이브 흉내
    return real_children(node)


tab.source.children = slow_children
tab.go_up()                                          # 맨 위 — 이미 다녀왔다
app.processEvents()
ok("상위로 — 읽기를 안 기다리고 곧바로 목록", len(tab.rows) == 30 and tab.lbl_count.text() != "읽는 중…",
   (len(tab.rows), tab.lbl_count.text()))
settle(tab)
tab._enter(c3)
app.processEvents()
ok("다시 들어간 폴더도 곧바로", sorted(n.name for n in tab.rows) == c3_kids)
settle(tab)

print("[4] 한 번 고른 폴더는 미리 읽어 둔다")
tab.source.children = real_children
tab.go_up()
settle(tab)
c9 = next(n for n in tab.rows if n.name == "고객09")
ok("아직 안 가 본 폴더", tab._cache_get(c9.key) is None)
tab._prefetch(c9)
end = time.time() + 5
while tab._prefetching and time.time() < end:
    time.sleep(0.02)
ok("고르면 뒤에서 미리 읽는다", tab._cache_get(c9.key) is not None)
tab.source.children = slow_children
tab._enter(c9)
app.processEvents()
ok("그래서 처음 들어가도 곧바로", len(tab.rows) == 4 and tab.lbl_count.text() != "읽는 중…", len(tab.rows))
settle(tab)
tab.source.children = real_children

print("[5] 같은 폴더 안이 바뀌면 여전히 알아챈다")
gen1 = tab._index_gen
open(os.path.join(root, "고객09", "새서류.pdf"), "wb").write(b"%PDF")
tab._list_current(quiet=True)                        # 자동 반영(폴링)
settle(tab)
ok("새 파일이 보인다", any(n.name == "새서류.pdf" for n in tab.rows))
ok("검색 목록도 새로 만든다", tab._index_gen != gen1)
settle(tab, idx=True)
ok("새 검색 목록에 새 파일", any(n.name == "새서류.pdf" for n in (tab.index or [])))

print("[6] 동기화로 다른 PC 변경을 받아도")
mw = (_ROOT / "python/planner/main_window.py").read_text(encoding="utf-8")
blk = mw[mw.index("def reload_data"):mw.index("def _tell_broken")]
ok("고객정보 탭은 계정 · 폴더 설정이 바뀔 때만 처음부터", "_files_key_now()" in blk
   and "if fkey != getattr(self, \"_files_key\", None):" in blk)
ok("처음 열 때 그 기준을 적어 둔다", "self._files_key = self._files_key_now()" in mw)

print()
if FAIL:
    print(f"{len(FAIL)}건 실패")
    raise SystemExit(1)
print("전부 통과")
