"""애플리케이션 진입점."""

from __future__ import annotations

import os
import sys

from PySide6.QtCore import QEvent, QObject
from PySide6.QtGui import QFont
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (
    QAbstractSpinBox, QApplication, QComboBox, QLineEdit,
)

from . import cabundle, config, crashlog, theme, updater
from .main_window import MainWindow

# 중복 실행 방지용 로컬 소켓 이름 (한 사용자당 하나만 실행)
_SINGLE_KEY = "Planner_SingleInstance_v1"


def _activate_existing():
    """이미 실행 중인 인스턴스가 있으면 그 창을 띄우도록 신호를 보낸다.

    반환: None(없음) / ""(있지만 대답이 없음 — v1.23.0 이전 판이거나 멈춘 것) /
    판 번호(v1.23.1 부터는 'ok 판번호' 로 대답한다).
    """
    sock = QLocalSocket()
    sock.connectToServer(_SINGLE_KEY)
    if not sock.waitForConnected(400):
        return None
    reply = ""
    try:
        sock.write(b"show")
        sock.flush()
        sock.waitForBytesWritten(500)
        if sock.waitForReadyRead(1200):
            got = bytes(sock.readAll()).decode("ascii", "ignore").split()
            if len(got) >= 2 and got[0] == "ok":
                reply = got[1]
        sock.disconnectFromServer()
    except Exception:
        pass
    return reply


def _run_mark():
    return config.base_dir() / "running.txt"


def _mark_running() -> None:
    """지금 도는 판을 적어 둔다(v1.82) — 창을 만드는 몇 초 동안은 두 번째 실행의 물음에 대답하지 못한다."""
    try:
        config.atomic_write(_run_mark(), config.APP_VERSION)
    except Exception:
        pass


def _running_version() -> str:
    try:
        return _run_mark().read_text(encoding="utf-8").strip()
    except Exception:
        return ""


def _take_over_after_update(reply) -> bool:
    """방금 업데이트로 깔린 새 판인데 옛 판이 아직 남아 있으면 그것을 끝내고 이어서 뜬다.

    ⚠️ v1.22.1 → v1.23.0 에서 겪은 일: 옛 판이 끝나지 않고 남아 있어, 새 판이 떠도
       '이미 실행 중' 으로 보고 옛 창만 불러온 뒤 스스로 꺼졌다 → 업데이트를 눌러도
       계속 옛 판. 방금 깔린 것(업데이트 기록이 막 'replaced ok')이고, 남은 쪽이
       대답이 없거나(옛 판) 더 낮은 판이면 새 판이 이긴다. 그 밖(보통 두 번 실행)은
       예전처럼 있는 창만 띄우고 끝낸다.
    """
    if not updater.is_frozen() or not updater.just_installed():
        return False
    if not reply and updater._parse_ver(_running_version()) >= updater._parse_ver(config.APP_VERSION):
        return False                    # 새 판이 이미 켜지는 중이라 아직 대답을 못 할 뿐 — 끄지 않는다(v1.82)
    if reply and updater._parse_ver(reply) >= updater._parse_ver(config.APP_VERSION):
        return False
    return updater.kill_other_instances() > 0

# 화면 색은 theme.py 한 곳에서만 만든다(theme.apply_to_app).
# 예전에는 여기에도 스타일시트가 한 벌 있었는데, 쓰이지 않으면서 옛 색만
# 남아 있어 고칠 때 헷갈렸다. 지웠다.


class _NoWheelOnCombo(QObject):
    """드롭다운·숫자·날짜·시각 칸 위에서 휠을 굴려도 값이 바뀌지 않게 막는다.

    화면을 스크롤하려고 휠을 굴리다가 그 아래 있던 금융사·진행현황이나
    '알림 30분 전' 같은 숫자가 엉뚱하게 바뀌는 사고가 잦다.
    드롭다운은 목록이 펼쳐진 상태에서 휠로 고르는 게 정상이므로 그때만 통과시킨다.
    """

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Wheel:
            if isinstance(obj, QComboBox):
                if not obj.view().isVisible():
                    ev.ignore()
                    return True    # 값 변경을 막고, 스크롤은 부모가 처리하게 둔다
            elif isinstance(obj, QLineEdit) and isinstance(obj.parent(), QComboBox):
                # 검색형 드롭다운은 안쪽이 입력칸이라 휠이 여기로 먼저 온다
                ev.ignore()
                return True
            elif isinstance(obj, QAbstractSpinBox):
                # 숫자칸(QSpinBox) · 날짜칸(QDateEdit) · 시각칸(QTimeEdit)
                ev.ignore()
                return True
        return super().eventFilter(obj, ev)


def _startup_theme() -> str:
    """켤 때 먼저 그릴 테마 — 지난번 계정의 설정(그 사람이 고른 테마), 없으면 공용 폴더 설정.

    ⚠️ 예전엔 계정이 정해지기 전이라 늘 공용 폴더의 설정(대개 옛 기본값)을 읽었다. 그 테마로 앱
       전체 배색(스타일시트·팔레트)을 칠해 두고, 본창은 계정 설정의 테마로 제 칸들만 칠해서 둘이
       섞였다 — '설정에는 내 테마인데 화면은 다른 테마'(지점장, 업데이트로 다시 켤 때마다).
       v1.26 전에는 몇 초 뒤 계정 확인이 끝나면 다시 칠해져 가려져 있었다.
    """
    from .models import AppSettings
    acct = config.last_account()
    for p in ([config.account_file(acct, "plan_cfg.json")] if acct else []) + [config.base_dir() / "plan_cfg.json"]:
        try:
            if p.exists():
                s = AppSettings.load(p)
                return getattr(s, "theme", "") or ("dark" if s.dark_mode else "light")
        except Exception:
            continue
    return "light"


def main() -> int:
    # 인증서 묶음을 임시 폴더 밖 복사본으로 — 며칠 켜 둔 사이 청소 프로그램이 임시 폴더의
    # cacert.pem 을 지워 업데이트·구글 연결이 막히던 것(v1.35.1, cabundle)
    try:
        cabundle.ensure(config.base_dir() / "certs")
    except Exception:
        pass
    app = QApplication(sys.argv)
    app.setApplicationName(config.APP_NAME)

    # ── 중복 실행 방지 ──
    # 이미 실행 중이면 기존 창만 띄우고 이 프로세스는 즉시 종료한다.
    # (단, 방금 업데이트로 깔렸는데 옛 판이 남아 있으면 그것을 끝내고 이어서 뜬다)
    reply = _activate_existing()
    if reply is not None:
        if not _take_over_after_update(reply):
            # 두 번째 실행 — 있는 창만 띄우고 끝난다. 막 풀어 놓은 임시 폴더를 부모가 지우려다
            # (백신이 아직 검사 중) 'Failed to remove temporary directory' 경고를 띄우지 않게
            # 부모를 먼저 끝낸다(v1.28.1). 남은 폴더는 켜져 있는 쪽이 조금 뒤 지운다.
            updater.release_bootloader()
            return 0
        import time as _time
        _time.sleep(1.5)                # 끝낸 옛 판이 소켓·파일을 놓을 때까지
    # (이미 켜진 것이 없을 때만) 업데이트가 남긴 사본('_update_일정관리기.exe')으로 켜졌으면 진짜 자리로 옮겨 다시 켠다(v1.44).
    # 사본으로 쓰면 그 뒤 업데이트가 사본만 바꿔, 진짜 파일(바로 가기 · PC 시작)은 옛 판에 머물렀다.
    try:
        if updater.heal_stray_copy():
            updater.release_bootloader()
            return 0
    except Exception:
        pass
    # 갑자기 꺼짐·멈춤을 기록한다(crashlog.py). 두 번째 실행은 위에서 이미 빠졌으므로
    # 여기는 '실제로 도는 하나' 만 지난다.
    prev_crash = crashlog.start()
    crashlog.install_qt_handler()       # Qt 의 오류 문구도 같은 기록에(창 프로그램이라 안 보인다)
    app.aboutToQuit.connect(crashlog.clean_exit)
    app.aboutToQuit.connect(crashlog.remove_qt_handler)   # 정리 중 문구가 파이썬을 안 부르게
    # 윈도를 끌 때(앱을 켜 둔 채)도 정상 종료다 — 다음에 '비정상' 이라고 묻지 않게
    app.commitDataRequest.connect(crashlog.session_ending)

    # 이전 비정상 종료로 남은 소켓 잔재 정리 후 서버로 대기
    QLocalServer.removeServer(_SINGLE_KEY)
    _server = QLocalServer()
    _server.listen(_SINGLE_KEY)
    _mark_running()

    # 트레이로 최소화해도 프로세스가 살아있게
    app.setQuitOnLastWindowClosed(False)

    # 한글 친화 폰트 (없으면 시스템 기본).
    # 굵게 — 스타일시트가 닿지 않는 곳(기본 대화상자·툴팁·표 안 글자 등)도
    # 같은 두께로 나오게 여기서도 함께 지정한다.
    _font = QFont("Malgun Gothic", 10)
    _font.setWeight(QFont.DemiBold)
    app.setFont(_font)
    # 드롭다운은 휠로 바뀌지 않게 (앱 전체에 적용)
    _nowheel = _NoWheelOnCombo(app)
    app.installEventFilter(_nowheel)
    # 저장된 테마를 미리 반영 — **지난번 계정의 설정**에서(v1.28, _startup_theme).
    # 본창(MainWindow)이 계정 설정을 읽은 뒤 앱 전체에 다시 칠한다.
    try:
        theme.set_theme(_startup_theme())
    except Exception:
        theme.set_theme(False)
    # 스타일시트 + 팔레트를 함께 적용 (팔레트를 안 주면 윈도우 시스템 다크 테마가
    # 스크롤 영역 등 스타일시트가 닿지 않는 표면으로 새어 나온다)
    theme.apply_to_app(app)

    win = MainWindow()
    crashlog.start_watchdog(app)        # 화면이 15초 넘게 멈추면 그때 상황을 적는다
    # 모니터가 꺼졌다 켜지거나(절전·원격 접속) 바뀌면 적어 둔다 — 꺼짐이 또 나면 그 직전에 무엇이
    # 있었는지 보이게(v1.32.1, v1.31.3 의 access violation 단서 모으기)
    try:
        app.screenAdded.connect(lambda s: crashlog.note(f"모니터 연결됨: {s.name()}"))
        app.screenRemoved.connect(lambda s: crashlog.note(f"모니터 빠짐: {s.name()}"))
        app.primaryScreenChanged.connect(lambda s: crashlog.note(f"주 모니터 바뀜: {s.name()}"))
    except Exception:
        pass
    if prev_crash:
        from PySide6.QtCore import QTimer
        QTimer.singleShot(2500, lambda: crashlog.show_notice(win, prev_crash))

    # 두 번째 실행이 신호를 보내오면 기존 창을 앞으로 띄운다.
    # 'ok 판번호' 로 대답한다 — 업데이트로 막 깔린 새 판이 '남은 옛 판인가' 를 가린다.
    def _on_second_instance():
        conn = _server.nextPendingConnection()
        if conn is not None:
            try:
                conn.write(f"ok {config.APP_VERSION}\n".encode("ascii"))
                conn.flush()
                conn.waitForBytesWritten(300)
            except Exception:
                pass
            conn.disconnectFromServer()
        win.show_window()
        # 방금 두 번째 실행이 남긴 임시 폴더를 몇 분 뒤 지운다(v1.28.1, updater.cleanup_old_temp)
        win.schedule_temp_cleanup(180)

    _server.newConnection.connect(_on_second_instance)

    # /tray 스위치로 실행되면 트레이로 시작 — 켜 둔 채로 조용히 업데이트한 뒤 다시 켜질 때도,
    # 그때 트레이에 숨어 있었으면 트레이로(v1.26, updater.take_resume)
    resume = updater.take_resume()
    if any(a.lstrip("/-").lower() == "tray" for a in sys.argv[1:]) or resume.get("tray"):
        win.hide()
    else:
        win.show()
    # 방금 업데이트로 켜졌으면 '업데이트 완료' 를 잠깐 보여 준다(v1.27 — 진행 창의 마지막 단계)
    done_ver = updater.finished_update(resume, updater.note_run_version())
    if done_ver:
        from PySide6.QtCore import QTimer
        QTimer.singleShot(1200, lambda: win.show_update_done(done_ver))

    rc = app.exec()
    # ⚠️ 파이썬의 마무리 정리(위젯·Qt 객체를 하나씩 지우기)를 건너뛰고 바로 끝낸다.
    #    그 정리 중에 멈추거나 꺼지면 프로그램이 남아 업데이트·다음 실행을 막았다.
    #    저장할 것은 이미 다 저장했다(_shutdown · 바뀔 때마다 저장).
    crashlog.shutdown()
    try:
        sys.stdout and sys.stdout.flush()
        sys.stderr and sys.stderr.flush()
    except Exception:
        pass
    # 부모(임시 폴더를 풀어 놓은 쪽)를 먼저 끝낸다 — 지우다 막혀 경고 창을 띄우지 않게(v1.28.1).
    # 남은 폴더는 다음에 켤 때 지운다.
    updater.release_bootloader()
    os._exit(rc)


if __name__ == "__main__":
    sys.exit(main())
