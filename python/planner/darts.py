"""다트(v1.85) — 301 게임. 점수 셈(미리 보여 주기용) · 판. 정하는 것은 서버(games.ts darts — 손 떨림도 서버가 더한다).

301 에서 던진 점수를 빼 정확히 0 을 먼저 만들면 이긴다. 한 차례에 세 발. 남은 점수보다 많이 맞히면(버스트) 그 차례
점수는 없던 일이 되고 차례가 넘어간다. 바깥 얇은 띠 = 2배 · 안쪽 얇은 띠 = 3배 · 가운데 50 / 25.

던지기: 겨눌 곳에 마우스를 두면 조준점이 그 둘레를 흔들린다. 누르고 있으면 숨을 참아 흔들림이 줄어들고(너무 오래 참으면
다시 커진다), 떼는 순간 조준점 자리로 날아간다. 자리는 mm — 가운데 (0,0) · 오른쪽 x+ · 아래 y+, 실제 다트판 치수.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF

from . import desk_palette as pal
from .table_board import TableBoard, ease

NUM = (20, 1, 18, 4, 13, 6, 10, 15, 2, 17, 3, 19, 7, 16, 8, 11, 14, 9, 12, 5)
START, DARTS = 301, 3
R_BULL, R_OUTER, R_T1, R_T2, R_D1, R_OUT = 6.35, 15.9, 99.0, 107.0, 162.0, 170.0
R_RIM = 214.0                 # 숫자가 놓이는 검은 테두리까지
TIP = "겨눌 곳에 마우스를 두고 누르고 있으면 흔들림이 줄어듭니다 — 떼면 던집니다. 301 을 정확히 0 으로 먼저 만들면 이깁니다."

SWAY = 25.0                   # 가만히 겨눌 때 흔들림(mm)
SWAY_MIN = 6.0                # 숨을 참았을 때
HOLD_IN, HOLD_OUT, HOLD_BAD = 0.9, 1.9, 3.4       # 초 — 줄어드는 데 · 이때부터 다시 커진다 · 이만큼이면 처음보다 나쁘다


def score(x: float, y: float) -> tuple:
    """꽂힌 자리 → (숫자, 배수, 점수)."""
    r = math.sqrt(x * x + y * y)
    if r <= R_BULL:
        return 25, 2, 50
    if r <= R_OUTER:
        return 25, 1, 25
    if r > R_OUT:
        return 0, 0, 0
    a = (math.atan2(x, -y) * 180 / math.pi + 369) % 360
    n = NUM[int(a // 18) % 20]
    m = 2 if r >= R_D1 else 3 if R_T1 <= r <= R_T2 else 1
    return n, m, n * m


def label(d: dict) -> str:
    """'20 × 3 = 60' · '가운데 50' · '빗나감'."""
    n, m, pts = int(d.get("n") or 0), int(d.get("m") or 0), int(d.get("pts") or 0)
    if not pts:
        return "빗나감"
    if n == 25:
        return f"가운데 {pts}"
    return f"{n}" if m == 1 else f"{n} × {m} = {pts}"


def sway_size(held) -> float:
    """흔들리는 크기(mm) — held = 누르고 있은 초(안 누르면 None)."""
    if held is None:
        return SWAY
    if held < HOLD_IN:
        return SWAY + (SWAY_MIN - SWAY) * ease(held / HOLD_IN)
    if held < HOLD_OUT:
        return SWAY_MIN
    return SWAY_MIN + (SWAY * 1.25 - SWAY_MIN) * min(1.0, (held - HOLD_OUT) / (HOLD_BAD - HOLD_OUT))


def sway(t: float, held) -> tuple:
    """조준점이 겨눈 곳에서 벗어난 만큼(mm) — t = 초."""
    a = sway_size(held)
    return a * math.sin(t * 5.3) * math.cos(t * 1.1), a * math.sin(t * 6.7 + 1.0)


def thrown(state: dict) -> tuple:
    """판에 꽂혀 있는 것 → (다트들, 던진 사람 색, 앞 차례 것인가)."""
    st = state or {}
    ds = st.get("darts") or []
    if ds:
        return ds, (st.get("last") or {}).get("by") or "b", False
    prev = st.get("prev") or {}
    return prev.get("darts") or [], prev.get("by") or "b", True


def head(room: dict, me: str):
    st = room.get("state") or {}
    sc = st.get("score") or {}
    tail = ""
    prev = st.get("prev") or {}
    if prev and not (st.get("darts") or []):
        who = "나" if prev.get("by") == me else "상대"
        tail = f"{who}: " + ("버스트 — 이번 차례 점수 없음" if prev.get("bust") else f"세 발 {int(prev.get('sum') or 0)}점")
    return ("● 먼저", f"{sc.get('b', START)}점 남음"), ("● 나중", f"{sc.get('w', START)}점 남음"), tail


class DartBoard(TableBoard):
    FLY_MS = 280
    SHOW_MS = 950                              # 날아가기 + 점수 글을 보이는 동안
    PANEL = 150

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(520, 340)
        self.press_at = None                   # 누르기 시작한 때(초)
        self.aim_t = 0.0                       # 흔들림 시계
        self._sway = QTimer(self)              # 겨누는 동안만 돈다
        self._sway.timeout.connect(self._sway_tick)

    # ---- 자리
    def _geom(self):
        side = min(self.width() - self.PANEL - 12, self.height() - 8)
        k = max(0.2, side / (2 * R_RIM))
        return k, (self.width() - self.PANEL) / 2, self.height() / 2

    def to_screen(self, x: float, y: float) -> QPointF:
        k, cx, cy = self._geom()
        return QPointF(cx + x * k, cy + y * k)

    def to_mm(self, pt) -> tuple:
        k, cx, cy = self._geom()
        x, y = (pt.x() - cx) / k, (pt.y() - cy) / k
        r = math.hypot(x, y)
        lim = R_OUT + 25
        return (x, y) if r <= lim else (x * lim / r, y * lim / r)

    def held(self):
        return None if self.press_at is None else max(0.0, self._clock() - self.press_at)

    def cross(self):
        """지금 조준점(mm) — 겨누는 중이 아니면 None."""
        if not self.ready or self.mouse is None or (self.mouse.x() > self.width() - self.PANEL and self.press_at is None):
            return None
        x, y = self.to_mm(self.mouse)
        dx, dy = sway(self.aim_t, self.held())
        return x + dx, y + dy

    # ---- 겨누기
    def _sway_tick(self):
        if not self.ready or self.mouse is None or not self.isVisible():
            self._sway.stop()
            return
        self.aim_t += self.TICK_MS / 1000.0
        self.update()

    def changed(self):
        self.press_at = None

    def mouseMoveEvent(self, ev):
        super().mouseMoveEvent(ev)
        if self.ready and not self._sway.isActive():
            self._sway.start(self.TICK_MS)

    def leaveEvent(self, ev):
        if self.press_at is None:
            super().leaveEvent(ev)

    def mousePressEvent(self, ev):
        self.mouse = ev.position()
        if ev.button() == Qt.LeftButton and self.ready and ev.position().x() <= self.width() - self.PANEL:
            self.press_at = self._clock()
            if not self._sway.isActive():
                self._sway.start(self.TICK_MS)
        self.update()

    def mouseReleaseEvent(self, ev):
        if ev.button() != Qt.LeftButton or self.press_at is None:
            return
        self.mouse = ev.position()
        at = self.cross()
        self.press_at = None
        if at is not None:
            self.act(x=round(at[0], 1), y=round(at[1], 1))

    def begin(self, last):
        return self.SHOW_MS if "x" in last else 0

    # ---- 그리기
    def _ring(self, p, k, cx, cy, r1, r2, a0, color):
        path = QPainterPath()
        o, i = QRectF(cx - r2 * k, cy - r2 * k, 2 * r2 * k, 2 * r2 * k), QRectF(cx - r1 * k, cy - r1 * k, 2 * r1 * k, 2 * r1 * k)
        path.arcMoveTo(o, a0)
        path.arcTo(o, a0, 18)
        path.arcTo(i, a0 + 18, -18)
        path.closeSubpath()
        p.setBrush(QColor(color))
        p.drawPath(path)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        k, cx, cy = self._geom()
        c = QPointF(cx, cy)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(pal.DART_RIM))
        p.drawEllipse(c, R_RIM * k, R_RIM * k)
        p.setPen(QPen(QColor(pal.DART_WIRE), 0.8))
        for i in range(20):
            a0 = 90 - 9 - 18 * i                                # Qt 각도 — 오른쪽 0 · 반시계 +, 20 이 맨 위
            dark = i % 2 == 0
            body, thin = (pal.DART_DARK, pal.DART_RED) if dark else (pal.DART_LIGHT, pal.DART_GREEN)
            self._ring(p, k, cx, cy, R_OUTER, R_T1, a0, body)
            self._ring(p, k, cx, cy, R_T1, R_T2, a0, thin)
            self._ring(p, k, cx, cy, R_T2, R_D1, a0, body)
            self._ring(p, k, cx, cy, R_D1, R_OUT, a0, thin)
        p.setBrush(QColor(pal.DART_GREEN))
        p.drawEllipse(c, R_OUTER * k, R_OUTER * k)
        p.setBrush(QColor(pal.DART_RED))
        p.drawEllipse(c, R_BULL * k, R_BULL * k)
        for i, n in enumerate(NUM):
            a = math.radians(18 * i)
            q = self.to_screen(191 * math.sin(a), -191 * math.cos(a))
            self.words(p, QRectF(q.x() - 20, q.y() - 14, 40, 28), str(n), 21 * k, pal.DART_LIGHT)
        ds, by, _prev = thrown(self.state)
        fly = self.last if self.animating else None
        side = {"b": pal.SIDE_RED, "w": pal.SIDE_BLUE}
        for d in (ds[:-1] if fly else ds):
            self._dart(p, self.to_screen(d["x"], d["y"]), k, side.get(by, pal.SIDE_RED), 1.0)
        if fly:
            t = ease(self.ms / self.FLY_MS)
            a, z = QPointF(cx + 60 * k, self.height() + 60), self.to_screen(fly["x"], fly["y"])
            at = QPointF(a.x() + (z.x() - a.x()) * t, a.y() + (z.y() - a.y()) * t)
            self._dart(p, at, k, side.get(fly.get("by"), pal.SIDE_RED), 2.2 - 1.2 * t)
            if t >= 1.0:
                txt = "버스트!" if fly.get("bust") else label(fly)
                box = QRectF(z.x() - 75, z.y() - 46 * max(1.0, k), 150, 30)
                p.setPen(Qt.NoPen)
                p.setBrush(self.alpha(pal.OMOK_FX_SHADE, 225))
                p.drawRoundedRect(box, 8, 8)
                self.words(p, box, txt, 17, pal.OMOK_FX_GOLD if fly.get("pts") and not fly.get("bust") else pal.OMOK_FX_TEXT)
        at = self.cross()
        if at is not None:
            self._crosshair(p, at, k)
        self._panel(p)
        p.end()

    def _dart(self, p, tip: QPointF, k: float, color: str, big: float):
        s = 30 * k * big
        end = QPointF(tip.x() + s * .55, tip.y() + s)
        p.setPen(QPen(QColor(pal.DART_WIRE), max(1.6, 2.6 * k * big), Qt.SolidLine, Qt.RoundCap))
        p.drawLine(tip, end)
        w = s * .34
        p.setPen(QPen(QColor(pal.OMOK_FX_TEXT), 1))
        p.setBrush(QColor(color))
        p.drawPolygon(QPolygonF([QPointF(tip.x() + s * .36, tip.y() + s * .62), QPointF(end.x() - w * .5, end.y() + w * .8),
                                 end, QPointF(end.x() + w * 1.0, end.y() - w * .1)]))
        p.setBrush(QColor(pal.OMOK_FX_TEXT))
        p.setPen(Qt.NoPen)
        p.drawEllipse(tip, max(1.6, 2.4 * k * big), max(1.6, 2.4 * k * big))

    def _crosshair(self, p, at, k):
        aim = self.to_screen(*self.to_mm(self.mouse))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(self.alpha(pal.OMOK_FX_GOLD, 150), 1.4, Qt.DashLine))
        rr = sway_size(self.held()) * k
        p.drawEllipse(aim, rr, rr)                                # 흔들리는 테두리 — 줄어들면 정확하다
        q = self.to_screen(*at)
        r = 9 * k + 4
        for col, w in ((pal.OMOK_FX_SHADE, 4.2), (pal.OMOK_FX_GOLD, 2.0)):
            p.setPen(QPen(QColor(col), w))
            p.drawEllipse(q, r, r)
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                p.drawLine(QPointF(q.x() + dx * r * .5, q.y() + dy * r * .5), QPointF(q.x() + dx * r * 1.6, q.y() + dy * r * 1.6))

    def _panel(self, p):
        """오른쪽 — 두 사람 남은 점수 · 이번 차례 세 발."""
        x, w = self.width() - self.PANEL + 4, self.PANEL - 10
        h = min(self.height() - 8, 330)
        y = (self.height() - h) / 2
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(pal.BIL_RAIL))
        p.drawRoundedRect(QRectF(x, y, w, h), 12, 12)
        sc = self.state.get("score") or {}
        for i, (c, col) in enumerate((("b", pal.SIDE_RED), ("w", pal.SIDE_BLUE))):
            by = y + 10 + i * 66
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(col))
            p.drawRoundedRect(QRectF(x + 10, by, w - 20, 58), 9, 9)
            self.words(p, QRectF(x + 10, by + 3, w - 20, 18), "나" if c == self.mine else "상대", 13, pal.OMOK_FX_TEXT)
            self.words(p, QRectF(x + 10, by + 18, w - 20, 38), str(sc.get(c, START)), 29, pal.OMOK_FX_TEXT)
        ds, by, prev = thrown(self.state)
        if self.animating and self.ms < self.FLY_MS:
            ds = ds[:-1]
        self.words(p, QRectF(x, y + 146, w, 20), "앞 차례 세 발" if prev and ds else "이번 차례", 13, pal.BIL_DIAMOND)
        for i in range(DARTS):
            box = QRectF(x + 10, y + 170 + i * 34, w - 20, 28)
            p.setPen(QPen(QColor(pal.BIL_DIAMOND), 1))
            p.setBrush(self.alpha(pal.OMOK_FX_SHADE, 120))
            p.drawRoundedRect(box, 6, 6)
            self.words(p, box, label(ds[i]) if i < len(ds) else "—", 13, pal.BIL_DIAMOND)
        got = sum(int(d.get("pts") or 0) for d in ds)
        self.words(p, QRectF(x, y + 274, w, 22), f"합 {got}" if ds else "", 15, pal.OMOK_FX_GOLD)
        if self.ready:
            self.words(p, QRectF(x, y + 298, w, 20), "누르고 있다가 떼기", 12, pal.BIL_DIAMOND, bold=False)
