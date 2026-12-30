"""리버시(v1.85) — 규칙(미리 보여 주기용) · 판. 정하는 것은 서버(games.ts reversi — 같은 셈, verify_v185_games 가 견준다).

8×8 판, 흑이 먼저. 상대 돌을 내 돌 사이(가로 · 세로 · 대각선)에 끼우면 뒤집힌다. 뒤집을 돌이 있는 자리에만 둘 수 있고,
둘 곳이 없으면 차례가 넘어간다. 둘 다 둘 곳이 없으면 끝 — 돌이 많은 쪽이 이긴다.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen

from . import desk_palette as pal
from .table_board import TableBoard, ease

N = 8
DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1))
TIP = "상대 돌을 내 돌 사이에 끼우면 뒤집힙니다 — 작은 점이 둘 수 있는 자리입니다. 마지막에 돌이 많으면 이깁니다."


def start() -> str:
    a = ["."] * (N * N)
    a[27] = a[36] = "w"
    a[28] = a[35] = "b"
    return "".join(a)


def flips(bd: str, x: int, y: int, c: str) -> list:
    """여기 두면 뒤집히는 칸 번호들(y*8+x). 없으면 못 두는 자리."""
    if bd[y * N + x] != ".":
        return []
    out = []
    for dx, dy in DIRS:
        line, px, py = [], x + dx, y + dy
        while 0 <= px < N and 0 <= py < N and bd[py * N + px] not in (".", c):
            line.append(py * N + px)
            px, py = px + dx, py + dy
        if line and 0 <= px < N and 0 <= py < N and bd[py * N + px] == c:
            out += line
    return out


def legal(bd: str, c: str) -> list:
    return [i for i in range(N * N) if flips(bd, i % N, i // N, c)]


def board_of(state) -> str:
    bd = (state or {}).get("board") if isinstance(state, dict) else ""
    return bd if isinstance(bd, str) and len(bd) == N * N else start()


def head(room: dict, me: str):
    """→ ((표시, 점수), (표시, 점수), 덧붙일 말)"""
    st = room.get("state") or {}
    bd = board_of(st)
    tail = ""
    if st.get("passed"):
        tail = ("내가" if st["passed"] == me else "상대가") + " 둘 곳이 없어 차례를 건너뛰었습니다"
    return ("● 흑", f"{bd.count('b')}개"), ("○ 백", f"{bd.count('w')}개"), tail


class ReversiBoard(TableBoard):
    FLIP_MS = 260
    WAVE_MS = 70                               # 놓은 자리에서 한 칸 멀어질 때마다 늦게 뒤집는다

    def _geom(self):
        side = min(self.width(), self.height()) - 28
        return side / N, (self.width() - side) / 2, (self.height() - side) / 2

    def cell_at(self, pt):
        if pt is None:
            return None
        c, ox, oy = self._geom()
        x, y = int((pt.x() - ox) // c), int((pt.y() - oy) // c)
        return (x, y) if 0 <= x < N and 0 <= y < N else None

    def center(self, x: int, y: int) -> QPointF:
        c, ox, oy = self._geom()
        return QPointF(ox + (x + .5) * c, oy + (y + .5) * c)

    def begin(self, last):
        try:
            far = max([max(abs(i % N - last["x"]), abs(i // N - last["y"])) for i in last["flips"]] or [0])
        except Exception:
            return 0
        return self.FLIP_MS + self.WAVE_MS * far

    def mouseReleaseEvent(self, ev):
        cell = self.cell_at(ev.position())
        if ev.button() == Qt.LeftButton and cell and self.ready and flips(board_of(self.state), *cell, self.mine):
            self.act(x=cell[0], y=cell[1])

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c, ox, oy = self._geom()
        side = c * N
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(pal.BIL_RAIL))
        p.drawRoundedRect(QRectF(ox - 12, oy - 12, side + 24, side + 24), 10, 10)
        p.setBrush(QColor(pal.REV_CLOTH))
        p.drawRect(QRectF(ox, oy, side, side))
        p.setPen(QPen(QColor(pal.REV_LINE), 1.4))
        for i in range(N + 1):
            p.drawLine(QPointF(ox + i * c, oy), QPointF(ox + i * c, oy + side))
            p.drawLine(QPointF(ox, oy + i * c), QPointF(ox + side, oy + i * c))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(pal.REV_LINE))
        for x, y in ((2, 2), (6, 2), (2, 6), (6, 6)):
            p.drawEllipse(QPointF(ox + x * c, oy + y * c), 3.2, 3.2)
        bd, r = board_of(self.state), c * 0.42
        last = self.last or self.state.get("last") or {}
        turning = set(last.get("flips") or []) if self.animating else set()
        for i, v in enumerate(bd):
            if v == ".":
                continue
            x, y = i % N, i // N
            k, col = 1.0, v
            if i in turning:                                    # 뒤집히는 중 — 얇아졌다가 색이 바뀌며 넓어진다
                far = max(abs(x - last["x"]), abs(y - last["y"]))
                t = max(0.0, min(1.0, (self.ms - self.WAVE_MS * far) / self.FLIP_MS))
                k = max(0.06, abs(1 - 2 * t))
                col = v if t >= .5 else ("w" if v == "b" else "b")
            elif self.animating and (x, y) == (last.get("x"), last.get("y")):
                k = -(0.6 + 0.4 * ease(self.ms / 160))          # 새로 놓은 돌 — 커지며
            self._stone(p, self.center(x, y), r, col, k)
        if last and "x" in last:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(pal.OMOK_LAST))
            p.drawEllipse(self.center(last["x"], last["y"]), r * .2, r * .2)
        if self.ready:
            hot = self.cell_at(self.mouse)
            for i in legal(bd, self.mine):
                x, y = i % N, i // N
                if hot == (x, y):
                    p.setOpacity(.55)
                    self._stone(p, self.center(x, y), r, self.mine, 1.0)
                    p.setOpacity(1.0)
                    p.setBrush(Qt.NoBrush)
                    p.setPen(QPen(QColor(pal.OMOK_FX_GOLD), 2.4))
                    for j in flips(bd, x, y, self.mine):         # 뒤집힐 돌들
                        p.drawEllipse(self.center(j % N, j // N), r, r)
                else:
                    p.setPen(Qt.NoPen)
                    p.setBrush(self.alpha(pal.OMOK_FX_GOLD, 170))
                    p.drawEllipse(self.center(x, y), c * .09, c * .09)
        p.end()

    @staticmethod
    def _stone(p, at, r, color, k):
        black = color == "b"
        p.setPen(QPen(QColor(pal.OMOK_BLACK_EDGE if black else pal.OMOK_WHITE_EDGE), 1))
        p.setBrush(QColor(pal.OMOK_BLACK if black else pal.OMOK_WHITE))
        if k < 0:
            p.drawEllipse(at, r * -k, r * -k)
        else:
            p.drawEllipse(at, r * k, r)
