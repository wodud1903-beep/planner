"""v1.67.0 — 복원(고른 것만 · 전체 · 구글 드라이브 기록)이 **있는 데이터를 잃지 않고** 되살린 것이 남게.

  [1] 고른 것만 되살리기 — 체크한 것만, 나머지 할일은 그대로
  [2] 되살린 항목은 지운 표식을 지우고 '지금 고침' — 다른 PC 와 합쳐도(동기화) 다시 사라지지 않는다
      (예전엔 지운 인사말 · 메모를 되살려도 다음 동기화에 다시 사라졌다)
  [3] 전체 복원 — 그 시점 모습 그대로, 다른 PC 와 합쳐도 유지 · 직전 상태는 자동 백업
  [4] 파일 통째(고객 메모 등)도 고를 수 있다
  [5] 구글 드라이브 기록 — 다른 PC 가 올린 옛 판으로 되살리기
  [6] 창 — 시점을 고르면 다른 것만 체크 목록으로, 드라이브 기록 단추
"""
import pathlib as _pl
_ROOT = _pl.Path(__file__).resolve().parents[2]
import sys as _sys
_sys.path.insert(0, str(_ROOT / "python"))
_sys.path.insert(0, str(_ROOT / "tools" / "verify"))
import os as _os
_os.chdir(_ROOT / "python")

import json
import os
import tempfile
import time as _t

os.environ["APPDATA"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import fake_google as fg  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402
from planner import backup_dialog as bd, config, google_client, sync, tombs  # noqa: E402
from planner.models import TodoItem, load_list, save_list  # noqa: E402

app = QApplication.instance() or QApplication([])
FAIL = []


def ok(name, cond, extra=""):
    print(("  OK  " if cond else "  ** FAIL ** ") + name + (("  " + str(extra)) if extra else ""))
    if not cond:
        FAIL.append(name)


config.set_account("tester@example.com")
W = fg.World("tester@example.com")
google_client._http = lambda: fg.Session(W)
sync._kb_edits = lambda a: False
sync._account_settings = lambda a: False


class Auth:
    scopes = list(config.SCOPE_LABELS)

    def valid_token(self):
        return "AT"

    def is_connected(self):
        return True

    def _headers(self):
        return {"Authorization": "Bearer AT"}


AUTH = Auth()
F = config.data_file


def todos():
    return load_list(F("todos.json"), TodoItem)


def rd(name):
    return json.loads(F(name).read_text(encoding="utf-8"))


def N(t):
    return {"date": "2026-12-01", "time": "10:00", "text": t}


def seen():
    from planner import customer_history as _ch
    return sorted(n["text"] for _i, n in _ch.visible_notes(rd("customer_notes.json")["홍길동"]))


# 처음 모습: 할일 셋 · 인사말 둘 · 고객 메모
t = [TodoItem(title="보험 갱신"), TodoItem(title="탁송 확인"), TodoItem(title="계약서")]
save_list(F("todos.json"), t)
F("greetings.json").write_text(json.dumps([{"name": "기본", "after": "안녕하세요", "miss": ""},
                                           {"name": "출고", "after": "출고 축하", "miss": ""}], ensure_ascii=False),
                               encoding="utf-8")
F("customer_notes.json").write_text(json.dumps({"홍길동": [N("첫 메모")]}, ensure_ascii=False), encoding="utf-8")
stamp = bd.make_backup()
pt = next(p for p in bd.list_points() if p[0] == stamp)
_t.sleep(0.02)

# 그 뒤: 할일 둘 지움 · 하나 고침 · 새 할일 · 인사말 하나 지움(지운 표식) · 고객 메모 바뀜
cur = todos()
cur = [x for x in cur if x.title == "계약서"]
cur[0].ment = "나중에 고침"
cur.append(TodoItem(title="새로 생긴 할일"))
save_list(F("todos.json"), cur)
g = rd("greetings.json")
tombs.stamp("greetings.json", g, [x for x in g if x["name"] != "출고"])
F("greetings.json").write_text(json.dumps([x for x in g if x["name"] != "출고"], ensure_ascii=False), encoding="utf-8")
F("customer_notes.json").write_text(json.dumps({"홍길동": [N("바뀐 메모")]}, ensure_ascii=False), encoding="utf-8")

print("[1] 고른 것만 되살리기")
texts = bd.local_texts(pt[2])
ch = bd.changes(texts)
lab = {(c["file"], c["label"].split(" · ")[0], c["kind"]) for c in ch}
ok("지운 할일 · 바뀐 할일 · 지운 인사말 · 고객 메모가 목록에", {("todos.json", "보험 갱신", "gone"),
   ("todos.json", "탁송 확인", "gone"), ("todos.json", "계약서", "diff"), ("greetings.json", "출고", "gone"),
   ("customer_notes.json", "파일 전체", "file")} <= lab, sorted(lab))
ok("지금만 있는 것(새 할일)은 '되살릴 것' 이 아니다", not any("새로 생긴" in c["label"] for c in ch))
ok("내부 기록(지운 표식)은 목록에 없다", not any(c["file"] == tombs.FILE for c in ch))
pick = [c for c in ch if c["label"].startswith("보험 갱신") or c["file"] == "greetings.json"]
okc, bad = bd.restore_pick(texts, pick)
now = todos()
ok("체크한 할일만 돌아온다", sorted(x.title for x in now) == ["계약서", "보험 갱신", "새로 생긴 할일"]
   and not bad, sorted(x.title for x in now))
ok("체크 안 한 '계약서' 는 지금 내용 그대로", next(x for x in now if x.title == "계약서").ment == "나중에 고침")
ok("인사말도 돌아온다", {x["name"] for x in rd("greetings.json")} == {"기본", "출고"})

print("[2] 되살린 것이 동기화로 다시 사라지지 않는다")
tm = tombs.load()
ok("되살린 인사말의 지운 표식을 지웠다", "출고" not in tm.get("greetings.json", {}))
restored = next(x for x in rd("greetings.json") if x["name"] == "출고")
# 다른 PC 의 묶음엔 아직 '출고' 를 지운 표식(옛 시각)이 있다 → 합쳐도 되살린 것이 남아야 한다
other = {"greetings.json": {"출고": "2026-12-01T00:00:00Z"}}
merged = tombs.merge(rd(tombs.FILE) if F(tombs.FILE).exists() else {}, other)
ok("다른 PC 의 옛 지운 표식과 합쳐도 남는다", tombs.keep("greetings.json", rd("greetings.json"), merged)
   and any(x["name"] == "출고" for x in tombs.keep("greetings.json", rd("greetings.json"), merged)))
ok("되살린 것엔 '지금 고침' 시각", str(restored.get("at", "")) > "2026-12-01")
boh = next(d for d in rd("todos.json") if d["title"] == "보험 갱신")
ok("되살린 할일도 '지금 고침' — 다른 PC 의 지운 표식을 이긴다", str(boh.get("at", "")) > "2026-12-01"
   and boh["uid"] not in tombs.load().get("todos.json", {}))

print("[3] 전체 복원")
okc, bad = bd.restore_texts(texts)
now = todos()
ok("그 시점 할일 그대로(그 뒤 생긴 것은 빠짐)", sorted(x.title for x in now) == ["계약서", "보험 갱신", "탁송 확인"],
   sorted(x.title for x in now))
ok("내용도 그 시점", next(x for x in now if x.title == "계약서").ment == "")
gone_uid = next(d for d in json.loads(bd._live("todos.json") or "[]") if d["title"] == "계약서")["uid"]
dead = tombs.load().get("todos.json", {})
ok("빠진 할일엔 지운 표식 — 다른 PC 에서도 빠진다", len(dead) == 1 and gone_uid not in dead, dead)
ok("고객 메모도 그 시점 것이 돌아온다(그 뒤에 적은 메모는 남긴다 — v1.82)", seen() == ["바뀐 메모", "첫 메모"], seen())
ok("지운 표식 파일을 통째로 옛것으로 덮지 않는다", tombs.FILE in sync._FILES)

print("[4] 고른 것 — 파일 통째")
F("customer_notes.json").write_text(json.dumps({"홍길동": [N("또 바뀜")]}, ensure_ascii=False), encoding="utf-8")
ch = bd.changes(texts)
okc, bad = bd.restore_pick(texts, [c for c in ch if c["file"] == "customer_notes.json"])
ok("고객 메모 파일만 되돌린다", seen() == ["또 바뀜", "첫 메모"] and okc == 1, seen())

print("[5] 구글 드라이브 기록 — 다른 PC 가 올린 옛 판")
sync.sync_now(AUTH)                                   # 1판: 지금 모습
cur = todos()
cur.append(TodoItem(title="드라이브 2판에만"))
save_list(F("todos.json"), cur)
sync.sync_now(AUTH)                                   # 2판
cur = [x for x in todos() if x.title != "드라이브 2판에만"]
save_list(F("todos.json"), cur)
sync.sync_now(AUTH)                                   # 3판(지움)
pts = bd.drive_points(AUTH)
ok("드라이브 기록이 최근 순으로", len(pts) >= 3 and all("구글 드라이브" in p[0] for p in pts), [p[0] for p in pts])
rev2 = pts[-2]
tx = bd.drive_texts(AUTH, rev2[1], rev2[2])
ch = bd.changes(tx)
c2 = [c for c in ch if c["label"].startswith("드라이브 2판에만")]
ok("그 판에만 있던 할일이 '지금은 없음' 으로", len(c2) == 1 and c2[0]["kind"] == "gone", ch)
bd.restore_pick(tx, c2)
ok("드라이브 기록에서 되살렸다", any(x.title == "드라이브 2판에만" for x in todos()))

print("[6] 창")
save_list(F("todos.json"), [x for x in todos() if x.title != "탁송 확인"])      # 다시 지워 두고
answers = []
QMessageBox.question = staticmethod(lambda *a, **k: (answers.append(a[2] if len(a) > 2 else ""), QMessageBox.Yes)[1])
QMessageBox.information = staticmethod(lambda *a, **k: answers.append(a[2] if len(a) > 2 else ""))
QMessageBox.warning = staticmethod(lambda *a, **k: answers.append(a[2] if len(a) > 2 else ""))
called = []
d = bd.BackupDialog(on_restored=lambda: called.append(1), auth=AUTH)
row = next(i for i, p in enumerate(d._points) if p[0] == stamp)
d.lst.setCurrentRow(row)
n_items = d.lst_items.count()
ok("시점을 고르면 다른 것만 체크 목록으로", n_items > 0 and all(
    d.lst_items.item(i).flags() & Qt.ItemIsUserCheckable for i in range(n_items)), n_items)
d._restore_pick()
ok("아무것도 체크 안 하면 되살리지 않는다(안내만)", not called and "체크" in answers[-1])
it = next(d.lst_items.item(i) for i in range(n_items) if "탁송 확인" in d.lst_items.item(i).text())
it.setCheckState(Qt.Checked)
before_pts = len(bd.list_points())
d._restore_pick()
ok("체크한 것을 되살리고 화면을 다시 읽게 한다", called and any(x.title == "탁송 확인" for x in todos()))
ok("되살리기 직전 모습을 먼저 자동 백업", len(bd.list_points()) > before_pts
   and any(p[0].endswith(bd.BEFORE_MARK) for p in bd.list_points()))
d._load_drive()
ok("드라이브 기록 단추 — 시점 목록에 더해진다", len(d._drive) >= 3 and d.lst.count() == len(d._points) + len(d._drive))
d.lst.setCurrentRow(len(d._points))
ok("드라이브 시점을 골라도 목록이 나온다", d.lst_items.count() > 0)
d2 = bd.BackupDialog(auth=None)
ok("구글에 연결 전이면 드라이브 단추는 꺼짐", not d2.btn_drive.isEnabled())
mw = (_ROOT / "python/planner/main_window.py").read_text(encoding="utf-8")
ok("앱은 계정을 확인한 뒤에만 드라이브 기록을 연다", "auth=auth).exec()" in mw and "_account_verified" in mw)

print()
if FAIL:
    print(f"{len(FAIL)}건 실패")
    raise SystemExit(1)
print("전부 통과")
