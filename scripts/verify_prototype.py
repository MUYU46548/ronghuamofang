# -*- coding: utf-8 -*-
"""一条命令验收批评账原型：单测 + 仓检 + 服务冒烟。

跑法：.venv/Scripts/python.exe scripts/verify_prototype.py
全过退出码 0，任一失败退出码 1。看清每一项 PASS / FAIL，不靠"应该没问题"。
"""
import json
import subprocess
import sys
import threading
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = str(ROOT / ".venv" / "Scripts" / "python.exe")
if not Path(PY).exists():
    PY = sys.executable
sys.path.insert(0, str(ROOT / "scripts"))

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print("[%s] %s%s" % ("PASS" if ok else "FAIL", name, ("  " + detail) if detail else ""))
    return bool(ok)


def run_unittest():
    mods = [
        "tests.unit.test_critique_map",
        "tests.unit.test_critique_app",
        "tests.unit.test_critique_source",
        "tests.unit.test_critique_drift_real",
        "tests.unit.test_critique_e2e_real",
    ]
    p = subprocess.run([PY, "-m", "unittest"] + mods, cwd=str(ROOT),
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    tail = (p.stderr or p.stdout or "").strip().splitlines()
    summary = tail[-1] if tail else ""
    ran = ""
    for line in tail:
        if line.startswith("Ran "):
            ran = line
            break
    return check("单测", p.returncode == 0, ran or summary)


def run_nfctl():
    p = subprocess.run([PY, "scripts/nfctl.py", "check"], cwd=str(ROOT),
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    out = p.stdout + p.stderr
    bad = "阻塞项" in out and "阻塞项: 无" not in out
    return check("仓检（nfctl check）", p.returncode == 0 and not bad,
                 "无阻塞" if not bad else "有阻塞项")


def run_smoke(root):
    from utils import critique_app as APP

    srv = APP.make_server(root, 0)
    host, port = srv.server_address[:2]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    base = "http://%s:%d" % (host, port)

    def get(path):
        with urllib.request.urlopen(base + path, timeout=10) as r:
            return r.status, json.loads(r.read().decode("utf-8"))

    ok = True
    try:
        with urllib.request.urlopen(base + "/", timeout=10) as r:
            ok &= check("服务首页", r.status == 200 and b"/api/map" in r.read())
        st, m = get("/api/map")
        ok &= check("/api/map", st == 200 and "issues" in m,
                    "问题 %d 个" % len(m.get("issues") or []))
        st, d = get("/api/doctor")
        ok &= check("/api/doctor", st == 200 and d.get("ok") is True,
                    "问题 %d 个" % len(d.get("problems") or []))
        st, pr = get("/api/prompt")
        ok &= check("/api/prompt", st == 200 and isinstance(pr.get("text"), str))
        st, sig = get("/api/signature")
        ok &= check("/api/signature", st == 200 and sig.get("sig"))
    finally:
        srv.shutdown()
        srv.server_close()
    return ok


def main():
    print("== 批评账原型验收 ==\n")
    run_unittest()
    run_nfctl()
    run_smoke(ROOT)
    bad = [r for r in RESULTS if not r[1]]
    print("\n== %s ==（%d 项，失败 %d）"
          % ("全部通过" if not bad else "有失败", len(RESULTS), len(bad)))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
