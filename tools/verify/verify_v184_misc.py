"""v1.84 — 카톡 매크로 되돌리기 · 마지막으로 보낸 사람 / 회원 목록 마지막 접속 / 로그인 풀림 알림 / 빠른검색.

  [1] 발송 기록 '방금 지운 것 되돌리기' — 이 PC · 계정 · 다른 PC · 같은 문구 기억까지
  [2] 상태 띠 '마지막으로 보낸 사람' — 끝나거나 멈춘 뒤 · 폰 알림에는 이름을 싣지 않는다
  [3] 회원 목록 — '마지막 접속'(3분 전) · 사용 제한 뒤 '최대 30분' 안내
  [4] 구글 로그인이 풀리면 한 번만 알린다 · 편집 창이 떠 있으면 빠른검색을 띄우지 않는다
  [5] 게임 서버(접속 표시)를 진짜로 돌려 본다(node · esbuild 가 있을 때)
검사 자료는 모두 지어낸 것이다.
"""
import pathlib as _pl
_ROOT = _pl.Path(__file__).resolve().parents[2]
import sys as _sys
_sys.path.insert(0, str(_ROOT / "python"))
_sys.path.insert(0, str(_pl.Path(__file__).resolve().parent))
import os as _os
_os.chdir(_ROOT / "python")

import hashlib
import json
import os
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace as NS

os.environ["APPDATA"] = tempfile.mkdtemp()
tempfile.tempdir = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
TMP = Path(tempfile.mkdtemp())

from PySide6.QtWidgets import QApplication, QDialog, QMessageBox  # noqa: E402

app = QApplication.instance() or QApplication([])

from planner import google_client, kakao_history as kh, kakao_macro as km, kakao_win as kw, members  # noqa: E402
from planner import kakao_macro_view as kv, members_dialog as md  # noqa: E402

FAIL = []


def ok(name, cond, extra=""):
    print(("  OK  " if cond else "  ** FAIL ** ") + name + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAIL.append(name)


def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        time.sleep(0.005)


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
    return kh.HistoryBook(tsv=tsv, logs=d / "logs", device_file=d / "device.json"), kh.CampaignBook(tsv=tsv)


def sync(book, io):
    book.deleted.sync(io, "me@example.com")
    return book.apply(book.prepare(io, "me@example.com"))


NOW = datetime.now().replace(microsecond=0)
T = lambda m: km.stamp(NOW - timedelta(minutes=m))  # noqa: E731
who = lambda b: sorted(e[3] for e in b.snapshot()["events"] if e[2] == "ok")  # noqa: E731

print("[1] 방금 지운 것 되돌리기")
GD = Drive()
hA, cA = pc("A")
hB, cB = pc("B")
KEY = "aaaaaaaaaaaaaaaa"
for nm, mm in (("홍길동", 30), ("김민", 29), ("이영희", 28)):
    hA.note(f"✅ {T(mm)} → {nm} 발송완료")
    cA.add(KEY, "12월 프로모션", nm, T(mm))
sync(hA, GD)
sync(hB, GD)
ok("지우기 전엔 되돌릴 것이 없다", hA.undo_delete() == 0 and hA.last_deleted is None)
hA.delete([e for e in hA.snapshot()["events"] if e[3] in ("홍길동", "김민")], cA)
sync(hA, GD)
sync(hB, GD)
ok("지운 것이 다른 PC 에도 반영됐다", who(hA) == ["이영희"] and who(hB) == ["이영희"] and not cA.has(KEY, "홍길동"))
n = hA.undo_delete()
ok("되돌리면 두 줄이 그 시각 그대로 돌아온다", n == 2 and who(hA) == ["김민", "이영희", "홍길동"]
   and {e[1] for e in hA.snapshot()["events"]} == {T(30), T(29), T(28)}, (n, hA.snapshot()["events"]))
ok("같은 문구 기억도 — 되돌린 사람에게 또 보내지 않는다", cA.has(KEY, "홍길동") and cA.has(KEY, "김민") and cA.count(KEY) == 3)
ok("한 번만 되돌린다", hA.undo_delete() == 0)
sync(hA, GD)
sync(hB, GD)
ok("다른 PC 에서도 돌아온다", who(hB) == ["김민", "이영희", "홍길동"], who(hB))
sync(hA, GD)
ok("다시 맞춰도 두 번 생기지 않는다", len([e for e in hA.snapshot()["events"] if e[2] == "ok"]) == 3)
time.sleep(1.1)                     # 시각은 초 단위 — 되돌린 바로 그 초에 다시 지우는 사람은 없다
hA.delete([e for e in hA.snapshot()["events"] if e[3] == "홍길동"], cA)
ok("되돌린 줄도 다시 지울 수 있다", who(hA) == ["김민", "이영희"] and not cA.has(KEY, "홍길동"))
ok("…또 되돌려진다", hA.undo_delete() == 1 and who(hA) == ["김민", "이영희", "홍길동"] and cA.has(KEY, "홍길동"))

print("[2] 마지막으로 보낸 사람")


class Tray:
    def __init__(self):
        self.said = []

    def isVisible(self):
        return True

    def icon(self):
        return None

    def toolTip(self):
        return ""

    def setToolTip(self, t):
        pass

    def showMessage(self, title, text, *_a):
        self.said.append(text)


tray, phone = Tray(), []
v = kv.KakaoMacroView(None, tray=tray, io_getter=lambda: (None, ""), notify=lambda t, x: phone.append(x))
v.history, v.campaigns = hA, cA
v.set_running(True)
v.add_log(f"✅ {T(2)} → 박철수 발송완료", "ok")
v.add_log(f"⏭ {T(1)} → 건너뜀: 채팅방 이름 확인 실패", "skip")
v.add_log(f"❌ {T(0)} → 중단: 카톡 창 이탈", "stop")
v.set_running(False)
v.tray_balloon("카톡 매크로 — 카톡 창 이탈", "성공 1 · 건너뜀 1 · 처리 2건")
hint = lambda: v.lbl_progress._hint if hasattr(v.lbl_progress, "_hint") else v.lbl_progress.hint  # noqa: E731
ok("멈춘 뒤 상태 띠에 이름", "마지막으로 보낸 사람: 박철수" in str(hint()) and "성공" in str(hint()), hint())
ok("PC 알림에도 이름 · 폰 알림에는 없다(서버를 거치므로)", "박철수" in tray.said[-1] and phone and "박철수" not in phone[-1],
   (tray.said, phone))
v.add_log(f"✅ {T(0)} → 최영 발송완료", "ok")
ok("[중단] 뒤 지금 사람까지 마치면 그 사람으로", "마지막으로 보낸 사람: 최영" in str(hint()), hint())
v.set_running(True)
v.add_log(f"❌ {T(0)} → 중단: 사용자 중단", "stop")
v.set_running(False)
ok("다시 시작해 아무에게도 안 보냈으면 이름 없음", "마지막" not in str(hint()), hint())
v.sync_history = lambda *a, **k: None
d = kv.HistoryDialog(v)
d.cb_period.setCurrentIndex(len(d.PERIODS) - 1)
hA.last_deleted = None
d.reload()
d.show()
ok("지우기 전에는 단추가 없다", d.btn_undo.isHidden())
d.t_log.selectRow(0)
gone = d.selected_events()[0][3]
d.delete_selected()
ok("지운 바로 뒤 [방금 지운 것 되돌리기]", d.btn_undo.isVisible() and d.btn_undo.text() == "방금 지운 것 되돌리기")
before = d.m_log.rowCount()
d.btn_undo.click()
ok("누르면 돌아오고 단추는 사라진다", d.m_log.rowCount() == before + 1 and d.btn_undo.isHidden()
   and "1줄을 되돌렸습니다" in d.lbl_state.text(), (gone, d.lbl_state.text()))
d.close()

print("[3] 회원 목록 — 마지막 접속")
S = "2026-12-30T03:00:00.000Z"
ok("방금 · 분 · 시간 · 일 · 한 달 넘으면 날짜", [members.ago(x, S) for x in (
    "2026-12-30T02:59:30+00:00", "2026-12-30T02:57:00+00:00", "2026-12-30T01:00:00+00:00", "2026-12-25T01:00:00+00:00",
    "2026-10-01T01:00:00+00:00", "")] == ["방금", "3분 전", "2시간 전", "5일 전", "10/1 10:00", ""])
ok("이 PC 시계가 늦어도 음수가 되지 않는다", members.ago("2026-12-30T03:05:00+00:00", S) == "방금")


class R:
    status_code = 200

    @staticmethod
    def json():
        return {"online": [{"email": "Lee@Example.com", "app": "kb", "seen_at": S}], "now": S, "last": [
            {"email": "lee@example.com", "app": "kb", "seen_at": "2026-12-30T02:59:50+00:00"},
            {"email": "kim@example.com", "app": "kb", "seen_at": "2026-12-29T02:00:00+00:00"},
            {"email": "kim@example.com", "app": "planner", "seen_at": "2026-12-30T02:57:00+00:00"}]}


class Auth:
    @staticmethod
    def _headers():
        return {"Authorization": "Bearer TOK"}


real_online = members.online
on = real_online(Auth(), post=lambda *a, **k: R)
ok("앱이 둘이면 나중 것", on == {"lee@example.com": {"kb"}} and on.last["kim@example.com"] == ("2026-12-30T02:57:00+00:00", "planner"))
rows = [{"email": e, "apps": {}} for e in ("kim@example.com", "lee@example.com", "new@example.com")]
members.fetch = lambda auth, get=None: [dict(x) for x in rows]
members.online = lambda auth, post=None: on
members.manage = lambda auth, action, email, post=None: {"email": email, "blocked": True}
m = md.MembersDialog(Auth())
pump(0.4)
c = md.COLS.index("마지막 접속")
ok("3분 전 · 지금 · 모르면 빈칸", [m.tbl.item(i, c).text() for i in range(3)] == ["3분 전", "지금", ""],
   [m.tbl.item(i, c).text() for i in range(3)])
ok("마우스를 올리면 어느 앱 · 언제", "일정관리기" in m.tbl.item(0, c).toolTip() and "12/30 11:57" in m.tbl.item(0, c).toolTip(),
   m.tbl.item(0, c).toolTip())
m.tbl.selectRow(0)
m.act("block")
pump(0.4)
ok("사용 제한 뒤 — 상대 PC 에는 최대 30분 뒤(목록을 새로 받은 뒤에도 남는다)", "최대 30분" in m.lbl.text() and "모두 3명" in m.lbl.text(),
   m.lbl.text())
m.close()

print("[4] 로그인이 풀리면 한 번 · 빠른검색")
from planner.main_window import MainWindow  # noqa: E402

toasts, painted = [], []
a = google_client.GoogleAuth(TMP / "g.json")
me = NS(gauth=a, settings=NS(otp_on=True, otp_sheet="SHEET"), sig_toast=NS(emit=lambda *x: toasts.append(x)),
        update_google_status=lambda: painted.append(1))
MainWindow._check_login_lost(me)
ok("처음부터 로그인 안 한 PC 에는 알리지 않는다", not toasts)
a.refresh_token = "RT"
MainWindow._check_login_lost(me)


class Http:
    @staticmethod
    def post(*_a, **_k):
        return NS(status_code=400, text='{"error":"invalid_grant"}')


google_client._http = lambda: Http
try:
    a.valid_token()
except google_client.GoogleError:
    pass
for _i in range(3):
    MainWindow._check_login_lost(me)
ok("뒤에서 풀리면 한 번만 · 인증번호 알림이 멈췄다고", len(toasts) == 1 and "풀렸습니다" in toasts[0][0]
   and "인증번호 알림" in toasts[0][1] and painted == [1], toasts)
a.refresh_token = "RT2"
MainWindow._check_login_lost(me)
a.disconnect()
MainWindow._check_login_lost(me)
ok("스스로 로그아웃한 것은 알리지 않는다", len(toasts) == 1)
opened = []
q = NS(_kb_quick=NS(popup=lambda: opened.append(1)))
dlg = QDialog()
dlg.setModal(True)
dlg.show()
app.processEvents()
MainWindow.open_kb_search(q)
ok("편집 · 설정 창(모달)이 떠 있으면 빠른검색을 띄우지 않는다", opened == [])
dlg.close()
app.processEvents()
MainWindow.open_kb_search(q)
ok("닫으면 뜬다", opened == [1])

print("[5] 게임 서버 — 접속 표시")
from omok_server import run as srv  # noqa: E402

os.environ["OWNER"] = members.OWNER
bd = srv.build()
if bd:
    good, out = srv.run(bd, "online.mjs")
    print(out, end="")
    ok("서버 검사", good, out)
else:
    print("  (node · esbuild 가 없어 건너뜀)")

print()
print("실패: " + ", ".join(FAIL) if FAIL else "모두 통과")
os._exit(1 if FAIL else 0)
