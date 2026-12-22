# -*- coding: utf-8 -*-
"""章后记录 HTTP 自检（12-13 报告卡 3；零 LLM、零模型）。

验证新端点真的接进分发器，并且“作者确认”不是一句口号的空话：
  GET  /chapter_records
  GET  /chapter_records/entities
  POST /chapter_records/events|reports|state-changes|void

- 没有可信 GUI 双因子（来源头 + token）的写请求 → 403，记录文件继续不存在；
- 有 GUI 双因子后，裸名字实体 → 400，合法实体 → 200；
- 报告版本号 / 上一版编号由服务端生成，客户端自带 → 400；
- 状态变化 / 作废各有拒收与放行，读取端只读。

用法：python tests/http/test_chapter_records_api_http.py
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
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def build_project():
    tmp = Path(tempfile.mkdtemp(prefix="nf_chrec_http_"))
    shutil.copytree(ROOT / "scripts", tmp / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "config", tmp / "config",
                    ignore=shutil.ignore_patterns("history", "system.local.yaml"))
    shutil.copytree(ROOT / "prompts", tmp / "prompts",
                    ignore=shutil.ignore_patterns("history", "reference"))
    for d in ("data/setting", "data/chapters/raw", "data/state"):
        (tmp / d).mkdir(parents=True, exist_ok=True)
    (tmp / "data/setting/setting.json").write_text(json.dumps({
        "characters": [
            {"id": "c001", "name": "岑渡", "role": "引航员"},
            {"id": "c002", "name": "周砚清", "role": "巡夜人"},
        ],
        "world": {
            "locations": [{"id": "loc1", "name": "灰闸口"}],
            "items": [{"id": "i001", "name": "旧钥匙"}],
            "factions": [{"id": "f001", "name": "灯枢堂"}],
            "magic_system": [],
            "rules": [],
        },
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    (tmp / "data/chapters/raw/01.md").write_text(
        "第一章\n岑渡在灰闸口捡到旧钥匙。\n他把钥匙收进衣袋。\n", encoding="utf-8")
    (tmp / "data/chapters/raw/02.md").write_text(
        "第二章\n周砚清在灯枢堂门口等他。\n", encoding="utf-8")
    return tmp


def start(root, port):
    env = dict(os.environ, NF_GUI_TOKEN=TEST_TOKEN, NF_LICENSE_ACK="1")
    proc = subprocess.Popen([str(PY), str(root / "scripts" / "nf_api.py"),
                             "--port", str(port), "--root", str(root)],
                            cwd=str(root), stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, env=env)
    for _ in range(60):
        try:
            code, _h = req(port, "GET", "/health", gui=True, timeout=3)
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
    print("章后记录 HTTP 自检（分发器 + GUI 确认闸 + 版本链 / 作废）")
    print("=" * 66)
    root = build_project()
    port = free_port()
    proc, ready = start(root, port)
    records_file = root / "data/state/chapter_records.json"
    q1 = "岑渡在灰闸口捡到旧钥匙。"
    q2 = "他把钥匙收进衣袋。"
    try:
        check("nf_api 起来了", ready)
        if not ready:
            return 1

        code, d = req(port, "GET", "/chapter_records")
        check("GET /chapter_records 200（空章后记录不是 404）",
              code == 200 and d.get("ok") and d.get("chapters") == []
              and d.get("summary", {}).get("events") == 0, (code, d))
        code, d = req(port, "GET", "/chapter_records?chapter=1")
        check("GET ?chapter=1 空明细", code == 200 and d.get("events") == []
              and d.get("reports") == [] and d.get("state_changes") == [], (code, d))
        code, d = req(port, "GET", "/chapter_records?chapter=0")
        check("非法章号 → 400", code == 400, (code, d))
        code, d = req(port, "GET", "/chapter_records/entities")
        ids = {e.get("id") for e in (d.get("entities") or [])}
        check("GET /chapter_records/entities 200 + 带类型编号",
              code == 200 and d.get("ok") and {"character:c001", "character:c002",
                                               "location:loc1", "item:i001",
                                               "faction:f001"} <= ids,
              (code, sorted(ids)))

        code, d = req(port, "POST", "/chapter_records/events",
                      {"chapter": 1, "title": "x", "content": "y", "quote": q1,
                       "related_entities": ["character:c001"]}, gui=False)
        check("非 GUI 来源写事件 → 403", code == 403, (code, d))
        check("被拒后没有创建记录文件", not records_file.exists())
        code, d = req(port, "POST", "/chapter_records/events",
                      {"chapter": 1, "title": "捡到钥匙", "content": "岑渡捡到钥匙。",
                       "quote": q1, "related_entities": ["岑渡"]})
        check("GUI 来源但实体填名字 → 400", code == 400
              and "不是已有实体编号" in (d.get("error") or ""), (code, d))
        check("实体被拒后仍没有创建记录文件", not records_file.exists())
        code, d = req(port, "POST", "/chapter_records/events",
                      {"chapter": 1, "title": "捡到钥匙", "content": "岑渡捡到钥匙。",
                       "quote": q1, "related_entities": ["character:c001", "item:i001"]})
        ev_id = (d.get("record") or {}).get("id")
        check("GUI 来源合法事件 → 200 + ev-0001",
              code == 200 and d.get("ok") and ev_id == "ev-0001"
              and (d.get("record") or {}).get("needs_review") is False, (code, d))
        check("记录文件已创建", records_file.is_file())

        code, d = req(port, "POST", "/chapter_records/reports",
                      {"chapter": 1, "summary": "第一版", "issues": ["问题一"],
                       "quote": q1, "related_entities": ["character:c001"]})
        rp1 = d.get("record") or {}
        check("GUI 第一份报告 → 200 + v1/无上一版",
              code == 200 and rp1.get("report_version") == 1
              and rp1.get("previous_report_id") is None, (code, d))
        code, d = req(port, "POST", "/chapter_records/reports",
                      {"chapter": 1, "summary": "第二版", "issues": [],
                       "quote": q2, "related_entities": ["item:i001"]})
        rp2 = d.get("record") or {}
        check("GUI 第二份报告 → v2 + 指向上一次",
              code == 200 and rp2.get("report_version") == 2
              and rp2.get("previous_report_id") == rp1.get("id"), (code, d))
        code, d = req(port, "POST", "/chapter_records/reports",
                      {"chapter": 1, "summary": "手填版本", "issues": [],
                       "quote": q1, "report_version": 2,
                       "previous_report_id": rp1.get("id")})
        check("客户端自带报告版本/上一版编号 → 400", code == 400
              and "服务端" in (d.get("error") or ""), (code, d))
        code, d = req(port, "POST", "/chapter_records/reports",
                      {"chapter": 1, "summary": "太多", "issues": ["x"] * 51,
                       "quote": q1})
        check("报告中遗留问题 51 条 → 400", code == 400, (code, d))

        code, d = req(port, "POST", "/chapter_records/state-changes",
                      {"chapter": 1, "kind": "mental", "subject_id": "location:loc1",
                       "from": "平静", "to": "警觉", "quote": q1})
        check("状态变化主体类别不对 → 400", code == 400, (code, d))
        code, d = req(port, "POST", "/chapter_records/state-changes",
                      {"chapter": 1, "kind": "ownership", "subject_id": "item:i001",
                       "from": "character:c001", "to": "character:c002", "quote": q2})
        sc = d.get("record") or {}
        check("物品归属 → 200 + sc-0001",
              code == 200 and sc.get("id") == "sc-0001"
              and sc.get("from") == "character:c001"
              and sc.get("to") == "character:c002", (code, d))
        code, d = req(port, "POST", "/chapter_records/state-changes",
                      {"chapter": 2, "kind": "relationship", "subject_id": "character:c001",
                       "object_id": "character:c002", "from": "信任", "to": "戒备",
                       "quote": "周砚清在灯枢堂门口等他。"})
        check("人物关系 → 200 + sc-0002", code == 200
              and (d.get("record") or {}).get("id") == "sc-0002", (code, d))

        code, d = req(port, "POST", "/chapter_records/void",
                      {"id": ev_id, "reason": "无 token"}, gui=False)
        check("非 GUI 来源作废 → 403", code == 403, (code, d))
        code, d = req(port, "POST", "/chapter_records/void",
                      {"id": ev_id, "reason": " "})
        check("作废空原因 → 400", code == 400, (code, d))
        code, d = req(port, "POST", "/chapter_records/void",
                      {"id": ev_id, "reason": "原句抄错了"})
        check("GUI 作废 → 200 + is_voided=True",
              code == 200 and (d.get("record") or {}).get("is_voided") is True, (code, d))

        code, d = req(port, "GET", "/chapter_records?chapter=1")
        check("读回章后记录：事件/报告/状态变化都在且只读",
              code == 200
              and len(d.get("events") or []) == 1
              and [r.get("report_version") for r in d.get("reports") or []] == [1, 2]
              and [(r.get("kind"), r.get("id")) for r in d.get("state_changes") or []]
              == [("ownership", "sc-0001")], (code, d))
        check("作废事件仍保留原句但不计待复核",
              (d.get("events") or [{}])[0].get("is_voided") is True
              and (d.get("events") or [{}])[0].get("needs_review") is False,
              (d.get("events") or [{}])[0])
        code, d = req(port, "GET", "/chapter_records")
        check("GET 汇总：两章、事件 1 / 报告 2 / 状态变化 2 / 作废 1",
              code == 200 and d.get("summary", {}).get("events") == 1
              and d.get("summary", {}).get("reports") == 2
              and d.get("summary", {}).get("state_changes") == 2
              and d.get("summary", {}).get("voided") == 1, (code, d))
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
