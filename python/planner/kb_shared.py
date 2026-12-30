"""회사 공통 업무자료 합치기(v1.80) — 일정관리기 · 업무자료검색이 같은 파일을 쓴다(통신 없는 순수 계산).

공통 자료는 시트 '업무자료' 탭을 통째로 바꿔 저장한다. 관리자가 여럿이거나 한 PC 를 오래 켜 두면, 내가 본
옛 목록으로 통째로 덮어 **그 사이 다른 관리자가 넣은 자료가 사라졌다.** 그래서 저장 직전에 시트를 다시 읽고,
내가 실제로 더하고 · 고치고 · 지운 것만 그 위에 얹는다.

  now   지금 시트의 목록     base  내가 편집을 시작할 때 본 목록     mine  내가 고친 목록
"""

from __future__ import annotations

KEYS = ("category", "finance", "title", "tags", "body", "checklist")
KEY_TAG = "_skey"               # 편집 창이 자료마다 달아 두는 열쇠 — 제목을 바꿔도 원본을 찾는다


def keys(items) -> list:
    """자료마다 (제목, 같은 제목 중 몇 번째)."""
    seen: dict = {}
    out = []
    for it in items or []:
        t = str(it.get("title") or "").strip()
        n = seen.get(t, 0)
        seen[t] = n + 1
        out.append((t, n))
    return out


def tag(items) -> list:
    """편집을 시작할 때 — 자료마다 원본 열쇠를 단다."""
    return [{**it, KEY_TAG: k} for it, k in zip(items or [], keys(items))]


def _text(v) -> str:
    return "\n".join(x.rstrip() for x in str(v or "").replace("\r\n", "\n").strip().split("\n"))


def shape(it) -> tuple:
    """저장했을 때 같은 자료인지 견줄 모양(내용 + 첨부 id · 이름)."""
    it = it or {}
    checks = [str(c).strip() for c in (it.get("checklist") or []) if str(c).strip()]
    files = [(str(f.get("id") or ""), str(f.get("name") or "")) for f in (it.get("files") or [])]
    return tuple(_text(it.get(k)) for k in KEYS[:-1]) + (tuple(checks), tuple(files))


def same_list(a, b) -> bool:
    return [shape(x) for x in a or []] == [shape(x) for x in b or []]


def _bare(it) -> dict:
    return {k: v for k, v in it.items() if k != KEY_TAG}


def merge(now, base, mine, prefer_mine: bool = True) -> tuple:
    """(합친 목록, 겹친 제목들) — 겹쳤다 = 나도 고치고 그 사이 다른 관리자도 고친 자료.

    prefer_mine: 겹친 자료를 내 것으로 할까, 시트 것으로 둘까. 내가 지웠는데 다른 관리자가 고친 자료는
    지우지 않는다(겹친 것으로 알린다). mine 에 열쇠(tag)가 없으면 새로 만든 자료다.
    """
    if not now:                                 # 시트가 비었다(처음 만드는 중) — 내 목록 그대로
        return [_bare(it) for it in mine or []], []
    bkeys = keys(base)
    borig = {k: shape(it) for it, k in zip(base or [], bkeys)}
    edited = {}
    added = []
    for it in mine or []:
        k = it.get(KEY_TAG)
        k = tuple(k) if k else None
        if k is None or k not in borig or k in edited:
            added.append(_bare(it))
        else:
            edited[k] = _bare(it)
    out, clash, seen = [], [], set()
    for it, k in zip(now or [], keys(now)):
        seen.add(k)
        if k not in borig:                      # 그 사이 다른 관리자가 넣은 자료
            out.append(dict(it))
            continue
        theirs = shape(it) != borig[k]
        if k not in edited:                     # 내가 지웠다
            if theirs:
                clash.append(k[0])
                out.append(dict(it))
            continue
        me = edited[k]
        if shape(me) == borig[k] or shape(me) == shape(it):
            out.append(dict(it))                # 나는 안 고쳤다(또는 같게 고쳤다)
        elif theirs:
            clash.append(k[0])
            out.append(me if prefer_mine else dict(it))
        else:
            out.append(me)
    have = {shape(x) for x in out}
    for k, me in edited.items():                # 시트에서 없어진 자료 — 내가 고쳤으면 살린다
        if k not in seen and shape(me) != borig[k]:
            clash.append(k[0])
            if prefer_mine:
                out.append(me)
    out += [x for x in added if shape(x) not in have]
    return out, clash


def count_files(items) -> int:
    return sum(len(it.get("files") or []) for it in items or [])


def summary(now, new) -> str:
    """시트가 어떻게 바뀌나 — '자료 45 → 46건 · 첨부 30 → 31개'."""
    return (f"자료 {len(now or [])} → {len(new or [])}건 · "
            f"첨부 {count_files(now)} → {count_files(new)}개")


def shrinks(now, new) -> bool:
    """자료나 첨부가 줄어드나 — 올리기 전에 한 번 더 묻는다."""
    return len(new or []) < len(now or []) or count_files(new) < count_files(now)
