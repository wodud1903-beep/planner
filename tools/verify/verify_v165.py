"""v1.65.0 — PC 별 설정 분리(pc_cfg.json)가 지금 쓰는 설정을 하나도 바꾸지 않게.

  · 처음 켜면 지금 값(기본값과 다른 것)을 PC 전용 파일로 옮겨 담는다 — 화면 · 단축키가 그대로
  · 이 PC 에서 바꾼 PC 전용 칸은 공용 파일(동기화)로 나가지 않는다
  · 다른 PC 가 바꾼 공용 값은 이 PC 가 따로 정한 칸을 덮지 못한다
  · 따로 정한 적 없는 칸 · 새 PC 는 예전처럼 공용 값을 따른다
  · 계정 칸(시트 · 폴더 · 테마 등)은 예전처럼 동기화된다
"""
import pathlib as _pl
_ROOT = _pl.Path(__file__).resolve().parents[2]
import sys as _sys
_sys.path.insert(0, str(_ROOT / "python"))
import os as _os
_os.chdir(_ROOT / "python")

import json
import os
import tempfile

os.environ["APPDATA"] = tempfile.mkdtemp()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from planner import backup_dialog, sync  # noqa: E402
from planner.models import AppSettings  # noqa: E402

FAIL = []


def ok(name, cond, extra=""):
    print(("  OK  " if cond else "  ** FAIL ** ") + name + (("  " + str(extra)) if extra else ""))
    if not cond:
        FAIL.append(name)


def rd(p):
    return json.loads(p.read_text(encoding="utf-8"))


d = _pl.Path(tempfile.mkdtemp())
P = d / "plan_cfg.json"
PC = d / "pc_cfg.json"

print("[1] 옛 판에서 올라올 때 — 지금 모습 그대로")
old = AppSettings()
old.hot_key, old.kb_hot_key, old.cust_font, old.side_collapsed = "Q", "G", 13, True
old.theme, old.sheet_id, old.files_dir = "dark", "SHEET1", r"G:\내 드라이브\고객정보"
old_json = old.to_json()
P.write_text(json.dumps(old_json, ensure_ascii=False), encoding="utf-8")   # 옛 판이 쓴 파일(pc_cfg 없음)
s = AppSettings.load(P)
ok("모든 칸이 옛 판에서 읽던 값과 같다", s.to_json() == old_json,
   {k: (s.to_json()[k], v) for k, v in old_json.items() if s.to_json()[k] != v})
pc = rd(PC)["keys"]
ok("기본값과 다른 PC 전용 칸만 옮겨 담았다", pc == {"hotKey": "Q", "kbHotKey": "G", "custFont": 13, "sideCollapsed": True}, pc)
ok("공용 파일은 건드리지 않았다", rd(P) == old_json)

print("[2] 이 PC 에서 바꾸면")
s.hot_key, s.close_to_tray, s.theme = "Z", False, "warm"
s.save(P)
sh, pc = rd(P), rd(PC)["keys"]
ok("PC 전용 칸은 이 PC 파일에만", pc.get("hotKey") == "Z" and pc.get("closeToTray") is False, pc)
ok("공용 파일의 그 칸은 그대로(다른 PC 로 안 넘어간다)", sh["hotKey"] == "Q" and sh["closeToTray"] is True, sh)
ok("계정 칸(테마)은 예전처럼 공용 파일로", sh["theme"] == "warm")
s2 = AppSettings.load(P)
ok("다시 읽어도 이 PC 값", s2.hot_key == "Z" and not s2.close_to_tray and s2.theme == "warm" and s2.cust_font == 13)

print("[3] 다른 PC 의 설정이 동기화로 오면")
sh["hotKey"], sh["custFont"], sh["calSideW"], sh["sheetId"] = "W", 9, 500, "SHEET2"
P.write_text(json.dumps(sh, ensure_ascii=False), encoding="utf-8")
s3 = AppSettings.load(P)
ok("이 PC 가 정한 칸은 그대로", s3.hot_key == "Z" and s3.cust_font == 13)
ok("이 PC 가 따로 정한 적 없는 칸은 공용 값을 따른다", s3.cal_side_w == 500)
ok("계정 칸(시트)은 받은 값", s3.sheet_id == "SHEET2")
s3.save(P)
ok("저장해도 받은 공용 값을 되돌리지 않는다", rd(P)["hotKey"] == "W" and rd(P)["custFont"] == 9 and rd(P)["sheetId"] == "SHEET2")

print("[4] 새 PC · 처음 설치")
d2 = _pl.Path(tempfile.mkdtemp())
P2 = d2 / "plan_cfg.json"
fresh = AppSettings()
fresh.save(P2)                                   # 로그인 전 기본 설정
ok("빈 PC 전용 파일 — 기본값을 굳혀 두지 않는다", rd(d2 / "pc_cfg.json")["keys"] == {})
got = rd(P2)
got.update({"hotKey": "Q", "custFont": 13, "sheetId": "SHEET1"})    # 동기화로 받은 내 설정
P2.write_text(json.dumps(got, ensure_ascii=False), encoding="utf-8")
s4 = AppSettings.load(P2)
ok("받은 내 설정이 그대로 보인다", s4.hot_key == "Q" and s4.cust_font == 13 and s4.sheet_id == "SHEET1")

print("[5] 깨진 PC 전용 파일 · 다른 이름의 파일")
(d2 / "pc_cfg.json").write_text("{깨짐", encoding="utf-8")
s5 = AppSettings.load(P2)
ok("깨져도 공용 값으로 뜬다", s5.hot_key == "Q" and s5.cust_font == 13)
P3 = d2 / "other.json"
P3.write_text(json.dumps({"hotKey": "K"}), encoding="utf-8")
ok("plan_cfg.json 이 아닌 파일은 예전 그대로", AppSettings.load(P3).hot_key == "K")

print("[6] 동기화 · 백업")
ok("PC 전용 파일은 동기화 묶음에 없다", AppSettings.PC_FILE not in sync._FILES)
ok("계정 칸은 PC 전용이 아니다", not ({"sheetId", "sheetName", "filesDir", "filesDriveFolder", "theme",
                                         "darkMode", "otpSheet", "branchCal"} & set(AppSettings.PC_KEYS)))
ok("PC 전용 칸은 모두 설정 파일에 있는 이름", set(AppSettings.PC_KEYS) <= set(AppSettings().to_json()))
ok("백업 대상은 그대로(동기화 목록)", backup_dialog.make_backup.__doc__ and "sync._FILES" in backup_dialog.make_backup.__doc__)

print()
if FAIL:
    print(f"{len(FAIL)}건 실패")
    raise SystemExit(1)
print("전부 통과")
