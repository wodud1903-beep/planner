"""윷놀이(v1.85) — 2인 · 말 넷. 길 셈(미리 보여 주기용) · 판. 윷을 던지고 정하는 것은 서버(games.ts yut).

  · 윷 · 모가 나오면 한 번 더 던진다. 다 던진 뒤 나온 것들을 아무 순서로나 쓴다.
  · 모 · 뒷모 · 방(가운데)에 딱 멈추면 다음부터 지름길로 간다.
  · 내 말이 있는 자리에 가면 업는다(함께 움직인다). 상대 말이 있으면 잡고(처음으로) 한 번 더 던진다.
  · 빽도 — 표시된 가락 하나만 배를 보일 때. 한 칸 뒤로(나간 말이 없으면 버린다).
  · 참먹이(시작점)에 딱 멈추면 아직 나지 않은 것 — 한 칸이라도 더 가면 난다. 말 넷이 먼저 나면 이긴다.
말 = [길, 칸](칸 0 = 아직 안 나감 · 99 = 났음). 자리 번호는 games.ts 와 같다.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen

from . import desk_palette as pal
from .table_board import TableBoard, ease

ROUTES = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 0),
    (0, 1, 2, 3, 4, 5, 21, 22, 23, 24, 25, 15, 16, 17, 18, 19, 0),
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 26, 27, 23, 28, 29, 0),
    (0, 1, 2, 3, 4, 5, 21, 22, 23, 28, 29, 0),
)
OUT = 99
NAMES = {-1: "빽도", 1: "도", 2: "개", 3: "걸", 4: "윷", 5: "모"}
BIG = (0, 5, 10, 15, 23)                     # 크게 그리는 자리
TIP = "윷을 던지고, 나온 것을 고른 뒤 움직일 말을 누르세요 — 업기 · 잡기(한 번 더) · 지름길. 말 넷이 먼저 나면 이깁니다."


def _spots() -> dict:
    """자리 번호 → (x, y) 0~1. 참먹이가 오른쪽 아래, 위로 올라가 왼쪽으로 돈다."""
    out = {}
    corner = ((1, 1), (1, 0), (0, 0), (0, 1), (1, 1))
    for i in range(20):
        (x0, y0), (x1, y1) = corner[i // 5], corner[i // 5 + 1]
        t = (i % 5) / 5
        out[i] = (x0 + (x1 - x0) * t, y0 + (y1 - y0) * t)
    out[23] = (.5, .5)
    for a, (x0, y0), z, (x1, y1) in ((21, (1, 0), 22, (.5, .5)), (24, (.5, .5), 25, (0, 1)),
                                     (26, (0, 0), 27, (.5, .5)), (28, (.5, .5), 29, (1, 1))):
        for n, t in ((a, 1 / 3), (z, 2 / 3)):
            out[n] = (x0 + (x1 - x0) * t, y0 + (y1 - y0) * t)
    return out


SPOTS = _spots()


def node(m) -> int:
    """말이 선 자리 번호 — 판 위에 없으면 -1."""
    return -1 if m[1] in (0, OUT) else ROUTES[m[0]][m[1]]


def _turn_in(m) -> list:
    """갈림길에 멈췄으면 지름길로 · 빽도로 갈림길 앞에 물러났으면 본디 길로."""
    if (m[0] == 1 and m[1] < 5) or (m[0] == 2 and m[1] < 10):
        return [0, m[1]]
    if m[0] == 3 and m[1] < 8:
        return [1, m[1]]
    return {(0, 5): [1, 5], (0, 10): [2, 10], (1, 8): [3, 8]}.get((m[0], m[1]), [m[0], m[1]])


def step(m, v: int):
    """말 하나를 v 칸 → (새 말, 지나는 자리들). 못 움직이면 None. 나면 자리 끝이 -1."""
    r, i = m[0], m[1]
    if i == OUT:
        return None
    if v < 0:
        if i == 0:
            return None
        if i == 1:
            return [0, 20], [0]
        to = _turn_in([r, i - 1])
        return to, [node(to)]
    path = []
    for k in range(1, v + 1):
        if i + k >= len(ROUTES[r]):
            return [0, OUT], path + [-1]
        path.append(ROUTES[r][i + k])
    return _turn_in([r, i + v]), path


def pieces(state, c: str) -> list:
    pc = ((state or {}).get("pc") or {}).get(c)
    if isinstance(pc, list) and len(pc) == 4:
        return [list(m) for m in pc]
    return [[0, 0] for _ in range(4)]


def done(state, c: str) -> int:
    return sum(1 for m in pieces(state, c) if m[1] == OUT)


def head(room: dict, me: str):
    st = room.get("state") or {}
    last = st.get("last") or {}
    tail = ""
    if last:
        who = "나" if last.get("by") == me else "상대"
        if last.get("do") == "throw":
            tail = f"{who}: {NAMES.get(last.get('v'), '')}" + (" — 한 번 더" if (last.get("v") or 0) >= 4 else "")
        elif last.get("caught"):
            tail = f"{who}: 말 {len(last['caught'])}개 잡음 — 한 번 더"
        elif last.get("out"):
            tail = f"{who}: 말 {len(last.get('who') or [1])}개 났음"
        if last.get("lost"):
            tail += " · 움직일 말이 없어 버림"
    return ("● 먼저", f"{done(st, 'b')}/4 났음"), ("● 나중", f"{done(st, 'w')}/4 났음"), tail


class YutBoard(TableBoard):
    PANEL = 178
    TOSS_MS = 1050
    HOP_MS = 170

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(540, 350)
        self.pick = -1                         # 고른 윷(pend 번호)

    # ---- 자리
    def _geom(self):
        side = min(self.width() - self.PANEL - 16, self.height() - 12)
        pad = side * .085
        return side, (self.width() - self.PANEL - side) / 2, (self.height() - side) / 2, pad

    def spot(self, n: int) -> QPointF:
        side, ox, oy, pad = self._geom()
        x, y = SPOTS[n]
        return QPointF(ox + pad + x * (side - 2 * pad), oy + pad + y * (side - 2 * pad))

    def _r(self) -> float:
        return self._geom()[0] * .04

    def _panel_box(self) -> QRectF:
        h = min(self.height() - 8, 400)
        return QRectF(self.width() - self.PANEL + 2, (self.height() - h) / 2, self.PANEL - 8, h)

    def toss_box(self) -> QRectF:
        b = self._panel_box()
        return QRectF(b.x() + 12, b.y() + 128, b.width() - 24, 36)

    def chip_box(self, i: int) -> QRectF:
        b = self._panel_box()
        w = (b.width() - 24 - 12) / 3
        return QRectF(b.x() + 12 + (i % 3) * (w + 6), b.y() + 190 + (i // 3) * 32, w, 27)

    def home_spot(self, c: str, i: int) -> QPointF:
        """아직 안 나간 말 · 난 말이 놓이는 자리(오른쪽 판 아래)."""
        b = self._panel_box()
        y = b.bottom() - (26 if c == self.mine else 72)
        return QPointF(b.x() + 28 + i * 33, y)

    # ---- 고르기
    @property
    def pend(self) -> list:
        return list(self.state.get("pend") or [])

    @property
    def throws(self) -> int:
        return int(self.state.get("throws") or 0)

    def movable(self, k: int) -> list:
        """고른 윷으로 움직일 수 있는 내 말 번호."""
        pend = self.pend
        if not 0 <= k < len(pend):
            return []
        return [i for i, m in enumerate(pieces(self.state, self.mine)) if step(m, pend[k])]

    def changed(self):
        """쓸 수 있는 첫 윷을 골라 둔다."""
        self.pick = next((k for k in range(len(self.pend)) if self.movable(k)), -1)

    def set_room(self, room, mine, can):
        super().set_room(room, mine, can)
        if not 0 <= self.pick < len(self.pend) or not self.movable(self.pick):
            self.changed()

    def where(self, i: int) -> QPointF:
        """내 말 i 의 화면 자리."""
        m = pieces(self.state, self.mine)[i]
        n = node(m)
        return self.spot(n) if n >= 0 else self.home_spot(self.mine, i)

    def piece_at(self, pt):
        """그 자리의 움직일 수 있는 내 말 번호 — 없으면 None."""
        if pt is None or self.throws or self.pick < 0:
            return None
        reach = self._r() * 1.5
        for i in self.movable(self.pick):
            q = self.where(i)
            if math.hypot(q.x() - pt.x(), q.y() - pt.y()) <= max(reach, 15):
                return i
        return None

    def mouseReleaseEvent(self, ev):
        if ev.button() != Qt.LeftButton or not self.ready:
            return
        pt = ev.position()
        if self.throws:
            if self.toss_box().contains(pt):
                self.act(do="throw")
            return
        for k in range(len(self.pend)):
            if self.chip_box(k).contains(pt):
                if self.movable(k):
                    self.pick = k
                    self.update()
                return
        i = self.piece_at(pt)
        if i is not None:
            self.act(do="move", k=self.pick, n=i)

    def begin(self, last):
        if last.get("do") == "throw":
            return self.TOSS_MS
        path = last.get("path") or []
        return self.HOP_MS * len(path) + (380 if last.get("caught") else 90) if path else 0

    # ---- 그리기
    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        side, ox, oy, pad = self._geom()
        p.setPen(QPen(QColor(pal.YUT_LINE), 2))
        p.setBrush(QColor(pal.YUT_BOARD))
        p.drawRoundedRect(QRectF(ox, oy, side, side), 14, 14)
        p.setPen(QPen(QColor(pal.YUT_LINE), 1.6))
        for a, b in ((0, 5), (5, 10), (10, 15), (15, 0), (5, 15), (10, 0)):
            p.drawLine(self.spot(a), self.spot(b))
        r = self._r()
        for n in SPOTS:
            q = self.spot(n)
            p.setPen(QPen(QColor(pal.YUT_LINE), 1.8))
            p.setBrush(QColor(pal.CARD_FACE))
            if n in BIG:
                p.drawEllipse(q, r * 1.35, r * 1.35)
                p.drawEllipse(q, r * 1.0, r * 1.0)
            else:
                p.drawEllipse(q, r * .78, r * .78)
        q = self.spot(0)
        self.words(p, QRectF(q.x() - 40, q.y() - r * .8, 80, r * 1.6), "출발", r * .72, pal.YUT_LINE)
        self._panel(p)
        self._pieces(p, r)
        p.end()

    def _malls(self, p, at: QPointF, r: float, c: str, n: int = 1, ring: bool = False, a: float = 1.0):
        p.setOpacity(a)
        if ring:
            p.setPen(Qt.NoPen)
            p.setBrush(self.alpha(pal.OMOK_FX_GOLD, 235))
            p.drawEllipse(at, r * 1.34, r * 1.34)
        p.setPen(QPen(QColor(pal.OMOK_FX_TEXT), 1.6))
        p.setBrush(QColor(pal.SIDE_RED if c == "b" else pal.SIDE_BLUE))
        p.drawEllipse(at, r, r)
        if n > 1:
            self.words(p, QRectF(at.x() - r, at.y() - r, 2 * r, 2 * r), str(n), r * 1.15, pal.OMOK_FX_TEXT)
        p.setOpacity(1.0)

    def _pieces(self, p, r):
        last = self.last if self.animating else {}
        moving = last.get("do") == "move"
        st = self.old if moving else self.state
        hot = self.piece_at(self.mouse) if self.ready else None
        can = self.movable(self.pick) if self.ready and not self.throws else []
        for c in ("w", "b"):
            by, spots = c == last.get("by"), {}
            for i, m in enumerate(pieces(st, c)):
                n = node(m)
                if moving and by and i in (last.get("who") or []):
                    continue                                       # 움직이는 말은 아래에서
                if m[1] == OUT:
                    self._malls(p, self.home_spot(c, i), 11, c, a=.35)
                    q = self.home_spot(c, i)
                    self.words(p, QRectF(q.x() - 12, q.y() - 9, 24, 18), "✓", 13, pal.OMOK_FX_TEXT)
                elif n < 0:
                    self._malls(p, self.home_spot(c, i), 11, c, ring=c == self.mine and i in can)
                else:
                    spots.setdefault(n, []).append(i)
            for n, idx in spots.items():
                a = 1.0
                if moving and not by and n == (last.get("path") or [None])[-1] and last.get("caught"):
                    a = max(0.0, 1 - max(0.0, self.ms - self.HOP_MS * len(last["path"])) / 300)       # 잡혔다 — 사라진다
                self._malls(p, self.spot(n), r, c, len(idx), ring=c == self.mine and idx[0] in can, a=a)
        if moving:
            who, path = last.get("who") or [0], last.get("path") or []
            k = min(len(path) - 1, int(self.ms // self.HOP_MS))
            t = ease((self.ms - k * self.HOP_MS) / self.HOP_MS)
            start = last.get("from", -1)
            prev = path[k - 1] if k else start
            a = self.spot(prev) if prev >= 0 else self.home_spot(last.get("by"), who[0])
            z = self.spot(path[k]) if path[k] >= 0 else self.home_spot(last.get("by"), who[0])
            hop = math.sin(math.pi * min(1.0, t)) * r * .9
            at = QPointF(a.x() + (z.x() - a.x()) * t, a.y() + (z.y() - a.y()) * t - hop)
            self._malls(p, at, r * 1.08, last.get("by"), len(who))
        elif hot is not None:                                      # 여기로 간다 — 지나는 자리와 도착
            m = pieces(self.state, self.mine)[hot]
            to = step(m, self.pend[self.pick])
            if to:
                p.setPen(Qt.NoPen)
                p.setBrush(self.alpha(pal.OMOK_FX_GOLD, 190))
                for n in to[1][:-1]:
                    p.drawEllipse(self.spot(n), r * .3, r * .3)
                n = to[1][-1]
                if n >= 0:
                    p.setBrush(Qt.NoBrush)
                    p.setPen(QPen(QColor(pal.OMOK_LAST), 3.4))
                    p.drawEllipse(self.spot(n), r * 1.45, r * 1.45)
                else:
                    q = self.spot(0)
                    p.setBrush(QColor(pal.OMOK_LAST))
                    box = QRectF(q.x() - 34, q.y() - r - 30, 62, 24)
                    p.drawRoundedRect(box, 7, 7)
                    self.words(p, box, "나기!", 14, pal.OMOK_FX_TEXT)

    def _sticks(self, p, box: QRectF, sticks, rolling: float):
        """윷가락 넷 — rolling 0~1 이면 구르는 중(1 = 멈춤)."""
        w, gap = box.width() * .145, box.width() * .1
        x0 = box.x() + (box.width() - 4 * w - 3 * gap) / 2
        for i in range(4):
            face = sticks[i]
            dy, turn = 0.0, 0.0
            if rolling < 1:
                beat = int(rolling * 9) + i
                face = (beat * 7 + i * 3) % 2 if rolling < .82 else sticks[i]
                dy = -math.sin(math.pi * rolling) * box.height() * .22
                turn = (1 - rolling) * (160 + 50 * i) * (1 if i % 2 else -1)
            p.save()
            p.translate(x0 + i * (w + gap) + w / 2, box.center().y() + dy)
            p.rotate(turn)
            q = QRectF(-w / 2, -box.height() / 2, w, box.height())
            p.setPen(QPen(QColor(pal.YUT_LINE), 1.4))
            p.setBrush(QColor(pal.YUT_FLAT if face else pal.YUT_ROUND))
            p.drawRoundedRect(q, w * .45, w * .45)
            if face and i == 0:                                    # 빽도 표시
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(pal.SIDE_RED))
                p.drawEllipse(QPointF(0, 0), w * .2, w * .2)
            elif not face:
                p.setPen(QPen(QColor(pal.YUT_FLAT), 1.6))
                for y in (-.26, 0, .26):
                    d, cy = w * .2, y * q.height()
                    p.drawLine(QPointF(-d, cy - d), QPointF(d, cy + d))
                    p.drawLine(QPointF(-d, cy + d), QPointF(d, cy - d))
            p.restore()

    def _panel(self, p):
        b = self._panel_box()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(pal.BIL_RAIL))
        p.drawRoundedRect(b, 12, 12)
        last = self.state.get("last") or {}
        tossing = self.animating and self.last.get("do") == "throw"
        roll = min(1.0, self.ms / 760) if tossing else 1.0
        shown = last if last.get("do") == "throw" else {}
        if shown:
            self._keep = (list(shown.get("sticks") or [1, 1, 1, 1]), shown.get("v"))
        elif not last:
            self._keep = None
        keep = getattr(self, "_keep", None)
        p.save()
        p.setClipRect(b)
        self._sticks(p, QRectF(b.x() + 14, b.y() + 14, b.width() - 28, 74), keep[0] if keep else [1, 1, 1, 1], roll)
        p.restore()
        if keep and roll >= 1:
            v = keep[1]
            self.words(p, QRectF(b.x(), b.y() + 92, b.width(), 32),
                       NAMES.get(v, "") + (" — 한 번 더!" if (v or 0) >= 4 else ""), 21, pal.OMOK_FX_GOLD)
        toss = self.toss_box()
        on = self.ready and self.throws > 0
        p.setPen(QPen(QColor(pal.BIL_DIAMOND), 1))
        hot = on and self.mouse is not None and toss.contains(self.mouse)
        p.setBrush(QColor(pal.OMOK_FX_GOLD) if on else self.alpha(pal.OMOK_FX_SHADE, 90))
        p.drawRoundedRect(toss.adjusted(-2, -2, 2, 2) if hot else toss, 9, 9)
        self.words(p, toss, "윷 던지기" if on else "상대 차례" if not self.can else "말을 고르세요" if self.ready else "…",
                   15, pal.OMOK_LINE if on else pal.BIL_DIAMOND)
        pend = [] if tossing and roll < 1 else self.pend
        self.words(p, QRectF(b.x() + 12, b.y() + 168, b.width() - 24, 20),
                   "쓸 윷 — 눌러서 고르기" if self.can and len(pend) > 1 and not self.throws else "쓸 윷" if pend else "",
                   12, pal.BIL_DIAMOND, bold=False, flags=Qt.AlignLeft | Qt.AlignVCenter)
        for k, v in enumerate(pend[:9]):
            box, sel = self.chip_box(k), k == self.pick and self.can and not self.throws
            p.setPen(QPen(QColor(pal.OMOK_FX_GOLD if sel else pal.BIL_DIAMOND), 2.4 if sel else 1))
            p.setBrush(QColor(pal.YUT_LINE) if sel else self.alpha(pal.OMOK_FX_SHADE, 110))
            p.drawRoundedRect(box, 7, 7)
            self.words(p, box, NAMES.get(v, "?"), 14, pal.OMOK_FX_GOLD if sel else pal.BIL_DIAMOND)
        for c in ("b", "w"):
            q = self.home_spot(c, 0)
            self.words(p, QRectF(q.x() - 14, q.y() - 32, b.width() - 24, 18), "내 말" if c == self.mine else "상대 말",
                       12, pal.BIL_DIAMOND, bold=False, flags=Qt.AlignLeft | Qt.AlignVCenter)
