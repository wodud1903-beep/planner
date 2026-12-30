"""숨은 오목(v1.49) 창 — 방 목록 · 초대 · 판.

열기: 오른쪽 위 날짜 글자를 빠르게 세 번 누른다(main_window → omok.TripleClick).
  · [새 방 만들기] → 초대할 가입자 이메일(여러 명은 쉼표) → 초대받은 사람 목록에 바로 뜬다(실시간).
  · 초대받은 사람이 [들어가기] 하면 흑백을 무작위로 정해 시작 — 흑이 먼저, 다섯(이상) 먼저 놓으면 이긴다.
  · 돌을 놓으면 서버가 확인해 두 사람에게 바로 보낸다. 실시간 연결이 끊긴 동안에는 3초마다 판을 다시 받는다.
    연결돼 있어도 상대 차례가 길어지면 STATE_SEC 마다 한 번 다시 받는다(알림 하나가 빠져 서로 기다리지 않게, v1.84).
판 색은 desk_palette(앱 테마와 따로 — 어느 테마에서도 같은 나무 판).
"""

from __future__ import annotations

import html as _html

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup, QComboBox, QDialog, QDialogButtonBox, QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMessageBox, QPushButton, QRadioButton, QSizePolicy, QSlider, QSplitter,
    QStackedWidget, QTextBrowser, QVBoxLayout, QWidget,
)

from . import desk_palette as pal
from . import alkkagi as ak
from . import carom as cm
from . import darts, pairs, reversi, yut
from . import omok, searchcombo, theme
from .alkkagi_board import AlkBoard
from .carom_board import CaromBoard

GAMES = omok.GAMES                                         # 방을 만들 때 고른다
PHYS = ("alkkagi", "carom")                                # 끌어서 치는 게임 — 쏜 사람 PC 가 셈하고 상대는 같은 움직임
SHOT_ACT = {"alkkagi": "alk_shot", "carom": "bil_shot"}
# 판 놀이(v1.85) — 규칙 · 운은 서버가 정하고, 여기서는 누른 것만 보낸다('play'). 모듈마다 head(점수 줄) · TIP(하는 법)
TABLE = {"reversi": (reversi, reversi.ReversiBoard), "darts": (darts, darts.DartBoard),
         "yut": (yut, yut.YutBoard), "pairs": (pairs, pairs.PairBoard)}
GAME_NAME = omok.GAME_NAME


def game_of(room: dict) -> str:
    g = (room or {}).get("game") or "omok"
    return g if g in GAME_NAME else "omok"

STARS = ((3, 3), (3, 11), (11, 3), (11, 11), (7, 7))


class Board(QWidget):
    """15×15 판 — 놓을 수 있을 때만 마우스 자리에 흐린 돌, 마지막 수에 점, 이긴 줄에 테두리."""

    clicked = Signal(int, int)
    blocked = Signal(int, int)               # 쌍삼(3·3) 자리에 두려 했다(v1.58)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setMinimumSize(360, 360)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.moves: list = []
        self.can_play = False
        self.color = "b"
        self.win: list = []
        self.hover = None
        self.pending = None                  # 서버 답을 기다리는 내 수(x, y)
        self.pressing = False                # 왼쪽 단추를 누르고 있다(떼면 놓는다)

    def sizeHint(self):
        return QSize(560, 560)

    def set_state(self, moves, can_play: bool, color: str, win=None):
        self.moves = list(moves or [])
        self.can_play = bool(can_play)
        self.color = color or "b"
        self.win = list(win or [])
        if self.pending and any((m["x"], m["y"]) == self.pending for m in self.moves):
            self.pending = None
        self.update()

    # ---- 자리 셈
    def _geom(self):
        side = min(self.width(), self.height())
        cell = side / (omok.SIZE + 1)
        ox = (self.width() - cell * (omok.SIZE - 1)) / 2
        oy = (self.height() - cell * (omok.SIZE - 1)) / 2
        return cell, ox, oy

    def cell_at(self, px: float, py: float):
        cell, ox, oy = self._geom()
        x = round((px - ox) / cell)
        y = round((py - oy) / cell)
        if 0 <= x < omok.SIZE and 0 <= y < omok.SIZE:
            return x, y
        return None

    def center(self, x: int, y: int) -> QPointF:
        cell, ox, oy = self._geom()
        return QPointF(ox + x * cell, oy + y * cell)

    # ---- 마우스
    def mouseMoveEvent(self, ev):
        c = self.cell_at(ev.position().x(), ev.position().y())
        if c != self.hover:
            self.hover = c
            self.update()

    def leaveEvent(self, ev):
        self.hover = None
        self.update()

    def mousePressEvent(self, ev):
        """누를 때는 놓지 않는다(v1.54) — 누른 채 옮겨 자리를 고르고, 뗄 때 그 자리에 놓는다."""
        if ev.button() == Qt.LeftButton and self.can_play and not self.pending:
            self.pressing = True
            self.hover = self.cell_at(ev.position().x(), ev.position().y())
            self.update()

    def mouseReleaseEvent(self, ev):
        if ev.button() != Qt.LeftButton or not self.pressing:
            return
        self.pressing = False
        if not self.can_play or self.pending:
            self.update()
            return
        c = self.cell_at(ev.position().x(), ev.position().y())
        if c is None or c in omok.grid(self.moves):
            self.update()                    # 판 밖이나 돌 위에서 떼면 두지 않는다
            return
        if omok.forbidden_33(self.moves, c[0], c[1], self.color):
            self.update()
            self.blocked.emit(*c)            # 쌍삼 — 두지 않고 알린다(서버도 막는다)
            return
        self.pending = c
        self.update()
        self.clicked.emit(*c)

    # ---- 그리기
    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        cell, ox, oy = self._geom()
        side = cell * (omok.SIZE + 1)
        bx = (self.width() - side) / 2
        by = (self.height() - side) / 2
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(pal.OMOK_BOARD))
        p.drawRoundedRect(QRectF(bx, by, side, side), 8, 8)
        p.setPen(QPen(QColor(pal.OMOK_LINE), 1.2))
        last = ox + cell * (omok.SIZE - 1)
        for i in range(omok.SIZE):
            p.drawLine(QPointF(ox + i * cell, oy), QPointF(ox + i * cell, oy + cell * (omok.SIZE - 1)))
            p.drawLine(QPointF(ox, oy + i * cell), QPointF(last, oy + i * cell))
        p.setBrush(QColor(pal.OMOK_LINE))
        p.setPen(Qt.NoPen)
        for x, y in STARS:
            p.drawEllipse(self.center(x, y), cell * 0.11, cell * 0.11)
        r = cell * 0.44
        g = omok.grid(self.moves)
        for (x, y), c in g.items():
            self._stone(p, self.center(x, y), r, c)
        if self.pending and self.pending not in g:
            self._stone(p, self.center(*self.pending), r, self.color)
        if self.moves:
            m = self.moves[-1]
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(pal.OMOK_LAST))
            p.drawEllipse(self.center(int(m["x"]), int(m["y"])), r * 0.28, r * 0.28)
        if self.win:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(pal.OMOK_WIN), max(2.0, cell * 0.08)))
            for x, y in self.win:
                p.drawEllipse(self.center(x, y), r * 1.05, r * 1.05)
        if (self.can_play and not self.pending and self.hover and self.hover not in g
                and omok.forbidden_33(self.moves, self.hover[0], self.hover[1], self.color)):
            ctr = self.center(*self.hover)                        # 쌍삼 자리 — 빨간 ✕(v1.58)
            d = r * 0.6
            p.setPen(QPen(QColor(pal.OMOK_LAST), max(2.5, r * 0.22), Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(ctr.x() - d, ctr.y() - d), QPointF(ctr.x() + d, ctr.y() + d))
            p.drawLine(QPointF(ctr.x() - d, ctr.y() + d), QPointF(ctr.x() + d, ctr.y() - d))
        elif self.can_play and not self.pending and self.hover and self.hover not in g:
            p.setOpacity(0.75 if self.pressing else 0.45)          # 누르고 있으면 더 진하게 — 떼면 여기
            self._stone(p, self.center(*self.hover), r, self.color)
            p.setOpacity(1.0)
        p.end()

    @staticmethod
    def _stone(p, c, r, color):
        if color == "b":
            p.setPen(QPen(QColor(pal.OMOK_BLACK_EDGE), 1))
            p.setBrush(QColor(pal.OMOK_BLACK))
        else:
            p.setPen(QPen(QColor(pal.OMOK_WHITE_EDGE), 1))
            p.setBrush(QColor(pal.OMOK_WHITE))
        p.drawEllipse(c, r, r)


class InviteDialog(QDialog):
    """초대할 회원 고르기 — 일정관리기 회원 전체 드롭다운(v1.50). 최근 상대가 위에, 글자를 치면 걸러진다."""

    LOADING = "회원 목록을 불러오는 중…"

    def __init__(self, hub, title="오목 — 새 방 만들기", parent=None, with_game: bool = False):
        super().__init__(parent)
        self.hub = hub
        self.setWindowTitle(title)
        v = QVBoxLayout(self)
        self.game = "omok"
        self.rb_game = {}
        if with_game:                                   # 새 방 — 어떤 게임(v1.58)
            grow = QGridLayout()                        # 넷씩 두 줄(v1.85)
            grow.setHorizontalSpacing(14)
            grow.addWidget(QLabel("게임"), 0, 0)
            self.game_group = QButtonGroup(self)
            for k, (key, name) in enumerate(GAMES):
                rb = QRadioButton(name)
                self.game_group.addButton(rb, k)
                self.rb_game[key] = rb
                grow.addWidget(rb, k // 4, 1 + k % 4)
            grow.setColumnStretch(5, 1)
            self.rb_game["omok"].setChecked(True)
            v.addLayout(grow)
        v.addWidget(QLabel("초대할 회원"))
        row = QHBoxLayout()
        self.cmb = QComboBox()
        self.cmb.setMinimumWidth(340)
        searchcombo.install(self.cmb)
        row.addWidget(self.cmb, 1)
        self.btn_reload = QPushButton("새로고침")
        self.btn_reload.setToolTip("회원 목록을 서버에서 다시 받습니다")
        self.btn_reload.clicked.connect(lambda: self._load(force=True))
        row.addWidget(self.btn_reload)
        v.addLayout(row)
        hint = QLabel("일정관리기 · 업무자료검색에 로그인한 적 있는 회원이 보입니다(닉네임을 정한 사람은 닉네임으로). "
                      "고른 사람 화면 맨 위에 참여 여부를 묻는 창이 뜹니다.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        v.addWidget(hint)
        self.lbl_err = QLabel("")
        self.lbl_err.setWordWrap(True)
        v.addWidget(self.lbl_err)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.btn_ok = bb.button(QDialogButtonBox.Ok)
        self.btn_ok.setText("초대")
        bb.button(QDialogButtonBox.Cancel).setText("취소")
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self.emails: list = []
        hub.members_ready.connect(self._on_members)
        hub.nicks_changed.connect(self._fill)              # 닉네임을 알게 되면 이름을 바꿔 보인다(v1.63)
        self._fill()
        if not hub.members:
            self._load()
        else:
            hub.load_nicks()                                 # 그사이 닉네임을 정한 사람이 있을 수 있다

    def _load(self, force: bool = False):
        self.lbl_err.setText("")
        self.cmb.clear()
        self.cmb.addItem(self.LOADING, "")
        self.cmb.setEnabled(False)
        self.btn_ok.setEnabled(False)
        self.hub.load_members(force=force)

    def _on_members(self, err: str):
        if err:
            self.lbl_err.setText("⚠ " + err)
        self._fill()

    def _fill(self):
        keep = self.cmb.currentData()
        people = self.hub.candidates()
        self.cmb.blockSignals(True)
        self.cmb.clear()
        for e in people:
            self.cmb.addItem(omok.name(e), e)               # 닉네임(없으면 이메일) — 고르면 이메일로 초대
        if not people:
            self.cmb.addItem(self.LOADING if self.hub._members_busy else "초대할 수 있는 회원이 없습니다", "")
        i = self.cmb.findData(keep) if keep else -1
        self.cmb.setCurrentIndex(i if i >= 0 else 0)
        self.cmb.blockSignals(False)
        self.cmb.setEnabled(bool(people))
        self.btn_ok.setEnabled(bool(people))

    def _ok(self):
        e = str(self.cmb.currentData() or "")
        if not omok.looks_email(e):
            self.lbl_err.setText("초대할 회원을 골라 주세요.")
            return
        self.emails = [e]
        for key, rb in self.rb_game.items():
            if rb.isChecked():
                self.game = key
        self.accept()


class WinOverlay(QWidget):
    """승리 화면(v1.53) — 오목 창 전체를 덮는다. "'이메일' 님이 이겼습니다!" 큰 글씨 + 사진 + 꽃가루.

    판이 '두는 중 → 끝(이긴 사람 있음)' 으로 바뀌는 순간 두 사람 화면 모두에 뜬다(기권도). 누르거나
    SHOW_MS 가 지나면 닫힌다. 사진은 서버가 로그인한 사람에게만 주는 것(omok.trophy) — 없으면 글씨만.
    """

    SHOW_MS = 7000
    TICK_MS = 33
    PIECES = 90

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setCursor(Qt.PointingHandCursor)
        self.winner = ""
        self.pix = None
        self._t = 0.0
        self._pieces: list = []
        self._tick = QTimer(self)
        self._tick.timeout.connect(self._step)
        self._life = QTimer(self)
        self._life.setSingleShot(True)
        self._life.timeout.connect(self.dismiss)
        self.hide()

    def play(self, winner: str, photo: bytes = b""):
        import random as _r
        self.winner = winner or ""
        self.pix = None
        if photo:
            px = QPixmap()
            if px.loadFromData(photo):
                self.pix = px
        self.setGeometry(self.parentWidget().rect())
        self._t = 0.0
        w, h = max(1, self.width()), max(1, self.height())
        self._pieces = [{"x": _r.uniform(0, w), "y": _r.uniform(-h, 0), "vy": _r.uniform(2.5, 6.5),
                         "vx": _r.uniform(-1.2, 1.2), "s": _r.uniform(5, 11), "a": _r.uniform(0, 360),
                         "va": _r.uniform(-9, 9), "c": QColor(_r.choice(pal.OMOK_FX_CONFETTI))}
                        for _ in range(self.PIECES)]
        self.show()
        self.raise_()
        self._tick.start(self.TICK_MS)
        self._life.start(self.SHOW_MS)

    def set_photo(self, photo: bytes):
        """사진이 늦게 도착했으면(처음 한 번) 떠 있는 동안 끼워 넣는다."""
        if self.isVisible() and photo and self.pix is None:
            px = QPixmap()
            if px.loadFromData(photo):
                self.pix = px
                self.update()

    def dismiss(self):
        self._tick.stop()
        self._life.stop()
        self.hide()

    def mousePressEvent(self, ev):
        self.dismiss()

    def _step(self):
        self._t += self.TICK_MS / 1000.0
        h = self.height()
        for p in self._pieces:
            p["x"] += p["vx"]
            p["y"] += p["vy"]
            p["a"] += p["va"]
            if p["y"] > h + 20:
                p["y"] = -20
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        k = min(1.0, self._t / 0.35)                         # 0.35초 동안 커지며 나타난다
        shade = QColor(pal.OMOK_FX_SHADE)
        shade.setAlpha(int(215 * k))
        p.fillRect(self.rect(), shade)
        W, H = self.width(), self.height()
        # 큰 글씨 — 'kim@example.com 님이' / '이겼습니다!'
        pop = 0.6 + 0.4 * (1 - (1 - k) ** 3) + 0.04 * (1 - min(1.0, abs(self._t - 0.45) / 0.15)) * (self._t < 0.6)
        f1 = QFont(self.font())
        f1.setBold(True)
        f1.setPixelSize(max(16, int(min(W, H) * 0.045 * pop)))
        f2 = QFont(f1)
        f2.setPixelSize(max(28, int(min(W, H) * 0.095 * pop)))
        top = int(H * 0.07)
        p.setPen(QColor(pal.OMOK_FX_TEXT))
        p.setFont(f1)
        r1 = QRectF(0, top, W, f1.pixelSize() * 1.6)
        p.drawText(r1, Qt.AlignHCenter | Qt.AlignVCenter, f"{self.winner} 님이")
        p.setPen(QColor(pal.OMOK_FX_GOLD))
        p.setFont(f2)
        r2 = QRectF(0, r1.bottom(), W, f2.pixelSize() * 1.35)
        p.drawText(r2, Qt.AlignHCenter | Qt.AlignVCenter, "이겼습니다!")
        # 사진 — 남은 높이에 맞춰, 금색 테두리
        if self.pix is not None and not self.pix.isNull():
            avail_h = H - r2.bottom() - H * 0.12
            avail_w = W * 0.6
            ph = max(40.0, avail_h) * pop
            pw = ph * self.pix.width() / max(1, self.pix.height())
            if pw > avail_w:
                pw = avail_w
                ph = pw * self.pix.height() / max(1, self.pix.width())
            box = QRectF((W - pw) / 2, r2.bottom() + H * 0.03, pw, ph)
            p.setPen(QPen(QColor(pal.OMOK_FX_GOLD), 5))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(box.adjusted(-4, -4, 4, 4), 10, 10)
            p.drawPixmap(box.toRect(), self.pix)
        # 꽃가루
        p.setPen(Qt.NoPen)
        for c in self._pieces:
            p.save()
            p.translate(c["x"], c["y"])
            p.rotate(c["a"])
            p.setBrush(c["c"])
            p.drawRect(QRectF(-c["s"] / 2, -c["s"] / 4, c["s"], c["s"] / 2))
            p.restore()
        # 안내
        hint = QFont(self.font())
        hint.setPixelSize(13)
        p.setFont(hint)
        p.setPen(QColor(pal.OMOK_FX_TEXT))
        p.drawText(QRectF(0, H - 34, W, 24), Qt.AlignHCenter | Qt.AlignVCenter, "아무 곳이나 누르면 닫힙니다")
        p.end()


class InvitePopup(QWidget):
    """초대 알림(v1.50) — 화면 맨 위 가운데, 다른 프로그램보다 위에. 앱 창이 숨어 있어도(트레이) 뜬다.

    answered(방 id, "accept" | "decline" | "later"). 포커스를 빼앗지 않는다(치던 글이 끊기지 않게).
    """

    answered = Signal(str, str)
    W = 400
    GAP = 10
    TOP = 18

    def __init__(self, room: dict, slot: int = 0):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setObjectName("omokpopwin")
        self.room_id = room.get("id") or ""
        self.host = room.get("host") or ""
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        box = QFrame()
        box.setObjectName("omokpop")
        box.setStyleSheet(
            f"QFrame#omokpop {{ background: {theme.c('panel_bg')}; border: 2px solid {theme.c('accent')};"
            f" border-radius: 12px; }}"
            f" QFrame#omokpop QLabel {{ background: transparent; border: none; color: {theme.c('text')}; }}")
        outer.addWidget(box)
        v = QVBoxLayout(box)
        v.setContentsMargins(18, 14, 18, 14)
        v.setSpacing(8)
        t = QLabel(f"● ○  {GAME_NAME[game_of(room)]} 초대")
        f = QFont(t.font())
        f.setBold(True)
        f.setPointSize(f.pointSize() + 2)
        t.setFont(f)
        v.addWidget(t)
        self.lbl = QLabel(f"<b>{_html.escape(omok.name(self.host))}</b> 님이 {GAME_NAME[game_of(room)]} 한 판 하자고 합니다."
                          "<br>참여하시겠어요?")
        self.lbl.setWordWrap(True)
        v.addWidget(self.lbl)
        row = QHBoxLayout()
        row.addStretch(1)
        self.btn_later = QPushButton("나중에")
        self.btn_decline = QPushButton("거절")
        self.btn_accept = QPushButton("참여")
        self.btn_accept.setObjectName("dashprimary")
        for b, ans in ((self.btn_later, "later"), (self.btn_decline, "decline"), (self.btn_accept, "accept")):
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, a=ans: self._answer(a))
            row.addWidget(b)
        v.addLayout(row)
        self.setFixedWidth(self.W)
        self.adjustSize()
        self.place(slot)

    def place(self, slot: int):
        from PySide6.QtGui import QGuiApplication
        scr = QGuiApplication.primaryScreen()
        g = scr.availableGeometry() if scr is not None else None
        if g is None:
            return
        h = self.sizeHint().height()
        self.move(g.x() + (g.width() - self.W) // 2, g.y() + self.TOP + slot * (h + self.GAP))

    def _answer(self, ans: str):
        self.answered.emit(self.room_id, ans)
        self.close()


class OmokWindow(QWidget):
    POLL_MS = 3000          # 실시간이 끊긴 동안 판 다시 받기
    HERE_MS = 10000         # '보고 있음' 신호
    STATE_SEC = 25          # 상대 차례 · 상대를 기다리는 동안 — 이만큼 소식이 없으면 판을 다시 받는다(v1.84)

    def __init__(self, hub: omok.Hub, parent=None, ask_invite=None):
        super().__init__(parent)
        self.hub = hub
        self.setWindowFlag(Qt.Window, True)
        self.setWindowTitle("미니게임")
        self.setObjectName("omokwin")
        self.resize(900, 640)
        self.current = ""
        self._ask_invite = ask_invite          # 검사용 — 초대 창 대신
        self._ask_nick = None                  # 검사용 — 닉네임 묻는 창 대신(v1.63)
        self._unread: dict = {}                # 방 id → 안 읽은 채팅 수(v1.64)
        self._chat_asked: set = set()          # 채팅을 받아 본 방
        self._build()
        hub.rooms_changed.connect(self._fill_list)
        hub.nicks_changed.connect(self._fill_list)
        hub.chat_changed.connect(lambda rid: rid == self.current and self._paint_chat())
        hub.chat_in.connect(self._on_chat_in)
        hub.room_changed.connect(self._on_room)
        hub.failed.connect(self._on_failed)
        hub.ready.connect(self._on_ready)
        hub.created.connect(self._on_created)
        hub.presence.connect(lambda rid: rid == self.current and self._paint_online())
        hub.link_state.connect(lambda up: self._paint_conn())
        self._poll = QTimer(self)
        self._poll.timeout.connect(self._poll_tick)
        self._here = QTimer(self)
        self._here.timeout.connect(self._here_tick)
        # 승리 화면(v1.53) — 판이 끝나는 순간 두 사람 모두에게
        self._status_seen = {rid: r.get("status") for rid, r in hub.rooms.items()}
        # 알까기 · 당구 — 방마다 본 데까지(omok.stamp = 몇 판째 · 몇 번째 수). 새로 친 것만 움직여 보여 준다
        self._alk_seq: dict = {}
        self._pending_win = None
        self._alk_local: dict = {}               # 내가 친 결과(서버가 돌려줄 때까지 판에 그대로) — 방마다 (stamp, 끝 자리)
        self._want_refresh = False               # [새로고침] 을 눌러 묻는 중 — 실패하면 그때만 알린다
        self._board_room = ""                    # 지금 판에 그려진 방 — 바뀌면 앞 방의 움직임 · 겨누던 것을 멈춘다
        self._fresh: dict = {}                   # 방마다 마지막으로 소식을 받은(물어본) 때
        self._picked_game = "omok"
        self.fx = WinOverlay(self)
        hub.trophy_ready.connect(lambda: self.fx.set_photo(omok.cached_trophy()))
        self._fill_list()
        self._show_room()

    # ---- 화면
    def _build(self):
        root = QHBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        split = QSplitter(Qt.Horizontal)
        root.addWidget(split)

        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 8, 0)
        top = QHBoxLayout()
        t = QLabel("내 게임 방")
        f = QFont(t.font())
        f.setBold(True)
        f.setPointSize(f.pointSize() + 2)
        t.setFont(f)
        top.addWidget(t)
        top.addStretch(1)
        self.btn_nick = QPushButton("닉네임 설정")             # v1.63 — 게임에서 이메일 대신 보일 이름
        self.btn_nick.setToolTip("게임에서 이메일 대신 보일 이름을 정합니다(12자까지)")
        self.btn_nick.clicked.connect(self.on_nick)
        top.addWidget(self.btn_nick)
        self.btn_refresh = QPushButton("새로고침")
        self.btn_refresh.clicked.connect(self.on_refresh)
        top.addWidget(self.btn_refresh)
        lv.addLayout(top)
        self.btn_new = QPushButton("＋ 새 방 만들기")
        self.btn_new.setObjectName("dashprimary")
        self.btn_new.clicked.connect(self.on_new)
        lv.addWidget(self.btn_new)
        self.list = QListWidget()
        self.list.currentItemChanged.connect(lambda cur, _old: self._pick(cur))
        lv.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.btn_accept = QPushButton("들어가기")
        self.btn_decline = QPushButton("거절")
        self.btn_invite = QPushButton("초대 더 하기")
        self.btn_leave = QPushButton("방 나가기")
        self.btn_accept.clicked.connect(lambda: self._room_act("accept"))
        self.btn_decline.clicked.connect(self.on_decline)
        self.btn_invite.clicked.connect(self.on_invite)
        self.btn_leave.clicked.connect(self.on_leave)
        for b in (self.btn_accept, self.btn_decline, self.btn_invite, self.btn_leave):
            row.addWidget(b)
        lv.addLayout(row)
        self.lbl_me = QLabel("")
        self.lbl_me.setObjectName("hint")
        self.lbl_me.setWordWrap(True)
        lv.addWidget(self.lbl_me)
        # 투명도(v1.51) — 이 오목 창만 옅게(앱 창 · 초대 알림 창은 그대로). 이 PC 에 기억한다.
        orow = QHBoxLayout()
        orow.addWidget(QLabel("투명도"))
        self.sld_opacity = QSlider(Qt.Horizontal)
        self.sld_opacity.setRange(omok.OPACITY_MIN, 100)
        self.sld_opacity.setSingleStep(5)
        self.sld_opacity.setPageStep(10)
        self.sld_opacity.setToolTip("오목 창만 투명하게 합니다 — 오른쪽 끝이 불투명")
        orow.addWidget(self.sld_opacity, 1)
        self.lbl_opacity = QLabel("")
        self.lbl_opacity.setMinimumWidth(40)
        orow.addWidget(self.lbl_opacity)
        lv.addLayout(orow)
        self.sld_opacity.valueChanged.connect(self._on_opacity)
        self.sld_opacity.sliderReleased.connect(self._save_opacity)
        self.sld_opacity.setValue(omok.clamp_opacity(self.hub.prefs.get("opacity", 100)))
        self._on_opacity(self.sld_opacity.value())
        split.addWidget(left)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(8, 0, 0, 0)
        self.lbl_status = QLabel("")
        f2 = QFont(self.lbl_status.font())
        f2.setBold(True)
        f2.setPointSize(f2.pointSize() + 3)
        self.lbl_status.setFont(f2)
        srow = QHBoxLayout()
        srow.addWidget(self.lbl_status)
        self.lbl_say = QLabel("")                               # 판 놀이 — 방금 한 일(v1.85)
        self.lbl_say.setMinimumWidth(1)
        srow.addWidget(self.lbl_say)
        srow.addStretch(1)
        # 전적(v1.54) — 지금 상대와 나 사이 모든 판. 기권 단추 옆(v1.85 — 이름 · 점수 줄과 겹쳐 창이 넓어지지 않게)
        self.lbl_record = QLabel("")
        self.lbl_record.setObjectName("omokrecord")
        f3 = QFont(self.lbl_record.font())
        f3.setBold(True)
        f3.setPointSize(f3.pointSize() + 1)
        self.lbl_record.setFont(f3)
        srow.addWidget(self.lbl_record)
        srow.addSpacing(8)
        # 기권(v1.54) — 판 위쪽 오른쪽, 눈에 띄게(전에는 판 아래 작은 단추라 잘 안 보였다)
        self.btn_resign = QPushButton("🏳 기권")
        self.btn_resign.setObjectName("omokresign")
        self.btn_resign.setCursor(Qt.PointingHandCursor)
        self.btn_resign.setToolTip("이 판을 지는 것으로 끝냅니다(전적에 1패)")
        self.btn_resign.clicked.connect(self.on_resign)
        srow.addWidget(self.btn_resign)
        rv.addLayout(srow)
        prow = QHBoxLayout()
        self.lbl_players = QLabel("")
        self.lbl_players.setTextFormat(Qt.RichText)            # 닉네임 아래 작은 이메일(v1.64)
        prow.addWidget(self.lbl_players)
        prow.addStretch(1)
        rv.addLayout(prow)
        self._paint_resign_style()
        self.board = Board()
        self.board.clicked.connect(self.on_move)
        self.board.blocked.connect(lambda *_a: self.lbl_err.setText("⚠ " + omok.error_text("double_three")))
        # 알까기 판(v1.58) — 방의 게임에 따라 바꿔 보여 준다
        self.alk = AlkBoard()
        self.alk.shot.connect(self.on_shot)
        self.alk.finished.connect(self._alk_done)
        self.car = CaromBoard()                                    # 당구 4구(v1.61)
        self.car.shot.connect(self.on_shot)
        self.car.finished.connect(self._alk_done)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.board)
        self.stack.addWidget(self.alk)
        self.stack.addWidget(self.car)
        self.table = {}                                            # 판 놀이 넷(v1.85)
        for key, (_mod, cls) in TABLE.items():
            bd = self.table[key] = cls()
            bd.play.connect(self.on_play)
            bd.finished.connect(self._alk_done)
            self.stack.addWidget(bd)
        self.lbl_tip = QLabel("")                                   # 하는 법 한 줄
        self.lbl_tip.setObjectName("hint")
        self.lbl_tip.setWordWrap(True)
        rv.addWidget(self.lbl_tip)
        # 채팅(v1.64) — 판 아래. 판과 채팅 사이 경계를 끌어 크기를 바꾼다.
        chat = QWidget()
        cv = QVBoxLayout(chat)
        cv.setContentsMargins(0, 4, 0, 0)
        cv.setSpacing(4)
        self.lbl_chat = QLabel("💬 채팅")
        self.lbl_chat.setObjectName("hint")
        cv.addWidget(self.lbl_chat)
        self.chat_view = QTextBrowser()
        self.chat_view.setOpenLinks(False)
        self.chat_view.setMinimumHeight(60)
        cv.addWidget(self.chat_view, 1)
        crow = QHBoxLayout()
        self.ed_chat = QLineEdit()
        self.ed_chat.setMaxLength(omok.CHAT_MAX)
        self.ed_chat.setPlaceholderText("상대에게 보낼 말 — Enter 로 보내기")
        self.ed_chat.returnPressed.connect(self.on_chat)
        crow.addWidget(self.ed_chat, 1)
        self.btn_chat = QPushButton("보내기")
        self.btn_chat.clicked.connect(self.on_chat)
        crow.addWidget(self.btn_chat)
        cv.addLayout(crow)
        self.vsplit = QSplitter(Qt.Vertical)
        self.vsplit.addWidget(self.stack)
        self.vsplit.addWidget(chat)
        self.vsplit.setStretchFactor(0, 1)
        self.vsplit.setStretchFactor(1, 0)
        self.vsplit.setSizes([440, 150])
        rv.addWidget(self.vsplit, 1)
        bottom = QHBoxLayout()
        self.lbl_online = QLabel("")
        self.lbl_conn = QLabel("")
        self.lbl_conn.setObjectName("hint")
        bottom.addWidget(self.lbl_online)
        bottom.addWidget(self.lbl_conn)
        bottom.addStretch(1)
        self.btn_rematch = QPushButton("한 판 더")
        self.btn_rematch.clicked.connect(lambda: self._room_act("rematch"))
        bottom.addWidget(self.btn_rematch)
        rv.addLayout(bottom)
        self.lbl_err = QLabel("")
        self.lbl_err.setWordWrap(True)
        rv.addWidget(self.lbl_err)
        split.addWidget(right)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setSizes([290, 610])

    def _paint_resign_style(self):
        red = theme.strong("red")
        self.btn_resign.setStyleSheet(
            f"QPushButton#omokresign {{ color: {red}; background: {theme.strong_bg('red')};"
            f" border: 1px solid {red}; border-radius: 8px; padding: 5px 14px; font-weight: bold; }}"
            f" QPushButton#omokresign:hover {{ background: {theme.row_tint('red')}; }}")
        self.lbl_record.setStyleSheet(f"color: {theme.c('accent')};")

    # ---- 투명도
    def _on_opacity(self, v: int):
        v = omok.clamp_opacity(v)
        self.setWindowOpacity(v / 100.0)
        self.lbl_opacity.setText(f"{v}%")
        if not self.sld_opacity.isSliderDown():
            self._save_opacity()                 # 키보드 · 바 클릭으로 바꿨을 때

    def _save_opacity(self):
        v = omok.clamp_opacity(self.sld_opacity.value())
        if self.hub.prefs.get("opacity") != v:
            self.hub.prefs["opacity"] = v
            omok.save_prefs(self.hub.prefs)

    # ---- 목록
    @staticmethod
    def _who_lines(email: str, extra: str = "") -> str:
        """닉네임(없으면 이메일) — 닉네임이 있으면 그 아래 줄에 이메일(v1.64)."""
        n = omok.name(email)
        return n + extra + (f"\n{email}" if email and n != email else "")

    def _label(self, r: dict) -> str:
        me = self.hub.me
        tag = "" if game_of(r) == "omok" else f"[{GAME_NAME[game_of(r)]}] "
        un = self._unread.get(r.get("id"), 0)
        badge = f"  💬 {un}" if un else ""
        if r.get("status") == "waiting" and me in (r.get("invited") or []):
            return (f"{tag}{self._who_lines(r.get('host') or '')}\n{GAME_NAME[game_of(r)]} 초대가 왔습니다 — [들어가기]")
        if r.get("status") == "waiting":
            inv = r.get("invited") or []
            who = self._who_lines(inv[0], f" 외 {len(inv) - 1}명" if len(inv) > 1 else "") if inv else "초대 전"
        else:
            who = self._who_lines(omok.opponent(r, me))
        rt = omok.record_text(r, me)
        return f"{tag}{who}\n{omok.status_text(r, me)}" + (f"  ·  {rt}" if rt else "") + badge

    def _fill_list(self):
        keep = self.current
        self.list.blockSignals(True)
        self.list.clear()
        pick = None
        for r in self.hub.sorted_rooms():
            it = QListWidgetItem(self._label(r))
            it.setData(Qt.UserRole, r["id"])
            st = omok.status_text(r, self.hub.me)
            if st == "내 차례" or (r.get("status") == "waiting" and self.hub.me in (r.get("invited") or [])):
                f = QFont(it.font())
                f.setBold(True)
                it.setFont(f)
            self.list.addItem(it)
            if r["id"] == keep:
                pick = it
        if pick is None and self.list.count() and not keep:
            pick = self.list.item(0)
        if pick is not None:
            self.list.setCurrentItem(pick)
        self.list.blockSignals(False)
        if pick is not None:
            self.current = pick.data(Qt.UserRole)
        elif keep and keep not in self.hub.rooms:
            self.current = ""
        if self.hub.me:
            self.lbl_me.setText(f"나: {self.hub.nick}\n{self.hub.me}" if self.hub.nick
                                else f"나: {self.hub.me}  (닉네임을 정하면 상대에게 이메일 대신 보입니다)")
            self.lbl_me.setToolTip(self.hub.me)
        else:
            self.lbl_me.setText("서버에 연결하는 중…")
        self._show_room()

    def _pick(self, item):
        rid = item.data(Qt.UserRole) if item is not None else ""
        if rid != self.current:
            self.current = rid
            self.lbl_err.setText("")
            if self._unread.pop(rid, 0) and item is not None:
                r0 = self.hub.rooms.get(rid)
                if r0:
                    item.setText(self._label(r0))
            self._show_room()
            r = self.room()
            if r and self.hub._plays(r):
                self.hub.say_here(r, ask=True)

    def room(self):
        return self.hub.rooms.get(self.current) if self.current else None

    # ---- 판
    def _show_room(self):
        r = self.room()
        me = self.hub.me
        rid0 = r["id"] if r else ""
        if rid0 != self._board_room:
            self._board_room = rid0
            self._pending_win = None
            for bd in (self.alk, self.car, *self.table.values()):
                bd.stop()
        for b in (self.btn_accept, self.btn_decline, self.btn_invite, self.btn_leave,
                  self.btn_resign, self.btn_rematch):
            b.setVisible(False)
        if not r:
            self.lbl_status.setText("방을 고르거나 [새 방 만들기] 를 눌러 주세요" if me else "서버에 연결하는 중…")
            self.lbl_players.setText("")
            self.lbl_record.setText("")
            self.lbl_online.setText("")
            self.stack.setCurrentWidget(self.board)
            self.board.set_state([], False, "b")
            self.lbl_tip.setVisible(False)
            self.lbl_say.setText("")
            self._paint_conn()
            return
        st = r.get("status")
        if st != "done":
            self._pending_win = None                                # 그사이 '한 판 더' — 앞 판의 승리 화면은 띄우지 않는다
        invited_me = st == "waiting" and me in (r.get("invited") or [])
        self.btn_accept.setVisible(invited_me)
        self.btn_decline.setVisible(invited_me)
        self.btn_invite.setVisible(st == "waiting" and me == r.get("host"))
        self.btn_leave.setVisible(self.hub._plays(r))
        self.btn_resign.setVisible(st == "playing" and bool(omok.my_color(r, me)))
        self.btn_rematch.setVisible(st == "done" and bool(r.get("guest")))
        mine = omok.my_color(r, me)
        rnd = int(r.get("round") or 0)
        self.lbl_status.setText(omok.status_text(r, me) + (f"  ·  {rnd}판째" if rnd > 1 else ""))
        game = game_of(r)
        alk = game in PHYS
        tb = self.table.get(game)
        if tb is not None:
            tb.set_room(r, mine, st == "playing" and bool(mine) and r.get("turn") == mine)
        self.lbl_tip.setVisible(tb is not None)
        self.lbl_tip.setText(TABLE[game][0].TIP if tb is not None else "")
        if tb is not None:                                            # 두 줄 자리를 잡아 둔다 — 작은 창에서 판 아래가 잘리지 않게
            self.lbl_tip.ensurePolished()
            fm = self.lbl_tip.fontMetrics()
            self.lbl_tip.setMinimumHeight(2 * max(fm.height(), fm.lineSpacing()) + 6)
        if tb is None:
            self.lbl_say.setText("")
        if tb is not None and tb.animating and self.lbl_players.text():
            pass                                                     # 점수 줄은 움직임이 끝난 뒤에(윷이 떨어지기 전에 결과를 말하지 않는다)
        elif r.get("black"):
            def who(e):
                """닉네임(나) 굵게 + 그 아래 작은 이메일(v1.64)."""
                n = "나" if e == me else omok.name(e)
                sub = theme.c("subtext")
                return (f"<b>{_html.escape(n)}</b><br><span style='color:{sub}; font-size:small'>"
                        f"{_html.escape(e or '')}</span>")
            if game == "carom":
                sc = cm.score_of(r)
                last = ((r.get("state") or {}).get("last") or {}) if isinstance(r.get("state"), dict) else {}
                said = {"score": "득점! +1 · 한 번 더", "foul": "파울(상대 공) −1", "miss": "공타 — 차례 넘김"}
                tail = ""
                if isinstance(last, dict) and last.get("kind") in said:
                    tail = f"    ·  {'나' if last.get('by') == mine else '상대'}: {said[last['kind']]}"
                self.lbl_players.setText(self._players_html(("○ 흰 공", who(r.get("black")), f"{sc['b']}점"),
                                                            ("● 노란 공", who(r.get("white")), f"{sc['w']}점"),
                                                            f"{cm.TARGET}점 먼저" + tail))
            elif tb is not None:
                (m1, s1), (m2, s2), tail = TABLE[game][0].head(r, mine)
                c1, c2 = ("", "") if game == "reversi" else (pal.SIDE_RED, pal.SIDE_BLUE)
                self.lbl_players.setText(self._players_html((m1, who(r.get("black")), s1, c1),
                                                            (m2, who(r.get("white")), s2, c2)))
                self.lbl_say.setText(tail)
            elif alk:
                stn = ak.stones_of(r)
                self.lbl_players.setText(self._players_html(("● 흑", who(r.get("black")), f"{ak.alive(stn, 'b')}알"),
                                                            ("○ 백", who(r.get("white")), f"{ak.alive(stn, 'w')}알")))
            else:
                self.lbl_players.setText(self._players_html(
                    ("● 흑", who(r.get("black")), ""), ("○ 백", who(r.get("white")), ""),
                    f"{len(r.get('moves') or [])}수" if r.get("moves") else ""))
        else:
            self.lbl_players.setText("")
        rt = omok.record_text(r, me)
        self.lbl_record.setText(f"vs {omok.name(omok.opponent(r, me))}  ·  {rt}" if rt else "")
        win = omok.win_line(r.get("moves") or []) if st == "done" and r.get("winner") not in (None, "draw") else []
        can = st == "playing" and bool(mine) and r.get("turn") == mine
        if alk:
            bd = self._pboard(game)
            self.stack.setCurrentWidget(bd)
            now = omok.stamp(r)
            self._alk_seq[r["id"]] = max(now, self._alk_seq.get(r["id"]) or now)      # 보여 준 데까지는 다시 움직이지 않는다
            stones = self._stones(game, r)
            local = self._alk_local.get(r["id"])
            if local and now < local[0]:
                stones, can = local[1], False           # 내가 친 결과 — 서버가 돌려줄 때까지 이것을 보여 준다
            else:
                self._alk_local.pop(r["id"], None)
            bd.set_state(stones, can and not bd.animating, mine or "b")
        elif tb is not None:
            self.stack.setCurrentWidget(tb)
        else:
            self.stack.setCurrentWidget(self.board)
            self.board.set_state(r.get("moves") or [], can, mine or "b", win)
        self._paint_online()
        self._paint_conn()
        self._show_chat(r)

    @staticmethod
    def _players_html(a: tuple, b: tuple, tail: str = "") -> str:
        """두 사람 — (표시, 이름 html, 점수[, 표시 색]) 둘 · 끝에 붙일 말. 한 줄 표, 이름 아래 이메일."""
        def cell(t):
            mark, who_html, score = t[:3]
            paint = f"; color:{t[3]}" if len(t) > 3 and t[3] else ""
            wide = " width='84'" if len(t) > 3 else ""           # 점수 자릿수가 바뀌어도 줄 길이가 그대로 — 판이 밀리지 않게
            sc = f"&nbsp;&nbsp;<b>{_html.escape(score)}</b>" if score else ""
            return (f"<td style='padding-right:18px; vertical-align:top{paint}'>{_html.escape(mark)}&nbsp;</td>"
                    f"<td style='padding-right:22px; vertical-align:top'>{who_html}</td>"
                    f"<td{wide} style='padding-right:26px; vertical-align:top'>{sc}</td>")
        end = f"<td style='vertical-align:top'>·&nbsp;&nbsp;{_html.escape(tail)}</td>" if tail else ""
        return f"<table cellspacing='0' cellpadding='0'><tr>{cell(a)}{cell(b)}{end}</tr></table>"

    # ---- 채팅(v1.64)
    def _show_chat(self, r):
        """1:1 방(상대가 들어온 방)의 두 사람만 — 처음 고르면 채팅을 받아 온다."""
        ok = bool(r) and bool(r.get("guest")) and self.hub._plays(r) and r.get("status") != "closed"
        self.ed_chat.setEnabled(ok)
        self.btn_chat.setEnabled(ok)
        if not r:
            self.lbl_chat.setText("💬 채팅")
        elif not ok:
            self.lbl_chat.setText("💬 채팅 — 상대가 들어오면 이야기할 수 있습니다")
        else:
            self.lbl_chat.setText(f"💬 {omok.name(omok.opponent(r, self.hub.me))} 님과 채팅  ·  방을 나가면 채팅도 지워집니다")
            if r["id"] not in self._chat_asked:
                self._chat_asked.add(r["id"])
                self.hub.load_chat(r["id"])
        self._paint_chat()

    @staticmethod
    def _hhmm(at: str) -> str:
        try:
            from datetime import datetime
            return datetime.fromisoformat(str(at).replace("Z", "+00:00")).astimezone().strftime("%H:%M")
        except Exception:
            return ""

    def _paint_chat(self):
        r = self.room()
        msgs = self.hub.chats.get(r["id"], []) if r else []
        me = self.hub.me
        acc, sub, txt = theme.c("accent"), theme.c("subtext"), theme.c("text")
        rows = []
        for m in msgs:
            mine = m.get("from") == me
            who = "나" if mine else omok.name(m.get("from") or "")
            rows.append(f"<div><span style='color:{sub}'>{self._hhmm(m.get('at'))}</span>&nbsp; "
                        f"<b style='color:{acc if mine else txt}'>{_html.escape(who)}</b>&nbsp; "
                        f"<span style='color:{txt}'>{_html.escape(m.get('text') or '')}</span></div>")
        if not rows and r and r.get("guest") and self.hub._plays(r):
            rows.append(f"<div style='color:{sub}'>아직 나눈 말이 없습니다.</div>")
        html = "".join(rows)
        if html == getattr(self, "_chat_html", None):
            return                               # 그대로면 다시 그리지 않는다(읽던 자리가 튀지 않게)
        self._chat_html = html
        self.chat_view.setHtml(html)
        sb = self.chat_view.verticalScrollBar()
        sb.setValue(sb.maximum())

    def on_chat(self):
        r = self.room()
        text = self.ed_chat.text()
        if not r or not text.strip():
            return
        try:
            self.hub.send_chat(r["id"], text)
        except omok.OmokError as e:
            self.lbl_err.setText("⚠ " + str(e))
            return
        self.lbl_err.setText("")
        self.ed_chat.clear()

    def _on_chat_in(self, rid: str, m):
        """상대가 말했다 — 보고 있는 방이 아니면(또는 창이 뒤에 있으면) 목록에 💬 수."""
        if rid == self.current and self.isVisible() and self.isActiveWindow():
            return
        if rid != self.current:
            self._unread[rid] = self._unread.get(rid, 0) + 1
            for i in range(self.list.count()):
                it = self.list.item(i)
                if it.data(Qt.UserRole) == rid and rid in self.hub.rooms:
                    it.setText(self._label(self.hub.rooms[rid]))

    def _paint_online(self):
        r = self.room()
        if not r or not r.get("guest"):
            self.lbl_online.setText("")
            return
        on = self.hub.online(r["id"])
        col = pal.OMOK_ONLINE if on else pal.OMOK_OFFLINE
        self.lbl_online.setText(f"<span style='color:{col}'>●</span> 상대 " + ("접속 중" if on else "자리 비움"))

    def _paint_conn(self):
        if not self.hub.me:
            self.lbl_conn.setText("")
            return
        self.lbl_conn.setText("  실시간 연결됨" if self.hub.link.connected else "  다시 연결하는 중… (판은 3초마다 새로 받습니다)")

    def _on_room(self, r):
        rid = r.get("id") or ""
        was = self._status_seen.get(rid)
        self._status_seen[rid] = r.get("status")
        self._fresh[rid] = self.hub._clock()
        if game_of(r) in PHYS:
            game = game_of(r)
            bd = self._pboard(game)
            seq, seen = omok.stamp(r), self._alk_seq.get(rid)
            shot = (r.get("state") or {}).get("shot") or {}
            if (rid == self.current and self._board_room == rid and seen is not None and seq > seen
                    and isinstance(shot, dict) and shot.get("from")):
                # 상대가 쳤다 — 같은 셈으로 움직임을 그리고 끝에 서버 자리로 맞춘다
                try:
                    sp = shot.get("spin") if isinstance(shot.get("spin"), list) and len(shot["spin"]) == 2 else (0, 0)
                    frames, _f, _h = self._sim(game, shot["from"], int(shot["id"]), float(shot["vx"]), float(shot["vy"]),
                                               spin=cm.clamp_spin(*sp))
                except Exception:
                    frames = []
                bd.stones = [dict(s) for s in shot["from"]]
                bd.play(frames, self._stones(game, r), shot.get("id"))
            if rid == self.current or seen is not None:
                self._alk_seq[rid] = max(seq, seen or seq)       # 안 보고 있던 방의 수는 돌아왔을 때 끝 자리로만 보인다
        if (rid == self.current and was == "playing" and r.get("status") == "done"
                and r.get("winner") not in (None, "", "draw")):
            if game_of(r) in TABLE:
                self._show_room()                             # 마지막 수의 움직임을 먼저 시작한다
            bd = self.table.get(game_of(r)) or (self._pboard(game_of(r)) if game_of(r) in PHYS else None)
            if bd is not None and bd.animating:
                self._pending_win = r.get("winner")          # 움직임이 끝난 뒤에
            else:
                self.celebrate(r.get("winner"))
        if r.get("id") == self.current:
            if r.get("status") == "closed":
                self.current = ""
                won = was == "playing" and r.get("winner") == self.hub.me and bool(self.hub.me)
                self.lbl_err.setText("상대가 방을 나갔습니다 — 내가 이긴 것으로 적었습니다(전적 1승)." if won else
                                     "방이 닫혔습니다(상대가 나갔거나 다른 사람이 먼저 들어왔습니다).")
            self._show_room()

    def _pboard(self, game: str):
        return self.car if game == "carom" else self.alk

    @staticmethod
    def _stones(game: str, r: dict) -> list:
        return cm.balls_of(r) if game == "carom" else ak.stones_of(r)

    @staticmethod
    def _sim(game: str, stones: list, sid: int, vx: float, vy: float, spin=(0.0, 0.0)):
        """→ (그림들, 끝 자리, 맞힌 공) — 알까기는 맞힌 공을 쓰지 않는다. spin = 당구 당점(v1.62)."""
        if game == "carom":
            return cm.simulate(stones, sid, vx, vy, spin=spin)
        frames, final = ak.simulate(stones, sid, vx, vy)
        return frames, final, []

    def on_shot(self, sid: int, vx: float, vy: float):
        """내가 쳤다(알까기 · 당구) — 바로 셈해 보여 주고, 끝 자리를 서버에 보낸다."""
        r = self.room()
        game = game_of(r) if r else ""
        if not r or game not in PHYS:
            return
        stones = self._stones(game, r)
        spin = cm.clamp_spin(*self.car.spin) if game == "carom" else (0.0, 0.0)
        vx, vy = round(vx, 3), round(vy, 3)               # 보내는 수와 같은 수로 셈한다 — 끝에 공이 튀지 않게(v1.84)
        frames, final, hits = self._sim(game, stones, sid, vx, vy, spin=spin)
        rnd, n = omok.stamp(r)
        self._alk_seq[r["id"]] = (rnd, n + 1)              # 서버가 돌려줄 같은 판 — 다시 그리지 않게
        self._alk_local[r["id"]] = ((rnd, n + 1), final)
        self._pboard(game).play(frames, final, sid)
        # result · hits 는 서버가 보지 않는다(v1.84 — 서버가 같은 셈으로 정한다)
        if game == "carom":
            self._room_act("bil_shot", vx=vx, vy=vy, result=final, hits=hits, spin=list(spin))
        else:
            self._room_act("alk_shot", stone=sid, vx=vx, vy=vy, result=final)

    def on_play(self, what: dict):
        """판 놀이(v1.85) — 내가 한 것을 서버에 보낸다. 결과는 서버가 돌려준 판으로만 그린다."""
        self._room_act("play", **what)

    def _alk_done(self):
        self._show_room()
        w = self._pending_win
        self._pending_win = None
        if w:
            self.celebrate(w)

    def celebrate(self, winner: str):
        """승리 화면을 띄운다(사진이 아직 없으면 받으면서 글씨부터)."""
        self.fx.play(omok.name(winner), self.hub.trophy())

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if self.fx.isVisible():
            self.fx.setGeometry(self.rect())

    def select(self, rid: str):
        """초대 창에서 [참여] 했을 때 — 그 방을 고른다."""
        self.current = rid or ""
        self.lbl_err.setText("")
        self._fill_list()

    def _on_created(self, r):
        self.current = r.get("id") or ""
        self._fill_list()

    def _on_ready(self):
        self.lbl_me.setText(f"나: {self.hub.me}")
        self._want_refresh = False
        if "저절로 다시 연결" in self.lbl_err.text():
            self.lbl_err.setText("")
        self._chat_asked.clear()                 # 다시 연결됐다 — 그사이 온 채팅을 다시 받는다
        self._fill_list()

    def _on_failed(self, tag, err, code):
        rid = self.hub.fail_room or self.current          # 시킨 방 — 답이 오기 전에 다른 방으로 옮겼을 수 있다(v1.84)
        if tag == "act:move" and rid == self.current:
            self.board.pending = None
            self.board.update()
        ask = code in ("conflict", "turn", "taken_cell", "not_playing", "double_three")
        if tag == "act:play" and rid:
            bd = self.table.get(game_of(self.hub.rooms.get(rid) or {}))
            if bd is not None and bd.rid == rid:
                bd.unsend()                                  # 다시 누를 수 있게
            ask = code not in ("no_room", "not_yours")       # 답을 못 받은 것도 — 서버에는 됐을 수 있다
        if tag in ("act:alk_shot", "act:bil_shot") and rid:
            self._alk_seq.pop(rid, None)                   # 서버 판으로 다시 맞춘다 — 그 방에서 다시 칠 수 있게
            self._alk_local.pop(rid, None)
            ask = code not in ("no_room", "not_yours")
            if rid == self.current:
                self._show_room()
        if ask and rid:
            self.hub.act("state", room=rid)
        if code in ("no_room", "not_yours") and rid:
            self.hub.drop(rid)
        if tag == "hello":
            quiet, self._want_refresh = bool(self.hub.me) and not self._want_refresh, False
            if not quiet:
                self.lbl_err.setText("⚠ " + err + " 잠시 뒤 저절로 다시 연결합니다.")
            return
        if tag == "act:state" and not code:
            return                          # 끊긴 동안 다시 받기 실패 — 조용히 다음 번에
        if rid and rid != self.current and tag.startswith("act:"):
            return                          # 지금 보고 있는 방의 일이 아니다
        self.lbl_err.setText("⚠ " + err)

    # ---- 단추
    def on_nick(self):
        """[닉네임 설정] — 게임에서 이메일 대신 보일 이름(v1.63). 비우면 이메일로 돌아간다."""
        if self._ask_nick is not None:
            text, ok = self._ask_nick(self.hub.nick)
        else:
            text, ok = QInputDialog.getText(
                self, "닉네임 설정", f"게임에서 보일 이름({omok.NICK_MAX}자까지 · 비우면 이메일로 보입니다)",
                text=self.hub.nick)
        if not ok:
            return
        self.lbl_err.setText("")
        try:
            self.hub.set_nick(text)
        except omok.OmokError as e:
            self.lbl_err.setText("⚠ " + str(e))

    def on_refresh(self):
        self._want_refresh = True
        self.hub.refresh()

    def _room_act(self, action: str, **kw):
        if self.current:
            self.lbl_err.setText("")
            self.hub.act(action, room=self.current, **kw)

    def _ask(self, title: str):
        if self._ask_invite is not None:
            return self._ask_invite(title)
        d = InviteDialog(self.hub, title, self, with_game=title.endswith("새 방 만들기"))
        if d.exec() != QDialog.Accepted:
            return None
        self._picked_game = d.game
        return d.emails

    def on_new(self):
        if not self.hub.me:
            self.lbl_err.setText("⚠ 아직 서버에 연결 중입니다 — 잠시 뒤 다시 눌러 주세요.")
            return
        self._picked_game = "omok"
        es = self._ask("게임 — 새 방 만들기")
        if es is None:
            return
        self.lbl_err.setText("")
        self.hub.act("create", invite=[e for e in es if e != self.hub.me], game=self._picked_game)

    def on_invite(self):
        es = self._ask("게임 — 초대 더 하기")
        for e in es or []:
            self._room_act("invite", email=e)

    def on_decline(self):
        rid = self.current
        if rid:
            self.hub.act("decline", room=rid)
            self.hub.drop(rid)

    def on_leave(self):
        r = self.room()
        if not r:
            return
        warn = ""
        if r.get("status") == "playing":
            warn = ("두는 중인 판입니다. 지금 나가면 기권한 것과 같아 전적에 1패로 남고, " if omok.leave_loses(r, self.hub.me)
                    else "두는 중인 판입니다. 방을 나가면 판이 끝나고(전적에는 남지 않습니다), ")
        if r.get("guest") or r.get("status") == "playing":
            if not self._confirm(warn + "이 방과 채팅이 지워집니다(상대 화면에서도). 나갈까요?"):
                return
        self.hub.act("leave", room=r["id"])
        self.hub.drop(r["id"])

    def on_resign(self):
        if self._confirm("기권할까요? 상대가 이긴 것으로 끝납니다."):
            self._room_act("resign")

    def _confirm(self, text: str) -> bool:
        return QMessageBox.question(self, "오목", text) == QMessageBox.Yes

    def on_move(self, x: int, y: int):
        self._room_act("move", x=x, y=y)

    # ---- 시계
    def _poll_tick(self):
        r = self.room()
        if r and r.get("status") in ("playing", "waiting") and self.hub.me:
            now = self.hub._clock()
            mine = r.get("status") == "playing" and r.get("turn") == omok.my_color(r, self.hub.me)
            late = not mine and now - self._fresh.setdefault(r["id"], now) >= self.STATE_SEC
            if late or not self.hub.link.connected:
                self._fresh[r["id"]] = now
                self.hub.act("state", room=r["id"])
        self._paint_online()

    def _here_tick(self):
        r = self.room()
        if r and self.hub._plays(r):
            self.hub.say_here(r)
        self._paint_online()

    def showEvent(self, ev):
        super().showEvent(ev)
        self._poll.start(self.POLL_MS)
        self._here.start(self.HERE_MS)
        r = self.room()
        if r and self.hub._plays(r):
            self.hub.say_here(r, ask=True)

    def hideEvent(self, ev):
        super().hideEvent(ev)
        self._poll.stop()
        self._here.stop()
