"""v1.64.2 — 전체 점검 2차 고침이 다시 생기지 않게.

  M5  PC 가 잠든 사이 놓친 알람 — 깨어나면 '놓친 알람' 으로 한 번에
  M6  할일 · 알람 파일이 깨지면 조용히 비워짐 — 따로 남기고 백업에서 되살린 뒤 알린다
  M7  구글 할일이 100개 넘거나 목록을 못 읽으면 조용히 빠짐 — 끝까지 받고, 못 읽은 목록은 예전 것을 남긴다
  M8  공용 탭 저장 중 끊기면 빈 탭 — 먼저 쓰고 남는 칸만 지운다
  M9  인증번호 감시가 시트 읽기 한도를 많이 씀 — 평소엔 8초, 한 PC 에선 한 프로그램만
"""
import pathlib as _pl
_ROOT = _pl.Path(__file__).resolve().parents[2]
import sys as _sys
_sys.path.insert(0, str(_ROOT / "python"))
import os as _os
_os.chdir(_ROOT / "python")

import json
import os
import tempfile
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace

os.environ["APPDATA"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from planner import google_client, models, otp, sheets  # noqa: E402
from planner.main_window import MainWindow  # noqa: E402
from planner.models import PcAlarm, TodoItem, load_list  # noqa: E402

FAIL = []


def ok(name, cond, extra=""):
    print(("  OK  " if cond else "  ** FAIL ** ") + name + (("  " + str(extra)) if extra else ""))
    if not cond:
        FAIL.append(name)


class Resp:
    def __init__(self, code, j=None):
        self.status_code, self._j, self.headers = code, j or {}, {}
        self.text = json.dumps(self._j)

    def json(self):
        return self._j


# ---------------------------------------------------------------- M5
print("[M5] 잠든 사이 놓친 알람")
now = datetime.now().replace(second=0, microsecond=0)
t10 = (now - timedelta(minutes=10)).time()
fired = []


def stub():
    st = SimpleNamespace(
        todos=[TodoItem(title="전화", run_date=(now - timedelta(minutes=20)).date(),
                        run_time=(now - timedelta(minutes=20)).time(), alarm=True)],
        alarms=[PcAlarm(title="점심", run_time=t10, weekdays="1234567", enabled=True)],
        gtasks=[], task_alarms=SimpleNamespace(find=lambda _i: None),
        cal_events=[google_client.CalEvent(start=now - timedelta(minutes=5), has_time=True,
                                           summary="고객 미팅", uid="C1")],
        _fired_cal_alarms=set(), CATCHUP_HOURS=MainWindow.CATCHUP_HOURS,
        fire_alarm=lambda t, m: fired.append((t, m)), refresh_todo=lambda: None, refresh_alarm=lambda: None)
    st._fire_once = lambda k: MainWindow._fire_once(st, k)
    st._catch_up_alarms = lambda a, b: MainWindow._catch_up_alarms(st, a, b)
    return st


st = stub()
st._alarm_checked_at = now - timedelta(minutes=30)          # 30분 동안 시계가 멈췄다(절전)
MainWindow.check_alarms(st)
ok("깨어나면 놓친 알람을 한 번에 띄운다", len(fired) == 1 and "놓친 알람 3건" in fired[0][0], fired)
ok("무엇을 놓쳤는지 적어 준다",
   fired and all(w in fired[0][1] for w in ("[할일] 전화", "[알람] 점심", "[구글] 고객 미팅")))
n = len(fired)
MainWindow.check_alarms(st)
ok("다시 띄우지 않는다", len(fired) == n)
fired.clear()
st = stub()
st._alarm_checked_at = now - timedelta(minutes=8)
MainWindow.check_alarms(st)
ok("하나면 그 알람 그대로(제목에 '놓친 알람 시각')", len(fired) == 1 and fired[0][0].startswith("⏰ 놓친 알람")
   and "고객 미팅" in fired[0][0], fired)
fired.clear()
st = stub()
st._alarm_checked_at = now - timedelta(hours=20)            # 밤새 절전 — 너무 오래됐다
MainWindow.check_alarms(st)
ok("너무 오래 멈췄으면(12시간 넘게) 띄우지 않는다", not any("놓친" in t for t, _m in fired), fired)
fired.clear()
st = stub()
st._alarm_checked_at = now - timedelta(minutes=1)            # 1분 간격 — 정상
MainWindow.check_alarms(st)
ok("정상이면 놓친 알람 없음", not any("놓친" in t for t, _m in fired), fired)

# ---------------------------------------------------------------- M6
print("[M6] 깨진 할일 · 알람 파일")
d = _pl.Path(tempfile.mkdtemp())
(d / "backup").mkdir()
f = d / "todos.json"
f.write_text('[{"title": "반쯤 쓰다 만', encoding="utf-8")
old_b = d / "backup" / "20261201_090000_todos.json"
old_b.write_text(json.dumps([TodoItem(title="옛 할일").to_json()]), encoding="utf-8")
new_b = d / "backup" / "20261210_090000_todos.json"
new_b.write_text(json.dumps([TodoItem(title="어제 할일").to_json()]), encoding="utf-8")
os.utime(new_b, (1_765_000_000, 1_765_000_000))
(d / "backup" / "20261211_090000_todos.json").write_text("{깨짐", encoding="utf-8")
models.BROKEN.clear()
got = load_list(f, TodoItem)
ok("가장 최근의 멀쩡한 백업으로 되살린다", [t.title for t in got] == ["어제 할일"], [t.title for t in got])
ok("깨진 파일은 따로 남긴다", any(p.name.startswith("todos.json.broken-") for p in d.iterdir()))
ok("되살린 파일을 다시 써 둔다", json.loads(f.read_text(encoding="utf-8"))[0]["title"] == "어제 할일")
ok("시각은 백업 때 것(동기화가 다른 PC 의 더 새 것을 덮지 않게)", int(f.stat().st_mtime) == 1_765_000_000)
ok("화면이 알릴 기록", models.BROKEN == [("todos.json", "20261210_090000")], models.BROKEN)
g = d / "pcalarms.json"
g.write_text("", encoding="utf-8")
models.BROKEN.clear()
ok("백업이 없으면 빈 목록", load_list(g, PcAlarm) == [])
ok("그래도 알린다", models.BROKEN == [("pcalarms.json", "")])
msrc = (_ROOT / "python/planner/main_window.py").read_text(encoding="utf-8")
ok("메인 창이 깨진 파일을 알린다", "def _tell_broken" in msrc and msrc.count("self._tell_broken") >= 2)

# ---------------------------------------------------------------- M7
print("[M7] 구글 할일 — 끝까지 · 못 읽은 목록은 예전 것")


class TaskHttp:
    def get(self, url, headers=None, params=None, timeout=None):
        if url == google_client.config.TASKLISTS_URL:
            return Resp(200, {"items": [{"id": "L1", "title": "내 할일"}, {"id": "L2", "title": "업무"}]})
        if "L2" in url:
            return Resp(503)
        if not (params or {}).get("pageToken"):
            return Resp(200, {"items": [{"id": f"a{i}", "title": f"할일 {i}"} for i in range(100)],
                              "nextPageToken": "N"})
        return Resp(200, {"items": [{"id": "a100", "title": "101번째 할일"}]})


_real = google_client._http
google_client._http = lambda: TaskHttp()
try:
    google_client.fetch_tasks(SimpleNamespace(valid_token=lambda: "t"))
    ok("못 읽은 목록이 있으면 알린다", False)
except google_client.PartialResult as p:
    ok("100개를 넘어도 끝까지 받는다", len(p.data) == 101 and p.data[-1].title == "101번째 할일", len(p.data))
    ok("못 읽은 목록을 알려 준다", p.failed == ["L2"] and "1개" in p.message, (p.failed, p.message))
    part = p
google_client._http = _real
keep = google_client.GoogleTask(id="b1", list_id="L2", title="업무 할일")
gone = google_client.GoogleTask(id="z", list_id="L1", title="지운 할일")
errs = []
mw = SimpleNamespace(gtasks=[keep, gone], _data_epoch=0, _report_fetch_error=errs.append,
                     _prune_pending_ops=lambda *a: None, refresh_todo=lambda: None)
MainWindow._on_tasks_done(mw, ("partial", part.data, part.failed), part.message, 0)
ids = {t.id for t in mw.gtasks}
ok("못 읽은 목록의 할일은 예전 것을 그대로", "b1" in ids)
ok("읽은 목록은 새것으로(지운 것은 빠진다)", "z" not in ids and "a100" in ids)
ok("안내를 띄운다", errs == [part.message])

# ---------------------------------------------------------------- M8
print("[M8] 공용 탭 — 먼저 쓰고 남는 칸만 지운다")
calls = []


class WHttp:
    fail_put = False

    def put(self, url, headers=None, params=None, json=None, timeout=None):
        calls.append(("PUT", url, json))
        return Resp(503 if self.fail_put else 200)

    def post(self, url, headers=None, json=None, timeout=None, params=None):
        calls.append(("POST", url, json))
        return Resp(200)


w = WHttp()
_rs = sheets._http
sheets._http = lambda: w
A = SimpleNamespace(_headers=lambda: {"Authorization": "Bearer t"}, valid_token=lambda: "t")
_hdr = sheets._headers
sheets._headers = lambda auth: {"Authorization": "Bearer t"}
sheets._overwrite(A, "SID", "수당율", [["a", "b"], ["c", "d"]], "D", 10000)
ok("쓰기 → 지우기 순서", [c[0] for c in calls] == ["PUT", "POST"], [c[0] for c in calls])
ok("먼저 다 지우지 않는다", not any(c[1].endswith(":clear") for c in calls))
ok("새 표 아래 · 오른쪽만 지운다", calls[1][2]["ranges"] == ["'수당율'!A3:D10000", "'수당율'!C1:D2"], calls[1][2])
calls.clear()
w.fail_put = True
try:
    sheets._overwrite(A, "SID", "수당율", [["a"]], "D", 10000)
    ok("쓰기 실패를 알린다", False)
except Exception:
    ok("쓰기가 실패하면 아무것도 안 지운다(옛 표가 그대로)", [c[0] for c in calls] == ["PUT"], calls)
sheets._http, sheets._headers = _rs, _hdr
ssrc = (_ROOT / "python/planner/sheets.py").read_text(encoding="utf-8")
ok("수당율 · 업무자료 · 월 마감 탭이 모두 _overwrite", ssrc.count("_overwrite(auth, sheet_id, tab, values") == 3
   and '":clear"' not in ssrc[ssrc.index("def write_rates("):ssrc.index("KB_TAB =")])

# ---------------------------------------------------------------- M9
print("[M9] 인증번호 — 평소엔 8초 · 한 PC 에선 한 프로그램만")
W = otp.Watcher()
ok("평소(브라우저 아님) — 느리게", otp.fast_now(W, now=1000.0, browser=False) is False)
ok("브라우저가 앞에 — 빠르게", otp.fast_now(W, now=1000.0, browser=True) is True)
W.last_hit = 900.0
ok("방금 번호가 왔다 — 3분은 빠르게", otp.fast_now(W, now=1000.0, browser=False) is True)
ok("3분 지나면 다시 느리게", otp.fast_now(W, now=900.0 + otp.FAST_AFTER_SEC + 1, browser=False) is False)
lead = otp._lead_file()
lead.write_text(json.dumps({"pid": 4242, "app": "kbsearch", "at": 5000.0}), encoding="utf-8")
ok("다른 프로그램이 맡아 보는 중이면 쉰다", otp.take_turn(now=5010.0, pid=1) is False)
ok("그 프로그램이 오래 안 보이면 넘겨받는다", otp.take_turn(now=5000.0 + otp.LEAD_SEC + 1, pid=1) is True)
lead.write_text(json.dumps({"pid": 4242, "app": "planner", "at": 6000.0}), encoding="utf-8")
ok("같은 프로그램을 다시 켰으면 바로 넘겨받는다", otp.take_turn(now=6001.0, pid=1) is True)
ok("맡은 쪽은 계속 본다", otp.take_turn(now=6002.0, pid=1) is True)
mm = msrc[msrc.index("    def _poll_otp(self):"):msrc.index("    def _on_otp(")]
ok("메인 창이 속도 · 차례를 본다", "otp.fast_now(" in mm and "otp.BUSY_EVERY" in mm and "otp.take_turn()" in mm)
lead.unlink()

print()
print("결과:", "통과" if not FAIL else f"실패 {len(FAIL)}건 — " + ", ".join(FAIL))
__import__("sys").exit(1 if FAIL else 0)
