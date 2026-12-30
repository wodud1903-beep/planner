"""차종별 수당율 관리 창 — 설정에서 연다.

수당율은 제조사 정책에 따라 수시로 바뀐다. 프로그램을 새로 받지 않고도
직접 고칠 수 있어야 해서 별도 창으로 뺐다.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
    QPushButton, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from . import commission, config, theme


class _BrandTable(QWidget):
    def __init__(self, items: list, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(6, 6, 6, 6)

        self.tbl = QTableWidget(0, 3)
        self.tbl.setHorizontalHeaderLabels(["차종", "수당율 (%)", "화물차"])
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl.setSelectionMode(QAbstractItemView.SingleSelection)
        hh = self.tbl.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        self.tbl.setColumnWidth(1, 110)
        self.tbl.setColumnWidth(2, 80)
        v.addWidget(self.tbl, 1)

        row = QHBoxLayout()
        b_add = QPushButton("차종 추가")
        b_add.clicked.connect(self.add_row)
        b_del = QPushButton("선택 삭제")
        b_del.clicked.connect(self.del_row)
        row.addWidget(b_add)
        row.addWidget(b_del)
        row.addStretch()
        v.addLayout(row)

        self.set_items(items)

    def set_items(self, items: list):
        self.tbl.setRowCount(0)
        for name, rate, truck in (items or []):
            self._append(name, rate, truck)

    def _append(self, name: str, rate: float, truck: bool):
        r = self.tbl.rowCount()
        self.tbl.insertRow(r)
        self.tbl.setItem(r, 0, QTableWidgetItem(str(name)))
        it = QTableWidgetItem(f"{float(rate):g}")
        it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.tbl.setItem(r, 1, it)
        chk = QTableWidgetItem()
        chk.setFlags(chk.flags() | Qt.ItemIsUserCheckable)
        chk.setCheckState(Qt.Checked if truck else Qt.Unchecked)
        chk.setTextAlignment(Qt.AlignCenter)
        self.tbl.setItem(r, 2, chk)

    def add_row(self):
        self._append("새 차종", 5.0, False)
        self.tbl.scrollToBottom()
        self.tbl.setCurrentCell(self.tbl.rowCount() - 1, 0)
        self.tbl.editItem(self.tbl.item(self.tbl.rowCount() - 1, 0))

    def del_row(self):
        r = self.tbl.currentRow()
        if r >= 0:
            self.tbl.removeRow(r)

    def problem(self) -> str:
        """저장하면 빠질 줄이 있으면 그 까닭(그 칸을 고르고 빨갛게) — 없으면 "". (v1.83)

        예전엔 "5,5" 같은 오타가 있는 줄을 말없이 빼고 저장해, 그 차종이 계산기와 공용 시트에서 사라졌다."""
        for r in range(self.tbl.rowCount()):
            cells = [(self.tbl.item(r, c).text() if self.tbl.item(r, c) else "").strip() for c in (0, 1)]
            name, raw = cells
            if not name and not raw:
                continue
            col = 0 if not name else 1
            if name and (commission.percent_of(raw) or 0) > 0:
                continue
            self.tbl.setCurrentCell(r, col)
            self.tbl.scrollToItem(self.tbl.item(r, col) or self.tbl.item(r, 0))
            if not name:
                return f"{r + 1}번째 줄에 차종 이름이 없습니다."
            return f"'{name}' 의 수당율 \"{raw}\" 을(를) 읽을 수 없습니다.\n숫자로만 적어 주세요 (예: 5.5)."
        return ""

    def items(self) -> list:
        """(차종, 수당율, 화물여부) 목록. 빈 줄은 건너뛴다(못 읽는 줄은 problem 이 저장 전에 막는다)."""
        out = []
        for r in range(self.tbl.rowCount()):
            name = (self.tbl.item(r, 0).text() if self.tbl.item(r, 0) else "").strip()
            if not name:
                continue
            raw = (self.tbl.item(r, 1).text() if self.tbl.item(r, 1) else "").strip()
            rate = commission.percent_of(raw)
            if rate is None:
                continue
            truck = (self.tbl.item(r, 2) is not None
                     and self.tbl.item(r, 2).checkState() == Qt.Checked)
            out.append((name, rate, truck))
        return out


class RateDialog(QDialog):
    """브랜드별 수당율 표를 고치는 창."""

    sig_pushed = Signal(str)     # 공유 시트 업로드 결과 (오류 문구, 성공이면 "")

    def __init__(self, parent=None, auth=None, sheet_id: str = ""):
        super().__init__(parent)
        self.setWindowTitle("차종별 수당율 관리")
        self.resize(620, 680)
        self._auth = auth
        self._sheet_id = (sheet_id or "").strip()

        v = QVBoxLayout(self)
        lbl = QLabel(
            "수당율을 고치면 [수당계산기] 탭에 바로 반영됩니다.\n"
            "'화물차' 를 체크하면 공급가를 1.1 로, 아니면 1.1572 로 나눠 계산합니다.\n"
            + ("고친 값은 회사 공용 '수당율' 스프레드시트에 저장됩니다.\n"
               "다른 PC 에서 다른 계정으로 로그인해도 같은 수당율을 쓰게 됩니다."
               if self._auth is not None and self._sheet_id else
               "(구글 로그인 전이라 이 PC 에만 저장됩니다)"))
        lbl.setStyleSheet(f"color:{theme.c('subtext')};")
        v.addWidget(lbl)

        rates = commission.load_rates()
        self.tabs = QTabWidget()
        self.pages = {}
        for b in commission.BRANDS:
            pg = _BrandTable(rates.get(b, []))
            self.pages[b] = pg
            self.tabs.addTab(pg, commission.BRAND_NAMES[b])
        v.addWidget(self.tabs, 1)

        row = QHBoxLayout()
        b_reset = QPushButton("기본값으로 되돌리기")
        b_reset.clicked.connect(self._reset)
        row.addWidget(b_reset)
        row.addStretch()
        b_ok = QPushButton("저장")
        b_ok.setDefault(True)
        b_ok.clicked.connect(self._ok)
        b_cancel = QPushButton("취소")
        b_cancel.clicked.connect(self.reject)
        row.addWidget(b_ok)
        row.addWidget(b_cancel)
        v.addLayout(row)

        self.sig_pushed.connect(self._on_pushed)

    def _reset(self):
        if QMessageBox.question(
                self, config.APP_NAME,
                "직접 고친 내용을 버리고 기본 수당율로 되돌릴까요?") != QMessageBox.Yes:
            return
        d = commission.default_rates()
        for b, pg in self.pages.items():
            pg.set_items(d.get(b, []))

    def _ok(self):
        for b, pg in self.pages.items():
            why = pg.problem()
            if why:
                self.tabs.setCurrentWidget(pg)
                QMessageBox.warning(self, config.APP_NAME, f"[{commission.BRAND_NAMES[b]}] {why}\n\n아직 저장하지 않았습니다.")
                return
        rates = {b: pg.items() for b, pg in self.pages.items()}
        empty = [commission.BRAND_NAMES[b] for b, v in rates.items() if not v]
        if empty:
            QMessageBox.information(
                self, config.APP_NAME,
                f"{' · '.join(empty)} 의 차종이 하나도 없습니다.\n"
                "최소 한 개는 남겨 주세요.")
            return
        commission.save_rates(rates)

        # 공유 시트에도 올린다 — 다른 계정으로 쓰는 PC 까지 같은 값이 되도록.
        if self._auth is not None and self._sheet_id:
            import threading

            from . import sheets as _sheets

            def worker():
                try:
                    _sheets.write_rates(self._auth, self._sheet_id, rates)
                    self.sig_pushed.emit("")
                except Exception as e:
                    self.sig_pushed.emit(str(e))
            threading.Thread(target=worker, daemon=True).start()
        self.accept()

    def _on_pushed(self, err: str):
        if err:
            QMessageBox.warning(
                self, config.APP_NAME,
                "수당율을 이 PC 에는 저장했지만 공용 시트에 올리지 못했습니다.\n"
                "다른 PC 에는 반영되지 않습니다.\n"
                "공용 수당율 시트에 편집 권한이 있는지 확인해 주세요.\n\n"
                + err.splitlines()[0][:120])
