# -*- coding: utf-8 -*-
"""伏笔账本（卡 2）HTTP 层自检（零 LLM、零模型）。

验证新端点真的接进了分发器（不只是模块函数能用）：
  GET  /foreshadow/ledger
  POST /foreshadow/ledger/create
  POST /foreshadow/ledger/evidence
  POST /foreshadow/ledger/evidence/void
  POST /foreshadow/ledger/status
  POST /foreshadow/ledger/scope

用临时 root + 动态端口，不碰真实工作区；测试进程里用 NF_LICENSE_ACK=1 旁路
（真机仍由作者在界面签字）。

用法：python tests/http/test_foreshadow_ledger_api_http.py
"""
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
PY = sys.executable
TEST_TOKEN = "nf-test-gui-token-" + "0123456789abcdef" * 2
PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                          ("  -> " + str(detail)[:220]) if (detail and not cond) else ""))


def req(port, method, path, body=None, timeout=30):
    data = (json.dumps(body or {}, ensure_ascii=False).encode("utf-8")
            if method == "POST" else None)
    headers = {"Content-Type": "application/json", "X-Mofang-Source": "gui",
               "X-Mofang-Token": TEST_TOKEN}
    r = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path),
                               data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            payload = json.loads(e.read().decode("utf-8"))
        except Exception:                                       # noqa: BLE001
            payload = {}
        return e.code, payload


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def build_project():
    tmp = Path(tempfile.mkdtemp(prefix="nf_fsledger_http_"))
    shutil.copytree(ROOT / "scripts", tmp / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "config", tmp / "config",
                    ignore=shutil.ignore_patterns("history", "system.local.yaml"))
    shutil.copytree(ROOT / "prompts", tmp / "prompts",
                    ignore=shutil.ignore_patterns("history", "reference"))
    for d in ("data/chapters/raw", "data/state"):
        (tmp / d).mkdir(parents=True, exist_ok=True)
    (tmp / "data/chapters/raw/01.md").write_text(
        "开头😀。\n船头的灯五年只灭过两次。\n", encoding="utf-8")
    (tmp / "data/chapters/raw/02.md").write_text(
        "第2章开头。\n钥匙重见天日。\n", encoding="utf-8")
    return tmp


def start(root, port):
    env = dict(os.environ, NF_GUI_TOKEN=TEST_TOKEN, NF_LICENSE_ACK="1")
    proc = subprocess.Popen([str(PY), str(root / "scripts" / "nf_api.py"),
                             "--port", str(port), "--root", str(root)],
                            cwd=str(root), stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, env=env)
    for _ in range(60):
        try:
            code, _h = req(port, "GET", "/health", timeout=3)
            if code == 200:
                return proc, True
        except Exception:                                       # noqa: BLE001
            time.sleep(0.4)
    return proc, False


def stop(proc):
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


def main():
    print("=" * 66)
    print("伏笔账本 HTTP 自检（分发器 + 状态机 + 超期清单）")
    print("=" * 66)
    root = build_project()
    port = free_port()
    proc, ready = start(root, port)
    try:
        check("nf_api 起来了", ready)
        if not ready:
            return 1

        code, d = req(port, "GET", "/foreshadow/ledger")
        check("GET /foreshadow/ledger 200（空账本不是 404）",
              code == 200 and d.get("ok") and d.get("records") == []
              and d.get("overdue_ids") == [], (code, d))
        code, d = req(port, "GET", "/foreshadow/ledger?id=no-such")
        check("按不存在的 id 读 → 404", code == 404, (code, d))

        code, d = req(port, "POST", "/foreshadow/ledger/create",
                      {"title": "缺内容"})
        check("创建缺字段 → 400 + 可读错误", code == 400 and d.get("ok") is False
              and bool(d.get("error")), (code, d))
        code, d = req(port, "POST", "/foreshadow/ledger/create",
                      {"id": "api-main", "title": "船头的灯",
                       "content": "一盏灯五年只灭过两次。", "target_effect": "伏笔",
                       "planting_position": {"scope": "volume", "id": "1"},
                       "resolution_position": {"scope": "volume", "id": "2"}})
        check("POST create → 200 + planned 记录",
              code == 200 and d.get("ok") and (d.get("record") or {}).get("status") == "planned",
              (code, d))

        code, d = req(port, "POST", "/foreshadow/ledger/status",
                      {"id": "api-main", "status": "planted"})
        check("没有证据时 planned->planted → 400", code == 400, (code, d))
        code, d = req(port, "POST", "/foreshadow/ledger/evidence",
                      {"id": "api-main", "kind": "planted", "chapter": 1,
                       "quote": "船头的灯五年只灭过两次"})
        check("POST evidence（埋设）→ 200", code == 200 and d.get("ok"), (code, d))
        code, d = req(port, "POST", "/foreshadow/ledger/evidence",
                      {"id": "api-main", "kind": "planted", "chapter": 1,
                       "quote": "换一句"})
        check("已锚定证据再写 → 400", code == 400, (code, d))
        code, d = req(port, "POST", "/foreshadow/ledger/status",
                      {"id": "api-main", "status": "resolved"})
        check("planned->resolved 非法切换 → 400", code == 400, (code, d))
        code, d = req(port, "POST", "/foreshadow/ledger/status",
                      {"id": "api-main", "status": "planted"})
        check("planned->planted → 200", code == 200 and d.get("ok"), (code, d))

        code, d = req(port, "POST", "/foreshadow/ledger/scope",
                      {"scope": "volume", "id": "2"})
        check("标记卷 2 已写完 → 200", code == 200 and d.get("ok"), (code, d))
        code, d = req(port, "GET", "/foreshadow/ledger")
        check("GET 账本：已埋设 + 范围写完 + 无收回证据 → 超期",
              code == 200 and d.get("overdue_ids") == ["api-main"], (code, d))
        code, d = req(port, "GET", "/foreshadow/ledger?id=api-main")
        rec = d.get("record") or {}
        check("按 id 读取：有锚点 + overdue=True + 派生字段齐",
              code == 200 and rec.get("overdue") is True
              and set((rec.get("planted_evidence") or {}).keys()) >= {
                  "chapter_id", "version", "revision_id", "start", "quote", "content_hash"}
              and rec.get("planted_needs_review") is False, (code, rec))

        code, d = req(port, "POST", "/foreshadow/ledger/evidence",
                      {"id": "api-main", "kind": "resolved", "chapter": 2,
                       "quote": "钥匙重见天日"})
        check("POST evidence（收回）→ 200", code == 200 and d.get("ok"), (code, d))
        code, d = req(port, "POST", "/foreshadow/ledger/status",
                      {"id": "api-main", "status": "resolved"})
        check("planted->resolved → 200", code == 200 and d.get("ok"), (code, d))
        code, d = req(port, "GET", "/foreshadow/ledger")
        check("有收回证据后不再超期", code == 200 and d.get("overdue_ids") == [],
              (code, d))

        code, d = req(port, "POST", "/foreshadow/ledger/evidence/void",
                      {"id": "api-main", "kind": "resolved", "reason": " "})
        check("作废空原因 → 400", code == 400, (code, d))
        code, d = req(port, "POST", "/foreshadow/ledger/evidence/void",
                      {"id": "api-main", "kind": "resolved", "reason": "引文记错章"})
        check("POST evidence/void → 200", code == 200 and d.get("ok"), (code, d))
        code, d = req(port, "POST", "/foreshadow/ledger/status",
                      {"id": "api-main", "status": "planted"})
        check("作废后 resolved->planted → 200（状态不自动回滚）",
              code == 200, (code, d))
        code, d = req(port, "GET", "/foreshadow/ledger")
        check("作废收回证据后重新进超期清单", code == 200
              and d.get("overdue_ids") == ["api-main"], (code, d))
    finally:
        stop(proc)
        shutil.rmtree(root, ignore_errors=True)

    print("\n" + "=" * 60)
    print("  通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    for f in FAIL:
        print("    -", f)
    print("=" * 60)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
