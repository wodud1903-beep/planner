"""숨은 알까기(v1.58) — 판 · 돌 · 튕기기 물리(화면 없이 셈만).

판은 0~1000 정사각, 돌 반지름 R. 흑이 아래(y 큰 쪽) · 백이 위에 N 알씩(서버 rules.ts alkInit 과 같다).
한 차례 = 내 돌 하나를 끌어당겼다 놓아 튕긴다(새총처럼 — 당긴 반대쪽으로, 당긴 길이만큼 세게).
돌끼리 부딪히면 튕겨 나가고(거의 탄성 충돌), 판 바닥 마찰로 멈춘다. 가운데가 판 밖으로 나간 돌은 떨어진다.
상대 돌을 모두 떨어뜨리면 이긴다.

쏜 사람 PC 가 simulate 로 끝 자리를 셈해 서버에 보내고, 상대 PC 는 같은 shot 으로 같은 움직임을 그린 뒤
서버가 준 끝 자리로 맞춘다(소수 끝자리 차이가 있어도 끝은 같다).
"""

from __future__ import annotations

import math

BOARD = 1000.0
N = 7                     # 한 사람 돌 수
R = 24.0                  # 돌 반지름
MAXV = 1500.0             # 가장 세게 튕길 때 처음 빠르기(판 단위/초) — 혼자 미끄러지면 판 1.6개쯤
MAXDRAG = 300.0           # 이만큼 당기면 100%
DECEL = 700.0             # 바닥 마찰 — 빠르기가 초마다 이만큼 준다
REST = 0.9                # 부딪힘 탄성(1 = 완전 탄성)
DT = 1.0 / 240.0          # 셈 한 걸음
FRAME_EVERY = 4           # 그림 한 장 = 4 걸음(60장/초)
MAX_SEC = 12.0            # 아무리 길어도 이 시간이면 끝
MIN_POWER = 0.03          # 이보다 약하게 당기면 쏘지 않는다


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
                va, vb = vel[a["id"]], vel[b["id"]]
                rel = (va[0] - vb[0]) * nx + (va[1] - vb[1]) * ny
                if rel > 0:
                    imp = (1 + REST) / 2 * rel
                    va[0] -= imp * nx
                    va[1] -= imp * ny
                    vb[0] += imp * nx
                    vb[1] += imp * ny
                push = (2 * R - d) / 2
                a["x"] -= nx * push
                a["y"] -= ny * push
                b["x"] += nx * push
                b["y"] += ny * push
        # 3) 마찰 · 떨어지기
        moving = False
        for s in live:
            v = vel[s["id"]]
            sp = math.hypot(v[0], v[1])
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
