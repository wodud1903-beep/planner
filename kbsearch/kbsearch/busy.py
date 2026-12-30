"""뒤에서 일하는 동안 창을 잠그고 기다리기(v1.80).

구글을 다녀오는 일(고객ID 확인 · 서류 올리기)은 작업 스레드에서 하고, 화면은 돌려 가며 기다린다.
예전 진행 창은 뒤의 창을 막지 않아, 올리는 중에 [저장] 을 또 누르거나 [취소] 로 닫을 수 있었다 —
같은 파일이 두 번 올라가거나, 취소했는데 저장됐다. 여기 창은 앱 전체를 막는다(ApplicationModal).
"""

from __future__ import annotations

import threading

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QProgressDialog

from . import config


class _Progress(QProgressDialog):
    """[X] · Esc 로 닫히지 않는 진행 창 — 닫아도 일은 멈추지 않으므로 닫힌 척하지 않는다."""

    def reject(self):
        pass

    def closeEvent(self, ev):                # noqa: N802 — Qt 이름
        if getattr(self, "_done", False):
            super().closeEvent(ev)
        else:
            ev.ignore()

    def finish(self):
        self._done = True
        self.close()
        self.deleteLater()


def progress(text: str, parent=None, total: int = 0) -> _Progress:
    """앱을 잠그는 진행 창. total 이 0 이면 끝을 모르는 일(흐르는 막대). 다 되면 finish()."""
    p = _Progress(text, None, 0, total, parent)
    p.setWindowTitle(config.APP_NAME)
    p.setWindowModality(Qt.ApplicationModal)
    p.setAutoClose(False)
    p.setAutoReset(False)
    p.setMinimumDuration(0)
    p.setValue(0)
    return p


def wait(fn):
    """fn 을 작업 스레드에서 돌리고 끝날 때까지 화면을 돌려 가며 기다린다. 값을 돌려주고, 오류는 그대로 올린다."""
    box: dict = {}

    def work():
        try:
            box["ok"] = fn()
        except BaseException as e:           # noqa: BLE001 — 부른 쪽 스레드로 옮겨 올린다
            box["err"] = e
    th = threading.Thread(target=work, daemon=True)
    th.start()
    while th.is_alive():
        QApplication.processEvents()
        th.join(0.03)
    if "err" in box:
        raise box["err"]
    return box.get("ok")


def call(fn, text: str, parent=None):
    """한 번짜리 일 — 진행 창을 띄우고 기다린다(값을 돌려주고 오류는 올린다)."""
    p = progress(text, parent)
    try:
        return wait(fn)
    finally:
        p.finish()
