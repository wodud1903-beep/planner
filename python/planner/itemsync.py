"""할일 · PC 알람 · 할일 알람을 **항목 단위로** 동기화한다(v1.66.0).

예전엔 이 세 파일을 PC 끼리 통째로 견줘 더 최신인 쪽을 썼다. 그래서 동기화 사이에 두 PC 에서
각각 할일을 고치면 한쪽 것이 사라졌다. 이제

  · 항목마다 변하지 않는 열쇠(uid — 할일 알람은 구글 할일 id)와 고친 때(at)를 둔다.
  · 합칠 때 양쪽 항목을 다 남기고, 같은 항목이면 at 이 늦은 쪽을 쓴다(알람이 울린 때는 늦은 쪽).
  · 지운 항목은 지운 표식(deleted.json, tombs.py — 인사말 · 내 메모와 같은 곳)에 남겨 되살아나지 않게 한다.

**기존 데이터를 지키는 장치**
  · 옛 항목(uid 없음)은 내용으로 열쇠를 **똑같이** 만든다(legacy_ids) — 두 PC 가 같은 항목에 같은 열쇠를
    붙여 한 건으로 합쳐진다. 내용이 같은 항목이 여럿이면 차례 번호를 붙여 하나도 겹치지 않는다.
  · 저장할 때 디스크를 그대로 덮지 않는다(save_merge). 화면이 읽어 둔 모습(_SNAP)과 견줘
      - 화면에서 고친 항목만 '지금 고침' 으로 적고,
      - 화면이 모르는 항목(그사이 동기화로 들어온 것)은 그대로 남기고,
      - 화면에서 손대지 않은 항목은 디스크의 더 새 판을 지킨다,
      - 화면에서 지운 항목만 지운 표식을 남긴다(화면이 본 적 없는 것은 절대 지우지 않는다).
    동기화가 파일을 바꾼 뒤 화면이 다시 읽기 전에 저장해도 남의 변경을 덮지 않는다.
  · 같은 열쇠가 둘이면(복사한 항목) 뒤의 것에 새 열쇠를 준다 — 합치다 하나가 사라지지 않게.

시각은 UTC 글자(tombs 와 같은 꼴)이고, 구글 서버 시각으로 PC 시계 차이를 보정한다(SKEW).
"""

from __future__ import annotations

import datetime
import hashlib
import json
import uuid
from email.utils import parsedate_to_datetime
from pathlib import Path

from . import config

# 파일 → 항목의 열쇠
ITEM_FILES = {"todos.json": "uid", "pcalarms.json": "uid", "taskalarms.json": "id"}
# 옛 항목(uid 없음)의 열쇠를 만들 때 보는 칸 — 완료 · 알람 켬처럼 자주 바뀌는 칸은 빼서,
# 두 PC 의 파일이 조금 달라도 같은 항목이면 같은 열쇠가 되게 한다
_LEGACY_FIELDS = {"todos.json": ("title", "date", "time", "hasTime", "repeats", "weekdays"),
                  "pcalarms.json": ("title", "weekdays", "time")}
# '고쳤나' 를 볼 때 빼는 칸 — 알람이 울린 때는 고친 것이 아니다(늦은 쪽을 따로 고른다)
_VOLATILE = ("at", "lastAlarm", "lastFire")
_TS = "%Y-%m-%dT%H:%M:%SZ"
TOMB_DAYS = 120            # 이보다 오래된 지운 표식은 정리한다(파일이 끝없이 커지지 않게)

# 새 판이 저장할 때 '고친 적 없는' 항목에 붙이는 시각 — 고친 때가 아예 없는 항목(아직 옛 판인 PC 가 쓴 것)과
# 구분하려고. 옛 판 항목은 그 파일의 시각으로 보고(_with_at), 이 표시가 있는 항목은 누가 고친 것에 언제나 진다.
NEVER = "2000-01-01T00:00:00Z"

SKEW = 0.0                 # 구글 서버 시각 − 이 PC 시각(초). 동기화 때 맞춘다
_SNAP: dict = {}           # {파일 경로: {열쇠: 화면이 읽어 둔 항목 dict}}


# ---------------------------------------------------------------- 시각
def now() -> str:
    """UTC 시각 글자 — 1/1000초까지(같은 초에 두 번 고쳐도 순서가 갈린다). 글자로 크기를 견준다."""
    t = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=SKEW)
    return t.strftime("%Y-%m-%dT%H:%M:%S.%f")[:23] + "Z"


def note_server_date(date_header: str) -> None:
    """구글 응답의 Date 머리글로 PC 시계 차이를 잰다. 2분이 안 되면 보정하지 않는다(흔들림)."""
    global SKEW
    try:
        srv = parsedate_to_datetime(str(date_header))
        if srv.tzinfo is None:
            srv = srv.replace(tzinfo=datetime.timezone.utc)
        d = (srv - datetime.datetime.now(datetime.timezone.utc)).total_seconds()
    except Exception:
        return
    if abs(d) > 7 * 86400:          # 말이 안 되는 값(머리글 고장)은 쓰지 않는다
        return
    SKEW = d if abs(d) >= 120 else 0.0


# ---------------------------------------------------------------- 열쇠
def key_of(file: str, d) -> str:
    if not isinstance(d, dict):
        return ""
    return str(d.get(ITEM_FILES.get(file, "uid")) or "").strip()


def legacy_ids(file: str, items) -> list:
    """uid 가 없는 옛 항목에 내용으로 만든 열쇠를 붙인 새 목록(같은 목록이면 어느 PC 든 같은 열쇠)."""
    if not isinstance(items, list):
        return []
    fields = _LEGACY_FIELDS.get(file)
    if ITEM_FILES.get(file) != "uid" or not fields:
        return [d for d in items if isinstance(d, dict)]
    count: dict = {}
    out = []
    for d in items:
        if not isinstance(d, dict):
            continue
        if not str(d.get("uid") or "").strip():
            src = json.dumps([d.get(f) for f in fields], ensure_ascii=False, sort_keys=True)
            h = "L" + hashlib.sha1(src.encode("utf-8")).hexdigest()[:12]
            n = count.get(h, 0)
            count[h] = n + 1
            d = dict(d)
            d["uid"] = h if n == 0 else f"{h}-{n}"
        out.append(d)
    return out


def _body(d: dict) -> str:
    return json.dumps({k: v for k, v in d.items() if k not in _VOLATILE}, ensure_ascii=False, sort_keys=True)


def _keep_latest_fire(win: dict, other: dict) -> dict:
    """알람이 울린 때(lastAlarm · lastFire)는 늦은 쪽 — 한 PC 에서 울린 알람이 다른 PC 에서 또 울리지 않게."""
    for f in ("lastAlarm", "lastFire"):
        if f in win or f in other:
            m = max(str(win.get(f) or ""), str(other.get(f) or ""))
            win[f] = m
    return win


# ---------------------------------------------------------------- 합치기(동기화)
def _with_at(items: list, stamp: str) -> list:
    """고친 때가 없는 항목(옛 판 PC 가 쓴 것)은 그 파일의 시각으로 본다 — 예전 '파일째 최신' 과 같은 결과."""
    if not stamp:
        return items
    return [d if str(d.get("at") or "") else {**d, "at": stamp} for d in items]


def merge(file: str, new, old, new_time: str = "", old_time: str = "") -> list:
    """두 판(new = 파일이 더 최신인 쪽)을 항목 단위로 합친다. 지운 표식은 sync._drop_dead 가 뺀다."""
    raw_new = new if isinstance(new, list) else []
    new = _with_at(legacy_ids(file, raw_new), new_time)
    old = _with_at(legacy_ids(file, old if isinstance(old, list) else []), old_time)
    changed = False             # 새 쪽에 없던 것이 들어왔나 — 없으면 새 쪽 글을 그대로 둔다(괜히 다시 쓰지 않게)
    out, idx = [], {}
    for d in new:
        k = key_of(file, d)
        if not k:
            out.append(d)
            continue
        if k in idx:
            continue
        idx[k] = len(out)
        out.append(d)
    for d in old:
        k = key_of(file, d)
        if not k:
            if d not in out:
                out.append(d)
                changed = True
            continue
        if k not in idx:
            idx[k] = len(out)
            out.append(d)
            changed = True
            continue
        cur = out[idx[k]]
        win = dict(d) if str(d.get("at") or "") > str(cur.get("at") or "") else dict(cur)
        win = _keep_latest_fire(win, cur if str(d.get("at") or "") > str(cur.get("at") or "") else d)
        if _body(win) != _body(cur) or any(win.get(f) != cur.get(f) for f in ("lastAlarm", "lastFire")):
            changed = True
        out[idx[k]] = win
    return out if changed else raw_new


# ---------------------------------------------------------------- 지운 표식(파일 옆 deleted.json)
def _tomb_path(path: Path) -> Path:
    from . import tombs
    return Path(path).with_name(tombs.FILE)


def _load_tombs(path: Path) -> dict:
    from . import tombs
    try:
        return tombs._clean(json.loads(_tomb_path(path).read_text(encoding="utf-8")))
    except Exception:
        return {}


def _save_tombs(path: Path, t: dict) -> None:
    from . import tombs
    config.atomic_write(_tomb_path(path), json.dumps(tombs._clean(t), ensure_ascii=False, indent=2))


def _prune(d: dict) -> dict:
    cut = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=TOMB_DAYS)).strftime(_TS)
    return {k: v for k, v in d.items() if v >= cut}


# ---------------------------------------------------------------- 읽기 · 저장
def remember(path, items) -> None:
    """화면이 지금 들고 있는 모습을 적어 둔다(읽은 직후 · 저장한 직후)."""
    file = Path(path).name
    snap = {}
    for it in items:
        d = it.to_json() if hasattr(it, "to_json") else it
        k = key_of(file, d)
        if k and k not in snap:
            snap[k] = d
    _SNAP[str(path)] = snap


def forget(path) -> None:
    _SNAP.pop(str(path), None)


def _read_disk(path: Path) -> list:
    try:
        arr = json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return []
    return arr if isinstance(arr, list) else []


def save_merge(path, items) -> list:
    """저장할 목록 dict 를 만든다(맨 위 설명). 화면 항목은 제자리에서 맞춰 고친다(같은 객체)."""
    path = Path(path)
    file = path.name
    keyname = ITEM_FILES[file]
    disk = legacy_ids(file, _read_disk(path))
    disk_by = {}
    for d in disk:
        k = key_of(file, d)
        if k and k not in disk_by:
            disk_by[k] = d
    snap = _SNAP.get(str(path))
    t = _load_tombs(path)
    dead = t.get(file) or {}
    ts = now()
    out, seen, removed = [], set(), []
    for obj in items:
        d = obj.to_json()
        k = key_of(file, d)
        if keyname == "uid" and (not k or k in seen):
            k = uuid.uuid4().hex[:16]
            d["uid"] = k
            if hasattr(obj, "uid"):
                obj.uid = k
        if not k:
            out.append(d)
            continue
        if k in seen:                       # 같은 구글 할일에 알람 둘(옛 오류) — 앞의 것만
            continue
        seen.add(k)
        s = snap.get(k) if snap is not None else None
        dk = disk_by.get(k)
        if s is not None and _body(d) == _body(s):
            # 화면에서 손대지 않았다 — 디스크(동기화로 받은 더 새 판일 수 있다)를 지킨다
            if dk is not None:
                w = _keep_latest_fire(dict(dk), d)
            elif k in dead and str(d.get("at") or "") <= dead[k]:
                continue                    # 다른 PC 에서 지웠다 — 되살리지 않는다
            else:
                w = d
        elif dk is not None and _body(d) == _body(dk):
            w = _keep_latest_fire(dict(dk), d)      # 디스크와 같다(고친 것 없음)
        else:
            w = dict(d)
            w["at"] = ts                    # 새로 만들었거나 고쳤다
        if not str(w.get("at") or ""):
            w = dict(w)
            w["at"] = NEVER
        out.append(w)
        if _body(w) != _body(d) or w.get("at") != d.get("at") or any(
                w.get(f) != d.get(f) for f in ("lastAlarm", "lastFire") if f in w):
            try:
                obj.__dict__.update(type(obj).from_json(w).__dict__)
            except Exception:
                pass
    for k, d in disk_by.items():
        if k in seen:
            continue
        if snap is not None and k in snap:
            removed.append(k)               # 화면에서 지웠다
            continue
        out.append(d)                       # 화면이 아직 모르는 항목 — 그대로 둔다
    for k in (snap or {}):
        if k not in seen and k not in disk_by:
            removed.append(k)
    if removed or (dead and len(_prune(dead)) != len(dead)):
        cur = _prune(dict(t.get(file) or {}))
        for k in removed:
            cur[k] = ts
        t[file] = cur
        try:
            _save_tombs(path, t)
        except Exception:
            pass
    remember(path, items)
    return out
