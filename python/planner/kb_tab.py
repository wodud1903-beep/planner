"""자료검색 탭 — 전자약정·심사서류 같은 업무자료를 쳐서 바로 띄운다.

`신한 전자약정` 처럼 낱말로 쳐도 되고, `ㅅㅎ ㅈㅈㅇㅈ` 처럼 초성만 쳐도 된다.
왼쪽에서 자료를 고르면 오른쪽에 본문과 체크리스트가 뜨고, 버튼 한 번으로
클립보드에 복사된다.

회사 공통 자료(관리자만 편집)와 개인 메모를 함께 검색한다. 출처는 배지로 구분한다.
"""

from __future__ import annotations

import re
import threading
from html import escape as _esc

from PySide6.QtCore import QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPalette
from PySide6.QtWidgets import (
    QMenu,
    QAbstractItemView, QApplication, QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QSplitter, QStyle, QStyledItemDelegate,
    QStyleOptionViewItem, QTextBrowser, QTextEdit, QVBoxLayout, QWidget,
)

from . import busy, chips, config, crashlog, kb, kb_files, kb_marks, kb_shared, searchcombo, theme
from .clipfiles import file_mime
from .kb_attach import AttachList, AttachViewer
from .livesearch import LiveLineEdit

ALL_CATEGORY = "전체 분류"
HEAD_MARK = "■"          # 본문에서 '한 덩어리' 의 머리글을 나타내는 표시

# 덩어리 사이를 가르는 점선.
# Qt 의 서식 있는 글은 <hr> 의 dashed 를 무시하고 실선으로 그려 버린다(확인함).
# 그래서 글자로 점선을 만든다 — 어느 글꼴에서나 똑같이 보인다.
_DOTS = "- " * 26

# 주소 끝에 붙기 쉬운 문장부호는 뺀다 — 마침표·쉼표까지 링크에 들어가면 안 열린다
_URL_RE = re.compile(r"https?://[^\s<>\"']+")


def _badge(text: str, color: str, bg: str) -> str:
    return (f"<span style='background-color:{bg};color:{color};'>"
            f"&nbsp;{text}&nbsp;</span>")


def _same(a: dict, b: dict) -> bool:
    """두 자료가 사실상 같은 내용인가 (출처 표시 등은 빼고 본다)."""
    for k in ("category", "finance", "title", "tags"):
        if (a.get(k) or "").strip() != (b.get(k) or "").strip():
            return False
    if kb.norm_body(a.get("body", "")).strip() != kb.norm_body(b.get("body", "")).strip():
        return False
    # 첨부는 비교하지 않는다 — 기본 자료에는 첨부가 없어서, 첨부를 붙인 자료가
    # 전부 '내용이 다르다' 로 잡혀 덮어쓸지 묻게 된다(덮어써도 첨부는 남긴다).
    return [x.strip() for x in (a.get("checklist") or [])] == \
           [x.strip() for x in (b.get("checklist") or [])]


def _linkify(line: str) -> str:
    """한 줄을 HTML 로. 주소만 링크로 만들고 나머지는 그대로 이스케이프한다.

    통째로 이스케이프한 뒤 링크를 만들면 주소 안의 `&` 가 `&amp;` 로 바뀌어
    href 가 깨진다. 그래서 주소와 그 밖을 갈라서 따로 처리한다.
    """
    out, pos = [], 0
    for m in _URL_RE.finditer(line):
        out.append(_esc(line[pos:m.start()]))
        url = m.group(0).rstrip(".,);]")      # 문장 끝 부호는 링크에서 뺀다
        tail = m.group(0)[len(url):]
        href = _esc(url, quote=True)
        out.append(f'<a href="{href}">{_esc(url)}</a>')
        if tail:
            out.append(_esc(tail))
        pos = m.end()
    out.append(_esc(line[pos:]))
    return "".join(out)


def body_to_html(text: str) -> str:
    """본문 평문을 화면용 HTML 로.

    저장은 평문 그대로 둔다(시트에 들어가고 복사도 깨끗하다). 보기 좋게 만드는
    일은 그릴 때만 한다 — 그래야 사용자가 손으로 적은 자료에도 똑같이 걸린다.

      · `■ 머리글` 은 굵은 강조색으로, 그 **앞에 점선**을 그어 덩어리를 나눈다.
      · 주소는 눌러서 바로 열리는 링크로 바꾼다.
      · 머리글이 없는 글(고객에게 보내는 안내문)에는 선을 긋지 않는다.
    """
    txt, sub = theme.c("text"), theme.c("subtext")
    head = theme.strong("blue")
    out = [f"<div style='font-family:Malgun Gothic;color:{txt};font-size:13px;'>"]
    first_head = True
    for line in (text or "").split("\n"):
        if line.lstrip().startswith(HEAD_MARK):
            if not first_head:
                out.append(
                    f"<p style='margin:9px 0 4px 0;color:{sub};'>{_DOTS}</p>")
            first_head = False
            out.append(
                f"<p style='margin:6px 0 3px 0;font-size:14px;font-weight:bold;"
                f"color:{head};'>{_linkify(line.strip())}</p>")
        elif line.strip():
            out.append(f"<p style='margin:1px 0 1px 4px;'>{_linkify(line)}</p>")
        else:
            out.append("<p style='margin:4px 0;'>&nbsp;</p>")
    out.append("</div>")
    return "".join(out)


def sub_line(it: dict) -> str:
    """목록 둘째 줄 — 금융사 · 분류. 금융사가 제목과 같으면(캐피탈 자료) 빼서 같은 말이
    두 번 나오지 않게 한다(폰 웹 목록과 같은 규칙)."""
    fin = (it.get("finance") or "").strip()
    if fin == (it.get("title") or "").strip():
        fin = ""
    return " · ".join(x for x in (fin, (it.get("category") or "").strip()) if x)


class _ItemDelegate(QStyledItemDelegate):
    """자료 한 줄(v1.35) — 위: (★) 제목 · 아래: 금융사 · 분류(작게) · 오른쪽: 📎(첨부 있음).

    예전엔 제목만 보여서 어느 금융사 · 어느 분류 자료인지 열어 봐야 알았다."""

    PAD = 8

    def _fonts(self, base: QFont):
        title = QFont(base)
        title.setPointSizeF(max(10.0, base.pointSizeF()))
        title.setBold(True)
        sub = QFont(base)
        sub.setPointSizeF(max(8.0, base.pointSizeF() - 2.5))
        sub.setBold(False)
        sub.setWeight(QFont.Normal)
        return title, sub

    def sizeHint(self, option, index):
        f1, f2 = self._fonts(option.font)
        h = QFontMetrics(f1).height() + QFontMetrics(f2).height() + 14
        return QSize(120, h)

    def paint(self, p, option, index):
        it = index.data(Qt.UserRole) or {}
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        style = opt.widget.style() if opt.widget is not None else QApplication.style()
        style.drawControl(QStyle.CE_ItemViewItem, opt, p, opt.widget)
        sel = bool(opt.state & QStyle.State_Selected)
        # 고른 줄의 글자색은 테마의 선택 글자색으로 — 팔레트의 HighlightedText 는 스타일시트가 걸린 목록에서
        # 시스템 기본(흰색)으로 나와, 연한 선택 바탕(select_bg) 위에서 고른 자료의 제목이 안 보였다(v1.43).
        hi = QColor(theme.c("select_text"))
        f1, f2 = self._fonts(opt.font)
        m1, m2 = QFontMetrics(f1), QFontMetrics(f2)
        r = opt.rect.adjusted(self.PAD, 5, -self.PAD, -5)
        clip = bool(it.get("files"))
        right = r.right() - (22 if clip else 0)
        x = r.left()
        p.save()
        mark = kb_marks.mark_of(it)
        if mark:
            p.setFont(f1)
            p.setPen(hi if sel else QColor(theme.strong("orange") if mark == "★" else theme.c("subtext")))
            p.drawText(QRect(x, r.top(), 22, m1.height()), Qt.AlignLeft | Qt.AlignVCenter, mark)
            x += 22
        p.setFont(f1)
        p.setPen(hi if sel else opt.palette.color(QPalette.Text))
        title = str(it.get("title", ""))
        p.drawText(QRect(x, r.top(), max(10, right - x), m1.height()), Qt.AlignLeft | Qt.AlignVCenter,
                   m1.elidedText(title, Qt.ElideRight, max(10, right - x)))
        tag = {kb.SRC_MINE: "내 메모", kb.SRC_LOCAL: "내 계정에서 고침"}.get(it.get("source"), "")
        sub = sub_line(it)
        line2 = " · ".join(x2 for x2 in (sub, tag) if x2)
        p.setFont(f2)
        p.setPen(hi if sel else QColor(theme.c("subtext")))
        p.drawText(QRect(x, r.top() + m1.height() + 2, max(10, right - x), m2.height()),
                   Qt.AlignLeft | Qt.AlignVCenter, m2.elidedText(line2, Qt.ElideRight, max(10, right - x)))
        if clip:
            p.setFont(f1)
            p.drawText(QRect(right + 2, r.top(), 20, r.height()), Qt.AlignCenter, "📎")
        p.restore()


class _ResultList(QListWidget):
    """검색 결과 목록. 항목에 자료 dict 를 달아 둔다.

    줄 모양은 _ItemDelegate 가 그린다(제목 · 금융사·분류 · 📎). 줄의 글(text)은 예전처럼
    제목(+ 내 메모 표시)으로 둔다 — 찾기·검사가 그 글을 본다."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setItemDelegate(_ItemDelegate(self))
        self.setUniformItemSizes(True)

    def fill(self, items: list) -> None:
        self.clear()
        for it in items:
            text = it.get("title", "")
            if it.get("source") == kb.SRC_MINE:
                text += "   (내 메모)"
            elif it.get("source") == kb.SRC_LOCAL:
                text += "   (내 계정에서 고침)"
            li = QListWidgetItem(text)
            li.setData(Qt.UserRole, it)
            tip = " · ".join(x for x in (sub_line(it), "첨부 있음" if it.get("files") else "") if x)
            if tip:
                li.setToolTip(tip)
            self.addItem(li)

    def current_item_data(self):
        li = self.currentItem()
        return li.data(Qt.UserRole) if li else None


class KbView(QWidget):
    """검색창 + 결과 + 내용. 탭에서도, 빠른검색 창에서도 쓴다."""

    picked = Signal(dict)          # 자료를 골랐을 때(빠른검색이 쓴다)
    SEARCH_DELAY_MS = 120
    _sig_fetched = Signal(str, str, str)   # (첨부 id, PC 경로, 오류) — 받기 끝

    def __init__(self, parent=None, compact: bool = False):
        super().__init__(parent)
        self.items: list = []
        self._compact = compact
        self.auth = None               # 첨부를 받을 때 쓰는 구글 로그인(set_auth)
        self._inflight: set = set()    # 받는 중인 첨부 id
        self._errs: dict = {}          # id → 받기 실패 이유
        self._want_copy: list = []     # 받기가 끝나면 복사할 첨부(Ctrl+C 를 먼저 누른 경우)
        self._want_open = None         # 받기가 끝나면 크게 볼 첨부
        self._viewer = None            # 지금 열린 크게 보기 창
        self._sig_fetched.connect(self._on_fetched)

        v = QVBoxLayout(self)
        m = 0 if compact else 10
        v.setContentsMargins(m, m, m, m)
        v.setSpacing(8)

        top = QHBoxLayout()
        # 한글 마지막 글자(조합 중)까지 바로 찾는다 — livesearch.py 설명
        self.ed_find = LiveLineEdit()
        self.ed_find.setPlaceholderText(
            "찾을 내용을 치세요  —  예: 신한 전자약정 · 개인 심사서류")
        self.ed_find.setClearButtonEnabled(True)
        # 타자가 멎으면 한 번만 찾는다(120ms) — 폰 웹앱과 같은 방식. 한 글자마다
        # 목록·첨부를 다시 그리면 무거운 자료에서 타자가 밀렸다.
        self._find_timer = QTimer(self)
        self._find_timer.setSingleShot(True)
        self._find_timer.setInterval(self.SEARCH_DELAY_MS)
        self._find_timer.timeout.connect(self._refilter)
        self.ed_find.liveText.connect(lambda _t: self._find_timer.start())
        top.addWidget(self.ed_find, 1)
        v.addLayout(top)
        # 분류 — 드롭다운 대신 칩(v1.35). 건수는 지금 검색어로 찾은 것 중 그 분류의 수다.
        self.cat_chips = chips.ChipBar()
        self.cat_chips.picked.connect(lambda _k: self._refilter())
        v.addWidget(self.cat_chips)

        self.lst = _ResultList()
        # 왼쪽 자료 목록 글씨를 키운다 — 상담 중에 훑는 목록이라 잘 보여야 한다
        self.lst.setStyleSheet(
            "QListWidget { font-size: 12pt; }"
            "QListWidget::item { padding: 6px 4px; }")
        self.lst.currentRowChanged.connect(self._show)
        self.lst.itemActivated.connect(
            lambda _i: self.picked.emit(self.lst.current_item_data() or {}))

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(6)
        self.lbl_title = QLabel("")
        self.lbl_title.setWordWrap(True)
        trow = QHBoxLayout()
        trow.addWidget(self.lbl_title, 1)
        # 즐겨찾기(v1.35) — 누르면 이 자료가 목록 맨 위에 붙는다(★)
        self.btn_fav = QPushButton("☆ 즐겨찾기")
        self.btn_fav.setCheckable(True)
        self.btn_fav.setToolTip("즐겨찾기에 넣으면 검색어 없이 볼 때 목록 맨 위에 둡니다")
        self.btn_fav.clicked.connect(self._toggle_fav)
        trow.addWidget(self.btn_fav, 0, Qt.AlignTop)
        rv.addLayout(trow)
        # QTextBrowser 라야 주소를 눌러 브라우저로 넘길 수 있다.
        # QTextEdit 를 물려받았으므로 toPlainText()(본문 복사)는 그대로다.
        self.txt_body = QTextBrowser()
        self.txt_body.setReadOnly(True)
        self.txt_body.setOpenExternalLinks(True)
        rv.addWidget(self.txt_body, 3)
        # 체크리스트는 이 화면에 보여 주지 않는다(지점장 요청). 자료에는 그대로 남아
        # 고객관리 [서류] 의 체크 목록 재료로 쓰인다 — 편집 창의 칸도 그대로다.
        # 첨부(그림·PDF) — 골라서 Ctrl+C 또는 끌어서 카톡으로, 두 번 누르면 크게
        self.lbl_att_cap = QLabel("첨부")
        rv.addWidget(self.lbl_att_cap)
        self.lst_att = AttachList(self)
        self.lst_att.one_row()          # 한 줄 높이로 — 남는 자리는 본문 칸이 쓴다
        rv.addWidget(self.lst_att)
        brow = QHBoxLayout()
        self.btn_copy_body = QPushButton("본문 복사")
        self.btn_copy_body.clicked.connect(self._copy_body)
        self.btn_copy_att = QPushButton("첨부 복사")
        self.btn_copy_att.setToolTip(
            "고른 첨부(안 고르면 전부)를 복사합니다. 카카오톡 대화창에서 Ctrl+V 로 붙여 넣으세요.\n"
            "첨부를 끌어서 카톡 창에 놓아도 됩니다.")
        self.btn_copy_att.clicked.connect(lambda: self.copy_attachments())
        brow.addWidget(self.btn_copy_body)
        brow.addWidget(self.btn_copy_att)
        brow.addStretch()
        rv.addLayout(brow)

        split = QSplitter(Qt.Horizontal)
        split.addWidget(self.lst)
        split.addWidget(right)
        # 빠른검색(compact)은 내용(메모) 칸을 더 넓게 — 목록 1 : 내용 2 (지점장 요청, v1.28.2)
        split.setStretchFactor(0, 1 if compact else 2)
        split.setStretchFactor(1, 2 if compact else 3)
        self.split = split
        v.addWidget(split, 1)

        self.lbl_status = QLabel("")
        v.addWidget(self.lbl_status)

        self.reload()
        self.apply_theme()

    # ------------------------------------------------------------ 데이터
    def reload(self) -> None:
        """자료를 다시 읽어 목록을 그린다(계정·공통자료가 바뀌면 다시 부른다)."""
        self.items = kb.load_all()
        self._refilter()

    def _paint_cats(self, q: str) -> None:
        """분류 칩 — 지금 검색어로 찾은 것 중 분류마다 몇 건인지."""
        cats = kb.categories(self.items)
        hits = kb.search(self.items, q, "") if q.strip() else self.items
        counts = {}
        for it in hits:
            c = (it.get("category") or "").strip()
            if c:
                counts[c] = counts.get(c, 0) + 1
        cur = self.cat_chips.current
        shown = [c for c in cats if counts.get(c) or c == cur]
        self.cat_chips.set_items([(c, c, counts.get(c, 0)) for c in shown])
        # '전체' 칩의 건수는 분류 없는 자료까지 다 센 수로
        allb = self.cat_chips.buttons().get("")
        if allb is not None:
            allb.setText(f"전체 {len(hits)}")

    def _refilter(self, *_a) -> None:
        q = self.ed_find.live_text()
        self._paint_cats(q)
        cat = self.cat_chips.current
        found = kb.search(self.items, q, cat)
        if not q.strip() and not cat:
            found = kb_marks.arrange(found)       # 즐겨찾기 → 나머지(최근 본 자료는 v1.35.3 에서 뺐다)
        # ⚠️ 목록을 다시 채우는 동안에는 '고른 줄이 바뀜' 신호를 막는다. 안 막으면
        #    비우는 순간 '아무것도 안 고름' 이 와서 오른쪽(첨부 줄)을 비웠다가 다시
        #    채운다 — 검색할 때마다 첨부를 통째로 다시 그리던 이유다. 다 채운 뒤 한 번만 보여 준다.
        self.lst.blockSignals(True)
        try:
            self.lst.fill(found)
            if found:
                self.lst.setCurrentRow(0)
        finally:
            self.lst.blockSignals(False)
        self._show(self.lst.currentRow() if found else -1)
        n, total = len(found), len(self.items)
        self.lbl_status.setText(
            f"{n}건 찾음 (전체 {total}건)" if q.strip() or cat
            else f"전체 {total}건")

    def _toggle_fav(self) -> None:
        it = self.lst.current_item_data()
        if not it:
            return
        on = kb_marks.toggle_fav(it)
        self._paint_fav(it)
        self.lst.viewport().update()
        self.lbl_status.setText("즐겨찾기에 넣었습니다 ★ — 검색어 없이 볼 때 맨 위에 둡니다"
                                if on else "즐겨찾기에서 뺐습니다")

    def _paint_fav(self, it) -> None:
        on = bool(it) and kb_marks.is_fav(it)
        self.btn_fav.setEnabled(bool(it))
        self.btn_fav.setChecked(on)
        self.btn_fav.setText("★ 즐겨찾기" if on else "☆ 즐겨찾기")

    def _show(self, _row: int) -> None:
        it = self.lst.current_item_data()
        self._paint_fav(it)
        if not it:
            self.lbl_title.setText("")
            self.txt_body.clear()
            self.btn_copy_body.setEnabled(False)
            self._fill_attachments({})
            return
        # 금융사가 제목과 같으면(캐피탈 자료) 한 번만 보여 준다
        fin = it.get("finance", "")
        if fin.strip() == it.get("title", "").strip():
            fin = ""
        tail = " · ".join(x for x in (fin, it.get("category", "")) if x)
        src = kb.SRC_NAMES.get(it.get("source", ""), "")
        tone = {kb.SRC_MINE: "violet", kb.SRC_LOCAL: "orange"}.get(it.get("source"), "blue")
        col, bg = theme.strong(tone), theme.strong_bg(tone)
        self.lbl_title.setText(
            f"<b style='font-size:15px;'>{_esc(it.get('title', ''))}</b> &nbsp;"
            + (_badge(src, col, bg) if src else "")
            + (f"<br><span style='color:{theme.c('subtext')};'>{_esc(tail)}</span>"
               if tail else ""))
        self.txt_body.setHtml(body_to_html(it.get("body", "")))
        self.btn_copy_body.setEnabled(bool(it.get("body", "").strip()))
        self._fill_attachments(it)

    # ------------------------------------------------------------ 첨부
    def set_auth(self, auth) -> None:
        """첨부를 받을 때 쓸 구글 로그인(없어도 공개 첨부는 받는다)."""
        self.auth = auth

    @staticmethod
    def _att_key(it: dict) -> tuple:
        return (it.get("source", ""), it.get("title", ""),
                tuple((f.get("id"), f.get("name")) for f in (it.get("files") or [])))

    def _fill_attachments(self, it: dict) -> None:
        # ⚠️ 같은 자료면 줄을 다시 만들지 않는다. 검색어를 칠 때마다 첫 자료가 같아도
        #    첨부 줄을 갈아엎어서, 큰 그림이 붙은 자료에서 타자마다 멈칫했다.
        key = self._att_key(it)
        if key == getattr(self, "_att_shown", None) and self.lst_att.count() == len(key[2]):
            return
        self._att_shown = key
        files = [dict(f) for f in (it.get("files") or [])]
        for f in files:
            if f.get("id") in self._errs:
                f["_err"] = self._errs[f["id"]]
        self.lst_att.fill(files)
        on = bool(files)
        self.lbl_att_cap.setText(
            f"첨부 ({len(files)})  —  골라서 Ctrl+C 또는 끌어서 카톡으로 · 두 번 누르면 크게"
            if on else "첨부")
        self.lbl_att_cap.setVisible(on)
        self.lst_att.setVisible(on)
        self.btn_copy_att.setVisible(on)
        # 보자마자 받아 둔다 — 그림이 바로 보이고, Ctrl+C 를 기다리게 하지 않게
        for f in files:
            if not kb_files.cached(f) and f.get("id") not in self._errs:
                self._fetch_async(f)

    def _fetch_async(self, att: dict) -> None:
        fid = att.get("id", "")
        if not fid or fid in self._inflight:
            return
        self._inflight.add(fid)
        auth = self.auth

        def worker():
            try:
                p = kb_files.fetch(auth, att)
                self._sig_fetched.emit(fid, str(p), "")
            except Exception as e:
                self._sig_fetched.emit(fid, "", str(e).splitlines()[0][:120])
        threading.Thread(target=worker, daemon=True).start()

    def _on_fetched(self, fid: str, path: str, err: str) -> None:
        self._inflight.discard(fid)
        if err:
            self._errs[fid] = err
        self.lst_att.refresh(fid, err)
        if self._want_copy and not any(a.get("id") in self._inflight for a in self._want_copy):
            want, self._want_copy = self._want_copy, []
            # ⚠️ 하나라도 못 받았으면 여기서 멈춘다. 다시 copy_attachments 를 부르면
            #    또 받으러 가고, 또 실패하고… 끝없이 돈다.
            if any(not kb_files.cached(a) for a in want):
                self.lbl_status.setText("첨부를 받지 못해 복사하지 못했습니다"
                                        + (f": {err}" if err else "."))
            else:
                self.copy_attachments(want)
        if getattr(self, "_viewer", None) is not None:
            self._viewer.loaded(fid, err)    # 크게 보기 창이 그 첨부를 기다리고 있으면
        if self._want_open is not None and self._want_open.get("id") == fid:
            att, self._want_open = self._want_open, None
            if not err:
                self.open_attachment(att)
            else:
                self.lbl_status.setText("첨부를 받지 못했습니다: " + err)

    def attach_paths(self, atts: list) -> list:
        """카톡으로 보낼 PC 경로. 아직 안 받은 것은 받기를 시작하고 뺀다."""
        out, missing = [], 0
        for a in atts or []:
            p = kb_files.cached(a)
            if p:
                out.append(str(p))
            else:
                missing += 1
                self._errs.pop(a.get("id"), None)     # 다시 해 본다
                self._fetch_async(a)
        if missing and not out:
            self.lbl_status.setText("첨부를 받는 중입니다 — 잠시 뒤 다시 해 주세요.")
        return out

    def copy_attachments(self, atts: list | None = None) -> None:
        """고른 첨부(없으면 전부)를 클립보드에 — 카톡 대화창에서 Ctrl+V."""
        if atts is None:
            atts = self.lst_att.selected_atts() or self.lst_att.atts()
        if not atts:
            return
        if any(not kb_files.cached(a) for a in atts):
            # 아직 받는 중 — 다 받으면 그때 복사한다(누른 것을 잊지 않는다)
            self._want_copy = list(atts)
            for a in atts:
                if not kb_files.cached(a):
                    self._errs.pop(a.get("id"), None)
                    self._fetch_async(a)
            if not any(a.get("id") in self._inflight for a in atts):
                self._want_copy = []
                self.lbl_status.setText("첨부를 받지 못해 복사하지 못했습니다.")
                return
            self.lbl_status.setText("첨부를 받는 중입니다 — 받는 대로 복사합니다…")
            return
        paths = [str(kb_files.cached(a)) for a in atts]
        from PySide6.QtGui import QGuiApplication
        QGuiApplication.clipboard().setMimeData(file_mime(paths))
        what = atts[0].get("name", "") if len(atts) == 1 else f"첨부 {len(atts)}개"
        self.lbl_status.setText(f"{what} 복사됨 ✓  카카오톡에서 Ctrl+V 로 붙여 넣으세요.")

    def open_attachment(self, att: dict) -> None:
        """두 번 누르기 — 크게 보기(돌리기·PDF 장 넘기기) + [카톡으로 보내기]."""
        p = kb_files.cached(att)
        if not p:
            self._want_open = att
            self._errs.pop(att.get("id"), None)
            self._fetch_async(att)
            self.lbl_status.setText("첨부를 받는 중입니다…")
            return
        try:
            data = p.read_bytes()
        except OSError as e:
            self.lbl_status.setText("첨부를 열지 못했습니다: " + str(e))
            return
        crashlog.note(f"크게 보기 {att.get('name', '')} ({kb_files.size_text(len(data))})")
        # 이 자료의 첨부를 다 넘겨 준다 — 창을 닫지 않고 ← → 로 옆 첨부를 본다
        dlg = AttachViewer(att, data, parent=self, atts=self.lst_att.atts(),
                           fetch=self._fetch_async,
                           on_send_att=lambda a: self.copy_attachments([a]))
        del data
        # ⚠️ exec() 로 띄운 창에 WA_DeleteOnClose 를 두면 Qt 가 exec() **안에서** 창을 바로
        #    지운다(파이썬이 아직 그 창을 쥐고 있는 채로). 대신 닫은 뒤 deleteLater —
        #    이벤트가 다 끝난 다음에 없앤다. 닫을 때 그림·PDF 는 done() 이 먼저 놓는다.
        dlg.setAttribute(Qt.WA_DeleteOnClose, False)
        self._viewer = dlg              # 옆 첨부를 다 받으면 알려 주려고 잡아 둔다
        try:
            dlg.exec()
        finally:
            self._viewer = None
            dlg.deleteLater()

    def save_attachment_as(self, att: dict) -> None:
        """오른쪽 단추 [다른 이름으로 저장] — 바탕화면 등에 파일로 꺼내 둔다."""
        p = kb_files.cached(att)
        if not p:
            self._errs.pop(att.get("id"), None)
            self._fetch_async(att)
            self.lbl_status.setText("첨부를 받는 중입니다 — 잠시 뒤 다시 해 주세요.")
            return
        import os
        import shutil
        from PySide6.QtWidgets import QFileDialog
        dest, _f = QFileDialog.getSaveFileName(
            self, "다른 이름으로 저장",
            os.path.join(os.path.expanduser("~"), "Desktop", att.get("name", p.name)))
        if not dest:
            return
        try:
            shutil.copyfile(p, dest)
            self.lbl_status.setText(f"저장했습니다: {dest}")
        except OSError as e:
            self.lbl_status.setText("저장하지 못했습니다: " + str(e))

    # ------------------------------------------------------------ 복사
    def _copy(self, text: str, what: str) -> None:
        if not text.strip():
            return
        from PySide6.QtGui import QGuiApplication
        try:
            QGuiApplication.clipboard().setText(text)
            self.lbl_status.setText(f"{what} 복사됨 ✓")
        except Exception as e:
            self.lbl_status.setText("복사 실패: " + str(e))

    def _copy_body(self) -> None:
        it = self.lst.current_item_data() or {}
        self._copy(it.get("body", ""), "본문")

    def focus_search(self) -> None:
        self.ed_find.setFocus()
        self.ed_find.selectAll()

    def search_for(self, query: str) -> None:
        """다른 화면에서 넘어올 때 — 그 말로 찾아 첫 건을 펼친다.

        분류 거르개는 '전체' 로 되돌린다. 남아 있으면 찾는 자료가 그 분류가
        아닐 때 '0건' 만 뜨고 왜 그런지 알 수 없다.
        """
        self.cat_chips.set_current("")
        self.ed_find.setText(str(query or "").strip())
        self.flush_search()             # 넘어온 말은 기다리지 않고 바로 찾는다
        self.focus_search()

    def flush_search(self) -> None:
        """기다리는 검색이 있으면 지금 한다(Enter 를 바로 누른 경우 등)."""
        if self._find_timer.isActive():
            self._find_timer.stop()
            self._refilter()

    # ------------------------------------------------------------ 테마
    def apply_theme(self) -> None:
        self.lbl_status.setStyleSheet(f"color:{theme.c('subtext')};")
        self.lbl_att_cap.setStyleSheet(
            f"color:{theme.c('subtext')};font-weight:bold;")
        self._att_shown = None          # 테마가 바뀌면 PDF·받는 중 표시 색도 다시
        self._show(self.lst.currentRow())


def _file_ids(items: list) -> set:
    return {f.get("id") for it in (items or []) for f in (it.get("files") or [])
            if f.get("id")}


class KbTab(QWidget):
    """자료검색 탭 — 검색 화면 + [자료 편집]."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.account = ""
        self.on_changed = None          # 개인 메모를 고쳤을 때(동기화 예약)
        # 공통 자료를 고쳤을 때 — (처음 본 목록, 고친 목록, 창) → 시트에 적힌 목록 또는 None(못 올림 — 창이 남는다)
        self.on_push_shared = None
        self.on_refresh_shared = None   # 관리자가 편집을 열기 직전 — 시트의 공통 자료를 새로 받는다(v1.80)
        self.on_local_saved = None      # 내 계정에서만 고친 공통 자료를 저장했을 때(동기화 예약)

        v = QVBoxLayout(self)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(8)

        top = QHBoxLayout()
        self.lbl_title = QLabel("🔎 자료검색")
        top.addWidget(self.lbl_title)
        self.lbl_hint = QLabel(self.HINT)
        top.addWidget(self.lbl_hint)
        top.addStretch()
        self.btn_me = QPushButton("내 정보")
        self.btn_me.setToolTip("내 팩스·이름·연락처·이메일을 한 번 적어 두면, 회사 자료의 그 자리에 저절로 들어갑니다.")
        self.btn_me.clicked.connect(self._edit_me)
        top.addWidget(self.btn_me)
        self.btn_edit = QPushButton("자료 편집")
        self.btn_edit.clicked.connect(self._edit)
        top.addWidget(self.btn_edit)
        v.addLayout(top)

        self.view = KbView(compact=True)
        v.addWidget(self.view, 1)

        self.apply_theme()

    def set_account(self, email: str) -> None:
        self.account = email or ""

    HINT = "전자약정·심사서류를 미리 넣어 두고 바로 찾아 쓰세요."

    def show_note(self, text: str, tone: str = "ok", ms: int = 8000) -> None:
        """위 안내 줄에 잠깐 알린다(내 계정에 저장했는지 등 — v1.30). ms 뒤 원래 안내로."""
        col = {"ok": theme.c("status_ok"), "bad": theme.c("status_bad")}.get(tone, theme.c("subtext"))
        self.lbl_hint.setText(text)
        self.lbl_hint.setStyleSheet(f"color:{col};")
        self._note_seq = getattr(self, "_note_seq", 0) + 1
        seq = self._note_seq

        def back():
            if getattr(self, "_note_seq", 0) == seq:
                self.lbl_hint.setText(self.HINT)
                self.lbl_hint.setStyleSheet(f"color:{theme.c('subtext')};")
        QTimer.singleShot(ms, back)

    def set_auth(self, auth) -> None:
        """첨부를 올리고 받을 때 쓰는 구글 로그인."""
        self.view.set_auth(auth)

    def reload(self) -> None:
        self.view.reload()

    def focus_search(self) -> None:
        self.view.focus_search()

    def search_for(self, query: str) -> None:
        self.view.search_for(query)

    def _edit_me(self) -> None:
        """내 정보(v1.32) — 회사 자료의 {내 팩스} 같은 자리에 들어갈 값. 내 계정에 저장된다."""
        d = MeInfoDialog(kb.load_me(), self.account, self)
        if d.exec() != QDialog.Accepted:
            return
        try:
            kb.save_me(d.values())
        except Exception as e:
            QMessageBox.warning(self, config.APP_NAME, "내 정보 저장 실패:\n" + str(e))
            return
        self.view.reload()
        if callable(self.on_local_saved):
            self.on_local_saved()            # 그 자리에서 내 계정으로 올린다(고친 자료와 같은 길)

    def _edit(self) -> None:
        admin = config.is_kb_admin(self.account)
        auth = self.view.auth
        if admin and callable(self.on_refresh_shared):
            self.on_refresh_shared(self)
        before = _file_ids(kb.load_mine()) | (_file_ids(kb.load_shared()) if admin else set())
        # 보고 있던 자료가 바로 열리게(예전엔 늘 맨 위 자료부터 나왔다)
        got = KbEditDialog.run(self.account, self, auth=auth,
                               select=self.view.lst.current_item_data())
        if got is None:
            return
        shared, local, mine = got
        # 자료에서 뺀 첨부는 드라이브 휴지통으로(30일 안엔 되살릴 수 있다) — 뒤에서
        gone = before - _file_ids(mine) - (_file_ids(shared) if admin else set())
        if gone and auth is not None and auth.is_connected():
            threading.Thread(target=kb_files.trash, args=(auth, sorted(gone)),
                             daemon=True).start()
        # 이름을 바꾼 첨부는 드라이브의 파일 이름도 맞춘다(드라이브에서 찾아볼 때) — 뒤에서
        ren = [r for r in (getattr(KbEditDialog, "last_renamed", []) or []) if r[0] not in gone]
        KbEditDialog.last_renamed = []
        if ren and auth is not None and auth.is_connected():
            def _rename(pairs=ren):
                for fid, name in pairs:
                    kb_files.rename_remote(auth, fid, name)
            threading.Thread(target=_rename, daemon=True).start()
        try:
            kb.save_mine(mine)
        except Exception as e:
            QMessageBox.warning(self, config.APP_NAME, "메모 저장 실패:\n" + str(e))
        try:
            # 내 계정에서만 고친 회사 자료 — 그 자리에서 내 계정(kb_edits.json)으로 올린다(main_window)
            if kb.set_local(local) and callable(self.on_local_saved):
                self.on_local_saved()
        except Exception as e:
            QMessageBox.warning(self, config.APP_NAME, "내 계정 자료 저장 실패:\n" + str(e))
        if admin and not kb_shared.same_list(shared, kb.load_shared()):
            kb.save_shared(shared)          # 시트에는 편집 창이 이미 올렸다(KbEditDialog._ok) — 이 PC 에도 반영
        self.view.reload()
        if callable(self.on_changed):
            try:
                self.on_changed()
            except Exception:
                pass

    def apply_theme(self) -> None:
        self.lbl_title.setStyleSheet(
            f"color:{theme.c('text')};font-size:17px;font-weight:bold;")
        self.lbl_hint.setStyleSheet(f"color:{theme.c('subtext')};")
        self.view.apply_theme()


class QuickSearch(QDialog):
    """전역 단축키로 뜨는 빠른검색 창.

    다른 프로그램을 쓰던 중에도 뜨므로, 화면 한가운데 작게 띄우고
    Enter 로 본문을 복사한 뒤 곧바로 닫는다.
    """

    # 창 크기 — 예전 860×520 은 내용(메모) 칸이 작아 한눈에 보기 어려웠다(지점장 요청, v1.28.2).
    # 화면이 작으면 화면 안에 들어오게 줄인다.
    WIDTH, HEIGHT = 1120, 720
    LIST_SHARE = 0.34              # 왼쪽 목록 몫 — 나머지(약 2/3)는 내용(메모) 칸

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("업무자료 빠른검색")
        self.setWindowFlags(Qt.Dialog | Qt.WindowStaysOnTopHint)
        w, h = self.WIDTH, self.HEIGHT
        scr = QGuiApplication.primaryScreen()
        if scr is not None:
            av = scr.availableGeometry()
            w, h = min(w, int(av.width() * 0.92)), min(h, int(av.height() * 0.9))
        self.resize(w, h)
        self._placed = False

        v = QVBoxLayout(self)
        v.setContentsMargins(12, 12, 12, 12)
        self.view = KbView(compact=True)
        # 첨부를 받으려면 구글 로그인이 있어야 한다(없어도 공개 첨부는 받는다)
        self.view.set_auth(getattr(parent, "gauth", None))
        self.view.picked.connect(self._pick)
        v.addWidget(self.view, 1)
        left = int(w * self.LIST_SHARE)
        self.view.split.setSizes([left, max(1, w - left)])
        # 고객 · 프로모션에서도 찾는다(v1.35 — K4). main_window 가 extra_find 를 넣어 준다:
        #   extra_find(검색어) → [{"label", "sub", "run"}] — 누르면(Enter) 창을 닫고 run()
        self.extra_find = None
        self.lbl_extra = QLabel("고객 · 프로모션에서도 찾았습니다  (Tab 으로 옮겨 Enter — 고객은 창을 열고, 프로모션은 그 줄을 복사)")
        self.lbl_extra.setStyleSheet(f"color:{theme.c('subtext')};")
        v.addWidget(self.lbl_extra)
        self.lst_extra = QListWidget()
        self.lst_extra.setMaximumHeight(170)
        self.lst_extra.setStyleSheet("QListWidget { font-size: 11pt; } QListWidget::item { padding: 4px; }")
        self.lst_extra.itemActivated.connect(self._run_extra)
        v.addWidget(self.lst_extra)
        self.lbl_extra.hide()
        self.lst_extra.hide()
        self.view._find_timer.timeout.connect(self.refresh_extra)
        self.lbl = QLabel("Enter = 본문 복사 후 닫기   ·   Esc = 닫기")
        self.lbl.setStyleSheet(f"color:{theme.c('subtext')};")
        v.addWidget(self.lbl)

    def refresh_extra(self) -> None:
        q = (self.view.ed_find.live_text() or "").strip()
        got = []
        if q and callable(self.extra_find):
            try:
                got = self.extra_find(q) or []
            except Exception:
                got = []
        self.lst_extra.clear()
        for x in got:
            li = QListWidgetItem(x.get("label", "") + (f"     {x['sub']}" if x.get("sub") else ""))
            li.setData(Qt.UserRole, x)
            self.lst_extra.addItem(li)
        on = bool(got)
        self.lbl_extra.setVisible(on)
        self.lst_extra.setVisible(on)
        if on:
            self.lst_extra.setCurrentRow(0)

    def _run_extra(self, li=None) -> None:
        li = li or self.lst_extra.currentItem()
        x = li.data(Qt.UserRole) if li is not None else None
        if not x:
            return
        self.accept()
        run = x.get("run")
        if callable(run):
            QTimer.singleShot(0, run)

    def _pick(self, item: dict) -> None:
        self.view._copy_body()
        self.accept()

    def keyPressEvent(self, ev):
        if ev.key() in (Qt.Key_Return, Qt.Key_Enter):
            if self.lst_extra.hasFocus() and self.lst_extra.currentItem() is not None:
                self._run_extra()
                return
            self.view.flush_search()     # 치자마자 Enter 면 마지막 글자까지 찾은 뒤에
            self.refresh_extra()
            it = self.view.lst.current_item_data()
            if it:
                self._pick(it)
                return
            if self.lst_extra.count():   # 자료는 없고 고객·프로모션만 찾았으면 그 첫 줄
                self._run_extra(self.lst_extra.item(0))
                return
        super().keyPressEvent(ev)

    def popup(self) -> None:
        self.view.reload()
        if not self._placed:            # 처음 뜰 때 화면 한가운데(그 뒤로는 옮긴 자리 그대로)
            scr = QGuiApplication.primaryScreen()
            if scr is not None:
                g = self.frameGeometry()
                g.moveCenter(scr.availableGeometry().center())
                self.move(g.topLeft())
            self._placed = True
        self.show()
        self.raise_()
        self.activateWindow()
        self.view.focus_search()


class _BodyEdit(QTextEdit):
    """본문 칸. 글자는 글자로, **그림·파일을 붙이면 첨부로** 보낸다.

    네이버 메모처럼 쓰다가 Ctrl+V 하면 된다. 예전엔 그림을 붙이면 본문 안에
    보이지 않는 빈 글자(￼)로 섞여 들어가 저장할 때 사라졌다.

    ⚠️ 글자가 같이 들어 있으면 **글자가 먼저**다. 엑셀·워드에서 칸을 복사하면
       글자와 함께 그 모양을 찍은 그림도 실려 오는데, 그걸 첨부로 받으면
       붙여 넣으려던 글이 안 들어간다.
    """

    def __init__(self, on_files, parent=None):
        super().__init__(parent)
        self._on_files = on_files
        self.setAcceptRichText(False)

    @staticmethod
    def _local_files(md) -> bool:
        return md is not None and md.hasUrls() and any(u.isLocalFile() for u in md.urls())

    def canInsertFromMimeData(self, md):     # noqa: N802 — Qt 이름
        if self._local_files(md) or md.hasImage():
            return True
        return super().canInsertFromMimeData(md)

    def insertFromMimeData(self, md):        # noqa: N802
        if self._local_files(md):
            self._on_files(md)
            return
        if md.hasText() and md.text().strip():
            self.insertPlainText(md.text())
            return
        if md.hasImage():
            self._on_files(md)
            return
        super().insertFromMimeData(md)


class MeInfoDialog(QDialog):
    """내 정보 — 회사 자료의 {내 팩스} · {내 이름} · {내 연락처} · {내 이메일} 자리에 들어갈 값(v1.32)."""

    def __init__(self, me: dict, account: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("내 정보")
        self.setMinimumWidth(460)
        v = QVBoxLayout(self)
        lbl = QLabel("여기 한 번만 적어 두면, 회사 자료에서 '내 팩스' 같은 자리가 저절로 내 것으로 보입니다.\n"
                     "자료마다 고칠 필요가 없고, 회사가 자료를 새로 고쳐도 그대로입니다.\n"
                     + (f"내 구글 계정({account})에 저장되어 다른 PC·웹·업무자료검색에서도 같습니다."
                        if account else "구글 로그인하면 내 계정에 저장되어 다른 PC·웹에서도 같습니다."))
        lbl.setWordWrap(True)
        lbl.setStyleSheet(f"color:{theme.c('subtext')};")
        v.addWidget(lbl)
        self.eds = {}
        hints = {"fax": "예: 0504-123-4567", "name": "예: 홍길동 팀장", "phone": "예: 010-1234-5678",
                 "email": "예: me@example.com"}
        for key, label in kb.ME_FIELDS:
            row = QHBoxLayout()
            lb = QLabel("내 " + label)
            lb.setFixedWidth(84)
            ed = QLineEdit(str((me or {}).get(key) or ""))
            ed.setPlaceholderText(hints[key])
            ed.setMaxLength(80)
            row.addWidget(lb)
            row.addWidget(ed, 1)
            v.addLayout(row)
            self.eds[key] = ed
        note = QLabel("비워 둔 칸은 회사가 적어 둔 기본값으로 보입니다.")
        note.setStyleSheet(f"color:{theme.c('subtext')};")
        v.addWidget(note)
        brow = QHBoxLayout()
        brow.addStretch()
        ok = QPushButton("저장")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        cancel = QPushButton("취소")
        cancel.clicked.connect(self.reject)
        brow.addWidget(ok)
        brow.addWidget(cancel)
        v.addLayout(brow)

    def values(self) -> dict:
        return {k: ed.text().strip() for k, ed in self.eds.items()}


class KbEditDialog(QDialog):
    """자료 편집 — 공통(관리자) / 공통을 내 계정에서만 고침(로그인한 누구나 — v1.29) / 내 메모."""

    def __init__(self, account: str = "", parent=None, auth=None, select=None):
        super().__init__(parent)
        self.setWindowTitle("업무자료 편집")
        # 세로를 넉넉히 — 화면 높이의 90%(720~1040). 예전 720 은 본문 칸이 좁았다.
        try:
            scr = (parent.screen() if parent is not None else None) \
                or QGuiApplication.primaryScreen()
            av = scr.availableGeometry()
            self.resize(min(1000, av.width() - 40),
                        max(min(720, av.height() - 40), min(1040, int(av.height() * 0.9))))
        except Exception:
            self.resize(1000, 860)
        self.auth = auth
        self.account = (account or "").strip()
        self.admin = config.is_kb_admin(account)
        self.push_shared = getattr(parent, "on_push_shared", None)
        self._shared0 = [dict(x) for x in kb.load_shared()]     # 편집을 시작할 때 본 공통 자료(저장할 때 견준다)
        self.shared = kb_shared.tag(self._shared0)
        # 공통 자료를 내 계정에서만 고친 것 — 원본(_base)과 열쇠(_key)를 달고 있다
        self.local = [dict(x) for x in kb.local_view(self.shared)]
        self.mine = [dict(x) for x in kb.load_mine()]
        self._cur = -1
        self._cur_src = None            # 지금 편집칸에 띄운 자료의 묶음(_stash 가 쓴다)

        root = QVBoxLayout(self)

        srow = QHBoxLayout()
        srow.addWidget(QLabel("자료 묶음"))
        self.cmb_src = QComboBox()
        searchcombo.install(self.cmb_src)
        # 로그인한 계정이면 누구나(관리자도) 회사 공통 자료를 나에게 맞게 고쳐 쓴다(팩스번호 등).
        # 관리자가 아니면 늘 하던 대로 '내 메모' 가 먼저 — 보던 회사 자료로 열면 그 묶음으로 간다(select_item)
        can_local = bool(self.account) or any(x.get("_local") for x in self.local)
        if self.admin:
            self.cmb_src.addItem("회사 공통 (모든 직원이 봅니다)", kb.SRC_SHARED)
            if can_local:
                self.cmb_src.addItem("회사 공통 — 내 계정에서만 고침 (나만 보입니다)", kb.SRC_LOCAL)
        self.cmb_src.addItem("내 메모 (내 계정에서만)", kb.SRC_MINE)
        if can_local and not self.admin:
            self.cmb_src.addItem("회사 공통 — 내 계정에서만 고침 (나만 보입니다)", kb.SRC_LOCAL)
        self.cmb_src.currentIndexChanged.connect(self._switch)
        srow.addWidget(self.cmb_src, 1)
        root.addLayout(srow)

        if self.account:
            lbl = QLabel("'회사 공통 — 내 계정에서만 고침' 에서 팩스번호·내 연락처처럼 나만 다르게 쓸 것을 고치세요.\n"
                         "회사 원본과 다른 직원에게는 가지 않고, 내 구글 계정으로 내 다른 PC·업무자료검색에도 반영됩니다. "
                         "[회사 자료로 되돌리기] 를 누르면 회사 원본으로 돌아갑니다."
                         + ("" if self.admin else "\n(회사 공통 자료 자체는 관리자 계정에서만 고칩니다)"))
        else:
            lbl = QLabel("회사 공통 자료는 관리자 계정에서만 고칠 수 있습니다.\n"
                         "[설정] 에서 구글 로그인하면 회사 자료를 내 계정에서만 고쳐 쓸 수 있습니다(팩스번호 등).")
        lbl.setWordWrap(True)
        lbl.setStyleSheet(f"color:{theme.c('subtext')};")
        root.addWidget(lbl)

        body = QHBoxLayout()
        root.addLayout(body, 1)

        left = QVBoxLayout()
        self.lst = QListWidget()
        self.lst.currentRowChanged.connect(self._on_row)
        left.addWidget(self.lst, 1)
        lrow = QHBoxLayout()
        self.b_add = QPushButton("추가")
        self.b_add.clicked.connect(self._add)
        self.b_del = QPushButton("삭제")
        self.b_del.clicked.connect(self._del)
        lrow.addWidget(self.b_add)
        lrow.addWidget(self.b_del)
        left.addLayout(lrow)
        self.b_revert = QPushButton("회사 자료로 되돌리기")
        self.b_revert.setToolTip("내 계정에서 고친 것을 버리고 회사 원본으로 돌아갑니다.")
        self.b_revert.clicked.connect(lambda: self.revert())
        left.addWidget(self.b_revert)
        holder = QWidget()
        holder.setLayout(left)
        holder.setFixedWidth(240)
        body.addWidget(holder)

        right = QVBoxLayout()
        # 내 계정에서 고친 공통 자료의 안내(회사가 원본을 또 고침 · 원본이 없어짐)
        self.lbl_note = QLabel("")
        self.lbl_note.setWordWrap(True)
        self.lbl_note.setStyleSheet(f"color:{theme.strong('orange')};")
        self.lbl_note.hide()
        right.addWidget(self.lbl_note)
        r1 = QHBoxLayout()
        r1.addWidget(QLabel("분류"))
        self.cmb_cat = QComboBox()
        self.cmb_cat.addItem("")
        for c in kb.CATEGORIES:
            self.cmb_cat.addItem(c)
        searchcombo.install(self.cmb_cat, allow_free=True)
        self.cmb_cat.currentTextChanged.connect(self._touch)
        r1.addWidget(self.cmb_cat, 1)
        r1.addWidget(QLabel("금융사"))
        self.ed_fin = QLineEdit()
        self.ed_fin.setPlaceholderText("비우면 모든 금융사 공통")
        r1.addWidget(self.ed_fin, 1)
        right.addLayout(r1)

        right.addWidget(QLabel("제목"))
        self.ed_title = QLineEdit()
        self.ed_title.setPlaceholderText("예: 신한 전자약정")
        self.ed_title.textEdited.connect(self._title_edited)
        right.addWidget(self.ed_title)

        right.addWidget(QLabel("검색어(태그)"))
        self.ed_tags = QLineEdit()
        self.ed_tags.setPlaceholderText("띄어쓰기로 여러 개 — 예: 전자서명 모바일 약정")
        right.addWidget(self.ed_tags)

        brow_ = QHBoxLayout()
        brow_.addWidget(QLabel("본문"))
        brow_.addStretch()
        # {내 팩스} 같은 자리를 넣어 두면 보는 사람마다 자기 [내 정보] 값으로 보인다(v1.32)
        self.btn_me_slot = QPushButton("내 정보 자리 넣기 ▾")
        self.btn_me_slot.setToolTip(
            "본문의 커서 자리에 {내 팩스} 같은 자리를 넣습니다.\n"
            "보는 사람마다 자기 [내 정보] 값으로 바뀌어 보입니다.\n"
            "고른 글이 있으면 그 글이 '안 적은 사람에게 보일 기본값' 이 됩니다 — 예: {내 팩스|0504-214-5287}")
        m_ = QMenu(self.btn_me_slot)
        for _k, label in kb.ME_FIELDS:
            m_.addAction(f"내 {label}", lambda lb=label: self.insert_me_slot(lb))
        self.btn_me_slot.setMenu(m_)
        brow_.addWidget(self.btn_me_slot)
        right.addLayout(brow_)
        self.txt_body = _BodyEdit(self.drop_attachments)
        right.addWidget(self.txt_body, 5)       # 키운 세로는 대부분 본문이 받는다

        # 첨부(그림·PDF) — 본문 칸이나 여기서 Ctrl+V, 탐색기에서 끌어다 놓기
        self.lbl_att = QLabel("첨부 (그림·PDF) — 본문 칸에서 Ctrl+V 해도 여기로 들어옵니다")
        right.addWidget(self.lbl_att)
        arow = QHBoxLayout()
        self.lst_att = AttachList(self, editable=True)
        self.lst_att.setFixedHeight(184)
        arow.addWidget(self.lst_att, 1)
        abtn = QVBoxLayout()
        self.btn_att_paste = QPushButton("붙여넣기 (Ctrl+V)")
        self.btn_att_paste.clicked.connect(self.paste_attachments)
        self.btn_att_add = QPushButton("파일 추가…")
        self.btn_att_add.clicked.connect(self._add_files)
        self.btn_att_ren = QPushButton("이름 바꾸기")
        self.btn_att_ren.setToolTip("고른 첨부의 이름을 바꿉니다 (두 번 누르기 · F2 도 됩니다)")
        # 람다로 감싼다 — 단추가 넘기는 눌림 여부(False)를 새 이름으로 받으면 묻지도 않았다
        self.btn_att_ren.clicked.connect(lambda: self.rename_attachment())
        self.btn_att_del = QPushButton("빼기")
        self.btn_att_del.clicked.connect(self.remove_attachments)
        for b in (self.btn_att_paste, self.btn_att_add, self.btn_att_ren, self.btn_att_del):
            abtn.addWidget(b)
        abtn.addStretch()
        arow.addLayout(abtn)
        right.addLayout(arow)

        right.addWidget(QLabel("체크리스트 (한 줄에 하나)"))
        self.txt_check = QTextEdit()
        self.txt_check.setPlaceholderText("사업자등록증\n부가세과세표준증명원\n통장 사본")
        right.addWidget(self.txt_check, 2)
        body.addLayout(right, 1)

        hint = QLabel(
            "분류를 '심사서류' 로 하고 체크리스트를 적으면, 고객관리의 [서류] 에서\n"
            "그 목록을 그대로 불러 체크할 수 있습니다.")
        hint.setStyleSheet(f"color:{theme.c('subtext')};")
        root.addWidget(hint)

        brow = QHBoxLayout()
        self.btn_seed = QPushButton("기본 자료 불러오기")
        self.btn_seed.setToolTip(
            "앱에 들어 있는 기본 자료 중 목록에 없는 것만 덧붙입니다.\n"
            "이미 있는 제목은 건드리지 않습니다.")
        self.btn_seed.clicked.connect(self._add_seed)
        brow.addWidget(self.btn_seed)
        brow.addStretch()
        ok = QPushButton("저장")
        ok.setDefault(True)
        ok.clicked.connect(self._ok)
        cancel = QPushButton("취소")
        cancel.clicked.connect(self.reject)
        brow.addWidget(ok)
        brow.addWidget(cancel)
        root.addLayout(brow)

        self._fill()
        self._sync_seed_btn()
        self.select_item(select)
        self._stash()
        self._saved_shape = self._shape_all()

    # ---- 저장하지 않고 닫기(제-20) ----
    def _shape_all(self) -> list:
        """세 묶음의 지금 모양 — 바뀐 것이 있는지 견준다(아직 안 올린 첨부도 센다)."""
        return [[(kb_shared.shape(it), sum(1 for a in it.get("files") or [] if not a.get("id")))
                 for it in lst] for lst in (self.shared, self.local, self.mine)]

    def reject(self) -> None:
        """[취소] · Esc · X — 쓰던 내용이 있으면 한 번 묻는다."""
        self._stash()
        if self._shape_all() != self._saved_shape and QMessageBox.question(
                self, config.APP_NAME, "저장하지 않은 내용이 있습니다.\n저장하지 않고 닫을까요?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        super().reject()

    def select_item(self, item) -> bool:
        """그 자료를 골라 둔다(자료검색에서 보던 것). 못 찾으면 그대로(맨 위)."""
        if not item:
            return False
        src = item.get("source")
        i = self.cmb_src.findData(src)
        if i < 0 and src in (kb.SRC_SHARED, kb.SRC_LOCAL):
            # 관리자가 아니면 공통 자료는 '내 계정에서만' 묶음에서 고친다(관리자는 고른 쪽 그대로)
            src = kb.SRC_LOCAL if src == kb.SRC_SHARED else kb.SRC_SHARED
            i = self.cmb_src.findData(src)
        if i < 0:
            return False
        if i != self.cmb_src.currentIndex():
            self.cmb_src.setCurrentIndex(i)

        def key(x):
            return tuple((x.get(k) or "").strip() for k in ("title", "category", "finance"))

        want = key(item)
        lst = self._cur_list()
        row = next((k for k, x in enumerate(lst) if key(x) == want), -1)
        if row < 0:                     # 분류·금융사를 고친 직후 등 — 제목만으로
            row = next((k for k, x in enumerate(lst) if key(x)[0] == want[0]), -1)
        if row < 0:
            return False
        self.lst.setCurrentRow(row)
        self.lst.scrollToItem(self.lst.item(row), QAbstractItemView.PositionAtCenter)
        return True

    # ---- 묶음 ----
    def _list_of(self, src) -> list:
        return {kb.SRC_SHARED: self.shared, kb.SRC_LOCAL: self.local}.get(src, self.mine)

    def _cur_list(self) -> list:
        return self._list_of(self.cmb_src.currentData())

    def _is_local(self) -> bool:
        return self.cmb_src.currentData() == kb.SRC_LOCAL

    def _switch(self, _i: int) -> None:
        self._stash()                   # 바꾸기 전 묶음에 거둔다(_cur_src)
        self._cur = -1
        self._fill()
        self._sync_seed_btn()

    def _sync_seed_btn(self) -> None:
        """기본 자료는 회사 공통 묶음에만 넣는다(전 직원이 같은 것을 봐야 한다).

        '내 계정에서만' 묶음은 회사 자료를 고치기만 한다 — 더하거나 지우지 않는다.
        """
        on = self.cmb_src.currentData() == kb.SRC_SHARED
        self.btn_seed.setEnabled(on)
        if not on:
            self.btn_seed.setToolTip("기본 자료는 '회사 공통' 묶음에만 넣을 수 있습니다.")
        loc = self._is_local()
        self.b_add.setEnabled(not loc)
        self.b_del.setEnabled(not loc)
        self.b_add.setToolTip("새 자료는 '내 메모' 에 추가하세요." if loc else "")
        self.b_del.setToolTip("회사 공통 자료는 지울 수 없습니다 — 고친 것은 [회사 자료로 되돌리기]."
                              if loc else "")
        self.b_revert.setVisible(loc)

    def _row_text(self, it: dict) -> str:
        t = (it.get("title") or "").strip() or "(제목 없음)"
        if self._is_local() and self._changed(it):
            t += "  (내 계정에서 고침)"
        return t

    @staticmethod
    def _changed(it: dict) -> bool:
        """내 계정에서 고친 공통 자료가 원본과 다른가(원본이 없어졌으면 다르다).

        방금 붙여 아직 id 가 없는 첨부도 고친 것이다(kb.same 은 그런 첨부를 안 본다).
        """
        return (it.get("_base") is None or not kb.same(it, it["_base"])
                or any(not a.get("id") for a in it.get("files") or []))

    def _fill(self) -> None:
        self.lst.blockSignals(True)
        self.lst.clear()
        for it in self._cur_list():
            self.lst.addItem(self._row_text(it))
        self.lst.blockSignals(False)
        if self._cur_list():
            self.lst.setCurrentRow(0)
        else:
            self._on_row(-1)

    # ---- 편집 ----
    def _stash(self) -> None:
        # 편집칸이 띄운 묶음에 거둔다 — 묶음 콤보는 이미 바뀌었을 수 있다(예전엔 다른
        # 묶음의 같은 줄을 덮어썼다: 공통 2번째를 보다 내 메모로 바꾸면 메모 2번째가 바뀜)
        lst = self._list_of(self._cur_src)
        if 0 <= self._cur < len(lst):
            tags = {k: v for k, v in lst[self._cur].items() if k.startswith("_")}
            lst[self._cur] = {
                **tags,                 # 내 계정에서 고친 것의 원본·열쇠
                "category": self.cmb_cat.currentText().strip(),
                "finance": self.ed_fin.text().strip(),
                "title": self.ed_title.text().strip(),
                "tags": self.ed_tags.text().strip(),
                "body": kb.norm_body(self.txt_body.toPlainText()),
                "checklist": [c.strip() for c in
                              self.txt_check.toPlainText().splitlines() if c.strip()],
                # 첨부는 이 창의 줄(lst_att)이 들고 있다 — 아직 안 올린 것도 함께
                "files": self.lst_att.atts(),
            }

    def _on_row(self, row: int) -> None:
        prev, prev_src = self._cur, self._cur_src
        self._stash()
        if prev_src == self.cmb_src.currentData() and 0 <= prev < self.lst.count():
            self.lst.item(prev).setText(self._row_text(self._cur_list()[prev]))
        self._cur = row
        self._cur_src = self.cmb_src.currentData()
        lst = self._cur_list()
        on = 0 <= row < len(lst)
        it = lst[row] if on else {}
        self._show_note(it)
        self.cmb_cat.setCurrentText(it.get("category", ""))
        self.ed_fin.setText(it.get("finance", ""))
        self.ed_title.setText(it.get("title", ""))
        self.ed_tags.setText(it.get("tags", ""))
        # 편집창은 **평문 그대로** 보여 준다. 여기에 서식을 입히면
        # toPlainText() 로 거둘 때 점선·머리글 장식까지 본문에 섞여 저장된다.
        self.txt_body.setPlainText(it.get("body", ""))
        self.txt_check.setPlainText("\n".join(it.get("checklist") or []))
        self.lst_att.fill(list(it.get("files") or []))
        for w in (self.cmb_cat, self.ed_fin, self.ed_title, self.ed_tags,
                  self.txt_body, self.txt_check, self.lst_att,
                  self.btn_att_paste, self.btn_att_add, self.btn_att_ren, self.btn_att_del):
            w.setEnabled(on)

    def _touch(self, *_a) -> None:
        pass          # 값은 _stash 에서 한꺼번에 거둔다

    def insert_me_slot(self, label: str) -> None:
        """본문 커서 자리에 {내 팩스} 자리를 넣는다. 고른 글이 있으면 기본값으로 — {내 팩스|고른 글}."""
        if not self._editing():
            return
        cur = self.txt_body.textCursor()
        sel = cur.selectedText().replace("\u2029", " ").strip()
        ok_sel = sel and not any(ch in sel for ch in "{}|")
        cur.insertText("{내 " + label + ("|" + sel if ok_sel else "") + "}")
        self.txt_body.setFocus()

    def _show_note(self, it: dict) -> None:
        note = ""
        if self._is_local() and it.get("_orphan"):
            note = ("회사 자료에서 이 자료가 없어졌습니다(회사가 지웠거나 제목을 바꿨습니다). "
                    "내 계정에서 고친 것을 그대로 씁니다 — 필요 없으면 [회사 자료로 되돌리기] 로 지우세요.")
        elif self._is_local() and it.get("_stale"):
            note = ("회사에서 이 자료를 새로 고쳤습니다. 새 내용으로 바꾸려면 [회사 자료로 되돌리기] 를 "
                    "누른 뒤 팩스번호 등을 다시 고치세요. 지금 것을 그대로 쓰려면 이 자료를 띄운 채 [저장] 하세요.")
        self.lbl_note.setText(note)
        self.lbl_note.setVisible(bool(note))

    def revert(self, ask: bool = True) -> None:
        """'내 계정에서만' 묶음의 고른 자료를 회사 원본으로 되돌린다(원본이 없으면 지운다).

        ask=False 면 묻지 않는다(검사용).
        """
        if not self._is_local() or not self._editing():
            return
        self._stash()
        row = self._cur
        it = self.local[row]
        base = it.get("_base")
        if base is not None and not self._changed(it):
            QMessageBox.information(self, config.APP_NAME, "이미 회사 자료 그대로입니다.")
            return
        q = (f"'{it.get('title')}' 을(를) 회사 자료로 되돌릴까요?\n내 계정에서 고친 내용은 사라집니다."
             if base is not None else
             "회사 자료에 이 자료가 없습니다(회사가 지웠거나 제목을 바꿨습니다).\n"
             "내 계정에서 고친 것을 지울까요?")
        if ask and QMessageBox.question(self, config.APP_NAME, q) != QMessageBox.Yes:
            return
        if base is None:
            self.local.pop(row)
        else:
            self.local[row] = {**dict(base), "_key": it.get("_key"), "_base": base}
        self._cur = -1
        self._fill()
        if self.local:
            self.lst.setCurrentRow(min(row, len(self.local) - 1))

    def _title_edited(self, txt: str) -> None:
        if 0 <= self._cur < self.lst.count():
            it = dict(self._cur_list()[self._cur])
            it["title"] = txt
            self.lst.item(self._cur).setText(self._row_text(it))

    def _add(self) -> None:
        if self._is_local():
            return                      # 회사 자료는 고치기만 — 새 것은 내 메모에
        self._stash()
        self._cur_list().append(
            {"category": "", "finance": "", "title": "새 자료",
             "tags": "", "body": "", "checklist": []})
        self._cur = -1
        self._fill()
        self.lst.setCurrentRow(len(self._cur_list()) - 1)
        self.ed_title.setFocus()
        self.ed_title.selectAll()

    def _add_seed(self) -> None:
        """앱 기본 자료를 목록에 반영한다.

        없는 것은 덧붙이고, **제목은 같은데 내용이 다른 것은 덮어쓸지 물어본다.**
        예전엔 겹치는 제목을 무조건 건너뛰었는데, 그러면 앱에 새로 넣은 문구가
        이미 그 제목을 갖고 있는 PC 에는 영원히 도달하지 못했다(심사서류가
        옛 내용 그대로 남아 있던 이유).

        묻지 않고 덮어쓰지는 않는다 — 고쳐 쓰신 내용이 말없이 사라지면 안 된다.
        """
        if self.cmb_src.currentData() != kb.SRC_SHARED:
            return
        lst = self._cur_list()
        self._stash()
        cur = {(it.get("title") or "").strip(): i for i, it in enumerate(lst)}
        missing, differ = [], []
        for x in kb.SAMPLE:
            t = (x.get("title") or "").strip()
            i = cur.get(t)
            if i is None:
                missing.append(dict(x))
            elif not _same(lst[i], x):
                differ.append((i, dict(x)))

        if not missing and not differ:
            QMessageBox.information(self, config.APP_NAME,
                                    "기본 자료가 이미 모두 최신입니다.")
            return

        overwrite = False
        if differ:
            ans = QMessageBox.question(
                self, config.APP_NAME,
                f"제목이 같은데 내용이 다른 자료가 {len(differ)}건 있습니다.\n"
                f"({', '.join(x[1]['title'] for x in differ[:5])}"
                + (" 외" if len(differ) > 5 else "") + ")\n\n"
                "기본 내용으로 덮어쓸까요?\n"
                "[아니오] 를 누르면 없는 자료만 덧붙입니다.",
                QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel)
            if ans == QMessageBox.Cancel:
                return
            overwrite = ans == QMessageBox.Yes

        if overwrite:
            for i, x in differ:
                if lst[i].get("files"):       # 내용만 기본으로 — 붙여 둔 첨부는 그대로
                    x["files"] = lst[i]["files"]
                if kb_shared.KEY_TAG in lst[i]:
                    x[kb_shared.KEY_TAG] = lst[i][kb_shared.KEY_TAG]
                lst[i] = x
        lst.extend(missing)
        self._cur = -1
        self._fill()

        done = []
        if missing:
            done.append(f"{len(missing)}건 추가")
        if overwrite and differ:
            done.append(f"{len(differ)}건 덮어씀")
        QMessageBox.information(
            self, config.APP_NAME,
            (" · ".join(done) if done else "바뀐 것이 없습니다") + "\n"
            "[저장] 을 눌러야 실제로 반영됩니다.")

    def _del(self) -> None:
        if self._is_local():
            return                      # 되돌리기만 된다(revert)
        lst = self._cur_list()
        row = self.lst.currentRow()
        if not (0 <= row < len(lst)):
            return
        if QMessageBox.question(
                self, config.APP_NAME,
                f"'{lst[row].get('title')}' 자료를 지울까요?") != QMessageBox.Yes:
            return
        lst.pop(row)
        self._cur = -1
        self._fill()

    # ---- 첨부 ----
    def _editing(self) -> bool:
        return 0 <= self._cur < len(self._cur_list())

    def drop_attachments(self, md) -> None:
        """붙여넣기·끌어다 놓기로 들어온 그림·파일을 지금 자료의 첨부로."""
        if not self._editing():
            QMessageBox.information(self, config.APP_NAME, "먼저 왼쪽에서 자료를 고르세요.")
            return
        got, bad = kb_files.from_mime(md)
        # 같은 것을 두 번 붙이지 않는다 — 붙여 넣은 그림은 이름에 시각이 붙어
        # 이름으로는 못 가린다. 아직 안 올린 것은 **내용**으로, 올린 것은 이름·크기로 본다.
        import hashlib
        have = set()
        for a in self.lst_att.atts():
            if a.get("_data"):
                have.add(hashlib.sha1(a["_data"]).hexdigest())
            have.add((a.get("name"), int(a.get("size") or 0)))
        for name, data in got:
            if hashlib.sha1(data).hexdigest() in have or (name, len(data)) in have:
                continue
            have.add(hashlib.sha1(data).hexdigest())
            att = {"id": "", "name": name, "mime": kb_files.mime_of(name),
                   "size": len(data), "_data": data}
            items = self.lst_att.atts() + [att]
            self.lst_att.fill(items)
        if bad:
            QMessageBox.information(self, config.APP_NAME,
                                    "넣지 못한 것:\n" + "\n".join(bad[:10]))
        elif not got:
            QMessageBox.information(
                self, config.APP_NAME,
                "붙여 넣을 그림이나 PDF 가 없습니다.\n"
                "카카오톡·캡처에서 그림을 복사하거나, 탐색기에서 파일을 복사한 뒤 눌러 주세요.")

    def paste_attachments(self) -> None:
        from PySide6.QtGui import QGuiApplication
        self.drop_attachments(QGuiApplication.clipboard().mimeData())

    def _add_files(self) -> None:
        if not self._editing():
            return
        from PySide6.QtCore import QMimeData, QUrl
        from PySide6.QtWidgets import QFileDialog
        paths, _f = QFileDialog.getOpenFileNames(
            self, "첨부할 그림·PDF", "",
            "그림·PDF (*.png *.jpg *.jpeg *.gif *.webp *.bmp *.pdf)")
        if not paths:
            return
        md = QMimeData()
        md.setUrls([QUrl.fromLocalFile(p) for p in paths])
        self.drop_attachments(md)

    def remove_attachments(self) -> None:
        rows = set(self.lst_att.selected_rows())
        if not rows:
            return
        keep = [a for i, a in enumerate(self.lst_att.atts()) if i not in rows]
        self.lst_att.fill(keep)

    def rename_attachment(self, new_name: str | None = None) -> None:
        """고른 첨부 하나의 이름을 바꾼다. 확장자는 지킨다(kb_files.fix_name).

        올리기 전이면 그 이름으로 올라가고, 이미 올린 것이면 [저장] 때 드라이브의
        파일 이름도 같이 바꾼다. 카톡으로 보낼 때도 새 이름으로 간다.
        new_name 을 주면 묻지 않는다(검사용).
        """
        rows = self.lst_att.selected_rows()
        if not rows:
            li = self.lst_att.currentItem()
            rows = [self.lst_att.row(li)] if li is not None else []
        if len(rows) != 1:
            QMessageBox.information(self, config.APP_NAME, "이름을 바꿀 첨부를 하나 고르세요.")
            return
        atts = self.lst_att.atts()
        att = dict(atts[rows[0]])
        old = att.get("name", "")
        if not isinstance(new_name, str):
            import os
            from PySide6.QtWidgets import QInputDialog
            stem, ext = os.path.splitext(old)
            txt, okd = QInputDialog.getText(self, "첨부 이름 바꾸기",
                                            f"새 이름 (확장자 {ext} 는 그대로 둡니다):", text=stem)
            if not okd:
                return
            new_name = txt
        name = kb_files.fix_name(new_name, old)
        if not name or name == old:
            return
        if any(a.get("name") == name for i, a in enumerate(atts) if i != rows[0]):
            QMessageBox.information(self, config.APP_NAME, f"'{name}' 은(는) 이미 있습니다.")
            return
        att["name"] = name
        if att.get("id"):
            att.setdefault("_was", old)          # [저장] 때 드라이브·캐시 이름도 바꾼다
        atts[rows[0]] = att
        self.lst_att.fill(atts)
        self.lst_att.item(rows[0]).setSelected(True)

    def _pending(self) -> list:
        """아직 안 올린 첨부 → [(묶음 이름, 자료, 첨부)]."""
        out = []
        for src, lst in ((kb.SRC_SHARED, self.shared), (kb.SRC_LOCAL, self.local),
                         (kb.SRC_MINE, self.mine)):
            for it in lst:
                for att in it.get("files") or []:
                    if not att.get("id"):
                        out.append((src, it, att))
        return out

    def _upload_pending(self) -> bool:
        """[저장] 전에 새 첨부를 올린다. 다 됐으면 True.

        하나라도 실패하면 창을 닫지 않는다. 이미 올라간 것은 첨부 정보로 바뀌어 있어
        다시 누르면 남은 것만 올린다.
        """
        todo = self._pending()
        if not todo:
            return True
        if self.auth is None or not self.auth.is_connected():
            QMessageBox.warning(self, config.APP_NAME,
                                "첨부를 올리려면 구글 로그인이 필요합니다.\n[설정] 에서 로그인해 주세요.")
            return False
        if getattr(self, "_uploading", False):   # [저장] 을 두 번 눌렀다 — 두 번 올리지 않는다(v1.80)
            return False
        self._uploading = True
        prog = busy.progress("첨부를 구글 드라이브에 올리는 중…", self, len(todo))
        errors = []
        for n, (src, it, att) in enumerate(todo, 1):
            prog.setLabelText(f"첨부를 올리는 중… ({n}/{len(todo)})  {att.get('name', '')}")

            def work(a=att, pub=(src == kb.SRC_SHARED)):
                return kb_files.upload(self.auth, a["_data"], a["name"], pub)
            try:
                got = busy.wait(work)
                files = it.get("files") or []
                for i, a in enumerate(files):
                    if a is att:
                        files[i] = got
            except Exception as e:
                errors.append(str(e) or att.get("name", ""))
            prog.setValue(n)
        prog.finish()
        self._uploading = False
        if errors:
            QMessageBox.warning(self, config.APP_NAME,
                                "첨부를 올리지 못했습니다(저장하지 않았습니다):\n"
                                + "\n".join(errors[:6])
                                + "\n\n인터넷을 확인한 뒤 [저장] 을 다시 눌러 주세요."
                                  " 이미 올라간 것은 다시 올리지 않습니다.")
            # 줄을 다시 그린다(올라간 것은 이제 id 가 있다). _on_row 를 부르면 안 된다 —
            # 그건 먼저 화면의 옛 줄로 자료를 덮어써(_stash) 올라간 것을 잊게 만든다.
            if self._editing():
                self.lst_att.fill(list(self._cur_list()[self._cur].get("files") or []))
            return False
        return True

    def renamed(self) -> list:
        """이름을 바꾼 '이미 올린' 첨부 → [(id, 새 이름)]."""
        out = []
        # '내 계정에서만 고침' 묶음에 붙인 내 첨부도 이름을 바꿀 수 있다(v1.31.3 — 예전엔 빠져서
        # 받아 둔 파일·드라이브 이름이 옛 이름으로 남았다)
        for lst in (self.shared, self.local, self.mine):
            for it in lst:
                for a in it.get("files") or []:
                    if a.get("id") and a.get("_was") and a.get("_was") != a.get("name"):
                        out.append((a["id"], a["name"]))
        return out

    def _ok(self) -> None:
        self._stash()
        # 띄워 둔 자료의 '회사가 또 고침' 안내를 보고 저장했다 — 지금 것을 그대로 쓰겠다는 뜻
        if self._is_local() and self._editing() and self.local[self._cur].get("_stale"):
            self.local[self._cur]["_ack"] = True
        if not self._upload_pending():
            return
        # 받아 둔 파일도 새 이름으로 — 카톡에 새 이름으로 가고, 다시 받지 않는다
        for fid, name in self.renamed():
            kb_files.rename_cache({"id": fid, "name": name}, name)
        # 회사 공통 자료를 고쳤으면 여기서 시트에 올린다 — 못 올리면 창을 닫지 않는다(쓴 내용을 잃지 않게, v1.80)
        shared = [x for x in self.shared if (x.get("title") or "").strip()]
        if self.admin and callable(self.push_shared) and not kb_shared.same_list(self._shared0, shared):
            done = self.push_shared(self._shared0, shared, self)
            if done is None:
                return
            self.shared = [dict(x) for x in done]
            self._cur = -1                      # 목록이 바뀌었다 — 화면 줄로 덮어쓰지 않게
        self.accept()

    @classmethod
    def run(cls, account: str = "", parent=None, auth=None, select=None):
        """반환: (공통 목록, 내 계정에서만 고친 공통 목록, 내 메모 목록) 또는 None(취소).

        두 번째는 kb.set_local 에 그대로 넘긴다(꼬리표 _key·_base 를 달고 있다).

        select: 처음에 골라 둘 자료(자료검색에서 보던 것).
        이름을 바꾼 첨부는 KbTab 이 드라이브 이름도 바꿀 수 있게 `last_renamed` 에 남긴다.
        """
        d = cls(account, parent, auth=auth, select=select)
        if d.exec() != QDialog.Accepted:
            return None
        cls.last_renamed = d.renamed()
        return ([x for x in d.shared if (x.get("title") or "").strip()],
                list(d.local),
                [x for x in d.mine if (x.get("title") or "").strip()])

    last_renamed: list = []
