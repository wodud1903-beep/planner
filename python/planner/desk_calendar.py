"""바탕화면 캘린더(v1.42) — 바탕화면에 늘 붙어 있는 월 달력 위젯.

지점장 요청: "PC 바탕화면에 캘린더 위젯을 만들고 싶어 … 최대한 유사하게" (보내 준 달력 위젯 그림 셋)
- 테마 색은 고를 수 있다(설정 — 테마 · 강조색 · 바탕 불투명도 · 글자 크기).
- 구글 계정의 **모든 캘린더**와 **할일**을 함께 보여 준다(설정에서 캘린더별로 끄고 켤 수 있다).
- 다른 프로그램을 켜면 그 뒤로 숨는다 — 언제나 맨 아래(바탕화면 바로 위)에만 있다.
  (윈도: 창 순서가 바뀔 때마다 맨 아래로 되돌리고, 바탕화면 창을 주인으로 삼아 Win+D 에도 남는다)

화면
  ┌ 2026년 12월  ︿ ﹀ [오늘]                         🔍 ⚙ « ⊕ ┐
  │ 일 월 화 수 목 금 토                          │ 12월 30일 수  ＋ │
  │ 칸마다 날짜 · 일정 막대(여러 날은 이어서) · +N   │ 이벤트 없음       │
  └───────────────────────────────────────────────┴───────────────────┘
- 빈 칸 두 번 누르기 · ⊕ · 옆 목록 ＋ → 빠른 추가(제목 · 날짜 · 시간 · 반복 · 참석자 · 위치 ·
  알림 · 캘린더 · 색 · 한가함 · 공개 범위) — ⤢ 로 큰 편집 창.
- 일정 누르기 → 같은 창에서 고치기 · 지우기. 할일 누르기 → 완료 · 고치기 · 지우기.
- 휠: 달 넘기기. 머리줄을 끌면 옮기고, 오른쪽 아래 모서리로 크기를 바꾼다(잠그면 고정).

PC 마다 자리 · 크기가 다르므로 설정은 계정 폴더가 아니라 앱 폴더(desk_calendar.json)에 둔다.
"""

from __future__ import annotations

import json
import math
import sys
import threading
import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Optional

from PySide6.QtCore import QDate, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTime, QTimer, Signal
from PySide6.QtGui import (
    QColor, QCursor, QFont, QFontMetrics, QIcon, QPainter, QPainterPath, QPen, QPixmap,
)
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCalendarWidget, QCheckBox, QComboBox, QDialog,
    QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMenu, QMessageBox, QPlainTextEdit,
    QPushButton, QScrollArea, QSlider, QSpinBox, QTimeEdit, QToolButton,
    QVBoxLayout, QWidget, QWidgetAction,
)

from . import config, desk_palette as dp, google_client, holiday

STORE = "desk_calendar.json"
WEEK_KO = ("월", "화", "수", "목", "금", "토", "일")       # date.weekday() 순서
REFRESH_MS = 5 * 60 * 1000                                  # 5분마다 새로 받는다
FONT_SCALE = (0.9, 1.0, 1.15)

DEFAULTS = {
    "on": False,             # 사용함 — 캘린더 창 [캘린더 위젯 사용] · 트레이에서 켜고 끈다(v1.43 — 처음엔 꺼 둔다)
    "picked": False,         # 사람이 직접 켜거나 끈 적이 있다(v1.42 는 묻지 않고 켰다 — 그 PC 들은 꺼진 채로 시작)
    "geom": None,            # [x, y, w, h] — 옛 판(v1.42)의 화면 전체 좌표
    "screen": "",            # 고정할 모니터 이름(QScreen.name) — 비면 주 모니터
    "rel": None,             # [x, y, w, h] — 그 모니터 작업 영역 왼쪽 위에서 잰 자리
    "side": True,            # 옆 일정 목록 펼침
    "theme": "gray",
    "accent": "violet",
    "alpha": 100,            # 바탕 불투명도(%) — 글자는 그대로 또렷하다
    "font": 1,               # 0 작게 · 1 보통 · 2 크게
    "hidden": [],            # 안 보이게 한 캘린더 id
    "tasks": True,           # 할일 보이기
    "week_start": 0,         # 0 일요일 · 1 월요일
    "locked": False,         # 자리 · 크기 잠금
    "agenda_days": 7,        # 옆 목록에 보일 날 수
}


# ---------------------------------------------------------------------------
# 설정 읽기 · 쓰기
# ---------------------------------------------------------------------------
def load_prefs() -> dict:
    p = dict(DEFAULTS)
    try:
        raw = json.loads((config.base_dir() / STORE).read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            for k, v in raw.items():
                if k in DEFAULTS:
                    p[k] = v
    except Exception:
        pass
    p["theme"] = p["theme"] if p["theme"] in dp.THEMES else "gray"
    p["accent"] = p["accent"] if p["accent"] in dp.ACCENTS else "violet"
    try:
        p["alpha"] = max(30, min(100, int(p["alpha"])))
        p["font"] = max(0, min(2, int(p["font"])))
        p["week_start"] = 1 if int(p["week_start"]) == 1 else 0
        p["agenda_days"] = max(3, min(14, int(p["agenda_days"])))
    except Exception:
        for k in ("alpha", "font", "week_start", "agenda_days"):
            p[k] = DEFAULTS[k]
    if not isinstance(p.get("hidden"), list):
        p["hidden"] = []
    if not p.get("picked"):
        p["on"] = False                       # 직접 고른 적 없으면 꺼 둔다(v1.43)
    p["on"], p["picked"] = bool(p["on"]), bool(p["picked"])
    p["screen"] = str(p.get("screen") or "")
    r = p.get("rel")
    if not (isinstance(r, list) and len(r) == 4 and all(isinstance(v, int) for v in r)):
        p["rel"] = None
    g = p.get("geom")
    if not (isinstance(g, list) and len(g) == 4 and all(isinstance(v, int) for v in g)):
        p["geom"] = None
    return p


def save_prefs(p: dict) -> None:
    try:
        config.atomic_write(config.base_dir() / STORE,
                            json.dumps({k: p.get(k, DEFAULTS[k]) for k in DEFAULTS},
                                       ensure_ascii=False, indent=1))
    except OSError:
        pass


# ---------------------------------------------------------------------------
# 달력에 놓을 것 — 일정 · 할일을 한 모양으로
# ---------------------------------------------------------------------------
@dataclass
class DeskItem:
    kind: str                      # "event" · "task"
    title: str
    d0: date                       # 첫날
    d1: date                       # 끝날(그날 포함)
    all_day: bool = True
    t: Optional[time] = None       # 시각 있는 일정의 시작 시각
    color: str = dp.FALLBACK_EVENT
    ev: Optional[dict] = None
    task: object = None

    @property
    def span(self) -> int:
        return (self.d1 - self.d0).days + 1

    def label(self) -> str:
        if self.kind == "task":
            return "☐ " + self.title
        if self.t is not None:
            return f"{self.t.hour}:{self.t.minute:02d} {self.title}"
        return self.title


def make_items(events: list, tasks: list, cal_colors: dict, hidden=(),
               show_tasks: bool = True) -> list[DeskItem]:
    out: list[DeskItem] = []
    hid = set(hidden or ())
    for ev in events or []:
        if ev.get("cal_id") in hid:
            continue
        s, e = ev["start"], ev["end"]
        d0 = s.date()
        if ev.get("all_day"):
            d1 = (e - timedelta(days=1)).date()          # 종일 끝은 다음 날 0시
        else:
            d1 = (e - timedelta(microseconds=1)).date() if e > s else d0
        d1 = max(d0, d1)
        out.append(DeskItem("event", ev.get("summary") or "(제목 없음)", d0, d1,
                            bool(ev.get("all_day")),
                            None if ev.get("all_day") else s.time(),
                            dp.event_color(ev, cal_colors), ev=ev))
    if show_tasks:
        for tk in tasks or []:
            if getattr(tk, "has_due", False) and getattr(tk, "due", None):
                out.append(DeskItem("task", tk.title, tk.due, tk.due, True, None,
                                    dp.TASK_COLOR, task=tk))
    return out


def _sort_key(it: DeskItem, ws: date):
    c0 = max(it.d0, ws)
    return ((c0 - ws).days, -it.span, 0 if it.all_day else 1,
            1 if it.kind == "task" else 0, it.t or time(0), it.title)


def week_layout(items: list[DeskItem], ws: date) -> list[tuple[int, int, int, DeskItem]]:
    """한 주(ws ~ ws+6)에 놓을 막대 — [(줄, 시작 칸, 끝 칸, 항목)].

    여러 날 일정은 한 막대로 이어 그리고, 겹치지 않게 빈 줄을 위에서부터 찾아 넣는다.
    순서: 먼저 시작 · 긴 것 · 종일 · 일정(할일은 뒤) · 이른 시각.
    """
    we = ws + timedelta(days=6)
    segs = [it for it in items if it.d0 <= we and it.d1 >= ws]
    segs.sort(key=lambda it: _sort_key(it, ws))
    rows: list[set] = []
    out = []
    for it in segs:
        c0 = (max(it.d0, ws) - ws).days
        c1 = (min(it.d1, we) - ws).days
        cols = set(range(c0, c1 + 1))
        for r, used in enumerate(rows):
            if not used & cols:
                used |= cols
                break
        else:
            rows.append(set(cols))
            r = len(rows) - 1
        out.append((r, c0, c1, it))
    return out


def grid_start(year: int, month: int, week_start: int = 0) -> date:
    """그 달 달력의 첫 칸 날짜(week_start 0 = 일요일부터)."""
    first = date(year, month, 1)
    # date.weekday(): 월 0 … 일 6
    back = (first.weekday() + 1) % 7 if week_start == 0 else first.weekday()
    return first - timedelta(days=back)


def weeks_in(year: int, month: int, week_start: int = 0) -> int:
    gs = grid_start(year, month, week_start)
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    last = nxt - timedelta(days=1)
    return ((last - gs).days // 7) + 1


def day_title(d: date) -> str:
    """'12월 30일 수' — 해가 다르면 '2027년 1월 1일 금'."""
    head = f"{d.month}월 {d.day}일 {WEEK_KO[d.weekday()]}"
    return head if d.year == date.today().year else f"{d.year}년 {head}"


def long_day(d: date) -> str:
    return f"{d.month}월 {d.day}일 {WEEK_KO[d.weekday()]}요일"


# ---------------------------------------------------------------------------
# 반복 · 알림 · 본문
# ---------------------------------------------------------------------------
_BYDAY = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")


def repeat_choices(d: date) -> list[tuple[str, str]]:
    """[(보이는 글, RRULE)] — 첫 줄은 반복 안 함."""
    return [
        ("반복 안 함", ""),
        ("매일", "RRULE:FREQ=DAILY"),
        (f"매주 {WEEK_KO[d.weekday()]}요일", f"RRULE:FREQ=WEEKLY;BYDAY={_BYDAY[d.weekday()]}"),
        (f"매월 {d.day}일", f"RRULE:FREQ=MONTHLY;BYMONTHDAY={d.day}"),
        (f"매년 {d.month}월 {d.day}일", "RRULE:FREQ=YEARLY"),
        ("주중 매일(월~금)", "RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR"),
    ]


def repeat_text(rules: list) -> str:
    """이미 있는 반복 규칙을 한 줄 글로(모르는 꼴은 '반복')."""
    r = next((x for x in rules or [] if x.startswith("RRULE:")), "")
    if not r:
        return ""
    if "FREQ=DAILY" in r:
        return "매일"
    if "BYDAY=MO,TU,WE,TH,FR" in r:
        return "주중 매일"
    if "FREQ=WEEKLY" in r:
        return "매주"
    if "FREQ=MONTHLY" in r:
        return "매월"
    if "FREQ=YEARLY" in r:
        return "매년"
    return "반복"


UNITS = (("분 전", 1), ("시간 전", 60), ("일 전", 1440), ("주 전", 10080))
MAX_REMIND = 40320                         # 구글이 받는 가장 긴 알림(4주)


def reminder_minutes(n: int, unit_min: int, all_day: bool, at: time | None = None) -> int:
    """알림 한 줄 → 구글 '몇 분 전'.

    종일 일정은 그날 0시가 기준이라 'N일 전 HH:MM' 은 N일 × 1440 − (HH×60+MM).
    """
    n = max(0, int(n))
    m = n * unit_min
    if all_day and unit_min >= 1440 and at is not None:
        m -= at.hour * 60 + at.minute
    return max(0, min(MAX_REMIND, m))


def reminder_parts(minutes: int, all_day: bool) -> tuple[int, int, time | None]:
    """구글 '몇 분 전' → (숫자, 단위 분, 종일이면 시각) — 편집 창에 되돌려 놓을 때."""
    m = max(0, int(minutes))
    if all_day and m % 1440:
        days = math.ceil(m / 1440)
        t = days * 1440 - m
        if days % 7 == 0 and days >= 7:
            return days // 7, 10080, time(t // 60, t % 60)
        return days, 1440, time(t // 60, t % 60)
    for _label, u in reversed(UNITS):
        if m and m % u == 0:
            return m // u, u, (time(0, 0) if all_day and u >= 1440 else None)
    return m, 1, None


def remind_text(minutes: int, all_day: bool) -> str:
    n, u, at = reminder_parts(minutes, all_day)
    if minutes == 0:
        return "그날 0시" if all_day else "시작할 때"
    word = next(lbl for lbl, v in UNITS if v == u)
    if at is not None:
        return f"{n}{word} {at.hour}:{at.minute:02d}"
    return f"{n}{word}"


# 빠른 추가의 알림 고르기 — (보이는 글, 분 목록 또는 None=기본 알림)
def quick_reminders(all_day: bool) -> list[tuple[str, Optional[list]]]:
    if all_day:
        return [("기본 알림", None), ("알림 없음", []), ("전날 오전 9:00", [900]),
                ("전날 오후 6:00", [360]), ("2일 전 오전 9:00", [2340]),
                ("1주 전 오전 9:00", [9540])]
    return [("기본 알림", None), ("알림 없음", []), ("시작할 때", [0]), ("10분 전", [10]),
            ("30분 전", [30]), ("1시간 전", [60]), ("하루 전", [1440])]


def quick_end_day(v: dict, d0: date, all_day: bool, t0: time | None, t1: time | None) -> date:
    """빠른 창에서 저장할 끝 날짜(v1.81).

    빠른 창에는 끝 날짜 칸이 없다. 예전엔 시각이 있으면 늘 '시작한 날(또는 다음 날)' 로 적어서, 12/30 10:00 ~
    1/2 18:00 일정을 열어 저장만 해도 당일 일정으로 잘렸다. 여러 날 일정은 걸친 날 수를 그대로 지킨다.
    """
    span = max(0, ((v.get("d1") or v["d0"]) - v["d0"]).days)
    if all_day or t0 is None or t1 is None:
        return d0 + timedelta(days=span)
    was0, was1 = v.get("t0"), v.get("t1")
    if (t0, t1) == (was0, was1):
        return d0 + timedelta(days=span)              # 시각을 안 건드렸다 — 길이도 그대로
    overnight = span == 1 and was0 is not None and was1 is not None and was1 <= was0
    if span and not overnight:
        return d0 + timedelta(days=span)
    return d0 if t1 > t0 else d0 + timedelta(days=1)  # 자정을 넘기는 일정


def day_ko(d: date) -> str:
    return f"{d.month}/{d.day}({WEEK_KO[d.weekday()]})"


def build_body(v: dict, new: bool = True) -> dict:
    """편집 값 → 구글 일정 본문.

    v: title · description · location · d0 · d1 · all_day · t0 · t1 · rrule · color_id ·
       transparent · visibility · attendees(이메일 목록) · reminders(None=기본 알림 · 분 목록)
    새 일정(new)일 때만 반복을 싣는다 — 반복 일정의 한 날짜를 고칠 때 반복을 보내면 구글이 거절한다.
    """
    body: dict = {
        "summary": (v.get("title") or "").strip() or "(제목 없음)",
        "description": v.get("description") or "",
        "location": v.get("location") or "",
    }
    d0: date = v["d0"]
    d1: date = max(v.get("d1") or d0, d0)
    if v.get("all_day", True) or v.get("t0") is None:
        body["start"] = {"date": d0.isoformat(), "dateTime": None, "timeZone": None}
        body["end"] = {"date": (d1 + timedelta(days=1)).isoformat(), "dateTime": None, "timeZone": None}
    else:
        tz = datetime.now().astimezone().tzinfo
        t0: time = v["t0"]
        t1: time = v.get("t1") or (datetime.combine(d0, t0) + timedelta(hours=1)).time()
        s = datetime.combine(d0, t0).replace(tzinfo=tz)
        e = datetime.combine(d1, t1).replace(tzinfo=tz)
        if e <= s:
            e = s + timedelta(hours=1)
        # 시간대 이름(v1.81) — 시각 있는 반복 일정은 이것이 없으면 구글이 거절한다
        tzn = google_client.tz_name()
        body["start"] = {"dateTime": s.isoformat(), "timeZone": tzn, "date": None}
        body["end"] = {"dateTime": e.isoformat(), "timeZone": tzn, "date": None}
    if new:
        for k in ("start", "end"):              # 새로 넣을 때는 빈 칸을 보내지 않는다
            body[k] = {a: b for a, b in body[k].items() if b is not None}
        if v.get("rrule"):
            body["recurrence"] = [v["rrule"]]
    body["colorId"] = v.get("color_id") or None
    body["transparency"] = "transparent" if v.get("transparent") else "opaque"
    body["visibility"] = v.get("visibility") or "default"
    att = [a.strip() for a in (v.get("attendees") or []) if a and "@" in a]
    if att or not new:
        body["attendees"] = [{"email": a} for a in att]
    rem = v.get("reminders")
    if rem is None:
        # 고칠 때(PATCH)는 구글이 원래 일정과 '합친다' — 원래 사용자 지정 알림이 남아 '기본 알림과 함께는 안 된다'
        # 로 HTTP 400 이 났다(v1.57). 고칠 때는 사용자 지정 알림을 비운다고 함께 보낸다.
        body["reminders"] = {"useDefault": True} if new else {"useDefault": True, "overrides": []}
    else:
        mins = sorted({max(0, min(MAX_REMIND, int(m))) for m in rem})[:5]
        body["reminders"] = {"useDefault": False,
                             "overrides": [{"method": "popup", "minutes": m} for m in mins]}
    if new:
        body = {k: v2 for k, v2 in body.items() if v2 is not None}
    return body


# 고칠 때 비교하는 칸(v1.57) — 편집 창이 여는 순간 값(base)과 견줘 바뀐 칸만 구글에 보낸다.
BASE_KEYS = ("title", "description", "location", "d0", "d1", "all_day", "t0", "t1", "color_id",
             "transparent", "visibility", "attendees", "reminders")


def patch_body(v: dict) -> dict:
    """고치기 — 바뀐 칸만 담은 본문(v1.57).

    전에는 일정 전체(색 · 공개 · 알림 · 참석자 · 시작/끝 …)를 매번 다시 보냈다. 제목만 고쳐도 그중 한 칸을
    구글이 받아 주지 않으면(다른 앱이 만든 일정 · 특수 일정 등) '일정 저장 실패 (HTTP 400)' 로 통째로 거절됐다.
    편집 창이 열 때의 값(base)이 없으면 예전처럼 전부 보낸다.
    """
    full = build_body(v, new=False)
    base_v = v.get("base")
    if not isinstance(base_v, dict):
        return full
    base = build_body(dict(base_v), new=False)
    return {k: val for k, val in full.items() if base.get(k) != val}


def split_emails(text: str) -> list[str]:
    parts = [p.strip() for p in (text or "").replace(";", ",").replace(" ", ",").split(",")]
    return [p for p in parts if p and "@" in p]


# ---------------------------------------------------------------------------
# 그림 단추(아이콘) — 글꼴에 기대지 않고 선으로 그린다
# ---------------------------------------------------------------------------
def make_icon(kind: str, color: str, size: int = 18) -> QIcon:
    pm = QPixmap(size * 2, size * 2)
    pm.setDevicePixelRatio(2.0)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    pen = QPen(QColor(color), max(1.4, size / 11))
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    s = float(size)

    def line(*pts):
        path = QPainterPath(QPointF(pts[0][0] * s, pts[0][1] * s))
        for x, y in pts[1:]:
            path.lineTo(QPointF(x * s, y * s))
        p.drawPath(path)

    if kind == "up":
        line((.25, .62), (.5, .37), (.75, .62))
    elif kind == "down":
        line((.25, .38), (.5, .63), (.75, .38))
    elif kind == "search":
        p.drawEllipse(QRectF(.18 * s, .18 * s, .46 * s, .46 * s))
        line((.58, .58), (.82, .82))
    elif kind == "gear":
        c = QPointF(.5 * s, .5 * s)
        p.drawEllipse(c, .12 * s, .12 * s)
        p.drawEllipse(c, .27 * s, .27 * s)
        for k in range(8):
            a = k * math.pi / 4
            line((.5 + .27 * math.cos(a), .5 + .27 * math.sin(a)),
                 (.5 + .38 * math.cos(a), .5 + .38 * math.sin(a)))
    elif kind == "dleft":
        line((.48, .3), (.3, .5), (.48, .7))
        line((.72, .3), (.54, .5), (.72, .7))
    elif kind == "dright":
        line((.28, .3), (.46, .5), (.28, .7))
        line((.52, .3), (.7, .5), (.52, .7))
    elif kind == "plus":
        line((.5, .22), (.5, .78))
        line((.22, .5), (.78, .5))
    elif kind == "close":
        line((.27, .27), (.73, .73))
        line((.73, .27), (.27, .73))
    elif kind == "expand":
        line((.58, .2), (.8, .2), (.8, .42))
        line((.8, .2), (.56, .44))
        line((.42, .8), (.2, .8), (.2, .58))
        line((.2, .8), (.44, .56))
    elif kind == "trash":
        line((.2, .3), (.8, .3))
        line((.4, .3), (.42, .18), (.58, .18), (.6, .3))
        line((.28, .3), (.32, .82), (.68, .82), (.72, .3))
    elif kind == "clock":
        p.drawEllipse(QRectF(.15 * s, .15 * s, .7 * s, .7 * s))
        line((.5, .3), (.5, .5), (.65, .6))
    elif kind == "people":
        p.drawEllipse(QRectF(.2 * s, .2 * s, .24 * s, .24 * s))
        p.drawArc(QRectF(.1 * s, .5 * s, .44 * s, .4 * s), 0, 180 * 16)
        p.drawEllipse(QRectF(.56 * s, .26 * s, .2 * s, .2 * s))
        p.drawArc(QRectF(.5 * s, .54 * s, .36 * s, .32 * s), 0, 180 * 16)
    elif kind == "pin":
        path = QPainterPath(QPointF(.5 * s, .86 * s))
        path.cubicTo(QPointF(.1 * s, .45 * s), QPointF(.25 * s, .12 * s), QPointF(.5 * s, .12 * s))
        path.cubicTo(QPointF(.75 * s, .12 * s), QPointF(.9 * s, .45 * s), QPointF(.5 * s, .86 * s))
        p.drawPath(path)
        p.drawEllipse(QPointF(.5 * s, .42 * s), .1 * s, .1 * s)
    elif kind == "cal":
        p.drawRoundedRect(QRectF(.18 * s, .22 * s, .64 * s, .6 * s), 2, 2)
        line((.18, .4), (.82, .4))
    elif kind == "bell":
        path = QPainterPath(QPointF(.22 * s, .7 * s))
        path.lineTo(QPointF(.3 * s, .58 * s))
        path.lineTo(QPointF(.3 * s, .42 * s))
        path.cubicTo(QPointF(.3 * s, .18 * s), QPointF(.7 * s, .18 * s), QPointF(.7 * s, .42 * s))
        path.lineTo(QPointF(.7 * s, .58 * s))
        path.lineTo(QPointF(.78 * s, .7 * s))
        path.closeSubpath()
        p.drawPath(path)
        line((.44, .8), (.56, .8))
    elif kind == "bag":
        p.drawRoundedRect(QRectF(.16 * s, .34 * s, .68 * s, .46 * s), 2, 2)
        line((.38, .34), (.38, .24), (.62, .24), (.62, .34))
    elif kind == "lock":
        p.drawRoundedRect(QRectF(.24 * s, .44 * s, .52 * s, .4 * s), 2, 2)
        p.drawArc(QRectF(.33 * s, .18 * s, .34 * s, .4 * s), 0, 180 * 16)
        line((.33, .38), (.33, .44))
        line((.67, .38), (.67, .44))
    elif kind == "note":
        for y in (.3, .5, .7):
            line((.2, y), (.8 if y < .7 else .6, y))
    elif kind == "refresh":
        p.drawArc(QRectF(.2 * s, .2 * s, .6 * s, .6 * s), 40 * 16, 280 * 16)
        line((.72, .18), (.74, .34), (.58, .36))
    elif kind == "check":
        line((.22, .52), (.42, .72), (.8, .3))
    p.end()
    return QIcon(pm)


def _arrow_file(color: str) -> str:
    """고르기 칸(QComboBox)의 ˅ 그림 — 스타일시트는 그림 파일만 받아서 한 번 그려 둔다."""
    path = config.base_dir() / f"desk_arrow_{color.lstrip('#')}.png"
    if not path.exists():
        try:
            make_icon("down", color, 12).pixmap(24, 24).save(str(path))
        except Exception:
            return ""
    return str(path).replace("\\", "/")


def place_in(avail, rel) -> QRect:
    """모니터 작업 영역(avail) 안의 자리 — 넘치면 줄이고 안으로 밀어 넣는다."""
    x, y, w, h = rel
    w = max(520, min(int(w), avail.width()))
    h = max(380, min(int(h), avail.height()))
    x = max(0, min(int(x), avail.width() - w))
    y = max(0, min(int(y), avail.height() - h))
    return QRect(avail.x() + x, avail.y() + y, w, h)


def screen_label(sc, k: int) -> str:
    """'1번 모니터 · 1920×1080 (주 모니터)'."""
    g = sc.geometry()
    main = " (주 모니터)" if sc is QApplication.primaryScreen() else ""
    return f"{k + 1}번 모니터 · {g.width()}×{g.height()}{main}"


def _qc(hex_color: str, alpha: int = 255) -> QColor:
    c = QColor(hex_color)
    c.setAlpha(alpha)
    return c


# ---------------------------------------------------------------------------
# 월 달력 칸
# ---------------------------------------------------------------------------
class MonthGrid(QWidget):
    """칸 · 막대를 직접 그리는 달력(여러 날 일정을 한 막대로 이어 그리려고 표 대신 그린다)."""

    dayClicked = Signal(object)                 # date
    dayDoubleClicked = Signal(object, QPoint)   # date, 화면 좌표
    itemClicked = Signal(object, QPoint)        # DeskItem, 화면 좌표
    monthStep = Signal(int)                     # 휠 — -1 앞 달 · +1 다음 달

    def __init__(self, owner: "DeskCalendar"):
        super().__init__(owner)
        self.owner = owner
        self.year, self.month = date.today().year, date.today().month
        self.items: list[DeskItem] = []
        self.selected = date.today()
        self._hits: list[tuple[QRectF, DeskItem]] = []
        self._more: list[tuple[QRectF, date]] = []
        self._hover: Optional[date] = None
        self.setMouseTracking(True)
        self.setMinimumSize(420, 300)

    # ---- 자리 계산 ----
    def _metrics(self):
        sc = FONT_SCALE[self.owner.prefs["font"]]
        head = round(30 * sc)
        weeks = weeks_in(self.year, self.month, self.owner.prefs["week_start"])
        w, h = self.width() - 1, self.height() - 1
        cw = w / 7.0
        ch = (h - head) / weeks
        return sc, head, weeks, cw, ch

    def date_at(self, pos) -> Optional[date]:
        sc, head, weeks, cw, ch = self._metrics()
        if pos.y() < head:
            return None
        col = min(6, max(0, int(pos.x() // cw)))
        row = min(weeks - 1, max(0, int((pos.y() - head) // ch)))
        gs = grid_start(self.year, self.month, self.owner.prefs["week_start"])
        return gs + timedelta(days=row * 7 + col)

    def item_at(self, pos) -> Optional[DeskItem]:
        for r, it in self._hits:
            if r.contains(QPointF(pos)):
                return it
        return None

    # ---- 그리기 ----
    def paintEvent(self, _e):                     # noqa: N802
        th = self.owner.colors()
        alpha = round(self.owner.prefs["alpha"] * 2.55)
        acc = dp.accent(self.owner.prefs["accent"])
        sc, head, weeks, cw, ch = self._metrics()
        ws = self.owner.prefs["week_start"]
        gs = grid_start(self.year, self.month, ws)
        today = date.today()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        base = QFont(self.font())
        f_head = QFont(base)
        f_head.setPointSizeF(10.5 * sc)
        f_head.setBold(True)
        f_num = QFont(base)
        f_num.setPointSizeF(11 * sc)
        f_num.setBold(True)
        f_bar = QFont(base)
        f_bar.setPointSizeF(9.5 * sc)
        fm_bar = QFontMetrics(f_bar)
        grid_pen = QPen(_qc(th["grid"], alpha), 1)

        # 요일 줄
        p.fillRect(QRectF(0, 0, self.width(), head), _qc(th["cell"], alpha))
        p.setFont(f_head)
        for col in range(7):
            wd = (col + (6 if ws == 0 else 0)) % 7          # date.weekday() 값
            colr = th["sun"] if wd == 6 else th["sat"] if wd == 5 else th["text"]
            p.setPen(QColor(colr))
            p.drawText(QRectF(col * cw, 0, cw, head), Qt.AlignCenter, WEEK_KO[wd])

        self._hits, self._more = [], []
        num_h = 28 * sc
        bar_h = round(fm_bar.height() + 8 * sc)
        gap = 3
        for row in range(weeks):
            y = head + row * ch
            wstart = gs + timedelta(days=row * 7)
            for col in range(7):
                d = wstart + timedelta(days=col)
                x = col * cw
                cell = QRectF(x, y, cw, ch)
                other = d.month != self.month
                bg = th["cell_other"] if other else th["cell"]
                if d == today:
                    bg = th["cell_today"]
                p.fillRect(cell, _qc(bg, alpha))
                if self._hover == d and d != today:
                    p.fillRect(cell, _qc(th["hover"], min(alpha, 120)))
                # 날짜 숫자
                wd = d.weekday()
                red = wd == 6 or holiday.is_holiday(d)
                ncol = th["sun"] if red else th["sat"] if wd == 5 else th["text"]
                p.setFont(f_num)
                nr = QRectF(x, y + 4 * sc, cw, num_h - 6 * sc)
                if d == today:
                    r = (num_h - 6 * sc) / 2 + 1
                    cpt = QPointF(x + cw / 2, nr.center().y())
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor(th["ring"]))
                    p.drawEllipse(cpt, r, r)
                    ncol = th["ring_text"]
                p.setPen(QColor(ncol))
                p.drawText(nr, Qt.AlignCenter, str(d.day))
            # 막대
            segs = week_layout(self.items, wstart)
            room = int((ch - num_h - 4) // (bar_h + gap))
            per_col: dict[int, int] = {}
            for r, c0, c1, it in segs:
                for c in range(c0, c1 + 1):
                    per_col[c] = max(per_col.get(c, 0), r + 1)
            need_more = any(n > room for n in per_col.values())
            show_rows = room - 1 if need_more and room > 0 else room
            hidden: dict[int, int] = {}
            p.setFont(f_bar)
            for r, c0, c1, it in segs:
                if r >= show_rows:
                    for c in range(c0, c1 + 1):
                        hidden[c] = hidden.get(c, 0) + 1
                    continue
                bx = c0 * cw + 2
                bw = (c1 - c0 + 1) * cw - 4
                by = y + num_h + r * (bar_h + gap)
                rect = QRectF(bx, by, bw, bar_h)
                if it.kind == "task":
                    p.setPen(QPen(QColor(it.color), 1.4))
                    p.setBrush(_qc(it.color, 60))
                    p.drawRoundedRect(rect.adjusted(.7, .7, -.7, -.7), 3, 3)
                    tcol = th["text"]
                else:
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor(it.color))
                    p.drawRoundedRect(rect, 3, 3)
                    tcol = dp.text_on(it.color)
                p.setPen(QColor(tcol))
                txt = fm_bar.elidedText(it.label(), Qt.ElideRight, int(bw - 10))
                align = Qt.AlignCenter if (it.all_day and it.kind == "event") else (
                    Qt.AlignVCenter | Qt.AlignLeft)
                p.drawText(rect.adjusted(5, 0, -5, 0), align, txt)
                self._hits.append((rect, it))
            if hidden:
                p.setPen(QColor(th["sub"]))
                for c, n in hidden.items():
                    by = y + num_h + max(0, show_rows) * (bar_h + gap)
                    rect = QRectF(c * cw + 2, by, cw - 4, bar_h)
                    p.drawText(rect, Qt.AlignCenter, f"+{n}개")
                    self._more.append((rect, wstart + timedelta(days=c)))

        # 칸 선
        p.setPen(grid_pen)
        for row in range(weeks + 1):
            yy = head + row * ch
            p.drawLine(QPointF(0, yy), QPointF(self.width(), yy))
        for col in range(1, 7):
            p.drawLine(QPointF(col * cw, head), QPointF(col * cw, self.height()))
        # 고른 날 · 오늘 테두리
        for d, colr, wdt in ((today, th["ring"], 1.6), (self.selected, acc, 2.0)):
            off = (d - gs).days
            if 0 <= off < weeks * 7 and not (d == today and self.selected == today and colr != acc):
                r_, c_ = divmod(off, 7)
                p.setPen(QPen(QColor(colr), wdt))
                p.setBrush(Qt.NoBrush)
                p.drawRect(QRectF(c_ * cw + 1, head + r_ * ch + 1, cw - 2, ch - 2))
        p.end()

    # ---- 마우스 ----
    def mousePressEvent(self, e):                 # noqa: N802
        if e.button() != Qt.LeftButton:
            return
        it = self.item_at(e.position())
        if it is not None:
            self.itemClicked.emit(it, e.globalPosition().toPoint())
            return
        for r, d in self._more:
            if r.contains(e.position()):
                self.selected = d
                self.dayClicked.emit(d)
                self.update()
                return
        d = self.date_at(e.position())
        if d is not None:
            self.selected = d
            self.dayClicked.emit(d)
            self.update()

    def mouseDoubleClickEvent(self, e):           # noqa: N802
        if e.button() != Qt.LeftButton or self.item_at(e.position()) is not None:
            return
        d = self.date_at(e.position())
        if d is not None:
            self.dayDoubleClicked.emit(d, e.globalPosition().toPoint())

    def mouseMoveEvent(self, e):                  # noqa: N802
        d = self.date_at(e.position())
        it = self.item_at(e.position())
        self.setCursor(Qt.PointingHandCursor if it is not None else Qt.ArrowCursor)
        if it is not None:
            self.setToolTip(self.owner.tip_for(it))
        else:
            self.setToolTip(holiday.holiday_name(d) if d else "")
        if d != self._hover:
            self._hover = d
            self.update()

    def leaveEvent(self, _e):                     # noqa: N802
        self._hover = None
        self.update()

    def wheelEvent(self, e):                      # noqa: N802
        dy = e.angleDelta().y()
        if dy:
            self.monthStep.emit(-1 if dy > 0 else 1)


# ---------------------------------------------------------------------------
# 옆 목록 — 고른 날부터 며칠
# ---------------------------------------------------------------------------
class _Row(QFrame):
    clicked = Signal()

    def mousePressEvent(self, e):                 # noqa: N802
        if e.button() == Qt.LeftButton:
            self.clicked.emit()


class AgendaPanel(QScrollArea):
    addClicked = Signal(object, QPoint)           # date, 화면 좌표
    itemClicked = Signal(object, QPoint)

    def __init__(self, owner: "DeskCalendar"):
        super().__init__(owner)
        self.owner = owner
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.body = QWidget()
        self.body.setObjectName("deskAgenda")
        self.lay = QVBoxLayout(self.body)
        self.lay.setContentsMargins(14, 6, 10, 10)
        self.lay.setSpacing(0)
        self.setWidget(self.body)
        self.viewport().setAutoFillBackground(False)
        self.body.setAutoFillBackground(False)
        self.title_text = ""                       # 검색 결과일 때 맨 위 제목

    def _clear(self):
        while self.lay.count():
            it = self.lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()                 # deleteLater 는 다음 차례에 지워져 그사이 옛 줄이 겹쳐 보인다
                w.setParent(None)
                w.deleteLater()

    def show_days(self, start: date, n: int, items: list[DeskItem]):
        self.title_text = ""
        self._clear()
        for k in range(n):
            d = start + timedelta(days=k)
            todays = [it for it in items if it.d0 <= d <= it.d1]
            todays.sort(key=lambda it: (it.kind == "task", not it.all_day, it.t or time(0), it.title))
            self._day_block(d, todays, plus=True)
        self.lay.addStretch(1)

    def show_results(self, query: str, items: list[DeskItem], note: str = ""):
        self._clear()
        th = self.owner.colors()
        sc = FONT_SCALE[self.owner.prefs["font"]]
        head = QHBoxLayout()
        lbl = QLabel(f"‘{query}’ 찾은 일정 {len(items)}건")
        lbl.setStyleSheet(f"color:{th['head']};font-weight:bold;font-size:{round(15 * sc)}px;")
        head.addWidget(lbl, 1)
        x = QToolButton()
        x.setIcon(make_icon("close", th["sub"], 16))
        x.setToolTip("검색 닫기")
        x.setAutoRaise(True)
        x.clicked.connect(self.owner.close_search)
        head.addWidget(x)
        box = QWidget()
        box.setLayout(head)
        self.lay.addWidget(box)
        if note:
            nl = QLabel(note)
            nl.setWordWrap(True)
            nl.setStyleSheet(f"color:{th['sub']};padding:4px 0;")
            self.lay.addWidget(nl)
        by_day: dict[date, list] = {}
        for it in items:
            by_day.setdefault(it.d0, []).append(it)
        for d in sorted(by_day):
            self._day_block(d, by_day[d], plus=False)
        if not items:
            nl = QLabel("찾은 일정이 없습니다")
            nl.setStyleSheet(f"color:{th['sub']};padding:10px 0;")
            self.lay.addWidget(nl)
        self.lay.addStretch(1)

    def _day_block(self, d: date, items: list[DeskItem], plus: bool):
        th = self.owner.colors()
        sc = FONT_SCALE[self.owner.prefs["font"]]
        top = QHBoxLayout()
        top.setContentsMargins(0, 14, 0, 6)
        lbl = QLabel(day_title(d))
        wd = d.weekday()
        colr = th["head"]
        if d == date.today():
            colr = dp.accent(self.owner.prefs["accent"])
        lbl.setStyleSheet(f"color:{colr};font-weight:bold;font-size:{round(15 * sc)}px;")
        top.addWidget(lbl, 1)
        if plus:
            b = QToolButton()
            b.setIcon(make_icon("plus", th["text"], 20))
            b.setIconSize(QSize(20, 20))
            b.setAutoRaise(True)
            b.setToolTip(f"{d.month}월 {d.day}일에 일정 추가")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, dd=d, bb=b: self.addClicked.emit(
                dd, bb.mapToGlobal(QPoint(0, bb.height()))))
            top.addWidget(b)
        w = QWidget()
        w.setLayout(top)
        self.lay.addWidget(w)
        _ = wd
        if not items:
            e = QLabel("이벤트 없음")
            e.setStyleSheet(f"color:{th['sub']};font-size:{round(13 * sc)}px;padding:6px 0 10px 0;")
            self.lay.addWidget(e)
            return
        for it in items:
            self.lay.addWidget(self._item_row(it, d))

    def _item_row(self, it: DeskItem, d: date) -> QWidget:
        th = self.owner.colors()
        sc = FONT_SCALE[self.owner.prefs["font"]]
        row = _Row()
        row.setCursor(Qt.PointingHandCursor)
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 3, 0, 3)
        h.setSpacing(10)
        bar = QFrame()
        bar.setFixedWidth(4)
        bar.setMinimumHeight(round(22 * sc))
        bar.setStyleSheet(f"background:{it.color};border-radius:2px;")
        h.addWidget(bar)
        v = QVBoxLayout()
        v.setSpacing(0)
        t = QLabel(("☐ " if it.kind == "task" else "") + it.title)
        t.setWordWrap(True)
        t.setStyleSheet(f"color:{th['text']};font-weight:bold;font-size:{round(14 * sc)}px;")
        v.addWidget(t)
        sub = []
        if it.kind == "event":
            if it.t is not None and it.d0 == d:
                ev = it.ev or {}
                e_ = ev.get("end")
                sub.append(f"{it.t.hour}:{it.t.minute:02d}"
                           + (f" ~ {e_.hour}:{e_.minute:02d}" if e_ and e_.date() == d else ""))
            elif it.span > 1:
                sub.append(f"{it.d0.month}/{it.d0.day} ~ {it.d1.month}/{it.d1.day}")
            if (it.ev or {}).get("location"):
                sub.append(it.ev["location"])
        else:
            sub.append("할일" + (f" · {it.task.list_name}" if getattr(it.task, "list_name", "") else ""))
        if sub:
            s = QLabel(" · ".join(sub))
            s.setStyleSheet(f"color:{th['sub']};font-size:{round(12 * sc)}px;")
            v.addWidget(s)
        h.addLayout(v, 1)
        row.setToolTip(self.owner.tip_for(it))
        row.clicked.connect(lambda: self.itemClicked.emit(it, QCursor.pos()))
        return row


# ---------------------------------------------------------------------------
# 날짜 고르기 단추 — '12월 25일 금요일 ˅'
# ---------------------------------------------------------------------------
class DateButton(QToolButton):
    changed = Signal(object)

    def __init__(self, d: date, big: bool = False, parent=None):
        super().__init__(parent)
        self._d = d
        self.setPopupMode(QToolButton.InstantPopup)
        self.setCursor(Qt.PointingHandCursor)
        self.setObjectName("deskDateBtn")
        self._menu = QMenu(self)
        self._cal = QCalendarWidget()
        self._cal.setGridVisible(False)
        self._cal.setVerticalHeaderFormat(QCalendarWidget.NoVerticalHeader)
        self._cal.clicked.connect(self._picked)
        act = QWidgetAction(self._menu)
        act.setDefaultWidget(self._cal)
        self._menu.addAction(act)
        self.setMenu(self._menu)
        if big:
            f = self.font()
            f.setPointSizeF(f.pointSizeF() * 1.25)
            self.setFont(f)
        self.set_date(d)

    def date(self) -> date:
        return self._d

    def set_date(self, d: date):
        self._d = d
        self.setText(f"{long_day(d)}  ˅" if d.year == date.today().year
                     else f"{d.year}년 {long_day(d)}  ˅")
        self._cal.setSelectedDate(QDate(d.year, d.month, d.day))

    def _picked(self, qd: QDate):
        self._menu.close()
        self.set_date(date(qd.year(), qd.month(), qd.day()))
        self.changed.emit(self._d)


def _color_combo(cals: list, colors: dict) -> QComboBox:
    cb = QComboBox()
    cb.setObjectName("deskColor")
    cb.addItem(_dot_icon(colors.get("_cal") or dp.FALLBACK_EVENT), "캘린더 색", "")
    for cid, (name, hexc) in dp.EVENT_COLORS.items():
        cb.addItem(_dot_icon(hexc), name, cid)
    return cb


def _dot_icon(hexc: str, size: int = 14) -> QIcon:
    pm = QPixmap(size * 2, size * 2)
    pm.setDevicePixelRatio(2.0)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(hexc or dp.FALLBACK_EVENT))
    p.drawEllipse(QRectF(1, 1, size - 2, size - 2))
    p.end()
    return QIcon(pm)


# ---------------------------------------------------------------------------
# 편집 창 공통 — 빠른 추가(작은 창) · 큰 편집 창이 같은 값을 주고받는다
# ---------------------------------------------------------------------------
class _EditorBase(QDialog):
    saved = Signal(dict)            # 편집 값(build_body 의 v + cal_id · kind · 원래 것)
    deleted = Signal(dict)          # {"ev"|"task", "all": 반복 전체}

    def __init__(self, owner: "DeskCalendar", v: dict, parent=None):
        super().__init__(parent)
        self.owner = owner
        self.v = dict(v)
        self.editing = bool(v.get("ev") or v.get("task"))
        self.recurring = bool((v.get("ev") or {}).get("recurring_id"))

    # ---- 캘린더 고르기 ----
    def _cal_combo(self) -> QComboBox:
        cb = QComboBox()
        cb.setObjectName("deskCal")
        for c in self.owner.writable_cals():
            cb.addItem(_dot_icon(c.get("color") or dp.FALLBACK_EVENT), c["name"], c["id"])
        want = self.v.get("cal_id") or self.owner.default_cal()
        i = cb.findData(want)
        if i < 0 and want:
            # 읽기만 되는 캘린더의 일정 — 고칠 수 없으니 그 캘린더를 보이게만 넣는다
            c = next((c for c in self.owner.cals if c["id"] == want), None)
            if c:
                cb.addItem(_dot_icon(c.get("color") or dp.FALLBACK_EVENT), c["name"] + " (읽기만)", want)
                i = cb.count() - 1
        cb.setCurrentIndex(max(0, i))
        if self.recurring:
            cb.setEnabled(False)
            cb.setToolTip("반복 일정은 캘린더를 옮길 수 없습니다")
        return cb

    def _repeat_combo(self, d: date) -> QComboBox:
        cb = QComboBox()
        cb.setObjectName("deskRepeat")
        if self.recurring or (self.editing and (self.v.get("ev") or {}).get("recurrence")):
            cb.addItem(repeat_text((self.v.get("ev") or {}).get("recurrence"))
                       or "반복 일정", "")
            cb.setEnabled(False)
            cb.setToolTip("반복 일정의 이 날짜만 바뀝니다 — 반복은 구글 캘린더에서 바꿔 주세요")
            return cb
        if self.editing:
            cb.addItem("반복 안 함", "")
            cb.setEnabled(False)
            cb.setToolTip("반복은 새 일정을 만들 때 정합니다")
            return cb
        for label, rule in repeat_choices(d):
            cb.addItem(label, rule)
        # 빠른 창에서 고른 반복을 큰 창이 그대로 받는다(v1.81 — 예전엔 '반복 안 함' 으로 돌아갔다)
        cb.setCurrentIndex(max(0, cb.findData(self.v.get("rrule") or "")))
        return cb

    def _refill_repeat(self, d: date):
        """날짜가 바뀌면 '매주 ○요일 · 매월 ○일' 을 그 날짜로(고른 줄은 그대로)."""
        if self.editing or not self.cb_repeat.isEnabled():
            return
        cur = self.cb_repeat.currentIndex()
        self.cb_repeat.clear()
        for label, rule in repeat_choices(d):
            self.cb_repeat.addItem(label, rule)
        self.cb_repeat.setCurrentIndex(cur)

    @staticmethod
    def _small_btn(text: str, icon: QIcon | None = None) -> QPushButton:
        b = QPushButton(text)
        b.setObjectName("deskChip")
        if icon is not None:
            b.setIcon(icon)
        b.setCursor(Qt.PointingHandCursor)
        return b

    def ask_delete(self):
        ev = self.v.get("ev")
        if ev and ev.get("recurring_id"):
            m = QMessageBox(self)
            m.setWindowTitle("일정 지우기")
            m.setText(f"‘{ev.get('summary')}’ — 반복 일정입니다.")
            one = m.addButton("이 날짜만", QMessageBox.AcceptRole)
            allb = m.addButton("반복 전체", QMessageBox.DestructiveRole)
            m.addButton("취소", QMessageBox.RejectRole)
            m.exec()
            if m.clickedButton() is one:
                self.deleted.emit({"ev": ev, "all": False})
            elif m.clickedButton() is allb:
                self.deleted.emit({"ev": ev, "all": True})
            else:
                return
            self.close()
            return
        what = ev.get("summary") if ev else getattr(self.v.get("task"), "title", "")
        if QMessageBox.question(self, "지우기", f"‘{what}’ 을(를) 지울까요?") != QMessageBox.Yes:
            return
        self.deleted.emit({"ev": ev, "task": self.v.get("task"), "all": False})
        self.close()


class QuickPanel(_EditorBase):
    """빠른 추가 · 고치기 — 그림 3 처럼 칸 옆에 뜨는 작은 창."""

    expand = Signal(dict)

    def __init__(self, owner, v: dict, at: QPoint):
        super().__init__(owner, v, None)
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setObjectName("deskQuick")
        th = owner.colors()
        self.setStyleSheet(owner.popup_css())
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 14)
        root.setSpacing(8)

        top = QHBoxLayout()
        self.kind_box = QButtonGroup(self)
        self.btn_ev = self._small_btn("일정")
        self.btn_tk = self._small_btn("할일")
        for k, b in enumerate((self.btn_ev, self.btn_tk)):
            b.setCheckable(True)
            b.setObjectName("deskSeg")
            self.kind_box.addButton(b, k)
            top.addWidget(b)
        is_task = v.get("kind") == "task"
        (self.btn_tk if is_task else self.btn_ev).setChecked(True)
        if self.editing:
            (self.btn_ev if is_task else self.btn_tk).setEnabled(False)
        self.kind_box.idClicked.connect(lambda _i: self._apply_kind())
        title = QLabel("고치기" if self.editing else "새 이벤트")
        title.setStyleSheet(f"font-weight:bold;font-size:16px;color:{th['text']};padding-left:8px;")
        top.addWidget(title, 1)
        self.btn_expand = QToolButton()
        self.btn_expand.setIcon(make_icon("expand", th["sub"], 18))
        self.btn_expand.setToolTip("큰 창으로 열기")
        self.btn_expand.setAutoRaise(True)
        self.btn_expand.clicked.connect(self._to_full)
        top.addWidget(self.btn_expand)
        x = QToolButton()
        x.setIcon(make_icon("close", th["sub"], 18))
        x.setAutoRaise(True)
        x.setToolTip("닫기 (Esc)")
        x.clicked.connect(self.close)
        top.addWidget(x)
        root.addLayout(top)

        self.ed_title = QLineEdit(v.get("title", ""))
        self.ed_title.setPlaceholderText("제목")
        self.ed_title.setObjectName("deskTitle")
        root.addWidget(self.ed_title)
        self.ed_desc = QLineEdit(v.get("description", ""))
        self.ed_desc.setPlaceholderText("설명")
        self.ed_desc.setObjectName("deskFlat")
        root.addWidget(self.ed_desc)

        g = QGridLayout()
        g.setHorizontalSpacing(10)
        g.setVerticalSpacing(8)
        ic = th["sub"]
        r = 0
        g.addWidget(self._ic("clock", ic), r, 0)
        self.btn_date = DateButton(v["d0"])
        self.btn_date.changed.connect(self._date_changed)
        drow = QHBoxLayout()
        drow.addWidget(self.btn_date)
        self.lbl_until = QLabel("")              # 여러 날 일정이면 '~ 1/2(토) 18:00'(v1.81)
        self.lbl_until.setObjectName("deskUntil")
        self.lbl_until.setStyleSheet(f"color:{th['text']};font-weight:bold;")
        self.lbl_until.setToolTip("여러 날 이어지는 일정입니다 — 끝나는 날은 오른쪽 위 ⤢ 큰 창에서 바꿉니다")
        drow.addWidget(self.lbl_until)
        drow.addStretch(1)
        g.addLayout(drow, r, 1)
        r += 1
        line = QHBoxLayout()
        self.btn_time = self._small_btn("  시간 추가", make_icon("plus", ic, 14))
        self.btn_time.setCheckable(True)
        self.btn_time.toggled.connect(self._time_toggled)
        self.t0 = QTimeEdit(QTime(9, 0))
        self.t1 = QTimeEdit(QTime(10, 0))
        for te in (self.t0, self.t1):
            te.setDisplayFormat("HH:mm")
        self.t0.timeChanged.connect(self._t0_changed)
        self.t1.timeChanged.connect(lambda _t: self._paint_until())
        self.lbl_tilde = QLabel("~")
        line.addWidget(self.btn_time)
        line.addWidget(self.t0)
        line.addWidget(self.lbl_tilde)
        line.addWidget(self.t1)
        self.cb_repeat = self._repeat_combo(v["d0"])
        line.addWidget(self.cb_repeat)
        line.addStretch(1)
        g.addLayout(line, r, 1)
        r += 1
        self.row_people = (self._ic("people", ic), QLineEdit(", ".join(v.get("attendees") or [])))
        self.row_people[1].setPlaceholderText("참석자 추가 (이메일)")
        self.row_people[1].setObjectName("deskFlat")
        g.addWidget(self.row_people[0], r, 0)
        g.addWidget(self.row_people[1], r, 1)
        r += 1
        self.row_place = (self._ic("pin", ic), QLineEdit(v.get("location", "")))
        self.row_place[1].setPlaceholderText("위치 추가")
        self.row_place[1].setObjectName("deskFlat")
        g.addWidget(self.row_place[0], r, 0)
        g.addWidget(self.row_place[1], r, 1)
        r += 1
        self.lbl_bell = self._ic("bell", ic)
        self.cb_rem = QComboBox()
        self.cb_rem.setObjectName("deskRem")
        g.addWidget(self.lbl_bell, r, 0)
        g.addWidget(self.cb_rem, r, 1)
        r += 1
        self.lbl_cal = self._ic("cal", ic)
        cl = QHBoxLayout()
        self.cb_cal = self._cal_combo()
        self.cb_color = _color_combo(owner.cals, {})
        i = self.cb_color.findData(v.get("color_id", ""))
        self.cb_color.setCurrentIndex(max(0, i))
        cl.addWidget(self.cb_cal, 1)
        cl.addWidget(self.cb_color)
        g.addWidget(self.lbl_cal, r, 0)
        g.addLayout(cl, r, 1)
        r += 1
        self.lbl_bag = self._ic("bag", ic)
        bl = QHBoxLayout()
        self.cb_busy = QComboBox()
        self.cb_busy.addItem("한가함", True)
        self.cb_busy.addItem("바쁨", False)
        self.cb_busy.setCurrentIndex(0 if v.get("transparent", v.get("all_day", True)) else 1)
        self.cb_vis = QComboBox()
        for label, key in (("기본값", "default"), ("공개", "public"), ("비공개", "private")):
            self.cb_vis.addItem(label, key)
        self.cb_vis.setCurrentIndex(max(0, self.cb_vis.findData(v.get("visibility", "default"))))
        self.cb_vis.setToolTip("기본값: 캘린더의 공유 설정을 따릅니다")
        bl.addWidget(self.cb_busy)
        bl.addWidget(self.cb_vis)
        bl.addStretch(1)
        g.addWidget(self.lbl_bag, r, 0)
        g.addLayout(bl, r, 1)
        root.addLayout(g)

        bottom = QHBoxLayout()
        if self.editing:
            dl = QToolButton()
            dl.setIcon(make_icon("trash", th["sun"], 18))
            dl.setToolTip("지우기")
            dl.setAutoRaise(True)
            dl.clicked.connect(self.ask_delete)
            bottom.addWidget(dl)
            if v.get("kind") == "task":
                done = self._small_btn("  완료", make_icon("check", th["text"], 14))
                done.clicked.connect(self._task_done)
                bottom.addWidget(done)
        bottom.addStretch(1)
        self.btn_ok = QPushButton("저장" if self.editing else "만들기")
        self.btn_ok.setObjectName("deskPrimary")
        self.btn_ok.setDefault(True)
        self.btn_ok.clicked.connect(self._ok)
        bottom.addWidget(self.btn_ok)
        root.addLayout(bottom)

        has_time = not v.get("all_day", True) and v.get("t0") is not None
        if has_time:
            self.t0.setTime(QTime(v["t0"].hour, v["t0"].minute))
            t1 = v.get("t1") or (datetime.combine(v["d0"], v["t0"]) + timedelta(hours=1)).time()
            self.t1.setTime(QTime(t1.hour, t1.minute))
        self._init = True
        self.btn_time.setChecked(has_time)
        self._time_toggled(has_time)
        self._init = False
        self._fill_rem(v.get("reminders", None))
        self._apply_kind()
        self.setFixedWidth(430)
        self.adjustSize()
        self._place(at)
        self.ed_title.setFocus()

    def _ic(self, kind: str, color: str) -> QLabel:
        lb = QLabel()
        lb.setPixmap(make_icon(kind, color, 18).pixmap(18, 18))
        lb.setFixedWidth(22)
        return lb

    def _place(self, at: QPoint):
        scr = QApplication.screenAt(at) or QApplication.primaryScreen()
        g = scr.availableGeometry()
        x = min(max(g.left() + 8, at.x() + 10), g.right() - self.width() - 8)
        y = min(max(g.top() + 8, at.y() - 40), g.bottom() - self.height() - 8)
        self.move(x, y)

    def _apply_kind(self):
        task = self.btn_tk.isChecked()
        for w in (self.btn_time, self.t0, self.t1, self.lbl_tilde, self.cb_repeat,
                  *self.row_people, *self.row_place, self.lbl_bell, self.cb_rem,
                  self.lbl_cal, self.cb_cal, self.cb_color, self.lbl_bag, self.cb_busy,
                  self.cb_vis, self.btn_expand):
            w.setVisible(not task)
        self._paint_until()
        if not task:
            # 보이기만 다시 맞춘다 — '바쁨' · 알림을 기본값으로 되돌리지 않게(v1.57 수정: 빠른 창을 열기만 해도
            # 시각 일정이 '바쁨' · '기본 알림' 으로 바뀌어 저장됐다). 기본값은 사람이 [시간 추가] 를 누를 때만.
            was, self._init = getattr(self, "_init", False), True
            self._time_toggled(self.btn_time.isChecked())
            self._init = was
        self.ed_desc.setPlaceholderText("메모" if task else "설명")
        self.adjustSize()

    def _time_toggled(self, on: bool):
        if self.btn_tk.isChecked():
            return
        for w in (self.t0, self.lbl_tilde, self.t1):
            w.setVisible(on)
        self.btn_time.setText("  종일로" if on else "  시간 추가")
        if not getattr(self, "_init", False):
            self.cb_busy.setCurrentIndex(1 if on else 0)     # 시각 일정은 보통 '바쁨'
            self._fill_rem(None)                              # 종일 ↔ 시각은 알림 꼴이 달라 기본으로
        else:
            self._fill_rem(self._rem_value())
        self._paint_until()
        self.adjustSize()

    def _t0_changed(self, t: QTime):
        # 시작을 옮기면 길이를 지키며 끝도 따라 옮긴다(구글 캘린더처럼). 여러 날 일정은 끝 시각이 다른 날의
        # 것이라 시작보다 일러도 그대로 둔다(v1.81).
        if self.t1.time() <= t and (self.v.get("d1") or self.v["d0"]) == self.v["d0"]:
            self.t1.setTime(t.addSecs(3600))
        self._paint_until()

    def _date_changed(self, d: date):
        self._refill_repeat(d)
        self._paint_until()

    def _end_day(self) -> date:
        on = self.btn_time.isChecked()
        return quick_end_day(self.v, self.btn_date.date(), not on,
                             self.t0.time().toPython() if on else None,
                             self.t1.time().toPython() if on else None)

    def _paint_until(self):
        if not hasattr(self, "lbl_until"):
            return
        d0, d1 = self.btn_date.date(), self._end_day()
        many = d1 > d0 and not self.btn_tk.isChecked()
        if many:
            self.lbl_until.setText(f"~ {day_ko(d1)}" + (
                f" {self.t1.time().toString('HH:mm')}" if self.btn_time.isChecked()
                else f" · {(d1 - d0).days + 1}일"))
        self.lbl_until.setVisible(many)

    def _fill_rem(self, current):
        all_day = not self.btn_time.isChecked()
        self.cb_rem.blockSignals(True)
        self.cb_rem.clear()
        pick = 0
        for k, (label, mins) in enumerate(quick_reminders(all_day)):
            self.cb_rem.addItem(label, mins)
            if mins == current or (mins is None and current is None):
                pick = k
        if current not in (None, []) and not any(m == current for _l, m in quick_reminders(all_day)):
            self.cb_rem.addItem(", ".join(remind_text(m, all_day) for m in current), current)
            pick = self.cb_rem.count() - 1
        self.cb_rem.setCurrentIndex(pick)
        self.cb_rem.blockSignals(False)

    def _rem_value(self):
        if self.cb_rem.count() == 0:
            return self.v.get("reminders", None)
        return self.cb_rem.currentData()

    def values(self) -> dict:
        v = dict(self.v)
        task = self.btn_tk.isChecked()
        d0 = self.btn_date.date()
        v.update({
            "kind": "task" if task else "event",
            "title": self.ed_title.text().strip(),
            "description": self.ed_desc.text(),
            "d0": d0,
            "d1": d0 if task else self._end_day(),
            "all_day": not self.btn_time.isChecked(),
            "t0": self.t0.time().toPython() if self.btn_time.isChecked() else None,
            "t1": self.t1.time().toPython() if self.btn_time.isChecked() else None,
            "rrule": self.cb_repeat.currentData() or "",
            "location": self.row_place[1].text().strip(),
            "attendees": split_emails(self.row_people[1].text()),
            "reminders": self._rem_value(),
            "cal_id": self.cb_cal.currentData() or "",
            "color_id": self.cb_color.currentData() or "",
            "transparent": bool(self.cb_busy.currentData()),
            "visibility": self.cb_vis.currentData() or "default",
        })
        return v

    def _ok(self):
        v = self.values()
        if not v["title"]:
            self.ed_title.setFocus()
            self.ed_title.setPlaceholderText("제목을 적어 주세요")
            return
        self.saved.emit(v)
        self.close()

    def _task_done(self):
        self.deleted.emit({"task": self.v.get("task"), "done": True})
        self.close()

    def _to_full(self):
        self.expand.emit(self.values())
        self.close()

    def keyPressEvent(self, e):                   # noqa: N802
        if e.key() == Qt.Key_Escape:
            self.close()
            return
        super().keyPressEvent(e)


class ReminderRow(QWidget):
    removed = Signal(object)

    def __init__(self, minutes: int, all_day: bool, color: str):
        super().__init__()
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        n, u, at = reminder_parts(minutes, all_day)
        self.sp = QSpinBox()
        self.sp.setRange(0, 999)
        self.sp.setValue(n)
        self.cb = QComboBox()
        self.all_day = all_day
        for label, val in UNITS:
            if all_day and val < 1440:
                continue
            self.cb.addItem(label, val)
        self.cb.setCurrentIndex(max(0, self.cb.findData(u)))
        self.te = QTimeEdit(QTime((at or time(9, 0)).hour, (at or time(9, 0)).minute))
        self.te.setDisplayFormat("H:mm")
        self.te.setVisible(all_day)
        x = QToolButton()
        x.setIcon(make_icon("close", color, 14))
        x.setAutoRaise(True)
        x.setToolTip("이 알림 빼기")
        x.clicked.connect(lambda: self.removed.emit(self))
        for w in (self.sp, self.cb, self.te, x):
            h.addWidget(w)
        h.addStretch(1)

    def minutes(self) -> int:
        at = self.te.time().toPython() if self.all_day else None
        return reminder_minutes(self.sp.value(), int(self.cb.currentData() or 1), self.all_day, at)


class EventEditor(_EditorBase):
    """큰 편집 창 — 그림 2(새 이벤트 · 취소 · 저장 · 알림 사용자 지정 · 내용)."""

    def __init__(self, owner, v: dict, parent=None):
        super().__init__(owner, v, parent)
        self.setWindowTitle("일정 고치기" if self.editing else "새 이벤트")
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setObjectName("deskEditor")
        th = owner.colors()
        self.setStyleSheet(owner.popup_css())
        ic = th["sub"]
        root = QVBoxLayout(self)
        root.setContentsMargins(40, 18, 40, 22)
        root.setSpacing(12)

        top = QHBoxLayout()
        if self.editing:
            dl = QPushButton("  지우기")
            dl.setIcon(make_icon("trash", th["sun"], 16))
            dl.setObjectName("deskChip")
            dl.clicked.connect(self.ask_delete)
            top.addWidget(dl)
        top.addStretch(1)
        cancel = QPushButton("취소")
        cancel.setObjectName("deskFlatBtn")
        cancel.clicked.connect(self.close)
        top.addWidget(cancel)
        self.btn_ok = QPushButton("저장")
        self.btn_ok.setObjectName("deskPrimary")
        self.btn_ok.setDefault(True)
        self.btn_ok.clicked.connect(self._ok)
        top.addWidget(self.btn_ok)
        root.addLayout(top)

        self.ed_title = QLineEdit(v.get("title", ""))
        self.ed_title.setPlaceholderText("제목")
        self.ed_title.setObjectName("deskBigTitle")
        root.addWidget(self.ed_title)

        g = QGridLayout()
        g.setHorizontalSpacing(12)
        g.setVerticalSpacing(12)
        g.setColumnStretch(1, 1)
        r = 0
        g.addWidget(self._ic("clock", ic), r, 0, Qt.AlignTop)
        dl_ = QVBoxLayout()
        drow = QHBoxLayout()
        self.btn_d0 = DateButton(v["d0"], big=True)
        self.btn_d0.changed.connect(self._d0_changed)
        self.t0 = QTimeEdit(QTime(9, 0))
        self.t1 = QTimeEdit(QTime(10, 0))
        for te in (self.t0, self.t1):
            te.setDisplayFormat("HH:mm")
        self.t0.timeChanged.connect(lambda t: self.t1.setTime(t.addSecs(3600))
                                    if self.t1.time() <= t and self.btn_d1.date() == self.btn_d0.date()
                                    else None)
        self.lbl_tilde = QLabel("~")
        self.btn_d1 = DateButton(v.get("d1") or v["d0"])
        self.btn_d1.setToolTip("끝나는 날 — 여러 날 이어지는 일정")
        drow.addWidget(self.btn_d0)
        drow.addWidget(self.t0)
        drow.addWidget(self.lbl_tilde)
        drow.addWidget(self.btn_d1)
        drow.addWidget(self.t1)
        drow.addStretch(1)
        dl_.addLayout(drow)
        crow = QHBoxLayout()
        self.btn_time = self._small_btn("  시간 추가", make_icon("plus", ic, 14))
        self.btn_time.setCheckable(True)
        self.btn_time.toggled.connect(self._time_toggled)
        crow.addWidget(self.btn_time)
        self.cb_repeat = self._repeat_combo(v["d0"])
        crow.addWidget(self.cb_repeat)
        crow.addStretch(1)
        dl_.addLayout(crow)
        g.addLayout(dl_, r, 1)
        r += 1
        g.addWidget(self._ic("people", ic), r, 0)
        self.ed_people = QLineEdit(", ".join(v.get("attendees") or []))
        self.ed_people.setPlaceholderText("참석자 추가 (이메일, 여러 명은 쉼표로)")
        self.ed_people.setObjectName("deskFlat")
        self.ed_people.setToolTip("참석자를 넣으면 그 사람들에게 구글 캘린더 초대 메일이 갑니다")
        g.addWidget(self.ed_people, r, 1)
        r += 1
        g.addWidget(self._ic("pin", ic), r, 0)
        self.ed_place = QLineEdit(v.get("location", ""))
        self.ed_place.setPlaceholderText("위치 추가")
        self.ed_place.setObjectName("deskFlat")
        g.addWidget(self.ed_place, r, 1)
        r += 1
        g.addWidget(self._ic("cal", ic), r, 0)
        cl = QHBoxLayout()
        self.cb_cal = self._cal_combo()
        self.cb_color = _color_combo(owner.cals, {})
        self.cb_color.setCurrentIndex(max(0, self.cb_color.findData(v.get("color_id", ""))))
        q = QLabel("?")
        q.setObjectName("deskHelp")
        q.setToolTip("캘린더 색: 고른 캘린더의 색을 그대로 씁니다. 다른 색을 고르면 이 일정만 그 색이 됩니다.")
        cl.addWidget(self.cb_cal)
        cl.addWidget(self.cb_color)
        cl.addWidget(q)
        cl.addStretch(1)
        g.addLayout(cl, r, 1)
        r += 1
        g.addWidget(self._ic("bell", ic), r, 0, Qt.AlignTop)
        rl = QVBoxLayout()
        self.cb_remmode = QComboBox()
        self.cb_remmode.addItem("기본 알림", "default")
        self.cb_remmode.addItem("알림 없음", "none")
        self.cb_remmode.addItem("사용자 지정", "custom")
        self.cb_remmode.currentIndexChanged.connect(self._rem_mode)
        rl.addWidget(self.cb_remmode, 0, Qt.AlignLeft)
        self.rem_box = QVBoxLayout()
        rl.addLayout(self.rem_box)
        self.btn_addrem = self._small_btn("  알림 추가", make_icon("plus", ic, 14))
        self.btn_addrem.clicked.connect(lambda: self._add_rem(1440 if self._all_day() else 10))
        rl.addWidget(self.btn_addrem, 0, Qt.AlignLeft)
        g.addLayout(rl, r, 1)
        r += 1
        g.addWidget(self._ic("bag", ic), r, 0)
        self.cb_busy = QComboBox()
        self.cb_busy.addItem("한가함", True)
        self.cb_busy.addItem("바쁨", False)
        self.cb_busy.setCurrentIndex(0 if v.get("transparent", v.get("all_day", True)) else 1)
        g.addWidget(self.cb_busy, r, 1, Qt.AlignLeft)
        r += 1
        g.addWidget(self._ic("lock", ic), r, 0)
        vl = QHBoxLayout()
        self.cb_vis = QComboBox()
        for label, key in (("기본값", "default"), ("공개", "public"), ("비공개", "private")):
            self.cb_vis.addItem(label, key)
        self.cb_vis.setCurrentIndex(max(0, self.cb_vis.findData(v.get("visibility", "default"))))
        q2 = QLabel("?")
        q2.setObjectName("deskHelp")
        q2.setToolTip("기본값: 캘린더의 공유 설정을 따릅니다 · 비공개: 캘린더를 같이 보는 사람에게 ‘바쁨’ 으로만 보입니다")
        vl.addWidget(self.cb_vis)
        vl.addWidget(q2)
        vl.addStretch(1)
        g.addLayout(vl, r, 1)
        root.addLayout(g)

        self.ed_body = QPlainTextEdit(v.get("description", ""))
        self.ed_body.setPlaceholderText("내용을 입력하세요...")
        self.ed_body.setObjectName("deskBody")
        root.addWidget(self.ed_body, 1)

        has_time = not v.get("all_day", True) and v.get("t0") is not None
        if has_time:
            self.t0.setTime(QTime(v["t0"].hour, v["t0"].minute))
            t1 = v.get("t1") or (datetime.combine(v["d0"], v["t0"]) + timedelta(hours=1)).time()
            self.t1.setTime(QTime(t1.hour, t1.minute))
        self._init = True
        self.btn_time.setChecked(has_time)
        self._time_toggled(has_time)
        self._init = False
        rem = v.get("reminders", None)
        self.cb_remmode.blockSignals(True)          # 고르는 순간 빈 줄을 하나 더 만들지 않게
        self.cb_remmode.setCurrentIndex(0 if rem is None else 1 if not rem else 2)
        self.cb_remmode.blockSignals(False)
        for m in rem or []:
            self._add_rem(m)
        self._rem_mode()
        self.resize(720, 760)
        self.ed_title.setFocus()

    def _ic(self, kind: str, color: str) -> QLabel:
        lb = QLabel()
        lb.setPixmap(make_icon(kind, color, 22).pixmap(22, 22))
        lb.setFixedWidth(26)
        return lb

    def _all_day(self) -> bool:
        return not self.btn_time.isChecked()

    def _d0_changed(self, d: date):
        span = (self.btn_d1.date() - self.v["d0"]).days
        self.v["d0"] = d
        self.btn_d1.set_date(d + timedelta(days=max(0, span)))
        self._refill_repeat(d)

    def _time_toggled(self, on: bool):
        for w in (self.t0, self.t1):
            w.setVisible(on)
        self.btn_time.setText("  종일로" if on else "  시간 추가")
        if not getattr(self, "_init", False):
            self.cb_busy.setCurrentIndex(1 if on else 0)
        # 종일 ↔ 시각: 알림의 꼴(그날 0시 기준인가)이 달라 줄을 다시 만든다
        mins = [r.minutes() for r in self._rem_rows()]
        for r in self._rem_rows():
            r.setParent(None)
            r.deleteLater()
        for m in mins:
            self._add_rem(m)

    def _rem_rows(self) -> list:
        return [self.rem_box.itemAt(i).widget() for i in range(self.rem_box.count())
                if self.rem_box.itemAt(i).widget() is not None]

    def _add_rem(self, minutes: int):
        if len(self._rem_rows()) >= 5:
            return
        row = ReminderRow(minutes, self._all_day(), self.owner.colors()["sub"])
        row.removed.connect(self._drop_rem)
        self.rem_box.addWidget(row)
        if self.cb_remmode.currentData() != "custom":
            self.cb_remmode.setCurrentIndex(2)

    def _drop_rem(self, row):
        row.setParent(None)
        row.deleteLater()

    def _rem_mode(self):
        custom = self.cb_remmode.currentData() == "custom"
        self.btn_addrem.setVisible(custom)
        for r in self._rem_rows():
            r.setVisible(custom)
        if custom and not self._rem_rows():
            self._add_rem(1440 if self._all_day() else 10)

    def values(self) -> dict:
        v = dict(self.v)
        mode = self.cb_remmode.currentData()
        rem = None if mode == "default" else [] if mode == "none" else [r.minutes() for r in self._rem_rows()]
        d0, d1 = self.btn_d0.date(), max(self.btn_d1.date(), self.btn_d0.date())
        v.update({
            "kind": "event",
            "title": self.ed_title.text().strip(),
            "description": self.ed_body.toPlainText(),
            "d0": d0, "d1": d1,
            "all_day": self._all_day(),
            "t0": None if self._all_day() else self.t0.time().toPython(),
            "t1": None if self._all_day() else self.t1.time().toPython(),
            "rrule": self.cb_repeat.currentData() or "",
            "location": self.ed_place.text().strip(),
            "attendees": split_emails(self.ed_people.text()),
            "reminders": rem,
            "cal_id": self.cb_cal.currentData() or "",
            "color_id": self.cb_color.currentData() or "",
            "transparent": bool(self.cb_busy.currentData()),
            "visibility": self.cb_vis.currentData() or "default",
        })
        return v

    def _ok(self):
        v = self.values()
        if not v["title"]:
            self.ed_title.setFocus()
            self.ed_title.setPlaceholderText("제목을 적어 주세요")
            return
        self.saved.emit(v)
        self.close()


# ---------------------------------------------------------------------------
# 설정 창
# ---------------------------------------------------------------------------
class DeskSettings(QDialog):
    def __init__(self, owner: "DeskCalendar"):
        super().__init__(None)
        self.owner = owner
        self.setWindowTitle("바탕화면 캘린더 설정")
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        self.setAttribute(Qt.WA_DeleteOnClose)
        p = owner.prefs
        root = QVBoxLayout(self)
        root.setSpacing(10)

        def head(t):
            lb = QLabel(t)
            lb.setStyleSheet("font-weight:bold;margin-top:6px;")
            root.addWidget(lb)

        head("테마")
        tl = QHBoxLayout()
        self.theme_group = QButtonGroup(self)
        for k, key in enumerate(dp.THEME_ORDER):
            t = dp.THEMES[key]
            b = QPushButton(t["label"])
            b.setCheckable(True)
            b.setMinimumHeight(34)
            b.setStyleSheet(f"QPushButton{{background:{t['cell']};color:{t['text']};"
                            f"border:2px solid {t['grid']};border-radius:6px;padding:4px 12px;}}"
                            f"QPushButton:checked{{border:3px solid {dp.accent(p['accent'])};}}")
            b.setChecked(p["theme"] == key)
            self.theme_group.addButton(b, k)
            tl.addWidget(b)
        self.theme_group.idClicked.connect(lambda i: self._set("theme", dp.THEME_ORDER[i]))
        root.addLayout(tl)

        head("강조색")
        al = QHBoxLayout()
        self.acc_group = QButtonGroup(self)
        for k, key in enumerate(dp.ACCENT_ORDER):
            name, hexc = dp.ACCENTS[key]
            b = QPushButton(name)
            b.setCheckable(True)
            b.setMinimumHeight(30)
            b.setStyleSheet(f"QPushButton{{background:{hexc};color:{dp.text_on(hexc)};"
                            "border:2px solid transparent;border-radius:15px;padding:3px 12px;}"
                            "QPushButton:checked{border:3px solid palette(text);}")
            b.setChecked(p["accent"] == key)
            self.acc_group.addButton(b, k)
            al.addWidget(b)
        self.acc_group.idClicked.connect(lambda i: self._set("accent", dp.ACCENT_ORDER[i]))
        root.addLayout(al)

        g = QGridLayout()
        g.addWidget(QLabel("바탕 불투명도"), 0, 0)
        self.sl_alpha = QSlider(Qt.Horizontal)
        self.sl_alpha.setRange(30, 100)
        self.sl_alpha.setValue(p["alpha"])
        self.lbl_alpha = QLabel(f"{p['alpha']}%")
        self.sl_alpha.valueChanged.connect(self._alpha)
        g.addWidget(self.sl_alpha, 0, 1)
        g.addWidget(self.lbl_alpha, 0, 2)
        g.addWidget(QLabel("글자 크기"), 1, 0)
        self.cb_font = QComboBox()
        self.cb_font.addItems(["작게", "보통", "크게"])
        self.cb_font.setCurrentIndex(p["font"])
        self.cb_font.currentIndexChanged.connect(lambda i: self._set("font", i))
        g.addWidget(self.cb_font, 1, 1)
        g.addWidget(QLabel("주 시작"), 2, 0)
        self.cb_ws = QComboBox()
        self.cb_ws.addItems(["일요일", "월요일"])
        self.cb_ws.setCurrentIndex(p["week_start"])
        self.cb_ws.currentIndexChanged.connect(lambda i: self._set("week_start", i))
        g.addWidget(self.cb_ws, 2, 1)
        g.addWidget(QLabel("옆 목록"), 3, 0)
        self.sp_days = QSpinBox()
        self.sp_days.setRange(3, 14)
        self.sp_days.setSuffix("일")
        self.sp_days.setValue(p["agenda_days"])
        self.sp_days.valueChanged.connect(lambda v: self._set("agenda_days", v))
        g.addWidget(self.sp_days, 3, 1)
        g.addWidget(QLabel("모니터"), 4, 0)
        self.cb_screen = QComboBox()
        self.cb_screen.setToolTip("위젯을 둘 모니터 — 고르면 그 모니터로 옮겨 고정합니다\n"
                                  "(모니터를 뺐다 다시 꽂아도 그 모니터로 돌아갑니다)")
        cur = owner.target_screen()
        for k, sc in enumerate(QApplication.screens()):
            self.cb_screen.addItem(screen_label(sc, k), sc.name())
            if sc is cur:
                self.cb_screen.setCurrentIndex(k)
        self.cb_screen.currentIndexChanged.connect(
            lambda _i: owner.move_to_screen(self.cb_screen.currentData() or ""))
        g.addWidget(self.cb_screen, 4, 1)
        root.addLayout(g)

        self.chk_tasks = QCheckBox("할일(구글 할일) 함께 보기")
        self.chk_tasks.setChecked(p["tasks"])
        self.chk_tasks.toggled.connect(lambda on: self._set("tasks", on))
        root.addWidget(self.chk_tasks)
        self.chk_lock = QCheckBox("자리 · 크기 잠그기")
        self.chk_lock.setChecked(p["locked"])
        self.chk_lock.toggled.connect(lambda on: self._set("locked", on))
        root.addWidget(self.chk_lock)

        head("보일 캘린더")
        cal_box = QWidget()
        cv = QVBoxLayout(cal_box)
        cv.setContentsMargins(0, 0, 0, 0)
        if not owner.cals:
            cv.addWidget(QLabel("구글 로그인 뒤에 캘린더 목록이 나옵니다"))
        for c in owner.cals:
            chk = QCheckBox(c["name"])
            chk.setIcon(_dot_icon(c.get("color") or dp.FALLBACK_EVENT))
            chk.setChecked(c["id"] not in p["hidden"])
            chk.toggled.connect(lambda on, cid=c["id"]: self._cal(cid, on))
            cv.addWidget(chk)
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setWidget(cal_box)
        sa.setMaximumHeight(200)
        root.addWidget(sa)

        bot = QHBoxLayout()
        off = QPushButton("바탕화면 캘린더 끄기")
        off.setToolTip("다시 켜려면 일정관리기 캘린더 창의 [캘린더 위젯 사용] · 트레이 메뉴 → 바탕화면 캘린더")
        off.clicked.connect(self._turn_off)
        bot.addWidget(off)
        bot.addStretch(1)
        ok = QPushButton("닫기")
        ok.setDefault(True)
        ok.clicked.connect(self.close)
        bot.addWidget(ok)
        root.addLayout(bot)
        self.resize(560, 640)

    def _set(self, key, val):
        self.owner.prefs[key] = val
        self.owner.apply_prefs()

    def _alpha(self, v):
        self.lbl_alpha.setText(f"{v}%")
        self._set("alpha", v)

    def _cal(self, cid, on):
        hid = [h for h in self.owner.prefs["hidden"] if h != cid]
        if not on:
            hid.append(cid)
        self._set("hidden", hid)

    def _turn_off(self):
        self.close()
        self.owner.turn_off()


# ---------------------------------------------------------------------------
# 윈도 — 늘 맨 아래 · 바탕화면 보기(Win+D)에도 남기
# ---------------------------------------------------------------------------
_WM_WINDOWPOSCHANGING = 0x0046
_SWP_NOSIZE, _SWP_NOMOVE, _SWP_NOZORDER, _SWP_NOACTIVATE = 0x1, 0x2, 0x4, 0x10
_HWND_BOTTOM = 1


def _win_setup(hwnd: int) -> None:
    """바탕화면 창(Progman)을 주인으로 삼고 맨 아래로 — 실패해도 위젯은 그대로 쓴다."""
    if sys.platform != "win32" or not hwnd:
        return
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        u.FindWindowW.restype = wintypes.HWND
        u.FindWindowW.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR)
        prog = u.FindWindowW("Progman", None)
        if prog:
            fn = getattr(u, "SetWindowLongPtrW", None) or u.SetWindowLongW
            fn.restype = ctypes.c_ssize_t
            fn.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t)
            fn(hwnd, -8, prog)                       # GWLP_HWNDPARENT — 주인 창
        _win_bottom(hwnd)
    except Exception:
        pass


def _win_bottom(hwnd: int) -> None:
    if sys.platform != "win32" or not hwnd:
        return
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        u.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, wintypes.UINT)
        u.SetWindowPos(hwnd, _HWND_BOTTOM, 0, 0, 0, 0,
                       _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE)
    except Exception:
        pass


def _keep_bottom(message) -> None:
    """창 순서가 바뀌려 할 때(누르거나 다른 창이 움직일 때) 맨 아래로 바꿔 놓는다."""
    try:
        import ctypes
        from ctypes import wintypes

        class WINDOWPOS(ctypes.Structure):
            _fields_ = [("hwnd", wintypes.HWND), ("hwndInsertAfter", wintypes.HWND),
                        ("x", ctypes.c_int), ("y", ctypes.c_int), ("cx", ctypes.c_int),
                        ("cy", ctypes.c_int), ("flags", wintypes.UINT)]

        msg = wintypes.MSG.from_address(int(message))
        if msg.message == _WM_WINDOWPOSCHANGING and msg.lParam:
            wp = WINDOWPOS.from_address(msg.lParam)
            if not (wp.flags & _SWP_NOZORDER):
                wp.hwndInsertAfter = _HWND_BOTTOM
    except Exception:
        pass


# ---------------------------------------------------------------------------
# 위젯 본체
# ---------------------------------------------------------------------------
LOGIN_TEXT = "구글 로그인 뒤에 일정이 보입니다 (일정관리기 → Google 로그인)"


class DeskCalendar(QWidget):
    sig_data = Signal(object, object, object, str, int)      # cals, events, tasks, 오류, 세대
    sig_search = Signal(str, object, str)                    # 검색어, 일정, 오류
    sig_wrote = Signal(str, str, object)                     # 오류, 알림 글, 다시 열 내용(실패했을 때)
    changed = Signal()                                       # 구글에 쓴 뒤 — 앱 본창도 새로 받게
    turned_off = Signal()

    def __init__(self, auth, parent=None):
        super().__init__(parent)
        self.auth = auth
        self.prefs = load_prefs()
        self.cals: list[dict] = []
        self.events: list[dict] = []
        self.tasks: list = []
        self.items: list[DeskItem] = []
        self._epoch = 0
        self._busy = False
        self._last_err = ""
        self._search_q = ""
        self._today = date.today()
        self.setWindowTitle("바탕화면 캘린더")
        self.setObjectName("deskRoot")
        self.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnBottomHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.sig_data.connect(self._on_data)
        self.sig_search.connect(self._on_search)
        self.sig_wrote.connect(self._on_wrote)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 10, 14, 14)
        root.setSpacing(8)
        # 머리줄
        self.header = QWidget()
        self.header.setObjectName("deskHeader")
        hl = QHBoxLayout(self.header)
        hl.setContentsMargins(4, 0, 0, 0)
        hl.setSpacing(6)
        self.lbl_month = QLabel("")
        self.lbl_month.setObjectName("deskMonth")
        hl.addWidget(self.lbl_month)
        hl.addSpacing(40)
        self.btn_prev = self._tool("up", "앞 달 (휠 위로)", lambda: self.step(-1))
        self.btn_next = self._tool("down", "다음 달 (휠 아래로)", lambda: self.step(1))
        hl.addWidget(self.btn_prev)
        hl.addWidget(self.btn_next)
        self.btn_today = QPushButton("오늘")
        self.btn_today.setObjectName("deskToday")
        self.btn_today.setCursor(Qt.PointingHandCursor)
        self.btn_today.clicked.connect(self.go_today)
        hl.addWidget(self.btn_today)
        self.lbl_state = QLabel("")
        self.lbl_state.setObjectName("deskState")
        hl.addWidget(self.lbl_state, 1)
        self.ed_search = QLineEdit()
        self.ed_search.setPlaceholderText("일정 찾기 — 글자를 넣고 Enter")
        self.ed_search.setObjectName("deskSearch")
        self.ed_search.setVisible(False)
        self.ed_search.setFixedWidth(240)
        self.ed_search.returnPressed.connect(self.run_search)
        hl.addWidget(self.ed_search)
        self.btn_search = self._tool("search", "일정 찾기", self.toggle_search)
        self.btn_refresh = self._tool("refresh", "새로고침", lambda: self.reload(force=True))
        self.btn_gear = self._tool("gear", "설정 — 테마 · 색 · 보일 캘린더", self.open_settings)
        self.btn_side = self._tool("dleft", "옆 목록 접기 · 펴기", self.toggle_side)
        self.btn_add = QToolButton()
        self.btn_add.setObjectName("deskAdd")
        self.btn_add.setToolTip("새 일정")
        self.btn_add.setCursor(Qt.PointingHandCursor)
        self.btn_add.clicked.connect(lambda: self.quick_add(
            self.grid.selected, self.btn_add.mapToGlobal(QPoint(-420, self.btn_add.height()))))
        for b in (self.btn_search, self.btn_refresh, self.btn_gear, self.btn_side):
            hl.addWidget(b)
        hl.addWidget(self.btn_add)
        root.addWidget(self.header)

        body = QHBoxLayout()
        body.setSpacing(12)
        self.grid_frame = QFrame()
        self.grid_frame.setObjectName("deskGridFrame")
        gl = QVBoxLayout(self.grid_frame)
        gl.setContentsMargins(1, 1, 1, 1)
        self.grid = MonthGrid(self)
        gl.addWidget(self.grid)
        body.addWidget(self.grid_frame, 1)
        self.side = AgendaPanel(self)
        self.side.setFixedWidth(330)
        body.addWidget(self.side)
        root.addLayout(body, 1)
        # 크기 바꾸기는 직접 한다(v1.45) — 테두리 없는 · 맨 아래 창에서는 QSizeGrip 이 윈도에서 듣지 않았다.
        # 가장자리 · 모서리(EDGE px)를 끌면 바뀐다. 오른쪽 아래에는 손잡이 점을 그린다.
        self._resize = None                  # (가장자리, 누른 곳, 처음 자리)
        self.setMouseTracking(True)

        self.grid.dayClicked.connect(self._day_clicked)
        self.grid.dayDoubleClicked.connect(self.quick_add)
        self.grid.itemClicked.connect(self.open_item)
        self.grid.monthStep.connect(self.step)
        self.side.addClicked.connect(self.quick_add)
        self.side.itemClicked.connect(self.open_item)

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.timeout.connect(self._save_geom)
        self._refresh = QTimer(self)
        self._refresh.timeout.connect(self.reload)
        self._refresh.start(REFRESH_MS)
        self._clock = QTimer(self)                # 자정이 지나면 '오늘' 을 옮긴다 · 맨 아래 지키기
        self._clock.timeout.connect(self._tick)
        self._clock.start(30 * 1000)
        self._drag: Optional[QPoint] = None
        self._editors: list = []

        self._screen_timer = QTimer(self)
        self._screen_timer.setSingleShot(True)
        self._screen_timer.timeout.connect(self._replace)
        app = QApplication.instance()
        if app is not None:
            app.screenAdded.connect(self._screens_changed)
            app.screenRemoved.connect(self._screens_changed)
            for sc in QApplication.screens():
                sc.availableGeometryChanged.connect(self._screens_changed)
        self._restore_geom()
        self.apply_prefs(save=False)

    # ---- 겉모양 ----
    def colors(self) -> dict:
        return dp.theme(self.prefs["theme"])

    def _tool(self, kind: str, tip: str, slot) -> QToolButton:
        b = QToolButton()
        b.setObjectName("deskTool")
        b.setProperty("icon_kind", kind)
        b.setToolTip(tip)
        b.setAutoRaise(True)
        b.setCursor(Qt.PointingHandCursor)
        b.clicked.connect(slot)
        return b

    def popup_css(self) -> str:
        th = self.colors()
        acc = dp.accent(self.prefs["accent"])
        bg = th["panel"]
        field = th["cell"] if th["cell"] != bg else th["hover"]
        return (
            f"QDialog#deskQuick, QDialog#deskEditor{{background:{bg};"
            f"border:1px solid {th['grid']};border-radius:10px;}}"
            f"QLabel{{color:{th['text']};}}"
            f"QLineEdit, QComboBox, QTimeEdit, QSpinBox, QPlainTextEdit{{background:{field};"
            f"color:{th['text']};border:1px solid {th['grid']};border-radius:6px;padding:4px 6px;}}"
            f"QLineEdit#deskTitle{{font-size:17px;border:none;border-bottom:2px solid {acc};"
            f"border-radius:0;padding:6px 4px;}}"
            f"QLineEdit#deskBigTitle{{font-size:26px;font-weight:bold;border:none;"
            f"background:transparent;padding:6px 0;}}"
            f"QLineEdit#deskFlat{{border:none;background:transparent;padding:4px 2px;}}"
            f"QPlainTextEdit#deskBody{{border:none;background:transparent;font-size:14px;}}"
            f"QToolButton#deskDateBtn{{color:{th['text']};border:none;font-size:14px;padding:2px;}}"
            f"QToolButton#deskDateBtn::menu-indicator{{image:none;width:0;}}"
            f"QComboBox::drop-down{{border:none;width:20px;}}"
            f"QComboBox::down-arrow{{image:url({_arrow_file(th['sub'])});width:12px;height:12px;"
            f"margin-right:6px;}}"
            f"QComboBox QAbstractItemView{{background:{field};color:{th['text']};"
            f"selection-background-color:{acc};selection-color:{dp.text_on(acc)};}}"
            f"QAbstractSpinBox::up-button, QAbstractSpinBox::down-button{{width:0;border:none;}}"
            f"QPushButton#deskChip, QPushButton#deskSeg{{background:{th['hover']};color:{th['text']};"
            f"border:none;border-radius:6px;padding:5px 10px;}}"
            f"QPushButton#deskChip:checked{{background:{th['hover']};}}"
            f"QPushButton#deskSeg:checked{{background:{acc};color:{dp.text_on(acc)};}}"
            f"QPushButton#deskPrimary{{background:{acc};color:{dp.text_on(acc)};border:none;"
            f"border-radius:7px;padding:7px 18px;font-weight:bold;font-size:14px;}}"
            f"QPushButton#deskFlatBtn{{background:transparent;color:{th['sub']};border:none;"
            f"padding:7px 12px;font-size:14px;}}"
            f"QLabel#deskHelp{{color:{th['sub']};border:1px solid {th['sub']};border-radius:8px;"
            f"min-width:14px;max-width:14px;qproperty-alignment:AlignCenter;font-size:11px;}}"
            f"QToolButton{{border:none;}}"
        )

    def apply_prefs(self, save: bool = True):
        th = self.colors()
        acc = dp.accent(self.prefs["accent"])
        sc = FONT_SCALE[self.prefs["font"]]
        alpha = round(self.prefs["alpha"] * 2.55)
        bg = _qc(th["bg"], alpha)
        rgba = f"rgba({bg.red()},{bg.green()},{bg.blue()},{bg.alpha()})"
        self.setStyleSheet(
            f"QWidget#deskRoot{{background:transparent;}}"
            f"QLabel#deskMonth{{color:{th['head']};font-size:{round(26 * sc)}px;font-weight:bold;}}"
            f"QLabel#deskState{{color:{th['sub']};font-size:{round(12 * sc)}px;padding-left:12px;}}"
            f"QPushButton#deskToday{{color:{th['text']};background:transparent;"
            f"border:1.5px solid {th['text']};border-radius:6px;padding:1px 7px;"
            f"font-size:{round(12 * sc)}px;font-weight:bold;}}"
            f"QPushButton#deskToday:hover{{background:{th['hover']};}}"
            f"QToolButton#deskTool{{border:none;border-radius:6px;padding:3px;}}"
            f"QToolButton#deskTool:hover{{background:{th['hover']};}}"
            f"QToolButton#deskAdd{{background:{th['ring']};border:none;border-radius:17px;"
            f"min-width:34px;min-height:34px;max-width:34px;max-height:34px;}}"
            f"QFrame#deskGridFrame{{border:1px solid {th['grid']};border-radius:10px;"
            f"background:transparent;}}"
            f"QScrollArea{{background:transparent;border:none;}}"
            f"QWidget#deskAgenda{{background:transparent;}}"
            f"QLineEdit#deskSearch{{background:{th['cell']};color:{th['text']};"
            f"border:1px solid {th['grid']};border-radius:6px;padding:4px 8px;}}"
            f"QScrollBar:vertical{{background:transparent;width:8px;}}"
            f"QScrollBar::handle:vertical{{background:{th['grid']};border-radius:4px;min-height:30px;}}"
            f"QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical{{height:0;}}"
            f"QToolTip{{color:{th['text']};background:{th['cell']};border:1px solid {th['grid']};}}"
        )
        self._bg_rgba = rgba
        for b in (self.btn_prev, self.btn_next, self.btn_search, self.btn_refresh,
                  self.btn_gear, self.btn_side):
            b.setIcon(make_icon(b.property("icon_kind"), th["text"], 22))
            b.setIconSize(QSize(22, 22))
        self.btn_side.setIcon(make_icon("dleft" if self.prefs["side"] else "dright", th["text"], 22))
        self.btn_add.setIcon(make_icon("plus", th["ring_text"], 22))
        self.btn_add.setIconSize(QSize(22, 22))
        self.side.setVisible(bool(self.prefs["side"]))
        self.side.setFixedWidth(round(330 * sc))
        self._accent = acc
        self._rebuild_items()
        self.update()
        if save:
            save_prefs(self.prefs)

    def paintEvent(self, _e):                     # noqa: N802
        th = self.colors()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        bg = _qc(th["bg"], round(self.prefs["alpha"] * 2.55))
        p.setPen(QPen(_qc(th["grid"], min(255, bg.alpha() + 40)), 1))
        p.setBrush(bg)
        p.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 12, 12)
        if not self.prefs["locked"]:
            # 오른쪽 아래 손잡이 — 점 여섯 개
            p.setPen(Qt.NoPen)
            p.setBrush(_qc(th["sub"], 170))
            w, h = self.width(), self.height()
            for dx, dy in ((4, 4), (8, 4), (4, 8), (12, 4), (8, 8), (4, 12)):
                p.drawEllipse(QPointF(w - dx - 2, h - dy - 2), 1.3, 1.3)
        p.end()

    EDGE = 8                                   # 가장자리로 치는 폭(px)
    MIN_W, MIN_H = 520, 380

    def edge_at(self, pos) -> int:
        """그 자리가 어느 가장자리인가 — 1 왼 · 2 오른 · 4 위 · 8 아래 를 더한 값(0 = 아님)."""
        if self.prefs["locked"]:
            return 0
        x, y, w, h, e = pos.x(), pos.y(), self.width(), self.height(), self.EDGE
        corner = 16                            # 모서리는 조금 넓게 — 잡기 쉽게
        edges = 0
        if x <= e:
            edges |= 1
        if x >= w - e or (x >= w - corner and y >= h - corner):
            edges |= 2
        if y <= e:
            edges |= 4
        if y >= h - e or (x >= w - corner and y >= h - corner):
            edges |= 8
        return edges

    @staticmethod
    def edge_cursor(edges: int):
        if edges in (1 | 4, 2 | 8):
            return Qt.SizeFDiagCursor
        if edges in (2 | 4, 1 | 8):
            return Qt.SizeBDiagCursor
        if edges & (1 | 2):
            return Qt.SizeHorCursor
        if edges & (4 | 8):
            return Qt.SizeVerCursor
        return Qt.ArrowCursor

    def resized_geometry(self, edges: int, start: QRect, dx: int, dy: int) -> QRect:
        """가장자리를 (dx, dy) 만큼 끌었을 때의 자리 — 최소 크기는 지키고, 반대쪽 가장자리는 그대로."""
        x, y, w, h = start.x(), start.y(), start.width(), start.height()
        if edges & 2:
            w = max(self.MIN_W, w + dx)
        if edges & 8:
            h = max(self.MIN_H, h + dy)
        if edges & 1:
            nw = max(self.MIN_W, w - dx)
            x, w = x + (w - nw), nw
        if edges & 4:
            nh = max(self.MIN_H, h - dy)
            y, h = y + (h - nh), nh
        return QRect(x, y, w, h)

    def resizeEvent(self, e):                     # noqa: N802
        self._save_timer.start(600)
        super().resizeEvent(e)

    def moveEvent(self, e):                       # noqa: N802
        self._save_timer.start(600)
        super().moveEvent(e)

    # ---- 자리 ----
    def target_screen(self):
        """고정할 모니터 — 이름이 같은 것, 없으면(빼 두었으면) 주 모니터."""
        want = self.prefs.get("screen") or ""
        for sc in QApplication.screens():
            if sc.name() == want:
                return sc
        return QApplication.primaryScreen()

    def _restore_geom(self):
        sc = self.target_screen()
        avail = sc.availableGeometry() if sc else None
        rel = self.prefs.get("rel")
        if avail is not None and rel:
            self.setGeometry(place_in(avail, rel))
            return
        g = self.prefs.get("geom")
        if g:                                   # v1.42 의 화면 좌표 — 그 자리가 어느 모니터 안이면 그대로
            x, y, w, h = g
            for scr in QApplication.screens():
                if scr.availableGeometry().intersects(QRect(x, y, w, h)):
                    self.setGeometry(x, y, max(520, w), max(380, h))
                    return
        if avail is not None:
            w = max(760, int(avail.width() * 0.62))
            h = max(520, int(avail.height() * 0.74))
            self.setGeometry(place_in(avail, [avail.width() - w - 30, 30, w, h]))
        else:
            self.resize(1100, 720)

    def move_to_screen(self, name: str):
        """설정에서 고른 모니터로 옮기고 거기에 고정한다 — 같은 자리 · 크기를 그 모니터에 맞게."""
        cur = QApplication.screenAt(self.geometry().center()) or self.target_screen()
        old = cur.availableGeometry() if cur else None
        self.prefs["screen"] = name
        sc = self.target_screen()
        if sc is None:
            return
        g = self.geometry()
        rel = ([g.x() - old.x(), g.y() - old.y(), g.width(), g.height()] if old
               else [30, 30, g.width(), g.height()])
        self.prefs["rel"] = rel
        self.setGeometry(place_in(sc.availableGeometry(), rel))
        self._save_timer.stop()
        self._save_geom(keep_screen=True)

    def _screens_changed(self, *_a):
        # 모니터를 꽂거나 빼거나 해상도가 바뀌면 고른 모니터 자리로 다시 — 1초 뒤 한 번.
        # 그사이 윈도가 창을 다른 모니터로 밀어 옮겨도(moveEvent) 고른 모니터를 덮어쓰지 않게 막아 둔다.
        self._screen_busy = True
        self._save_timer.stop()
        self._screen_timer.start(1000)

    def _replace(self):
        self._restore_geom()
        QTimer.singleShot(1500, self._screen_done)

    def _screen_done(self):
        self._screen_busy = False

    def _save_geom(self, keep_screen: bool = False):
        if getattr(self, "_screen_busy", False) and not keep_screen:
            return
        g = self.geometry()
        names = {sc.name() for sc in QApplication.screens()}
        if not keep_screen and self.prefs.get("screen") and self.prefs["screen"] not in names:
            # 고른 모니터가 지금 빠져 있다 — 임시 자리만 적고, 다시 꽂으면 그 모니터로 돌아간다
            self.prefs["geom"] = [g.x(), g.y(), g.width(), g.height()]
            save_prefs(self.prefs)
            return
        self.prefs["geom"] = [g.x(), g.y(), g.width(), g.height()]
        sc = self.target_screen() if keep_screen else (QApplication.screenAt(g.center())
                                                        or self.target_screen())
        if sc is not None:
            a = sc.availableGeometry()
            self.prefs["screen"] = sc.name()     # 끌어서 다른 모니터로 옮기면 그 모니터에 고정
            self.prefs["rel"] = [g.x() - a.x(), g.y() - a.y(), g.width(), g.height()]
        save_prefs(self.prefs)

    def mousePressEvent(self, e):                 # noqa: N802
        edges = self.edge_at(e.position().toPoint()) if e.button() == Qt.LeftButton else 0
        if edges:
            self._resize = (edges, e.globalPosition().toPoint(), QRect(self.geometry()))
            return
        if (e.button() == Qt.LeftButton and not self.prefs["locked"]
                and self.header.geometry().contains(e.position().toPoint())):
            wh = self.windowHandle()
            if wh is not None and wh.startSystemMove():
                return
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):                  # noqa: N802
        if self._resize is not None and e.buttons() & Qt.LeftButton:
            edges, start_pt, start_geo = self._resize
            d = e.globalPosition().toPoint() - start_pt
            self.setGeometry(self.resized_geometry(edges, start_geo, d.x(), d.y()))
            return
        if self._drag is not None and e.buttons() & Qt.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag)
        else:
            self.setCursor(self.edge_cursor(self.edge_at(e.position().toPoint())))
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):               # noqa: N802
        if self._resize is not None:
            self._resize = None
            self._save_timer.start(300)
        self._drag = None
        super().mouseReleaseEvent(e)

    def leaveEvent(self, e):                      # noqa: N802
        if self._resize is None:
            self.unsetCursor()
        super().leaveEvent(e)

    # ---- 맨 아래 지키기 ----
    def showEvent(self, e):                       # noqa: N802
        super().showEvent(e)
        _win_setup(int(self.winId()))
        self.reload()

    def nativeEvent(self, event_type, message):   # noqa: N802
        if sys.platform == "win32":
            _keep_bottom(message)
        return super().nativeEvent(event_type, message)

    def _tick(self):
        if self.isVisible() and sys.platform == "win32":
            if self.isMinimized():
                self.showNormal()
            _win_bottom(int(self.winId()))
        if date.today() != self._today:
            old = self._today
            self._today = date.today()
            if self.grid.selected == old:
                self.grid.selected = self._today
            if (self.grid.year, self.grid.month) == (old.year, old.month):
                self.grid.year, self.grid.month = self._today.year, self._today.month
            self.reload(force=True)

    # ---- 달 넘기기 ----
    def step(self, n: int):
        y, m = self.grid.year, self.grid.month + n
        while m < 1:
            y, m = y - 1, m + 12
        while m > 12:
            y, m = y + 1, m - 12
        self.grid.year, self.grid.month = y, m
        # 옆 목록은 달을 넘겨도 고른 날(처음엔 오늘)부터 그대로 둔다(v1.45 — 예전엔 그 달 1일로 바꿔,
        # 휠로 넘겼다 돌아오면 늘 1일부터 보였다). 날짜를 눌러야 그 날부터, [오늘] 은 오늘부터.
        self._refresh_view()
        self.reload(force=True)

    def go_today(self):
        t = date.today()
        self.grid.year, self.grid.month, self.grid.selected = t.year, t.month, t
        self._refresh_view()
        self.reload(force=True)

    def _day_clicked(self, d: date):
        if (d.year, d.month) != (self.grid.year, self.grid.month):
            self.grid.year, self.grid.month = d.year, d.month
            self.reload(force=True)
        if self._search_q:
            self.close_search()
        self._refresh_view()

    def toggle_side(self):
        self.prefs["side"] = not self.prefs["side"]
        self.apply_prefs()

    # ---- 자료 받기 ----
    def ranges(self) -> list[tuple[date, date]]:
        """받을 구간 — 보이는 달력 + 옆 목록(고른 날부터). 떨어져 있으면 둘로(v1.81 — 예전엔 앞달로 넘기면
        옆 목록의 날짜가 받는 구간 밖이라 '이벤트 없음' 이 됐다)."""
        gs = grid_start(self.grid.year, self.grid.month, self.prefs["week_start"])
        ge = gs + timedelta(days=7 * weeks_in(self.grid.year, self.grid.month, self.prefs["week_start"]))
        a0 = self.grid.selected
        a1 = a0 + timedelta(days=self.prefs["agenda_days"])
        if a0 <= ge and a1 >= gs:
            return [(min(gs, a0), max(ge, a1))]
        return [(gs, ge), (a0, a1)]

    def clear(self):
        """로그아웃 · 계정 바꾸기(v1.81) — 앞 계정의 일정 · 할일을 남기지 않는다. 오는 중이던 답도 버린다."""
        self._epoch += 1
        self.cals, self.events, self.tasks, self.items = [], [], [], []
        for w in list(self._editors):
            try:
                w.close()
            except RuntimeError:
                pass
        if self._search_q:
            self.close_search()
        self._rebuild_items()
        self.lbl_state.setText(LOGIN_TEXT)

    def _connected(self) -> bool:
        try:
            return bool(self.auth.is_connected())
        except Exception:
            return False

    def reload(self, force: bool = False):
        if not self.isVisible() and not force:
            return
        if not self._connected():
            if self.events or self.tasks or self.cals:
                self.clear()
            self.lbl_state.setText(LOGIN_TEXT)
            self._refresh_view()
            return
        self._epoch += 1
        epoch = self._epoch
        ranges = self.ranges()
        before = list(self.events)
        hidden = list(self.prefs["hidden"])
        want_tasks = bool(self.prefs["tasks"])
        self.lbl_state.setText("불러오는 중…")

        def worker():
            err = ""
            cals = events = tasks = None
            try:
                cals = google_client.fetch_calendars_full(self.auth)
                ids = [c["id"] for c in cals if c["id"] not in hidden]
                events, have = [], set()

                def take(evs):
                    for e in evs:
                        k = (e.get("cal_id"), e.get("id"))
                        if not e.get("id") or k not in have:
                            have.add(k)
                            events.append(e)
                for start, end in ranges:
                    try:
                        take(google_client.fetch_range_events(self.auth, ids, start, end))
                    except google_client.PartialResult as pr:
                        take(pr.data)
                        err = pr.message
                        # 못 읽은 캘린더의 일정은 들고 있던 것을 남긴다 — 없어진 것처럼 보이지 않게
                        take([e for e in before if e.get("cal_id") in pr.failed])
                events.sort(key=lambda e: (e["start"], not e["all_day"]))
                if want_tasks:
                    try:
                        tasks = google_client.fetch_tasks(self.auth)
                    except google_client.PartialResult as pr:      # 일부 목록만 못 읽었다 — 받은 만큼은 보여 준다
                        tasks, err = pr.data, err or pr.message
                    except Exception as e:
                        err = err or f"할일을 받지 못했습니다: {e}"
            except Exception as e:
                err = str(e) or "일정을 받지 못했습니다"
            self.sig_data.emit(cals, events, tasks, err, epoch)

        threading.Thread(target=worker, daemon=True).start()

    def _on_data(self, cals, events, tasks, err: str, epoch: int):
        if epoch != self._epoch:
            return                                # 그사이 달을 넘겼다 — 옛 결과는 버린다
        if cals is not None:
            self.cals = cals
        if events is not None:
            self.events = events
        if tasks is not None:
            self.tasks = tasks
        self._last_err = err
        self.lbl_state.setText(err or f"{datetime.now():%H:%M} 받음")
        self._rebuild_items()

    def _rebuild_items(self):
        colors = {c["id"]: c.get("color") or dp.FALLBACK_EVENT for c in self.cals}
        self.items = make_items(self.events, self.tasks if self.prefs["tasks"] else [],
                                colors, self.prefs["hidden"], self.prefs["tasks"])
        self._refresh_view()

    def _refresh_view(self):
        self.lbl_month.setText(f"{self.grid.year}년 {self.grid.month}월")
        self.grid.items = self.items
        self.grid.update()
        if not self._search_q:
            self.side.show_days(self.grid.selected, self.prefs["agenda_days"], self.items)

    # ---- 찾기 ----
    def toggle_search(self):
        on = not self.ed_search.isVisible()
        self.ed_search.setVisible(on)
        if on:
            self.activateWindow()
            self.ed_search.setFocus()
        else:
            self.close_search()

    def run_search(self):
        q = self.ed_search.text().strip()
        if not q:
            return
        if not self.prefs["side"]:
            self.prefs["side"] = True
            self.apply_prefs()
        self._search_q = q
        self.side.show_results(q, [], "찾는 중…")
        hidden = list(self.prefs["hidden"])
        start = date.today() - timedelta(days=365)
        end = date.today() + timedelta(days=366)

        def worker():
            try:
                ids = [c["id"] for c in (self.cals or google_client.fetch_calendars_full(self.auth))
                       if c["id"] not in hidden]
                try:
                    evs = google_client.fetch_range_events(self.auth, ids, start, end, query=q)
                    self.sig_search.emit(q, evs, "")
                except google_client.PartialResult as pr:
                    self.sig_search.emit(q, pr.data, pr.message)
            except Exception as e:
                self.sig_search.emit(q, [], str(e) or "찾지 못했습니다")

        threading.Thread(target=worker, daemon=True).start()

    def _on_search(self, q: str, evs, err: str):
        if q != self._search_q:
            return
        colors = {c["id"]: c.get("color") or dp.FALLBACK_EVENT for c in self.cals}
        items = make_items(evs, [], colors, self.prefs["hidden"], False)
        low = q.lower()
        items += [it for it in make_items([], self.tasks, colors, (), True) if low in it.title.lower()]
        items.sort(key=lambda it: (it.d0, it.t or time(0)))
        self.side.show_results(q, items, err or "앞뒤 1년 안에서 찾았습니다")

    def close_search(self):
        self._search_q = ""
        self.ed_search.clear()
        self.ed_search.setVisible(False)
        self._refresh_view()

    # ---- 캘린더 정보 ----
    def writable_cals(self) -> list[dict]:
        return [c for c in self.cals if c.get("access") in ("owner", "writer")]

    def default_cal(self) -> str:
        w = self.writable_cals()
        prim = next((c["id"] for c in w if c.get("primary")), "")
        return prim or (w[0]["id"] if w else "primary")

    def tip_for(self, it: DeskItem) -> str:
        if it.kind == "task":
            return f"할일 · {it.title}" + (f"\n{it.task.notes}" if getattr(it.task, "notes", "") else "")
        ev = it.ev or {}
        cal = next((c["name"] for c in self.cals if c["id"] == ev.get("cal_id")), "")
        when = (f"{it.d0.month}/{it.d0.day}" + (f" ~ {it.d1.month}/{it.d1.day}" if it.span > 1 else "")
                + ("" if it.all_day else f" {it.t.hour}:{it.t.minute:02d}"))
        lines = [it.title, when + (f" · {cal}" if cal else "")]
        if ev.get("location"):
            lines.append("위치: " + ev["location"])
        if ev.get("description"):
            lines.append(ev["description"][:200])
        return "\n".join(lines)

    # ---- 만들기 · 고치기 ----
    def _need_login(self) -> bool:
        try:
            if self.auth.is_connected():
                return False
        except Exception:
            pass
        QMessageBox.information(None, "바탕화면 캘린더",
                                "구글에 로그인해야 일정을 넣을 수 있습니다.\n일정관리기에서 [Google 로그인] 을 눌러 주세요.")
        return True

    def _blank(self, d: date) -> dict:
        return {"kind": "event", "title": "", "description": "", "d0": d, "d1": d,
                "all_day": True, "t0": None, "t1": None, "cal_id": self.default_cal(),
                "color_id": "", "transparent": True, "visibility": "default",
                "attendees": [], "location": "", "reminders": None}

    def quick_add(self, d: date, at: QPoint):
        if self._need_login():
            return
        self._open_quick(self._blank(d), at)

    def _open_quick(self, v: dict, at: QPoint):
        for w in list(self._editors):
            try:
                if isinstance(w, QuickPanel):
                    w.close()
            except RuntimeError:
                pass
        qp = QuickPanel(self, v, at)
        qp.saved.connect(self.save_values)
        qp.deleted.connect(self.delete_values)
        qp.expand.connect(self.open_full)
        self._keep(qp)
        qp.show()
        qp.raise_()
        qp.activateWindow()

    def open_full(self, v: dict):
        ed = EventEditor(self, v)
        ed.saved.connect(self.save_values)
        ed.deleted.connect(self.delete_values)
        self._keep(ed)
        ed.show()
        ed.raise_()
        ed.activateWindow()

    def _keep(self, w):
        self._editors.append(w)
        w.destroyed.connect(lambda *_a, ww=w: self._editors.remove(ww) if ww in self._editors else None)

    def values_of(self, it: DeskItem) -> dict:
        if it.kind == "task":
            tk = it.task
            return {"kind": "task", "title": tk.title, "description": tk.notes or "",
                    "d0": tk.due, "d1": tk.due, "all_day": True, "t0": None, "t1": None,
                    "task": tk, "reminders": None}
        ev = it.ev
        # 시각 있는 일정의 끝 날은 구글이 준 그대로(v1.81) — 막대의 끝(it.d1)은 0시에 끝나면 전날이라, 그대로
        # 쓰면 '1/2 0시까지' 가 '1/1 0시까지' 로 하루 줄었다.
        v = {"kind": "event", "title": ev.get("summary", ""), "description": ev.get("description", ""),
             "d0": it.d0, "d1": it.d1 if it.all_day else max(it.d0, ev["end"].date()), "all_day": it.all_day,
             "t0": None if it.all_day else ev["start"].time(),
             "t1": None if it.all_day else ev["end"].time(),
             "cal_id": ev.get("cal_id", ""), "color_id": ev.get("color_id", ""),
             "transparent": ev.get("transparent", False), "visibility": ev.get("visibility", "default"),
             "attendees": list(ev.get("attendees") or []), "location": ev.get("location", ""),
             "reminders": None if ev.get("rem_default", True) else list(ev.get("reminders") or []),
             "ev": ev}
        v["base"] = {k: (list(v[k]) if isinstance(v[k], list) else v[k]) for k in BASE_KEYS}   # 바뀐 칸만 보내려고(v1.57)
        return v

    def open_item(self, it: DeskItem, at: QPoint):
        if self._need_login():
            return
        ev = it.ev or {}
        if it.kind == "event" and ev.get("cal_id") not in {c["id"] for c in self.writable_cals()}:
            # 읽기만 되는 캘린더(공휴일 등) — 고칠 수 없으니 내용만 보여 준다
            QMessageBox.information(None, "일정", self.tip_for(it) + "\n\n(읽기만 되는 캘린더의 일정입니다)")
            return
        self._open_quick(self.values_of(it), at)

    def save_values(self, v: dict):
        if v.get("kind") == "task":
            self._run_write(self._write_task, v, "할일을 저장했습니다")
        else:
            self._run_write(self._write_event, v, "일정을 저장했습니다")

    def delete_values(self, info: dict):
        if info.get("done"):
            self._run_write(lambda i: google_client.complete_task(
                self.auth, i["task"].list_id, i["task"].id), info, "할일을 완료로 표시했습니다")
            return
        self._run_write(self._write_delete, info, "지웠습니다")

    def _write_event(self, v: dict):
        old = v.get("ev") or {}
        notify = bool(v.get("attendees")) and set(v.get("attendees") or []) != set(old.get("attendees") or [])
        if old and old.get("cal_id") and v.get("cal_id") and v["cal_id"] != old["cal_id"]:
            # 다른 캘린더로 옮기기 — 구글의 '옮기기' 한 번에(v1.64.3 — 지우기가 실패해 둘 다 남던 것).
            # 옮긴 뒤 바뀐 칸이 있으면 그것만 고친다. 옮기기를 못 하는 일정이면(남이 만든 일정 등)
            # 예전처럼 새로 넣고 옛것을 지운다(반복 일정은 옮기지 못하게 막아 두었다).
            try:
                moved = google_client.move_event(self.auth, old["cal_id"], old["id"], v["cal_id"], notify=notify)
            except google_client.GoogleError:
                v.setdefault("new_id", uuid.uuid4().hex)      # 지우기만 실패해 다시 저장해도 둘이 되지 않게(v1.81)
                google_client.save_event(self.auth, v["cal_id"], dict(build_body(v, new=True), id=v["new_id"]),
                                         notify=notify)
                google_client.delete_event(self.auth, old["cal_id"], old["id"])
                return
            v["ev"] = dict(old, cal_id=v["cal_id"], id=moved.get("id") or old["id"])   # 다시 저장하면 '고치기' 만
            body = patch_body(v)
            if set(v.get("attendees") or []) == set(old.get("attendees") or []):
                body.pop("attendees", None)
            if body:
                google_client.save_event(self.auth, v["cal_id"], body,
                                         event_id=moved.get("id") or old["id"], notify=notify)
            return
        if old:
            body = patch_body(v)                 # 바뀐 칸만(v1.57 — 제목만 고쳤는데 HTTP 400 이던 것)
            if set(v.get("attendees") or []) == set(old.get("attendees") or []):
                # 참석자를 그대로 다시 보내면 구글이 그 사람들의 '수락 · 거절' 을 지운다
                body.pop("attendees", None)
            if not body:
                return                           # 바뀐 것이 없다
            google_client.save_event(self.auth, old["cal_id"], body,
                                     event_id=old["id"], notify=notify)
        else:
            # 번호를 미리 정해 보낸다(v1.81) — 구글에는 들어갔는데 답만 못 받은 뒤 다시 저장해도 하나만 남는다
            v.setdefault("new_id", uuid.uuid4().hex)
            google_client.save_event(self.auth, v.get("cal_id") or "primary",
                                     dict(build_body(v, new=True), id=v["new_id"]), notify=notify)

    def _write_task(self, v: dict):
        tk = v.get("task")
        if tk is not None:
            google_client.update_task(self.auth, tk.list_id, tk.id, v["title"],
                                      v.get("description", ""), v["d0"], True)
        else:
            google_client.insert_task(self.auth, "@default", v["title"],
                                      v.get("description", ""), v["d0"])

    def _write_delete(self, info: dict):
        ev, tk = info.get("ev"), info.get("task")
        if ev:
            eid = ev.get("recurring_id") if info.get("all") and ev.get("recurring_id") else ev["id"]
            google_client.delete_event(self.auth, ev["cal_id"], eid)
        elif tk is not None:
            google_client.delete_task(self.auth, tk.list_id, tk.id)

    def _run_write(self, fn, arg, ok_text: str):
        self.lbl_state.setText("저장하는 중…")
        redo = arg if fn in (self._write_event, self._write_task) else None

        def worker():
            try:
                fn(arg)
                self.sig_wrote.emit("", ok_text, None)
            except Exception as e:
                self.sig_wrote.emit(str(e) or "저장하지 못했습니다", "", redo)

        threading.Thread(target=worker, daemon=True).start()

    def _on_wrote(self, err: str, ok_text: str, redo=None):
        self.reload(force=True)
        if err:
            self.lbl_state.setText("저장 실패")
            QMessageBox.warning(None, "바탕화면 캘린더",
                                err + ("\n\n방금 쓴 내용으로 창을 다시 엽니다." if redo else ""))
            if redo and self._connected():
                self._reopen(redo)
            return
        self.lbl_state.setText(ok_text)
        self.changed.emit()

    def _reopen(self, v: dict):
        """저장하지 못한 내용으로 편집 창을 다시 연다(v1.81) — 다시 치지 않게."""
        if v.get("kind") == "task":
            self._open_quick(v, self.mapToGlobal(QPoint(self.width() // 2, self.height() // 3)))
        else:
            self.open_full(v)

    # ---- 설정 · 끄기 ----
    def open_settings(self):
        dlg = DeskSettings(self)
        self._keep(dlg)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def turn_off(self):
        self.prefs["on"] = False
        self.prefs["picked"] = True
        save_prefs(self.prefs)
        self.hide()
        self.turned_off.emit()

    def turn_on(self):
        self.prefs["on"] = True
        self.prefs["picked"] = True
        save_prefs(self.prefs)
        self.show()

    def shutdown(self):
        if self._save_timer.isActive():
            self._save_timer.stop()
            self._save_geom()
        for w in list(self._editors):
            try:
                w.close()
            except RuntimeError:
                pass
        self._refresh.stop()
        self._clock.stop()
        self.close()
