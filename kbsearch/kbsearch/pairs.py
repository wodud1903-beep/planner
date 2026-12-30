"""같은 그림 찾기(v1.85) — 카드 30장(그림 15쌍). 두 장을 뒤집어 같으면 가져가고 한 번 더, 다르면 다시 덮고 차례가 넘어간다.

덮인 그림은 서버(games.ts pairs)만 안다 — 뒤집은 카드만 알려 주므로 PC 에서는 미리 볼 수 없다. 그림은 번호로 오고
FACES 에서 골라 그린다(판마다 40가지에서 15가지). 다른 그림이면 둘 다 잠깐(MISS_MS) 보여 준 뒤 덮는다.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen

from . import desk_palette as pal
from .table_board import TableBoard

COLS, ROWS = 6, 5
N = COLS * ROWS
# 윈도 10 의 기본 그림 글꼴(Segoe UI Emoji)에 다 있는 것만. 서버 PAIR_FACES(40)와 개수가 같아야 한다
FACES = ("🍎", "🍌", "🍇", "🍉", "🍓", "🍒", "🍑", "🥕", "🌽", "🍩", "🍔", "🍕", "🍦", "🎂", "☕", "🍺",
         "🐶", "🐱", "🐰", "🦊", "🐻", "🐼", "🐸", "🐵", "🐷", "🐥", "🐳", "🦋",
         "🚗", "🚌", "🚀", "⛵", "⚽", "🏀", "🎸", "🎈", "🎁", "⏰", "🌻", "🌈")
TIP = "카드를 두 장 뒤집어 같은 그림이면 가져가고 한 번 더 합니다 — 다르면 다시 덮입니다. 많이 모으면 이깁니다."


def head(room: dict, me: str):
    st = room.get("state") or {}
    sc = st.get("score") or {}
    last, tail = st.get("last") or {}, ""
    if last.get("done"):
        who = "나" if last.get("by") == me else "상대"
        tail = f"{who}: " + ("찾았습니다 — 한 번 더" if last.get("hit") else "다른 그림")
    left = N // 2 - int(sc.get("b") or 0) - int(sc.get("w") or 0)
    return (("● 먼저", f"{int(sc.get('b') or 0)}쌍"), ("● 나중", f"{int(sc.get('w') or 0)}쌍"),
            f"남은 {left}쌍" + (f"  ·  {tail}" if tail else ""))


class PairBoard(TableBoard):
    FLIP_MS = 240
    HIT_MS = 750
    MISS_MS = 1900

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(420, 340)

    def card_box(self, i: int) -> QRectF:
        gap = 8.0
        cw = min((self.width() - 16 - gap * (COLS - 1)) / COLS, (self.height() - 16 - gap * (ROWS - 1)) / ROWS * .95)
        ch = cw / .95
        ox = (self.width() - cw * COLS - gap * (COLS - 1)) / 2
        oy = (self.height() - ch * ROWS - gap * (ROWS - 1)) / 2
        return QRectF(ox + (i % COLS) * (cw + gap), oy + (i // COLS) * (ch + gap), cw, ch)

    def card_at(self, pt):
        if pt is None:
            return None
        return next((i for i in range(N) if self.card_box(i).contains(pt)), None)

    def closed(self, i) -> bool:
        own = self.state.get("own") or []
        return i is not None and not (own[i] if i < len(own) else "") and all(c[0] != i for c in self.state.get("open") or [])

    def mouseReleaseEvent(self, ev):
        i = self.card_at(ev.position())
        if ev.button() == Qt.LeftButton and self.ready and self.closed(i):
            self.act(i=i)

    def begin(self, last):
        if not last.get("cards"):
            return 0
        return self.FLIP_MS if not last.get("done") else self.HIT_MS if last.get("hit") else self.MISS_MS

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(pal.REV_CLOTH))
        a, z = self.card_box(0), self.card_box(N - 1)
        p.drawRoundedRect(QRectF(a.x() - 8, a.y() - 8, z.right() - a.x() + 16, z.bottom() - a.y() + 16), 12, 12)
        own, face = self.state.get("own") or [], self.state.get("face") or []
        up = {int(c[0]): int(c[1]) for c in self.state.get("open") or []}
        last = self.last if self.animating else {}
        cards = [(int(c[0]), int(c[1])) for c in last.get("cards") or []]
        hot = self.card_at(self.mouse) if self.ready else None
        for i in range(N):
            box, k, f, who = self.card_box(i), 1.0, up.get(i), own[i] if i < len(own) else ""
            if who:
                f = face[i]
            got = next((c for c in cards if c[0] == i), None)
            if got is not None:
                f, who = got[1], who if last.get("hit") and self.ms > self.FLIP_MS else ""
                if got == cards[-1] and self.ms < self.FLIP_MS:               # 방금 뒤집은 카드
                    t = self.ms / self.FLIP_MS
                    k = abs(1 - 2 * t)
                    f = f if t >= .5 else None
                left = self._ms - self.ms
                if last.get("done") and not last.get("hit") and left < self.FLIP_MS:       # 다르다 — 다시 덮는다
                    t = 1 - left / self.FLIP_MS
                    k = abs(1 - 2 * t)
                    f = f if t < .5 else None
            miss = bool(got) and last.get("done") and not last.get("hit") and self.ms > self.FLIP_MS
            self._card(p, box, max(.04, k), f, who, hot == i and self.closed(i), miss)
        p.end()

    def _card(self, p, box: QRectF, k: float, face, who: str, hot: bool, miss: bool):
        q = QRectF(box.center().x() - box.width() * k / 2, box.y(), box.width() * k, box.height())
        if hot:
            q.translate(0, -3)
        if face is None or not 0 <= face < len(FACES):
            p.setPen(QPen(QColor(pal.OMOK_FX_GOLD if hot else pal.CARD_BACK_LINE), 2.4 if hot else 1.4))
            p.setBrush(QColor(pal.CARD_BACK))
            p.drawRoundedRect(q, 8, 8)
            if k > .5:
                p.setPen(QPen(QColor(pal.CARD_BACK_LINE), 1.4))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(q.adjusted(6, 6, -6, -6), 5, 5)
                self.words(p, q, "?", box.height() * .36, pal.CARD_BACK_LINE)
            return
        col = {"b": pal.SIDE_RED, "w": pal.SIDE_BLUE}.get(who, pal.OMOK_LAST if miss else pal.CARD_EDGE)
        p.setPen(QPen(QColor(col), 3 if who or miss else 1.4))
        p.setBrush(QColor(pal.CARD_FACE))
        p.drawRoundedRect(q, 8, 8)
        p.save()
        p.setClipRect(q)
        p.setOpacity(.55 if who else 1.0)
        f = QFont(self.font())
        f.setFamilies(["Segoe UI Emoji", "Noto Color Emoji", "Apple Color Emoji", self.font().family()])
        f.setPixelSize(max(12, int(box.height() * .52)))
        p.setFont(f)
        p.setPen(QColor(pal.OMOK_LINE))
        p.drawText(box if k > .98 else q.adjusted(-40, 0, 40, 0), Qt.AlignCenter, FACES[face])
        p.restore()
        if who and k > .9:                                         # 가져간 사람 색 점
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(col))
            p.drawEllipse(QPointF(q.right() - 10, q.y() + 10), 4.5, 4.5)
