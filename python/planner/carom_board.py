"""숨은 당구 4구 테이블(v1.61) — 알까기 판(AlkBoard)의 움직임 보여 주기 · 끌어서 겨누기를 그대로 물려받는다.

다른 점: 가로로 긴 초록 테이블 · 쿠션 · 공 넷(흰 · 노랑 · 빨강 둘) · 판을 돌리지 않는다 · 테이블 어디를 눌러도
내 수구를 겨눈다(공이 작아서 — 누른 자리에서 끈 만큼 세게, 끈 반대쪽으로). 예상 길은 쿠션에서 꺾이는 것까지 보여 준다.
당점(v1.62) — 테이블 오른쪽의 큰 공을 누르거나 끌어 칠 자리를 고른다(위 밀어치기 · 아래 끌어치기 · 옆 회전).
두 번 누르거나 [가운데] 를 누르면 가운데로. 고른 당점은 다음에 칠 때도 그대로 남는다.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF

from . import carom as cm
from . import desk_palette as pal
from .alkkagi_board import AlkBoard

BALL_COLOR = {"white": pal.BIL_WHITE, "yellow": pal.BIL_YELLOW, "red": pal.BIL_RED}


class CaromBoard(AlkBoard):
    RAIL = 22                       # 쿠션 나무 두께(화면 픽셀)
    PANEL = 104                     # 오른쪽 당점 자리(화면 픽셀)
    TIP_REACH = 0.8                 # 당점 1 = 공 반지름의 이만큼(그림)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(520, 240)
        self.stones = cm.initial_balls()
        self.anchor = None          # 처음 누른 자리(판 단위)
        self.spin = (0.0, 0.0)      # 당점(sx 오른쪽 + · sy 위 +)
        self._tip_drag = False

    def sizeHint(self):
        return QSize(640, 360)

    def set_state(self, stones, can_play: bool, color: str):
        super().set_state(stones, can_play, color)
        self.flip = False
        if not self.can_play:
            self.anchor = None

    # ---- 자리 셈(테이블 W×H ↔ 화면)
    def _geom(self):
        aw, ah = self.width() - 2 * self.RAIL - 12 - self.PANEL, self.height() - 2 * self.RAIL - 12
        k = max(0.05, min(aw / cm.W, ah / cm.H))
        ox = (self.width() - self.PANEL - cm.W * k) / 2
        oy = (self.height() - cm.H * k) / 2
        return k, ox, oy

    # ---- 당점(v1.62)
    def _tip_geom(self):
        """→ (가운데 QPointF, 반지름, [가운데] 단추 칸)."""
        k, ox, oy = self._geom()
        rr = max(24.0, min(40.0, (self.PANEL - 24) / 2))
        cx = self.width() - self.PANEL / 2 - 2
        top = oy - self.RAIL + 24
        c = QPointF(cx, top + rr)
        btn = QRectF(cx - 36, top + 2 * rr + 50, 72, 24)
        return c, rr, btn

    def _in_tip(self, px: float, py: float) -> bool:
        c, rr, _b = self._tip_geom()
        return math.hypot(px - c.x(), py - c.y()) <= rr + 6

    def set_spin(self, sx: float, sy: float) -> None:
        self.spin = cm.clamp_spin(sx, sy)
        self.update()

    def _spin_at(self, px: float, py: float) -> None:
        c, rr, _b = self._tip_geom()
        reach = rr * self.TIP_REACH
        self.set_spin((px - c.x()) / reach, -(py - c.y()) / reach)

    def to_screen(self, x: float, y: float) -> QPointF:
        k, ox, oy = self._geom()
        return QPointF(ox + x * k, oy + y * k)

    def to_board(self, px: float, py: float):
        k, ox, oy = self._geom()
        return (px - ox) / k, (py - oy) / k

    def cue(self):
        cid = cm.CUE.get(self.color, 0)
        return next((s for s in self.stones if s["id"] == cid), None)

    def aim(self):
        if self.aim_id is None or self.aim_to is None or self.anchor is None:
            return None
        s = self.cue()
        if s is None:
            return None
        vx, vy, p = cm.shot_from_drag(self.aim_to[0] - self.anchor[0], self.aim_to[1] - self.anchor[1])
        return s, vx, vy, p

    # ---- 마우스 — 오른쪽 큰 공은 당점 · 테이블 어디를 눌러도 내 수구
    def mousePressEvent(self, ev):
        if ev.button() != Qt.LeftButton:
            return
        px, py = ev.position().x(), ev.position().y()
        if self._in_tip(px, py):
            self._tip_drag = True
            self._spin_at(px, py)
            return
        if self._tip_geom()[2].contains(QPointF(px, py)):
            self.set_spin(0.0, 0.0)
            return
        if px > self.width() - self.PANEL:
            return
        if not self.can_play or self.animating:
            return
        s = self.cue()
        if s is None:
            return
        self.aim_id = s["id"]
        self.anchor = self.to_board(ev.position().x(), ev.position().y())
        self.aim_to = self.anchor
        self.update()

    def mouseMoveEvent(self, ev):
        if self._tip_drag:
            self._spin_at(ev.position().x(), ev.position().y())
            return
        super().mouseMoveEvent(ev)

    def mouseDoubleClickEvent(self, ev):
        if ev.button() == Qt.LeftButton and self._in_tip(ev.position().x(), ev.position().y()):
            self.set_spin(0.0, 0.0)

    def mouseReleaseEvent(self, ev):
        if self._tip_drag:
            self._tip_drag = False
            return
        if ev.button() != Qt.LeftButton or self.aim_id is None:
            return
        self.aim_to = self.to_board(ev.position().x(), ev.position().y())
        a = self.aim()
        sid = self.aim_id
        self.aim_id = self.aim_to = self.anchor = None
        self.update()
        if a is None or a[3] < cm.MIN_POWER or not self.can_play:
            return
        self.shot.emit(sid, a[1], a[2])

    # ---- 그리기
    def _poly(self, p, pts, color: QColor, width: float, style):
        if len(pts) < 2:
            return
        p.setPen(QPen(color, width, style, Qt.RoundCap))
        for a, b in zip(pts, pts[1:]):
            p.drawLine(self.to_screen(*a), self.to_screen(*b))

    def _ring(self, p, x, y, r, color: QColor, fill=False):
        c = QColor(color)
        c.setAlpha(220)
        p.setPen(QPen(c, 2, Qt.DashLine))
        f = QColor(color)
        f.setAlpha(80)
        p.setBrush(f if fill else Qt.NoBrush)
        p.drawEllipse(self.to_screen(x, y), r, r)

    def _paint_guide(self, p, s: dict, vx: float, vy: float, r: float):
        pr = cm.predict(self.stones, s["id"], vx, vy, spin=self.spin)
        me_col = QColor(pal.OMOK_FX_GOLD)
        it_col = QColor(pal.OMOK_ONLINE)
        path = pr.get("path") or []
        self._poly(p, path, me_col, 2, Qt.DotLine)
        if pr.get("hit") is None:
            if path:
                self._ring(p, path[-1][0], path[-1][1], r, me_col)
            return
        cx, cy = pr["contact"]
        self._ring(p, cx, cy, r, me_col, fill=True)
        self._poly(p, pr["it_after"], it_col, 3, Qt.SolidLine)
        if pr["it_after"]:
            self._ring(p, pr["it_after"][-1][0], pr["it_after"][-1][1], r, it_col)
        ma = pr["me_after"]
        if len(ma) > 1 and math.hypot(ma[-1][0] - cx, ma[-1][1] - cy) > 2:
            self._poly(p, ma, me_col, 2, Qt.DotLine)
            self._ring(p, ma[-1][0], ma[-1][1], r, me_col)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        k, ox, oy = self._geom()
        tw, th = cm.W * k, cm.H * k
        rail = QRectF(ox - self.RAIL, oy - self.RAIL, tw + 2 * self.RAIL, th + 2 * self.RAIL)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(pal.BIL_RAIL))
        p.drawRoundedRect(rail, 12, 12)
        p.setBrush(QColor(pal.BIL_CLOTH))
        p.setPen(QPen(QColor(pal.BIL_CLOTH_EDGE), 2))
        p.drawRect(QRectF(ox, oy, tw, th))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(pal.BIL_DIAMOND))
        for i in range(1, 8):                                   # 긴 쿠션 점 7개 · 짧은 쿠션 3개
            x = ox + tw * i / 8
            p.drawEllipse(QPointF(x, oy - self.RAIL / 2), 2.6, 2.6)
            p.drawEllipse(QPointF(x, oy + th + self.RAIL / 2), 2.6, 2.6)
        for i in range(1, 4):
            y = oy + th * i / 4
            p.drawEllipse(QPointF(ox - self.RAIL / 2, y), 2.6, 2.6)
            p.drawEllipse(QPointF(ox + tw + self.RAIL / 2, y), 2.6, 2.6)
        r = cm.R * k
        mine = cm.CUE.get(self.color, 0)
        for s in sorted(self.stones, key=lambda q: q["id"]):
            c = self.to_screen(s["x"], s["y"])
            p.setPen(QPen(QColor(pal.BIL_BALL_EDGE), 1))
            p.setBrush(QColor(BALL_COLOR.get(s.get("c"), pal.BIL_WHITE)))
            p.drawEllipse(c, r, r)
            if s["id"] == mine and self.can_play and not self.animating:
                p.setPen(QPen(QColor(pal.OMOK_FX_GOLD), 2))       # 내 수구 — 금색 테두리
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(c, r + 3, r + 3)
        a = self.aim()
        if a is not None and a[3] >= cm.MIN_POWER:
            self._paint_guide(p, a[0], a[1], a[2], r)
        if a is not None:
            s, vx, vy, power = a
            c = self.to_screen(s["x"], s["y"])
            p.setPen(QPen(QColor(pal.BIL_DIAMOND), 1.5, Qt.DashLine))
            p.drawLine(self.to_screen(*self.anchor), self.to_screen(*self.aim_to))   # 당긴 줄
            sp = math.hypot(vx, vy) or 1.0
            ux, uy = vx / sp, vy / sp
            ln = (20 + 70 * power) * k
            tip = QPointF(c.x() + ux * ln, c.y() + uy * ln)
            col = QColor(pal.OMOK_LAST if power >= 0.75 else pal.OMOK_FX_GOLD)
            p.setPen(QPen(col, max(3.0, r * 0.45), Qt.SolidLine, Qt.RoundCap))
            p.drawLine(c, tip)
            hx, hy = -uy, ux
            hr = max(6.0, r)
            p.setBrush(col)
            p.setPen(Qt.NoPen)
            p.drawPolygon(QPolygonF([tip, QPointF(tip.x() - ux * hr * 1.2 + hx * hr * 0.7, tip.y() - uy * hr * 1.2 + hy * hr * 0.7),
                                     QPointF(tip.x() - ux * hr * 1.2 - hx * hr * 0.7, tip.y() - uy * hr * 1.2 - hy * hr * 0.7)]))
            f = QFont(self.font())
            f.setBold(True)
            f.setPixelSize(14)
            p.setFont(f)
            box = QRectF(ox + 8, oy + 6, 110, 22)                  # 세기 — 테이블 왼쪽 위
            p.setBrush(QColor(pal.BIL_CLOTH_EDGE))
            p.drawRoundedRect(box, 6, 6)
            p.setPen(QColor(pal.BIL_DIAMOND))
            p.drawText(box, Qt.AlignCenter, f"세기 {int(round(power * 100))}%")
        self._paint_tip(p)
        p.end()

    def _paint_tip(self, p):
        """오른쪽 당점 — 내 수구 색 큰 공 · 빨간 점(칠 자리) · 이름 · [가운데]."""
        c, rr, btn = self._tip_geom()
        k, ox, oy = self._geom()
        panel = QRectF(self.width() - self.PANEL - 2, oy - self.RAIL, self.PANEL - 4, cm.H * k + 2 * self.RAIL)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(pal.BIL_RAIL))
        p.drawRoundedRect(panel, 12, 12)
        f = QFont(self.font())
        f.setBold(True)
        f.setPixelSize(13)
        p.setFont(f)
        p.setPen(QColor(pal.BIL_DIAMOND))
        p.drawText(QRectF(panel.x(), c.y() - rr - 22, panel.width(), 18), Qt.AlignCenter, "당점")
        mine = next((s for s in self.stones if s["id"] == cm.CUE.get(self.color, 0)), None)
        col = BALL_COLOR.get((mine or {}).get("c"), pal.BIL_WHITE)
        p.setPen(QPen(QColor(pal.BIL_BALL_EDGE), 1.5))
        p.setBrush(QColor(col))
        p.drawEllipse(c, rr, rr)
        guide = QColor(pal.BIL_BALL_EDGE)
        guide.setAlpha(90)
        p.setPen(QPen(guide, 1, Qt.DashLine))
        p.drawLine(QPointF(c.x() - rr, c.y()), QPointF(c.x() + rr, c.y()))
        p.drawLine(QPointF(c.x(), c.y() - rr), QPointF(c.x(), c.y() + rr))
        reach = rr * self.TIP_REACH
        dot = QPointF(c.x() + self.spin[0] * reach, c.y() - self.spin[1] * reach)
        p.setPen(QPen(QColor(pal.BIL_BALL_EDGE), 1))
        p.setBrush(QColor(pal.BIL_RED))
        p.drawEllipse(dot, max(4.0, rr * 0.16), max(4.0, rr * 0.16))
        f.setPixelSize(12)
        p.setFont(f)
        p.setPen(QColor(pal.BIL_DIAMOND))
        name = cm.spin_text(*self.spin).replace(" · ", "\n")
        p.drawText(QRectF(panel.x() + 2, c.y() + rr + 6, panel.width() - 4, 40), Qt.AlignHCenter | Qt.AlignTop, name)
        p.setPen(QPen(QColor(pal.BIL_DIAMOND), 1))
        p.setBrush(QColor(pal.BIL_CLOTH_EDGE))
        p.drawRoundedRect(btn, 6, 6)
        p.drawText(btn, Qt.AlignCenter, "가운데")
