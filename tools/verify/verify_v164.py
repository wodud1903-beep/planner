"""v1.64.1 — 전체 점검 1차 고침이 다시 생기지 않게.

  H1  일정이 많으면 이번 주 일정이 잘림 — 캘린더 일정을 다음 쪽까지 끝까지 받는다
  M1  캘린더 창에서 일정을 고치면 길이가 줄어듦 — 원래 길이를 지키고, 메모는 보내지 않는다
  M2  알람이 울리면 알람·할일 파일을 다시 써 다른 PC 변경을 덮음 — 울려도 파일을 안 쓴다(같은 분 한 번)
  M3  팔로업 캘린더 등록이 실패하면 영영 안 생김 — 올라간 것만 '처리함' 으로 굳힌다
  M4  만기 재계약 목록에서 '재계약 · 안 함' 으로 정리한 고객이 안 빠짐
"""
import pathlib as _pl
_ROOT = _pl.Path(__file__).resolve().parents[2]
import sys as _sys
_sys.path.insert(0, str(_ROOT / "python"))
import os as _os
_os.chdir(_ROOT / "python")

import os
import tempfile
import time as _time
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace

os.environ["APPDATA"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from planner import calendar_window, followup, google_client, renewals, sheets  # noqa: E402
from planner.main_window import MainWindow  # noqa: E402
from planner.models import AppSettings, PcAlarm, TodoItem  # noqa: E402

FAIL = []


def ok(name, cond, extra=""):
    print(("  OK  " if cond else "  ** FAIL ** ") + name + (("  " + str(extra)) if extra else ""))
    if not cond:
        FAIL.append(name)


class Resp:
    def __init__(self, code, j):
        self.status_code, self._j = code, j
        self.headers = {}

    def json(self):
        return self._j


# ---------------------------------------------------------------- H1
print("[H1] 캘린더 일정을 다음 쪽까지 받는다")
calls = []


class FakeHttp:
    def get(self, url, headers=None, params=None, timeout=None):
        calls.append((url, dict(params or {})))
        if "calendarList" in url:
            return Resp(200, {"items": [{"id": "primary", "primary": True}]})
        tok = (params or {}).get("pageToken")
        if not tok:                                   # 첫 쪽: 오래된 일정들 + 다음 쪽 표
            items = [{"id": f"old{i}", "summary": f"지난 일 {i}",
                      "start": {"date": "2026-10-01"}, "end": {"date": "2026-10-02"}} for i in range(3)]
            return Resp(200, {"items": items, "nextPageToken": "P2"})
        items = [{"id": "near", "summary": "이번 주 회의",
                  "start": {"dateTime": "2026-12-15T10:00:00+09:00"},
                  "end": {"dateTime": "2026-12-15T13:00:00+09:00"}},
                 {"id": "trip", "summary": "휴가", "start": {"date": "2026-12-16"}, "end": {"date": "2026-12-19"}}]
        return Resp(200, {"items": items})


google_client._BRANCH["id"] = ""
_real_http = google_client._http
google_client._http = lambda: FakeHttp()
auth = SimpleNamespace(valid_token=lambda: "t")
evs = google_client.fetch_calendar_events(auth, 61, 14)
names = [e.summary for e in evs]
ok("둘째 쪽의 앞날 일정도 받는다", "이번 주 회의" in names and "휴가" in names, names)
ok("첫 쪽도 그대로", sum(1 for n in names if n.startswith("지난 일")) == 3)
ev_calls = [p for u, p in calls if "calendarList" not in u]
ok("둘째 쪽은 pageToken 으로 묻는다", any(p.get("pageToken") == "P2" for p in ev_calls))
ok("다음 쪽 표를 달라고 한다(fields)", all("nextPageToken" in p.get("fields", "") for p in ev_calls))
meet = next(e for e in evs if e.summary == "이번 주 회의")
trip = next(e for e in evs if e.summary == "휴가")
ok("끝 시각을 받는다(시간 일정)", meet.end is not None and (meet.end - meet.start) == timedelta(hours=3),
   (meet.start, meet.end))
ok("끝을 받는다(종일 3일)", trip.end is not None and (trip.end.date() - trip.start.date()).days == 3)

# ---------------------------------------------------------------- M1
print("[M1] 고칠 때 길이를 지킨다 · 메모는 보내지 않는다")
ks = calendar_window.keep_span
ok("3시간 회의 → 날·시각을 바꿔도 3시간",
   ks(meet, date(2026, 12, 17), False, time(14, 0)) == (time(17, 0), date(2026, 12, 17)))
ok("밤 11시 시작 3시간 → 다음 날 새벽 2시까지",
   ks(meet, date(2026, 12, 17), False, time(23, 0)) == (time(2, 0), date(2026, 12, 18)))
ok("3일 휴가 → 옮겨도 3일", ks(trip, date(2026, 12, 20), True) == (None, date(2026, 12, 22)))
one = google_client.CalEvent(start=datetime(2026, 12, 1), has_time=False, summary="하루",
                             end=datetime(2026, 12, 2))
ok("하루짜리 종일은 그대로 하루", ks(one, date(2026, 12, 5), True) == (None, None))
ok("종일 → 시간 일정으로 바꾸면 기본 길이", ks(trip, date(2026, 12, 20), False, time(9, 0)) == (None, None))
ok("끝을 모르면 예전처럼", ks(google_client.CalEvent(start=datetime(2026, 1, 1, 9), has_time=True,
                                                    summary="x"), date(2026, 1, 2), False, time(9, 0))
   == (None, None))
b = google_client._event_body("휴가", date(2026, 12, 20), None, None, True, None, date(2026, 12, 22))
ok("종일 여러 날 본문 — 끝은 마지막 날 다음 날", b["end"] == {"date": "2026-12-23"}, b)
ok("메모(description)를 안 주면 보내지 않는다", "description" not in b)
b2 = google_client._event_body("회의", date(2026, 12, 17), time(23, 0), time(2, 0), False, None,
                                date(2026, 12, 18))
ok("자정을 넘는 시간 일정", b2["end"]["dateTime"].startswith("2026-12-18T02:00"), b2)

sent = {}


class PatchHttp:
    def patch(self, url, headers=None, json=None, timeout=None, params=None):
        sent["body"] = json
        return Resp(200, {"id": "e1", "start": json["start"], "end": json["end"], "description": "원래 메모"})


google_client._http = lambda: PatchHttp()
auth2 = SimpleNamespace(_headers=lambda: {"Authorization": "Bearer t"})
r = google_client.update_event(auth2, "primary", "e1", "새 제목", date(2026, 12, 17),
                               start_time=time(14, 0), end_time=time(17, 0), all_day=False)
ok("update_event 가 메모를 덮지 않는다", "description" not in sent["body"], sent["body"])
ok("돌려준 일정에 원래 메모 · 끝", r.description == "원래 메모" and r.end is not None)
src = (_ROOT / "python/planner/calendar_window.py").read_text(encoding="utf-8")
ok("캘린더 창 고치기가 keep_span 을 쓴다", "keep_span(ev, vals[\"day\"]" in src)
google_client._http = _real_http

# ---------------------------------------------------------------- M2
print("[M2] 알람이 울려도 알람 · 할일 파일을 다시 쓰지 않는다")
d = tempfile.mkdtemp()
todo_file, alarm_file = _pl.Path(d, "todos.json"), _pl.Path(d, "pcalarms.json")
for f in (todo_file, alarm_file):
    f.write_text("[]", encoding="utf-8")
mt0 = (todo_file.stat().st_mtime_ns, alarm_file.stat().st_mtime_ns)
if datetime.now().second >= 50:                      # 분이 바뀌는 순간을 피한다(검사가 흔들리지 않게)
    _time.sleep(61 - datetime.now().second)
now = datetime.now()
fired = []
st = SimpleNamespace(
    todos=[TodoItem(title="전화", run_date=now.date(), run_time=time(now.hour, now.minute), alarm=True)],
    alarms=[PcAlarm(title="점심", run_time=time(now.hour, now.minute), weekdays="1234567", enabled=True)],
    gtasks=[], task_alarms=SimpleNamespace(find=lambda _i: None, save=lambda: fired.append("SAVE")),
    cal_events=[], _fired_cal_alarms=set(), todo_file=todo_file, alarm_file=alarm_file,
    fire_alarm=lambda t, m: fired.append(t), refresh_todo=lambda: None, refresh_alarm=lambda: None)
st._fire_once = lambda k: MainWindow._fire_once(st, k)
MainWindow.check_alarms(st)
ok("할일 · PC 알람이 울린다", "[할일] 전화" in fired and "[알람] 점심" in fired, fired)
ok("파일은 그대로(동기화가 '최신' 으로 보지 않는다)",
   (todo_file.stat().st_mtime_ns, alarm_file.stat().st_mtime_ns) == mt0)
n = len(fired)
MainWindow.check_alarms(st)
ok("같은 분엔 두 번 안 울린다", len(fired) == n)
# 동기화로 목록을 다시 읽으면 객체가 새로 생긴다(last_alarm 이 없다) — 그래도 같은 분엔 한 번
st.todos = [TodoItem(title="전화", run_date=now.date(), run_time=time(now.hour, now.minute), alarm=True)]
st.alarms = [PcAlarm(title="점심", run_time=time(now.hour, now.minute), weekdays="1234567", enabled=True)]
if datetime.now().minute == now.minute:
    MainWindow.check_alarms(st)
    ok("다시 읽은 목록이어도 같은 분엔 한 번", len(fired) == n, fired)
msrc = (_ROOT / "python/planner/main_window.py").read_text(encoding="utf-8")
body = msrc[msrc.index("    def check_alarms(self):"):msrc.index("    def _on_tick(self):")]
ok("check_alarms 가 파일을 저장하지 않는다",
   "save_list(" not in body and "task_alarms.save()" not in body)

# ---------------------------------------------------------------- M3
print("[M3] 팔로업 — 캘린더에 올라간 것만 '처리함'")
today = date.today()
start = followup.add_months(today + timedelta(days=5), -1)
ev = google_client.CalEvent(start=datetime(start.year, start.month, start.day, 10), has_time=True,
                            summary="김가나 출고", uid="U1", cal_id="primary", event_id="E1")
tracker = followup.FollowupTracker(_pl.Path(d, "followups.json"))
toasts, emitted = [], []
fail = {"on": True}


def fake_insert(*_a, **_k):
    if fail["on"]:
        raise RuntimeError("HTTP 503")
    return None


google_client.insert_event = fake_insert
ms = SimpleNamespace(_pulled_once=True, settings=AppSettings(), todos=[], followup_tracker=tracker,
                     gauth=SimpleNamespace(is_connected=lambda: True), cal_events=[ev],
                     _rename_old_followups=lambda: None, _drop_duplicate_followups=lambda: None,
                     _own_events=lambda: [ev], _touch_sync=lambda: None, _reminder_minutes=lambda: None,
                     sig_toast=SimpleNamespace(emit=lambda *a: toasts.append(a)),
                     sig_follow_done=SimpleNamespace(emit=lambda *a: emitted.append(a)))


def run_once():
    emitted.clear()
    MainWindow._run_followups(ms)
    for _ in range(200):
        if emitted:
            break
        _time.sleep(0.01)
    if emitted:
        MainWindow._on_follow_done(ms, *emitted[0])


MainWindow._run_followups(ms)
ok("올리는 동안은 '처리함' 이 아니다", "U1" not in tracker.done)
MainWindow._run_followups(ms)                        # 아직 올리는 중 — 겹쳐 올리지 않는다
for _ in range(200):
    if len(emitted) >= 1:
        break
    _time.sleep(0.01)
_time.sleep(0.05)
ok("올리는 중엔 다시 올리지 않는다", len(emitted) == 1, emitted)
MainWindow._on_follow_done(ms, *emitted[0])
ok("실패하면 '처리함' 으로 적지 않는다", "U1" not in tracker.done)
ok("실패를 알린다", any("올리지 못했습니다" in t[1] for t in toasts), toasts)
fail["on"] = False
run_once()
ok("다음 새로고침 때 다시 올리고, 올라가면 '처리함'", "U1" in tracker.done)
ok("올렸다고 알린다", any("올렸습니다" in t[1] for t in toasts))
saved = followup.FollowupTracker(_pl.Path(d, "followups.json"))
ok("파일에도 남는다", "U1" in saved.done)

# ---------------------------------------------------------------- M4
print("[M4] 만기 재계약 — 정리한 고객은 대시보드에서 빠진다")
cr = sheets.CustomerRow(row=5)
cr.values.update({"customer": "홍길동", "status": "출고", "terms": "48개월",
                  "deliver_date": (today - timedelta(days=48 * 30)).isoformat()})
exp = sheets.expiry_date(cr)
mw = SimpleNamespace(settings=SimpleNamespace(expiry_months=3), sheet_rows=[cr], _renewals={})
got = MainWindow._expiring_customers(mw, today)
if exp is None or not got:
    ok("(만기일 계산 준비)", False, (exp, got))
else:
    ok("정리 전에는 나온다", len(got) == 1)
    renewals.set_status(mw._renewals, cr, exp, "재계약")
    ok("'재계약' 으로 정리하면 빠진다", MainWindow._expiring_customers(mw, today) == [])
    renewals.set_status(mw._renewals, cr, exp, "상담중")
    ok("'상담중' 이면 그대로 나온다", len(MainWindow._expiring_customers(mw, today)) == 1)
    renewals.set_status(mw._renewals, cr, exp, "안 함")
    ok("'안 함' 도 빠진다", MainWindow._expiring_customers(mw, today) == [])

print()
print("결과:", "통과" if not FAIL else f"실패 {len(FAIL)}건 — " + ", ".join(FAIL))
sys_exit = __import__("sys").exit
sys_exit(1 if FAIL else 0)
