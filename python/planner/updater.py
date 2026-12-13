"""자동 업데이트 — GitHub 릴리스의 최신 exe 확인 후 교체·재실행.

동작:
  1. releases/latest 에서 최신 태그(vX.Y.Z)와 자산(일정관리기.exe) 확인
  2. 현재 버전보다 높으면 exe 다운로드 → 교체 배치 실행 → 앱 종료 → 새 버전 시작

주의:
  - 저장소가 '비공개'면 자산 다운로드에 읽기 토큰이 필요하다.
    config.GITHUB_TOKEN 또는 %APPDATA%\\Planner\\gh_token.txt 에 토큰을 넣거나,
    저장소를 공개로 전환하면 토큰 없이 동작한다.
  - 릴리스는 버전 태그(예: v1.1.0)로 만들어야 하고, 자산 이름이 '일정관리기.exe' 여야 한다.
"""

from __future__ import annotations

import hashlib
import json
import ntpath
import os
import shutil
import subprocess
import sys
import tempfile
import time

import requests

from . import config


def _token() -> str:
    if config.GITHUB_TOKEN:
        return config.GITHUB_TOKEN.strip()
    try:
        p = config.base_dir() / "gh_token.txt"
        if p.exists():
            return p.read_text(encoding="utf-8").strip()
    except Exception:
        pass
    return ""


def _headers(accept: str) -> dict:
    h = {"Accept": accept, "X-GitHub-Api-Version": "2022-11-28"}
    t = _token()
    if t:
        h["Authorization"] = "Bearer " + t
    return h


def _parse_ver(s: str) -> tuple:
    s = (s or "").strip().lstrip("vV")
    parts = []
    for x in s.split("."):
        num = "".join(ch for ch in x if ch.isdigit())
        parts.append(int(num) if num else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])


def is_frozen() -> bool:
    return getattr(sys, "frozen", False)


def check():
    """최신 릴리스 확인. 새 버전이 있으면 dict, 없으면 None, 오류면 예외."""
    url = f"https://api.github.com/repos/{config.UPDATE_REPO}/releases/latest"
    r = requests.get(url, headers=_headers("application/vnd.github+json"), timeout=20)
    if r.status_code in (401, 403, 404) and not _token():
        # 저장소가 비공개로 바뀌었다(또는 깃허브가 익명 조회를 막았다) — 우회 길로 묻는다(v1.32)
        via = check_proxy()
        if via is not NotImplemented:
            return via
    if r.status_code == 404:
        raise RuntimeError("릴리스를 찾을 수 없습니다(비공개 저장소면 토큰이 필요).")
    if r.status_code != 200:
        raise RuntimeError(f"업데이트 확인 실패 (HTTP {r.status_code})")
    rel = r.json()
    tag = rel.get("tag_name", "")
    if _parse_ver(tag) <= _parse_ver(config.APP_VERSION):
        return None
    # 자산 선택: 이름 또는 라벨이 일치하는 것 우선, 없으면 첫 번째 .exe
    # (GitHub 이 한글 파일명을 default.exe 로 바꾸고 원래 이름을 label 에 넣는 경우 대비)
    assets = rel.get("assets", [])
    pick = None
    for a in assets:
        if a.get("name") == config.UPDATE_ASSET_NAME or a.get("label") == config.UPDATE_ASSET_NAME:
            pick = a
            break
    if pick is None:
        for a in assets:
            nm = (a.get("name") or "").lower()
            lb = (a.get("label") or "").lower()
            if nm.endswith(".exe") or lb.endswith(".exe"):
                pick = a
                break
    if pick is None or not pick.get("url"):
        raise RuntimeError("릴리스에 exe 자산이 없습니다.")
    return {"version": tag, "asset_url": pick.get("url", ""), "sha256": sha_of(pick.get("digest")),
            "notes": rel.get("body", ""), "name": rel.get("name", tag)}


def sha_of(digest) -> str:
    """깃허브가 자산마다 매겨 주는 지문('sha256:…') → 64자리 글자. 없으면 ""(v1.64.3)."""
    d = str(digest or "").strip().lower()
    if d.startswith("sha256:"):
        d = d[7:]
    return d if len(d) == 64 and all(c in "0123456789abcdef" for c in d) else ""


# 받을 수 있는 곳(v1.64.3) — 깃허브와 우리 업데이트 우회 서버만. 우회 서버가 엉뚱한 주소를 주거나 받는 도중
# 다른 곳으로 넘겨지면 받지 않는다.
def _host_ok(url: str, start: bool) -> bool:
    from urllib.parse import urlparse
    try:
        u = urlparse(url or "")
    except Exception:
        return False
    host = (u.hostname or "").lower()
    if u.scheme != "https" or not host:
        return False
    if host == "github.com" or host.endswith(".github.com") or host.endswith(".githubusercontent.com"):
        return True
    proxy = (urlparse(getattr(config, "UPDATE_PROXY_URL", "") or "").hostname or "").lower()
    return start and bool(proxy) and host == proxy


def check_proxy():
    """우회 길(웹 서버)로 최신 판을 묻는다. 새 판이면 dict, 없으면 None, 못 쓰면 NotImplemented."""
    base = getattr(config, "UPDATE_PROXY_URL", "")
    if not base:
        return NotImplemented
    try:
        r = requests.get(base, timeout=20)
        if r.status_code != 200:
            return NotImplemented            # 503 = 서버에 토큰을 아직 안 넣었다
        j = r.json()
    except Exception:
        return NotImplemented
    tag = str(j.get("tag", ""))
    if not tag or not j.get("asset_url"):
        return NotImplemented
    if _parse_ver(tag) <= _parse_ver(config.APP_VERSION):
        return None
    return {"version": tag, "asset_url": str(j["asset_url"]), "sha256": sha_of(j.get("sha256")),
            "notes": j.get("notes", ""), "name": j.get("name", tag)}


def _rm(path: str) -> None:
    try:
        os.remove(path)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# 진짜 프로그램 파일 · 남은 사본(v1.44)
# ---------------------------------------------------------------------------
# 지점장 PC(2026-11-30): 바탕화면에 '_update_일정관리기.exe' 두 개 · '_update_일정관리기.exe.old' 가 남아
# 지워지지 않았고, 업데이트를 해도 다시 켜면 옛 판이 떴다.
#   ① 교체 배치가 새 파일을 '복사' 한 뒤 받아 둔 '_update_…' 를 지우는데, 백신이 막 받은 exe 를 검사하느라
#     붙잡고 있으면 지우기가 조용히 실패해 남는다(아이콘이 같아 진짜 프로그램처럼 보인다).
#   ② 그 사본을 한 번 켜면 그 뒤 업데이트는 **지금 도는 파일(그 사본)** 을 바꿨다 — 사본은 새 판이 되고
#     진짜 '일정관리기.exe' 는 옛 판에 머물러, 바로 가기 · PC 시작으로 켜면 옛 판. 그 사본의 '.old' ·
#     '_update__update_…' 가 또 생겼다. 도는 동안엔 그 파일들을 지울 수도 없다.
# → 교체는 '옮기기(move)' 로(받아 둔 파일이 남지 않는다) · 업데이트는 늘 진짜 파일에 · 사본으로 켜지면
#   스스로 진짜 자리로 옮겨 다시 켠다(heal_stray_copy) · 켤 때 남은 사본 · .old 를 지운다(cleanup_leftovers).
STAGE_PREFIX = "_update_"
HEAL_MARK = "update_heal.json"


def real_exe(path: str = "") -> str:
    """진짜 프로그램 파일 경로 — 이름 앞의 '_update_' 를 모두 떼고 끝의 '.old' 를 뗀다."""
    p = path or sys.executable
    d, b = os.path.split(p)
    while b.lower().startswith(STAGE_PREFIX):
        b = b[len(STAGE_PREFIX):]
    if b.lower().endswith(".exe.old"):
        b = b[:-4]
    return os.path.join(d, b)


def is_stray(path: str = "") -> bool:
    """이 파일이 진짜가 아니라 업데이트가 남긴 사본('_update_…' · '….old')인가."""
    p = path or sys.executable
    return os.path.normcase(real_exe(p)) != os.path.normcase(p)


def leftover_files(exe_path: str = "", running: str = "") -> list:
    """진짜 파일 옆에 남은 업데이트 사본들('_update_…exe' · '….exe.old' · '_update_….exe.old').

    running — 지금 도는 파일(지우면 안 된다). 기본은 sys.executable.
    """
    real = real_exe(exe_path)
    d, base = os.path.split(real)
    bl = base.lower()
    me = os.path.normcase(os.path.abspath(running or sys.executable))
    out = []
    try:
        names = os.listdir(d or ".")
    except OSError:
        return out
    for name in names:
        nl = name.lower()
        if nl == bl or not (nl.startswith(STAGE_PREFIX) or nl.endswith(".old")):
            continue
        core = nl
        while core.startswith(STAGE_PREFIX):
            core = core[len(STAGE_PREFIX):]
        if core.endswith(".old"):
            core = core[:-4]
        if core != bl:
            continue                       # 다른 프로그램 파일은 건드리지 않는다
        full = os.path.join(d, name)
        if os.path.normcase(os.path.abspath(full)) == me or not os.path.isfile(full):
            continue
        out.append(full)
    return sorted(out)


def cleanup_leftovers(exe_path: str = "", running: str = "") -> list:
    """남은 사본을 지운다 → 지운 것. 아직 도는(잠긴) 것은 다음에 켤 때 다시."""
    gone = []
    try:
        clear_stage()                      # 앱 폴더에 받아 둔 지난 판 · 비켜 둔 .old(v1.48)
    except Exception:
        pass
    for f in leftover_files(exe_path, running):
        try:
            os.remove(f)
            gone.append(f)
        except OSError:
            pass
    return gone


def stage_dir() -> str:
    """새 판을 받아 두는 곳 — 앱 폴더(%APPDATA%\\Planner\\update)(v1.48).

    예전엔 진짜 파일 옆(바탕화면 등)에 '_update_…' 로 받아 두었다. 그 이름의 파일이 잠겨 있으면(사본이 돌고
    있거나 백신 · 원드라이브가 붙잡으면) 받을 때마다 'WinError 32 — 다른 프로세스가 사용 중' 으로 업데이트가 막혔고,
    바탕화면에 '_update_…' · '.old' 가 남았다. 이제 바탕화면에는 진짜 파일 하나만 남는다.
    """
    d = config.base_dir() / "update"
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return str(d)


def old_path(target: str) -> str:
    """직전 판을 비켜 둘 곳 — 진짜 파일과 같은 드라이브면 앱 폴더(바탕화면에 .old 가 남지 않게), 아니면 그 옆.

    (드라이브가 다르면 도는 파일을 옮길 수 없다 — 이름 바꾸기만 된다)"""
    sd = stage_dir()
    same = os.path.splitdrive(os.path.abspath(sd))[0].lower() == \
        os.path.splitdrive(os.path.abspath(target))[0].lower()
    return os.path.join(sd, os.path.basename(target) + ".old") if same else target + ".old"


def clear_stage(keep: str = "") -> int:
    """앱 폴더에 남은 지난 업데이트 파일을 지운다(잠긴 것은 다음에) → 지운 수."""
    n = 0
    sd = stage_dir()
    try:
        names = os.listdir(sd)
    except OSError:
        return 0
    for name in names:
        f = os.path.join(sd, name)
        if keep and os.path.normcase(f) == os.path.normcase(keep):
            continue
        if os.path.normcase(os.path.abspath(f)) == os.path.normcase(os.path.abspath(sys.executable)):
            continue
        try:
            os.remove(f)
            n += 1
        except OSError:
            pass
    return n


def heal_stray_copy() -> bool:
    """사본('_update_…')으로 켜졌으면 진짜 자리로 옮겨 다시 켠다 → True 면 이 프로세스는 바로 끝낸다.

    사본이 진짜보다 새것(또는 같음)이면 진짜 파일을 사본으로 바꾸고, 옛것이면 사본만 지운다. 둘 다 진짜
    파일을 다시 켠다. 10분 안에 같은 사본으로 또 켜지면(옮기기가 안 됐다) 그냥 켜서 쓰게 둔다 — 앱이
    안 켜지는 고리에 빠지지 않게.
    """
    if not is_frozen() or sys.platform != "win32" or not is_stray():
        return False
    me = sys.executable
    mark = config.base_dir() / HEAL_MARK
    try:
        o = json.loads(mark.read_text(encoding="utf-8"))
        if o.get("from") == me and time.time() - float(o.get("at") or 0) < 600:
            return False
    except Exception:
        pass
    try:
        config.atomic_write(mark, json.dumps({"from": me, "at": time.time()}, ensure_ascii=False))
    except Exception:
        return False
    real = real_exe()
    try:
        newer = (not os.path.exists(real)) or os.path.getmtime(me) >= os.path.getmtime(real) - 2
    except OSError:
        newer = True
    tdir = os.path.dirname(real) or "."
    if newer:
        script = update_script(me, real, old_path(real), str(_log_path()), os.getpid(),
                               _parent_if_bootloader(), str(_status_path()))
    else:
        script = drop_script(me, real, str(_log_path()), os.getpid(), _parent_if_bootloader())
    _run_bat("planner_heal.bat", script, tdir)
    return True


def _run_bat(name: str, script: str, cwd: str) -> None:
    bat = os.path.join(tempfile.gettempdir(), name)
    # cmd 는 배치를 시스템 ANSI 코드페이지로 읽으므로 mbcs 로 저장(한글 경로 대응).
    try:
        with open(bat, "w", encoding="mbcs") as f:
            f.write(script)
    except (LookupError, UnicodeEncodeError):
        with open(bat, "w", encoding="utf-8") as f:
            f.write("chcp 65001 >nul\n" + script)
    # 깨끗한 환경으로 · exe 폴더에서 돌린다(옛 판의 임시 폴더를 새 판이 물려받지 않게 — clean_env)
    subprocess.Popen(["cmd", "/c", bat], env=clean_env(), cwd=cwd,
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def download(asset_url: str, progress=None, sha256: str = "") -> str:
    """자산을 임시 파일로 내려받고 경로 반환.

    **받은 크기를 반드시 검증한다.** stream=True 로 받다가 연결이 끊겨도
    iter_content 는 예외 없이 정상 종료한다. 예전엔 검증이 없어 절반짜리 exe 가
    그대로 설치되고, 교체 배치가 백업본까지 지워 앱이 아예 실행되지 않았다.

    progress(받은 바이트, 전체 바이트) — 받는 동안 진행 창(update_progress)에 알린다(v1.27).
    전체를 모르면 0. 이 함수는 일꾼 스레드에서 돈다 — progress 는 신호로 넘겨야 한다.
    """
    # 깃허브 API 주소에만 토큰을 싣는다 — 우회 길이 주는 서명된 주소에 토큰을 같이 보내면 거절당한다
    if not _host_ok(asset_url, start=True):
        raise RuntimeError("업데이트 받을 주소가 깃허브가 아닙니다 — 받지 않았습니다.")
    hdr = (_headers("application/octet-stream") if "api.github.com" in asset_url
           else {"Accept": "application/octet-stream"})
    r = requests.get(asset_url, headers=hdr, timeout=180, stream=True)
    if r.status_code != 200:
        raise RuntimeError(f"다운로드 실패 (HTTP {r.status_code})")
    final = str(getattr(r, "url", "") or "")
    if final and final != asset_url and not _host_ok(final, start=False):
        raise RuntimeError("업데이트 파일이 깃허브가 아닌 곳으로 넘겨졌습니다 — 받지 않았습니다.")
    expect = int(r.headers.get("Content-Length") or 0)
    # 앱 폴더로 바로 받는다(v1.48) — 임시 폴더에서 옮기다 백신이 막 받은 파일을 붙잡고 있으면 WinError 32 였다
    try:
        clear_stage()
    except Exception:
        pass
    fd, path = tempfile.mkstemp(suffix=".exe", prefix="planner_upd_", dir=stage_dir())
    got = 0
    digest = hashlib.sha256()

    def tell():
        if progress is not None:
            try:
                progress(got, expect)
            except Exception:
                pass                       # 화면 쪽이 탈나도 받기는 계속한다
    tell()
    try:
        with os.fdopen(fd, "wb") as f:
            for chunk in r.iter_content(chunk_size=1 << 16):
                if chunk:
                    f.write(chunk)
                    digest.update(chunk)
                    got += len(chunk)
                    tell()
    except Exception as e:
        _rm(path)
        raise RuntimeError(f"다운로드 중 연결이 끊겼습니다: {e}")

    if expect and got != expect:
        _rm(path)
        raise RuntimeError(
            f"다운로드가 완전하지 않습니다 ({got:,} / {expect:,} 바이트).\n"
            "네트워크 상태를 확인한 뒤 다시 시도하세요.")
    if got < 1_000_000:        # 정상 exe 는 50MB 안팎 — 1MB 미만이면 비정상
        _rm(path)
        raise RuntimeError(f"받은 파일이 너무 작습니다 ({got:,} 바이트).")
    # 지문 확인(v1.64.3) — 깃허브가 매긴 sha256 과 다르면 설치하지 않는다(받다 깨졌거나 바뀐 파일)
    if sha256 and digest.hexdigest() != sha256.lower():
        _rm(path)
        raise RuntimeError("받은 파일의 지문이 릴리스와 다릅니다 — 설치하지 않았습니다. 잠시 뒤 다시 시도해 주세요.")
    return path


def apply_and_restart(new_exe: str) -> None:
    """현재 exe 를 새 파일로 교체하고 재실행 (Windows 전용).

    안정화 설계(이번 개편):
      1) 새 파일을 대상 폴더(같은 볼륨)에 스테이징.
      2) 교체 배치를 실행하고 앱은 즉시 종료한다.
      3) 배치는 **PID 로 이전 프로세스가 완전히 끝날 때까지 대기**한 뒤 교체 →
         "앱이 안 죽어서 잠금이 안 풀리는" 상황을 확실히 처리.
      4) 잠금이 남아 있어도 **rename 트릭**(실행 중인 exe 도 이름 변경은 허용)으로
         기존 파일을 비켜 놓고 새 파일을 제자리에 둔다.
      5) 이전 프로세스가 끝난 뒤 재실행하므로 **중복 실행 방지(단일 인스턴스)** 와
         충돌하지 않는다.
      6) 배치는 시스템 기본 코드페이지(mbcs)로 저장 → **한글이 포함된 경로**도
         cmd 가 정상 인식(UTF-8 로 저장하면 한글 경로에서 모든 파일 작업 실패).
      7) 진행 상황을 %APPDATA%\\Planner\\update_log.txt 에 기록 → 문제 진단 용이.
    """
    if not is_frozen() or sys.platform != "win32":
        raise RuntimeError("실행 파일(exe) 상태에서만 자동 교체할 수 있습니다.")
    # 늘 **진짜 파일** 을 바꾼다 — 사본('_update_…')으로 켜져 있어도(v1.44). 그 사본은 끝난 뒤 지운다.
    target = real_exe()
    stray = sys.executable if is_stray() else ""
    tdir = os.path.dirname(target) or "."
    # 받은 파일은 앱 폴더에 그대로 두고 거기서 옮긴다(v1.48) — 바탕화면에 '_update_…' 를 만들지 않는다.
    # 같은 드라이브면 교체가 이름 바꾸기 한 번이고, 다르면 배치의 move 가 복사 후 지운다.
    staged = new_exe
    if os.path.normcase(os.path.dirname(os.path.abspath(new_exe))) != os.path.normcase(stage_dir()):
        staged = os.path.join(stage_dir(), os.path.basename(new_exe))
        shutil.move(new_exe, staged)
    old_full = old_path(target)
    # 사본 이름으로 남아 도는 옛 판(창 없이 남은 것)을 먼저 끝낸다 — 그 파일들을 붙잡고 있으면 교체가 막힌다
    try:
        kill_other_instances()
    except Exception:
        pass

    pid = os.getpid()
    ppid = _parent_if_bootloader()
    log, status = str(_log_path()), str(_status_path())
    try:
        os.remove(status)              # 지난 결과는 지운다(이번 결과만 남게)
    except Exception:
        pass

    script = update_script(staged, target, old_full, log, pid, ppid, status, stray=stray)
    _run_bat("planner_update.bat", script, tdir)



def clean_env() -> dict:
    """교체 배치(그리고 그 배치가 띄우는 새 판)에 넘길 **깨끗한 환경 변수** (v1.26.2).

    ⚠️ 한 파일 exe(PyInstaller)는 풀어 놓은 임시 폴더(_MEI…)를 환경 변수(_PYI_…)로 자식에게
       알린다. 그 값이 배치 → 새 판으로 그대로 넘어가면 새 판이 '같은 exe 의 자식' 으로 보고
       **끝나는 옛 판의 임시 폴더를 그대로 쓴다.** 옛 판은 끝나며 그 폴더를 지우려다 못 지워
       'Failed to remove temporary directory … _MEI…' 경고를 띄우고, 새 판은 파일이 반쯤
       지워진 폴더로 켜지다 뜨지 못했다(지점장 PC, v1.26 업데이트 직후).
       → _PYI_/_MEIPASS 변수와 임시 폴더를 가리키는 값을 빼고, 새로 풀라고 알린다
         (PYINSTALLER_RESET_ENVIRONMENT=1 — PyInstaller 6.9+ 가 공식으로 읽는 스위치).
    """
    mei = os.path.normcase(os.path.abspath(getattr(sys, "_MEIPASS", "") or "")) \
        if getattr(sys, "_MEIPASS", "") else ""
    env = {}
    for k, v in os.environ.items():
        ku = k.upper()
        if ku.startswith("_PYI_") or ku.startswith("_MEIPASS") or ku == "PYINSTALLER_RESET_ENVIRONMENT":
            continue
        if mei and ku == "PATH":
            v = os.pathsep.join(x for x in v.split(os.pathsep)
                                if x and not os.path.normcase(os.path.abspath(x)).startswith(mei))
        elif mei and mei in os.path.normcase(v):
            continue                    # QT_PLUGIN_PATH 처럼 옛 임시 폴더를 가리키는 값
        env[k] = v
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def update_script(staged: str, target: str, old_full: str, log: str, pid: int,
                  ppid: int = 0, status: str = "", stray: str = "") -> str:
    """교체 배치 본문. apply_and_restart 가 파일로 써서 돌린다.

    따로 떼어 둔 것은 검사(tools/verify/verify_update.py)가 이 글을 그대로 받아
    가짜 파일들 위에서 한 줄씩 돌려 보기 위해서다 — 윈도 없이도 '끝내 실패하면
    프로그램이 사라지는가' 를 확인할 수 있다.

    ppid — 한 파일 exe(PyInstaller)는 프로세스가 둘이다(풀어 놓는 부모 + 실제로 도는
    자식). 자식(pid)만 기다리면 부모가 아직 exe 를 쥐고 있을 수 있어 둘 다 기다린다.
    status — 결과 한 줄(ok / fail missing / fail locked). 다음에 켤 때 읽고 알려 준다.
    stray — 사본('_update_…')으로 켜져 있던 판이면 그 파일. 교체가 끝나면 지운다(v1.44).
    """
    # 배치는 윈도에서만 돈다 — 경로도 윈도 규칙(ntpath)으로 자른다
    # (윈도에선 os.path 가 곧 ntpath 라 같고, 검사 환경에서도 똑같이 나온다)
    # 비켜 두기 · 되돌리기는 이름 바꾸기(ren) 대신 옮기기(move) — 직전 판은 앱 폴더로 간다(v1.48, old_path)
    status = status or ntpath.join(ntpath.dirname(log), "update_status.txt")
    return f"""@echo off
setlocal enableextensions disabledelayedexpansion
rem ⚠️ 늦은 펼침(!…!)은 끈다 — 켜 두면 경로에 '!' 가 든 폴더(예: 바탕화면!)에서 경로가 깨졌다.
rem    고리는 goto 로 한 줄씩 도므로 %N% 로도 셈이 맞다.
set "SRC={staged}"
set "DST={target}"
set "OLD={old_full}"
set "LOG={log}"
set "STATUS={status}"
set "PID={pid}"
set "PPID={ppid}"
set "STRAY={stray}"
set "PYINSTALLER_RESET_ENVIRONMENT=1"
echo [update] start SRC=%SRC% DST=%DST% PID=%PID% PPID=%PPID% > "%LOG%"

rem 1) 이전(현재) 프로세스가 완전히 끝날 때까지 대기 — 자식(PID)과 부모(PPID) 모두.
rem    30초가 지나도 남아 있으면 **끝내 버린다**. 예전엔 40초 뒤 그냥 넘어갔는데,
rem    옛 판이 남아 있으면 새 판이 떠도 '이미 실행 중' 으로 보고 옛 창만 불러온 뒤
rem    스스로 꺼졌다 → 업데이트를 해도 계속 옛 판(v1.22.1 무한 업데이트).
set /a N=0
:waitproc
tasklist /FI "PID eq %PID%" 2>nul | find "%PID%" >nul
if errorlevel 1 goto waitparent
set /a N+=1
if %N% gtr 30 goto forcekill
timeout /t 1 /nobreak >nul
goto waitproc
:waitparent
if "%PPID%"=="0" goto gone
tasklist /FI "PID eq %PPID%" 2>nul | find "%PPID%" >nul
if errorlevel 1 goto gone
set /a N+=1
if %N% gtr 30 goto forcekill
timeout /t 1 /nobreak >nul
goto waitparent
:forcekill
rem ⚠️ /T(딸린 프로세스까지)는 쓰지 않는다 — 이 배치(cmd)가 바로 옛 판이 띄운 '딸린 프로세스' 라,
rem    /T 로 끝내면 배치 자신까지 끝나 교체도 다시 켜기도 못 한 채 프로그램이 사라졌다(v1.28.1)
echo [update] old process still running after 30s - ending it >> "%LOG%"
taskkill /F /PID %PID% >nul 2>&1
if not "%PPID%"=="0" taskkill /F /PID %PPID% >nul 2>&1
timeout /t 2 /nobreak >nul
:gone
echo [update] old process ended (waited %N%s) >> "%LOG%"
timeout /t 1 /nobreak >nul

rem 2) 새 파일로 교체 (최대 60회 재시도, 잠겨 있으면 rename 트릭)
rem    ⚠️ 복사(copy)가 아니라 **옮기기(move)** 다(v1.44) — 복사 뒤 받아 둔 파일을 지우면 백신이 막 받은
rem       exe 를 붙잡고 있어 조용히 실패해 '_update_…' 가 바탕화면에 남았다(진짜처럼 보여 켜게 된다).
rem    ⚠️ 직전 판(.old) 지우기는 **고리 밖에서 한 번만** 한다. 예전엔 고리 첫 줄에
rem       있어서, 원본을 .old 로 비켜 둔 다음 바퀴에 그 원본을 지웠다 — 끝내 복사가
rem       안 되면 새 판도 옛 판도 없어 프로그램이 아예 사라졌다.
rem    지난번 교체가 도중에 멈춰 원본이 .old 로만 남아 있으면 먼저 되돌린다.
if not exist "%DST%" if exist "%OLD%" move /Y "%OLD%" "%DST%" >nul 2>&1
del "%OLD%" >nul 2>&1
set /a N=0
:copyloop
rem 받아 둔 새 파일이 없어졌으면(백신이 지운 경우가 많다) 기다려도 소용없다
if not exist "%SRC%" goto srcgone
move /Y "%SRC%" "%DST%" >nul 2>&1
if not errorlevel 1 goto copied
rem 아직 잠겨 있으면: 실행 파일도 '이름 변경 · 같은 드라이브 안 옮기기' 는 허용됨 → 앱 폴더로 비켜 놓고 옮기기(v1.48)
rem (이미 비켜 뒀으면 다시 비키지 않는다 — 비켜 둔 원본을 덮지 않게)
if exist "%DST%" if not exist "%OLD%" move /Y "%DST%" "%OLD%" >nul 2>&1
move /Y "%SRC%" "%DST%" >nul 2>&1
if not errorlevel 1 goto copied
set /a N+=1
if %N% gtr 60 goto giveup
timeout /t 1 /nobreak >nul
goto copyloop
:copied
echo [update] replaced ok >> "%LOG%"
echo ok> "%STATUS%"

rem 3) 새 버전 실행 (탐색기 컨텍스트 = 더블클릭과 동일한 깨끗한 환경)
timeout /t 2 /nobreak >nul
explorer.exe "%DST%"
echo [update] relaunched >> "%LOG%"

rem 4) 정리 — 직전 버전(%OLD%)은 남겨둔다(새 판이 잘 켜지면 그 판이 지운다 — cleanup_leftovers).
rem    사본으로 켜져 있던 판이면 그 사본도 지운다(이미 끝났다 — 몇 번 다시 해 본다).
if exist "%SRC%" del "%SRC%" >nul 2>&1
if "%STRAY%"=="" goto done
set /a N=0
:straydel
del "%STRAY%" >nul 2>&1
if not exist "%STRAY%" goto done
set /a N+=1
if %N% gtr 10 goto done
timeout /t 1 /nobreak >nul
goto straydel
:srcgone
echo [update] NEW FILE MISSING - removed by antivirus? >> "%LOG%"
echo fail missing> "%STATUS%"
goto restore
:giveup
echo [update] GIVE UP - target still locked >> "%LOG%"
echo fail locked> "%STATUS%"
:restore
rem 원본을 비켜 둔 채 끝내지 않는다 — 제자리로 되돌리고 옛 판을 다시 띄운다
if not exist "%DST%" if exist "%OLD%" move /Y "%OLD%" "%DST%" >nul 2>&1
if exist "%DST%" echo [update] old version restored >> "%LOG%"
if exist "%DST%" explorer.exe "%DST%"
:done
del "%~f0" >nul 2>&1
"""


def drop_script(stray: str, target: str, log: str, pid: int, ppid: int = 0) -> str:
    """사본이 진짜보다 옛것일 때 — 사본이 끝나기를 기다려 지우고 진짜를 켠다(heal_stray_copy)."""
    return f"""@echo off
setlocal enableextensions disabledelayedexpansion
rem ⚠️ 늦은 펼침(!…!)은 끈다 — 켜 두면 경로에 '!' 가 든 폴더(예: 바탕화면!)에서 경로가 깨졌다.
rem    고리는 goto 로 한 줄씩 도므로 %N% 로도 셈이 맞다.
set "SRC={stray}"
set "DST={target}"
set "LOG={log}"
set "PID={pid}"
set "PPID={ppid}"
set "PYINSTALLER_RESET_ENVIRONMENT=1"
echo [heal] drop old copy %SRC% >> "%LOG%"
set /a N=0
:waitproc
tasklist /FI "PID eq %PID%" 2>nul | find "%PID%" >nul
if errorlevel 1 goto waitparent
set /a N+=1
if %N% gtr 30 goto gone
timeout /t 1 /nobreak >nul
goto waitproc
:waitparent
if "%PPID%"=="0" goto gone
tasklist /FI "PID eq %PPID%" 2>nul | find "%PPID%" >nul
if errorlevel 1 goto gone
set /a N+=1
if %N% gtr 30 goto gone
timeout /t 1 /nobreak >nul
goto waitparent
:gone
set /a N=0
:dropdel
del "%SRC%" >nul 2>&1
if not exist "%SRC%" goto launch
set /a N+=1
if %N% gtr 10 goto launch
timeout /t 1 /nobreak >nul
goto dropdel
:launch
if exist "%DST%" explorer.exe "%DST%"
del "%~f0" >nul 2>&1
"""


# ---------------------------------------------------------------------------
# 업데이트 뒤처리 — 결과 알림 · 남은 옛 판 넘겨받기 · 자동 업데이트 횟수
# ---------------------------------------------------------------------------
AUTO_MAX_TRIES = 2              # 같은 판을 자동으로 이만큼 시도해도 안 되면 그만(매번 꺼지지 않게)


def _log_path():
    return config.base_dir() / "update_log.txt"


def _status_path():
    return config.base_dir() / "update_status.txt"


def _attempt_path():
    return config.base_dir() / "update_attempt.json"


def _no_window() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _tasklist(filt: str) -> list:
    """[(이미지 이름, pid)] — 윈도 tasklist. 못 읽으면 []."""
    try:
        out = subprocess.run(["tasklist", "/FI", filt, "/FO", "CSV", "/NH"],
                             capture_output=True, text=True, encoding="mbcs",
                             errors="replace", timeout=10,
                             creationflags=_no_window()).stdout
    except Exception:
        return []
    rows = []
    for ln in out.splitlines():
        parts = [x.strip().strip('"') for x in ln.split('","')]
        if len(parts) >= 2 and parts[1].strip('"').isdigit():
            rows.append((parts[0].strip('"'), int(parts[1].strip('"'))))
    return rows


def _parent_if_bootloader() -> int:
    """부모 프로세스가 같은 exe(한 파일 exe 의 풀어 놓는 쪽)이면 그 pid, 아니면 0.

    ⚠️ 그냥 부모를 넘기면 안 된다 — 개발 실행이면 부모가 탐색기·명령창일 수 있고,
       배치가 30초 뒤 그것까지 끝내 버린다.
    """
    try:
        ppid = os.getppid()
        me = os.path.basename(sys.executable).lower()
        for name, pid in _tasklist(f"PID eq {ppid}"):
            if pid == ppid and name.lower() == me:
                return ppid
    except Exception:
        pass
    return 0


# ---------------------------------------------------------------------------
# 'Failed to remove temporary directory … _MEI…' 경고 막기(v1.28.1)
# ---------------------------------------------------------------------------
# 한 파일 exe(PyInstaller)는 프로세스가 둘이다 — exe 를 임시 폴더(_MEI…)에 풀어 놓는 부모와
# 실제로 도는 자식(이 프로그램). 자식이 끝나면 부모가 그 폴더를 지우는데, 백신 등이 파일을 붙잡고
# 있으면 1초 간격으로 15번 다시 해 본 뒤 **경고 창**을 띄우고 확인을 누를 때까지 남는다(부트로더
# pyi_main.c · pyi_win32_mitigate_locked_temporary_directory). 업데이트로 끝날 때 자주 보였다.
# → 끝나기 직전에 부모를 먼저 끝내 지우기를 아예 안 하게 하고(경고 없음), 남은 우리 임시 폴더는
#   다음에 켤 때(또는 두 번째 실행 뒤) 조용히 지운다. 부트로더는 Job 개체를 쓰지 않아 부모가
#   끝나도 자식·교체 배치는 그대로 돈다.
TEMP_MARKER = "planner.ico"      # 우리 exe 가 임시 폴더 맨 위에 풀어 놓는 파일 — 남의 프로그램 폴더는 안 건드린다


def release_bootloader() -> bool:
    """부모(풀어 놓는 쪽)를 먼저 끝낸다 — 끝날 때 임시 폴더를 못 지워 경고 창을 띄우지 않게.

    부모가 정말 이 exe 일 때만(경로가 같을 때만) 끝낸다. 끝냈으면 True.
    """
    if not is_frozen() or sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)   # 공용 windll 의 함수 정의를 바꾸지 않게
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        k32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        k32.QueryFullProcessImageNameW.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                   ctypes.POINTER(wintypes.DWORD))
        k32.TerminateProcess.restype = wintypes.BOOL
        k32.TerminateProcess.argtypes = (wintypes.HANDLE, wintypes.UINT)
        k32.CloseHandle.argtypes = (wintypes.HANDLE,)
        ppid = os.getppid()
        h = k32.OpenProcess(0x0001 | 0x1000, False, ppid)    # TERMINATE | QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            buf = ctypes.create_unicode_buffer(32768)
            size = wintypes.DWORD(len(buf))
            if not k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                return False
            same = os.path.normcase(os.path.abspath(buf.value)) == \
                os.path.normcase(os.path.abspath(sys.executable))
            if not same:
                return False                 # 부모가 이 exe 가 아니다(탐색기 등) — 건드리지 않는다
            return bool(k32.TerminateProcess(h, 0))
        finally:
            k32.CloseHandle(h)
    except Exception:
        return False


def cleanup_old_temp(min_age_sec: int = 120) -> int:
    """지난번 실행들이 남긴 우리 임시 폴더(_MEI…)를 지운다 → 지운 개수.

    · 지금 쓰는 폴더(sys._MEIPASS)는 빼고 · 우리 표시 파일(TEMP_MARKER)이 있는 것만 ·
      막 만들어진 것(min_age_sec 안)은 두고 · 못 지우는 것(아직 잠김)은 다음에 다시.
    """
    if not is_frozen():
        return 0
    me = getattr(sys, "_MEIPASS", "") or ""
    if not me:
        return 0
    me_n = os.path.normcase(os.path.abspath(me))
    base = os.path.dirname(os.path.abspath(me))
    n = 0
    try:
        names = os.listdir(base)
    except OSError:
        return 0
    for name in names:
        if not name.startswith("_MEI"):
            continue
        p = os.path.join(base, name)
        if os.path.normcase(os.path.abspath(p)) == me_n or not os.path.isdir(p):
            continue
        if not os.path.isfile(os.path.join(p, TEMP_MARKER)):
            continue
        try:
            if time.time() - os.path.getmtime(p) < min_age_sec:
                continue
        except OSError:
            continue
        shutil.rmtree(p, ignore_errors=True)
        if not os.path.exists(p):
            n += 1
    return n


def kill_other_instances() -> int:
    """같은 exe 로 도는 다른 프로세스(남아 있는 옛 판)를 끝낸다. 끝낸 수."""
    if sys.platform != "win32":
        return 0
    me = {os.getpid(), os.getppid()}
    name = os.path.basename(real_exe())
    n = 0
    # 진짜 이름으로 도는 것 + 업데이트 사본 이름('_update_…')으로 도는 것(v1.44) — 사본으로 켜 둔 옛 판이
    # 남아 있으면 새 판이 그 창만 불러오고 꺼져 계속 옛 판이 보였다.
    rows = _tasklist(f"IMAGENAME eq {name}") + [
        (nm, pid) for nm, pid in _tasklist(f"IMAGENAME eq {STAGE_PREFIX}*")
        if os.path.basename(real_exe(nm)).lower() == name.lower()]
    seen = set()
    for _nm, pid in rows:
        if pid in me or pid in seen:
            continue
        seen.add(pid)
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True,
                           timeout=10, creationflags=_no_window())
            n += 1
        except Exception:
            pass
    return n


def just_installed(window_sec: int = 600) -> bool:
    """방금 업데이트 배치가 이 exe 를 깔고 띄웠는가(옛 배치도 'replaced ok' 를 적는다)."""
    try:
        p = _log_path()
        if not p.exists() or time.time() - p.stat().st_mtime > window_sec:
            return False
        return "replaced ok" in p.read_text(encoding="mbcs" if sys.platform == "win32"
                                            else "utf-8", errors="replace")
    except Exception:
        return False


def last_failure() -> str:
    """지난 업데이트가 실패했으면 그 이유('missing' / 'locked'), 아니면 ""."""
    try:
        p = _status_path()
        if not p.exists():
            return ""
        txt = p.read_text(encoding="utf-8", errors="replace").strip()
        if txt.startswith("fail"):
            return txt.split()[-1] if len(txt.split()) > 1 else "unknown"
    except Exception:
        pass
    return ""


def idle_seconds():
    """PC 를 마지막으로 만진 뒤 몇 초(윈도 GetLastInputInfo). 모르면 None.

    켜 둔 채로 찾은 새 판을 '쓰지 않을 때' 바꾸려고 본다 — 창이 보이는데 사람이 쓰는 중이면
    다시 켜지는 창이 일을 가로막는다. 이 프로그램이 아니라 PC 전체를 본다(다른 프로그램을
    쓰는 중이어도 새 창이 앞으로 튀어나오면 방해가 된다).
    """
    if sys.platform != "win32":
        return None
    try:
        import ctypes

        class _LII(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
        lii = _LII()
        lii.cbSize = ctypes.sizeof(_LII)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
            return None
        ms = (ctypes.windll.kernel32.GetTickCount() - lii.dwTime) & 0xFFFFFFFF
        return ms / 1000.0
    except Exception:
        return None


# 켜 둔 채로 조용히 업데이트할 때(v1.26) — 트레이에 숨어 있던 판이면 새 판도 트레이로 켠다.
# 교체 배치는 탐색기로 새 판을 띄워(깨끗한 환경) 실행 인자를 넘길 수 없다. 그래서 옛 판이
# 끝나기 전에 표시를 남기고, 새 판이 켜자마자 읽고 지운다(15분이 지난 표시는 버린다).
_RESUME = "update_resume.json"


def mark_resume(tray: bool, to: str = "") -> None:
    """to — 바꾸려는 새 판 번호. 새 판이 켜지면 '업데이트 완료' 를 보여 준다(v1.27)."""
    try:
        config.atomic_write(config.base_dir() / _RESUME,
                            json.dumps({"tray": bool(tray), "at": time.time(),
                                        "from": config.APP_VERSION, "to": str(to or "").lstrip("v")}))
    except Exception:
        pass


def take_resume() -> dict:
    """업데이트로 다시 켜졌으면 {tray, from, to} — 15분이 지난 표시는 버린다. 읽으면 지운다."""
    p = config.base_dir() / _RESUME
    try:
        o = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}
    try:
        p.unlink()
    except Exception:
        pass
    if not isinstance(o, dict) or time.time() - float(o.get("at") or 0) >= 900:
        return {}
    return o


def take_resume_tray() -> bool:
    """업데이트로 다시 켜진 판이 트레이로 시작해야 하나. 읽으면 지운다."""
    return bool(take_resume().get("tray"))


_LAST_RUN = "last_version.json"


def note_run_version() -> str:
    """지난번에 켠 판 번호를 돌려주고(처음이면 "") 지금 판을 적는다 — '업데이트 완료' 를 가린다."""
    p = config.base_dir() / _LAST_RUN
    prev = ""
    try:
        prev = str(json.loads(p.read_text(encoding="utf-8")).get("version") or "")
    except Exception:
        prev = ""
    if prev != config.APP_VERSION:
        try:
            config.atomic_write(p, json.dumps({"version": config.APP_VERSION}))
        except Exception:
            pass
    return prev


def finished_update(resume: dict, prev: str = "") -> str:
    """방금 업데이트로 이 판이 켜졌으면 그 판 번호(→ '업데이트 완료'), 아니면 "".

    · 바꾸기 전에 남긴 표시(mark_resume 의 to)가 지금 판이면
    · 지난번에 켠 판(prev)보다 지금 판이 높으면(직접 받아 바꾼 경우도)
    · 기록이 없는 첫 판인데 방금 교체 배치가 깔았으면(v1.26 → v1.27 처럼 표시를 몰랐던 옛 판이 바꾼 경우)
    되돌림(교체 실패로 옛 판이 다시 켜짐)은 완료가 아니다.
    """
    cur = config.APP_VERSION
    to = str((resume or {}).get("to") or "").lstrip("v")
    if to and _parse_ver(to) == _parse_ver(cur) and (resume or {}).get("from") != cur:
        return cur
    if prev:
        return cur if _parse_ver(cur) > _parse_ver(prev) else ""
    return cur if just_installed() else ""


def ack_failure() -> None:
    try:
        _status_path().unlink()
    except Exception:
        pass


def failure_text(reason: str) -> str:
    why = {"missing": "받아 둔 새 프로그램 파일이 사라졌습니다 — 백신(바이러스 검사)이 "
                      "지웠을 수 있습니다.",
           "locked": "프로그램 파일이 잠겨 있어 바꾸지 못했습니다."}.get(
        reason, "프로그램 파일을 바꾸지 못했습니다.")
    return (f"지난 업데이트를 마치지 못해 이전 판(v{config.APP_VERSION})으로 켜졌습니다.\n\n"
            f"{why}\n\n[받는 곳 열기] 를 눌러 최신 판을 직접 받아, 지금 쓰는 프로그램 파일과 "
            "바꿔 주세요(프로그램을 완전히 끈 뒤).")


def _parse_attempt() -> dict:
    try:
        return json.loads(_attempt_path().read_text(encoding="utf-8")) or {}
    except Exception:
        return {}


def attempts(version: str) -> int:
    d = _parse_attempt()
    return int(d.get("count", 0)) if d.get("version") == version else 0


def note_attempt(version: str) -> None:
    n = attempts(version) + 1
    try:
        config.atomic_write(_attempt_path(), json.dumps(
            {"version": version, "count": n, "at": time.strftime("%Y-%m-%d %H:%M:%S")}))
    except Exception:
        pass


def clear_attempt_if_done(current: str) -> None:
    """지금 판이 시도하던 판 이상이면(업데이트가 됐으면) 기록을 지운다."""
    d = _parse_attempt()
    if d and _parse_ver(d.get("version", "")) <= _parse_ver(current):
        try:
            _attempt_path().unlink()
        except Exception:
            pass

