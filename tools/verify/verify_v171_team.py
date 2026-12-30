"""v1.71.0 — 직원 정산 팀(지점장: "1팀이면 1팀관리자가 최상단, 아래에 1팀 팀원 · 2팀이면 2팀관리자가 1팀 아래에
최상단, 아래에 2팀 팀원").

  [1] 차례 — 1팀(관리자 → 팀원) · 2팀 … · 팀 미지정(맨 아래). 같은 자리는 서버 차례 그대로
  [2] 정산 현황 — 팀마다 머리줄 · 관리자는 이름 뒤 '· 관리자' · 엑셀에 팀 칸 · 머리줄을 눌러도 아무 일 없음
  [3] 직원 관리 — 팀 칸(미지정 · 1~5팀) · 바꾼 줄만 팀과 함께 저장
  [4] 정산서 직원 고르기 — 팀이 있는 관리자(팀장)도 · 팀 차례
  [5] 권한 주기 창 — 팀도 함께 정한다 · 회원 목록 칸에 팀
  [6] 서버 SQL — 팀 칸 · 차례 · 관리자도 현황에(관리자로 바꾼 사람의 정산서가 빠지던 것)
검사 자료는 모두 지어낸 것이다.
"""
import pathlib as _pl
_ROOT = _pl.Path(__file__).resolve().parents[2]
import sys as _sys
_sys.path.insert(0, str(_ROOT / "python"))
import os as _os
_os.chdir(_ROOT / "python")

import os
import tempfile
import time

os.environ["APPDATA"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

app = QApplication.instance() or QApplication([])

from planner import settle as st, settle_view as sv  # noqa: E402

FAIL = []


def ok(name, cond, extra=""):
    print(("  OK  " if cond else "  ** FAIL ** ") + name + (("  " + str(extra)) if extra else ""))
    if not cond:
        FAIL.append(name)


def pump(cond=lambda: False, ms=3000):
    t = time.time()
    while time.time() - t < ms / 1000:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return cond()


QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
QMessageBox.information = staticmethod(lambda *a, **k: None)


def E(i, name, rank, role, team, email=None):
    return {"id": i, "name": name, "rank": rank, "role": role, "team": team, "rate": 0.5, "rate_override": None,
            "desk_fee": 400000, "active": True, "email": email}


# 섞인 차례(서버가 옛 판이면 이렇게 올 수도 있다)
EMPS = [E("s2a", "홍길동", "주임", "staff", 2), E("own", "관리자", "관리자", "admin", None, "boss@example.com"),
        E("s0", "김미정", "대리", "staff", None), E("a1", "박팀장", "차장", "admin", 1),
        E("a2", "최팀장", "팀장", "admin", 2), E("s1a", "이일팀", "과장", "staff", 1),
        E("s1b", "정일팀", "사원", "staff", "1")]

print("[1] 차례")
order = [e["id"] for e in st.sort_team(EMPS)]
ok("1팀 관리자 → 1팀 팀원 → 2팀 관리자 → 2팀 팀원 → 미지정(관리자 먼저)",
   order == ["a1", "s1a", "s1b", "a2", "s2a", "own", "s0"], order)
ok("팀 번호 읽기 — 글자 '1' 도 · 이상한 값은 미지정", st.team_of({"team": "1"}) == 1 and st.team_of({"team": 0}) is None
   and st.team_of({"team": "x"}) is None and st.team_of({}) is None and st.team_of({"team": 10}) is None)
ok("이름표", st.team_label(2) == "2팀" and st.team_label(None) == "팀 미지정")
ok("사람 글 — 관리자 표시 · 이름과 직급이 같으면 한 번", sv.person_text(EMPS[3]) == "박팀장 차장 · 관리자"
   and sv.person_text(EMPS[1]) == "관리자 · 관리자" and sv.person_text(EMPS[0]) == "홍길동 주임")

print("[2] 정산 현황")
S = {"status": "submitted", "rate": 0.5, "desk_fee": 400000, "promo_amount": 0, "card_payment": "미결제",
     "memo": "", "updated_at": "2026-12-14T05:00:00Z"}
BUNDLES = [{"employee": e, "settlement": dict(S), "items": [dict(st.blank_item(), product="렌트", fee=1000000)]}
           for e in EMPS if e["id"] != "own"]
sm = st.summarize(BUNDLES)
ok("현황 줄도 팀 차례", [r["id"] for r in sm["rows"]] == ["a1", "s1a", "s1b", "a2", "s2a", "s0"])
ok("줄에 팀 · 권한", sm["rows"][0]["team"] == 1 and sm["rows"][0]["role"] == "admin" and sm["rows"][-1]["team"] is None)
lines = st.csv_lines("2026-12", sm)
ok("엑셀 — 맨 앞에 팀 칸", lines[1][0] == "팀" and lines[2][:2] == ["1팀", "박팀장"] and lines[-3][0] == "팀 미지정")


class Fake:
    def __init__(self):
        self.me = {"id": "own", "role": "admin", "name": "관리자", "rank": "관리자"}
        self.token = "T"
        self.emps = [dict(e) for e in EMPS]
        self.saved = []

    @property
    def is_admin(self):
        return True

    def check(self):
        return True

    def admin_month(self, m):
        return [dict(b) for b in BUNDLES]

    def employees(self):
        return [dict(e) for e in self.emps]

    def get(self, eid, m):
        e = next(x for x in self.emps if x["id"] == eid)
        return {"employee": e, "settlement": dict(S), "items": []}

    def save(self, eid, m, data):
        return self.get(eid, m)

    def save_employee(self, d):
        self.saved.append(d)
        return dict(next((x for x in self.emps if x["id"] == d.get("id")), {}), **d)


fs = Fake()
w = sv.SettleWindow(fs)
t = w.summary.tbl
# 1팀 머리줄 · a1 · s1a · s1b · 2팀 머리줄 · a2 · s2a · 미지정 머리줄 · s0 · 총 · 평균 = 11
ok("팀마다 머리줄 + 총 · 평균", pump(lambda: t.rowCount() == 11), t.rowCount())
ok("머리줄 글 — 팀 · 사람 수", [t.item(r, 0).text() for r in (0, 4, 7)] == ["1팀 · 3명", "2팀 · 2명", "팀 미지정 · 1명"])
ok("머리줄은 한 줄로 이어 붙인다", t.columnSpan(0, 0) == len(sv.SUM_COLS))
ok("1팀 관리자가 1팀 맨 위 · 이름 뒤 '관리자' · 굵게", t.item(1, 0).text() == "박팀장 차장 · 관리자"
   and t.item(1, 0).font().bold() and t.item(2, 0).text() == "이일팀 과장")
ok("2팀 관리자는 1팀 아래 2팀 맨 위", t.item(5, 0).text() == "최팀장 팀장 · 관리자" and t.item(6, 0).text() == "홍길동 주임")
ok("총 금액 · 평균 금액은 맨 아래", t.item(9, 0).text() == "총 금액" and t.item(10, 0).text() == "평균 금액")
opened = []
w.summary.open_employee.connect(opened.append)
w.summary._open(0, 0)
w.summary._open(1, 0)
ok("머리줄을 눌러도 아무 일 없음 · 사람 줄은 그 사람 정산서", opened == ["a1"])
nt = st.summarize([b for b in BUNDLES if b["employee"]["id"] == "s0"])
w.summary._loaded([b for b in BUNDLES if b["employee"]["id"] == "s0"])
ok("팀이 하나도 없으면 머리줄 없이(예전 모습)", t.rowCount() == 3 and t.item(0, 0).text() == "김미정 대리"
   and t.columnSpan(0, 0) == 1 and len(nt["rows"]) == 1)

print("[3] 직원 관리 — 팀 칸")
ok("칸 — 이름 · 팀 · 직급 …", sv.STAFF_COLS[:3] == ["이름", "팀", "직급"])
w.tabs.setCurrentIndex(2)
sp = w.staff
ok("목록도 팀 차례", pump(lambda: sp.tbl.rowCount() == 7)
   and [sp.tbl.item(r, 0).data(Qt.UserRole) for r in range(7)] == ["a1", "s1a", "s1b", "a2", "s2a", "own", "s0"])
cb = sp.tbl.cellWidget(0, 1)
ok("팀 고르기 — 미지정 · 1팀 ~ 5팀 · 지금 팀이 골라져 있다",
   [cb.itemText(i) for i in range(cb.count())] == ["팀 미지정", "1팀", "2팀", "3팀", "4팀", "5팀"]
   and cb.currentData() == 1 and sp.tbl.cellWidget(6, 1).currentData() is None)
sp.save()
ok("안 바꾸면 보내지 않는다", fs.saved == [])
sp.tbl.cellWidget(6, 1).setCurrentIndex(sp.tbl.cellWidget(6, 1).findData(2))       # 김미정 → 2팀
sp.tbl.cellWidget(4, 1).setCurrentIndex(0)                                         # 홍길동 → 미지정
sp.save()
ok("바꾼 줄만 팀과 함께 저장(미지정은 빈 값)", pump(lambda: len(fs.saved) == 2)
   and {d["id"]: d["team"] for d in fs.saved} == {"s0": 2, "s2a": ""}, fs.saved)

print("[4] 정산서 직원 고르기")
w._fill_staff(fs.employees())
items = [w.cb_emp.itemText(i) for i in range(w.cb_emp.count())]
ok("팀장(팀 있는 관리자)도 · 팀 차례 · 팀 표시 · 팀 없는 관리자(지점장 줄)는 빠진다",
   items == ["[1팀] 박팀장 차장 · 관리자", "[1팀] 이일팀 과장", "[1팀] 정일팀 사원", "[2팀] 최팀장 팀장 · 관리자",
             "[2팀] 홍길동 주임", "김미정 대리"], items)
w.close()

print("[5] 권한 주기 창 · 회원 목록")
fs.saved.clear()
g = sv.GrantDialog(fs, "New@Example.com")
ok("팀 고르기가 있다", pump(lambda: g.cb_emp.count() == 8) and g.cb_team.count() == 6)
ok("직원 목록도 팀 차례 · 팀 표시", g.cb_emp.itemText(1).startswith("[1팀] 박팀장 차장 · 관리자"))
g.cb_emp.setCurrentIndex(g.cb_emp.findData("a2"))
ok("직원을 고르면 그 팀이 골라진다", g.cb_team.currentData() == 2)
g.cb_emp.setCurrentIndex(0)
g.ed_name.setText("신입")
g.cb_team.setCurrentIndex(g.cb_team.findData(3))
g.grant()
ok("새 직원 — 팀 · 이메일과 함께", pump(lambda: fs.saved) and fs.saved[-1]["team"] == 3
   and fs.saved[-1]["email"] == "new@example.com" and fs.saved[-1]["role"] == "staff")
ok("끝난 글에 팀", pump(lambda: g.result_text.startswith("3팀 신입")), g.result_text)
from planner import members, members_dialog as md  # noqa: E402
members.fetch = lambda auth, get=None: [{"email": "boss@example.com", "apps": {}}]
members.online = lambda auth, post=None: {}
fs.emps[3]["email"] = "lead@example.com"
members.fetch = lambda auth, get=None: [{"email": "lead@example.com", "apps": {}}]


class Auth:
    def _headers(self):
        return {"Authorization": "Bearer T"}

    def is_connected(self):
        return True


d = md.MembersDialog(Auth(), None, settle_session=fs)
ok("회원 목록 '직원 정산' 칸 — 팀 · 이름 · 관리자", pump(lambda: d.tbl.rowCount() == 1 and d.tbl.item(0, md.COLS.index("직원 정산"))
                                                is not None) and d.tbl.item(0, md.COLS.index("직원 정산")).text()
   == "1팀 박팀장 차장 · 관리자", d.tbl.item(0, md.COLS.index("직원 정산")).text() if d.tbl.item(0, md.COLS.index("직원 정산")) else None)

print("[6] 서버 SQL")
sql = (_ROOT / "supabase/sql/st_team.sql").read_text(encoding="utf-8")
ok("팀 칸(1~9)", "add column if not exists team int" in sql and "check (team between 1 and 9)" in sql)
ok("차례 — 팀 → 관리자 먼저", sql.count("order by e.team nulls last, (e.role = 'admin') desc") == 2)
ok("현황에 관리자도(팀이 있거나 그 달 정산서가 있으면)",
   "or (e.active and (e.role = 'staff' or e.team is not null))" in sql and "where exists (select 1 from public.st_settlements" in sql)
ok("저장 — 팀(빈 값은 미지정 · 1~9 밖은 bad_team)", "team = case when p_data ? 'team' then tm else team end" in sql
   and "bad_team" in sql and "bad_team" in st.ERRORS)
later = (_ROOT / "supabase/sql/st_remove_code_login.sql").read_text(encoding="utf-8")
ok("나중에 개인코드를 지울 때도 팀을 그대로 보낸다", "'team', e.team" in later)

print()
if FAIL:
    print(f"{len(FAIL)}건 실패")
    os._exit(1)
print("전부 통과")
os._exit(0)
