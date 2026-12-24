"""v1.66.0 — 할일 · 알람 항목 단위 동기화가 **있던 데이터를 하나도 잃지 않게**.

PC 두 대(사무실 · 집)를 APPDATA 폴더 둘로 흉내 내고, 가짜 구글 드라이브(fake_google)로 주고받는다.

  [1] 옛 파일(uid 없음) — 읽어도 · 저장해도 그대로 다 보인다, 두 PC 가 같은 열쇠
  [2] 두 PC 가 서로 다른 할일을 고치면 둘 다 남는다(예전엔 한쪽이 사라졌다)
  [3] 지운 할일은 되살아나지 않는다 · 지운 뒤 다른 PC 에서 고친 것은 남는다
  [4] 동기화가 파일을 바꾼 뒤 화면이 다시 읽기 전에 저장해도 남의 변경을 덮지 않는다
  [5] 알람이 울린 때는 늦은 쪽 · 복사한 항목은 따로
  [6] 아직 옛 판인 PC 가 올린 파일과 섞여도 잃지 않는다
  [7] 두 PC 가 거의 같이 올려도(쓰고 다시 읽어 확인) 둘 다 남는다
  [8] PC 시계가 틀려도 구글 서버 시각으로 맞춘다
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
import time
from datetime import date, time as dtime

PC_A, PC_B = tempfile.mkdtemp(), tempfile.mkdtemp()
os.environ["APPDATA"] = PC_A
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import fake_google as fg  # noqa: E402
from planner import config, google_client, itemsync, sync, tombs  # noqa: E402
from planner.models import PcAlarm, TaskAlarmStore, TodoItem, load_list, save_list  # noqa: E402

FAIL = []


def ok(name, cond, extra=""):
    print(("  OK  " if cond else "  ** FAIL ** ") + name + (("  " + str(extra)) if extra else ""))
    if not cond:
        FAIL.append(name)


EMAIL = "tester@example.com"
config.set_account(EMAIL)
W = fg.World(EMAIL)
W.appdata = getattr(W, "appdata", {})
google_client._http = lambda: fg.Session(W)


class Auth:
    scopes = list(config.SCOPE_LABELS)

    def valid_token(self):
        return "AT"

    def is_connected(self):
        return True

    def _headers(self):
        return {"Authorization": "Bearer AT"}


AUTH = Auth()
sync._kb_edits = lambda a: False
sync._account_settings = lambda a: False


def pc(which):
    os.environ["APPDATA"] = which


def f(name):
    return config.data_file(name)


def titles(items):
    return sorted(t.title for t in items)


def legacy(title, d="2026-12-20", **kw):
    o = {"done": False, "title": title, "hasTime": True, "time": "09:00", "alarm": True, "ment": "",
         "date": d, "repeats": False, "weekdays": "23456", "lastAlarm": ""}
    o.update(kw)
    return o


# ---------------------------------------------------------------- [1]
print("[1] 옛 파일 — 하나도 안 사라진다")
old = [legacy("보험 갱신"), legacy("탁송 확인"), legacy("탁송 확인"), legacy("계약서", repeats=True)]
import time as _t  # noqa: E402
for which in (PC_A, PC_B):
    pc(which)
    f("todos.json").write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
    _ago = _t.time() - 3600                          # 옛 판 때 쓴 파일(업데이트 전)
    os.utime(f("todos.json"), (_ago, _ago))
pc(PC_A)
a = load_list(f("todos.json"), TodoItem)
ok("읽으면 네 건 모두(같은 이름 둘도)", len(a) == 4 and titles(a) == sorted(x["title"] for x in old))
ok("모두 열쇠가 붙고 서로 다르다", len({t.uid for t in a}) == 4 and all(t.uid for t in a))
pc(PC_B)
b = load_list(f("todos.json"), TodoItem)
ok("다른 PC 도 같은 열쇠", [t.uid for t in a] == [t.uid for t in b])
pc(PC_A)
save_list(f("todos.json"), a)
disk = json.loads(f("todos.json").read_text(encoding="utf-8"))
ok("그대로 저장해도 네 건 · 내용 그대로", len(disk) == 4 and
   [{k: v for k, v in d.items() if k not in ("uid", "at")} for d in disk] == old)
ok("손대지 않은 항목은 '고친 적 없음' 표시(누가 고친 것에 언제나 진다)",
   all(d.get("at") == itemsync.NEVER for d in disk))
ok("지운 표식이 생기지 않았다", not tombs._clean(json.loads(f(tombs.FILE).read_text(encoding="utf-8"))
                                              if f(tombs.FILE).exists() else {}).get("todos.json"))

# ---------------------------------------------------------------- [2]
print("[2] 두 PC 가 서로 다른 할일을 고치면 둘 다 남는다")
pc(PC_A)
sync.sync_now(AUTH)                               # A 가 먼저 올림
pc(PC_B)
sync.sync_now(AUTH)                               # B 도 받아서 같은 상태
b = load_list(f("todos.json"), TodoItem)
pc(PC_A)
a = load_list(f("todos.json"), TodoItem)
next(t for t in a if t.title == "보험 갱신").ment = "A 에서 적은 메모"
save_list(f("todos.json"), a)
pc(PC_B)
next(t for t in b if t.title == "계약서").done = True
save_list(f("todos.json"), b)
pc(PC_A)
sync.sync_now(AUTH)
pc(PC_B)
sync.sync_now(AUTH)
pc(PC_A)
sync.sync_now(AUTH)
for name, which in (("A", PC_A), ("B", PC_B)):
    pc(which)
    got = load_list(f("todos.json"), TodoItem)
    ok(f"{name} PC — 두 변경이 다 있다", next(t for t in got if t.title == "보험 갱신").ment == "A 에서 적은 메모"
       and next(t for t in got if t.title == "계약서").done and len(got) == 4, [(t.title, t.done, t.ment) for t in got])

# ---------------------------------------------------------------- [3]
print("[3] 지운 할일은 되살아나지 않는다")
pc(PC_A)
a = load_list(f("todos.json"), TodoItem)
gone = next(t for t in a if t.title == "보험 갱신")
a.remove(gone)
save_list(f("todos.json"), a)
pc(PC_B)
b = load_list(f("todos.json"), TodoItem)            # B 는 아직 '보험 갱신' 을 들고 있다
next(t for t in b if t.title == "계약서").ment = "B 메모"
save_list(f("todos.json"), b)
pc(PC_A)
sync.sync_now(AUTH)
pc(PC_B)
sync.sync_now(AUTH)
pc(PC_A)
sync.sync_now(AUTH)
for name, which in (("A", PC_A), ("B", PC_B)):
    pc(which)
    got = load_list(f("todos.json"), TodoItem)
    ok(f"{name} PC — 지운 것은 없고 나머지는 그대로", titles(got) == ["계약서", "탁송 확인", "탁송 확인"]
       and next(t for t in got if t.title == "계약서").ment == "B 메모", titles(got))
# 지운 뒤 다른 PC 에서 고친 것은 남는다
pc(PC_A)
a = load_list(f("todos.json"), TodoItem)
x = next(t for t in a if t.title == "계약서")
pc(PC_B)
b = load_list(f("todos.json"), TodoItem)
pc(PC_A)
a.remove(x)
save_list(f("todos.json"), a)
sync.sync_now(AUTH)
_t.sleep(0.05)                                       # B 가 '나중에' 고친다
pc(PC_B)
next(t for t in b if t.title == "계약서").ment = "지운 뒤에 고침"
save_list(f("todos.json"), b)
sync.sync_now(AUTH)
pc(PC_A)
sync.sync_now(AUTH)
got = load_list(f("todos.json"), TodoItem)
ok("지운 뒤에 고친 것은 남는다(고친 사람의 뜻)", any(t.title == "계약서" and t.ment == "지운 뒤에 고침" for t in got),
   [(t.title, t.ment) for t in got])

# ---------------------------------------------------------------- [4]
print("[4] 동기화가 파일을 바꾼 뒤, 화면이 다시 읽기 전에 저장해도")
pc(PC_A)
screen = load_list(f("todos.json"), TodoItem)       # 화면이 들고 있는 것
pc(PC_B)
b = load_list(f("todos.json"), TodoItem)
b.append(TodoItem(title="B 가 새로 넣음", run_date=date(2026, 12, 24)))
next(t for t in b if t.title == "계약서").ment = "B 가 또 고침"
save_list(f("todos.json"), b)
sync.sync_now(AUTH)
pc(PC_A)
sync.sync_now(AUTH)                                   # 파일은 바뀌었지만 화면은 아직 옛것
next(t for t in screen if t.title == "탁송 확인").ment = "A 화면에서 고침"
save_list(f("todos.json"), screen)                    # 옛 화면으로 저장
got = load_list(f("todos.json"), TodoItem)
ok("새로 들어온 항목을 지우지 않는다", any(t.title == "B 가 새로 넣음" for t in got), titles(got))
ok("남이 고친 것을 옛 화면 값으로 덮지 않는다", next(t for t in got if t.title == "계약서").ment == "B 가 또 고침")
ok("내가 고친 것은 들어간다", any(t.ment == "A 화면에서 고침" for t in got))
t_now = tombs._clean(json.loads(f(tombs.FILE).read_text(encoding="utf-8")))
new_uid = next(t.uid for t in got if t.title == "B 가 새로 넣음")
ok("화면이 모르던 항목에 지운 표식을 붙이지 않는다", new_uid not in t_now.get("todos.json", {}))
ok("화면 항목도 제자리에서 맞춰진다(같은 객체)", next(t for t in screen if t.title == "계약서").ment == "B 가 또 고침")

# ---------------------------------------------------------------- [5]
print("[5] 알람 · 복사한 항목")
d5 = _pl.Path(tempfile.mkdtemp()) / "pcalarms.json"
al = [PcAlarm(title="출근", run_time=dtime(8, 50))]
save_list(d5, al)
uid = al[0].uid
x = json.loads(d5.read_text(encoding="utf-8"))
y = [dict(x[0], lastFire="2026-12-14 08:50:00")]
x2 = [dict(x[0], title="출근 확인", at="2099-01-01T00:00:00Z")]
m = itemsync.merge("pcalarms.json", x2, y)
ok("고친 쪽 내용 + 울린 때는 늦은 쪽", len(m) == 1 and m[0]["title"] == "출근 확인"
   and m[0]["lastFire"] == "2026-12-14 08:50:00" and m[0]["uid"] == uid, m)
al.append(PcAlarm(**{k: v for k, v in al[0].__dict__.items()}))   # 똑같이 복사(열쇠까지)
save_list(d5, al)
ok("복사한 항목은 새 열쇠 — 합치다 하나가 사라지지 않는다", len({a.uid for a in al}) == 2
   and len(json.loads(d5.read_text(encoding="utf-8"))) == 2)
d6 = _pl.Path(tempfile.mkdtemp()) / "taskalarms.json"
st = TaskAlarmStore(d6)
st.ensure("G1").alarm = True
st.save()
ok("할일 알람은 구글 할일 id 가 열쇠", json.loads(d6.read_text(encoding="utf-8"))[0]["id"] == "G1"
   and "uid" not in json.loads(d6.read_text(encoding="utf-8"))[0])

# ---------------------------------------------------------------- [6]
print("[6] 아직 옛 판인 PC 와 섞여도")
new_side = [legacy("A"), legacy("B")]
new_side = itemsync.legacy_ids("todos.json", new_side)
new_side.append({**legacy("새 판에서 만든 것"), "uid": "abc123", "at": "2026-12-14T01:00:00Z"})
old_pc = [legacy("A", ment="옛 판 PC 에서 고침"), legacy("B"), legacy("옛 판에서 만든 것")]
m = itemsync.merge("todos.json", old_pc, new_side, "2026-12-14T02:00:00Z", "2026-12-14T01:30:00Z")
names = sorted(d["title"] for d in m)
ok("어느 쪽 항목도 사라지지 않는다", {"A", "B", "새 판에서 만든 것", "옛 판에서 만든 것"} <= set(names), names)
ok("옛 판 PC 파일이 더 새로우면 그 고친 내용", next(d for d in m if d["title"] == "A")["ment"] == "옛 판 PC 에서 고침")
ok("같은 옛 항목은 한 건으로", names.count("A") == 1 and names.count("B") == 1)

# 옛 판 PC 가 올린 파일(열쇠 없음)에 이미 지운 옛 항목이 남아 있어도 지운 표식으로 뺀다(v1.68.0)
dead_uid = itemsync.legacy_ids("todos.json", [legacy("지운 옛 할일")])[0]["uid"]
tb = json.dumps({"todos.json": {dead_uid: "2099-01-01T00:00:00Z"}})
got = sync._drop_dead({"todos.json": json.dumps([legacy("지운 옛 할일"), legacy("남는 옛 할일")], ensure_ascii=False),
                       tombs.FILE: tb})
ok("옛 판 PC 파일 속 지운 옛 항목도 빠진다", "todos.json" in got
   and [d["title"] for d in json.loads(got["todos.json"])] == ["남는 옛 할일"], got)

# 두 PC 가 동기화 전에 같은 팔로업을 만들어도 한 건(v1.68.0 — 열쇠를 원 일정으로)
from planner import followup  # noqa: E402
from planner.google_client import CalEvent  # noqa: E402
from planner.models import AppSettings  # noqa: E402
from datetime import datetime as _dt, timedelta as _td  # noqa: E402
_ev = CalEvent(start=_dt.combine(date.today() - _td(days=25), dtime(10, 0)), has_time=True,
               summary="홍길동 출고", uid="EV-123")
_made = []
for _pc in range(2):
    _todos = []
    followup.check_followups(AppSettings(), [_ev], _todos,
                             followup.FollowupTracker(_pl.Path(tempfile.mkdtemp()) / "f.json"))
    _made.append([t.to_json() for t in _todos])
ok("두 PC 의 팔로업이 같은 열쇠", _made[0] and _made[0][0]["uid"] == _made[1][0]["uid"], _made)
ok("합치면 한 건", len(itemsync.merge("todos.json", _made[0], _made[1])) == 1)

# ---------------------------------------------------------------- [7]
print("[7] 두 PC 가 거의 같이 올려도")
pc(PC_A)
a = load_list(f("todos.json"), TodoItem)
a.append(TodoItem(title="A 동시"))
save_list(f("todos.json"), a)
pc(PC_B)
b = load_list(f("todos.json"), TodoItem)
b.append(TodoItem(title="B 동시"))
save_list(f("todos.json"), b)
# A 가 묶음을 읽은 뒤 · 올리기 전에 B 가 올린 것처럼: A 의 첫 쓰기 직후 B 가 덮어쓴다
real_write = google_client.drive_write
state = {"n": 0}


def racing_write(auth, name, content):
    fid = real_write(auth, name, content)
    state["n"] += 1
    if state["n"] == 1:
        pc(PC_B)
        bb = sync.merged_bundle(None)               # B 는 A 것을 모른 채 자기 것만 올린다
        bb["writer"] = "B"
        real_write(auth, name, json.dumps(bb, ensure_ascii=False))
        pc(PC_A)
    return fid


google_client.drive_write = racing_write
try:
    pc(PC_A)
    sync.sync_now(AUTH)
finally:
    google_client.drive_write = real_write
remote = json.loads(json.loads(W.appdata[sync.SYNC_FILE]["content"])["files"]["todos.json"])
rt = {d["title"] for d in remote}
ok("올린 뒤 다시 읽어 남의 것과 합쳐 다시 올린다", {"A 동시", "B 동시"} <= rt and state["n"] >= 2, (state, sorted(rt)))

# ---------------------------------------------------------------- [8]
print("[8] PC 시계가 틀려도")
from email.utils import formatdate  # noqa: E402
# 날짜를 박아 두면 7일 뒤부터 '말이 안 되는 값'이 된다 — 늘 지금에서 잰다
itemsync.note_server_date(formatdate(time.time() + 3600, usegmt=True))
ok("서버와 차이가 크면 맞춘다", abs(itemsync.SKEW - 3600) < 30, itemsync.SKEW)
itemsync.SKEW = 0.0
itemsync.note_server_date(formatdate(time.time() + 8 * 86400, usegmt=True))
ok("7일 넘게 벌어지면 고장난 값으로 보고 쓰지 않는다", itemsync.SKEW == 0.0)
itemsync.note_server_date(formatdate(usegmt=True))
ok("차이가 작으면 그대로", itemsync.SKEW == 0.0)
itemsync.note_server_date("고장난 머리글")
ok("이상한 머리글은 무시", itemsync.SKEW == 0.0)
ok("지운 표식도 같은 시계", tombs.now()[:19] == itemsync.now()[:19] and tombs.now().endswith("Z"))

print()
if FAIL:
    print(f"{len(FAIL)}건 실패")
    raise SystemExit(1)
print("전부 통과")
