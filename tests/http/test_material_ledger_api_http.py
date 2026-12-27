# -*- coding: utf-8 -*-
"""素材台账 HTTP 端到端（P0，2026-12-27）。

**不碰真实工作区**：临时根起一份 nf_api，素材全在临时目录造。
覆盖：
  - GET /materials/list 带 sha256 / state / receipt；
  - GET /materials/receipt 没记录时 available:false，有记录时摘要与详情一致；
  - POST /materials/decision 无 GUI 双因子 → 403；带对 → 200；否决无理由 → 400；
  - 拒绝后改名仍是否决，改内容变成未判（hash 身份）；
  - 重新提交同状态同理由 → changed=0。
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
import urllib.parse
import urllib.request
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
PY = sys.executable
PORT = 8959
BASE = "http://127.0.0.1:%d" % PORT
GUI_TOKEN = "material-ledger-selftest-token"

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:240]) if detail else ""))


def req(method, path, body=None, gui=False, token=True, timeout=20):
    data = (json.dumps(body or {}, ensure_ascii=False).encode("utf-8")
            if method == "POST" else None)
    headers = {"Content-Type": "application/json", "X-Mofang-Source": "test"}
    if gui:
        headers["X-Mofang-Source"] = "gui"
        if token:
            headers["X-Mofang-Token"] = GUI_TOKEN
    r = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            payload = json.loads(e.read().decode("utf-8"))
        except Exception:                                     # noqa: BLE001
            payload = {}
        return e.code, payload


def wait_job(job_id, timeout=20):
    """等一个 API 后台 job 跑完（测试用；不依赖前端）。"""
    end = time.time() + timeout
    last = {}
    while time.time() < end:
        code, d = req("GET", "/jobs/" + job_id)
        if code == 200:
            last = d
            if d.get("state") in ("ok", "failed"):
                return d
        time.sleep(0.2)
    return last


def build_project():
    tmp = Path(tempfile.mkdtemp(prefix="material_ledger_api_"))
    shutil.copytree(ROOT / "scripts", tmp / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "config", tmp / "config",
                    ignore=shutil.ignore_patterns("history"))
    shutil.copytree(ROOT / "prompts", tmp / "prompts",
                    ignore=shutil.ignore_patterns("history", "reference"))
    raw = tmp / "materials" / "raw"
    raw.mkdir(parents=True)
    (tmp / "data" / "setting").mkdir(parents=True)
    (tmp / "data" / "state").mkdir(parents=True)
    (raw / "甲.md").write_text("# 角色：甲\n\n正文甲。\n", encoding="utf-8")
    (raw / "乙.txt").write_text("正文乙。\n", encoding="utf-8")
    return tmp


def main():
    tmp = build_project()
    env = dict(os.environ)
    env["NF_GUI_TOKEN"] = GUI_TOKEN
    env["NF_LICENSE_ACK"] = "1"
    proc = subprocess.Popen([str(PY), str(tmp / "scripts" / "nf_api.py"),
                             "--port", str(PORT), "--allow-fake"],
                            cwd=str(tmp), env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(80):
            try:
                if req("GET", "/health")[0] == 200:
                    break
            except Exception:                                 # noqa: BLE001
                time.sleep(0.25)
        else:
            check("nf_api 起服务", False, "健康检查超时")
            return

        print("\n=== 1. GET /materials/list：未判 / sha / 无回执 ===")
        code, d = req("GET", "/materials/list")
        check("list 200", code == 200, code)
        items = {x["name"]: x for x in d.get("items") or []}
        check("两份素材都在（含子目录能力的数据形状）",
              {"甲.md", "乙.txt"} <= set(items), list(items))
        a = items["甲.md"]
        check("每行带 sha256（64 位）", len(a.get("sha256") or "") == 64, a.get("sha256"))
        check("默认 state=undecided", a.get("state") == "undecided", a.get("state"))
        check("no receipt → receipt.available=false",
              (d.get("receipt") or {}).get("available") is False, d.get("receipt"))
        check("初始无回执行", a.get("receipt") is None, a.get("receipt"))

        print("\n=== 2. GET /materials/receipt：没记录不冒充正常 ===")
        code, d2 = req("GET", "/materials/receipt")
        check("receipt 200 且 available=false",
              code == 200 and d2.get("available") is False, d2)

        print("\n=== 2b. /materials/screen：AI 只产候选，不自动判否 ===")
        code, ds0 = req("GET", "/materials/screen")
        check("未初筛 → available=false", code == 200
              and ds0.get("available") is False, ds0)
        code, dstart = req("POST", "/materials/screen", {})
        check("POST 初筛 → 202 + job_id",
              code == 202 and bool(dstart.get("job_id")), (code, dstart))
        jd = wait_job(dstart.get("job_id") or "")
        check("假客户端下初筛 job 跑完", jd.get("state") == "ok",
              (jd.get("state"), jd.get("result")))
        code, ds = req("GET", "/materials/screen")
        check("GET 初筛报告：有冲突/噪音候选", code == 200
              and ds.get("available") is True
              and ds.get("counts", {}).get("conflicts") == 1
              and ds.get("counts", {}).get("noise") == 1,
              (code, ds.get("counts")))
        man = json.loads((tmp / "data" / "setting" / "manual_conflicts.json")
                         .read_text(encoding="utf-8"))
        check("冲突候选进入待裁队列（AI 来源）",
              len(man.get("conflicts") or []) == 1
              and man["conflicts"][0].get("origin") == "ai-screen",
              man.get("conflicts"))
        check("初筛没有替作者写决策账本",
              not (tmp / "data" / "setting" / "decision_ledger.json").exists())
        check("初筛没有替作者判否素材（台账仍不存在）",
              not (tmp / "data" / "setting" / "materials_ledger.json").exists())

        print("\n=== 2c. 初筛报告损坏：明确说读不出，不冒充没扫过 ===")
        (tmp / "data" / "setting" / "material_screen.json").write_text(
            "{ 坏掉的报告", encoding="utf-8")
        code, d_bad = req("GET", "/materials/screen")
        check("损坏报告 → available=false + error",
              code == 200 and d_bad.get("available") is False
              and "解析失败" in (d_bad.get("error") or ""),
              (code, d_bad.get("error")))

        print("\n=== 3. POST /materials/decision：GUI 双因子 ===")
        sha_a = a["sha256"]
        body = {"hashes": [sha_a], "action": "reject", "reason": "不用它",
                "names": {sha_a: "甲.md"}}
        code, d3 = req("POST", "/materials/decision", body)
        check("无 GUI 来源 → 403", code == 403, (code, d3))
        code, d4 = req("POST", "/materials/decision", body, gui=True, token=False)
        check("有来源头但没 token → 403", code == 403, (code, d4))
        code, d5 = req("POST", "/materials/decision", body, gui=True)
        check("GUI 双因子 → 200", code == 200 and d5.get("changed") == 1, (code, d5))
        check("返回值带回 changed=1", d5.get("changed") == 1, d5)
        led = tmp / "data" / "setting" / "materials_ledger.json"
        check("台账真的落盘", led.exists()
              and json.loads(led.read_text(encoding="utf-8"))
              ["entries"][sha_a]["state"] == "rejected", led.exists())

        code, d6 = req("POST", "/materials/decision",
                       {"hashes": [sha_a], "action": "reject", "reason": ""}, gui=True)
        check("GUI 否决无理由 → 400", code == 400, (code, d6))
        check("400 文案点出理由", "理由" in (d6.get("error") or ""), d6.get("error"))
        code, d7 = req("POST", "/materials/decision",
                       {"hashes": [sha_a], "action": "reject", "reason": "不用它"},
                       gui=True)
        check("同状态同理由重复提交 = 幂等 changed=0",
              code == 200 and d7.get("changed") == 0
              and len(d7.get("skipped") or []) == 1, d7)

        print("\n=== 3b. /materials/scan：判否的不算“会读” ===")
        code, dscan = req("GET", "/materials/scan")
        check("scan 200", code == 200, code)
        read = dscan.get("read") or []
        skipped = {x.get("name"): x.get("reason") for x in (dscan.get("skipped") or [])}
        check("甲被判否后从“会读”里消失", "甲.md" not in read, read)
        check("乙仍在会读里", "乙.txt" in read, read)
        check("跳过清单写明判否原因",
              "甲.md" in skipped and "判否" in str(skipped.get("甲.md") or ""),
              skipped)

        print("\n=== 4. 状态跟内容走：改名保留 / 改内容失效 ===")
        code, d8 = req("GET", "/materials/list")
        items = {x["name"]: x for x in d8.get("items") or []}
        check("list 回读：甲 = rejected", items["甲.md"]["state"] == "rejected",
              items["甲.md"].get("state"))
        (tmp / "materials" / "raw" / "分类").mkdir()
        (tmp / "materials" / "raw" / "分类" / "甲.md").write_text(
            "# 角色：甲\n\n正文甲。\n", encoding="utf-8")
        (tmp / "materials" / "raw" / "甲.md").unlink()
        code, d9 = req("GET", "/materials/list")
        sub = next((x for x in d9.get("items") or [] if x["name"] == "分类/甲.md"), None)
        check("子目录里同名文件可列出", bool(sub), [x["name"] for x in d9.get("items") or []])
        check("改名后仍按 sha 命中原否决",
              bool(sub) and sub.get("state") == "rejected", sub and sub.get("state"))
        code, dsub = req("GET", "/materials/read/"
                         + urllib.parse.quote("分类/甲.md", safe=""))
        check("子目录素材可按 URL 编码路径读",
              code == 200 and "正文甲" in (dsub.get("content") or ""),
              (code, (dsub.get("content") or "")[:40]))
        (tmp / "materials" / "raw" / "分类" / "甲.md").write_text(
            "# 角色：甲\n\n改过的正文。\n", encoding="utf-8")
        code, d10 = req("GET", "/materials/list")
        sub2 = next((x for x in d10.get("items") or [] if x["name"] == "分类/甲.md"), None)
        check("改内容 → 新 sha 回到未判",
              bool(sub2) and sub2.get("state") == "undecided"
              and sub2.get("sha256") != sha_a, sub2 and (sub2.get("state"), sub2.get("sha256")))

        print("\n=== 5. 回执摘要/详情 ===")
        sha_new = sub2["sha256"]
        receipt = {
            "version": 1, "ok": True, "reused": False,
            "generated_at": "2026-12-27T00:00:00", "run_id": "r-http",
            "counts": {"total": 2, "pending": 1, "rejected": 1},
            "items": [
                {"name": "分类/甲.md", "sha256": sha_new, "status": "pending",
                 "in_model": True, "reason": ""},
                {"name": "乙.txt", "sha256": items["乙.txt"]["sha256"],
                 "status": "rejected", "in_model": False, "reason": "作者已否决：x"},
            ],
            "output": {"available": True, "coverage": {sha_new: {"count": 0, "samples": []}},
                       "zero_output": [sha_new], "zero_output_names": ["分类/甲.md"],
                       "rejected_still_referenced": [], "rejected_still_referenced_names": [],
                       "untraced_entries": 0},
        }
        (tmp / "data" / "setting" / "stage1_receipt.json").write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
        code, d11 = req("GET", "/materials/receipt")
        check("receipt available=true + summary.zero_output=1",
              code == 200 and d11.get("available") is True
              and (d11.get("summary") or {}).get("zero_output") == 1, d11.get("summary"))
        code, d12 = req("GET", "/materials/list")
        check("list 摘要带 skipped 计数",
              (d12.get("receipt") or {}).get("available") is True
              and (d12.get("receipt") or {}).get("zero_output") == 1
              and len((d12.get("receipt") or {}).get("skipped") or []) == 1,
              d12.get("receipt"))
        row = next((x for x in d12.get("items") or [] if x["name"] == "分类/甲.md"), None)
        check("行上 receipt.zero_output=true（回执挂在文件上）",
              bool(row) and (row.get("receipt") or {}).get("zero_output") is True,
              row and row.get("receipt"))
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=6)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n%d 通过 / %d 失败" % (len(PASS), len(FAIL)))
    if FAIL:
        print("FAIL:", FAIL)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
