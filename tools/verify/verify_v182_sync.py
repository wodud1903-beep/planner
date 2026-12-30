"""v1.82.0 — 동기화 · 설정 · 할일에서 고친 것이 사라지지 않게(점검 묶음 3).

  [1] 설정 — 칸마다 바꾼 때: 메뉴만 접은 PC 의 옛 값이 다른 PC 의 새 멘트를 덮지 않는다 · 새 PC 기본값도
  [2] 설정 — 달라진 것이 없으면 파일을 안 쓴다 · 모르는 칸을 지키고 · 깨지면 백업에서 되살린다
  [3] 묶음 읽기 실패는 '자료 없음' 이 아니다(그 회차는 올리지 않는다) · 받기만 되고 올리기가 실패해도 받은 것을 알린다
  [4] 백업 되돌리기 — 재계약 · 설정 · 지운 메모 · 보냄 기록이 다음 동기화에서 도로 사라지지 않는다
  [5] 고객 메모 — 같은 날 같은 글 하나만 지운다 · 다시 적으면 보인다 · 옛 표식도 그대로
  [6] 서류 폴더 설정을 되풀이해서 받지 않는다 · 켜지는 중인 새 판을 끄지 않는다
  [7] 창 — 설정/알람 창이 열린 사이 동기화가 끝나도 고친 것이 남고, 닫으면 받은 것이 보인다
  [8] 창 — 자정에 표들이 오늘 기준으로 · 아침에 한 번 새로 받기 · 낡은 조회 버리기 · 같은 제목 할일의 알람
  [9] 창 — 지난 할일 더 보기 · 동기화 안 됨 표시 · 다 받은 업데이트는 고치는 창이 닫힌 뒤에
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
import threading
import time
from datetime import date, datetime, timedelta, time as dtime

PC_A, PC_B, PC_C = tempfile.mkdtemp(), tempfile.mkdtemp(), tempfile.mkdtemp()
os.environ["APPDATA"] = PC_A
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialog, QMessageBox  # noqa: E402

import fake_google as fg  # noqa: E402
from planner import (account_settings, backup_dialog, config, customer_history as ch, google_client,  # noqa: E402
                     itemsync, renewals, sheets, sync, theme)
from planner.models import AppSettings, PcAlarm, TaskAlarm, TodoItem, load_list, save_list  # noqa: E402
from planner import models  # noqa: E402

FAIL = []


def ok(name, cond, extra=""):
    print(("  OK  " if cond else "  ** FAIL ** ") + name + (("  " + str(extra)) if extra != "" else ""))
    if not cond:
        FAIL.append(name)


EMAIL = "tester@example.com"
config.set_account(EMAIL)
W = fg.World(EMAIL)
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
_kb, _acc = sync._kb_edits, sync._account_settings
sync._kb_edits = lambda a: False
sync._account_settings = lambda a: False
F = config.data_file


def pc(which):
    os.environ["APPDATA"] = which


def rd(name):
    return json.loads(F(name).read_text(encoding="utf-8"))


def cfg():
    return AppSettings.load(F("plan_cfg.json"))


def age(name, sec):
    t = time.time() - sec
    os.utime(F(name), (t, t))


print("[1] 설정 — 칸마다 바꾼 때")
pc(PC_A)
s = cfg(); s.follow_ment = "처음 멘트"; s.expiry_months = 3; s.save(F("plan_cfg.json"))
sync.sync_now(AUTH)
pc(PC_B)
sync.sync_now(AUTH)
ok("두 PC 가 같은 설정", cfg().follow_ment == "처음 멘트")
b = cfg()                                           # B 화면이 들고 있는 설정(옛 멘트)
pc(PC_A)
time.sleep(0.01)
s = cfg(); s.follow_ment = "A 가 고친 멘트"; s.expiry_months = 5; s.save(F("plan_cfg.json"))
sync.sync_now(AUTH)
pc(PC_B)
time.sleep(1.1)                                     # B 의 파일이 더 최신이 되게
b.tab_order = ["고객관리", "대시보드"]; b.save(F("plan_cfg.json"))      # 받기 전에 다른 칸만 바꿨다
sync.sync_now(AUTH)
ok("받기 전에 탭 순서만 바꿔도 A 가 고친 멘트 · 개월이 남는다", (cfg().follow_ment, cfg().expiry_months) == ("A 가 고친 멘트", 5),
   (cfg().follow_ment, cfg().expiry_months))
ok("B 가 바꾼 탭 순서도 남는다", cfg().tab_order == ["고객관리", "대시보드"])
pc(PC_A)
sync.sync_now(AUTH)
ok("A 에도 둘 다", (cfg().follow_ment, cfg().tab_order) == ("A 가 고친 멘트", ["고객관리", "대시보드"]))
b.follow_on = not b.follow_on
pc(PC_B)
b.save(F("plan_cfg.json"))                          # 화면의 멘트는 여전히 옛 것 — 그 칸은 쓰지 않아야 한다
ok("화면이 새로 읽기 전에 저장해도 파일의 새 멘트를 지킨다", rd("plan_cfg.json")["followMent"] == "A 가 고친 멘트")
sync.sync_now(AUTH)
pc(PC_C)                                            # 새 PC — 로그인 전에 만들어진 기본 설정
n = AppSettings(); n.save(F("plan_cfg.json"))
sync.sync_now(AUTH)
ok("새 PC 의 기본값이 계정 설정을 덮지 않는다", (cfg().follow_ment, cfg().expiry_months, cfg().tab_order)
   == ("A 가 고친 멘트", 5, ["고객관리", "대시보드"]), (cfg().follow_ment, cfg().expiry_months))
pc(PC_A)
sync.sync_now(AUTH)
ok("원래 PC 도 그대로", cfg().follow_ment == "A 가 고친 멘트" and cfg().expiry_months == 5)
time.sleep(0.01)
s = cfg(); s.expiry_months = 3; s.save(F("plan_cfg.json")); sync.sync_now(AUTH)
pc(PC_B); sync.sync_now(AUTH)
ok("기본값으로 되돌린 것도 '바꾼 것' 이라 따라간다", cfg().expiry_months == 3)
M = sync.merge_cfg({"followMent": "새", "expiryMonths": 3}, {"followMent": "옛", "expiryMonths": 6})   # 3 = 기본값
ok("옛 판끼리(때 없음) — 최신 파일, 단 기본값 그대로인 칸은 정해 둔 쪽", (M["followMent"], M["expiryMonths"]) == ("새", 6), M)

print("[2] 설정 파일")
pc(PC_A)
age("plan_cfg.json", 5000)
t0 = F("plan_cfg.json").stat().st_mtime
s = cfg(); s.save(F("plan_cfg.json"))
ok("달라진 것이 없으면 다시 쓰지 않는다", F("plan_cfg.json").stat().st_mtime == t0)
s.side_collapsed = True; s.save(F("plan_cfg.json"))
ok("메뉴 접기(이 PC 만의 칸)로도 공용 파일을 다시 쓰지 않는다", F("plan_cfg.json").stat().st_mtime == t0 and cfg().side_collapsed)
o = rd("plan_cfg.json"); o["미래칸"] = {"a": 1}; F("plan_cfg.json").write_text(json.dumps(o, ensure_ascii=False), encoding="utf-8")
s = cfg(); s.expiry_months = 7; s.save(F("plan_cfg.json"))
ok("이 판이 모르는 칸은 지우지 않는다", rd("plan_cfg.json").get("미래칸") == {"a": 1} and rd("plan_cfg.json")["expiryMonths"] == 7)
backup_dialog.make_backup()
F("plan_cfg.json").write_text('{"followMent": "깨', encoding="utf-8")
models.BROKEN.clear()
s = cfg()
ok("깨진 설정 파일은 백업에서 되살린다", s.follow_ment == "A 가 고친 멘트" and s.expiry_months == 7, (s.follow_ment, s.expiry_months))
ok("되살렸다고 알린다", [x[0] for x in models.BROKEN] == ["plan_cfg.json"], models.BROKEN)
s.weekly_day = 2; s.save(F("plan_cfg.json"))
ok("그 뒤 저장도 되살린 것 위에", rd("plan_cfg.json")["followMent"] == "A 가 고친 멘트" and rd("plan_cfg.json")["weeklyDay"] == 2)
models.BROKEN.clear()

print("[3] 받기 · 올리기 실패")
b0 = json.loads(W.appdata[sync.SYNC_FILE]["content"])
b0["files"]["customer_notes.json"] = json.dumps({"u1": [{"date": "2026-12-30", "time": "09:00", "text": "폰 메모", "via": "web"}]},
                                                ensure_ascii=False)
b0["times"]["customer_notes.json"] = itemsync.now()[:19] + "Z"
W.appdata[sync.SYNC_FILE]["content"] = json.dumps(b0, ensure_ascii=False)
real_read, real_write = google_client.drive_read, google_client.drive_write
before = W.appdata[sync.SYNC_FILE]["content"]


def bad_read(auth, fid):
    raise google_client.GoogleError("Drive 다운로드 실패 (HTTP 503)")


google_client.drive_read = bad_read
err = ""
try:
    sync.push(AUTH)
except sync.PushFailed as e:
    err = "PushFailed"
except Exception as e:
    err = str(e)
ok("내려받기가 실패하면 올리지 않는다(폰 메모가 그대로)", "503" in err and W.appdata[sync.SYNC_FILE]["content"] == before, err)
google_client.drive_read = real_read


def bad_write(auth, name, content):
    raise google_client.GoogleError("Drive 업로드 실패 (HTTP 500)")


google_client.drive_write = bad_write
got = None
try:
    sync.sync_now(AUTH)
except sync.PushFailed as e:
    got = e
ok("받기는 되고 올리기만 실패 — 받은 것이 있다고 알린다", got is not None and got.changed and "500" in str(got), got)
ok("받은 메모는 이 PC 에 있다", rd("customer_notes.json")["u1"][0]["text"] == "폰 메모")
google_client.drive_write = real_write
ok("다음 동기화는 정상", sync.sync_now(AUTH) is False)
keep = W.appdata[sync.SYNC_FILE]["content"]
W.appdata[sync.SYNC_FILE]["content"] = ""
sync.push(AUTH)
ok("빈 묶음 파일(만들다 끊긴 것)은 새로 올린다", "plan_cfg.json" in json.loads(W.appdata[sync.SYNC_FILE]["content"])["files"])

print("[4] 백업 되돌리기")
pc(PC_A)
renewals.save({"k|2027-01-10": {"s": "상담중", "at": "2026-12-01T00:00:00Z", "name": "홍길동"}})
F("ment_copied.json").write_text(json.dumps(["uid:1", "uid:2"]), encoding="utf-8")
F("customer_notes.json").write_text(json.dumps({"u1": [ch.new_note("지울 메모"), ch.new_note("남길 메모")]}, ensure_ascii=False), encoding="utf-8")
s = cfg(); s.sheet_on, s.sheet_id, s.sheet_at = True, "SHEET_OLD", "2026-12-01T00:00:00Z"; s.follow_ment = "백업 때 멘트"; s.save(F("plan_cfg.json"))
point = {n: F(n).read_text(encoding="utf-8") for n in ("renewals.json", "ment_copied.json", "customer_notes.json", "plan_cfg.json")}
sync.sync_now(AUTH); pc(PC_B); sync.sync_now(AUTH); pc(PC_A)
time.sleep(0.01)
renewals.save({"k|2027-01-10": {"s": "안 함", "at": "2026-12-20T00:00:00Z", "name": "홍길동"}})
F("customer_notes.json").write_text(json.dumps({"u1": ch.delete_note(rd("customer_notes.json")["u1"], 0)}, ensure_ascii=False), encoding="utf-8")
s = cfg(); s.sheet_id, s.sheet_at = "SHEET_NEW", "2026-12-20T00:00:00Z"; s.follow_ment = "나중 멘트"; s.save(F("plan_cfg.json"))
sync.sync_now(AUTH); pc(PC_B); sync.sync_now(AUTH)
ok("(준비) B 도 나중 것", cfg().sheet_id == "SHEET_NEW" and renewals.load()["k|2027-01-10"]["s"] == "안 함")
pc(PC_A)
names = {c["file"] for c in backup_dialog.changes(point)}
ok("다른 것으로 보인다 — 다 있는 보냄 기록은 빼고", names == {"renewals.json", "customer_notes.json", "plan_cfg.json"}, names)
okc, bad = backup_dialog.restore_texts(point)
ok("되돌렸다", not bad)
ok("되돌린 뒤에는 다른 것이 없다", backup_dialog.changes(point) == [], backup_dialog.changes(point))
for which in (PC_A, PC_B, PC_A, PC_B):
    pc(which); sync.sync_now(AUTH)
for which, nm in ((PC_A, "A"), (PC_B, "B")):
    pc(which)
    vis = sorted(n["text"] for _i, n in ch.visible_notes(rd("customer_notes.json")["u1"]))
    ok(f"{nm}: 동기화를 거듭해도 재계약 · 시트 · 멘트 · 메모가 되돌린 그대로",
       (renewals.load()["k|2027-01-10"]["s"], cfg().sheet_id, cfg().follow_ment, vis)
       == ("상담중", "SHEET_OLD", "백업 때 멘트", ["남길 메모", "지울 메모", "폰 메모"]),   # 폰 메모 = 백업 뒤에 온 것
       (renewals.load()["k|2027-01-10"]["s"], cfg().sheet_id, cfg().follow_ment, vis))

print("[5] 고객 메모")
a, b2 = ch.new_note("부재중"), ch.new_note("부재중")
b2["at"] = a["at"][:-1] + "9Z"
L = ch.delete_note([a, b2], 0)
ok("같은 날 같은 글 둘 중 하나만 지운다", [n["at"] for _i, n in ch.visible_notes(L)] == [b2["at"]])
L = ch.delete_note(L, 0)
ok("둘 다 지우면 안 보인다", ch.visible_notes(L) == [])
time.sleep(0.002)
ok("지운 뒤 같은 날 다시 적으면 보인다", len(ch.visible_notes(L + [ch.new_note("부재중")])) == 1)
U = sync._merge_dictlist({"u": L}, {"u": [a, b2]})["u"]
ok("다른 PC 에 남은 것과 합쳐도 되살아나지 않는다", ch.visible_notes(U) == [])
old = {"date": "2026-12-01", "text": "옛 메모", "time": "10:00"}
ok("옛 표식(날짜 · 글만)도 옛 메모를 그대로 지운다", ch.visible_notes([old, {"date": "2026-12-01", "text": "옛 메모", "del": 1}]) == [])
ok("새 판이 옛 메모를 지워도", ch.visible_notes(ch.delete_note([old], 0) + [old]) == [])

print("[6] 서류 폴더 · 켜지는 중인 새 판")
s = AppSettings()
R = {"folder": {"ref": "영업/고객정보", "at": "2026-12-20T00:00:00Z"}}
one, two = account_settings.adopt(s, R), account_settings.adopt(s, R)
ok("이름이 기본값과 같은 경로는 '받았다' 고 하지 않는다", (one, two) == ([], []), (one, two))
s = AppSettings()
R = {"folder": {"ref": "영업/서류함", "at": "2026-12-20T00:00:00Z"}}
one, two = account_settings.adopt(s, R), account_settings.adopt(s, R)
ok("정말 바뀐 것은 한 번만", (one, two) == (["folder"], []) and s.files_drive_folder == "서류함", (one, two))
from planner import app as papp, updater  # noqa: E402
killed = []
updater.is_frozen = lambda: True
updater.just_installed = lambda *a: True
updater.kill_other_instances = lambda: killed.append(1) or 1
papp._mark_running()
ok("같은 판이 켜지는 중(아직 대답 못 함) — 끄지 않는다", papp._take_over_after_update("") is False and not killed)
papp._run_mark().write_text("1.80.0", encoding="utf-8")
ok("남은 옛 판(대답 없음)은 예전처럼 끝내고 뜬다", papp._take_over_after_update("") is True and killed == [1])
ok("더 낮은 판이라고 대답해도", papp._take_over_after_update("1.80.0") is True)
updater.is_frozen = lambda: False

print("[7] 창 — 고치는 창이 열린 사이")
from planner import startup_dialog as _sd  # noqa: E402
_sd.StartupDialog.show_for = staticmethod(lambda *a, **k: None)
app = QApplication.instance() or QApplication([])
theme.apply_to_app(app)
CONN = {"on": False}
google_client.GoogleAuth.is_connected = lambda self: CONN["on"]
sheets.read_rows = lambda *a, **k: (1, [], [])
MSG = []
for name in ("information", "warning", "critical", "question"):
    setattr(QMessageBox, name, staticmethod(lambda *a, _n=name, **k: MSG.append((_n, a[2] if len(a) > 2 else "")) or QMessageBox.Yes))
from planner import main_window as mw  # noqa: E402
from planner.edit_dialog import EditDialog  # noqa: E402
from planner.settings_dialog import SettingsDialog  # noqa: E402
PC_W = tempfile.mkdtemp()
pc(PC_W)
config.set_account(EMAIL)
save_list(F("pcalarms.json"), [PcAlarm(title="회의", run_time=dtime(10, 0))])
w = mw.MainWindow()
app.processEvents()
TOAST = []
w.sig_toast.connect(lambda _t, m: TOAST.append(m))


def pump(sec=0.6):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


class Modal(QDialog):
    """고치는 창 흉내(열려 있음을 앱이 알게)."""


def remote_change():
    """다른 PC 가 할일을 더하고 멘트를 고쳐 둔 것이 파일에 들어왔다."""
    items = json.loads(F("todos.json").read_text(encoding="utf-8")) if F("todos.json").exists() else []
    items.append({"title": "다른 PC 할일", "uid": "r1", "at": itemsync.now(), "date": f"{date.today()}", "time": "15:00"})
    F("todos.json").write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    c = json.loads(F("plan_cfg.json").read_text(encoding="utf-8")) if F("plan_cfg.json").exists() else {}
    c["followMent"] = "다른 PC 멘트"
    c.setdefault("keyAt", {})["followMent"] = itemsync.now()
    F("plan_cfg.json").write_text(json.dumps(c, ensure_ascii=False), encoding="utf-8")


m0 = w.settings.follow_months


def fake_exec(dlg):
    dlg.sp_months.setValue(m0 + 2)
    dlg.setModal(True)
    dlg.show()
    remote_change()
    w._on_sync_done(True, "", False)                 # 창이 열린 채 10분 주기 동기화가 끝났다
    pump(0.6)
    ok("창이 열린 동안은 화면을 갈아엎지 않는다", not any(t.title == "다른 PC 할일" for t in w.todos))
    dlg._on_ok()
    dlg.hide()
    return SettingsDialog.Accepted


SettingsDialog.exec = fake_exec
TOAST.clear()
w.on_settings_click()
ok("[확인] 한 값이 저장된다", rd("plan_cfg.json")["followMonths"] == m0 + 2)
pump(0.8)
ok("창을 닫으면 받은 할일이 보인다", any(t.title == "다른 PC 할일" for t in w.todos))
ok("설정은 둘 다 — 내가 고친 것과 다른 PC 가 고친 것", (w.settings.follow_months, w.settings.follow_ment) == (m0 + 2, "다른 PC 멘트"),
   (w.settings.follow_months, w.settings.follow_ment))
ok("다른 PC 에서 바뀐 설정을 이름으로 알린다", any("바뀐 설정" in t and "출고 안내멘트" in t for t in TOAST), TOAST)


def edit_alarm(al, parent):
    d = Modal(parent)
    d.setModal(True)
    d.show()
    w._on_sync_done(True, "", False)
    pump(0.5)
    al.run_time = dtime(16, 30)
    d.hide()
    d.deleteLater()
    return True


EditDialog.edit_alarm = staticmethod(edit_alarm)
w.tbl_alarm.selectRow(0)
w.on_alarm_edit()
pump(0.8)
ok("알람 [수정] 이 열린 사이 동기화가 와도 고친 시각이 남는다",
   [a.run_time for a in w.alarms] == [dtime(16, 30)] and rd("pcalarms.json")[0]["time"] == "16:30", [a.run_time for a in w.alarms])

print("[8] 자정 · 아침 · 낡은 조회 · 같은 제목")
CALLS = []
for nm in ("refresh_todo", "refresh_calendar", "refresh_customers", "refresh_alarm"):
    real = getattr(w, nm)
    setattr(w, nm, lambda _r=real, _n=nm: (CALLS.append(_n), _r())[1])
w.sheet_rows = [sheets.CustomerRow(row=5)] if hasattr(sheets, "CustomerRow") else w.sheet_rows
w._on_tick()
CALLS.clear()
w.last_backup = date.today()
w._today_shown = date.today() - timedelta(days=1)
w._on_tick()
ok("날이 바뀌면 할일 · 이번주 일정" + (" · 고객 표(이번달 출고 · D-day)" if w.sheet_rows else "") + "도 다시 그린다",
   {"refresh_todo", "refresh_calendar"} <= set(CALLS) and (not w.sheet_rows or "refresh_customers" in CALLS), CALLS)
w.sheet_rows = []
FET = []
w.fetch_all_async = lambda: FET.append(datetime.now())
CONN["on"] = True
real_dt = mw.datetime


class At(datetime):
    T = datetime.now()

    @classmethod
    def now(cls, tz=None):
        return cls.T


mw.datetime = At
day = datetime.now().replace(hour=9, minute=0, second=0, microsecond=0)
w._fetch_ok_at = day - timedelta(days=2)
w._morning_try = day - timedelta(days=1)
At.T = day.replace(hour=6)
w._morning_fetch()
ok("새벽에는 받지 않는다", FET == [])
At.T = day
w._morning_fetch(); w._morning_fetch()
ok("아침 7시가 지나면 한 번 새로 받는다", len(FET) == 1, len(FET))
At.T = day + timedelta(minutes=6)
w._morning_fetch()
ok("실패했으면(인터넷이 늦게 붙음) 5분 뒤 다시", len(FET) == 2)
w._fetch_ok_at = At.T
At.T = day + timedelta(hours=3)
w._morning_fetch()
ok("받았으면 그날은 끝", len(FET) == 2)
mw.datetime = real_dt
w._data_epoch = 3
w.gtasks = [google_client.GoogleTask(id="new", list_id="L", title="방금 추가", notes="", due=None, has_due=False)]
w._on_tasks_done([], "", 0)
ok("추가보다 먼저 출발한 첫 조회(0)는 버린다", [t.id for t in w.gtasks] == ["new"])
w._on_tasks_done([], "", 3)
ok("그 뒤의 조회는 받는다", w.gtasks == [])
ok("제목으로 알람을 붙이던 길은 없다", not hasattr(w, "_apply_pending_alarm"))
w.gtasks = [google_client.GoogleTask(id="old1", list_id="L", title="고객 전화", notes="", due=date.today(), has_due=True)]
a1 = w.task_alarms.ensure("old1"); a1.alarm, a1.run_time, a1.ment = True, dtime(10, 0), "보증금 문의"
op = mw._PendingOp(kind="add", key=mw.PENDING_ID_PREFIX + "x", task=google_client.GoogleTask(
    id=mw.PENDING_ID_PREFIX + "x", list_id="", title="고객 전화", notes="", due=date.today(), has_due=True),
    alarm=TaskAlarm(alarm=True, run_time=dtime(15, 0), ment="새 메모"), err_prefix="")
w._start_pending(op)
w._on_tick()
w._on_write_done(op, google_client.GoogleTask(id="new1", list_id="L", title="고객 전화", notes="", due=date.today(), has_due=True), "")
x, y = w.task_alarms.find("old1"), w.task_alarms.find("new1")
ok("같은 제목으로 추가해도 먼저 있던 할일의 알람 · 메모가 그대로", (x.alarm, x.run_time, x.ment) == (True, dtime(10, 0), "보증금 문의"))
ok("새 할일에는 새 알람", (y.run_time, y.ment) == (dtime(15, 0), "새 메모"))

print("[9] 지난 할일 · 동기화 표시 · 업데이트")
T = date.today()
w.gtasks = [google_client.GoogleTask(id="g1", list_id="L", title="오래된 구글 할일", notes="", due=T - timedelta(days=20), has_due=True)]
w.todos = [TodoItem(title="오래된 할일", run_date=T - timedelta(days=9)), TodoItem(title="오늘 할일", run_date=T),
           TodoItem(title="끝낸 옛 할일", run_date=T - timedelta(days=30), done=True)]
w.refresh_todo()
names = lambda: [w.tbl_todo.item(r, 3).text() for r in range(w.tbl_todo.rowCount())]  # noqa: E731
ok("평소엔 접어 두고 몇 건인지 보여 준다", names() == ["오늘 할일"] and w.btn_todo_old.text() == "지난 할일 2건 더 보기"
   and not w.btn_todo_old.isHidden(), (names(), w.btn_todo_old.text()))
w.btn_todo_old.click()
ok("누르면 아래에 최근 것부터", names() == ["오늘 할일", "오래된 할일", "[구글] 오래된 구글 할일"], names())
w.btn_todo_old.click()
ok("다시 누르면 접는다", names() == ["오늘 할일"])
rep = TodoItem(title="매일 확인", run_date=T - timedelta(days=20), repeats=True, weekdays="1234567")
w.gtasks, w.todos = [], [rep] + [t for t in w.todos if t.title == "오늘 할일"]
w.refresh_todo()
ok("반복 할일은 오래돼도 사라지지 않고 다음 차례로 보인다", sorted(names()) == ["매일 확인", "오늘 할일"] and w.btn_todo_old.isHidden(), names())
w.todos.remove(rep)
w.refresh_todo()
ok("없으면 단추도 없다", w.btn_todo_old.isHidden())
w._note_sync("")
hhmm = f"{datetime.now():%H:%M}"
w._note_sync("인터넷 연결 실패")
ok("한 번 실패로는 알리지 않는다(1분 뒤 다시 해 본다)", w.sidebar.lbl_sync.isHidden() and w._sync_retry.isActive())
w._note_sync("인터넷 연결 실패")
ok("잇달아 실패하면 마지막 성공 시각과 함께", "동기화 안 됨 · 마지막 성공 " + hhmm in w.sidebar.lbl_sync.text()
   and not w.sidebar.lbl_sync.isHidden(), w.sidebar.lbl_sync.text())
w.sidebar.set_collapsed(True)
ok("메뉴를 접어도 ⚠ 가 보인다", w.sidebar.lbl_sync.text() == "⚠" and not w.sidebar.lbl_sync.isHidden())
w.sidebar.set_collapsed(False)
w._note_sync("")
ok("되면 사라진다", w.sidebar.lbl_sync.isHidden())
gate = threading.Event()
d = Modal(w); d.setModal(True); d.show(); app.processEvents()
w._on_upd_gate(gate)
ok("고치는 창이 열려 있으면 바꾸지 않고 기다린다", not gate.is_set())
d.hide(); d.deleteLater()
pump(1.3)
ok("닫으면 바꾼다", gate.is_set())
d = Modal(w); d.setModal(True); d.show(); app.processEvents()
BEG = []
w._begin_update = lambda res, manual: BEG.append(res)
updater.is_frozen = lambda: True
updater.attempts = lambda v: 0
updater.note_attempt = lambda v: None
w._update_failed = ""
w._on_update_checked({"version": "9.9.9", "asset_url": ""}, "", False)
ok("켤 때 찾은 새 판도 창이 열려 있으면 미룬다", BEG == [] and w._pending_update is not None and w._upd_idle_timer.isActive())
w._pending_update = None; w._upd_idle_timer.stop()
d.hide(); d.deleteLater()

from planner import crashlog  # noqa: E402
crashlog.RESUME_AFTER_MS = 200
crashlog._watch_stop.clear()
crashlog.session_ending()
ok("윈도를 끌 때는 정상 종료로 적는다", crashlog._watch_stop.is_set() and not crashlog._mark_path().exists())
pump(0.6)
ok("끄기를 취소해 계속 돌면 감시를 되살린다", not crashlog._watch_stop.is_set() and crashlog._mark_path().exists())
crashlog.clean_exit()

print("\n" + ("전부 통과" if not FAIL else f"실패 {len(FAIL)}: {FAIL}"))
_sys.stdout.flush()
os._exit(1 if FAIL else 0)
