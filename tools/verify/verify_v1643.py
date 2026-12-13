"""v1.64.3 — 전체 점검 3차(보안 · 낮음 묶음)가 다시 생기지 않게.

  M11  자동 업데이트 — 깃허브가 매긴 지문(sha256)과 대조 · 받는 곳은 깃허브와 우리 우회 서버만
  L    여러 날 일정이 첫날에만 보임 · 대시보드가 그릴 때마다 드라이브 문자를 훑음 · 시트 두 번 만들기
  L    이름에 '<' 가 있으면 창 제목이 깨짐 · 로그인 실패 화면 · 저장 임시 파일 · 업데이트 배치의 '!'
  (회원 · 게임 서버의 토큰 확인 · 날짜 · 금액 읽기는 웹 검사(verify_api · verify_logic)가 본다)
"""
import pathlib as _pl
_ROOT = _pl.Path(__file__).resolve().parents[2]
import sys as _sys
_sys.path.insert(0, str(_ROOT / "python"))
import os as _os
_os.chdir(_ROOT / "python")

import hashlib
import os
import tempfile
import threading
from datetime import date, datetime, timedelta
from types import SimpleNamespace

os.environ["APPDATA"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from planner import config, google_client, sheets, updater  # noqa: E402
from planner.main_window import MainWindow  # noqa: E402

FAIL = []


def ok(name, cond, extra=""):
    print(("  OK  " if cond else "  ** FAIL ** ") + name + (("  " + str(extra)) if extra else ""))
    if not cond:
        FAIL.append(name)


# ---------------------------------------------------------------- M11
print("[M11] 업데이트 — 지문 · 받는 곳")
ok("지문 읽기", updater.sha_of("sha256:" + "A" * 64) == "a" * 64 and updater.sha_of("md5:x") == ""
   and updater.sha_of(None) == "")
ok("깃허브 API · 파일 주소는 받는다", updater._host_ok("https://api.github.com/repos/x/y/releases/assets/1", True)
   and updater._host_ok("https://release-assets.githubusercontent.com/a", False))
ok("우리 우회 서버는 처음 주소로만", updater._host_ok(config.UPDATE_PROXY_URL + "&dl=1", True)
   and not updater._host_ok(config.UPDATE_PROXY_URL, False))
ok("다른 곳 · http 는 받지 않는다", not updater._host_ok("https://evil.example.com/a.exe", True)
   and not updater._host_ok("http://api.github.com/x", True))

blob = os.urandom(1_200_000)


class R:
    def __init__(self, url):
        self.status_code, self.url = 200, url
        self.headers = {"Content-Length": str(len(blob))}

    def iter_content(self, chunk_size=0):
        for i in range(0, len(blob), 1 << 16):
            yield blob[i:i + (1 << 16)]


real_get = updater.requests.get
updater.requests.get = lambda url, **k: R(url)
good = hashlib.sha256(blob).hexdigest()
p = updater.download("https://api.github.com/repos/x/y/releases/assets/1", sha256=good)
ok("지문이 맞으면 받는다", os.path.getsize(p) == len(blob))
os.remove(p)
try:
    updater.download("https://api.github.com/repos/x/y/releases/assets/1", sha256="0" * 64)
    ok("지문이 다르면 설치하지 않는다", False)
except RuntimeError as e:
    ok("지문이 다르면 설치하지 않는다", "지문" in str(e), e)
try:
    updater.download("https://evil.example.com/a.exe")
    ok("깃허브가 아닌 주소는 받지 않는다", False)
except RuntimeError as e:
    ok("깃허브가 아닌 주소는 받지 않는다", "깃허브" in str(e), e)
updater.requests.get = lambda url, **k: R("https://evil.example.com/redirected.exe")
try:
    updater.download("https://api.github.com/repos/x/y/releases/assets/1")
    ok("받는 도중 다른 곳으로 넘겨지면 받지 않는다", False)
except RuntimeError as e:
    ok("받는 도중 다른 곳으로 넘겨지면 받지 않는다", "넘겨" in str(e), e)
updater.requests.get = real_get
msrc = (_ROOT / "python/planner/main_window.py").read_text(encoding="utf-8")
ok("메인 창이 지문을 넘긴다", 'sha256=res.get("sha256", "")' in msrc)
asrc = (_ROOT / "api/update.js").read_text(encoding="utf-8")
ok("우회 서버도 지문을 준다", "asset.digest" in asrc and "sha256:" in asrc)
bat = updater.update_script("C:\\바탕화면!\\new.exe", "C:\\바탕화면!\\일정관리기.exe", "C:\\o.old",
                            "C:\\log.txt", 1)
ok("업데이트 배치는 늦은 펼침을 끈다('!' 가 든 경로)", "disabledelayedexpansion" in bat and "!N!" not in bat
   and "enabledelayedexpansion" not in bat)
ok("다시 켜기 배치도", "!N!" not in updater.drop_script("a", "b", "c", 1))

# ---------------------------------------------------------------- 여러 날 일정
print("[L] 여러 날 일정은 걸친 날마다")
trip = google_client.CalEvent(start=datetime(2026, 12, 10), has_time=False, summary="휴가",
                              end=datetime(2026, 12, 13))
ok("걸친 날(종일 끝은 다음 날 0시)", google_client.ev_days(trip) == (date(2026, 12, 10), date(2026, 12, 12)))
ok("지난주에 시작해도 이번 주 범위에", google_client.ev_overlaps(trip, date(2026, 12, 12), date(2026, 12, 19)))
ok("끝난 뒤 범위엔 없다", not google_client.ev_overlaps(trip, date(2026, 12, 13), date(2026, 12, 20)))
late = google_client.CalEvent(start=datetime(2026, 12, 10, 22), has_time=True, summary="야간",
                              end=datetime(2026, 12, 11, 0, 0))
ok("자정에 끝나는 시간 일정은 그날 하루", google_client.ev_days(late) == (date(2026, 12, 10), date(2026, 12, 10)))
one = google_client.CalEvent(start=datetime(2026, 12, 10, 9), has_time=True, summary="회의")
ok("끝을 모르면 시작한 날", google_client.ev_days(one) == (date(2026, 12, 10), date(2026, 12, 10)))
ok("표시 글", MainWindow._span_text(trip) == f"~12-12({config.kdow(date(2026, 12, 12))})"
   and MainWindow._span_text(one) == "")
ok("이번주 표 · 오늘 일정 · 이번주 요약 · 다음 주가 모두 겹침으로",
   msrc.count("google_client.ev_overlaps(") >= 4)

# ---------------------------------------------------------------- 대시보드 멈춤
print("[L] 고객정보 폴더 찾기는 1분 기억")
from planner import customer_files, drive_path  # noqa: E402
n = {"pick": 0}
real_pick, real_inst = customer_files.pick_source, drive_path.installed
customer_files.pick_source = lambda s, a: (n.__setitem__("pick", n["pick"] + 1), (None, "없음"))[1]
drive_path.installed = lambda: False
mw = SimpleNamespace(settings=SimpleNamespace(files_dir="", drive_api_on=True),
                     gauth=SimpleNamespace(is_connected=lambda: True))
r1 = MainWindow._files_source_missing(mw)
r2 = MainWindow._files_source_missing(mw)
ok("두 번 그려도 한 번만 찾는다", n["pick"] == 1 and r1 == r2 == (True, True), n)
mw.settings.files_dir = "D:\\서류"
MainWindow._files_source_missing(mw)
ok("설정을 바꾸면 다시 찾는다", n["pick"] == 2)
customer_files.pick_source, drive_path.installed = real_pick, real_inst

# ---------------------------------------------------------------- 시트 두 번 만들기
print("[L] 고객관리 시트 만들기 — 만드는 중엔 다시 안 만든다")
called = []
mk = SimpleNamespace(gauth=SimpleNamespace(is_connected=lambda: True), settings=SimpleNamespace(sheet_id=""),
                     _making_sheet=True, _make_customer_sheet_now=lambda p: called.append(p))
ok("만드는 중에 또 누르면 그냥 돌아간다", MainWindow.make_customer_sheet(mk) is None and not called)

# ---------------------------------------------------------------- 글 깨짐 · 로그인 화면
print("[L] 이름 · 오류 글을 HTML 로 그대로 넣지 않는다")
from planner import customer_docs, customer_history  # noqa: E402
ok("서류 · 이력 창의 이름 표시", customer_docs._esc("<VIP> 홍길동") == "&lt;VIP&gt; 홍길동"
   and customer_history._esc(None) == "")
gsrc = (_ROOT / "python/planner/google_client.py").read_text(encoding="utf-8")
ok("로그인 실패 화면", "_html.escape(err)" in gsrc)

# ---------------------------------------------------------------- 저장
print("[L] 저장 — 임시 파일이 겹치지 않고, 잠깐 잠겨도 다시 해 본다")
d = _pl.Path(tempfile.mkdtemp())
f = d / "x.json"
errs = []


def w(i):
    try:
        for k in range(30):
            config.atomic_write(f, f"[{i},{k}]")
    except Exception as e:                      # noqa: BLE001
        errs.append(e)


ts = [threading.Thread(target=w, args=(i,)) for i in range(4)]
for t in ts:
    t.start()
for t in ts:
    t.join()
ok("네 스레드가 같은 파일을 동시에 저장해도 오류 없음", not errs, errs[:1])
ok("남은 임시 파일 없음", [x.name for x in d.iterdir()] == ["x.json"], [x.name for x in d.iterdir()])
real_replace, tries = os.replace, {"n": 0}


def flaky(a, b):
    tries["n"] += 1
    if tries["n"] < 3:
        raise PermissionError("잠김")
    return real_replace(a, b)


os.replace = flaky
config.atomic_write(f, "[\"ok\"]")
os.replace = real_replace
ok("잠깐 잠겨도 다시 해 본다", f.read_text(encoding="utf-8") == "[\"ok\"]" and tries["n"] == 3)

print()
print("결과:", "통과" if not FAIL else f"실패 {len(FAIL)}건 — " + ", ".join(FAIL))
__import__("sys").exit(1 if FAIL else 0)
