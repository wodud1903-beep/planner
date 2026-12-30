"""v1.84.0 — 직원 정산: 같은 곳을 두 곳에서 고쳤을 때 · 넘어갈 때 저장 실패 · 지점장만 하는 일 · 월말 알림.

  [1] 계산 파일 — 다른 곳 짧게(diff_text) · 얹기(overlay) · 월말 달(late_month) · 아직 저장 안 한 직원(not_saved)
  [2] save_checked — 본 표(base)를 같이 보낸다 · 겹치면 conflict · 답을 못 받은 내 저장과는 다투지 않는다
  [3] 화면 — 겹치면 덮어쓰지 않고 띠로 묻는다 · [내 내용으로] · [다른 곳 내용]
  [4] 넘어갈 때 · 닫을 때 — 저장하지 못했으면 넘어가지 않고 알린다(고친 것은 그대로)
  [5] 직원 관리 — 지점장 줄 · 관리자 지정은 지점장만
  [6] 월말 — 지점장에게 하루 한 번만
검사 자료는 모두 지어낸 것이다. 서버 함수(st_conflict.sql)는 진짜 Postgres 로 따로 시험했다.
"""
import pathlib as _pl
_ROOT = _pl.Path(__file__).resolve().parents[2]
import sys as _sys
_sys.path.insert(0, str(_ROOT / "python"))
import os as _os
_os.chdir(_ROOT / "python")

import copy
import hashlib
import json
import os
import tempfile
import time
from datetime import date

os.environ["APPDATA"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton  # noqa: E402

app = QApplication.instance() or QApplication([])

from planner import members, settle as st, settle_view as sv  # noqa: E402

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


OWNER = {"id": "o1", "name": "지점장", "rank": "지점장", "role": "admin", "rate": 0.5, "desk_fee": 0, "active": True,
         "team": None, "email": members.OWNER}
BOSS = {"id": "a1", "name": "박팀장", "rank": "차장", "role": "admin", "rate": 0.5, "desk_fee": 0, "active": True,
        "team": 1, "email": "boss@example.com"}
E1 = {"id": "e1", "name": "홍길동", "rank": "주임", "role": "staff", "rate": 0.4, "desk_fee": 400000, "active": True,
      "team": 1, "email": "hong@example.com"}
E2 = {"id": "e2", "name": "김민수", "rank": "과장", "role": "staff", "rate": 0.5, "desk_fee": 400000, "active": True,
      "team": None, "email": ""}
M = st.this_month()


class Server:
    """st_conflict.sql 처럼 — 부분마다 표(marks)를 주고, 보낸 base 와 다르게 바뀐 같은 부분이면 conflict."""

    def __init__(self):
        self.emps = {e["id"]: dict(e) for e in (OWNER, BOSS, E1, E2)}
        self.sheets, self.clock, self.down, self.lost = {}, 0, False, False
        self.on_get = None

    def marks(self, eid, m):
        d = st.shape(self.raw(eid, m))
        return {p: hashlib.md5(json.dumps(d[p], sort_keys=True).encode()).hexdigest() for p in st.PARTS}

    def raw(self, eid, m):
        sh = self.sheets.get((eid, m))
        return {"employee": dict(self.emps[eid]), "settlement": dict(sh["s"]) if sh else None,
                "items": [dict(x) for x in sh["items"]] if sh else []}

    def bundle(self, eid, m):
        return {**self.raw(eid, m), "marks": self.marks(eid, m)}

    def save(self, admin, eid, m, data):
        if self.down:
            raise st.SettleError("net", "서버에 닿지 못했습니다")
        was, old = self.marks(eid, m), copy.deepcopy(self.sheets.get((eid, m)))
        e = self.emps[eid]
        sh = self.sheets.setdefault((eid, m), {"s": {"status": "draft", "rate": e["rate"], "desk_fee": e["desk_fee"],
                                                    "promo_level": "미달성", "promo_amount": 0,
                                                    "card_payment": "미결제", "memo": ""}, "items": []})
        for k in ("promo_level", "promo_amount", "card_payment", "memo") + (("rate", "desk_fee") if admin else ()):
            if k in data:
                sh["s"][k] = data[k]
        if data.get("status"):
            sh["s"]["status"] = data["status"]
        if "items" in data:
            sh["items"] = [dict(x) for x in data["items"]]
        fin = self.marks(eid, m)
        bad = [p for p, v in (data.get("base") or {}).items() if v != was[p] and fin[p] != was[p]]
        if bad:
            if old is None:
                self.sheets.pop((eid, m))
            else:
                self.sheets[(eid, m)] = old
            err = st.SettleError("conflict")
            err.parts = [p for p in st.PARTS if p in bad]
            raise err
        self.clock += 1
        sh["s"]["updated_at"] = f"2026-12-30T05:{self.clock // 60:02d}:{self.clock % 60:02d}+00:00"
        if self.lost:                                     # 저장은 됐는데 답을 못 받았다
            self.lost = False
            raise st.SettleError("net", "서버에 닿지 못했습니다")
        return self.bundle(eid, m)


class Client:
    def __init__(self, server, me, email=""):
        self.sv, self.me, self.token, self.saved, self.months, self.emp_saved = server, me, "T", [], 0, []

    @property
    def is_admin(self):
        return self.me.get("role") == "admin"

    def check(self):
        return True

    def get(self, eid, m):
        if self.sv.down:
            raise st.SettleError("net", "서버에 닿지 못했습니다")
        return self.sv.bundle(eid or self.me["id"], m)

    def save(self, eid, m, data):
        self.saved.append(copy.deepcopy(data))
        return self.sv.save(self.is_admin, eid or self.me["id"], m, data)

    def admin_month(self, m):
        self.months += 1
        if self.sv.down:
            raise st.SettleError("net", "x")
        return [self.sv.bundle(i, m) for i in self.sv.emps]

    def employees(self):
        return [dict(e) for e in self.sv.emps.values()]

    def save_employee(self, d):
        self.emp_saved.append(d)
        return d


def row(customer, fee=0):
    d = st.blank_item()
    d.update(customer=customer, fee=fee)
    return d


print("[1] 계산 파일")
A = {"employee": E1, "settlement": {"memo": "가"}, "items": [row("홍"), row("김", 100), row("이")]}
B = {"employee": E1, "settlement": {"memo": "나"}, "items": [row("홍"), row("김", 200), row("이"), row("박")]}
ok("다른 곳 짧게", st.diff_text(A, B, ["items", "memo"]) == "2번 줄(김) · 4번 줄(박) · 메모", st.diff_text(A, B, ["items", "memo"]))
ok("많으면 줄인다", st.diff_text({"items": []}, {"items": [row(c) for c in "가나다라마"]}, ["items"])
   == "1번 줄(가) · 2번 줄(나) · 3번 줄(다) · 그 밖에 2줄")
C = st.overlay(B, A, ["memo"])
ok("얹기 — 내 메모만 · 줄은 서버 것", C["settlement"]["memo"] == "가" and len(C["items"]) == 4 and B["settlement"]["memo"] == "나")
ok("월말 — 말일 이틀 전부터 다음 달 3일까지", [st.late_month(date(2026, 12, d)) for d in (28, 29, 31)] == ["", "2026-12", "2026-12"]
   and st.late_month(date(2027, 1, 3)) == "2026-12" and st.late_month(date(2027, 1, 4)) == ""
   and st.late_month(date(2027, 2, 26)) == "2027-02" and st.late_month(date(2027, 2, 25)) == "")
bs = [{"employee": OWNER}, {"employee": BOSS, "settlement": {"status": "submitted"}}, {"employee": E2},
      {"employee": E1, "settlement": {"status": "draft"}}, {"employee": dict(E1, name="쉼", active=False)}]
ok("아직 저장 안 한 직원 — 팀 차례 · 팀 없는 관리자 · 쉬는 사람은 뺀다", st.not_saved(bs) == ["홍길동 주임", "김민수 과장"],
   st.not_saved(bs))
ok("상태 이름 — 저장완료", st.STATUS_LABEL["submitted"] == "저장완료")

print("[2] save_checked")
srv = Server()
c1, c2 = Client(srv, E1), Client(srv, BOSS)
b0 = c1.get("e1", M)
base1, base2, sent = dict(b0["marks"]), dict(b0["marks"]), {}
st.save_checked(c1, "e1", M, {"items": [row("가")]}, base1, sent)
ok("본 표를 보낸다 — 고친 부분만", c1.saved[-1]["base"] == {"items": b0["marks"]["items"]})
st.save_checked(c1, "e1", M, {"items": [row("가"), row("나")]}, base1, sent)
ok("내가 잇달아 저장하는 것은 다투지 않는다(표를 새것으로)", len(srv.sheets[("e1", M)]["items"]) == 2)
try:
    st.save_checked(c2, "e1", M, {"items": [row("팀장")]}, base2, {})
    err = None
except st.SettleError as e:
    err = e
ok("옛 화면에서 같은 줄을 저장 → conflict · 서버는 그대로", err is not None and err.code == "conflict"
   and err.parts == ["items"] and len(err.theirs["items"]) == 2 and srv.sheets[("e1", M)]["items"][0]["customer"] == "가")
st.save_checked(c2, "e1", M, {"rate": 0.5}, base2, {})
ok("다른 부분은 그냥 저장된다", srv.sheets[("e1", M)]["s"]["rate"] == 0.5)
srv.lost = True
try:
    st.save_checked(c1, "e1", M, {"memo": "하나"}, base1, sent)
except st.SettleError as e:
    err = e
ok("답을 못 받으면 보낸 것을 적어 둔다", err.code == "net" and sent == {"memo": "하나"}
   and srv.sheets[("e1", M)]["s"]["memo"] == "하나")
st.save_checked(c1, "e1", M, {"memo": "하나 둘"}, base1, sent)
ok("그 위에 더 고쳐 다시 보내도 내 것과 다투지 않는다", srv.sheets[("e1", M)]["s"]["memo"] == "하나 둘" and sent == {})
old = st.Session(None, post=lambda *a, **k: type("R", (), {"status_code": 400, "json": lambda s: {
    "message": "conflict:items,memo"}})())
old.token = "T"
try:
    old.save("e1", M, {})
except st.SettleError as e:
    err = e
ok("서버 오류 글에서 겹친 부분을 읽는다", err.code == "conflict" and err.parts == ["items", "memo"], (err.code, err.parts))

sv.AUTOSAVE_MS = 60
sv.REFRESH_GAP = 0.0
asked, answer = [], [QMessageBox.Yes]
QMessageBox.question = staticmethod(lambda *a, **k: (asked.append(a[2] if len(a) > 2 else ""), answer[0])[1])
QMessageBox.information = staticmethod(lambda *a, **k: None)
CUS, FEE = sv.COL["customer"], sv.COL["fee"]

print("[3] 화면 — 겹치면 묻는다")
srv = Server()
me, boss = Client(srv, E1), Client(srv, BOSS)
w = sv.SettleWindow(me)
ed = w.editor
pump(lambda: ed.loaded)
ed.tbl.item(0, CUS).setText("가나상사")
ok("저장된다 · 띠는 없다", pump(lambda: me.saved and not ed.dirty) and ed.box_clash.isHidden())
srv.save(True, "e1", M, {"items": [row("팀장이 고침", 700)]})            # 다른 곳에서 같은 줄을 고쳤다
srv.save(True, "e1", M, {"promo_amount": 5000})
ed.ed_memo.setPlainText("내 메모")
ed.tbl.item(1, CUS).setText("다라")
n = len(me.saved)
ok("겹치면 저장하지 않고 띠로 알린다", pump(lambda: ed._clash is not None) and not ed.box_clash.isHidden()
   and "1번 줄(팀장이 고침)" in ed.lbl_clash.text() and srv.sheets[("e1", M)]["items"][0]["customer"] == "팀장이 고침",
   ed.lbl_clash.text())
ok("내가 쓴 것은 화면에 그대로", ed.items[0]["customer"] == "가나상사" and ed.items[1]["customer"] == "다라" and not asked)
n = len(me.saved)
ed.tbl.item(2, CUS).setText("마바")
pump(ms=300)
ok("고를 때까지 자동 저장을 멈춘다", len(me.saved) == n and ed.dirty)
ed.btn_save.click()
pump(ms=150)
ok("[저장] 을 눌러도 먼저 고르라고 한다", len(me.saved) == n and "골라" in ed.lbl_msg.text())
ed.btn_mine.click()
ok("[내 내용으로 저장] — 내 줄 · 메모 · [저장] 상태로 · 다른 곳의 프로모션은 그대로",
   pump(lambda: not ed.dirty and ed._clash is None and srv.sheets[("e1", M)]["s"]["status"] == "submitted")
   and [x["customer"] for x in srv.sheets[("e1", M)]["items"]] == ["가나상사", "다라", "마바"]
   and srv.sheets[("e1", M)]["s"]["memo"] == "내 메모" and srv.sheets[("e1", M)]["s"]["promo_amount"] == 5000
   and ed.box_clash.isHidden(), srv.sheets[("e1", M)])
srv.save(True, "e1", M, {"items": [row("또 고침")]})
ed.tbl.item(0, CUS).setText("내 것")
ed.ed_memo.setPlainText("새 메모")
pump(lambda: ed._clash is not None)
ed.btn_theirs.click()
ok("[다른 곳 내용 불러오기] — 줄은 서버 것 · 겹치지 않은 내 메모는 저장",
   pump(lambda: not ed.dirty) and ed.items[0]["customer"] == "또 고침" and ed.tbl.item(0, CUS).text() == "또 고침"
   and srv.sheets[("e1", M)]["s"]["memo"] == "새 메모" and [x["customer"] for x in srv.sheets[("e1", M)]["items"]] == ["또 고침"])
srv.save(True, "e1", M, {"memo": "팀장 메모"})
ed.refresh()
pump(lambda: ed.memo == "팀장 메모")
ed.ed_memo.setPlainText("이어 쓴 메모")
ok("받아 온 뒤에 고치면 겹친 것이 아니다", pump(lambda: srv.sheets[("e1", M)]["s"]["memo"] == "이어 쓴 메모")
   and ed._clash is None)
srv.lost = True
ed.ed_memo.setPlainText("답 없음")
pump(lambda: "저장하지 못했습니다" in ed.lbl_msg.text())
ed.ed_memo.setPlainText("답 없음 · 더 씀")
ok("답을 못 받은 내 저장과는 다투지 않는다", pump(lambda: srv.sheets[("e1", M)]["s"]["memo"] == "답 없음 · 더 씀")
   and ed._clash is None, (srv.sheets[("e1", M)]["s"]["memo"], ed._clash and ed._clash["parts"], ed._sent, ed.lbl_msg.text(), me.saved[-2:]))

print("[4] 넘어갈 때 · 닫을 때")
wa = sv.SettleWindow(boss)
ea = wa.editor
pump(lambda: wa._staff_list)
wa.open_employee("e1")
pump(lambda: ea.loaded and ea.employee_id == "e1" and ea.btn_save.isEnabled())
srv.down = True
ea.tbl.item(3, CUS).setText("마지막 줄")
asked.clear()
answer[0] = QMessageBox.No
wa.open_employee("e2")
ok("저장하지 못하면 넘어가지 않고 묻는다 · 고친 것은 그대로", ea.employee_id == "e1" and len(asked) == 1
   and "저장하지 못했습니다" in asked[0] and "넘어갈까요" in asked[0] and ea.items[3]["customer"] == "마지막 줄" and ea.dirty, asked)
wa.nav.go(st.shift_month(M, -1))
ok("달도 넘어가지 않는다", wa.nav.month == M and ea.month == M and len(asked) == 2)
ea.btn_reload.click()
ok("[다시 불러오기] 도 고친 것을 버리지 않는다", len(asked) == 3 and ea.items[3]["customer"] == "마지막 줄")
srv.down = False
wa.open_employee("e2")
ok("서버가 돌아오면 저장하고 넘어간다", pump(lambda: ea.loaded and ea.employee_id == "e2" and ea.btn_save.isEnabled())
   and len(asked) == 3 and any(x["customer"] == "마지막 줄" for x in srv.sheets[("e1", M)]["items"]))
srv.down = True
ea.tbl.item(0, CUS).setText("버릴 줄")
answer[0] = QMessageBox.Yes
ok("버리고 넘어가겠다고 하면 넘어간다", ea.ask_leave() and not ea.dirty and not ea._autosave.isActive())
srv.down = False
wa.open_employee("e1")
pump(lambda: ea.loaded and ea.employee_id == "e1" and ea.btn_save.isEnabled())
srv.save(False, "e1", M, {"items": [row("직원이 씀")]})
ea.tbl.item(0, CUS).setText("팀장이 씀")
picks = []
ea._ask_clash = lambda leave: (picks.append(leave), "")[1]
ok("닫을 때 겹쳤으면 고르게 한다 — 그만두면 닫지 않는다", not ea.flush_sync() and picks == ["닫을"]
   and not ea.box_clash.isHidden() and srv.sheets[("e1", M)]["items"][0]["customer"] == "직원이 씀")
ok("프로그램을 끄는 중(묻지 않음) — 서버 것을 덮어쓰지 않는다", ea.flush_sync(ask=False)
   and srv.sheets[("e1", M)]["items"][0]["customer"] == "직원이 씀")
ea._ask_clash = lambda leave: "mine"
ok("[내 내용으로] 를 고르면 저장하고 닫는다", ea.flush_sync()
   and srv.sheets[("e1", M)]["items"][0]["customer"] == "팀장이 씀" and ea.box_clash.isHidden())
del ea._ask_clash
real = sv.QMessageBox.exec
seen = []
sv.QMessageBox.exec = lambda b: seen.append([x.text() for x in b.buttons()] + [b.defaultButton().text()])
ea._set_clash({"parts": ["items"], "theirs": srv.bundle("e1", M)})
ok("묻는 창 — 세 단추 · 기본은 그만두기", ea._ask_clash("닫을") == "" and set(seen[0]) == {
   "내 내용으로 저장", "다른 곳 내용 그대로 두기", "닫지 않기"} and seen[0][-1] == "닫지 않기", seen)
ea._ask_clash("넘어갈")
ok("넘어갈 때는 '넘어가지 않기'", seen[1][-1] == "넘어가지 않기")
sv.QMessageBox.exec = real
ea._set_clash(None)

print("[5] 직원 관리")


def staff_rows(client):
    sp = sv.StaffPage(client)
    sp.reload()
    pump(lambda: sp.tbl.rowCount() == 4)
    return sp, {sp.tbl.item(r, 0).data(Qt.UserRole): r for r in range(sp.tbl.rowCount())}


sp, at = staff_rows(boss)
r = at["o1"]
ok("팀장 — 지점장 줄은 못 바꾼다", not sp.tbl.item(r, 0).flags() & Qt.ItemIsEditable
   and not any(sp.tbl.cellWidget(r, c).isEnabled() for c in range(1, 7)))
ok("팀장 — 관리자 지정은 잠김 · 직급 · 사용은 바꾼다", not sp.tbl.cellWidget(at["e1"], 5).isEnabled()
   and sp.tbl.cellWidget(at["e1"], 2).isEnabled() and sp.tbl.cellWidget(at["e1"], 6).isEnabled())
sp, at = staff_rows(Client(srv, {k: v for k, v in OWNER.items() if k != "email"}))
ok("지점장 — 관리자 지정 · 모두 바꾼다(자기 권한 · 사용은 빼고)", sp.tbl.cellWidget(at["e1"], 5).isEnabled()
   and sp.tbl.cellWidget(at["a1"], 6).isEnabled() and not sp.tbl.cellWidget(at["o1"], 5).isEnabled()
   and sp.tbl.cellWidget(at["o1"], 2).isEnabled())
ok("서버가 막은 까닭을 한글로", "지점장" in str(st.SettleError("owner_row")) and "지점장" in str(st.SettleError("owner_role")))

print("[6] 월말 알림 · 현황의 '아직 저장하지 않은 직원'")
ok("현황에 이름을 적는다", pump(lambda: not wa.summary._asking) and "김민수 과장" in wa.summary.lbl_wait.text()
   and not wa.summary.lbl_wait.isHidden(), wa.summary.lbl_wait.text())
mark = _pl.Path(tempfile.mkdtemp())
sv.tempfile.gettempdir = lambda: str(mark)
btn = QPushButton()
menu = sv.SettleMenu(None, btn)
got = []
menu.remind.connect(lambda a, b: got.append((a, b)))
own = Client(srv, OWNER)
keep = st.late_month
st.late_month = lambda today=None: ""
menu._late(own, members.OWNER)
ok("월말이 아니면 묻지도 않는다", not got and own.months == 0)
st.late_month = lambda today=None: M
srv.down = True
menu._late(own, members.OWNER)
ok("서버에 못 닿으면 다음에 다시", not got and not list(mark.iterdir()))
srv.down = False
menu._late(boss, "boss@example.com")
ok("팀장에게는 알리지 않는다", not got)
menu._late(own, members.OWNER)
menu._late(own, members.OWNER)
pump(ms=50)
ok("지점장에게 하루 한 번 · 이름", len(got) == 1 and got[0][0] == "직원 정산" and "김민수 과장" in got[0][1]
   and own.months == 2, (got, own.months))
st.late_month = keep

print("\n실패:", FAIL or "없음")
_sys.exit(1 if FAIL else 0)
