"""직원 정산 창(v1.69.0) — 홈페이지 '직원 정산 관리'의 화면을 앱 안 창으로.

  · 직원: 내 정산서(달마다) — 줄 입력 · 프로모션 · 카판결제 · 메모 → 고치면 자동 저장 · [저장] 을 누르면 바로
    저장하면서 '저장완료' 로 올린다(v1.79.0 — 예전 [제출하기]). 관리자가 확정하면 읽기만.
  · 관리자: [정산 현황](달마다 직원별 합계 · 엑셀(CSV) 저장) · [정산서](직원을 골라 보고 고치기 · 지급률 · 책상비 ·
    [확정하기] [확정 해제]) · [직원 관리](이름 · 직급 · 개별 지급률 · 책상비 · 권한 · 사용).
  · 구글 계정 잇기(권한 주기)는 지점장이 회원 목록에서 — GrantDialog.
  · 자동 새로고침(v1.79.0): 창이 떠 있는 동안 서버에 바뀐 것이 있나 저절로 본다 — 직원이 저장하면 관리자 현황에
    바로 보이고, 다른 곳(관리자 · 내 폰)에서 고친 것도 받아 온다. 화면에 고친 것이 남았으면 그것부터 보낸다.
계산은 settle.py(홈페이지 calc.ts 그대로). 서버에 묻는 일은 뒤에서 돌리고 끝나면 화면에 알린다.
일정관리기(planner/settle_view.py)와 업무자료검색(kbsearch/settle_view.py)이 같은 파일을 쓴다.
"""

from __future__ import annotations

import csv
import re
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as _Late
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QMenu, QMessageBox, QPlainTextEdit, QPushButton, QStyledItemDelegate, QTableWidget,
    QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from . import busy, members, theme
from . import settle as st

# 줄 칸 — (열쇠, 제목, 종류) 종류: text · num · calc(늘 보임) · detail(계산 상세 보기)
COLS = [
    ("no", "No", "no"),
    ("db_route", "DB경로", "text"), ("finance", "진행금융사", "text"), ("product", "상품", "text"),
    ("customer", "대표자명 / 사업자명", "text"), ("car_model", "차종", "text"),
    ("car_price", "차량가액", "num"), ("fee", "수수료\n(VAT제외)", "num"), ("supplies", "계산서 발행\n용품비", "num"),
    ("payback", "페이백/용품비\n/보증금 등", "num"), ("deduction", "개인 차비/\n실적이관", "num"),
    ("I", "수수료\n(VAT포함)", "detail"), ("K", "용품비\n제외수수료", "detail"), ("L", "VAT 제외\n수수료", "detail"),
    ("N", "페이백\n정산후 금액", "detail"), ("O", "소득신고", "detail"),
    ("P", "소득세", "calc"), ("Q", "원지급액", "calc"), ("R", "최종", "calc"),
]
COL = {k: i for i, (k, _t, _k) in enumerate(COLS)}
CHOICES = {"db_route": st.DB_ROUTES, "finance": st.FINANCES, "product": st.PRODUCTS}
STATUS_TONE = {"none": "gray", "draft": "orange", "submitted": "blue", "confirmed": "green"}


def parse_num(text: str) -> float:
    """'1,234' · '-50,000' · '' → 숫자(홈페이지 입력칸과 같게 — 숫자 · 점 · 빼기만 본다)."""
    c = re.sub(r"[^0-9.\-]", "", str(text or ""))
    neg = c.startswith("-")
    try:
        f = float(c.replace("-", "")) if c.replace("-", "") else 0.0
    except ValueError:
        f = 0.0
    return -f if neg else f


def raw_text(v: float) -> str:
    """편집할 때 보이는 숫자(쉼표 없이 · 0 이면 빈칸)."""
    if not v:
        return ""
    return str(int(v)) if float(v).is_integer() else str(v)


class _Relay(QObject):
    """뒤에서 끝난 일을 화면 쪽(이 객체가 사는 곳)에서 받는다."""
    done = Signal(object, object, object)        # (받을 함수, 결과, 오류)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.done.connect(self._fire)

    def _fire(self, cb, result, err):
        if cb is not None:
            cb(err if err is not None else result)


def _bg(owner, relay: _Relay, fn, on_ok, on_err=None):
    """fn() 을 뒤에서 — 끝나면 화면 쪽에서 on_ok(결과) / on_err(오류)."""
    def work():
        try:
            relay.done.emit(on_ok, fn(), None)
        except Exception as e:                   # 정산 서버 오류 · 인터넷 — 글로 보여 준다
            relay.done.emit(on_err, None, e)
    threading.Thread(target=work, daemon=True).start()


def _bg_q(pool: ThreadPoolExecutor, relay: _Relay, fn, on_ok, on_err=None):
    """_bg 와 같되 한 줄로 세운다 — 보낸 차례대로 저장 · 읽기(자동 저장 뒤에 읽어야 방금 고친 것이 보인다)."""
    def work():
        try:
            relay.done.emit(on_ok, fn(), None)
        except Exception as e:
            relay.done.emit(on_err, None, e)
    return pool.submit(work)


def _label(text="", bold=False, sub=False, size=0) -> QLabel:
    lb = QLabel(text)
    css = []
    if bold:
        css.append("font-weight:bold;")
    if sub:
        css.append(f"color:{theme.c('subtext')};")
    if size:
        css.append(f"font-size:{size}px;")
    if css:
        lb.setStyleSheet("".join(css))
    return lb


def _badge(lb: QLabel, status: str) -> None:
    tone = STATUS_TONE.get(status, "gray")
    lb.setText(st.STATUS_LABEL.get(status, status))
    lb.setStyleSheet(f"color:{theme.strong(tone)};background:{theme.strong_bg(tone)};"
                     "border-radius:9px;padding:2px 10px;font-weight:bold;")


class _Kpi(QFrame):
    def __init__(self, title: str, hero=False):
        super().__init__()
        self.setObjectName("kpi")
        bg = theme.fill("blue") if hero else theme.c("panel_bg")
        fg = theme.fill_text() if hero else theme.c("text")
        sub = theme.fill_text() if hero else theme.c("subtext")
        self.setStyleSheet(f"QFrame#kpi {{ background:{bg}; border:1px solid {theme.c('border')};"
                           f" border-radius:10px; }} QFrame#kpi QLabel {{ background:transparent; }}")
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 10, 14, 10)
        v.setSpacing(2)
        self.title = QLabel(title)
        self.title.setStyleSheet(f"color:{sub};font-size:12px;")
        self.value = QLabel("-")
        self.value.setStyleSheet(f"color:{fg};font-size:22px;font-weight:bold;")
        self.hint = QLabel("")
        self.hint.setStyleSheet(f"color:{sub};font-size:11px;")
        for w in (self.title, self.value, self.hint):
            v.addWidget(w)

    def set(self, value: str, hint: str = "", title: str | None = None):
        self.value.setText(value)
        self.hint.setText(hint)
        if title is not None:
            self.title.setText(title)


class _MonthNav(QWidget):
    changed = Signal(str)

    def __init__(self, month: str):
        super().__init__()
        self.month = month
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        self.btn_prev = QPushButton("◀")
        self.lbl = _label("", bold=True, size=15)
        self.btn_next = QPushButton("▶")
        self.btn_now = QPushButton("이번 달")
        for b in (self.btn_prev, self.btn_next):
            b.setFixedWidth(34)
        h.addWidget(self.btn_prev)
        h.addWidget(self.lbl)
        h.addWidget(self.btn_next)
        h.addWidget(self.btn_now)
        self.btn_prev.clicked.connect(lambda: self.go(st.shift_month(self.month, -1)))
        self.btn_next.clicked.connect(lambda: self.go(st.shift_month(self.month, 1)))
        self.btn_now.clicked.connect(lambda: self.go(st.this_month()))
        self._paint()

    def _paint(self):
        self.lbl.setText(st.month_label(self.month))

    def set_month(self, m: str):
        self.month = m
        self._paint()

    def go(self, m: str):
        if m != self.month:
            self.changed.emit(m)        # 받는 쪽이 저장 안 한 것을 묻고 set_month 한다


class _ChoiceDelegate(QStyledItemDelegate):
    """DB경로 · 진행금융사 · 상품 — 고르거나 직접 쓴다(홈페이지 datalist 처럼)."""

    def createEditor(self, parent, option, index):          # noqa: N802 — Qt 이름 그대로
        key = COLS[index.column()][0]
        if key in CHOICES and index.row() < self.parent().item_rows():
            cb = QComboBox(parent)
            cb.setEditable(True)
            cb.addItems([""] + CHOICES[key])
            return cb
        ed = QLineEdit(parent)
        return ed

    def setEditorData(self, editor, index):                 # noqa: N802
        text = index.data(Qt.EditRole) or ""
        if isinstance(editor, QComboBox):
            editor.setCurrentText(str(text))
            editor.lineEdit().selectAll()
        else:
            editor.setText(str(text))
            editor.selectAll()

    def setModelData(self, editor, model, index):           # noqa: N802
        text = editor.currentText() if isinstance(editor, QComboBox) else editor.text()
        model.setData(index, text, Qt.EditRole)


# 칸 기본 너비 — 창이 넓어지면 이 비율대로 같이 넓어진다(v1.70.0 · 좁으면 이 너비 그대로 · 옆으로 밀기)
BASE_W = {"no": 40, "db_route": 90, "finance": 104, "product": 110, "customer": 140, "car_model": 104}
AUTOSAVE_MS = 1200                               # 고치고 이만큼 쉬면 자동 저장(v1.70.0)
# 자동 새로고침(v1.79.0 지점장: "직원이 저장 누르면 바로 내역 넘어오게") — 창이 떠 있는 동안 서버에 바뀐 것이 있나 본다.
# 창을 다시 열거나 앞으로 가져올 때는 바로 한 번 묻는다.
POLL_MS = 10_000                                 # 이 창을 쓰는 중(맨 앞 창)이면 이만큼마다
POLL_BACK = 6                                    # 보이기만 하고 다른 창을 쓰는 중이면 6번에 한 번(1분)
IDLE_MS = 5 * 60_000                             # PC 를 이만큼 안 만지면(마우스가 그대로) 쉰다 — 켜 두고 자리를 비운 PC
REFRESH_GAP = 2.0                                # 창을 앞으로 가져올 때 — 이 초 안에 또 묻지는 않는다


def fit_widths(base: list, avail: int) -> list:
    """보이는 칸의 기본 너비(base) → 창 너비(avail)에 맞춘 너비. 좁으면 기본 너비 그대로, 넓으면 비율대로 늘린다."""
    total = sum(base)
    if total <= 0 or avail <= total:
        return list(base)
    out = [int(b * avail / total) for b in base]
    out[-1] += avail - sum(out)                  # 끝 칸이 남는 몇 픽셀을 받는다(오른쪽 빈틈 없이)
    return out


class _Sheet(QTableWidget):
    """Enter 로 아래 칸 · 마지막 줄에서 Enter 면 줄을 하나 더(홈페이지와 같게). 창을 넓히면 칸도 같이 넓어진다."""
    need_row = Signal(int)                       # 열

    def __init__(self, owner):
        super().__init__(0, len(COLS))
        self._owner = owner
        self._fitting = False
        # 줄이 늘어 세로 막대가 생기거나 없어지면 쓸 수 있는 너비가 바뀐다 — 다시 맞춘다
        self.verticalScrollBar().rangeChanged.connect(lambda *_a: QTimer.singleShot(0, self.fit_columns))

    def fit_columns(self):
        """보이는 칸을 창 너비에 맞춘다(v1.70.0 지점장: "창크기를 늘리면 각 셀의 크기가 같이 커지도록")."""
        if self._fitting:
            return
        self._fitting = True
        try:
            cols = [i for i in range(self.columnCount()) if not self.isColumnHidden(i)]
            base = [BASE_W.get(COLS[i][0], 94) for i in cols]
            for i, w in zip(cols, fit_widths(base, self.viewport().width())):
                self.setColumnWidth(i, w)
        finally:
            self._fitting = False

    def resizeEvent(self, ev):                   # noqa: N802
        super().resizeEvent(ev)
        self.fit_columns()

    def item_rows(self) -> int:
        return len(self._owner.items)

    def keyPressEvent(self, ev):                 # noqa: N802
        if ev.key() in (Qt.Key_Return, Qt.Key_Enter) and self.state() != QAbstractItemView.EditingState:
            r, c = self.currentRow(), self.currentColumn()
            up = bool(ev.modifiers() & Qt.ShiftModifier)
            n = self.item_rows()
            if not up and r == n - 1 and not self._owner.locked:
                self.need_row.emit(c)
                return
            nr = r - 1 if up else r + 1
            if 0 <= nr < n:
                self.setCurrentCell(nr, c)
            return
        super().keyPressEvent(ev)

    def row_menu(self, r: int):
        """오른쪽 단추 메뉴(v1.76.0 지점장: "원하는 칸에 마우스 오른쪽 버튼 → '한 줄 삭제' 로 그 줄 전체를 지우게").
        입력 줄이 아니거나(프로모션 · 합계 줄) 고칠 수 없으면 None."""
        if self._owner.locked or not (0 <= r < self.item_rows()):
            return None
        m = QMenu(self)
        act = m.addAction(f"한 줄 삭제 ({r + 1}번 행)")
        act.triggered.connect(lambda: self._owner.delete_row(r))
        undo = m.addAction("↶ 삭제 되돌리기")
        undo.setEnabled(bool(self._owner.deleted))
        undo.triggered.connect(self._owner.undo_delete)
        return m

    def contextMenuEvent(self, ev):              # noqa: N802
        r = self.rowAt(ev.pos().y())
        m = self.row_menu(r)
        if m is None:
            return
        c = self.columnAt(ev.pos().x())
        self.setCurrentCell(r, c if c >= 0 else 1)  # 어느 줄인지 보이게
        m.exec(ev.globalPos())


class SettleEditor(QWidget):
    """한 직원 · 한 달의 정산서."""
    saved = Signal()

    def __init__(self, session: st.Session, is_admin: bool, customer_source=None, parse_date=None):
        super().__init__()
        self.s = session
        self.is_admin = is_admin
        # [정산 불러오기](v1.73.0) — 고객관리 줄을 주는 함수(일정관리기만 · 업무자료검색은 None → 단추 없음)
        self.customer_source = customer_source
        self.parse_date = parse_date
        self.bundle: dict = {}
        self.employee_id = None
        self.month = st.this_month()
        self.items: list = st.clean_items([])
        self.status = "none"
        self.rate = 0.0
        self.desk = 0.0
        self.memo = ""                                  # 메모 — 서버 글 그대로(칸에서 고칠 때만 칸의 글로 바꾼다)
        self.dirty = False
        self.locked = False
        self.deleted: list = []                         # 지운 행 [(자리, 행, 채운 빈 줄)] — [삭제 되돌리기](v1.70.0)
        self._rev = 0                                   # 고칠 때마다 +1 — 저장한 뒤에 또 고쳤나
        self._gen = 0                                   # 불러올 때마다 +1 — 다른 정산서로 넘어갔나
        self._saving = False
        # 고친 부분만 보낸다(v1.79.0) — 부분 → 마지막으로 고친 _rev. 안 고친 줄 · 칸은 서버 것을 그대로 둔다
        # (관리자가 지급률만 바꿔도, 그새 직원이 다른 곳에서 고친 줄을 내 화면의 옛 줄로 덮어쓰지 않게).
        self._parts: dict = {}
        self._want = None                               # 단추로 올리려던 상태 — 못 보냈으면 다시 보낼 때도 이 상태로
        self._tok = 0                                   # 저장을 보낼 때마다 +1 — 그 전에 물어 둔 답은 버린다
        self._seen = None                               # 화면이 따라잡은 서버 정산서의 표(st.stamp)
        self._asking = False                            # 조용히 묻는 중(자동 새로고침)
        self._lossy = False                             # 화면이 그대로 못 담는 글이 있다(_apply)
        # 같은 곳을 다른 데서 먼저 고쳤나(v1.84.0) — st.save_checked 가 저장할 때 견준다
        self._base: dict = {}                           # 부분 → 고치기 전에 본 서버 표
        self._sent: dict = {}                           # 답을 못 받은 저장의 내용
        self._clash: dict | None = None                 # 겹쳤다 {"parts": [...], "theirs": 묶음} — 고를 때까지 자동 저장을 멈춘다
        self._pool = ThreadPoolExecutor(max_workers=1)  # 저장 · 읽기는 한 줄로(보낸 차례대로)
        self._painting = False
        self._relay = _Relay(self)
        self.loaded = False
        # 자동 저장(v1.70.0 지점장: "저장은 실시간으로 자동저장 · X버튼을 눌러도 자동저장") — 고치고 잠깐 멈추면 저장
        self._autosave = QTimer(self)
        self._autosave.setSingleShot(True)
        self._autosave.setInterval(AUTOSAVE_MS)
        self._autosave.timeout.connect(lambda: self._save(auto=True))
        self._build()
        self.set_bundle({})
        self._busy(True)                                 # 불러오기 전에는 저장하지 않는다

    # ------------------------------------------------------------ 화면
    def _build(self):
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        self.lbl_notice = QLabel("")
        self.lbl_notice.setWordWrap(True)
        self.lbl_notice.hide()
        v.addWidget(self.lbl_notice)
        # 같은 곳을 다른 데서 먼저 고쳤을 때(v1.84.0) — 물음 창 대신 띠로(쓰는 중에 창이 튀어나오지 않게)
        self.box_clash = QFrame()
        self.box_clash.setObjectName("clash")
        self.box_clash.setStyleSheet(f"QFrame#clash {{ background:{theme.strong_bg('red')}; border-radius:8px; }}"
                                     f" QFrame#clash QLabel {{ color:{theme.strong('red')}; background:transparent; }}")
        ch = QHBoxLayout(self.box_clash)
        ch.setContentsMargins(12, 8, 12, 8)
        self.lbl_clash = QLabel("")
        self.lbl_clash.setWordWrap(True)
        self.lbl_clash.setTextFormat(Qt.PlainText)
        ch.addWidget(self.lbl_clash, 1)
        self.btn_theirs = QPushButton("다른 곳 내용 불러오기")
        self.btn_mine = QPushButton("내 내용으로 저장")
        self.btn_theirs.clicked.connect(self.take_theirs)
        self.btn_mine.clicked.connect(self.keep_mine)
        ch.addWidget(self.btn_theirs)
        ch.addWidget(self.btn_mine)
        self.box_clash.hide()
        v.addWidget(self.box_clash)
        k = QHBoxLayout()
        self.k_cars = _Kpi("차량 대수")
        self.k_ag = _Kpi("수수료 합계 (AG/대리점수당)")
        self.k_q = _Kpi("원지급액 합계")
        self.k_final = _Kpi("최종 지급액", hero=True)
        for w in (self.k_cars, self.k_ag, self.k_q, self.k_final):
            k.addWidget(w, 1)
        v.addLayout(k)

        head = QHBoxLayout()
        head.addWidget(_label("수수료 지급 정산서", bold=True, size=15))
        self.lbl_who = _label("", sub=True)
        head.addWidget(self.lbl_who)
        head.addStretch(1)
        self.chk_detail = QCheckBox("계산 상세 보기")
        self.chk_detail.toggled.connect(self._paint_detail)
        head.addWidget(self.chk_detail)
        v.addLayout(head)

        self.tbl = _Sheet(self)
        self.tbl.setHorizontalHeaderLabels([t for _k, t, _x in COLS])
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setItemDelegate(_ChoiceDelegate(self.tbl))
        self.tbl.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed
                                 | QAbstractItemView.AnyKeyPressed | QAbstractItemView.SelectedClicked)
        self.tbl.setSelectionMode(QAbstractItemView.SingleSelection)
        hh = self.tbl.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.Interactive)
        hh.setDefaultAlignment(Qt.AlignCenter)
        self.tbl.fit_columns()
        self.tbl.itemChanged.connect(self._on_item)
        self.tbl.need_row.connect(self._grow)
        v.addWidget(self.tbl, 1)

        self.bar_rows = QWidget()
        rb = QHBoxLayout(self.bar_rows)
        rb.setContentsMargins(0, 0, 0, 0)
        self.btn_add = QPushButton("+ 행 추가")
        self.btn_add5 = QPushButton("+ 5행 추가")
        self.btn_del = QPushButton("고른 행 삭제")
        self.btn_undo = QPushButton("↶ 삭제 되돌리기")
        self.btn_undo.setToolTip("방금 지운 행을 제자리에 되살립니다(Ctrl+Z) — 지운 차례 거꾸로 몇 번이든")
        self.btn_add.clicked.connect(lambda: self.add_rows(1))
        self.btn_add5.clicked.connect(lambda: self.add_rows(5))
        self.btn_del.clicked.connect(lambda: self.delete_row())
        self.btn_undo.clicked.connect(self.undo_delete)
        self.btn_undo.setEnabled(False)
        for b in (self.btn_add, self.btn_add5, self.btn_del, self.btn_undo):
            rb.addWidget(b)
        # [정산 자동 불러오기](v1.73.0 지점장) — 고객관리에서 출고일이 이 달인 고객의 고객명 · 차종 · 금융사 · 차량가 ·
        # 수수료(v1.77.0 = 금융수수료 + 대리점수당, 한 고객 한 줄). [정산 수동 불러오기](v1.75.0) — 체크해 고른 고객만.
        def _fill_btn(b, tone):
            b.setStyleSheet(f"QPushButton {{ background:{theme.fill(tone)}; color:{theme.fill_text()};"
                            f" border:none; border-radius:6px; padding:6px 14px; font-weight:bold; }}"
                            f" QPushButton:hover {{ background:{theme.fill_hover(tone)}; }}")
        self.btn_import = QPushButton("정산 자동 불러오기")
        self.btn_import.setToolTip("고객관리에서 출고일이 이 달인 고객을 모두 넣습니다 — 고객명 · 차종 · 금융사 · 차량가 ·\n"
                                   "수수료(금융수수료 + 대리점수당 합계). 용품비 · 페이백 · 차비 등은 직접 적어 주세요.\n"
                                   "이미 있는 고객(이름 · 차종)은 건너뜁니다.")
        _fill_btn(self.btn_import, "teal")
        self.btn_import.clicked.connect(self.import_customers)
        self.btn_import.hide()
        rb.addWidget(self.btn_import)
        self.btn_pick = QPushButton("정산 수동 불러오기")
        self.btn_pick.setToolTip("고객관리 목록을 띄워 체크한 고객만 넣습니다(출고월 · 검색으로 찾기).")
        _fill_btn(self.btn_pick, "blue")
        self.btn_pick.clicked.connect(self.pick_customers)
        self.btn_pick.hide()
        rb.addWidget(self.btn_pick)
        rb.addStretch(1)
        hint = _label("차량 건은 '상품'을 꼭 입력해 주세요(대수 집계 기준). 대리점수당 · 기본급 · 페이백 일괄은 상품을 "
                      "비워 두면 됩니다. 공제는 −(마이너스)로 입력.", sub=True)
        hint.setWordWrap(True)
        rb.addWidget(hint, 3)
        v.addWidget(self.bar_rows)

        low = QHBoxLayout()
        etc = QFrame()
        etc.setObjectName("box")
        g = QGridLayout(etc)
        g.addWidget(_label("기타 / 메모", bold=True), 0, 0, 1, 2)
        g.addWidget(QLabel("지급률" + (" (관리자 설정)" if self.is_admin else "")), 1, 0)
        self.cb_rate = QComboBox()
        self.cb_rate.currentIndexChanged.connect(self._on_rate)
        g.addWidget(self.cb_rate, 1, 1)
        g.addWidget(QLabel("책상비" + (" (관리자 설정)" if self.is_admin else "")), 2, 0)
        self.ed_desk = QLineEdit()
        self.ed_desk.textEdited.connect(self._on_desk)
        g.addWidget(self.ed_desk, 2, 1)
        g.addWidget(QLabel("메모 (미 정산 & 미 지급 대수 등)"), 3, 0, 1, 2)
        self.ed_memo = QPlainTextEdit()
        self.ed_memo.setPlaceholderText("예) 미 정산 & 미 지급 : 10대")
        self.ed_memo.setFixedHeight(64)
        self.ed_memo.textChanged.connect(self._on_memo)
        g.addWidget(self.ed_memo, 4, 0, 1, 2)
        low.addWidget(etc, 1)
        pay = QFrame()
        pay.setObjectName("box")
        self.pay_grid = QGridLayout(pay)
        self.pay_grid.addWidget(_label("지급액 계산", bold=True), 0, 0, 1, 2)
        self.pay_rows = []
        for i, name in enumerate(["원지급액 합계", "소득세 (3.3%)", "최종 합계 (세후)", "책상비", "차비/실적이관 × 50%",
                                  "최종 지급액"]):
            a, b = QLabel(name), QLabel("-")
            b.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            if i == 5:
                a.setStyleSheet("font-weight:bold;font-size:15px;")
                b.setStyleSheet(f"font-weight:bold;font-size:15px;color:{theme.c('accent')};")
            self.pay_grid.addWidget(a, i + 1, 0)
            self.pay_grid.addWidget(b, i + 1, 1)
            self.pay_rows.append((a, b))
        low.addWidget(pay, 1)
        for f in (etc, pay):
            f.setStyleSheet(f"QFrame#box {{ background:{theme.c('panel_bg')}; border:1px solid {theme.c('border')};"
                            " border-radius:10px; }")
        v.addLayout(low)

        bar = QHBoxLayout()
        self.lbl_status = QLabel("")
        bar.addWidget(self.lbl_status)
        self.lbl_dirty = QLabel("● 저장 중…")
        self.lbl_dirty.setStyleSheet(f"color:{theme.strong('orange')};font-weight:bold;")
        self.lbl_dirty.hide()
        bar.addWidget(self.lbl_dirty)
        self.lbl_msg = QLabel("")
        bar.addWidget(self.lbl_msg)
        bar.addStretch(1)
        self.btn_reload = QPushButton("다시 불러오기")
        # [저장](v1.79.0 지점장: "아래 저장버튼으로 버튼을 바꿔서 저장누르면 바로 내역 넘어오게") — 예전 [제출하기] 자리.
        # 고치면 저절로 저장되는 것은 그대로다. 이 단추는 지금 바로 저장하면서 내 정산서를 '저장완료' 로 올린다
        # (관리자 현황은 저절로 새로고침돼 바로 보인다). 고칠 수 있는 동안은 늘 보인다 — 제출한 뒤에도, 자기
        # 정산서가 있는 관리자(팀장)에게도. [확정하기] 는 없다(v1.70.0 지점장: "확정은 필요없어").
        self.btn_save = QPushButton("저장")
        self.btn_save.setToolTip("지금 바로 저장하고 관리자 화면에 올립니다 (Ctrl+S)\n"
                                 "고친 내용은 이 단추를 누르지 않아도 자동으로 저장됩니다.")
        # [확정 해제] 는 예전에 확정해 둔 정산서에만 보인다(직원이 다시 고칠 수 있게).
        self.btn_unconfirm = QPushButton("확정 해제")
        for b, tone in ((self.btn_save, "blue"),):
            b.setStyleSheet(f"QPushButton {{ background:{theme.fill(tone)}; color:{theme.fill_text()};"
                            f" border:none; border-radius:6px; padding:6px 14px; font-weight:bold; }}"
                            f" QPushButton:hover {{ background:{theme.fill_hover(tone)}; }}"
                            f" QPushButton:disabled {{ background:{theme.c('border')}; }}")
        self.btn_reload.clicked.connect(self.reload_clicked)
        self.btn_save.clicked.connect(self.commit)
        self.btn_unconfirm.clicked.connect(lambda: self._save("submitted", done="확정을 해제했습니다."))
        for b in (self.btn_reload, self.btn_save, self.btn_unconfirm):
            bar.addWidget(b)
        v.addLayout(bar)
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self.commit)             # [저장] 과 같다
        QShortcut(QKeySequence("Ctrl+Z"), self.tbl, activated=self.undo_delete)
        self._paint_detail(False)

    # ------------------------------------------------------------ 불러오기
    def load(self, employee_id, month: str):
        self.flush()                                    # 지금 정산서에 고친 것이 남았으면 먼저 저장을 보낸다
        if employee_id != self.employee_id:
            self.loaded = False
        self.employee_id, self.month = employee_id, month
        self.reload()

    def reload_clicked(self):
        """[다시 불러오기] — 고친 것을 저장하지 못했으면 화면을 바꾸지 않는다(v1.84.0)."""
        if self.ask_leave():
            self.reload()

    def reload(self):
        self.flush()                                    # 고친 것이 남았으면 먼저 저장을 보낸다
        self._gen += 1
        gen = self._gen
        self._msg("불러오는 중…")
        self._busy(True)
        eid, m = self.employee_id, self.month
        _bg_q(self._pool, self._relay, lambda: self.s.get(eid, m), lambda b: gen == self._gen and self._loaded(b),
              lambda e: gen == self._gen and self._failed(e))

    def _loaded(self, b: dict):
        self.loaded = True
        self._busy(False)
        self.set_bundle(b or {})
        self._msg("")

    def set_bundle(self, b: dict, keep_rows: int = 0):
        self.bundle = b
        self._seen = st.stamp(b)                        # 화면이 이 서버 정산서를 따라잡았다
        self._base, self._sent = dict(b.get("marks") or {}), {}     # 새 그릇 — 앞서 보낸 저장은 옛 그릇을 고친다
        self._set_clash(None)
        self._want = None
        self._lossy = False
        s = b.get("settlement") or {}
        e = b.get("employee") or {}
        if self.employee_id is None and e.get("id"):
            self.employee_id = e.get("id")
        self.items = st.clean_items(b.get("items") or [])
        while len(self.items) < keep_rows:              # 보던 줄 수는 그대로(자동 새로고침 — 넣어 둔 빈 줄이 사라지지 않게)
            self.items.append(st.blank_item())
        self.deleted = []                               # 다른 정산서 · 다시 불러옴 — 되돌릴 것은 없다
        self.status = s.get("status") or "none"
        self.rate = st.bundle_rate(b)
        self.desk = st.bundle_desk(b)
        self.locked = self.status == "confirmed" and not self.is_admin
        self._painting = True
        try:
            self.promo_level = s.get("promo_level") or "미달성"
            self.promo_amount = st.num(s.get("promo_amount"))
            self.card = s.get("card_payment") or "미결제"
            self.memo = s.get("memo") or ""
            self.ed_memo.setPlainText(self.memo)
            self.ed_memo.setReadOnly(self.locked)
            self.cb_rate.clear()
            rates = list(st.RATES) + ([] if self.rate in st.RATES else [self.rate])
            for r in rates:
                self.cb_rate.addItem(st.pct(r), r)
            self.cb_rate.setCurrentIndex(rates.index(self.rate))
            self.cb_rate.setEnabled(self.is_admin)
            self.ed_desk.setText(f"{st.js_round(self.desk):,}")
            self.ed_desk.setReadOnly(not self.is_admin)
            self.lbl_who.setText(f"{e.get('name', '')} {e.get('rank', '')} · 지급률 {st.pct(self.rate)} · "
                                 f"{st.month_label(self.month)}")
        finally:
            self._painting = False
        self._rebuild()
        self._set_dirty(False)

    def _failed(self, err):
        self._busy(False)
        self._msg(str(err), bad=True)

    # ------------------------------------------------------------ 표
    def item_rows(self) -> int:
        return len(self.items)

    def _cell(self, r, c, text="", editable=False, align_right=False, calc=False, bold=False):
        it = QTableWidgetItem(str(text))
        fl = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        if editable and not self.locked:
            fl |= Qt.ItemIsEditable
        it.setFlags(fl)
        # 글자는 가운데 · 숫자(금액)는 오른쪽(v1.70.0 지점장 요청)
        it.setTextAlignment((Qt.AlignRight if align_right else Qt.AlignHCenter) | Qt.AlignVCenter)
        if calc:
            it.setBackground(QColor(theme.c("header_bg")))
        if bold:
            f = it.font()
            f.setBold(True)
            it.setFont(f)
        self.tbl.setItem(r, c, it)
        return it

    def _rebuild(self):
        """줄 수가 바뀔 때 — 표를 새로 짠다(값만 바뀌면 _refresh)."""
        self._painting = True
        try:
            t = self.tbl
            t.clearSpans()
            n = len(self.items)
            # ⚠️ 먼저 0줄로 — 줄 수만 늘리면 예전 P · C 줄의 드롭다운(칸 위젯)이 그 자리(이제 일반 줄)에
            #    그대로 남아 프로모션 · 카판 드롭다운이 두 벌로 보였다(v1.70.0 지점장 신고)
            t.setRowCount(0)
            t.setRowCount(n + 3)
            for r, it in enumerate(self.items):
                self._cell(r, 0, r + 1)
                for c, (key, _t, kind) in enumerate(COLS):
                    if kind == "text":
                        self._cell(r, c, it.get(key, ""), editable=True)
                    elif kind == "num":
                        self._cell(r, c, "", editable=True, align_right=True)
                    elif kind in ("calc", "detail"):
                        self._cell(r, c, "", align_right=True, calc=True, bold=key == "R")
            # P — 프로모션(50% 지급)
            p = n
            for c in range(len(COLS)):
                self._cell(p, c, "", align_right=c >= COL["car_price"], calc=c >= COL["I"])
            self._cell(p, 0, "P")
            self._cell(p, 1, "프로모션 (50% 지급)", bold=True)
            t.setSpan(p, 1, 1, 2)
            t.setSpan(p, 3, 1, 3)
            self.cb_promo = QComboBox()
            lv = list(st.PROMO_LEVELS) + ([] if self.promo_level in st.PROMO_LEVELS else [self.promo_level])
            self.cb_promo.addItems(lv)
            self.cb_promo.setCurrentText(self.promo_level)
            self.cb_promo.setEnabled(not self.locked)
            self.cb_promo.currentTextChanged.connect(self._on_promo_level)
            t.setCellWidget(p, 3, self.cb_promo)
            self._cell(p, COL["fee"], "", editable=True, align_right=True)
            # C — 카판결제 여부
            c_ = n + 1
            for c in range(len(COLS)):
                self._cell(c_, c, "", align_right=True, calc=c >= COL["I"])
            self._cell(c_, 0, "C")
            self._cell(c_, 1, "카판결제 여부", bold=True)
            t.setSpan(c_, 1, 1, 2)
            t.setSpan(c_, 3, 1, 3)
            self.cb_card = QComboBox()
            self.cb_card.addItems(list(st.CARD_PAYMENT))
            self.cb_card.setCurrentText(self.card if self.card in st.CARD_PAYMENT else "미결제")
            self.cb_card.setEnabled(not self.locked)
            self.cb_card.currentTextChanged.connect(self._on_card)
            t.setCellWidget(c_, 3, self.cb_card)
            # 합계
            s_ = n + 2
            for c in range(len(COLS)):
                self._cell(s_, c, "", align_right=True, bold=True)
            self._cell(s_, 0, "합 계", bold=True)
            t.setSpan(s_, 0, 1, COL["fee"])
        finally:
            self._painting = False
        self.bar_rows.setVisible(not self.locked)
        self.btn_undo.setEnabled(bool(self.deleted) and not self.locked)
        self._refresh()

    def _refresh(self):
        """값만 다시 — 계산 칸 · 합계 · KPI · 지급액 계산 · 단추."""
        w = st.calc_settlement(self.items, self.rate, self.desk, self.promo_amount, self.card)
        self.calc = w
        self._painting = True
        try:
            t = self.tbl
            n = len(self.items)
            for r, it in enumerate(self.items):
                for key in st.NUM_FIELDS:
                    cell = t.item(r, COL[key])
                    if cell is not None:
                        cell.setText(st.won(it[key]) if it[key] else "")
                        self._tone(cell, it[key])
                row = w["rows"][r]
                for key in ("I", "K", "L", "N", "O", "P", "Q", "R"):
                    cell = t.item(r, COL[key])
                    if cell is not None:
                        cell.setText(st.won(row[key]))
                        self._tone(cell, row[key])
            pr = w["promo"]
            t.item(n, COL["fee"]).setText(st.won(self.promo_amount) if self.promo_amount else "")
            for key in ("I", "K", "L", "N", "O", "P", "Q", "R"):
                t.item(n, COL[key]).setText(st.won(pr[key]))
            t.item(n + 1, COL["deduction"]).setText(st.won(w["cardDeduction"]))
            self._tone(t.item(n + 1, COL["deduction"]), w["cardDeduction"])
            tot = n + 2
            t.item(tot, COL["fee"]).setText(st.won(w["ag"]))
            t.item(tot, COL["supplies"]).setText(st.won(sum(i["supplies"] for i in self.items)))
            t.item(tot, COL["payback"]).setText(st.won(sum(i["payback"] for i in self.items)))
            t.item(tot, COL["deduction"]).setText(st.won(w["sumS"]))
            self._tone(t.item(tot, COL["deduction"]), w["sumS"])
            t.item(tot, COL["P"]).setText(st.won(w["sumTax"]))
            t.item(tot, COL["Q"]).setText(st.won(w["sumQ"]))
            t.item(tot, COL["R"]).setText(st.won(w["sumR"]))
        finally:
            self._painting = False
        self.k_cars.set(f"{w['cars']}대", f"렌트/리스 {w['rentLease']} · 할부/일시불 {w['installment']}")
        self.k_ag.set(f"{st.won(w['ag'])}원", f"용품지원/페이백 {st.won(w['support'])}원")
        self.k_q.set(f"{st.won(w['sumQ'])}원", f"소득세 3.3% {st.won(w['sumTax'])}원",
                     title=f"원지급액 합계 ({st.pct(self.rate)})")
        self.k_final.set(f"{st.won(w['final'])}원", "책상비 · 차비 반영")
        card = f" + 카판 {st.won(w['cardDeduction'])}" if w["cardDeduction"] else ""
        vals = [st.won(w["sumQ"]), "−" + st.won(w["sumTax"]), st.won(w["sumR"]), "−" + st.won(w["deskFee"]),
                st.won(0.5 * w["sumS"]), st.won(w["final"]) + "원"]
        self.pay_rows[4][0].setText(f"차비/실적이관 {st.js_round(w['itemDeduction']):,}{card} × 50%")
        for (a, b), val in zip(self.pay_rows, vals):
            b.setText(val)
        self._paint_status()

    def _tone(self, cell, v):
        if cell is not None:
            cell.setForeground(QColor(theme.strong("red") if st.num(v) < 0 else theme.c("text")))

    def _paint_detail(self, on: bool):
        for i, (_k, _t, kind) in enumerate(COLS):
            if kind == "detail":
                self.tbl.setColumnHidden(i, not on)
        self.tbl.fit_columns()

    def is_mine(self) -> bool:
        """내 정산서인가 — 직원은 늘 내 것(서버도 막는다), 관리자는 자기 정산서를 열었을 때만."""
        if not self.is_admin:
            return True
        me = (getattr(self.s, "me", None) or {}).get("id")
        return me is not None and self.employee_id == me

    def _paint_status(self):
        _badge(self.lbl_status, self.status)
        mine = self.is_mine()
        if self.locked:
            self._notice("관리자가 확정한 정산서입니다. 수정이 필요하면 관리자에게 요청하세요.", "green")
        elif mine and self.status == "submitted":
            self._notice("저장한 정산서입니다. 더 고쳐도 자동으로 저장되어 관리자 화면에 바로 반영됩니다.", "blue")
        elif mine and self.status == "draft":
            self._notice("작성 중인 정산서입니다. 다 쓰면 아래 [저장] 을 눌러 주세요 — '저장완료' 로 바뀌어 "
                         "관리자 화면에 올라갑니다.", "orange")
        else:
            self.lbl_notice.hide()
        self.btn_save.setVisible(not self.locked)       # 고칠 수 있는 동안은 늘 — 제출한 뒤에도 · 관리자도(v1.79.0)
        self.btn_import.setVisible(self.can_import())
        self.btn_pick.setVisible(self.can_import())
        self.btn_unconfirm.setVisible(self.is_admin and self.status == "confirmed")

    def _notice(self, text, tone):
        self.lbl_notice.setText(text)
        self.lbl_notice.setStyleSheet(f"color:{theme.strong(tone)};background:{theme.strong_bg(tone)};"
                                      "border-radius:8px;padding:8px 12px;")
        self.lbl_notice.show()

    # ------------------------------------------------------------ 고치기
    def _on_item(self, cell: QTableWidgetItem):
        if self._painting:
            return
        r, c = cell.row(), cell.column()
        key = COLS[c][0]
        n = len(self.items)
        part = "items"
        if r < n and COLS[c][2] == "text":
            self.items[r][key] = cell.text()
        elif r < n and COLS[c][2] == "num":
            self.items[r][key] = parse_num(cell.text())
        elif r == n and key == "fee":
            self.promo_amount = parse_num(cell.text())
            part = "promo_amount"
        else:
            return
        self._set_dirty(True, part)
        self._refresh()

    def _on_promo_level(self, text):
        if not self._painting:
            self.promo_level = text
            self._set_dirty(True, "promo_level")

    def _on_card(self, text):
        if not self._painting:
            self.card = text
            self._set_dirty(True, "card_payment")
            self._refresh()

    def _on_rate(self, _i):
        if self._painting or not self.is_admin:
            return
        r = self.cb_rate.currentData()
        if r is not None:
            self.rate = float(r)
            self._set_dirty(True, "rate")
            self._refresh()

    def _on_desk(self, text):
        if self._painting or not self.is_admin:
            return
        self.desk = parse_num(text)
        self._set_dirty(True, "desk_fee")
        self._refresh()

    def _on_memo(self):
        if not self._painting:
            self.memo = self.ed_memo.toPlainText()
            self._set_dirty(True, "memo")

    def _grow(self, col: int):
        r = len(self.items)
        self.add_rows(1)
        self.tbl.setCurrentCell(r, col)

    def add_rows(self, k: int):
        if self.locked:
            return
        self.items.extend(st.blank_item() for _ in range(k))
        self._rebuild()                                 # 빈 줄은 저장할 것이 아니다(v1.79.0 — 줄만 늘리고 보내지 않는다)

    def delete_row(self, r: int | None = None):
        """줄 하나를 지운다 — r 이 없으면 고른 줄([고른 행 삭제] · 오른쪽 단추 메뉴는 그 줄)."""
        if r is None or isinstance(r, bool):
            r = self.tbl.currentRow()
        if self.locked or not (0 <= r < len(self.items)):
            return
        if not st.is_blank(self.items[r]) and QMessageBox.question(
                self, "행 삭제", f"{r + 1}번 행을 삭제할까요?") != QMessageBox.Yes:
            return
        row = self.items.pop(r)
        pad = 0
        while len(self.items) < st.MIN_ROWS:            # 5줄은 늘 보인다 — 채운 빈 줄 수를 같이 적어 둔다
            self.items.append(st.blank_item())
            pad += 1
        self.deleted.append((r, row, pad))
        if not st.is_blank(row):                        # 빈 줄을 지운 것은 저장할 것이 아니다
            self._set_dirty(True, "items")
        self._rebuild()
        self._msg(f"{r + 1}번 행을 지웠습니다 — [↶ 삭제 되돌리기] 로 되살릴 수 있습니다.")

    def undo_delete(self):
        """마지막으로 지운 행을 제자리에(v1.70.0 지점장: "실수로 삭제한걸 복구할수 있도록 되돌리기 버튼")."""
        if self.locked or not self.deleted:
            return
        r, row, pad = self.deleted.pop()
        for _ in range(pad):                            # 지울 때 채운 빈 줄은 거둔다(아직 비어 있을 때만)
            if self.items and st.is_blank(self.items[-1]):
                self.items.pop()
        self.items.insert(min(r, len(self.items)), row)
        if not st.is_blank(row):
            self._set_dirty(True, "items")
        self._rebuild()
        self.tbl.setCurrentCell(min(r, len(self.items) - 1), 1)
        self._msg(f"{r + 1}번 행을 되살렸습니다.", good=True)

    def can_import(self) -> bool:
        """[정산 불러오기] — 일정관리기(고객관리가 있는 앱) · 내 정산서 · 고칠 수 있을 때만."""
        me = (getattr(self.s, "me", None) or {}).get("id")
        return (self.customer_source is not None and not self.locked and me is not None
                and self.employee_id == me)

    def _customer_rows(self):
        """고객관리 줄들 — 못 받았거나 비었으면 알리고 None."""
        try:
            rows = self.customer_source()
        except Exception as e:                      # 고객 목록을 못 받았다 — 정산서는 그대로
            rows, err = None, str(e)
        else:
            err = ""
        if not rows:
            QMessageBox.information(self, "정산 불러오기", err or "고객관리 목록이 비어 있거나 아직 불러오지 않았습니다.\n"
                                    "일정관리기 [고객관리] 에서 목록이 보이는지 확인한 뒤 다시 눌러 주세요.")
            return None
        return rows

    def _fold_old(self) -> int:
        """v1.75~1.76 이 따로 넣은 '차종 (대리점수당)' 줄을 그 고객 줄 수수료에 합친다(v1.77.0 지점장: "고객 1명으로,
        수수료에 금융수수료 + 대리점수당 합산"). 불러오기 단추를 누를 때. → 합친 줄 수."""
        out, n = st.fold_incentive_rows(self.items)
        if n:
            self.items = out
            self._set_dirty(True, "items")
            self._rebuild()
            self._msg(f"따로 있던 대리점수당 {n}줄을 고객 줄 수수료에 합쳤습니다.", good=True)
        return n

    def _put_customers(self, new, folded: int = 0) -> int:
        """불러온 줄을 정산서에 넣고(이미 있는 고객은 건너뜀) 자동 저장 · 글. → 넣은 줄 수."""
        info = st.import_summary(self.items, new)
        out, added, _skipped = st.merge_customers(self.items, new)
        if not added:
            return 0
        self.items = out
        self._set_dirty(True, "items")
        self._rebuild()
        skip = f" · {len(info['skip'])}명은 이미 있어 건너뜀" if info["skip"] else ""
        fold = f" · 대리점수당 {folded}줄은 고객 줄에 합침" if folded else ""
        self._msg(f"고객관리에서 {len(info['add'])}명을 넣었습니다{skip}{fold}", good=True)
        return added

    def import_customers(self):
        """[정산 자동 불러오기] 고객관리 → 이 달 출고 고객을 정산서 줄로(기본 정보 · 수수료 = 금융수수료 + 대리점수당).
        이미 있는 고객은 건너뛰고 빈 줄부터 채운다."""
        if not self.can_import() or not self.loaded:
            return
        rows = self._customer_rows()
        if rows is None:
            return
        folded = self._fold_old()
        label = st.month_label(self.month)
        new = st.customers_for_month(rows, self.month, parse_date=self.parse_date)
        if not new:
            QMessageBox.information(self, "정산 불러오기", f"고객관리에 출고일이 {label}인 고객이 없습니다.\n"
                                    "(취소된 고객 · 출고일이 비어 있는 고객은 넣지 않습니다)\n"
                                    "다른 달 고객은 [정산 수동 불러오기] 로 골라 넣을 수 있습니다.")
            return
        info = st.import_summary(self.items, new)
        if not info["add"]:
            n = len({it["customer"] for it in new})
            done = f"\n\n따로 있던 대리점수당 {folded}줄은 고객 줄 수수료에 합쳤습니다." if folded else ""
            QMessageBox.information(self, "정산 불러오기", f"{label} 출고 고객 {n}명이 모두 이미 정산서에 있습니다.{done}")
            return
        more = f"\n(이미 있는 {len(info['skip'])}명은 그대로 둡니다)" if info["skip"] else ""
        if QMessageBox.question(
                self, "정산 불러오기",
                f"{label} 출고 고객 {len(info['add'])}명을 정산서에 넣을까요?{more}\n\n{', '.join(info['add'])}\n\n"
                "고객명 · 차종 · 금융사 · 차량가 · 수수료만 넣습니다 — 수수료는 금융수수료 + 대리점수당 합계.\n"
                "용품비 · 페이백 · 차비 등은 직접 적어 주세요."
        ) != QMessageBox.Yes:
            return
        self._put_customers(new, folded)

    def pick_customers(self):
        """[정산 수동 불러오기] 고객관리 목록에서 체크한 고객만 넣는다."""
        if not self.can_import() or not self.loaded:
            return
        rows = self._customer_rows()
        if rows is None:
            return
        folded = self._fold_old()
        dlg = CustomerPickDialog(st.customer_choices(rows, parse_date=self.parse_date), self.items, self.month, self)
        if dlg.exec() != QDialog.Accepted:
            return
        new = dlg.chosen_items()
        if not new:
            return
        if not self._put_customers(new, folded):
            QMessageBox.information(self, "정산 불러오기", "고른 고객이 모두 이미 정산서에 있습니다.")

    def _set_dirty(self, on: bool, part: str = ""):
        """고친 것이 남았나 · 어느 부분인가(part — 모르면 전부). 끄면 고친 부분 표도 비운다."""
        self.dirty = on
        self.lbl_dirty.setVisible(on)
        if on:
            self._rev += 1
            for p in ((part,) if part else st.PARTS):
                self._parts[p] = self._rev
            self.lbl_msg.setText("")
            if self._clash is not None:                 # 고를 때까지 저장하지 않는다
                self.lbl_dirty.hide()
            elif not self.locked and self.loaded:
                self._autosave.start(AUTOSAVE_MS)                  # 멈춘 뒤 잠깐 있다가 저장(칠 때마다 다시 센다)
        else:
            self._parts.clear()

    # ------------------------------------------------------------ 저장
    def commit(self):
        """[저장] · Ctrl+S(v1.79.0) — 지금 바로 저장한다. 내 정산서면 '저장완료' 로 올린다(관리자 현황이 저절로
        새로고침돼 바로 보인다). 관리자가 다른 직원 것을 고칠 때는 상태는 그대로 두고 고친 것만 저장한다."""
        if self.locked or not self.loaded or self.employee_id is None:
            return
        self._commit_cell()                             # 고치던 칸을 먼저 넣는다
        if self.is_mine():
            self._save("submitted", done="저장했습니다 — 관리자 화면에 바로 보입니다.")
        elif self.dirty or self._parts:
            self._save(done="저장했습니다.")
        else:
            self._msg(f"바뀐 것이 없습니다 — 이미 저장되어 있습니다. ({datetime.now().strftime('%H:%M')})", good=True)

    def _commit_cell(self):
        """고치던 칸이 열려 있으면 넣는다(보던 칸은 그대로 둔다)."""
        t = self.tbl
        if t.state() == QAbstractItemView.EditingState:
            r, c = t.currentRow(), t.currentColumn()
            t.setCurrentCell(-1, -1)
            t.setCurrentCell(r, c)

    def save(self, status: str | None = None):
        """바로 저장(상태를 주면 그 상태로). 평소에는 고치면 저절로 저장되고(_save auto), 단추 · Ctrl+S 는 commit."""
        self._save(status=status)

    def flush(self):
        """고친 것이 남았으면 지금 저장을 보낸다(다른 달 · 다른 직원으로 넘어갈 때) — 기다리지 않는다."""
        if (self.dirty or self._want) and not self.locked and self.loaded:
            self._save(auto=True, force=True)
            self.dirty = False                          # 보냈다 — 넘어가는 정산서는 다시 보내지 않는다

    def flush_sync(self, ask: bool = True, leave: str = "닫을") -> bool:
        """창을 닫거나 다른 정산서로 넘어갈 때 — 고친 것을 저장하고 끝날 때까지 기다린다. 못 했으면 묻고,
        그만두면 False. ask=False(프로그램을 끄는 중)면 묻지 않는다."""
        self._autosave.stop()
        self.tbl.setCurrentCell(-1, -1)                 # 고치던 칸을 먼저 넣는다
        if not ((self.dirty or self._want) and not self.locked and self.loaded and self.employee_id is not None):
            try:
                self._wait(self._pool.submit(lambda: None))          # 보낸 자동 저장이 끝날 때까지는 기다린다
            except Exception:
                pass
            return True
        while True:
            if self._clash is not None:                  # 겹친 곳을 아직 안 골랐다 — 덮어쓰지 않는다
                pick = self._ask_clash(leave) if ask else "theirs"
                if pick != "mine":
                    return pick == "theirs"
                self._take_marks(self._clash)
                self._set_clash(None)
            data = self._payload(self._want or (None if self.status != "none" else "draft"), parts=set(self._parts))
            eid, m, base, sent = self.employee_id, self.month, self._base, self._sent
            self._tok += 1                               # 그 전에 물어 둔 답(자동 새로고침)은 버린다
            try:
                b = self._wait(self._pool.submit(lambda: st.save_checked(self.s, eid, m, data, base, sent)))
                break
            except Exception as e:                       # 인터넷 · 서버 — 닫을지 묻는다
                self._saving = False
                if getattr(e, "code", "") == "conflict" and getattr(e, "theirs", None):
                    self._set_clash({"parts": e.parts, "theirs": e.theirs})
                    if ask:
                        continue
                    return True
                if not ask:
                    return True
                self._msg(f"저장하지 못했습니다. ({e})", bad=True)
                if QMessageBox.question(self, "직원 정산", f"정산서를 저장하지 못했습니다.\n{e}\n\n저장하지 않고 {leave}까요?",
                                        QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
                    return True
                self._autosave.start(15000)              # 그대로 둔다 — 15초 뒤 다시 보낸다
                return False
        self._saving = False                            # 한 줄로 보내므로 앞서 보낸 저장도 다 끝났다
        sv_ = (b or {}).get("settlement") or {}
        if sv_.get("status"):
            self.status = sv_["status"]
        self._want = None
        self._set_dirty(False)
        self._autosave.stop()
        return True

    def _wait(self, job):
        """보낸 저장이 끝날 때까지 — 잠깐이면 그냥, 길어지면 진행 창을 띄우고(앱이 멈춘 것처럼 보이지 않게)."""
        try:
            return job.result(timeout=0.7)
        except _Late:
            if job.done():
                raise                                    # 일이 낸 시간 초과(기다림이 아니라)
        return busy.call(lambda: job.result(timeout=60), "정산서를 저장하는 중…", self)

    def _payload(self, status, parts=None):
        return st.payload(self.items, self.promo_level, self.promo_amount, self.card, self.memo, status=status,
                          rate=self.rate if self.is_admin else None, desk_fee=self.desk if self.is_admin else None,
                          parts=parts)

    def _save(self, status: str | None = None, auto: bool = False, force: bool = False, done: str = ""):
        if self.locked or not self.loaded or self.employee_id is None:
            return
        if auto and not (self.dirty or self._want):
            return
        if self._clash is not None:                     # 겹친 곳을 먼저 골라야 한다 — 덮어쓰지 않는다
            if status:
                self._want = status
            if not auto:
                self._commit_cell()
                self._msg("먼저 위에서 어느 쪽을 남길지 골라 주세요.", bad=True)
            return
        if auto and self._saving and not force:
            self._autosave.start(AUTOSAVE_MS)                      # 앞 저장이 아직 — 끝난 뒤에 다시
            return
        self._autosave.stop()
        if not auto:
            self._commit_cell()                         # 단추로 저장할 때만 고치던 칸을 먼저 넣는다
        if status:
            self._want = status                         # 못 보내면 다시 보낼 때도 이 상태로
        status = status or self._want
        if status is None and self.status == "none":
            status = "draft"
        # 고친 부분만 보낸다(v1.79.0) — 안 고친 줄 · 칸은 서버 것을 그대로 둔다(st.PARTS 설명)
        data = self._payload(status, parts=set(self._parts))
        eid, m, rev, gen = self.employee_id, self.month, self._rev, self._gen
        base, sent = self._base, self._sent
        self._tok += 1
        tok = self._tok
        self._saving = True
        self.lbl_dirty.setVisible(True)
        done = done or "자동 저장됨"

        def work():
            return st.save_checked(self.s, eid, m, data, base, sent)

        def ok(b):
            if tok == self._tok:                        # 가장 나중에 보낸 저장이 끝났다
                self._saving = False
            if gen != self._gen:                        # 그새 다른 정산서로 넘어갔다 — 화면은 그대로
                return
            b = b or {}
            sv_ = b.get("settlement") or {}
            if sv_:
                self.bundle["settlement"] = sv_
                self.status = sv_.get("status") or self.status
            elif status:
                self.status = status
            if status and self._want == status:
                self._want = None
            self.locked = self.status == "confirmed" and not self.is_admin
            for p in [p for p, r in self._parts.items() if r <= rev]:
                del self._parts[p]                      # 보낸 부분은 저장됐다(그 뒤에 또 고친 부분은 남는다)
            if rev == self._rev:                        # 보낸 뒤로 더 고친 것이 없다
                self._set_dirty(False)
            # 서버가 돌려준 정산서와 화면을 견준다 — 내가 안 고친 부분을 다른 곳에서 고쳤으면 받아 온다
            more = ""
            if tok == self._tok and sv_ and self._sync(b, mine=True):
                more = " · 다른 곳에서 고친 내용도 불러왔습니다"
            self._paint_status()
            self._msg(f"{done.rstrip('.')}{more} ({datetime.now().strftime('%H:%M')})", good=True)
            self.saved.emit()

        def bad(err):
            if tok == self._tok:
                self._saving = False
            if gen != self._gen:
                return
            if getattr(err, "code", "") == "conflict" and getattr(err, "theirs", None):
                self._msg("")
                self._set_clash({"parts": err.parts, "theirs": err.theirs})      # 고를 때까지 멈춘다
                return
            # 확정된 정산서 · 권한 없음은 다시 보내도 같다 — 다시 보내지 않는다
            fatal = getattr(err, "code", "") in ("locked", "forbidden", "not_found", "no_access")
            if fatal:
                self._want = None
            again = not fatal and (self.dirty or bool(self._parts) or bool(self._want))
            tail = " — 잠시 뒤 다시 합니다." if again else "." if fatal else " — 다시 눌러 주세요."
            self._msg(f"저장하지 못했습니다{tail} ({err})", bad=True)
            if again:
                self._autosave.start(15000)             # 15초 뒤 다시
        _bg_q(self._pool, self._relay, work, ok, bad)

    # ------------------------------------------------------------ 자동 새로고침(v1.79.0)
    def refresh(self):
        """서버에 바뀐 것이 있나 조용히 본다 — 다른 곳(직원 · 관리자 · 내 폰)에서 고친 것을 받아 온다.
        화면에 고친 것이 남았으면 그것을 보내는 게 먼저다(건드리지 않는다)."""
        if (not self.loaded or self.employee_id is None or self._asking or self.dirty or self._parts
                or self._want or self._saving or self._hands_on()):
            return
        self._asking = True
        gen, tok, eid, m = self._gen, self._tok, self.employee_id, self.month

        def ok(b):
            self._asking = False
            if gen == self._gen and tok == self._tok and self._sync(b or {}):
                self._msg(f"다른 곳에서 고친 내용을 불러왔습니다 ({datetime.now().strftime('%H:%M')})", good=True)

        def bad(_err):
            self._asking = False                        # 조용히 — 다음에 다시 본다
        _bg_q(self._pool, self._relay, lambda: self.s.get(eid, m), ok, bad)

    def _hands_on(self) -> bool:
        """칸을 고치는 중이거나 메뉴 · 물음 창이 떠 있다 — 이럴 때는 화면을 바꾸지 않는다(다음에)."""
        if self.tbl.state() == QAbstractItemView.EditingState:
            return True
        app = QApplication.instance()
        return app is not None and (app.activePopupWidget() is not None or app.activeModalWidget() is not None)

    def _screen(self) -> dict:
        """지금 화면의 내용을 서버 묶음 꼴로(st.shape 로 견주려고)."""
        return {"employee": self.bundle.get("employee") or {}, "items": self.items,
                "settlement": {"status": self.status, "rate": self.rate, "desk_fee": self.desk,
                               "promo_level": self.promo_level, "promo_amount": self.promo_amount,
                               "card_payment": self.card, "memo": self.memo}}

    def _sync(self, b: dict, mine: bool = False) -> bool:
        """서버가 준 정산서 b 에 화면을 맞춘다 → 화면을 바꿨으면 True. 화면에 고친 것이 남았거나(곧 보낸다) 칸을
        고치는 중이면 그대로 두고 다음에 본다. 내용이 같으면(내가 방금 저장한 것) 표만 새로 적는다."""
        key = st.stamp(b)
        if key == self._seen:
            return False
        if self.dirty or self._parts or self._want or self._hands_on():
            return False                                # 보낼 것이 남았다(다시 보내려는 [저장] 포함) — 그것부터
        if (self._lossy and mine) or st.shape(b) == st.shape(self._screen()):
            self._seen = key
            self.bundle = b
            self._base = dict(b.get("marks") or {})
            return False
        self._apply(b)
        return True

    def _apply(self, b: dict):
        """서버에서 온 정산서로 화면을 바꾼다 — 보던 칸 · 자리 · 줄 수는 그대로 둔다."""
        t = self.tbl
        r, c = t.currentRow(), t.currentColumn()
        vs, hs = t.verticalScrollBar().value(), t.horizontalScrollBar().value()
        self.set_bundle(b, keep_rows=len(self.items))
        if 0 <= r < t.rowCount() and 0 <= c < t.columnCount():
            t.setCurrentCell(r, c)
        t.verticalScrollBar().setValue(vs)
        t.horizontalScrollBar().setValue(hs)
        if st.shape(b) != st.shape(self._screen()):
            self._lossy = True                          # 화면이 그대로 못 담는 글 — 내 저장의 답으로는 다시 그리지 않는다

    def _busy(self, on: bool):
        for b in (self.btn_save, self.btn_unconfirm, self.btn_reload):
            b.setEnabled(not on)

    def _msg(self, text, good=False, bad=False):
        tone = "green" if good else "red" if bad else ""
        self.lbl_msg.setStyleSheet(f"color:{theme.strong(tone)};" if tone else f"color:{theme.c('subtext')};")
        self.lbl_msg.setText(text)

    def ask_leave(self) -> bool:
        """다른 달 · 다른 직원으로 넘어갈 때 — 고친 것은 저장하고 넘어간다(묻지 않는다 · v1.70.0 자동 저장).
        저장하지 못했으면 넘어가지 않고 알린다(v1.84.0 — 예전엔 마지막에 고친 것이 조용히 사라졌다)."""
        if not self.flush_sync(leave="넘어갈"):
            return False
        self._set_dirty(False)                          # 저장했거나, 버리고 넘어가겠다고 골랐다
        self._want = None
        self._autosave.stop()
        self._set_clash(None)
        return True

    # ------------------------------------------------------------ 같은 곳을 다른 데서 먼저 고쳤을 때(v1.84.0)
    def _set_clash(self, clash: dict | None):
        self._clash = clash
        self.box_clash.setVisible(clash is not None)
        if clash is None:
            return
        self._autosave.stop()
        what = st.diff_text(self._screen(), clash["theirs"], clash["parts"]) or "정산서"
        self.lbl_clash.setText(f"그 사이 다른 곳(다른 PC · 폰)에서 같은 곳을 고쳤습니다 — 다른 곳: {what}\n"
                               "아직 저장하지 않았습니다. 어느 쪽을 남길지 골라 주세요.")
        self.lbl_dirty.hide()

    def keep_mine(self):
        """[내 내용으로 저장] — 본 것 위에 내 것을 쓴다(그새 또 바뀌었으면 다시 묻는다)."""
        c = self._clash
        if c is None:
            return
        self._commit_cell()
        self._take_marks(c)
        self._set_clash(None)
        self._save(done="내 내용으로 저장했습니다.")

    def _take_marks(self, clash: dict):
        marks = clash["theirs"].get("marks") or {}
        self._base.update({p: marks.get(p) for p in clash["parts"]})

    def take_theirs(self):
        """[다른 곳 내용 불러오기] — 겹친 곳은 서버 것으로, 겹치지 않은 내 고침은 그대로 두고 저장한다."""
        c = self._clash
        if c is None:
            return
        self._commit_cell()
        mine, want = self._screen(), self._want
        rest = [p for p in self._parts if p not in c["parts"]]
        self.set_bundle(st.overlay(c["theirs"], mine, rest), keep_rows=len(self.items))
        self._want = want
        for p in rest:
            self._set_dirty(True, p)
        self._paint_status()
        if rest or want:
            self._save(auto=True, done="다른 곳 내용을 불러왔습니다 · 저장됨")
        else:
            self._msg("다른 곳 내용을 불러왔습니다.", good=True)

    def _ask_clash(self, leave: str) -> str:
        """넘어가거나 닫으려는데 겹친 곳을 아직 안 골랐다 → "mine" · "theirs" · ""(그만두기)."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("직원 정산")
        box.setText(self.lbl_clash.text())
        mine = box.addButton("내 내용으로 저장", QMessageBox.AcceptRole)
        theirs = box.addButton("다른 곳 내용 그대로 두기", QMessageBox.DestructiveRole)
        stay = box.addButton("닫지 않기" if leave == "닫을" else "넘어가지 않기", QMessageBox.RejectRole)
        box.setDefaultButton(stay)
        box.exec()
        return "mine" if box.clickedButton() is mine else "theirs" if box.clickedButton() is theirs else ""


def team_combo(team=None) -> QComboBox:
    """팀 고르기 — '팀 미지정' · 1팀 ~ 5팀(예전 값이 그 밖이면 덧붙인다)."""
    cb = QComboBox()
    cb.addItem(st.NO_TEAM, None)
    for t in st.TEAMS:
        cb.addItem(st.team_label(t), t)
    t = st.team_of({"team": team})
    if t and cb.findData(t) < 0:
        cb.addItem(st.team_label(t), t)
    cb.setCurrentIndex(max(cb.findData(t), 0) if t else 0)
    return cb


def person_text(e: dict) -> str:
    """'박진호 차장 · 관리자' — 관리자는 이름 뒤에 표시(팀 맨 위에 선다)."""
    who = " ".join(x for x in dict.fromkeys([e.get("name") or "", e.get("rank") or ""]) if x)
    return who + (" · 관리자" if e.get("role") == "admin" else "")


class CustomerPickDialog(QDialog):
    """[정산 수동 불러오기](v1.75.0) — 고객관리 목록에서 체크해 고른다. 출고월 · 검색으로 좁히고(체크는 그대로 남는다),
    이미 정산서에 있는 고객은 '이미 있음' 으로 보이고 고를 수 없다. 출고일이 '미정'(빈칸)인 고객은 어느 달을 골라도
    아래에 함께 보인다(v1.76.0 지점장: "출고일 미정 고객이 목록에 안 나와")."""

    COLS = ["", "출고일", "고객명", "차종", "금융사", "출고유형", "진행현황", "금융수수료", "대리점수당", "넣을 수수료"]
    ALL, NO_DATE = "전체", "출고일 미정만"

    def __init__(self, choices, items, month, parent=None):
        super().__init__(parent)
        self.setWindowTitle("정산 수동 불러오기 — 고객관리에서 고르기")
        self.resize(980, 620)
        self.choices = list(choices or [])
        self.have = [all(st.has_deal(items, it) for it in c["items"]) for c in self.choices]
        self.checked: set[int] = set()
        v = QVBoxLayout(self)
        v.addWidget(_label("넣을 고객을 체크하세요 — 고객 한 명 한 줄, 수수료 칸에 금융수수료 + 대리점수당 합계가 들어갑니다. "
                           "용품비 · 페이백 · 차비는 직접 적어 주세요.", sub=True))
        top = QHBoxLayout()
        top.addWidget(QLabel("출고월"))
        self.cb_month = QComboBox()
        months = sorted({c["month"] for c in self.choices if c["month"]}, reverse=True)
        self.cb_month.addItem(self.ALL, "*")
        for m in months:
            self.cb_month.addItem(st.month_label(m), m)
        if any(not c["month"] for c in self.choices):
            self.cb_month.addItem(self.NO_DATE, "")
        i = self.cb_month.findData(month)
        self.cb_month.setCurrentIndex(i if i >= 0 else 0)
        top.addWidget(self.cb_month)
        self.ed_find = QLineEdit()
        self.ed_find.setPlaceholderText("고객명 · 차종 · 금융사 찾기")
        self.ed_find.setClearButtonEnabled(True)
        top.addWidget(self.ed_find, 1)
        self.btn_all = QPushButton("보이는 고객 모두 체크")
        self.btn_none = QPushButton("체크 모두 풀기")
        top.addWidget(self.btn_all)
        top.addWidget(self.btn_none)
        v.addLayout(top)
        self.tbl = QTableWidget(0, len(self.COLS))
        self.tbl.setHorizontalHeaderLabels(self.COLS)
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
        hh = self.tbl.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.Stretch)
        v.addWidget(self.tbl, 1)
        low = QHBoxLayout()
        self.lbl_count = QLabel()
        low.addWidget(self.lbl_count, 1)
        self.btn_ok = QPushButton("불러오기")
        self.btn_ok.setDefault(True)
        self.btn_cancel = QPushButton("취소")
        low.addWidget(self.btn_ok)
        low.addWidget(self.btn_cancel)
        v.addLayout(low)
        self.cb_month.currentIndexChanged.connect(self._fill)
        self.ed_find.textChanged.connect(self._fill)
        self.btn_all.clicked.connect(self.check_shown)
        self.btn_none.clicked.connect(self.uncheck_all)
        self.tbl.itemChanged.connect(self._on_item)
        self.tbl.cellDoubleClicked.connect(self._toggle_row)
        self.btn_ok.clicked.connect(self.accept)
        self.btn_cancel.clicked.connect(self.reject)
        self._filling = False
        self._fill()

    def shown(self) -> list:
        """지금 출고월 · 검색에 맞는 고객 번호들."""
        m = self.cb_month.currentData()
        q = re.sub(r"\s+", "", self.ed_find.text()).lower()
        out = []
        for i, c in enumerate(self.choices):
            if m != "*" and c["month"] != m and c["month"]:    # 미정(빈 달)은 늘 보인다
                continue
            if q and q not in re.sub(r"\s+", "", f"{c['customer']}{c['model']}{c['finance']}").lower():
                continue
            out.append(i)
        return out

    def _fill(self, *_):
        self._filling = True
        rows = self.shown()
        self.tbl.setRowCount(len(rows))
        for r, i in enumerate(rows):
            c = self.choices[i]
            have = self.have[i]
            chk = QTableWidgetItem("이미 있음" if have else "")
            chk.setData(Qt.UserRole, i)
            if have:
                chk.setFlags(Qt.ItemIsEnabled)
            else:
                chk.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable | Qt.ItemIsSelectable)
                chk.setCheckState(Qt.Checked if i in self.checked else Qt.Unchecked)
            self.tbl.setItem(r, 0, chk)
            d = c["date"]
            vals = [f"{d.year}-{d.month:02d}-{d.day:02d}" if d else "미정", c["customer"], c["model"], c["finance"],
                    c["kind"], c["status"], st.won(c["fee"]), st.won(c["incentive"]),
                    st.won(c["fee"] + c["incentive"])]
            for k, t in enumerate(vals, start=1):
                it = QTableWidgetItem(t)
                it.setFlags(Qt.ItemIsEnabled if not have else Qt.NoItemFlags)
                if k >= 7:
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.tbl.setItem(r, k, it)
        self._filling = False
        m = self.cb_month.currentData()
        self.btn_all.setText(f"{self.cb_month.currentText()} 고객 모두 체크" if m not in ("*", "") else "보이는 고객 모두 체크")
        self._count()

    def _on_item(self, it):
        if self._filling or it.column() != 0:
            return
        i = it.data(Qt.UserRole)
        if i is None or self.have[i]:
            return
        if it.checkState() == Qt.Checked:
            self.checked.add(i)
        else:
            self.checked.discard(i)
        self._count()

    def _toggle_row(self, r, _c=0):
        it = self.tbl.item(r, 0)
        if it is not None and it.flags() & Qt.ItemIsUserCheckable:
            it.setCheckState(Qt.Unchecked if it.checkState() == Qt.Checked else Qt.Checked)

    def set_checked(self, i: int, on: bool = True):
        """번호 i 고객을 체크(이미 있는 고객은 안 된다) — 화면에 보이는 줄도 맞춘다."""
        if self.have[i]:
            return
        (self.checked.add if on else self.checked.discard)(i)
        self._fill()

    def check_shown(self):
        """보이는 고객 모두 체크 — 달을 골랐을 때 함께 보이는 '미정' 고객은 빼고(하나씩 체크)."""
        m = self.cb_month.currentData()
        self.checked.update(i for i in self.shown() if not self.have[i]
                            and (m in ("*", "") or self.choices[i]["month"]))
        self._fill()

    def uncheck_all(self):
        self.checked.clear()
        self._fill()

    def _count(self):
        n = len(self.checked)
        inc = sum(1 for i in self.checked if self.choices[i]["incentive"])
        self.lbl_count.setText(f"{n}명 고름" + (f" · 대리점수당 합산 {inc}명" if inc else "")
                               + f"   (목록 {len(self.choices)}명 · 보이는 {self.tbl.rowCount()}명)")
        self.btn_ok.setEnabled(n > 0)
        self.btn_ok.setText(f"불러오기 ({n}명)" if n else "불러오기")

    def chosen_items(self) -> list:
        """체크한 고객의 정산서 줄 — 목록 차례(출고일 늦은 것 먼저)가 아니라 출고일 빠른 차례로."""
        picked = sorted(self.checked, key=lambda i: (self.choices[i]["date"] is None,
                                                     self.choices[i]["date"].toordinal() if self.choices[i]["date"] else 0))
        return [it for i in picked for it in self.choices[i]["items"]]


SUM_COLS = ["이름", "상태", "용품지원\n대납/페이백", "AG 수수료\n대리점수당", "예상금액\n<공제전>", "실 지급\n급여액",
            "대당 평균\n수수료", "렌트\n/ 리스", "비제휴 기준\n할부 / 일시불", "총 대수", "최근 수정"]


class SummaryPage(QWidget):
    """관리자 — 달마다 직원별 합계(홈페이지 /admin)."""
    open_employee = Signal(object)                 # 직원 id

    def __init__(self, session: st.Session):
        super().__init__()
        self.s = session
        self.month = st.this_month()
        self.sm = {"rows": [], "totals": {}, "averages": {}}
        self._raw = None                             # 지금 그려 둔 서버 답(자동 새로고침 — 같으면 다시 그리지 않는다)
        self._seq = 0                                # 물을 때마다 +1 — 늦게 온 옛 답은 버린다
        self._asking = False
        self._relay = _Relay(self)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        k = QHBoxLayout()
        self.k_final = _Kpi("실 지급 급여액 합계", hero=True)
        self.k_ag = _Kpi("AG 수수료 / 대리점수당 합계")
        self.k_cars = _Kpi("총 대수")
        self.k_state = _Kpi("저장 · 확정")
        for w in (self.k_final, self.k_ag, self.k_cars, self.k_state):
            k.addWidget(w, 1)
        v.addLayout(k)
        self.tbl = QTableWidget(0, len(SUM_COLS))
        self.tbl.setHorizontalHeaderLabels(SUM_COLS)
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.tbl.cellDoubleClicked.connect(self._open)
        v.addWidget(self.tbl, 1)
        self.lbl_wait = _label("", sub=True)         # 아직 저장하지 않은 직원(v1.84.0)
        self.lbl_wait.setWordWrap(True)
        self.lbl_wait.hide()
        v.addWidget(self.lbl_wait)
        bar = QHBoxLayout()
        self.lbl_msg = _label("직원 줄을 두 번 누르면 그 사람의 정산서가 열립니다. 마우스를 올리면 메모가 보입니다.", sub=True)
        bar.addWidget(self.lbl_msg, 1)
        self.lbl_live = _label("", sub=True)         # 자동 새로고침이 마지막으로 서버를 본 때
        self.lbl_live.setToolTip("창이 떠 있는 동안 저절로 새로고침합니다 — 직원이 [저장] 을 누르면 바로 보입니다.")
        bar.addWidget(self.lbl_live)
        self.btn_csv = QPushButton("엑셀(CSV) 저장")
        self.btn_csv.clicked.connect(self.save_csv)
        self.btn_reload = QPushButton("새로고침")
        self.btn_reload.clicked.connect(self.reload)
        bar.addWidget(self.btn_csv)
        bar.addWidget(self.btn_reload)
        v.addLayout(bar)

    def load(self, month: str):
        self.month = month
        self.reload()

    def reload(self):
        """눈에 보이게 다시 — [새로고침] · 달을 바꿀 때."""
        self.btn_reload.setEnabled(False)
        self.lbl_msg.setText("불러오는 중…")
        self._ask(False)

    def refresh(self, force: bool = False):
        """조용히 다시(v1.79.0 자동 새로고침) — 바뀐 것이 있을 때만 표를 새로 그린다(보던 줄 · 자리는 그대로).
        force: 방금 저장했다 — 묻는 중이어도 새로 묻는다(먼저 물은 답은 저장 전 것일 수 있다)."""
        if self._asking and not force:
            return
        self._ask(True)

    def _ask(self, quiet: bool):
        self._seq += 1
        seq, m = self._seq, self.month
        self._asking = True
        _bg(self, self._relay, lambda: self.s.admin_month(m),
            lambda b: seq == self._seq and self._got(b or [], quiet),
            lambda e: seq == self._seq and self._failed(e, quiet))

    def _failed(self, err, quiet: bool = False):
        self._asking = False
        self.btn_reload.setEnabled(True)
        if quiet:                                    # 조용히 물은 것 — 보던 표 · 글은 그대로
            self.lbl_live.setText("자동 새로고침 — 서버에 닿지 못했습니다(다시 시도합니다)")
        else:
            self.lbl_msg.setText(str(err))

    def _got(self, bundles: list, quiet: bool):
        self._asking = False
        self.btn_reload.setEnabled(True)
        self.lbl_live.setText(f"자동 새로고침 · {datetime.now().strftime('%H:%M:%S')} 확인")
        if quiet and self._raw is not None and bundles == self._raw:
            return                                   # 바뀐 것이 없다 — 화면은 그대로
        names = self._changed(bundles) if quiet else []
        row = self.tbl.currentRow()
        it = self.tbl.item(row, 0) if row >= 0 else None
        cur, col = (it.data(Qt.UserRole) if it is not None else None), self.tbl.currentColumn()
        vs = self.tbl.verticalScrollBar().value()
        self._loaded(bundles)
        if cur:                                      # 고른 줄 · 보던 자리는 그대로
            for r in range(self.tbl.rowCount()):
                x = self.tbl.item(r, 0)
                if x is not None and x.data(Qt.UserRole) == cur:
                    self.tbl.setCurrentCell(r, max(col, 0))
                    break
        self.tbl.verticalScrollBar().setValue(vs)
        if names:
            self.lbl_msg.setText(f"방금 바뀜 — {', '.join(names)} ({datetime.now().strftime('%H:%M')})")

    def _changed(self, bundles: list) -> list:
        """앞서 그린 것과 견줘 정산서가 바뀐 직원 이름들(자동 새로고침 때 '방금 바뀜' 으로 알린다)."""
        old = {(b.get("employee") or {}).get("id"): b for b in self._raw or []}
        out = []
        for b in bundles:
            e = b.get("employee") or {}
            o = old.get(e.get("id"))
            if o is not None and (o.get("settlement") != b.get("settlement") or o.get("items") != b.get("items")):
                out.append(" ".join(x for x in dict.fromkeys([e.get("name") or "", e.get("rank") or ""]) if x))
        return out

    def _loaded(self, bundles):
        self._asking = False
        self._raw = bundles or []
        self.btn_reload.setEnabled(True)
        self.lbl_msg.setText("직원 줄을 두 번 누르면 그 사람의 정산서가 열립니다. 마우스를 올리면 메모가 보입니다.")
        self.sm = st.summarize(bundles or [])
        rows, t, a = self.sm["rows"], self.sm["totals"], self.sm["averages"]
        # 팀마다 머리줄(v1.71.0) — 1팀(관리자 → 팀원) · 2팀 … · 팀 미지정. 팀이 하나도 없으면 머리줄 없이.
        groups = [k for k in dict.fromkeys(x.get("team") for x in rows)]
        heads = groups != [None]
        self.tbl.clearSpans()
        self.tbl.setRowCount(len(rows) + (len(groups) if heads else 0) + 2)
        today = datetime.now().astimezone().date()
        r = -1
        last = object()
        for x in rows:
            if heads and x.get("team") != last:
                last = x.get("team")
                r += 1
                n_in = len([y for y in rows if y.get("team") == last])
                hd = QTableWidgetItem(f"{st.team_label(last)} · {n_in}명")
                f = hd.font()
                f.setBold(True)
                hd.setFont(f)
                hd.setBackground(QColor(theme.strong_bg("violet")))
                hd.setForeground(QColor(theme.strong("violet")))
                self.tbl.setItem(r, 0, hd)
                for c in range(1, len(SUM_COLS)):
                    blank = QTableWidgetItem("")
                    blank.setBackground(QColor(theme.strong_bg("violet")))
                    self.tbl.setItem(r, c, blank)
                self.tbl.setSpan(r, 0, 1, len(SUM_COLS))
            r += 1
            upd, fresh = "", False
            if x.get("updated_at"):
                try:
                    d = datetime.fromisoformat(str(x["updated_at"]).replace("Z", "+00:00")).astimezone()
                    upd = d.strftime("%m/%d %H:%M")
                    fresh = d.date() == today
                except ValueError:
                    upd = ""
            vals = [person_text(x), st.STATUS_LABEL.get(x["status"], x["status"]), st.won(x["support"]),
                    st.won(x["ag"]), st.won(x["expected"]), st.won(x["final"]), st.won(x["avgPerCar"]),
                    x["rentLease"] or "-", x["installment"] or "-", x["cars"] or "-", upd]
            for c, val in enumerate(vals):
                it = QTableWidgetItem(str(val))
                it.setData(Qt.UserRole, x["id"])
                if x["memo"]:
                    it.setToolTip(x["memo"])
                # 글자(이름 · 상태 · 최근 수정)는 가운데, 숫자는 오른쪽(v1.70.0)
                it.setTextAlignment((Qt.AlignRight if 2 <= c <= 9 else Qt.AlignHCenter) | Qt.AlignVCenter)
                if c == 1:
                    tone = STATUS_TONE.get(x["status"], "gray")
                    it.setForeground(QColor(theme.strong(tone)))
                if c == 10 and fresh:                  # 오늘 고친 정산서 — 노랗게(v1.70.0 지점장 요청)
                    it.setBackground(QColor(theme.row_tint("yellow")))
                    it.setForeground(QColor(theme.c("text")))
                    it.setToolTip((x["memo"] + "\n" if x["memo"] else "") + "오늘 수정됨")
                if c == 5 or (c == 0 and x.get("role") == "admin"):
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                self.tbl.setItem(r, c, it)
        foot = [["총 금액", "", st.won(t.get("support", 0)), st.won(t.get("ag", 0)), st.won(t.get("expected", 0)),
                 st.won(t.get("final", 0)), st.won(t.get("avgPerCar", 0)), t.get("rentLease", 0),
                 t.get("installment", 0), t.get("cars", 0), ""],
                ["평균 금액", "", st.won(a.get("support", 0)), st.won(a.get("ag", 0)), st.won(a.get("expected", 0)),
                 st.won(a.get("final", 0)), "", "", "", round(a.get("cars", 0), 1), ""]]
        for i, vals in enumerate(foot):
            for c, val in enumerate(vals):
                it = QTableWidgetItem(str(val))
                f = it.font()
                f.setBold(True)
                it.setFont(f)
                it.setBackground(QColor(theme.strong_bg("gray")))
                it.setTextAlignment((Qt.AlignRight if 2 <= c <= 9 else Qt.AlignHCenter) | Qt.AlignVCenter)
                self.tbl.setItem(r + 1 + i, c, it)
        sub = len([x for x in rows if x["status"] == "submitted"])
        conf = len([x for x in rows if x["status"] == "confirmed"])
        self.k_final.set(f"{st.won(t.get('final', 0))}원", f"{st.month_label(self.month)} · 직원 {len(rows)}명")
        self.k_ag.set(f"{st.won(t.get('ag', 0))}원", f"예상금액<공제전> {st.won(t.get('expected', 0))}원")
        self.k_cars.set(f"{t.get('cars', 0)}대", f"렌트/리스 {t.get('rentLease', 0)} · 할부/일시불 "
                        f"{t.get('installment', 0)}")
        self.k_state.set(f"{sub} · {conf}", f"저장완료 {sub}명 · 확정 {conf}명 / {len(rows)}명")
        self._paint_wait()

    def _paint_wait(self):
        """아직 [저장] 하지 않은 직원 — 월말 취합할 때 바로 보이게(지난 달 · 이번 달만)."""
        names = st.not_saved(self._raw) if st.shift_month(st.this_month(), -1) <= self.month <= st.this_month() else []
        self.lbl_wait.setVisible(bool(names))
        self.lbl_wait.setText(f"아직 저장하지 않은 직원 {len(names)}명 — {' · '.join(names)}" if names else "")

    def _open(self, r, _c):
        it = self.tbl.item(r, 0)
        eid = it.data(Qt.UserRole) if it else None
        if eid:
            self.open_employee.emit(eid)

    def save_csv(self):
        if not self.sm["rows"]:
            QMessageBox.information(self, "엑셀(CSV) 저장", "저장할 정산 현황이 없습니다.")
            return
        path, _f = QFileDialog.getSaveFileName(self, "엑셀(CSV) 저장",
                                               str(Path.home() / f"정산현황_{self.month}.csv"), "CSV (*.csv)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                csv.writer(f).writerows(st.csv_lines(self.month, self.sm))
        except OSError as e:
            QMessageBox.warning(self, "엑셀(CSV) 저장", f"저장하지 못했습니다.\n{e}")
            return
        self.lbl_msg.setText(f"저장했습니다 — {path}")


STAFF_COLS = ["이름", "팀", "직급", "지급률", "책상비", "권한", "사용", "구글 계정"]


class StaffPage(QWidget):
    """관리자 — 직원 목록(홈페이지 /admin/staff). 개인코드 대신 구글 계정(회원 목록에서 지점장이 잇는다)."""
    changed = Signal()

    def __init__(self, session: st.Session):
        super().__init__()
        self.s = session
        self.rows: list = []
        self._relay = _Relay(self)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(_label("팀을 정하면 현황 · 목록이 1팀(관리자 → 팀원) · 2팀 … 차례로 섭니다. "
                           "사용을 끄면 정산 메뉴가 사라지고 다음 달 현황에서 빠집니다(지난 정산 기록은 그대로). "
                           "구글 계정은 지점장이 [회원 목록]에서 이어 줍니다. 지급률이 '자동'이면 직급 기준(사원·주임·"
                           "대리 40%, 그 위 50%)입니다.", sub=True))
        self.tbl = QTableWidget(0, len(STAFF_COLS))
        self.tbl.setHorizontalHeaderLabels(STAFF_COLS)
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        v.addWidget(self.tbl, 1)
        bar = QHBoxLayout()
        self.lbl_msg = _label("", sub=True)
        bar.addWidget(self.lbl_msg, 1)
        self.btn_add = QPushButton("+ 직원 추가")
        self.btn_save = QPushButton("변경 저장")
        self.btn_reload = QPushButton("새로고침")
        self.btn_add.clicked.connect(self.add_row)
        self.btn_save.clicked.connect(self.save)
        self.btn_reload.clicked.connect(self.reload)
        for b in (self.btn_add, self.btn_save, self.btn_reload):
            bar.addWidget(b)
        v.addLayout(bar)

    def reload(self):
        self.lbl_msg.setText("불러오는 중…")
        _bg(self, self._relay, self.s.employees, self._loaded, lambda e: self.lbl_msg.setText(str(e)))

    def _loaded(self, rows):
        self.rows = st.sort_team(list(rows or []))
        self.tbl.setRowCount(0)
        for e in self.rows:
            self._add(e)
        self.lbl_msg.setText(f"직원 {len([e for e in self.rows if e.get('role') == 'staff'])}명")

    def _add(self, e: dict):
        r = self.tbl.rowCount()
        self.tbl.insertRow(r)
        me = (self.s.me or {}).get("id") == e.get("id")
        boss = self.is_owner                       # 지점장 줄 · 관리자 지정은 지점장만(v1.84.0 — 서버도 막는다)
        lock = not boss and str(e.get("email") or "").strip().lower() == members.OWNER
        name = QTableWidgetItem(e.get("name") or "")
        name.setData(Qt.UserRole, e.get("id"))
        self.tbl.setItem(r, 0, name)
        self.tbl.setCellWidget(r, 1, team_combo(e.get("team")))
        rank = QComboBox()
        rank.addItems(st.RANKS + ([] if (e.get("rank") or "주임") in st.RANKS else [e.get("rank")]))
        rank.setCurrentText(e.get("rank") or "주임")
        self.tbl.setCellWidget(r, 2, rank)
        ro = e.get("rate_override")
        # 지급률은 40% · 50% 둘 중에서만 고른다(v1.70.0 지점장 요청). '자동' = 직급 기준.
        rate = QComboBox()
        rate.addItem(f"자동({st.pct(st.rank_rate(rank.currentText()))})", None)
        for x in st.RATES:
            rate.addItem(st.pct(x), x)
        if ro is not None:
            i = next((k for k in range(1, rate.count()) if abs(rate.itemData(k) - st.num(ro)) < 1e-9), -1)
            if i < 0:                                  # 예전에 넣어 둔 다른 값 — 그대로 보이게만
                rate.addItem(st.pct(ro) + " (예전 값)", st.num(ro))
                i = rate.count() - 1
            rate.setCurrentIndex(i)
        rank.currentTextChanged.connect(lambda t, cb=rate: cb.setItemText(0, f"자동({st.pct(st.rank_rate(t))})"))
        self.tbl.setCellWidget(r, 3, rate)
        desk = QLineEdit(f"{st.js_round(e.get('desk_fee', 400000)):,}")
        self.tbl.setCellWidget(r, 4, desk)
        role = QComboBox()
        role.addItem("직원", "staff")
        role.addItem("관리자", "admin")
        role.setCurrentIndex(1 if e.get("role") == "admin" else 0)
        role.setEnabled(boss and not me)
        if not boss:
            role.setToolTip("관리자로 올리고 내리는 것은 지점장만 할 수 있습니다.")
        self.tbl.setCellWidget(r, 5, role)
        act = QCheckBox()
        act.setChecked(bool(e.get("active", True)))
        act.setEnabled(not me and (boss or e.get("role") != "admin"))
        self.tbl.setCellWidget(r, 6, act)
        em = QTableWidgetItem(e.get("email") or "— (회원 목록에서 연결)")
        em.setFlags(Qt.ItemIsEnabled)
        em.setForeground(QColor(theme.c("text") if e.get("email") else theme.c("subtext")))
        self.tbl.setItem(r, 7, em)
        if lock:
            name.setFlags(Qt.ItemIsEnabled)
            name.setToolTip("지점장 줄은 지점장만 바꿀 수 있습니다.")
            for c in range(1, 7):
                self.tbl.cellWidget(r, c).setEnabled(False)

    @property
    def is_owner(self) -> bool:
        """지점장인가 — 앱에 로그인한 구글 계정으로 본다(서버는 이어 둔 이메일로 다시 본다)."""
        me = str((self.s.me or {}).get("email") or "").strip().lower()
        if not me:
            mine = next((e for e in self.rows if e.get("id") == (self.s.me or {}).get("id")), {})
            me = str(mine.get("email") or "").strip().lower()
        return me == members.OWNER

    def add_row(self):
        self._add({"name": "", "rank": "주임", "role": "staff", "desk_fee": 400000, "active": True})
        self.tbl.setCurrentCell(self.tbl.rowCount() - 1, 0)
        self.tbl.editItem(self.tbl.item(self.tbl.rowCount() - 1, 0))

    def _row_data(self, r: int) -> dict:
        w = self.tbl.cellWidget
        rate = w(r, 3).currentData()
        team = w(r, 1).currentData()
        return {"id": self.tbl.item(r, 0).data(Qt.UserRole) or "", "name": (self.tbl.item(r, 0).text() or "").strip(),
                "team": "" if team is None else int(team),
                "rank": w(r, 2).currentText(), "role": w(r, 5).currentData(),
                "rate_override": "" if rate is None else float(rate),
                "desk_fee": parse_num(w(r, 4).text()), "active": w(r, 6).isChecked()}

    @staticmethod
    def _same(d: dict, e: dict) -> bool:
        ro = e.get("rate_override")
        return (d["name"] == (e.get("name") or "") and d["rank"] == e.get("rank") and d["role"] == e.get("role")
                and (d["team"] or None) == st.team_of(e)
                and (d["rate_override"] == "" if ro is None else d["rate_override"] != ""
                     and abs(float(d["rate_override"]) - float(ro)) < 1e-9)
                and abs(d["desk_fee"] - st.num(e.get("desk_fee"))) < 0.5 and d["active"] == bool(e.get("active")))

    def save(self):
        by_id = {e.get("id"): e for e in self.rows}
        todo = []
        for r in range(self.tbl.rowCount()):
            d = self._row_data(r)
            if not d["id"] and not d["name"]:
                continue                               # 비워 둔 새 줄
            if d["id"] and self._same(d, by_id.get(d["id"], {})):
                continue
            if not d["name"]:
                self.lbl_msg.setText("이름을 입력해 주세요.")
                return
            todo.append(d)
        if not todo:
            self.lbl_msg.setText("바뀐 것이 없습니다.")
            return
        self.btn_save.setEnabled(False)
        self.lbl_msg.setText("저장 중…")

        def work():
            for d in todo:
                self.s.save_employee(d)
            return len(todo)

        def ok(n):
            self.btn_save.setEnabled(True)
            self.reload()
            self.lbl_msg.setText(f"{n}명 저장했습니다.")
            self.changed.emit()

        def bad(e):
            self.btn_save.setEnabled(True)
            self.lbl_msg.setText(str(e))
            self.reload()
        _bg(self, self._relay, work, ok, bad)


class SettleWindow(QWidget):
    """[직원 정산] 창 — 직원은 내 정산서, 관리자는 현황 · 정산서 · 직원 관리."""

    def __init__(self, session: st.Session, parent=None, customer_source=None, parse_date=None):
        super().__init__(parent, Qt.Window)
        self.s = session
        me = session.me or {}
        self.is_admin = session.is_admin
        self.setWindowTitle("직원 정산 — " + " ".join(x for x in dict.fromkeys([me.get("name") or "", me.get("rank") or ""]) if x))
        self.resize(1360, 860)
        self.setStyleSheet(f"SettleWindow {{ background:{theme.c('window_bg')}; }}")
        v = QVBoxLayout(self)
        top = QHBoxLayout()
        title = _label("직원 정산", bold=True, size=18)
        top.addWidget(title)
        who = " ".join(x for x in dict.fromkeys([me.get("name") or "", me.get("rank") or ""]) if x)
        self.lbl_me = _label(who + (" · 관리자 권한" if self.is_admin else ""), sub=True)
        top.addWidget(self.lbl_me)
        top.addStretch(1)
        self.nav = _MonthNav(st.this_month())
        self.nav.changed.connect(self._month)
        top.addWidget(self.nav)
        v.addLayout(top)
        self.editor = SettleEditor(session, self.is_admin, customer_source=customer_source, parse_date=parse_date)
        if self.is_admin:
            self.tabs = QTabWidget()
            self.summary = SummaryPage(session)
            self.staff = StaffPage(session)
            box = QWidget()
            bl = QVBoxLayout(box)
            pick = QHBoxLayout()
            pick.addWidget(QLabel("직원"))
            self.cb_emp = QComboBox()
            self.cb_emp.setMinimumWidth(180)
            self.cb_emp.activated.connect(self._pick)
            pick.addWidget(self.cb_emp)
            pick.addStretch(1)
            bl.addLayout(pick)
            bl.addWidget(self.editor, 1)
            self.tabs.addTab(self.summary, "정산 현황")
            self.tabs.addTab(box, "정산서")
            self.tabs.addTab(self.staff, "직원 관리")
            v.addWidget(self.tabs, 1)
            self.summary.open_employee.connect(self.open_employee)
            self.editor.saved.connect(lambda: self.summary.refresh(force=True))   # 조용히 — 보던 자리 그대로
            self.staff.changed.connect(self._staff_changed)
            self.tabs.currentChanged.connect(self._tab)
            self._staff_list: list = []
            self.summary.load(self.nav.month)
            self._load_staff_list()
        else:
            v.addWidget(self.editor, 1)
            self.editor.load(me.get("id"), self.nav.month)
        # 자동 새로고침(v1.79.0) — 창이 보이는 동안만 돈다(showEvent 에서 켜고 hideEvent 에서 끈다)
        self._ticks = 0
        self._mouse = None                           # 마지막으로 본 마우스 자리 · 움직인 때(자리를 비웠나)
        self._moved = time.monotonic()
        self._asked = 0.0                            # 마지막으로 물은 때
        self._poll = QTimer(self)
        self._poll.setInterval(POLL_MS)
        self._poll.timeout.connect(self._tick)

    # 자동 새로고침
    def refresh(self, force: bool = False):
        """지금 보는 화면(현황 · 정산서)을 서버 것으로 조용히 맞춘다. 창을 다시 열 때 · 앞으로 가져올 때 · 탭을 바꿀 때 ·
        떠 있는 동안 저절로. 방금 물었으면(REFRESH_GAP) 또 묻지 않는다."""
        now = time.monotonic()
        if not force and now - self._asked < REFRESH_GAP:
            return
        self._asked = now
        if not self.is_admin:
            self.editor.refresh()
        elif self.tabs.currentIndex() == 0:
            self.summary.refresh()
        elif self.tabs.currentIndex() == 1:
            self.editor.refresh()

    def _tick(self):
        if not self.isVisible() or self.isMinimized():
            return
        now, pos = time.monotonic(), QCursor.pos()
        if pos != self._mouse:
            self._mouse, self._moved = pos, now
        if (now - self._moved) * 1000 > IDLE_MS:     # PC 를 안 만진 지 오래 — 쉰다(돌아와 창을 누르면 바로 묻는다)
            return
        self._ticks += 1
        if self.isActiveWindow() or self._ticks % POLL_BACK == 0:
            self.refresh()

    def showEvent(self, ev):                    # noqa: N802
        super().showEvent(ev)
        self._moved = time.monotonic()
        self._poll.start()
        self.refresh()                           # 다시 열 때마다 최신으로(처음 열 때는 불러오는 중이라 건너뛴다)

    def hideEvent(self, ev):                    # noqa: N802
        super().hideEvent(ev)
        self._poll.stop()

    def changeEvent(self, ev):                  # noqa: N802
        super().changeEvent(ev)
        if ev.type() == QEvent.ActivationChange and self.isActiveWindow() and self.isVisible():
            self._moved = time.monotonic()
            self.refresh()                       # 창을 앞으로 가져왔다

    # 관리자
    def _load_staff_list(self):
        _bg(self, self.editor._relay, self.s.employees, self._fill_staff, lambda _e: None)

    def _fill_staff(self, rows):
        cur = self.cb_emp.currentData()
        # 직원 + 팀이 있는 관리자(팀장도 정산서가 있다 — v1.71.0) · 1팀(관리자 → 팀원) · 2팀 … 차례
        self._staff_list = st.sort_team([e for e in rows or [] if e.get("role") == "staff" or st.team_of(e)])
        self.cb_emp.clear()
        for e in self._staff_list:
            tag = f"[{st.team_label(st.team_of(e))}] " if st.team_of(e) else ""
            self.cb_emp.addItem(tag + person_text(e) + ("" if e.get("active") else " (사용 안 함)"), e.get("id"))
        if cur:
            i = self.cb_emp.findData(cur)
            if i >= 0:
                self.cb_emp.setCurrentIndex(i)

    def _staff_changed(self):
        self._load_staff_list()
        self.summary.reload()

    def _tab(self, i):
        if self.is_admin and i == 2 and not self.staff.rows:
            self.staff.reload()
        if self.is_admin and i == 1 and self.editor.employee_id is None and self._staff_list:
            self.open_employee(self._staff_list[0].get("id"))
        elif self.is_admin and i in (0, 1):
            self.refresh(force=True)             # 탭을 바꿀 때마다 최신으로(조용히)

    def _pick(self, _i):
        eid = self.cb_emp.currentData()
        if eid and eid != self.editor.employee_id:
            if not self.editor.ask_leave():
                i = self.cb_emp.findData(self.editor.employee_id)
                self.cb_emp.setCurrentIndex(max(i, 0))
                return
            self.editor.load(eid, self.nav.month)

    def open_employee(self, eid):
        if not self.editor.ask_leave():
            i = self.cb_emp.findData(self.editor.employee_id)
            self.cb_emp.setCurrentIndex(max(i, 0))
            self.tabs.setCurrentIndex(1)                 # 저장하지 못한 정산서를 보인다
            return
        i = self.cb_emp.findData(eid)
        if i >= 0:
            self.cb_emp.setCurrentIndex(i)
        self.tabs.setCurrentIndex(1)
        self.editor.load(eid, self.nav.month)

    def _month(self, m: str):
        if not self.editor.ask_leave():
            return
        self.nav.set_month(m)
        if self.is_admin:
            self.summary.load(m)
            if self.editor.employee_id:
                self.editor.load(self.editor.employee_id, m)
        else:
            self.editor.load(self.editor.employee_id, m)

    def closeEvent(self, ev):                   # noqa: N802
        # X 를 눌러도 고친 것은 저장하고 닫는다(v1.70.0 지점장 요청)
        if not self.editor.flush_sync():
            ev.ignore()
            return
        super().closeEvent(ev)


class GrantDialog(QDialog):
    """지점장 — 회원 목록의 구글 계정에 정산 권한을 준다(이 계정 = 어느 직원 · 이름 · 직급 · 권한)."""

    def __init__(self, session: st.Session, email: str, parent=None):
        super().__init__(parent)
        self.s = session
        self.email = (email or "").strip().lower()
        self.rows: list = []
        self.result_text = ""
        self._relay = _Relay(self)
        self.setWindowTitle("직원 정산 권한")
        self.resize(460, 300)
        v = QVBoxLayout(self)
        v.addWidget(_label(self.email, bold=True, size=14))
        self.lbl_now = _label("불러오는 중…", sub=True)
        self.lbl_now.setWordWrap(True)
        v.addWidget(self.lbl_now)
        g = QGridLayout()
        g.addWidget(QLabel("직원"), 0, 0)
        self.cb_emp = QComboBox()
        self.cb_emp.currentIndexChanged.connect(self._picked)
        g.addWidget(self.cb_emp, 0, 1)
        g.addWidget(QLabel("이름"), 1, 0)
        self.ed_name = QLineEdit()
        g.addWidget(self.ed_name, 1, 1)
        g.addWidget(QLabel("직급"), 2, 0)
        self.cb_rank = QComboBox()
        self.cb_rank.addItems(st.RANKS)
        self.cb_rank.setCurrentText("주임")
        g.addWidget(self.cb_rank, 2, 1)
        g.addWidget(QLabel("팀"), 3, 0)
        self.cb_team = team_combo(None)
        g.addWidget(self.cb_team, 3, 1)
        g.addWidget(QLabel("권한"), 4, 0)
        self.cb_role = QComboBox()
        self.cb_role.addItem("팀원 — 내 정산서만", "staff")
        self.cb_role.addItem("관리자 — 모든 직원 정산 · 팀 맨 위", "admin")
        g.addWidget(self.cb_role, 4, 1)
        v.addLayout(g)
        self.lbl_msg = _label("", sub=True)
        self.lbl_msg.setWordWrap(True)
        v.addWidget(self.lbl_msg)
        v.addStretch(1)
        bar = QHBoxLayout()
        self.btn_revoke = QPushButton("권한 해제")
        self.btn_revoke.clicked.connect(self.revoke)
        bar.addWidget(self.btn_revoke)
        bar.addStretch(1)
        self.btn_ok = QPushButton("권한 주기")
        self.btn_ok.setDefault(True)
        self.btn_ok.clicked.connect(self.grant)
        btn_close = QPushButton("닫기")
        btn_close.clicked.connect(self.reject)
        bar.addWidget(self.btn_ok)
        bar.addWidget(btn_close)
        v.addLayout(bar)
        self._enable(False)
        _bg(self, self._relay, self.s.employees, self._loaded, self._failed)

    def _enable(self, on: bool):
        for w in (self.cb_emp, self.ed_name, self.cb_rank, self.cb_team, self.cb_role, self.btn_ok):
            w.setEnabled(on)
        self.btn_revoke.setEnabled(on and self.linked() is not None)

    def linked(self):
        for e in self.rows:
            if (e.get("email") or "").lower() == self.email:
                return e
        return None

    def _failed(self, err):
        self.lbl_now.setText(str(err))

    def _loaded(self, rows):
        self.rows = st.sort_team(list(rows or []))
        cur = self.linked()
        self.cb_emp.blockSignals(True)
        self.cb_emp.clear()
        self.cb_emp.addItem("＋ 새 직원으로 추가", "")
        for e in self.rows:
            tag = "이 계정" if e is cur else (e.get("email") and "다른 계정 연결됨") or "연결 안 됨"
            off = "" if e.get("active") else " · 사용 안 함"
            team = f"[{st.team_label(st.team_of(e))}] " if st.team_of(e) else ""
            self.cb_emp.addItem(f"{team}{person_text(e)} ({tag}{off})", e.get("id"))
        self.cb_emp.blockSignals(False)
        if cur:
            self.lbl_now.setText(f"지금: {cur.get('name', '')} {cur.get('rank', '')} · "
                                 f"{st.team_label(st.team_of(cur))} {'관리자' if cur.get('role') == 'admin' else '팀원'}"
                                 + ("" if cur.get("active") else " · 사용 안 함(직원 관리에서 켜야 메뉴가 생깁니다)"))
            self.cb_emp.setCurrentIndex(self.cb_emp.findData(cur.get("id")))
        else:
            self.lbl_now.setText("지금: 정산 권한 없음 — 기존 직원을 고르거나 새 직원으로 추가하세요.")
            self.cb_emp.setCurrentIndex(0)
        self._picked(self.cb_emp.currentIndex())
        self._enable(True)

    def _picked(self, _i):
        eid = self.cb_emp.currentData()
        e = next((x for x in self.rows if x.get("id") == eid), None)
        if e:
            self.ed_name.setText(e.get("name") or "")
            if (e.get("rank") or "") not in st.RANKS:
                self.cb_rank.addItem(e.get("rank"))
            self.cb_rank.setCurrentText(e.get("rank") or "주임")
            self.cb_role.setCurrentIndex(1 if e.get("role") == "admin" else 0)
            self.cb_team.setCurrentIndex(max(self.cb_team.findData(st.team_of(e)), 0) if st.team_of(e) else 0)
        else:
            self.ed_name.setText("")
            self.cb_rank.setCurrentText("주임")
            self.cb_role.setCurrentIndex(0)
            self.cb_team.setCurrentIndex(0)

    def grant(self):
        name = self.ed_name.text().strip()
        if not name:
            self.lbl_msg.setText("이름을 입력해 주세요.")
            return
        eid = self.cb_emp.currentData() or ""
        e = next((x for x in self.rows if x.get("id") == eid), None)
        other = (e.get("email") or "").lower() if e else ""
        if other and other != self.email and QMessageBox.question(
                self, "직원 정산 권한", f"{e.get('name')} 님은 지금 {other} 계정에 이어져 있습니다.\n"
                f"{self.email} 로 바꿀까요? (예전 계정은 정산 메뉴가 사라집니다)") != QMessageBox.Yes:
            return
        old = self.linked()
        team = self.cb_team.currentData()
        data = {"id": eid, "name": name, "rank": self.cb_rank.currentText(), "role": self.cb_role.currentData(),
                "team": "" if team is None else int(team), "email": self.email, "active": True}
        self._enable(False)
        self.lbl_msg.setText("저장 중…")

        def work():
            if old and old.get("id") != eid:
                self.s.save_employee({"id": old.get("id"), "email": ""})    # 이 계정이 다른 직원에 이어져 있었다
            return self.s.save_employee(data)

        def ok(saved):
            t = st.team_of(saved)
            self.result_text = (f"{st.team_label(t)} " if t else "") + person_text(saved)
            self.accept()

        def bad(err):
            self._enable(True)
            self.lbl_msg.setText(str(err))
        _bg(self, self._relay, work, ok, bad)

    def revoke(self):
        cur = self.linked()
        if not cur:
            return
        if QMessageBox.question(self, "권한 해제", f"{self.email} 의 정산 권한을 해제할까요?\n"
                                f"({cur.get('name', '')} 님의 지난 정산 기록은 그대로 남습니다)") != QMessageBox.Yes:
            return
        self._enable(False)

        def ok(_r):
            self.result_text = ""
            self.accept()

        def bad(err):
            self._enable(True)
            self.lbl_msg.setText(str(err))
        _bg(self, self._relay, lambda: self.s.save_employee({"id": cur.get("id"), "email": ""}), ok, bad)


class SettleMenu(QObject):
    """[직원 정산] 단추를 권한 있는 계정에만 보이고, 누르면 창을 연다 — 두 앱이 같이 쓴다.

    계정이 확인되면 account(이메일) → 서버에 묻는다(뒤에서). 권한 있음 → 단추를 보인다 · 없음 → 숨기고 창을 닫는다 ·
    서버에 못 닿음 → 지금 모습 그대로(다음 30분에 다시). 로그아웃 · 다른 계정이면 account("")/새 이메일."""
    _checked = Signal(str, object)              # (이메일, True/False/None)
    remind = Signal(str, str)                   # (제목, 글) 월말 — 아직 저장하지 않은 직원(지점장에게만 · 하루 한 번)

    def __init__(self, auth, button, parent=None, customer_source=None, parse_date=None):
        super().__init__(parent)
        self.auth = auth
        self.btn = button
        self.parent_window = parent
        self.customer_source = customer_source      # [정산 불러오기](v1.73.0) — 일정관리기만 넘긴다
        self.parse_date = parse_date
        self.email = ""
        self.session: st.Session | None = None
        self.win: SettleWindow | None = None
        self.btn.hide()
        self.btn.clicked.connect(self.open)
        self._checked.connect(self._on_checked)
        self.timer = QTimer(self)
        self.timer.setInterval(st.CHECK_MS)
        self.timer.timeout.connect(self.check)

    @property
    def allowed(self) -> bool:
        return not self.btn.isHidden()

    def account(self, email: str) -> None:
        email = (email or "").strip().lower()
        if email and email == self.email and self.session is not None:
            return                               # 같은 계정 — 30분마다 timer 가 다시 묻는다
        if email != self.email:
            self._close_window()
            self.btn.hide()
            self.session = None
        self.email = email
        if not email:
            self.timer.stop()
            return
        if self.session is None:
            self.session = st.Session(self.auth)
        self.timer.start()
        self.check()

    def check(self) -> None:
        if not st.ENABLED or not self.email or self.session is None:
            return
        s, e = self.session, self.email

        def work():
            yes = s.check()
            self._checked.emit(e, yes)
            if yes:
                self._late(s, e)
        threading.Thread(target=work, daemon=True).start()

    def _late(self, s, email: str) -> None:
        """월말(말일 이틀 전 ~ 다음 달 3일) — 아직 [저장] 하지 않은 직원을 지점장에게 하루 한 번 알린다(v1.84.0).
        뒤에서 돈다. 서버에 못 닿으면 표시를 남기지 않아 30분 뒤 다시 본다."""
        m = st.late_month()
        if not m or email != members.OWNER or not s.is_admin:
            return
        mark = Path(tempfile.gettempdir()) / "jy_settle_late.txt"       # 두 앱이 같이 떠 있어도 한 번만
        today = datetime.now().strftime("%Y-%m-%d")
        try:
            if mark.exists() and mark.read_text(encoding="utf-8") == today:
                return
            names = st.not_saved(s.admin_month(m))
            mark.write_text(today, encoding="utf-8")
        except Exception:
            return
        if names:
            self.remind.emit("직원 정산", f"{st.month_label(m)} 정산서를 아직 저장하지 않은 직원 {len(names)}명 — "
                             f"{' · '.join(names[:8])}{' 등' if len(names) > 8 else ''}")

    def _on_checked(self, email: str, ok) -> None:
        if email != self.email or ok is None:
            return
        self.btn.setVisible(bool(ok))
        if not ok or (self.win is not None and self.win.is_admin != self.session.is_admin and not self.win.isVisible()):
            self._close_window()                 # 권한이 없어졌다 / 직원 ↔ 관리자가 바뀌었다(다음에 새로 연다)

    def shutdown(self) -> None:
        """프로그램을 끌 때 — 열린 정산서에 고친 것이 남았으면 저장하고 끈다(못 하면 묻지 않고 그냥 · v1.70.0)."""
        w = self.win
        if w is None or not w.editor.dirty:
            return
        try:
            w.editor.flush_sync(ask=False)               # 끄는 중 — 묻지 않는다
        except Exception:
            pass

    def _close_window(self) -> None:
        w, self.win = self.win, None
        if w is not None:
            w.editor.dirty = False               # 권한이 사라졌다 — 묻지 않고 닫는다
            w.close()
            w.deleteLater()

    def open(self) -> None:
        if self.session is None or not self.session.token:
            QMessageBox.information(self.parent_window, "직원 정산", "정산 권한을 확인하는 중입니다. 잠시 뒤 다시 눌러 주세요.")
            self.check()
            return
        if self.win is None:
            self.win = SettleWindow(self.session, self.parent_window, customer_source=self.customer_source,
                                    parse_date=self.parse_date)
        self.win.show()
        self.win.raise_()
        self.win.activateWindow()
