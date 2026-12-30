"""백업 / 복원 창.

앱은 하루 한 번 계정 폴더의 데이터 파일을 `backup/` 에 복사해 둔다.
지금까지는 그걸 되돌릴 화면이 없어서, 실수로 지운 할일이나 잘못 덮어쓴 설정을
탐색기에서 손으로 옮겨야 했다. 이 창이 그 일을 대신한다.

백업 파일 이름은 `20260820_134501_todos.json` 처럼 **시각 + 원래 이름** 이다.
그래서 시각별로 묶으면 그대로 '복원 시점' 이 된다.

v1.67.0 — 복원을 고쳤다.
  · **고른 것만 되살리기**: 시점을 고르면 지금과 다른 항목(지운 할일 · 바뀐 알람 · 인사말 · 내 메모 등)만
    보여 주고, 체크한 것만 되살린다. 나머지는 지금 그대로.
  · 되살린 항목은 '지금 고침' 으로 적고 지운 표식을 지운다 — 예전엔 지운 인사말 · 메모를 되살려도
    지운 표식이 남아 다음 동기화에 다시 사라졌다.
  · **전체 복원**도 같은 방법으로 적어, 다른 PC 와 합쳐질 때 되돌린 모습이 그대로 남는다.
  · **구글 드라이브 기록**: 드라이브가 동기화 파일의 옛 판을 약 30일 남긴다. 다른 PC(고장 난 PC 포함)에서
    올린 시점으로도 되살릴 수 있다.
  · 어느 쪽이든 되살리기 직전 모습을 먼저 백업한다(되돌리기의 되돌리기).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication, QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMessageBox,
    QPushButton, QSplitter, QVBoxLayout, QWidget,
)

import json

from . import config, itemsync, sync, theme, tombs

# 복원 직전에 남기는 자동 백업의 표시. 시각 뒤에 붙여 목록에서 구분한다.
BEFORE_MARK = "-복원전"


def backup_dir() -> Path:
    d = config.data_dir() / "backup"
    d.mkdir(parents=True, exist_ok=True)
    return d


def make_backup(mark: str = "") -> str:
    """지금 상태를 백업하고 그 시각(stamp)을 돌려준다.

    담는 파일은 `sync._FILES` 하나만 본다 — 동기화 대상과 백업 대상이 어긋나면
    새 기능을 넣을 때마다 한쪽을 빠뜨리게 된다.
    """
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S") + (mark or "")
    d = backup_dir()
    src_dir = config.data_dir()
    for name in sync._FILES:
        src = src_dir / name
        if not src.exists():
            continue
        try:
            shutil.copyfile(src, d / f"{stamp}_{name}")
        except Exception:
            pass            # 한 파일이 실패해도 나머지는 남긴다
    return stamp


def _split(fname: str) -> tuple:
    """'20260820_134501_todos.json' → ('20260820_134501', 'todos.json').

    파일명을 앞에서 자르지 않고 **아는 이름으로 뒤에서** 맞춘다.
    시각 뒤에 표시(-복원전)가 붙어도 그대로 갈린다.
    """
    for name in sync._FILES:
        tail = "_" + name
        if fname.endswith(tail) and len(fname) > len(tail):
            return fname[: -len(tail)], name
    return "", ""


def list_points() -> list:
    """[(stamp, 표시문구, [(파일이름, 경로)])] — 최근 순."""
    groups: dict = {}
    for p in backup_dir().glob("*.json"):
        stamp, name = _split(p.name)
        if not stamp:
            continue
        groups.setdefault(stamp, []).append((name, p))
    out = []
    for stamp in sorted(groups, reverse=True):
        files = sorted(groups[stamp])
        out.append((stamp, _label(stamp, len(files)), files))
    return out


def _label(stamp: str, count: int) -> str:
    mark = ""
    base = stamp
    if base.endswith(BEFORE_MARK):
        base, mark = base[: -len(BEFORE_MARK)], "  · 복원 직전 자동 백업"
    try:
        t = datetime.strptime(base, "%Y%m%d_%H%M%S")
        when = t.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        when = base
    return f"{when}   (파일 {count}개){mark}"


# ---------------------------------------------------------------- 시점의 파일 글
# 파일 이름 → 사람이 읽는 이름(되살리기 목록에 쓴다)
NAMES = {"todos.json": "할일", "pcalarms.json": "PC 알람", "taskalarms.json": "구글 할일 알람",
         "plan_cfg.json": "설정", "followups.json": "팔로업 기록", "ment_copied.json": "멘트 복사 기록",
         "customer_notes.json": "고객 메모", "terms_presets.json": "조건 모음", "commission_rates.json": "수당율",
         "greetings.json": "인사말", "kb_shared.json": "공통 자료", "kb_mine.json": "내 메모",
         "customer_docs.json": "서류 체크", "deliver_events.json": "출고 일정 기록", "renewals.json": "재계약 상태"}
# 목록에 내놓지 않는 파일(사람이 고를 일이 없는 내부 기록)
_HIDDEN = {tombs.FILE, "auto_done.json"}


def local_texts(files: list) -> dict:
    """로컬 백업 시점의 [(이름, 경로)] → {이름: 글}."""
    out = {}
    for name, path in files:
        try:
            out[name] = Path(path).read_text(encoding="utf-8")
        except Exception:
            pass
    return out


def drive_points(auth) -> list:
    """구글 드라이브에 남은 동기화 파일의 옛 판들 → [(표시, 파일 id, 기록 id)] 최근 순."""
    from . import google_client
    fid = google_client.drive_find(auth, sync.SYNC_FILE)
    if not fid:
        return []
    out = []
    for r in reversed(google_client.drive_revisions(auth, fid)):
        when = str(r.get("modifiedTime") or "")
        try:
            t = datetime.strptime(when[:19], "%Y-%m-%dT%H:%M:%S")
            from datetime import timezone
            when = t.replace(tzinfo=timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            pass
        out.append((f"{when}   (구글 드라이브 기록 — 다른 PC 포함)", fid, r["id"]))
    return out


def drive_texts(auth, fid: str, rev_id: str) -> dict:
    from . import google_client
    try:
        b = json.loads(google_client.drive_read_revision(auth, fid, rev_id))
    except ValueError:
        return {}
    files = (b or {}).get("files") or {}
    return {n: t for n, t in files.items() if n in sync._FILES and str(t or "").strip()}


# ---------------------------------------------------------------- 무엇이 다른가
def _items(name: str, text: str) -> list:
    try:
        arr = json.loads(text) if str(text or "").strip() else []
    except ValueError:
        return []
    if not isinstance(arr, list):
        return []
    if name in itemsync.ITEM_FILES:
        return itemsync.legacy_ids(name, arr)
    return [d for d in arr if isinstance(d, dict)]


def _key(name: str, d: dict) -> str:
    return str(d.get(tombs.KEYS[name]) or "").strip() if isinstance(d, dict) else ""


def item_label(name: str, d: dict) -> str:
    if name == "todos.json":
        when = "반복 " + "".join(config.DAY_NAMES[int(c)] for c in str(d.get("weekdays") or "") if c in "1234567") \
            if d.get("repeats") else str(d.get("date") or "")
        return f"{d.get('title') or '(제목 없음)'} · {when} {d.get('time') or ''}".strip()
    if name == "pcalarms.json":
        return f"{d.get('title') or '알람'} · {d.get('time') or ''}"
    if name == "taskalarms.json":
        return f"{d.get('time') or ''} {str(d.get('ment') or '')[:20]}".strip() or str(d.get("id") or "")
    return _key(name, d)


def _live(name: str) -> str:
    try:
        return config.data_file(name).read_text(encoding="utf-8")
    except Exception:
        return ""


def changes(texts: dict) -> list:
    """시점의 글 → 지금과 다른 것 [{file, key, label, kind}].

    항목으로 나눌 수 있는 파일(할일 · 알람 · 인사말 · 내 메모)은 항목마다 —
      kind = "gone"(지금은 없음) · "diff"(내용이 다름).
    나머지 파일은 통째로(kind = "file")."""
    out = []
    for name in sync._FILES:
        if name in _HIDDEN or name not in texts:
            continue
        txt = texts[name]
        if name in tombs.KEYS:
            cur = {_key(name, d): d for d in _items(name, _live(name)) if _key(name, d)}
            for d in _items(name, txt):
                k = _key(name, d)
                if not k:
                    continue
                c = cur.get(k)
                if c is None:
                    out.append({"file": name, "key": k, "label": item_label(name, d), "kind": "gone"})
                elif itemsync._body(c) != itemsync._body(d):
                    out.append({"file": name, "key": k, "label": item_label(name, d), "kind": "diff"})
        else:
            if name in _GATHER:
                same = _gather(name, txt) is None        # 되살릴 것이 없다
            else:
                try:
                    same = json.loads(txt) == json.loads(_live(name) or "null")
                except ValueError:
                    same = txt == _live(name)
            if not same:
                out.append({"file": name, "key": "", "label": "파일 전체", "kind": "file"})
    return out


# ---------------------------------------------------------------- 되살리기
def _write(name: str, data) -> None:
    text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=2)
    config.atomic_write(config.data_file(name), text)     # 시각은 '지금' — 동기화가 다른 PC 로 퍼뜨린다


# 동기화가 항목마다 합치는 파일(고객 메모 · 재계약 · 보냄 기록 · 조건 모음 · 설정) — v1.82
# 옛 파일을 통째로 써 두면 다음 동기화가 다른 PC 것과 합치며 도로 원래대로 돌렸다(지운 표식 · 더 늦은 때가 이겨서).
# 그래서 시점에 있던 것을 '지금 되살린 것' 으로 적는다. 그 뒤에 새로 생긴 것은 지우지 않는다.
_GATHER = {"customer_notes.json", "renewals.json", "ment_copied.json", "followups.json", "terms_presets.json",
           "plan_cfg.json"}


def _gather(name: str, txt: str):
    """시점의 글을 지금 것에 되살린 새 내용 | None(이미 다 있다)."""
    try:
        point = json.loads(txt) if str(txt or "").strip() else None
    except ValueError:
        return None
    try:
        cur = json.loads(_live(name) or "null")
    except ValueError:
        cur = None
    if name in ("ment_copied.json", "followups.json"):
        if not isinstance(point, list):
            return None
        out = sync._merge_set(point, cur if isinstance(cur, list) else [])
        return None if isinstance(cur, list) and set(out) == {str(x) for x in cur} else out
    if not isinstance(point, dict):
        return None
    cur = cur if isinstance(cur, dict) else {}
    ts = itemsync.now()
    if name == "customer_notes.json":
        from . import customer_history
        out = dict(cur)
        for uid, notes in point.items():
            if isinstance(notes, list):
                got = customer_history.revive_notes(cur.get(uid) if isinstance(cur.get(uid), list) else [], notes)
                if got:
                    out[uid] = got
    elif name == "renewals.json":
        def body(d):
            return {k: v for k, v in d.items() if k != "at"} if isinstance(d, dict) else d
        out = dict(cur)
        for k, d in point.items():
            if k not in cur or body(cur[k]) != body(d):
                out[k] = {**d, "at": ts} if isinstance(d, dict) else d
    elif name == "terms_presets.json":
        out = sync._merge_dictlist(cur, point)
    else:                                              # 설정 — 달라지는 칸마다 바꾼 때를 지금으로
        out = dict(cur)
        at = dict(cur.get(sync.KEY_AT) or {}) if isinstance(cur.get(sync.KEY_AT), dict) else {}
        skip = {sync.KEY_AT, "monthlyLast", "weeklyShown", "sheetAt", "folderAt"}
        diff = [k for k, v in point.items() if k not in skip and cur.get(k) != v]
        for k in diff:
            out[k] = point[k]
            at[k] = ts
        for stamp, keys, _f in sync._CFG_GROUPS:
            if stamp and any(k in diff for k in keys):
                out[stamp] = ts[:19] + "Z"             # 시트 · 서류 폴더는 묶음의 '바꾼 때'(계정 설정도 이 값을 본다)
        if diff:
            out[sync.KEY_AT] = at
    return None if out == cur else out


def _bring_file(name: str, txt: str) -> None:
    """파일 하나를 시점의 것으로."""
    if name in _GATHER:
        out = _gather(name, txt)
        if out is not None:
            _write(name, out)
    else:
        _write(name, txt)


def _bring_back(name: str, point: list, keys, full: bool) -> list:
    """항목 파일 하나를 되살린 새 목록 + 지운 표식 정리. keys=None 이면 시점의 모든 항목."""
    cur = _items(name, _live(name))
    cur_by = {_key(name, d): d for d in cur if _key(name, d)}
    pt_by = {_key(name, d): d for d in point if _key(name, d)}
    want = set(pt_by) if keys is None else {k for k in keys if k in pt_by}
    ts = itemsync.now()

    def revived(k):
        d = pt_by[k]
        c = cur_by.get(k)
        if c is not None and itemsync._body(c) == itemsync._body(d):
            return c                                  # 지금과 같다 — 그대로
        nd = dict(d)
        nd["at"] = ts                                 # '지금 고침' — 다른 PC 의 옛 판을 이긴다
        return nd

    if full:
        out, seen = [], set()
        for d in point:
            k = _key(name, d)
            if not k:
                out.append(d)
            elif k not in seen:
                seen.add(k)
                out.append(revived(k))
        gone = [k for k in cur_by if k not in pt_by]
    else:
        out, placed = [], set()
        for d in cur:
            k = _key(name, d)
            if k in want:
                out.append(revived(k))
                placed.add(k)
            else:
                out.append(d)
        out += [revived(k) for k in pt_by if k in want and k not in placed]
        gone = []
    t = tombs.load()
    dead = t.setdefault(name, {})
    for k in want:
        dead.pop(k, None)                             # 되살린 것 — 지운 표식을 지운다
    for k in gone:
        dead[k] = ts                                  # 전체 복원으로 빠지는 것 — 다른 PC 에서도 빠지게
    if not dead:
        t.pop(name, None)
    tombs.save(t)
    itemsync.forget(config.data_file(name))           # 화면이 다시 읽게(reload_data)
    return out


def restore_pick(texts: dict, picks: list) -> tuple:
    """고른 것만 되살린다. picks = changes() 의 항목들. → (되살린 수, 실패한 이름들)"""
    by_file: dict = {}
    for c in picks:
        by_file.setdefault(c["file"], []).append(c)
    okc, bad = 0, []
    for name, cs in by_file.items():
        try:
            if name in tombs.KEYS:
                _write(name, _bring_back(name, _items(name, texts[name]), [c["key"] for c in cs], full=False))
                okc += len(cs)
            else:
                _bring_file(name, texts[name])
                okc += 1
        except Exception:
            bad.append(NAMES.get(name, name))
    return okc, bad


def restore_texts(texts: dict) -> tuple:
    """시점 전체로 되돌린다(시점에 든 파일만). → (파일 수, 실패한 이름들)"""
    okc, bad = 0, []
    for name, txt in texts.items():
        if name not in sync._FILES or name == tombs.FILE:
            continue                  # 지운 표식은 아래에서 항목마다 맞춘다(통째로 옛것을 쓰면 남의 지움이 되살아난다)
        try:
            if name in tombs.KEYS:
                _write(name, _bring_back(name, _items(name, txt), None, full=True))
            else:
                _bring_file(name, txt)
            okc += 1
        except Exception:
            bad.append(name)
    return okc, bad


def restore(files: list) -> tuple:
    """로컬 백업 파일들로 시점 전체를 되돌린다(예전 이름 그대로). (성공 수, 실패한 이름들)"""
    return restore_texts(local_texts(files))


class BackupDialog(QDialog):
    """복원 시점을 고르고 — 고른 것만 또는 전체를 — 되살리는 창."""

    def __init__(self, parent=None, on_restored=None, auth=None):
        super().__init__(parent)
        self.setWindowTitle("백업 / 복원")
        self.resize(820, 560)
        self._on_restored = on_restored
        self._auth = auth
        self._drive: list = []          # [(표시, fid, rev)]
        self._texts_cache: dict = {}
        self._changes: list = []

        root = QVBoxLayout(self)
        self.lbl_head = QLabel(
            "데이터가 매일 자동으로 백업됩니다. 왼쪽에서 시점을 고르면 오른쪽에 지금과 다른 것이 나옵니다.")
        self.lbl_head.setWordWrap(True)
        root.addWidget(self.lbl_head)

        split = QSplitter(Qt.Horizontal)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.addWidget(QLabel("복원 시점"))
        self.lst = QListWidget()
        self.lst.currentRowChanged.connect(self._on_point)
        lv.addWidget(self.lst, 1)
        self.btn_drive = QPushButton("구글 드라이브 기록도 보기")
        self.btn_drive.setToolTip("드라이브가 남긴 동기화 파일의 옛 판(약 30일) — 다른 PC 에서 올린 시점 포함")
        self.btn_drive.clicked.connect(self._load_drive)
        self.btn_drive.setEnabled(auth is not None)
        lv.addWidget(self.btn_drive)
        split.addWidget(left)
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        self.lbl_items = QLabel("이 시점과 지금이 다른 것 — 되살릴 것을 체크하세요")
        rv.addWidget(self.lbl_items)
        self.lst_items = QListWidget()
        rv.addWidget(self.lst_items, 1)
        split.addWidget(right)
        split.setSizes([320, 500])
        root.addWidget(split, 1)

        self.lbl_warn = QLabel(
            "· [고른 것만 되살리기] 는 체크한 것만 되살리고 나머지는 지금 그대로 둡니다.\n"
            "· [이 시점 전체로 복원] 은 그 시점에 든 파일을 모두 그때로 되돌립니다"
            "(고객 메모 · 재계약 · 보냄 기록은 그 뒤에 적은 것도 남깁니다).\n"
            "· 어느 쪽이든 직전 상태를 먼저 자동 백업하므로 다시 되돌릴 수 있습니다.\n"
            "⚠ 되살린 내용은 잠시 뒤 구글 드라이브로 올라가 다른 PC · 폰에도 반영됩니다.")
        self.lbl_warn.setWordWrap(True)
        root.addWidget(self.lbl_warn)

        row = QHBoxLayout()
        self.btn_now = QPushButton("지금 백업")
        self.btn_now.clicked.connect(self._backup_now)
        self.btn_open = QPushButton("백업 폴더 열기")
        self.btn_open.clicked.connect(self._open_folder)
        self.btn_pick = QPushButton("고른 것만 되살리기")
        self.btn_pick.clicked.connect(self._restore_pick)
        self.btn_restore = QPushButton("이 시점 전체로 복원")
        self.btn_restore.clicked.connect(self._restore)
        self.btn_close = QPushButton("닫기")
        self.btn_close.clicked.connect(self.accept)
        row.addWidget(self.btn_now)
        row.addWidget(self.btn_open)
        row.addStretch()
        row.addWidget(self.btn_pick)
        row.addWidget(self.btn_restore)
        row.addWidget(self.btn_close)
        root.addLayout(row)

        self._reload()
        self.apply_theme()

    # ------------------------------------------------------------ 목록
    def _reload(self):
        self._points = list_points()
        self._texts_cache = {}
        self.lst.blockSignals(True)
        self.lst.clear()
        for _stamp, label, _files in self._points:
            self.lst.addItem(QListWidgetItem(label))
        for label, _fid, _rev in self._drive:
            self.lst.addItem(QListWidgetItem(label))
        self.lst.blockSignals(False)
        has = bool(self._points or self._drive)
        self.btn_restore.setEnabled(has)
        self.btn_pick.setEnabled(has)
        if has:
            self.lst.setCurrentRow(0)
            self._on_point(0)
        else:
            self.lst.addItem("아직 백업이 없습니다. [지금 백업] 을 눌러 하나 만들어 두세요.")
            self.lst_items.clear()

    def _sel(self):
        i = self.lst.currentRow()
        n = len(self._points)
        if 0 <= i < n:
            return self._points[i]
        if n <= i < n + len(self._drive):
            label, fid, rev = self._drive[i - n]
            return (rev, label, ("drive", fid, rev))
        return None

    def _texts(self, got) -> dict:
        stamp, _label, files = got
        if stamp in self._texts_cache:
            return self._texts_cache[stamp]
        if isinstance(files, tuple) and files and files[0] == "drive":
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                t = drive_texts(self._auth, files[1], files[2])
            finally:
                QApplication.restoreOverrideCursor()
        else:
            t = local_texts(files)
        self._texts_cache[stamp] = t
        return t

    def _on_point(self, _row=None):
        self.lst_items.clear()
        got = self._sel()
        if not got:
            return
        try:
            self._changes = changes(self._texts(got))
        except Exception as e:
            self._changes = []
            self.lst_items.addItem(f"이 시점을 읽지 못했습니다: {str(e).splitlines()[0][:120]}")
            return
        if not self._changes:
            self.lst_items.addItem("지금과 다른 것이 없습니다.")
            return
        mark = {"gone": "지금은 없음", "diff": "내용이 다름", "file": "지금과 다름"}
        for c in self._changes:
            it = QListWidgetItem(f"[{NAMES.get(c['file'], c['file'])}] {c['label']} — {mark[c['kind']]}")
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Unchecked)
            it.setData(Qt.UserRole, c)
            self.lst_items.addItem(it)

    def _load_drive(self):
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self._drive = drive_points(self._auth)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, config.APP_NAME, "구글 드라이브 기록을 받지 못했습니다:\n" + str(e)[:300])
            return
        QApplication.restoreOverrideCursor()
        self.btn_drive.setEnabled(False)
        self.btn_drive.setText(f"구글 드라이브 기록 {len(self._drive)}개를 아래에 더했습니다")
        self._reload()

    def picked(self) -> list:
        out = []
        for i in range(self.lst_items.count()):
            it = self.lst_items.item(i)
            c = it.data(Qt.UserRole)
            if c and it.checkState() == Qt.Checked:
                out.append(c)
        return out

    # ------------------------------------------------------------ 동작
    def _backup_now(self):
        try:
            make_backup()
        except Exception as e:
            QMessageBox.warning(self, config.APP_NAME, "백업 실패:\n" + str(e))
            return
        self._reload()
        self.lbl_head.setText("백업했습니다. 되돌릴 시점을 고르세요.")

    def _open_folder(self):
        d = str(backup_dir())
        try:
            if sys.platform == "win32":
                os.startfile(d)                      # noqa: S606
            elif sys.platform == "darwin":
                subprocess.Popen(["open", d])
            else:
                subprocess.Popen(["xdg-open", d])
        except Exception:
            QMessageBox.information(self, config.APP_NAME, "백업 폴더:\n" + d)

    def _done(self, okc: int, bad: list, what: str):
        self._reload()
        if callable(self._on_restored):
            try:
                self._on_restored()
            except Exception:
                pass
        if bad:
            QMessageBox.warning(self, config.APP_NAME,
                                f"{okc}{what} 되살렸습니다.\n되살리지 못한 것:\n" + "\n".join("  · " + b for b in bad))
        else:
            QMessageBox.information(self, config.APP_NAME, f"{okc}{what} 되살렸습니다.\n화면에 바로 반영됩니다.\n\n"
                                    + self._spread_text())

    def _spread_text(self) -> str:
        """되살린 것이 어디까지 가는지 한 줄(v1.82)."""
        try:
            on = self._auth is not None and self._auth.is_connected()
        except Exception:
            on = False
        return ("잠시 뒤 같은 계정을 쓰는 다른 PC 와 폰에도 같은 내용으로 바뀝니다." if on else
                "구글에 연결되면 같은 계정을 쓰는 다른 PC 와 폰에도 같은 내용으로 바뀝니다.")

    def _restore_pick(self):
        got = self._sel()
        picks = self.picked()
        if not got or not picks:
            QMessageBox.information(self, config.APP_NAME, "오른쪽 목록에서 되살릴 것을 체크하세요.")
            return
        names = "\n".join(f"  · [{NAMES.get(c['file'], c['file'])}] {c['label']}" for c in picks[:15])
        more = f"\n  … 외 {len(picks) - 15}개" if len(picks) > 15 else ""
        if QMessageBox.question(self, config.APP_NAME,
                                f"체크한 {len(picks)}개를 되살릴까요?\n\n{names}{more}\n\n"
                                "나머지는 지금 그대로 둡니다. 지금 상태는 '복원 직전 자동 백업' 으로 남습니다."
                                ) != QMessageBox.Yes:
            return
        texts = self._texts(got)
        try:
            make_backup(BEFORE_MARK)
        except Exception:
            pass
        okc, bad = restore_pick(texts, picks)
        self._done(okc, bad, "개를")

    def _restore(self):
        got = self._sel()
        if not got:
            return
        _stamp, label, _files = got
        texts = self._texts(got)
        names = "\n".join("  · " + NAMES.get(n, n) for n in texts if n not in _HIDDEN)
        if QMessageBox.question(
                self, config.APP_NAME,
                f"{label}\n\n이 시점 전체로 되돌릴까요?\n\n되돌릴 것:\n{names}\n\n"
                "그 뒤에 새로 생긴 할일 · 알람 · 인사말 · 내 메모는 빠집니다.\n"
                "지금 상태는 '복원 직전 자동 백업' 으로 남습니다."
        ) != QMessageBox.Yes:
            return
        try:
            make_backup(BEFORE_MARK)     # 되돌리기의 되돌리기
        except Exception:
            pass                          # 자동 백업 실패로 복원을 막지는 않는다
        okc, bad = restore_texts(texts)
        self._done(okc, bad, "개 파일을")

    # ------------------------------------------------------------ 테마
    def apply_theme(self):
        self.lbl_warn.setStyleSheet(f"color:{theme.c('subtext')};")
