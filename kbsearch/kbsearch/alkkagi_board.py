"""숨은 알까기 판(v1.58) — 그리기 · 끌어서 겨누기 · 튕긴 움직임 보여 주기.

내 돌을 누른 채 뒤로 끌었다 놓으면 끈 반대쪽으로 날아간다(새총). 끈 길이가 세기(최대 alkkagi.MAXDRAG → 100%).
겨누는 동안 날아갈 방향 화살표와 '세기 nn%' 를 보여 준다. 판은 늘 내 돌이 아래에 오게 돌려 그린다(백이면 180도).
색은 desk_palette(오목 판과 같은 나무 판 · 돌).
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QSizePolicy, QWidget

from . import alkkagi as ak
from . import desk_palette as pal

LINES = 19                      # 바둑판 줄(보기만)


class AlkBoard(QWidget):
    shot = Signal(int, float, float)          # 돌 id, vx, vy(판 단위/초)
    finished = Signal()                       # 움직임 보여 주기가 끝났다

    FRAME_MS = 16

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setMinimumSize(360, 360)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.stones: list = ak.initial_stones()
        self.can_play = False
        self.color = "b"
        self.flip = False
        self.aim_id = None                    # 끌고 있는 내 돌
        self.aim_to = None                    # 마우스(판 단위)
        self.last_id = None                   # 마지막으로 친 돌(테두리)
        self._frames: list = []
        self._final = None
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._step)

    def sizeHint(self):
        return QSize(560, 560)

    @property
    def animating(self) -> bool:
        return self._timer.isActive()

    def set_state(self, stones, can_play: bool, color: str):
        if self.animating:
            self._final = [dict(s) for s in stones]
            return
        self.stones = [dict(s) for s in stones]
        self.color = color or "b"
        self.flip = self.color == "w"
        self.can_play = bool(can_play)
        if not self.can_play:
            self.aim_id = self.aim_to = None
        self.update()

    def play(self, frames: list, final: list, shot_id=None):
        """움직임을 60장/초로 보여 주고 끝에 final 로 맞춘다."""
        self.aim_id = self.aim_to = None
        self.last_id = shot_id
        self._frames = list(frames or [])
        self._final = [dict(s) for s in final]
        self.can_play = False
        if not self._frames:
            self._end()
            return
        self._timer.start(self.FRAME_MS)

    def stop(self):
        """다른 방으로 옮겼다(v1.84) — 앞 방의 움직임 · 겨누던 것을 그만둔다(finished 를 알리지 않는다)."""
        self._timer.stop()
        self._frames = []
        self._final = None
        self.aim_id = self.aim_to = None
        self.last_id = None

    def skip(self):
        if self.animating:
            self._frames = []
            self._end()

    def _step(self):
        if not self._frames:
            self._end()
            return
        f = self._frames.pop(0)
        for s in self.stones:
            if s["id"] in f:
                s["x"], s["y"], s["a"] = f[s["id"]]
        self.update()

    def _end(self):
        self._timer.stop()
        if self._final is not None:
            self.stones = self._final
            self._final = None
        self.update()
        self.finished.emit()

    # ---- 자리 셈(판 단위 0~1000 ↔ 화면)
    def _geom(self):
        side = min(self.width(), self.height()) - 16
        ox = (self.width() - side) / 2
        oy = (self.height() - side) / 2
        return side / ak.BOARD, ox, oy

    def to_screen(self, x: float, y: float) -> QPointF:
        k, ox, oy = self._geom()
        if self.flip:
            x, y = ak.BOARD - x, ak.BOARD - y
        return QPointF(ox + x * k, oy + y * k)

    def to_board(self, px: float, py: float):
        k, ox, oy = self._geom()
        x, y = (px - ox) / k, (py - oy) / k
        if self.flip:
            x, y = ak.BOARD - x, ak.BOARD - y
        return x, y

    def stone_at(self, x: float, y: float):
        for s in self.stones:
            if s.get("a") and math.hypot(s["x"] - x, s["y"] - y) <= ak.R * 1.25:
                return s
        return None

    def aim(self):
        """겨누는 중이면 (돌, vx, vy, 세기) — 아니면 None."""
        if self.aim_id is None or self.aim_to is None:
            return None
        s = next((t for t in self.stones if t["id"] == self.aim_id), None)
        if s is None:
            return None
        vx, vy, p = ak.shot_from_drag(self.aim_to[0] - s["x"], self.aim_to[1] - s["y"])
        return s, vx, vy, p

    # ---- 마우스
    def mousePressEvent(self, ev):
        if ev.button() != Qt.LeftButton or not self.can_play or self.animating:
            return
        x, y = self.to_board(ev.position().x(), ev.position().y())
        s = self.stone_at(x, y)
        if s is not None and s.get("c") == self.color:
            self.aim_id = s["id"]
            self.aim_to = (x, y)
            self.update()

    def mouseMoveEvent(self, ev):
        if self.aim_id is not None:
            self.aim_to = self.to_board(ev.position().x(), ev.position().y())
            self.update()

    def mouseReleaseEvent(self, ev):
        if ev.button() != Qt.LeftButton or self.aim_id is None:
            return
        self.aim_to = self.to_board(ev.position().x(), ev.position().y())
        a = self.aim()
        sid = self.aim_id
        self.aim_id = self.aim_to = None
        self.update()
        if a is None or a[3] < ak.MIN_POWER or not self.can_play:
            return                                # 너무 약하게 당겼다 — 쏘지 않는다(다시 겨누면 된다)
        self.shot.emit(sid, a[1], a[2])

    # ---- 그리기
    def _ghost(self, p, x: float, y: float, r: float, color: QColor, fill: bool = False):
        c = self.to_screen(x, y)
        col = QColor(color)
        col.setAlpha(200)
        p.setPen(QPen(col, 2, Qt.DashLine))
        fc = QColor(color)
        fc.setAlpha(70)
        p.setBrush(fc if fill else Qt.NoBrush)
        p.drawEllipse(c, r, r)
        if not (0 <= x <= ak.BOARD and 0 <= y <= ak.BOARD):
            f = QFont(self.font())
            f.setBold(True)
            f.setPixelSize(max(12, int(r * 0.8)))
            p.setFont(f)
            e = self.to_screen(min(max(x, 0.0), ak.BOARD), min(max(y, 0.0), ak.BOARD))
            p.setPen(QColor(pal.OMOK_LAST))
            p.drawText(QRectF(e.x() - 50, e.y() - r * 2.2, 100, r * 1.6), Qt.AlignCenter, "떨어짐")

    def _paint_guide(self, p, s: dict, vx: float, vy: float, r: float):
        """겨누는 동안 — 친 알이 갈 길 · 처음 닿는 자리(흐린 알) · 부딪힌 뒤 두 알이 멈출 곳(예상)."""
        pr = ak.predict(self.stones, s["id"], vx, vy)
        me_col = QColor(pal.OMOK_FX_GOLD)
        it_col = QColor(pal.OMOK_ONLINE)              # 맞은 알이 갈 쪽 — 초록(세기 화살표 빨강과 다르게)
        start = self.to_screen(s["x"], s["y"])
        if pr.get("hit") is None:
            end = pr.get("end")
            if end:
                p.setPen(QPen(me_col, 2, Qt.DotLine))
                p.drawLine(start, self.to_screen(*end))
                self._ghost(p, end[0], end[1], r, me_col)
            return
        cx, cy = pr["contact"]
        p.setPen(QPen(me_col, 2, Qt.DotLine))
        p.drawLine(start, self.to_screen(cx, cy))
        self._ghost(p, cx, cy, r, me_col, fill=True)                  # 닿는 순간 내 알 자리
        tgt = next((t for t in self.stones if t["id"] == pr["hit"]), None)
        if tgt is not None:
            ia = pr["it_after"]
            p.setPen(QPen(it_col, 3, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(self.to_screen(tgt["x"], tgt["y"]), self.to_screen(*ia))   # 맞은 알이 갈 쪽 · 거리
            self._ghost(p, ia[0], ia[1], r, it_col)
        ma = pr["me_after"]
        if abs(ma[0] - cx) + abs(ma[1] - cy) > 2:
            p.setPen(QPen(me_col, 2, Qt.DotLine))
            p.drawLine(self.to_screen(cx, cy), self.to_screen(*ma))         # 내 알이 튕겨 갈 쪽
            self._ghost(p, ma[0], ma[1], r, me_col)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        k, ox, oy = self._geom()
        side = k * ak.BOARD
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(pal.OMOK_BOARD))
        p.drawRoundedRect(QRectF(ox, oy, side, side), 8, 8)
        p.setPen(QPen(QColor(pal.OMOK_LINE), 1))
        gap = side / (LINES + 1)
        for i in range(1, LINES + 1):
            p.drawLine(QPointF(ox + i * gap, oy + gap), QPointF(ox + i * gap, oy + side - gap))
            p.drawLine(QPointF(ox + gap, oy + i * gap), QPointF(ox + side - gap, oy + i * gap))
        r = ak.R * k
        for s in self.stones:
            if not s.get("a"):
                continue
            c = self.to_screen(s["x"], s["y"])
            if s.get("c") == "b":
                p.setPen(QPen(QColor(pal.OMOK_BLACK_EDGE), 1))
                p.setBrush(QColor(pal.OMOK_BLACK))
            else:
                p.setPen(QPen(QColor(pal.OMOK_WHITE_EDGE), 1))
                p.setBrush(QColor(pal.OMOK_WHITE))
            p.drawEllipse(c, r, r)
            if s["id"] == self.last_id and not self.animating:
                p.setBrush(QColor(pal.OMOK_LAST))
                p.setPen(Qt.NoPen)
                p.drawEllipse(c, r * 0.25, r * 0.25)
        a = self.aim()
        if a is not None and a[3] >= ak.MIN_POWER:
            self._paint_guide(p, a[0], a[1], a[2], r)        # 예상 — 닿는 자리 · 부딪힌 뒤 갈 곳(v1.60)
        if a is not None:
            s, vx, vy, power = a
            c = self.to_screen(s["x"], s["y"])
            m = self.to_screen(*self.aim_to)
            pen = QPen(QColor(pal.OMOK_LINE), 1.5, Qt.DashLine)
            p.setPen(pen)
            p.drawLine(c, m)                       # 당긴 줄
            sp = math.hypot(vx, vy) or 1.0
            ln = (34 + 110 * power) * k            # 짧은 세기 화살표 — 갈 길은 예상 선이 보여 준다
            ux, uy = vx / sp, vy / sp
            if self.flip:
                ux, uy = -ux, -uy
            tip = QPointF(c.x() + ux * ln, c.y() + uy * ln)
            col = QColor(pal.OMOK_LAST if power >= 0.75 else pal.OMOK_FX_GOLD)
            p.setPen(QPen(col, max(3.0, r * 0.35), Qt.SolidLine, Qt.RoundCap))
            p.drawLine(c, tip)
            hx, hy = -uy, ux
            head = QPolygonF([tip, QPointF(tip.x() - ux * r * 1.2 + hx * r * 0.7, tip.y() - uy * r * 1.2 + hy * r * 0.7),
                              QPointF(tip.x() - ux * r * 1.2 - hx * r * 0.7, tip.y() - uy * r * 1.2 - hy * r * 0.7)])
            p.setBrush(col)
            p.setPen(Qt.NoPen)
            p.drawPolygon(head)
            f = QFont(self.font())
            f.setBold(True)
            f.setPixelSize(max(14, int(r * 0.9)))
            p.setFont(f)
            p.setPen(QColor(pal.OMOK_LINE))
            side = 1 if c.x() < self.width() - 140 else -1                  # 내 알 옆(오른쪽, 끝이면 왼쪽)
            box = QRectF(c.x() + side * (r * 1.4 + 60) - 60, c.y() - r * 0.9, 120, r * 1.8)
            p.setBrush(QColor(pal.OMOK_BOARD))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(box.adjusted(4, 2, -4, -2), 6, 6)
            p.setPen(QColor(pal.OMOK_LINE))
            p.drawText(box, Qt.AlignCenter, f"세기 {int(round(power * 100))}%")
        p.end()
