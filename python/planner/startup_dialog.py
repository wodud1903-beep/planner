"""시작 화면 — 오늘 브리핑과 주간 요약을 한 장에.

예전에는 둘을 따로 띄웠다. 브리핑은 '항상 위' 로 뜨는 알람 팝업이고 주간
요약은 모달 창이라, **브리핑이 위에 보이는데 눌리지는 않았다.** 모달이 입력을
전부 가로채고 있었기 때문이다. 뒤에 깔린 주간 요약의 [확인] 만 눌렸다.

창을 하나로 합치면 그 문제가 사라지고, 오늘 할 일과 이번 주 흐름을 한눈에
같이 볼 수 있다. 화면이 좁으면 좌우가 아니라 위아래로 접힌다.
"""

from __future__ import annotations

from datetime import date, timedelta

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton,
    QSplitter, QTextBrowser, QVBoxLayout, QWidget,
)

from . import config, theme, weekly

# 이보다 좁으면 좌우로 나눠 봤자 둘 다 못 읽는다 → 위아래로 쌓는다
SIDE_BY_SIDE_MIN = 900


class StartupDialog(QDialog):
    """오늘 브리핑(왼쪽) + 주간 요약(오른쪽)."""

    def __init__(self, brief_html: str, brief_text: str,
                 rows: list | None, today: date, parent=None, on_news=None):
        super().__init__(parent)
        self.setWindowTitle(f"{config.APP_NAME} · 오늘 시작")
        self._brief_text = brief_text or ""
        self._rows = rows or []
        self._today = today
        self._show_weekly = bool(self._rows)

        root = QVBoxLayout(self)

        wide = True
        try:
            scr = (parent.screen() if parent else None) or QGuiApplication.primaryScreen()
            wide = scr.availableGeometry().width() >= SIDE_BY_SIDE_MIN
        except Exception:
            pass
        self.split = QSplitter(Qt.Horizontal if wide else Qt.Vertical)
        root.addWidget(self.split, 1)

        self.txt_brief = self._pane("오늘 브리핑", brief_html)
        # 주간 요약 쪽에는 주를 오갈 수 있는 줄을 얹는다
        self._offset = 0                  # 0=이번 주, -1=지난 주 …
        nav = QHBoxLayout()
        nav.setContentsMargins(0, 0, 0, 0)
        self.btn_prev = QPushButton("← 지난 주")
        self.btn_prev.clicked.connect(lambda: self._move(-1))
        self.btn_next = QPushButton("다음 주 →")
        self.btn_next.clicked.connect(lambda: self._move(+1))
        self.lbl_week = QLabel("")
        self.lbl_week.setStyleSheet(f"color:{theme.c('subtext')};font-weight:bold;")
        nav.addWidget(self.btn_prev)
        nav.addWidget(self.lbl_week, 1)
        nav.addWidget(self.btn_next)
        self.txt_weekly = self._pane("주간 요약", "", extra=nav)
        for b in (self.btn_prev, self.btn_next):
            b.setEnabled(self._show_weekly)
        self.split.setSizes([520, 520] if wide else [420, 420])

        row = QHBoxLayout()
        self.btn_copy_brief = QPushButton("브리핑 복사")
        self.btn_copy_brief.clicked.connect(self._copy_brief)
        row.addWidget(self.btn_copy_brief)
        self.btn_copy_weekly = QPushButton("주간 요약 복사")
        self.btn_copy_weekly.clicked.connect(self._copy_weekly)
        self.btn_copy_weekly.setEnabled(self._show_weekly)
        row.addWidget(self.btn_copy_weekly)
        self.btn_save = QPushButton("주간 요약 저장…")
        self.btn_save.clicked.connect(self._save_weekly)
        self.btn_save.setEnabled(self._show_weekly)
        row.addWidget(self.btn_save)
        self.lbl_status = QLabel("")
        self.lbl_status.setStyleSheet(f"color:{theme.c('subtext')};")
        row.addWidget(self.lbl_status, 1)
        # [확인] 바로 왼쪽 — 하루를 열 때 뉴스까지 한 번에(v1.42 지점장 요청).
        # 뉴스 문서를 못 여는 PC(직원)에서는 대시보드 단추처럼 감춘다(on_news=None).
        self.btn_news = QPushButton("오늘의 뉴스 보기")
        self.btn_news.setToolTip("오늘의 뉴스 창을 이 화면 위에 엽니다")
        self._on_news = on_news
        self.btn_news.clicked.connect(self._open_news)
        self.btn_news.setVisible(on_news is not None)
        row.addWidget(self.btn_news)
        btn_ok = QPushButton("확인")
        btn_ok.setDefault(True)
        btn_ok.clicked.connect(self.accept)
        row.addWidget(btn_ok)
        root.addLayout(row)

        # 내용 채우기는 맨 마지막에 — _render_weekly 가 lbl_status 를 건드린다
        self._render_weekly()
        self.resize(1180 if wide else 700, 820)

    def _pane(self, title: str, html: str, extra=None) -> QTextBrowser:
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        cap = QLabel(title)
        cap.setStyleSheet(
            f"color:{theme.c('subtext')};font-weight:bold;padding:2px 4px;")
        v.addWidget(cap)
        if extra is not None:
            v.addLayout(extra)
        txt = QTextBrowser()
        txt.setOpenExternalLinks(True)
        txt.setHtml(html)
        v.addWidget(txt, 1)
        self.split.addWidget(box)
        return txt

    def _open_news(self):
        if self._on_news is not None:
            self._on_news(self)

    # ---- 주 이동 ----
    def _base(self) -> date:
        """지금 보고 있는 주 안의 아무 날."""
        return self._today + timedelta(days=7 * self._offset)

    def _move(self, step: int) -> None:
        # 앞으로는 다음 주까지만. 그 뒤는 아직 아무 일도 안 일어나 빈 화면이다.
        self._offset = max(-52, min(1, self._offset + step))
        self._render_weekly()

    def _render_weekly(self) -> None:
        if not self._show_weekly:
            # 시트를 아직 못 읽었다 — 주간 요약은 만들 수 없으니 이유를 적어 둔다
            self.txt_weekly.setHtml(
                f"<p style='color:{theme.c('subtext')};'>"
                "고객관리 시트를 읽은 뒤에 만들어집니다.<br>"
                "[고객관리] 탭에서 [불러오기] 를 눌러 주세요.</p>")
            self.lbl_week.setText("")
            return
        base = self._base()
        # 다음 주로 넘기면 제목도 '다음 주 출고' — 예전엔 어느 주든 '이번 주 출고' 로 나왔다
        self.txt_weekly.setHtml(weekly.to_html(self._rows, base,
                                               word=weekly.week_word(base, self._today)))
        mon, sun = weekly.week_range(base)
        tag = {0: " (이번 주)", -1: " (지난 주)", 1: " (다음 주)"}.get(self._offset, "")
        self.lbl_week.setText(f"{mon:%Y-%m-%d} ~ {sun:%m-%d}{tag}")
        self.btn_next.setEnabled(self._offset < 1)
        self.lbl_status.setText("")

    # ---- 내보내기 ----
    def _weekly_text(self) -> str:
        base = self._base()
        return weekly.to_text(self._rows, base, word=weekly.week_word(base, self._today))

    def _copy_brief(self):
        QGuiApplication.clipboard().setText(self._brief_text)
        self.lbl_status.setText("브리핑 복사됨 ✓")

    def _copy_weekly(self):
        QGuiApplication.clipboard().setText(self._weekly_text())
        self.lbl_status.setText("주간 요약 복사됨 ✓")

    def _save_weekly(self):
        path, _f = QFileDialog.getSaveFileName(
            self, "주간 요약 저장", weekly.file_name(self._base()),
            "텍스트 파일 (*.txt)")
        if not path:
            return
        try:
            # utf-8-sig — 메모장·엑셀이 한글을 깨뜨리지 않게 BOM 을 붙인다
            with open(path, "w", encoding="utf-8-sig", newline="\r\n") as f:
                f.write(self._weekly_text())
        except Exception as e:
            QMessageBox.warning(self, config.APP_NAME, f"저장하지 못했습니다.\n{e}")
            return
        self.lbl_status.setText(f"저장됨 ✓  {path}")

    @classmethod
    def show_for(cls, brief_html: str, brief_text: str, rows, today: date,
                 parent=None, on_news=None):
        d = cls(brief_html, brief_text, rows, today, parent, on_news)
        d.exec()
        return d
