"""게임 서버(index.ts)를 가짜 DB 위에서 진짜로 돌린다 — run('v184.mjs') → (됐나, 나온 글). node · esbuild 가 없으면 None."""
import json
import os
import pathlib
import shutil
import subprocess
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
FN = HERE.parents[2] / "supabase" / "functions" / "omok"


def _esbuild(args: list):
    npx = shutil.which("npx")
    return subprocess.run([npx, "-y", "esbuild@0.24.0", "--log-level=warning"] + args,
                          capture_output=True, text=True, timeout=180)


def build(out: str = "") -> str:
    """index.ts · rules.ts → 자바스크립트(가짜 Supabase 에 물린다). 못 만들면 ""."""
    if not shutil.which("npx") or not shutil.which("node"):
        return ""
    d = pathlib.Path(out or tempfile.mkdtemp(prefix="omok_srv_"))
    src = (FN / "index.ts").read_text(encoding="utf-8")
    line = 'import { createClient } from "npm:@supabase/supabase-js@2";'
    assert line in src, "index.ts 의 supabase import 줄이 바뀌었습니다 — run.py 도 고쳐 주세요"
    (d / "index.ts").write_text(src.replace(line, 'import { createClient } from "./fake_supabase.mjs";')
                                .replace('from "./rules.ts"', 'from "./rules.js"').replace('from "./games.ts"', 'from "./games.js"'), encoding="utf-8")
    for t in ("rules.ts", "games.ts"):
        shutil.copy(FN / t, d / t)
    for f in HERE.glob("*.mjs"):
        shutil.copy(f, d / f.name)
    r = _esbuild([str(d / "index.ts"), str(d / "rules.ts"), str(d / "games.ts"), "--format=esm", "--outdir=" + str(d)])
    if r.returncode != 0:
        print("  (esbuild)", r.stderr[:400])
        return ""
    return str(d)


def run(d: str, name: str):
    r = subprocess.run([shutil.which("node"), os.path.join(d, name)], capture_output=True, text=True, timeout=120)
    return r.returncode == 0, r.stdout + r.stderr[-1500:]


def js(d: str, code: str, data=None):
    """rules.js 를 불러 셈 — code 는 R(rules) · G(games) · D(준 자료)로 값을 돌려주는 식."""
    p = os.path.join(d, "_q.mjs")
    with open(p, "w", encoding="utf-8") as f:
        f.write('import * as R from "./rules.js"; import * as G from "./games.js"; import fs from "node:fs";\n'
                'const D = JSON.parse(fs.readFileSync(0, "utf8"));\n'
                f'console.log(JSON.stringify(({code})));\n')
    r = subprocess.run([shutil.which("node"), p], input=json.dumps(data), capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-1500:])
    return json.loads(r.stdout)
