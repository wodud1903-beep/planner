"""고객 이력 타임라인.

한 고객에게 지금까지 무슨 일이 있었는지 한 화면에 모아 보여준다.

두 가지를 합쳐 보여준다.
  - **자동 이력**: 계약일·출고일·안내멘트 발송·만기 예정일처럼 시트와 앱이
    이미 알고 있는 것들. 저장하지 않고 열 때마다 만들므로 항상 최신이다.
  - **직접 메모**: '오늘 통화함 — 보증금 문의' 같이 사람이 남기는 기록.
    customer_notes.json 에 고객ID 기준으로 저장하고 다른 PC 와도 동기화한다.

고객ID(시트 U열, 숨김)로 묶기 때문에 고객명이나 순번을 바꿔도 이력이 끊기지 않는다.
"""

from __future__ import annotations

from datetime import date

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMessageBox, QPushButton, QVBoxLayout,
)

from html import escape as _html_escape

from . import config, sheets, theme


def _esc(v) -> str:
    """시트 글을 화면 글(HTML)에 넣을 때 — 이름에 '<' 가 있어도 깨지지 않게(v1.64.3)."""
    return _html_escape(str(v if v is not None else ""))


# ---------------------------------------------------------------------------
# 메모 지우기 — '지웠다' 표식을 남긴다
#
# 메모 파일은 동기화 때 양쪽 목록을 **합친다**(다른 PC·폰에서 단 메모를 잃지 않게).
# 그래서 그냥 빼면 다른 쪽에 남아 있던 같은 메모가 합쳐지며 되살아났다.
# 지울 때는 표식({… "del": 1})을 더하고, 표식과 짝이 맞는 메모는 안 보인다.
# 표식도 합쳐지므로 PC·폰 어디서 지워도 모두에게서 사라진다.
#
# v1.82 — 메모마다 적은 때(at, UTC 1/1000초)를 붙이고, 표식은 **어느 메모인지**(of = 그 메모의 at)를 적는다.
# 예전 표식은 날짜와 글만 견줘서, 같은 날 "부재중" 을 두 번 적고 하나를 지우면 둘 다 사라지고
# 그날 다시 적어도 안 보였다. (폰 웹 web/js/notes.js 도 같은 규칙)
# ---------------------------------------------------------------------------
def _hides(d: dict, n: dict) -> bool:
    """표식 d 가 메모 n 을 지운 것인가."""
    if (str(d.get("date", "")) != str(n.get("date", ""))
            or str(d.get("text", "")) != str(n.get("text", ""))):
        return False
    at = str(n.get("at") or "")
    if d.get("of"):
        return at == str(d["of"])
    if at:
        return False                          # 옛 표식은 옛 메모(적은 때 없음)에만
    return "time" not in d or str(d.get("time") or "") == str(n.get("time") or "")


def visible_notes(notes: list) -> list[tuple[int, dict]]:
    """보일 메모 [(원래 자리, 메모)] — 지운 표식과 그 짝은 뺀다."""
    dead = [n for n in (notes or []) if isinstance(n, dict) and n.get("del")]
    return [(i, n) for i, n in enumerate(notes or [])
            if isinstance(n, dict) and not n.get("del")
            and not any(_hides(d, n) for d in dead)]


def new_note(text: str, now=None) -> dict:
    """지금 적은 메모 한 건."""
    from datetime import datetime
    from . import itemsync
    now = now or datetime.now()
    return {"date": now.strftime("%Y-%m-%d"), "text": text, "time": now.strftime("%H:%M"), "at": itemsync.now()}


def delete_note(notes: list, idx: int) -> list:
    """idx 의 메모를 지운 목록(표식 포함)."""
    out = list(notes or [])
    n = out.pop(idx)
    mark = {"date": n.get("date", ""), "text": n.get("text", ""), "time": n.get("time", ""), "del": 1}
    if n.get("at"):
        mark["of"] = n["at"]
    out.append(mark)
    return out


def revive_notes(cur: list, point: list) -> list:
    """백업 시점(point)에 보이던 메모를 지금 목록에 되살린다 — 그 뒤에 적은 메모는 그대로 둔다.
    지운 표식이 다른 PC 에 남아 있어도 다시 사라지지 않게, 되살린 메모에는 새 때를 붙인다."""
    from . import itemsync

    def key(n):
        return (str(n.get("date", "")), str(n.get("time") or ""), str(n.get("text", "")))
    out = list(cur or [])
    left: dict = {}
    for _i, n in visible_notes(out):
        left[key(n)] = left.get(key(n), 0) + 1
    base = itemsync.now()
    for i, (_i, n) in enumerate(visible_notes(point)):
        k = key(n)
        if left.get(k, 0) > 0:
            left[k] -= 1
            continue
        out.append({**n, "at": f"{base[:-1]}{i:03d}Z"})
    return out


def _auto_events(cr, ment_sent: bool) -> list[tuple]:
    """시트에서 파생되는 이력. [(날짜|None, 분류, 내용)]

    만기는 **실제로 출고된 계약** 에만 붙인다(진행현황 '출고' + 출고일 기재).
    발주만 하고 취소한 건까지 만기가 뜨면 재계약 대상이 아닌 고객이 섞인다.
    """
    out = []
    d = sheets.parse_date(cr.get("contract_date"))
    if d:
        out.append((d, "계약", f"계약(발주) — {cr.get('finance')} {cr.get('model')}".strip()))
    d = sheets.parse_date(cr.get("deliver_date"))
    if d:
        out.append((d, "출고", "차량 출고"))
        if ment_sent:
            out.append((d, "안내", "고객안내멘트 발송함"))
    st = (cr.get("status") or "").strip()
    if st.startswith("출고") and sheets.parse_date(cr.get("deliver_date")):
        exp = sheets.expiry_date(cr)
        if exp:
            n = sheets.contract_months(cr.get("terms"))
            left = (exp - date.today()).days
            tail = (f"D-{left}" if left > 0 else
                    ("오늘" if left == 0 else f"{-left}일 지남"))
            out.append((exp, "만기", f"계약 만기 예정 ({n}개월, {tail})"))
    return out


class CustomerHistoryDialog(QDialog):
    """고객 한 명의 이력 + 메모."""

    # 이력 종류별 색. 브리핑·상단 현황과 같은 색 이름을 써서 테마를 따라간다.
    # (색을 박아 두면 밝은 화면에서 '만기' 가 2.5:1 까지 떨어져 안 읽혔다)
    CAT_TONES = {
        "계약": "violet", "출고": "green", "안내": "blue",
        "만기": "orange", "메모": None,       # 메모는 기본색
    }

    def __init__(self, cr, notes: list, ment_sent: bool, parent=None,
                 on_docs=None):
        super().__init__(parent)
        self.setWindowTitle(f"고객 이력 · {cr.get('customer')}")
        self.resize(560, 620)
        self._cr = cr
        self._notes = list(notes or [])
        self._ment_sent = ment_sent
        self._on_docs = on_docs

        root = QVBoxLayout(self)

        head = QLabel(
            f"<b style='font-size:15px;'>{_esc(cr.get('customer'))}</b><br>"
            f"<span style='color:{theme.c('subtext')};'>"
            f"{_esc(cr.get('finance'))} · {_esc(cr.get('model'))} · {_esc(cr.get('status'))}</span>")
        head.setWordWrap(True)
        root.addWidget(head)

        self.lst = QListWidget()
        self.lst.setAlternatingRowColors(True)
        # 한 줄이 너무 촘촘해 잘 안 읽힌다는 말씀에 맞춰 글자와 줄 높이를 키운다
        self.lst.setStyleSheet(
            "QListWidget { font-size: 12pt; }"
            "QListWidget::item { padding: 7px 4px; }")
        root.addWidget(self.lst, 1)

        # ---- 메모 추가 ----
        row = QHBoxLayout()
        self.ed = QLineEdit()
        self.ed.setPlaceholderText("메모를 입력하고 Enter (예: 통화함 — 보증금 문의)")
        self.ed.returnPressed.connect(self._add)
        btn_add = QPushButton("추가")
        btn_add.clicked.connect(self._add)
        row.addWidget(self.ed, 1)
        row.addWidget(btn_add)
        root.addLayout(row)

        row2 = QHBoxLayout()
        btn_del = QPushButton("선택한 메모 삭제")
        btn_del.clicked.connect(self._del)
        row2.addWidget(btn_del)
        if callable(self._on_docs):
            # 상담 내역을 보다가 곧바로 서류 진행을 확인하는 흐름이 잦다
            btn_docs = QPushButton("심사서류")
            btn_docs.clicked.connect(lambda: self._on_docs(self))
            row2.addWidget(btn_docs)
        btn_close = QPushButton("닫기")
        btn_close.clicked.connect(self.accept)
        row2.addStretch()
        row2.addWidget(btn_close)
        root.addLayout(row2)

        self._refresh()
        self.ed.setFocus()

    def _refresh(self):
        """자동 이력 + 메모를 시간 역순으로 합쳐 다시 그린다."""
        auto = _auto_events(self._cr, self._ment_sent)
        # 만기는 앞으로 올 날짜라 시간 역순으로 두면 늘 맨 위를 차지한다.
        # 지나온 기록을 가리므로 목록에서 빼 두었다가 마지막 줄에 붙인다.
        expiry = [e for e in auto if e[1] == "만기"]
        items = [e for e in auto if e[1] != "만기"]
        for i, n in visible_notes(self._notes):
            d = sheets.parse_date(n.get("date", "")) or None
            # 폰에서 남긴 메모는 표시를 붙인다(밖에서 통화하고 바로 적은 것)
            text = n.get("text", "") + ("  📱" if n.get("via") == "web" else "")
            items.append((d, "메모", text, i))

        # 날짜 없는 항목은 맨 아래로
        items.sort(key=lambda t: (t[0] is not None, t[0] or date.min), reverse=True)
        items += expiry

        self.lst.clear()
        if not items:
            self.lst.addItem("아직 기록이 없습니다. 아래에 첫 메모를 남겨보세요.")
            return
        for it in items:
            d, cat, text = it[0], it[1], it[2]
            when = d.strftime("%Y-%m-%d") if d else "날짜 미상"
            li = QListWidgetItem(f"{when}   [{cat}]  {text}")
            tone = self.CAT_TONES.get(cat)
            if tone:
                from PySide6.QtGui import QColor
                li.setForeground(QColor(theme.strong(tone)))
            # 메모만 삭제 대상 — 자동 이력은 지울 수 없다
            li.setData(Qt.UserRole, it[3] if cat == "메모" else None)
            self.lst.addItem(li)

    def _add(self):
        t = self.ed.text().strip()
        if not t:
            return
        self._notes.append(new_note(t))
        self.ed.clear()
        self._refresh()

    def _del(self):
        li = self.lst.currentItem()
        idx = li.data(Qt.UserRole) if li else None
        if idx is None:
            QMessageBox.information(self, config.APP_NAME,
                                    "삭제할 메모를 고르세요.\n(자동 이력은 지울 수 없습니다)")
            return
        if QMessageBox.question(self, config.APP_NAME,
                                "이 메모를 지울까요?") != QMessageBox.Yes:
            return
        self._notes = delete_note(self._notes, idx)
        self._refresh()

    def notes(self) -> list:
        return list(self._notes)

    @classmethod
    def run(cls, cr, notes: list, ment_sent: bool, parent=None, on_docs=None):
        """반환: 바뀐 메모 목록 (창을 닫으면 항상 반영)."""
        d = cls(cr, notes, ment_sent, parent, on_docs)
        d.exec()
        return d.notes()
