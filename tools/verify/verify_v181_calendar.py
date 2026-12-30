"""캘린더 묶음(v1.81) — 끝 날짜 지키기 · 보이는 달 받기 · 일부만 받았을 때 · 여러 날 · 로그아웃 · 반복 · 다시 열기."""
import os
import pathlib
import sys
import tempfile
import time as _t

os.environ["APPDATA"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT / "python"))

from datetime import date, datetime, time, timedelta  # noqa: E402

from PySide6.QtCore import QDate, QPoint, Qt, QTime  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox  # noqa: E402

from planner import calendar_window as cw, desk_calendar as dc, google_client as gc  # noqa: E402

FAIL = []


def ok(name, cond, extra=""):
    print(("  OK  " if cond else "  ** FAIL ** ") + name + (("  " + str(extra)) if extra != "" and not cond else ""))
    if not cond:
        FAIL.append(name)


app = QApplication.instance() or QApplication([])
WARN = []
QMessageBox.warning = staticmethod(lambda *a, **k: WARN.append(a[2]))
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)


def until(cond, sec=4.0):
    end = _t.time() + sec
    while _t.time() < end and not cond():
        app.processEvents()
        _t.sleep(0.01)
    app.processEvents()
    return cond()


class Auth:
    on = True

    def is_connected(self):
        return self.on


# ---------------------------------------------------------------- 1
print("[1] 빠른 창 — 여러 날 일정의 끝 날짜(라-1 · 제-12)")
desk = dc.DeskCalendar(Auth())
desk.cals = [{"id": "me", "name": "내 캘린더", "primary": True, "color": "#5B8FBF", "access": "owner"}]


def ev_json(eid, title, s, e, all_day=False, **kw):
    return dict({"cal_id": "me", "id": eid, "recurring_id": "", "summary": title, "start": s, "end": e,
                 "all_day": all_day, "color_id": "", "location": "", "description": "", "transparent": False,
                 "visibility": "default", "attendees": [], "rem_default": True, "reminders": [],
                 "recurrence": [], "link": ""}, **kw)


def quick(e):
    it = dc.make_items([e], [], {}, (), False)[0]
    return dc.QuickPanel(desk, desk.values_of(it), QPoint(200, 200))


trip = ev_json("t", "출장", datetime(2026, 12, 30, 10), datetime(2027, 1, 2, 18))
q = quick(trip)
v = q.values()
ok("열어서 그대로 저장 — 끝 날짜 그대로", (v["d0"], v["d1"], v["t1"]) == (date(2026, 12, 30), date(2027, 1, 2), time(18)), v["d1"])
ok("바뀐 것이 없으니 보낼 것도 없다", dc.patch_body(v) == {}, dc.patch_body(v))
ok("'~ 1/2(토) 18:00' 이 보인다", q.lbl_until.text() == "~ 1/2(토) 18:00" and not q.lbl_until.isHidden(), q.lbl_until.text())
q.ed_title.setText("출장(부산)")
ok("제목만 고치면 제목만 보낸다", dc.patch_body(q.values()) == {"summary": "출장(부산)"}, dc.patch_body(q.values()))
q.t0.setTime(QTime(20, 0))
ok("시작 시각을 늦춰도 끝(다른 날 18:00)은 그대로", q.values()["t1"] == time(18) and q.values()["d1"] == date(2027, 1, 2))
q.btn_date.set_date(date(2026, 12, 31))
q._date_changed(date(2026, 12, 31))
ok("날짜를 옮기면 걸친 날 수를 지킨다", q.values()["d1"] == date(2027, 1, 3), q.values()["d1"])
q.close()
mid = quick(ev_json("m", "행사", datetime(2026, 12, 30, 10), datetime(2027, 1, 2, 0)))
ok("0시에 끝나는 일정도 하루 줄지 않는다", mid.values()["d1"] == date(2027, 1, 2) and dc.patch_body(mid.values()) == {},
   mid.values()["d1"])
mid.close()
night = quick(ev_json("n", "야간", datetime(2026, 12, 30, 22), datetime(2026, 12, 31, 2)))
ok("자정을 넘기는 일정 그대로", dc.patch_body(night.values()) == {})
night.t0.setTime(QTime(1, 0))
ok("자정을 넘기던 일정을 낮으로 옮기면 그날 안에", night.values()["d1"] == date(2026, 12, 30), night.values())
night.close()
one = quick(ev_json("o", "회의", datetime(2026, 12, 30, 14), datetime(2026, 12, 30, 15)))
ok("하루 일정에는 '~' 글자가 없다", one.lbl_until.isHidden())
one.t1.setTime(QTime(9, 0))
ok("끝을 시작보다 이르게 하면 다음 날로(글자로 보인다)", one.values()["d1"] == date(2026, 12, 31)
   and one.lbl_until.text() == "~ 12/31(목) 09:00", one.lbl_until.text())
one.close()
hol = quick(ev_json("h", "연휴", datetime(2026, 12, 30), datetime(2027, 1, 2), all_day=True))
ok("종일 사흘 — '~ 1/1(금) · 3일'", hol.lbl_until.text() == "~ 1/1(금) · 3일" and dc.patch_body(hol.values()) == {},
   hol.lbl_until.text())
hol.close()

# ---------------------------------------------------------------- 2
print("[2] 반복 — 큰 창으로 넘기기 · 날짜 바꾸기(라-8 · 라-9 · 라-11)")
qn = dc.QuickPanel(desk, desk._blank(date(2026, 12, 30)), QPoint(200, 200))
qn.ed_title.setText("주간 회의")
qn.btn_time.setChecked(True)
qn.cb_repeat.setCurrentIndex(2)
v = qn.values()
ok("빠른 창에서 매주 수요일", v["rrule"] == "RRULE:FREQ=WEEKLY;BYDAY=WE", v["rrule"])
ed = dc.EventEditor(desk, v)
ok("큰 창이 그 반복을 그대로 고른다", ed.values()["rrule"] == "RRULE:FREQ=WEEKLY;BYDAY=WE", ed.cb_repeat.currentText())
ed.btn_d0.set_date(date(2027, 1, 1))
ed._d0_changed(date(2027, 1, 1))
ok("날짜를 금요일로 바꾸면 '매주 금요일'", ed.values()["rrule"] == "RRULE:FREQ=WEEKLY;BYDAY=FR"
   and ed.cb_repeat.currentText() == "매주 금요일", ed.cb_repeat.currentText())
b = dc.build_body(ed.values(), new=True)
ok("시각 있는 반복 일정에 시간대 이름", b["start"].get("timeZone") and b["end"].get("timeZone") and b["recurrence"], b["start"])
ed.close()
qn.close()
ok("시간대 이름은 구글이 받는 꼴", gc.tz_name() == "Asia/Seoul" or gc.tz_name().startswith("Etc/GMT"), gc.tz_name())
b = gc._event_body("x", date(2026, 12, 30), time(9), time(10), all_day=False)
ok("종일 → 시각: 날짜 칸을 지운다", b["start"]["date"] is None and b["end"]["date"] is None and b["start"]["timeZone"])
b = gc._event_body("x", date(2026, 12, 30))
ok("시각 → 종일: 시각 칸을 지운다", b["start"]["dateTime"] is None and b["end"]["dateTime"] is None)

# ---------------------------------------------------------------- 3
print("[3] 바탕화면 캘린더 — 받는 구간 · 일부 실패 · 로그아웃(라-6 · 라-7)")
desk.grid.year, desk.grid.month, desk.grid.selected = 2026, 12, date(2026, 12, 30)
r = desk.ranges()
ok("한 구간이면 하나로", len(r) == 1 and r[0][0] <= date(2026, 12, 1) and r[0][1] >= date(2027, 1, 1), r)
desk.grid.month = 10
r = desk.ranges()
ok("두 달 앞으로 넘겨도 고른 날(12/30)을 받는다", any(a <= date(2026, 12, 30) < b for a, b in r) and len(r) == 2, r)
desk.grid.month = 12
gc.fetch_calendars_full = lambda auth: list(desk.cals) + [
    {"id": "team", "name": "팀", "primary": False, "color": "#1E9E64", "access": "reader"}]
gc.fetch_tasks = lambda auth: []
team = ev_json("x1", "팀 회의", datetime(2026, 12, 30, 9), datetime(2026, 12, 30, 10), cal_id="team")
desk.events = [team]


def part(auth, ids, s, e, query=""):
    raise gc.PartialResult([trip], "캘린더 1개를 불러오지 못했습니다.", ["team"])


gc.fetch_range_events = part
desk.reload(force=True)
until(lambda: any(e["id"] == "t" for e in desk.events))
ok("못 읽은 캘린더의 일정은 들고 있던 것을 남긴다", {e["id"] for e in desk.events} == {"t", "x1"}, [e["id"] for e in desk.events])
ok("못 읽었다고 알린다", "불러오지 못했습니다" in desk.lbl_state.text(), desk.lbl_state.text())
desk.tasks = [gc.GoogleTask("1", "l", "할일", due=date(2026, 12, 30), has_due=True)]
desk._rebuild_items()
ep = desk._epoch
desk.clear()
ok("로그아웃 — 일정 · 할일 · 캘린더를 비운다", not (desk.events or desk.tasks or desk.items or desk.cals))
desk._on_data([{"id": "me", "name": "앞사람", "access": "owner"}], [trip], [], "", ep)
ok("늦게 온 앞 계정의 답은 버린다", not desk.events and not desk.cals)

# ---------------------------------------------------------------- 4
print("[4] 저장이 실패하면 쓴 내용으로 다시 연다(제-11)")
desk.cals = [{"id": "me", "name": "내 캘린더", "primary": True, "color": "#5B8FBF", "access": "owner"}]
gc.fetch_range_events = lambda *a, **k: []
SENT = []


def save(auth, cal, body, event_id="", notify=False):
    SENT.append((cal, dict(body), event_id))
    if len(SENT) == 1:
        raise gc.GoogleError("인터넷 연결이 끊겼습니다")
    return {}


gc.save_event = save
nv = dict(desk._blank(date(2026, 12, 31)), title="송년 회의", location="양주")
desk.save_values(nv)
until(lambda: any(isinstance(w, dc.EventEditor) for w in desk._editors))
eds = [w for w in desk._editors if isinstance(w, dc.EventEditor)]
ok("큰 창이 쓴 내용으로 다시 열린다", len(eds) == 1 and eds[0].ed_title.text() == "송년 회의"
   and eds[0].ed_place.text() == "양주", len(eds))
ok("왜 다시 열렸는지 알린다", WARN and "방금 쓴 내용으로" in WARN[-1], WARN[-1:])
if eds:
    eds[0]._ok()
    until(lambda: len(SENT) >= 2)
ok("다시 저장해도 같은 번호 — 둘이 생기지 않는다", len(SENT) == 2 and SENT[0][1]["id"] == SENT[1][1]["id"], SENT)


class R:
    def __init__(self, code, js):
        self.status_code, self._j = code, js

    def json(self):
        return self._j


class H:
    log = []

    def post(self, url, **k):
        self.log.append(("post", k["json"]))
        return R(409, {"error": {"message": "duplicate"}})

    def patch(self, url, **k):
        self.log.append(("patch", url.rsplit("/", 1)[1], k["json"]))
        return R(200, {"id": "abc", "summary": k["json"]["summary"], "start": {"date": "2026-12-31"}, "end": {"date": "2027-01-01"}})


_http = gc._http
gc._http = lambda: H()


class A2:
    @staticmethod
    def _headers():
        return {}


got = gc.insert_event(A2, "me", "송년", date(2026, 12, 31), new_id="abc")
ok("구글에 이미 있으면(409) 그 일정을 맞춘다", got.event_id == "abc" and H.log[-1][0:2] == ("patch", "abc")
   and "id" not in H.log[-1][2], H.log)
gc._http = _http
desk.shutdown()

# ---------------------------------------------------------------- 5
print("[5] 캘린더 창 — 보이는 달 · 다시 열기 · 일부 실패 · 여러 날(라-2 ~ 라-5 · 제-5)")
T = date.today()


def E(title, s, e=None, has_time=False, cal="primary", **kw):
    return gc.CalEvent(start=s, has_time=has_time, summary=title, uid="U" + title, cal_id=cal, event_id="E" + title, end=e, **kw)


noon = datetime(T.year, T.month, T.day, 12)
SERVER = [E("오늘 회의", noon, noon + timedelta(hours=1), True), E("팀 점심", noon, noon + timedelta(hours=1), True, cal="team")]
CALLS, MODE = [], {"v": "ok"}


def fetch(auth, back_days=0, forward_days=7, start=None, end=None):
    CALLS.append((start, end))
    if MODE["v"] == "fail":
        raise gc.GoogleError("인터넷 연결 없음")
    evs = [e for e in SERVER if gc.ev_overlaps(e, start, end)]
    if MODE["v"] == "partial":
        raise gc.PartialResult([e for e in evs if e.cal_id != "team"], "캘린더 1개를 불러오지 못했습니다.", ["team"])
    return evs


gc.fetch_calendar_events = fetch
gc.fetch_calendar_list = lambda auth: [{"id": "primary", "name": "내 캘린더", "primary": True, "selected": True, "color": "#5B8FBF"}]
w = cw.CalendarWindow(Auth(), None)
w.show()
until(lambda: w._stamp is not None)
s, e = CALLS[-1]
ok("보이는 달을 앞뒤 한 달씩 함께 받는다", s <= date(T.year, T.month, 1) and (e - T).days > 28, CALLS)
ok("'오전 9:12 기준' 표시", w.lbl_stamp.text().endswith(" 기준") and w.lbl_stamp.text().split()[0] in ("오전", "오후"), w.lbl_stamp.text())
ok("오전 · 오후 글", (cw.clock_text(datetime(2026, 1, 1, 0, 5)), cw.clock_text(datetime(2026, 1, 1, 13, 7))) == ("오전 12:05", "오후 1:07"))

far = date(T.year + (T.month + 3) // 12, (T.month + 3) % 12 + 1, 10)
SERVER.append(E("넉 달 뒤 일정", datetime(far.year, far.month, far.day), datetime(far.year, far.month, far.day) + timedelta(days=1)))
n = len(CALLS)
w.cal.setCurrentPage(far.year, far.month)
until(lambda: any(x.summary == "넉 달 뒤 일정" for x in w.events))
ok("먼 달로 넘기면 그 달을 받아 보여 준다", far in w.cal._by_date and len(CALLS) == n + 1, len(CALLS) - n)
ok("앞에서 받은 이번 달 일정도 그대로 있다", any(x.summary == "오늘 회의" for x in w.events))
w.cal.setCurrentPage(T.year, T.month)
until(lambda: False, 0.45)
ok("방금 본 달로 돌아오면 다시 받지 않는다", len(CALLS) == n + 1, len(CALLS) - n)

# 먼 날짜에 넣은 일정이 그 뒤 새로고침(이번 달)에 사라지지 않는다
p = {"ev": E("먼 약속", datetime(far.year, far.month, far.day, 9), None, True), "epoch": 1, "deadline": datetime.now() - timedelta(seconds=1)}
w._pending.append(p)
w.events.append(p["ev"])
w._epoch = 5
w.reload()
until(lambda: w.btn_refresh.isEnabled())
ok("먼 날짜에 넣은 일정이 새로고침에 사라지지 않는다(다시 넣어 겹치던 것)", any(x.summary == "먼 약속" for x in w.events))
w._pending.clear()

w.close()
SERVER.append(E("폰에서 넣은 일정", noon + timedelta(hours=3), noon + timedelta(hours=4), True))
w._stamp = datetime.now() - timedelta(minutes=5)
w.show()
until(lambda: any(x.summary == "폰에서 넣은 일정" for x in w.events))
ok("닫았다 다시 열면 새로 받는다", any(x.summary == "폰에서 넣은 일정" for x in w.events))

MODE["v"] = "partial"
SERVER.append(E("새 일정", noon, noon + timedelta(hours=1), True))
WARN.clear()
w.reload()
until(lambda: any(x.summary == "새 일정" for x in w.events))
names = [x.summary for x in w.events]
ok("하나를 못 읽어도 받은 만큼 보여 준다", "새 일정" in names, names)
ok("못 읽은 캘린더의 일정은 남긴다", "팀 점심" in names, names)
ok("창을 띄우지 않고 글자로 알린다", not WARN and "못 읽었습니다" in w.lbl_stamp.text(), (WARN, w.lbl_stamp.text()))
MODE["v"] = "fail"
w.reload()
until(lambda: w.btn_refresh.isEnabled())
ok("전부 실패하면 옛 목록 그대로 + '새로 받지 못했습니다'", "새 일정" in [x.summary for x in w.events]
   and "새로 받지 못했습니다" in w.lbl_stamp.text(), w.lbl_stamp.text())
MODE["v"] = "ok"

trip2 = E("휴가", datetime(2026, 12, 30), datetime(2027, 1, 2))
shop = E("워크숍", datetime(2026, 12, 30, 14), datetime(2026, 12, 31, 12), True)
w._req += 1
w.events = [trip2, shop]
w._redraw()
ok("여러 날 일정이 걸친 날마다", sorted(w.cal._by_date) == [date(2026, 12, 30), date(2026, 12, 31), date(2027, 1, 1)], sorted(w.cal._by_date))
w._on_day_selected(QDate(2026, 12, 31))
ok("둘째 날을 눌러도 보인다", "2건" in w.lbl_day.text() and w.lst.count() == 2, w.lbl_day.text())
ok("마지막 날은 끝나는 시각", w.lst.item(1).text().startswith("~12:00  워크숍"), w.lst.item(1).text())
ok("여러 날이면 기간도", "(12-30 ~ 01-01)" in w.lst.item(0).text(), w.lst.item(0).text())

# ---------------------------------------------------------------- 6
print("[6] 지점 꼬리표 · 다시 열기 · 로그아웃(라-10 · 제-11 · 라-6)")
br = E("[지점] [지점] 회식", noon, noon + timedelta(hours=1), True, cal="branch", branch=True)
dlg = cw.AddEventDialog(T, [{"id": "branch", "name": "지점", "primary": False}], None, event=br)
ok("고치기 창에는 꼬리표를 떼고", dlg.values()["title"] == "회식", dlg.values()["title"])
ok("내 일정의 글자는 건드리지 않는다", gc.plain_title(E("[지점] 내 메모", noon)) == "[지점] 내 메모")
OPEN = []


class Dlg:
    def __init__(self, day, cals, parent=None, event=None, fill=None):
        OPEN.append((event, fill))
        self.fill = fill

    def exec(self):
        return QDialog.Accepted if len(OPEN) in (1, 3) else QDialog.Rejected

    def values(self):
        return {"title": "바꾼 제목", "calendar_id": "primary", "all_day": True, "time": time(9), "day": T}


_dlg, cw.AddEventDialog = cw.AddEventDialog, Dlg


def boom(*a, **k):
    BOOM.append(k)
    raise gc.GoogleError("HTTP 500")


BOOM = []
gc.update_event = boom
gc.insert_event = boom
w._edit_selected(trip2)
until(lambda: len(OPEN) >= 2)
ok("고치기 실패 — 쓴 내용으로 다시 연다", len(OPEN) == 2 and OPEN[1][0] is trip2 and OPEN[1][1]["title"] == "바꾼 제목", OPEN)
w._add_for_selected()
until(lambda: len(OPEN) >= 4)
ok("추가 실패 — 쓴 내용 · 같은 번호로 다시 연다", len(OPEN) == 4 and OPEN[3][1]["title"] == "바꾼 제목"
   and OPEN[3][1]["new_id"] == BOOM[-1]["new_id"], OPEN[3:])
ok("미리 그려 둔 일정은 걷어냈다", not any(x.summary == "바꾼 제목" for x in w.events))
cw.AddEventDialog = _dlg
d2 = cw.AddEventDialog(T, [{"id": "primary", "name": "내 캘린더", "primary": True}], None,
                       fill={"title": "바꾼 제목", "calendar_id": "primary", "all_day": False, "time": time(14, 30), "day": far})
ok("채워서 연 창의 값", (d2.values()["title"], d2.values()["day"], d2.values()["time"], d2.values()["all_day"])
   == ("바꾼 제목", far, time(14, 30), False), d2.values())
info = {"req": w._req, "start": T, "end": T + timedelta(days=1)}
w.clear()
ok("로그아웃 — 캘린더 창도 비운다", not w.events and not w.calendars and w.lbl_stamp.text() == "")
w._on_events(SERVER, "", 0, info)
ok("늦게 온 앞 계정의 답은 버린다", not w.events)
mw = (_ROOT / "python/planner/main_window.py").read_text(encoding="utf-8")
ok("로그아웃 · 계정 바꾸기에서 부른다", mw.count("self._calendars_clear()") == 3, mw.count("self._calendars_clear()"))
w.close()

print("\n" + ("전부 통과" if not FAIL else f"{len(FAIL)}건 실패: {FAIL}"), flush=True)
os._exit(1 if FAIL else 0)
