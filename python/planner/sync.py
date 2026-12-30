"""다중 PC 동기화 — Drive appDataFolder 에 계정별 데이터 번들 저장.

한 사람이 사무실 PC 와 집 PC 를 번갈아 쓰는 것을 전제로 한다.

**파일마다 따로 판단한다.** 예전엔 묶음 전체를 시각 하나로 비교해서, 한쪽 PC 에서
할일 하나만 고쳐도 멘트·자료·고객메모까지 그 PC 것으로 올라갔다. 다른 PC 에서
고친 멘트가 그 순간 사라졌다. 이제 파일별로 더 최신인 쪽을 고른다.

**올릴 때도 먼저 합친다.** 예전 push 는 이 PC 의 파일을 그대로 덮어썼다. 그 사이
다른 PC 가 올린 파일이 있으면 지워졌다. 이제 원격을 읽어 합친 결과를 올린다.

**목록은 항목 단위로 합친다.** 멘트 문구처럼 양쪽에서 각각 채널을 더한 경우,
파일 단위로 고르면 한쪽 것이 통째로 사라진다. 이름이 다르면 둘 다 남기고,
같으면 파일이 더 최신인 쪽을 쓴다.

시각은 **디스크의 수정시각(mtime)** 을 그대로 쓴다. 받아 쓴 파일은 mtime 을 보낸
쪽 시각으로 되돌린다 — 안 그러면 받은 PC 가 '내 것이 더 최신' 이라 여겨 되돌려
보내고, 두 PC 가 서로 밀어내는 핑퐁이 된다.
"""

from __future__ import annotations

import datetime
import json
import os

import uuid

from . import config, google_client, tombs

SYNC_FILE = "planner_sync.json"
_FILES = ["todos.json", "pcalarms.json", "taskalarms.json", "plan_cfg.json",
          "followups.json", "ment_copied.json", "customer_notes.json",
          "terms_presets.json", "commission_rates.json", "greetings.json",
          "kb_shared.json", "kb_mine.json", "customer_docs.json",
          "deliver_events.json", tombs.FILE, "auto_done.json", "renewals.json"]

# 항목 단위로 합치는 파일 → (모양, 열쇠)
#   list    : [{...}]        열쇠 값이 같으면 한 건으로 본다
#   dictlist: {키: [...]}    키별로 목록을 합친다
#   set     : [문자열]       합집합 (지워지면 안 되는 기록)
#   tomb    : 지운 표식 {파일: {열쇠: 시각}} — 합집합, 같은 열쇠면 늦은 시각(tombs.py)
#   keyed   : {열쇠: {..., "at": 시각}} — 합집합, 같은 열쇠면 at 이 늦은 쪽(만기 재계약 상태, v1.26)
#             auto_done.json(자동 규칙 기록)은 기능을 없앤 뒤(v1.28)에도 주고받는다 — 아직 옛 판인 PC 가
#             같은 할일을 다시 만들지 않고, 그 PC 가 만든 것도 거둘 수 있게(autorule_cleanup).
# 여기 없는 파일은 파일 단위로 최신인 쪽을 그대로 쓴다.
# 서류체크를 넣지 않은 이유: 완료·삭제가 정상 동작이라 합치면 지운 것이 되살아난다.
# (할일 · 알람도 예전엔 같은 까닭으로 뺐다 — v1.66.0 부터 지운 표식과 함께 항목 단위로 합친다)
# list 로 합치는 인사말·내 메모는 지운 표식(deleted.json)으로 지운 것을 빼고 남긴다(v1.26).
_MERGE = {
    "greetings.json": ("list", "name"),
    "kb_mine.json": ("list", "title"),
    "terms_presets.json": ("dictlist", None),
    "customer_notes.json": ("dictlist", None),
    "ment_copied.json": ("set", None),
    "followups.json": ("set", None),
    tombs.FILE: ("tomb", None),
    "auto_done.json": ("keyed", None),
    "renewals.json": ("keyed", None),
    "plan_cfg.json": ("cfg", None),
    # 할일 · PC 알람 · 할일 알람 — 항목 단위(v1.66.0, itemsync). 지운 것은 deleted.json 으로 뺀다
    "todos.json": ("items", None),
    "pcalarms.json": ("items", None),
    "taskalarms.json": ("items", None),
}

# 설정(plan_cfg.json) — 파일은 최신 쪽을 쓰되, **정해 둔 칸을 빈 값이 덮지 못하게** 묶음별로 고른다(v1.32.1).
#   지점장: "직원 아이디로 로그인하면 시트·탭·서류 폴더가 PC 를 켤 때마다 초기화된다."
#   새 PC·지운 PC 에서 로그인하기 전에 만들어진 기본 설정 파일이 '더 최신' 으로 보여, 구글 계정에
#   있던 설정을 받지 않고 오히려 기본값으로 덮어 올렸다. 이제 묶음마다
#     · 양쪽에 바꾼 때(at)가 있으면 나중 것,
#     · 아니면 최신 쪽이 비어 있고 다른 쪽에 값이 있을 때 값이 있는 쪽.
#   (일부러 지우면 설정 창이 바꾼 때를 적으므로 '지운 것' 이 이긴다.)
_CFG_GROUPS = (
    ("sheetAt", ("sheetOn", "sheetId", "sheetName", "sheetAt"), lambda o: bool(str(o.get("sheetId") or "").strip())),
    ("folderAt", ("filesDir", "driveApiOn", "filesDriveFolder", "folderAt"),
     lambda o: bool(str(o.get("filesDir") or "").strip())
     or str(o.get("filesDriveFolder") or "").strip() not in ("", "고객정보")),
    ("", ("branchCal",), lambda o: bool(str(o.get("branchCal") or "").strip())),
)


KEY_AT = "keyAt"             # 설정 칸마다 바꾼 때(v1.82, models.AppSettings.save)
_DEFAULT_CFG: dict = {}


def _default_cfg() -> dict:
    """설정 기본값 — '아직 정하지 않은 칸' 을 알아보려고."""
    if not _DEFAULT_CFG:
        from .models import AppSettings
        _DEFAULT_CFG.update(AppSettings().to_json())
    return _DEFAULT_CFG


def merge_cfg(new: dict, old: dict) -> dict:
    """설정 두 판 → 합친 것(new = 파일이 더 최신인 쪽). 계산만 한다.

    v1.82 — 칸마다 고른다. 예전엔 파일째 최신 쪽을 써서, 메뉴를 접기만 한 PC 의 옛 안내 멘트가 다른 PC 에서
    방금 고친 멘트를 덮었다.
      · 바꾼 때(keyAt)가 있는 쪽이 이긴다. 둘 다 있으면 나중 것.
      · 둘 다 없으면(옛 판이 쓴 것) 최신 파일 쪽 — 단, 그쪽이 기본값 그대로면 정해 둔 쪽을 남긴다.
    """
    if not isinstance(new, dict) or not isinstance(old, dict):
        return new if isinstance(new, dict) else old
    out = dict(new)
    grouped = {k for _at, keys, _f in _CFG_GROUPS for k in keys}
    nt = new.get(KEY_AT) if isinstance(new.get(KEY_AT), dict) else {}
    ot = old.get(KEY_AT) if isinstance(old.get(KEY_AT), dict) else {}
    dflt = _default_cfg()
    for k, ov in old.items():
        if k in (KEY_AT, "monthlyLast", "autoOn") or k in grouped:
            continue
        if k not in out:
            out[k] = ov
            continue
        if out[k] == ov:
            continue
        na, oa = str(nt.get(k) or ""), str(ot.get(k) or "")
        if oa > na or (not na and not oa and k in dflt and out[k] == dflt[k]):
            out[k] = ov
    for at, keys, is_set in _CFG_GROUPS:
        na, oa = (str(new.get(at) or ""), str(old.get(at) or "")) if at else ("", "")
        if not at:                        # 바꾼 때 칸이 따로 없는 묶음(지점 캘린더) — 칸마다 적은 때로
            na, oa = (max((str(t.get(k) or "") for k in keys), default="") for t in (nt, ot))
        if na and oa:
            take_old = oa > na
        elif not at and (na or oa):
            take_old = bool(oa)
        else:
            take_old = not is_set(new) and is_set(old)
        if take_old:
            for k in keys:
                if k in old:
                    out[k] = old[k]
    if nt or ot:
        out[KEY_AT] = {k: max(str(nt.get(k) or ""), str(ot.get(k) or "")) for k in {**ot, **nt}}
    # 월 마감을 적은 달은 늦은 쪽(이미 적은 달을 다시 적지 않게)
    ml = max(str(new.get("monthlyLast") or ""), str(old.get("monthlyLast") or ""))
    if ml:
        out["monthlyLast"] = ml
    return out


_TS_FMT = "%Y-%m-%dT%H:%M:%SZ"


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime(_TS_FMT)


def _to_ts(stamp: str) -> float:
    """"2026-08-30T05:12:33Z" → epoch 초. 못 읽으면 0."""
    try:
        return datetime.datetime.strptime(stamp, _TS_FMT).replace(
            tzinfo=datetime.timezone.utc).timestamp()
    except Exception:
        return 0.0


def file_stamp(name: str) -> str:
    """파일의 수정시각(UTC 문자열). 없으면 ""."""
    p = config.data_dir() / name
    try:
        if p.exists():
            return datetime.datetime.fromtimestamp(
                p.stat().st_mtime, datetime.timezone.utc).strftime(_TS_FMT)
    except Exception:
        pass
    return ""


def _read(name: str) -> str:
    p = config.data_dir() / name
    try:
        if p.exists():
            return p.read_text(encoding="utf-8")
    except Exception:
        pass
    return ""


def _write(name: str, text: str, stamp: str) -> None:
    """파일을 쓰고 수정시각을 `stamp` 로 맞춘다.

    시각을 안 맞추면 방금 받은 파일이 '이 PC 에서 지금 고친 것' 으로 보여
    다음 동기화 때 보낸 쪽으로 되돌아간다.
    """
    p = config.data_dir() / name
    config.atomic_write(p, text)
    t = _to_ts(stamp)
    if t:
        try:
            os.utime(p, (t, t))
        except Exception:
            pass


# ---------------------------------------------------------------------------
# 로컬 변경 시각 (오프라인 대비 기록 — 판단에는 파일별 시각을 쓴다)
# ---------------------------------------------------------------------------
def _meta_path():
    return config.data_dir() / "sync_meta.json"


def _local_updated() -> str:
    p = _meta_path()
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8")).get("updatedAt", "")
        except Exception:
            return ""
    return ""


def _set_local_updated(ts: str) -> None:
    try:
        config.atomic_write(_meta_path(), json.dumps({"updatedAt": ts}))
    except Exception:
        pass


def touch_local() -> None:
    """로컬 데이터가 바뀐 시각을 기록한다(참고용).

    실제 판단은 파일별 수정시각으로 한다. 이 값은 마지막으로 뭔가 한 때를
    남겨 두는 용도로만 쓴다.
    """
    _set_local_updated(_now())


def migrate_legacy() -> None:
    """계정 폴더가 비어 있고 예전 공용 폴더에 데이터가 있으면 1회 복사."""
    acc = config.data_dir()
    if (acc / "todos.json").exists():
        return
    legacy = config.base_dir()
    if legacy.resolve() == acc.resolve():
        return
    copied = False
    import shutil
    for n in _FILES:
        src = legacy / n
        if src.exists():
            try:
                # ⚠️ 수정시각까지 그대로(copy2) — 예전엔 '지금' 이 되어, 로그인 전에 만들어진 기본 설정이
                #    구글 계정에 있던 설정보다 '최신' 으로 보였다(v1.32.1 — 직원 설정 초기화)
                shutil.copy2(src, acc / n)
                copied = True
            except Exception:
                pass
    if copied:
        _set_local_updated(_now())


# ---------------------------------------------------------------------------
# 항목 단위 합치기
# ---------------------------------------------------------------------------
def _key_of(item, key: str) -> str:
    if isinstance(item, dict):
        return str(item.get(key, "")).strip()
    return str(item).strip()


def _merge_list(new, old, key: str):
    """최신 쪽을 먼저 놓고, 옛 쪽에만 있는 항목을 뒤에 붙인다."""
    if not isinstance(new, list) or not isinstance(old, list):
        return new if isinstance(new, list) else old
    seen = {_key_of(x, key) for x in new}
    out = list(new)
    for x in old:
        k = _key_of(x, key)
        if k and k not in seen:
            out.append(x)
            seen.add(k)
    return out


def _merge_dictlist(new, old):
    """{키: [...]} — 키별로 목록을 합친다(중복은 한 번만)."""
    if not isinstance(new, dict) or not isinstance(old, dict):
        return new if isinstance(new, dict) else old
    out = {k: list(v) if isinstance(v, list) else v for k, v in new.items()}
    for k, ov in old.items():
        if not isinstance(ov, list):
            out.setdefault(k, ov)
            continue
        cur = out.get(k)
        if not isinstance(cur, list):
            out[k] = list(ov)
            continue
        seen = {json.dumps(x, ensure_ascii=False, sort_keys=True) for x in cur}
        for x in ov:
            s = json.dumps(x, ensure_ascii=False, sort_keys=True)
            if s not in seen:
                cur.append(x)
                seen.add(s)
    return out


def _merge_keyed(new, old):
    """{열쇠: {..., at}} — 양쪽 열쇠를 다 남기고, 같은 열쇠면 at 이 늦은 쪽(같으면 최신 파일 쪽)."""
    if not isinstance(new, dict) or not isinstance(old, dict):
        return new if isinstance(new, dict) else old
    out = dict(new)
    for k, ov in old.items():
        nv = out.get(k)
        if nv is None:
            out[k] = ov
            continue
        na = str(nv.get("at") or "") if isinstance(nv, dict) else ""
        oa = str(ov.get("at") or "") if isinstance(ov, dict) else ""
        if oa > na:
            out[k] = ov
    return out


def _merge_set(new, old):
    """[문자열] — 합집합. 순서를 고정해 두 PC 가 같은 파일을 갖게 한다."""
    if not isinstance(new, list) or not isinstance(old, list):
        return new if isinstance(new, list) else old
    return sorted({str(x) for x in new} | {str(x) for x in old})


def merge_text(name: str, new_txt: str, old_txt: str, new_time: str = "", old_time: str = "") -> str:
    """같은 파일의 두 판을 합친다. 합칠 수 없으면 최신(new) 쪽을 그대로.

    `new` 는 더 최신인 쪽, `old` 는 그보다 오래된 쪽이다.
    """
    how = _MERGE.get(name)
    if not how or not (old_txt or "").strip():
        return new_txt
    kind, key = how
    try:
        new = json.loads(new_txt)
        old = json.loads(old_txt)
    except Exception:
        return new_txt          # 한쪽이 깨졌으면 최신 쪽을 살린다
    try:
        if kind == "list":
            got = _merge_list(new, old, key)
        elif kind == "dictlist":
            got = _merge_dictlist(new, old)
        elif kind == "tomb":
            got = tombs.merge(new, old)
        elif kind == "keyed":
            got = _merge_keyed(new, old)
        elif kind == "cfg":
            got = merge_cfg(new, old)
        elif kind == "items":
            from . import itemsync
            got = itemsync.merge(name, new, old, new_time, old_time)
        else:
            got = _merge_set(new, old)
        if got == new:
            return new_txt          # 바뀐 것이 없으면 글자도 그대로(괜히 다시 쓰지 않게)
        return json.dumps(got, ensure_ascii=False, indent=2)
    except Exception:
        return new_txt


def itemsync_files() -> dict:
    from . import itemsync
    return itemsync.ITEM_FILES


def _drop_dead(files: dict) -> dict:
    """지운 표식(deleted.json)보다 나중에 고치지 않은 항목을 목록 파일에서 뺀다.
    files = {파일 이름: 글} — 바뀐 파일만 새 글로 돌려준다."""
    try:
        t = tombs._clean(json.loads(files.get(tombs.FILE) or "{}"))
    except Exception:
        return {}
    out = {}
    for n in tombs.KEYS:
        txt = files.get(n)
        if not t.get(n) or not (txt or "").strip():
            continue
        try:
            items = json.loads(txt)
        except Exception:
            continue
        if n in itemsync_files():
            # 옛 판 PC 가 올린 할일엔 열쇠(uid)가 없다 — 어느 PC 든 같은 열쇠를 붙여 지운 표식과 견준다(v1.68.0)
            from . import itemsync
            items = itemsync.legacy_ids(n, items)
        kept = tombs.keep(n, items, t)
        if isinstance(items, list) and len(kept) != len(items):
            out[n] = json.dumps(kept, ensure_ascii=False, indent=2)
    return out


# ---------------------------------------------------------------------------
# 번들
# ---------------------------------------------------------------------------
def build_bundle() -> dict:
    """올릴 번들. **없는 파일은 키 자체를 넣지 않는다.**

    예전엔 없는 파일을 "" 로 채워 올렸다. 받는 쪽은 그 "" 를 파일에 그대로 써서
    멀쩡한 데이터를 0바이트로 만들었고, 읽기가 예외를 삼켜 조용히 사라졌다.

    `times` 는 파일별 시각표다. 옛 버전은 이 키를 몰라 그냥 지나가므로
    번들을 같이 써도 안전하다.
    """
    files, times = {}, {}
    for n in _FILES:
        txt = _read(n)
        if txt.strip():
            files[n] = txt
            times[n] = file_stamp(n)
    return {"updatedAt": _now(), "files": files, "times": times}


def _remote_bundle(auth):
    fid = google_client.drive_find(auth, SYNC_FILE)
    if not fid:
        return None
    # ⚠️ 읽기 실패를 '구글에 자료가 없다' 로 보지 않는다(v1.82). 예전엔 구글이 잠깐 실패하면 이 PC 것만으로
    #    덮어 올려, 마지막으로 받은 뒤 폰이 남긴 고객 메모가 사라졌다. 실패는 그대로 던진다(그 회차는 올리지 않는다).
    for _try in range(2):
        text = google_client.drive_read(auth, fid) or ""
        if not text.strip():
            return None                    # 빈 파일(만들다 끊긴 것) — 새로 올린다
        try:
            b = json.loads(text)
        except ValueError:
            continue                       # 받다가 잘렸을 수 있다 — 한 번 더
        return b if isinstance(b, dict) else None
    return None                            # 정말 깨진 파일 — 이 PC 것으로 새로 올린다(드라이브 기록에 옛 판이 남는다)


def _remote_time(b: dict, name: str) -> str:
    """번들 안 파일의 시각. 시각표가 없는 옛 번들은 묶음 시각을 쓴다."""
    times = b.get("times") or {}
    return str(times.get(name) or b.get("updatedAt") or "")


def apply_remote(b: dict) -> bool:
    """원격 번들을 로컬에 반영. 바뀌면 True.

    파일이 더 최신인 쪽을 고르되, **목록 파일은 내 것이 더 최신이어도 합친다.**
    안 그러면 저쪽에서 추가한 채널을 이쪽은 영영 못 본다(내 파일이 더 최신이라는
    이유로 통째로 건너뛰게 된다).
    """
    changed = False
    for n, content in (b.get("files") or {}).items():
        if n not in _FILES or not str(content or "").strip():
            continue          # 빈 내용으로 멀쩡한 로컬 파일을 지우지 않는다
        rt = _remote_time(b, n)
        lt = file_stamp(n)
        cur = _read(n)
        if not lt:                       # 이 PC 엔 없는 파일
            text, stamp = content, rt
        elif rt > lt:                    # 원격이 더 최신 → 원격을 앞에 두고 합친다
            text, stamp = merge_text(n, content, cur, rt, lt), rt
        elif _MERGE.get(n):              # 내가 더 최신 → 내 것을 앞에 두고 합친다
            text, stamp = merge_text(n, cur, content, lt, rt), lt
        else:
            continue                     # 목록이 아니고 내 것이 최신 → 그대로
        if text != cur:
            _write(n, text, stamp)
            changed = True
    # 지운 표식을 받았으면(또는 합쳐서 되살아난 것이 있으면) 이 PC 의 목록에서도 뺀다
    local = {n: _read(n) for n in list(tombs.KEYS) + [tombs.FILE]}
    for n, text in _drop_dead(local).items():
        _write(n, text, file_stamp(n) or _now())
        changed = True
    return changed


def merged_bundle(b) -> dict:
    """올릴 번들 — 원격에만 더 최신인 파일이 있으면 그쪽을 살려서 담는다."""
    out = build_bundle()
    if not b:
        return out
    for n, content in (b.get("files") or {}).items():
        if n not in _FILES or not str(content or "").strip():
            continue
        rt = _remote_time(b, n)
        lt = out["times"].get(n, "")
        if not lt:                       # 이 PC 엔 없는 파일 → 원격 것을 그대로
            out["files"][n] = content
            out["times"][n] = rt
        elif rt > lt:                    # 원격이 더 최신 → 합쳐서 올린다
            out["files"][n] = merge_text(n, content, out["files"].get(n, ""), rt, lt)
            out["times"][n] = rt
        elif _MERGE.get(n):              # 내가 더 최신이라도 목록은 합쳐 둔다
            out["files"][n] = merge_text(n, out["files"].get(n, ""), content, lt, rt)
    # 합치다 되살아난 '지운 항목' 을 뺀다(인사말·내 메모 — tombs)
    out["files"].update(_drop_dead(out["files"]))
    return out


# ---------------------------------------------------------------------------
# 주고받기
# ---------------------------------------------------------------------------
def _kb_edits(auth) -> bool:
    """내 계정에서만 고친 회사 공통 자료(kb_edits.json — 업무자료검색과 같은 파일)도 맞춘다(v1.29).

    따로 도는 파일이라 실패해도 일정관리기 동기화는 그대로 끝낸다. 받아서 바뀐 것이 있으면 True.
    """
    try:
        from . import kb_edits
        return bool(kb_edits.sync(auth))
    except Exception:
        return False


def _account_settings(auth) -> bool:
    """시트·서류 폴더를 계정 설정 파일(account_settings.json — 웹이 읽는 곳)에도 맞춘다(v1.30).

    설정 창에서 바꾸면 그 자리에서 바로 올리지만(main_window), 다른 PC 에서 바꾼 것을 받았거나
    그때 인터넷이 끊겨 있었으면 여기서 올린다. 실패해도 일정관리기 동기화는 그대로 끝낸다.
    """
    try:
        from . import account_settings
        return bool(account_settings.push_saved(auth))
    except Exception:
        return False


WRITE_TRIES = 3


def _write_checked(auth, b, out: dict) -> dict:
    """묶음을 올리고 **다시 읽어 내 것이 남았는지** 본다(v1.66.0).

    드라이브엔 '그사이 바뀌었으면 쓰지 마' 가 없다. 두 PC 가 거의 같이 올리면 늦게 쓴 쪽만 남아,
    먼저 쓴 PC 의 변경이 사라질 수 있었다. 올린 뒤 읽은 묶음의 표(writer)가 내 것이 아니면
    그 묶음과 다시 합쳐 올린다(몇 번까지). 반환: 마지막으로 올린 묶음."""
    acct = config.current_account()
    for i in range(WRITE_TRIES):
        if config.current_account() != acct:
            return out              # 그사이 계정을 바꿨다 — 새 계정 폴더 · 드라이브에 옛 계정 것을 쓰지 않는다
        out["writer"] = uuid.uuid4().hex
        google_client.drive_write(auth, SYNC_FILE, json.dumps(out, ensure_ascii=False))
        try:
            back = _remote_bundle(auth)
        except Exception:
            return out
        if not back or back.get("writer") == out["writer"]:
            return out
        if i + 1 < WRITE_TRIES and config.current_account() == acct:
            # 다른 PC 가 그사이 올렸다 — 그 묶음을 받아 이 PC 에도 반영하고, 다시 합쳐 올린다
            apply_remote(back)
            out = merged_bundle(back)
    return out


def pull(auth) -> bool:
    """원격에서 더 최신인 파일을 내려받는다. 바뀌면 True."""
    b = _remote_bundle(auth)
    kb_changed = _kb_edits(auth)
    if not b:
        return kb_changed
    changed = apply_remote(b)
    if changed:
        _set_local_updated(_now())
    return changed or kb_changed


class PushFailed(Exception):
    """받기는 됐는데 올리지 못했다(v1.82). changed = 받은 것이 있어 화면을 다시 읽어야 한다.

    예전엔 이 경우 '바뀐 것 없음' 으로 알려, 받은 할일 · 알람이 다시 켤 때까지 화면에 없고 울리지도 않았다."""

    def __init__(self, changed: bool, err):
        super().__init__(str(err))
        self.changed = bool(changed)


def push(auth) -> bool:
    """로컬을 올린다. **먼저 원격을 읽어 합친다** — 남의 최신 파일을 지우지 않게.

    올리는 사이 다른 PC 가 올린 것을 받아 이 PC 파일이 바뀌었으면 True(v1.82 — 화면이 다시 읽는다)."""
    b = _remote_bundle(auth)
    before = {n: _read(n) for n in _FILES}

    def changed():
        return any(_read(n) != t for n, t in before.items())
    try:
        out = _write_checked(auth, b, merged_bundle(b))
    except Exception as e:
        raise PushFailed(changed(), e) from e
    _set_local_updated(out["updatedAt"])
    _kb_edits(auth)
    _account_settings(auth)
    return changed()


def sync_now(auth) -> bool:
    """받고 → 합쳐서 올린다. 로컬이 바뀌었으면 True.

    [지금 동기화] 버튼과 주기 동기화가 쓴다. 받은 뒤 올리다 실패하면 PushFailed(받은 것은 살린다).
    """
    b = _remote_bundle(auth)
    before = {n: _read(n) for n in _FILES}
    if b:
        apply_remote(b)

    def changed():
        return any(_read(n) != t for n, t in before.items())
    try:
        out = _write_checked(auth, b, merged_bundle(b))
    except Exception as e:
        raise PushFailed(changed(), e) from e
    _set_local_updated(out["updatedAt"])
    kb_changed = _kb_edits(auth)
    _account_settings(auth)
    return kb_changed or changed()
