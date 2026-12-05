# -*- coding: utf-8 -*-
"""存量库整理的 HTTP 入口（2026-12-05）。

三条口径与命令行同一份实现，这里只验“HTTP 这层有没有把闸装对”：
- `GET /vault/plan` 只读：返回清单，**盘上一个字节都不动**；
- `POST /vault/candidates` 只列：不写文件；
- `POST /vault/export` 写盘：无 GUI 令牌 → 403；有令牌 + write:true → 真写；
  write:false → 只预览。

用法：python tests/http/test_vault_tools_http.py
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
PY = str(ROOT / ".venv" / "Scripts" / "python.exe")
if not Path(PY).exists():
    PY = sys.executable
PORT = 8929
BASE = "http://127.0.0.1:%d" % PORT
GUI_TOKEN = "vault-selftest-token"

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:200]) if detail else ""))


def req(method, path, body=None, timeout=20, gui=False):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    r = urllib.request.Request(BASE + path, data=data, method=method)
    r.add_header("Content-Type", "application/json")
    if gui:
        # GUI 是**双因子**：来源头 + 主进程签发的 token，缺一不可（agent_guard.is_trusted_gui）。
        # 只给 token 会被判成 False —— 2026-12-05 实测踩过：接口一直 403，看着像端点坏了。
        r.add_header("X-Mofang-Source", "gui")
        r.add_header("X-Mofang-Token", GUI_TOKEN)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            payload = json.loads(e.read().decode("utf-8"))
        except Exception:                                      # noqa: BLE001
            payload = {}
        return e.code, payload
    except Exception as e:                                     # noqa: BLE001
        return 0, {"error": str(e)}


def wait_up(timeout=40):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with urllib.request.urlopen(BASE + "/health", timeout=2):
                return True
        except Exception:                                      # noqa: BLE001
            time.sleep(0.4)
    return False


LONG = ("这一条写的是某个条目的具体内容，要足够长才算资料。\n"
        "安巡司调查员顾行简，寡言，查十四层停时。\n" * 4)


def make_vault():
    v = Path(tempfile.mkdtemp(prefix="nf_vault_http_"))
    (v / "角色").mkdir(parents=True, exist_ok=True)
    (v / "README.md").write_text("# 说明\n\n目录。\n", encoding="utf-8")
    (v / "角色" / "顾行简.md").write_text("# 顾行简\n\n" + LONG, encoding="utf-8")
    (v / "角色" / "B2.md").write_text("# B2\n\n" + LONG, encoding="utf-8")
    return v


def main():
    print("=" * 64)
    print("  存量库整理 HTTP 端到端")
    print("=" * 64)
    tmp = Path(tempfile.mkdtemp(prefix="nf_vault_api_"))
    for sub in ("scripts", "config", "prompts", "templates"):
        src = ROOT / sub
        if src.is_dir():
            shutil.copytree(src, tmp / sub,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (tmp / "data").mkdir(parents=True, exist_ok=True)
    vault = make_vault()
    out = Path(tempfile.mkdtemp(prefix="nf_vault_out_"))

    env = dict(os.environ, NF_LICENSE_ACK="1", NF_GUI_TOKEN=GUI_TOKEN)
    proc = subprocess.Popen(
        [PY, str(tmp / "scripts" / "nf_api.py"), "--port", str(PORT), "--root", str(tmp)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, cwd=str(tmp))
    try:
        if not wait_up():
            check("服务起来", False, "探活超时")
            return
        check("服务起来（127.0.0.1:%d）" % PORT, True)

        print("\n[V1] 盘点：只读")
        code, d = req("GET", "/vault/plan?dir=" + urllib.parse.quote(str(vault)))
        check("GET /vault/plan → 200", code == 200, (code, str(d.get("error"))[:60]))
        plan = d.get("plan") or {}
        check("数到 3 个 .md", plan.get("total_md") == 3, plan.get("total_md"))
        check("README 算元文件", "README.md" in (plan.get("meta_files") or []),
              plan.get("meta_files"))

        print("\n[V2] 候选：只列不写")
        before = sorted(p.name for p in out.iterdir())
        code, d = req("POST", "/vault/candidates", {"dir": str(vault)})
        check("POST /vault/candidates → 200", code == 200, code)
        rows = ((d.get("result") or {}).get("candidates") or [])
        check("列出 2 条候选", len(rows) == 2, [r.get("name") for r in rows])
        check("没写任何文件", sorted(p.name for p in out.iterdir()) == before)

        print("\n[V3] 导出：无 GUI 令牌 → 403（不许替作者落盘）")
        code, d = req("POST", "/vault/export",
                      {"dir": str(vault), "mode": "markdown", "out": str(out), "write": True})
        check("无令牌 403", code == 403, (code, str(d.get("error"))[:60]))
        check("403 时一个文件都没写", not list(out.glob("*.md")), list(out.glob("*.md")))

        print("\n[V4] 导出预览（write:false）：200 且不写")
        code, d = req("POST", "/vault/export",
                      {"dir": str(vault), "mode": "markdown", "out": str(out), "write": False})
        check("预览 200", code == 200, (code, str(d.get("error"))[:60]))
        check("预览也没写", not list(out.glob("*.md")), list(out.glob("*.md")))

        print("\n[V5] 导出落地（GUI + write:true）：真写 2 个")
        code, d = req("POST", "/vault/export",
                      {"dir": str(vault), "mode": "markdown", "out": str(out), "write": True},
                      gui=True)
        files = sorted(p.name for p in out.glob("*.md"))
        check("GUI 下 200", code == 200, (code, str(d.get("error"))[:80]))
        check("写了 2 个候选", len(files) == 2, files)
        check("文件名带“候选·”", all(f.startswith("候选·") for f in files), files)

        print("\n[V6] 分批导出：分到 批次-XX/ 并生成台账")
        out2 = Path(tempfile.mkdtemp(prefix="nf_vault_batch_"))
        try:
            code, d = req("POST", "/vault/export",
                          {"dir": str(vault), "mode": "markdown", "out": str(out2),
                           "write": True, "batch_size": 1}, gui=True)
            check("分批导出 200", code == 200, (code, str(d.get("error"))[:80]))
            check("批次目录出现", (out2 / "批次-01").is_dir() and (out2 / "批次-02").is_dir(),
                  sorted(p.name for p in out2.iterdir()))
            check("台账生成", (out2 / "候选清单.json").is_file(), "")

            print("\n[V7] 审核台账：读得到，写要 GUI")
            code, d = req("GET", "/vault/review?dir=" + urllib.parse.quote(str(out2)))
            s = d.get("summary") or {}
            check("GET 200", code == 200, (code, str(d.get("error"))[:60]))
            check("台账 2 条且全待审",
                  s.get("total") == 2 and (s.get("by_status") or {}).get("待审") == 2, s.get("by_status"))

            code, d = req("POST", "/vault/review",
                          {"dir": str(out2), "name": "顾行简", "status": "已通过"})
            check("无 GUI 403", code == 403, (code, str(d.get("error"))[:60]))

            code, d = req("POST", "/vault/review",
                          {"dir": str(out2), "name": "顾行简", "status": "已通过"}, gui=True)
            check("GUI 下 200", code == 200, (code, str(d.get("error"))[:60]))
            code, d = req("GET", "/vault/review?dir=" + urllib.parse.quote(str(out2)))
            s2 = d.get("summary") or {}
            check("状态真的落了（已通过 1）",
                  (s2.get("by_status") or {}).get("已通过") == 1, s2.get("by_status"))
        finally:
            shutil.rmtree(out2, ignore_errors=True)
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=10)
        except Exception:                                      # noqa: BLE001
            try:
                proc.kill()
            except Exception:                                  # noqa: BLE001
                pass
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.rmtree(vault, ignore_errors=True)
        shutil.rmtree(out, ignore_errors=True)

    print("\n" + "=" * 64)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for f in FAIL:
        print("   x " + f)
    print("=" * 64)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
