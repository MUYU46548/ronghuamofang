# -*- coding: utf-8 -*-
"""世界规则卡 HTTP 自检（12-13 报告卡 7；零 LLM、零模型）。

- GET /world_rule_cards 空卡表 200；
- 非 GUI 来源的 draft/confirm/discard → 403，不写卡；
- GUI 来源 draft → 200 生成待确认草稿；confirm → confirmed；discard → discarded；
- GET ?status= 过滤；非法 status → 400；重复确认已确认卡幂等。

用法：python tests/http/test_world_rule_cards_api_http.py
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


def req(port, method, path, body=None, gui=True, timeout=30):
    data = (json.dumps(body or {}, ensure_ascii=False).encode("utf-8")
            if method == "POST" else None)
    headers = {"Content-Type": "application/json"}
    if gui:
        headers.update({"X-Mofang-Source": "gui", "X-Mofang-Token": TEST_TOKEN})
    else:
        headers["X-Mofang-Source"] = "agent"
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
    tmp = Path(tempfile.mkdtemp(prefix="nf_rulecards_http_"))
    shutil.copytree(ROOT / "scripts", tmp / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "config", tmp / "config",
                    ignore=shutil.ignore_patterns("history", "system.local.yaml"))
    shutil.copytree(ROOT / "prompts", tmp / "prompts",
                    ignore=shutil.ignore_patterns("history", "reference"))
    for d in ("data/setting", "data/state"):
        (tmp / d).mkdir(parents=True, exist_ok=True)
    (tmp / "config/world_rules.yaml").write_text(
        "rules:\n"
        "  - name: 配给制\n"
        "    statement: 货币已废除。\n"
        "    forbidden: [外包]\n"
        "    severity: error\n"
        "    exceptions: [\"战时紧急：可临时以物易物\"]\n"
        "  - name: 机器人执行\n"
        "    statement: 执行层以机器人为准。\n"
        "    severity: warn\n",
        encoding="utf-8")
    (tmp / "data/setting/setting.json").write_text(json.dumps({
        "characters": [], "world": {"locations": [], "factions": [], "items": [],
                                    "magic_system": [], "rules": []},
    }, ensure_ascii=False), encoding="utf-8")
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
    print("世界规则卡 HTTP 自检（分发器 + 非 GUI 403 + 草稿/确认/放弃）")
    print("=" * 66)
    root = build_project()
    port = free_port()
    proc, ready = start(root, port)
    cards_file = root / "data/state/world_rule_cards.json"
    try:
        check("nf_api 起来了", ready)
        if not ready:
            return 1
        code, d = req(port, "GET", "/world_rule_cards")
        check("GET /world_rule_cards 空卡表 200",
              code == 200 and d.get("ok") and d.get("cards") == []
              and d.get("summary", {}).get("pending_confirmation") == 0, (code, d))
        code, d = req(port, "GET", "/world_rule_cards?status=bogus")
        check("非法 status → 400", code == 400, (code, d))

        code, d = req(port, "POST", "/world_rule_cards/draft", {}, gui=False)
        check("非 GUI 来源 draft → 403", code == 403, (code, d))
        check("被拒后没有写规则卡文件", not cards_file.exists())
        code, d = req(port, "POST", "/world_rule_cards/draft", {})
        cards = d.get("cards") or []
        check("GUI draft → 200 + 2 条待确认草稿",
              code == 200 and d.get("ok") and d.get("created") == 2
              and all(c.get("status") == "pending_confirmation" for c in cards)
              and d.get("message", "").endswith("确认前不进写作上下文）"), (code, d))
        ws = next((c for c in cards if c.get("name") == "配给制"), {})
        check("草稿字段：scope / enforcement / exceptions(条件+效果)",
              ws.get("scope_type") == "global" and ws.get("enforcement")
              and ws.get("exceptions") == [{"condition": "战时紧急", "effect": "可临时以物易物"}],
              ws)
        check("规则卡文件已创建", cards_file.is_file())

        code, d = req(port, "GET", "/world_rule_cards?status=pending_confirmation")
        check("GET ?status=pending_confirmation 返回 2 条",
              code == 200 and len(d.get("cards") or []) == 2, (code, d.get("summary")))

        code, d = req(port, "POST", "/world_rule_cards/confirm", {"id": cards[0]["id"]},
                      gui=False)
        check("非 GUI 来源 confirm → 403", code == 403, (code, d))
        code, d = req(port, "POST", "/world_rule_cards/confirm", {"id": cards[0]["id"]})
        check("GUI confirm → 200 + status=confirmed",
              code == 200 and (d.get("card") or {}).get("status") == "confirmed"
              and "进入写作上下文" in (d.get("message") or ""), (code, d))
        code, d = req(port, "POST", "/world_rule_cards/confirm", {"id": "wr-9999"})
        check("不存在的规则卡 confirm → 400", code == 400, (code, d))
        code, d = req(port, "POST", "/world_rule_cards/discard", {"id": cards[1]["id"]},
                      gui=False)
        check("非 GUI 来源 discard → 403", code == 403, (code, d))
        code, d = req(port, "POST", "/world_rule_cards/discard", {"id": cards[1]["id"]})
        check("GUI discard → 200 + status=discarded",
              code == 200 and (d.get("card") or {}).get("status") == "discarded", (code, d))
        code, d = req(port, "GET", "/world_rule_cards")
        check("GET 汇总：confirmed 1 / discarded 1 / pending 0",
              code == 200 and d.get("summary") == {
                  "pending_confirmation": 0, "confirmed": 1, "discarded": 1},
              d.get("summary"))
        code, d = req(port, "GET", "/world_rule_cards?status=confirmed")
        check("status=confirmed 只返回 1 条", code == 200
              and [c.get("id") for c in d.get("cards") or []] == [cards[0]["id"]], d.get("cards"))
        code, d = req(port, "POST", "/world_rule_cards/draft", {})
        check("重复 draft 幂等（created=0, skipped=2）",
              code == 200 and d.get("created") == 0 and len(d.get("skipped") or []) == 2,
              d.get("summary"))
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
