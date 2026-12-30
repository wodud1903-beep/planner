"""숨은 알까기(v1.58) — 판 · 돌 · 튕기기 물리(화면 없이 셈만).

판은 0~1000 정사각, 돌 반지름 R. 흑이 아래(y 큰 쪽) · 백이 위에 N 알씩(서버 rules.ts alkInit 과 같다).
한 차례 = 내 돌 하나를 끌어당겼다 놓아 튕긴다(새총처럼 — 당긴 반대쪽으로, 당긴 길이만큼 세게).
돌끼리 부딪히면 튕겨 나가고(거의 탄성 충돌), 판 바닥 마찰로 멈춘다. 가운데가 판 밖으로 나간 돌은 떨어진다.
상대 돌을 모두 떨어뜨리면 이긴다.

쏜 사람 PC 는 simulate 로 바로 움직임을 보여 주고, 서버(rules.ts alkSim — v1.84)가 **같은 셈**으로 끝 자리를 정한다.
상대 PC 도 같은 shot 으로 같은 움직임을 그린다. ⚠️ 세 곳의 셈은 한 글자도 다르면 안 된다 — 셈 순서 · 상수를 바꾸면
rules.ts 도 함께(길이는 math.hypot 말고 _len — 자바스크립트와 마지막 자리까지 같게. 검사 verify_v184_games 가 대조).
"""

from __future__ import annotations

import math

BOARD = 1000.0
N = 7                     # 한 사람 돌 수
R = 24.0                  # 돌 반지름
MAXV = 1200.0             # 가장 세게 튕길 때 처음 빠르기(판 단위/초) — v1.60 에 2/3(1000) · v1.63 에 +20%(1200, 요청).
#                           서버(rules.ts ALK_MAXV)는 1500 까지 받는다(옛 판 PC 와도 같이 두게)
MAXDRAG = 300.0           # 이만큼 당기면 100%
DECEL = 700.0             # 바닥 마찰 — 빠르기가 초마다 이만큼 준다
REST = 0.9                # 부딪힘 탄성(1 = 완전 탄성)
# 맞는 알은 판에 붙어 있어(바닥 마찰) 세게 맞을수록 잠깐 더 무겁게 군다(v1.60) — 그래서 가까이서 세게 치면
# 친 알이 뒤로 밀려난다. 빗맞으면 친 알은 옆으로 튕긴다(맞은 방향과 직각 쪽 빠르기는 그대로 남는다).
RECOIL = 0.8              # 가장 세게 맞을 때 맞는 알이 1 + RECOIL 배 무겁게
RECOIL_V = 900.0          # 이 빠르기(판 단위/초)로 맞으면 RECOIL 을 다 쓴다(약하게 맞으면 덜)
DT = 1.0 / 240.0          # 셈 한 걸음
FRAME_EVERY = 4           # 그림 한 장 = 4 걸음(60장/초)
MAX_SEC = 12.0            # 아무리 길어도 이 시간이면 끝
MIN_POWER = 0.03          # 이보다 약하게 당기면 쏘지 않는다


def _len(x: float, y: float) -> float:
    """길이 — 서버(자바스크립트)와 마지막 자리까지 같은 셈(math.hypot 은 끝자리가 다를 수 있다)."""
    return math.sqrt(x * x + y * y)


def initial_stones() -> list:
    """처음 배치 — [{id, c, x, y, a}] (rules.ts alkInit 과 같다)."""
    out = [{"id": i, "c": "b", "x": 200.0 + i * 100, "y": 800.0, "a": True} for i in range(N)]
    out += [{"id": N + i, "c": "w", "x": 200.0 + i * 100, "y": 200.0, "a": True} for i in range(N)]
    return out


def stones_of(room: dict) -> list:
    st = (room or {}).get("state") or {}
    s = st.get("stones") if isinstance(st, dict) else None
    return [dict(x) for x in s] if isinstance(s, list) and s else initial_stones()


def alive(stones: list, c: str) -> int:
    return sum(1 for s in stones if s.get("a") and s.get("c") == c)


def shot_from_drag(dx: float, dy: float):
    """당긴 거리(판 단위, 돌 → 마우스) → (vx, vy, 세기 0~1). 당긴 반대쪽으로 날아간다."""
    d = math.hypot(dx, dy)
    if d <= 0:
        return 0.0, 0.0, 0.0
    power = min(1.0, d / MAXDRAG)
    sp = power * MAXV
    return -dx / d * sp, -dy / d * sp, power


def _collide(va: list, vb: list, nx: float, ny: float) -> bool:
    """두 알 부딪힘 — n 은 a → b 방향. 다가오는 중이면 빠르기를 바꾸고 True(simulate · predict 공용)."""
    rel = (va[0] - vb[0]) * nx + (va[1] - vb[1]) * ny
    if rel <= 0:
        return False
    ma = mb = 1.0
    heavy = 1.0 + RECOIL * min(1.0, rel / RECOIL_V)
    if vb[0] == 0.0 and vb[1] == 0.0:
        mb = heavy                # b 가 서 있다 — 판에 붙어 버틴다
    elif va[0] == 0.0 and va[1] == 0.0:
        ma = heavy
    imp = (1 + REST) * rel / (1.0 / ma + 1.0 / mb)
    va[0] -= imp / ma * nx
    va[1] -= imp / ma * ny
    vb[0] += imp / mb * nx
    vb[1] += imp / mb * ny
    return True


def _slide(x: float, y: float, vx: float, vy: float):
    """혼자 미끄러져 멈출 자리(마찰만)."""
    sp = math.hypot(vx, vy)
    if sp <= 0:
        return x, y
    d = sp * sp / (2 * DECEL)
    return x + vx / sp * d, y + vy / sp * d


def predict(stones: list, shot_id: int, vx: float, vy: float) -> dict:
    """겨누는 동안 보여 줄 예상(v1.60) — 처음 부딪히는 알 · 닿는 자리 · 부딪힌 뒤 두 알이 갈 곳.

    처음 한 번 부딪힘까지만 본다(그 뒤 다른 알과 또 부딪히는 것은 모른다 — '예상').
    → {"end": 친 알이 멈출 자리(안 부딪히면), "hit": 맞을 알 id | None, "contact": 닿는 순간 친 알 자리,
       "me_after": 친 알이 멈출 자리, "it_after": 맞은 알이 멈출 자리}
    """
    me = next((s for s in stones if s.get("id") == shot_id and s.get("a")), None)
    sp = math.hypot(vx, vy)
    if me is None or sp <= 0:
        return {"end": None, "hit": None}
    ux, uy = vx / sp, vy / sp
    reach = sp * sp / (2 * DECEL)
    best = None
    for s in stones:
        if not s.get("a") or s.get("id") == shot_id:
            continue
        ox, oy = s["x"] - me["x"], s["y"] - me["y"]
        along = ox * ux + oy * uy
        if along <= 0:
            continue
        side2 = (ox * ox + oy * oy) - along * along
        if side2 >= (2 * R) ** 2:
            continue
        t = along - math.sqrt((2 * R) ** 2 - side2)          # 닿을 때까지 갈 거리
        if 0 <= t <= reach and (best is None or t < best[0]):
            best = (t, s)
    if best is None:
        return {"end": _slide(me["x"], me["y"], vx, vy), "hit": None}
    t, s = best
    cx, cy = me["x"] + ux * t, me["y"] + uy * t
    v_at = math.sqrt(max(0.0, sp * sp - 2 * DECEL * t))
    va, vb = [ux * v_at, uy * v_at], [0.0, 0.0]
    d = math.hypot(s["x"] - cx, s["y"] - cy) or 1.0
    _collide(va, vb, (s["x"] - cx) / d, (s["y"] - cy) / d)
    return {"end": None, "hit": s["id"], "contact": (cx, cy),
            "me_after": _slide(cx, cy, va[0], va[1]), "it_after": _slide(s["x"], s["y"], vb[0], vb[1])}


def simulate(stones: list, shot_id: int, vx: float, vy: float, frames: bool = True):
    """튕기기 → (그림들, 끝 자리). 그림 = [{id: (x, y, a)}] 60장/초. 끝 자리 = stones 와 같은 꼴(소수 한 자리)."""
    st = [dict(s, x=float(s["x"]), y=float(s["y"])) for s in stones]
    vel = {s["id"]: [0.0, 0.0] for s in st}
    if shot_id in vel:
        vel[shot_id] = [float(vx), float(vy)]
    out_frames = []
    steps = int(MAX_SEC / DT)
    dec = DECEL * DT
    for k in range(steps):
        live = [s for s in st if s["a"]]
        # 1) 움직이기
        for s in live:
            v = vel[s["id"]]
            s["x"] += v[0] * DT
            s["y"] += v[1] * DT
        # 2) 부딪힘(같은 무게 · 거의 탄성) — id 차례로 늘 같은 순서
        for i in range(len(live)):
            a = live[i]
            for j in range(i + 1, len(live)):
                b = live[j]
                ddx, ddy = b["x"] - a["x"], b["y"] - a["y"]
                d2 = ddx * ddx + ddy * ddy
                if d2 >= (2 * R) ** 2 or d2 == 0:
                    continue
                d = math.sqrt(d2)
                nx, ny = ddx / d, ddy / d
                _collide(vel[a["id"]], vel[b["id"]], nx, ny)
                push = (2 * R - d) / 2
                a["x"] -= nx * push
                a["y"] -= ny * push
                b["x"] += nx * push
                b["y"] += ny * push
        # 3) 마찰 · 떨어지기
        moving = False
        for s in live:
            v = vel[s["id"]]
            sp = _len(v[0], v[1])
            if sp <= dec:
                v[0] = v[1] = 0.0
            else:
                f = (sp - dec) / sp
                v[0] *= f
                v[1] *= f
                moving = True
            if not (0.0 <= s["x"] <= BOARD and 0.0 <= s["y"] <= BOARD):
                s["a"] = False
                v[0] = v[1] = 0.0
        if frames and (k % FRAME_EVERY == 0 or not moving):
            out_frames.append({s["id"]: (s["x"], s["y"], s["a"]) for s in st})
        if not moving:
            break
    final = [{"id": s["id"], "c": s["c"], "x": round(s["x"], 1), "y": round(s["y"], 1), "a": bool(s["a"])}
             for s in sorted(st, key=lambda q: q["id"])]
    return out_frames, final
