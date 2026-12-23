# -*- coding: utf-8 -*-
"""批评账 HTTP 端到端自检（2026-12-22，问卷 S1=B）。

真起 nf_api（临时工作区、临时端口）：读侧 / 写侧 / GUI 双因子 / Agent 禁名单 /
服务端 by 归属 / 当前条冲突 409 / supersede 双向 —— 只测函数测不出这些。
用法：python tests/http/test_critique_api_http.py
"""
import io
import json
import os
import re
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
PORT = 8964
BASE = "http://127.0.0.1:%d" % PORT
GUI_TOKEN = "critique-selftest-token"
BOOK = "批评测试书"

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:240]) if detail else ""))


def req(method, path, body=None, timeout=20, gui=False):
    data = (json.dumps(body or {}, ensure_ascii=False).encode("utf-8")
            if method == "POST" else None)
    headers = {"Content-Type": "application/json", "X-Mofang-Source": "test"}
    if gui:
        headers["X-Mofang-Source"] = "gui"
        headers["X-Mofang-Token"] = GUI_TOKEN
    r = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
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


def raw_events(tmp):
    p = tmp / "data" / "critique" / "nodes.jsonl"
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out


def main():
    print("=" * 66)
    print("  批评账 HTTP 端到端（GUI 双因子 / Agent 禁名单）")
    print("=" * 66)
    tmp = Path(tempfile.mkdtemp(prefix="nf_critique_api_"))
    for sub in ("scripts", "config", "prompts", "templates"):
        src = ROOT / sub
        if src.is_dir():
            shutil.copytree(src, tmp / sub,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (tmp / "data" / "setting").mkdir(parents=True)
    (tmp / "materials" / "raw").mkdir(parents=True)
    pj = tmp / "config" / "project.yaml"
    txt = pj.read_text(encoding="utf-8")
    txt = re.sub(r"(?m)^(\s*name:\s*).*$", r'\1"%s"' % BOOK, txt, count=1)
    pj.write_text(txt, encoding="utf-8")

    env = dict(os.environ)
    env["NF_LICENSE_ACK"] = "1"
    env["NF_GUI_TOKEN"] = GUI_TOKEN
    proc = subprocess.Popen(
        [PY, str(tmp / "scripts" / "nf_api.py"), "--port", str(PORT), "--root", str(tmp)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, cwd=str(tmp))
    try:
        if not wait_up():
            check("服务起来（127.0.0.1:%d）" % PORT, False, "探活超时")
            return
        check("服务起来（127.0.0.1:%d）" % PORT, True)

        code, d = req("GET", "/critique/map")
        check("GET /critique/map 外部可读", code == 200 and d.get("ok") is True, code)
        check("map 当前书来自 project.yaml", d.get("book") == BOOK, d.get("book"))

        code, d = req("POST", "/critique/issue", {"text": "外部不该能记"})
        check("外部 Agent 记问题 → 403（禁名单/双因子）", code == 403, (code, d.get("error")))

        # 只带头、不带主进程 token 的伪造 GUI → 403
        r = urllib.request.Request(
            BASE + "/critique/issue",
            data=json.dumps({"text": "伪造 GUI"}).encode("utf-8"), method="POST",
            headers={"Content-Type": "application/json", "X-Mofang-Source": "gui"})
        try:
            urllib.request.urlopen(r, timeout=10)
            forged = 200
        except urllib.error.HTTPError as e:
            forged = e.code
        check("只有来源头、没有 token → 403", forged == 403, forged)

        code, d = req("POST", "/critique/issue",
                      {"text": "结局到底该怎么收", "depth": "structure",
                       "scope": "book"}, gui=True)
        check("GUI 记问题 → 200", code == 200 and d.get("id"), (code, d))
        iid = d.get("id") or ""

        ev = raw_events(tmp)
        issue_ev = next((e for e in ev if e.get("id") == iid), {})
        check("记问题由作者签、锚定当前书",
              issue_ev.get("by") == "author"
              and (issue_ev.get("anchor") or {}).get("book") == BOOK,
              (issue_ev.get("by"), issue_ev.get("anchor")))

        code, d = req("POST", "/critique/position",
                      {"issue": iid, "text": "A 方案：结尾只留物象"})
        check("Agent 可提 position → 200", code == 200 and d.get("id"), (code, d))
        pid1 = d.get("id") or ""
        ev = raw_events(tmp)
        pe = next((e for e in ev if e.get("id") == pid1), {})
        check("position 的 by 由服务端定为 ai（不看请求体）", pe.get("by") == "ai", pe.get("by"))
        check("position 继承 issue 的当前书", (pe.get("anchor") or {}).get("book") == BOOK,
              pe.get("anchor"))

        code, d = req("POST", "/critique/position",
                      {"issue": iid, "text": "B 方案：结尾留一个声音", "by": "author"})
        check("请求体里的 by=author 被忽略", code == 200, code)
        pid2 = d.get("id") or ""
        pe2 = next((e for e in raw_events(tmp) if e.get("id") == pid2), {})
        check("第二个 position 仍是 ai", pe2.get("by") == "ai", pe2.get("by"))

        code, d = req("POST", "/critique/argument",
                      {"position": pid1, "text": "点题是在替读者算账", "stance": "con"})
        check("Agent 可写 argument → 200", code == 200, (code, d))
        arg_id = d.get("id") or ""
        ae = next((e for e in raw_events(tmp) if e.get("id") == arg_id), {})
        check("argument 的 by 也是 ai", ae.get("by") == "ai", ae.get("by"))

        code, d = req("POST", "/critique/decide",
                      {"position": pid1, "status": "accepted"})
        check("Agent 定现行 → 403", code == 403, (code, d.get("error")))

        code, d = req("POST", "/critique/decide",
                      {"position": pid1, "status": "accepted"}, gui=True)
        check("GUI 定现行 → 200", code == 200, (code, d))
        code, d = req("GET", "/critique/map")
        m = next((x for x in (d.get("issues") or []) if x.get("id") == iid), {})
        p1 = next((x for x in (m.get("positions") or []) if x.get("id") == pid1), {})
        check("map 回显 accepted", p1.get("status") == "accepted", p1.get("status"))
        check("定现行后 doctor 仍 ok", (d.get("health") or {}).get("ok") is True,
              (d.get("health") or {}).get("problems"))

        code, d = req("POST", "/critique/decide",
                      {"position": pid2, "status": "accepted"}, gui=True)
        check("同一问题第二条现行 → 409 并指出冲突", code == 409
              and (d.get("conflict") == pid1), (code, d.get("conflict")))
        check("409 不写盘（pid2 仍 open）",
              any(e.get("type") == "position" and e.get("id") == pid2
                  and e.get("status") == "open" for e in raw_events(tmp)))

        code, d = req("POST", "/critique/supersede",
                      {"old": pid1, "new": pid2}, gui=True)
        check("GUI supersede → 200", code == 200, (code, d))
        code, d = req("GET", "/critique/map")
        mp = next((x for x in (d.get("issues") or []) if x.get("id") == iid), {})
        s1 = next((x for x in (mp.get("positions") or []) if x.get("id") == pid1), {})
        s2 = next((x for x in (mp.get("positions") or []) if x.get("id") == pid2), {})
        check("supersede 后旧=superseded、新=open",
              s1.get("status") == "superseded" and s2.get("status") == "open",
              (s1.get("status"), s2.get("status")))
        check("supersede 后 doctor 仍 ok（双向链接）",
              (d.get("health") or {}).get("ok") is True,
              (d.get("health") or {}).get("problems"))

        code, d = req("GET", "/critique/prompt?budget=1200")
        check("GET /critique/prompt 回纯文本块",
              code == 200 and isinstance(d.get("text"), str) and "批评账" in (d.get("text") or ""),
              (code, (d.get("text") or "")[:80]))
        check("prompt 预览包含被否的写法",
              "A 方案：结尾只留物象" in (d.get("text") or ""),
              (d.get("text") or "")[:160])

        # ---- 路线 C：原句锚点复验 + 换原句（只读复查、GUI-only 写） ----
        ch_dir = tmp / "data" / "chapters" / "raw"
        ch_dir.mkdir(parents=True, exist_ok=True)
        (ch_dir / "01.md").write_text("改稿后还留在正文里的一句话。\n", encoding="utf-8")
        code, d = req("POST", "/critique/position",
                      {"issue": iid, "text": "C 方案：锚点会漂",
                       "quote": "旧稿里被删掉的一句", "chapter": 1})
        check("提带原句锚点的写法 → 200", code == 200 and d.get("id"), (code, d))
        pid3 = d.get("id") or ""
        code, d = req("GET", "/critique/anchors")
        rows = d.get("rows") or []
        miss = [r for r in rows if r.get("state") == "missing"]
        check("GET /critique/anchors 只读复查并报原句找不到",
              code == 200 and d.get("ok") is True
              and any(r.get("position") == pid3 for r in miss),
              (code, d.get("checked"), [r.get("position") for r in miss]))
        code, d = req("POST", "/critique/requote",
                      {"position": pid3, "quote": "改稿后还留在正文里的一句话。"})
        check("外部 Agent 换原句 → 403", code == 403, (code, d.get("error")))
        code, d = req("POST", "/critique/requote",
                      {"position": pid3, "quote": "改稿后还留在正文里的一句话。", "chapter": 1},
                      gui=True)
        check("GUI 换原句 → 200", code == 200, (code, d))
        code, d = req("GET", "/critique/anchors")
        rows2 = d.get("rows") or []
        r3 = next((r for r in rows2 if r.get("position") == pid3), {})
        check("换原句后复查命中 ok",
              code == 200 and r3.get("state") == "ok", (code, r3.get("state")))

        before_map_n = len(raw_events(tmp))
        code, d = req("GET", "/critique/map_html")
        check("GET /critique/map_html 只读地图快照",
              code == 200 and d.get("ok") is True
              and isinstance(d.get("html"), str)
              and "<html" in (d.get("html") or "")
              and "结局到底该怎么收" in (d.get("html") or ""),
              (code, (d.get("html") or "")[:120]))
        check("地图快照不改账（事件数不变）",
              len(raw_events(tmp)) == before_map_n,
              (before_map_n, len(raw_events(tmp))))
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

    print("\n" + "=" * 66)
    print("  通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    for f in FAIL:
        print("   x " + f)
    print("=" * 66)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
