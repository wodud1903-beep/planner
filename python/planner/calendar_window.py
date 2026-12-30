"""구글 캘린더 창 — 월 달력을 보고 날짜를 클릭해 일정을 추가·수정·삭제.

- 달력(월 보기)에 일정이 있는 날을 굵게 표시
- 날짜 클릭 → 그 날의 일정 목록 표시
- 날짜 더블클릭 또는 [이 날짜에 일정 추가] → 구글 캘린더에 바로 등록(쓰기)
- 아래 목록에서 일정 더블클릭 또는 [수정]/[삭제] → 기존 일정 편집
- [브라우저에서 열기] → 실제 구글 캘린더 웹으로 이동
"""

from __future__ import annotations

import threading
import time as _clock
import uuid
import webbrowser
from datetime import date, datetime, time, timedelta

from PySide6.QtCore import QDate, QEvent, QRect, QSize, Qt, QTime, QTimer, Signal
from PySide6.QtGui import (
    QColor, QFont, QFontMetrics, QGuiApplication, QPainter,
    QTextCharFormat)
from PySide6.QtWidgets import (
    QCalendarWidget, QCheckBox, QComboBox, QDateEdit, QDialog, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu,
    QMessageBox, QPushButton, QSizePolicy, QSplitter, QTableView, QTimeEdit, QToolTip,
    QVBoxLayout, QWidget,
)

from . import config, followup, google_client, holiday, searchcombo, theme


class EventCalendar(QCalendarWidget):
    """월 달력 각 칸에 날짜 + 그 날의 일정명을 함께 그리는 캘린더.

    구글 캘린더처럼 클릭하지 않아도 일정이 칸 안에 보인다.
    """

    DAY_PT = 11        # 날짜 숫자 (예전 9pt 는 색이 연해 보였다)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._by_date: dict = {}   # date -> [(timetext, summary), ...]
        self._cells: dict = {}     # date -> 마지막으로 그린 칸(뷰포트 좌표) — 풍선 도움말용
        self.setGridVisible(True)
        self.setVerticalHeaderFormat(QCalendarWidget.NoVerticalHeader)
        self.setHorizontalHeaderFormat(QCalendarWidget.ShortDayNames)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.apply_colors()
        # 칸이 좁아 일정 이름이 잘리거나 '+N건' 으로 접히면, 마우스를 올렸을 때
        # 그날 일정을 전부 풍선으로 보여 준다(v1.35). 달력 안의 표(뷰포트)가 받는다.
        self._view = self.findChild(QTableView)
        if self._view is not None:
            self._view.viewport().installEventFilter(self)
        # 달을 넘기면 지난달 칸 자리는 버린다(같은 자리에 다른 날짜가 그려진다)
        self.currentPageChanged.connect(lambda _y, _m: self._cells.clear())

    def tip_for(self, d: date) -> str:
        """그날 일정 전부 — 풍선 도움말 글(없으면 빈 글)."""
        evs = self._by_date.get(d, [])
        if not evs:
            return ""
        head = f"{d:%m-%d} ({config.kdow(d)}) 일정 {len(evs)}건"
        lines = [(tm + "  " if tm else "종일  ") + summ for tm, summ in evs]
        return head + "\n" + "\n".join(lines)

    def date_at(self, pos) -> date | None:
        for d, r in reversed(list(self._cells.items())):     # 나중에 그린 칸이 이긴다
            if r.contains(pos):
                return d
        return None

    def eventFilter(self, obj, ev):      # noqa: N802
        if (self._view is not None and obj is self._view.viewport()
                and ev.type() == QEvent.ToolTip):
            d = self.date_at(ev.pos())
            tip = self.tip_for(d) if d else ""
            if tip:
                QToolTip.showText(ev.globalPos(), tip, self._view.viewport())
            else:
                QToolTip.hideText()
            return True
        return super().eventFilter(obj, ev)

    def apply_colors(self):
        """맨 윗줄 요일 이름도 칸 안의 날짜와 같은 색·굵기로 맞춘다.

        여기를 안 맞추면 '토' 는 연한데 그 아래 토요일 날짜만 진해서 따로 논다.
        테마를 바꾸면 다시 불러야 한다(창의 apply_theme 이 부른다).
        """
        for day, key in ((Qt.Saturday, "day_sat"), (Qt.Sunday, "day_sun"),
                         (Qt.Monday, "text"), (Qt.Tuesday, "text"),
                         (Qt.Wednesday, "text"), (Qt.Thursday, "text"),
                         (Qt.Friday, "text")):
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(theme.c(key)))
            fmt.setFontWeight(QFont.Bold)
            self.setWeekdayTextFormat(day, fmt)

    def set_events(self, by_date: dict):
        self._by_date = by_date or {}
        self.updateCells()

    def chip_bg(self, i: int) -> str:
        """한 칸에 일정이 여러 개면 색을 번갈아 써 서로 구분되게 한다.

        오른쪽 일정 목록도 이 색을 쓴다(창 쪽에서 부른다) — 그래서 공개 이름이다.
        """
        pal = theme.chip_colors()
        return pal[i % len(pal)]

    def paintCell(self, painter, rect, qd):  # noqa: N802
        d = date(qd.year(), qd.month(), qd.day())
        self._cells.pop(d, None)
        self._cells[d] = QRect(rect)
        today = date.today()
        in_month = (qd.month() == self.monthShown() and qd.year() == self.yearShown())
        selected = (qd == self.selectedDate())

        painter.save()
        # 배경
        if selected:
            bg = QColor(theme.c("select_bg"))
        elif d == today:
            bg = QColor(theme.c("today"))
        else:
            bg = QColor(theme.c("panel_bg") if in_month else theme.c("window_bg"))
        painter.fillRect(rect, bg)
        # 칸 테두리
        painter.setPen(QColor(theme.c("grid")))
        painter.drawRect(rect.adjusted(0, 0, -1, -1))

        # 날짜 숫자 (일요일·공휴일(대체공휴일 포함)=빨강, 토=파랑)
        dow = qd.dayOfWeek()  # 1=월 .. 7=일
        # 색을 박아 두면 테마를 못 따라간다 — 다크에서 3.6:1 까지 떨어졌었다
        if dow == 7 or holiday.is_holiday(d):
            numcol = QColor(theme.c("day_sun"))
        elif dow == 6:
            numcol = QColor(theme.c("day_sat"))
        else:
            numcol = QColor(theme.c("text"))
        if not in_month:
            numcol = QColor(theme.c("subtext"))
        f = painter.font()
        # ⚠️ 9pt 보통 글씨로는 빨강·파랑이 연해 보여 공휴일이 잘 구분되지 않았다.
        #    색만 진하게 해서는 모자란다 — 획이 얇으면 색도 같이 옅어 보인다.
        #    이번 달 날짜만 굵게 해서 지난달·다음달과도 한눈에 갈린다.
        f.setPointSize(self.DAY_PT)
        f.setBold(in_month)
        painter.setFont(f)
        num_h = painter.fontMetrics().height()
        painter.setPen(numcol)
        painter.drawText(rect.adjusted(5, 2, -4, 0), Qt.AlignLeft | Qt.AlignTop,
                         str(qd.day()))

        # 일정명 — 색칠한 띠(칩) 위에 굵은 글씨로. 날짜 숫자와 확실히 구분된다.
        evs = self._by_date.get(d, [])
        if evs:
            fe = painter.font()
            fe.setPointSize(8)
            fe.setBold(True)
            painter.setFont(fe)
            fm = painter.fontMetrics()
            # 칩 여백은 최소로 — 칸에 들어가는 일정 수가 예전보다 줄면 안 된다
            chip_h = fm.height() + 2
            line_h = chip_h + 1
            # 숫자 높이에서 시작 자리를 잡는다. 20 으로 박아 두면 날짜 글씨를
            # 키웠을 때 칩이 숫자를 파고든다.
            top = rect.top() + num_h + 2
            avail = rect.height() - (num_h + 4)
            maxlines = max(0, avail // line_h)
            shown = evs if len(evs) <= maxlines else evs[:max(0, maxlines - 1)]

            painter.setRenderHint(QPainter.Antialiasing, True)
            for i, (tm, summ) in enumerate(shown):
                label = (tm + " " if tm else "") + summ
                y = top + i * line_h
                box = QRect(rect.left() + 3, y, rect.width() - 7, chip_h)
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(self.chip_bg(i)))
                painter.drawRoundedRect(box, 4, 4)
                painter.setPen(QColor(theme.c("chip_text")))
                painter.drawText(box.adjusted(5, 0, -4, 0),
                                 Qt.AlignLeft | Qt.AlignVCenter,
                                 fm.elidedText(label, Qt.ElideRight, box.width() - 9))
            painter.setBrush(Qt.NoBrush)
            if len(evs) > maxlines and maxlines >= 1:
                more = f"+{len(evs) - len(shown)}건"
                painter.setPen(QColor(theme.c("accent")))
                painter.drawText(rect.left() + 5, top + len(shown) * line_h,
                                 rect.width() - 9, line_h,
                                 Qt.AlignLeft | Qt.AlignVCenter, more)
        painter.restore()


class AddEventDialog(QDialog):
    """일정 추가 / 수정 공용.

    event 를 주면 '수정' 모드가 된다. 다른 캘린더로 옮기는 것은 구글에서 별도
    move 요청이라 수정 모드에서는 캘린더 선택을 잠근다(제목·날짜·시각만 바꾼다).
    fill — 저장이 실패해 다시 열 때, 방금 쓴 내용(values() 꼴)(v1.81).
    """

    def __init__(self, day: date, calendars: list[dict], parent=None, event=None, fill=None):
        super().__init__(parent)
        self.edit_mode = event is not None
        self.setWindowTitle(("일정 수정 · " if self.edit_mode else "일정 추가 · ")
                            + f"{day:%Y-%m-%d} ({config.kdow(day)})")
        self.setMinimumWidth(380)
        self.day = day
        form = QFormLayout(self)

        self.ed_title = QLineEdit()
        form.addRow("제목", self.ed_title)

        self.cmb_cal = QComboBox()
        searchcombo.install(self.cmb_cal)
        for c in calendars:
            label = ("★ " if c["primary"] else "") + c["name"]
            self.cmb_cal.addItem(label, c["id"])
        form.addRow("캘린더", self.cmb_cal)

        # 수정할 때 날짜도 옮길 수 있어야 한다(하루 밀린 일정을 고치는 일이 잦다)
        self.de_day = QDateEdit()
        self.de_day.setCalendarPopup(True)
        self.de_day.setDisplayFormat("yyyy-MM-dd")
        self.de_day.setDate(QDate(day.year, day.month, day.day))
        form.addRow("날짜", self.de_day)

        self.chk_allday = QCheckBox("종일")
        self.chk_allday.setChecked(True)
        self.chk_allday.toggled.connect(lambda on: self.dt_time.setEnabled(not on))
        form.addRow(self.chk_allday)

        self.dt_time = QTimeEdit()
        self.dt_time.setDisplayFormat("HH:mm")
        self.dt_time.setTime(QTime(9, 0))
        self.dt_time.setEnabled(False)
        form.addRow("시각", self.dt_time)

        if self.edit_mode:
            # 화면에만 붙인 '[지점] ' 은 떼고 연다 — 그대로 저장하면 꼬리표가 구글에 쌓였다(v1.81)
            self.ed_title.setText(google_client.plain_title(event))
            self.chk_allday.setChecked(not event.has_time)
            if event.has_time:
                self.dt_time.setTime(QTime(event.start.hour, event.start.minute))
            idx = self.cmb_cal.findData(event.cal_id)
            if idx >= 0:
                self.cmb_cal.setCurrentIndex(idx)
            self.cmb_cal.setEnabled(False)
            self.cmb_cal.setToolTip("수정할 때는 다른 캘린더로 옮길 수 없습니다.")
            last = google_client.ev_days(event)[1]
            if last != event.start.date():
                self.lbl_span = QLabel(f"~ {last:%m-%d}({config.kdow(last)})"
                                       + (f" {event.end:%H:%M}" if event.has_time else "")
                                       + " 까지 이어지는 일정 — 날짜를 옮겨도 길이는 그대로입니다.")
                self.lbl_span.setWordWrap(True)
                form.addRow(self.lbl_span)
        if fill:
            self.ed_title.setText(fill["title"])
            idx = self.cmb_cal.findData(fill.get("calendar_id"))
            if idx >= 0:
                self.cmb_cal.setCurrentIndex(idx)
            fd = fill["day"]
            self.de_day.setDate(QDate(fd.year, fd.month, fd.day))
            self.chk_allday.setChecked(bool(fill["all_day"]))
            self.dt_time.setTime(QTime(fill["time"].hour, fill["time"].minute))

        row = QHBoxLayout()
        row.addStretch()
        ok = QPushButton("저장" if self.edit_mode else "추가")
        ok.setDefault(True)
        ok.clicked.connect(self._ok)
        cancel = QPushButton("취소")
        cancel.clicked.connect(self.reject)
        row.addWidget(ok)
        row.addWidget(cancel)
        form.addRow(row)

    def _ok(self):
        if not self.ed_title.text().strip():
            QMessageBox.information(self, config.APP_NAME, "제목을 입력하세요.")
            return
        self.accept()

    def values(self):
        t = self.dt_time.time()
        qd = self.de_day.date()
        return {
            "title": self.ed_title.text().strip(),
            "calendar_id": self.cmb_cal.currentData(),
            "all_day": self.chk_allday.isChecked(),
            "time": time(t.hour(), t.minute()),
            "day": date(qd.year(), qd.month(), qd.day()),
        }


def keep_span(ev, new_day: date, all_day: bool, new_time=None) -> tuple:
    """일정을 고칠 때 원래 길이를 지키는 끝 → (end_time, end_day). 모르면 (None, None).

    v1.64.1 — 예전엔 끝을 몰라 고치기만 하면 '시작+1시간'(시간 일정) · '그날 하루'(종일)로 줄었다
    (3시간 회의 제목만 고쳐도 1시간, 3일 휴가가 하루). 종일 ↔ 시간 일정을 바꾸면 예전처럼 기본 길이.
    """
    end = getattr(ev, "end", None)
    if end is None or ev.start is None:
        return None, None
    old_all_day = not ev.has_time
    if all_day and old_all_day:
        days = (end.date() - ev.start.date()).days          # 구글의 종일 끝은 '마지막 날 다음 날'
        if days <= 1:
            return None, None
        return None, new_day + timedelta(days=days - 1)
    if not all_day and not old_all_day and new_time is not None:
        try:
            dur = end - ev.start
        except TypeError:
            return None, None
        if dur <= timedelta(0):
            return None, None
        new_end = datetime(new_day.year, new_day.month, new_day.day,
                           new_time.hour, new_time.minute) + dur
        return new_end.time(), new_end.date()
    return None, None


PENDING_GRACE_SEC = 60   # 서버 반영이 늦어도 이 시간까지는 방금 추가한 일정을 유지
FRESH_SEC = 20           # 다시 열 때 이보다 오래된 것이면 새로 받는다(v1.81)
MONTH_SEC = 300          # 넘겨 본 달을 다시 받는 간격


def month_window(y: int, m: int) -> tuple[date, date]:
    """그 달을 볼 때 받을 [시작, 끝) — 앞달 1일 ~ 다음다음 달 1일(달력 칸의 앞뒤 자투리까지 덮는다)."""
    def first(yy, mm):
        k = yy * 12 + (mm - 1)
        return date(k // 12, k % 12 + 1, 1)
    return first(y, m - 1), first(y, m + 2)


def clock_text(t: datetime) -> str:
    return f"{'오전' if t.hour < 12 else '오후'} {t.hour % 12 or 12}:{t.minute:02d}"


class CalendarWindow(QWidget):
    sig_events = Signal(object, str, int, object)   # (list[CalEvent]|None, error, 조회시작 epoch, 조회 정보)
    sig_cals = Signal(object)               # list[dict]
    sig_added = Signal(object, object, str)  # (임시기록, 실제 CalEvent|None, error)
    sig_changed = Signal(str, str)           # (error, 성공 메시지) — 수정/삭제 결과

    desk_toggled = Signal(bool)          # [캘린더 위젯 사용] (v1.43)

    def __init__(self, auth: google_client.GoogleAuth, parent=None):
        super().__init__(parent)
        self.auth = auth
        self.calendars: list[dict] = []
        self.events: list[google_client.CalEvent] = []
        self._marked: list[QDate] = []
        # 아직 서버 반영이 확인되지 않은(방금 추가한) 일정
        self._pending: list[dict] = []
        self._epoch = 0
        self._adding = False       # 일정 하나가 아직 구글로 올라가는 중인가
        self._req = 0              # 마지막으로 보낸 조회 번호 — 늦게 온 옛 답은 버린다(v1.81)
        self._got: dict = {}       # (해, 달) -> 받은 때(monotonic)
        self._stamp: datetime | None = None      # 마지막으로 제대로 받은 때
        self._shown_once = False
        self._warned = False
        self._retry: tuple | None = None         # 저장이 실패하면 다시 열 (일정|None, 쓴 내용)

        self.setWindowTitle("구글 캘린더")
        # ⚠️ **따로 뜨는 창**이다. parent 를 주면서 이 깃발을 안 켜면 그냥 자식
        #    위젯이 되어 메인 창 안쪽에 갇힌다 — 메인 창보다 넓게 만들어도
        #    넘치는 만큼(오른쪽 일정 열이 딱 그만큼이다) 소리 없이 잘려서,
        #    손으로 메인 창을 넓혀야 일정이 나타났다.
        #    parent 는 그대로 둔다: 설정(cal_side_w)·고객 이동에 쓰고,
        #    메인 창을 닫으면 이 창도 같이 닫힌다.
        self.setWindowFlag(Qt.Window, True)
        self.setWindowIcon(parent.windowIcon() if parent else self.windowIcon())
        self._open_own_size()
        # 뒤 창이 비치지 않도록 불투명 배경 + 스타일 배경 적용
        self.setObjectName("calwin")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(f"#calwin{{background:{theme.c('window_bg')};}}")

        v = QVBoxLayout(self)
        v.setContentsMargins(8, 8, 8, 8)
        v.setSpacing(6)
        top = QHBoxLayout()
        # ⚠️ [이 날짜에 일정 추가]·[선택 일정 수정]·[선택 일정 삭제] 단추는 없앴다.
        #    셋 다 '먼저 고르고 위에서 누른다' 는 두 동작이라, 마우스로 바로
        #    하는 편이 빠르다. 지금은 이렇게 한다:
        #      · 달력의 날짜를 더블클릭 → 그 날에 일정 추가
        #      · 오른쪽 목록에서 더블클릭 → 수정
        #      · 오른쪽 목록에서 오른쪽 버튼 → 추가·수정·삭제·해당 고객으로 이동
        #    그래서 아래 안내를 한 줄 둔다 — 단추가 없어지면 할 수 있는 일도
        #    같이 안 보이게 되기 때문이다.
        self.lbl_hint = QLabel("날짜를 더블클릭하면 일정 추가 · "
                               "오른쪽 목록에서 마우스 오른쪽 버튼으로 수정·삭제")
        self.lbl_hint.setStyleSheet(self._hint_css())
        # [캘린더 위젯 사용] 이 더해져(v1.43) 줄이 길어졌다. 안내 글은 남는 폭을 다 받아 **한 줄로** 보이고
        # (v1.45 — 줄바꿈을 켰더니 단어마다 한 줄씩 세로로 늘어섰다), 아주 좁은 화면에서만 잘린다(풀 글은 풍선 도움말).
        self.lbl_hint.setWordWrap(False)
        self.lbl_hint.setMinimumWidth(80)
        self.lbl_hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.lbl_hint.setToolTip(self.lbl_hint.text())
        self.btn_refresh = QPushButton("새로고침")
        # '불러오는 중…' 으로 글자가 길어져도 잘리지 않게 폭을 미리 잡아 둔다
        self.btn_refresh.setMinimumWidth(110)
        self.btn_refresh.clicked.connect(lambda: self.reload())
        self.lbl_stamp = QLabel("")              # '오전 9:12 기준' — 지금 보는 것이 언제 것인가(v1.81)
        self.lbl_stamp.setObjectName("calStamp")
        # 바탕화면 캘린더(v1.43 — 지점장: "브라우저에서 열기 왼쪽에 캘린더 위젯 사용 버튼") — 켜면 PC 를 켤 때
        # 일정관리기와 함께 바탕화면에 뜬다. 모니터 · 테마는 위젯의 ⚙ 설정에서.
        self.btn_desk = QPushButton("캘린더 위젯 사용")
        self.btn_desk.setCheckable(True)
        self.btn_desk.setToolTip("바탕화면에 달력 위젯을 띄웁니다 — 켜 두면 PC 를 켤 때 함께 뜹니다.\n"
                                 "모니터 · 테마 · 보일 캘린더는 위젯의 ⚙ 설정에서 고릅니다.")
        self.btn_desk.toggled.connect(self._desk_btn)
        self.btn_web = QPushButton("브라우저에서 열기")
        self.btn_web.clicked.connect(lambda: webbrowser.open("https://calendar.google.com/"))
        self.btn_close = QPushButton("닫기")
        self.btn_close.clicked.connect(self.close)
        top.addWidget(self.btn_refresh)
        top.addWidget(self.lbl_stamp)
        top.addSpacing(10)
        top.addWidget(self.lbl_hint, 1)
        top.addWidget(self.btn_desk)
        top.addWidget(self.btn_web)
        top.addWidget(self.btn_close)
        v.addLayout(top)

        self.cal = EventCalendar()
        self.cal.clicked.connect(self._on_day_selected)
        self.cal.activated.connect(lambda _d: self._add_for_selected())
        # 달을 넘기면 그 달을 받는다(v1.81) — 예전엔 늘 오늘 −31 ~ +62일뿐이라, 먼 달은 일정이 있어도
        # 빈 달로 보이고 거기에 넣은 일정이 1분 뒤 화면에서 사라졌다. 휠로 휙휙 넘길 때는 멈춘 달만.
        self._page_timer = QTimer(self)
        self._page_timer.setSingleShot(True)
        self._page_timer.setInterval(250)
        self._page_timer.timeout.connect(self._page_settled)
        self.cal.currentPageChanged.connect(lambda _y, _m: self._page_timer.start())

        # 그 날의 일정은 **오른쪽 한 열**에 세운다.
        # 예전엔 달력 아래에 높이 120px 로 눕혀 뒀는데, 그러면 세 건만 넘어도
        # 스크롤해야 했고 고객 이름이 긴 건(주식회사 …)은 옆으로 잘렸다.
        side = QWidget()
        sv = QVBoxLayout(side)
        sv.setContentsMargins(8, 0, 0, 0)
        sv.setSpacing(4)
        self.lbl_day = QLabel("날짜를 선택하면 그 날의 일정이 여기에 보입니다")
        # 배경색과 글자색이 겹쳐 안 보이는 문제 방지 → 색을 명시적으로 지정
        self.lbl_day.setStyleSheet(self._day_label_css())
        self.lbl_day.setWordWrap(True)
        sv.addWidget(self.lbl_day)
        self.lst = QListWidget()
        # 아래 좁은 칸이 아니라 오른쪽 한 열이 됐으니 줄을 띄워 읽기 좋게 한다
        self.lst.setSpacing(2)
        self.lst.setWordWrap(True)
        self.lst.itemDoubleClicked.connect(lambda _i: self._edit_selected())
        self.lst.setContextMenuPolicy(Qt.CustomContextMenu)
        self.lst.customContextMenuRequested.connect(self._list_menu)
        sv.addWidget(self.lst, 1)

        self.split = QSplitter(Qt.Horizontal)
        self.split.addWidget(self.cal)
        self.split.addWidget(side)
        self.split.setStretchFactor(0, 1)    # 넓어지면 달력이 가져간다
        self.split.setStretchFactor(1, 0)
        self.split.setChildrenCollapsible(False)   # 끌어서 아예 없애지는 못하게
        v.addWidget(self.split, 1)
        # 사람이 끌어 정한 폭을 기억한다. 값이 없으면 오른쪽 340px.
        QTimer.singleShot(0, self._restore_split)

        self.sig_events.connect(self._on_events)
        self.sig_cals.connect(self._on_cals)
        self.sig_added.connect(self._on_added)
        self.sig_changed.connect(self._on_changed)
        self.apply_theme()

        # 체감 속도 향상: 메인 창이 이미 받아둔 일정으로 즉시 화면을 그린다.
        seed = getattr(parent, "cal_events", None) if parent is not None else None
        if seed:
            self.events = list(seed)
            self._redraw()

        # 창이 먼저 뜨고 나서(다음 이벤트 루프 틱) 백그라운드 로딩 → 여는 순간 멈춤 방지
        QTimer.singleShot(0, self.reload)

    # ---- 제 크기로 열기 ----
    DEFAULT_W, DEFAULT_H = 1440, 920   # 달력 1100 + 오른쪽 일정 열 340

    def _desk_btn(self, on: bool):
        self.btn_desk.setText("캘린더 위젯 사용 중 ✓" if on else "캘린더 위젯 사용")
        self.desk_toggled.emit(on)

    def set_desk_on(self, on: bool):
        """앱이 위젯 상태를 알려 줄 때(트레이에서 껐을 때 등) — 신호는 다시 보내지 않는다."""
        self.btn_desk.blockSignals(True)
        self.btn_desk.setChecked(on)
        self.btn_desk.setText("캘린더 위젯 사용 중 ✓" if on else "캘린더 위젯 사용")
        self.btn_desk.blockSignals(False)

    def _open_own_size(self):
        """메인 창 크기와 상관없이 제 크기로, 화면 가운데에 뜬다.

        달력이 눌리면 칸 안의 일정명이 먼저 잘리므로 달력 쪽에 1100px 은 남긴다.
        화면이 그보다 작으면 화면에 맞춘다.
        """
        avail = self._avail()
        w = min(self.DEFAULT_W, avail.width())
        h = min(self.DEFAULT_H, avail.height())
        self.resize(w, h)
        self.move(avail.left() + (avail.width() - w) // 2,
                  avail.top() + (avail.height() - h) // 2)

    def _avail(self):
        """이 창이 뜰 화면의 작업 영역. 여러 화면을 쓰면 부모가 있는 화면."""
        scr = None
        p = self.parent()
        if p is not None:
            scr = p.screen()
        if scr is None:
            scr = self.screen() or QGuiApplication.primaryScreen()
        return scr.availableGeometry()

    # ---- 좌우 폭 기억 ----
    def _restore_split(self):
        """정해 둔 좌우 폭을 되살린다. 없으면 오른쪽 340px."""
        want = 0
        try:
            want = int(getattr(self.parent(), "settings", None).cal_side_w or 0)
        except Exception:
            want = 0
        total = max(self.split.width(), 600)
        side = want if 240 <= want <= total - 400 else 340
        self.split.setSizes([total - side, side])
        self.split.splitterMoved.connect(lambda *_a: self._remember_split())

    def _remember_split(self):
        st = getattr(self.parent(), "settings", None)
        if st is None:
            return
        sizes = self.split.sizes()
        if len(sizes) == 2 and sizes[1] > 0:
            st.cal_side_w = int(sizes[1])
            try:
                st.save()
            except Exception:
                pass

    # ---- 오른쪽 목록 우클릭 ----
    def _list_menu(self, pos):
        """오른쪽 목록의 마우스 오른쪽 버튼 — 추가·수정·삭제·고객으로 이동."""
        item = self.lst.itemAt(pos)
        if item is not None:
            self.lst.setCurrentItem(item)
        ev = item.data(Qt.UserRole) if item else None
        menu, acts = self._menu_for(ev)
        picked = menu.exec(self.lst.viewport().mapToGlobal(pos))
        if picked is None:
            return
        if picked is acts["add"]:
            self._add_for_selected()
        elif picked is acts["edit"]:
            self._edit_selected()
        elif picked is acts["del"]:
            self._delete_selected()
        elif picked is acts["go"]:
            self._goto_customer(ev)

    def _menu_for(self, ev):
        """그 메뉴를 **만들기만** 한다. 띄우는 것은 _list_menu 가 한다.

        위 단추들을 없앴으므로 여기가 유일한 길이다. 그래서 일정이 없는 빈
        자리에서 눌러도 [~일에 일정 추가] 는 늘 켜 둔다.

        ⚠️ 만드는 일과 띄우는 일을 갈라 둔다. 한 덩어리로 두면 검사에서 메뉴가
           뜬 채 영영 멈춘다(QMenu.exec 은 모달이다) — 실제로 그렇게 걸렸다.
        """
        menu = QMenu(self)
        qd = self.cal.selectedDate()
        acts = {"add": menu.addAction(f"{qd.month()}월 {qd.day()}일에 일정 추가")}
        menu.addSeparator()
        acts["edit"] = menu.addAction("일정 수정")
        acts["del"] = menu.addAction("일정 삭제")
        menu.addSeparator()
        acts["go"] = menu.addAction("해당 일정으로 이동")
        acts["edit"].setEnabled(ev is not None)
        acts["del"].setEnabled(ev is not None)
        # 고객과 이어지는 일정일 때만 켠다 — 눌러 놓고 '아무 일도 안 난다' 가
        # 제일 나쁘다.
        acts["go"].setEnabled(bool(ev) and bool(self._customer_name_of(ev)))
        return menu, acts

    def _customer_name_of(self, ev) -> str:
        """일정 제목에서 고객명. 고객과 안 이어진 일정이면 ''.

        두 가지를 본다 — 둘 다 followup 이 만들거나 읽는 모양이다.
          "[출고 1개월] 홍길동"   팔로업 할일이 캘린더에 올라간 것
          "홍길동 출고"           출고일을 정할 때 자동으로 만든 것
        """
        title = google_client.plain_title(ev)
        name = followup.followup_name(title)
        if name:
            return name
        keyword = "출고"
        st = getattr(self.parent(), "settings", None)
        if st is not None:
            keyword = (getattr(st, "follow_keyword", "") or "출고").strip() or "출고"
        return followup.extract_customer_name(title, keyword)

    def _goto_customer(self, ev):
        """그 고객의 출고정보(고객 수정 창)를 연다."""
        name = self._customer_name_of(ev)
        parent = self.parent()
        if not name or parent is None or not hasattr(parent, "open_customer_by_name"):
            QMessageBox.information(
                self, config.APP_NAME,
                "이 일정은 고객과 이어져 있지 않습니다.\n"
                "'<고객명> 출고' 나 '[출고 1개월] <고객명>' 형태의 일정에서만 됩니다.")
            return
        parent.open_customer_by_name(name, self)

    def resizeEvent(self, e):          # noqa: N802
        super().resizeEvent(e)
        self._clamp_split()

    def _clamp_split(self):
        """창이 줄어도 오른쪽 열이 사라지지 않게 잡아 둔다."""
        if not hasattr(self, "split"):
            return
        total = self.split.width()
        if total < 400:
            return
        sizes = self.split.sizes()
        if len(sizes) != 2:
            return
        side = min(max(sizes[1], 240), max(240, total - 400))
        if abs(side - sizes[1]) > 1:
            self.split.setSizes([total - side, side])

    def goto_date(self, d: date):
        """그 날짜로 달력을 옮기고 아래에 그 날 일정을 펼친다."""
        if d is None:
            return
        qd = QDate(d.year, d.month, d.day)
        self.cal.setSelectedDate(qd)
        self.cal.setCurrentPage(d.year, d.month)
        self._on_day_selected(qd)
        if self.lst.count():
            self.lst.setCurrentRow(0)      # 바로 [수정]/[삭제] 를 누를 수 있게

    # ---- 오른쪽 목록 글씨 ----
    LIST_PT = 12        # 기본 글씨보다 한 단계 크게 — 멀리서도 읽힌다

    def _hint_css(self) -> str:
        return f"color:{theme.c('subtext')};background:transparent;"

    def _day_label_css(self) -> str:
        # 배경색과 글자색이 겹쳐 안 보이는 문제 방지 → 색을 명시적으로 지정
        return (f"font-weight:bold;font-size:{self.LIST_PT}pt;"
                f"background:transparent;color:{theme.c('text')};padding:2px 0 4px;")

    def _list_font(self, bold: bool = True):
        f = self.font()
        f.setPointSize(self.LIST_PT)
        f.setBold(bold)
        return f

    def _list_row_h(self) -> int:
        """글씨 크기에 맞춘 줄 높이. 띠(라벨색)가 글자에 붙지 않게 여백을 준다."""
        return QFontMetrics(self._list_font()).height() + 12

    def apply_theme(self):
        """다크/라이트 전환 시 창 배경·글자색을 현재 테마로 갱신."""
        self.setStyleSheet(f"#calwin{{background:{theme.c('window_bg')};}}")
        self.lbl_day.setStyleSheet(self._day_label_css())
        self.lbl_hint.setStyleSheet(self._hint_css())
        self._paint_stamp()
        self.cal.apply_colors()
        self.cal.updateCells()
        # 목록의 라벨색도 테마 색이다 — 같이 다시 칠한다
        self._on_day_selected(self.cal.selectedDate())

    def _redraw(self):
        """달력 칸 + 아래 목록을 현재 self.events 기준으로 다시 그린다."""
        self._mark_dates()
        self._on_day_selected(self.cal.selectedDate())

    # ---- 로드 ----
    def showEvent(self, e):            # noqa: N802
        """닫았다 다시 열면 새로 받는다(v1.81) — 예전엔 아침에 한 번 열면 하루 종일 그 목록이었다."""
        super().showEvent(e)
        if not self._shown_once:
            self._shown_once = True              # 처음은 만들 때 이미 받기로 했다
            return
        old = (datetime.now() - self._stamp).total_seconds() if self._stamp else 1e9
        if old > (MONTH_SEC if e.spontaneous() else FRESH_SEC):
            self.reload()

    def _page_settled(self):
        """넘겨 본 달을 아직 안 받았거나 받은 지 오래면 받는다."""
        key = (self.cal.yearShown(), self.cal.monthShown())
        t = self._got.get(key)
        if t is None or _clock.monotonic() - t > MONTH_SEC:
            self.reload()

    def reload(self):
        """보이는 달(앞뒤 한 달씩 함께)을 새로 받는다."""
        self.btn_refresh.setEnabled(False)
        self.btn_refresh.setText("불러오는 중…")
        epoch = self._epoch   # 조회 '시작' 시점의 세대
        self._req += 1
        y, m = self.cal.yearShown(), self.cal.monthShown()
        start, end = month_window(y, m)
        info = {"req": self._req, "start": start, "end": end, "month": (y, m), "failed": []}

        def worker():
            # 1) 화면에 바로 필요한 '일정'을 먼저 조회 → 체감 속도 향상
            try:
                evs = google_client.fetch_calendar_events(self.auth, start=start, end=end)
                self.sig_events.emit(evs, "", epoch, info)
            except google_client.PartialResult as pr:
                # 캘린더 몇 개만 못 읽었다 — 받은 만큼은 보여 준다(v1.81, 예전엔 전부 버렸다)
                self.sig_events.emit(pr.data, pr.message, epoch, dict(info, failed=pr.failed))
            except Exception as e:
                self.sig_events.emit(None, str(e), epoch, info)
            # 2) [추가] 대화상자용 캘린더 목록은 뒤이어 조회(표시엔 불필요)
            try:
                cals = google_client.fetch_calendar_list(self.auth)
                self.sig_cals.emit(cals)
            except Exception:
                self.sig_cals.emit([])

        threading.Thread(target=worker, daemon=True).start()

    def _on_cals(self, cals):
        self.calendars = cals or self.calendars      # 한 번 못 받았다고 아는 목록을 비우지 않는다

    def _on_events(self, evs, err, fetch_epoch: int = 0, info=None):
        info = info or {}
        if info.get("req") is not None and info["req"] != self._req:
            return                       # 그사이 다른 달을 받기 시작했다 — 그 답을 기다린다
        self.btn_refresh.setEnabled(True)
        self.btn_refresh.setText("새로고침")
        if evs is None:
            # 이미 메인 창 데이터로 표시 중이면 조용히(모달로 방해하지 않음) — 언제 것인지는 옆 글자가 말한다
            self._paint_stamp("새로 받지 못했습니다")
            if not self.events and not self._warned:
                self._warned = True
                QMessageBox.warning(self, config.APP_NAME, "일정을 불러오지 못했습니다:\n" + err)
            return
        self.events = self._merge_pending(evs, fetch_epoch, info.get("start"), info.get("end"),
                                          info.get("failed") or ())
        self._stamp = datetime.now()
        if info.get("month") and not err:
            now = _clock.monotonic()
            self._got[info["month"]] = now
        self._paint_stamp(f"캘린더 {len(info.get('failed') or [1])}개를 못 읽었습니다" if err else "")
        self._redraw()

    def _paint_stamp(self, warn: str = ""):
        txt = f"{clock_text(self._stamp)} 기준" if self._stamp else ""
        if warn:
            txt = f"⚠ {warn}" + (f" — {txt}" if txt else "")
        self.lbl_stamp.setText(txt)
        self.lbl_stamp.setStyleSheet(
            f"color:{theme.c('status_bad' if warn else 'subtext')};background:transparent;")

    def clear(self):
        """로그아웃 · 계정 바꾸기(v1.81) — 앞 계정의 일정을 남기지 않는다. 오는 중이던 답도 버린다."""
        self._req += 1
        self._epoch += 1
        self.events, self.calendars, self._pending, self._got = [], [], [], {}
        self._stamp, self._retry, self._warned = None, None, False
        self.btn_refresh.setEnabled(True)
        self.btn_refresh.setText("새로고침")
        self._paint_stamp()
        self._redraw()

    def _merge_pending(self, server: list, fetch_epoch: int, start: date | None = None,
                       end: date | None = None, failed=()) -> list:
        """서버 목록 위에, 아직 반영 확인이 안 된 방금 추가한 일정을 얹는다.

        이 조회가 등록보다 먼저 출발했다면(fetch_epoch < epoch) 새 일정이 없는 게
        당연하므로 유지한다 → 추가한 일정이 깜빡 사라졌다 나타나지 않는다.
        start · end — 이번에 받은 구간(v1.81). 그 밖의 일정은 들고 있던 그대로 두고, 못 읽은 캘린더(failed)의
        것도 남긴다(하나를 못 읽었다고 그 일정이 없어진 것처럼 보이지 않게).
        """
        now = datetime.now()
        inside = (lambda e: google_client.ev_overlaps(e, start, end)) if start and end else (lambda e: True)
        mine = [p["ev"] for p in self._pending]
        out = list(server)
        have = {(e.cal_id, e.event_id) for e in server if e.event_id}
        for e in self.events:
            if any(e is m for m in mine) or (e.event_id and (e.cal_id, e.event_id) in have):
                continue
            if (start and end and not inside(e)) or e.cal_id in failed:
                out.append(e)
        alive = []
        for p in self._pending:
            ev = p["ev"]
            if any(s.start == ev.start and s.summary == ev.summary for s in server):
                continue                       # 서버에 실제로 생김 → 임시본 폐기
            if (p["epoch"] == 0 or fetch_epoch < p["epoch"] or now < p["deadline"]
                    or not inside(ev)):
                alive.append(p)
                out.append(ev)
        self._pending = alive
        return sorted(out, key=lambda e: e.start)

    def _days_of(self, ev) -> list:
        """그 일정이 걸친 날들 — 몇 해짜리 일정은 보이는 달 둘레만."""
        first, last = google_client.ev_days(ev)
        if first == last:
            return [first]
        a, b = month_window(self.cal.yearShown(), self.cal.monthShown())
        if (last - first).days > 400:
            first, last = max(first, a), min(last, b)
        return [first + timedelta(days=i) for i in range((last - first).days + 1)]

    def _mark_dates(self):
        # 날짜별 일정명을 달력 칸에 직접 표시하도록 맵 구성 — 여러 날 일정은 걸친 날마다(v1.81)
        by_date: dict = {}
        for ev in sorted(self.events, key=lambda e: e.start):
            for d in self._days_of(ev):
                by_date.setdefault(d, []).append((google_client.day_text(ev, d), ev.summary))
        self.cal.set_events(by_date)

    def _on_day_selected(self, qd: QDate):
        d = date(qd.year(), qd.month(), qd.day())
        # 요일은 한국어로. strftime("%a") 는 로캘을 타서 'Sun' 이 나온다
        # (한국어 프로그램에 영어 요일이 섞여 보였다).
        # config.DAY_NAMES 는 1=일 … 7=토 이고, isoweekday() 는 월=1 … 일=7 이라
        # %7+1 로 자리를 맞춘다.
        dow = config.kdow(d)
        day_evs = sorted([e for e in self.events
                          if google_client.ev_overlaps(e, d, d + timedelta(days=1))],
                         key=lambda e: e.start)
        self.lbl_day.setText(f"{d:%Y-%m-%d} ({dow}) 일정  {len(day_evs)}건")
        self.lst.clear()
        if not day_evs:
            li = QListWidgetItem("(일정 없음) — 달력에서 날짜를 더블클릭하면 추가됩니다")
            li.setFont(self._list_font(bold=False))
            self.lst.addItem(li)
            return
        for i, e in enumerate(day_evs):
            first, last = google_client.ev_days(e)
            span = f"  ({first:%m-%d} ~ {last:%m-%d})" if last != first else ""
            li = QListWidgetItem(f"{google_client.day_text(e, d) or '종일'}  {e.summary}{span}")
            li.setData(Qt.UserRole, e)      # 수정/삭제에 쓸 원본 일정
            # 읽기 좋게 크게, 그리고 달력 칸과 **같은 색**으로 칠한다.
            # ⚠️ 색은 EventCalendar.chip_bg 를 그대로 쓴다. 두 곳이 같은 순서
            #    (e.start 로 정렬)로 도니 달력 칸의 셋째 띠가 목록의 셋째 줄과
            #    같은 색이 된다 — 색을 따로 고르면 이 짝이 어긋난다.
            li.setFont(self._list_font())
            li.setBackground(QColor(self.cal.chip_bg(i)))
            li.setForeground(QColor(theme.c("chip_text")))
            li.setSizeHint(QSize(0, self._list_row_h()))
            self.lst.addItem(li)

    # ---- 수정 / 삭제 ----
    def _selected_event(self):
        li = self.lst.currentItem()
        ev = li.data(Qt.UserRole) if li else None
        if ev is None:
            QMessageBox.information(self, config.APP_NAME,
                                    "아래 목록에서 일정을 먼저 선택하세요.")
            return None
        if not getattr(ev, "event_id", ""):
            QMessageBox.information(
                self, config.APP_NAME,
                "이 일정은 아직 구글에 등록 중이거나 식별할 수 없어\n"
                "수정·삭제할 수 없습니다. [새로고침] 후 다시 시도하세요.")
            return None
        return ev

    def _edit_selected(self, ev=None, fill=None):
        ev = ev or self._selected_event()
        if ev is None:
            return
        cals = self.calendars or [{"id": ev.cal_id or "primary",
                                   "name": "내 캘린더", "primary": True}]
        dlg = AddEventDialog(ev.start.date(), cals, self, event=ev, fill=fill)
        if dlg.exec() != QDialog.Accepted:
            return
        vals = dlg.values()
        self._retry = (ev, vals)          # 저장이 실패하면 이 내용으로 다시 연다(v1.81)
        end_time, end_day = keep_span(ev, vals["day"], vals["all_day"], vals.get("time"))

        def worker():
            try:
                # 메모(description)는 보내지 않는다 — 고치는 칸에 없으니 구글에 있는 그대로 둔다
                google_client.update_event(
                    self.auth, ev.cal_id, ev.event_id, vals["title"], vals["day"],
                    start_time=None if vals["all_day"] else vals["time"],
                    end_time=end_time, end_day=end_day,
                    all_day=vals["all_day"])
                self.sig_changed.emit("", "일정을 수정했습니다.")
            except Exception as e:
                self.sig_changed.emit(str(e), "")
        threading.Thread(target=worker, daemon=True).start()

    def _delete_selected(self):
        ev = self._selected_event()
        if ev is None:
            return
        if QMessageBox.question(
                self, config.APP_NAME,
                f"'{ev.summary}' 일정을 구글 캘린더에서 삭제할까요?\n"
                "삭제하면 휴대폰 등 다른 기기에서도 사라집니다.") != QMessageBox.Yes:
            return

        self._retry = None
        # 화면에서 먼저 지운다 (되돌리기는 실패 응답에서 새로고침으로 처리)
        self.events = [e for e in self.events
                       if getattr(e, "event_id", "") != ev.event_id]
        self._redraw()

        def worker():
            try:
                google_client.delete_event(self.auth, ev.cal_id, ev.event_id)
                self.sig_changed.emit("", "일정을 삭제했습니다.")
            except Exception as e:
                self.sig_changed.emit(str(e), "")
        threading.Thread(target=worker, daemon=True).start()

    def _on_changed(self, err: str, msg: str):
        """수정/삭제 결과 처리 — 어느 쪽이든 서버 기준으로 다시 맞춘다."""
        retry, self._retry = self._retry, None
        self._epoch += 1
        self.reload()
        if err:
            QMessageBox.warning(self, config.APP_NAME, "실패했습니다:\n" + err
                                + ("\n\n방금 쓴 내용으로 창을 다시 엽니다." if retry else ""))
            if retry:
                self._edit_selected(*retry)
            return
        # 본창의 '이번주 일정' · 알람 · 바탕화면 캘린더도 새로 받는다(v1.81)
        fetch = getattr(self.parent(), "fetch_all_async", None)
        if callable(fetch):
            fetch()

    # ---- 추가 ----
    def _add_for_selected(self, fill=None):
        if getattr(self, "_adding", False):
            return                 # 앞의 추가가 아직 올라가는 중이다
        qd = self.cal.selectedDate()
        d = date(qd.year(), qd.month(), qd.day())
        # 캘린더 목록을 아직 못 받았어도 기본 캘린더로 바로 추가할 수 있게 한다
        cals = self.calendars or [{"id": "primary", "name": "내 캘린더", "primary": True}]
        dlg = AddEventDialog(d, cals, self, fill=fill)
        if dlg.exec() != QDialog.Accepted:
            return
        vals = dlg.values()
        # 번호를 미리 정해 보낸다(v1.81) — 구글에는 들어갔는데 답만 못 받은 뒤 다시 저장해도 하나만 남는다
        vals["new_id"] = (fill or {}).get("new_id") or uuid.uuid4().hex
        d = vals["day"]          # 대화상자에서 날짜를 바꿨을 수 있다

        # ── 네트워크보다 먼저 화면에 그린다 (POST 가 오래 걸려도 즉시 보인다) ──
        if vals["all_day"]:
            start, has_time = datetime(d.year, d.month, d.day), False
        else:
            t = vals["time"]
            start, has_time = datetime(d.year, d.month, d.day, t.hour, t.minute), True
        ev = google_client.CalEvent(start=start, has_time=has_time,
                                    summary=vals["title"], uid="")
        pend = {"ev": ev, "epoch": 0, "vals": vals,
                "deadline": datetime.now() + timedelta(seconds=PENDING_GRACE_SEC)}
        self._pending.append(pend)
        self.events = sorted(list(self.events) + [ev], key=lambda e: e.start)
        self._redraw()
        self._adding = True        # 예전엔 [추가] 단추를 잠갔다. 단추가 없어졌으니 깃발로.

        rmin = self._reminder_minutes()

        def worker():
            try:
                real = google_client.insert_event(
                    self.auth, vals["calendar_id"], vals["title"], d,
                    start_time=None if vals["all_day"] else vals["time"],
                    all_day=vals["all_day"], reminder_minutes=rmin, new_id=vals["new_id"])
                self.sig_added.emit(pend, real, "")
            except Exception as e:
                self.sig_added.emit(pend, None, str(e))

        threading.Thread(target=worker, daemon=True).start()

    def _reminder_minutes(self):
        """부모(메인 창) 설정의 구글 캘린더 알림 분. 꺼져 있으면 None."""
        p = self.parent()
        try:
            if p is not None and hasattr(p, "_reminder_minutes"):
                return p._reminder_minutes()
        except Exception:
            pass
        return None

    def _on_added(self, pend, real, err: str):
        """일정 추가 결과 (UI 스레드)."""
        self._adding = False
        if err:
            # 롤백 — 미리 그려 둔 일정을 걷어낸다
            if pend in self._pending:
                self._pending.remove(pend)
            try:
                self.events.remove(pend["ev"])
            except ValueError:
                pass
            self._redraw()
            QMessageBox.warning(self, config.APP_NAME, "일정 추가 실패:\n" + err
                                + "\n\n방금 쓴 내용으로 창을 다시 엽니다.")
            self._add_for_selected(pend.get("vals"))
            return

        self._epoch += 1
        pend["epoch"] = self._epoch
        pend["deadline"] = datetime.now() + timedelta(seconds=PENDING_GRACE_SEC)
        # 서버가 돌려준 실제 일정으로 교체(uid 확보 → 팔로업 중복등록 방지에 도움)
        if real is not None:
            try:
                idx = self.events.index(pend["ev"])
                self.events[idx] = real
            except ValueError:
                pass
            pend["ev"] = real

        # 메인 창의 '이번주 일정'에는 네트워크 없이 바로 꽂아 넣는다
        parent = self.parent()
        if parent is not None and hasattr(parent, "add_optimistic_event"):
            try:
                parent.add_optimistic_event(pend["ev"])
            except Exception:
                pass
        # 서버 기준 재조회는 이 창에서 한 번만 (전체 재조회 2회 → 1회)
        QTimer.singleShot(1500, self.reload)
