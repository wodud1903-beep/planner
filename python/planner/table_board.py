"""판 놀이의 바탕 위젯(v1.85) — 리버시 · 다트 · 윷놀이 · 같은 그림 찾기가 물려받는다.

규칙과 운은 서버(games.ts)가 정한다. 여기서 하는 일은 셋뿐이다:
  · 서버가 준 판(state)을 그린다. 바로 다음 수(seq+1)가 오면 state.last 로 움직임을 보여 주고 끝에 판을 맞춘다.
  · 내 차례에 누른 것을 play(값) 으로 내보낸다 — 답이 올 때까지(sent) 또 누를 수 없다(두 번 던지기 막기).
  · 다른 방으로 옮기면 앞 방의 움직임을 멈춘다(stop).
"""

from __future__ import annotations

import time

from PySide6.QtCore import QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QSizePolicy, QWidget

from . import omok


class TableBoard(QWidget):
    play = Signal(dict)                       # 내가 한 것 → 서버 'play' 에 보낼 값
    finished = Signal()                       # 움직임 보여 주기가 끝났다

    TICK_MS = 16

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setMinimumSize(360, 360)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.rid = ""
        self.at = None                        # omok.stamp — 몇 판째 · 몇 번째 수까지 그렸나
        self.state: dict = {}
        self.old: dict = {}                   # 움직이는 동안 — 바로 앞 판
        self.last: dict = {}                  # 움직이는 동안 — 지금 보여 주는 일
        self.mine = "b"
        self.can = False
        self.sent = False
        self.mouse = None                     # 마우스 자리(QPointF) · 판 밖이면 None
        self._t0 = 0.0
        self._ms = 0
        self._clock = time.monotonic
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)

    def sizeHint(self):
        return QSize(560, 460)

    # ---- 상태
    @property
    def animating(self) -> bool:
        return self._timer.isActive()

    @property
    def ready(self) -> bool:
        """지금 누를 수 있나."""
        return self.can and not self.sent and not self.animating

    @property
    def t(self) -> float:
        """움직임이 얼마나 지났나 0~1."""
        return min(1.0, (self._clock() - self._t0) * 1000.0 / self._ms) if self._ms else 1.0

    @property
    def ms(self) -> float:
        return self.t * self._ms

    def set_room(self, room: dict, mine: str, can: bool):
        rid, at = str(room.get("id") or ""), omok.stamp(room)
        st = room.get("state") if isinstance(room.get("state"), dict) else {}
        self.mine, self.can = mine or "b", bool(can)
        if rid == self.rid and at == self.at:
            self.update()
            return
        nxt = rid == self.rid and self.at is not None and at == (self.at[0], self.at[1] + 1)
        last = st.get("last") if isinstance(st.get("last"), dict) else None
        self._timer.stop()
        self.old, self.state = self.state, st
        self.rid, self.at, self.sent = rid, at, False
        self.changed()
        ms = self.begin(last) if nxt and last and self.old else 0
        if ms:
            self.last = last
            self._ms, self._t0 = ms, self._clock()
            self._timer.start(self.TICK_MS)
        else:
            self.old, self.last = {}, {}
        self.update()

    def stop(self):
        """다른 방으로 옮겼다 — 앞 방 것을 모두 놓는다(finished 를 알리지 않는다)."""
        self._timer.stop()
        self.rid, self.at, self.state, self.old, self.last = "", None, {}, {}, {}
        self.can = self.sent = False
        self.changed()

    def skip(self):
        if self.animating:
            self._end()

    def act(self, **kw) -> bool:
        if not self.ready:
            return False
        self.sent = True
        self.play.emit(dict(kw, seq=int(self.state.get("seq") or 0)))
        self.update()
        return True

    def unsend(self):
        """서버가 받지 않았다 — 다시 누를 수 있게."""
        self.sent = False
        self.changed()
        self.update()

    def _tick(self):
        if self.t >= 1.0:
            self._end()
        else:
            self.update()

    def _end(self):
        self._timer.stop()
        self._ms = 0
        self.old, self.last = {}, {}
        self.update()
        self.finished.emit()

    # ---- 게임마다 채우는 것
    def begin(self, last: dict) -> int:
        """바로 다음 수가 왔다 → 보여 줄 움직임 길이(ms). 0 이면 바로 그린다. self.old = 앞 판."""
        return 0

    def changed(self):
        """판이 바뀌었다 — 고르던 것을 놓는다."""

    # ---- 마우스
    def mouseMoveEvent(self, ev):
        self.mouse = ev.position()
        self.update()

    def leaveEvent(self, ev):
        self.mouse = None
        self.update()

    # ---- 그리기 도우미
    def font_px(self, px: float, bold: bool = True) -> QFont:
        f = QFont(self.font())
        f.setBold(bold)
        f.setPixelSize(max(9, int(px)))
        return f

    @staticmethod
    def alpha(color: str, a: int) -> QColor:
        c = QColor(color)
        c.setAlpha(a)
        return c

    def words(self, p: QPainter, box: QRectF, text: str, px: float, color, bold: bool = True,
              flags=Qt.AlignCenter):
        p.setFont(self.font_px(px, bold))
        p.setPen(QColor(color))
        p.drawText(box, int(flags), text)


def ease(t: float) -> float:
    """천천히 멈추게."""
    t = max(0.0, min(1.0, t))
    return 1.0 - (1.0 - t) ** 3
