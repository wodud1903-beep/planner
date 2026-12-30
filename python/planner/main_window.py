"""메인 화면 (델파이 uDash 이식).

탭1: 이번주 일정(구글 캘린더) + 내 할일(로컬 + 구글 Tasks)
탭2: PC 알람 (요일/시간 반복)
트레이 상주, 1초 타이머로 알람 감시, 시작 시 오늘 브리핑.
카카오톡 스케줄러는 제거했다.  구글 연동은 [Google 로그인] 한 번으로 끝난다.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import uuid
import webbrowser
from dataclasses import dataclass, field, fields, replace
from datetime import date, datetime, timedelta
from html import escape as html_escape

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QCursor, QDesktopServices, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QFrame, QHBoxLayout,
    QHeaderView, QLabel, QMainWindow, QMenu, QMessageBox, QPushButton, QScrollArea,
    QStackedWidget, QSystemTrayIcon, QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout,
    QWidget,
)

from . import (
    account_settings, alarm_window, autorule_cleanup, backup_dialog, board, board_view, busy, changelog, chips,
    config, contacts, crashlog,
    customer_docs, monthly, renewal_view, renewals,
    dashboard, deliver_cal, desk_calendar, drive_path, followup,
    google_client, hotkey, kb, kb_files, kb_marks, kb_shared, navicons, news, news_dialog, otp, otp_popup, searchcombo, sheet_backup,
    sheet_cache, sheets, sync,
    theme, updater, weekly,
)
from .update_progress import UpdateProgress
from .monthly_dialog import MonthlyDialog
from .calendar_window import CalendarWindow
from .customer_dialog import CustomerDialog
from .commission_tab import CommissionTab
from .customer_files_tab import CustomerFilesTab
from .customer_history import CustomerHistoryDialog
from .greeting_tab import GreetingTab
from . import bizcard, members, omok
from .members_dialog import MembersDialog
from .settle_view import SettleMenu
from .member_lock import LockDialog
from .kakao_macro_view import KakaoMacroView
from .kb_tab import KbTab, QuickSearch
from .promo_tab import PromoTab
from .livesearch import LiveLineEdit
from .tablecells import TwoLineDelegate, short_date
from .switch import Switch, centered as switch_centered
from .customer_attach import AttachOpener, all_files as customer_files
from .edit_dialog import EditDialog
from .google_button import GoogleSignInButton
from .icon import make_icon
from .models import (
    AppSettings, PcAlarm, TaskAlarm, TaskAlarmStore, TodoItem, load_list, save_list,
)
from .settings_dialog import SettingsDialog
from .sidebar import Sidebar
from . import sidebar as sidebar_mod


class _AppDataIO:
    """내 구글 계정 앱 전용 공간(appDataFolder)의 글 파일 — 카톡 매크로 설정 · 문구(kakao_macro.json, v1.37) ·
    발송 기록(kakao_history.json, v1.38)."""

    def __init__(self, auth):
        self.auth = auth

    def find(self, name: str):
        return google_client.drive_find(self.auth, name)

    def meta(self, name: str):
        """(파일 id, 판 md5) — 발송 기록이 그대로면 받지 않게. 없으면 (None, "")."""
        m = google_client.drive_find_meta(self.auth, name)
        return (m["id"], m.get("md5Checksum") or "") if m else (None, "")

    def read(self, fid: str) -> str:
        return google_client.drive_read_bytes(self.auth, fid).decode("utf-8", errors="replace")

    def write(self, name: str, text: str) -> None:
        google_client.drive_write(self.auth, name, text)


# ---------------------------------------------------------------------------
# 낙관적 UI (즉시 반영)
#
# 구글에 보내기 '전에' 화면부터 바꾸고, 전송은 뒤에서 처리한다.
# self.gtasks 는 서버 사본 그대로 두고, 확정 안 된 변경만 _pending_ops 에 쌓아
# 그릴 때 덧씌운다 → 롤백은 목록에서 빼기 한 줄로 끝난다.
# ---------------------------------------------------------------------------
PENDING_ID_PREFIX = "__pending__"
PENDING_GRACE_SEC = 60          # 서버 반영이 늦어도 이 시간까지는 화면에 유지
TASK_REFETCH_DELAY_MS = 1500    # 쓰기 성공 후 '할일만' 재조회 (디바운스)


@dataclass
class _PendingOp:
    """아직 서버 반영이 확인되지 않은 낙관적 변경 1건."""
    kind: str                       # "add" | "update" | "remove"
    key: str                        # add=임시 id, update/remove=실제 구글 task id
    task: object = None             # 화면에 보여줄 GoogleTask (remove 는 None)
    alarm: object = None            # add 시 대화상자에서 지정한 TaskAlarm
    err_prefix: str = ""            # 실패 시 안내 문구 앞머리
    epoch: int = 0                  # 쓰기가 성공한 시점의 세대 번호 (0=전송 중)
    deadline: datetime = field(default_factory=datetime.now)


def _next_weekday(from_date: date, weekdays: str) -> date:
    """반복 할일의 다음 차례 날짜. weekdays 는 '1'=일 … '7'=토 문자열."""
    days = {c for c in (weekdays or "") if c.isdigit()}
    if not days:
        return from_date + timedelta(days=7)
    for n in range(1, 8):
        d = from_date + timedelta(days=n)
        if str(d.isoweekday() % 7 + 1) in days:
            return d
    return from_date + timedelta(days=7)


def _startup_value() -> str:
    """'PC 시작 시 실행' 에 적힌 경로("" = 없음)."""
    if sys.platform != "win32":
        return ""
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Run")
        try:
            return str(winreg.QueryValueEx(key, config.APP_ID)[0] or "")
        except FileNotFoundError:
            return ""
        finally:
            winreg.CloseKey(key)
    except Exception:
        return ""


def _fix_startup_path() -> bool:
    """'PC 시작 시 실행' 이 업데이트 사본('_update_…')이나 없는 파일을 가리키면 진짜 파일로 고친다(v1.44).

    사본으로 켜져 있을 때 켠 '시작 시 실행' 은 그 사본을 적어 두어, PC 를 켜면 옛 사본이 떴다."""
    v = _startup_value().strip().strip('"')
    if not v:
        return False
    if updater.is_stray(v) or not os.path.exists(v):
        _set_startup(True)
        return True
    return False


def _startup_set() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Run")
        try:
            winreg.QueryValueEx(key, config.APP_ID)
            return True
        except FileNotFoundError:
            return False
        finally:
            winreg.CloseKey(key)
    except Exception:
        return False


def _set_startup(enable: bool):
    if sys.platform != "win32":
        return
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Run",
                             0, winreg.KEY_SET_VALUE)
        try:
            if enable:
                # 진짜 파일로 — 사본('_update_…')으로 켜져 있어도(v1.44, updater.real_exe)
                winreg.SetValueEx(key, config.APP_ID, 0, winreg.REG_SZ,
                                  f'"{updater.real_exe()}"')
            else:
                try:
                    winreg.DeleteValue(key, config.APP_ID)
                except FileNotFoundError:
                    pass
        finally:
            winreg.CloseKey(key)
    except Exception:
        pass


# Qt 가 "제한 없음" 으로 치는 크기값. PySide6 이 Q_SIZE_MAX 를 내보내지
# 않아 직접 적어 둔다(Qt 정의값 그대로).
Q_SIZE_MAX = 16777215


class MainWindow(QMainWindow):
    # 내 할일 체크박스 → 이만큼 기다렸다가 완료(그 사이 다시 누르면 취소 — v1.35)
    TODO_DONE_MS = 1500
    # 대시보드 카드에서 한 묶음에 먼저 보여 줄 줄 수(넘치면 'N건 더 보기' — v1.35)
    DASH_LIMIT = 5

    # 백그라운드 스레드 → UI 마샬링
    sig_tasks_done = Signal(object, str, int)   # (할일목록|None, 오류, 조회시작 epoch)
    sig_events_done = Signal(object, str)
    sig_fetch_done = Signal()
    sig_toast = Signal(str, str)
    # 출고 일정 처리 결과 (uid, cal_id, event_id, 날짜, 제목, 오류)
    sig_deliver_cal = Signal(str, str, str, str, str, str)
    # 방금 만든 출고 일정 (CalEvent) — 재조회 없이 목록에 얹는다
    sig_deliver_new = Signal(object)
    sig_follow_done = Signal(object, object, str)   # 팔로업 캘린더 등록 결과 (올린 UID, 못 올린 UID, 까닭) — v1.64.1
    sig_account = Signal(str, str)     # 로그인 계정 이메일 확인됨 (이메일, 실패 이유 "auth"|"net")
    sig_member = Signal(str, object)   # 내 계정 상태(사용 제한 · 관리자 — v1.40) (이메일, {blocked, admin…}|None)
    sig_sheet_done = Signal(int)       # 시트 읽기가 고객ID 까지 다 끝났다(그때의 epoch) — 월 마감
    sig_monthly = Signal(str, str, bool)   # 월 마감 시트 쓰기 끝 (YYYY-MM, 오류, 저절로였나)
    sig_google_login = Signal(bool, str)   # 메인 화면 [Google 로그인] 결과 (성공, 오류)
    sig_synced = Signal(bool)          # Drive 동기화 완료(변경 여부)
    sig_acct_pushed = Signal(str)      # 시트·서류 폴더를 계정 설정에 올림 (오류, ""=성공) — v1.30
    sig_kb_pushed = Signal(str, object, bool)   # 내 계정에서 고친 자료 맞춤 (오류, 받은 제목들, 알릴지) — v1.30
    sig_otp = Signal(object, str)      # 휴대폰 인증번호 — 새로 온 것 [{code, sender, body}], 오류 (v1.31)
    sig_sheet_edit = Signal(object, int)   # 이 계정이 시트를 고칠 수 있나 (True|False|None, epoch) — v1.32
    sig_sheet_backup = Signal(object, str)  # 시트 백업 끝 ({id, at, src, name}|None, 오류) — v1.32
    sig_update = Signal(object, str, bool)  # (릴리스정보|None, 오류, 수동여부)
    sig_upd_progress = Signal(object, object)   # 업데이트 받는 중 (받은 바이트, 전체) — 진행 창(v1.27)
    sig_upd_stage = Signal(str)                 # 업데이트 단계 ("apply" = 다 받고 바꾸는 중)
    sig_upd_gate = Signal(object)               # 다 받았다 — 지금 껐다 켜도 되나(threading.Event) — v1.82
    sig_news = Signal(object, str, bool)    # 오늘의 뉴스 (뉴스|None, 오류, 권한 모자람)
    sig_write_done = Signal(object, object, str)   # (_PendingOp, 실제결과|None, 오류)
    sig_sheet_rows = Signal(object, object, str)   # (행목록|None, 마지막행, 오류)
    sig_sheet_written = Signal(object, object, str)  # (임시행, 실제행번호|None, 오류)
    sig_sheet_ments = Signal(object)                 # {행번호: 고객안내멘트}
    sig_sheet_docs = Signal(object)                  # {행번호: S열 =IMAGE() 수식}
    sig_sheet_uids = Signal(object)                  # {행번호: U열 고객ID}
    sig_sheet_files = Signal(object, int)            # ({행번호: V열 서류 첨부 글}, epoch) — v1.33
    sig_files_failed = Signal(str)                   # 고객은 저장했지만 서류 목록을 못 적었다
    sig_extras_failed = Signal(str, int)             # 고객ID · 서류 목록(U·V열)을 못 읽었다(오류, epoch) — v1.80
    sig_cust_saved = Signal(object)                  # 고객 고치기 결과 {cr, old, merged, …, err, clash} — v1.80
    sig_deliver_uid = Signal(object, object, object) # (고객 줄, 예전 값, 새 값) — 저장이 끝나 출고 캘린더를 볼 때
    sig_sheet_drops = Signal(object, int)            # (시트 드롭다운 목록 {key: [값]}, epoch)
    sig_sheet_rates = Signal(object)                 # 공유 수당율 표
    sig_sheet_kb = Signal(object)                    # 공유 업무자료 목록
    sig_sync_done = Signal(bool, str, bool)          # (바뀜, 오류, 수동여부)
    sig_push_done = Signal(bool, str)                # 바뀐 것 올리기 끝(받아서 바뀜, 오류) — v1.82
    sig_sheet_deleted_fail = Signal(object, str)     # (되살릴 행, 오류)

    # 창을 이보다 좁히지는 못하게 한다. 고객관리 표의 열 폭 합(약 996)보다는
    # 좁아도 되지만(가로 스크롤이 생길 뿐), 여기서 더 줄이면 어느 탭이든
    # 버튼 줄이 서로 겹쳐 못 쓰게 된다.
    MIN_WIDTH = 1040                # 왼쪽 메뉴(216) 몫만큼 넓혔다 — 좁으면 메뉴를 접는다
    MIN_HEIGHT = 660                # 세로는 끌어서 바꾸되, 왼쪽 메뉴가 겹치지 않을 만큼은
    TITLE_KEEP = 60                 # 제목표시줄이 화면 아래쪽에 적어도 이만큼은 남게
    # 기본 폭. 1570 은 쓰시는 분이 정해 주신 값(상단바 시절) — 고객명 236 · 내용 255
    # 를 넣고도 남는 폭이다. v1.22 에 왼쪽 메뉴와 카드 여백이 생기며 표 자리가
    # LAYOUT_EXTRA 만큼 줄었으므로 그만큼 더한다(표가 들어가는 폭은 그대로).
    BASE_W = 1570
    LAYOUT_EXTRA = 276              # 메뉴 216 + 카드 바깥·안쪽 여백 − 예전 여백
    DEFAULT_W = BASE_W + LAYOUT_EXTRA
    LAYOUT_VER = 2                  # window.json 에 적는 배치 판(1 = 상단바 시절)
    # 창 폭 기억 — 이 PC 에만 둔다. plan_cfg.json 은 다른 PC 로 동기화되는데,
    # 모니터가 작은 PC 가 화면에 맞춰 줄인 폭이 큰 모니터 PC 로 넘어가면
    # 켤 때마다 서로 창을 좁히게 된다.
    WIN_FILE = "window.json"

    def __init__(self):
        super().__init__()
        self.setWindowTitle(config.APP_NAME)
        # 창 크기 — 가로·세로 모두 끌어서 맞춘다(v1.22.2 부터 세로도. 예전엔 세로를
        # 못 바꾸게 막았는데 "세로도 키우고 싶다" 고 하셨다). 늘어난 세로는 '내 할일'
        # 표가 받는다('이번주 일정' 은 최대 300 이라 허옇게 남지 않는다).
        # ⚠️ 단 하나 지키는 것 — **제목표시줄이 화면 밖으로 나가지 않게.** 제목표시줄이
        #    밖에 있으면 창을 끌어 옮길 수도, 닫을 수도 없다(_keep_on_screen).
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        _avail = self._screen_avail()
        # 고객관리 표(차량가격·내용까지)가 가로 스크롤 없이 들어가는 폭(DEFAULT_W).
        # 화면이 좁으면 어차피 아래 min 이 화면 폭으로 깎으므로 작은 노트북에서도
        # 안전하다(그때는 왼쪽 메뉴를 접으면 표 자리가 넓어진다).
        _w = min(self.DEFAULT_W, _avail.width() - 20)
        _h = min(920, _avail.height() - 60)
        # 보통 크기의 세로 — 지난번에 맞춰 둔 값(없으면 920). 최대화를 풀면 이리 돌아온다
        self._normal_h = self._saved_height(_h, _avail)
        self._normal_w = _w          # 마지막으로 쓰던 보통 가로(아래에서 덮어씀)
        self._maximized = False
        self._snapping = False
        self._keeping = False
        # 옮기거나 키운 뒤 '제목표시줄이 화면 안인가' 를 한 번만 본다(끄는 동안 계속 안 부르게)
        self._keep_timer = QTimer(self)
        self._keep_timer.setSingleShot(True)
        self._keep_timer.setInterval(0)
        self._keep_timer.timeout.connect(self._keep_on_screen)
        # ⚠️ 세로 상한은 걸지 않는다(setMaximumHeight 로 화면 높이를 걸면 최대화가
        #    반쪽이 되거나 죽는다 — 창관리자는 최대화할 때도 상한을 지킨다).
        #    화면보다 커지는 것은 _keep_on_screen 이 줄인다. 하한은 왼쪽 메뉴가
        #    겹치지 않을 만큼만.
        self.setMinimumHeight(min(self.MIN_HEIGHT, _avail.height() - 60))
        self.setMaximumHeight(Q_SIZE_MAX)
        # 가로 상한은 걸지 않는다. 창관리자는 '이 창이 얼마나 커질 수 있는가' 를
        # 이 값으로 판단하는데, 화면폭보다 작은 상한이 걸려 있으면 최대화가
        # 반쪽이 되거나(가로가 그 값에서 멈춤) 최대화 단추 자체가 죽는다.
        # 화면 밖으로 나가지 않게 하는 일은 창관리자가 알아서 한다.
        _lo, _hi = self._width_bounds(_avail)
        self.setMinimumWidth(_lo)
        self.setMaximumWidth(Q_SIZE_MAX)
        self._centered_once = False
        # 폭을 끄는 동안 계속 저장하지 않도록, 멈춘 뒤 한 번만 쓴다
        self._width_timer = QTimer(self)
        self._width_timer.setSingleShot(True)
        self._width_timer.timeout.connect(self._remember_width)
        # 지난번에 맞춰 둔 폭이 있으면 그대로 연다(매번 다시 끌지 않도록)
        self._normal_w = self._saved_width(_w, _avail)
        self.resize(self._normal_w, self._normal_h)
        # 지난번에 최대화로 쓰던 사람은 최대화로 열어 준다
        self._want_maximized = self._saved_maximized()
        self._center_on_screen()

        # 구글 연결 — 토큰은 계정 폴더가 아니라 **맨 위 폴더**에 있다(계정이 정해지기 전에 읽는다)
        self.gauth = google_client.GoogleAuth(config.base_dir() / "google_token.json")
        # 지난번에 확인한 계정의 폴더를 켜자마자 연다(v1.26) — 인터넷 확인을 기다리지 않고
        # 어제 데이터·설정·시트가 바로 뜬다. 동기화는 확인이 끝난 뒤에만(_account_verified).
        self._provisional_account = config.last_account() if self.gauth.is_connected() else ""
        self._account_verified = False
        self._acct_tries = 0
        if self._provisional_account:
            config.set_account(self._provisional_account)
            self._account_checked = True     # 폴더는 정해졌다 — 자동 백업은 이 폴더로

        # 데이터
        self.todo_file = config.data_file("todos.json")
        self.alarm_file = config.data_file("pcalarms.json")
        self.taskalarm_file = config.data_file("taskalarms.json")
        self.cfg_file = config.data_file("plan_cfg.json")
        self.followup_file = config.data_file("followups.json")
        self.todos: list[TodoItem] = load_list(self.todo_file, TodoItem)
        self.alarms: list[PcAlarm] = load_list(self.alarm_file, PcAlarm)
        QTimer.singleShot(3000, self._tell_broken)
        self.task_alarms = TaskAlarmStore(self.taskalarm_file)
        self.settings = AppSettings.load(self.cfg_file)
        kb_marks.set_favs(getattr(self.settings, "kb_favs", []))   # 자료검색 즐겨찾기(계정마다)
        self.followup_tracker = followup.FollowupTracker(self.followup_file)
        # 다른 PC 기록(Drive)을 한 번 받았나 — 받기 전엔 팔로업을 만들지 않는다(v1.26.1, 겹침)
        self._pulled_once = False
        self.cal_events: list[google_client.CalEvent] = []
        self.gtasks: list[google_client.GoogleTask] = []
        self.week_dates: list[date | None] = []
        self.todo_dates: list[date | None] = []
        self.last_backup: date | None = None
        self.last_fetch = datetime.min
        self._fetch_ok_at = None             # 일정을 마지막으로 제대로 받은 때(아침 자동 새로 받기 — v1.82)
        self._morning_try = datetime.now()
        self._later: dict = {}               # 고치는 창이 닫힌 뒤에 할 일(_when_free)
        self._sync_ok_at = None              # 동기화가 마지막으로 된 때 · 잇달아 실패한 횟수(v1.82)
        self._sync_fails = 0
        self._sync_again = None              # 동기화 도는 중에 또 부탁받음 — 끝나면 한 번 더(None | 수동여부)
        self._todo_old_open = False          # '지난 할일 N건 더 보기' 를 펼쳤나(v1.82)
        self._really_close = False
        self._range = "all"           # 빠른 필터 기본값: 전체 (week/next/all)
        self._dash_open_secs: set = set()   # 대시보드 카드에서 펼친 묶음('N건 더 보기')
        self._dash_hrefs: dict = {}         # 카드 글 속 링크 번호 → 대상
        self._cust_status = ""              # 고객관리 진행현황 칩('' = 전체)
        self._cal_win = None          # 캘린더 창 참조
        self.account_email = ""
        self._app_icon = make_icon()
        # --- 낙관적 UI 상태 (UI 스레드에서만 조작) ---
        self._pending_ops: list[_PendingOp] = []
        self._data_epoch = 0          # 쓰기가 성공할 때마다 +1
        self._write_errors: list[str] = []
        # --- 고객관리(구글 시트) 상태 ---
        self.sheet_rows: list = []
        self.sheet_choices: dict = {}
        self._sheet_dropdowns: dict = {}   # 시트 칸에 걸린 드롭다운 목록(금융사 등 — v1.28.4)
        self._sheet_last_row = 0
        self._sheet_header_row = 0
        self._sheet_pending: list = []   # 아직 시트에 안 올라간 행
        self._summary_data: list = []    # 상단 현황 (테마 전환 시 다시 그린다)
        self._sheet_loaded = False       # 첫 시트 로딩 완료 여부(브리핑 대기용)
        self._sheet_epoch = 0            # 계정·시트가 바뀔 때마다 +1 (늦게 온 결과 버리기)
        self._fired_cal_alarms: set = set()   # (일정, 분) — 중복 알람 방지
        # 안내멘트를 복사한 적 있는 고객 (시작 시 저장분을 읽어온다)
        self._ment_copied: set = self._load_ment_log()
        # 고객ID → [{date, text}] — 이력 타임라인의 직접 메모
        self._notes: dict = self._load_notes()
        # 고객ID → {template, items[]} — 심사서류 체크리스트
        self._docs: dict = self._load_docs()
        # 만기 재계약 상태(v1.26) — {고객열쇠|만기일: {s, at}}
        self._renewals: dict = renewals.load()

        # 저장된 테마 반영 — 이 계정 설정의 테마로 **앱 전체 배색까지** 다시 칠한다(v1.28).
        # ⚠️ 예전엔 테마 이름만 바꾸고 앱 전체(스타일시트·팔레트)는 app.py 가 계정 전에 칠한 것이
        #    그대로 남아, 설정과 다른 테마로 보였다(업데이트로 다시 켤 때마다). v1.26 부터 같은
        #    계정이면 reload_data(→ apply_theme)를 다시 부르지 않아 끝까지 그대로였다.
        theme.set_theme(getattr(self.settings, 'theme', '')
                        or ('dark' if self.settings.dark_mode else 'light'))
        _app = QApplication.instance()
        if _app is not None:
            theme.apply_to_app(_app)

        self.setWindowIcon(self._app_icon)
        self._build_ui()
        self._build_tray()
        self.tab_macro.tray = self.tray      # 카톡 매크로 — 끝나면 풍선 알림 · 도는 동안 풍선말에 진행

        self.sig_tasks_done.connect(self._on_tasks_done)
        self.sig_events_done.connect(self._on_events_done)
        self.sig_fetch_done.connect(self._on_fetch_done)
        self.sig_toast.connect(self._toast)
        self.sig_deliver_cal.connect(self._on_deliver_cal)
        self.sig_deliver_new.connect(self.add_optimistic_event)
        self.sig_follow_done.connect(self._on_follow_done)
        self.sig_account.connect(self._on_account_ready)
        # 사용 제한 · 관리자 지정(v1.40) — 켜자마자 이 PC 에 적어 둔 답으로, 계정이 확인되면 서버에 묻고, 30분마다 다시
        self.sig_member.connect(self._on_member)
        self._member_cache = members.StatusCache()
        self._locking = False
        self._member_timer = QTimer(self)
        self._member_timer.setInterval(self.MEMBER_CHECK_MS)
        self._member_timer.timeout.connect(lambda: self._check_member(getattr(self, "account_email", "")))
        self._member_timer.start()
        QTimer.singleShot(0, self._startup_gate)
        self.sig_google_login.connect(self._on_google_login_done)
        self.sig_synced.connect(self._on_synced)
        self.sig_acct_pushed.connect(self._on_acct_pushed)
        self.sig_kb_pushed.connect(self._on_kb_pushed)
        self.sig_otp.connect(self._on_otp)
        self.sig_sheet_edit.connect(self._on_sheet_edit)
        self.sig_sheet_backup.connect(self._on_sheet_backup)
        self.sig_update.connect(self._on_update_checked)
        self.sig_upd_progress.connect(self._on_upd_progress)
        self.sig_upd_stage.connect(self._on_upd_stage)
        self.sig_news.connect(self._on_news)
        self.sig_write_done.connect(self._on_write_done)
        self.sig_sheet_rows.connect(self._on_sheet_rows)
        self.sig_sheet_written.connect(self._on_sheet_written)
        self.sig_sheet_ments.connect(self._on_sheet_ments)
        self.sig_sheet_docs.connect(self._on_sheet_docs)
        self.sig_sheet_uids.connect(self._on_sheet_uids)
        self.sig_sheet_files.connect(self._on_sheet_files)
        self.sig_extras_failed.connect(self._on_extras_failed)
        self.sig_cust_saved.connect(self._on_cust_saved)
        self.sig_deliver_uid.connect(self._sync_deliver_event)
        self.sig_files_failed.connect(lambda e: QMessageBox.warning(
            self, config.APP_NAME, "고객 정보는 저장했지만 첨부 서류 목록을 시트에 적지 못했습니다:\n"
            + e + "\n\n[수정] 에서 서류를 다시 넣고 [저장] 해 주세요."))
        self.sig_sheet_drops.connect(self._on_sheet_drops)
        self.sig_sheet_rates.connect(self._on_sheet_rates)
        self.sig_sheet_kb.connect(self._on_sheet_kb)
        self.sig_sheet_done.connect(self._on_sheet_done)
        self.sig_monthly.connect(self._on_monthly_written)
        self.sig_sync_done.connect(self._on_sync_done)
        self.sig_push_done.connect(self._on_push_done)
        self.sig_upd_gate.connect(self._on_upd_gate)
        self.sig_sheet_deleted_fail.connect(self._on_sheet_delete_fail)

        # 동기화 푸시 디바운스 타이머
        self._sync_timer = QTimer(self)
        self._sync_timer.setSingleShot(True)
        self._sync_timer.timeout.connect(self._do_sync_push)
        # 창이 닫히길 기다리는 일(_when_free) · 실패한 동기화 다시 하기(1분 뒤)
        self._later_timer = QTimer(self)
        self._later_timer.setInterval(400)
        self._later_timer.timeout.connect(self._run_later)
        self._sync_retry = QTimer(self)
        self._sync_retry.setSingleShot(True)
        self._sync_retry.timeout.connect(lambda: self.sync_now_async(manual=False))

        # 주기 동기화 — 앱을 켜 둔 채 지내도 다른 PC 의 변경을 받는다.
        # 예전엔 켜는 순간에만 받아서, 하루 종일 띄워 두면 영영 못 봤다.
        self._sync_poll = QTimer(self)
        self._sync_poll.timeout.connect(lambda: self.sync_now_async(manual=False))
        self._sync_poll.start(10 * 60 * 1000)
        # 내 계정에서 고친 자료(kb_edits.json)는 작아서 자주 본다 — 웹에서 고친 것이 2분 안에 온다(v1.30)
        self._kb_poll = QTimer(self)
        self._kb_poll.timeout.connect(lambda: self._push_kb_edits(announce=False))
        self._kb_poll.start(2 * 60 * 1000)
        # 휴대폰 인증번호 — MacroDroid 가 쌓는 시트 맨 위를 4초마다 본다(v1.31, otp.py · 설정에서 켠다)
        self._otp = otp.Watcher()
        self._otp_busy = False
        self._otp_skip = 0
        self._otp_errs = 0
        self._otp_tick = 0
        self._otp_timer = QTimer(self)
        self._otp_timer.timeout.connect(self._poll_otp)
        self._otp_timer.start(otp.POLL_MS)
        # 새 PC 에서 처음 켰으면(구글 로그인 전) '처음 설정' 안내를 한 번 띄운다(v1.32)
        QTimer.singleShot(1500, self._maybe_first_run)
        # 바탕화면 캘린더(v1.42) — 켜 두었으면 앱과 함께 뜬다(창은 트레이에 있어도)
        self._desk = None
        QTimer.singleShot(1500, self._desk_start)

        # 쓰기 직후 '할일만' 재조회 (디바운스) — 여러 건이 몰려도 한 번만
        self._task_refetch_timer = QTimer(self)
        self._task_refetch_timer.setSingleShot(True)
        self._task_refetch_timer.timeout.connect(self.fetch_tasks_async)

        # 실패 메시지를 모아 한 창으로
        self._err_timer = QTimer(self)
        self._err_timer.setSingleShot(True)
        self._err_timer.timeout.connect(self._flush_write_errors)

        self.refresh_todo()
        self.refresh_alarm()
        self.update_google_status()
        self.chk_autofetch.setChecked(self.settings.auto_fetch)
        self._last_seen_mtime = self._data_mtime()
        # 고객 목록 저장본 — 켜자마자 지난번 목록을 그린다(새로 읽으면 바꾼다, v1.26)
        self._show_sheet_cache()
        self._apply_news_button()        # 기본 뉴스 문서를 못 여는 계정이면 단추를 숨긴다

        # 시작 시 자동 백업 + 연결 시 계정확인→동기화→불러오기
        self._startup_brief_pending = True
        self._brief_waits = 0
        if self.gauth.is_connected():
            # 백업은 계정이 정해진 뒤에(_on_account_ready) 한다.
            # 여기서 하면 계정 폴더가 아직 안 정해져 엉뚱한 폴더를 백업한다.
            self._start_account_sync()               # 끝에서 fetch_all_async 호출
            if self._provisional_account:
                # 지난번 계정 폴더를 이미 열었다 — 일정·할일도 확인을 기다리지 않고 바로 받는다
                self.lbl_account.setText(self._provisional_account)
                QTimer.singleShot(0, self.fetch_all_async)
            # 네트워크가 아주 느려도 이 시점엔 무조건 표시
            QTimer.singleShot(15000, lambda: self._do_startup_brief(force=True))
        else:
            # 미연결이면 계정 구분이 없으니 지금 백업해도 폴더가 맞다
            self._backup(manual=False)
            QTimer.singleShot(600, lambda: self._do_startup_brief(force=True))

        # 시작 시 업데이트 확인 — 새 판이 있으면 **묻지 않고** 받아서 깐다(v1.23.1, 요청).
        # 지난 업데이트가 실패했으면 먼저 그 이유를 알려 준다.
        updater.clear_attempt_if_done(config.APP_VERSION)
        # 지난 업데이트가 실패했으면 이번에는 자동으로 다시 하지 않는다 — 안내를 읽는 중에
        # 창이 꺼지지 않게(같은 이유로 또 실패하기 쉽다). 다음에 켤 때 한 번 더 해 본다.
        self._update_failed = updater.last_failure()
        QTimer.singleShot(3000, self._tell_update_failure)
        QTimer.singleShot(4000, lambda: self.check_update(manual=False))
        # 켜 둔 채로 지내도(트레이) 몇 시간마다 다시 확인한다(v1.26) — 예전엔 켤 때만 봐서,
        # PC 를 끄지 않고 지내면 새 판(v1.25.x)이 며칠씩 깔리지 않았다.
        # 새 판이 있으면 **쓰지 않을 때**(창이 숨어 있거나 3분 넘게 손대지 않을 때·편집 창 없음)
        # 조용히 받아 바꾸고 다시 켠다 — 트레이였으면 트레이로.
        self._pending_update = None
        self._upd_timer = QTimer(self)
        self._upd_timer.timeout.connect(lambda: self.check_update(manual=False, periodic=True))
        self._upd_timer.start(int(self.UPDATE_CHECK_HOURS * 3600 * 1000))
        self._upd_idle_timer = QTimer(self)
        self._upd_idle_timer.timeout.connect(self._try_pending_update)
        # 지난번 실행(업데이트 · 종료 · 두 번째 실행)이 남긴 임시 폴더를 켜고 1분 뒤 조용히 지운다(v1.28.1)
        self.schedule_temp_cleanup(60)
        # 업데이트가 남긴 사본('_update_…' · '….old')을 지우고, 'PC 시작 시 실행' 이 사본을 가리키면
        # 진짜 파일로 고친다(v1.44). 잘 켜진 뒤(1분)에 — 막 깔린 판이 못 뜨면 .old 로 되돌릴 수 있게.
        QTimer.singleShot(60 * 1000, self._tidy_update_files)

        # 창이 뜬 직후 고객관리 시트를 자동으로 불러온다.
        # (백그라운드 스레드라 시작이 느려지지 않는다. 브리핑의 '안내멘트 미발송'
        #  안내에 필요하므로 너무 늦지 않게 시작한다)
        QTimer.singleShot(800, self._auto_load_sheet)

        self.chk_startup.setChecked(_startup_set())

        # 전역 단축키 (Windows) — 창 열기 + 업무자료 빠른검색
        self.hotkeys = hotkey.HotkeyManager(
            QApplication.instance(), int(self.winId()), self._on_hotkey)
        self.hotkeys.set_callback(hotkey.ID_KB, self.open_kb_search)
        self._kb_quick = None
        QTimer.singleShot(0, self._apply_hotkeys)

        # 1초 타이머
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._on_tick)
        self.timer.start(1000)

    def _do_startup_brief(self, force: bool = False):
        """시작 브리핑을 한 번만 표시 (데이터 로딩 후 또는 타임아웃 시).

        안내멘트 미발송 안내를 담으려면 시트가 필요하므로, 아직 안 왔으면
        잠깐(최대 3회 = 약 6초) 기다렸다가 표시한다.
        """
        if not self._startup_brief_pending:
            return
        if (not force and self.settings.sheet_on and not self._sheet_loaded
                and self._brief_waits < 3):
            self._brief_waits += 1
            QTimer.singleShot(2000, self._do_startup_brief)
            return
        self._startup_brief_pending = False
        self.show_startup_screen()

    # ------------------------------------------------------------ 시작 화면
    def show_startup_screen(self):
        """오늘 브리핑 + 주간 요약을 한 창에 띄운다.

        예전에는 브리핑(항상 위로 뜨는 알람 팝업)과 주간 요약(모달 창)을 잇달아
        띄웠다. 모달이 입력을 전부 가로채서, **위에 보이는 브리핑의 [확인] 은
        안 눌리고 뒤에 깔린 주간 요약만 눌렸다.** 창을 하나로 합쳐 없앤다.

        주간 요약은 설정에서 끌 수 있고(weekly_on), 시트를 아직 못 읽었으면
        그 자리에 이유를 적는다.
        """
        # 이미 떠 있으면 또 띄우지 않는다. 이 창은 모달이라 위에 하나가 더
        # 겹치면 아래 것의 [확인] 이 안 눌린다 — 예전에 브리핑과 주간 요약을
        # 따로 띄웠을 때 겪은 그 문제가 같은 창끼리 다시 생긴다.
        # (시작 브리핑 타이머가 도는 중에 [주간 요약] 을 누르면 실제로 겹친다)
        if getattr(self, "_startup_open", False):
            return
        from .startup_dialog import StartupDialog
        rows = self.sheet_rows if self.settings.weekly_on else []
        self._startup_open = True
        try:
            StartupDialog.show_for(self.build_briefing_html(),
                                   self.build_briefing(),
                                   rows, date.today(), self,
                                   on_news=self._startup_news_cb())
        finally:
            self._startup_open = False

    # ------------------------------------------------------------ 바탕화면 캘린더
    def _desk_start(self):
        if desk_calendar.load_prefs()["on"]:
            self._desk_autostart()
            self._desk_show()

    def _desk_autostart(self):
        """위젯을 쓰면 PC 를 켤 때 일정관리기(와 위젯)가 함께 뜨게 — 'PC 시작 시 실행' 을 켠다(v1.43)."""
        if not _startup_set():
            _set_startup(True)
        if hasattr(self, "chk_startup") and not self.chk_startup.isChecked():
            self.chk_startup.blockSignals(True)
            self.chk_startup.setChecked(True)
            self.chk_startup.blockSignals(False)

    def _desk_show(self):
        if self._desk is None:
            self._desk = desk_calendar.DeskCalendar(self.gauth)
            # 위젯에서 일정 · 할일을 고치면 본창(대시보드 · 알람)도 새로 받는다
            self._desk.changed.connect(
                lambda: self.fetch_all_async() if self.gauth.is_connected() else None)
            self._desk.turned_off.connect(lambda: self._desk_sync_ui(False))
        self._desk.turn_on()

    def _calendars_clear(self):
        """로그아웃 · 다른 계정(v1.81) — 바탕화면 캘린더 · 캘린더 창에 앞 계정의 일정을 남기지 않는다."""
        for w in (self._desk, getattr(self, "_cal_win", None)):
            if w is not None:
                try:
                    w.clear()
                except Exception:
                    pass

    def _desk_sync_ui(self, on: bool):
        """트레이 줄(✓) · 캘린더 창 단추를 지금 상태로 — 서로 다시 부르지 않게 신호를 막고."""
        if hasattr(self, "act_desk"):
            self.act_desk.blockSignals(True)
            self.act_desk.setChecked(on)
            self.act_desk.blockSignals(False)
        if getattr(self, "_cal_win", None) is not None:
            self._cal_win.set_desk_on(on)

    def _desk_toggle(self, on: bool):
        if on:
            self._desk_show()
            self._desk_autostart()
        elif self._desk is not None and self._desk.isVisible():
            self._desk.turn_off()
        else:
            p = desk_calendar.load_prefs()
            p["on"], p["picked"] = False, True
            desk_calendar.save_prefs(p)
        self._desk_sync_ui(on)

    def _startup_news_cb(self):
        """주간 요약 창의 [오늘의 뉴스 보기] — 대시보드 [오늘의 뉴스] 를 감춘 PC 에선 없앤다."""
        if not self._news_doc_id():
            return None
        if hasattr(self, "btn_news") and self.btn_news.isHidden():
            return None
        return lambda owner: self.show_news(over=owner)

    def _on_hotkey(self):
        self.show_window()

    def _apply_hotkeys(self):
        """두 전역 단축키를 설정대로 등록한다(한쪽 실패가 다른 쪽을 막지 않는다)."""
        try:
            self.hotkeys.apply(self.settings)
        except Exception:
            pass
        try:
            self.hotkeys.apply_kb(self.settings)
        except Exception:
            pass

    # ------------------------------------------------------------ 테마
    def _apply_side_theme(self):
        self.sidebar.apply_theme()      # 메뉴 아이콘을 새 테마 색으로 다시 그린다
        self.refresh_dashboard()        # 카드 글의 색도 테마를 따른다

    def apply_theme(self):
        theme.set_theme(getattr(self.settings, "theme", "")
                        or ("dark" if self.settings.dark_mode else "light"))
        app = QApplication.instance()
        if app:
            theme.apply_to_app(app)   # 스타일시트 + 팔레트 함께
        self._apply_side_theme()
        if hasattr(self, "btn_google"):
            self.btn_google.apply_theme()   # 구글 단추는 제 배색을 따로 쓴다
        self.refresh_calendar()
        self.refresh_todo()
        self.refresh_alarm()
        if getattr(self, "_summary_data", None):
            self._show_summary(self._summary_data)   # 색상 다시 계산
        if hasattr(self, "tbl_cust"):
            self.tbl_cust.setStyleSheet(self._cust_table_css())
            self.refresh_customers()
        if hasattr(self, "tab_comm"):
            self.tab_comm.apply_theme()
        if hasattr(self, "tab_files"):
            self.tab_files.apply_theme()
        if hasattr(self, "tab_greet"):
            self.tab_greet.apply_theme()
        if hasattr(self, "tab_kb"):
            self.tab_kb.apply_theme()
        if hasattr(self, "tab_promo"):
            self.tab_promo.apply_theme()
        if hasattr(self, "tab_macro"):
            self.tab_macro.apply_theme()
        # 캘린더 창이 열려 있으면 그 창의 배경·글자색도 함께 갱신
        if self._cal_win is not None:
            try:
                self._cal_win.apply_theme()
            except Exception:
                pass

    # ------------------------------------------------------------ 계정 / 동기화
    # 인터넷이 늦게 붙을 때 계정 확인을 다시 하는 간격(초) — 켜 둔 동안 계속, 점점 길게
    ACCOUNT_RETRY_SEC = (15, 30, 60, 120, 300)

    def _start_account_sync(self, relogin: bool = False):
        if relogin:
            # 새로 로그인했다 — 새 계정을 확인하기 전에는 지금 폴더를 그 계정으로 올리면 안 된다
            self._account_verified = False
            self._acct_tries = 0
        if getattr(self, "_acct_checking", False) or (self._account_verified and not relogin):
            return
        self._acct_checking = True

        def worker():
            email, why = "", "net"
            try:
                email, why = google_client.get_user_email(self.gauth, detail=True)
            except Exception:
                email, why = "", "net"
            self.sig_account.emit(email, why)
        threading.Thread(target=worker, daemon=True).start()

    def _on_account_ready(self, email: str, why: str = ""):
        self._acct_checking = False
        # 계정 확인이 (성공이든 실패든) 끝났다 — 이제부터 틱 백업이 이 폴더를 본다
        self._account_checked = True
        if not email:
            # 계정을 확인하지 못하면 어느 폴더가 이 사람 데이터인지 **확실히는** 모른다.
            # 이때 동기화를 강행하면 공용 폴더(대개 비어 있음)를 번들로 올려
            # 다른 PC 의 데이터까지 지워버린다. 그래서 확인될 때까지 동기화하지 않는다.
            # (지난번 계정 폴더는 이미 열어 두었다 — 보여 주기만 한다)
            first = self._acct_tries == 0
            if why == "net" and self.gauth.is_connected():
                # PC 를 켠 직후처럼 인터넷이 아직 — 조금 뒤 다시(켜 둔 동안 계속)
                wait = self.ACCOUNT_RETRY_SEC[min(self._acct_tries, len(self.ACCOUNT_RETRY_SEC) - 1)]
                self._acct_tries += 1
                who = self._provisional_account or config.current_account()
                self.lbl_account.setText((who + " · " if who else "")
                                         + "인터넷 연결을 기다리는 중(동기화는 연결 뒤에)")
                QTimer.singleShot(wait * 1000, self._start_account_sync)
            else:
                self.lbl_account.setText("계정 확인 실패 — 동기화를 건너뜁니다")
            if first:
                self._backup(manual=False)
                self.fetch_all_async()
            return
        before = config.current_account()
        self._acct_tries = 0
        self._account_verified = True
        self.account_email = email
        # 회원 목록(v1.37) — 이 계정이 일정관리기를 쓴다고 서버에 알린다(하루 한 번 · 조용히). 지점장이면 [회원 목록]
        members.report_async(self.gauth, email, "planner", config.APP_VERSION)
        # 접속 표시(v1.68.0) — 지금 켜 있음을 알리고 4분마다 다시(지점장 회원 목록의 초록 O)
        members.ping_async(self.gauth, "planner", config.APP_VERSION)
        if getattr(self, "_online_timer", None) is None:
            self._online_timer = QTimer(self)
            self._online_timer.setInterval(members.PING_SEC * 1000)
            self._online_timer.timeout.connect(
                lambda: getattr(self, "_account_verified", False)
                and members.ping_async(self.gauth, "planner", config.APP_VERSION))
        self._online_timer.start()
        self.sidebar.btn_members.setVisible(config.is_owner(email))
        self.settle_menu.account(email)      # 직원 정산 권한(v1.69.0)
        self._check_member(email)            # 사용 제한 · 관리자 지정(v1.40)
        self._omok_account(email)            # 숨은 오목 — 초대가 오면 화면 맨 위에 묻는다
        self.tab_macro._paint_where()
        config.set_account(email)
        config.remember_account(email)
        self._provisional_account = email
        self.lbl_account.setText(email)
        sync.migrate_legacy()
        if before != email:
            # 지난번 계정과 다르다(또는 처음) — 이 계정 폴더로 다시 읽는다.
            # 들고 있던 시트 줄은 다른 계정 시트의 것일 수 있다 → 비우고 새로 읽는다.
            self._calendars_clear()
            if before:
                self._reset_sheet_cache()
                self._auto_load_started = False
            self.reload_data()   # 계정 폴더 기준으로 다시 로드
            self._show_sheet_cache()      # 그 계정의 저장해 둔 목록부터
        elif hasattr(self, "tab_kb"):
            self.tab_kb.set_account(email)   # 같은 폴더라 다시 읽지 않는다 — 계정만 알린다
        # 이제야 이 계정의 시트 설정을 알 수 있다 → 바로 불러오기 시도
        # (지난번 계정 폴더로 켰으면 이미 불러오는 중이거나 다 읽었다 — 그대로 둔다)
        self._auto_load_sheet()
        self.fetch_rates_async()      # 공유 수당율(전용 시트)도 함께 받아온다
        self.fetch_kb_async()         # 공유 업무자료도 같은 시트에서 받아온다
        # 계정 폴더가 정해진 뒤에야 '그 사람의' 데이터를 백업할 수 있다
        self._backup(manual=False)

        # Drive 에서 최신본 받아오기(백그라운드) — 동기화 묶음 + 계정 설정 파일(v1.32.1, 웹·다른 PC 에서 정한 시트·폴더)
        def worker():
            changed, self._pull_err = False, ""
            try:
                changed = sync.pull(self.gauth)
            except Exception as e:
                self._pull_err = str(e)[:400] or "오류"
            self._acct_remote = account_settings.fetch(self.gauth)
            self.sig_synced.emit(changed)
        threading.Thread(target=worker, daemon=True).start()

    # ---- 고치는 창이 열려 있으면 미루기(v1.82) ----
    # 예전엔 설정 · 알람 · 할일 창을 열어 둔 사이 동기화가 끝나면 목록과 설정을 통째로 새로 읽어,
    # 그 창이 붙들고 있던 것은 버려진 옛 것이 됐다 — [확인] 을 눌러도 저장되지 않았다.
    _READ_ONLY_WINDOWS = ("StartupDialog", "NewsDialog", "ChangelogWindow", "ChangeLogDialog", "MembersDialog",
                          "StatusDialog", "MonthlyDialog", "AttachViewer", "DocViewer", "HistoryDialog", "LockDialog",
                          "QMessageBox")

    def _editing_window(self) -> bool:
        """무언가 고치는 창이 떠 있나(보기만 하는 창은 뺀다). 그 위에 물음 창이 떠 있어도 안다."""
        return any(w.isModal() and w.isVisible() and type(w).__name__ not in self._READ_ONLY_WINDOWS
                   for w in QApplication.topLevelWidgets())

    def _when_free(self, name: str, fn) -> bool:
        """고치는 창이 없으면 지금, 있으면 닫힌 뒤에(같은 이름은 한 번만) → 지금 했으면 True."""
        if not self._editing_window() and not self._later:
            fn()
            return True
        self._later[name] = fn
        self._later_timer.start()
        return False

    def _run_later(self):
        if self._editing_window():
            return
        self._later_timer.stop()
        jobs, self._later = self._later, {}
        for fn in jobs.values():
            fn()

    # ---- 동기화가 되고 있나(v1.82 · 제-3) ----
    def _note_sync(self, err: str) -> None:
        """동기화 결과를 적어 두고, 잇달아 실패하면 왼쪽 메뉴 계정 아래에 알린다."""
        if not err:
            self._sync_ok_at = datetime.now()
            self._sync_fails = 0
            self._sync_retry.stop()
            self.sidebar.set_sync_note("")
            self.lbl_account.setToolTip(f"마지막 동기화 {self._sync_ok_at:%H:%M}")
            return
        self._sync_fails += 1
        if self._sync_fails == 1:
            self._sync_retry.start(60 * 1000)      # 잠깐의 실패일 수 있다 — 1분 뒤 한 번 더 해 보고 알린다
            return
        at = self._sync_ok_at
        when = ("아직 한 번도 안 됨" if at is None else
                f"마지막 성공 {at:%H:%M}" if at.date() == date.today() else f"마지막 성공 {at:%m/%d %H:%M}")
        self.sidebar.set_sync_note(f"동기화 안 됨 · {when}",
                                   "다른 PC 와 주고받지 못하고 있습니다. 이 PC 에 저장은 되며, 10분마다 다시 해 봅니다.\n\n"
                                   + err.splitlines()[0][:160])

    def sync_now_async(self, manual: bool = False):
        """받고 → 합쳐서 올린다. 주기 타이머와 [지금 동기화] 가 함께 쓴다."""
        if not self.gauth.is_connected():
            if manual:
                QMessageBox.information(
                    self, config.APP_NAME,
                    "구글에 연결되어 있지 않습니다.\n[설정] 에서 Google 로그인을 먼저 해 주세요.")
            return
        if not self._account_verified:
            # ⚠️ 계정을 아직 인터넷으로 확인하지 못했다 — 어느 계정 묶음에 올릴지 확실하지 않다.
            #    예전엔 확인에 실패해도 10분마다 여기로 와서 공용 폴더를 올렸다.
            if manual:
                QMessageBox.information(
                    self, config.APP_NAME,
                    "아직 구글 계정을 확인하지 못했습니다(인터넷 연결을 기다리는 중).\n"
                    "연결되면 저절로 동기화합니다.")
            if not getattr(self, "_acct_checking", False):
                self._start_account_sync()
            return
        if getattr(self, "_syncing", False):
            self._sync_again = bool(manual or self._sync_again)
            return                      # 앞의 동기화가 아직 도는 중 — 끝나면 한 번 더
        self._syncing = True

        def worker():
            changed, err = False, ""
            try:
                changed = sync.sync_now(self.gauth)
            except sync.PushFailed as e:     # 받기는 됐다 — 받은 것은 화면에 반영한다(v1.82)
                changed, err = e.changed, str(e)[:400] or "올리지 못했습니다"
            except Exception as e:
                err = str(e)[:400]           # 둘째 줄의 '무엇을 하면 되는지' 까지(v1.31.3)
            self._acct_remote = account_settings.fetch(self.gauth) if not err else None
            self.sig_sync_done.emit(changed, err, manual)
        threading.Thread(target=worker, daemon=True).start()

    def _sync_finished(self) -> None:
        self._syncing = False
        again, self._sync_again = self._sync_again, None
        if again is not None:
            QTimer.singleShot(0, lambda: self.sync_now_async(manual=again))

    def _on_sync_done(self, changed: bool, err: str, manual: bool):
        self._sync_finished()
        self._note_sync(err)
        now = True
        if changed:
            now = self._when_free("remote", lambda: self._take_remote(tell=not manual))
        self._when_free("account", self._adopt_account_settings)   # 웹·다른 PC 에서 바꾼 시트·서류 폴더(v1.32.1)
        if not manual:
            return
        got = ("다른 PC의 변경사항을 받아 반영했습니다." if now else
               "다른 PC의 변경사항을 받았습니다.\n열어 둔 창을 닫으면 화면에 반영합니다.")
        if err and changed:
            QMessageBox.warning(self, config.APP_NAME, got + "\n\n이 PC의 내용은 올리지 못했습니다:\n" + err)
        elif err:
            QMessageBox.warning(self, config.APP_NAME, "동기화 실패:\n" + err)
        elif changed:
            QMessageBox.information(self, config.APP_NAME, got)
        else:
            QMessageBox.information(self, config.APP_NAME,
                                    "이미 최신입니다. 이 PC의 내용도 올렸습니다.")

    # 다른 PC 에서 받은 설정이 바뀌었을 때 알려 줄 이름(v1.82 · 제-13) — 여기 없는 칸은 말하지 않는다
    CFG_NAMES = {
        "followMent": "출고 안내멘트", "renewMent": "재계약 안내멘트", "followMonths": "출고 후 안내",
        "followOn": "출고 후 안내", "followTime": "출고 후 안내", "followKeyword": "출고 후 안내",
        "expiryMonths": "만기 알림", "calReminderOn": "일정 미리 알림", "calReminderMin": "일정 미리 알림",
        "weeklyOn": "주간 요약", "weeklyDay": "주간 요약", "sheetId": "고객관리 시트", "sheetName": "고객관리 시트",
        "sheetOn": "고객관리 시트", "filesDir": "서류 폴더", "filesDriveFolder": "서류 폴더", "theme": "테마",
        "newsDoc": "뉴스 문서", "branchCal": "지점 캘린더", "promoSheet": "프로모션 시트", "promoTab": "프로모션 시트",
        "otpSheet": "인증문자 시트", "otpTab": "인증문자 시트", "monthlyOn": "월 마감", "sheetBackup": "시트 백업",
        "autoFetch": "자동갱신", "deliverToCalendar": "출고 일정 등록", "followToCalendar": "출고 후 안내",
    }

    def _cfg_changes(self, before: dict) -> list:
        """받기 전 설정과 지금이 다른 것의 이름들."""
        now, out = self.settings.to_json(), []
        for k, name in self.CFG_NAMES.items():
            if before.get(k) != now.get(k) and name not in out:
                out.append(name)
        return out

    def _take_remote(self, tell: bool = True):
        """다른 PC 에서 받은 것을 화면에 반영한다."""
        before = self.settings.to_json()
        self.reload_data()
        # 아직 옛 판인 다른 PC 가 그사이 자동 규칙으로 만든 할일도 거둔다(v1.28)
        QTimer.singleShot(0, self._cleanup_auto_rule_todos)
        self.refresh_calendar()
        self.refresh_todo()
        self.refresh_alarm()
        names = self._cfg_changes(before)
        if tell or names:
            self.sig_toast.emit(config.APP_NAME, "다른 PC의 변경사항을 받았습니다."
                                + (f"\n바뀐 설정: {' · '.join(names)}" if names else ""))
        # 다른 곳에서 할일 · 일정을 만졌다는 뜻이다 — 구글 것도 새로 받는다(v1.82, 며칠 켜 둔 PC)
        if self.gauth.is_connected() and (datetime.now() - self.last_fetch).total_seconds() >= 120:
            self.fetch_all_async()

    def _on_synced(self, changed: bool):
        self._pulled_once = True        # 이제 팔로업을 검사해도 된다(아래 fetch_all → _run_followups)
        self._note_sync(getattr(self, "_pull_err", ""))

        def take():
            if changed:
                self.reload_data()
                self.refresh_todo()          # 받은 할일 · 알람을 바로(구글 조회가 실패해도 보이게)
                self.refresh_alarm()
                self.sig_toast.emit(config.APP_NAME, "다른 PC의 변경사항을 동기화했습니다.")
            # 설정 창 안에서 로그인하며 고친 것(그 계정 폴더로 옮겨 담는다) → 구글 계정에 저장된 시트·서류 폴더
            self._apply_carry()
            self._adopt_account_settings()
        self._when_free("first", take)
        if hasattr(self, "bizcard"):
            # 명함 사진(채널마다) — 동기화로 채널 목록까지 받은 뒤에 맞춘다: 다른 PC 에서 바꾼 것 받기 · 못 올린 것 올리기
            self.bizcard.sync_async(self.gauth, [it.get("name", "") for it in getattr(self.tab_greet, "items", [])])
        if hasattr(self, "tab_macro"):
            self.tab_macro.sync()        # 카톡 매크로 발송 간격 · 자주 쓰는 문구(계정 ↔ 이 PC)
        # 자동 규칙을 없앴다(v1.28) — 그것이 만든, 아직 안 한 할일을 거둔다(받은 뒤라 덮어쓰지 않는다)
        QTimer.singleShot(0, self._cleanup_auto_rule_todos)
        # 받기 전에 시트를 먼저 다 읽었으면 그때 미뤄 둔 월 마감을 지금(v1.27)
        if self._sheet_loaded:
            QTimer.singleShot(0, self._maybe_auto_monthly)
        # 원격 초기 시드/수렴을 위해 로컬 상태를 한 번 업로드 예약
        self._touch_sync()
        self.fetch_all_async()

    def reload_data(self):
        """현재 데이터 폴더에서 모델을 다시 읽고 UI/설정을 갱신."""
        self.todo_file = config.data_file("todos.json")
        self.alarm_file = config.data_file("pcalarms.json")
        self.taskalarm_file = config.data_file("taskalarms.json")
        self.cfg_file = config.data_file("plan_cfg.json")
        self.followup_file = config.data_file("followups.json")
        self.todos = load_list(self.todo_file, TodoItem)
        self.alarms = load_list(self.alarm_file, PcAlarm)
        self.task_alarms = TaskAlarmStore(self.taskalarm_file)
        self.settings = AppSettings.load(self.cfg_file)
        kb_marks.set_favs(getattr(self.settings, "kb_favs", []))   # 자료검색 즐겨찾기(계정마다)
        self.followup_tracker = followup.FollowupTracker(self.followup_file)
        self._ment_copied = self._load_ment_log()
        self._notes = self._load_notes()
        self._docs = self._load_docs()
        self._renewals = renewals.load()
        if hasattr(self, "tab_greet"):
            self.tab_greet.reload()      # 계정이 바뀌면 그 계정의 문구로
        if hasattr(self, "bizcard"):
            self.bizcard.load_local()    # 계정이 바뀌면 그 계정의 명함 사진으로
        if hasattr(self, "tab_kb"):
            self.tab_kb.set_account(getattr(self, "account_email", ""))
            self.tab_kb.reload()
        if hasattr(self, "tab_files"):
            # 설정 객체를 통째로 새로 읽었으므로 탭에도 새것을 넘긴다.
            # (탭은 창의 설정을 직접 보기도 하지만, 여기서도 확실히 맞춰 둔다)
            self.tab_files.set_settings(self.settings)
            # 계정 · 서류 폴더 설정이 바뀌었을 때만 처음부터 다시 읽는다(v1.68.0).
            # 예전엔 동기화로 다른 PC 의 할일 하나만 받아도 여기서 고객정보 탭을 처음 상태로 돌려,
            # 다시 열면 맨 위 폴더부터 · 검색 목록까지 처음부터 읽느라 한참 기다렸다.
            fkey = self._files_key_now()
            if fkey != getattr(self, "_files_key", None):
                self._files_key = fkey
                self._files_loaded = False
        if hasattr(self, "tab_promo"):
            # 계정이 바뀌면 저장본(계정 폴더)·볼 권한도 다르다 — 처음 상태로, 시트도 그 계정 설정대로
            self.tab_promo.set_where(self.settings.promo_sheet, self.settings.promo_tab)
            self.tab_promo.reset()
        if hasattr(self, "btn_follow_ment"):
            self.btn_follow_ment.setText(followup.button_text(self.settings))
        if hasattr(self, "tab_greet"):
            self.tab_greet.set_template_specs(self._ment_specs())   # 계정마다 글이 다르다
        # 설정 파생 UI 반영
        self.chk_autofetch.blockSignals(True)
        self.chk_autofetch.setChecked(self.settings.auto_fetch)
        self.chk_autofetch.blockSignals(False)
        self.apply_theme()
        self._apply_hotkeys()
        self._apply_news_button()
        self._last_seen_mtime = self._data_mtime()
        QTimer.singleShot(1500, self._tell_broken)       # 깨진 할일·알람 파일을 되살렸으면 알린다(v1.64.2)

    def _tell_broken(self):
        """깨진 할일·알람 파일을 만나 따로 남기고 백업에서 되살렸다 — 조용히 넘기지 않는다(v1.64.2)."""
        from . import models as _m
        got, _m.BROKEN[:] = list(_m.BROKEN), []
        if not got:
            return
        names = {"todos.json": "할일", "pcalarms.json": "PC 알람", "taskalarms.json": "구글 할일 알람",
                 "plan_cfg.json": "설정"}
        lines = []
        for name, when in got:
            what = names.get(name, name)
            if when:
                w = f"{when[:4]}-{when[4:6]}-{when[6:8]} {when[9:11]}:{when[11:13]}" if len(when) >= 13 else when
                lines.append(f"· {what}: 파일이 깨져 {w} 백업으로 되살렸습니다.")
            else:
                lines.append(f"· {what}: 파일이 깨졌는데 되살릴 백업이 없어 "
                             + ("기본값으로 열었습니다." if name == "plan_cfg.json" else "빈 목록으로 열었습니다."))
        crashlog.note("깨진 목록 파일: " + ", ".join(n for n, _w in got))
        QMessageBox.warning(self, config.APP_NAME,
                            "\n".join(lines) + "\n\n깨진 파일은 계정 폴더에 '….broken-날짜' 로 남겨 두었습니다."
                            "\n(다른 PC 와 동기화돼 있으면 잠시 뒤 최신 것으로 맞춰집니다)")

    def _touch_sync(self):
        """데이터 변경 후 호출 → 잠시 뒤 Drive 로 업로드(디바운스).

        업로드는 온라인일 때만 하지만, **로컬이 바뀐 시각은 항상** 남긴다.
        안 그러면 오프라인에서 한 작업이 다음 실행의 pull 에 덮어써진다.
        """
        sync.touch_local()
        if self.gauth.is_connected():
            self._sync_timer.start(2500)

    def _data_mtime(self) -> float:
        m = 0.0
        for f in (self.todo_file, self.alarm_file, self.taskalarm_file,
                  self.cfg_file, self.followup_file):
            try:
                # exists() 도 결국 stat 이다. 한 번만 부르고 없으면 넘어간다.
                m = max(m, f.stat().st_mtime)
            except OSError:
                pass
        return m

    # 파일이 바뀌었는지 다시 보는 간격(초). 1초 타이머마다 보면 파일 다섯 개를
    # 하루 43만 번 들여다보게 되는데, 바뀌자마자 올려야 할 만큼 급한 일이 아니다
    # (어차피 올리는 것도 2.5초 미뤄 두고 모아서 한다).
    AUTOSYNC_EVERY = 5

    def _maybe_autosync(self):
        """로컬 데이터 파일이 바뀌었으면(어느 경로로든) 업로드 예약."""
        if not self.gauth.is_connected():
            return
        self._autosync_tick = getattr(self, "_autosync_tick", 0) + 1
        if self._autosync_tick % self.AUTOSYNC_EVERY:
            return
        m = self._data_mtime()
        if m > self._last_seen_mtime + 0.001:
            self._last_seen_mtime = m
            self._touch_sync()

    def _do_sync_push(self):
        if not self.gauth.is_connected():
            return
        if not self._account_verified:
            return          # 확인되면 _on_synced 가 한 번 올린다(고친 시각은 이미 남겼다)
        if getattr(self, "_syncing", False):
            self._sync_timer.start(2500)     # 주고받는 중 — 끝난 뒤에(둘이 같이 쓰지 않게)
            return
        self._syncing = True

        def worker():
            changed, err = False, ""
            try:
                changed = sync.push(self.gauth)
            except sync.PushFailed as e:
                changed, err = e.changed, str(e)[:400] or "올리지 못했습니다"
            except Exception as e:
                err = str(e)[:400] or "올리지 못했습니다"
            self.sig_push_done.emit(changed, err)
        threading.Thread(target=worker, daemon=True).start()

    def _on_push_done(self, changed: bool, err: str):
        """바뀐 것 올리기가 끝났다 — 예전엔 실패해도 조용했고, 올리는 사이 받은 것은 화면에 안 나왔다."""
        self._sync_finished()
        self._note_sync(err)
        if changed:
            self._when_free("remote", self._take_remote)

    # 저장 + 동기화 예약 헬퍼
    def _save_todos(self):
        save_list(self.todo_file, self.todos)
        self._touch_sync()

    def _save_alarms(self):
        save_list(self.alarm_file, self.alarms)
        self._touch_sync()

    def _save_task_alarms(self):
        self.task_alarms.save()
        self._touch_sync()

    def _save_settings(self):
        self.settings.save(self.cfg_file)
        self._touch_sync()

    # ------------------------------------------------------------ 캘린더 창
    def open_calendar(self, goto: date | None = None):
        if not self.gauth.is_connected():
            QMessageBox.information(self, config.APP_NAME,
                                    "먼저 [설정]에서 Google 로그인 하세요.")
            return
        if self._cal_win is None:
            self._cal_win = CalendarWindow(self.gauth, self)
            self._cal_win.desk_toggled.connect(self._desk_toggle)
        self._cal_win.set_desk_on(desk_calendar.load_prefs()["on"])
        self._cal_win.show()
        self._cal_win.raise_()
        self._cal_win.activateWindow()
        if isinstance(goto, date):
            self._cal_win.goto_date(goto)

    # ⚠️ 캘린더 창은 CalendarWindow 쪽에서 **따로 뜨는 창**으로 만든다
    #    (Qt.Window). 예전엔 이 창의 자식 위젯이라 이 창보다 넓게 만들어도
    #    넘치는 만큼 잘려 나갔다 — 오른쪽 일정 열이 통째로 안 보이고, 손으로
    #    창을 넓혀야 나타났다. 그때는 여는 김에 이 창을 340px 넓혀 자리를
    #    만들어 줬는데, 이 창 크기가 제멋대로 바뀌는 게 더 불편했다.
    #    이제 캘린더는 제 크기를 스스로 갖고, 이 창은 건드리지 않는다.

    def _on_week_dblclick(self, index):
        """이번주 일정을 더블클릭 → 캘린더 창을 그 날짜로 연다."""
        r = index.row()
        d = self.week_dates[r] if 0 <= r < len(self.week_dates) else None
        self.open_calendar(goto=d)

    def add_optimistic_event(self, ev) -> None:
        """캘린더 창에서 방금 추가한 일정을 재조회 없이 이번주 목록에 바로 반영."""
        self.cal_events = sorted(list(self.cal_events) + [ev], key=lambda e: e.start)
        self.refresh_calendar()

    # ------------------------------------------------------------ 빠른 필터
    def _on_range_changed(self, _idx):
        self._range = self.cmb_range.currentData() or "week"
        self.refresh_calendar()
        self.refresh_todo()

    def _range_bounds(self):
        """(start, end) 반개구간. all 이면 None."""
        today = date.today()
        if self._range == "week":
            return today, today + timedelta(days=7)
        if self._range == "next":
            return today + timedelta(days=7), today + timedelta(days=14)
        return None

    # ------------------------------------------------------------ 업데이트
    UPDATE_CHECK_HOURS = 3          # 켜 둔 동안 이 간격으로 다시 확인(v1.26)
    UPDATE_IDLE_SEC = 180           # 창이 보이면 PC 를 이만큼 안 만질 때 바꾼다(쓰는 중에 꺼지지 않게)

    def check_update(self, manual: bool, periodic: bool = False):
        if getattr(self, "_auto_updating", False):
            prog = getattr(self, "_upd_prog", None)
            if manual and prog is not None:
                prog.pop()                      # 이미 받는 중 — 진행 창을 다시 앞으로(v1.27)
            return
        if getattr(self, "_upd_checking", False):
            return
        self._upd_checking = True
        self._periodic_check = periodic

        def worker():
            try:
                res = updater.check()
                self.sig_update.emit(res, "", manual)
            except Exception as e:
                self.sig_update.emit(None, str(e), manual)
        threading.Thread(target=worker, daemon=True).start()

    def _try_pending_update(self):
        """켜 둔 채로 찾은 새 판 — 쓰지 않을 때(창이 숨었거나 3분 넘게 손대지 않음 · 편집 창 없음) 바꾼다."""
        res = self._pending_update
        if res is None:
            self._upd_idle_timer.stop()
            return
        if self._restart_blocked():
            return                              # 고치는 중 · 저장 중 · 매크로 발송 중 — 1분 뒤 다시 본다
        if self.isVisible() and not self.isMinimized():
            idle = updater.idle_seconds()
            if idle is None or idle < self.UPDATE_IDLE_SEC:
                return                          # 지금 쓰는 중 — 1분 뒤 다시 본다
        self._pending_update = None
        self._upd_idle_timer.stop()
        ver = res["version"]
        if updater.attempts(ver) >= updater.AUTO_MAX_TRIES:
            return
        updater.note_attempt(ver)
        self._auto_updating = True
        self._begin_update(res, manual=False)

    def _restart_blocked(self) -> bool:
        """지금 껐다 켜면 하던 일이 날아가나 — 고치는 창 · 자료 고치는 중 · 구글에 쓰는 중 · 카톡 매크로 발송 중."""
        if QApplication.activeModalWidget() is not None:
            return True                         # 고객 수정·설정 같은 창
        if hasattr(self, "tab_macro") and self.tab_macro.busy():
            return True
        try:
            if hasattr(self, "tab_kb") and self.tab_kb._editing():
                return True                     # 자료검색에서 글을 고치는 중
        except Exception:
            pass
        return bool(getattr(self, "_sheet_pending", None)) or any(op.epoch == 0 for op in self._pending_ops)

    def _on_upd_gate(self, gate) -> None:
        """새 판을 다 받았다 — 하던 일이 끝났으면 바꾸게 하고, 아니면 1초마다 다시 본다(v1.82)."""
        if not self._restart_blocked():
            gate.set()
            return
        prog = getattr(self, "_upd_prog", None)
        if prog is not None and prog.state != "wait":
            prog.waiting()
        QTimer.singleShot(1000, lambda: self._on_upd_gate(gate))

    def _on_update_checked(self, res, err, manual):
        if res != "__applied__":
            self._upd_checking = False
        periodic = getattr(self, "_periodic_check", False)
        if res == "__applied__":
            # 교체 배치가 실행됨 → 바로 끝낸다(배치가 우리가 끝나기를 기다린다).
            # ⚠️ QApplication.quit() 로 끝내면 파이썬 마무리 정리에서 멈춰 프로그램이 남는
            #    일이 있었다 — 그러면 새 판이 '이미 실행 중' 으로 보고 꺼졌다(v1.22.1 무한
            #    업데이트). 저장할 것은 _shutdown 에서 끝내고 곧바로 끝낸다.
            prog = getattr(self, "_upd_prog", None)
            if prog is not None:
                # '바꾸는 중 — 잠시 뒤 새 버전이 저절로 켜집니다' 를 읽을 틈(배치는 1초마다 우리가
                # 끝났는지 본다 — 조금 늦게 끝나도 된다)
                prog.applying()
                end = time.monotonic() + 0.9
                while time.monotonic() < end:
                    QApplication.processEvents()
                    time.sleep(0.03)
            self._really_close = True
            self._shutdown()
            crashlog.clean_exit()
            crashlog.shutdown()
            # 부모(임시 폴더를 풀어 놓은 쪽)를 먼저 끝낸다 — 끝날 때 그 폴더를 지우려다 막혀(백신 등)
            # 15초 뒤 'Failed to remove temporary directory' 경고 창을 띄웠다(v1.28.1, 지점장 PC).
            # 남은 폴더는 새 판이 켜지고 1분 뒤 지운다(cleanup_old_temp).
            updater.release_bootloader()
            os._exit(0)
            return                          # (끝나지 않는 경우는 없지만 — 아래로 흘러가지 않게)
        if err:
            was = getattr(self, "_auto_updating", False)
            self._auto_updating = False
            prog = getattr(self, "_upd_prog", None)
            if manual:
                if prog is not None:
                    prog.close()
                QMessageBox.warning(self, config.APP_NAME, "업데이트 실패:\n" + err)
            elif was:
                if prog is not None and prog.isVisible():
                    prog.failed(err)             # 진행 창에 까닭을 잠깐 보여 주고 닫는다(v1.27)
                else:
                    self.sig_toast.emit(config.APP_NAME, "자동 업데이트를 받지 못했습니다 — 몇 시간 뒤 확인 때 "
                                                         "저절로 다시 해 봅니다.")
            return
        if not res:
            if manual:
                QMessageBox.information(self, config.APP_NAME,
                                       f"현재 최신 버전입니다. (v{config.APP_VERSION})")
            return
        if not updater.is_frozen():
            if manual:
                QMessageBox.information(
                    self, config.APP_NAME,
                    "개발 모드에서는 자동 교체가 되지 않습니다.\n"
                    f"릴리스에서 {config.UPDATE_ASSET_NAME} 를 받아 사용하세요.")
            return
        if not manual:
            # 묻지 않고 받는다. 단 같은 판에서 두 번 실패했으면 그만둔다
            # (안 그러면 켤 때마다 꺼졌다 켜지기를 되풀이한다). 그때는 한 번 알린다(창 대신 알림).
            ver = res["version"]
            if getattr(self, "_update_failed", "") and not periodic:
                return                  # 켜자마자 또 하지 않는다 — 몇 시간 뒤 확인 때 다시
            if updater.attempts(ver) >= updater.AUTO_MAX_TRIES:
                if not getattr(self, "_auto_stop_told", False):
                    self._auto_stop_told = True
                    self.sig_toast.emit(config.APP_NAME,
                                        f"새 버전 {ver} 자동 업데이트가 {updater.AUTO_MAX_TRIES}번 실패해 "
                                        "건너뜁니다 — 트레이 아이콘 → [업데이트 확인] 으로 다시 할 수 있습니다.")
                return
            if periodic:
                # 켜 둔 채로 찾았다 — 쓰지 않을 때 바꾼다(1분마다 본다)
                self._pending_update = res
                self._upd_idle_timer.start(60 * 1000)
                self._try_pending_update()
                return
            if self._restart_blocked():
                self._pending_update = res      # 켜자마자 고객 수정 같은 창을 열었다 — 닫은 뒤에(v1.82)
                self._upd_idle_timer.start(60 * 1000)
                return
            updater.note_attempt(ver)
            self._auto_updating = True
            self._begin_update(res, manual=False)
            return
        # [업데이트 확인] 을 눌렀다 — 묻지 않고 바로 받는다(v1.26, 요청)
        self._auto_updating = True
        self._begin_update(res, manual=True)

    def _tidy_update_files(self):
        if not updater.is_frozen() or sys.platform != "win32":
            return
        # 'PC 시작 시 실행' 이 사본을 가리키면 먼저 진짜로 고친다(v1.48) — 예전엔 진짜로 돌 때만 고쳐, PC 를 켤 때마다
        # 사본이 떠서 그 파일이 잠긴 채였다(지점장 PC: 껐다 켜도 지워지지 않음).
        try:
            _fix_startup_path()
        except Exception:
            pass
        if updater.is_stray():
            # 아직 사본('_update_…')으로 돌고 있다(v1.46 — 켤 때 다른 판이 떠 있어 못 옮겼던 경우 등).
            # 지점장 PC: 사본이 켜진 채라 그 파일과 옛 사본의 .old 가 '열려 있어' 지워지지 않았다.
            # → 진짜 자리로 옮겨 다시 켠다(업데이트처럼 1~2초 꺼졌다 켜진다 · 트레이였으면 트레이로).
            updater.mark_resume(tray=not self.isVisible())
            if updater.heal_stray_copy():
                self.sig_update.emit("__applied__", "", False)
            return
        try:
            _fix_startup_path()
        except Exception:
            pass

        def work():
            try:
                # 사본 이름으로 남아 도는 옛 판(창 없이 남은 것 — 그 파일들을 붙잡아 못 지운다)을 먼저 끝낸다.
                # 하나만 도는 프로그램이라, 진짜인 우리 말고 같은 프로그램은 모두 남은 것이다(kill_other_instances).
                n = updater.kill_other_instances()
                if n:
                    crashlog.note(f"남은 옛 판 {n}개 끝냄")
                    time.sleep(2)               # 끝난 프로세스가 파일을 놓을 때까지
                gone = updater.cleanup_leftovers()
                if gone:
                    crashlog.note("업데이트 사본 지움: " + ", ".join(os.path.basename(g) for g in gone))
            except Exception:
                pass
        threading.Thread(target=work, daemon=True).start()

    def schedule_temp_cleanup(self, after_sec: int = 60) -> None:
        """남은 우리 임시 폴더(_MEI…)를 after_sec 뒤 뒤에서 지운다(updater.cleanup_old_temp)."""
        def run():
            threading.Thread(target=updater.cleanup_old_temp, daemon=True).start()
            # 오래 안 쓴 첨부 캐시도 함께(v1.64.4, kb_files.prune_cache — 60일)
            threading.Thread(target=kb_files.prune_cache, daemon=True).start()
        QTimer.singleShot(int(after_sec * 1000), run)

    # ---- 업데이트 진행 창(v1.27, update_progress) ----
    def _show_update_progress(self, ver: str) -> UpdateProgress:
        prog = getattr(self, "_upd_prog", None)
        if prog is None:
            prog = UpdateProgress(ver)
            self._upd_prog = prog
        else:
            prog.version = str(ver or "").lstrip("v")
            prog.apply_theme()
        prog.downloading()
        prog.pop()
        return prog

    def _begin_update(self, res, manual: bool):
        """진행 창(막대·%·MB)을 띄우고 받기 시작한다 — 켤 때 · [업데이트 확인] · 켜 둔 동안 모두."""
        self._show_update_progress(res.get("version", ""))
        self._start_update(res, manual)

    def _on_upd_progress(self, got, total):
        prog = getattr(self, "_upd_prog", None)
        if prog is not None:
            prog.progress(got, total)

    def _on_upd_stage(self, stage: str):
        prog = getattr(self, "_upd_prog", None)
        if prog is not None and stage == "apply":
            prog.applying()

    def show_update_done(self, ver: str):
        """방금 업데이트로 켜졌다 — '업데이트 완료' 를 잠깐(누르면 변경 이력)."""
        done = UpdateProgress(ver)
        done.clicked.connect(self.open_changelog)
        self._upd_done = done
        done.done(ver)

    def _start_update(self, res, manual: bool):
        # 트레이에 숨어 있었으면 새 판도 트레이로 켜지게 표시해 둔다(교체 배치는 인자를 못 넘긴다).
        # 바꾸려는 판도 적어 둔다 — 새 판이 켜지면 '업데이트 완료' 를 보여 준다(v1.27).
        updater.mark_resume(tray=not self.isVisible(), to=res.get("version", ""))
        if getattr(self, "_upd_prog", None) is None:
            self._show_update_progress(res.get("version", ""))
        last = {"t": 0.0}

        def prog(got, total):
            # 일꾼 스레드 → 신호로(화면은 화면 스레드에서만). 너무 자주 보내지 않는다(0.15초)
            now = time.monotonic()
            if now - last["t"] >= 0.15 or (total and got >= total):
                last["t"] = now
                self.sig_upd_progress.emit(got, total)

        def worker():
            try:
                path = updater.download(res["asset_url"], progress=prog, sha256=res.get("sha256", ""))
                gate = threading.Event()        # 받는 사이 고객 수정 창을 열었을 수 있다 — 닫을 때까지 기다린다
                self.sig_upd_gate.emit(gate)
                gate.wait()
                self.sig_upd_stage.emit("apply")
                updater.apply_and_restart(path)
                self.sig_update.emit("__applied__", "", manual)
            except Exception as e:
                self.sig_update.emit(None, str(e), manual)
        threading.Thread(target=worker, daemon=True).start()

    def _tell_update_failure(self):
        """지난 업데이트를 마치지 못했으면(배치가 남긴 결과) 이유와 받는 곳을 알려 준다."""
        reason = getattr(self, "_update_failed", "") or updater.last_failure()
        if not reason:
            return
        updater.ack_failure()
        # 창을 띄워 묻지 않는다(v1.26, 요청) — 알림으로만 알리고 몇 시간 뒤 확인 때 저절로 다시 한다.
        # 계속 안 되면 [업데이트 확인] 이 실패 이유와 받는 곳을 알려 준다.
        why = updater.failure_text(reason).split("\n\n")
        self.sig_toast.emit(config.APP_NAME, why[0] + " " + (why[1] if len(why) > 1 else "")
                            + " 몇 시간 뒤 확인 때 저절로 다시 해 봅니다.")

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        central = QWidget()
        central.setObjectName("central")
        self.setCentralWidget(central)
        outer = QHBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # 왼쪽 메뉴 — 플로우처럼 모든 메뉴를 한 줄에(v1.22). 예전 상단바의 계정·버전·
        # 'PC 시작 시 실행' 과 [설정]·[캘린더 열기] 도 이리로 옮겼다(이름은 그대로).
        self.sidebar = Sidebar(config.APP_NAME)
        outer.addWidget(self.sidebar)
        self.lbl_account = self.sidebar.lbl_account
        # 버전을 눌러 변경 이력을 연다 — 업데이트하고 '뭐가 바뀌었나' 를 바로 보게
        self.btn_ver = self.sidebar.btn_ver
        self.btn_ver.setText(f"v{config.APP_VERSION}")
        self.btn_ver.setToolTip("이 버전과 지난 버전에서 무엇이 바뀌었는지 봅니다")
        self.btn_ver.clicked.connect(self.open_changelog)
        self.chk_startup = self.sidebar.chk_startup
        self.chk_startup.toggled.connect(lambda on: _set_startup(on))
        self.btn_settings = self.sidebar.btn_settings
        self.btn_settings.clicked.connect(self.on_settings_click)
        self.sidebar.btn_members.clicked.connect(self.open_members)
        # 직원 정산(v1.69.0) — 지점장이 권한을 준 계정만 [직원 정산] 이 보인다(계정이 확인되면 서버에 묻는다)
        # [정산 불러오기](v1.73.0) — 내 정산서에 고객관리의 그 달 출고 고객(고객명 · 차종 · 금융사 · 차량가 · 수수료)을
        self.settle_menu = SettleMenu(self.gauth, self.sidebar.btn_settle, self,
                                      customer_source=self._settle_customers, parse_date=sheets.parse_date)
        self.settle_menu.remind.connect(self._toast)      # 월말 — 아직 저장하지 않은 직원(지점장에게만 · v1.84.0)
        self.btn_calendar = self.sidebar.btn_calendar
        # ⚠️ 람다로 감싼다 — 단추는 눌림 여부(False)를 넘겨, open_calendar 가 그걸 '갈 날짜' 로
        #    받아 오류가 났다(v1.22.1 기록: 'bool' object has no attribute 'year').
        self.btn_calendar.clicked.connect(lambda: self.open_calendar())
        self.sidebar.btn_primary.clicked.connect(self.quick_add_todo)

        # 오른쪽 — 쪽 제목줄 + 흰 카드(탭 내용)
        area = QWidget()
        area.setObjectName("pagearea")
        rv = QVBoxLayout(area)
        rv.setContentsMargins(22, 14, 20, 18)
        rv.setSpacing(10)
        head = QHBoxLayout()
        head.setContentsMargins(2, 0, 2, 0)
        self.lbl_page = QLabel("")
        self.lbl_page.setObjectName("pagetitle")
        head.addWidget(self.lbl_page)
        head.addStretch(1)
        self.lbl_today = QLabel("")
        self.lbl_today.setObjectName("pagedate")
        head.addWidget(self.lbl_today)
        # 숨은 오목(v1.49) — 날짜 글자를 빠르게 세 번 누르면 열린다(단추 · 메뉴에는 없다)
        self._omok_click = omok.TripleClick(self.lbl_today, self.open_omok)
        rv.addLayout(head)

        # 화면 보관함 — QTabWidget 그대로 두고 **탭 막대만 숨긴다**. 고르는 일은 왼쪽
        # 메뉴가 한다. 탭으로 찾아가는 코드(캘린더 → '해당 일정으로 이동' 등)는
        # 그대로 돌고, 메뉴는 탭 순서를 따라 그린다(_sync_nav).
        # 사람마다 자주 쓰는 메뉴가 달라 끌어서 순서를 바꾸게 하고, 그 순서를 기억한다.
        # (설정에 담아 두므로 사무실 PC 와 집 PC 가 같은 배치가 된다)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("pages")
        self.tabs.tabBar().hide()
        rv.addWidget(self.tabs, 1)
        outer.addWidget(area, 1)

        self.tab_main = self._build_main_tab()
        self.tabs.addTab(self.tab_main, "대시보드")
        # 탭 순서를 사람이 바꿀 수 있으므로 번호로 찾으면 안 된다.
        # 캘린더에서 '해당 일정으로 이동' 할 때 이 위젯으로 찾는다.
        self.tab_cust = self._build_customer_tab()
        self.tabs.addTab(self.tab_cust, "고객관리")
        # 고객별 서류 — 고객관리 바로 옆에 둔다(같은 고객을 두고 오가므로).
        # 폴더가 크면 훑는 데 몇 초 걸리므로, 켤 때가 아니라 탭을 처음 열 때 읽는다.
        self.tab_files = CustomerFilesTab(self.settings, self.gauth)
        # 고객정보 폴더 ↔ 고객관리 '고객 서류' 잇기(v1.35)
        self.tab_files.customer_docs = self._docs_for_folder
        self.tab_files.open_customer_docs = self._open_customer_docs
        self.tabs.addTab(self.tab_files, "고객정보")
        self._files_loaded = False
        self.tabs.currentChanged.connect(self._on_tab_changed)
        self.tab_greet = GreetingTab()
        self.tab_greet.on_changed = self._touch_sync
        # 명함 사진(v1.36 · 채널마다 v1.36.1) — 켜자마자 이 PC 사본을 메모리로(누르면 바로 복사), 계정 확인 뒤 계정 것과 맞춘다
        self.bizcard = bizcard.BizCards(self)
        self.bizcard.load_local()
        self.tab_greet.set_bizcard(self.bizcard, lambda: self.gauth)
        self.tab_greet.set_template_specs(self._ment_specs())
        self.tabs.addTab(self.tab_greet, "멘트복사")
        kb_marks.on_favs_changed = self._on_kb_favs
        self.tab_kb = KbTab()
        self.tab_kb.set_auth(self.gauth)        # 첨부(그림·PDF) 올리기·받기
        self.tab_kb.on_changed = self._touch_sync
        self.tab_kb.on_push_shared = self._push_kb_shared
        self.tab_kb.on_refresh_shared = self._refresh_kb_shared
        # 내 계정에서만 고친 회사 자료 — 저장하는 그 자리에서 내 계정(kb_edits.json)으로 올린다(v1.30)
        self.tab_kb.on_local_saved = self._on_kb_local_saved
        self.tabs.addTab(self.tab_kb, "자료검색")
        # 수입차 프로모션(v1.34) — 회사 프로모션 시트의 조건표. 처음 열 때 읽는다(저장본부터).
        self.tab_promo = PromoTab()
        self.tab_promo.set_auth(self.gauth)
        self.tab_promo.set_where(self.settings.promo_sheet, self.settings.promo_tab)
        self.tabs.addTab(self.tab_promo, "수입차 프로모션")
        self.tab_comm = CommissionTab()
        self.tabs.addTab(self.tab_comm, "수당계산기")
        self.tabs.addTab(self._build_alarm_tab(), "PC 알람")
        # 카톡 매크로(v1.37) — A1Auto(kmacro)를 그대로 옮겼다. 발송 간격 · 자주 쓰는 문구는 내 구글 계정
        # (앱 전용 공간 kakao_macro.json)에 두고 계정이 확인되면 맞춘다. Insert · Delete 는 이 메뉴가 지금 화면일 때만.
        self.tab_macro = KakaoMacroView(io_getter=self._macro_io,
                                        armed=lambda: self.tabs.currentWidget() is self.tab_macro,
                                        need_login=self._macro_login_msg, notify=self._macro_notify)
        self.tabs.addTab(self.tab_macro, "카톡 매크로")
        # 쪽 제목줄이 이름을 크게 보여 주므로 화면 안의 작은 제목('💬 멘트 복사' 등)은
        # 숨긴다 — 같은 이름이 두 번 나와 어수선했다. 설명·[편집] 단추는 그대로.
        for t in (self.tab_greet, self.tab_kb):
            t.lbl_title.hide()
        self._pad_pages()
        # 지난번에 맞춰 둔 순서로 되돌린 뒤부터 바뀜을 기록한다
        # (되돌리는 동안 나는 tabMoved 까지 저장하면 순서가 뒤엉킨다)
        self._restore_tab_order()
        self.tabs.tabBar().tabMoved.connect(self._remember_tab_order)
        self.tabs.tabBar().tabMoved.connect(lambda *_a: self._sync_nav())
        self.tabs.currentChanged.connect(self._on_page_changed)
        self.sidebar.navigate.connect(self.tabs.setCurrentIndex)
        self.sidebar.nav.orderChanged.connect(self._on_nav_reordered)
        self.sidebar.set_collapsed(bool(getattr(self.settings, "side_collapsed", False)))
        self.sidebar.collapsedChanged.connect(self._on_side_collapsed)
        self._sync_nav()
        self._on_page_changed(self.tabs.currentIndex())
        self._build_page_shortcuts()

    def _build_page_shortcuts(self):
        """Ctrl+1 ~ Ctrl+9 — 메뉴 순서대로 화면을 옮긴다(v1.37).

        지점장: "앱이 최상단에 켜져 있을 때 순서에 맞게 컨트롤+1, 컨트롤+2 … 로 화면 전환, 메뉴 우측에 작은 글씨로".
        창 단축키라 이 창이 앞에 있을 때만 먹는다(고객 수정 같은 창이 떠 있으면 안 먹는다).
        메뉴 줄 = 탭 번호라 메뉴를 끌어 순서를 바꾸면 단축키도 그 순서를 따른다."""
        self._page_keys = []
        for n in range(1, sidebar_mod.SHORTCUT_MAX + 1):
            sc = QShortcut(QKeySequence(f"Ctrl+{n}"), self)
            sc.setContext(Qt.WindowShortcut)
            sc.activated.connect(lambda i=n - 1: self._goto_page(i))
            self._page_keys.append(sc)

    def _goto_page(self, i: int):
        if 0 <= i < self.tabs.count():
            self.tabs.setCurrentIndex(i)

    def _pad_pages(self):
        """화면마다 흰 카드 한 장 + 고른 안쪽 여백. 대시보드는 카드 여러 장이라 바탕 그대로."""
        for i in range(self.tabs.count()):
            page = self.tabs.widget(i)
            if page is self.tab_main:
                continue
            page.setObjectName("pagecard")
            page.setAttribute(Qt.WA_StyledBackground, True)
            lay = page.layout()
            if lay is not None:
                lay.setContentsMargins(18, 16, 18, 16)

    # ------------------------------------------------------------ 왼쪽 메뉴
    def _sync_nav(self):
        """메뉴를 지금 탭 순서대로 다시 그린다."""
        pages = [(self.tabs.tabText(i), navicons.for_tab(self.tabs.tabText(i)))
                 for i in range(self.tabs.count())]
        self.sidebar.set_pages(pages, self.tabs.currentIndex())

    def _on_page_changed(self, idx: int):
        self.sidebar.select(idx)
        self._paint_page_title()
        self._paint_today()

    def _paint_page_title(self):
        """쪽 제목 — 대시보드는 인사말(플로우처럼), 다른 화면은 메뉴 이름."""
        idx = self.tabs.currentIndex()
        if idx >= 0 and self.tabs.widget(idx) is self.tab_main:
            text = dashboard.greeting()
        else:
            text = self.tabs.tabText(idx) if idx >= 0 else ""
        if self.lbl_page.text() != text:
            self.lbl_page.setText(text)

    def _paint_today(self):
        d = date.today()
        self.lbl_today.setText(f"{d.month}월 {d.day}일 ({'월화수목금토일'[d.weekday()]})")

    def _on_nav_reordered(self, names: list):
        """메뉴를 끌어 옮겼다 → 탭도 같은 순서로, 그리고 기억한다."""
        self._move_tabs(names)
        self._remember_tab_order()
        self._sync_nav()

    def _on_side_collapsed(self, on: bool):
        try:
            self.settings.side_collapsed = bool(on)
            self._save_settings()
        except Exception:
            pass

    def quick_add_todo(self):
        """[＋ 할일 추가] — 어느 화면에서든 대시보드로 가서 바로 적는다."""
        self.tabs.setCurrentWidget(self.tab_main)
        self.on_todo_add()

    # ------------------------------------------------------------ 탭 순서
    def _tab_names(self) -> list:
        return [self.tabs.tabText(i) for i in range(self.tabs.count())]

    # 이름을 바꾼 메뉴 — 저장된 순서의 옛 이름을 새 이름으로 읽는다(안 그러면 맨 끝으로 밀린다)
    _TAB_RENAMED = {"일정 / 할일": "대시보드"}

    def _restore_tab_order(self):
        """설정에 적힌 순서대로 탭을 옮긴다."""
        want = [self._TAB_RENAMED.get(str(x), str(x))
                for x in (getattr(self.settings, "tab_order", None) or [])]
        if want:
            self._move_tabs(want)

    def _move_tabs(self, want: list):
        """이름 순서대로 탭을 옮긴다(저장은 하지 않는다).

        판을 바꾼 뒤 탭이 늘거나 줄 수 있으므로 **이름으로** 맞춘다. 목록에 없는
        탭(새로 생긴 것)은 만든 순서에서 **바로 앞 탭 뒤에** 끼운다 — 새 기능이 눈에 안 띄는
        맨 끝으로 밀리지 않게(v1.34 — 예전엔 설명과 달리 맨 끝으로 밀렸다).
        """
        self._tab_moving = True
        try:
            cur = self._tab_names()
            order = []
            for name in want:
                if name in cur and name not in order:
                    order.append(name)       # 없어진 탭은 건너뛴다
            for idx, name in enumerate(cur):
                if name in order:
                    continue
                prev = cur[idx - 1] if idx > 0 else None
                pos = order.index(prev) + 1 if prev in order else min(idx, len(order))
                order.insert(pos, name)
            for at, name in enumerate(order):
                i = self._tab_names().index(name)
                if i != at:
                    self.tabs.tabBar().moveTab(i, at)
        except Exception:
            pass
        finally:
            self._tab_moving = False

    def _remember_tab_order(self, *args):
        if getattr(self, "_tab_moving", False):
            return
        try:
            self.settings.tab_order = self._tab_names()
            self._save_settings()
        except Exception:
            pass

    def open_files_for(self, name: str):
        """'고객정보' 탭으로 건너가 그 고객 이름으로 찾아 둔다."""
        if not hasattr(self, "tab_files"):
            return
        self.tabs.setCurrentWidget(self.tab_files)   # 여기서 첫 훑기가 돈다
        self.tab_files.search_for(name)

    def _files_key_now(self) -> tuple:
        """고객정보 탭이 무엇을 읽는가 — 이것이 바뀔 때만 처음부터 다시 읽는다."""
        s = self.settings
        return (getattr(self, "account_email", "") or config.current_account(),
                (s.files_dir or "").strip(), bool(getattr(s, "drive_api_on", True)),
                (getattr(s, "files_drive_folder", "") or "").strip())

    def _on_tab_changed(self, idx: int):
        """'고객정보' 탭은 처음 열 때 한 번 읽는다(그 뒤엔 [새로고침])."""
        if (not self._files_loaded and hasattr(self, "tab_files")
                and self.tabs.widget(idx) is self.tab_files):
            self._files_loaded = True
            self._files_key = self._files_key_now()
            self.tab_files.reload()
        if hasattr(self, "tab_promo") and self.tabs.widget(idx) is self.tab_promo:
            self.tab_promo.on_shown()

    def _macro_notify(self, title: str, text: str) -> None:
        """카톡 매크로가 끝나거나 저절로 멈췄다(v1.41 K5) — 내 폰으로 바로 알린다(뒤에서 · 실패는 조용히)."""
        if not self.gauth.is_connected():
            return
        threading.Thread(target=members.notify, args=(self.gauth, title, text), daemon=True).start()

    def _macro_login_msg(self) -> str:
        """매크로는 구글 로그인을 해야 시작한다(v1.37 지점장). 로그인했으면 ""."""
        if self.gauth.is_connected():
            return ""
        return ("카톡 매크로는 구글 로그인을 해야 쓸 수 있습니다.\n"
                "대시보드 위의 구글 로그인 단추나 [설정] 에서 로그인한 뒤 다시 눌러 주세요.")

    def _settle_customers(self) -> list:
        """[정산 불러오기] 가 쓰는 고객관리 줄(지금 화면에 읽어 둔 것) — 필드키 → 값. 아직 못 읽었으면 []."""
        return [dict(cr.values) for cr in (self.sheet_rows or [])]

    def open_members(self):
        """[회원 목록] — 지점장만(서버도 다시 확인한다). 사용 제한 · 관리자 지정도 여기서(v1.40)."""
        if not config.is_owner(getattr(self, "account_email", "")):
            return
        d = MembersDialog(self.gauth, self, settle_session=self.settle_menu.session)
        d.exec()
        self.settle_menu.check()             # 내 계정의 정산 권한을 바꿨을 수도 있다

    # ------------------------------------------------------------ 사용 제한 · 관리자 지정(v1.40)
    MEMBER_CHECK_MS = 30 * 60 * 1000

    def _startup_gate(self):
        """켜자마자 — 이 PC 에 적어 둔 답으로. 제한된 계정이면 잠그고, 관리자면 관리자 화면으로(서버 답을 기다리지 않고).
        로그아웃해 둔 PC 라도 이 PC 에서 제한됐던 계정이 있으면 잠근다(로그아웃으로 비켜 가지 못하게)."""
        email = (self._provisional_account or config.last_account() or "").strip().lower()
        c = self._member_cache.get(email) if email else None
        if c and c["blocked"]:
            self._enforce_block(email)
            return
        if not email:
            other = self._member_cache.blocked_email()
            if other:
                self._enforce_block(other)
                return
        if c and c["admin"]:
            config.grant_admin(email, True)

    def _check_member(self, email: str):
        """서버에 내 상태를 묻는다(뒤에서). 로그인 · 계정 확인 전이면 묻지 않는다."""
        email = (email or "").strip().lower()
        if not email or not self.gauth.is_connected() or not members.ENABLED:
            return

        def work():
            self.sig_member.emit(email, members.status(self.gauth))
        threading.Thread(target=work, daemon=True).start()

    def _on_member(self, email: str, st):
        if st is None:
            return                              # 못 물었다 — 아무것도 바꾸지 않는다(다음에 다시)
        self._member_cache.put(email, st)
        if st.get("blocked"):
            self._enforce_block(email)
            return
        was = config.is_rates_admin(email)
        config.grant_admin(email, bool(st.get("admin")))
        if config.is_rates_admin(email) != was and hasattr(self, "tab_kb"):
            self.tab_kb.set_account(email)      # 회사 공통 자료 [편집] 단추 등을 새 권한으로

    def _enforce_block(self, email: str):
        """사용 제한 — 잠금 창. 풀리면 그대로 쓰고, [끝내기] 면 프로그램을 끝낸다."""
        if self._locking:
            return
        self._locking = True
        config.grant_admin(email, False)

        def recheck():
            st = members.status(self.gauth) if self.gauth.is_connected() else None
            if st is not None:
                self._member_cache.put(email, st)
            return st

        try:
            dlg = LockDialog(email, recheck, config.APP_NAME, self)
            ok = dlg.exec() == QDialog.Accepted
        finally:
            self._locking = False
        if ok:
            st = dlg.status or {}
            config.grant_admin(email, bool(st.get("admin")))
            return
        self._force_quit()

    def _force_quit(self):
        """묻지 않고 끝낸다(사용 제한) — 끌 때 할 일(매크로 멈춤 · 저장)은 한다."""
        self._really_close = True
        try:
            self._shutdown()
        finally:
            QApplication.quit()

    def _macro_io(self):
        """카톡 매크로 설정 · 문구를 맞출 곳 — 계정이 확인된 뒤에만(다른 계정 것을 덮지 않게). 아니면 (None, "")."""
        if not (getattr(self, "_account_verified", False) and self.gauth.is_connected()):
            return None, ""
        return _AppDataIO(self.gauth), config.current_account()

    def _build_main_tab(self) -> QWidget:
        """대시보드 — 플로우 첫 화면처럼 흰 카드를 늘어놓는다(v1.23, dashboard.py).

        예전 '일정 / 할일' 화면의 표·단추는 **그대로** 카드에 담았다(이름·연결 그대로).
        [주간 요약] 을 눌러야 보이던 오늘 브리핑·이번 주 요약을 늘 펼쳐 두고, 다음 주
        요약을 더했다. 내용은 refresh_dashboard() 가 모아서 그린다.
        """
        w = QWidget()
        w.setObjectName("dashpage")
        outer = QVBoxLayout(w)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        scroll.setWidget(body)
        outer.addWidget(scroll)
        v = QVBoxLayout(body)
        v.setContentsMargins(2, 0, 8, 8)
        v.setSpacing(12)

        # 위 조작줄
        # [설정]·[캘린더 열기] 는 왼쪽 메뉴로 옮겼다(어느 화면에서든 쓰는 것이라)
        row = QHBoxLayout()
        self.btn_fetch = QPushButton("새로고침")
        self.btn_fetch.clicked.connect(self.fetch_all_async)
        row.addWidget(self.btn_fetch)
        # 켤 때 뜨는 그 화면(오늘 브리핑 + 주간 요약)을 언제든 다시 연다.
        # 예전엔 브리핑은 트레이에, 주간 요약은 고객관리 탭에 따로 있어서
        # 같은 내용을 두 군데서 찾아야 했다.
        self.btn_weekly = QPushButton("주간 요약")
        self.btn_weekly.setToolTip(
            "오늘 브리핑과 이번 주 요약을 한 화면으로 — 켤 때 나오는 그 화면입니다")
        self.btn_weekly.clicked.connect(self.show_startup_screen)
        row.addWidget(self.btn_weekly)
        # 제미나이가 매일 아침 구글 문서에 써 두는 뉴스 — 켤 때 받아 두므로 누르면 바로 뜬다
        self.btn_news = QPushButton("오늘의 뉴스")
        self.btn_news.setToolTip("매일 아침 새로 쓰이는 뉴스 문서를 봅니다([설정] 에서 문서를 바꿀 수 있습니다)")
        self.btn_news.clicked.connect(self.show_news)
        row.addWidget(self.btn_news)
        # 월 마감 리포트(v1.26) — 금융사별·차종별 출고·수수료, 지난달 대비
        self.btn_month = QPushButton("월 마감")
        self.btn_month.setToolTip("한 달 출고·수수료를 금융사별·차종별로, 지난달과 견줘서 — [복사] 로 보고, "
                                  "시트 '월마감' 탭에도 적습니다(매달 지난달 것은 저절로)")
        self.btn_month.clicked.connect(self.open_monthly)
        row.addWidget(self.btn_month)
        # 출고 1개월 안내멘트(v1.34.1) — 예전엔 [내 할일] 메모에 들어가던 글. 누르면 바로 복사(카톡에 Ctrl+V)
        self.btn_follow_ment = QPushButton(followup.button_text(self.settings))
        self.btn_follow_ment.setToolTip("출고 후 안부 안내멘트를 복사합니다 — 글은 [설정] → [알림·일정] 에서 고칩니다")
        self.btn_follow_ment.clicked.connect(self.copy_follow_ment)
        row.addWidget(self.btn_follow_ment)
        # 구글이 잘 붙어 있으면 작은 초록 점 하나만(v1.35) — 예전엔 '구글: 연결됨 (설정에서
        # 로그인/로그아웃)' 글자가 늘 떠 있었다. 문제가 있을 때만 아래 글자로 알린다.
        self.lbl_gdot = QLabel("●")
        self.lbl_gdot.setObjectName("gdot")
        self.lbl_gdot.setToolTip("구글: 연결됨 — 로그인·로그아웃은 [설정] 에서 합니다")
        self.lbl_gdot.hide()
        row.addWidget(self.lbl_gdot)
        self.lbl_status = QLabel("")
        row.addWidget(self.lbl_status)
        # 로그인 전에는 여기서 바로 로그인할 수 있게 한다. 예전엔 [설정] 을 열어야
        # 로그인 단추가 나와서, 처음 받은 사람은 그걸 찾지 못했다.
        self.btn_google = GoogleSignInButton()
        self.btn_google.clicked.connect(self.on_google_login_click)
        self.btn_google.hide()          # update_google_status() 가 켜고 끈다
        row.addWidget(self.btn_google)
        row.addStretch()
        # 빠른 필터
        row.addWidget(QLabel("표시:"))
        self.cmb_range = QComboBox()
        searchcombo.install(self.cmb_range)
        self.cmb_range.addItem("이번주", "week")
        self.cmb_range.addItem("다음주", "next")
        self.cmb_range.addItem("전체", "all")
        # 시작 기본값: 전체 (초기화 중 새로고침이 두 번 돌지 않도록 시그널 차단 후 설정)
        self.cmb_range.blockSignals(True)
        self.cmb_range.setCurrentIndex(self.cmb_range.findData(self._range))
        self.cmb_range.blockSignals(False)
        self.cmb_range.currentIndexChanged.connect(self._on_range_changed)
        row.addWidget(self.cmb_range)
        self.chk_autofetch = QCheckBox("30분 자동갱신")
        self.chk_autofetch.toggled.connect(self._on_autofetch_toggled)
        row.addWidget(self.chk_autofetch)
        v.addLayout(row)

        # 바로가기 아이콘 줄(캘린더·고객관리…)은 없앴다(v1.35) — 왼쪽 메뉴와 똑같아
        # 같은 단추가 두 벌이었다. 그 자리는 아래 카드들이 쓴다.

        # ---- 내 할일 ----
        self.card_todo = dashboard.Card("내 할일")
        self.btn_todo_add = QPushButton("＋ 할일 추가")
        self.btn_todo_add.setObjectName("dashprimary")
        self.btn_todo_add.setCursor(Qt.PointingHandCursor)
        self.btn_todo_add.clicked.connect(self.on_todo_add)
        self.card_todo.add_action(self.btn_todo_add)
        # 머리 줄의 [수정][삭제][완료][메모 복사][전체선택] 은 없앴다(v1.35).
        # 완료는 줄 앞 체크박스로 — 누르고 잠깐(TODO_DONE_MS) 뒤에 처리하므로, 잘못
        # 눌렀으면 그 사이 다시 눌러 되돌린다. 나머지는 줄에 마우스를 올리면 뜬다.
        # 우클릭 메뉴에는 전부 그대로 있다.
        self.tbl_todo = self._make_table(
            ["완료", "날짜", "시각", "할일", "알람", "메모"], [46, 110, 70, 300, 56, 200],
            stretch_last=False)
        self.tbl_todo.horizontalHeaderItem(0).setToolTip(
            "체크하면 완료 — 잘못 눌렀으면 곧바로 다시 눌러 되돌리세요")
        self._todo_done_soon: dict = {}         # 체크해서 곧 완료할 줄 {키: 제목}
        self._todo_done_timer = QTimer(self)
        self._todo_done_timer.setSingleShot(True)
        self._todo_done_timer.setInterval(self.TODO_DONE_MS)
        self._todo_done_timer.timeout.connect(self._flush_todo_done)
        self.tbl_todo.itemChanged.connect(self._on_todo_item_changed)
        self.todo_acts = dashboard.RowActions(self.tbl_todo, [
            ("메모 복사", "이 할일의 메모를 복사합니다", lambda: self.on_todo_copy()),
            ("수정", "이 할일을 고칩니다", lambda: self.on_todo_edit()),
            ("삭제", "이 할일을 지웁니다", lambda: self.on_todo_del()),
        ])
        # 카드 폭에 맞춘다 — '할일' 칸이 남는 폭을 받는다(가로 스크롤이 생기지 않게)
        self.tbl_todo.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.tbl_todo.doubleClicked.connect(self._on_todo_dblclick)
        # 우클릭 컨텍스트 메뉴 (버튼과 동일한 동작)
        self.tbl_todo.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tbl_todo.customContextMenuRequested.connect(self._todo_context_menu)
        self.card_todo.body.addWidget(self.tbl_todo)
        # 기한이 7일 넘게 지난 미완료 할일은 목록에서 빠진다 — 몇 건인지 보여 주고 누르면 아래에 펼친다(v1.82)
        self.btn_todo_old = QPushButton("")
        self.btn_todo_old.setObjectName("cardbtn")
        self.btn_todo_old.setCursor(Qt.PointingHandCursor)
        self.btn_todo_old.setToolTip("기한이 지난 지 오래된, 아직 끝내지 않은 할일입니다")
        self.btn_todo_old.clicked.connect(self._toggle_todo_old)
        self.btn_todo_old.hide()
        self.card_todo.body.addWidget(self.btn_todo_old, 0, Qt.AlignLeft)

        # ---- 오늘 브리핑 · 이번 주 요약 · 다음 주 요약 ----
        def text_card(title, what):
            c = dashboard.Card(title)
            btn = QPushButton("복사")
            btn.setObjectName("cardbtn")
            btn.setToolTip("이 카드의 내용을 글로 복사합니다(카톡에 붙여 넣기)")
            btn.clicked.connect(lambda: self._copy_dash(what))
            c.add_action(btn)
            t = dashboard.text_view()
            t.anchorClicked.connect(self._on_dash_link)
            c.body.addWidget(t)
            return c, t

        self.card_brief, self.txt_dash_brief = text_card("오늘 브리핑", "brief")

        # ---- 이번주 일정 ----
        self.lbl_week = QLabel("이번주 일정")
        self.card_sched = dashboard.Card(title_label=self.lbl_week)
        self.tbl_week = self._make_table(["날짜", "시각", "구분", "내용"], [104, 70, 80, 160])
        self.tbl_week.setColumnHidden(2, True)    # 늘 '일정' 이라 카드에서는 접어 둔다
        # 일정을 더블클릭하면 캘린더 창이 그 날짜로 열린다 (바로 수정·삭제 가능)
        self.tbl_week.doubleClicked.connect(self._on_week_dblclick)
        self.card_sched.body.addWidget(self.tbl_week)

        self.card_this, self.txt_dash_week = text_card("이번 주 요약", "week")
        self.card_next, self.txt_dash_next = text_card("다음 주 요약", "next")

        # ⚠️ 표 카드(할일·일정)만 최소 높이를 둔다. 글 카드(브리핑·이번 주·다음 주)에 최소 높이를
        #    박으면 Qt 가 그 값을 '최소' 로 믿고 글이 더 길어도 카드를 그만큼으로 눌러 아래가 잘렸다(v1.35).
        #    글 카드는 글 칸(AutoText)이 자란 만큼 카드도 자라고, 화면 전체가 스크롤된다.
        self.card_todo.setMinimumHeight(330)
        self.card_sched.setMinimumHeight(320)
        self.dash_grid = dashboard.DashGrid([self.card_todo, self.card_brief],
                                            [self.card_sched, self.card_this, self.card_next])
        v.addWidget(self.dash_grid, 1)

        # 일정·할일·시트가 한꺼번에 바뀌어도 한 번만 그린다
        self._dash_timer = QTimer(self)
        self._dash_timer.setSingleShot(True)
        self._dash_timer.setInterval(120)
        self._dash_timer.timeout.connect(self._paint_dashboard)
        return w

    # ------------------------------------------------------------ 대시보드 내용
    def refresh_dashboard(self):
        t = getattr(self, "_dash_timer", None)
        if t is not None:
            t.start()

    def _dash_fold(self) -> dict:
        """대시보드 카드 글에 넘길 링크 만들기 — 누른 링크는 _on_dash_link 가 받는다.

        주소에는 번호만 넣고 실제 대상(고객 줄·할일 키·날짜)은 여기 표에 둔다.
        그릴 때마다 표를 새로 만든다(화면의 글과 표가 늘 짝이 맞는다)."""
        reg = self._dash_hrefs = {}

        def link(it):
            k = f"a{len(reg)}"
            reg[k] = ("open", it.get("target"))
            return "dash:" + k

        def more(key):
            k = f"m{len(reg)}"
            reg[k] = ("fold", key)
            return "dash:" + k
        return {"link": link, "more": more, "limit": self.DASH_LIMIT,
                "expanded": self._dash_open_secs}

    def _on_dash_link(self, url) -> None:
        """대시보드 카드의 이름 · 'N건 더 보기' 를 눌렀다."""
        raw = url.toString()
        if not raw.startswith("dash:"):
            return
        kind, what = (getattr(self, "_dash_hrefs", {}) or {}).get(raw[5:], (None, None))
        if kind == "fold":
            self._dash_open_secs ^= {what}
            self._paint_dashboard()
        elif kind == "open" and what:
            self.open_dash_target(what)

    def open_dash_target(self, target) -> None:
        """('cust', 고객줄) → 그 고객 창 · ('todo', 키) → 할일 고치기 · ('cal', 날짜) → 캘린더."""
        what, arg = target
        if what == "cust":
            self.open_customer(arg)
        elif what == "todo":
            self._edit_todo_key(arg)
        elif what == "cal":
            self.open_calendar(goto=arg)

    def open_customer(self, cr) -> None:
        """대시보드에서 고객 이름을 눌렀다 — 화면은 그대로 두고 그 고객 창을 연다.

        표가 검색어·진행현황 칩으로 걸러져 그 줄이 안 보이면 거르기를 풀고 찾는다."""
        if not self._select_customer_row(cr):
            self._clear_cust_filters()
            if not self._select_customer_row(cr):
                self.sig_toast.emit(config.APP_NAME, "그 고객을 고객관리 표에서 찾지 못했습니다.")
                return
        self.on_customer_edit()

    def _edit_todo_key(self, key) -> None:
        """대시보드에서 할일을 눌렀다 — 내 할일 표에서 그 줄을 골라 [수정] 을 연다."""
        def find():
            for r in range(self.tbl_todo.rowCount()):
                it = self.tbl_todo.item(r, 0)
                if it is not None and it.data(Qt.UserRole) == key:
                    return r
            return -1
        r = find()
        if r < 0 and self._range != "all":
            # [표시: 이번주] 처럼 걸러져 안 보이는 할일이면 '전체' 로 넓혀서 찾는다
            self.cmb_range.setCurrentIndex(self.cmb_range.findData("all"))
            r = find()
        if r < 0:
            self.sig_toast.emit(config.APP_NAME, "그 할일을 내 할일 표에서 찾지 못했습니다.")
            return
        self.tbl_todo.selectRow(r)
        self.on_todo_edit()

    def _paint_dashboard(self):
        today = date.today()
        fold = self._dash_fold()
        try:
            self.txt_dash_brief.setHtml(self.build_briefing_html(with_head=False, **fold))
            n_cal, n_todo = self._brief_today_counts
            self.card_brief.set_count(f"오늘 일정 {n_cal} · 할일 {n_todo}")
        except Exception as e:
            self.txt_dash_brief.setPlainText(f"브리핑을 만들지 못했습니다: {e}")
        mon, sun = weekly.week_range(today)
        self.card_this.set_count(f"{mon:%m/%d} ~ {sun:%m/%d}")
        if self.sheet_rows:
            self.txt_dash_week.setHtml(weekly.to_html(self.sheet_rows, today, head=False,
                                                      prefix="w", **fold))
        else:
            self.txt_dash_week.setHtml(self._dash_need_sheet())
        nmon, nsun = weekly.week_range(today + timedelta(days=7))
        self.card_next.set_count(f"{nmon:%m/%d} ~ {nsun:%m/%d}")
        html = weekly.render_html("", self._next_week_sections(), prefix="n", **fold)
        if not self.sheet_rows:
            html += self._dash_need_sheet("출고 예정·계약은 ")
        self.txt_dash_next.setHtml(html)
        self.card_todo.set_count(f"{self.tbl_todo.rowCount()}건")

    def _dash_need_sheet(self, lead: str = "") -> str:
        return (f"<p style='color:{theme.c('subtext')};'>{html_escape(lead)}"
                "고객관리 시트를 읽은 뒤에 만들어집니다.<br>"
                "[고객관리] 에서 [불러오기] 를 눌러 주세요.</p>")

    def _next_week_sections(self) -> list:
        """다음 주(월~일) — 구글 일정 · 할일 · (시트) 출고 예정 · 계약."""
        today = date.today()
        mon, sun = weekly.week_range(today + timedelta(days=7))
        evs = sorted((ev for ev in self.cal_events
                      if google_client.ev_overlaps(ev, mon, sun + timedelta(days=1))),
                     key=lambda e: e.start)
        secs = [{
            "icon": "📅", "title": "다음 주 일정", "color": "blue",
            "items": [{"lead": self._d_label(max(ev.start.date(), mon)), "text": ev.summary,
                       "sub": self._span_text(ev) or (ev.time_text() if ev.has_time else ""),
                       "target": ("cal", max(ev.start.date(), mon))} for ev in evs[:20]],
            "count": len(evs), "more": max(0, len(evs) - 20),
            "empty": "다음 주 일정이 없습니다",
        }]
        todo = []
        for it in self.todos:
            if it.done or it.repeats:
                continue
            if it.run_date and mon <= it.run_date <= sun:
                todo.append((it.run_date, it.title, ("local", id(it))))
        for tk in self.visible_gtasks():
            if tk.has_due and tk.due and mon <= tk.due <= sun:
                todo.append((tk.due, tk.title, ("google", tk.id)))
        todo.sort(key=lambda x: x[0])
        secs.append({
            "icon": "✅", "title": "다음 주 할일", "color": "green",
            "items": [{"lead": self._d_label(d), "text": t, "target": ("todo", k)}
                      for d, t, k in todo[:20]],
            "count": len(todo), "more": max(0, len(todo) - 20),
            "empty": "다음 주가 마감인 할일이 없습니다",
        })
        if self.sheet_rows:
            secs += weekly.sections(self.sheet_rows, mon, word="다음 주", week_only=True)
        return secs

    def _copy_dash(self, what: str):
        today = date.today()
        if what == "brief":
            text = self.build_briefing()
        elif what == "week":
            text = (weekly.to_text(self.sheet_rows, today) if self.sheet_rows
                    else "고객관리 시트를 읽은 뒤에 만들어집니다.")
        else:
            nmon, nsun = weekly.week_range(today + timedelta(days=7))
            text = weekly.render_text(f"{nmon:%Y년 %m월 %d일} ~ {nsun:%m월 %d일} 다음 주 요약",
                                      self._next_week_sections())
        QGuiApplication.clipboard().setText(text)
        self.lbl_status.setText("복사됨 ✓  카카오톡에 붙여 넣으세요")

    # ------------------------------------------------------ 고객관리(구글 시트)
    def _build_customer_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)

        row = QHBoxLayout()
        self.btn_cust_load = QPushButton("불러오기")
        self.btn_cust_load.clicked.connect(lambda: self.load_sheet_async(manual=True))
        row.addWidget(self.btn_cust_load)
        # 표를 더블클릭하면 [수정] 이 열린다.
        # [서류]·[이력] 은 버튼 줄에서 뺐다(내용 칸에 적으신다고 하셔서).
        # 다만 지워 버리지는 않고 **우클릭 메뉴에 남겨** 둔다 — 이력에는 그동안
        # 적어 두신 상담 메모가 들어 있어, 길이 아예 없으면 그 기록에 닿을 수 없다.
        self._cust_write_btns = []
        self.btn_cust_add = QPushButton("고객 추가")
        self.btn_cust_add.clicked.connect(self.on_customer_add)
        row.addWidget(self.btn_cust_add)
        self._cust_write_btns.append(self.btn_cust_add)
        # [삭제] 는 [고객 추가] 바로 옆에서 떼어 오른쪽 끝(검색칸 뒤)으로 옮겼다(v1.35) —
        # 고객을 넣으려다 잘못 누르기 쉬운 자리였다. 우클릭 메뉴에도 그대로 있다.
        self.btn_cust_del = QPushButton("삭제")
        self.btn_cust_del.setToolTip("고른 고객을 시트에서 지웁니다(우클릭 메뉴에도 있습니다)")
        self.btn_cust_del.clicked.connect(self.on_customer_del)
        self._cust_write_btns.append(self.btn_cust_del)
        # 이 계정이 시트를 고칠 수 있나(v1.32): None 모름 · True · False('보기' 로만 공유받음)
        self._sheet_can_edit = None
        self.btn_cust_open = QPushButton("시트 열기")
        self.btn_cust_open.clicked.connect(self._open_sheet)
        row.addWidget(self.btn_cust_open)
        # [목록] / [보드] — 보드는 플로우의 '업무 상태' 처럼 진행현황별 칸에 고객 카드를
        # 놓고, 끌어 옮기면 시트 진행현황이 바뀐다(board_view)
        self.btn_view_list = QPushButton("목록")
        self.btn_view_board = QPushButton("보드")
        self.btn_view_renew = QPushButton("재계약")
        self._cust_view_group = QButtonGroup(self)
        for b in (self.btn_view_list, self.btn_view_board, self.btn_view_renew):
            b.setCheckable(True)
            self._cust_view_group.addButton(b)
            row.addWidget(b)
        self.btn_view_board.setToolTip("진행현황별 칸에 고객 카드 — 끌어 옮기면 시트 진행현황이 바뀝니다")
        self.btn_view_renew.setToolTip("만기가 다가오는 고객 — 상태(연락함·상담중·재계약…)와 안내 멘트 복사")
        for b in (self.btn_view_list, self.btn_view_board, self.btn_view_renew):
            # 지금 보고 있는 쪽이 눌린 모양으로(왼쪽 메뉴의 고른 칸과 같은 색)
            b.setStyleSheet(f"QPushButton:checked {{ background:{theme.c('select_bg')};"
                            f" color:{theme.c('nav_sel_text')}; border-color:{theme.c('accent')};"
                            " font-weight:bold; }")
        self.btn_view_list.clicked.connect(lambda: self._set_cust_view("list"))
        self.btn_view_board.clicked.connect(lambda: self._set_cust_view("board"))
        self.btn_view_renew.clicked.connect(lambda: self._set_cust_view("renew"))
        # 글자 크기(v1.43 — 지점장: "재계약 버튼 우측에 폰트 +- 버튼 … 고객관리 리스트 폰트 크기 조절")
        row.addSpacing(10)
        self.btn_cust_font_dn = QPushButton("가−")
        self.btn_cust_font_up = QPushButton("가+")
        for b, step in ((self.btn_cust_font_dn, -1), (self.btn_cust_font_up, +1)):
            b.setFixedWidth(44)
            b.clicked.connect(lambda _=False, st=step: self._cust_font_step(st))
            row.addWidget(b)
        self._cust_font_tips()
        # [주간 요약] 은 [대시보드] 의 [새로고침] 옆으로 옮겼다.
        # 브리핑과 한 화면이 되었으니 하루를 여는 자리에 있는 편이 맞다.
        row.addStretch()
        row.addWidget(QLabel("검색:"))
        # 한글 마지막 글자(조합 중)까지 바로 찾는다 — livesearch.py 설명
        self.ed_cust_find = LiveLineEdit()
        self.ed_cust_find.setPlaceholderText("고객명 · 차종 · 금융사")
        self.ed_cust_find.setFixedWidth(220)
        self.ed_cust_find.liveText.connect(lambda _t: self.refresh_customers())
        row.addWidget(self.ed_cust_find)
        row.addSpacing(16)
        row.addWidget(self.btn_cust_del)
        v.addLayout(row)

        # 상단 발주 현황 (시트 N1:O4) — 켜자마자 제일 먼저 눈에 들어와야 하는 줄이라
        # 글자를 키우고 패널 배경을 깔아 한 덩어리로 보이게 한다(_show_summary).
        self.lbl_cust_summary = QLabel("")
        self.lbl_cust_summary.setTextFormat(Qt.RichText)
        self.lbl_cust_summary.hide()
        v.addWidget(self.lbl_cust_summary)

        # 진행현황 칩(v1.35) — '전체 12 · 심사중 2 · 가결 1 …' 눌러서 바로 거른다.
        # 건수는 검색어로 거른 뒤의 수다(폰 웹 고객 목록과 같은 모양).
        self.cust_chips = chips.ChipBar()
        self.cust_chips.picked.connect(self._on_cust_chip)
        v.addWidget(self.cust_chips)

        self.lbl_cust = QLabel("고객관리 시트를 불러오려면 [불러오기]를 누르세요.")
        # 고객관리 시트가 아직 없는 사람(처음 쓰는 직원) — 빈 고객관리리스트를 내 드라이브에 만들어 바로 쓴다(v1.47)
        self.btn_make_sheet = QPushButton("고객관리 시트 만들기")
        self.btn_make_sheet.setToolTip("빈 고객관리리스트를 내 구글 드라이브에 새로 만들고,\n"
                                       "그 주소를 일정관리기 고객관리 시트로 저절로 넣습니다.")
        self.btn_make_sheet.clicked.connect(lambda: self.make_customer_sheet(self))
        _cl = QHBoxLayout()
        _cl.setContentsMargins(0, 0, 0, 0)
        _cl.addWidget(self.lbl_cust, 1)
        _cl.addWidget(self.btn_make_sheet)
        v.addLayout(_cl)
        self._update_make_sheet_btn()

        # 안내멘트는 버튼만 들어가므로 버튼 폭이면 충분하다.
        # (v1.33 — 지점장 요청으로 '견적서 보기' 칸을 없애고 그 폭을 '내용' 에 줬다. 서류는
        #  [수정] 창의 '첨부 서류' 칸과 오른쪽 단추 [📎 첨부 서류 보기] 에서 본다.)
        # '내용' 은 길어서 다 못 보여 준다 — 남는 폭을 이 열이 받고, 좁아지면
        # 이 열부터 줄어든다(_fit_cust_columns). 잘린 부분은 툴팁으로 본다.
        #
        # 고객명(236) · 내용(255) · 안내멘트(80) 는 쓰시는 분이 직접 정해 주신 값.
        # 안내멘트가 80 인 이유 — 복사하면 단추 글자가 '복사' → '✓ 복사' 로
        # 길어지는데, 68 일 때 그 체크표시가 잘렸다.
        # 나머지 폭은 눈대중이 아니라 실제로 그려 보고 sizeHintForColumn 으로
        # 잰 값이다. 기준으로 삼은 '가장 긴 현실적인 값' —
        #   금융사 '우리금융캐피탈' · 차종 '카니발 9인승 하이리무진'
        #   금액 '₩145,800,000' · 날짜 '2026. 12. 31'
        # 잘려도 되는 건 '내용' 뿐이므로, 글씨 크기를 건드리면 여기도 다시 재야 한다.
        #
        # v1.35 — 1536 폭(노트북 125%)에서도 한눈에 들어오게: 금융사·차종을 한 칸 두 줄로
        # 합치고(위 금융사 작게 · 아래 차종), 날짜는 '26.11.14' 로 짧게(전체는 풍선 도움말).
        # 그래도 모자라면 내용 → 고객명 순으로 줄인다(_fit_cust_columns). 평소 폭에서는
        # 고객명 236 · 안내멘트 80 · 내용 313 이상 그대로다.
        self.tbl_cust = self._make_table(
            ["순번", "고객명 / 사업자", "금융사 · 차종", "차량가격",
             "계약일", "출고일", "진행현황", "수수료", "내용", "안내멘트"],
            list(self.CUST_WIDTHS), stretch_last=False)
        self.tbl_cust.setItemDelegateForColumn(self.COL_FINMODEL, TwoLineDelegate(self.tbl_cust))
        self.tbl_cust.setWordWrap(False)
        # 11pt 는 커 보인다 하셔서 한 단계 내린다(기본 글씨와 같은 10pt)
        # 고객관리는 열이 많아 글자를 한 단계 작게 둔다(10pt) — 키우면 열이 잘린다.
        # 대신 한 칸 높이는 넉넉히 해서 눈이 편하게 한다.
        self.tbl_cust.setStyleSheet(self._cust_table_css())
        self.tbl_cust.verticalHeader().setDefaultSectionSize(40)
        if self._cust_font() != self.CUST_FONT_BASE:
            self._apply_cust_font()
        self.tbl_cust.doubleClicked.connect(self._on_cust_dblclick)
        self.tbl_cust.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tbl_cust.customContextMenuRequested.connect(self._cust_context_menu)
        # 표가 실제 크기를 갖는 시점은 탭을 처음 열 때다. 그 전에 계산한 폭은
        # 화면과 안 맞아 오른쪽에 흰 칸이 남는다 → 크기가 바뀔 때마다 다시 맞춘다.
        self.tbl_cust.viewport().installEventFilter(self)
        self.cust_stack = QStackedWidget()
        self.cust_stack.addWidget(self.tbl_cust)
        self.board = board_view.BoardView()
        self.board.moved.connect(self._move_customer_status)
        self.board.opened.connect(self._open_customer_from_board)
        self.cust_stack.addWidget(self.board)
        self.renew = renewal_view.RenewalView()
        self.renew.set_months(getattr(self.settings, "renew_months", 4))
        self.renew.status_changed.connect(self._on_renew_status)
        self.renew.copy_requested.connect(self._on_renew_copy)
        self.renew.opened.connect(self._open_customer_from_board)
        self.renew.months_changed.connect(self._on_renew_months)
        self.cust_stack.addWidget(self.renew)
        v.addWidget(self.cust_stack)
        self._set_cust_view(getattr(self.settings, "cust_view", "list"), save=False)
        return w

    # ---- 고객 진행 보드 ----
    def _set_cust_view(self, view: str, save: bool = True):
        if view not in ("list", "board", "renew"):
            view = "list"
        board_on = view == "board"
        self.btn_view_board.setChecked(board_on)
        self.btn_view_renew.setChecked(view == "renew")
        self.btn_view_list.setChecked(view == "list")
        self.cust_stack.setCurrentWidget(
            self.board if board_on else self.renew if view == "renew" else self.tbl_cust)
        if board_on:
            self.board.set_rows(getattr(self, "_cust_shown", self.sheet_rows))
        if view == "renew":
            self._paint_renewals()
        if save and getattr(self.settings, "cust_view", "list") != view:
            self.settings.cust_view = view
            self._save_settings_quiet()

    def _save_settings_quiet(self):
        try:
            self.settings.save(self.cfg_file)
        except Exception:
            pass

    # ---- 만기 재계약 목록(v1.26, renewals.py · renewal_view.py) ----
    def _paint_renewals(self):
        if hasattr(self, "renew"):
            self.renew.set_data(self.sheet_rows, self._renewals, date.today())

    def _save_renewals(self) -> bool:
        self._renewals = sync._merge_keyed(self._renewals, renewals.load())   # 다른 PC 에서 온 상태를 지킨다(v1.82)
        try:
            renewals.save(self._renewals)
        except OSError as e:
            QMessageBox.warning(self, config.APP_NAME, "재계약 상태를 저장하지 못했습니다:\n" + str(e))
            return False
        self._touch_sync()               # 다른 PC · 폰 알림(이번 달 만기)에도 반영
        return True

    def _on_renew_status(self, cr, d, s: str):
        renewals.set_status(self._renewals, cr, d, s)
        self._save_renewals()
        # ⚠️ 상태 칸(콤보)의 신호 안에서 표를 다시 그리면 그 콤보를 지우게 된다 — 한 박자 뒤에
        QTimer.singleShot(0, self._paint_renewals)
        QTimer.singleShot(0, self.refresh_dashboard)     # 대시보드 '만기 재계약' 에서도 바로 빠지게(v1.64.1)

    def _on_kb_favs(self, favs: list) -> None:
        """자료검색 즐겨찾기를 바꿨다 — 설정에 남기고 다른 PC 로도(동기화 묶음)."""
        self.settings.kb_favs = list(favs)
        self._save_settings_quiet()
        self._touch_sync()

    def _renew_template(self) -> str:
        """[멘트 복사] 의 글(재계약 안내) — 멘트복사 탭에서 고친 글, 없으면 기본 글(v1.35)."""
        return (getattr(self.settings, "renew_ment", "") or "").strip() or renewals.RENEW_MENT

    # ---- 멘트복사 탭 '고객 안내 문구'(v1.35 — M2) ----
    def _ment_specs(self) -> list:
        return [
            {"key": "cust", "title": "고객 안내멘트 (출고 안내)",
             "hint": "고객마다 시트 R열 수식이 만들어 줍니다 — 글을 바꾸려면 시트의 수식을 고칩니다. "
                     "고객관리 표의 [복사] 와 같습니다(보냄 표시도 같이).",
             "text": self._cust_ment_sample,
             "buttons": [("고객 골라 복사", "고객을 골라 그 고객의 안내멘트를 복사합니다",
                          lambda _c: self._ment_pick_copy("cust")),
                         ("시트 열기", "글은 시트 R열 수식에서 고칩니다", lambda _c: self._open_sheet())]},
            {"key": "follow", "title": followup.button_text(self.settings),
             "hint": "○○○ 자리에 고객 이름이 들어갑니다. 대시보드 단추 · [설정] → [알림·일정] 의 글과 같습니다.",
             "text": lambda: (self.settings.follow_ment or "").replace("%s", "○○○"),
             "buttons": [("고객 골라 복사", "고객을 골라 이름을 채워 복사합니다",
                          lambda _c: self._ment_pick_copy("follow")),
                         ("이름 없이 복사", "'고객님, …' 으로 시작하는 글을 복사합니다(대시보드 단추와 같다)",
                          lambda _c: self.copy_follow_ment()),
                         ("고치기", "글을 고칩니다", lambda _c: self._ment_edit("follow"))]},
            {"key": "renew", "title": "재계약 안내멘트",
             "hint": "{고객} {차종} {금융사} {만기일} 자리를 그 고객 것으로 채워 복사합니다. "
                     "[고객관리] → [재계약] 의 [멘트 복사] 와 같은 글입니다.",
             "text": self._renew_template,
             "buttons": [("고객 골라 복사", "만기일이 있는 고객을 골라 채워 복사합니다",
                          lambda _c: self._ment_pick_copy("renew")),
                         ("고치기", "글을 고칩니다", lambda _c: self._ment_edit("renew"))]},
        ]

    def _cust_ment_sample(self) -> str:
        for cr in self._visible_sheet_rows():
            if (cr.ment or "").strip():
                return cr.ment
        return "(시트를 불러오면 고객마다 글이 만들어집니다)"

    def _ment_pick_copy(self, kind: str) -> None:
        from .ment_templates import CustomerPicker
        rows = [cr for cr in self._visible_sheet_rows() if cr not in self._sheet_pending]
        exp = {}
        if kind == "renew":
            for cr in rows:
                d = sheets.expiry_date(cr)
                if d:
                    exp[id(cr)] = d
            rows = sorted((cr for cr in rows if id(cr) in exp), key=lambda cr: exp[id(cr)])
        if not rows:
            QMessageBox.information(self, config.APP_NAME,
                                    "고를 고객이 없습니다 — [고객관리] 에서 시트를 불러온 뒤 다시 해 주세요."
                                    if kind != "renew" else "만기일을 알 수 있는 고객이 없습니다.")
            return

        def label(cr):
            bits = [cr.get("customer"), cr.get("finance"), cr.get("model")]
            if kind == "renew":
                bits.append(f"만기 {exp[id(cr)]:%Y-%m-%d}")
            return " · ".join(x for x in bits if x)
        title = {"cust": "고객 안내멘트 — 고객 고르기", "follow": "출고 안내멘트 — 고객 고르기",
                 "renew": "재계약 안내멘트 — 고객 고르기"}[kind]
        cr = CustomerPicker.run(title, rows, label, self)
        if cr is None:
            return
        if kind == "cust":
            self._copy_customer_ment(cr)
        elif kind == "follow":
            text = (self.settings.follow_ment or "").replace("%s", renewals.short_name(cr)).strip()
            QApplication.clipboard().setText(text)
            self.sig_toast.emit(config.APP_NAME, f"{renewals.short_name(cr)} 고객님 출고 안내멘트를 복사했습니다.")
        else:
            self._on_renew_copy(cr, exp[id(cr)])

    def _ment_edit(self, kind: str) -> None:
        from .ment_templates import TemplateEditDialog
        if kind == "follow":
            got = TemplateEditDialog.run(
                "출고 안내멘트 고치기", self.settings.follow_ment, config.DEF_FOLLOW_MENT,
                "%s 자리에 고객 이름이 들어갑니다(이름 없이 복사하면 '고객님, …' 으로 시작).", self)
            if got is None:
                return
            self.settings.follow_ment = got
        else:
            got = TemplateEditDialog.run(
                "재계약 안내멘트 고치기", self._renew_template(), renewals.RENEW_MENT,
                "{고객} {차종} {금융사} {만기일} {계약일} {출고일} 자리에 그 고객 것이 들어갑니다.", self)
            if got is None:
                return
            self.settings.renew_ment = "" if got == renewals.RENEW_MENT.strip() else got
        self._save_settings_quiet()
        self._touch_sync()
        self.tab_greet.templates.refresh()
        self.sig_toast.emit(config.APP_NAME, "안내 글을 저장했습니다.")

    def _on_renew_copy(self, cr, d):
        QApplication.clipboard().setText(renewals.ment(cr, d, self._renew_template()))
        if renewals.status(self._renewals, cr, d) == "미연락":
            renewals.set_status(self._renewals, cr, d, "연락함")
            self._save_renewals()
            QTimer.singleShot(0, self._paint_renewals)
        self.sig_toast.emit(config.APP_NAME, f"{renewals.short_name(cr)} 고객님 재계약 안내 멘트를 "
                                             "복사했습니다 — 카카오톡에 붙여 넣으세요.")

    def _on_renew_months(self, months: int):
        self.settings.renew_months = int(months)
        self._save_settings_quiet()
        self._paint_renewals()

    def _on_sheet_done(self, epoch: int):
        if epoch == self._sheet_epoch:
            if not self._check_sheet_edit():    # 묻는 중이면 답을 받고 나서(_on_sheet_edit) 월 마감을 적는다
                self._maybe_auto_monthly()
            self._maybe_backup_sheet()

    # ---- 보기 전용 시트(v1.32) — '보기' 로만 공유받은 직원은 추가·수정 단추를 눌러 봐야 403 을 봤다 ----
    def _check_sheet_edit(self):
        """드라이브 읽기 권한이 있으면 이 계정이 시트를 고칠 수 있는지 미리 묻는다(없으면 써 볼 때 안다)."""
        if self._sheet_can_edit is not None or not self.gauth.is_connected():
            return False
        if config.SCOPE_DRIVE_READ not in (self.gauth.scopes or []):
            return False
        sid, epoch = self.settings.sheet_id.strip(), self._sheet_epoch

        def worker():
            self.sig_sheet_edit.emit(google_client.drive_can_edit(self.gauth, sid), epoch)
        threading.Thread(target=worker, daemon=True).start()
        return True

    def _on_sheet_edit(self, can, epoch: int):
        if epoch != self._sheet_epoch:
            return
        if can is not None:
            self._set_sheet_can_edit(bool(can))
        self._maybe_auto_monthly()      # 보기 전용이면 안에서 그만둔다

    def _set_sheet_can_edit(self, can):
        self._sheet_can_edit = can
        ro = can is False
        self._sheet_readonly = ro
        for b in getattr(self, "_cust_write_btns", []):
            b.setEnabled(not ro)
            b.setToolTip("이 구글 계정은 이 시트를 '보기' 만 할 수 있습니다 — 시트 주인에게 '편집자' 로 "
                         "공유해 달라고 하세요." if ro else "")
        if hasattr(self, "tbl_cust"):
            self.refresh_customers()
        if can is True:
            self._maybe_backup_sheet()

    def _sheet_writable(self) -> bool:
        """시트에 쓰기 전에 — 보기 전용이면 까닭을 알리고 False."""
        if not getattr(self, "_sheet_readonly", False):
            return True
        QMessageBox.information(
            self, config.APP_NAME,
            "이 구글 계정은 이 고객관리 시트를 '보기' 만 할 수 있어 고칠 수 없습니다.\n\n"
            "시트 주인에게 '편집자' 로 공유해 달라고 하거나,\n"
            "[설정] 의 시트 주소가 내 시트가 맞는지 확인하세요.")
        return False

    def _note_sheet_write(self, err: str):
        """시트 쓰기 결과로 배운다 — 됐으면 고칠 수 있는 시트, 권한 오류면 보기 전용."""
        if not err:
            if self._sheet_can_edit is not True:
                self._set_sheet_can_edit(True)
        elif "(403)" in err and "권한이 없습니다" in err:
            self._set_sheet_can_edit(False)

    # ---- 고객관리 시트 자동 백업(v1.32, sheet_backup.py) ----
    def _maybe_backup_sheet(self):
        s = self.settings
        if (self._sheet_can_edit is not True or getattr(self, "_backup_busy", False)
                or not self._account_verified or not sheet_backup.due(s)):
            return
        self._backup_busy = True
        sid, tab = s.sheet_id.strip(), s.sheet_name.strip()

        def worker():
            try:
                self.sig_sheet_backup.emit(sheet_backup.run(self.gauth, sid, tab), "")
            except Exception as e:
                self.sig_sheet_backup.emit(None, (str(e).splitlines() or ["오류"])[0][:200])
        threading.Thread(target=worker, daemon=True).start()

    def _on_sheet_backup(self, rec, err: str):
        self._backup_busy = False
        if err or not rec:
            crashlog.note(f"고객관리 시트 백업 실패: {err}")
            self._backup_failed_at = time.time()
            return
        lst = [b for b in (self.settings.sheet_backups or []) if b.get("id") != rec["id"]] + [rec]
        auth = self.gauth

        def worker(lst=lst):
            sheet_backup.prune(auth, lst)        # 옛 사본은 휴지통으로(뒤에서)
        kept = sorted(lst, key=lambda b: str(b.get("at", "")))
        by = {}
        for b in kept:
            by.setdefault(b.get("src", ""), []).append(b)
        self.settings.sheet_backups = [b for v in by.values() for b in v[-sheet_backup.KEEP:]]
        self._save_settings()
        threading.Thread(target=worker, daemon=True).start()
        self.sig_toast.emit("고객관리 시트 백업", f"내 구글 드라이브에 '{rec.get('name', '')}' 을(를) 만들었습니다 "
                                              f"(주 1회 · 최근 {sheet_backup.KEEP}개 보관).")

    # ---- 월 마감 리포트(v1.26, monthly.py) ----
    def open_monthly(self):
        dlg = MonthlyDialog(self.sheet_rows, date.today(),
                            on_write=(lambda y, m: self._write_monthly_async(y, m, auto=False))
                            if self.gauth.is_connected() and self.settings.sheet_on else None,
                            parent=self)
        self._monthly_dlg = dlg
        try:
            dlg.exec()
        finally:
            self._monthly_dlg = None

    def _write_monthly_async(self, y: int, m: int, auto: bool = False):
        sid = (self.settings.sheet_id or "").strip()
        sname = (self.settings.sheet_name or "").strip()
        if not sid or not self.gauth.is_connected():
            return
        rep = monthly.report(list(self.sheet_rows), y, m)
        values = monthly.sheet_values(rep, date.today(), sname)
        ym = f"{y}-{m:02d}"

        def worker():
            err = ""
            try:
                sheets.write_tab(self.gauth, sid, monthly.TAB, values, guard="마감 리포트")
            except Exception as e:
                err = str(e).splitlines()[0][:160] if str(e) else "알 수 없는 오류"
            self.sig_monthly.emit(ym, err, auto)
        threading.Thread(target=worker, daemon=True).start()

    def _maybe_auto_monthly(self):
        """매달 1일 이후 처음 새로 읽은 시트로 지난달 마감을 '월마감' 탭에 적는다(한 달에 한 번)."""
        if not getattr(self.settings, "monthly_on", True) or not self._sheet_loaded or not self.sheet_rows:
            return
        if not (self.settings.sheet_on and self._account_verified and self.gauth.is_connected()):
            return                      # 계정을 확인하기 전에는 남의 시트에 쓰지 않는다
        if not self._pulled_once:
            return                      # 다른 PC 기록(설정의 '적은 달')을 받은 뒤에 — _on_synced 가 다시 부른다
        if getattr(self, "_sheet_readonly", False):
            return                      # 보기 전용으로 공유받은 시트 — 써 봐야 403 이다(v1.32)
        t = date.today()
        y, m = monthly.prev_month(t.year, t.month)
        ym = f"{y}-{m:02d}"
        if (self.settings.monthly_last or "") >= ym or getattr(self, "_monthly_busy", "") == ym:
            return
        if getattr(self, "_monthly_failed", "") == ym:
            return                      # 이번 실행에서 이미 못 적었다(권한 없음 등) — 다음에 켤 때 다시
        self._monthly_busy = ym
        self._write_monthly_async(y, m, auto=True)

    def _on_monthly_written(self, ym: str, err: str, auto: bool):
        self._monthly_busy = ""
        dlg = getattr(self, "_monthly_dlg", None)
        if dlg is not None:
            dlg.written(err)
        if err:
            if auto:
                self._monthly_failed = ym   # 시트를 새로 읽을 때마다 다시 쓰려 하지 않게(v1.27)
                crashlog.note(f"월 마감 자동 작성 실패({ym}): {err}")
            return
        if auto:
            self.settings.monthly_last = ym
            self._save_settings()
            y, m = ym.split("-")
            self.sig_toast.emit("월 마감", f"{int(y)}년 {int(m)}월 마감 리포트를 시트 '{monthly.TAB}' 탭에 "
                                         "적었습니다 — 대시보드 [월 마감] 에서 복사할 수 있습니다.")

    # ---- 진행현황 자동 규칙 — 없앴다(v1.28, 지점장 요청 "자동규칙을 삭제해줘") ----
    def _cleanup_auto_rule_todos(self) -> int:
        """자동 규칙이 만든, 아직 안 한 할일을 거둔다(지점장 선택 — autorule_cleanup). 거둔 개수."""
        if not self._pulled_once:
            return 0                     # 다른 PC 기록을 받기 전에는 할일을 고치지 않는다
        gone = autorule_cleanup.pick(self.todos, autorule_cleanup.load_done())
        if not gone:
            return 0
        autorule_cleanup.keep_removed(gone)          # 되살릴 수 있게 이 PC 에 남겨 둔다
        ids = {id(t) for t in gone}
        self.todos = [t for t in self.todos if id(t) not in ids]
        self._save_todos()
        self.refresh_todo()
        self.sig_toast.emit(config.APP_NAME, f"자동 규칙을 없애며, 자동 규칙이 만든 할일 {len(gone)}건"
                                             "(아직 안 한 것)을 지웠습니다.")
        return len(gone)

    def _open_customer_from_board(self, rownum: int):
        """보드 카드를 두 번 누르면 — 표에서 그 고객을 골라 [수정] 을 연다."""
        for r in range(self.tbl_cust.rowCount()):
            it = self.tbl_cust.item(r, 0)
            if it is not None and it.data(Qt.UserRole) == rownum:
                self.tbl_cust.setCurrentCell(r, 1)
                self.on_customer_edit()
                return

    def _move_customer_status(self, rownum: int, status: str):
        """보드에서 카드를 옮겼다 → 그 고객의 진행현황(L열)만 바꾼다.

        화면 먼저 바꾸고, 시트에는 '고객 고치기' 와 같은 길로 쓴다 — 쓰기 직전에
        그 고객이 아직 그 줄에 있는지(고객ID·이름) 확인한다. 못 쓰면 되돌린다.
        """
        cr = next((c for c in self.sheet_rows if c.row == rownum), None)
        if cr is None or cr in self._sheet_pending or not self._sheet_ready() or not self._sheet_writable():
            return
        old = dict(cr.values)
        if (old.get("status") or "").strip() == status:
            return
        cr.values = {**old, "status": status}
        self.refresh_customers()
        self.refresh_dashboard()
        sid, sname = self.settings.sheet_id.strip(), self.settings.sheet_name.strip()

        def worker():
            try:
                cr.row = sheets.update_row(self.gauth, sid, sname, cr.row, {"status": status},
                                           name=old.get("customer", ""), uid=cr.uid, expect=old)
                self.sig_sheet_written.emit(None, cr.row, "")
            except sheets.RowChanged as e:      # 폰 · 다른 PC 가 먼저 바꿨다 — 그쪽 값을 보여 준다
                cr.values = {**old, "status": e.live["values"].get("status", "")}
                self.sig_sheet_written.emit(None, None, f"{e}\n지금 시트의 진행현황은 "
                                            f"'{cr.values['status'] or '빈칸'}' 입니다. 확인하고 다시 옮겨 주세요.")
            except Exception as e:
                cr.values = old         # 롤백 (화면은 핸들러에서 다시 그린다)
                self.sig_sheet_written.emit(None, None, str(e))
        threading.Thread(target=worker, daemon=True).start()

    def eventFilter(self, obj, ev):
        if (ev.type() == QEvent.Resize
                and hasattr(self, "tbl_cust") and obj is self.tbl_cust.viewport()):
            self._fit_cust_columns()
        return super().eventFilter(obj, ev)

    # 진행현황 색 — 줄 전체에 연한 색을 깐다(v1.20.4). 예전엔 진행현황 칸의
    # 글자색만 바꿔서 발주·출고·취소가 한눈에 안 갈렸다.
    # 색을 여기에 박아 두면 다크 화면에서 대비가 3.4:1 까지 떨어져 안 읽혔다.
    # 테마가 들고 있는 강조색을 쓰면 밝은 화면·어두운 화면 각각에 맞는 밝기로 나온다.
    STATUS_TONES = {"출고": "blue", "발주": "green", "취소": "red",
                    "진행보류": "gray"}

    def status_color(self, status: str) -> str:
        """진행현황 글자색. 아는 상태가 아니면 빈 값(기본 글자색을 쓴다)."""
        tone = self.STATUS_TONES.get((status or "").strip())
        return theme.strong(tone) if tone else ""

    CUST_FONT_MIN, CUST_FONT_MAX, CUST_FONT_BASE = 8, 16, 10

    def _cust_font(self) -> int:
        try:
            return max(self.CUST_FONT_MIN, min(self.CUST_FONT_MAX, int(self.settings.cust_font or 10)))
        except Exception:
            return self.CUST_FONT_BASE

    def _cust_w(self, col: int) -> int:
        """열 폭 — 글자를 키운 만큼 같이 넓힌다(기준 10pt 에서 잰 CUST_WIDTHS)."""
        return round(self.CUST_WIDTHS[col] * self._cust_font() / self.CUST_FONT_BASE)

    def _cust_font_tips(self):
        pt = self._cust_font()
        self.btn_cust_font_dn.setToolTip(f"고객 목록 글자 작게 (지금 {pt}pt)")
        self.btn_cust_font_up.setToolTip(f"고객 목록 글자 크게 (지금 {pt}pt)")
        self.btn_cust_font_dn.setEnabled(pt > self.CUST_FONT_MIN)
        self.btn_cust_font_up.setEnabled(pt < self.CUST_FONT_MAX)

    def _cust_font_step(self, step: int):
        pt = max(self.CUST_FONT_MIN, min(self.CUST_FONT_MAX, self._cust_font() + step))
        if pt == self._cust_font():
            return
        self.settings.cust_font = pt
        self._save_settings_quiet()
        self._apply_cust_font()
        self._cust_font_tips()

    def _apply_cust_font(self):
        """글자 · 줄 높이 · 열 폭을 지금 크기대로."""
        t = self.tbl_cust
        t.setStyleSheet(self._cust_table_css())
        f = t.font()
        f.setPointSize(self._cust_font())
        t.setFont(f)                              # 두 줄 칸(금융사 · 차종)이 그리는 글꼴도 따라간다
        t.verticalHeader().setDefaultSectionSize(round(40 * self._cust_font() / self.CUST_FONT_BASE))
        for i in range(t.columnCount()):
            if i not in (self.COL_NOTE,):
                t.setColumnWidth(i, self._cust_w(i))
        self._fit_cust_columns()
        t.viewport().update()

    def _cust_table_css(self) -> str:
        """고객 표 — 글씨 10pt + **진한 선택색**.

        ⚠️ 줄마다 진행현황 색을 깔자 '출고'(연파랑) 줄이 기본 선택색과 거의 같아졌다
           (대비 1.05). 출고 줄을 눌러도 골랐는지 안 보인다. 그래서 이 표만
           선택색을 진한 파랑 + 흰 글자로 바꿔 어떤 연한 줄 색과도 확실히 갈리게 한다.
        """
        return (f"QTableWidget {{ font-size: {self._cust_font()}pt; "
                f"selection-background-color: {theme.fill('blue')}; "
                f"selection-color: {theme.fill_text()}; }}")

    def status_row_color(self, status: str) -> str:
        """그 상태의 줄 전체에 까는 연한 색. 모르는 상태면 빈 값(칠하지 않는다)."""
        tone = self.STATUS_TONES.get((status or "").strip())
        return theme.row_tint(tone) if tone else ""

    # 고객표 열(v1.35 — 금융사·차종을 한 칸으로 합쳤다)
    CUST_WIDTHS = (46, 236, 180, 134, 88, 88, 78, 124, 313, 80)
    COL_NAME = 1
    COL_FINMODEL = 2
    COL_STATUS = 6
    COL_FEE = 7
    COL_NOTE = 8
    # 금액 열은 오른쪽 정렬 (차량가격·수수료)
    MONEY_COLS = (3, 7)
    # 짧은 값이라 가운데로 모아야 읽기 좋은 열 (순번·계약일·출고일·진행현황)
    CENTER_COLS = (0, 4, 5, 6)
    DATE_COLS = (4, 5)
    # 고객표에서 버튼이 들어가는 열 (더블클릭으로 창을 열면 안 되는 자리)
    COL_MENT_BTN = 9

    def _ment_key(self, cr) -> str:
        """안내멘트 복사 이력 키.

        고객ID(시트 U열)가 있으면 그것을 쓴다. 순번·고객명은 언제든 바뀌어서,
        이름을 조금만 고쳐도 '보냄' 표시가 사라지고 브리핑이 다시 알려 왔다.
        ID 가 아직 없는 고객만 예전 방식(순번+고객명)으로 식별한다.
        """
        uid = (getattr(cr, "uid", "") or "").strip()
        if uid:
            return "uid:" + uid
        return f"{cr.seq}|{cr.get('customer')}".strip()

    def _migrate_ment_keys(self):
        """예전 키(순번+고객명)로 남은 '보냄' 기록을 고객ID 키로 옮긴다.

        이 작업이 없으면 이번 판올림 직후 이미 보낸 고객이 전부 '미발송' 으로 되살아난다.
        """
        changed = False
        for cr in self.sheet_rows:
            uid = (getattr(cr, "uid", "") or "").strip()
            if not uid:
                continue
            old_key = f"{cr.seq}|{cr.get('customer')}".strip()
            new_key = "uid:" + uid
            if old_key in self._ment_copied and new_key not in self._ment_copied:
                self._ment_copied.add(new_key)
                changed = True
        if changed:
            self._save_ment_log()

    def _load_ment_log(self) -> set:
        try:
            import json
            p = config.data_file("ment_copied.json")
            if p.exists():
                return set(json.loads(p.read_text(encoding="utf-8")) or [])
        except Exception:
            pass
        return set()

    def _save_ment_log(self):
        self._ment_copied |= self._load_ment_log()      # 동기화로 그사이 들어온 '보냄' 기록을 지킨다(v1.82)
        try:
            import json
            config.atomic_write(
                config.data_file("ment_copied.json"),
                json.dumps(sorted(self._ment_copied), ensure_ascii=False))
        except Exception:
            pass
        self._touch_sync()

    # ---- 고객 메모 (이력 타임라인) ----
    def _load_notes(self) -> dict:
        try:
            import json
            p = config.data_file("customer_notes.json")
            if p.exists():
                o = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(o, dict):
                    return o
        except Exception:
            pass
        return {}

    def _save_notes(self):
        self._notes = sync._merge_dictlist(self._notes, self._load_notes())   # 그사이 폰에서 온 메모를 지킨다(v1.82)
        try:
            import json
            config.atomic_write(
                config.data_file("customer_notes.json"),
                json.dumps(self._notes, ensure_ascii=False, indent=2))
        except Exception:
            pass
        self._touch_sync()

    def _copy_customer_ment(self, cr):
        """고객안내멘트를 클립보드로 복사하고 '보냄' 표시를 남긴다."""
        if not (cr.ment or "").strip():
            QMessageBox.information(
                self, config.APP_NAME,
                "이 고객의 안내멘트가 아직 비어 있습니다.\n"
                "시트에서 자동 생성된 뒤 [불러오기] 하면 복사할 수 있습니다.")
            return
        QApplication.clipboard().setText(cr.ment)
        self._ment_copied.add(self._ment_key(cr))
        self._save_ment_log()
        self.refresh_customers()
        self.sig_toast.emit(config.APP_NAME,
                            f"{cr.get('customer')} 안내멘트를 복사했습니다.")

    def _on_cust_dblclick(self, index):
        # 버튼이 놓인 열(안내멘트)에서는 창을 열지 않는다
        if index.column() == self.COL_MENT_BTN:
            return
        self.on_customer_edit()

    # ---- 우클릭 메뉴 (연락처 · 자료 · 편집) ----
    def _cust_context_menu(self, pos):
        idx = self.tbl_cust.indexAt(pos)
        if idx.isValid():
            self.tbl_cust.selectRow(idx.row())
        cr = self._sel_customer()
        menu = QMenu(self)

        if cr is not None:
            fin = cr.get("finance").strip()
            nums, cands = contacts.for_customer(kb.load_all(), cr)
            if nums:
                head = menu.addAction(f"📞 {fin or '금융사'} 연락처")
                head.setEnabled(False)
                for label, value in nums:
                    a = menu.addAction(f"     {label}   {value}")
                    a.triggered.connect(
                        lambda _c=False, lb=label, v=value: self._copy_phone(lb, v))
            elif cands:
                # 어느 금융사인지 확실하지 않다 — 고르게 한다.
                # 임의로 하나를 고르면 다른 캐피탈로 전화를 걸게 된다.
                sub = menu.addMenu(f"📞 연락처 — '{fin}' 후보 {len(cands)}곳")
                for it in cands[:8]:
                    name = it.get("finance") or it.get("title")
                    m2 = sub.addMenu(name)
                    for label, value in contacts.phones_of(it):
                        a = m2.addAction(f"{label}   {value}")
                        a.triggered.connect(
                            lambda _c=False, lb=f"{name} {label}", v=value:
                            self._copy_phone(lb, v))
            else:
                a = menu.addAction("📞 연락처 없음 (자료검색에 금융사 자료를 넣어 두세요)")
                a.setEnabled(False)
            menu.addSeparator()
            if fin:
                a = menu.addAction(f"🔎 자료검색에서 '{fin}' 열기")
                a.triggered.connect(lambda _c=False, f=fin: self.open_kb_for(f))
            a = menu.addAction("🚑 보험사 사고접수 연락처")
            a.triggered.connect(lambda: self.open_kb_for("보험사 사고접수"))
            name = (cr.values.get("customer") or "").strip()
            att = customer_files(cr)
            if att:
                a = menu.addAction(f"📎 첨부 서류 보기 ({len(att)}개)")
                a.triggered.connect(lambda _c=False, row=cr: self.show_customer_files(row))
            if name:
                a = menu.addAction(f"📁 고객정보에서 '{name}' 서류 보기")
                a.triggered.connect(
                    lambda _c=False, n=name: self.open_files_for(n))
            menu.addSeparator()

        for text, slot in [("수정", self.on_customer_edit),
                           ("이력", self.on_customer_history),
                           ("서류", self.on_customer_docs),
                           ("삭제", self.on_customer_del)]:
            menu.addAction(text).triggered.connect(slot)
        menu.exec(self.tbl_cust.viewport().mapToGlobal(pos))

    def _copy_phone(self, label: str, value: str) -> None:
        QGuiApplication.clipboard().setText(value)
        self.sig_toast.emit(config.APP_NAME, f"{label} {value} 복사됨")

    def open_kb_for(self, query: str) -> None:
        """자료검색 **탭** 을 그 말로 열어 준다 (탭이 없으면 조용히 넘어간다).

        이름을 open_kb_search 로 짓지 않는다 — 그건 전역 단축키가 부르는
        빠른검색 창이고, 인자도 없다. 같은 이름을 두면 나중 정의가 앞의 것을
        조용히 덮어써 단축키가 죽는다(v1.2.5 에서 겪었다).
        """
        tab = getattr(self, "tab_kb", None)
        if tab is None:
            return
        i = self.tabs.indexOf(tab)
        if i >= 0:
            self.tabs.setCurrentIndex(i)
        tab.search_for(query)

    def _sheet_ready(self, quiet: bool = False) -> bool:
        if not self.settings.sheet_on:
            if not quiet:
                QMessageBox.information(
                    self, config.APP_NAME,
                    "[설정] → '구글 시트 고객관리' 에서 사용을 켜고 시트 주소를 지정하세요.")
            return False
        if not self.gauth.is_connected():
            if not quiet:
                QMessageBox.information(self, config.APP_NAME,
                                        "먼저 [설정]에서 Google 로그인 하세요.")
            return False
        if not (self.settings.sheet_id or "").strip():
            if not quiet:
                QMessageBox.information(self, config.APP_NAME, "설정에서 시트 주소를 입력하세요.")
            return False
        # 저장된 권한 목록에 스프레드시트가 없으면 요청 전에 미리 안내
        if not self.gauth.has_scope(config.SCOPE_SHEETS):
            if not quiet:
                QMessageBox.information(
                    self, config.APP_NAME,
                    "로그인 토큰에 스프레드시트 권한이 없습니다.\n"
                    "[설정] → [Google 로그아웃] 후 다시 [Google 로그인] 을 해주세요.")
            return False
        return True

    def _open_sheet(self):
        sid = (self.settings.sheet_id or "").strip()
        if not sid:
            QMessageBox.information(self, config.APP_NAME, "설정에서 시트 주소를 입력하세요.")
            return
        webbrowser.open(sheets.sheet_url(sid))

    def _auto_load_sheet(self, tries: int = 0):
        """시작 후 고객관리 시트를 자동으로 불러온다.

        구글 계정 확인이 끝나야 **그 계정의 설정**(시트 사용 여부·주소)을 알 수 있는데,
        그건 네트워크 왕복이라 몇 초 걸린다. 예전에는 시작 0.8초에 딱 한 번만
        시도하고, 아직 설정을 모르면 조용히 포기해 버려서 불러오기가 아예
        일어나지 않았다. 이제 준비될 때까지 잠깐씩 다시 확인한다.
        """
        if getattr(self, "_auto_load_started", False) or self._sheet_loaded:
            return
        # ⚠️ 계정이 확인되기 **전**에는 공용 폴더의 설정을 들고 있다. 거기엔
        # 시트 이름이 기본값('미출고차량')으로 남아 있어서, 여기서 먼저 불러오면
        # 설정에 적어 둔 이름('고객관리')이 아니라 기본값으로 조회해 오류창이 떴다.
        # 게다가 _auto_load_started 가 켜져 버려, 계정이 확인된 뒤 다시 불러오지도
        # 못했다. 구글에 연결돼 있으면 계정 확인을 기다린다.
        # (v1.26: 지난번에 확인한 계정 폴더로 켰으면 그 설정이 맞다 — 기다리지 않는다)
        if (self.gauth.is_connected() and not getattr(self, "account_email", "")
                and not getattr(self, "_provisional_account", "")):
            if tries < 12:
                QTimer.singleShot(1500, lambda: self._auto_load_sheet(tries + 1))
            return
        if self._sheet_ready(quiet=True):
            self._auto_load_started = True
            self.load_sheet_async(manual=False)
            return
        if tries < 12:                       # 약 20초까지 기다려 본다
            QTimer.singleShot(1500, lambda: self._auto_load_sheet(tries + 1))

    def load_sheet_async(self, manual: bool = False):
        """시트를 백그라운드로 읽어온다 (창이 멈추지 않게)."""
        if not self._sheet_ready(quiet=not manual):
            return
        # 이미 읽는 중이면 또 읽지 않는다(v1.31.3) — 켠 직후 설정에서 시트를 켜면 '저절로 불러오기' 와
        # '설정 저장 뒤 불러오기' 가 겹쳐, 못 읽을 때 같은 오류 창이 두 번 떴다.
        if getattr(self, "_sheet_loading", None) == self._sheet_epoch:
            return
        self._sheet_loading = self._sheet_epoch
        # 누가 불렀든 이제 읽는다 — 켠 직후의 '저절로 불러오기'(_auto_load_sheet)는 더 조르지 않는다.
        # 안 그러면 방금 실패한 것을 1.5초 뒤 또 읽어 같은 오류 창이 한 번 더 뜬다.
        self._auto_load_started = True
        self.btn_cust_load.setEnabled(False)
        self.lbl_cust.setText("고객관리 시트를 불러오는 중…")
        sid, sname = self.settings.sheet_id.strip(), self.settings.sheet_name.strip()
        # 읽는 사이 계정·시트가 바뀌면(_reset_sheet_cache) 늦게 온 결과는 버린다 —
        # 지난번 계정 폴더로 켰다가 다른 계정으로 확인된 경우 등(v1.26)
        epoch = self._sheet_epoch
        live = lambda: epoch == self._sheet_epoch          # noqa: E731

        # 드롭다운 목록(금융사 등)은 거의 안 바뀐다 — [불러오기] 를 눌렀거나 30분 지났을 때만 새로 읽는다(v1.34,
        # 시트 읽기 한도를 아낀다). 그 밖엔 들고 있던 것을 그대로 쓴다.
        old_drops = dict(self._sheet_dropdowns or {})
        want_drops = manual or time.time() - getattr(self, "_drops_at", 0.0) > 30 * 60

        def worker():
            try:
                # 1) 목록 + 요약 (요청 1회, 분량 큰 안내멘트는 제외)
                _hdr, rows, summary = sheets.read_rows(self.gauth, sid, sname)
                raw = sheets.take_raw(sid, sname)
                last = rows[-1].row if rows else _hdr
                if not live():
                    return
                self.sig_sheet_rows.emit((rows, summary, _hdr, epoch), last, "")
                ments = docs = uids = drops = None
                # 1-2) 칸에 걸린 드롭다운 목록(금융사 등) — 고객이 없는 새 시트에서도 고를 수 있게
                if want_drops:
                    try:
                        drops = sheets.read_dropdowns(self.gauth, sid, sname, _hdr)
                        self._drops_at = time.time()
                    except Exception:
                        drops = None
                if drops is None:
                    drops = old_drops            # 안 읽었거나 못 읽었다 — 들고 있던 것(없으면 빈 것)
                if drops is not None and live():
                    self.sig_sheet_drops.emit(drops or {}, epoch)
                # 2) 안내멘트는 목록을 띄운 뒤 뒤이어 채운다
                try:
                    ments = sheets.read_ments(self.gauth, sid, sname)
                    if ments and live():
                        self.sig_sheet_ments.emit(ments)
                except Exception:
                    pass
                # 3) 견적서(S열 수식 — 그림이 있는지) · 고객ID(U열) · 서류 첨부(V열, v1.33) — 한 요청으로(v1.34).
                #    S 는 수식 그대로 읽어야 '이미지 있음' 을 안다. U·V 가 아직 없는 시트면 빈 값이다.
                files = None
                try:
                    docs, uids, files = sheets.read_extras(self.gauth, sid, sname)
                    if docs and live():
                        self.sig_sheet_docs.emit(docs)
                    if uids and live():
                        self.sig_sheet_uids.emit(uids)
                    if live():
                        self.sig_sheet_files.emit(files or {}, epoch)
                except Exception as e:
                    # v1.80 — 말없이 넘어가면 그 순간 연 고객이 '서류 0개 · 고객ID 없음' 으로 보였다
                    if live():
                        self.sig_extras_failed.emit((str(e).splitlines() or ["오류"])[0][:90], epoch)
                # 5) 다음에 켤 때 바로 보이게 받은 그대로 둔다(v1.26 — sheet_cache)
                if raw and live():
                    sheet_cache.save(sid, sname, raw[0], raw[1], ments, uids, docs, drops, files)
                # 6) 고객ID 까지 다 왔다 — 월 마감은 이때 본다
                if live():
                    self.sig_sheet_done.emit(epoch)
            except Exception as e:
                if live():
                    self.sig_sheet_rows.emit(None, 0, str(e))
        threading.Thread(target=worker, daemon=True).start()

    def _show_sheet_cache(self) -> bool:
        """저장해 둔 고객 목록을 바로 그린다(새로 읽기 전까지). 그렸으면 True."""
        if self._sheet_loaded or self.sheet_rows or not self.settings.sheet_on:
            return False
        sid, sname = self.settings.sheet_id.strip(), self.settings.sheet_name.strip()
        if not sid:
            return False
        c = sheet_cache.load(sid, sname)
        if not c:
            return False
        try:
            hdr, rows, summary = sheets.parse_rows(c["left"], c["right"], sname)
        except Exception:
            return False
        if not rows:
            return False
        self.sheet_rows = rows
        self._sheet_last_row = rows[-1].row
        self._sheet_header_row = hdr
        self._sheet_dropdowns = c.get("drops") if isinstance(c.get("drops"), dict) else {}
        self.sheet_choices = sheets.merge_choices(sheets.choices(rows), self._sheet_dropdowns)
        self._sheet_cached_at = c.get("saved", "")
        for cr in rows:                      # 늦게 오던 칸들도 같이 둔 것을 채운다
            if c["ments"].get(cr.row):
                cr.ment = c["ments"][cr.row]
            if c["docs"].get(cr.row):
                cr.values["doc"] = c["docs"][cr.row]
            if c["uids"].get(cr.row):
                cr.uid = c["uids"][cr.row]
            if c.get("files", {}).get(cr.row):
                cr.files_cell = c["files"][cr.row]
        self._sheet_cache_note = "새로 불러오는 중…"
        self._show_summary(summary)
        self.refresh_customers()
        self.refresh_dashboard()
        return True

    def _on_sheet_drops(self, drops, epoch: int):
        """시트 칸의 드롭다운 목록이 왔다 — 고객 등록·수정 창의 후보에 더한다."""
        if epoch != self._sheet_epoch:
            return
        self._sheet_dropdowns = dict(drops or {})
        self.sheet_choices = sheets.merge_choices(sheets.choices(self.sheet_rows), self._sheet_dropdowns)

    def _on_sheet_ments(self, ments: dict):
        """안내멘트가 뒤늦게 도착 → 해당 행에 채우고 복사 버튼을 살린다."""
        changed = False
        for cr in self.sheet_rows:
            m = ments.get(cr.row)
            if m and m != cr.ment:
                cr.ment = m
                changed = True
        if changed:
            self.refresh_customers()

    def _reset_sheet_cache(self):
        """다른 시트/탭으로 바뀌었을 때 — 캐시한 행 정보를 모두 버린다."""
        self._sheet_epoch += 1          # 읽는 중이던 앞 시트의 결과는 버린다
        self.btn_cust_load.setEnabled(True)   # (버린 결과는 단추를 되살리지 않는다)
        self._sheet_can_edit = None     # 다른 시트 — 고칠 수 있는지는 다시 알아본다
        self._sheet_readonly = False
        for b in getattr(self, "_cust_write_btns", []):
            b.setEnabled(True)
            b.setToolTip("")
        self.sheet_rows = []
        self._sheet_pending = []
        self._sheet_last_row = 0
        self._sheet_header_row = 0
        self._sheet_loaded = False
        self._files_ready = False
        self._extras_note = ""
        self._sheet_read_at = None
        self.sheet_choices = {}
        self._sheet_dropdowns = {}
        self._drops_at = 0.0             # 다른 시트 — 드롭다운도 새로 읽는다
        self.lbl_cust_summary.hide()
        self._summary_data = []
        self.refresh_customers()

    def _on_sheet_uids(self, uids: dict):
        """고객ID(U열)가 뒤늦게 도착 → 채우고, 옛 '보냄' 기록을 ID 키로 옮긴다."""
        changed = False
        for cr in self.sheet_rows:
            v = uids.get(cr.row)
            if v and cr.uid != v:
                cr.uid = v
                changed = True
        if changed:
            self._migrate_ment_keys()
            self.refresh_customers()

    def fetch_rates_async(self):
        """공유 수당율을 전용 스프레드시트에서 받아온다.

        고객관리 시트를 안 쓰는 PC 도 계산기는 쓰므로, 시트 연동 여부와 상관없이
        구글에 연결돼 있으면 받아온다. 권한이 없거나 실패하면 조용히 넘어가고
        이 PC 에 저장된 마지막 값으로 계산한다.
        """
        if not self.gauth.is_connected():
            return

        def worker():
            try:
                rates = sheets.read_rates(self.gauth, config.RATES_SHEET_ID)
                if rates:
                    self.sig_sheet_rates.emit(rates)
            except Exception:
                pass
        threading.Thread(target=worker, daemon=True).start()

    def _on_sheet_rates(self, rates: dict):
        """공유 수당율이 도착 → 이 PC 에도 저장하고 계산기에 반영."""
        try:
            from . import commission
            if rates != commission.load_rates():
                commission.save_rates(rates)
                if hasattr(self, "tab_comm"):
                    self.tab_comm.reload_rates()
        except Exception:
            pass

    def fetch_kb_async(self):
        """공유 업무자료를 전용 스프레드시트에서 받아온다(수당율과 같은 방식).

        실패하면 조용히 넘어가고 이 PC 에 저장된 마지막 자료로 검색한다 —
        인터넷이 끊겨도 자료검색은 되어야 한다.
        """
        if not self.gauth.is_connected():
            return

        def worker():
            try:
                items = sheets.read_kb(self.gauth, config.RATES_SHEET_ID)
                if items:
                    self.sig_sheet_kb.emit(items)
            except Exception:
                pass
        threading.Thread(target=worker, daemon=True).start()

    def _on_sheet_kb(self, items: list):
        """공유 업무자료 도착 → 캐시에 저장하고 검색 화면을 갱신."""
        try:
            if items != kb.load_shared():
                kb.save_shared(items)
                if hasattr(self, "tab_kb"):
                    self.tab_kb.reload()
        except Exception:
            pass

    def _refresh_kb_shared(self, parent=None) -> None:
        """관리자가 자료 편집을 열기 직전 — 시트의 공통 자료를 새로 받는다(못 받으면 저장할 때 다시 본다)."""
        if not self.gauth.is_connected():
            return
        try:
            items = busy.call(lambda: sheets.read_kb_now(self.gauth, config.RATES_SHEET_ID),
                              "회사 공통 자료를 새로 받는 중…", parent or self)
        except Exception:
            return
        if items and items != kb.load_shared():
            kb.save_shared(items)
            self.tab_kb.reload()

    def _push_kb_shared(self, base: list, mine: list, parent=None) -> list | None:
        """관리자가 고친 공통 자료를 시트로 올린다 → 시트에 적힌 목록. 못 올렸거나 그만뒀으면 None(편집 창이 남는다).

        v1.80 — 저장 직전에 시트를 다시 읽어 **내가 고친 자료만** 얹는다(kb_shared.merge). 예전엔 이 PC 에
        받아 둔 옛 목록으로 통째로 덮어, 그 사이 다른 관리자가 넣은 자료가 모두 사라졌다.
        """
        parent = parent or self
        if not self.gauth.is_connected():
            QMessageBox.warning(parent, config.APP_NAME,
                                "구글에 연결되지 않아 회사 공통 자료를 올릴 수 없습니다.\n"
                                "[설정] 에서 로그인한 뒤 다시 [저장] 해 주세요. 쓰신 내용은 이 창에 그대로 있습니다.")
            return None
        sid = config.RATES_SHEET_ID
        try:
            now = busy.call(lambda: sheets.read_kb_now(self.gauth, sid), "시트의 공통 자료를 확인하는 중…", parent)
            items, clash = kb_shared.merge(now, base, mine)
            if clash:
                ans = QMessageBox.question(
                    parent, config.APP_NAME,
                    "그 사이 다른 관리자가 같은 자료를 고쳤습니다:\n· " + "\n· ".join(clash[:8])
                    + "\n\n내가 고친 것으로 바꿀까요?\n[아니오] 는 다른 관리자의 것을 그대로 두고 나머지만 저장합니다.",
                    QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel, QMessageBox.Cancel)
                if ans == QMessageBox.Cancel:
                    return None
                if ans != QMessageBox.Yes:
                    items, _c = kb_shared.merge(now, base, mine, prefer_mine=False)
            if now and kb_shared.shrinks(now, items) and QMessageBox.question(
                    parent, config.APP_NAME,
                    "회사 공통 자료가 줄어듭니다 — 모든 직원에게 바로 반영됩니다.\n\n"
                    + kb_shared.summary(now, items) + "\n\n이대로 저장할까요?") != QMessageBox.Yes:
                return None
            if not kb_shared.same_list(now, items):
                busy.call(lambda: sheets.write_kb(self.gauth, sid, items), "공통 업무자료를 올리는 중…", parent)
        except Exception as e:
            QMessageBox.warning(parent, config.APP_NAME,
                                "공통 업무자료를 저장하지 못했습니다 — 쓰신 내용은 이 창에 그대로 있습니다.\n"
                                "잠시 뒤 다시 [저장] 을 눌러 주세요.\n\n" + str(e)[:300])
            return None
        self.sig_toast.emit(config.APP_NAME, "공통 업무자료를 올렸습니다.")
        return items

    def open_kb_search(self):
        """전역 단축키 → 빠른검색 창. 편집 · 설정 창(모달)이 떠 있으면 띄우지 않는다(v1.84) —
        뜨기만 하고 눌리지 않아 멈춘 것처럼 보였다."""
        if QApplication.activeModalWidget() is not None:
            return
        if getattr(self, "_kb_quick", None) is None:
            self._kb_quick = QuickSearch(self)
            self._kb_quick.extra_find = self._quick_extra
        self._kb_quick.popup()

    QUICK_EXTRA_MAX = 5

    def _quick_extra(self, q: str) -> list:
        """빠른검색 창 — 고객 · 프로모션에서도 찾는다(v1.35, K4). 각각 5건까지."""
        from . import hangul, promo
        q = (q or "").strip()
        if not q:
            return []
        out = []
        n = 0
        for cr in self._visible_sheet_rows():
            hay = " ".join(x for x in (cr.get("customer"), cr.get("model"), cr.get("finance")) if x)
            if not hay or not hangul.matches(hay, q):
                continue
            out.append({"kind": "cust", "label": f"👤 {cr.get('customer')}",
                        "sub": " · ".join(x for x in (cr.get("finance"), cr.get("model"), cr.get("status")) if x),
                        "run": (lambda c=cr: self._quick_open_customer(c))})
            n += 1
            if n >= self.QUICK_EXTRA_MAX:
                break
        blocks = self.tab_promo.blocks_for_search() if hasattr(self, "tab_promo") else []
        n = 0
        for b, rows in promo.search(blocks, q, ""):
            for r in rows:
                if r.get("kind") != "model":
                    continue
                text = promo.row_text(b, r)
                out.append({"kind": "promo", "label": f"🚗 {b.get('brand', '')} {r['cells'][0]}",
                            "sub": text[len(r['cells'][0]):].lstrip(" ·")[:80],
                            "run": (lambda t=text: self._quick_copy_promo(t))})
                n += 1
                if n >= self.QUICK_EXTRA_MAX:
                    break
            if n >= self.QUICK_EXTRA_MAX:
                break
        return out

    def _quick_open_customer(self, cr) -> None:
        self.showNormal() if self.isMinimized() else None
        self.raise_()
        self.activateWindow()
        self.open_customer(cr)

    def _quick_copy_promo(self, text: str) -> None:
        QApplication.clipboard().setText(text)
        self.sig_toast.emit(config.APP_NAME, "프로모션 줄을 복사했습니다 — 카톡 창에서 Ctrl+V")

    def _on_sheet_files(self, files: dict, epoch: int):
        """서류 첨부(V열)가 뒤늦게 도착 — 행마다 채운다(표는 그대로 — 보이는 칸이 아니다)."""
        if epoch != self._sheet_epoch:
            return
        for cr in self.sheet_rows:
            cr.files_cell = files.get(cr.row, "")
        self._files_ready = True
        self._extras_retry = 0

    EXTRAS_RETRY = 3

    def _on_extras_failed(self, err: str, epoch: int):
        """고객ID · 서류 목록을 못 읽었다 — 상태 줄에 알리고 조금 뒤 다시 읽는다(v1.80, 가-3 · 제-3)."""
        if epoch != self._sheet_epoch:
            return
        n = getattr(self, "_extras_retry", 0) + 1
        self._extras_retry = n
        again = n <= self.EXTRAS_RETRY
        self._extras_note = "고객ID · 첨부 서류를 읽지 못했습니다" + (
            " — 1분 뒤 다시 읽습니다" if again else f" — [불러오기] 를 눌러 주세요 ({err})")
        self.refresh_customers()
        if again:
            QTimer.singleShot(60 * 1000, lambda: epoch == self._sheet_epoch and not self._files_ready
                              and self.load_sheet_async(manual=False))

    # ---- 고객정보 폴더 ↔ 고객 서류(v1.35) ----
    def _docs_for_folder(self, folder: str):
        """고객정보 탭에서 고른 폴더 이름의 고객 — (이름, 그 고객이 올려 둔 서류) 또는 None."""
        found = self._rows_named(folder)
        if not found:
            from . import customer_files as cust_folders
            pieces = cust_folders.name_pieces(folder)
            found = [cr for cr in self._visible_sheet_rows()
                     if any(pc and pc in folder for pc in
                            cust_folders.name_pieces(cr.get("customer") or ""))
                     and any(len(pc) >= 2 for pc in pieces)]
        for cr in found:
            atts = customer_files(cr)
            if atts:
                return (cr.get("customer") or folder).strip(), atts
        return None

    def _open_customer_docs(self, att: dict, atts: list) -> None:
        if not hasattr(self, "_cust_opener"):
            self._cust_opener = AttachOpener(self, lambda: self.gauth)
        self._cust_opener.open(att, atts)

    def open_customer_folder(self, name: str, parent=None) -> None:
        """고객 창의 [📁 고객정보 폴더] — 그 고객 폴더를 탐색기(PC 폴더) 또는 드라이브(웹)로 연다.

        먼저 고객정보 탭이 훑어 둔 목록에서 찾고, 없으면 창고 바로 밑만 읽어서 찾는다
        (고객 폴더는 대개 거기 있다). 못 찾으면 그렇다고 알린다."""
        from . import customer_files as cust_folders
        parent = parent or self
        src, why = cust_folders.pick_source(self.settings, self.gauth)
        if src is None:
            QMessageBox.information(parent, config.APP_NAME, "고객정보 폴더를 열 수 없습니다.\n\n" + why)
            return
        pool = self.tab_files.indexed_nodes() if hasattr(self, "tab_files") else []
        node = cust_folders.find_customer_folder(pool, name)
        if node is None:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                top = src.children(src.root_node())
            except Exception:
                top = []
            finally:
                QApplication.restoreOverrideCursor()
            node = cust_folders.find_customer_folder(top, name)
        if node is None:
            QMessageBox.information(
                parent, config.APP_NAME,
                f"고객정보에서 '{name}' 폴더를 찾지 못했습니다.\n"
                "[고객정보] 탭에서 폴더를 만들거나, 폴더 이름을 고객명과 맞춰 주세요.")
            return
        if src.kind == "local":
            QDesktopServices.openUrl(QUrl.fromLocalFile(node.key))
        else:
            QDesktopServices.openUrl(QUrl(f"https://drive.google.com/drive/folders/{node.key}"))

    def show_customer_files(self, cr) -> None:
        """오른쪽 단추 [📎 첨부 서류 보기] — 그 고객의 서류를 크게(← → 로 넘기기)."""
        atts = customer_files(cr)
        if not atts:
            return
        if not hasattr(self, "_cust_opener"):
            self._cust_opener = AttachOpener(self, lambda: self.gauth)
        self._cust_opener.open(atts[0], atts)

    def _on_sheet_docs(self, docs: dict):
        """S열 수식(견적서/계약서)이 뒤늦게 도착 → 해당 행에 채우고 표를 다시 그린다.

        표는 이미 그려진 뒤에 이 값이 도착한다. 다시 그리지 않으면 [보기] 버튼이
        '이미지 없음(—)' 상태로 굳어 눌러도 아무 반응이 없다.
        """
        changed = False
        for cr in self.sheet_rows:
            v = docs.get(cr.row)
            if v and cr.values.get("doc") != v:
                cr.values["doc"] = v
                changed = True
        if changed:
            self.refresh_customers()

    def _on_sheet_rows(self, payload, last_row, err: str):
        self.btn_cust_load.setEnabled(True)
        self._sheet_loading = None           # 목록이 왔다(또는 실패) — 다시 불러올 수 있다
        if payload is None and sheets.QUOTA_MSG.splitlines()[0] in (err or ""):
            # 구글 시트 한도(1분에 60번)에 걸렸다(v1.34) — 창을 띄우지 않는다. 기다리면 풀리므로
            # 한도가 풀릴 때쯤 저절로 다시 읽는다(보이던 목록은 그대로). 다섯 번 넘게 안 되면 한 번만 알린다.
            n = getattr(self, "_quota_retries", 0) + 1
            self._quota_retries = n
            wait = int(sheets.quota_left()) + 5
            if n <= 5:
                self.lbl_cust.setText(f"구글 시트 사용 한도(1분)에 걸려 {wait}초 뒤 저절로 다시 읽습니다")
                QTimer.singleShot(wait * 1000, lambda: self.load_sheet_async(manual=False))
            else:
                self.lbl_cust.setText("구글 시트 사용 한도에 계속 걸립니다 — 잠시 뒤 [불러오기] 를 눌러 주세요")
                if n == 6:
                    self.sig_toast.emit(config.APP_NAME, "구글 시트 사용 한도(계정마다 1분에 60번)에 계속 걸립니다. "
                                        "같은 계정으로 켜 둔 다른 PC·폰 화면이 많으면 줄여 주세요.")
            return
        if payload is not None:
            self._quota_retries = 0
        if payload is None:
            if getattr(self, "_sheet_cached_at", "") and not self._sheet_loaded:
                # 저장해 둔 목록을 보여 주는 중 — 창을 띄우지 않고 조금 뒤 다시 읽는다
                # (PC 를 켠 직후 인터넷이 늦게 붙는 일이 흔하다)
                # v1.27: 왜 못 읽는지도 보여 주고, 계속 안 되면(15분) 알림 한 번 뒤 그만 조른다
                #        ([불러오기] 로 언제든 다시) — 시트 권한이 없어진 경우 등은 기다려도 안 풀린다
                n = getattr(self, "_sheet_cache_fails", 0) + 1
                self._sheet_cache_fails = n
                why = (err or "").strip().splitlines()[0][:60] if (err or "").strip() else ""
                self._sheet_cache_note = ("시트를 읽지 못해 잠시 뒤 다시 읽습니다"
                                          + (f" ({why})" if why else ""))
                if n >= 10:
                    self._sheet_cache_note = "시트를 계속 읽지 못합니다 — [불러오기] 를 눌러 다시 해 보세요" \
                        + (f" ({why})" if why else "")
                    self.sig_toast.emit(config.APP_NAME, "고객관리 시트를 읽지 못하고 있습니다"
                                        + (f": {why}" if why else "")
                                        + " — 저장해 둔 목록을 보여 주는 중입니다. [불러오기] 로 다시 해 보세요.")
                self.refresh_customers()
                if n < 10:
                    QTimer.singleShot(90 * 1000, lambda: (not self._sheet_loaded)
                                      and self.load_sheet_async(manual=False))
                return
            self.lbl_cust.setText("불러오기 실패")
            QMessageBox.warning(self, config.APP_NAME, "시트를 불러오지 못했습니다:\n" + err)
            return
        if len(payload) > 3 and payload[3] != self._sheet_epoch:
            return                      # 읽는 사이 계정·시트가 바뀌었다 — 앞 시트의 결과
        rows, summary, hdr = payload[:3]
        self._sheet_cached_at = ""       # 이제 새로 읽은 것
        self._sheet_cache_fails = 0
        self.sheet_rows = rows
        self._files_ready = False        # 서류(V열) · 고객ID(U열)는 조금 뒤에 온다 — 그 전엔 서류 칸을 잠근다
        self._extras_note = ""
        self._sheet_read_at = datetime.now()
        self._sheet_last_row = last_row
        self._sheet_header_row = hdr
        self.sheet_choices = sheets.merge_choices(sheets.choices(rows), self._sheet_dropdowns)
        self._sheet_pending = []
        self._sheet_loaded = True
        self._show_summary(summary)
        self.refresh_customers()
        self.refresh_dashboard()

    # 상단 현황 항목별 강조색. 색을 여기 박아 두면 테마를 못 따라가 밝은 화면에서
    # 2.5:1(발주·만기)까지 떨어졌다. 브리핑과 같은 색 이름을 쓴다.
    SUMMARY_TONES = {
        "발주": "orange",        # 진행 중
        "가망고객": "violet",     # 잠재
        "지난달출고": "blue",     # 지난 실적
        "이번달출고": "green",    # 이번 실적
    }

    def _show_summary(self, summary):
        """시트 N1:O4 의 발주 현황 + 이번달 실적을 목록 위에 표시.

        발주 현황(N1:O4)이 없는 시트도 있으므로, 요약이 비어 있어도 이번달 실적
        줄은 그린다. (예전엔 요약이 없으면 여기서 바로 빠져나가 실적이 아예 안 보였다)
        """
        self._summary_data = list(summary or [])
        parts = []
        for label, value in (summary or []):
            tone = self.SUMMARY_TONES.get(label.strip())
            col = theme.strong(tone) if tone else theme.c("accent")
            parts.append(
                f"<span style='color:{theme.c('subtext')};font-size:13px;'>{label}</span>"
                f"&nbsp;<span style='color:{col};font-size:23px;"
                f"font-weight:bold;'>{value}</span>")
        line1 = "&nbsp;&nbsp;&nbsp;&nbsp;·&nbsp;&nbsp;&nbsp;&nbsp;".join(parts)

        # 이번달 실적 (출고일 기준) — 지난달 대비 증감과 금융사 분포
        st = sheets.month_stats(self.sheet_rows, date.today())
        sub = theme.c("subtext")
        acc = theme.c("accent")
        fee = f"₩{st['cur_fee']:,}" if st["cur_fee"] else "₩0"
        big = "font-size:16px;font-weight:bold;"
        # 시트 요약(N1:O4)에 '이번달출고' 가 있으면 그 숫자를 믿고 여기서는 빼 둔다 —
        # 두 번 나오면(시트 값 · 앱이 센 값) 둘이 다를 때 어느 쪽이 맞는지 헷갈렸다.
        sheet_has_month = any("".join(str(lb or "").split()) == "이번달출고"
                              for lb, _v in (summary or []))
        bits = [] if sheet_has_month else [
            f"<span style='color:{sub};'>이번달 출고</span>&nbsp;"
            f"<span style='color:{acc};{big}'>{st['cur_cnt']}건</span>"]
        bits.append(f"<span style='color:{sub};'>수수료</span>&nbsp;"
                    f"<span style='color:{acc};{big}'>{fee}</span>")
        if st["prev_cnt"] or st["prev_fee"]:
            diff = st["cur_fee"] - st["prev_fee"]
            pct = (diff / st["prev_fee"] * 100) if st["prev_fee"] else 0
            col = theme.c("status_ok") if diff >= 0 else theme.c("status_bad")
            arrow = "▲" if diff >= 0 else "▼"
            bits.append(f"<span style='color:{sub};'>지난달 대비</span>&nbsp;"
                        f"<span style='color:{col};font-weight:bold;'>"
                        f"{arrow}{abs(pct):.0f}%</span>"
                        f"<span style='color:{sub};'> (지난달 {st['prev_cnt']}건)</span>")
        if st["by_finance"]:
            top = sorted(st["by_finance"].items(), key=lambda kv: -kv[1])[:4]
            dist = " · ".join(f"{f} {n}" for f, n in top)
            bits.append(f"<span style='color:{sub};'>{dist}</span>")
        line2 = "&nbsp;&nbsp;&nbsp;·&nbsp;&nbsp;&nbsp;".join(bits)

        self.lbl_cust_summary.setText((line1 + "<br>" + line2) if line1 else line2)
        # 한 덩어리로 보이게 패널을 깔고 여백을 준다 — 켜자마자 제일 먼저 읽히는 줄
        self.lbl_cust_summary.setStyleSheet(
            f"background:{theme.c('panel_bg')};border:1px solid {theme.c('border')};"
            f"border-radius:10px;padding:10px 14px;")
        self.lbl_cust_summary.show()

    def _visible_sheet_rows(self) -> list:
        """서버 행 + 아직 전송 중인 행 — 순번 내림차순(최근 등록이 맨 위)."""
        allrows = list(self.sheet_rows) + list(self._sheet_pending)

        def key(cr):
            s = (cr.seq or "").strip()
            # 전송 중(순번 미정)인 행은 항상 맨 위로
            return (1, 0) if cr in self._sheet_pending else (
                0, int(s) if s.isdigit() else -1)

        return sorted(allrows, key=key, reverse=True)

    def refresh_customers(self):
        self._update_make_sheet_btn()
        q = (self.ed_cust_find.live_text() or "").strip().lower() if hasattr(self, "ed_cust_find") else ""
        self.tbl_cust.setRowCount(0)
        rows = self._visible_sheet_rows()
        shown = 0
        shown_rows = []
        hits = []
        for cr in rows:
            if q:
                hay = " ".join([cr.get("customer"), cr.get("model"),
                                cr.get("finance")]).lower()
                if q not in hay:
                    continue
            hits.append(cr)
        self._paint_cust_chips(hits)
        want = self._cust_status
        for cr in hits:
            if want and (cr.get("status") or "").strip() != want:
                continue
            shown_rows.append(cr)
            r = self.tbl_cust.rowCount()
            self.tbl_cust.insertRow(r)
            pend = cr in self._sheet_pending
            status = cr.get("status")
            fee = sheets.fmt_money(cr.total)
            price = sheets.fmt_money(cr.get("price"))
            # 내용은 여러 줄일 수 있다 — 표에서는 한 줄로 이어 붙인다
            note = " ".join((cr.get("note") or "").split())
            fin, model = (cr.get("finance") or "").strip(), (cr.get("model") or "").strip()
            vals = [cr.seq if not pend else "…",
                    ("[등록중] " if pend else "") + cr.get("customer"),
                    "\n".join(x for x in (fin, model) if x) if (fin and model) else (fin or model),
                    (f"₩{price}" if price else ""),
                    short_date(cr.get("contract_date")), short_date(cr.get("deliver_date")), status,
                    (f"₩{fee}" if fee else ""), note]
            for c, val in enumerate(vals):
                item = QTableWidgetItem(val)
                item.setData(Qt.UserRole, cr.row)
                if c in self.MONEY_COLS:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                elif c in self.CENTER_COLS:
                    item.setTextAlignment(Qt.AlignCenter)
                if c == self.COL_NOTE and note:
                    item.setToolTip(cr.get("note"))   # 잘린 부분은 툴팁으로
                elif c == self.COL_FINMODEL:
                    item.setData(TwoLineDelegate.TOP, fin if (fin and model) else "")
                    item.setToolTip(" · ".join(x for x in (fin, model) if x))
                elif c in self.DATE_COLS and val:
                    item.setToolTip((cr.get("contract_date") if c == self.DATE_COLS[0]
                                     else cr.get("deliver_date")) or "")
                self.tbl_cust.setItem(r, c, item)
            # 진행현황: 출고=파랑 / 발주=초록 / 취소=빨강 / 진행보류=회색 — **줄 전체**
            row_bg = self.status_row_color(status)
            if row_bg and not pend:
                bg = QColor(row_bg)
                # 단추가 들어가는 칸(안내멘트·견적서)은 항목이 없다. 빈 항목을
                # 만들어 같이 칠해야 단추 둘레가 흰 채로 남지 않는다.
                for c in range(self.tbl_cust.columnCount()):
                    cell = self.tbl_cust.item(r, c)
                    if cell is None:
                        cell = QTableWidgetItem("")
                        cell.setData(Qt.UserRole, cr.row)
                        self.tbl_cust.setItem(r, c, cell)
                    cell.setBackground(bg)
                # ⚠️ 진행현황 글자는 **본문색 + 굵게**. 색 배경 위에 색 글자를 두면
                #    4.3:1 로 떨어져 오히려 안 읽혔다(재 봤다). 색은 줄이 말해 준다.
                cell = self.tbl_cust.item(r, self.COL_STATUS)
                f = cell.font()
                f.setBold(True)
                cell.setFont(f)
            # 안내멘트 복사 버튼 (+ 보낸 적 있으면 표시)
            done = self._ment_key(cr) in self._ment_copied
            # 글자가 길면 칸을 넘어 잘린다. 보낸 표시는 앞의 체크와 초록색으로만 한다.
            btn = QPushButton("✓ 복사" if done else "복사")
            btn.setEnabled(not pend)
            btn.setToolTip("고객안내멘트를 클립보드로 복사합니다"
                           + ("\n(이미 복사한 적이 있습니다)" if done else ""))
            if done:
                btn.setStyleSheet(f"color:{theme.c('status_ok')};")
            btn.clicked.connect(lambda _c=False, row=cr: self._copy_customer_ment(row))
            self.tbl_cust.setCellWidget(r, self.COL_MENT_BTN, btn)

            if pend:
                fg = QColor(theme.c("subtext"))
                for c in range(self.COL_MENT_BTN):
                    cell = self.tbl_cust.item(r, c)
                    if cell is not None:
                        cell.setForeground(fg)
            shown += 1
        self._fit_cust_columns()
        # 보드도 같은 고객(검색 결과)으로 — 등록 중인 줄은 아직 옮길 수 없어 뺀다
        self._cust_shown = [c for c in shown_rows if c not in self._sheet_pending]
        if hasattr(self, "board") and self.cust_stack.currentWidget() is self.board:
            self.board.set_rows(self._cust_shown)
        if hasattr(self, "renew") and self.cust_stack.currentWidget() is self.renew:
            self._paint_renewals()
        if hasattr(self, "tab_greet"):
            self.tab_greet.templates.refresh()     # 고객 안내멘트 미리보기(시트에서 온 글)
        total = len(rows)
        cached = getattr(self, "_sheet_cached_at", "") if not self._sheet_loaded else ""
        self.lbl_cust.setText(
            f"고객 {total}건" + (f" · 보이는 것 {shown}건" if (q or want) else "")
            + f"   (시트: {self.settings.sheet_name})"
            + (f"   · 저장해 둔 목록({cached}) — "
               + getattr(self, "_sheet_cache_note", "새로 불러오는 중…") if cached else self._sheet_asof())
            + (f"   · ⚠ {self._extras_note}" if getattr(self, "_extras_note", "") else ""))

    def _sheet_asof(self) -> str:
        """'14:32 기준' — 목록을 시트에서 언제 읽었나(며칠 켜 둔 PC 는 날짜까지, 제-1)."""
        at = getattr(self, "_sheet_read_at", None)
        if at is None:
            return ""
        day = "" if at.date() == date.today() else f"{at.month}/{at.day} "
        return f"   · {day}{at:%H:%M} 기준"

    # '내용' 열은 창 폭에 따라 늘었다 줄었다 한다. 이보다 좁아지면 아무 글자도
    # 안 보여 차라리 가로 스크롤이 낫다.
    NOTE_MIN_W = 70
    # 좁은 화면에서 내용을 이만큼 남기고, 그래도 모자라면 고객명을 NAME_MIN_W 까지 줄인다(v1.35)
    NOTE_SOFT_W = 200
    NAME_MIN_W = 170

    # ---- 진행현황 칩(v1.35) ----
    def _paint_cust_chips(self, hits: list) -> None:
        if not hasattr(self, "cust_chips"):
            return
        counts: dict = {}
        for cr in hits:
            st = (cr.get("status") or "").strip()
            if st:
                counts[st] = counts.get(st, 0) + 1
        # 보드와 같은 차례(상담 → 심사 → 가결 → 발주 → 출고 대기 → 출고 → 보류 → 취소), 같으면 많은 것부터
        order = sorted(counts, key=lambda st: (board.stage(st), -counts[st], st))
        if self._cust_status and self._cust_status not in counts:
            order.append(self._cust_status)      # 고른 칩은 0건이 돼도 남겨 둔다(풀 수 있게)
        self.cust_chips.set_items([(st, st, counts.get(st, 0)) for st in order])
        self.cust_chips.set_current(self._cust_status)
        self.cust_chips.setVisible(bool(self.sheet_rows) or bool(self._sheet_pending))

    def _on_cust_chip(self, key: str) -> None:
        self._cust_status = key
        self.refresh_customers()

    def _clear_cust_filters(self) -> None:
        """검색어·진행현황 칩을 풀어 고객이 다 보이게(대시보드에서 고객을 눌렀을 때)."""
        if hasattr(self, "ed_cust_find") and self.ed_cust_find.live_text():
            self.ed_cust_find.blockSignals(True)
            self.ed_cust_find.setText("")
            self.ed_cust_find.blockSignals(False)
        self._cust_status = ""
        self.refresh_customers()

    def _fit_cust_columns(self):
        """남거나 모자라는 폭을 '내용' 열이 받아 낸다.

        다른 열은 전부 글자가 다 보여야 하는 값(고객명·금융사·차종·금액·날짜)이라
        건드리지 않는다. 내용만 길어서 어차피 다 못 보여 주므로, 늘어날 때도
        줄어들 때도 이 열이 맡는다. 잘린 부분은 툴팁으로 본다.
        """
        if getattr(self, "_fitting_cols", False):
            return          # 폭을 바꾸면 스크롤바가 생겼다 사라지며 다시 불린다
        self._fitting_cols = True
        try:
            col, name = self.COL_NOTE, self.COL_NAME
            vp = self.tbl_cust.viewport().width()
            others = sum(self.tbl_cust.columnWidth(i)
                         for i in range(self.tbl_cust.columnCount()) if i not in (col, name))
            room = vp - others                     # 고객명 + 내용 이 나눠 쓸 폭
            name_w = self._cust_w(name)
            if room < name_w + self.NOTE_SOFT_W:
                # 좁은 화면(v1.35) — 내용을 NOTE_SOFT_W 까지 줄였는데도 모자라면 고객명도 줄인다
                name_w = max(self.NAME_MIN_W, room - self.NOTE_SOFT_W)
            self.tbl_cust.setColumnWidth(name, name_w)
            self.tbl_cust.setColumnWidth(col, max(self.NOTE_MIN_W, room - name_w))
        except Exception:
            pass
        finally:
            self._fitting_cols = False

    def _sel_customer(self):
        r = self.tbl_cust.currentRow()
        if r < 0:
            return None
        it = self.tbl_cust.item(r, 0)
        if it is None:
            return None
        rownum = it.data(Qt.UserRole)
        for cr in self._visible_sheet_rows():
            if cr.row == rownum:
                return cr
        return None

    def on_customer_add(self):
        if not self._sheet_ready() or not self._sheet_writable():
            return
        # 시트를 한 번이라도 읽었으면 고객이 0명이어도(새로 만든 시트) 등록할 수 있다(v1.28.4)
        # — 예전엔 고객 줄이 없으면 '불러오기' 만 하라고 해서, 시트에 손으로 한 명을 넣어야 했다
        if not self._sheet_loaded and not self.sheet_rows and not self._sheet_pending:
            QMessageBox.information(self, config.APP_NAME,
                                    "먼저 [불러오기]로 시트를 읽어주세요.")
            return
        if not self._sheet_header_row:
            QMessageBox.information(self, config.APP_NAME,
                                    "시트의 머리글(순번/고객명…) 줄을 아직 모릅니다. [불러오기] 를 다시 눌러 주세요.")
            return
        self._add_customer()

    def _add_customer(self, draft: dict | None = None, draft_files: list | None = None):
        res = CustomerDialog.run("고객 등록", {}, self.sheet_choices, "", self, files=[], auth=self.gauth,
                                 open_folder=self.open_customer_folder, draft=draft, draft_files=draft_files)
        if res is None:
            return
        vals, files = res.values, res.files["files"]
        # 행 번호를 **먼저 예약**한다. 추가는 API 왕복이 여러 번이라 몇 초가 걸리는데,
        # 그 사이 두 번째 추가가 같은 번호를 집어 앞 고객을 덮어썼다(과거 실제 버그).
        last = self._sheet_last_row
        self._sheet_last_row = last + 1

        # 화면에 먼저 반영 (임시 행)
        uid = sheets.new_uid()          # 메모/이력을 붙들어 둘 불변 ID
        pend = sheets.CustomerRow(row=last + 1, seq="", total="", uid=uid,
                                  files_cell=sheets.files_cell(uid, files))
        pend.values = dict(vals)
        pend.draft = (dict(vals), files)     # 못 넣으면 이 내용으로 창을 다시 연다(v1.80)
        self._sheet_pending.append(pend)
        self.refresh_customers()

        sid, sname = self.settings.sheet_id.strip(), self.settings.sheet_name.strip()

        hdr_row = self._sheet_header_row

        def worker():
            try:
                v = dict(vals)
                # 순번은 앱이 계산해서 넣는다(A열이 수식이면 "" → 수식에 맡김). 쓰기 직전에 시트에서
                # 센다(SEQ_AUTO, v1.64.4) — 폰 · 다른 PC 와 동시에 추가해도 겹치지 않게.
                seq = sheets.SEQ_AUTO
                try:
                    # U열이 없는 시트면 여기서 만들어 둔다(실패해도 등록은 진행)
                    if hdr_row:
                        sheets.ensure_uid_column(self.gauth, sid, sname, hdr_row)
                except Exception:
                    pass
                newrow = sheets.append_row(self.gauth, sid, sname, v, last,
                                           seq=seq, uid=uid, header_row=hdr_row)
                self.sig_sheet_written.emit(pend, newrow, "")
                # 등록하면서 출고일까지 넣었으면 캘린더에도 — **시트에 들어간 뒤에만**(v1.80. 예전엔 먼저 올려서,
                # 시트 저장이 실패하면 없는 고객의 출고 일정이 남고 다시 등록하면 두 개가 됐다)
                self.sig_deliver_uid.emit(pend, {}, dict(vals))
                if files:                    # 첨부 서류(이미 드라이브에 올렸다) → V열
                    try:
                        sheets.write_files(self.gauth, sid, sname, int(newrow or pend.row), uid, files,
                                           header_row=hdr_row)
                    except Exception as e:
                        self.sig_files_failed.emit((str(e).splitlines() or ["오류"])[0][:200])
            except Exception as e:
                self.sig_sheet_written.emit(pend, None, str(e))
        threading.Thread(target=worker, daemon=True).start()

    def on_customer_edit(self):
        if not self._sheet_ready():
            return
        cr = self._sel_customer()
        if cr is None:
            QMessageBox.information(self, config.APP_NAME, "수정할 고객을 선택하세요.")
            return
        if cr in self._sheet_pending:
            self.sig_toast.emit(config.APP_NAME, "시트에 등록 중입니다. 잠시 후 수정하세요.")
            return
        self._edit_customer(cr)

    def _row_now(self, cr):
        """그 사이 목록을 새로 불러왔으면 새 목록의 같은 고객 — 없으면 그대로."""
        if cr in self.sheet_rows:
            return cr
        for x in self.sheet_rows:
            if cr.uid and x.uid == cr.uid:
                return x
        for x in self.sheet_rows:
            if x.row == cr.row and x.get("customer") == cr.get("customer"):
                return x
        return cr

    def _edit_customer(self, cr, draft: dict | None = None, draft_files: list | None = None):
        """고객 수정 창 → 저장. **내가 바꾼 칸만** 적고, 그 사이 다른 곳에서 바뀐 칸이면 묻는다(v1.80, 가-1)."""
        sid, sname = self.settings.sheet_id.strip(), self.settings.sheet_name.strip()
        row, name, uid = cr.row, cr.get("customer") or "", cr.uid

        def live():
            return sheets.read_live(self.gauth, sid, sname, row, name, uid)
        res = CustomerDialog.run(f"고객 수정 · {name}", cr.values, self.sheet_choices, cr.ment, self,
                                 files=cr.files(), auth=self.gauth, open_folder=self.open_customer_folder,
                                 live=live if self.gauth.is_connected() else None,
                                 files_ready=getattr(self, "_files_ready", False) or bool(cr.files_cell),
                                 draft=draft, draft_files=draft_files)
        if res is None:
            return
        if not self._sheet_writable():       # 보기 전용 — 열어 보기만 되고 저장은 안 된다
            return
        cr = self._row_now(cr)
        if res.live is not None:             # 창을 여는 동안 다시 읽은 것이 화면의 목록보다 새것이다
            cr.values.update(res.live["values"])
            cr.row = res.live["row"]
            cr.uid = cr.uid or res.live["uid"]
            cr.files_cell = res.live["files_cell"]
        if not (res.values or res.files["changed"] or res.files["renamed"] or res.doc_cleared):
            self.refresh_customers()
            self.sig_toast.emit(config.APP_NAME, "바뀐 내용이 없어 시트를 그대로 두었습니다.")
            return
        self._save_customer(cr, res.values, res.files, res.doc_cleared, res.base)

    def _save_customer(self, cr, vals: dict, fres: dict, doc_cleared: bool, base: dict, force: bool = False):
        """바뀐 칸을 시트에 적는다(화면 먼저 · 뒤에서 저장). force 면 다른 곳에서 바뀐 칸도 내 값으로."""
        old, old_files = dict(cr.values), cr.files_cell
        merged = {**old, **vals, **({"doc": ""} if doc_cleared else {})}
        cr.values = merged              # 화면 먼저
        if fres["changed"]:
            cr.files_cell = sheets.files_cell(cr.uid, fres["files"])
        self.refresh_customers()
        sid, sname = self.settings.sheet_id.strip(), self.settings.sheet_name.strip()
        hdr_row = self._sheet_header_row
        ctx = {"cr": cr, "old": old, "old_files": old_files, "vals": vals, "fres": fres, "base": base,
               "doc_cleared": doc_cleared, "merged": merged, "err": "", "clash": None}

        def worker():
            try:
                v = dict(vals)
                if doc_cleared:
                    v["doc"] = ""       # S열 옛 견적서 그림을 서류에서 뺀 경우에만 S열을 비운다
                # 고치기 **전** 이름·ID 로 그 고객이 아직 그 줄에 있는지 확인하고 쓴다
                # (그 사이 시트가 정렬됐거나 폰에서 고객을 넣고 뺐을 수 있다)
                cr.row = sheets.update_row(self.gauth, sid, sname, cr.row, v,
                                           name=old.get("customer", ""), uid=cr.uid,
                                           expect={} if force else base)
            except sheets.RowChanged as e:
                ctx["clash"] = e
                self.sig_cust_saved.emit(ctx)
                return
            except Exception as e:
                ctx["err"] = str(e) or "오류"
                self.sig_cust_saved.emit(ctx)
                return
            self.sig_cust_saved.emit(ctx)
            # 첨부 서류(v1.33) — 고객 줄을 쓴 다음, 같은 줄의 V열에
            for fid, new_name in fres["renamed"]:
                kb_files.rename_remote(self.gauth, fid, new_name)
            if fres["changed"]:
                try:
                    if not cr.uid:       # 옛 고객 — 시트에 정말 ID 가 없는지 보고 발급한다
                        cr.row, cr.uid = sheets.claim_uid(self.gauth, sid, sname, hdr_row, cr.row,
                                                          merged.get("customer", ""))
                    done = sheets.write_files(self.gauth, sid, sname, cr.row, cr.uid, fres["files"],
                                              header_row=hdr_row, base=fres["base"])
                    cr.files_cell = sheets.files_cell(cr.uid, done)
                except Exception as e:
                    cr.files_cell = old_files
                    self.sig_files_failed.emit((str(e).splitlines() or ["오류"])[0][:200])
                    return
            if fres["removed"]:
                kb_files.trash(self.gauth, fres["removed"])     # 뺀 서류는 드라이브 휴지통으로(30일 안에 되살림)
        threading.Thread(target=worker, daemon=True).start()

    def _on_cust_saved(self, ctx: dict):
        """고객 고치기 결과 — 됐으면 출고 캘린더, 겹쳤으면 묻고, 실패면 쓴 내용을 들고 창을 다시 연다(v1.80)."""
        cr, clash = ctx["cr"], ctx["clash"]
        if not ctx["err"] and clash is None:
            self.sig_sheet_written.emit(None, cr.row, "")
            self._sync_deliver_event(cr, ctx["old"], ctx["merged"])
            return
        cr.values, cr.files_cell = ctx["old"], ctx["old_files"]        # 화면을 되돌린다
        name = ctx["old"].get("customer", "")
        if clash is not None:
            now = clash.live["values"]
            cr.values = {**cr.values, **now}
            cr.row = clash.live["row"]
            self.refresh_customers()
            lines = [f"· {sheets.field_label(k)}: 지금 시트 '{now.get(k) or '빈칸'}' → 내가 고친 것 "
                     f"'{sheets.fmt_money(ctx['vals'][k]) if k in sheets.MONEY_FIELDS else ctx['vals'][k] or '빈칸'}'"
                     for k in clash.keys]
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Question)
            box.setWindowTitle(config.APP_NAME)
            box.setText(f"그 사이 다른 곳(폰 · 다른 PC)에서 '{name}' 고객을 고쳤습니다.\n\n"
                        + "\n".join(x[:160] for x in lines) + "\n\n내가 고친 것으로 덮어쓸까요?")
            b_over = box.addButton("덮어쓰기", QMessageBox.AcceptRole)
            b_open = box.addButton("창 다시 열기", QMessageBox.ActionRole)
            box.addButton("저장하지 않기", QMessageBox.RejectRole)
            box.setDefaultButton(b_open)
            box.exec()
            if box.clickedButton() is b_over:
                self._save_customer(cr, ctx["vals"], ctx["fres"], ctx["doc_cleared"], ctx["base"], force=True)
            elif box.clickedButton() is b_open:
                self._edit_customer(cr, draft=ctx["vals"], draft_files=ctx["fres"]["files"])
            return
        self._note_sheet_write(ctx["err"])
        self.refresh_customers()
        if self._ask_reopen("시트 저장 실패:\n" + ctx["err"]):
            self._edit_customer(cr, draft=ctx["vals"], draft_files=ctx["fres"]["files"])

    def _ask_reopen(self, text: str) -> bool:
        """저장이 안 됐다 — 쓴 내용을 들고 창을 다시 열까(다시 치지 않게)."""
        return QMessageBox.warning(self, config.APP_NAME, text + "\n\n쓰신 내용으로 창을 다시 열까요?",
                                   QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes) == QMessageBox.Yes

    # ------------------------------------------------- 캘린더 → 고객으로 이동
    def _rows_named(self, name: str) -> list:
        """고객 칸이 이 이름을 가리키는 줄들.

        ⚠️ 시트의 고객 칸은 "박성일 / 박가네 백년약초" 처럼 슬래시로 여러 조각이다.
           캘린더 제목에서 뽑히는 것은 그중 한 조각(사람 이름)뿐이라
           **통째로 비교하면 못 찾는다.** 조각으로 갈라 견준다.
        """
        want = (name or "").strip()
        if not want:
            return []
        out = []
        for cr in self._visible_sheet_rows():
            cell = (cr.get("customer") or "").strip()
            if not cell:
                continue
            parts = [p.strip() for p in cell.split("/") if p.strip()]
            if cell == want or want in parts:
                out.append(cr)
        return out

    def open_customer_by_name(self, name: str, parent=None):
        """캘린더에서 넘어온 이름으로 그 고객의 출고정보를 연다."""
        parent = parent or self
        if not self._sheet_ready(quiet=True):
            QMessageBox.information(
                parent, config.APP_NAME,
                "고객관리 시트가 연결돼 있지 않습니다.\n"
                "[설정] 에서 시트를 지정하고 [불러오기] 해 주세요.")
            return
        found = self._rows_named(name)
        if not found:
            QMessageBox.information(
                parent, config.APP_NAME,
                f"'{name}' 고객을 고객관리에서 찾지 못했습니다.\n"
                "이름이 바뀌었거나 다른 시트에 있을 수 있습니다.")
            return
        if len(found) > 1:
            # ⚠️ 말없이 첫 번째를 열지 않는다. 동명이인이 있는데 남의 고객 창을
            #    열어 고치면 조용한 사고가 된다.
            items = [f"{cr.get('customer')}  ·  {cr.get('model') or ''}"
                     f"  ·  {cr.get('deliver_date') or '출고일 미정'}" for cr in found]
            from PySide6.QtWidgets import QInputDialog
            pick, okd = QInputDialog.getItem(
                parent, config.APP_NAME,
                f"'{name}' 으로 찾은 고객이 {len(found)}명입니다. 누구를 열까요?",
                items, 0, False)
            if not okd:
                return
            cr = found[items.index(pick)]
        else:
            cr = found[0]

        # 고객관리 탭으로 옮기고 그 줄을 고른 뒤 수정 창을 연다
        tab = getattr(self, "tab_cust", None)
        if tab is not None:
            i = self.tabs.indexOf(tab)
            if i >= 0:
                self.tabs.setCurrentIndex(i)
        self._select_customer_row(cr)
        self.raise_()
        self.activateWindow()
        self.on_customer_edit()

    def _select_customer_row(self, cr) -> bool:
        """고객표에서 그 줄을 골라 보이게 한다."""
        for r in range(self.tbl_cust.rowCount()):
            it = self.tbl_cust.item(r, 0)
            if it is not None and it.data(Qt.UserRole) == cr.row:
                self.tbl_cust.selectRow(r)
                self.tbl_cust.scrollToItem(it)
                return True
        return False

    # ------------------------------------------------- 출고일 → 구글 캘린더
    def _sync_deliver_event(self, cr, old_values: dict, new_values: dict) -> None:
        """출고일이 정해지거나 바뀌면 구글 캘린더에 맞춰 준다.

        무엇을 할지는 deliver_cal.plan() 이 정한다(통신 없는 순수 계산).
        여기서는 그 결정을 실제로 실행하기만 한다.

        ⚠️ **시트 저장이 된 다음에만** 부른다(v1.80 — sig_deliver_uid · _on_cust_saved). 예전엔 저장보다
           먼저 불러, 저장이 실패해도 일정만 남고 다시 등록하면 두 개가 됐다.
           여기서 실패해도 화면을 막지 않는다 — 캘린더에 못 올렸다고 고객 수정이 취소되면 안 된다.
        """
        if not getattr(self.settings, "deliver_to_calendar", True):
            return
        if not self.gauth.is_connected():
            return

        keyword = (self.settings.follow_keyword or "출고").strip() or "출고"
        customer = (new_values.get("customer") or "").strip()
        book = deliver_cal.load()
        # uid 는 기록을 붙들어 두는 열쇠다. 없으면(옛 고객) 할 일이 있을 때만 뒤에서 확인하고 발급한다.
        uid = (cr.uid or "").strip()
        act = deliver_cal.plan(uid, customer,
                               old_values.get("deliver_date", ""),
                               new_values.get("deliver_date", ""),
                               book.get(uid) if uid else None, keyword)
        if act[0] == "none":
            return
        if not uid:
            sid, sname = self.settings.sheet_id.strip(), self.settings.sheet_name.strip()
            hdr = self._sheet_header_row

            def claim():
                try:
                    cr.row, cr.uid = sheets.claim_uid(self.gauth, sid, sname, hdr, cr.row, customer)
                except Exception as e:
                    self.sig_deliver_cal.emit("", "", "", "", "", (str(e).splitlines() or ["오류"])[0][:120])
                    return
                self.sig_deliver_uid.emit(cr, old_values, new_values)     # 이제 ID 가 있다 — 처음부터 다시
            threading.Thread(target=claim, daemon=True).start()
            return

        rmin = self._reminder_minutes()

        def worker():
            try:
                if act[0] == "create":
                    _kind, title, when = act
                    ev = google_client.insert_event(
                        self.gauth, "primary", title, when, all_day=True,
                        reminder_minutes=rmin)
                    self.sig_deliver_new.emit(ev)     # 이번주 목록에 바로 얹는다
                    self.sig_deliver_cal.emit(
                        uid, ev.cal_id or "primary", ev.event_id or "",
                        when.isoformat(), title, "")
                elif act[0] in ("move", "rename"):
                    _kind, cal_id, event_id, title, when = act
                    google_client.update_event(self.gauth, cal_id, event_id,
                                               title, when, all_day=True)
                    self.sig_deliver_cal.emit(uid, cal_id, event_id,
                                              when.isoformat(), title, "")
                elif act[0] == "delete":
                    _kind, cal_id, event_id = act
                    google_client.delete_event(self.gauth, cal_id, event_id)
                    self.sig_deliver_cal.emit(uid, "", "", "", "", "")
            except Exception as e:
                self.sig_deliver_cal.emit(uid, "", "", "", "",
                                          str(e).splitlines()[0][:120])
        threading.Thread(target=worker, daemon=True).start()

    def _on_deliver_cal(self, uid: str, cal_id: str, event_id: str,
                        when: str, title: str, err: str) -> None:
        """출고 일정 처리 결과 — 기록을 남기거나 지운다. (UI 실뜨개)"""
        if err:
            # 조용히 넘기지 않는다. 캘린더에 안 올라갔는데 올라간 줄 알면
            # 출고 당일에야 알게 된다.
            self.sig_toast.emit(config.APP_NAME,
                                "출고 일정을 캘린더에 반영하지 못했습니다.\n" + err)
            return
        book = deliver_cal.load()
        if event_id:
            from datetime import date as _date
            book = deliver_cal.remember(book, uid, cal_id, event_id,
                                        _date.fromisoformat(when), title)
        else:
            book = deliver_cal.forget(book, uid)
        deliver_cal.save(book)

    def _ensure_uid(self, cr) -> str:
        """고객의 불변 ID. 없으면 시트를 다시 읽어 **정말 없을 때만** 발급하고 적는다. 못 하면 ""(알린 뒤).

        v1.1.25 이전에 등록된 고객은 ID 가 없다. 전체를 한꺼번에 채우면 수백 셀
        쓰기가 되고 중간에 실패하면 절반만 적히므로, 실제로 필요할 때 한 명씩 준다.
        v1.80 — 앱이 ID 를 아직 못 읽었을 뿐인 고객에게 새 ID 를 주지 않는다. 시트의 ID 가 덮여
        그 고객의 메모 · 서류 · 이력이 모두 끊겼다(폰 웹은 이미 이렇게 확인한다).
        """
        uid = (cr.uid or "").strip()
        if uid:
            return uid
        sid, sname = self.settings.sheet_id.strip(), self.settings.sheet_name.strip()
        hdr, row, name = self._sheet_header_row, cr.row, cr.get("customer") or ""
        try:
            cr.row, cr.uid = busy.call(
                lambda: sheets.claim_uid(self.gauth, sid, sname, hdr, row, name),
                "시트에서 고객ID 를 확인하는 중…", self)
        except Exception as e:
            QMessageBox.warning(self, config.APP_NAME,
                                "고객ID 를 확인하지 못해 열지 않았습니다(메모 · 서류가 끊기지 않게).\n"
                                "잠시 뒤 다시 해 주세요.\n\n" + (str(e).splitlines() or ["오류"])[0][:160])
            return ""
        return cr.uid

    def on_customer_docs(self):
        """선택한 고객의 심사서류 체크리스트."""
        if not self._sheet_ready():
            return
        cr = self._sel_customer()
        if cr is None:
            QMessageBox.information(self, config.APP_NAME, "서류를 볼 고객을 선택하세요.")
            return
        if cr in self._sheet_pending:
            self.sig_toast.emit(config.APP_NAME, "시트에 등록 중입니다. 잠시 후 여세요.")
            return
        self._open_docs_for(cr, self)

    def _open_docs_for(self, cr, parent):
        """서류 창을 띄우고 바뀐 내용을 저장한다(고객관리·이력 창에서 함께 쓴다)."""
        uid = self._ensure_uid(cr)
        if not uid:
            return
        before = customer_docs.record(self._docs, uid)
        after = customer_docs.CustomerDocsDialog.run(
            cr, before, kb.doc_templates(kb.load_all()), parent)
        if after != before:
            if after.get("items"):
                self._docs[uid] = after
            else:
                self._docs.pop(uid, None)
            self._save_docs(uid)
            self.refresh_customers()      # 표의 서류 진행도 표시를 갱신

    def _load_docs(self) -> dict:
        return customer_docs.load()

    def _save_docs(self, uid: str = ""):
        if uid:                      # 이 고객 것만 바꾼다 — 그사이 동기화로 들어온 다른 고객 것을 지킨다(v1.82)
            now = customer_docs.load()
            if uid in self._docs:
                now[uid] = self._docs[uid]
            else:
                now.pop(uid, None)
            self._docs = now
        try:
            customer_docs.save(self._docs)
        except Exception:
            pass
        self._touch_sync()

    def on_customer_history(self):
        """선택한 고객의 이력 타임라인."""
        if not self._sheet_ready():
            return
        cr = self._sel_customer()
        if cr is None:
            QMessageBox.information(self, config.APP_NAME, "이력을 볼 고객을 선택하세요.")
            return
        if cr in self._sheet_pending:
            self.sig_toast.emit(config.APP_NAME, "시트에 등록 중입니다. 잠시 후 여세요.")
            return

        uid = self._ensure_uid(cr)
        if not uid:
            return
        notes = self._notes.get(uid, [])
        new_notes = CustomerHistoryDialog.run(
            cr, notes, self._ment_key(cr) in self._ment_copied, self,
            on_docs=lambda dlg: self._open_docs_for(cr, dlg))
        if new_notes != notes:
            if new_notes:
                self._notes[uid] = new_notes
            else:
                self._notes.pop(uid, None)
            self._save_notes()

    def on_customer_del(self):
        if not self._sheet_ready() or not self._sheet_writable():
            return
        cr = self._sel_customer()
        if cr is None:
            QMessageBox.information(self, config.APP_NAME, "삭제할 고객을 선택하세요.")
            return
        if cr in self._sheet_pending:
            self.sig_toast.emit(config.APP_NAME, "시트에 등록 중입니다. 잠시 후 삭제하세요.")
            return
        gone = [f["id"] for f in cr.files()]
        if QMessageBox.question(
                self, config.APP_NAME,
                f"'{cr.get('customer')}' 의 입력 내용을 모두 지울까요?\n"
                "(합계·안내멘트 같은 함수 칸은 그대로 두고, 직접 입력한 값만 지웁니다)"
                + (f"\n\n첨부 서류 {len(gone)}개는 구글 드라이브 휴지통으로 옮깁니다(30일 안에 되살릴 수 있습니다)."
                   if gone else "")
        ) != QMessageBox.Yes:
            return

        # 화면에서 먼저 지우고, 시트 반영은 뒤에서
        try:
            self.sheet_rows.remove(cr)
        except ValueError:
            pass
        self.refresh_customers()

        sid, sname = self.settings.sheet_id.strip(), self.settings.sheet_name.strip()

        def worker():
            try:
                # 정렬된 시트에서 다른 고객을 지우지 않도록 지우기 직전에 확인한다
                cr.row = sheets.clear_row(self.gauth, sid, sname, cr.row,
                                          name=cr.get("customer"), uid=cr.uid)
                self.sig_sheet_written.emit(None, cr.row, "")
            except Exception as e:
                self.sig_sheet_deleted_fail.emit(cr, str(e))
                return
            if gone:
                kb_files.trash(self.gauth, gone)
        threading.Thread(target=worker, daemon=True).start()

    def _on_sheet_delete_fail(self, cr, err: str):
        """삭제 실패 → 지웠던 행을 되살린다."""
        self._note_sheet_write(err)
        if cr not in self.sheet_rows:
            self.sheet_rows.append(cr)
        self.refresh_customers()
        QMessageBox.warning(self, config.APP_NAME, "삭제 실패:\n" + err)

    def _on_sheet_written(self, pend, newrow, err: str):
        self._note_sheet_write(err)
        if err:
            if pend is not None and pend in self._sheet_pending:
                self._sheet_pending.remove(pend)
                # 예약해 둔 행 번호를 돌려준다 — 단 그 뒤에 다른 추가가 더 큰 번호를
                # 가져갔으면 그대로 둬야 그 추가가 덮어써지지 않는다.
                if self._sheet_last_row == pend.row:
                    self._sheet_last_row = pend.row - 1
            self.refresh_customers()
            draft = getattr(pend, "draft", None)
            if draft is None:
                QMessageBox.warning(self, config.APP_NAME, "시트 저장 실패:\n" + err)
            elif self._ask_reopen("고객을 시트에 넣지 못했습니다:\n" + err):
                self._add_customer(*draft)
            return
        if pend is not None:
            # 임시 행을 확정 행으로 승격
            if pend in self._sheet_pending:
                self._sheet_pending.remove(pend)
            pend.row = int(newrow or pend.row)
            self.sheet_rows.append(pend)
            self._sheet_last_row = max(self._sheet_last_row, pend.row)
        self.refresh_customers()
        self.sig_toast.emit(config.APP_NAME, "고객관리 시트에 저장했습니다.")
        # 수식(순번·합계·안내멘트)이 계산된 결과를 잠시 뒤 다시 읽어온다.
        # v1.34: 여러 고객을 잇달아 저장하면 한 번만(마지막 저장 2.5초 뒤) — 저장마다 다시 읽어 한도를 먹었다
        self._reload_after_save()

    def _reload_after_save(self, ms: int = 2500):
        """저장 뒤 다시 읽기 — 잇달아 저장하면 타이머를 다시 맞춰 마지막에 한 번만 읽는다."""
        t = getattr(self, "_save_reload_timer", None)
        if t is None:
            t = QTimer(self)
            t.setSingleShot(True)
            t.timeout.connect(self._save_reload_fire)
            self._save_reload_timer = t
        t.start(ms)

    def _save_reload_fire(self):
        if getattr(self, "_sheet_loading", None) == self._sheet_epoch:
            self._reload_after_save(1500)    # 읽는 중이면 끝난 뒤에 — 방금 저장한 것이 빠지지 않게
            return
        self.load_sheet_async(manual=False)

    def _build_alarm_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        row = QHBoxLayout()
        for text, slot in [
            ("추가", self.on_alarm_add), ("수정", self.on_alarm_edit),
            ("삭제", self.on_alarm_del), ("미리보기", self.on_alarm_test),
        ]:
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        row.addStretch()
        v.addLayout(row)
        # v1.35 — '사용' 은 ON/OFF 글자 대신 스위치, '다음 울림' 칸을 더하고 가까운 순으로
        self.tbl_alarm = self._make_table(
            ["사용", "다음 울림", "이름", "요일", "시각", "메모"], [64, 150, 200, 120, 80, 420])
        self.tbl_alarm.doubleClicked.connect(lambda _i: self.on_alarm_edit())
        v.addWidget(self.tbl_alarm)
        return w

    # 표 글자 크기와 한 칸 높이 — 한 곳에서 정한다.
    # 하루 종일 들여다보는 화면이라 조금 크게 잡았다(예전 9pt/기본높이 → 11pt/38px).
    TABLE_PT = 11
    ROW_H = 38

    def _make_table(self, headers, widths, stretch_last: bool = True) -> QTableWidget:
        """표 하나.

        stretch_last=False 면 지정한 폭을 그대로 지킨다. 마지막 열이 버튼 열
        (안내멘트)인 표에서 켜 두면 버튼 칸만 늘어나 보기 나쁘다.
        """
        t = QTableWidget(0, len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.setStyleSheet(f"QTableWidget {{ font-size: {self.TABLE_PT}pt; }}")
        t.verticalHeader().setDefaultSectionSize(self.ROW_H)
        t.verticalHeader().setVisible(False)
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.setSelectionBehavior(QAbstractItemView.SelectRows)
        t.setSelectionMode(QAbstractItemView.SingleSelection)
        t.setShowGrid(True)
        for i, wdt in enumerate(widths):
            t.setColumnWidth(i, wdt)
        t.horizontalHeader().setStretchLastSection(stretch_last)
        return t

    def _build_tray(self):
        self.tray = QSystemTrayIcon(self._app_icon, self)
        self.tray.setToolTip(config.APP_NAME)
        menu = QMenu()
        acts = [
            ("창 열기", self.show_window),
            ("캘린더 열기", self.open_calendar),
            # 브리핑과 주간 요약이 한 화면이 되어 메뉴도 한 줄로 합쳤다
            ("주간 요약", self.show_startup_screen),
            ("바탕화면 캘린더", None),
            ("지금 백업", lambda: self._backup(manual=True)),
            ("업데이트 확인", lambda: self.check_update(manual=True)),
            ("변경 이력", self.open_changelog),
            (None, None),
            ("종료", self.quit_app),
        ]
        for text, slot in acts:
            if text is None:
                menu.addSeparator()
                continue
            if text == "바탕화면 캘린더":
                # 켜고 끄는 줄(✓) — 위젯 설정의 [끄기] 로 껐을 때 다시 켜는 곳
                self.act_desk = QAction(text, self)
                self.act_desk.setCheckable(True)
                self.act_desk.setChecked(desk_calendar.load_prefs()["on"])
                self.act_desk.toggled.connect(self._desk_toggle)
                menu.addAction(self.act_desk)
                continue
            a = QAction(text, self)
            a.triggered.connect(slot)
            menu.addAction(a)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda r: self.show_window() if r == QSystemTrayIcon.DoubleClick else None)
        self.tray.show()

    # ------------------------------------------------------------ 구글 연동
    def update_google_status(self):
        if self.gauth.is_connected():
            miss = self.gauth.missing_scopes(core_only=True)
            if miss:
                # 동의 화면에서 뺀 항목이 있다 — 그 기능만 조용히 안 되던 것을 늘 보이게(v1.31.3)
                names = " · ".join(config.SCOPE_LABELS[m].split("(")[0] for m in miss)
                self.lbl_status.setText(f"구글: 연결됨 — 권한 빠짐({names}) · 설정에서 다시 로그인하세요")
                self.lbl_status.setToolTip(
                    "로그인할 때 구글 동의 화면에서 빠진 항목이 있어 아래 기능이 동작하지 않습니다.\n· "
                    + "\n· ".join(config.SCOPE_LABELS[m] for m in miss)
                    + "\n\n[설정] → [Google 로그아웃] 후 다시 로그인하면서 '모두 선택' 에 체크해 주세요.")
                self.lbl_status.setStyleSheet(f"color:{theme.strong('orange')};")
            else:
                # 잘 붙어 있으면 글자 대신 작은 초록 점(마우스를 올리면 설명) — v1.35
                self.lbl_status.setText("")
                self.lbl_status.setToolTip("")
                self.lbl_status.setStyleSheet(f"color:{theme.c('subtext')};")
                self.lbl_gdot.show()
            if miss:
                self.lbl_gdot.hide()
            self.btn_google.hide()
        else:
            # 단추가 바로 옆에 있으므로 '설정으로 가라'는 안내는 필요 없다
            self.lbl_gdot.hide()
            self.lbl_status.setText("구글: 로그인 필요")
            self.lbl_status.setStyleSheet(f"color:{theme.c('status_bad')};")
            self.btn_google.set_busy(False)
            self.btn_google.apply_theme()
            self.btn_google.show()

    # 설정 창을 거치지 않고 바로 로그인한다. 창이 멈추지 않게 딴 실에서 돌리고,
    # 끝나면 _sig_google_login 으로 화면 실에 돌아온다.
    def on_google_login_click(self):
        if self.gauth.is_connected():
            return
        self.btn_google.set_busy(True)

        # 설정에서 '드라이브에서 직접 조회' 를 켜 두었으면 그 권한도 같이 받는다
        extra = ([config.SCOPE_DRIVE_READ]
                 if getattr(self.settings, "drive_api_on", True) else [])

        def worker():
            try:
                self.gauth.authorize(extra_scopes=extra)
                self.sig_google_login.emit(True, "")
            except Exception as e:
                self.sig_google_login.emit(False, str(e))

        threading.Thread(target=worker, daemon=True).start()

    def _on_google_login_done(self, ok: bool, err: str):
        self.btn_google.set_busy(False)
        self.update_google_status()
        if not ok:
            QMessageBox.warning(self, config.APP_NAME, "로그인 실패:\n" + err)
            return
        self._warn_missing_scopes()
        # 로그인 직후엔 켤 때 연결돼 있던 것과 같은 일을 해 줘야 한다 —
        # 계정 확인 → 계정 폴더 정하기 → 동기화 → 일정/할일·고객 목록.
        # _start_account_sync 가 그 줄을 통째로 밟는다(끝에서 fetch_all_async).
        self._reset_sheet_cache()
        self._auto_load_started = False
        self._start_account_sync(relogin=True)

    def _own_events(self) -> list:
        """내 일정만(지점 공유 캘린더 것은 뺀다) — 팔로업·중복 정리는 내 일정에만 한다."""
        return [ev for ev in self.cal_events if not getattr(ev, "branch", False)]

    def open_status(self, first_run: bool = False):
        """연결 상태 점검 · 처음 설정 안내 · 오류 기록 보내기(v1.32, status_dialog.py)."""
        from .status_dialog import StatusDialog
        old = getattr(self, "_status_dlg", None)
        if old is not None:
            try:
                old.close()
            except RuntimeError:
                pass
        self._status_dlg = StatusDialog(self, first_run=first_run)
        self._status_dlg.show()              # 모달이 아니다 — 보면서 고칠 수 있게
        self._status_dlg.raise_()
        return self._status_dlg

    def _maybe_first_run(self):
        """새 PC 에서 처음 켰다(구글 로그인 전) — 무엇부터 하면 되는지 한 번 보여 준다."""
        flag = config.base_dir() / "first_run.done"
        if self.gauth.is_connected() or flag.exists():
            return
        try:
            flag.write_text("1", encoding="utf-8")
        except OSError:
            return
        self.open_status(first_run=True)

    def _warn_missing_scopes(self) -> bool:
        """방금 로그인했는데 동의 화면에서 뺀 항목이 있으면 바로 알린다(v1.31.3). 알렸으면 True.

        구글 동의 화면은 항목마다 체크를 받는다. 예전엔 빼고 로그인해도 아무 말이 없어서,
        일정·시트·동기화가 '그냥 안 되는' 채로 지냈다(일반 직원 PC 에서 흔하다).
        """
        miss = self.gauth.missing_scopes()
        if not miss:
            return False
        QMessageBox.warning(
            self, config.APP_NAME,
            "구글 로그인은 됐지만, 동의 화면에서 빠진 항목이 있어 아래 기능이 동작하지 않습니다.\n\n· "
            + "\n· ".join(config.SCOPE_LABELS[m] for m in miss)
            + "\n\n[설정] → [Google 로그아웃] 후 다시 로그인하면서,\n"
              "동의 화면의 '모두 선택' 에 체크하고 [계속] 을 눌러 주세요.")
        return True

    def _on_autofetch_toggled(self, on: bool):
        self.settings.auto_fetch = on
        self._save_settings()

    def on_settings_click(self):
        was_connected = self.gauth.is_connected()
        prev_theme = (getattr(self.settings, "theme", "")
                      or ("dark" if self.settings.dark_mode else "light"))
        prev_sheet = (self.settings.sheet_id.strip(), self.settings.sheet_name.strip())
        prev_files = (self.settings.files_dir.strip(),
                      self.settings.drive_api_on,
                      self.settings.files_drive_folder.strip())
        prev_acct = account_settings.local_items(self.settings)
        mine, before = self.settings, replace(self.settings)
        dlg = SettingsDialog(self.gauth, self.settings, self,
                             account=getattr(self, 'account_email', ''),
                             on_backup=self.open_backup,
                             on_sync=lambda: self.sync_now_async(manual=True),
                             on_status=lambda: QTimer.singleShot(0, self.open_status),
                             on_auth=self._on_dialog_auth,
                             on_make_sheet=self.make_customer_sheet)
        prev_branch = getattr(self.settings, "branch_cal", "")
        accepted = dlg.exec() == SettingsDialog.Accepted
        if accepted and self.settings is not mine:
            # 창이 열린 사이 설정을 새로 읽었다(계정 확인 · 백업 되돌리기) — 여기서 고친 칸만 새 설정에 얹는다(v1.82)
            for f in fields(mine):
                if not f.name.startswith("_") and getattr(mine, f.name) != getattr(before, f.name):
                    setattr(self.settings, f.name, getattr(mine, f.name))
        if dlg.logged_in or dlg.logged_out:
            # ⚠️ 이 창 안에서 로그인·로그아웃했다(v1.32.1 — 직원 설정 초기화의 원인).
            #    예전엔 계정을 다시 확인하지 않아, 고친 설정이 **앞사람(또는 공용) 폴더**에 저장되고
            #    다음에 켤 때 그 계정 폴더의 빈 설정으로 보였다. 이제 고친 칸만 들고 있다가
            #    새 계정 폴더·구글 계정 설정을 받은 다음에 얹어 저장한다(_apply_carry).
            if accepted:
                account_settings.stamp_changes(self.settings, prev_acct,
                                               account_settings.local_items(self.settings))
                self._carry = {f.name: getattr(self.settings, f.name) for f in fields(self.settings)
                               if not f.name.startswith("_")
                               and getattr(self.settings, f.name) != getattr(before, f.name)}
            self._after_dialog_auth()
            self.update_google_status()
            return
        if accepted:
            # 시트·서류 폴더를 바꿨으면 바꾼 때를 적고 **그 자리에서** 내 계정에 올린다(v1.30) —
            # 같은 계정으로 로그인한 웹(jyplanner)이 바로 따라온다.
            acct_changed = account_settings.stamp_changes(
                self.settings, prev_acct, account_settings.local_items(self.settings))
            self._save_settings()
            if acct_changed:
                self._push_account_settings(announce=True)
            self._apply_hotkeys()
            self._apply_news_button()              # 뉴스 문서를 바꿨을 수 있다
            self.followup_tracker.last_scan = None  # 설정이 바뀌었으니 다시 스캔
            now_theme = (getattr(self.settings, "theme", "")
                         or ("dark" if self.settings.dark_mode else "light"))
            if now_theme != prev_theme:
                self.apply_theme()   # 고른 테마를 즉시 반영
            if hasattr(self, "tab_comm"):
                self.tab_comm.reload_rates()   # 수당율을 고쳤을 수 있다
            self.fetch_rates_async()
            # 서류 폴더를 바꿨으면 '고객정보' 탭을 다시 읽는다.
            # 예전엔 설정에서 폴더를 지정해도 탭이 그대로여서, 다시 켜기 전엔
            # 아무것도 안 나왔다.
            now_files = (self.settings.files_dir.strip(),
                         self.settings.drive_api_on,
                         self.settings.files_drive_folder.strip())
            if now_files != prev_files and hasattr(self, "tab_files"):
                self.tab_files.set_settings(self.settings)
                self._files_loaded = True
                self.tab_files.reload()
            self._update_make_sheet_btn()
            now_sheet = (self.settings.sheet_id.strip(),
                         self.settings.sheet_name.strip())
            if now_sheet != prev_sheet:
                # 시트/탭이 바뀌면 들고 있던 행 번호는 전부 무의미하다.
                # 안 비우면 이전 탭의 행 번호로 새 탭에 써서 엉뚱한 줄을 덮어쓴다.
                self._reset_sheet_cache()
                if self.gauth.is_connected():
                    self.load_sheet_async(manual=False)
            if getattr(self.settings, "branch_cal", "") != prev_branch and self.gauth.is_connected():
                QTimer.singleShot(0, self.fetch_all_async)   # 지점 캘린더를 바꿨다 — 일정을 새로 받는다
            if hasattr(self, "tab_promo"):
                self.tab_promo.set_where(self.settings.promo_sheet, self.settings.promo_tab)
            if hasattr(self, "btn_follow_ment"):
                self.btn_follow_ment.setText(followup.button_text(self.settings))
            if hasattr(self, "tab_greet"):
                self.tab_greet.set_template_specs(self._ment_specs())   # 설정에서 글·개월을 바꿨을 수 있다
        self.update_google_status()
        # 로그인/로그아웃이 있었으면 데이터 갱신
        if dlg.tasks_changed or (was_connected != self.gauth.is_connected()):
            if self.gauth.is_connected():
                self.fetch_all_async()
            else:
                self.cal_events = []
                self.gtasks = []
                self._calendars_clear()
                self.refresh_calendar()
                self.refresh_todo()
        elif accepted:
            # 설정만 바뀐 경우에도 팔로업 재스캔
            self._run_followups()

    # ---- 설정 창 안에서 로그인·로그아웃 · 구글 계정의 설정 받기(v1.32.1) ----
    def _on_dialog_auth(self):
        """설정 창에서 로그인·로그아웃하는 그 순간 — 확인하기 전엔 지금 폴더를 어느 계정에도 올리지 않는다."""
        self._account_verified = False

    def _after_dialog_auth(self):
        """설정 창을 닫았다 — 메인 창의 [구글 로그인] 과 똑같이 계정을 확인하고 그 계정 폴더로 옮긴다."""
        self._reset_sheet_cache()
        self._auto_load_started = False
        if self.gauth.is_connected():
            # (빠진 권한은 설정 창이 로그인하자마자 이미 알렸다)
            self._start_account_sync(relogin=True)     # 확인 → 그 계정 폴더 → 받기 → _on_synced 에서 얹는다
            return
        # 로그아웃 — 이 사람 폴더를 그만 쓰고 공용 폴더로(다음에 켤 때 앞사람 폴더를 열지 않게)
        self._account_verified = False
        self.account_email = ""
        self._omok_account("")
        self.settle_menu.account("")
        self._provisional_account = ""
        config.forget_account()
        config.set_account("")
        self.reload_data()
        self._apply_carry()
        self.lbl_account.setText("")
        self.cal_events, self.gtasks = [], []
        self._calendars_clear()
        self.refresh_calendar()
        self.refresh_todo()

    def _settings_snapshot(self) -> tuple:
        s = self.settings
        return ((s.sheet_id.strip(), s.sheet_name.strip()),
                (s.files_dir.strip(), s.drive_api_on, s.files_drive_folder.strip()),
                getattr(s, "theme", ""))

    def _settings_follow_up(self, prev: tuple) -> None:
        """설정이 밖에서 바뀌었다(계정 설정 받기 · 옮겨 담기) — 고객 목록·서류 탭·테마를 맞춘다."""
        now = self._settings_snapshot()
        if now[0] != prev[0]:
            self._reset_sheet_cache()
            self._auto_load_started = False
            if self.gauth.is_connected():
                self.load_sheet_async(manual=False)
        if now[1] != prev[1] and hasattr(self, "tab_files"):
            self.tab_files.set_settings(self.settings)
            self._files_loaded = True
            self.tab_files.reload()
        if now[2] != prev[2]:
            self.apply_theme()
        if hasattr(self, "tab_promo"):
            self.tab_promo.set_where(self.settings.promo_sheet, self.settings.promo_tab)
        self._apply_hotkeys()

    def _apply_carry(self):
        """설정 창 안에서 로그인하며 고친 칸을 지금(새) 계정 설정에 얹고 저장한다."""
        carry = getattr(self, "_carry", None)
        if not carry:
            return
        self._carry = None
        prev = self._settings_snapshot()
        for k, v in carry.items():
            if hasattr(self.settings, k):
                setattr(self.settings, k, v)
        self._save_settings()
        self._push_account_settings()
        self._settings_follow_up(prev)

    def _adopt_account_settings(self):
        """구글 계정에 저장된 시트·서류 폴더(account_settings.json)를 받는다 — 이 PC 에 없거나 계정 것이 나중일 때."""
        remote = getattr(self, "_acct_remote", None)
        self._acct_remote = None
        if remote is None or not self._account_verified:
            return
        prev = self._settings_snapshot()
        got = account_settings.adopt(self.settings, remote)
        if not got:
            return
        self._save_settings()
        self._settings_follow_up(prev)
        what = " · ".join({"sheet": "고객관리 시트", "folder": "서류 폴더"}[k] for k in got)
        crashlog.note(f"구글 계정의 설정을 받음: {what}")
        self.sig_toast.emit(config.APP_NAME, f"구글 계정에 저장된 {what} 설정을 불러왔습니다.")

    # ---- 고객관리 시트 만들기(v1.47, sheet_maker) ----
    def _update_make_sheet_btn(self):
        """시트를 아직 정하지 않은 사람에게만 고객관리 탭에 [고객관리 시트 만들기] 를 보인다."""
        if hasattr(self, "btn_make_sheet"):
            self.btn_make_sheet.setVisible(not (self.settings.sheet_id or "").strip())

    def make_customer_sheet(self, parent=None):
        """빈 고객관리리스트를 내 드라이브에 만들고 일정관리기 고객관리 시트로 정한다 → (주소, 탭) 또는 None."""
        parent = parent or self
        if not self.gauth.is_connected():
            QMessageBox.information(parent, config.APP_NAME,
                                    "먼저 [Google 로그인] 을 해 주세요 — 내 구글 드라이브에 만듭니다.")
            return None
        have = (self.settings.sheet_id or "").strip()
        msg = ("빈 고객관리리스트를 내 구글 드라이브에 새로 만들고,\n"
               "일정관리기의 고객관리 시트로 정합니다.")
        if have:
            msg += ("\n\n지금 쓰는 고객관리 시트 대신 새 시트를 씁니다.\n"
                    "(지금 시트는 지워지지 않고 드라이브에 그대로 남습니다)")
        if getattr(self, "_making_sheet", False):
            return None                      # 만드는 중에 또 눌렀다 — 시트가 두 개 생기지 않게(v1.64.3)
        if QMessageBox.question(parent, "고객관리 시트 만들기", msg + "\n\n만들까요?") != QMessageBox.Yes:
            return None
        self._making_sheet = True
        try:
            return self._make_customer_sheet_now(parent)
        finally:
            self._making_sheet = False

    def _make_customer_sheet_now(self, parent):
        from PySide6.QtWidgets import QProgressDialog
        from . import sheet_maker
        dlg = QProgressDialog("빈 고객관리 틀을 읽는 중…", None, 0, 0, parent)
        dlg.setWindowTitle("고객관리 시트 만들기")
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.show()
        box = {"step": "", "res": None, "err": ""}
        who = (getattr(self, "account_email", "") or config.current_account() or "").split("@")[0]
        title = f"{sheet_maker.TITLE} ({who})" if who else sheet_maker.TITLE

        def work():
            try:
                box["res"] = sheet_maker.make(self.gauth, title,
                                              progress=lambda t: box.__setitem__("step", t))
            except Exception as e:
                box["err"] = str(e) or "만들지 못했습니다"

        th = threading.Thread(target=work, daemon=True)
        th.start()
        while th.is_alive():
            if box["step"]:
                dlg.setLabelText(box["step"])
            QApplication.processEvents()
            time.sleep(0.05)
        dlg.close()
        if box["err"] or not box["res"]:
            QMessageBox.warning(parent, config.APP_NAME,
                                "고객관리 시트를 만들지 못했습니다.\n" + (box["err"] or ""))
            return None
        res = box["res"]
        self._apply_new_sheet(res["id"], res["tab"])
        QMessageBox.information(parent, config.APP_NAME,
                                f"내 구글 드라이브에 '{res['title']}' 을(를) 만들고\n"
                                "일정관리기 고객관리 시트로 정했습니다.\n\n"
                                "맨 위 담당자 · 연락처 칸은 시트에서 내 것으로 바꿔 주세요.")
        return res["url"], res["tab"]

    def _apply_new_sheet(self, sid: str, tab: str):
        """새로 만든 시트를 고객관리 시트로 — 저장 · 내 계정에 올리기(웹도 따라온다) · 다시 읽기."""
        prev_acct = account_settings.local_items(self.settings)
        self.settings.sheet_on = True
        self.settings.sheet_id = sid
        self.settings.sheet_name = tab
        changed = account_settings.stamp_changes(self.settings, prev_acct,
                                                 account_settings.local_items(self.settings))
        self._save_settings()
        if changed:
            self._push_account_settings(announce=False)
        self._update_make_sheet_btn()
        self._reset_sheet_cache()
        if self.gauth.is_connected():
            self.load_sheet_async(manual=False)

    def _push_account_settings(self, announce: bool = False):
        """시트·서류 폴더를 계정 설정 파일(account_settings.json)에 바로 올린다(v1.30).

        못 올려도(로그인 전 · 인터넷 끊김) 다음 동기화 때 다시 올린다(sync._account_settings).
        """
        if not self.gauth.is_connected() or not self._account_verified:
            if announce:
                self.sig_acct_pushed.emit("offline")
            return
        snap = replace(self.settings)

        def worker():
            try:
                account_settings.push(self.gauth, snap)
                err = ""
            except Exception as e:
                err = str(e) or "error"
            if announce:
                self.sig_acct_pushed.emit(err)
        threading.Thread(target=worker, daemon=True).start()

    def _on_kb_local_saved(self):
        """내 계정에서만 고친 회사 자료를 저장했다 → **그 자리에서** 내 계정(kb_edits.json)에 올린다(v1.30).
        예전엔 2.5초 뒤 동기화 묶음을 다 올린 다음에야 올라가서, 그게 탈나면 웹에 영영 안 갔다."""
        self._touch_sync()
        self._push_kb_edits(announce=True)

    def _push_kb_edits(self, announce: bool = False):
        if not self.gauth.is_connected() or not self._account_verified:
            if announce:
                self.sig_kb_pushed.emit("offline", [], True)
            return
        if getattr(self, "_kb_pushing", False):
            self._kb_again = getattr(self, "_kb_again", False) or announce   # 끝나면 한 번 더(방금 고친 것)
            return
        self._kb_pushing = True

        def worker():
            from . import kb_edits
            changed, err = [], ""
            try:
                changed = kb_edits.sync(self.gauth) or []
            except Exception as e:
                err = str(e) or "error"
            self.sig_kb_pushed.emit(err, changed, announce)
        threading.Thread(target=worker, daemon=True).start()

    def _on_kb_pushed(self, err: str, changed, announce: bool):
        if err != "offline":
            self._kb_pushing = False
        if changed and hasattr(self, "tab_kb"):
            self.tab_kb.reload()             # 웹·다른 PC 에서 고친 것을 받았다
        if announce and hasattr(self, "tab_kb"):
            if not err:
                self.tab_kb.show_note("내 계정에 저장했습니다 — 웹·업무자료검색에도 바로 반영됩니다", "ok")
            elif err == "offline":
                self.tab_kb.show_note("저장했습니다 — 구글에 연결되면 내 계정에 올립니다", "sub")
            else:
                self.tab_kb.show_note("내 계정에 올리지 못했습니다 — 잠시 뒤 다시 올립니다", "bad")
        again = getattr(self, "_kb_again", False)
        self._kb_again = False
        if again and err != "offline":
            QTimer.singleShot(300, lambda: self._push_kb_edits(announce=True))

    # ---- 휴대폰 인증번호(v1.31) ----
    def _check_login_lost(self):
        """구글 로그인이 뒤에서 풀렸으면(비밀번호 변경 · 권한 해제 등) 한 번만 알린다(v1.84).

        예전엔 인증번호 알림과 자동 동기화가 아무 말 없이 멈춰, 며칠 뒤에야 알았다."""
        if self.gauth.is_connected():
            self._login_told = False
            return
        if not self.gauth.expired or getattr(self, "_login_told", False):
            return
        self._login_told = True
        otp_on = bool(getattr(self.settings, "otp_on", False) and str(getattr(self.settings, "otp_sheet", "") or "").strip())
        what = ("인증번호 알림 · " if otp_on else "") + "자동 동기화 · 구글 일정이 멈췄습니다."
        self.sig_toast.emit("구글 로그인이 풀렸습니다", what + "\n위쪽 [Google 로그인] 을 눌러 다시 로그인해 주세요.")
        self.update_google_status()

    def _poll_otp(self):
        self._check_login_lost()
        s = self.settings
        sid = str(getattr(s, "otp_sheet", "") or "").strip()
        if not getattr(s, "otp_on", False) or not sid:
            self._otp.reset()                # 다시 켜면 그때 있던 것은 '본 것' 으로
            return
        if self._otp_busy or not self.gauth.is_connected() or not self._account_verified:
            return
        if not self.gauth.has_scope(config.SCOPE_SHEETS):
            return                           # 시트 권한 없이 로그인했다 — 상태 줄이 다시 로그인하라고 알린다
        if self._otp_skip > 0:               # 방금 못 읽었다 — 조금 쉬었다가
            self._otp_skip -= 1
            return
        if sheets.quota_left() > 0:
            return                           # 시트 한도(1분)에 걸렸다 — 풀릴 때까지 쉬어 고객 목록·저장이 먼저 되게(v1.34)
        self._otp_tick += 1
        if otp.idle_seconds() > otp.IDLE_SEC and self._otp_tick % otp.IDLE_EVERY:
            return                           # 자리 비움 — 20초에 한 번만(시트 읽기 한도를 아낀다)
        if not otp.fast_now(self._otp) and self._otp_tick % otp.BUSY_EVERY:
            return                           # 평소엔 8초에 한 번 — 브라우저가 앞에 있거나 방금 번호가 왔으면 4초(v1.64.2)
        if not otp.take_turn():
            return                           # 이 PC 의 다른 프로그램(일정관리기 · 업무자료검색)이 맡아 본다
        self._otp_busy = True
        tab = str(getattr(s, "otp_tab", "") or "").strip()

        def worker():
            import requests
            items, err = [], ""
            try:
                items = self._otp.poll(self.gauth, sid, tab)
            except otp.NoAccess:
                err = "denied"               # 이 계정은 그 시트를 볼 수 없다
            except sheets.QuotaError:
                err = "quota"                # 한도 — 1분 쉰다(알리지 않는다)
            except requests.RequestException:
                err = "net"                  # 인터넷이 잠깐 끊겼다 — 알리지 않는다
            except Exception as e:
                err = (str(e).splitlines() or ["error"])[0][:160] or "error"
            self.sig_otp.emit(items, err)
        threading.Thread(target=worker, daemon=True).start()

    def _on_otp(self, items, err: str):
        self._otp_busy = False
        if err == "denied":
            # 기다려도 안 풀린다 — 10분에 한 번만 다시 보고, 한 번만 알린다(v1.31.3)
            self._otp_skip = otp.DENIED_TICKS
            if not getattr(self, "_otp_denied_told", False):
                self._otp_denied_told = True
                self.sig_toast.emit(
                    "휴대폰 인증번호 받기",
                    "이 구글 계정으로는 인증문자 시트를 볼 수 없어 인증번호를 받지 못합니다. "
                    "시트 주인에게 공유를 요청하거나, 쓰지 않으면 [설정] 에서 끄세요.")
            return
        if err:
            self._otp_skip = otp.BACKOFF_TICKS
            if err in ("net", "quota"):
                return                       # 인터넷이 끊긴 것은 다른 곳에서 이미 보인다 · 한도는 1분이면 풀린다
            self._otp_errs += 1
            if self._otp_errs == 3:          # 계속 못 읽으면 한 번만 알린다
                self.lbl_status.setText("인증문자 시트를 읽지 못했습니다 — [설정] 의 시트 주소·로그인 계정을 확인하세요")
                self.lbl_status.setStyleSheet(f"color:{theme.c('status_bad')};")
            return
        self._otp_errs = 0
        self._otp_denied_told = False        # 다시 읽힌다(공유받았다) — 또 막히면 다시 알린다
        copy = bool(getattr(self.settings, "otp_copy", True))
        for it in reversed(items or []):     # 위가 최신 — 오래된 것부터 띄워 새 것이 맨 아래·클립보드에
            if not otp.claim(it):
                continue                     # 이 PC 의 업무자료검색이 방금 띄웠다 — 두 번 띄우지 않는다(v1.32)
            # 카톡 매크로가 도는 중이면 클립보드는 건드리지 않는다(붙여넣을 메시지가 바뀌지 않게) — 번호만 띄운다
            put = copy and not (hasattr(self, "tab_macro") and self.tab_macro.busy())
            if put:
                QApplication.clipboard().setText(it["code"])
            otp_popup.show(it, copied=put)
        self._maybe_clean_otp()

    def _maybe_clean_otp(self):
        """관리자 PC 가 가끔 인증문자 시트의 2일 지난 줄을 지운다(v1.32 — 지점장: '2일만 지나도 자동 삭제')."""
        s = self.settings
        if not getattr(s, "otp_clean", True) or not config.is_rates_admin(getattr(self, "account_email", "")):
            return
        now = time.time()
        if now - getattr(self, "_otp_cleaned_at", 0.0) < otp.CLEAN_EVERY_SEC or getattr(self, "_otp_cleaning", False):
            return
        self._otp_cleaning = True
        self._otp_cleaned_at = now
        sid, tab = str(s.otp_sheet or "").strip(), str(s.otp_tab or "").strip()

        def worker():
            try:
                n = otp.clean_old(self.gauth, sid, tab)
                if n:
                    crashlog.note(f"인증문자 시트의 지난 줄 {n}개를 지웠습니다")
            except Exception:
                pass                         # 못 지워도 받는 데는 지장이 없다 — 6시간 뒤 다시
            finally:
                self._otp_cleaning = False
        threading.Thread(target=worker, daemon=True).start()

    def _on_acct_pushed(self, err: str):
        if not err:
            self.lbl_status.setText("시트·서류 폴더를 내 계정에 저장했습니다 — 웹(jyplanner)에도 바로 반영됩니다")
            self.lbl_status.setStyleSheet(f"color:{theme.c('status_ok')};")
        elif err == "offline":
            self.lbl_status.setText("저장했습니다 — 구글에 연결되면 내 계정(웹)에도 맞춥니다")
            self.lbl_status.setStyleSheet(f"color:{theme.c('subtext')};")
        else:
            self.lbl_status.setText("내 계정에 올리지 못했습니다 — 다음 동기화 때 다시 올립니다")
            self.lbl_status.setStyleSheet(f"color:{theme.c('status_bad')};")

    def fetch_all_async(self):
        if not self.gauth.is_connected():
            QMessageBox.information(
                self, config.APP_NAME,
                "먼저 [Google 로그인] 을 눌러 구글 계정에 연결하세요.")
            return
        self.btn_fetch.setEnabled(False)
        self.last_fetch = datetime.now()
        # 지점 공유 캘린더(v1.32) — 캘린더 창도 같은 것을 읽게 여기서 알려 둔다
        google_client.set_branch_calendar(getattr(self.settings, "branch_cal", ""))

        # 팔로업이 켜져 있으면 과거 출고 일정까지 스캔하도록 과거 구간도 받는다
        back_days = 0
        if self.settings.follow_on:
            back_days = self.settings.follow_months * 31 + 30

        epoch = self._data_epoch   # 조회 '시작' 시점의 세대 (UI 스레드에서 캡처)

        def worker():
            from concurrent.futures import ThreadPoolExecutor
            # 토큰을 먼저 확보(갱신 1회) → 캘린더·할일을 동시에 조회
            try:
                self.gauth.valid_token()
            except Exception:
                pass

            def do_tasks():
                # 할일은 캘린더 조회(최대 75일치)를 기다리지 않고 준비되는 즉시 반영
                try:
                    self.sig_tasks_done.emit(google_client.fetch_tasks(self.gauth), "", epoch)
                except google_client.PartialResult as p:
                    # 일부 목록만 실패 — 받은 만큼 쓰고, 못 읽은 목록은 예전 것을 남긴다(v1.64.2)
                    self.sig_tasks_done.emit(("partial", p.data, p.failed), p.message, epoch)
                except Exception as e:
                    self.sig_tasks_done.emit(None, str(e), epoch)

            def do_events():
                try:
                    self.sig_events_done.emit(
                        google_client.fetch_calendar_events(self.gauth, back_days, 14), "")
                except google_client.PartialResult as p:
                    # 일부 캘린더만 실패 — 받아온 만큼은 쓰되 안내는 한다
                    self.sig_events_done.emit(p.data, p.message)
                except Exception as e:
                    self.sig_events_done.emit(None, str(e))

            with ThreadPoolExecutor(max_workers=2) as ex:
                ex.submit(do_tasks)
                ex.submit(do_events)
            # with 를 벗어나면 두 조회가 모두 끝난 상태
            self.sig_fetch_done.emit()

        threading.Thread(target=worker, daemon=True).start()

    # ------------------------------------------------------------ 오늘의 뉴스
    NEWS_MIN_GAP_SEC = 600          # 저절로 받을 때는 10분에 한 번까지(누르면 늘 새로)

    def _news_doc_id(self) -> str:
        return news.doc_id_from(getattr(self.settings, "news_doc", "") or "")

    def fetch_news_async(self, force: bool = False):
        """뉴스 문서를 뒤에서 받는다. 끝나면 sig_news → _on_news."""
        doc_id = self._news_doc_id()
        if not doc_id or not self.gauth.is_connected():
            return
        if getattr(self, "_news_busy", False):
            return
        import time
        now = time.monotonic()
        if not force and now - getattr(self, "_news_tried", -1e9) < self.NEWS_MIN_GAP_SEC:
            return
        self._news_tried = now
        self._news_busy = True
        dlg = getattr(self, "_news_dlg", None)
        if dlg is not None and dlg.isVisible():
            dlg.set_busy(True)

        def worker():
            try:
                n = news.fetch(self.gauth, doc_id)
                n["docId"] = doc_id
                news.save_cache(doc_id, n)
                self.sig_news.emit(n, "", False)
            except news.NeedScope as e:
                self.sig_news.emit(None, str(e), True)
            except news.NoAccess as e:
                self.sig_news.emit(None, self.NEWS_NOACCESS + str(e), False)
            except Exception as e:
                self.sig_news.emit(None, str(e) or "뉴스를 받지 못했습니다.", False)

        threading.Thread(target=worker, daemon=True).start()

    NEWS_NOACCESS = "\x00noaccess\x00"   # (일꾼 → 화면) 이 계정으로는 열 수 없는 문서
    NEWS_STATE = "news_state.json"       # 계정 폴더 — 열 수 없던 기본 문서(동기화 안 함)

    def _news_default(self) -> bool:
        """설정에서 문서를 따로 정하지 않고 기본(지점장) 문서를 쓰는가."""
        return self._news_doc_id() == news.doc_id_from(config.DEF_NEWS_DOC)

    def _news_hidden_doc(self) -> str:
        try:
            return str(json.loads(config.data_file(self.NEWS_STATE).read_text(encoding="utf-8"))
                       .get("hidden") or "")
        except Exception:
            return ""

    def _set_news_hidden(self, doc_id: str) -> None:
        try:
            config.atomic_write(config.data_file(self.NEWS_STATE), json.dumps({"hidden": doc_id}))
        except OSError:
            pass

    def _apply_news_button(self) -> None:
        """기본 문서를 이 계정이 열 수 없으면(직원 PC) [오늘의 뉴스] 를 숨긴다(v1.26).
        예전엔 직원 PC 에서 눌러도 '문서를 열 수 없습니다' 만 떴다."""
        if hasattr(self, "btn_news"):
            hide = self._news_default() and self._news_hidden_doc() == self._news_doc_id()
            self.btn_news.setVisible(not hide)

    def _on_news(self, n, err: str, need_scope: bool):
        self._news_busy = False
        noaccess = err.startswith(self.NEWS_NOACCESS)
        err = err.replace(self.NEWS_NOACCESS, "")
        if n:
            self._news = n
            if self._news_hidden_doc():
                self._set_news_hidden("")        # 이제 열린다 — 다시 보인다
        elif noaccess and self._news_default():
            self._set_news_hidden(self._news_doc_id())
        self._apply_news_button()
        dlg = getattr(self, "_news_dlg", None)
        if dlg is None or not dlg.isVisible():
            return
        dlg.set_busy(False)
        if n:
            dlg.show_news(n)
        else:
            dlg.set_error(err, need_scope)

    def show_news(self, over=None):
        """[오늘의 뉴스] — 받아 둔 것을 바로 띄우고, 새로 받아 바꿔 끼운다.

        over — 모달 창(주간 요약) 위에서 열 때 그 창. 모달 창이 떠 있는 동안에는 모달이 아닌
        창이 눌리지 않으므로(뉴스가 보이기만 하고 안 눌린다), 그때만 뉴스 창도 모달로 띄운다.
        """
        doc_id = self._news_doc_id()
        if not doc_id:
            QMessageBox.information(self, config.APP_NAME,
                                    "[설정] → '오늘의 뉴스' 에 구글 문서 주소를 넣어 주세요.")
            return
        cached = getattr(self, "_news", None)
        if not cached or cached.get("docId") != doc_id:
            cached = news.load_cache(doc_id)
            if cached:
                cached["docId"] = doc_id
            self._news = cached
        dlg = getattr(self, "_news_dlg", None)
        if dlg is None or dlg._doc_id != doc_id:
            if dlg is not None:
                dlg.deleteLater()
            dlg = news_dialog.NewsDialog(doc_id, self)
            dlg.refresh_requested.connect(lambda: self.fetch_news_async(force=True))
            dlg.relogin_requested.connect(self._relogin_for_news)
            self._news_dlg = dlg
        dlg.show_news(cached)
        want = Qt.ApplicationModal if over is not None else Qt.NonModal
        if dlg.windowModality() != want:
            dlg.hide()                       # 모달 여부는 숨긴 채로만 바꿀 수 있다
            dlg.setWindowModality(want)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        if not self.gauth.is_connected():
            dlg.set_error("먼저 [Google 로그인] 을 해 주세요.")
            return
        self.fetch_news_async(force=True)
        if getattr(self, "_news_busy", False):
            dlg.set_busy(True)

    def _relogin_for_news(self):
        """뉴스 문서 권한이 모자랄 때 — 기본 권한(문서 읽기 포함)으로 다시 로그인."""
        dlg = getattr(self, "_news_dlg", None)
        if dlg is not None:
            dlg.set_busy(True)
            dlg.lbl_state.setText("브라우저에서 로그인해 주세요…")
        extra = ([config.SCOPE_DRIVE_READ]
                 if getattr(self.settings, "drive_api_on", True) else [])
        self._news_tried = -1e9          # 로그인 뒤 새로고침이 끝나면 바로 받는다

        def worker():
            try:
                self.gauth.authorize(extra_scopes=extra)
                self.sig_google_login.emit(True, "")
            except Exception as e:
                self.sig_google_login.emit(False, str(e))

        threading.Thread(target=worker, daemon=True).start()

    def fetch_tasks_async(self):
        """'할일'만 다시 받아온다(캘린더 조회 없이).

        쓰기 직후 서버 기준으로 맞추는 용도 — 전체 재조회보다 훨씬 가볍다.
        """
        if not self.gauth.is_connected():
            return
        epoch = self._data_epoch

        def worker():
            try:
                self.sig_tasks_done.emit(google_client.fetch_tasks(self.gauth), "", epoch)
            except google_client.PartialResult as p:
                self.sig_tasks_done.emit(("partial", p.data, p.failed), p.message, epoch)
            except Exception as e:
                self.sig_tasks_done.emit(None, str(e), epoch)

        threading.Thread(target=worker, daemon=True).start()

    def _schedule_task_refetch(self):
        """쓰기 여러 건이 몰려도 재조회는 한 번만."""
        self._task_refetch_timer.start(TASK_REFETCH_DELAY_MS)

    def _on_fetch_done(self):
        # 캘린더 조회가 실패해도 새로고침 버튼이 잠긴 채 남지 않도록 여기서도 푼다
        self.btn_fetch.setEnabled(True)
        self.fetch_news_async()             # 오늘의 뉴스도 미리 받아 둔다(누르면 바로 뜨게)
        if getattr(self, "_desk", None) is not None:
            self._desk.reload()             # 바탕화면 캘린더도 같이(로그인 · 새로고침 뒤)
        # 시작 브리핑이 대기 중이면 데이터가 채워진 지금 표시
        self._do_startup_brief()

    def _on_events_done(self, events, err: str):
        self.btn_fetch.setEnabled(True)
        if events is None:
            self._report_fetch_error(err)
            return
        self.cal_events = events
        self._fetch_ok_at = datetime.now()
        self.refresh_calendar()
        self._run_followups()
        if err:
            # 일부 캘린더만 실패한 경우 — 빠진 일정이 있다는 걸 알려야 한다.
            # (예전엔 조용히 삼켜서 '오늘 일정 없음' 으로 보였고 알람도 안 울렸다)
            self._report_fetch_error(err)

    def _report_fetch_error(self, err: str):
        """조회 실패를 사용자에게 보인다.

        예전엔 err 을 받아만 두고 한 번도 쓰지 않아, 토큰이 죽어도 화면은 어제
        데이터를 그대로 보여주고 상태는 초록색 '연결됨' 이었다. 그 사이 일정 알람이
        전부 멈춰도 알 길이 없었다.
        """
        if not err:
            return
        msg = err.splitlines()[0][:80]
        if not self.gauth.is_connected():
            msg = "연결이 끊겼습니다 — [설정] → Google 로그인"
        self.lbl_status.setText("구글: " + msg)
        self.lbl_status.setStyleSheet(f"color:{theme.c('status_bad')};")

    def _rename_old_followups(self):
        """예전 '[팔로업] …' 제목을 '[출고 1개월] 홍길동' 으로 바꾼다.

        할일과 구글 캘린더 양쪽을 고친다. 옛 제목이 하나도 없으면 아무 일도
        일어나지 않으므로, 한 번 정리된 뒤에는 그냥 지나간다.
        """
        kw = (self.settings.follow_keyword or "출고").strip() or "출고"
        mo = int(self.settings.follow_months or 1)

        n = followup.rename_old_todos(self.todos, kw, mo)
        if n:
            self._save_todos()
            self._touch_sync()
            self.refresh_todo()

        if not self.gauth.is_connected():
            return
        jobs = followup.old_title_events(self._own_events(), kw, mo)
        if not jobs:
            if n:
                self.sig_toast.emit(config.APP_NAME, f"팔로업 제목 {n}건을 정리했습니다.")
            return
        # 화면에 먼저 반영해 두면, 캘린더 응답을 기다리는 동안에도 새 제목이 보인다
        for ev, new in jobs:
            ev.summary = new
        self.refresh_calendar()
        items = [(ev.cal_id, ev.event_id, new, ev.start.date(), ev.has_time,
                  ev.start.time() if ev.has_time else None) for ev, new in jobs]

        def worker():
            done = 0
            for cal_id, event_id, title, day, has_time, tm in items:
                try:
                    google_client.update_event(
                        self.gauth, cal_id, event_id, title, day,
                        start_time=tm, all_day=not has_time)
                    done += 1
                except Exception:
                    pass          # 못 고친 건은 다음 새로고침 때 다시 시도된다
            if done:
                self.sig_toast.emit(config.APP_NAME,
                                    f"팔로업 제목 {done + n}건을 정리했습니다.")
        threading.Thread(target=worker, daemon=True).start()

    def _run_followups(self):
        """캘린더에서 팔로업 대상을 찾아 내 할일로 자동 등록."""
        if not self._pulled_once:
            # ⚠️ 다른 PC 기록을 받기 전이다 — 지금 만들면 PC 마다 같은 고객을 또 올린다
            #    ([출고 1개월] 이 2개·3개씩 쌓이던 원인). 받고 나면 _on_synced → 다시 조회 → 여기.
            return
        self._rename_old_followups()
        self._drop_duplicate_followups()
        # v1.34.1(지점장): "내 할일에 출고 1개월은 적지 말고, 기존처럼 캘린더에만" — 할일 목록은 건드리지 않고
        # 구글 캘린더에만 종일 일정으로 올린다. 안내 멘트는 대시보드 [출고 1개월 안내멘트] 단추가 복사한다.
        # 캘린더에 쓸 수 없으면(로그인 전) 아예 검사하지 않는다 — '처리함' 으로만 적히고 빠지지 않게.
        if not self.gauth.is_connected():
            return
        on_cal = followup.calendar_names(self._own_events())
        tracker = self.followup_tracker
        before = set(tracker.done)
        inflight = self.__dict__.setdefault("_follow_inflight", set())
        added = followup.check_followups(
            self.settings, self._own_events(), list(self.todos), tracker,
            skip_names=on_cal)
        # ⚠️ 올릴 것은 '처리함' 에서 도로 뺀다 — 캘린더에 실제로 올라간 뒤에야 굳힌다(v1.64.1).
        #    예전엔 먼저 '처리함' 으로 저장(모든 PC 에 합쳐짐)하고 올리다 실패하면 조용히 넘어가, 그 고객의
        #    [출고 1개월] 일정이 영영 생기지 않았다. 아직 올리는 중인 것은 다시 올리지 않는다(겹침 방지).
        jobs = []
        for it in added:
            uid = getattr(it, "src_uid", "")
            if uid:
                tracker.done.discard(uid)
            if uid and uid in inflight:
                continue
            jobs.append((uid, it.title, it.run_date))
            if uid:
                inflight.add(uid)
        if tracker.done != before:           # 오래된 건 · 이미 선 고객 등 '올리지 않고 처리함' 만 남는다
            tracker.save()
            self._touch_sync()
        if jobs:
            rmin = self._reminder_minutes()

            def worker():
                ok, bad, why = [], [], ""
                for uid, title, d in jobs:
                    try:
                        google_client.insert_event(self.gauth, "primary", title, d,
                                                   all_day=True, reminder_minutes=rmin)
                        ok.append(uid)
                    except Exception as e:
                        bad.append(uid)
                        why = why or (str(e).splitlines() or [""])[0][:100]
                self.sig_follow_done.emit(ok, bad, why)
            threading.Thread(target=worker, daemon=True).start()

    def _on_follow_done(self, ok: list, bad: list, why: str):
        """팔로업을 캘린더에 올린 결과 (UI 실) — 올라간 것만 '처리함' 으로 굳힌다."""
        inflight = self.__dict__.setdefault("_follow_inflight", set())
        for uid in list(ok) + list(bad):
            inflight.discard(uid)
        got = [u for u in ok if u]
        if got:
            self.followup_tracker.done.update(got)
            self.followup_tracker.save()
            self._touch_sync()
        if ok:
            self.sig_toast.emit("팔로업 자동 등록", f"{len(ok)}건을 구글 캘린더에 올렸습니다.")
        if bad:
            # 조용히 넘기지 않는다 — '처리함' 으로 적지 않았으니 다음 새로고침 때 다시 올린다
            self.sig_toast.emit("팔로업 자동 등록",
                                f"{len(bad)}건을 구글 캘린더에 올리지 못했습니다 — 다음 새로고침 때 다시 올립니다."
                                + (f"\n{why}" if why else ""))

    def copy_follow_ment(self):
        """[출고 1개월 안내멘트] — 설정의 안내멘트를 클립보드로."""
        txt = followup.copy_ment(self.settings)
        if not txt:
            self.sig_toast.emit(config.APP_NAME, "안내멘트가 비어 있습니다 — [설정] → [알림·일정] 에서 적어 주세요.")
            return
        QApplication.clipboard().setText(txt)
        self.sig_toast.emit(config.APP_NAME, "출고 안내멘트를 복사했습니다 — 카톡 창에서 Ctrl+V")

    def _drop_duplicate_followups(self):
        """겹쳐 올라간 [출고 1개월] 일정·할일을 하나만 남기고 지운다(같은 제목 · 같은 날)."""
        dup_todos = followup.duplicate_todos(self.todos)
        if dup_todos:
            gone = {id(t) for t in dup_todos}
            self.todos = [t for t in self.todos if id(t) not in gone]
            self._save_todos()
            self.refresh_todo()
        if not self.gauth.is_connected():
            return
        # 지우지 못한 것(남의 읽기 전용 캘린더 등)은 이번 실행 동안 다시 하지 않는다 — 조회 때마다
        # 헛되이 지우기를 부르고 화면에서만 빼 두지 않게(v1.27)
        fail = self.__dict__.setdefault("_dup_del_fail", set())
        extra = [ev for ev in followup.duplicate_events(self._own_events()) if ev.event_id not in fail]
        if not extra:
            return
        gone = {id(ev) for ev in extra}
        self.cal_events = [ev for ev in self.cal_events if id(ev) not in gone]
        self.refresh_calendar()          # 화면에서 먼저 뺀다
        jobs = [(ev.cal_id, ev.event_id) for ev in extra]

        def worker():
            done = 0
            for cal_id, event_id in jobs:
                try:
                    google_client.delete_event(self.gauth, cal_id, event_id)
                    done += 1
                except Exception:
                    fail.add(event_id)   # 다음 조회 때는 그대로 보여 준다(지울 수 없는 캘린더)
            if done:
                self.sig_toast.emit(config.APP_NAME,
                                    f"겹쳐 올라간 팔로업 일정 {done}건을 정리했습니다.")
        threading.Thread(target=worker, daemon=True).start()

    def _reminder_minutes(self):
        """설정된 구글 캘린더 알림(분). 꺼져 있으면 None."""
        if not self.settings.cal_reminder_on:
            return None
        return max(0, int(self.settings.cal_reminder_min))

    # ------------------------------------------------------- 낙관적 UI 공통
    def _is_pending_id(self, task_id: str) -> bool:
        return bool(task_id) and str(task_id).startswith(PENDING_ID_PREFIX)

    def visible_gtasks(self) -> list:
        """서버 목록 위에 아직 확정 안 된 변경(추가/수정/삭제)을 덧씌운 화면용 목록."""
        if not self._pending_ops:
            return self.gtasks
        removed = {op.key for op in self._pending_ops if op.kind == "remove"}
        updated = {op.key: op.task for op in self._pending_ops if op.kind == "update"}
        out = [updated.get(tk.id, tk) for tk in self.gtasks if tk.id not in removed]
        out.extend(op.task for op in self._pending_ops if op.kind == "add")
        return out

    def _pending_alarm_for(self, task_id: str):
        """등록 중인 항목이 대화상자에서 지정한 알람 설정을 찾는다."""
        for op in self._pending_ops:
            if op.kind == "add" and op.key == task_id:
                return op.alarm
        return None

    def _start_pending(self, op: _PendingOp) -> None:
        """낙관적 변경을 넣고 즉시 화면에 반영."""
        op.deadline = datetime.now() + timedelta(seconds=PENDING_GRACE_SEC)
        self._pending_ops.append(op)
        self.refresh_todo()

    def _drop_pending(self, op: _PendingOp) -> None:
        try:
            self._pending_ops.remove(op)
        except ValueError:
            pass

    def _on_write_done(self, op, real, err: str):
        """구글 쓰기 결과 (UI 스레드)."""
        if err:
            # 롤백 — 낙관적으로 그렸던 행/숨김을 되돌린다
            self._drop_pending(op)
            self.refresh_todo()
            self._report_write_error((op.err_prefix + " " + err).strip())
            return
        self._data_epoch += 1
        op.epoch = self._data_epoch
        op.deadline = datetime.now() + timedelta(seconds=PENDING_GRACE_SEC)
        # 추가는 실제 id 를 받았으니 임시 행을 곧바로 진짜 항목으로 바꾼다
        if op.kind == "add" and real is not None and getattr(real, "id", ""):
            self._adopt_pending_alarm(op, real.id)
            self._drop_pending(op)
            if not any(t.id == real.id for t in self.gtasks):
                self.gtasks.append(real)
            self.refresh_todo()
        self._schedule_task_refetch()

    def _adopt_pending_alarm(self, op, real_id: str) -> None:
        """추가 직후 대화상자에서 지정한 알람을 실제 구글 id 에 옮겨 붙인다."""
        src = op.alarm
        if src is None or not (src.alarm or src.ment.strip()):
            return
        a = self.task_alarms.ensure(real_id)
        a.alarm = src.alarm
        a.run_time = src.run_time
        a.ment = src.ment
        self.task_alarms.save()

    def _report_write_error(self, msg: str) -> None:
        self._write_errors.append(msg)
        self._err_timer.start(400)          # 여러 건을 한 창에 모아 표시

    def _flush_write_errors(self) -> None:
        if not self._write_errors:
            return
        msgs, self._write_errors = self._write_errors, []
        QMessageBox.warning(self, config.APP_NAME, "\n".join(msgs))

    def _on_tasks_done(self, tasks, err: str, fetch_epoch: int | None = None):
        if tasks is None:
            self._report_fetch_error(err)
            return
        if isinstance(tasks, tuple) and tasks and tasks[0] == "partial":
            # 일부 할일 목록을 못 읽었다(v1.64.2) — 그 목록은 예전 것을 그대로 두고 알린다.
            # 예전엔 그 목록의 할일이 조용히 사라져 '할일 없음' 으로 보였다.
            _k, got, failed = tasks
            bad = set(failed or [])
            tasks = list(got) + [t for t in self.gtasks if t.list_id in bad]
            self._report_fetch_error(err)
        if fetch_epoch is not None and fetch_epoch < self._data_epoch:
            # 이 조회는 최근 쓰기보다 먼저 출발했다 — 방금 추가한 할일이 없는
            # 낡은 목록이므로 버린다. (예전엔 그대로 덮어써서 새 할일이 사라졌고,
            # 사용자가 다시 추가해 구글에 중복이 생겼다)
            return
        self.gtasks = tasks
        self._prune_pending_ops(tasks, fetch_epoch or 0)
        self.refresh_todo()

    def _prune_pending_ops(self, server: list, fetch_epoch: int) -> None:
        """서버 목록과 대조해 이미 반영된 낙관적 변경을 걷어낸다 (UI 스레드).

        경합 방지: 이 조회가 쓰기보다 **먼저 출발했다면**(fetch_epoch < op.epoch)
        새 항목이 없는 게 당연하므로 유지한다. 구글 반영이 늦는 경우까지 감안해
        deadline(유예) 안에서도 유지한다.
        """
        now = datetime.now()
        by_id = {tk.id: tk for tk in server}
        alive: list[_PendingOp] = []
        for op in self._pending_ops:
            fresh = (op.epoch == 0) or (fetch_epoch < op.epoch) or (now < op.deadline)
            if op.kind == "add":
                # 실제 id 를 받은 뒤에는 _on_write_done 에서 이미 정리된다.
                # 여기 남아 있다면 아직 전송 중이거나 응답을 못 받은 경우.
                if fresh:
                    alive.append(op)
            elif op.kind == "remove":
                if op.key not in by_id:
                    continue                # 서버에서도 사라짐 → 반영 완료
                if fresh:
                    alive.append(op)        # 아직 남아 있으면 계속 숨김
            elif op.kind == "update":
                cur = by_id.get(op.key)
                if cur is None:
                    continue                # 항목 자체가 없어짐
                same = (cur.title == op.task.title and cur.notes == op.task.notes
                        and cur.has_due == op.task.has_due and cur.due == op.task.due)
                if same:
                    continue                # 서버가 이미 새 값
                if fresh:
                    alive.append(op)
        self._pending_ops = alive

    # ------------------------------------------------------------ 캘린더 뷰
    def refresh_calendar(self):
        self.tbl_week.setRowCount(0)
        self.week_dates = []
        today = date.today()
        bounds = self._range_bounds()
        start, end = bounds if bounds else (today, today + timedelta(days=14))
        for ev in self.cal_events:
            # 여러 날 일정은 걸친 날이 하나라도 범위 안이면 보인다(v1.64.3 — 지난주에 시작한 휴가도 이번 주에)
            if not google_client.ev_overlaps(ev, start, end):
                continue
            d = max(ev.start.date(), start)
            r = self.tbl_week.rowCount()
            self.tbl_week.insertRow(r)
            day = f"{ev.start:%m-%d}({config.kdow(ev.start)})"
            last = google_client.ev_days(ev)[1]
            if last != ev.start.date():
                day += f" ~ {last:%m-%d}({config.kdow(last)})"
            vals = [day, ev.time_text(), "일정", ev.summary]
            for c, val in enumerate(vals):
                self.tbl_week.setItem(r, c, QTableWidgetItem(val))
            self.week_dates.append(d)
            self._colorize_row(self.tbl_week, r, d)
        label = {"week": "이번주", "next": "다음주", "all": "전체"}.get(self._range, "이번주")
        self.lbl_week.setText(f"{label} 일정  {self.tbl_week.rowCount()}건")
        self.refresh_dashboard()

    def _colorize_row(self, table: QTableWidget, row: int, d: date | None):
        if d is None:
            return
        today = date.today()
        color = None
        bold = False
        if d == today:
            color = QColor(theme.c("today"))
            bold = True
        elif d == today + timedelta(days=1):
            color = QColor(theme.c("tomorrow"))
            bold = True
        if color is None:
            return
        fg = QColor(theme.c("row_text"))
        for c in range(table.columnCount()):
            it = table.item(row, c)
            if it is None:
                continue
            it.setBackground(color)
            it.setForeground(fg)
            if bold:
                f = it.font()
                f.setBold(True)
                it.setFont(f)

    # ------------------------------------------------------------ 할일 뷰
    def _toggle_todo_old(self):
        self._todo_old_open = not self._todo_old_open
        self.refresh_todo()
        if self._todo_old_open:
            self.tbl_todo.scrollToBottom()

    def refresh_todo(self):
        # 다시 그리는 동안 체크박스 신호가 '완료' 로 오해되지 않게 막는다
        self.tbl_todo.blockSignals(True)
        try:
            self._refresh_todo_rows()
        finally:
            self.tbl_todo.blockSignals(False)
        acts = getattr(self, "todo_acts", None)
        if acts is not None:
            acts.hover_at(self.tbl_todo.viewport().mapFromGlobal(QCursor.pos()))
        self.refresh_dashboard()

    def _refresh_todo_rows(self):
        self.tbl_todo.setRowCount(0)
        self.todo_dates = []
        today = date.today()

        # (grp, sortdate, is_google, obj)
        bounds = self._range_bounds()

        def in_range(has_due, d):
            if bounds is None:
                return True
            return bool(has_due) and d is not None and bounds[0] <= d < bounds[1]

        def old(d):
            """기한이 지나 목록에서 빠지는 것 — '지난 할일 N건 더 보기' 로 본다(v1.82)."""
            return d is not None and d < (today if bounds is not None else today - timedelta(days=7))

        n_old = 0
        rows = []
        for it in self.todos:
            if it.done:  # 완료된 항목은 목록에서 숨김(제거된 것처럼)
                continue
            day = it.run_date
            if it.repeats and old(day):      # 반복 할일은 지나가지 않는다 — 다음 차례 날로 보인다(v1.82)
                day = _next_weekday(today - timedelta(days=1), it.weekdays) or today
            if old(day):
                n_old += 1
                if self._todo_old_open:
                    rows.append((3, day, False, it))
                continue
            if not in_range(True, day):
                continue
            grp, sd = self._group(True, day, today)
            rows.append((grp, sd, False, it))
        for tk in self.visible_gtasks():
            if tk.has_due and old(tk.due):
                n_old += 1
                if self._todo_old_open:
                    rows.append((3, tk.due, True, tk))
                continue
            if not in_range(tk.has_due, tk.due):
                continue
            grp, sd = self._group(tk.has_due, tk.due, today)
            rows.append((grp, sd, True, tk))

        def sort_key(row):
            grp, sd, is_g, obj = row
            base = sd or date.min
            if grp in (1, 3):  # 지난 일정: 최근 과거 우선(내림차순)
                ordv = date.max.toordinal() - base.toordinal()
            else:
                ordv = base.toordinal()
            return (grp, ordv)

        rows.sort(key=sort_key)
        if hasattr(self, "btn_todo_old"):
            self.btn_todo_old.setText("지난 할일 접기" if self._todo_old_open else f"지난 할일 {n_old}건 더 보기")
            self.btn_todo_old.setVisible(n_old > 0)

        for grp, sd, is_google, obj in rows:
            r = self.tbl_todo.rowCount()
            self.tbl_todo.insertRow(r)
            if not is_google:
                it: TodoItem = obj
                title = ("[완료] " if it.done else "") + it.title
                ment = it.ment.replace("\n", " ")[:60]
                vals = [it.days_text(),
                        it.run_time.strftime("%H:%M") if it.has_time else "-",
                        title, "🔔" if it.alarm else "", ment]
                self.todo_dates.append(sd)
                key = ("local", id(it))
            else:
                tk: google_client.GoogleTask = obj
                # 등록 중인 행은 아직 저장된 알람이 없으니 대화상자 값으로 보여준다
                a = self.task_alarms.find(tk.id) or self._pending_alarm_for(tk.id)
                day = f"{tk.due:%m-%d}({config.kdow(tk.due)})" if (tk.has_due and tk.due) else "기한없음"
                tm = a.run_time.strftime("%H:%M") if (a and a.alarm) else "-"
                on = "🔔" if (a and a.alarm) else ""
                if a and a.ment.strip():
                    ment = a.ment.replace("\n", " ")[:60]
                else:
                    ment = (tk.notes or "").replace("\n", " ")[:60]
                pend = self._is_pending_id(tk.id)
                vals = [day, tm, ("[등록중] " if pend else "[구글] ") + tk.title, on, ment]
                self.todo_dates.append(tk.due if tk.has_due else None)
                key = ("google", tk.id)
            # 0열: 체크박스(선택) — 키를 여기에 저장
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            soon = key in self._todo_done_soon
            chk.setCheckState(Qt.Checked if soon else Qt.Unchecked)
            chk.setTextAlignment(Qt.AlignCenter)
            chk.setData(Qt.UserRole, key)
            chk.setToolTip("체크하면 완료")
            self.tbl_todo.setItem(r, 0, chk)
            # 1열부터 데이터
            for c, val in enumerate(vals):
                cell = QTableWidgetItem(val)
                if c == 3 and val:
                    cell.setTextAlignment(Qt.AlignCenter)
                    cell.setToolTip("알람이 켜져 있습니다")
                self.tbl_todo.setItem(r, c + 1, cell)
            self._colorize_row(self.tbl_todo, r, self.todo_dates[-1])
            if soon:
                self._strike_todo_row(r, True)
            # 전송 중인 행은 흐리게 → '아직 처리 중'임이 눈에 보이게
            if is_google and self._is_pending_id(obj.id):
                fg = QColor(theme.c("subtext"))
                for c in range(self.tbl_todo.columnCount()):
                    cell = self.tbl_todo.item(r, c)
                    if cell is not None:
                        cell.setForeground(fg)

    def _warn_if_filtered(self, due, has_due: bool) -> None:
        """추가한 항목이 현재 [표시] 필터 밖이면 목록에 안 보이므로 알려준다."""
        b = self._range_bounds()
        if b is None:
            return
        if not has_due or due is None or not (b[0] <= due < b[1]):
            self.sig_toast.emit(config.APP_NAME,
                                "추가했습니다. 현재 [표시] 필터에서는 보이지 않습니다.")

    def _group(self, has_due: bool, due: date | None, today: date):
        if not has_due or due is None:
            return 2, None
        if due >= today:
            return 0, due
        return 1, due

    def _sel_todo_key(self):
        r = self.tbl_todo.currentRow()
        if r < 0:
            return None
        it = self.tbl_todo.item(r, 0)
        return it.data(Qt.UserRole) if it else None

    def _sel_local_todo(self) -> TodoItem | None:
        key = self._sel_todo_key()
        if not key or key[0] != "local":
            return None
        for it in self.todos:
            if id(it) == key[1]:
                return it
        return None

    def _sel_gtask(self) -> "google_client.GoogleTask | None":
        key = self._sel_todo_key()
        if not key or key[0] != "google":
            return None
        for tk in self.visible_gtasks():
            if tk.id == key[1]:
                return tk
        return None

    @staticmethod
    def _put_edited(items: list, it) -> None:
        """고친 항목이 목록에 있게 한다 — 창이 열린 사이 목록을 새로 읽었으면 같은 열쇠(uid)의 자리에(v1.82)."""
        if any(x is it for x in items):
            return
        for i, x in enumerate(items):
            if it.uid and x.uid == it.uid:
                items[i] = it
                return

    # ------------------------------------------------------------ 할일 조작
    def on_todo_add(self):
        # 구글 연결 시 구글 Tasks 에 등록, 아니면 로컬
        if self.gauth.is_connected():
            tmp = TaskAlarm()
            ok, title, notes, due, has_due = EditDialog.edit_google_task(
                "할일 추가 (구글 Tasks)", "", "", date.today(), True, tmp, self)
            if not ok or not title.strip():
                return
            title = title.strip()
            # 1) 네트워크보다 먼저 화면에 — 임시 id 를 가진 행을 즉시 표시
            tk = google_client.GoogleTask(
                id=PENDING_ID_PREFIX + uuid.uuid4().hex, list_id="", title=title,
                notes=notes, due=due if has_due else None, has_due=has_due)
            op = _PendingOp(kind="add", key=tk.id, task=tk, alarm=tmp,
                            err_prefix="구글 할일 추가 실패:")
            self._start_pending(op)
            self._warn_if_filtered(due if has_due else None, has_due)

            # 2) 실제 등록은 백그라운드에서
            def worker():
                try:
                    real = google_client.insert_task(
                        self.gauth, "", title, notes, due if has_due else None)
                    self.sig_write_done.emit(op, real, "")
                except Exception as e:
                    self.sig_write_done.emit(op, None, str(e))
            threading.Thread(target=worker, daemon=True).start()
            return
        it = TodoItem()
        if EditDialog.edit_todo(it, self):
            self.todos.append(it)
            save_list(self.todo_file, self.todos)
            self.refresh_todo()

    def on_todo_edit(self):
        gt = self._sel_gtask()
        if gt is not None:
            if self._is_pending_id(gt.id):
                self.sig_toast.emit(config.APP_NAME, "구글에 등록 중입니다. 잠시 후 수정하세요.")
                return
            a = self.task_alarms.ensure(gt.id)
            ok, title, notes, due, has_due = EditDialog.edit_google_task(
                "할일 수정 (구글 Tasks)", gt.title, gt.notes, gt.due, gt.has_due, a, self)
            if not ok or not title.strip():
                return
            now_a = self.task_alarms.ensure(gt.id)
            if now_a is not a:           # 창이 열린 사이 알람 파일을 새로 읽었다 — 고친 값을 새 것에(v1.82)
                now_a.alarm, now_a.run_time, now_a.ment = a.alarm, a.run_time, a.ment
            self.task_alarms.save()      # 알람은 로컬이라 즉시 저장(기존 동작 유지)
            # 화면부터 새 값으로 바꾸고, 구글 전송은 뒤에서
            new = replace(gt, title=title.strip(), notes=notes,
                          due=due if has_due else None, has_due=has_due)
            op = _PendingOp(kind="update", key=gt.id, task=new, err_prefix="수정 실패:")
            self._start_pending(op)

            def worker():
                try:
                    google_client.update_task(self.gauth, gt.list_id, gt.id,
                                              title, notes, due, has_due)
                    self.sig_write_done.emit(op, None, "")
                except Exception as e:
                    self.sig_write_done.emit(op, None, str(e))
            threading.Thread(target=worker, daemon=True).start()
            return
        it = self._sel_local_todo()
        if it is None:
            return
        if EditDialog.edit_todo(it, self):
            self._put_edited(self.todos, it)
            save_list(self.todo_file, self.todos)
            self.refresh_todo()

    def on_todo_del(self):
        gt = self._sel_gtask()
        if gt is not None:
            if self._is_pending_id(gt.id):
                self.sig_toast.emit(config.APP_NAME, "구글에 등록 중입니다. 잠시 후 삭제하세요.")
                return
            if QMessageBox.question(self, config.APP_NAME, "이 구글 할일을 삭제할까요?") != QMessageBox.Yes:
                return
            # 화면에서 먼저 지우고, 삭제 요청은 뒤에서
            op = _PendingOp(kind="remove", key=gt.id, err_prefix="삭제 실패:")
            self._start_pending(op)

            def worker():
                try:
                    google_client.delete_task(self.gauth, gt.list_id, gt.id)
                    self.sig_write_done.emit(op, None, "")
                except Exception as e:
                    self.sig_write_done.emit(op, None, str(e))
            threading.Thread(target=worker, daemon=True).start()
            return
        it = self._sel_local_todo()
        if it is None:
            return
        if QMessageBox.question(self, config.APP_NAME, "이 할일을 삭제할까요?") != QMessageBox.Yes:
            return
        self.todos[:] = [t for t in self.todos if t is not it and not (it.uid and t.uid == it.uid)]
        save_list(self.todo_file, self.todos)
        self.refresh_todo()

    # ---- 체크박스 = 완료 (v1.35) ----
    # 체크하면 그 줄에 줄을 긋고 TODO_DONE_MS 뒤에 완료한다. 그 사이 다시 누르면 취소.
    # 여러 줄을 연달아 체크하면 마지막 체크부터 다시 기다렸다가 한 번에 처리한다.
    def _strike_todo_row(self, r: int, on: bool) -> None:
        for c in range(1, self.tbl_todo.columnCount()):
            cell = self.tbl_todo.item(r, c)
            if cell is None:
                continue
            f = cell.font()
            f.setStrikeOut(on)
            cell.setFont(f)
            if on:
                cell.setForeground(QColor(theme.c("subtext")))

    def _on_todo_item_changed(self, item) -> None:
        if item is None or item.column() != 0:
            return
        key = item.data(Qt.UserRole)
        if not key:
            return
        r = item.row()
        self.tbl_todo.blockSignals(True)
        try:
            if item.checkState() == Qt.Checked:
                if self._is_pending_id(key[1]) if key[0] == "google" else False:
                    item.setCheckState(Qt.Unchecked)
                    self.sig_toast.emit(config.APP_NAME, "구글에 등록 중입니다. 잠시 후 완료하세요.")
                    return
                cell = self.tbl_todo.item(r, 3)
                self._todo_done_soon[key] = cell.text() if cell else ""
                self._strike_todo_row(r, True)
                self._todo_done_timer.start()
            else:
                self._todo_done_soon.pop(key, None)
                self._strike_todo_row(r, False)
                self._colorize_row(self.tbl_todo, r, self.todo_dates[r]
                                   if 0 <= r < len(self.todo_dates) else None)
                if not self._todo_done_soon:
                    self._todo_done_timer.stop()
        finally:
            self.tbl_todo.blockSignals(False)

    def _flush_todo_done(self) -> None:
        keys = list(self._todo_done_soon)
        self._todo_done_soon.clear()
        if keys:
            self._complete_todo_keys(keys)

    def _on_todo_dblclick(self, index):
        # 체크박스 열 더블클릭은 편집 대신 무시(체크 토글은 단일 클릭)
        if index.column() == 0:
            return
        self.on_todo_edit()

    def _todo_context_menu(self, pos):
        # 우클릭한 행을 선택한 뒤, 버튼과 동일한 메뉴를 띄운다
        idx = self.tbl_todo.indexAt(pos)
        if idx.isValid():
            self.tbl_todo.selectRow(idx.row())
        menu = QMenu(self)
        for text, slot in [
            ("추가", self.on_todo_add),
            ("수정", self.on_todo_edit),
            ("삭제", self.on_todo_del),
            ("완료", self.on_todo_done),
            ("메모 복사", self.on_todo_copy),
        ]:
            act = menu.addAction(text)
            act.triggered.connect(slot)
        menu.exec(self.tbl_todo.viewport().mapToGlobal(pos))

    def on_todo_done(self):
        """고른 줄(우클릭 메뉴 [완료])을 완료 처리하고 목록에서 뺀다."""
        k = self._sel_todo_key()
        if not k:
            QMessageBox.information(self, config.APP_NAME, "완료할 할일을 고르세요.")
            return
        self._complete_todo_keys([k])

    def _complete_todo_keys(self, keys: list) -> None:
        """할일 여러 건 완료 — 로컬은 목록에서 빼고(반복은 다음 차례로), 구글은 완료 표시."""
        local_ids = {k[1] for k in keys if k[0] == "local"}
        google_items = [k[1] for k in keys if k[0] == "google"]

        # 1) 로컬 할일: 완료 = 목록에서 제거.
        #    단 반복 할일은 지우지 않고 **다음 차례로 넘긴다**
        #    (예전엔 반복 여부를 안 봐서 완료 한 번에 반복 설정이 영구 삭제됐다)
        if local_ids:
            keep = []
            for t in self.todos:
                if id(t) not in local_ids:
                    keep.append(t)
                elif t.repeats:
                    t.run_date = _next_weekday(t.run_date or date.today(), t.weekdays)
                    keep.append(t)
            self.todos = keep
            save_list(self.todo_file, self.todos)
            self._touch_sync()

        # 2) 구글 Tasks: 화면에서 먼저 지우고, 완료 처리는 백그라운드에서
        jobs = []
        skipped = 0
        view = self.visible_gtasks()
        for tid in google_items:
            if self._is_pending_id(tid):
                skipped += 1
                continue
            gt = next((t for t in view if t.id == tid), None)
            if gt is None:
                continue
            op = _PendingOp(kind="remove", key=gt.id,
                            err_prefix=f"완료 처리 실패({gt.title}):")
            op.deadline = datetime.now() + timedelta(seconds=PENDING_GRACE_SEC)
            self._pending_ops.append(op)
            jobs.append((op, gt.list_id, gt.id))

        self.refresh_todo()          # 로컬·구글 모두 한 번에 즉시 반영
        if skipped:
            self.sig_toast.emit(config.APP_NAME,
                                f"{skipped}건은 아직 등록 중이라 건너뛰었습니다.")

        if jobs:
            def worker():
                # 한 스레드에서 순차 처리 (요청 폭주·토큰 갱신 중복 방지)
                for op, list_id, task_id in jobs:
                    try:
                        google_client.complete_task(self.gauth, list_id, task_id)
                        self.sig_write_done.emit(op, None, "")
                    except Exception as e:
                        self.sig_write_done.emit(op, None, str(e))
            threading.Thread(target=worker, daemon=True).start()

    def on_todo_copy(self):
        it = self._sel_local_todo()
        ment = ""
        if it is not None:
            ment = it.ment
        else:
            gt = self._sel_gtask()
            if gt is not None:
                a = self.task_alarms.find(gt.id)
                ment = (a.ment if (a and a.ment.strip()) else gt.notes) or ""
        if ment.strip():
            QApplication.clipboard().setText(ment)
            self.sig_toast.emit(config.APP_NAME, "메모를 클립보드에 복사했습니다.")

    # ------------------------------------------------------------ PC 알람
    @staticmethod
    def next_fire_text(at, now) -> str:
        """'오늘 12:00' · '내일 09:00' · '11-24(월) 09:00'."""
        if at is None:
            return ""
        d = at.date()
        if d == now.date():
            day = "오늘"
        elif d == now.date() + timedelta(days=1):
            day = "내일"
        else:
            day = f"{d:%m-%d}({config.kdow(d)})"
        return f"{day} {at:%H:%M}"

    def refresh_alarm(self):
        self.tbl_alarm.setRowCount(0)
        now = datetime.now()
        # 가까운 순 — 켜진 것(다음 울림 순) 먼저, 꺼진 것·요일 없는 것은 아래
        order = sorted(self.alarms, key=lambda al: (al.next_fire(now) is None,
                                                    al.next_fire(now) or datetime.max))
        for al in order:
            r = self.tbl_alarm.rowCount()
            self.tbl_alarm.insertRow(r)
            nxt = al.next_fire(now)
            vals = ["", self.next_fire_text(nxt, now) or ("꺼짐" if not al.enabled else "요일 없음"),
                    al.title, al.days_text(), al.run_time.strftime("%H:%M"),
                    al.ment.replace("\n", " ")[:80]]
            for c, val in enumerate(vals):
                item = QTableWidgetItem(val)
                if c == 0:
                    item.setData(Qt.UserRole, id(al))
                if c == 1 and nxt is None:
                    item.setForeground(QColor(theme.c("subtext")))
                self.tbl_alarm.setItem(r, c, item)
            sw = Switch(al.enabled)
            sw.setToolTip("켜면 정한 요일·시각에 알람이 울립니다")
            sw.toggled.connect(lambda on, a=al: self._toggle_alarm(a, on))
            self.tbl_alarm.setCellWidget(r, 0, switch_centered(sw))

    def _toggle_alarm(self, al, on: bool) -> None:
        al.enabled = bool(on)
        save_list(self.alarm_file, self.alarms)
        # ⚠️ 스위치 신호 안에서 표를 다시 그리면 그 스위치를 지우게 된다 — 한 박자 뒤에
        QTimer.singleShot(0, self.refresh_alarm)

    def _sel_alarm(self) -> PcAlarm | None:
        r = self.tbl_alarm.currentRow()
        if r < 0:
            return None
        it = self.tbl_alarm.item(r, 0)
        if not it:
            return None
        key = it.data(Qt.UserRole)
        for al in self.alarms:
            if id(al) == key:
                return al
        return None

    def on_alarm_add(self):
        al = PcAlarm()
        if EditDialog.edit_alarm(al, self):
            self.alarms.append(al)
            save_list(self.alarm_file, self.alarms)
            self.refresh_alarm()

    def on_alarm_edit(self):
        al = self._sel_alarm()
        if al is None:
            return
        if EditDialog.edit_alarm(al, self):
            self._put_edited(self.alarms, al)
            save_list(self.alarm_file, self.alarms)
            self.refresh_alarm()

    def on_alarm_del(self):
        al = self._sel_alarm()
        if al is None:
            return
        if QMessageBox.question(self, config.APP_NAME, "이 알람을 삭제할까요?") != QMessageBox.Yes:
            return
        self.alarms[:] = [a for a in self.alarms if a is not al and not (al.uid and a.uid == al.uid)]
        save_list(self.alarm_file, self.alarms)
        self.refresh_alarm()

    def on_alarm_test(self):
        al = self._sel_alarm()
        if al is None:
            QMessageBox.information(self, config.APP_NAME, "미리볼 알람을 선택하세요.")
            return
        self.fire_alarm(al.title, al.ment)

    # ------------------------------------------------------------ 알람 발생
    def fire_alarm(self, title: str, ment: str):
        # 자리는 알람 창이 열린 알람들을 보고 정한다(늘 화면 안).
        alarm_window.popup(title, ment)

    def _fire_once(self, key: tuple) -> bool:
        """이 분에 이 알람을 처음 울리나(v1.64.1). 같은 분에 두 번 울리지 않게 — 메모리에만 적는다.

        ⚠️ 예전엔 울릴 때마다 '마지막으로 울린 때' 를 할일·알람 파일에 저장했다. 그러면 파일이 바뀌어
           이 PC 가 '가장 최신' 이 되고(동기화는 파일째 나중 것이 이긴다), 다른 PC 에서 그 사이(최대 10분)
           더하거나 고친 알람·할일을 덮어 지웠다. 울림 기록은 같은 분 두 번 막기에만 쓰므로 파일에 둘 까닭이
           없다. 동기화로 목록을 다시 읽어도(객체가 바뀌어도) 이 기록은 남는다.
        """
        fired = self.__dict__.setdefault("_fired_alarm_keys", set())
        if key in fired:
            return False
        fired.add(key)
        if len(fired) > 300:
            cut = datetime.now() - timedelta(hours=2)
            self._fired_alarm_keys = {k for k in fired if k[-1] > cut}
        return True

    CATCHUP_HOURS = 12      # 이보다 오래 멈춰 있었으면(밤새 절전) 놓친 알람을 띄우지 않는다

    def _catch_up_alarms(self, prev, now_min) -> None:
        """시계가 멈췄던 사이(prev < 분 < now_min) 울렸어야 할 알람을 '놓친 알람' 으로 한 번에(v1.64.2).

        예전엔 '그 분에 정확히' 시계가 돌 때만 울려, PC 가 절전에 들었거나 화면이 잠깐 멈춰 그 1분을
        놓치면 그날 알람이 아예 안 울렸고 알려 주지도 않았다.
        """
        days = []
        d = prev.date()
        while d <= now_min.date():
            days.append(d)
            d += timedelta(days=1)

        def gap(at):
            return prev < at < now_min

        missed = []
        for todo in self.todos:
            if todo.done or not todo.alarm or not todo.has_time:
                continue
            for d in days:
                at = datetime.combine(d, todo.run_time).replace(second=0, microsecond=0)
                if gap(at) and todo.due_alarm(at) and self._fire_once(
                        ("todo", todo.title, str(todo.run_date), todo.run_time.strftime("%H:%M"), at)):
                    missed.append((at, "[할일] " + todo.title, todo.ment))
        for al in self.alarms:
            for d in days:
                at = datetime.combine(d, al.run_time).replace(second=0, microsecond=0)
                if gap(at) and al.due_now(at) and self._fire_once(
                        ("pc", al.title, al.run_time.strftime("%H:%M"), at)):
                    missed.append((at, "[알람] " + al.title, al.ment))
        for tk in self.gtasks:
            a = self.task_alarms.find(tk.id)
            if not a:
                continue
            for d in days:
                at = datetime.combine(d, a.run_time).replace(second=0, microsecond=0)
                if gap(at) and a.due_alarm(at, tk.due, tk.has_due) and self._fire_once(("task", tk.id, at)):
                    missed.append((at, "[할일] " + tk.title, a.ment))
        for ev in self.cal_events:
            if not ev.has_time:
                continue
            at = ev.start.replace(second=0, microsecond=0)
            key = (ev.uid or ev.summary, at)
            if gap(at) and key not in self._fired_cal_alarms:
                self._fired_cal_alarms.add(key)
                missed.append((at, "[구글] " + ev.summary, ""))
        if not missed:
            return
        missed.sort(key=lambda m: m[0])
        if len(missed) == 1:
            at, title, ment = missed[0]
            self.fire_alarm(f"⏰ 놓친 알람 {at:%H:%M} — {title}", ment)
            return
        lines = [f"{at:%m-%d %H:%M}  {title}" for at, title, _m in missed[:15]]
        if len(missed) > 15:
            lines.append(f"… 외 {len(missed) - 15}건")
        self.fire_alarm(f"⏰ 놓친 알람 {len(missed)}건", "PC 가 쉬는 동안 울리지 못했습니다.\n\n" + "\n".join(lines))

    def check_alarms(self):
        now = datetime.now()
        minute_key = now.replace(second=0, microsecond=0)
        # 0) 시계가 1분 넘게 멈췄었다(절전 · 화면 멈춤) — 그 사이 놓친 알람을 먼저(v1.64.2)
        prev = getattr(self, "_alarm_checked_at", None)
        self._alarm_checked_at = minute_key
        if prev is not None and timedelta(minutes=1) < minute_key - prev <= timedelta(hours=self.CATCHUP_HOURS):
            try:
                self._catch_up_alarms(prev, minute_key)
            except Exception as e:                       # 놓친 알람 계산이 탈나도 지금 알람은 울려야 한다
                crashlog.note(f"놓친 알람 계산 실패: {e}")
        # 1) 로컬 할일 — 울림 기록은 파일에 저장하지 않는다(_fire_once 참고)
        changed = False
        for todo in self.todos:
            if todo.due_alarm(now) and self._fire_once(
                    ("todo", todo.title, str(todo.run_date), todo.run_time.strftime("%H:%M"), minute_key)):
                todo.last_alarm = now
                self.fire_alarm("[할일] " + todo.title, todo.ment)
                changed = True
        if changed:
            self.refresh_todo()
        # 2) PC 알람
        changed = False
        for al in self.alarms:
            if al.due_now(now) and self._fire_once(
                    ("pc", al.title, al.run_time.strftime("%H:%M"), minute_key)):
                al.last_fire = now
                self.fire_alarm("[알람] " + al.title, al.ment)
                changed = True
        if changed:
            self.refresh_alarm()
        # 3) 구글 Tasks 알람
        for tk in self.gtasks:
            a = self.task_alarms.find(tk.id)
            if a and a.due_alarm(now, tk.due, tk.has_due) and self._fire_once(("task", tk.id, minute_key)):
                a.last_alarm = now
                self.fire_alarm("[할일] " + tk.title, a.ment)
        # 4) 구글 캘린더 시간 일정 (정시) — 분당 1회만.
        #    tick 이 1초라 예전엔 0초·1초에 두 번 울려 팝업을 두 번 닫아야 했다.
        for ev in self.cal_events:
            if (ev.has_time and ev.start.date() == now.date()
                    and ev.start.hour == now.hour and ev.start.minute == now.minute):
                key = (ev.uid or ev.summary, minute_key)
                if key in self._fired_cal_alarms:
                    continue
                self._fired_cal_alarms.add(key)
                self.fire_alarm("[구글] " + ev.summary, "")
        if len(self._fired_cal_alarms) > 200:      # 오래된 기록 정리
            self._fired_cal_alarms = {
                k for k in self._fired_cal_alarms
                if k[1] > now - timedelta(hours=2)}

    MORNING_HOUR = 7

    def _morning_fetch(self) -> None:
        """며칠 켜 둔 PC — 아침마다 구글 일정 · 할일을 한 번 새로 받는다(v1.82).
        예전엔 폰에서 넣은 일정을 모르고 그 알람도 울리지 않았다(자동갱신이 기본 꺼짐)."""
        now = datetime.now()
        if now.hour < self.MORNING_HOUR or not self.gauth.is_connected():
            return
        line = now.replace(hour=self.MORNING_HOUR, minute=0, second=0, microsecond=0)
        if self._fetch_ok_at is None or self._fetch_ok_at >= line:
            return                      # 아직 처음 받기 전(켤 때 받는다) · 오늘 아침 것을 이미 받았다
        if (now - self._morning_try).total_seconds() < 300:
            return                      # 방금 해 봤다 — 막 깨어난 PC 는 인터넷이 늦게 붙는다(5분마다 다시)
        self._morning_try = now
        self.fetch_all_async()

    def _on_tick(self):
        self.check_alarms()
        today = date.today()
        if getattr(self, "_today_shown", None) != today:     # 자정이 지나면 제목줄 날짜도
            first = getattr(self, "_today_shown", None) is None
            self._today_shown = today
            self._paint_today()
            self.refresh_dashboard()        # 오늘·이번 주·다음 주가 바뀐다
            self.refresh_alarm()            # '내일 09:00' → '오늘 09:00'(다음 울림)
            if not first:
                # 켜 둔 채 날이 바뀌었다 — 표들도 오늘 기준으로(v1.82). 예전엔 1월 1일 아침에도 '이번달' 이
                # 12월 숫자였고, 할일 · 이번주 일정 · 재계약 D-day 가 어제 기준이었다.
                self.refresh_todo()
                self.refresh_calendar()
                if self.sheet_rows:
                    self.refresh_customers()        # 이번달 출고 · 수수료 · 재계약 목록까지
        self._paint_page_title()            # 인사말은 시간대 따라(바뀔 때만 다시 쓴다)
        if self.last_backup != today and self._tick_backup_ok():
            self._backup(manual=False)
        if self.chk_autofetch.isChecked() and self.gauth.is_connected():
            if (datetime.now() - self.last_fetch).total_seconds() >= 1800:
                self.fetch_all_async()
        self._morning_fetch()
        # 로컬 데이터 변경 감지 시 Drive 동기화 예약
        self._maybe_autosync()

    # ------------------------------------------------------------ 브리핑
    def _ment_due_customers(self, today):
        """안내멘트를 아직 안 보낸 고객 — 출고일 ~ 출고일+2일 구간만.

        반환: [(행, 출고일, 출고 후 며칠째)]
        """
        out = []
        for cr in self.sheet_rows:
            d = sheets.parse_date(cr.get("deliver_date"))
            if d is None:
                continue
            dday = (today - d).days
            if not (0 <= dday <= 2):
                continue
            if self._ment_key(cr) in self._ment_copied:
                continue          # 이미 보냄
            out.append((cr, d, dday))
        out.sort(key=lambda x: x[1])
        return out

    def _docs_missing_customers(self):
        """아직 안 받은 심사서류가 남아 있는 고객.

        반환: [(행, 미제출 서류 이름들, 전체 개수)] — 많이 남은 순.

        진행 중인 계약(계약·발주 등)만 본다. 출고까지 끝났거나 취소된 건은
        이제 받을 서류가 없으므로 띄우면 소음이 된다.
        """
        out = []
        for cr in getattr(self, "sheet_rows", []) or []:
            uid = (getattr(cr, "uid", "") or "").strip()
            if not uid:
                continue                      # 서류를 한 번도 안 연 고객
            if not customer_docs.is_open_status(cr.get("status")):
                continue
            rec = customer_docs.record(self._docs, uid)
            left = customer_docs.missing(rec)
            if left:
                out.append((cr, left, len(rec.get("items") or [])))
        out.sort(key=lambda x: len(x[1]), reverse=True)
        return out

    def _expiring_customers(self, today):
        """만기가 다가온(또는 막 지난) 재계약 대상.

        반환: [(행, 만기일, D-day)] — 급한 순.
        """
        months = int(getattr(self.settings, "expiry_months", 0) or 0)
        if months <= 0:
            return []                      # 0 = 기능 끔
        ahead = months * 31
        out = []
        for cr in self.sheet_rows:
            if cr.get("status").strip() == "취소":
                continue                   # 취소된 계약은 만기도 재계약도 없다
            d = sheets.expiry_date(cr)
            if d is None:
                continue                   # 계약조건에 개월 수가 없으면 계산 불가
            if renewals.closed(getattr(self, "_renewals", None) or {}, cr, d):
                continue                   # 재계약 화면에서 '재계약' · '안 함' 으로 정리했다(v1.64.1 — 폰 알림과 같게)
            left = (d - today).days
            # 이미 지난 건도 한 달간은 남겨 둔다 — 놓친 건이 조용히 사라지면 안 된다
            if not (-30 <= left <= ahead):
                continue
            out.append((cr, d, left))
        out.sort(key=lambda x: x[2])
        return out

    # ---------------------------------------------------------------- 브리핑
    # 브리핑은 '읽는 화면' 이 아니라 '훑는 화면' 이다. 그래서 내용을 먼저
    # 섹션 데이터로 만들고, 그걸 색·크기·이모지를 입힌 HTML 로 그린다.
    # (평문도 같은 데이터에서 뽑는다 — 두 벌을 따로 고치다 어긋나지 않게)
    _WEEKDAY_KO = ("월", "화", "수", "목", "금", "토", "일")

    def _briefing_sections(self) -> list:
        today = date.today()
        secs = []

        # ---- 오늘 일정 ----
        items = [{"lead": ev.time_text(), "text": ev.summary, "target": ("cal", today)}
                 for ev in self.cal_events if google_client.ev_overlaps(ev, today, today + timedelta(days=1))]
        cnt_cal = len(items)
        secs.append({"icon": "📅", "title": "오늘 일정", "color": "blue", "focus": True,
                     "items": items, "empty": "오늘 잡힌 일정이 없습니다"})

        # ---- 오늘 할일 ----
        items = []
        for it in self.todos:
            if not it.done and it.run_date == today:
                items.append({"lead": it.run_time.strftime("%H:%M"), "text": it.title,
                              "target": ("todo", ("local", id(it)))})
        for tk in self.visible_gtasks():
            if tk.has_due and tk.due == today:
                items.append({"lead": "", "text": tk.title,
                              "target": ("todo", ("google", tk.id))})
        cnt_todo = len(items)
        secs.append({"icon": "✅", "title": "오늘 할일", "color": "green", "focus": True,
                     "items": items, "empty": "오늘 할일이 없습니다"})

        # ---- 안내멘트 미발송 (출고일 ~ 출고일+2일) ----
        due = self._ment_due_customers(today)
        if due:
            items = []
            for cr, d, dday in due:
                tag = "오늘 출고" if dday == 0 else f"출고 {dday}일차"
                items.append({"lead": tag, "text": cr.get("customer"),
                              "sub": d.strftime("%m-%d"), "target": ("cust", cr)})
            secs.append({"icon": "💬", "title": "안내멘트 미발송", "color": "red",
                         "items": items,
                         "hint": "[고객관리] 탭에서 [복사] 를 눌러 안내멘트를 보내세요."})

        # ---- 만기 재계약 ----
        exp = self._expiring_customers(today)
        if exp:
            items = []
            for cr, d, left in exp[:12]:
                tag = (f"D-{left}" if left > 0 else
                       ("오늘 만기" if left == 0 else f"{-left}일 지남"))
                items.append({"lead": tag, "text": cr.get("customer"),
                              "sub": f"{d:%Y-%m-%d}", "target": ("cust", cr)})
            more = len(exp) - 12
            secs.append({"icon": "🔔", "title": "만기 재계약", "color": "violet",
                         "items": items, "count": len(exp),
                         "more": more if more > 0 else 0,
                         "hint": "[고객관리] 탭에서 [이력] 로 상담 내역을 확인하고 "
                                 "재계약을 준비하세요."})

        # ---- 서류 미비 (진행 중인 계약에 아직 안 받은 서류가 있음) ----
        short = self._docs_missing_customers()
        if short:
            items = []
            for cr, left, total in short[:12]:
                items.append({"lead": f"{total - len(left)}/{total}",
                              "text": cr.get("customer"),
                              "sub": " · ".join(left[:3])
                                     + (f" 외 {len(left) - 3}" if len(left) > 3 else ""),
                              "target": ("cust", cr)})
            more = len(short) - 12
            secs.append({"icon": "📄", "title": "서류 미비", "color": "orange",
                         "items": items, "count": len(short),
                         "more": more if more > 0 else 0,
                         "hint": "[고객관리] 탭에서 [서류] 를 눌러 미제출 목록을 "
                                 "복사해 고객에게 보내세요."})

        # ---- 고객정보 폴더를 못 찾았다 ----
        # 이 폴더가 없으면 [고객정보] 탭이 통째로 빈 화면이 된다. 그 탭을 열어야
        # 비로소 알게 되는 것이 문제라, 켤 때 한 번 눈에 띄게 알린다.
        #
        # ⚠️ PC 에 폴더가 없어도 인터넷으로 읽히면 화면은 똑같이 나온다. 그때까지
        #    빨간 줄을 띄우면 멀쩡한 것을 고장 났다고 말하는 셈이라, **정말 읽을
        #    곳이 없을 때만** 띄운다(pick_source 가 그 판단을 이미 한다).
        missing, not_installed = self._files_source_missing()
        if missing:
            hint = ("폴더 이름을 바꿔 두면 PC 를 바꿔도 따로 지정할 필요가 "
                    "없습니다. 다른 곳에 두셨다면 [설정] → 서류 폴더에서 "
                    "직접 고르셔도 됩니다.")
            if not_installed:
                hint = drive_path.INSTALL_HINT + " " + hint
            secs.append({
                "icon": "📁", "title": "고객정보 폴더를 찾지 못했습니다", "color": "red",
                "items": [{"lead": "확인", "text": drive_path.FIX_HINT}],
                "count": 1, "hint": hint})

        # ---- 이번주 요약 (오늘~+7일) ----
        week_end = today + timedelta(days=7)
        wk_cal = sorted([e for e in self.cal_events
                         if google_client.ev_overlaps(e, today, week_end)], key=lambda e: e.start)
        wk_todo = []
        for it in self.todos:
            if not it.done and it.run_date and today <= it.run_date < week_end:
                wk_todo.append((it.run_date, it.run_time.strftime("%H:%M"), it.title,
                                ("local", id(it))))
        for tk in self.visible_gtasks():
            if tk.has_due and tk.due and today <= tk.due < week_end:
                wk_todo.append((tk.due, "", tk.title, ("google", tk.id)))
        wk_todo.sort(key=lambda x: (x[0], x[1]))

        items = []
        for e in wk_cal[:12]:
            items.append({"lead": self._d_label(max(e.start.date(), today)),
                          "text": e.summary, "sub": self._span_text(e) or e.time_text(), "kind": "일정",
                          "target": ("cal", max(e.start.date(), today))})
        for d, tm, title, key in wk_todo[:12]:
            items.append({"lead": self._d_label(d), "text": title,
                          "sub": tm, "kind": "할일", "target": ("todo", key)})
        secs.append({"icon": "🗓", "title": "이번주 요약", "color": "gray",
                     "items": items, "count": len(wk_cal) + len(wk_todo),
                     "note": f"일정 {len(wk_cal)}건 / 할일 {len(wk_todo)}건",
                     "more": max(0, len(wk_cal) - 12) + max(0, len(wk_todo) - 12),
                     "empty": "이번주에 남은 일이 없습니다"})

        self._brief_today_counts = (cnt_cal, cnt_todo)
        return secs

    @staticmethod
    def _span_text(ev) -> str:
        """여러 날 일정이면 '~12-12(금)', 아니면 "" (v1.64.3)."""
        first, last = google_client.ev_days(ev)
        return f"~{last:%m-%d}({config.kdow(last)})" if last != first else ""

    def _files_source_missing(self) -> tuple:
        """(고객정보 폴더를 못 찾았나, 드라이브 데스크톱이 안 깔렸나) — 1분 동안 기억한다(v1.64.3).

        대시보드를 다시 그릴 때마다(할일 체크 · 일정 받기마다) 드라이브 문자를 훑었다. 끊긴 네트워크
        드라이브가 있는 PC 에서는 그때마다 화면이 잠깐씩 멈출 수 있었다."""
        from . import customer_files
        key = ((self.settings.files_dir or "").strip(), bool(getattr(self.settings, "drive_api_on", True)),
               bool(self.gauth.is_connected()))
        memo = getattr(self, "_src_memo", None)
        now = time.monotonic()
        if memo and memo[0] == key and now - memo[1] < 60:
            return memo[2]
        missing = customer_files.pick_source(self.settings, self.gauth)[0] is None
        got = (missing, (not drive_path.installed()) if missing else False)
        self._src_memo = (key, now, got)
        return got

    def _d_label(self, d: date) -> str:
        return f"{d:%m-%d}({self._WEEKDAY_KO[d.weekday()]})"

    # ---- 평문 (복사·기존 호출 호환) ----
    def build_briefing(self) -> str:
        secs = self._briefing_sections()
        cnt_cal, cnt_todo = self._brief_today_counts
        d = date.today()
        lines = [f"{d:%Y년 %m월 %d일} ({self._WEEKDAY_KO[d.weekday()]})", ""]
        for s in secs:
            n = s.get("count", len(s["items"]))
            lines.append(f"[{s['title']}]  {n}건" if n else f"[{s['title']}]")
            if s.get("note"):
                lines.append(f"  {s['note']}")
            if not s["items"]:
                lines.append(f"  ({s.get('empty', '없음')})")
            for it in s["items"]:
                lead = (it.get("lead") or "").strip()
                sub = (it.get("sub") or "").strip()
                tail = f"  ({sub})" if sub else ""
                lines.append(f"  · {lead + '  ' if lead else ''}{it['text']}{tail}")
            if s.get("more"):
                lines.append(f"  … 외 {s['more']}건")
            if s.get("hint"):
                lines.append(f"  → {s['hint']}")
            lines.append("")
        lines.append(f"오늘: 일정 {cnt_cal}건 / 할일 {cnt_todo}건")
        return "\n".join(lines)

    def _brief_focus_html(self, s: dict, col: str, bg: str, n: int, link=None,
                          more=None, limit: int = 0, expanded=None) -> str:
        """강조 묶음 하나 — 색 바탕 상자 · 큰 제목(20px) · 큰 줄(16px) · 채운 시각 딱지.

        대시보드 카드(more 를 줄 때)에서는 다른 묶음처럼 limit 줄 넘으면 'N건 더 보기' 로 접는다.
        """
        esc = html_escape
        txt, sub_c = theme.c("text"), theme.c("subtext")
        fill = theme.fill(s["color"])
        on_fill = theme.fill_text()
        badge = (f"<span style='background-color:{fill};color:{on_fill};font-size:14px;"
                 f"font-weight:bold;'>&nbsp;{n}건&nbsp;</span>" if n else
                 f"<span style='color:{sub_c};font-size:14px;'>&nbsp;0건&nbsp;</span>")
        rows = [f"<p style='margin:0 0 6px 0;font-size:20px;font-weight:bold;color:{col};'>"
                f"{s['icon']} {esc(s['title'])} &nbsp;{badge}</p>"]
        if not s["items"]:
            rows.append(f"<p style='margin:2px 0 2px 8px;font-size:15px;color:{sub_c};'>"
                        f"{esc(s.get('empty', '없음'))}</p>")
        key = f"b:{s['title']}"
        shown, folded, opened = weekly.fold_items(s, limit if more else 0, expanded, key)
        for it in shown:
            lead = (it.get("lead") or "").strip()
            head = (f"<span style='background-color:{fill};color:{on_fill};font-weight:bold;'>"
                    f"&nbsp;{esc(lead)}&nbsp;</span>&nbsp; " if lead else "")
            name = weekly.link_html(it, f"<b style='color:{txt};'>{esc(it['text'])}</b>",
                                    link, txt)
            rows.append(f"<p style='margin:4px 0 4px 8px;font-size:16px;color:{txt};'>"
                        f"{head}{name}</p>")
        if folded:
            rows.append(weekly.fold_html(more(key), folded, False, sub_c))
        if opened:
            rows.append(weekly.fold_html(more(key), 0, True, sub_c))
        return (f"<table width='100%' cellspacing='0' cellpadding='10' "
                f"style='background-color:{bg};border:2px solid {col};margin:2px 0 6px 0;'>"
                f"<tr><td>{''.join(rows)}</td></tr></table>")

    # ---- 색·크기·이모지를 입힌 화면용 ----
    def build_briefing_html(self, with_head: bool = True, link=None, more=None,
                            limit: int = 0, expanded=None) -> str:
        """with_head=False 면 맨 위 날짜·건수 줄을 뺀다(대시보드 카드는 머리 줄에 쓴다).

        link · more · limit · expanded — 대시보드 카드에서만(v1.35): 이름을 누르면 그
        고객 창·일정으로, 긴 묶음은 'N건 더 보기' 로 접는다(weekly.render_html 과 같다).
        """
        secs = self._briefing_sections()
        cnt_cal, cnt_todo = self._brief_today_counts
        d = date.today()
        esc = html_escape
        txt, sub_c, line_c = theme.c("text"), theme.c("subtext"), theme.c("border")

        out = [f"<div style='font-family:Malgun Gothic;color:{txt};'>"]
        # 날짜 머리글
        if with_head:
            out.append(
                f"<p style='margin:0 0 2px 0;font-size:20px;font-weight:bold;color:{txt};'>"
                f"{d:%Y년 %m월 %d일} ({self._WEEKDAY_KO[d.weekday()]})</p>"
                f"<p style='margin:0 0 10px 0;font-size:13px;color:{sub_c};'>"
                f"오늘 일정 <b style='color:{theme.strong('blue')};'>{cnt_cal}</b>건"
                f" &nbsp;·&nbsp; 할일 <b style='color:{theme.strong('green')};'>{cnt_todo}</b>건</p>")

        for k, s in enumerate(secs):
            col = theme.strong(s["color"])
            bg = theme.strong_bg(s["color"])
            n = s.get("count", len(s["items"]))
            if s.get("focus"):
                # 오늘 일정 · 오늘 할일 — 브리핑에서 가장 먼저 봐야 할 두 묶음이라 색 바탕 상자에
                # 크게 띄운다(v1.42 지점장: "오늘 일정 · 오늘 할일만 눈에 좀 더 잘 띄게").
                if with_head or k:
                    out.append("<p style='margin:4px 0;font-size:4px;'>&nbsp;</p>")
                out.append(self._brief_focus_html(s, col, bg, n, link, more, limit, expanded))
                continue
            badge = (f"<span style='background-color:{bg};color:{col};font-size:12px;"
                     f"font-weight:bold;'>&nbsp;{n}건&nbsp;</span>" if n else
                     f"<span style='color:{sub_c};font-size:12px;'>&nbsp;0건&nbsp;</span>")
            if with_head or k:
                out.append(f"<hr style='border:1px solid {line_c};'>")
            out.append(
                f"<p style='margin:8px 0 4px 0;font-size:16px;font-weight:bold;color:{col};'>"
                f"{s['icon']} {esc(s['title'])} &nbsp;{badge}</p>")
            if s.get("note"):
                out.append(f"<p style='margin:0 0 4px 6px;font-size:12px;color:{sub_c};'>"
                           f"{esc(s['note'])}</p>")
            if not s["items"]:
                out.append(f"<p style='margin:2px 0 6px 12px;font-size:13px;color:{sub_c};'>"
                           f"{esc(s.get('empty', '없음'))}</p>")
            key = f"b:{s['title']}"
            shown, folded, opened = weekly.fold_items(s, limit if more else 0, expanded, key)
            for it in shown:
                lead = (it.get("lead") or "").strip()
                sub = (it.get("sub") or "").strip()
                head = (f"<span style='background-color:{bg};color:{col};font-weight:bold;'>"
                        f"&nbsp;{esc(lead)}&nbsp;</span>&nbsp;" if lead else "")
                tail = (f" <span style='color:{sub_c};font-size:12px;'>{esc(sub)}</span>"
                        if sub else "")
                name = weekly.link_html(it, f"<b style='color:{txt};'>{esc(it['text'])}</b>",
                                        link, txt)
                out.append(
                    f"<p style='margin:3px 0 3px 12px;font-size:14px;color:{txt};'>"
                    f"{head}{name}{tail}</p>")
            if folded:
                out.append(weekly.fold_html(more(key), folded, False, sub_c))
            if s.get("more") and not folded:
                out.append(f"<p style='margin:2px 0 4px 12px;font-size:12px;color:{sub_c};'>"
                           f"… 외 {s['more']}건</p>")
            if opened:
                out.append(weekly.fold_html(more(key), 0, True, sub_c))
            if s.get("hint"):
                out.append(
                    f"<p style='margin:6px 0 8px 12px;font-size:13px;color:{col};'>"
                    f"👉 {esc(s['hint'])}</p>")
        out.append("</div>")
        return "".join(out)

    # 브리핑만 따로 띄우던 알람 팝업(show_briefing)은 없앴다.
    # 주간 요약과 한 화면(show_startup_screen)이 되어 부르는 곳이 없어졌다.
    # 만드는 쪽(build_briefing / build_briefing_html)은 그 화면이 그대로 쓴다.

    # ------------------------------------------------------------ 백업
    # 자동 백업이 실패하면 이만큼 쉬었다가 다시 해 본다(초)
    BACKUP_RETRY_SEC = 600

    def _tick_backup_ok(self) -> bool:
        """1초 타이머가 지금 자동 백업을 해도 되나.

        ⚠️ 구글에 연결된 PC 는 계정 확인이 끝나야 **그 사람의** 폴더를 안다.
           예전엔 켜자마자(1초) 여기서 백업해서 공용 폴더를 백업했다.
           계정 확인이 끝나면 _on_account_ready 가 직접 백업한다.
        또 실패한 뒤에는 BACKUP_RETRY_SEC 동안 쉰다 — 예전엔 디스크가 가득 차거나
        권한이 없으면 **매초** 파일을 다시 쓰려 했다.
        """
        if self.gauth.is_connected() and not getattr(self, "_account_checked", False):
            return False
        return datetime.now() >= getattr(self, "_backup_retry_at", datetime.min)

    def _backup(self, manual: bool):
        try:
            self._do_backup(manual)
            self._backup_retry_at = datetime.min
        except Exception as e:
            # 백업이 실패해도 앱은 계속 돌아야 한다. last_backup 을 세우지 않으므로
            # 다음 기회에 다시 시도한다 — 단 틱마다가 아니라 잠시 쉬었다가.
            self._backup_retry_at = datetime.now() + timedelta(seconds=self.BACKUP_RETRY_SEC)
            if manual:
                QMessageBox.warning(self, config.APP_NAME, "백업 실패:\n" + str(e))

    def _do_backup(self, manual: bool):
        # 담는 파일은 동기화 대상(sync._FILES)과 같은 목록을 쓴다.
        # 예전엔 할일·알람 3개만 담아서, 설정·고객메모·멘트문구는 백업에 없었다.
        # 되돌릴 수 없는 데이터가 생기지 않도록 한 목록만 본다.
        bk_dir = backup_dialog.backup_dir()
        backup_dialog.make_backup()
        # 30일 지난 백업 정리
        cutoff = datetime.now() - timedelta(days=30)
        for old in bk_dir.glob("*.json"):
            try:
                if datetime.fromtimestamp(old.stat().st_mtime) < cutoff:
                    old.unlink()
            except Exception:
                pass
        self.last_backup = date.today()
        if manual:
            self.sig_toast.emit(config.APP_NAME, f"백업 완료: {bk_dir}")

    def open_backup(self):
        """백업/복원 창. 되돌린 뒤에는 화면과 동기화를 함께 맞춘다."""
        def after_restore():
            self.reload_data()          # 파일 → 모델 → 화면
            self.refresh_calendar()
            self.refresh_todo()
            self.refresh_alarm()
            self._touch_sync()          # 되돌린 상태를 다른 PC 에도 전파
        # 구글 드라이브 기록(v1.67.0) — 계정을 확인한 뒤에만(남의 계정 묶음을 보지 않게)
        auth = self.gauth if (self.gauth.is_connected() and getattr(self, "_account_verified", False)) else None
        backup_dialog.BackupDialog(self, on_restored=after_restore, auth=auth).exec()

    def open_changelog(self):
        """변경 이력 창을 연다."""
        changelog.show_for(self)

    # ------------------------------------------------------------ 숨은 오목(v1.49 · v1.50)
    def _omok_new_hub(self):
        hub = omok.Hub(self.gauth, self)
        # 초대(v1.50) — 오목 창을 안 열어도 · 앱 창이 숨어 있어도 화면 맨 위에 참여 여부를 묻는다
        hub.invited.connect(self._omok_popup)
        hub.ready.connect(self._omok_pending_popups)
        hub.rooms_changed.connect(self._omok_prune_popups)
        hub.my_turn.connect(lambda r: self._omok_toast(omok.game_name(r), f"{omok.name(omok.opponent(r, hub.me))} 님이 두었습니다 — 내 차례"))
        # 채팅(v1.64) — 게임 창을 보고 있지 않으면 알림
        hub.chat_in.connect(lambda *rid_m: self._omok_toast("오목 채팅", f"{omok.name(rid_m[1].get('from') or '')}: {rid_m[1].get('text') or ''}"))
        return hub

    def _omok_toast(self, title: str, text: str):
        w = getattr(self, "_omok_win", None)
        if w is not None and w.isVisible() and w.isActiveWindow():
            return                               # 보고 있다
        self._toast(title, text)

    def _omok_popup(self, room: dict):
        """초대 알림 창(맨 위 · 가운데). 같은 방은 하나만, [나중에] 한 방은 이번 실행 동안 다시 안 띄운다."""
        rid = (room or {}).get("id") or ""
        pops = self.__dict__.setdefault("_omok_pops", {})
        if not rid or rid in pops or rid in self.__dict__.setdefault("_omok_later", set()):
            return
        from .omok_window import InvitePopup
        pop = InvitePopup(room, slot=len(pops))
        pop.answered.connect(self._omok_answer)
        pop.destroyed.connect(lambda *_a, r=rid: self._omok_pop_gone(r))
        pops[rid] = pop
        pop.show()
        pop.raise_()
        QApplication.beep()

    def _omok_pop_gone(self, rid: str):
        pops = self.__dict__.get("_omok_pops", {})
        pops.pop(rid, None)
        for i, p in enumerate(pops.values()):
            p.place(i)

    def _omok_pending_popups(self):
        hub = getattr(self, "_omok_hub", None)
        for r in (hub.invites() if hub is not None else []):
            self._omok_popup(r)

    def _omok_prune_popups(self):
        """다른 사람이 먼저 들어갔거나 방이 닫혀 초대가 없어졌으면 알림 창도 닫는다."""
        hub = getattr(self, "_omok_hub", None)
        live = {r["id"] for r in (hub.invites() if hub is not None else [])}
        for rid, pop in list(self.__dict__.get("_omok_pops", {}).items()):
            if rid not in live:
                pop.close()

    def _omok_answer(self, rid: str, ans: str):
        hub = getattr(self, "_omok_hub", None)
        if hub is None or not rid:
            return
        if ans == "accept":
            self.open_omok()
            if getattr(self, "_omok_win", None) is not None:
                self._omok_win.select(rid)
            hub.act("accept", room=rid)
        elif ans == "decline":
            hub.act("decline", room=rid)
            hub.drop(rid)
        else:
            self.__dict__.setdefault("_omok_later", set()).add(rid)

    def _omok_close_popups(self):
        for pop in list(self.__dict__.get("_omok_pops", {}).values()):
            pop.close()

    def _omok_account(self, email: str):
        """계정이 정해졌다 / 로그아웃했다 — 로그인한 PC 는 모두 초대함을 듣는다(v1.50). 다른 사람이면 새로."""
        hub = getattr(self, "_omok_hub", None)
        if hub is not None and (not email or (hub.me and hub.me != (email or "").lower())):
            hub.stop()
            self._omok_close_popups()
            w = getattr(self, "_omok_win", None)
            if w is not None:
                w.close()
                w.deleteLater()
            self._omok_win = None
            hub.deleteLater()
            self._omok_hub = None
            hub = None
        if email and hub is None:
            self._omok_hub = self._omok_new_hub()
            QTimer.singleShot(3000, self._omok_hub.start)

    def open_omok(self):
        if not self.gauth.is_connected():
            QMessageBox.information(self, "오목", "구글 로그인을 한 뒤에 열 수 있습니다.")
            return
        if getattr(self, "_omok_hub", None) is None:
            self._omok_hub = self._omok_new_hub()
        hub = self._omok_hub
        hub.mark_seen()
        hub.start()
        if getattr(self, "_omok_win", None) is None:
            from .omok_window import OmokWindow
            self._omok_win = OmokWindow(hub, self)
        w = self._omok_win
        w.show()
        w.raise_()
        w.activateWindow()

    # ------------------------------------------------------------ 트레이/종료
    def _toast(self, title: str, text: str):
        self.tray.showMessage(title, text, self._app_icon, 4000)

    def _center_on_screen(self):
        """창을 모니터 가운데로 옮긴다.

        위치를 지정하지 않으면 창이 화면 왼쪽 위에 붙어 제목표시줄이 화면 밖으로
        올라가는 일이 있다. 그러면 창을 끌어 옮길 수가 없다.
        """
        try:
            scr = self.screen() or QGuiApplication.primaryScreen()
            avail = scr.availableGeometry()
            fg = self.frameGeometry()
            if fg.width() <= 1 or fg.height() <= 1:     # 아직 표시 전
                fg.setSize(self.size())
            fg.moveCenter(avail.center())
            # 제목표시줄과 왼쪽 가장자리가 화면 밖으로 나가지 않게
            if fg.top() < avail.top():
                fg.moveTop(avail.top())
            if fg.left() < avail.left():
                fg.moveLeft(avail.left())
            self.move(fg.topLeft())
        except Exception:
            pass

    def _screen_avail(self):
        """이 창이 올라가 있는 모니터의 쓸 수 있는 넓이.

        ⚠️ primaryScreen 을 쓰면 안 된다. 모니터를 두 대 쓰는 분이 보조 모니터로
        창을 옮겨 최대화하면, 그쪽 해상도가 주 모니터와 달라 '화면만큼 커졌나' 를
        잘못 재고 세로가 도로 줄어든다(_is_max 참고).
        """
        scr = self.screen() or QGuiApplication.primaryScreen()
        return scr.availableGeometry()

    # ---- 창 크기 기억 (가로·세로) ----
    def _width_bounds(self, avail):
        """이 화면에서 허용되는 (최소, 최대) 폭."""
        lo = min(self.MIN_WIDTH, avail.width() - 20)
        return lo, max(lo, avail.width() - 20)

    def _win_path(self):
        """폭을 적어 두는 파일.

        계정 폴더(config.data_file)가 아니라 **공용 폴더**에 둔다. 계정 폴더는
        로그인해야 정해지는데 창은 그 전에 이미 떠 있고, 그 폴더는 다른 PC 로
        동기화까지 된다. 창 폭은 이 PC 의 모니터에 달린 값이라 둘 다 곤란하다.
        """
        return config.base_dir() / self.WIN_FILE

    def _saved_width(self, default: int, avail) -> int:
        """지난번에 맞춰 둔 폭. 없거나 이 화면에 안 맞으면 기본값."""
        lo, hi = self._width_bounds(avail)
        want = default
        try:
            p = self._win_path()
            if p.exists():
                saved = json.loads(p.read_text(encoding="utf-8")) or {}
                got = int(saved.get("width", 0))
                # 상단바 시절에 맞춰 둔 폭이면 왼쪽 메뉴 몫을 한 번 더해 준다 —
                # 안 그러면 업데이트하자마자 고객관리 표에 가로 스크롤이 생긴다.
                if got > 0 and int(saved.get("layout", 1)) < self.LAYOUT_VER:
                    got += self.LAYOUT_EXTRA
                if got > 0:
                    want = got
        except Exception:
            pass                        # 파일이 깨졌으면 조용히 기본값
        return max(lo, min(hi, want))

    def _saved_height(self, default: int, avail) -> int:
        """지난번에 맞춰 둔 세로. 없거나(세로를 못 바꾸던 시절) 이 화면에 안 맞으면 기본값."""
        lo = min(self.MIN_HEIGHT, avail.height() - 60)
        want = default
        try:
            p = self._win_path()
            if p.exists():
                got = int((json.loads(p.read_text(encoding="utf-8")) or {}).get("height", 0))
                if got > 0:
                    want = got
        except Exception:
            pass
        # 제목표시줄까지 화면에 들어오게 — 큰 모니터에서 맞춘 세로를 노트북에서 열 때
        return max(lo, min(avail.height() - 40, want))

    def _saved_maximized(self) -> bool:
        try:
            p = self._win_path()
            if p.exists():
                return bool((json.loads(p.read_text(encoding="utf-8")) or {})
                            .get("maximized", False))
        except Exception:
            pass
        return False

    def _later_keep(self):
        timer = getattr(self, "_keep_timer", None)
        if timer is not None and getattr(self, "_centered_once", False):
            timer.start()

    def _keep_on_screen(self):
        """제목표시줄이 화면 밖으로 나가지 않게 — 세로를 마음대로 바꿀 수 있게 하면서 지킨다.

        · 창이 화면보다 크면 화면 높이까지 줄인다(위아래가 다 안 보이면 제목줄도 밖이다)
        · 제목표시줄 가운데가 어느 모니터에도 없으면, 이 창의 모니터 안으로 옮긴다
          (모니터를 위아래로 붙여 쓰면 위 모니터에 걸친 것은 정상이다 — 그래서
          '이 모니터 위쪽 밖' 이 아니라 '어느 모니터에도 없음' 을 본다)
        최대화 중에는 건드리지 않는다.
        """
        if self._keeping or self._is_max() or not self.isVisible():
            return
        self._keeping = True
        try:
            avail = self._screen_avail()
            fg = self.frameGeometry()
            if fg.height() > avail.height():
                extra = fg.height() - avail.height()
                self.resize(self.width(), max(self.minimumHeight(), self.height() - extra))
                fg = self.frameGeometry()
            title = QPoint(fg.left() + fg.width() // 2, fg.top() + 10)
            if QGuiApplication.screenAt(title) is None or fg.top() > avail.bottom() - self.TITLE_KEEP:
                top = min(max(fg.top(), avail.top()), avail.bottom() - self.TITLE_KEEP)
                left = min(max(fg.left(), avail.left() - fg.width() + 240),
                           avail.right() - 240)
                self.move(left, top)
        except Exception:
            pass
        finally:
            self._keeping = False

    # 창이 '거의 화면만큼' 커졌으면 최대화로 친다. 창틀·제목줄 때문에 화면보다
    # 조금 작게 잡히므로 여유를 둔다.
    MAX_SLACK_W, MAX_SLACK_H = 20, 40

    def _is_max(self) -> bool:
        """최대화(또는 전체화면) 상태인가.

        ⚠️ 창 상태 비트만 믿으면 안 된다. 최대화를 누르면 '커졌다'(resize)가
        '최대화됨'(state)보다 **먼저** 오는 창관리자가 있다(윈도가 그렇다).
        그 틈에 세로를 되돌려 버려서, 가로만 커지고 세로는 제자리로 돌아갔다.
        그래서 크기도 함께 본다 — 화면을 거의 채웠으면 최대화로 친다.
        """
        if (self.isMaximized() or self.isFullScreen()
                or (self.windowState() & (Qt.WindowMaximized
                                          | Qt.WindowFullScreen))):
            return True
        try:
            av = self._screen_avail()
        except Exception:
            return False
        # '화면만큼' 이지 '화면보다 크게' 가 아니다. 화면보다 훌쩍 큰 창은
        # 최대화가 아니라 그냥 억지로 키운 것이므로 되돌려야 한다.
        return (abs(self.width() - av.width()) <= self.MAX_SLACK_W
                and abs(self.height() - av.height()) <= self.MAX_SLACK_H)

    def changeEvent(self, event):
        """최대화 ↔ 보통이 바뀌면 '보통' 크기를 되살린다(_apply_size_mode)."""
        if event.type() == QEvent.WindowStateChange:
            self._apply_size_mode()
        super().changeEvent(event)

    def _apply_size_mode(self):
        """최대화 ↔ 보통. 가로 하한만 다시 걸고, 제목줄은 _keep_on_screen 이 지킨다.

        창 상태 알림(changeEvent)만 믿지 않고 resizeEvent 에서도 부른다.
        몇 번을 불러도 상태가 그대로면 아무 일도 하지 않는다.
        """
        now_max = self._is_max()
        if now_max == getattr(self, "_maximized", False):
            return
        self._maximized = now_max
        if now_max:
            return
        avail = self._screen_avail()
        lo, _hi = self._width_bounds(avail)
        self.setMinimumWidth(lo)
        # ⚠️ 여기서 크기를 되돌리지 않는다. 최대화를 풀면 윈도가 원래 크기로 되돌려
        #    준다. 세로를 못 바꾸던 시절엔 여기서 '보통' 크기로 조였는데, 이제는 화면을
        #    거의 채우게 끌었다가 다시 줄이는 손을 거꾸로 잡아채게 된다.
        self._later_keep()

    def _remember_width(self) -> None:
        try:
            # 최대화 중이면 그때의 크기가 아니라 '보통' 크기를 적어 둔다.
            # 안 그러면 최대화를 풀었을 때 화면 가득한 크기가 그대로 굳는다.
            mx = self._is_max()
            w = self._normal_w if mx else self.width()
            h = self._normal_h if mx else self.height()
            config.atomic_write(self._win_path(),
                                json.dumps({"width": w, "height": h, "maximized": mx,
                                            "layout": self.LAYOUT_VER}))
        except Exception:
            pass

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self._snapping:
            # 창 상태 알림을 못 받은 경우에도 제약이 어긋난 채로 남지 않게 한다
            self._apply_size_mode()
        # 뜨기 전(_saved_width 로 맞추는 중)에는 저장하지 않는다 — 그러면 화면에
        # 맞춰 줄인 값이 그대로 굳어 다음에 켤 때 더는 못 넓힌다.
        if getattr(self, "_centered_once", False):
            if not self._is_max():
                self._normal_w = self.width()   # 최대화가 아닐 때만 '보통' 크기
                self._normal_h = self.height()
            self._width_timer.start(600)     # 끄는 중에는 계속 불린다 → 멈추면 저장
            self._later_keep()

    def moveEvent(self, event):
        super().moveEvent(event)
        self._later_keep()

    def showEvent(self, event):
        # 창틀 크기는 화면에 뜬 뒤에야 정확히 알 수 있다 → 첫 표시 때 한 번 더 맞춘다.
        # (이후 사용자가 옮긴 위치는 그대로 둔다)
        super().showEvent(event)
        if not getattr(self, "_centered_once", False):
            self._centered_once = True
            self._center_on_screen()
            self._keep_on_screen()
            # 다른 모니터로 옮기거나(해상도·배율이 다르다) 모니터를 뺐을 때도 다시 본다
            try:
                self.windowHandle().screenChanged.connect(lambda *_a: self._later_keep())
            except Exception:
                pass
            # 지난번에 최대화로 쓰던 사람은 최대화로 열어 준다.
            # 자리를 잡은 뒤에 해야 최대화를 풀었을 때 제자리로 돌아온다.
            if getattr(self, "_want_maximized", False):
                self._want_maximized = False
                self.showMaximized()

    def show_window(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event):
        if self._really_close:
            event.accept()
            return
        # 설정에 따라 묻지 않고 바로 처리한다 (기본: 트레이로 내림)
        if self.settings.close_to_tray:
            event.ignore()
            self.hide()
            self.tray.showMessage(config.APP_NAME, "트레이에서 계속 실행 중입니다.",
                                  self._app_icon, 3000)
            return
        self._shutdown()
        event.accept()
        QApplication.quit()

    def quit_app(self):
        if QMessageBox.question(
                self, config.APP_NAME,
                "프로그램을 종료하면 알람이 모두 중지됩니다. 종료할까요?") != QMessageBox.Yes:
            return
        self._really_close = True
        self._shutdown()
        self.close()
        QApplication.quit()

    def _shutdown(self):
        # 카톡 매크로 — A1Auto 를 끌 때처럼 클립보드 되돌리기 · 발송 기록 저장 · 로그 파일(도는 중이면 멈춘다)
        if hasattr(self, "tab_macro"):
            self.tab_macro.shutdown()
        if getattr(self, "settle_menu", None) is not None:
            self.settle_menu.shutdown()          # 직원 정산 — 고친 것은 저장하고 끈다(v1.70.0)
        self.timer.stop()
        # 창 크기를 바꾸자마자 끄면 저장 타이머(600ms)가 못 돌고 끝난다.
        # 그러면 방금 맞춘 폭이 다음에 켤 때 사라진다 — 여기서 마저 적어 둔다.
        if self._width_timer.isActive():
            self._width_timer.stop()
            self._remember_width()
        try:
            self.hotkeys.release()
        except Exception:
            pass
        alarm_window.close_all()
        if getattr(self, "_desk", None) is not None:
            self._desk.shutdown()
        if getattr(self, "_omok_hub", None) is not None:
            self._omok_hub.stop()
        self._omok_close_popups()
        self.tray.hide()
        # 접속 표시에서 바로 빠진다(v1.68.0) — 3초까지만 기다린다
        if getattr(self, "_online_timer", None) is not None:
            self._online_timer.stop()
        if getattr(self, "_account_verified", False):
            members.bye(self.gauth, "planner")
