"""숨은 당구 4구(v1.61) — 테이블 · 공 · 쿠션 · 득점(화면 없이 셈만).

테이블 1000×500(긴 쪽이 가로), 공 반지름 R. 공 넷 — 흰 공(id 0, 흑 = 먼저 하는 사람의 수구) · 노란 공(id 1, 백의 수구)
· 빨간 공 둘(id 2 · 3). 한 차례 = 내 수구를 끌어당겼다 놓아 친다(알까기와 같은 새총 — 테이블 어디를 눌러도 된다).
  · 내 수구로 빨간 공 둘을 다 맞히면 득점 +1, 차례가 이어진다.
  · 상대 수구를 맞히면 파울 −1(0 아래로는 안 간다), 차례가 넘어간다.
  · 그 밖(하나만 · 못 맞힘)은 차례만 넘어간다.
  · TARGET 점을 먼저 내면 이긴다.
공끼리는 같은 무게 탄성 충돌, 쿠션에 맞으면 CUSHION 만큼 줄어 튕긴다, 천 마찰로 멈춘다.
당점(v1.62) — 수구의 어디를 치나(sx 오른쪽 + · sy 위 +, 반지름 1 안):
  · 위(밀어치기) / 아래(끌어치기) — 수구가 처음 공에 맞은 뒤 친 방향으로 더 나가거나 되돌아온다
    (두껍게 맞을수록 크다 · 멀리 굴러가며 조금씩 약해진다).
  · 오른쪽 / 왼쪽(회전) — 쿠션에 맞을 때 그쪽으로 더 꺾인다(쿠션마다 · 굴러가며 약해진다).
쏜 사람 PC 는 바로 움직임을 보여 주고, 서버(rules.ts bilSim — v1.84)가 **같은 셈**으로 끝 자리 · 맞힌 공을 정한다.
상대 PC 도 같은 셈으로 움직임을 그린다. ⚠️ 세 곳의 셈 순서 · 상수는 한 글자도 다르면 안 된다(길이는 _len ·
회전이 약해지는 정도는 SIDE_FAC · FOLLOW_FAC 상수 — 자바스크립트와 마지막 자리까지 같게. 검사 verify_v184_games 가 대조).
"""

from __future__ import annotations

import math

W = 1000.0
H = 500.0
R = 14.0                  # 공 반지름(실제 테이블 비율)
MAXV = 1980.0             # 가장 세게 칠 때 처음 빠르기(판 단위/초) — v1.62 에 1650 · v1.78 에 +20%(1980, 요청).
#                           서버(rules.ts BIL_MAXV)는 2000 까지 받는다 — 더 올리려면 서버부터
MAXDRAG = 300.0           # 이만큼 당기면 100%
DECEL = 200.0             # 천 마찰
REST = 0.95               # 공끼리 탄성
CUSHION = 0.75            # 쿠션에 맞으면 빠르기가 이만큼 남는다
DT = 1.0 / 240.0
FRAME_EVERY = 4
MAX_SEC = 20.0
MIN_POWER = 0.03
TARGET = 5                # 먼저 이 점수를 내면 승(v1.62 — 10 → 5, 요청)
CUE = {"b": 0, "w": 1}    # 내 색(방의 흑 · 백) → 내 수구 id
REDS = (2, 3)
# 당점(v1.62)
SIDE_K = 0.55             # 회전 1 이면 쿠션에서 들어온 빠르기(수직)의 이만큼을 옆으로 더한다
SIDE_KEEP = 0.6           # 쿠션에 한 번 맞을 때마다 회전이 이만큼 남는다
SIDE_FADE = 0.25          # 굴러가며 1초에 약해지는 정도(지수)
FOLLOW_K = 0.65           # 밀어치기 · 끌어치기 1 이면 맞기 전 빠르기 × 두께의 이만큼을 친 방향(+) · 반대(−)로
FOLLOW_FADE = 0.45
SIDE_FAC = 0.9989588756797245      # exp(-SIDE_FADE × DT) — 한 걸음에 남는 회전. 서버와 같은 수를 쓰게 셈하지 않고 적는다
FOLLOW_FAC = 0.998126756714382    # exp(-FOLLOW_FADE × DT)
NAMES = {0: "흰 공", 1: "노란 공", 2: "빨간 공", 3: "빨간 공"}


def _len(x: float, y: float) -> float:
    """길이 — 서버(자바스크립트)와 마지막 자리까지 같은 셈."""
    return math.sqrt(x * x + y * y)


def initial_balls() -> list:
    """처음 배치 — 빨간 공 둘은 가운데 줄, 노란 공은 오른쪽 빨간 공 뒤, 흰 공(먼저 치는 수구)은 왼쪽 아래."""
    return [{"id": 0, "c": "white", "x": 180.0, "y": 330.0, "a": True},
            {"id": 1, "c": "yellow", "x": 870.0, "y": 250.0, "a": True},
            {"id": 2, "c": "red", "x": 300.0, "y": 250.0, "a": True},
            {"id": 3, "c": "red", "x": 750.0, "y": 250.0, "a": True}]


def balls_of(room: dict) -> list:
    st = (room or {}).get("state") or {}
    s = st.get("balls") if isinstance(st, dict) else None
    return [dict(x) for x in s] if isinstance(s, list) and len(s) == 4 else initial_balls()


def score_of(room: dict) -> dict:
    st = (room or {}).get("state") or {}
    sc = st.get("score") if isinstance(st, dict) else None
    sc = sc if isinstance(sc, dict) else {}
    return {"b": int(sc.get("b", 0) or 0), "w": int(sc.get("w", 0) or 0)}


def judge(hits: list, mine: str) -> tuple:
    """맞힌 공(차례대로 · 수구 빼고) → ('score', +1) · ('foul', -1) · ('miss', 0). 서버 bilScore 와 같다."""
    opp = CUE["w" if mine == "b" else "b"]
    hs = set(hits or [])
    if opp in hs:
        return "foul", -1
    if all(r in hs for r in REDS):
        return "score", 1
    return "miss", 0


def shot_from_drag(dx: float, dy: float):
    """당긴 거리(판 단위) → (vx, vy, 세기 0~1). 당긴 반대쪽으로."""
    d = math.hypot(dx, dy)
    if d <= 0:
        return 0.0, 0.0, 0.0
    power = min(1.0, d / MAXDRAG)
    sp = power * MAXV
    return -dx / d * sp, -dy / d * sp, power


def clamp_spin(sx, sy) -> tuple:
    """당점 → 반지름 1 원 안 · 소수 둘째 자리(보내는 쪽과 다시 그리는 쪽이 같은 수를 쓰게)."""
    try:
        sx, sy = float(sx), float(sy)
    except (TypeError, ValueError):
        return 0.0, 0.0
    if not (math.isfinite(sx) and math.isfinite(sy)):
        return 0.0, 0.0
    d = math.hypot(sx, sy)
    if d > 1:
        sx, sy = sx / d, sy / d
    return round(sx, 2) + 0.0, round(sy, 2) + 0.0


def spin_text(sx: float, sy: float) -> str:
    """당점 이름 — '밀어치기 · 오른쪽 회전' · '가운데'."""
    out = []
    if sy > 0.15:
        out.append("밀어치기")
    elif sy < -0.15:
        out.append("끌어치기")
    if sx > 0.15:
        out.append("오른쪽 회전")
    elif sx < -0.15:
        out.append("왼쪽 회전")
    return " · ".join(out) or "가운데"


def _collide(va: list, vb: list, nx: float, ny: float) -> bool:
    rel = (va[0] - vb[0]) * nx + (va[1] - vb[1]) * ny
    if rel <= 0:
        return False
    imp = (1 + REST) / 2 * rel
    va[0] -= imp * nx
    va[1] -= imp * ny
    vb[0] += imp * nx
    vb[1] += imp * ny
    return True


def _cushion(v: list, nx: float, ny: float, spin=None) -> None:
    """쿠션(안쪽 방향 n)에 맞았다 — 튕기고 줄고, 회전(spin[0])이 있으면 그쪽으로 더 꺾인다."""
    vn = v[0] * nx + v[1] * ny
    if vn >= 0:
        return                                   # 이미 떨어지는 중
    v[0] = (v[0] - 2 * vn * nx) * CUSHION
    v[1] = (v[1] - 2 * vn * ny) * CUSHION
    if spin is not None and spin[0]:
        k = SIDE_K * spin[0] * (-vn) * CUSHION
        # 오른쪽 회전(+) — 위로 가다 위 쿠션에 맞으면 오른쪽으로(화면 좌표: y 가 아래로)
        v[0] += k * ny
        v[1] -= k * nx
        spin[0] *= SIDE_KEEP


def _walls(s: dict, v: list, spin=None) -> None:
    if s["x"] < R:
        s["x"] = R + (R - s["x"])
        _cushion(v, 1.0, 0.0, spin)
    elif s["x"] > W - R:
        s["x"] = (W - R) - (s["x"] - (W - R))
        _cushion(v, -1.0, 0.0, spin)
    if s["y"] < R:
        s["y"] = R + (R - s["y"])
        _cushion(v, 0.0, 1.0, spin)
    elif s["y"] > H - R:
        s["y"] = (H - R) - (s["y"] - (H - R))
        _cushion(v, 0.0, -1.0, spin)


def _follow(v0: tuple, v: list, nx: float, ny: float, fol: float) -> None:
    """밀어치기(+) · 끌어치기(−) — 맞기 전 빠르기 v0 · 두께(cos) 만큼 친 방향으로 더한다. n = 수구 → 맞은 공."""
    sp = _len(v0[0], v0[1])
    if sp <= 0 or not fol:
        return
    cos = max(0.0, min(1.0, (v0[0] * nx + v0[1] * ny) / sp))
    k = FOLLOW_K * fol * cos
    v[0] += k * v0[0]
    v[1] += k * v0[1]


def simulate(balls: list, cue_id: int, vx: float, vy: float, frames: bool = True, spin=(0.0, 0.0)):
    """치기 → (그림들, 끝 자리, 수구가 맞힌 공 id 차례대로). 같은 수 = 같은 결과. spin = 당점(sx, sy)."""
    st = [dict(s, x=float(s["x"]), y=float(s["y"]), a=True) for s in sorted(balls, key=lambda q: q["id"])]
    vel = {s["id"]: [0.0, 0.0] for s in st}
    if cue_id in vel:
        vel[cue_id] = [float(vx), float(vy)]
    hits: list = []
    out = []
    dec = DECEL * DT
    sx, sy = clamp_spin(*spin)
    side = [sx]                                   # 회전 — 쿠션에서 쓴다
    fol = sy                                      # 밀어치기 · 끌어치기 — 처음 공에 맞을 때 한 번
    for k in range(int(MAX_SEC / DT)):
        for s in st:
            v = vel[s["id"]]
            s["x"] += v[0] * DT
            s["y"] += v[1] * DT
            _walls(s, v, side if s["id"] == cue_id else None)
        for i in range(len(st)):
            a = st[i]
            for j in range(i + 1, len(st)):
                b = st[j]
                dx, dy = b["x"] - a["x"], b["y"] - a["y"]
                d2 = dx * dx + dy * dy
                if d2 >= (2 * R) ** 2 or d2 == 0:
                    continue
                d = math.sqrt(d2)
                nx, ny = dx / d, dy / d
                cue_in = cue_id in (a["id"], b["id"])
                v0 = tuple(vel[cue_id]) if cue_in and fol else None
                if _collide(vel[a["id"]], vel[b["id"]], nx, ny):
                    if v0 is not None:
                        sgn = 1.0 if a["id"] == cue_id else -1.0          # n 을 수구 → 맞은 공으로
                        _follow(v0, vel[cue_id], nx * sgn, ny * sgn, fol)
                        fol = 0.0
                    if a["id"] == cue_id and b["id"] not in hits:
                        hits.append(b["id"])
                    elif b["id"] == cue_id and a["id"] not in hits:
                        hits.append(a["id"])
                push = (2 * R - d) / 2
                a["x"] -= nx * push
                a["y"] -= ny * push
                b["x"] += nx * push
                b["y"] += ny * push
        side[0] *= SIDE_FAC
        fol *= FOLLOW_FAC
        moving = False
        for s in st:
            v = vel[s["id"]]
            sp = _len(v[0], v[1])
            if sp <= dec:
                v[0] = v[1] = 0.0
            else:
                f = (sp - dec) / sp
                v[0] *= f
                v[1] *= f
                moving = True
            s["x"] = min(max(s["x"], R), W - R)
            s["y"] = min(max(s["y"], R), H - R)
        if frames and (k % FRAME_EVERY == 0 or not moving):
            out.append({s["id"]: (s["x"], s["y"], True) for s in st})
        if not moving:
            break
    final = [{"id": s["id"], "c": s["c"], "x": round(s["x"], 1), "y": round(s["y"], 1), "a": True} for s in st]
    return out, final, hits


def _trace(x: float, y: float, vx: float, vy: float, others: list, bounces: int = 4, spin=(0.0, 0.0)):
    """한 공이 혼자 굴러가는 길(쿠션에서 꺾임 · 회전이 있으면 더 꺾임) — 다른 공에 처음 닿으면 거기서 멈춘다.

    → (꺾이는 점들, 닿은 공 | None, 닿는 순간 빠르기(vx, vy), 그때 남은 당점(sx, sy))
    """
    pts = [(x, y)]
    side, fol = [float(spin[0])], float(spin[1])
    v = [float(vx), float(vy)]
    for _b in range(bounces + 1):
        sp = math.hypot(v[0], v[1])
        if sp <= 1:
            break
        ux, uy = v[0] / sp, v[1] / sp
        reach = sp * sp / (2 * DECEL)
        # 이 직선에서 처음 닿는 공
        best = None
        for o in others:
            ox, oy = o["x"] - x, o["y"] - y
            along = ox * ux + oy * uy
            if along <= 0:
                continue
            side2 = ox * ox + oy * oy - along * along
            if side2 >= (2 * R) ** 2:
                continue
            t = along - math.sqrt((2 * R) ** 2 - side2)
            if 0 <= t <= reach and (best is None or t < best[0]):
                best = (t, o)
        # 쿠션까지 거리 · 그 쿠션의 안쪽 방향
        tw = []
        if ux > 0:
            tw.append(((W - R - x) / ux, -1.0, 0.0))
        elif ux < 0:
            tw.append(((R - x) / ux, 1.0, 0.0))
        if uy > 0:
            tw.append(((H - R - y) / uy, 0.0, -1.0))
        elif uy < 0:
            tw.append(((R - y) / uy, 0.0, 1.0))
        twall, nx, ny = min(tw) if tw else (float("inf"), 0.0, 0.0)

        def go(dist):
            v_at = math.sqrt(max(0.0, sp * sp - 2 * DECEL * dist))
            secs = (sp - v_at) / DECEL
            return v_at, math.exp(-SIDE_FADE * secs), math.exp(-FOLLOW_FADE * secs)
        if best is not None and best[0] <= twall:
            t, o = best
            x, y = x + ux * t, y + uy * t
            pts.append((x, y))
            v_at, fs, ff = go(t)
            return pts, o, (ux * v_at, uy * v_at), (side[0] * fs, fol * ff)
        if reach <= twall:
            pts.append((x + ux * reach, y + uy * reach))
            break
        x, y = x + ux * twall, y + uy * twall
        pts.append((x, y))
        v_at, fs, ff = go(twall)
        side[0] *= fs
        fol *= ff
        v = [ux * v_at, uy * v_at]
        _cushion(v, nx, ny, side)
    return pts, None, (0.0, 0.0), (side[0], fol)


def predict(balls: list, cue_id: int, vx: float, vy: float, spin=(0.0, 0.0)) -> dict:
    """겨누는 동안 보여 줄 예상 — 수구가 갈 길(쿠션 꺾임 · 회전 포함) · 처음 맞는 공 · 맞은 뒤 두 공이 갈 길.

    → {"path": [점…], "hit": id | None, "me_after": [점…], "it_after": [점…]}  (처음 한 번 부딪힘까지만)
    """
    me = next((s for s in balls if s.get("id") == cue_id), None)
    if me is None or math.hypot(vx, vy) <= 0:
        return {"path": [], "hit": None}
    others = [s for s in balls if s.get("id") != cue_id]
    path, hit, v_at, left = _trace(me["x"], me["y"], vx, vy, others, spin=clamp_spin(*spin))
    if hit is None:
        return {"path": path, "hit": None}
    cx, cy = path[-1]
    va, vb = [v_at[0], v_at[1]], [0.0, 0.0]
    d = math.hypot(hit["x"] - cx, hit["y"] - cy) or 1.0
    nx, ny = (hit["x"] - cx) / d, (hit["y"] - cy) / d
    _collide(va, vb, nx, ny)
    _follow(v_at, va, nx, ny, left[1])
    rest = [s for s in others if s is not hit]
    me_after = _trace(cx, cy, va[0], va[1], [], 3, spin=(left[0], 0.0))[0]
    it_after = _trace(hit["x"], hit["y"], vb[0], vb[1], [], 3)[0]
    return {"path": path, "hit": hit["id"], "contact": (cx, cy), "me_after": me_after, "it_after": it_after,
            "rest": rest}
