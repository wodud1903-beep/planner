"""고객 등록/수정 대화상자 (구글 시트 '미출고차량' 연동).

직접기재 항목만 입력받는다. 수식으로 자동 계산되는 항목
(순번·합계·고객센터 번호·사고접수연락처·고객안내멘트·등록완료)은 건드리지 않는다.

- 계약일/출고일: 달력에서 고르고, 시트 서식(2026. 8. 14)으로 저장
- 서류(견적서·등록증·계약확인서 등, v1.33): 여러 개 — Ctrl+V · 끌어다 놓기 · [파일 추가…]
  (customer_attach.CustomerFilesBox — 자료검색 첨부와 같은 부품)
- 고객안내멘트: 시트 R열 내용을 클립보드로 복사
"""

from __future__ import annotations

import threading
from typing import NamedTuple

from PySide6.QtCore import QDate, Qt, QSize, QTime, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDateEdit, QDialog, QFormLayout, QFrame, QHBoxLayout,
    QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QTextEdit,
    QVBoxLayout, QWidget,
)

from . import config, searchcombo, sheets
from .customer_attach import CustomerFilesBox, legacy_att
from .incentive_box import IncentiveBox


class MoneyEdit(QLineEdit):
    """금액 입력 — 타이핑하는 즉시 1,000 단위로 콤마를 넣어준다.

    시트 칸에 숫자가 아닌 글('미정' · '5,700만')이 있으면 숫자로 바꿔 채우지 않는다(v1.80) — 흐린 글로
    보여 주기만 하고, 손대지 않으면 시트 그대로 둔다. 예전엔 창을 열고 저장만 해도 지워지거나 값이 바뀌었다.
    """

    def __init__(self, text: str = "", parent=None):
        super().__init__(parent)
        self.setAlignment(Qt.AlignRight)
        self._guard = False
        self.touched = False                 # 사람이 직접 쳤나(set_sheet 로 채운 것은 아니다)
        self.note = ""
        self.textChanged.connect(self._reformat)
        self.textEdited.connect(self._mark)
        self.set_sheet(text)

    def _mark(self, _t: str):
        self.touched = True

    def set_sheet(self, text: str) -> None:
        """시트에 적힌 값을 그대로 보여 준다."""
        self.note = sheets.money_note(text)
        self.setPlaceholderText(f"시트에 적힌 글: {self.note}" if self.note else "0")
        self.setToolTip("숫자를 적으면 바뀌고, 비워 두면 시트에 적힌 글을 그대로 둡니다" if self.note else "")
        self.setText("" if self.note else sheets.fmt_money(text))

    def _reformat(self, _t: str):
        if self._guard:
            return
        self._guard = True
        try:
            raw = self.text()
            # 커서 뒤에 남은 '숫자 개수' 를 기준으로 위치를 복원한다
            tail_digits = sum(1 for ch in raw[self.cursorPosition():] if ch.isdigit())
            new = sheets.fmt_money(raw)
            if new != raw:
                self.setText(new)
                pos = len(new)
                seen = 0
                for i in range(len(new) - 1, -1, -1):
                    if new[i].isdigit():
                        seen += 1
                        if seen == tail_digits:
                            pos = i
                            break
                else:
                    pos = len(new) if tail_digits == 0 else pos
                self.setCursorPosition(max(0, min(pos, len(new))))
        finally:
            self._guard = False

    def value(self) -> str:
        return sheets.digits_only(self.text())


class _GrowText(QTextEdit):
    """글 칸 — 기본 키를 최소 키로(남는 높이는 받아 쓴다).

    QTextEdit 은 기본 키(약 190px)를 고집한다. 두 칸 배치(v1.35)의 오른쪽에 계약조건·내용·서류를
    쌓으면 그 키 때문에 창보다 길어져 스크롤이 생겼다. 키는 최소만 알리고, 창에 남는 높이가 있으면
    늘어난다(세로 Expanding)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def sizeHint(self):                 # noqa: N802 — Qt 이름 그대로
        sh = super().sizeHint()
        return QSize(sh.width(), max(self.minimumHeight(), 40))


class EditResult(NamedTuple):
    """창에서 정한 것(v1.80)."""
    values: dict            # 적을 값 — 등록이면 전부, 수정이면 **내가 바꾼 칸만**
    files: dict             # 서류(CustomerFilesBox.result)
    doc_cleared: bool       # S열 옛 견적서 그림을 뺐나
    base: dict              # 내가 보고 고친 값(그 사이 다른 곳에서 바뀌었는지 견줄 때)
    live: dict | None       # 창을 여는 동안 시트에서 다시 읽은 그 줄(sheets.read_live) — 못 읽었으면 None


class CustomerDialog(QDialog):
    _sig_live = Signal(object, str)              # (sheets.read_live 결과, 오류)

    #  key            라벨            위젯종류
    LAYOUT = [
        ("customer", "고객명 / 사업자", "line"),
        ("finance", "금융사", "combo"),
        ("model", "차종", "line"),
        ("price", "차량가격", "money"),
        ("fee", "금융수수료", "money"),
        ("incentive", "대리점 수당", "money"),
        ("channel", "특판 / 대리점", "combo"),
        ("contract_date", "계약일(발주)", "date"),
        ("deliver_date", "출고일", "date"),
        ("status", "진행현황", "combo"),
        ("terms", "계약조건", "text"),
        ("note", "내용", "text"),
        ("kind", "출고유형", "combo"),
        ("doc", "첨부 서류", "files"),
    ]

    # 시트에 아직 그 값이 안 쓰였어도 항상 고를 수 있어야 하는 항목.
    # 시트에서 뽑은 값(choices)보다 **앞에** 놓아, 새 시트로 시작해도
    # 매번 손으로 치지 않게 한다.
    FIXED_CHOICES = {
        "channel": ["특판", "대리점"],
        "status": ["출고", "취소", "발주", "진행보류"],
    }

    # 새 고객을 등록할 때 날짜칸의 '미정' 기본값.
    # 계약일은 오늘 적는 것이 보통이고(체크 해제 = 오늘 날짜),
    # 출고일은 아직 안 잡힌 것이 보통이다(체크 = 미정).
    # ⚠️ 기존 고객을 수정할 때는 쓰지 않는다 — 비어 있던 계약일이 창을 열었다
    #    저장하기만 해도 오늘 날짜로 채워진다.
    NEW_DATE_UNSET = {"contract_date": False, "deliver_date": True}

    # 이 창은 하루에도 여러 번 채워 넣는 화면이라 글자를 앱 기본(10pt)보다 키운다
    FONT_PT = 12

    # 두 칸 배치(v1.35) — 예전엔 한 줄로 길게 늘어서 스크롤해야 서류·내용에 닿았다.
    # 왼쪽은 숫자·날짜·고르기(짧은 칸), 오른쪽은 길게 쓰는 칸과 서류.
    RIGHT_TOP_KEYS = ("channel", "kind")         # 오른쪽 위 — 짧은 고르기 두 칸(왼쪽 키를 줄여 한 화면에)
    RIGHT_KEYS = ("terms", "note", "doc")
    TEXT_MIN_H = {"terms": 60, "note": 96}     # 남는 높이는 이 두 칸이 나눠 받는다
    SIZE = (1180, 790)              # 1536×864(노트북 125%) 화면에서도 스크롤 없이 — 화면이 작으면 그만큼 줄인다

    def __init__(self, caption: str, values: dict, choices: dict,
                 ment: str = "", parent=None, files: list | None = None, auth=None,
                 open_folder=None, live=None, files_ready: bool = True, draft: dict | None = None,
                 draft_files: list | None = None):
        super().__init__(parent)
        self.setWindowTitle(caption)
        w, h = self.SIZE
        scr = QGuiApplication.primaryScreen()
        if scr is not None:
            av = scr.availableGeometry()
            w, h = min(w, av.width() - 40), min(h, av.height() - 50)
        self.resize(w, h)
        self._open_folder = open_folder
        # 라벨·입력칸·드롭다운을 한꺼번에 키운다(창 전체에 걸어 두면 스크롤 안쪽
        # 위젯까지 따라온다). 단추는 기본 크기를 그대로 둔다.
        self.setStyleSheet(
            f"QLabel, QLineEdit, QComboBox, QTextEdit, QDateEdit, QCheckBox,"
            f" QSpinBox {{ font-size: {self.FONT_PT}pt; }}")
        self.widgets: dict = {}
        self._ment = ment or ""
        # 값이 하나도 안 넘어오면 '고객 등록' 이다
        self._is_new = not (values or {})

        root = QVBoxLayout(self)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        inner.setObjectName("dlgbody")
        inner.setAttribute(Qt.WA_StyledBackground, True)
        cols = QHBoxLayout(inner)
        cols.setSpacing(18)
        left_form = QFormLayout()
        right = QVBoxLayout()
        right_top = QFormLayout()
        right_form = QFormLayout()
        right_form.setRowWrapPolicy(QFormLayout.WrapAllRows)   # 긴 칸은 이름 위 · 칸 아래(넓게)
        right_form.setVerticalSpacing(4)
        right.addLayout(right_top)
        right.addLayout(right_form)
        cols.addLayout(left_form, 10)
        cols.addLayout(right, 11)

        for key, label, kind in self.LAYOUT:
            form = (right_form if key in self.RIGHT_KEYS
                    else right_top if key in self.RIGHT_TOP_KEYS else left_form)
            cur = (values or {}).get(key, "")
            if kind == "combo":
                w = QComboBox()
                w.addItem("")
                fixed = self.FIXED_CHOICES.get(key, [])
                for it in fixed:
                    w.addItem(it)
                for it in (choices or {}).get(key, []):
                    if it not in fixed:
                        w.addItem(it)
                # 초성/낱말 검색 — 목록에 없는 값(새 금융사 등)도 그대로 쓸 수 있게
                searchcombo.install(w, allow_free=True)
                w.setCurrentText(cur)
                form.addRow(label, w)
            elif kind == "date":
                # 달력에서 고르되, 아직 안 정해진 날짜(출고 전)는 '미정' 으로 비워둔다
                holder = QWidget()
                hl = QHBoxLayout(holder)
                hl.setContentsMargins(0, 0, 0, 0)
                de = QDateEdit()
                de.setCalendarPopup(True)
                de.setDisplayFormat("yyyy. M. d")
                d = sheets.parse_date(cur)
                de.setDate(QDate(d.year, d.month, d.day) if d else QDate.currentDate())
                chk = QCheckBox("미정")
                if self._is_new:
                    # 등록 창은 칸마다 기본값이 다르다 (계약일=오늘 / 출고일=미정)
                    chk.setChecked(self.NEW_DATE_UNSET.get(key, True))
                else:
                    chk.setChecked(d is None)  # 값이 없거나 못 읽으면 '미정'
                chk.toggled.connect(lambda on, e=de: e.setEnabled(not on))
                de.setEnabled(not chk.isChecked())
                # 앱이 못 읽는 형식(예: '8/14 예정')이 들어있으면, 사용자가 날짜를
                # 직접 건드리지 않는 한 그 칸을 건드리지 않는다.
                # (예전엔 '미정' 과 똑같이 취급해 저장 한 번에 날짜가 지워졌다)
                unreadable = bool(cur.strip()) and d is None
                de.dateChanged.connect(
                    lambda _v, h=holder: h.setProperty("touched", True))
                chk.toggled.connect(
                    lambda _v, h=holder: h.setProperty("touched", True))
                holder.setProperty("touched", False)
                holder.setProperty("unreadable", unreadable)
                hl.addWidget(de, 1)
                hl.addWidget(chk)
                w = (de, chk, holder)
                form.addRow(label, holder)
            elif kind == "files":
                # 시트 V열 목록 + (거기 없으면) S열 옛 견적서 그림을 맨 앞에
                fl = [dict(f) for f in (files or [])]
                old = legacy_att(cur)
                self._legacy_id = old["id"] if old else ""
                if old and old["id"] not in {f.get("id") for f in fl}:
                    fl.insert(0, old)
                w = CustomerFilesBox(fl, auth=auth)
                self.files_box = w
                form.addRow(label, w)
            elif kind == "money":
                w = MoneyEdit(cur)
                form.addRow(label, w)
                if key == "incentive":
                    # 수당계산기 탭으로 옮겨 다니지 않게, 바로 아래에 미니계산기를 둔다
                    self.inc_box = IncentiveBox()
                    self.inc_box.applied.connect(self._apply_incentive)
                    form.addRow("", self.inc_box)
            elif kind == "text":
                w = _GrowText()
                w.setMinimumHeight(self.TEXT_MIN_H.get(key, 64))
                w.setPlainText(cur)
                # Tab 으로 다음 입력창으로 넘어가게 (기본은 Tab 문자가 입력됨)
                w.setTabChangesFocus(True)
                # 계약조건도 그냥 손으로 적는다 — '골라서 넣기' 드롭다운은 뺐다
                form.addRow(label, w)
            else:
                w = QLineEdit()
                w.setText(cur)
                form.addRow(label, w)
            self.widgets[key] = (w, kind)

        scroll.setWidget(inner)
        root.addWidget(scroll, 1)

        # 미니계산기에 차량가격·차종을 물려 준다 (칸이 바뀌면 즉시 다시 계산)
        if hasattr(self, "inc_box"):
            price_w = self.widgets.get("price", (None, ""))[0]
            model_w = self.widgets.get("model", (None, ""))[0]
            if price_w is not None:
                price_w.textChanged.connect(
                    lambda _t, w=price_w: self.inc_box.set_price(w.value()))
                self.inc_box.set_price(price_w.value())
            if model_w is not None:
                model_w.textChanged.connect(self.inc_box.suggest_model)
                self.inc_box.suggest_model(model_w.text())

        # 고객안내멘트 복사 (시트 R열 — 자동 계산되는 값)
        mrow = QHBoxLayout()
        self.btn_copy_ment = QPushButton("고객안내멘트 복사")
        self.btn_copy_ment.clicked.connect(self._copy_ment)
        self.btn_copy_ment.setEnabled(bool(self._ment.strip()))
        mrow.addWidget(self.btn_copy_ment)
        # 이 고객의 '고객정보' 폴더(v1.35) — 탐색기(또는 드라이브)로 연다. 거기서 파일을
        # 이 창의 '첨부 서류' 칸으로 끌어 놓으면 된다.
        self.btn_folder = QPushButton("📁 고객정보 폴더")
        self.btn_folder.setToolTip("이 고객의 고객정보 폴더를 엽니다 — 파일을 '첨부 서류' 칸으로 끌어 놓을 수 있습니다")
        self.btn_folder.clicked.connect(self._on_folder)
        self.btn_folder.setVisible(open_folder is not None)
        mrow.addWidget(self.btn_folder)
        self.lbl_ment = QLabel(
            self._ment.strip().splitlines()[0][:48] + " …" if self._ment.strip()
            else "(저장 후 시트에서 자동 생성됩니다)")
        mrow.addWidget(self.lbl_ment, 1)
        root.addLayout(mrow)

        row = QHBoxLayout()
        self.lbl_live = QLabel("")               # 시트에서 방금 다시 읽은 결과(제-1)
        self.lbl_live.setWordWrap(True)
        self.lbl_live.setStyleSheet("font-size: 10pt;")
        row.addWidget(self.lbl_live, 1)
        ok = QPushButton("저장")
        ok.setDefault(True)
        ok.clicked.connect(self._ok)
        cancel = QPushButton("취소")
        cancel.clicked.connect(self.reject)
        row.addWidget(ok)
        row.addWidget(cancel)
        root.addLayout(row)

        # --- 무엇을 바꿨는지 견줄 기준(v1.80) — 창이 처음 보여 준 값
        self.base = {k: str((values or {}).get(k) or "") for k, _l, kind in self.LAYOUT if kind != "files"}
        self.live: dict | None = None
        self._first = self.values()
        if not files_ready:
            self.files_box.set_locked("서류 목록을 시트에서 읽는 중입니다 — 읽히면 넣고 뺄 수 있습니다")
        if draft:                                # 저장하지 못한 내용을 들고 다시 열었다
            for k, v in draft.items():
                self._put(k, v)
        if draft_files is not None:
            self.files_box.set_draft(draft_files)
        self._sig_live.connect(self._on_live)
        if live is not None:
            self._start_live(live)

    # ---- 시트에서 그 줄만 다시 읽기(제-1) ----
    def _start_live(self, reader) -> None:
        """창을 띄운 채 뒤에서 그 고객의 줄을 다시 읽는다 — 아침에 불러온 값으로 고치지 않게."""
        self.lbl_live.setText("시트에서 지금 값을 확인하는 중…")

        def worker():
            try:
                got, err = reader(), ""
            except Exception as e:
                got, err = None, (str(e).splitlines() or ["오류"])[0][:90]
            try:
                self._sig_live.emit(got, err)
            except RuntimeError:                 # 창을 이미 닫았다
                pass
        threading.Thread(target=worker, daemon=True).start()

    def _on_live(self, live, err: str) -> None:
        if live is None:
            self.lbl_live.setText(f"시트를 지금 읽지 못했습니다({err}) — 저장할 때 다시 확인합니다")
            if self.files_box._locked:
                self.files_box.set_locked("서류 목록을 읽지 못했습니다 — 잠시 뒤 창을 다시 열면 넣고 뺄 수 있습니다")
            return
        self.live = live
        now, cur = live["values"], self.values()
        filled, mine = [], []
        for key, label, kind in self.LAYOUT:
            if kind == "files" or key not in now or sheets.same_value(key, now[key], self.base.get(key, "")):
                continue
            if key in self._changed_keys(cur):   # 내가 이미 고친 칸 — 건드리지 않는다(저장할 때 묻는다)
                mine.append(f"{label}: {now[key] or '빈칸'}")
                continue
            self.base[key] = now[key]
            self._put(key, now[key])
            filled.append(label)
        self._first.update({k: v for k, v in self.values().items() if k not in self._changed_keys(cur)})
        for k in list(self._first):              # 못 읽는 날짜로 바뀌었으면 values() 에서 빠진다
            if k not in self.values():
                self._first.pop(k)
        files_new = self.files_box.apply_live(sheets.files_from(live["files_cell"], live["uid"]))
        if self.files_box._locked:
            self.files_box.set_locked("")
        hm = QTime.currentTime().toString("HH:mm")
        parts = []
        if filled or files_new:
            parts.append("다른 곳에서 바뀐 것을 새로 채웠습니다: " + ", ".join(filled + (["첨부 서류"] if files_new else [])))
        if mine:
            parts.append("고치는 사이 시트가 바뀌었습니다 — " + " · ".join(mine))
        self.lbl_live.setText(f"{hm} 시트 기준" + (" · " + " / ".join(parts) if parts else ""))

    def _put(self, key: str, v: str) -> None:
        """그 칸에 시트 값을 채운다(사람이 친 것으로 치지 않는다)."""
        w, kind = self.widgets.get(key, (None, ""))
        if w is None or kind == "files":
            return
        if kind == "combo":
            w.setCurrentText(v)
        elif kind == "money":
            w.set_sheet(v)
        elif kind == "date":
            de, chk, holder = w
            d = sheets.parse_date(v)
            if d:
                de.setDate(QDate(d.year, d.month, d.day))
            chk.setChecked(d is None)
            holder.setProperty("unreadable", bool(v.strip()) and d is None)
            holder.setProperty("touched", False)
        elif kind == "text":
            w.setPlainText(v)
        else:
            w.setText(v)

    def _changed_keys(self, cur: dict | None = None) -> set:
        cur = self.values() if cur is None else cur
        out = {k for k, v in cur.items() if k not in self._first or v != self._first[k]}
        for k, (w, kind) in self.widgets.items():      # '미정' 같은 글을 일부러 지웠다(쳤다가 비움)
            if kind == "money" and w.note and w.touched:
                out.add(k)
        return out

    def changed(self) -> dict:
        """내가 바꾼 칸만 — {키: 적을 값}. 손대지 않은 칸은 보내지 않는다(시트 값 그대로)."""
        cur = self.values()
        return {k: cur[k] for k in cur if k in self._changed_keys(cur)}

    def _apply_incentive(self, amount: str):
        """미니계산기의 [적용] — 대리점 수당 칸에 넣는다."""
        w, _kind = self.widgets.get("incentive", (None, ""))
        if w is not None:
            w.setText(sheets.fmt_money(amount))

    def _on_folder(self):
        name = self.values().get("customer", "").strip()
        if not name:
            QMessageBox.information(self, config.APP_NAME, "고객명을 먼저 적어 주세요.")
            return
        if self._open_folder is not None:
            self._open_folder(name, self)

    def _copy_ment(self):
        QGuiApplication.clipboard().setText(self._ment)
        self.lbl_ment.setText("복사했습니다 ✅")

    def _ok(self):
        name = self.values().get("customer", "").strip()
        if not name:
            QMessageBox.information(self, config.APP_NAME, "고객명을 입력하세요.")
            return
        # 새로 넣은 서류부터 올린다 — 못 올리면 창을 닫지 않는다(넣은 것을 잃지 않게)
        if hasattr(self, "files_box") and not self.files_box.upload_pending(name):
            return
        self.accept()

    def values(self) -> dict:
        out = {}
        for key, (w, kind) in self.widgets.items():
            if kind == "combo":
                out[key] = w.currentText().strip()
            elif kind == "money":
                out[key] = w.value()          # 콤마 없는 숫자
            elif kind == "date":
                de, chk, holder = w
                if holder.property("unreadable") and not holder.property("touched"):
                    continue      # 못 읽은 원래 값을 그대로 둔다 (키를 안 넣는다)
                out[key] = "" if chk.isChecked() else sheets.fmt_date(de.date().toPython())
            elif kind in ("image", "files"):
                # 견적서/계약서(S열)는 여기서 절대 내보내지 않는다.
                # 표시값이 빈 문자열인 =IMAGE() 수식을 되돌려 써서 그림을 지웠었다.
                # 서류는 files_result(), S열 그림을 뺐는지는 doc_cleared() 로 따로 전달한다.
                continue
            elif kind == "text":
                out[key] = w.toPlainText().strip()
            else:
                out[key] = w.text().strip()
        return out

    def files_result(self) -> dict:
        """서류 — {files, changed, removed, renamed} (customer_attach.CustomerFilesBox.result)."""
        return self.files_box.result()

    def doc_cleared(self) -> bool:
        """S열 옛 견적서 그림을 서류 목록에서 뺐는지 — 그러면 S열도 비운다."""
        lid = getattr(self, "_legacy_id", "")
        return bool(lid) and lid not in {f["id"] for f in self.files_result()["files"]}

    @classmethod
    def run(cls, caption: str, values: dict, choices: dict, ment: str = "",
            parent=None, files: list | None = None, auth=None, open_folder=None,
            live=None, files_ready: bool = True, draft: dict | None = None,
            draft_files: list | None = None) -> EditResult | None:
        """창을 띄운다. 취소면 None.

        live: 그 고객의 줄을 다시 읽는 함수(작업 스레드에서 부른다) · files_ready: 서류 목록이 도착했나 ·
        draft · draft_files: 저장하지 못해 다시 여는 내용(내가 바꾼 칸 · 서류 목록)
        """
        d = cls(caption, values, choices, ment, parent, files=files, auth=auth,
                open_folder=open_folder, live=live, files_ready=files_ready, draft=draft,
                draft_files=draft_files)
        if d.exec() != QDialog.Accepted:
            return None
        return EditResult(d.values() if d._is_new else d.changed(), d.files_result(), d.doc_cleared(),
                          dict(d.base), d.live)
