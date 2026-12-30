"""직원 정산(v1.69.0) — 지점장이 클로드 코드로 만든 '직원 정산 관리' 홈페이지를 두 앱 안으로 옮긴 것.

지점장: "기존에 있던 로그인 코드를 삭제하고, 기존의 구글 로그인 시스템으로 하면 될것같아.
        내가 회원목록을 보고 이름,직급을 정해주면 될것같아. 구글 로그인 한 사람중 내가 권한을 준 사람만
        해당 메뉴가 생기도록 만들어줘."

  · 자료는 홈페이지가 쓰던 그대로(Supabase 'jaeyoung2' 의 st_employees · st_settlements · st_items) — 옮기지 않는다.
  · 로그인: 앱의 구글 토큰을 정산 서버(함수 settle)의 st_login 에 보낸다 → 서버가 구글에 직접 물어 이메일을 정하고,
    지점장이 그 이메일을 이어 둔(사용 중) 직원이면 정산 세션(12시간)을 준다. 아니면 'no_access' — 메뉴를 숨긴다.
  · 그 뒤 읽고 쓰기는 홈페이지와 같은 st_* 함수(rpc)를 그 세션으로 부른다(확정된 정산서 잠금 · 관리자만 지급률 ·
    책상비 · 확정 같은 규칙은 모두 서버 함수가 지킨다 — 여기서 막는 것은 보기 좋게 하려는 것뿐).
  · 계산식은 홈페이지 calc.ts 를 한 줄씩 옮겼다(검사가 홈페이지와 같은 값을 내는지 본다).
일정관리기(planner/settle.py)와 업무자료검색(kbsearch/settle.py)이 같은 파일을 쓴다. Qt 를 모른다.
"""

from __future__ import annotations

import math
import re
import sys
import threading
from datetime import date

import requests

SB_URL = "https://tviswxsnhmsgwbujrlbk.supabase.co"
LOGIN_URL = SB_URL + "/functions/v1/settle"         # 구글 토큰을 확인하는 정산 서버(supabase/functions/settle)
RPC_URL = SB_URL + "/rest/v1/rpc/"
KEY = "sb_publishable_RYwAEsQlsiGhAgy_rAnOOA_4e6K24un"  # 공개용 열쇠(members.ONLINE_KEY 와 같다)
ENABLED = sys.platform == "win32"     # 직원 PC(윈도)에서만 저절로 묻는다 — 검사(리눅스)가 진짜 서버로 보내지 않게
CHECK_MS = 30 * 60 * 1000             # 켜 둔 동안 30분마다 다시 묻는다(권한을 주거나 거두면 메뉴가 따라간다)

# ------------------------------------------------------------------ 홈페이지 calc.ts 그대로

CARD_PAYMENT = {"미결제": 0, "1개월": -66000, "3개월": -198000, "6개월": -396000, "1년": -792000}
RANKS = ["사원", "주임", "대리", "과장", "차장", "팀장", "부지점장", "지점장", "본부장"]
PROMO_LEVELS = ["미달성", "주임_5대이상", "과장_9대이상", "과장_12대이상", "과장_15대이상", "과장_18대이상",
                "과장_21대이상", "과장_24대이상"]
DB_ROUTES = ["에이원", "기존거래처", "소개건"]
PRODUCTS = ["렌트", "리스", "할부", "일시불", "중고할부"]
FINANCES = ["KB캐피탈", "현대캐피탈", "농협캐피탈", "하나캐피탈", "신한카드", "우리카드", "현대카드", "BNK캐피탈",
            "IM캐피탈", "MG캐피탈", "메리츠캐피탈", "롯데캐피탈", "롯데렌터카", "SK렌터카", "JB우리캐피탈",
            "우리금융캐피탈"]
RATES = [0.4, 0.5]          # 고를 수 있는 지급률(v1.70.0 지점장: "40%, 50% 두가지만") — 홈페이지는 30~60%
# 단추가 [저장] 이라 상태 이름도 '저장완료'(v1.84.0 — 예전 '제출완료')
STATUS_LABEL = {"none": "미작성", "draft": "작성중", "submitted": "저장완료", "confirmed": "확정"}
# 팀(v1.71.0 지점장: "1팀이면 1팀관리자가 최상단, 아래에 1팀 팀원 · 2팀이면 2팀관리자가 1팀 아래에 최상단") — 1~9, 비우면 미지정
TEAMS = list(range(1, 6))
NO_TEAM = "팀 미지정"
TEXT_FIELDS = ("db_route", "finance", "product", "customer", "car_model")
NUM_FIELDS = ("car_price", "fee", "supplies", "payback", "deduction")
MIN_ROWS = 5


def num(v) -> float:
    """숫자로(못 읽으면 0) — calc.ts num()."""
    if isinstance(v, bool):
        return 0.0
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(v) else 0.0
    try:
        f = float(str(v).strip()) if v is not None and str(v).strip() != "" else 0.0
    except ValueError:
        return 0.0
    return f if math.isfinite(f) else 0.0


def js_round(v: float) -> int:
    """자바스크립트 Math.round 와 같게(.5 는 위로) — 파이썬 round 는 짝수 쪽으로 가 1원씩 어긋난다."""
    return int(math.floor(num(v) + 0.5))


def rank_rate(rank: str) -> float:
    return 0.4 if rank in ("사원", "주임", "대리") else 0.5


def pct(rate) -> str:
    """0.4 → '40%' · 0.355 → '35.5%'."""
    v = js_round(num(rate) * 1000) / 10
    return (f"{v:.1f}".rstrip("0").rstrip(".")) + "%"


def won(v) -> str:
    """원 — 0 이면 '-'."""
    r = js_round(v)
    return "-" if r == 0 else f"{r:,}"


def month_label(m: str) -> str:
    y, mm = (m or "").split("-")[:2]
    return f"{y}년 {int(mm)}월"


def this_month(today=None) -> str:
    d = today or date.today()
    return f"{d.year:04d}-{d.month:02d}"


def shift_month(m: str, k: int) -> str:
    y, mm = (int(x) for x in m.split("-")[:2])
    t = y * 12 + (mm - 1) + k
    return f"{t // 12:04d}-{t % 12 + 1:02d}"


def valid_month(m) -> bool:
    return bool(re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", str(m or "")))


def blank_item() -> dict:
    return {"db_route": "", "finance": "", "product": "", "customer": "", "car_model": "",
            "car_price": 0, "fee": 0, "supplies": 0, "payback": 0, "deduction": 0}


def clean_items(items) -> list:
    """서버 항목 → 편집용(빈 글자 · 숫자로) + 5줄은 채운다 — Editor.tsx m()."""
    out = []
    for a in items or []:
        it = {k: str(a.get(k) or "") for k in TEXT_FIELDS}
        it.update({k: num(a.get(k)) for k in NUM_FIELDS})
        out.append(it)
    while len(out) < MIN_ROWS:
        out.append(blank_item())
    return out


def is_blank(it: dict) -> bool:
    return not any(str(it.get(k) or "").strip() for k in TEXT_FIELDS) and not any(num(it.get(k)) for k in NUM_FIELDS)


def calc_row(fee, supplies, payback, rate) -> dict:
    """한 줄 — H 수수료(VAT제외) → I ×1.1 → K −용품비 → L ÷1.1 → N −페이백 → O·Q ×지급률 → P 3.3% → R = Q−P."""
    e, g, h = num(fee), num(supplies), num(payback)
    i = 1.1 * e
    j = i - g
    k = j / 1.1
    l_ = k - h
    m = l_ * rate
    n = 0.033 * m
    o = l_ * rate
    return {"I": i, "K": j, "L": k, "N": l_, "O": m, "P": n, "Q": o, "R": o - n}


def _is_car(it) -> bool:
    return str(it.get("product") or "").strip() != ""


def _is_rent(it) -> bool:
    return bool(re.search("렌트|리스", str(it.get("product") or "")))


def calc_settlement(items, rate, desk_fee, promo_amount, card_payment) -> dict:
    """정산서 전체 — calc.ts calcSettlement. 최종 = ΣR − 책상비 + (Σ차비/실적이관 + 카판결제) × 50%."""
    g = num(rate)
    items = list(items or [])
    rows = [calc_row(a.get("fee"), a.get("supplies"), a.get("payback"), g) for a in items]
    promo = calc_row(promo_amount, 0, 0, 0.5)
    sum_q = sum(r["Q"] for r in rows) + promo["Q"]
    sum_r = sum(r["R"] for r in rows) + promo["R"]
    sum_tax = sum(r["P"] for r in rows) + promo["P"]
    item_ded = sum(num(a.get("deduction")) for a in items)
    card = CARD_PAYMENT.get(card_payment or "", 0)
    sum_s = item_ded + card
    desk = num(desk_fee)
    support = sum(num(a.get("supplies")) + num(a.get("payback")) for a in items)
    ag = sum(num(a.get("fee")) for a in items) + num(promo_amount)
    cars = [a for a in items if _is_car(a)]
    rent = len([a for a in cars if _is_rent(a)])
    deal = sum(num(a.get("fee")) for a in cars)
    return {"rows": rows, "promo": promo, "sumQ": sum_q, "sumR": sum_r, "sumTax": sum_tax,
            "itemDeduction": item_ded, "cardDeduction": card, "sumS": sum_s, "deskFee": desk,
            "final": sum_r - desk + 0.5 * sum_s, "support": support, "ag": ag, "expected": ag - support,
            "rentLease": rent, "installment": len(cars) - rent, "cars": len(cars), "dealFee": deal,
            "avgPerCar": deal / len(cars) if cars else 0}


def bundle_rate(b: dict) -> float:
    s = b.get("settlement") or {}
    e = b.get("employee") or {}
    return num(s["rate"]) if s.get("rate") is not None else num(e.get("rate"))


def bundle_desk(b: dict) -> float:
    s = b.get("settlement") or {}
    e = b.get("employee") or {}
    return num(s["desk_fee"]) if s.get("desk_fee") is not None else num(e.get("desk_fee"))


def team_of(e: dict):
    """직원의 팀 번호(1~9) — 없거나 이상하면 None."""
    try:
        t = int((e or {}).get("team"))
    except (TypeError, ValueError):
        return None
    return t if 1 <= t <= 9 else None


def team_label(t) -> str:
    return f"{t}팀" if t else NO_TEAM


def team_key(e: dict) -> tuple:
    """줄 차례 — 1팀(관리자 → 팀원) · 2팀(관리자 → 팀원) … · 팀 미지정은 맨 아래. 같은 자리는 서버 차례 그대로."""
    t = team_of(e)
    return (t or 99, 0 if (e or {}).get("role") == "admin" else 1)


def sort_team(rows: list) -> list:
    return sorted(rows or [], key=team_key)


def summarize(bundles) -> dict:
    """관리자 '정산 현황' — summary.ts. 정산서가 없는 직원의 실 지급액은 0(책상비만 빠지지 않게)."""
    rows = []
    for b in bundles or []:
        s = b.get("settlement")
        e = b.get("employee") or {}
        c = calc_settlement(b.get("items") or [], num((s or {}).get("rate")) if s and s.get("rate") is not None
                            else num(e.get("rate")), num(s.get("desk_fee")) if s else 0,
                            num((s or {}).get("promo_amount")), (s or {}).get("card_payment") or "미결제")
        rows.append({"id": e.get("id"), "name": e.get("name") or "", "rank": e.get("rank") or "",
                     "team": team_of(e), "role": e.get("role") or "staff",
                     "status": (s or {}).get("status") or "none", "updated_at": (s or {}).get("updated_at"),
                     "support": c["support"], "ag": c["ag"], "expected": c["expected"],
                     "final": c["final"] if s else 0, "avgPerCar": c["avgPerCar"], "rentLease": c["rentLease"],
                     "installment": c["installment"], "cars": c["cars"], "dealFee": c["dealFee"],
                     "memo": (s or {}).get("memo") or ""})
    rows = sort_team(rows)

    def tot(k):
        return sum(num(r[k]) for r in rows)
    n = len(rows) or 1
    totals = {k: tot(k) for k in ("support", "ag", "expected", "final", "rentLease", "installment", "cars",
                                  "dealFee")}
    for k in ("rentLease", "installment", "cars"):
        totals[k] = int(totals[k])                 # 대수는 정수로(2.0 이 아니라 2)
    totals["avgPerCar"] = totals["dealFee"] / totals["cars"] if totals["cars"] else 0
    averages = {k: totals[k] / n for k in ("support", "ag", "expected", "final", "cars")}
    return {"rows": rows, "totals": totals, "averages": averages}


CSV_HEAD = ["팀", "이름", "직급", "상태", "용품지원 대납/페이백", "AG 수수료 대리점수당", "예상금액<공제전>", "실 지급 급여액",
            "대당 평균 수수료", "렌트/리스", "할부/일시불", "총 대수", "메모"]


def csv_lines(month: str, sm: dict) -> list:
    """엑셀(CSV) — 홈페이지 /admin/export 와 같은 칸."""
    lines = [[f"{month} 정산 현황"], CSV_HEAD]
    for r in sm["rows"]:
        lines.append([team_label(r.get("team")), r["name"], r["rank"], STATUS_LABEL.get(r["status"], r["status"]), js_round(r["support"]),
                      js_round(r["ag"]), js_round(r["expected"]), js_round(r["final"]), js_round(r["avgPerCar"]),
                      r["rentLease"], r["installment"], r["cars"], r["memo"]])
    t, a = sm["totals"], sm["averages"]
    lines.append(["총 금액", "", "", "", js_round(t["support"]), js_round(t["ag"]), js_round(t["expected"]),
                  js_round(t["final"]), js_round(t["avgPerCar"]), t["rentLease"], t["installment"], t["cars"], ""])
    lines.append(["평균 금액", "", "", "", js_round(a["support"]), js_round(a["ag"]), js_round(a["expected"]),
                  js_round(a["final"]), "", "", "", round(a["cars"], 1), ""])
    return lines


# ------------------------------------------------------------------ 정산 불러오기(v1.73.0)
# 지점장: "일정관리기를 쓰는 사람은 고객관리에 있는 고객들을 자동으로 넘겨줄 수 있어? 출고일 기준으로 해당 월에 맞게
# 고객명, 차종, 금융사, 차량가, 수수료 정도만 — 나머지 용품비 등 상세정보는 별도 입력. 개인정산서에 '정산 불러오기'."
# 고객관리 시트의 칸(sheets.FIELDS 의 열쇠): customer 고객명 · model 차종 · finance 금융사 · price 차량가격 ·
# fee 금융수수료 · incentive 대리점 수당 · deliver_date 출고일 · status 진행현황 · kind 출고유형.
# v1.75.0 지점장: "정산내역 불러올 때 대리점수당 및 금융수수료 둘 다 옮겨지도록".
# v1.77.0 지점장: "같은 정산서가 2줄로 기재되고 있어 — 고객 1명으로 입력되고 수수료 부분에 금융수수료 + 대리점수당
# 합산으로" → 한 고객 한 줄, 수수료 = 금융수수료 + 대리점수당. v1.75~1.76 이 따로 넣은 '차종 (대리점수당)' 줄은
# 불러오기를 다시 누르면 그 고객 줄 수수료에 더해 한 줄로 합친다(fold_incentive_rows).
CANCEL_WORD = "취소"
INCENTIVE_TAG = "대리점수당"


def _money(v) -> float:
    """'₩57,035,000' · '1,200,000원' · '(1,000)' → 숫자. 못 읽으면 0."""
    t = str(v or "").strip()
    if not t:
        return 0.0
    neg = t.startswith("(") and t.endswith(")") or "-" in t
    m = re.sub(r"[^0-9.]", "", t)
    try:
        f = float(m) if m else 0.0
    except ValueError:
        return 0.0
    return -f if neg else f


def _parse_date(d):
    """출고일 글 → date('2026. 12. 3' · '2026-12-03' · '2026년 12월 3일' · '26.12.3'). 못 읽으면 None.
    일정관리기는 sheets.parse_date(더 넓게 읽는다)를 넘긴다."""
    from datetime import date as _date
    if isinstance(d, _date):
        return d
    m = re.match(r"^\s*(\d{2,4})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})", str(d or ""))
    if not m:
        return None
    y = int(m.group(1))
    try:
        return _date(y + 2000 if y < 100 else y, int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def _product_of(c: dict) -> str:
    """출고유형에 렌트 · 리스 · 할부 · 일시불 · 중고할부가 적혀 있으면 그것(차량 대수에 든다). 아니면 빈칸."""
    t = str(c.get("kind") or "")
    for p in ("중고할부", "렌트", "리스", "할부", "일시불"):
        if p in t:
            return p
    return ""


def customer_fee(c: dict) -> float:
    """정산서 수수료 칸 = 금융수수료 + 대리점 수당(v1.77.0)."""
    return _money(c.get("fee")) + _money(c.get("incentive"))


def customer_items(c: dict) -> list:
    """고객관리 한 줄 → 정산서 한 줄(기본 정보만) — 수수료는 금융수수료 + 대리점수당 합계."""
    it = blank_item()
    it.update(customer=str(c.get("customer") or "").strip(), car_model=str(c.get("model") or "").strip(),
              finance=str(c.get("finance") or "").strip(), product=_product_of(c),
              car_price=_money(c.get("price")), fee=customer_fee(c))
    return [it]


def customers_for_month(customers, month: str, parse_date=None) -> list:
    """고객관리 줄들 중 출고일이 그 달인 것(취소 · 고객명 없는 줄은 빼고) → 정산서 줄(기본 정보만), 출고일 차례.
    한 고객 한 줄 · 수수료 = 금융수수료 + 대리점수당. parse_date: 출고일 글 → date."""
    pd = parse_date or _parse_date
    picked = []
    for c in customers or []:
        name = str(c.get("customer") or "").strip()
        if not name or str(c.get("status") or "").strip() == CANCEL_WORD:
            continue
        d = pd(c.get("deliver_date"))
        if d is None or f"{d.year:04d}-{d.month:02d}" != month:
            continue
        picked.append((d, customer_items(c)))
    picked.sort(key=lambda x: x[0])
    return [it for _d, its in picked for it in its]


def customer_choices(customers, parse_date=None) -> list:
    """[수동 불러오기] 창에 보일 고객관리 목록 — 고객명 있는 줄 모두(취소도 보이되 진행현황으로 알 수 있게).
    → [{customer, model, finance, kind, status, date(date|None), month('YYYY-MM'|''), fee, incentive, items}],
    출고일 늦은 차례(출고일 없는 줄은 뒤)."""
    pd = parse_date or _parse_date
    out = []
    for c in customers or []:
        name = str(c.get("customer") or "").strip()
        if not name:
            continue
        try:
            d = pd(c.get("deliver_date"))
        except Exception:                           # 이상한 날짜 글 — 출고일 없는 줄로
            d = None
        out.append({"customer": name, "model": str(c.get("model") or "").strip(),
                    "finance": str(c.get("finance") or "").strip(), "kind": str(c.get("kind") or "").strip(),
                    "status": str(c.get("status") or "").strip(), "date": d,
                    "month": f"{d.year:04d}-{d.month:02d}" if d else "",
                    "fee": _money(c.get("fee")), "incentive": _money(c.get("incentive")), "items": customer_items(c)})
    out.sort(key=lambda x: (x["date"] is None, -(x["date"].toordinal() if x["date"] else 0)))
    return out


def _same_deal(a: dict, b: dict) -> bool:
    k = lambda it: (re.sub(r"\s+", "", str(it.get("customer") or "")), re.sub(r"\s+", "", str(it.get("car_model") or "")))  # noqa: E731
    return k(a) == k(b)


def has_deal(items, it: dict) -> bool:
    """정산서 줄들에 이미 그 고객(이름 · 차종 — 대리점수당 줄은 차종 뒤 표시까지)이 있나."""
    return any(_same_deal(it, x) for x in items or [] if not is_blank(x))


def _incentive_base(it: dict):
    """v1.75~1.76 이 따로 넣은 대리점수당 줄이면 그 고객 줄의 차종('BMW 520i (대리점수당)' → 'BMW 520i'). 아니면 None."""
    model = str(it.get("car_model") or "").strip()
    tag = f"({INCENTIVE_TAG})"
    if not model.endswith(tag) or str(it.get("product") or "").strip() or is_blank(it):
        return None
    return model[:-len(tag)].strip()


def fold_incentive_rows(items) -> tuple:
    """따로 있는 '차종 (대리점수당)' 줄을 같은 고객 · 차종 줄의 수수료에 더하고 지운다(그 줄에 적은 용품비 · 페이백 ·
    차비도 함께 더한다 — 버리지 않게). 짝이 되는 고객 줄이 없으면 그대로 둔다. → (새 줄 목록, 합친 수)."""
    out = [dict(it) for it in items or []]
    n = 0
    i = 0
    while i < len(out):
        base = _incentive_base(out[i])
        main = None
        if base is not None:
            probe = dict(out[i], car_model=base)
            main = next((j for j, x in enumerate(out) if j != i and _incentive_base(x) is None
                         and not is_blank(x) and _same_deal(probe, x)), None)
        if main is None:
            i += 1
            continue
        row = out.pop(i)
        if main > i:
            main -= 1
        for k in ("fee", "supplies", "payback", "deduction"):
            out[main][k] = num(out[main].get(k)) + num(row.get(k))
        n += 1
    while len(out) < MIN_ROWS:
        out.append(blank_item())
    return out, n


def merge_customers(items, new) -> tuple:
    """정산서 줄에 불러온 줄을 넣는다 — 이미 있는 고객(이름 · 차종이 같은 줄)은 건너뛰고(고쳐 둔 것을 지키려고),
    빈 줄부터 채운 뒤 뒤에 붙인다. → (새 줄 목록, 넣은 수, 건너뛴 수)."""
    out = [dict(it) for it in items or []]
    added = skipped = 0
    for it in new or []:
        if has_deal(out, it):
            skipped += 1
            continue
        slot = next((i for i, x in enumerate(out) if is_blank(x)), None)
        if slot is None:
            out.append(dict(it))
        else:
            out[slot] = dict(it)
        added += 1
    while len(out) < MIN_ROWS:
        out.append(blank_item())
    return out, added, skipped


def import_summary(items, new) -> dict:
    """넣기 전 알림 글에 쓸 셈 — 새로 들어갈 고객 이름(차례대로) · 이미 있는 고객 이름."""
    add_names, skip_names, seen = [], [], []
    for it in new or []:
        nm = it.get("customer", "")
        if has_deal(items, it) or has_deal(seen, it):
            skip_names.append(nm)
            continue
        seen.append(it)
        add_names.append(nm)
    return {"add": add_names, "skip": skip_names, "rows": len(seen)}


# 저장할 때 보낼 수 있는 부분(v1.79.0) — 고친 부분만 보낸다. 서버(st_save_settlement)는 보내지 않은 칸을 그대로 둔다
# (items 가 없으면 줄도 그대로). 그래서 관리자가 지급률만 바꾸거나 [저장] 만 눌러도, 그새 직원이 다른 곳에서 고친 줄을
# 내 화면의 옛 줄로 덮어쓰지 않는다.
PARTS = ("items", "promo_level", "promo_amount", "card_payment", "memo", "rate", "desk_fee")


def payload(items, promo_level, promo_amount, card_payment, memo, status=None, rate=None, desk_fee=None,
            parts=None) -> dict:
    """저장할 내용 — 빈 줄은 서버도 버리지만 여기서도 뺀다. parts 를 주면 그 부분만(None 이면 전부)."""
    d = {"promo_level": promo_level or "미달성", "promo_amount": num(promo_amount),
         "card_payment": card_payment if card_payment in CARD_PAYMENT else "미결제", "memo": memo or "",
         "items": [{**{k: str(it.get(k) or "").strip() for k in TEXT_FIELDS},
                    **{k: num(it.get(k)) for k in NUM_FIELDS}} for it in items if not is_blank(it)]}
    if rate is not None:
        d["rate"] = num(rate)
    if desk_fee is not None:
        d["desk_fee"] = num(desk_fee)
    if parts is not None:
        d = {k: v for k, v in d.items() if k in parts}
    if status:
        d["status"] = status
    return d


def stamp(b: dict) -> tuple:
    """정산서가 서버에서 바뀌었나 견줄 표 — 저장할 때마다 서버가 updated_at 을 새로 찍는다(줄 · 메모 · 상태 모두).
    정산서가 아직 없을 때는 직원 기본값(지급률 · 책상비 · 이름 · 직급)이 화면을 정한다."""
    s = (b or {}).get("settlement") or {}
    e = (b or {}).get("employee") or {}
    if s:
        return ("s", str(s.get("updated_at") or ""), str(s.get("status") or ""))
    return ("e", str(e.get("id") or ""), num(e.get("rate")), num(e.get("desk_fee")), str(e.get("name") or ""),
            str(e.get("rank") or ""))


def shape(b: dict) -> dict:
    """정산서 묶음에서 화면에 보이는 내용만 — 화면과 서버가 같은 내용인가 견줄 때(v1.79.0). 빈 줄 · 앞뒤 공백 ·
    숫자 꼴(1000 · 1000.0 · "1000") · 줄바꿈 꼴은 같은 것으로 본다."""
    b = b or {}
    s = b.get("settlement") or {}
    e = b.get("employee") or {}
    memo = str(s.get("memo") or "").replace("\r\n", "\n").replace("\r", "\n")
    d = payload(b.get("items") or [], s.get("promo_level"), s.get("promo_amount"), s.get("card_payment"), memo,
                rate=bundle_rate(b), desk_fee=bundle_desk(b))
    d["status"] = str(s.get("status") or "none")
    d["who"] = [str(e.get("name") or ""), str(e.get("rank") or "")]
    return d


# ------------------------------------------------------------------ 서버

PART_LABEL = {"items": "정산 줄", "promo_level": "프로모션", "promo_amount": "프로모션 금액", "card_payment": "카판결제",
              "memo": "메모", "rate": "지급률", "desk_fee": "책상비"}


def diff_text(mine: dict, theirs: dict, parts) -> str:
    """두 묶음에서 다른 곳을 짧게 — "2번 줄(홍길동) · 메모". 어느 쪽을 남길지 고를 때 보인다(v1.84.0)."""
    a, b = shape(mine), shape(theirs)
    out = []
    for p in parts:
        if p != "items":
            if a.get(p) != b.get(p):
                out.append(PART_LABEL.get(p, p))
            continue
        x, y = a["items"], b["items"]
        rows = [i for i in range(max(len(x), len(y))) if (x[i] if i < len(x) else None) != (y[i] if i < len(y) else None)]
        for i in rows[:3]:
            who = (y[i] if i < len(y) else x[i]).get("customer") or (x[i] if i < len(x) else {}).get("customer") or ""
            out.append(f"{i + 1}번 줄" + (f"({who})" if who else ""))
        if len(rows) > 3:
            out.append(f"그 밖에 {len(rows) - 3}줄")
    return " · ".join(out)


def overlay(theirs: dict, mine: dict, parts) -> dict:
    """서버 묶음 theirs 에 내 화면(mine)의 parts 만 얹는다 — 겹친 곳은 서버 것으로 하고 나머지 내 고침은 살릴 때."""
    b = {**(theirs or {}), "settlement": dict((theirs or {}).get("settlement") or {})}
    s = (mine or {}).get("settlement") or {}
    for p in parts:
        if p == "items":
            b["items"] = [dict(x) for x in (mine or {}).get("items") or []]
        elif p in s:
            b["settlement"][p] = s[p]
    return b


def save_checked(session, employee_id, month: str, data: dict, base: dict, sent: dict) -> dict:
    """정산서를 저장하되, 그 사이 다른 곳에서 **같은 부분** 을 고쳤으면 덮어쓰지 않고 SettleError('conflict') (v1.84.0).

    base  — {부분: 표(marks)} 고치기 전에 본 서버 표. 저장되면 보낸 부분의 표를 새것으로 바꾼다(다음 저장이 내 앞
            저장과 다투지 않게 — 저장은 한 줄로 보내므로 여기서 바꾸면 된다).
    sent  — {부분: 내용} 답을 못 받은 저장. 실은 서버에 들어갔을 수 있다 — 서버 것이 이것과 같으면 내 것이다.
    충돌이면 오류에 parts(부분들) · theirs(지금 서버 묶음)를 단다."""
    parts = [p for p in PARTS if p in data]

    def send():
        marks = {p: base[p] for p in parts if base.get(p)}
        return session.save(employee_id, month, {**data, "base": marks} if marks else data) or {}
    try:
        try:
            b = send()
        except SettleError as e:
            if e.code != "conflict":
                raise
            cur = session.get(employee_id, month) or {}
            now, marks = shape(cur), cur.get("marks") or {}
            if not e.parts or any(p not in sent or now.get(p) != sent[p] for p in e.parts):
                e.theirs = cur
                raise
            base.update({p: marks.get(p) for p in e.parts})       # 답을 못 받은 내 저장이었다 — 그 위에 다시
            b = send()
    except SettleError as e:
        if e.code in ("net", "http"):
            mine = shape({"items": data.get("items") or [], "settlement": data})
            sent.update({p: mine[p] for p in parts})
        raise
    marks = b.get("marks") or {}
    for p in parts:
        sent.pop(p, None)
        if marks.get(p):
            base[p] = marks[p]
    return b


def late_month(today=None) -> str:
    """저장하지 않은 직원을 지점장에게 알릴 달(v1.84.0) — 말일 이틀 전부터 그 달, 다음 달 3일까지는 지난 달. 아니면 ""."""
    from datetime import date, timedelta
    d = today or date.today()
    if d.day <= 3:
        return shift_month(f"{d.year}-{d.month:02d}", -1)
    return f"{d.year}-{d.month:02d}" if (d + timedelta(days=3)).month != d.month else ""


def not_saved(bundles) -> list:
    """아직 [저장] 하지 않은(미작성 · 작성중) 사용 중인 직원 이름들 — 팀 차례대로. 관리자는 팀이 있을 때만."""
    es = []
    for b in bundles or []:
        e = (b or {}).get("employee") or {}
        s = (b or {}).get("settlement") or {}
        if not e.get("active", True) or (e.get("role") == "admin" and not team_of(e)):
            continue
        if (s.get("status") or "none") in ("none", "draft"):
            es.append(e)
    return [" ".join(x for x in dict.fromkeys([e.get("name") or "", e.get("rank") or ""]) if x) for e in sort_team(es)]


ERRORS = {
    "conflict": "그 사이 다른 곳에서 같은 곳을 고쳤습니다.",
    "owner_row": "지점장 줄은 지점장만 바꿀 수 있습니다.",
    "owner_role": "관리자로 올리고 내리는 것 · 관리자의 사용 끄기는 지점장만 할 수 있습니다.",
    "no_access": "직원 정산 권한이 없는 계정입니다. 지점장에게 권한을 요청해 주세요.",
    "unauthorized": "정산 로그인이 끝났습니다. 다시 열어 주세요.",
    "forbidden": "이 작업을 할 권한이 없습니다.",
    "locked": "관리자가 확정한 정산서라 고칠 수 없습니다. 수정이 필요하면 관리자에게 요청하세요.",
    "not_found": "직원을 찾지 못했습니다.",
    "cannot_demote_self": "자기 자신의 관리자 권한 · 사용 · 구글 계정은 바꿀 수 없습니다.",
    "email_taken": "이 구글 계정은 이미 다른 직원에 이어져 있습니다.",
    "owner_only": "구글 계정을 잇고 끊는 것은 지점장만 할 수 있습니다.",
    "name_required": "이름을 입력해 주세요.",
    "bad_team": "팀은 1팀 ~ 9팀 중에서 골라 주세요.",
    "auth": "구글 로그인을 확인하지 못했습니다. 다시 로그인해 주세요.",
}


class SettleError(Exception):
    def __init__(self, code: str, text: str = ""):
        super().__init__(text or ERRORS.get(code) or f"서버 오류({code})")
        self.code = code
        self.parts: list = []                  # conflict — 겹친 부분(PARTS 가운데)
        self.theirs: dict | None = None        # conflict — 지금 서버의 묶음(save_checked 가 단다)


def _bearer(auth) -> str:
    try:
        a = str(dict(auth._headers()).get("Authorization") or "")
    except Exception:
        return ""
    return a[7:].strip() if a.startswith("Bearer ") else ""


def _code_of(text: str) -> str:
    for k in ERRORS:
        if re.search(r"\b" + k + r"\b", text or ""):
            return k
    return ""


class Session:
    """한 계정의 정산 세션. login() 뒤 rpc 들을 부른다 — 세션이 끝났으면 한 번 다시 로그인한다."""

    def __init__(self, auth, post=None, timeout: float = 20):
        self.auth = auth
        self._post = post or requests.post
        self.timeout = timeout
        self.token = ""
        self.me: dict = {}
        self._lock = threading.Lock()

    @property
    def is_admin(self) -> bool:
        return (self.me or {}).get("role") == "admin"

    def login(self) -> dict:
        tok = _bearer(self.auth)
        if not tok:
            raise SettleError("auth")
        try:
            r = self._post(LOGIN_URL, json={"action": "st_login"},
                           headers={"x-google-token": tok, "apikey": KEY, "Content-Type": "application/json"},
                           timeout=self.timeout)
        except Exception as e:
            raise SettleError("net", f"서버에 닿지 못했습니다 — 인터넷 연결을 확인해 주세요. ({type(e).__name__})")
        code = getattr(r, "status_code", 0)
        try:
            j = r.json() or {}
        except Exception:
            j = {}
        if code == 200 and j.get("token"):
            with self._lock:
                self.token = str(j["token"])
                self.me = dict(j.get("employee") or {})
            return self.me
        err = str(j.get("error") or "")
        if code == 403 or err == "no_access":
            raise SettleError("no_access")
        if code == 401:
            raise SettleError("auth")
        raise SettleError(err or "http", f"정산 서버 오류(HTTP {code})")

    def _call(self, fn: str, args: dict):
        try:
            r = self._post(RPC_URL + fn, json={"p_token": self.token, **args},
                           headers={"apikey": KEY, "Authorization": "Bearer " + KEY,
                                    "Content-Type": "application/json"}, timeout=self.timeout)
        except Exception as e:
            raise SettleError("net", f"서버에 닿지 못했습니다 — 인터넷 연결을 확인해 주세요. ({type(e).__name__})")
        code = getattr(r, "status_code", 0)
        if 200 <= code < 300:
            try:
                return r.json()
            except Exception:
                return None
        try:
            j = r.json() or {}
            msg = str(j.get("message") or "")
        except Exception:
            msg = str(getattr(r, "text", "") or "")
        c = _code_of(msg)
        err = SettleError(c or "http", "" if c else f"정산 서버 오류(HTTP {code}) {msg[:80]}".strip())
        if c == "conflict":
            err.parts = [p for p in PARTS if p in msg.partition("conflict:")[2].split(",")]
        raise err

    def rpc(self, fn: str, **args):
        if not self.token:
            self.login()
        try:
            return self._call(fn, args)
        except SettleError as e:
            if e.code != "unauthorized":
                raise
        self.login()                       # 세션이 끝났다(12시간 · 권한이 바뀜) — 한 번만 다시
        return self._call(fn, args)

    # 홈페이지와 같은 함수들
    def get(self, employee_id, month: str) -> dict:
        return self.rpc("st_get_settlement", p_employee_id=employee_id, p_month=month) or {}

    def save(self, employee_id, month: str, data: dict) -> dict:
        return self.rpc("st_save_settlement", p_employee_id=employee_id, p_month=month, p_data=data) or {}

    def admin_month(self, month: str) -> list:
        return self.rpc("st_admin_month", p_month=month) or []

    def employees(self) -> list:
        return self.rpc("st_admin_employees") or []

    def save_employee(self, data: dict) -> dict:
        return self.rpc("st_admin_save_employee", p_data=data) or {}

    def logout(self) -> None:
        if self.token:
            try:
                self._call("st_logout", {})
            except Exception:
                pass
        self.token, self.me = "", {}

    def check(self) -> bool | None:
        """이 계정이 정산을 쓸 수 있나 — True / False(권한 없음) / None(서버에 못 닿음 — 지금 모습 그대로 둔다)."""
        if not _bearer(self.auth):
            # 구글 토큰을 못 받았다(인터넷이 잠깐 끊겨 새로 받지 못함 등) — 서버가 "권한 없음" 이라 한 것이 아니다.
            # 모름(None)으로 둔다(v1.79.0 — 예전엔 권한 없음으로 보고 메뉴를 숨기고, 열린 정산 창을 고친 것째 닫았다).
            return None
        try:
            self.login()
            return True
        except SettleError as e:
            if e.code in ("no_access", "auth"):
                self.token, self.me = "", {}
                return False
            return None
