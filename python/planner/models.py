"""데이터 모델 + JSON 저장/로드.

델파이 uPlanData.pas 의 자료구조와 JSON 형식을 그대로 따른다.
(todos.json / pcalarms.json / taskalarms.json 호환)
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Optional

from . import config, drive_path


# ---------------------------------------------------------------------------
# 파싱 헬퍼
# ---------------------------------------------------------------------------
def _parse_time(s: str, default: time = time(9, 0)) -> time:
    try:
        parts = s.strip().split(":")
        return time(int(parts[0]), int(parts[1]))
    except Exception:
        return default


def _parse_date(s: str, default: Optional[date] = None) -> Optional[date]:
    try:
        return datetime.strptime(s.strip(), "%Y-%m-%d").date()
    except Exception:
        return default


def _parse_dt(s: str) -> Optional[datetime]:
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(s.strip(), fmt)
        except Exception:
            continue
    return None


def _fmt_time(t: time) -> str:
    return t.strftime("%H:%M")


def _days_text(weekdays: str) -> str:
    out = "".join(config.DAY_NAMES[i] for i in range(1, 8) if str(i) in (weekdays or ""))
    return out or "(요일없음)"


def _sync_keys(it) -> dict:
    """항목 단위 동기화 칸(v1.66.0) — 값이 있을 때만 적는다(옛 판 · 옛 검사와 같은 모양)."""
    out = {}
    if getattr(it, "uid", ""):
        out["uid"] = it.uid
    if getattr(it, "at", ""):
        out["at"] = it.at
    return out


# ---------------------------------------------------------------------------
# 로컬 할일
# ---------------------------------------------------------------------------
@dataclass
class TodoItem:
    done: bool = False
    title: str = ""
    has_time: bool = True
    run_time: time = field(default_factory=lambda: time(9, 0))
    alarm: bool = True
    ment: str = ""
    run_date: date = field(default_factory=date.today)
    repeats: bool = False
    weekdays: str = "23456"
    last_alarm: Optional[datetime] = None
    # 항목 단위 동기화(v1.66.0, itemsync) — 변하지 않는 열쇠 · 고친 때(UTC)
    uid: str = ""
    at: str = ""

    def days_text(self) -> str:
        if not self.repeats:
            return f"{self.run_date:%m-%d}({config.kdow(self.run_date)})"
        return _days_text(self.weekdays)

    def to_json(self) -> dict:
        return {
            "done": self.done,
            "title": self.title,
            "hasTime": self.has_time,
            "time": _fmt_time(self.run_time),
            "alarm": self.alarm,
            "ment": self.ment,
            "date": self.run_date.strftime("%Y-%m-%d"),
            "repeats": self.repeats,
            "weekdays": self.weekdays,
            "lastAlarm": self.last_alarm.strftime("%Y-%m-%d %H:%M:%S") if self.last_alarm else "",
            **_sync_keys(self),
        }

    @classmethod
    def from_json(cls, o: dict) -> "TodoItem":
        return cls(
            done=bool(o.get("done", False)),
            title=o.get("title", ""),
            has_time=bool(o.get("hasTime", True)),
            run_time=_parse_time(o.get("time", "09:00")),
            alarm=bool(o.get("alarm", True)),
            ment=o.get("ment", ""),
            run_date=_parse_date(o.get("date", ""), date.today()),
            repeats=bool(o.get("repeats", False)),
            weekdays=o.get("weekdays", "23456"),
            last_alarm=_parse_dt(o.get("lastAlarm", "")),
            uid=str(o.get("uid") or ""),
            at=str(o.get("at") or ""),
        )

    def due_alarm(self, now: datetime) -> bool:
        """지금 알람이 울려야 하는가 (분 단위, 하루 1회)."""
        if self.done or not self.alarm or not self.has_time:
            return False
        if (now.hour, now.minute) != (self.run_time.hour, self.run_time.minute):
            return False
        if self.last_alarm and self.last_alarm.replace(second=0, microsecond=0) == now.replace(second=0, microsecond=0):
            return False
        if self.repeats:
            dow = now.isoweekday() % 7 + 1  # 1=일 .. 7=토
            return str(dow) in self.weekdays
        return now.date() == self.run_date


# ---------------------------------------------------------------------------
# PC 알람 (요일 반복)
# ---------------------------------------------------------------------------
@dataclass
class PcAlarm:
    enabled: bool = True
    title: str = "새 알람"
    weekdays: str = "23456"
    run_time: time = field(default_factory=lambda: time(9, 0))
    ment: str = ""
    last_fire: Optional[datetime] = None
    uid: str = ""            # v1.66.0 — itemsync
    at: str = ""

    def days_text(self) -> str:
        return _days_text(self.weekdays)

    def to_json(self) -> dict:
        return {
            "enabled": self.enabled,
            "title": self.title,
            "weekdays": self.weekdays,
            "time": _fmt_time(self.run_time),
            "ment": self.ment,
            "lastFire": self.last_fire.strftime("%Y-%m-%d %H:%M:%S") if self.last_fire else "",
            **_sync_keys(self),
        }

    @classmethod
    def from_json(cls, o: dict) -> "PcAlarm":
        return cls(
            enabled=bool(o.get("enabled", True)),
            title=o.get("title", "알람"),
            weekdays=o.get("weekdays", "23456"),
            run_time=_parse_time(o.get("time", "09:00")),
            ment=o.get("ment", ""),
            last_fire=_parse_dt(o.get("lastFire", "")),
            uid=str(o.get("uid") or ""),
            at=str(o.get("at") or ""),
        )

    def next_fire(self, now: datetime) -> Optional[datetime]:
        """다음에 울릴 때(v1.35 — PC 알람 표의 '다음 울림'). 꺼져 있거나 요일이 없으면 None.

        오늘 그 시각이 아직 안 지났으면 오늘, 지났으면 다음 요일."""
        if not self.enabled or not any(c in (self.weekdays or "") for c in "1234567"):
            return None
        for k in range(0, 8):
            d = now.date() + timedelta(days=k)
            dow = d.isoweekday() % 7 + 1
            if str(dow) not in self.weekdays:
                continue
            at = datetime.combine(d, self.run_time)
            if at > now.replace(second=0, microsecond=0):
                return at
        return None

    def due_now(self, now: datetime) -> bool:
        if not self.enabled:
            return False
        if (now.hour, now.minute) != (self.run_time.hour, self.run_time.minute):
            return False
        if self.last_fire and self.last_fire.replace(second=0, microsecond=0) == now.replace(second=0, microsecond=0):
            return False
        dow = now.isoweekday() % 7 + 1
        return str(dow) in self.weekdays


# ---------------------------------------------------------------------------
# 구글 Tasks 항목에 붙이는 알람 (Tasks 가 원본, 알람만 로컬 보관)
# ---------------------------------------------------------------------------
@dataclass
class TaskAlarm:
    google_id: str = ""
    alarm: bool = False
    run_time: time = field(default_factory=lambda: time(9, 0))
    ment: str = ""
    last_alarm: Optional[datetime] = None
    at: str = ""             # v1.66.0 — itemsync(열쇠는 구글 할일 id)

    def to_json(self) -> dict:
        return {
            "id": self.google_id,
            "alarm": self.alarm,
            "time": _fmt_time(self.run_time),
            "ment": self.ment,
            "lastAlarm": self.last_alarm.strftime("%Y-%m-%d %H:%M:%S") if self.last_alarm else "",
            **_sync_keys(self),
        }

    @classmethod
    def from_json(cls, o: dict) -> "TaskAlarm":
        return cls(
            google_id=o.get("id", ""),
            alarm=bool(o.get("alarm", False)),
            run_time=_parse_time(o.get("time", "09:00")),
            ment=o.get("ment", ""),
            last_alarm=_parse_dt(o.get("lastAlarm", "")),
            at=str(o.get("at") or ""),
        )

    def due_alarm(self, now: datetime, due: Optional[date], has_due: bool) -> bool:
        if not self.alarm or not has_due or due is None:
            return False
        if now.date() != due:
            return False
        if (now.hour, now.minute) != (self.run_time.hour, self.run_time.minute):
            return False
        if self.last_alarm and self.last_alarm.replace(second=0, microsecond=0) == now.replace(second=0, microsecond=0):
            return False
        return True


# ---------------------------------------------------------------------------
# 리스트 저장/로드 유틸
# ---------------------------------------------------------------------------
# 깨진 파일을 만나 되살린 기록(v1.64.2) — [(파일 이름, 되살린 백업 시각 | "")]. 화면이 한 번 알리고 비운다.
BROKEN: list = []


def _sync_now() -> str:
    """동기화가 견주는 시각(UTC · 구글 시각으로 보정) — itemsync 와 같은 꼴."""
    from . import itemsync
    return itemsync.now()


def _read_text(path) -> str:
    """파일 글 — 백신 · 원드라이브가 잠깐 붙잡고 있으면 몇 번 다시 읽는다."""
    import time as _t
    for i in range(5):
        try:
            return Path(path).read_text(encoding="utf-8")
        except PermissionError:
            if i == 4:
                raise
            _t.sleep(0.05 * (i + 1))


def _recover(path: Path, kind=list):
    """깨진 파일(목록 · 설정) — 따로 남겨 두고(…broken-시각), 가장 최근의 멀쩡한 백업으로 되살린다 → 내용 | None.

    예전엔 깨지면 조용히 빈 목록으로 열고, 다음 저장이 빈 것으로 덮어 할일·알람이 통째 사라졌다.
    """
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    try:
        path.replace(path.with_name(f"{path.name}.broken-{stamp}"))
    except OSError:
        pass
    restored, when = None, ""
    bdir = path.parent / "backup"            # backup_dialog.backup_dir() 와 같은 곳(계정 폴더\backup)
    try:
        cands = sorted((f for f in bdir.glob("*_" + path.name) if f.is_file()),
                       key=lambda f: f.name, reverse=True)
    except OSError:
        cands = []
    for f in cands:
        try:
            arr = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(arr, kind):
            restored, when, src = arr, f.name[: -len("_" + path.name)], f
            break
    if restored is not None:
        try:
            config.atomic_write(path, json.dumps(restored, ensure_ascii=False, indent=2))
            # ⚠️ 시각은 백업 때 것으로 — '지금 고친 것' 으로 보이면 동기화가 다른 PC 의 더 새 것을 옛 백업으로 덮는다
            t = src.stat().st_mtime
            os.utime(path, (t, t))
        except Exception:
            pass
    BROKEN.append((path.name, when))
    return restored


def load_list(path: Path, cls):
    if not path.exists():
        return []
    try:
        arr = json.loads(_read_text(path))
    except OSError:
        return []                   # 잠깐 못 읽었을 뿐 — 깨진 것으로 치우지 않는다(저장은 디스크의 항목을 지킨다)
    except Exception:
        arr = _recover(path)
        if arr is None:
            return []
    if not isinstance(arr, list):
        return []
    from . import itemsync
    item_file = Path(path).name in itemsync.ITEM_FILES
    if item_file:
        arr = itemsync.legacy_ids(Path(path).name, arr)     # 옛 항목에 어느 PC 든 같은 열쇠(v1.66.0)
    out = []
    for o in arr:
        if isinstance(o, dict):
            try:
                out.append(cls.from_json(o))
            except Exception:
                pass
    if item_file:
        itemsync.remember(path, out)
    return out


def save_list(path: Path, items) -> None:
    from . import itemsync
    if Path(path).name in itemsync.ITEM_FILES:
        # 항목 단위(v1.66.0) — 화면에서 고친 것만 적고, 그사이 동기화로 들어온 항목은 지킨다
        data = itemsync.save_merge(path, items)
    else:
        data = [it.to_json() for it in items]
    config.atomic_write(path, json.dumps(data, ensure_ascii=False, indent=2))


def promo_where(sheet, tab) -> tuple:
    """수입차 프로모션 시트·탭(v1.34) — 비어 있으면 회사 프로모션 시트. 기본 시트에 탭이 비면 '수입차 프로모션'."""
    sid = str(sheet or "").strip() or config.PROMO_DEF_SHEET_ID
    t = str(tab or "").strip()
    if not t and sid == config.PROMO_DEF_SHEET_ID:
        t = config.PROMO_DEF_TAB
    return sid, t


def otp_where(sheet, tab) -> tuple:
    """인증문자 시트·탭 — 비어 있으면 지점 기본 시트(v1.31.1). 기본 시트에 탭이 비면 '시트1'."""
    sid = str(sheet or "").strip() or config.OTP_DEF_SHEET_ID
    t = str(tab or "").strip()
    if not t and sid == config.OTP_DEF_SHEET_ID:
        t = config.OTP_DEF_TAB
    return sid, t


@dataclass
class AppSettings:
    """전역 설정 (설정창에서 편집, plan_cfg.json 에 저장). 델파이 TAppSettings 호환."""
    auto_fetch: bool = False
    # 계약 후 팔로업
    follow_on: bool = True
    follow_keyword: str = "출고"
    follow_months: int = 1
    follow_alarm: bool = True
    follow_time: time = field(default_factory=lambda: time(10, 0))
    follow_ment: str = config.DEF_FOLLOW_MENT
    # 재계약 안내멘트(v1.35 — 멘트복사 탭에서 고친다). 비어 있으면 기본 글(renewals.RENEW_MENT)
    renew_ment: str = ""
    # 팔로업을 구글 캘린더에도 등록
    follow_to_calendar: bool = False
    # 출고일이 정해지면 구글 캘린더에 자동 등록 (제목 "<고객> 출고")
    deliver_to_calendar: bool = True
    # 캘린더 창 오른쪽 일정 목록의 폭(px) — 사람이 끌어 정한 값
    cal_side_w: int = 340
    # 전역 단축키
    hot_on: bool = True
    hot_ctrl: bool = True
    hot_alt: bool = True
    hot_shift: bool = False
    hot_key: str = "A"
    # 업무자료 빠른검색 단축키 — 다른 프로그램을 쓰는 중에도 검색창을 띄운다
    kb_hot_on: bool = True
    kb_hot_ctrl: bool = True
    kb_hot_alt: bool = True
    kb_hot_shift: bool = False
    kb_hot_key: str = "F"
    # 화면 테마
    dark_mode: bool = False
    theme: str = ""          # 빈 값이면 dark_mode 로 정한다(구버전 호환)
    # 창 닫기(X) 동작: True=트레이로 내려감, False=완전 종료
    close_to_tray: bool = True
    # 구글 캘린더 알림(리마인더) — PC 를 꺼도 휴대폰으로 알림이 온다
    cal_reminder_on: bool = True
    cal_reminder_min: int = 30
    # 만기 재계약 알림: 만기 몇 개월 전부터 브리핑에 띄울지 (0 = 끔)
    expiry_months: int = 3
    # 주간 요약: 정한 요일에 앱을 켜면 한 번 띄운다 (0=월 … 6=일)
    weekly_on: bool = True
    weekly_day: int = 4                  # 금요일
    weekly_shown: str = ""               # 마지막으로 띄운 주(월요일 날짜) — 중복 방지
    # 구글 시트 고객관리 연동
    sheet_on: bool = False
    sheet_id: str = config.DEF_SHEET_ID
    sheet_name: str = config.DEF_SHEET_NAME
    # '고객정보' 탭 — 고객별 서류를 모아 둔 곳.
    # files_dir 을 비워 두면 이 PC 의 구글 드라이브에서 '내 드라이브\고객정보' 를
    # 스스로 찾는다(drive_path). 적어 두면 그쪽이 언제나 먼저다.
    files_dir: str = ""
    # 드라이브 데스크톱이 없거나 꺼져 있는 PC 에서는 인터넷으로 같은 폴더를 읽는다.
    # ⚠️ 옛 이름은 files_use_drive 였고 기본이 꺼짐이었다. 이름을 바꾼 이유는
    #    **기본을 켜짐으로 돌리기 위해서**다 — 예전 설정 파일에 남아 있는
    #    "filesUseDrive": false 를 그대로 읽으면 영영 꺼진 채로 남는다.
    #    새 이름은 그 파일에 없으므로 기본값(켜짐)이 그대로 쓰인다.
    #    (drive.readonly 권한이 붙는다 — config.SCOPE_DRIVE_READ 설명 참고)
    drive_api_on: bool = True
    files_drive_folder: str = drive_path.CUSTOMER_DIR
    # 시트(주소·탭)와 서류 폴더를 **바꾼 때**(UTC, v1.30) — 계정 설정(account_settings.json)에서 웹·다른 곳이
    # 나중에 바꾼 것을 덮지 않으려고 항목별로 남긴다. 옛 설정 파일엔 없다("").
    sheet_at: str = ""
    folder_at: str = ""
    # 휴대폰 인증번호 받기(v1.31, otp.py) — MacroDroid 가 문자를 쌓는 구글 시트를 몇 초마다 본다.
    # v1.31.1: 기본은 켜짐 · 지점 공용 시트(config.OTP_DEF_SHEET_ID) — 비워 두면 기본 시트로 돌아간다.
    otp_on: bool = True
    otp_sheet: str = config.OTP_DEF_SHEET_ID
    otp_tab: str = config.OTP_DEF_TAB
    otp_copy: bool = True
    otp_clean: bool = True               # (관리자 PC) 2일 지난 문자는 시트에서 저절로 지운다(v1.32)
    # 고객관리 시트 자동 백업(v1.32) — 주 1회 사본을 내 드라이브에. sheet_backups = [{id, at}] (최근 4개)
    sheet_backup: bool = True
    sheet_backups: list = field(default_factory=list)
    # 지점 공유 캘린더(v1.32) — 그 캘린더의 일정을 내 일정과 함께 본다(앞에 [지점])
    branch_cal: str = config.DEF_BRANCH_CAL
    # 수입차 프로모션(v1.34) — 왼쪽 메뉴 '수입차 프로모션' 이 읽는 시트·탭(비우면 회사 프로모션 시트)
    promo_sheet: str = config.PROMO_DEF_SHEET_ID
    promo_tab: str = config.PROMO_DEF_TAB
    # 탭을 끌어서 바꾼 순서(탭 이름). 비어 있으면 만든 순서 그대로.
    tab_order: list = field(default_factory=list)
    # 왼쪽 메뉴를 접어(아이콘만) 쓰는가
    side_collapsed: bool = False
    # 오늘의 뉴스 — 구글 문서 주소(또는 id)
    news_doc: str = config.DEF_NEWS_DOC
    # 고객관리 탭을 목록으로 볼지 보드로 볼지(재계약 목록도 — v1.26)
    cust_view: str = "list"
    # 만기 재계약 목록 — 몇 달 앞까지 볼지
    renew_months: int = 4
    # 고객관리 목록 글자 크기(pt) — [재계약] 오른쪽 [가−] [가+] (v1.43)
    cust_font: int = 10
    # 월 마감 리포트(v1.26) — 매달 지난달 것을 시트 '월마감' 탭에 저절로 · 마지막으로 적은 달
    monthly_on: bool = True
    monthly_last: str = ""
    # 자료검색 즐겨찾기(v1.35) — 자료 제목(내 메모는 'm:' + 제목). 동기화 묶음에 실려 다른 PC 에도
    kb_favs: list = field(default_factory=list)
    # 공용 파일(plan_cfg.json)에 적혀 있던 PC 전용 칸 값(v1.65.0) — 저장할 때 공용 값을 지키려고
    _shared_pc: dict = field(default_factory=dict, repr=False, compare=False)
    # 읽었을 때(마지막 저장 때)의 모습(v1.82) — {"path": 파일, "j": 칸 값}. 저장할 때 '여기서 바꾼 칸' 을 안다
    _base: dict = field(default_factory=dict, repr=False, compare=False)

    def to_json(self) -> dict:
        return {
            "autoFetch": self.auto_fetch,
            "deliverToCalendar": self.deliver_to_calendar,
            "calSideW": self.cal_side_w,
            "followOn": self.follow_on,
            "followKeyword": self.follow_keyword,
            "followMonths": self.follow_months,
            "followAlarm": self.follow_alarm,
            "followTime": _fmt_time(self.follow_time),
            "followMent": self.follow_ment,
            "renewMent": self.renew_ment,
            "followToCalendar": self.follow_to_calendar,
            "hotOn": self.hot_on,
            "hotCtrl": self.hot_ctrl,
            "hotAlt": self.hot_alt,
            "hotShift": self.hot_shift,
            "hotKey": self.hot_key,
            "kbHotOn": self.kb_hot_on,
            "kbHotCtrl": self.kb_hot_ctrl,
            "kbHotAlt": self.kb_hot_alt,
            "kbHotShift": self.kb_hot_shift,
            "kbHotKey": self.kb_hot_key,
            "darkMode": self.dark_mode,
            "theme": self.theme,
            "closeToTray": self.close_to_tray,
            "calReminderOn": self.cal_reminder_on,
            "calReminderMin": self.cal_reminder_min,
            "expiryMonths": self.expiry_months,
            "weeklyOn": self.weekly_on,
            "weeklyDay": self.weekly_day,
            "weeklyShown": self.weekly_shown,
            "sheetOn": self.sheet_on,
            "sheetId": self.sheet_id,
            "sheetName": self.sheet_name,
            "filesDir": self.files_dir,
            "driveApiOn": self.drive_api_on,
            "filesDriveFolder": self.files_drive_folder,
            "sheetAt": self.sheet_at,
            "folderAt": self.folder_at,
            # ⚠️ 켜짐은 새 이름(otpEnabled)으로 적는다 — v1.31.0 은 기본 꺼짐을 "otpOn": false 로 적어 두었다.
            "otpEnabled": bool(self.otp_on),
            "otpSheet": self.otp_sheet,
            "otpTab": self.otp_tab,
            "otpCopy": bool(self.otp_copy),
            "otpClean": bool(self.otp_clean),
            "sheetBackup": bool(self.sheet_backup),
            "sheetBackups": list(self.sheet_backups or []),
            "branchCal": self.branch_cal,
            "promoSheet": self.promo_sheet,
            "promoTab": self.promo_tab,
            "tabOrder": list(self.tab_order or []),
            "sideCollapsed": bool(self.side_collapsed),
            "newsDoc": self.news_doc,
            "custView": self.cust_view,
            # 진행현황 자동 규칙은 없앴다(v1.28, 지점장 요청). 아직 옛 판(v1.26·1.27)인 PC 가 이 설정을
            # 동기화로 받으면 자동 규칙을 '끔' 으로 보고 더 만들지 않게 한 칸만 남긴다.
            "autoOn": False,
            "renewMonths": int(self.renew_months or 4),
            "custFont": int(self.cust_font or 10),
            "monthlyOn": bool(self.monthly_on),
            "monthlyLast": self.monthly_last or "",
            "kbFavs": [str(x) for x in (self.kb_favs or []) if str(x).strip()],
        }

    # ------------------------------------------------------------ PC 전용 칸(v1.65.0)
    # 이 칸들은 PC 마다 다르게 쓴다(단축키 · 트레이 · 화면 폭 · 메뉴 접기 · 글자 크기 · 인증문자 켜기).
    # 같은 폴더의 pc_cfg.json(동기화하지 않는다)에 두고, 읽을 때 plan_cfg.json 값 위에 얹는다.
    #   · 처음 이 판을 켜면(pc_cfg.json 이 없고 plan_cfg.json 은 있으면) 지금 값 중 기본값과 다른 것을
    #     그대로 옮겨 담는다 — 지금 쓰는 모습이 하나도 바뀌지 않게.
    #   · 이 PC 에서 따로 정한 적이 없는 칸은 예전처럼 공용 값(plan_cfg.json)을 따른다 — 새 PC 도 그대로 뜬다.
    #   · 저장할 때 이 PC 에서 바꾼 값은 pc_cfg.json 에만 적고, 공용 파일의 그 칸은 그대로 둔다
    #     (다른 PC 로 넘어가 그 PC 설정을 바꾸지 않게 · 바꿀 때마다 동기화가 돌지 않게).
    # 서류 폴더 경로(filesDir)는 넣지 않는다 — 계정 설정(account_settings)이 PC 마다 제 경로로 바꿔 준다.
    PC_FILE = "pc_cfg.json"
    PC_KEYS = ("hotOn", "hotCtrl", "hotAlt", "hotShift", "hotKey",
               "kbHotOn", "kbHotCtrl", "kbHotAlt", "kbHotShift", "kbHotKey",
               "closeToTray", "calSideW", "sideCollapsed", "custFont", "otpEnabled")

    @classmethod
    def _pc_path(cls, path: Path) -> Path:
        return Path(path).with_name(cls.PC_FILE)

    @classmethod
    def _read_pc(cls, path: Path):
        """pc_cfg.json → {칸: 값} | None(없음). 깨졌으면 {} (공용 값을 따른다)."""
        p = cls._pc_path(path)
        if not p.exists():
            return None
        try:
            o = json.loads(p.read_text(encoding="utf-8"))
            keys = o.get("keys") if isinstance(o, dict) else None
            return {k: v for k, v in (keys or {}).items() if k in cls.PC_KEYS}
        except Exception:
            return {}

    @classmethod
    def _write_pc(cls, path: Path, pc: dict) -> None:
        try:
            config.atomic_write(cls._pc_path(path), json.dumps({"v": 1, "keys": pc}, ensure_ascii=False, indent=2))
        except Exception:
            pass

    @classmethod
    def load(cls, path: Path) -> "AppSettings":
        s = cls()
        # 아직 없거나 못 읽었어도 '기본값에서 시작했다' 고 적어 둔다 — 저장할 때 여기서 바꾼 칸만 쓰게(v1.82)
        s._base = {"path": str(path), "j": s.to_json()}
        if not path.exists():
            return s
        try:
            o = json.loads(_read_text(path))
            if not isinstance(o, dict):
                raise ValueError("설정 파일 모양이 다르다")
        except OSError:
            return s                             # 잠깐 못 읽었을 뿐(백신 등) — 파일은 그대로 둔다
        except Exception:
            # 깨졌다(v1.82) — 할일 · 알람처럼 백업에서 되살린다. 예전엔 기본값으로 열고 다음 저장이 덮었다
            o = _recover(Path(path), dict)
            if o is None:
                return s
        s._shared_pc = {k: o[k] for k in cls.PC_KEYS if k in o}
        if Path(path).name == "plan_cfg.json":
            pc = cls._read_pc(path)
            if pc is None:                       # 이 판을 처음 켰다 — 지금 값을 옮겨 담는다
                base = cls().to_json()
                pc = {k: o[k] for k in cls.PC_KEYS if k in o and o[k] != base.get(k)}
                cls._write_pc(path, pc)
            if pc:
                o = dict(o)
                o.update(pc)
        s.auto_fetch = bool(o.get("autoFetch", False))
        s.follow_on = bool(o.get("followOn", True))
        s.deliver_to_calendar = bool(o.get("deliverToCalendar", True))
        s.cal_side_w = int(o.get("calSideW", 340) or 340)
        s.follow_keyword = o.get("followKeyword", "출고")
        s.follow_months = int(o.get("followMonths", 1) or 1)
        s.follow_alarm = bool(o.get("followAlarm", True))
        s.follow_time = _parse_time(o.get("followTime", "10:00"), time(10, 0))
        s.follow_ment = o.get("followMent", config.DEF_FOLLOW_MENT)
        s.renew_ment = str(o.get("renewMent", "") or "")
        s.follow_to_calendar = bool(o.get("followToCalendar", False))
        s.hot_on = bool(o.get("hotOn", True))
        s.hot_ctrl = bool(o.get("hotCtrl", True))
        s.hot_alt = bool(o.get("hotAlt", True))
        s.hot_shift = bool(o.get("hotShift", False))
        s.hot_key = o.get("hotKey", "A")
        # 구버전 설정 파일에는 kbHot* 키가 없다 → 기본값(Ctrl+Alt+F, 켜짐).
        # 이 파일은 Drive 로 다른 PC 에도 전파되므로 없는 키에 터지면 안 된다.
        s.kb_hot_on = bool(o.get("kbHotOn", True))
        s.kb_hot_ctrl = bool(o.get("kbHotCtrl", True))
        s.kb_hot_alt = bool(o.get("kbHotAlt", True))
        s.kb_hot_shift = bool(o.get("kbHotShift", False))
        s.kb_hot_key = o.get("kbHotKey", "F") or "F"
        s.dark_mode = bool(o.get("darkMode", False))
        # 구버전 설정 파일엔 theme 키가 없다 → 기존 다크 여부로 정한다
        s.theme = str(o.get("theme", "") or "").strip().lower()
        if not s.theme:
            s.theme = "dark" if s.dark_mode else "light"
        s.close_to_tray = bool(o.get("closeToTray", True))
        s.cal_reminder_on = bool(o.get("calReminderOn", True))
        try:
            s.cal_reminder_min = int(o.get("calReminderMin", 30))
        except Exception:
            s.cal_reminder_min = 30
        # 구버전 설정 파일에는 이 키가 없다 → 기본 3개월.
        # 이 파일은 Drive 로 다른 PC 에도 전파되므로 없는 키에 절대 터지면 안 된다.
        try:
            s.expiry_months = max(0, min(24, int(o.get("expiryMonths", 3))))
        except Exception:
            s.expiry_months = 3
        # 주간 요약도 구버전 파일엔 없는 키다 → 기본 금요일, 켜짐
        s.weekly_on = bool(o.get("weeklyOn", True))
        try:
            s.weekly_day = max(0, min(6, int(o.get("weeklyDay", 4))))
        except Exception:
            s.weekly_day = 4
        s.weekly_shown = str(o.get("weeklyShown", "") or "")
        s.sheet_on = bool(o.get("sheetOn", False))
        s.sheet_id = o.get("sheetId", config.DEF_SHEET_ID) or config.DEF_SHEET_ID
        s.sheet_name = o.get("sheetName", config.DEF_SHEET_NAME) or config.DEF_SHEET_NAME
        s.files_dir = o.get("filesDir", "") or ""
        s.drive_api_on = bool(o.get("driveApiOn", True))
        s.files_drive_folder = (o.get("filesDriveFolder", "") or ""
                                or drive_path.CUSTOMER_DIR)
        s.sheet_at = str(o.get("sheetAt", "") or "")
        s.folder_at = str(o.get("folderAt", "") or "")
        s.otp_on = bool(o.get("otpEnabled", True))          # 옛 "otpOn"(v1.31.0 의 기본 꺼짐)은 보지 않는다
        s.otp_sheet, s.otp_tab = otp_where(o.get("otpSheet"), o.get("otpTab"))
        s.otp_copy = bool(o.get("otpCopy", True))
        s.otp_clean = bool(o.get("otpClean", True))
        s.sheet_backup = bool(o.get("sheetBackup", True))
        s.sheet_backups = [x for x in (o.get("sheetBackups") or []) if isinstance(x, dict) and x.get("id")]
        s.branch_cal = str(o.get("branchCal", config.DEF_BRANCH_CAL) or "").strip()
        s.promo_sheet, s.promo_tab = promo_where(o.get("promoSheet"), o.get("promoTab"))
        s.tab_order = [str(x) for x in (o.get("tabOrder") or [])]
        s.side_collapsed = bool(o.get("sideCollapsed", False))
        s.news_doc = str(o.get("newsDoc", config.DEF_NEWS_DOC) or "")
        cv = o.get("custView")
        s.cust_view = cv if cv in ("board", "renew") else "list"
        try:
            s.renew_months = max(1, min(24, int(o.get("renewMonths", 4) or 4)))
        except Exception:
            s.renew_months = 4
        try:
            s.cust_font = max(8, min(16, int(o.get("custFont", 10) or 10)))
        except (TypeError, ValueError):
            s.cust_font = 10
        s.monthly_on = bool(o.get("monthlyOn", True))
        s.monthly_last = str(o.get("monthlyLast") or "")
        favs = o.get("kbFavs")
        s.kb_favs = [str(x) for x in favs if str(x).strip()] if isinstance(favs, list) else []
        # 공용 파일에 적는 모습으로(PC 전용 칸은 공용 값) — save 가 견준다
        s._base = {"path": str(path), "j": {**s.to_json(), **s._shared_pc}}
        return s

    # ------------------------------------------------------------ 저장(v1.82 — 칸마다 바꾼 때)
    # 예전엔 메뉴를 접거나 탭 순서만 바꿔도 파일 전체를 다시 써서, 아직 받지 않은 다른 PC 의 변경(안내 멘트 ·
    # 만기 개월 …)을 이 PC 의 옛 값이 '더 최신' 으로 덮었다. 이제
    #   · 이 화면에서 바꾼 칸만 쓴다(그사이 동기화로 들어온 다른 칸은 파일 값을 지킨다),
    #   · 바꾼 칸마다 때를 keyAt 에 적는다 — 합칠 때 칸마다 나중에 바꾼 쪽이 이긴다(sync.merge_cfg),
    #   · 달라진 것이 없으면 파일을 다시 쓰지 않는다,
    #   · 이 판이 모르는 칸(더 새 판이 적은 것)은 그대로 둔다.
    KEY_AT = "keyAt"
    DEAD_KEYS = ("autoRules",)          # 없앤 기능의 칸 — 지우고, autoOn 은 늘 '끔' 으로(옛 판이 다시 켜지 않게)

    @classmethod
    def _read_raw(cls, path: Path):
        """설정 파일 그대로 → dict | None(없거나 깨짐)."""
        try:
            o = json.loads(_read_text(path))
        except FileNotFoundError:
            return None
        except ValueError:
            return None
        return o if isinstance(o, dict) else None        # (그 밖의 읽기 실패는 그대로 — save 가 쓰지 않는다)

    def _merge_save(self, path: Path, j: dict):
        """적을 내용(dict) 또는 None(달라진 것이 없다). j = 공용 파일에 적을 이 화면의 값."""
        disk = self._read_raw(path)
        mine = self._base.get("j") if self._base.get("path") == str(path) else None
        now = _sync_now()
        if disk is None:
            # 새 파일 — 기본값과 다른 칸만 '바꾼 때' 를 적는다(새 PC 의 기본값이 계정 설정을 덮지 않게)
            dflt = AppSettings().to_json()
            out = dict(j)
            out[self.KEY_AT] = {k: now for k, v in j.items() if v != dflt.get(k)}
            return out
        at = disk.get(self.KEY_AT)
        at = {str(k): str(v) for k, v in at.items() if v} if isinstance(at, dict) else {}
        out = {k: v for k, v in disk.items() if k not in self.DEAD_KEYS}
        changed = out.get("autoOn", False) is not False
        out["autoOn"] = False
        for k, v in j.items():
            if mine is not None and v == mine.get(k):
                if k not in disk:
                    out[k] = v                   # 파일에 아직 없던 칸 — 채우기만(바꾼 것이 아니다)
                continue
            if k in disk and disk[k] == v:
                continue                         # 이미 같은 값
            out[k] = v
            at[k] = now
            changed = True
        if not changed:
            return None
        out[self.KEY_AT] = at
        return out

    def save(self, path: Path) -> None:
        j = self.to_json()
        if Path(path).name == "plan_cfg.json":
            shared = dict(getattr(self, "_shared_pc", None) or {})
            pc = self._read_pc(path) or {}
            before = dict(pc)
            for k in self.PC_KEYS:
                v = j.get(k)
                if k in pc or (k in shared and v != shared[k]):
                    pc[k] = v                    # 이 PC 의 값 — pc_cfg.json 에만
                    if k in shared:
                        j[k] = shared[k]         # 공용 파일은 그대로
            if pc != before or not self._pc_path(path).exists():
                self._write_pc(path, pc)
            self._shared_pc = {k: j[k] for k in self.PC_KEYS if k in j}
        try:
            out = self._merge_save(Path(path), j)
            if out is not None:
                config.atomic_write(path, json.dumps(out, ensure_ascii=False, indent=2))
            self._base = {"path": str(path), "j": dict(j)}
        except Exception:
            pass


class TaskAlarmStore:
    """task id -> TaskAlarm 매핑을 관리."""

    def __init__(self, path: Path):
        self.path = path
        self.items: list[TaskAlarm] = load_list(path, TaskAlarm)

    def find(self, task_id: str) -> Optional[TaskAlarm]:
        if not task_id:
            return None
        for a in self.items:
            if a.google_id == task_id:
                return a
        return None

    def ensure(self, task_id: str) -> TaskAlarm:
        a = self.find(task_id)
        if a is None:
            a = TaskAlarm(google_id=task_id)
            self.items.append(a)
        return a

    def save(self) -> None:
        save_list(self.path, [a for a in self.items if a.google_id])
