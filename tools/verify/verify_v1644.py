"""v1.64.4 — 메모 그대로 저장 · 미뤄 둔 작은 고침들이 다시 생기지 않게.

  메모(내용) 칸은 적은 그대로(날짜 · 수식으로 바뀌지 않게) — PC · 폰 웹 같은 규칙
  순번 겹침(쓰기 직전에 센다 — verify_newsheet [4-2] 가 자세히 본다)
  인증문자 정리 — 읽고 지우는 사이 새 문자가 들어와도 지우면 안 되는 줄을 지우지 않는다
  첨부 캐시 — 오래 안 쓴 것은 지운다
  시트 백업 — 드라이브 맨 위가 아니라 폴더에 · 같은 날 두 번 만들지 않는다
  라이브러리 판 고정 · 옛 델파이 파일 정리
"""
import pathlib as _pl
_ROOT = _pl.Path(__file__).resolve().parents[2]
import sys as _sys
_sys.path.insert(0, str(_ROOT / "python"))
_sys.path.insert(0, str(_ROOT / "tools" / "verify"))
import os as _os
_os.chdir(_ROOT / "python")

import os
import re
import tempfile
import time
from datetime import date

os.environ["APPDATA"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import fake_google as fg  # noqa: E402
from planner import config, kb_files, otp, sheet_backup, sheets  # noqa: E402

FAIL = []


def ok(name, cond, extra=""):
    print(("  OK  " if cond else "  ** FAIL ** ") + name + (("  " + str(extra)) if extra else ""))
    if not cond:
        FAIL.append(name)


class Auth:
    scopes = list(config.SCOPE_LABELS)

    def valid_token(self):
        return "AT"

    def is_connected(self):
        return True

    def _headers(self):
        return {"Authorization": "Bearer AT"}


AUTH = Auth()
TODAY = date(2026, 11, 10)

# ---------------------------------------------------------------- 메모
print("[1] 메모(내용) 칸은 적은 그대로")
ok("앞에 작은따옴표 — 시트가 글자 그대로 둔다", sheets.as_text("3-5") == "'3-5"
   and sheets.as_text("=1+1") == "'=1+1" and sheets.as_text("'따옴표") == "''따옴표")
ok("비었으면 빈 칸(지우기)", sheets.as_text("") == "" and sheets.as_text(None) == "")
ok("메모 칸만 — 다른 칸(차종 · 조건 등)은 예전 그대로", sheets.TEXT_FIELDS == ["note"])


class Cap:
    sent = []

    def post(self, url, headers=None, timeout=None, json=None, **_k):
        Cap.sent.append(json)
        return fg.Resp(200, {})


sheets._http = lambda: Cap()
sheets._write_cells(AUTH, "S", "탭", 7, {"note": "12/25 출고 =확인", "model": "3-5", "deposit": "1,000"})
data = {d["range"].split("!")[1]: d["values"][0][0] for d in Cap.sent[-1]["data"]}
note_col = next(sheets.col_letter(ci) for ci, k, _l in sheets.FIELDS if k == "note")
model_col = next(sheets.col_letter(ci) for ci, k, _l in sheets.FIELDS if k == "model")
ok("메모는 작은따옴표를 붙여 보낸다", data.get(f"{note_col}7") == "'12/25 출고 =확인", data)
ok("차종은 예전처럼 그대로", data.get(f"{model_col}7") == "3-5", data)
ok("보내는 방식은 그대로 USER_ENTERED(금액 서식 · 드롭다운이 산다)",
   Cap.sent[-1]["valueInputOption"] == "USER_ENTERED")

web = (_ROOT / "web/js/sheets.js").read_text(encoding="utf-8")
m = re.search(r"export const TEXT_KEYS = \[([^\]]*)\]", web)
keys = re.findall(r'"([^"]+)"', m.group(1)) if m else None
ok("폰 웹도 같은 칸(TEXT_KEYS)", keys == sheets.TEXT_FIELDS, keys)
ok("폰 웹도 같은 방법(asText)", "TEXT_KEYS.includes(key)) v = asText(v)" in web
   and "return s ? \"'\" + s : \"\"" in web)

# ---------------------------------------------------------------- 인증문자 정리
print("[2] 인증문자 정리 — 읽고 지우는 사이 새 문자가 들어와도")
W = fg.World("a@example.com")
otp._http = lambda: fg.Session(W)


def otp_sheet():
    return [["일시", "", "인증번호"],
            ["2026. 11. 10", "수신문자", "인증번호 111111"],
            ["2026. 11. 9", "수신문자", "인증번호 222222"],
            ["2026. 11. 7", "수신문자", "인증번호 333333"],
            ["2026. 11. 1", "수신문자", "인증번호 444444"]]


W.sheets["OTPX"] = {"시트1": otp_sheet()}
n = otp.clean_old(AUTH, "OTPX", "시트1", TODAY)
ok("평소엔 지난 두 줄을 지운다", n == 2 and [r[0] for r in W.sheets["OTPX"]["시트1"]][-1] == "2026. 11. 9",
   (n, W.sheets["OTPX"]["시트1"]))

# 두 번째로 읽기 직전에 폰이 맨 위(2행)에 새 문자를 하나 넣는다
W.sheets["OTPX"] = {"시트1": otp_sheet()}
_orig_col = {"n": 0}
real_get = fg.Session.get


def get_then_insert(self, url, *a, **k):
    r = real_get(self, url, *a, **k)
    if "/values/" in url:
        _orig_col["n"] += 1
        if _orig_col["n"] == 1:
            W.sheets["OTPX"]["시트1"].insert(1, ["2026. 11. 10", "수신문자", "인증번호 999999"])
    return r


fg.Session.get = get_then_insert
try:
    n = otp.clean_old(AUTH, "OTPX", "시트1", TODAY)
finally:
    fg.Session.get = real_get
left = [r[2] for r in W.sheets["OTPX"]["시트1"][1:]]
ok("밀린 만큼 옮겨서 옛 두 줄만 지운다", n == 2 and left == ["인증번호 999999", "인증번호 111111", "인증번호 222222"],
   (n, left))

# 사이에 다른 PC 가 먼저 지웠다(줄이 줄었다) → 이번엔 건너뛴다
W.sheets["OTPX"] = {"시트1": otp_sheet()}
_orig_col["n"] = 0


def get_then_shrink(self, url, *a, **k):
    r = real_get(self, url, *a, **k)
    if "/values/" in url:
        _orig_col["n"] += 1
        if _orig_col["n"] == 1:
            del W.sheets["OTPX"]["시트1"][3:]
    return r


fg.Session.get = get_then_shrink
try:
    n = otp.clean_old(AUTH, "OTPX", "시트1", TODAY)
finally:
    fg.Session.get = real_get
ok("줄이 줄었으면 지우지 않는다", n == 0 and len(W.sheets["OTPX"]["시트1"]) == 3, (n, W.sheets["OTPX"]["시트1"]))

# ---------------------------------------------------------------- 첨부 캐시
print("[3] 첨부 캐시 — 60일 넘게 안 쓴 것은 지운다")
old_att = {"id": "OLD1", "name": "옛자료.pdf"}
new_att = {"id": "NEW1", "name": "새자료.pdf"}
use_att = {"id": "USE1", "name": "자주.pdf"}
for a in (old_att, new_att, use_att):
    kb_files._store(a, b"%PDF-1.4 x")
now = time.time()
long_ago = now - 90 * 86400
for a in (old_att, use_att):
    os.utime(kb_files.cache_path(a).parent, (long_ago, long_ago))
part = kb_files.cache_path(new_att).parent / "받다만.pdf.part"
part.write_bytes(b"x")
os.utime(part, (now - 3 * 86400, now - 3 * 86400))
ok("쓰면 '지금 쓴 것' 이 된다", kb_files.cached(use_att) is not None
   and now - kb_files.cache_path(use_att).parent.stat().st_mtime < 60)
gone = kb_files.prune_cache()
ok("오래 안 쓴 폴더만 지운다", gone == 1 and not kb_files.cache_path(old_att).exists()
   and kb_files.cached(new_att) is not None and kb_files.cached(use_att) is not None, gone)
ok("받다 만 파일(.part)은 하루 지나면 지운다", not part.exists())
ok("캐시 폴더가 없어도 괜찮다", kb_files.prune_cache(now=now) == 0)
mw = (_ROOT / "python/planner/main_window.py").read_text(encoding="utf-8")
ok("앱을 켜고 조금 뒤 뒤에서 정리한다", "target=kb_files.prune_cache" in mw)

# ---------------------------------------------------------------- 시트 백업
print("[4] 시트 백업 — 폴더에 · 같은 날 한 번")
W2 = fg.World("a@example.com")
W2.sheets["CUST"] = {"미출고차량": [["순번", "고객"], ["1", "홍길동"]]}
sheet_backup._http = lambda: fg.Session(W2)
rec = sheet_backup.run(AUTH, "CUST", "미출고차량", TODAY)
folder = W2.folders.get(sheet_backup.FOLDER)
ok("전용 폴더를 만들고 그 안에 둔다", folder and W2.parents.get(rec["id"]) == folder, (W2.folders, W2.parents))
rec2 = sheet_backup.run(AUTH, "CUST", "미출고차량", TODAY)
ok("같은 날 다른 PC 가 또 하면 새로 만들지 않는다", rec2["id"] == rec["id"] and len(W2.created) == 1, W2.created)
ok("폴더도 하나뿐", list(W2.folders) == [sheet_backup.FOLDER])
rec3 = sheet_backup.run(AUTH, "CUST", "미출고차량", date(2026, 11, 17))
ok("다음 주엔 새 사본(같은 폴더)", rec3["id"] != rec["id"] and W2.parents.get(rec3["id"]) == folder)
ok("이름 속 작은따옴표도 검색식을 깨지 않는다", sheet_backup._q("지점's") == "지점\\'s")

# ---------------------------------------------------------------- 판 고정 · 정리
print("[5] 라이브러리 판 고정 · 옛 파일 정리")
req = (_ROOT / "python/requirements.txt").read_text(encoding="utf-8")
pins = dict(re.findall(r"^([A-Za-z0-9_.-]+)==([0-9.]+)\s*$", req, re.M))
ok("PySide6 · requests · pypdf 는 판을 고정", {"PySide6", "requests", "pypdf"} <= set(pins), pins)
ok("공휴일(holidays)은 최신을 받는다", re.search(r"^holidays>=", req, re.M) is not None)
wf = (_ROOT / ".github/workflows/build-exe.yml").read_text(encoding="utf-8")
ok("exe 만드는 도구(PyInstaller)도 판 고정", re.search(r"pip install pyinstaller==\d", wf) is not None)
ok("옛 델파이 파일이 없다", not list(_ROOT.glob("*.pas")) and not list(_ROOT.glob("*.dfm"))
   and not list(_ROOT.glob("PlanManager.*")) and not (_ROOT / "__history").exists())

print()
if FAIL:
    print(f"{len(FAIL)}건 실패")
    raise SystemExit(1)
print("전부 통과")
