"""kb-v1.35 — 다시 만든 메모를 또 지우지 않기 · 빈 묶음 파일 · 편집 중 빠른검색 · 제목의 꺾쇠 · 로그인 풀림 알림.

검사 자료는 모두 지어낸 것이다.
"""
import pathlib as _pl
import sys as _sys

_HERE = _pl.Path(__file__).resolve().parent
_sys.path.insert(0, str(_HERE.parent))
_sys.path.insert(0, str(_HERE))

import json  # noqa: E402
import os  # noqa: E402
import tempfile  # noqa: E402
from types import SimpleNamespace as NS  # noqa: E402

os.environ["APPDATA"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

from fake_google import FakeAuth, FakeGoogle  # noqa: E402
from kbsearch import config, google_auth, kb, sheets_kb, sync  # noqa: E402

app = QApplication.instance() or QApplication([])
FAIL = []


def ok(name, cond, extra=""):
    print(("  OK  " if cond else "  ** FAIL ** ") + name + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAIL.append(name)


def fresh():
    os.environ["APPDATA"] = tempfile.mkdtemp()
    g = FakeGoogle().install()
    g.kb_rows = [["심사서류", "", "가", "", "본문", ""]]
    g.kb_g = [sheets_kb._files_cell("가", [])]
    return g


def memo(title, body="본문", at=""):
    it = {"category": "기타", "finance": "", "title": title, "tags": "", "body": body, "checklist": []}
    return dict(it, at=at) if at else it


def bundle(g):
    return json.loads(next(x["content"] for x in g.appdata.values() if x["name"] == config.PLANNER_SYNC_FILE))


def titles(g):
    return sorted(x["title"] for x in json.loads(bundle(g)["files"]["kb_mine.json"]))


mine = lambda: sorted(x["title"] for x in kb.load_mine())  # noqa: E731

print("[1] 지운 제목을 다른 곳에서 다시 만들면 산다(카-2)")
g = fresh()
kb.save_mine([memo("팩스"), memo("주소")])
sync.run(FakeAuth())
kb.save_mine([memo("주소")])
sync.run(FakeAuth())
ok("지우면 계정에서도 빠진다", titles(g) == ["주소"] and mine() == ["주소"])
b = bundle(g)                                         # 옛 판 PC 가 지운 메모를 도로 올렸다(고친 시각이 지우기 전)
b["files"]["kb_mine.json"] = json.dumps(json.loads(b["files"]["kb_mine.json"]) + [memo("팩스", "옛 것", "2020-01-01T00:00:00Z")])
b["times"]["kb_mine.json"] = "2099-01-01T00:00:00Z"
fid = next(k for k, x in g.appdata.items() if x["name"] == config.PLANNER_SYNC_FILE)
g.appdata[fid]["content"] = json.dumps(b, ensure_ascii=False)
sync.run(FakeAuth())
ok("지우기 전의 옛 메모는 되살아나지 않는다", mine() == ["주소"] and titles(g) == ["주소"], (mine(), titles(g)))
b = bundle(g)                                         # 일정관리기에서 같은 제목으로 새로 만들었다
b["files"]["kb_mine.json"] = json.dumps(json.loads(b["files"]["kb_mine.json"]) + [memo("팩스", "새 번호", "2098-01-01T00:00:00Z")])
b["times"]["kb_mine.json"] = "2099-01-01T00:00:00Z"
g.appdata[fid]["content"] = json.dumps(b, ensure_ascii=False)
for i in range(3):
    sync.run(FakeAuth())
ok("다시 만든 메모는 살아 있다(세 번 맞춰도 또 지우지 않는다)", mine() == ["주소", "팩스"] and titles(g) == ["주소", "팩스"], (mine(), titles(g)))
ok("…'지운 것' 표시도 풀린다", "팩스" not in kb.deleted_titles())
kb.save_mine([memo("주소")])
kb.save_mine([memo("주소"), memo("팩스", "내가 다시")])       # 이 PC 에서 지웠다 다시 만들고, 계정엔 더 최근 묶음
b = bundle(g)
b["files"]["kb_mine.json"] = json.dumps([memo("팩스", "옛 것", "2020-01-01T00:00:00Z")])
b["files"]["deleted.json"] = json.dumps({"kb_mine.json": {"팩스": "2021-01-01T00:00:00Z"}})
b["times"]["kb_mine.json"] = "2099-01-01T00:00:00Z"
g.appdata[fid]["content"] = json.dumps(b, ensure_ascii=False)
sync.run(FakeAuth())
ok("계정의 옛 것에 가려 내가 다시 만든 것까지 빠지지 않는다",
   [x["body"] for x in kb.load_mine() if x["title"] == "팩스"] == ["내가 다시"], kb.load_mine())

print("[2] 처음 올리다 끊겨 남은 빈 파일(카-3)")
g = fresh()
g.appdata["e1"] = {"name": config.PLANNER_SYNC_FILE, "content": ""}
kb.save_mine([memo("팩스")])
r = sync.run(FakeAuth())
ok("멈추지 않고 그 파일에 새로 쓴다(파일을 하나 더 만들지 않는다)", titles(g) == ["팩스"]
   and sum(1 for x in g.appdata.values() if x["name"] == config.PLANNER_SYNC_FILE) == 1, r)
g = fresh()
g.appdata["e1"] = {"name": config.PLANNER_SYNC_FILE, "content": '{"files": {"todos.json"'}
kb.save_mine([memo("팩스")])
try:
    sync.run(FakeAuth())
    ok("깨진 파일(비어 있지 않은 것)은 지금처럼 멈춘다", False)
except sync.SyncError:
    ok("깨진 파일(비어 있지 않은 것)은 지금처럼 멈춘다", g.appdata["e1"]["content"] == '{"files": {"todos.json"')

print("[3] 화면 — 편집 중 빠른검색 · 제목의 꺾쇠 · 로그인 풀림(카-4 · 7 · 8)")
from kbsearch.kb_view import KbView  # noqa: E402
from kbsearch.main_window import MainWindow  # noqa: E402

opened = []
w = NS(_quick=NS(popup=lambda: opened.append(1)), _pull_if_stale=lambda: None)
d = QDialog()
d.setModal(True)
d.show()
app.processEvents()
MainWindow.open_quick(w)
ok("편집 · 설정 창이 떠 있으면 빠른검색을 띄우지 않는다", opened == [])
d.close()
app.processEvents()
MainWindow.open_quick(w)
ok("닫으면 뜬다", opened == [1])

got = {}
stub = NS(lst=NS(current_item_data=lambda: dict(memo("<필독> A&B"), source=kb.SRC_SHARED, finance="<우리>")),
          lbl_title=NS(setText=lambda t: got.update(t=t)), txt_body=NS(setHtml=lambda t: None),
          btn_copy_body=NS(setEnabled=lambda b: None), _fill_attachments=lambda it: None)
KbView._show(stub, 0)
ok("제목 · 금융사의 꺾쇠가 그대로 보인다", "&lt;필독&gt; A&amp;B" in got["t"] and "&lt;우리&gt;" in got["t"], got)

msgs, toasts = [], []
a = google_auth.GoogleAuth(_pl.Path(tempfile.mkdtemp()) / "g.json")
me = NS(gauth=a, settings=NS(otp_on=True, otp_sheet="S"), _set_msg=lambda t, k="": msgs.append(t), _toast=toasts.append,
        refresh_account=lambda: None)
MainWindow._check_login_lost(me)
ok("처음부터 로그인 안 한 PC 에는 알리지 않는다", not toasts)
a.refresh_token = "RT"
MainWindow._check_login_lost(me)
google_auth._http = lambda: NS(post=lambda *_a, **_k: NS(status_code=400, text='{"error":"invalid_grant"}'))
try:
    a.valid_token()
except google_auth.GoogleError:
    pass
for i in range(3):
    MainWindow._check_login_lost(me)
ok("뒤에서 풀리면 한 번만 · 인증번호 알림이 멈췄다고", len(toasts) == 1 and "인증번호 알림" in toasts[0] and len(msgs) == 1, toasts)
a.refresh_token = "RT2"
MainWindow._check_login_lost(me)
a.disconnect()
MainWindow._check_login_lost(me)
ok("스스로 로그아웃한 것은 알리지 않는다", len(toasts) == 1)

print()
print("실패: " + ", ".join(FAIL) if FAIL else "모두 통과")
os._exit(1 if FAIL else 0)
