"""v1.79.0 — 직원 정산 [저장] 단추 · 자동 새로고침 · 고친 부분만 보내기.

지점장: "직원 정산에서 작성중이면 수정날짜가 안바뀌는것 같은데, 직원이 수정하고 아래 저장버튼으로 버튼을 바꿔서
        저장누르면 바로 내역 넘어오게 바꿔줘."

  [1] 계산 파일 — 고친 부분만 담기(payload parts) · 서버 표(stamp) · 내용 견주기(shape)
  [2] 직원 — [저장](예전 [제출하기]): 묻지 않고 바로 저장 + 저장완료 · 또 눌러도 최근 수정이 바뀐다 · Ctrl+S 도 같다
  [3] 관리자 현황 — 창이 떠 있는 동안 저절로 새로고침(바뀐 것만 다시 그림 · 고른 줄 그대로 · 방금 바뀜 알림)
  [4] 다른 곳에서 고친 것 — 받아 오고(조용히), 내 화면의 옛 줄로 덮어쓰지 않는다 · 고치는 중이면 건드리지 않는다
  [5] 저장을 못 했을 때 — 다시 보낼 때도 제출 상태로 · 구글 토큰을 잠깐 못 받은 것은 '권한 없음' 이 아니다
  [6] 빈 줄만 늘리거나 지운 것은 저장할 것이 아니다(빈 정산서가 '작성중' 으로 생기지 않는다)
  [7] 관리자(팀장) 본인 정산서에도 [저장] — 누르면 저장완료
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
import threading
import time

os.environ["APPDATA"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QShortcut  # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit, QMessageBox  # noqa: E402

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


def item(product, fee, customer="", car=""):
    d = st.blank_item()
    d.update(product=product, fee=fee, customer=customer, car_model=car)
    return d


E1 = {"id": "e1", "name": "홍길동", "rank": "주임", "role": "staff", "rate": 0.4, "desk_fee": 400000, "active": True}
E2 = {"id": "e2", "name": "김민수", "rank": "과장", "role": "staff", "rate": 0.5, "desk_fee": 400000, "active": True}
BOSS = {"id": "a1", "name": "박팀장", "rank": "차장", "role": "admin", "rate": 0.5, "desk_fee": 0, "active": True,
        "team": 1}
M = st.this_month()


class Server:
    """정산 서버 흉내 — 진짜 st_save_settlement 처럼 보낸 부분만 바꾸고, 저장할 때마다 updated_at 을 새로 찍는다."""

    def __init__(self):
        self.emps = {e["id"]: dict(e) for e in (E1, E2, BOSS)}
        self.sheets = {}
        self.clock = 0
        self.down = False

    def bundle(self, eid, m):
        sh = self.sheets.get((eid, m))
        return {"employee": dict(self.emps[eid]), "settlement": dict(sh["s"]) if sh else None,
                "items": [dict(x) for x in sh["items"]] if sh else []}

    def save(self, admin, eid, m, data):
        if self.down:
            raise st.SettleError("net", "서버에 닿지 못했습니다")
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
        self.clock += 1
        sh["s"]["updated_at"] = f"2026-12-30T05:{self.clock // 60:02d}:{self.clock % 60:02d}+00:00"
        return self.bundle(eid, m)


class Client:
    """한 사람의 정산 세션(화면이 쓰는 것만)."""

    def __init__(self, server, me):
        self.sv, self.me, self.token = server, me, "T"
        self.saved, self.gets, self.months = [], 0, 0
        self.hold = None                      # 걸어 두면 get 이 풀릴 때까지 기다린다(늦게 오는 답 흉내)

    @property
    def is_admin(self):
        return self.me.get("role") == "admin"

    def check(self):
        return True

    def get(self, eid, m):
        self.gets += 1
        if self.sv.down:
            raise st.SettleError("net", "서버에 닿지 못했습니다")
        b = self.sv.bundle(eid or self.me["id"], m)
        if self.hold is not None:
            self.hold.wait(5)
        return b

    def save(self, eid, m, data):
        self.saved.append((eid, m, data))
        return self.sv.save(self.is_admin, eid or self.me["id"], m, data)

    def admin_month(self, m):
        self.months += 1
        if self.sv.down:
            raise st.SettleError("net", "서버에 닿지 못했습니다")
        return [self.sv.bundle(i, m) for i in ("a1", "e1", "e2")]

    def employees(self):
        return [dict(e) for e in self.sv.emps.values()]

    def save_employee(self, d):
        return d


print("[1] 계산 파일 — 고친 부분만 · 서버 표 · 내용 견주기")
its = [item("렌트", 1000000, "가나상사", "그랜저"), st.blank_item()]
full = st.payload(its, "미달성", 0, "미결제", "메모")
ok("부분을 안 주면 전부(예전과 같다)", sorted(full) == ["card_payment", "items", "memo", "promo_amount", "promo_level"]
   and len(full["items"]) == 1)
ok("메모만", st.payload(its, "미달성", 0, "미결제", "메모", parts={"memo"}) == {"memo": "메모"})
ok("줄만 + 상태", st.payload(its, "미달성", 0, "미결제", "", status="draft", parts={"items"})
   == {"items": full["items"], "status": "draft"})
ok("고친 것이 없으면 상태만", st.payload(its, "미달성", 0, "미결제", "", status="submitted", parts=set())
   == {"status": "submitted"})
ok("지급률 · 책상비는 준 사람(관리자)만", st.payload(its, "", 0, "", "", rate=0.5, desk_fee=0, parts={"rate", "desk_fee"})
   == {"rate": 0.5, "desk_fee": 0} and st.payload(its, "", 0, "", "", parts={"rate", "desk_fee"}) == {})
b0 = {"employee": E1, "settlement": {"status": "draft", "updated_at": "2026-12-30T01:00:00+00:00", "rate": 0.4,
                                     "desk_fee": 400000, "memo": "가\r\n나"},
      "items": [{"customer": " 가나상사 ", "fee": "1000000", "product": "렌트"}]}
b1 = {"employee": E1, "settlement": {"status": "draft", "updated_at": "2026-12-30T02:00:00+00:00", "rate": "0.4",
                                     "desk_fee": 400000.0, "memo": "가\n나", "promo_level": "미달성",
                                     "card_payment": "미결제", "promo_amount": 0},
      "items": [{"customer": "가나상사", "fee": 1000000.0, "product": "렌트", "car_model": ""}, st.blank_item()]}
ok("서버 표 — 저장할 때마다(updated_at) 바뀐다", st.stamp(b0) != st.stamp(b1) and st.stamp(b0) == st.stamp(dict(b0)))
ok("서버 표 — 상태가 바뀌어도", st.stamp(b0) != st.stamp(dict(b0, settlement=dict(b0["settlement"], status="submitted"))))
ok("서버 표 — 정산서가 아직 없으면 직원 기본값", st.stamp({"employee": E1, "settlement": None})[0] == "e"
   and st.stamp({"employee": E1, "settlement": None}) != st.stamp({"employee": dict(E1, rate=0.5), "settlement": None}))
ok("내용 견주기 — 빈 줄 · 앞뒤 공백 · 숫자 꼴 · 줄바꿈 꼴은 같은 것", st.shape(b0) == st.shape(b1))
b2 = dict(b1, items=[dict(b1["items"][0], fee=999)])
ok("내용 견주기 — 값이 다르면 다르다", st.shape(b1) != st.shape(b2)
   and st.shape(b1) != st.shape(dict(b1, settlement=dict(b1["settlement"], memo="다"))))

sv.AUTOSAVE_MS = 80                              # 검사는 빨리
asked = []
QMessageBox.question = staticmethod(lambda *a, **k: (asked.append(a[2] if len(a) > 2 else ""), QMessageBox.Yes)[1])
QMessageBox.information = staticmethod(lambda *a, **k: None)
srv = Server()

print("[2] 직원 — [저장]")
me = Client(srv, E1)
w = sv.SettleWindow(me)
ed = w.editor
ok("불러온다 · 아직 정산서 없음(미작성)", pump(lambda: ed.loaded) and ed.status == "none")
ok("[저장] 단추 — 파란 단추 · 고칠 수 있는 동안 보인다", ed.btn_save.text() == "저장" and not ed.btn_save.isHidden()
   and "Ctrl+S" in ed.btn_save.toolTip())
ed.tbl.item(0, sv.COL["customer"]).setText("가나상사")
ed.tbl.item(0, sv.COL["fee"]).setText("1,000,000")
ok("고치면 자동 저장 — 작성중 · 고친 줄만 보낸다", pump(lambda: me.saved and not ed.dirty)
   and me.saved[-1][2] == {"items": [dict(item("", 1000000.0, "가나상사"))], "status": "draft"}, me.saved[-1][2])
ok("서버에도 작성중 · 최근 수정이 찍힌다(작성중이어도 날짜는 바뀐다)",
   srv.sheets[("e1", M)]["s"]["status"] == "draft" and srv.sheets[("e1", M)]["s"]["updated_at"])
ok("작성 중 안내 — 다 쓰면 [저장]", pump(lambda: not ed.lbl_notice.isHidden()) and "[저장]" in ed.lbl_notice.text())
t_draft = srv.sheets[("e1", M)]["s"]["updated_at"]
ed.btn_save.click()
ok("[저장] — 묻지 않고 바로 · 저장완료로", pump(lambda: srv.sheets[("e1", M)]["s"]["status"] == "submitted")
   and not asked and me.saved[-1][2] == {"status": "submitted"}, me.saved[-1][2])
ok("저장 글 · 안내 · 상태 표시", pump(lambda: "관리자 화면에 바로" in ed.lbl_msg.text())
   and ed.lbl_status.text() == "저장완료" and "저장한 정산서" in ed.lbl_notice.text() and not ed.btn_save.isHidden(),
   ed.lbl_msg.text())
t_sub = srv.sheets[("e1", M)]["s"]["updated_at"]
ok("최근 수정이 새로 찍힌다", t_sub > t_draft)
ed.btn_save.click()
ok("바뀐 것 없이 또 눌러도 저장 — 최근 수정이 지금으로", pump(lambda: srv.sheets[("e1", M)]["s"]["updated_at"] > t_sub)
   and me.saved[-1][2] == {"status": "submitted"})
ed.tbl.item(1, sv.COL["customer"]).setText("다라")
ed._autosave.stop()
ks = [x for x in ed.findChildren(QShortcut) if x.key().toString() == "Ctrl+S"]
ks[0].activated.emit()
ok("Ctrl+S 도 [저장] 과 같다 — 기다리지 않고 바로 · 고친 줄 + 제출", pump(lambda: not ed.dirty and len(ks) == 1)
   and me.saved[-1][2]["status"] == "submitted" and me.saved[-1][2]["items"][1]["customer"] == "다라"
   and sorted(me.saved[-1][2]) == ["items", "status"], me.saved[-1][2])
w.resize(1200, 800)
w.show()
pump(ms=100)
ed.tbl.setCurrentCell(2, sv.COL["customer"])
ed.tbl.editItem(ed.tbl.item(2, sv.COL["customer"]))
box = pump(lambda: ed.tbl.state() == sv.QAbstractItemView.EditingState, 800) and ed.tbl.findChild(QLineEdit)
if box:
    box.setText("마바")
ed.btn_save.click()
ok("칸을 고치던 중에 [저장] — 그 칸을 먼저 넣고 저장 · 보던 칸은 그대로", bool(box) and pump(lambda: not ed.dirty)
   and srv.sheets[("e1", M)]["items"][2]["customer"] == "마바" and ed.tbl.currentRow() == 2,
   (bool(box), ed.tbl.currentRow()))

print("[3] 관리자 현황 — 저절로 새로고침")
sv.REFRESH_GAP = 0.0
boss = Client(srv, BOSS)
wa = sv.SettleWindow(boss)
sp = wa.summary
ok("현황을 불러온다 — 직원 셋 · 홍길동 저장완료", pump(lambda: sp.tbl.rowCount() >= 5 and sp._raw is not None)
   and any(sp.tbl.item(r, 1) and sp.tbl.item(r, 1).text() == "저장완료" for r in range(sp.tbl.rowCount())))
ok("처음엔 자동 새로고침이 돌지 않는다(창이 안 보인다)", not wa._poll.isActive())
wa.show()
ok("창이 뜨면 돈다", wa._poll.isActive() and wa._poll.interval() == sv.POLL_MS == 10000)
pump(lambda: not sp._asking, 1500)


def row_of(eid):
    for r in range(sp.tbl.rowCount()):
        x = sp.tbl.item(r, 0)
        if x is not None and x.data(sv.Qt.UserRole) == eid:
            return r
    return -1


painted = []
_loaded = sp._loaded
sp._loaded = lambda b: (painted.append(1), _loaded(b))[1]
n0 = boss.months
wa.isActiveWindow = lambda: True
wa._tick()
ok("바뀐 것이 없으면 묻기만 하고 다시 그리지 않는다", pump(lambda: boss.months == n0 + 1 and not sp._asking)
   and not painted and "자동 새로고침" in sp.lbl_live.text() and "확인" in sp.lbl_live.text(), sp.lbl_live.text())
ok("조용히 — '불러오는 중' 글 · 단추 잠금 없이", "불러오는 중" not in sp.lbl_msg.text() and sp.btn_reload.isEnabled())
sp.tbl.setCurrentCell(row_of("e2"), 3)
ed.tbl.item(0, sv.COL["fee"]).setText("2,000,000")           # 직원이 고치고
ed.btn_save.click()                                           # [저장]
pump(lambda: not ed.dirty)
wa._tick()
r1 = row_of("e1")
ok("직원이 [저장] 하면 다음 새로고침에 바로 넘어온다", pump(lambda: painted and not sp._asking)
   and sp.tbl.item(row_of("e1"), 3).text() == st.won(2000000) and r1 >= 0, sp.tbl.item(r1, 3).text())
ok("방금 바뀐 사람을 알린다", "방금 바뀜" in sp.lbl_msg.text() and "홍길동 주임" in sp.lbl_msg.text(), sp.lbl_msg.text())
ok("고른 줄 · 칸은 그대로", sp.tbl.currentRow() == row_of("e2") and sp.tbl.currentColumn() == 3)
ok("최근 수정 칸", sp.tbl.item(r1, 10).text() != "")
painted.clear()
ed.tbl.item(1, sv.COL["fee"]).setText("300,000")              # [저장] 을 안 눌러도(자동 저장만)
pump(lambda: not ed.dirty)
wa._tick()
ok("작성 · 자동 저장만 한 것도 넘어온다(최근 수정 · 금액)", pump(lambda: painted and not sp._asking)
   and sp.tbl.item(row_of("e1"), 3).text() == st.won(2300000))
n0 = boss.months
wa.isActiveWindow = lambda: False
wa._ticks = 0
for _ in range(sv.POLL_BACK - 1):
    wa._tick()
ok("다른 창을 쓰는 중이면 드문드문 — 여섯 번에 한 번", boss.months == n0 and sv.POLL_BACK == 6)
wa._tick()
ok("여섯 번째에는 묻는다", pump(lambda: boss.months == n0 + 1))
pump(lambda: not sp._asking, 1500)
n0 = boss.months
wa.isActiveWindow = lambda: True
wa._moved = time.monotonic() - sv.IDLE_MS / 1000 - 5
wa._tick()
ok("PC 를 오래 안 만졌으면 쉰다", boss.months == n0 and sv.IDLE_MS == 300000)
wa.showMinimized()
wa._moved = time.monotonic()
wa._tick()
ok("창을 내려 두었으면 묻지 않는다", boss.months == n0)
wa.showNormal()
pump(lambda: not sp._asking, 1500)
n0 = boss.months
wa.close()
ok("창을 닫으면 멈춘다", not wa._poll.isActive())
ed.tbl.item(1, sv.COL["fee"]).setText("400,000")
pump(lambda: not ed.dirty)
painted.clear()
wa.show()
ok("창을 다시 열면 바로 최신으로(예전엔 처음 연 때 그대로였다)", pump(lambda: painted and not sp._asking)
   and boss.months > n0 and sp.tbl.item(row_of("e1"), 3).text() == st.won(2400000),
   (boss.months - n0, len(painted), sp.tbl.item(row_of("e1"), 3).text()))
n0 = boss.months
wa.tabs.setCurrentIndex(2)
wa.tabs.setCurrentIndex(0)
ok("현황 탭으로 돌아올 때도 묻는다", pump(lambda: boss.months > n0))
pump(lambda: not sp._asking, 1500)
srv.down = True
shown = sp.tbl.item(row_of("e1"), 3).text()
wa._tick()
pump(lambda: not sp._asking, 1500)
ok("자동 새로고침이 서버에 못 닿아도 보던 표는 그대로", sp.tbl.item(row_of("e1"), 3).text() == shown
   and "닿지 못" in sp.lbl_live.text() and "닿지 못" not in sp.lbl_msg.text())
srv.down = False

print("[4] 다른 곳에서 고친 것 — 받아 오고 · 덮어쓰지 않는다")
wa.open_employee("e1")
ea = wa.editor
ok("관리자가 홍길동 정산서를 연다", pump(lambda: ea.loaded and ea.employee_id == "e1" and not ea._asking)
   and ea.items[0]["fee"] == 2000000)
ed.tbl.item(3, sv.COL["customer"]).setText("사아")            # 그새 직원이 줄을 더 썼다
ed.tbl.item(3, sv.COL["fee"]).setText("500,000")
pump(lambda: not ed.dirty)
ok("(관리자 화면은 아직 옛 줄)", ea.items[3]["customer"] == "")
ea.cb_rate.setCurrentIndex(ea.cb_rate.findData(0.5))           # 관리자는 지급률만 바꾼다
ok("관리자가 지급률만 바꾸면 지급률만 보낸다", pump(lambda: boss.saved and not ea.dirty)
   and boss.saved[-1][2] == {"rate": 0.5}, boss.saved[-1][2] if boss.saved else None)
ok("직원이 그새 고친 줄은 서버에 그대로(옛 화면이 덮어쓰지 않는다)",
   srv.sheets[("e1", M)]["items"][3]["customer"] == "사아" and srv.sheets[("e1", M)]["s"]["rate"] == 0.5)
ok("관리자 화면도 직원이 고친 줄을 받아 온다(저장의 답에서)", pump(lambda: ea.items[3]["customer"] == "사아")
   and "다른 곳에서 고친 내용도" in ea.lbl_msg.text() and ea.tbl.item(3, sv.COL["customer"]).text() == "사아",
   ea.lbl_msg.text())
g0 = me.gets
ed.refresh()
ok("직원 화면 — 조용히 물어 관리자가 바꾼 지급률을 받아 온다", pump(lambda: ed.rate == 0.5 and not ed._asking)
   and me.gets == g0 + 1 and "다른 곳에서 고친 내용을 불러왔습니다" in ed.lbl_msg.text()
   and "50%" in ed.lbl_who.text(), ed.lbl_msg.text())
g0 = me.gets
ed.refresh()
ok("바뀐 것이 없으면 화면은 그대로", pump(lambda: me.gets == g0 + 1 and not ed._asking) and not ed.dirty)
shown = ed.lbl_msg.text()
ed.tbl.item(4, sv.COL["customer"]).setText("자차")            # 직원이 고치는 중(아직 안 보냄)
ed._autosave.stop()
srv.save(True, "e1", M, {"memo": "관리자 메모", "desk_fee": 300000})
g0 = me.gets
ed.refresh()
pump(ms=150)
ok("고친 것이 남았으면 묻지도 · 바꾸지도 않는다(내 것부터 보낸다)", me.gets == g0 and ed.items[4]["customer"] == "자차"
   and ed.memo == "" and ed.dirty)
ed._save(auto=True)
ok("내 줄을 보내도 관리자가 고친 메모 · 책상비는 그대로", pump(lambda: not ed.dirty)
   and me.saved[-1][2] == {"items": me.saved[-1][2]["items"]}
   and srv.sheets[("e1", M)]["s"]["memo"] == "관리자 메모" and srv.sheets[("e1", M)]["items"][4]["customer"] == "자차")
ok("저장의 답으로 메모 · 책상비도 받아 온다", pump(lambda: ed.memo == "관리자 메모") and ed.desk == 300000
   and ed.ed_memo.toPlainText() == "관리자 메모" and ed.items[4]["customer"] == "자차" and not ed.dirty)
ed.add_rows(3)
ed.tbl.setCurrentCell(6, 2)
srv.save(True, "e1", M, {"promo_amount": 70000})
ed.refresh()
ok("받아 와도 보던 칸 · 늘려 둔 줄 수는 그대로", pump(lambda: ed.promo_amount == 70000) and len(ed.items) == 8
   and (ed.tbl.currentRow(), ed.tbl.currentColumn()) == (6, 2), (len(ed.items), ed.tbl.currentRow()))
ed.tbl.setCurrentCell(5, sv.COL["customer"])
ed.tbl.editItem(ed.tbl.item(5, sv.COL["customer"]))
editing = pump(lambda: ed.tbl.state() == sv.QAbstractItemView.EditingState, 800)
srv.save(True, "e1", M, {"promo_amount": 80000})
g0 = me.gets
ed.refresh()
pump(ms=150)
ok("칸을 고치는 중이면 건드리지 않는다", editing and me.gets == g0 and ed.promo_amount == 70000)
ed.tbl.setCurrentCell(-1, -1)
ed.refresh()
ok("칸에서 나오면 받아 온다", pump(lambda: ed.promo_amount == 80000))
me.hold = threading.Event()                                   # 늦게 오는 답 — 그새 고치고 저장을 보냈다
srv.save(True, "e1", M, {"memo": "늦은 답 전"})
ed.refresh()
pump(ms=60)
ed.tbl.item(0, sv.COL["car_model"]).setText("K8")
ed._save(auto=True)
me.hold.set()
me.hold = None
ok("묻는 사이에 고쳐 저장했으면 그 답은 버린다(고친 것이 되돌아가지 않는다)", pump(lambda: not ed.dirty and not ed._saving)
   and ed.items[0]["car_model"] == "K8" and srv.sheets[("e1", M)]["items"][0]["car_model"] == "K8")
ok("그 뒤 저장의 답으로 메모도 맞춘다", pump(lambda: ed.memo == "늦은 답 전"))

print("[5] 저장을 못 했을 때")
srv.sheets[("e1", M)]["s"]["status"] = "draft"
ed.reload()
pump(lambda: ed.loaded and ed.status == "draft" and not ed._asking)
srv.down = True
ed.tbl.item(0, sv.COL["car_model"]).setText("K9")
ed._autosave.stop()
ed.btn_save.click()
ok("서버에 못 닿으면 알리고 · 다시 보낼 것을 기억한다", pump(lambda: "저장하지 못했습니다" in ed.lbl_msg.text())
   and "잠시 뒤 다시" in ed.lbl_msg.text() and ed._want == "submitted" and ed.dirty and ed._autosave.isActive(),
   ed.lbl_msg.text())
srv.down = False
ed._autosave.stop()
ed._save(auto=True)                                           # 15초 뒤 다시 보내는 것
ok("다시 보낼 때도 고친 줄 + 제출 상태로", pump(lambda: not ed.dirty and ed.status == "submitted")
   and srv.sheets[("e1", M)]["s"]["status"] == "submitted" and srv.sheets[("e1", M)]["items"][0]["car_model"] == "K9"
   and ed._want is None)


class _Auth:
    def __init__(self, tok):
        self.tok = tok

    def _headers(self):
        if self.tok is None:
            raise OSError("offline")
        return {"Authorization": "Bearer " + self.tok} if self.tok else {}


class _R:
    def __init__(self, code, body):
        self.status_code, self._b = code, body

    def json(self):
        return self._b


posted = []
s_off = st.Session(_Auth(None), post=lambda *a, **k: posted.append(a) or _R(200, {"token": "T", "employee": {}}))
ok("구글 토큰을 잠깐 못 받은 것은 '권한 없음' 이 아니다 — 모름(메뉴 · 열린 창 그대로)", s_off.check() is None and not posted)
ok("서버가 권한 없다고 하면 그대로 False", st.Session(_Auth("g"), post=lambda *a, **k: _R(403, {"error": "no_access"})).check()
   is False and st.Session(_Auth("g"), post=lambda *a, **k: _R(401, {"error": "auth"})).check() is False)
ok("권한 있으면 True", st.Session(_Auth("g"), post=lambda *a, **k: _R(200, {"token": "T", "employee": {}})).check() is True)

print("[6] 빈 줄만 늘리거나 지운 것은 저장할 것이 아니다")
kim = Client(srv, E2)
w2 = sv.SettleWindow(kim)
e2 = w2.editor
pump(lambda: e2.loaded)
e2.add_rows(5)
e2.tbl.setCurrentCell(7, 1)
e2.delete_row()
e2.undo_delete()
pump(ms=300)
ok("보내지 않는다 — 빈 정산서가 '작성중' 으로 생기지 않는다", not kim.saved and not e2.dirty and ("e2", M) not in srv.sheets
   and len(e2.items) == 10 and e2.status == "none")
ok("미작성일 때는 안내 없음 · [저장] 은 보인다", e2.lbl_notice.isHidden() and not e2.btn_save.isHidden())
w2.close()

print("[7] 관리자(팀장) 본인 정산서")
wa.open_employee("a1")
ok("내 정산서를 연다", pump(lambda: ea.loaded and ea.employee_id == "a1" and not ea._asking) and ea.is_mine())
ok("[저장] 이 보인다(예전엔 관리자에게 제출 단추가 없어 늘 작성중이었다)", not ea.btn_save.isHidden())
ea.tbl.item(0, sv.COL["customer"]).setText("팀장 고객")
ea.btn_save.click()
ok("누르면 저장완료", pump(lambda: ("a1", M) in srv.sheets and srv.sheets[("a1", M)]["s"]["status"] == "submitted")
   and boss.saved[-1][2]["status"] == "submitted" and boss.saved[-1][2]["items"][0]["customer"] == "팀장 고객")
wa.open_employee("e1")
pump(lambda: ea.loaded and ea.employee_id == "e1" and not ea._asking)
ok("다른 직원 것은 내 것이 아니다 — [저장] 이 상태를 바꾸지 않는다", not ea.is_mine())
wa.tabs.setCurrentIndex(0)
ok("저장한 뒤 현황에도 팀장이 저장완료로", pump(lambda: row_of("a1") >= 0 and sp.tbl.item(row_of("a1"), 1).text() == "저장완료"))
wa.close()
w.close()

print()
print("실패 %d개" % len(FAIL) if FAIL else "모두 통과")
raise SystemExit(1 if FAIL else 0)
