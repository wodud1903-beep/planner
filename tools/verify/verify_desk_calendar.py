"""v1.42 — 바탕화면 캘린더 · 주간 요약 [오늘의 뉴스 보기] · 브리핑 오늘 일정/할일 강조."""
import pathlib as _pl
_ROOT = _pl.Path(__file__).resolve().parents[2]
import sys as _sys
_sys.path.insert(0, str(_ROOT / "python"))
import os
import tempfile
from datetime import date, datetime, time

FAIL = []


def ok(name, cond, extra=""):
    print(("  OK  " if cond else "  ** FAIL ** ") + name + (("  " + str(extra)) if extra else ""))
    if not cond:
        FAIL.append(name)


os.environ["APPDATA"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from planner import config, desk_calendar as dc, desk_palette as dp, google_client as gc  # noqa: E402

SRC = _ROOT / "python" / "planner"


def ev(cal, title, s, e, all_day, **kw):
    d = {"cal_id": cal, "id": title, "recurring_id": "", "summary": title, "start": s, "end": e,
         "all_day": all_day, "color_id": "", "location": "", "description": "", "transparent": False,
         "visibility": "default", "attendees": [], "rem_default": True, "reminders": [],
         "recurrence": [], "link": ""}
    d.update(kw)
    return d


print("\n[1] 달력 칸 계산")
ok("2026-12 첫 칸은 11/29(일)", dc.grid_start(2026, 12, 0) == date(2026, 11, 29))
ok("월요일 시작이면 11/30", dc.grid_start(2026, 12, 1) == date(2026, 11, 30))
ok("2026-12 는 5주", dc.weeks_in(2026, 12, 0) == 5)
ok("2026-08 은 6주(토요일 1일)", dc.weeks_in(2026, 8, 0) == 6)
ok("2026-02 일요일 시작 · 4주", dc.weeks_in(2026, 2, 0) == 4)
ok("날 제목", dc.day_title(date(date.today().year, 12, 30)).startswith("12월 30일"))
ok("해가 다르면 연도", dc.day_title(date(date.today().year + 1, 1, 1)).startswith(f"{date.today().year + 1}년"))

print("\n[2] 일정 → 막대")
evs = [
    ev("a", "종일", datetime(2026, 12, 2), datetime(2026, 12, 3), True),
    ev("a", "사흘", datetime(2026, 12, 28), datetime(2026, 12, 31), True, color_id="7"),
    ev("a", "밤샘", datetime(2026, 12, 4, 22), datetime(2026, 12, 5, 2), False),
    ev("a", "자정끝", datetime(2026, 12, 6, 23), datetime(2026, 12, 7, 0), False),
    ev("hide", "숨김", datetime(2026, 12, 2), datetime(2026, 12, 3), True),
]
tasks = [gc.GoogleTask(id="t", list_id="L", title="할일", due=date(2026, 12, 2), has_due=True),
         gc.GoogleTask(id="n", list_id="L", title="날짜없음")]
items = dc.make_items(evs, tasks, {"a": "#123456"}, hidden=["hide"])
by = {it.title: it for it in items}
ok("숨긴 캘린더는 빠진다", "숨김" not in by)
ok("종일 하루 — 끝 날짜 그대로", by["종일"].d0 == by["종일"].d1 == date(2026, 12, 2))
ok("종일 사흘 — 12/28~12/30", (by["사흘"].d0, by["사흘"].d1) == (date(2026, 12, 28), date(2026, 12, 30)))
ok("일정 색(colorId 7)이 캘린더 색보다 먼저", by["사흘"].color == dp.EVENT_COLORS["7"][1])
ok("캘린더 색", by["종일"].color == "#123456")
ok("자정 넘는 일정은 이틀에", (by["밤샘"].d0, by["밤샘"].d1) == (date(2026, 12, 4), date(2026, 12, 5)))
ok("자정에 끝나면 하루", by["자정끝"].d1 == date(2026, 12, 6))
ok("시각 일정 꼬리표 '22:00 밤샘'", by["밤샘"].label() == "22:00 밤샘")
ok("할일은 ☐ 를 달고 날짜 없는 할일은 빠진다", by["할일"].label() == "☐ 할일" and "날짜없음" not in by)
ok("할일 끄면 할일 없음", all(it.kind == "event" for it in dc.make_items(evs, tasks, {}, (), False)))

segs = dc.week_layout(items, date(2026, 11, 29))
rows = {it.title: (r, c0, c1) for r, c0, c1, it in segs}
ok("같은 날 일정 · 할일은 다른 줄", rows["종일"][0] != rows["할일"][0])
ok("할일은 일정보다 아래", rows["할일"][0] > rows["종일"][0])
ok("밤샘은 금~토 두 칸", rows["밤샘"][1:] == (5, 6))
segs = dc.week_layout(items, date(2026, 12, 27))
r = {it.title: (rr, c0, c1) for rr, c0, c1, it in segs}
ok("사흘 일정은 한 막대(월~수)", r["사흘"][1:] == (1, 3))
wk = [dc.DeskItem("event", f"e{k}", date(2026, 12, 2), date(2026, 12, 2)) for k in range(4)]
wk.append(dc.DeskItem("event", "긴것", date(2026, 12, 1), date(2026, 12, 3)))
lay = dc.week_layout(wk, date(2026, 11, 29))
ok("겹치지 않게 줄을 나눈다", len({rr for rr, *_ in lay}) == 5
   and next(rr for rr, _a, _b, it in lay if it.title == "긴것") == 0)

print("\n[3] 반복 · 알림")
ch = dict(dc.repeat_choices(date(2026, 12, 25)))
ok("반복 안 함은 빈 규칙", ch["반복 안 함"] == "")
ok("매주 금요일", ch["매주 금요일"] == "RRULE:FREQ=WEEKLY;BYDAY=FR")
ok("매월 25일", ch["매월 25일"] == "RRULE:FREQ=MONTHLY;BYMONTHDAY=25")
ok("주중 매일", ch["주중 매일(월~금)"].endswith("BYDAY=MO,TU,WE,TH,FR"))
ok("반복 글 되읽기", dc.repeat_text(["RRULE:FREQ=WEEKLY;BYDAY=FR"]) == "매주"
   and dc.repeat_text([]) == "")
ok("종일 1일 전 0:00 = 1440분", dc.reminder_minutes(1, 1440, True, time(0, 0)) == 1440)
ok("종일 1일 전 9:00 = 900분", dc.reminder_minutes(1, 1440, True, time(9, 0)) == 900)
ok("종일 1주 전 9:00 = 9540분", dc.reminder_minutes(1, 10080, True, time(9, 0)) == 9540)
ok("시각 30분 전", dc.reminder_minutes(30, 1, False) == 30)
ok("4주(40320분)를 넘지 않는다", dc.reminder_minutes(9, 10080, False) == 40320)
ok("0분 아래로 가지 않는다", dc.reminder_minutes(0, 1440, True, time(9, 0)) == 0)
for m, ad in ((900, True), (1440, True), (9540, True), (30, False), (60, False), (1440, False), (90, False)):
    n, u, at = dc.reminder_parts(m, ad)
    ok(f"되돌리기 {m}분({'종일' if ad else '시각'})", dc.reminder_minutes(n, u, ad, at) == m, (n, u, at))
ok("빠른 알림 — 종일은 '분 전' 없이", all(m is None or all(x >= 0 for x in m)
                                       for _l, m in dc.quick_reminders(True)))
ok("빠른 알림 첫 줄은 기본 알림", dc.quick_reminders(False)[0] == ("기본 알림", None))
ok("전날 오전 9:00 = 900분", dict(dc.quick_reminders(True))["전날 오전 9:00"] == [900])

print("\n[4] 구글 일정 본문")
v = {"title": " 회의 ", "description": "설명", "location": "양주", "d0": date(2026, 12, 25),
     "d1": date(2026, 12, 25), "all_day": True, "t0": None, "t1": None,
     "rrule": "RRULE:FREQ=YEARLY", "color_id": "5", "transparent": True, "visibility": "private",
     "attendees": ["a@example.com", "틀린값"], "reminders": None}
b = dc.build_body(v, new=True)
ok("제목 앞뒤 빈칸 정리", b["summary"] == "회의")
ok("종일: 끝은 다음 날", b["start"] == {"date": "2026-12-25"} and b["end"] == {"date": "2026-12-26"})
ok("새 일정에만 반복", b["recurrence"] == ["RRULE:FREQ=YEARLY"])
ok("색 · 한가함 · 비공개", b["colorId"] == "5" and b["transparency"] == "transparent"
   and b["visibility"] == "private")
ok("이메일만 참석자", b["attendees"] == [{"email": "a@example.com"}])
ok("기본 알림", b["reminders"] == {"useDefault": True})
v2 = dict(v, all_day=False, t0=time(14, 0), t1=time(15, 30), rrule="", color_id="",
          attendees=[], reminders=[10, 10, 60])
b2 = dc.build_body(v2, new=True)
ok("시각: 14:00~15:30", b2["start"]["dateTime"].startswith("2026-12-25T14:00")
   and b2["end"]["dateTime"].startswith("2026-12-25T15:30"))
ok("새 일정에 빈 칸(None) 없음", "colorId" not in b2 and "recurrence" not in b2
   and "attendees" not in b2 and "date" not in b2["start"])
ok("알림은 겹치지 않게", b2["reminders"]["overrides"] == [{"method": "popup", "minutes": 10},
                                                       {"method": "popup", "minutes": 60}])
b3 = dc.build_body(dict(v2, t1=time(13, 0)), new=True)
ok("끝이 시작보다 빠르면 1시간", b3["end"]["dateTime"].startswith("2026-12-25T15:00"))
p3 = dc.build_body(v2, new=False)
ok("고칠 때는 종일 칸을 지운다(null)", p3["start"]["date"] is None and p3["colorId"] is None)
ok("고칠 때는 반복을 보내지 않는다", "recurrence" not in dc.build_body(v, new=False))
ok("알림 없음", dc.build_body(dict(v, reminders=[]), new=True)["reminders"]
   == {"useDefault": False, "overrides": []})
ok("이메일 나누기", dc.split_emails("a@x.com; b@y.com,  c") == ["a@x.com", "b@y.com"])

print("\n[5] 구글 일정 읽기(API 모양)")
j = {"id": "e1", "summary": "출고", "start": {"date": "2026-12-25"}, "end": {"date": "2026-12-26"},
     "colorId": "4", "transparency": "transparent", "location": "본점",
     "attendees": [{"email": "me@x.com", "self": True}, {"email": "you@x.com"}],
     "reminders": {"useDefault": False, "overrides": [{"method": "popup", "minutes": 900},
                                                      {"method": "email", "minutes": 60}]},
     "recurringEventId": "r1"}
e = gc.event_from_json("cal", j)
ok("종일 · 색 · 한가함", e["all_day"] and e["color_id"] == "4" and e["transparent"])
ok("나는 참석자에서 뺀다", e["attendees"] == ["you@x.com"])
ok("팝업 알림만", e["reminders"] == [900] and not e["rem_default"])
ok("반복 일정 표시", e["recurring_id"] == "r1")
ok("시각 일정", gc.event_from_json("c", {"start": {"dateTime": "2026-12-25T09:00:00+09:00"},
                                         "end": {"dateTime": "2026-12-25T10:00:00+09:00"}})["all_day"] is False)
ok("날짜 없는 일정은 버린다", gc.event_from_json("c", {"summary": "x"}) is None)
ok("구글 쓰기 · 읽기 함수", all(hasattr(gc, n) for n in
                                ("fetch_calendars_full", "fetch_range_events", "save_event")))
_gsrc = (SRC / "google_client.py").read_text(encoding="utf-8")
ok("참석자가 있을 때만 초대 메일", 'sendUpdates": "all" if notify else "none"' in _gsrc)

print("\n[6] 설정")
p = dc.load_prefs()
ok("처음엔 꺼짐(v1.43 — 캘린더 창에서 켠다) · 그레이 · 옆 목록", not p["on"] and p["theme"] == "gray" and p["side"])
p2 = dict(p, on=True)                     # v1.42 가 묻지 않고 켜 둔 PC
dc.save_prefs(p2)
ok("v1.42 가 켜 둔 PC 는 꺼진 채로(직접 고른 적 없음)", not dc.load_prefs()["on"])
dc.save_prefs(dict(p, on=True, picked=True))
ok("직접 켠 것은 그대로", dc.load_prefs()["on"])
p.update(theme="없는것", alpha=5, font=9, agenda_days=99, geom="틀림")
dc.save_prefs(p)
q = dc.load_prefs()
ok("이상한 값은 바로잡는다", q["theme"] == "gray" and q["alpha"] == 30 and q["font"] == 2
   and q["agenda_days"] == 14 and q["geom"] is None)
ok("앱 폴더(PC 마다)에 둔다", (config.base_dir() / dc.STORE).exists())

print("\n[7] 색 — 읽히는가")
for t in dp.THEME_ORDER:
    th = dp.THEMES[t]
    ok(f"{t}: 글자 4.5:1(칸 · 다른 달)", dp.contrast(th["text"], th["cell"]) >= 4.5
       and dp.contrast(th["text"], th["cell_other"]) >= 4.5)
    ok(f"{t}: 흐린 글자 4.5:1", dp.contrast(th["sub"], th["bg"]) >= 4.5)
    ok(f"{t}: 일 · 토 날짜 3:1(굵은 큰 숫자)",
       min(dp.contrast(th[k], th[c]) for k in ("sun", "sat") for c in ("cell", "cell_other")) >= 3.0)
    ok(f"{t}: 오늘 동그라미 숫자", dp.contrast(th["ring_text"], th["ring"]) >= 4.5)
for cid, (name, hexc) in dp.EVENT_COLORS.items():
    ok(f"일정 색 {name}: 막대 글자 4.5:1", dp.contrast(dp.text_on(hexc), hexc) >= 4.5)
for key, (name, hexc) in dp.ACCENTS.items():
    ok(f"강조색 {name}: 단추 글자 4.5:1", dp.contrast(dp.text_on(hexc), hexc) >= 4.5)
import re  # noqa: E402
ok("색은 desk_palette 한곳에만", not re.search(r"[\"']#[0-9A-Fa-f]{3,6}\b",
                                              (SRC / "desk_calendar.py").read_text(encoding="utf-8")))

print("\n[8] 화면")
from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QPushButton  # noqa: E402

app = QApplication.instance() or QApplication([])


class FakeAuth:
    def __init__(self, on):
        self.on = on

    def is_connected(self):
        return self.on


w = dc.DeskCalendar(FakeAuth(False))
from PySide6.QtCore import Qt  # noqa: E402
fl = w.windowFlags()
ok("맨 아래 · 테두리 없음 · 작업 표시줄 없음",
   bool(fl & Qt.WindowStaysOnBottomHint) and bool(fl & Qt.FramelessWindowHint) and bool(fl & Qt.Tool))
ok("바탕화면 고정(윈도) 함수", callable(dc._win_setup) and callable(dc._keep_bottom))
w.grid.year, w.grid.month, w.grid.selected = 2026, 12, date(2026, 12, 2)
w.resize(1300, 820)
w.show()
app.processEvents()
ok("로그인 전 안내", "구글 로그인" in w.lbl_state.text())
CALS = [{"id": "me", "name": "양주지점", "primary": True, "color": "#8B8BEA", "access": "owner"},
        {"id": "hol", "name": "휴일", "primary": False, "color": "#1E9E64", "access": "reader"}]
w.cals, w.events, w.tasks = list(CALS), evs[:4], tasks
w.reload(force=True)
ok("로그인이 풀렸으면 앞 계정의 일정 · 할일을 비운다(v1.81)", not (w.cals or w.events or w.tasks or w.items))
w.auth.on = True                                   # 이제 로그인한 것으로(받기는 가짜라 실패 — 넣어 둔 것이 남는다)
w.cals, w.events, w.tasks = list(CALS), evs[:4], tasks
w._rebuild_items()
app.processEvents()
w.grid.repaint()
ok("달 이름", w.lbl_month.text() == "2026년 12월")
ok("막대를 그렸다", len(w.grid._hits) >= 4, len(w.grid._hits))
hit = w.grid._hits[0][0].center()
ok("막대를 누르면 그 일정", w.grid.item_at(hit) is not None)
ok("칸 위치 → 날짜(왼쪽 아래 = 12/27)", w.grid.date_at(QPoint(5, w.grid.height() - 5)) == date(2026, 12, 27))
labels = [lb.text() for lb in w.side.findChildren(QLabel)]
ok("옆 목록 — 고른 날부터", any(t.startswith("12월 2일 수") for t in labels), labels[:3])
ok("옆 목록 — 이벤트 없음", "이벤트 없음" in labels)
ok("옆 목록 — 할일", any(t == "☐ 할일" for t in labels))
w.step(1)
ok("다음 달 — 옆 목록은 고른 날 그대로(그 달 1일로 바꾸지 않는다, v1.45)",
   w.lbl_month.text() == "2027년 1월" and w.grid.selected == date(2026, 12, 2))
w.step(-1)
ok("넘겼다 돌아와도 고른 날부터", w.grid.selected == date(2026, 12, 2)
   and any(t.startswith("12월 2일") for t in [lb.text() for lb in w.side.findChildren(QLabel)]))
w.step(1)
w.step(-13)
ok("열석 달 앞", w.lbl_month.text() == "2025년 12월")
w.go_today()
ok("오늘", (w.grid.year, w.grid.month) == (date.today().year, date.today().month))
print("  -- 크기 바꾸기(v1.45 — 직접 처리)")
w.resize(1000, 700)
ok("오른쪽 아래 모서리", w.edge_at(QPoint(995, 695)) == (2 | 8))
ok("왼쪽 · 위 · 아래 가장자리", w.edge_at(QPoint(2, 300)) == 1 and w.edge_at(QPoint(500, 2)) == 4
   and w.edge_at(QPoint(500, 697)) == 8)
ok("안쪽은 아니다", w.edge_at(QPoint(500, 300)) == 0)
from PySide6.QtCore import QRect as _QR  # noqa: E402
g0 = _QR(100, 100, 1000, 700)
ok("오른쪽 아래를 끌면 커진다", w.resized_geometry(2 | 8, g0, 200, 100) == _QR(100, 100, 1200, 800))
ok("왼쪽 위를 끌면 오른쪽 아래는 그대로", w.resized_geometry(1 | 4, g0, 50, 30) == _QR(150, 130, 950, 670))
ok("최소 크기는 지킨다", w.resized_geometry(2 | 8, g0, -2000, -2000).size() == _QR(0, 0, 520, 380).size())
ok("모서리 커서", w.edge_cursor(2 | 8) == Qt.SizeFDiagCursor and w.edge_cursor(1) == Qt.SizeHorCursor)
w.prefs["locked"] = True
ok("잠그면 크기를 못 바꾼다", w.edge_at(QPoint(995, 695)) == 0)
w.prefs["locked"] = False
_dsrc = (SRC / "desk_calendar.py").read_text(encoding="utf-8")
ok("QSizeGrip 을 쓰지 않는다(윈도 테두리 없는 창에서 안 들었다)", "QSizeGrip(" not in _dsrc and "QSizeGrip," not in _dsrc)
w.toggle_side()
ok("옆 목록 접기", not w.side.isVisible() and not dc.load_prefs()["side"])
w.toggle_side()
for t in dp.THEME_ORDER:
    w.prefs["theme"] = t
    w.apply_prefs(save=False)
    w.grid.repaint()
ok("다섯 테마 모두 그린다", True)
ok("쓸 수 있는 캘린더만 고르게", [c["id"] for c in w.writable_cals()] == ["me"]
   and w.default_cal() == "me")

w.auth = FakeAuth(True)
v = w._blank(date(2026, 12, 25))
qp = dc.QuickPanel(w, v, QPoint(200, 200))
qp.ed_title.setText("성한 출근")
got = qp.values()
ok("빠른 추가 — 종일 · 한가함 · 기본 알림", got["all_day"] and got["transparent"] and got["reminders"] is None)
qp.btn_time.setChecked(True)
qp.t0.setTime(qp.t0.time().fromString("09:00", "HH:mm"))
got = qp.values()
ok("시간 추가 → 바쁨 · 시각", not got["all_day"] and got["t0"] == time(9, 0) and not got["transparent"])
ok("시각 일정 알림 고르기로 바뀐다", qp.cb_rem.itemText(2) == "시작할 때")
qp.btn_tk.setChecked(True)
qp._apply_kind()
ok("할일로 바꾸면 캘린더 · 시간 칸을 숨긴다", qp.cb_cal.isHidden() and qp.btn_time.isHidden())
ok("할일 값", qp.values()["kind"] == "task")
saved = []
qp.saved.connect(saved.append)
qp._ok()
ok("만들기 → 저장 신호", saved and saved[0]["title"] == "성한 출근")

ed = dc.EventEditor(w, dict(v, title="회의", reminders=[1440, 900]))
ok("편집 창 — 알림 두 줄 그대로", len(ed._rem_rows()) == 2, len(ed._rem_rows()))
ok("편집 창 — 사용자 지정", ed.cb_remmode.currentData() == "custom")
ok("편집 창 값 되읽기", sorted(ed.values()["reminders"]) == [900, 1440])
ed2 = dc.EventEditor(w, dict(v, title="회의", reminders=None))
ok("기본 알림이면 줄이 없다", ed2.cb_remmode.currentData() == "default" and not ed2._rem_rows())
ed2.cb_remmode.setCurrentIndex(2)
ok("사용자 지정을 고르면 한 줄", len(ed2._rem_rows()) == 1)

e_rec = ev("me", "반복", datetime(2026, 12, 7, 9), datetime(2026, 12, 7, 10), False,
           recurring_id="r1", recurrence=[])
it = dc.make_items([e_rec], [], {"me": "#8B8BEA"})[0]
vals = w.values_of(it)
qe = dc.QuickPanel(w, vals, QPoint(0, 0))
ok("반복 일정 — 캘린더 · 반복은 못 바꾼다", not qe.cb_cal.isEnabled() and not qe.cb_repeat.isEnabled())
ok("고치기는 [저장]", qe.btn_ok.text() == "저장")
ok("시각 되읽기", qe.values()["t0"] == time(9, 0) and qe.values()["t1"] == time(10, 0))

calls = []
gc_save, gc_del = gc.save_event, gc.delete_event
gc.save_event = lambda *a, **k: calls.append(("save", a[1], k.get("event_id", ""), a[2])) or {}
gc.delete_event = lambda *a, **k: calls.append(("del", a[1], a[2]))
try:
    w._write_event(dict(vals, title="반복2"))
    ok("반복 한 날짜 고치기 = 그 일정만 PATCH", calls[-1][:3] == ("save", "me", "반복"))
    ok("참석자 그대로면 참석자 칸을 안 보낸다", "attendees" not in calls[-1][3])
    w._write_delete({"ev": e_rec, "all": True})
    ok("반복 전체 지우기 = 원래 일정 id", calls[-1] == ("del", "me", "r1"))
    w._write_delete({"ev": e_rec, "all": False})
    ok("이 날짜만 지우기", calls[-1] == ("del", "me", "반복"))
    moved = ev("me", "옮김", datetime(2026, 12, 8), datetime(2026, 12, 9), True)
    mv = w.values_of(dc.make_items([moved], [], {})[0])
    gc_move = gc.move_event
    gc.move_event = lambda *a, **k: calls.append(("move", a[1], a[2], a[3])) or {"id": a[2]}
    w._write_event(dict(mv, cal_id="other"))
    ok("캘린더 옮기기 = 구글 '옮기기' 한 번(v1.64.3)", calls[-1] == ("move", "me", "옮김", "other"), calls[-2:])
    w._write_event(dict(mv, cal_id="other", title="옮기며 제목도"))
    ok("옮기며 고친 칸은 옮긴 쪽에 PATCH", calls[-2][0] == "move" and calls[-1][:3] == ("save", "other", "옮김")
       and calls[-1][3] == {"summary": "옮기며 제목도"}, calls[-2:])

    def _no_move(*a, **k):
        raise gc.GoogleError("일정 옮기기 실패 (HTTP 400)")
    gc.move_event = _no_move
    w._write_event(dict(mv, cal_id="other"))
    ok("옮기기를 못 하면 예전처럼 새로 넣고 옛것 지우기", calls[-2][0] == "save" and calls[-2][1] == "other"
       and calls[-1] == ("del", "me", "옮김"))
    gc.move_event = gc_move
    # v1.57 — 고칠 때는 바뀐 칸만(제목만 고쳤는데 '일정 저장 실패 (HTTP 400)' 이던 것)
    rich = ev("me", "원래 제목", datetime(2026, 12, 9, 14), datetime(2026, 12, 9, 15), False)
    rich.update(color_id="5", location="본사", description="메모", visibility="private", transparent=True,
                rem_default=False, reminders=[30, 1440], attendees=["kim@example.com"])
    rv = w.values_of(dc.make_items([rich], [], {})[0])
    ok("편집을 열 때 원래 값을 함께 둔다(base)", rv["base"]["title"] == "원래 제목" and rv["base"]["reminders"] == [30, 1440])
    w._write_event(dict(rv, title="고친 제목"))
    ok("제목만 고치면 제목만 보낸다", calls[-1][:3] == ("save", "me", rich["id"]) and calls[-1][3] == {"summary": "고친 제목"},
       calls[-1][3])
    qp = dc.QuickPanel(w, rv, QPoint(0, 0))
    qp.ed_title.setText("빠른 창에서 고침")
    w._write_event(qp.values())
    ok("빠른 창 — 제목만 고쳐도 제목만(열기만 해도 '바쁨' · 기본 알림으로 바뀌던 것)",
       calls[-1][3] == {"summary": "빠른 창에서 고침"}, calls[-1][3])
    ok("빠른 창 — 원래 한가함 · 알림 그대로 보인다", qp.cb_busy.currentData() is True
       and qp.cb_rem.currentData() == [30, 1440], (qp.cb_busy.currentData(), qp.cb_rem.currentData()))
    qp2 = dc.QuickPanel(w, rv, QPoint(0, 0))
    qp2.btn_time.setChecked(False)
    qp2.btn_time.setChecked(True)
    ok("빠른 창 — 사람이 [시간 추가] 를 누르면 그때는 '바쁨' · 기본 알림", qp2.cb_busy.currentData() is False
       and qp2.cb_rem.currentData() is None)
    fe = dc.EventEditor(w, rv)
    fe.ed_title.setText("큰 창에서 고침")
    w._write_event(fe.values())
    ok("큰 편집 창 — 제목만 고쳐도 제목만", calls[-1][3] == {"summary": "큰 창에서 고침"}, calls[-1][3])
    w._write_event(dict(rv, title="고친 제목", t0=time(16, 0), t1=time(17, 0)))
    ok("시각도 고치면 시작 · 끝도 함께", set(calls[-1][3]) == {"summary", "start", "end"}
       and calls[-1][3]["start"]["dateTime"].startswith("2026-12-09T16:00"), calls[-1][3])
    w._write_event(dict(rv, color_id=""))
    ok("색을 빼면 색 칸만(null 로 지운다)", calls[-1][3] == {"colorId": None}, calls[-1][3])
    w._write_event(dict(rv, reminders=None))
    ok("알림을 기본으로 바꾸면 알림 칸만 — 원래 사용자 지정 알림도 비운다(구글이 합치면 400 이었다)",
       calls[-1][3] == {"reminders": {"useDefault": True, "overrides": []}}, calls[-1][3])
    ok("새 일정은 기본 알림만", dc.build_body(dict(rv, reminders=None), new=True)["reminders"] == {"useDefault": True})
    n = len(calls)
    w._write_event(dict(rv))
    ok("아무것도 안 바꾸면 보내지 않는다", len(calls) == n)
    w._write_event({k: val for k, val in rv.items() if k != "base"} | {"title": "옛 방식"})
    ok("원래 값이 없으면(예전 창) 예전처럼 전부", {"summary", "start", "end", "reminders"} <= set(calls[-1][3]))
finally:
    gc.save_event, gc.delete_event = gc_save, gc_del


class _R:
    def __init__(self, code, j):
        self.status_code, self._j = code, j

    def json(self):
        return self._j


class _H:
    def patch(self, *a, **k):
        return _R(400, {"error": {"code": 400, "message": "Invalid start time."}})

    post = patch


class _A:
    def _headers(self):
        return {"Authorization": "Bearer x"}


_gh = gc._http
gc._http = lambda: _H()
try:
    gc.save_event(_A(), "me", {"summary": "x"}, event_id="e1")
    ok("저장 실패 글에 구글이 말한 까닭", False)
except gc.GoogleError as e:
    ok("저장 실패 글에 구글이 말한 까닭(HTTP 400 만으로는 알 수 없었다)",
       str(e) == "일정 저장 실패 (HTTP 400)\n구글: Invalid start time.", str(e))
finally:
    gc._http = _gh

src = (SRC / "desk_calendar.py").read_text(encoding="utf-8")
ok("Win+D 에도 남게 바탕화면 창을 주인으로", '"Progman"' in src and "-8, prog" in src)
ok("눌러도 맨 아래로(WM_WINDOWPOSCHANGING)", "_WM_WINDOWPOSCHANGING = 0x0046" in src
   and "wp.hwndInsertAfter = _HWND_BOTTOM" in src)
mw = (SRC / "main_window.py").read_text(encoding="utf-8")
ok("앱이 켜질 때 띄운다", "QTimer.singleShot(1500, self._desk_start)" in mw)
ok("위젯을 쓰면 PC 시작 시 실행을 켠다", "def _desk_autostart" in mw and "_set_startup(True)" in mw)
ok("캘린더 창 단추와 연결", "self._cal_win.desk_toggled.connect(self._desk_toggle)" in mw
   and "self._cal_win.set_desk_on(" in mw)
ok("트레이 메뉴에서 켜고 끈다", '"바탕화면 캘린더"' in mw and "self.act_desk.setCheckable(True)" in mw)
ok("본창이 새로 받으면 위젯도", "self._desk.reload()" in mw)
ok("위젯에서 고치면 본창도", "self._desk.changed.connect" in mw)
ok("끌 때 정리", "self._desk.shutdown()" in mw)
w.shutdown()

print("\n[8-1] 모니터 고정(v1.43)")
from PySide6.QtCore import QRect  # noqa: E402
av = QRect(1920, 0, 1600, 900)
r = dc.place_in(av, [100, 50, 800, 600])
ok("그 모니터 안 자리", (r.x(), r.y(), r.width(), r.height()) == (2020, 50, 800, 600))
r = dc.place_in(av, [1500, 800, 3000, 2000])
ok("넘치면 줄이고 안으로", av.contains(r), (r.x(), r.y(), r.width(), r.height()))
w2 = dc.DeskCalendar(FakeAuth(False))
sc0 = QApplication.screens()[0]
w2.prefs["screen"] = "없는 모니터"
ok("고른 모니터가 없으면 주 모니터", w2.target_screen() is QApplication.primaryScreen())
w2.move_to_screen(sc0.name())
q = dc.load_prefs()
ok("모니터를 고르면 이름 · 자리를 적는다", q["screen"] == sc0.name() and q["rel"] is not None)
w2.prefs["screen"] = "빠진 모니터"
w2._save_geom()
ok("고른 모니터가 빠져 있는 동안엔 고른 것을 덮어쓰지 않는다", dc.load_prefs()["screen"] == "빠진 모니터")
w2._screens_changed()
w2.prefs["screen"] = sc0.name()
w2._save_geom()
ok("모니터가 바뀌는 중엔 저장을 미룬다", dc.load_prefs()["screen"] == "빠진 모니터")
w2._screen_done()
w2.shutdown()
ds = dc.DeskSettings(w2)
ok("설정에 모니터 고르기", ds.cb_screen.count() == len(QApplication.screens())
   and "번 모니터" in ds.cb_screen.itemText(0))
ds.close()
from planner import calendar_window  # noqa: E402
_cw = (SRC / "calendar_window.py").read_text(encoding="utf-8")
ok("캘린더 창: [캘린더 위젯 사용] 이 [브라우저에서 열기] 왼쪽",
   _cw.index("top.addWidget(self.btn_desk)") < _cw.index("top.addWidget(self.btn_web)"))
ok("캘린더 창 신호", hasattr(calendar_window.CalendarWindow, "desk_toggled"))
ok("캘린더 창 안내 글은 한 줄로 남는 폭을 받는다(v1.45)", "self.lbl_hint.setWordWrap(False)" in _cw
   and "top.addWidget(self.lbl_hint, 1)" in _cw)

print("\n[9] 주간 요약 [오늘의 뉴스 보기]")
from planner import theme, startup_dialog  # noqa: E402
theme.set_theme("light")
opened = []
d = startup_dialog.StartupDialog("<p>b</p>", "b", [], date(2026, 12, 1), None,
                                 on_news=lambda owner: opened.append(owner))
btns = [b for b in d.findChildren(QPushButton) if b.isVisibleTo(d)]
texts = [b.text() for b in btns]
ok("단추가 있다", "오늘의 뉴스 보기" in texts, texts)
row = d.btn_news.parentWidget().layout() if d.btn_news.parentWidget() else None
lay = d.layout().itemAt(d.layout().count() - 1).layout()
order = [lay.itemAt(i).widget().text() for i in range(lay.count())
         if lay.itemAt(i).widget() is not None and isinstance(lay.itemAt(i).widget(), QPushButton)]
ok("[확인] 바로 왼쪽", order[-2:] == ["오늘의 뉴스 보기", "확인"], order)
d.btn_news.click()
ok("누르면 이 창 위에 뉴스", opened == [d])
d2 = startup_dialog.StartupDialog("<p>b</p>", "b", [], date(2026, 12, 1), None)
ok("뉴스를 못 여는 PC 에선 감춘다", not d2.btn_news.isVisibleTo(d2))
ok("모달 위에서는 뉴스 창도 모달", "Qt.ApplicationModal if over is not None else Qt.NonModal" in mw)
ok("대시보드 [오늘의 뉴스] 를 감춘 PC 는 단추도 없다", "self.btn_news.isHidden()" in mw)

print("\n[10] 브리핑 — 오늘 일정 · 오늘 할일 강조")
from planner.main_window import MainWindow  # noqa: E402
sec = {"icon": "📅", "title": "오늘 일정", "color": "blue", "focus": True,
       "items": [{"lead": "09:00", "text": "<회의>"}], "empty": "없음"}
h = MainWindow._brief_focus_html(None, sec, theme.strong("blue"), theme.strong_bg("blue"), 1)
ok("큰 제목 20px", "font-size:20px" in h)
ok("큰 줄 16px", "font-size:16px" in h)
ok("색 바탕 상자 · 테두리", "<table" in h and theme.strong_bg("blue") in h and "border:2px solid" in h)
ok("시각 딱지는 채운 색", theme.fill("blue") in h)
ok("글자 이스케이프", "&lt;회의&gt;" in h)
ok("오늘 일정 · 오늘 할일만 focus", mw.count('"focus": True') == 2
   and '"title": "오늘 일정", "color": "blue", "focus": True' in mw
   and '"title": "오늘 할일", "color": "green", "focus": True' in mw)

print("\n" + ("모두 통과" if not FAIL else f"실패 {len(FAIL)}건: {FAIL}"))
sys = _sys
sys.exit(1 if FAIL else 0)
