"""v1.74.0 — 카톡 매크로: 잘못 보낸 발송 기록 지우기 · 화면 로그 전체 삭제 · '최근 N일 내 발송함' 건너뛰기 제거.

지점장: "카톡매크로에서 실수로 잘못보낸 경우 로그를 삭제하고싶어. 현재 올라와있는 로그 전체삭제 버튼도." →
"기록까지 지우고, 최근 1일내 발송하면 카톡이 안가는 조건도 삭제해줘. 같은 문구를 이미 받은 사람은 건너뛰기 정도만."

  [1] 지운 기록 문서 — 합집합 · 늦은 시각 · 깨진 값은 버림
  [2] 발송 기록에서 빠진다 — 보기 · 합치기 · 올리기 · 예전 판 PC 가 계정에 되살려도 다시 빠진다
  [3] 다른 PC 에도 — 계정의 kakao_deleted.json 으로
  [4] 같은 문구 기억 — 그때 받은 문구에서 빠져 다시 보낼 수 있다 · 다시 보내면 다시 '받음' · 다른 문구는 그대로
  [5] 발송 기록 창 — 고른 줄 · 보이는 줄 전체 삭제
  [6] 매크로 화면 — 발송 로그 [전체 삭제](기록까지 / 화면만 / 취소) · 보내는 중엔 안 됨
검사 자료는 모두 지어낸 것이다.
"""
import pathlib as _pl
_ROOT = _pl.Path(__file__).resolve().parents[2]
import sys as _sys
_sys.path.insert(0, str(_ROOT / "python"))
import os as _os
_os.chdir(_ROOT / "python")

import hashlib
import json
import os
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

os.environ["APPDATA"] = tempfile.mkdtemp()
tempfile.tempdir = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
TMP = Path(tempfile.mkdtemp())

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

app = QApplication.instance() or QApplication([])

from planner import kakao_history as kh, kakao_macro as km, kakao_win as kw  # noqa: E402
from planner import kakao_macro_view as kv  # noqa: E402

FAIL = []


def ok(name, cond, extra=""):
    print(("  OK  " if cond else "  ** FAIL ** ") + name + (("  " + str(extra)) if extra else ""))
    if not cond:
        FAIL.append(name)


def wait(cond, sec=10.0):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.005)
    return cond()


MSGS = []
QMessageBox.information = staticmethod(lambda *a, **k: MSGS.append(a[2] if len(a) > 2 else ""))
QMessageBox.warning = staticmethod(lambda *a, **k: MSGS.append(a[2] if len(a) > 2 else ""))
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)


class Drive:
    def __init__(self):
        self.files = {}

    def meta(self, name):
        if name not in self.files:
            return None, ""
        return "F_" + name, hashlib.md5(self.files[name].encode("utf-8")).hexdigest()

    def find(self, name):
        return ("F_" + name) if name in self.files else None

    def read(self, fid):
        return self.files[fid[2:]]

    def write(self, name, text):
        self.files[name] = text


def pc(tag):
    d = TMP / tag
    (d / "data").mkdir(parents=True)
    (d / "logs").mkdir()
    os.environ["COMPUTERNAME"] = f"{tag}-PC"
    tsv = d / "data" / "customers.tsv"
    return d, kh.HistoryBook(tsv=tsv, logs=d / "logs", device_file=d / "device.json"), kh.CampaignBook(tsv=tsv)


def sync(book, io, acct="me@example.com"):
    book.deleted.sync(io, acct)
    return book.apply(book.prepare(io, acct))


NOW = datetime.now().replace(microsecond=0)
T = lambda m: km.stamp(NOW - timedelta(minutes=m))  # noqa: E731

print("[1] 지운 기록 문서")
a = kh.del_clean({"e": {"0123456789abcdef": T(5), "nothex": T(5), "fedcba9876543210": "어제"},
                  "c": {"0123456789abcdef": {" 홍길동 ": [T(5), ""], "": [T(1), ""]}, "bad": {"x": [T(1), ""]}}})
ok("깨진 값은 버린다(id 모양 · 시각 · 빈 이름)", list(a["e"]) == ["0123456789abcdef"]
   and list(a["c"]) == ["0123456789abcdef"] and list(a["c"]["0123456789abcdef"]) == ["홍길동"])
b = kh.del_clean({"e": {"0123456789abcdef": T(1), "1111111111111111": T(3)},
                  "c": {"0123456789abcdef": {"홍길동": ["", T(2)], "김민": [T(9), ""]}}})
m = kh.del_merge(a, b)
ok("합집합 · 늦은 시각", m["e"] == {"0123456789abcdef": T(1), "1111111111111111": T(3)}
   and m["c"]["0123456789abcdef"]["홍길동"] == [T(5), ""] and "김민" in m["c"]["0123456789abcdef"])
ok("몇 번을 합쳐도 같다", kh.del_merge(m, a) == m and kh.del_merge(b, m) == m)

print("[2] 발송 기록에서 빠진다")
GD = Drive()
dA, hA, cA = pc("A")
for ln in (f"✅ {T(30)} → 홍길동 발송완료", f"✅ {T(29)} → 김민 발송완료", f"✅ {T(28)} → 이영희 발송완료",
           f"⏭ {T(27)} → 건너뜀: 채팅방 이름 확인 실패", f"❌ {T(26)} → 중단: 정상 종료"):
    hA.note(ln)
KEY1, KEY2 = "aaaaaaaaaaaaaaaa", "bbbbbbbbbbbbbbbb"
for nm, mm in (("홍길동", 30), ("김민", 29), ("이영희", 28)):
    cA.add(KEY1, "12월 프로모션", nm, T(mm))
cA.add(KEY2, "11월 안내", "홍길동", T(60 * 24 * 20))      # 20일 전 다른 문구
ok("A PC 에서 맞춘다", sync(hA, GD) == "applied" and len(json.loads(GD.files[kh.REMOTE_NAME])["events"]) == 5)
evs = hA.snapshot()["events"]
wrong = [e for e in evs if e[3] in ("홍길동", "김민")]
n, nc = hA.delete(wrong, cA)
ok("두 줄을 지운다 · 같은 문구에서 두 사람을 뺀다", n == 2 and nc == 2, (n, nc))
ok("발송 기록 보기에서 빠진다", sorted(e[3] for e in hA.snapshot()["events"] if e[2] == "ok") == ["이영희"])
ok("같은 문구 — 지운 두 사람은 '안 받음' · 이영희는 그대로", not cA.has(KEY1, "홍길동") and not cA.has(KEY1, "김민")
   and cA.has(KEY1, "이영희") and cA.count(KEY1) == 1)
ok("다른 날 받은 다른 문구는 그대로(±10분 밖)", cA.has(KEY2, "홍길동"))
sync(hA, GD)
up = json.loads(GD.files[kh.REMOTE_NAME])
ok("계정 발송 기록에서도 빠진다 · 지운 기록은 따로 올린다", sorted(e[3] for e in up["events"] if e[2] == "ok") == ["이영희"]
   and kh.DEL_REMOTE in GD.files and len(json.loads(GD.files[kh.DEL_REMOTE])["e"]) == 2)
# 예전 판 PC 가 자기 사본으로 계정 파일에 지운 줄을 되살렸다
old = json.loads(GD.files[kh.REMOTE_NAME])
old["events"] = up["events"] + [e for e in wrong]
GD.files[kh.REMOTE_NAME] = json.dumps(old, ensure_ascii=False)
sync(hA, GD)
ok("예전 판이 되살려도 — 다시 맞추면 또 빠진다", sorted(e[3] for e in json.loads(GD.files[kh.REMOTE_NAME])["events"]
                                                     if e[2] == "ok") == ["이영희"]
   and sorted(e[3] for e in hA.snapshot()["events"] if e[2] == "ok") == ["이영희"])

print("[3] 다른 PC 에도")
dB, hB, cB = pc("B")
cB.sync(GD) if hasattr(cB, "sync") else None
cA.sync(GD)
cB.sync(GD)
ok("B PC — 맞추면 지운 줄이 안 보인다", sync(hB, GD) == "applied"
   and sorted(e[3] for e in hB.snapshot()["events"] if e[2] == "ok") == ["이영희"])
ok("B PC — 같은 문구에서도 빠져 있다(계정의 지운 기록)", not cB.has(KEY1, "홍길동") and cB.has(KEY1, "이영희"))

print("[4] 다시 보내면 다시 '받음'")
ok("지운 사람에게 같은 문구를 다시 보냈다 → 다시 '받음'", cA.add(KEY1, "12월 프로모션", "홍길동") and cA.has(KEY1, "홍길동"))
cA.sync(GD)
hA.deleted.sync(GD)
hB.deleted.sync(GD)
cB.sync(GD)
ok("…다른 PC 에서도 '받음'(예전 시각 기록이 남아 있어도)", cB.has(KEY1, "홍길동"))
ok("한 번 더 add 해도 그대로", cA.add(KEY1, "12월 프로모션", "홍길동") is False and cA.has(KEY1, "홍길동"))
ok("시각 ±10분 짝짓기 — 받은 시각이 멀면 빼지 않는다", kh.camp_keys_for(cA.read_doc(), hA.deleted.read(), "이영희", T(500)) == []
   and kh.camp_keys_for(cA.read_doc(), hA.deleted.read(), "이영희", T(33)) == [KEY1])

print("[5] 발송 기록 창 — 고른 줄 · 보이는 줄 전체")
dV, hV, _cV = pc("V")
GV = Drive()
for i, nm in enumerate(("가", "나", "다", "라")):
    hV.note(f"✅ {T(10 - i)} → {nm} 발송완료")
v = kv.KakaoMacroView(prefs=km.Prefs(TMP / "pv.json"), store=km.CustomerStore(dV / "data" / "customers.tsv"),
                      env=kv.QtEnv(win=kw.NullWin()), history=hV, io_getter=lambda: (GV, "me@example.com"))
v.campaigns.add(KEY1, "문구", "나", T(9))
v.act_hist.trigger()
d = v._dlg_hist
wait(lambda: v.hist_worker.state[0] == "ok")
d.reload()
ok("창에 [고른 줄 삭제] · [보이는 줄 전체 삭제]", d.btn_del_sel.text() == "고른 줄 삭제"
   and d.btn_del_all.text() == "보이는 줄 전체 삭제" and d.m_log.rowCount() == 4)
d.t_log.clearSelection()
d.delete_selected()
ok("고르지 않고 누르면 — 먼저 고르라고", MSGS[-1] == "지울 줄을 먼저 고르세요.")
r_na = [r[2] for r in d.m_log.rows].index("나")
d.t_log.selectRow(r_na)
d.delete_selected()
ok("고른 줄 삭제 → 목록에서 빠진다 · 같은 문구에서도", wait(lambda: d.m_log.rowCount() == 3)
   and "나" not in [r[2] for r in d.m_log.rows] and not v.campaigns.has(KEY1, "나"))
ok("계정에도 올린다", wait(lambda: kh.DEL_REMOTE in GV.files and v.hist_worker.state[0] == "ok"))
d.ed_find.setText("가")
wait(lambda: d.m_log.rowCount() == 1, 2)
d.delete_shown()
d.ed_find.setText("")
ok("보이는 줄 전체 삭제 — 찾기로 걸러 보이는 것만", wait(lambda: d.m_log.rowCount() == 2, 3)
   and sorted(r[2] for r in d.m_log.rows) == ["다", "라"], [r[2] for r in d.m_log.rows])
d.close()

print("[6] 매크로 화면 — 발송 로그 [전체 삭제]")
ok("[로그 불러오기] 옆에 [전체 삭제]", v.btn_clearlog.text() == "전체 삭제")
v.add_log(f"✅ {T(3)} → 다 발송완료", "ok")     # 이미 기록에 있는 줄과 같은 줄(같은 id)
v.add_log(f"✅ {T(2)} → 마 발송완료", "ok")
CHOICE = {"t": "화면만 지우기"}
QMessageBox.exec = lambda self: 0
QMessageBox.clickedButton = lambda self: next((b for b in self.buttons() if b.text() == CHOICE["t"]), None)
v.clear_log()
ok("[화면만 지우기] — 화면은 비고 기록은 그대로", v.log.toPlainText() == ""
   and "마" in [e[3] for e in hV.snapshot()["events"]])
v.add_log(f"✅ {T(2)} → 마 발송완료", "ok")
v.add_log(f"⏭ {T(1)} → 건너뜀: 채팅방 이름 확인 실패", "skip")
CHOICE["t"] = "취소"
v.clear_log()
ok("[취소] — 그대로", "마 발송완료" in v.log.toPlainText())
CHOICE["t"] = "기록까지 삭제"
v.clear_log()
ok("[기록까지 삭제] — 화면도 · 화면에 있던 줄의 기록도 지운다", v.log.toPlainText() == ""
   and "마" not in [e[3] for e in hV.snapshot()["events"]]
   and not any(e[4] == "채팅방 이름 확인 실패" and e[1] == T(1) for e in hV.snapshot()["events"]))
v.add_log(f"✅ {T(0)} → 바 발송완료", "ok")
v.busy = lambda: True
v.clear_log()
ok("보내는 중에는 지우지 않는다", "바 발송완료" in v.log.toPlainText() and "보내는 중" in MSGS[-1])

print("[7] 최근 N일 건너뛰기 제거")
src = (_ROOT / "python/planner/kakao_macro.py").read_text(encoding="utf-8")
ok("엔진이 '최근 N일 내 발송함' 으로 건너뛰지 않는다", "sent_within_days(name, self.dupdays)" not in src
   and "최근 {self.dupdays}일 내 발송함" not in src)
_v174 = [e for e in km.CHANGE_LOG if e[1].startswith("일정관리기 v1.74.0")]      # 뒤 판(v1.79.1 …)이 위에 쌓인다
ok("수정로그에 이번 판", len(_v174) == 1 and any("최근 N일" in x for x in _v174[0][2]), km.CHANGE_LOG[:2])

print()
if FAIL:
    print(f"{len(FAIL)}건 실패")
    os._exit(1)
print("전부 통과")
os._exit(0)
