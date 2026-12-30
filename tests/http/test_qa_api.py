# -*- coding: utf-8 -*-
"""写作讨论问答 HTTP 端到端自检（2026-12-30 · 问卷 1230）。

真起 nf_api（临时项目根 + FakeClient）；不碰真实仓库。

判据（每条能红）：
1. 只读端点 Agent 可调：`GET /qa/list`、`GET /qa/read`；
2. `POST /qa/generate`（NF_API_ALLOW_FAKE=1 走假客户端）：出 9 题（不再 ≤6）落
   `data/qa/decks/`、总则出题落 `data/preferences/decks/`、带 src/opinion 等字段；
3. `POST /qa/repose`：重摆一版 → variant=2，旧版进 variants（真写盘）；
4. `POST /qa/answer`：外部来源 403（FORBIDDEN_IN_AGENT_MODE）；GUI 双因子 200；
   六态都能记（reject 空理由也收、askback 空理由 400）；
5. `POST /qa/merge`：外部 403；GUI 200：只把 pick/amend 并进 `data/discuss/book/`
   的已定稿书级讨论；`target=spec` 再并进 `data/spec/spec.json`；总则卷 400；
6. 输入/缺口错误：缺 deck 404、scope 非法 400、count 越界 400。

用法：python tests/http/test_qa_api.py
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
PORT = 8977
BASE = "http://127.0.0.1:%d" % PORT
GUI_TOKEN = "qa-selftest-token"

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:220]) if detail else ""))


def req(method, path, body=None, timeout=30, gui=False):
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


def main():
    print("=" * 68)
    print("  写作讨论问答 HTTP 端到端（2026-12-30）")
    print("=" * 68)

    tmp = Path(tempfile.mkdtemp(prefix="nf_qa_api_"))
    for sub in ("scripts", "config", "prompts"):
        src = ROOT / sub
        if src.is_dir():
            shutil.copytree(src, tmp / sub,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    # 让外部来源确实被 Agent 模式守卫拦住（与仓库当前配置一致，但显式钉住）
    sys_p = tmp / "config" / "system.yaml"
    txt = sys_p.read_text(encoding="utf-8")
    txt2 = re.sub(r"(?m)^(\s*agent_mode:\s*)false", r"\1true", txt)
    if txt2 == txt and "agent_mode: true" not in txt:
        txt2 = txt + "\ngates:\n  agent_mode: true\n"
    sys_p.write_text(txt2, encoding="utf-8")
    (tmp / "data").mkdir(parents=True, exist_ok=True)

    env = dict(os.environ)
    env["NF_LICENSE_ACK"] = "1"
    env["NF_GUI_TOKEN"] = GUI_TOKEN
    env["NF_API_ALLOW_FAKE"] = "1"          # 出题/重摆走 FakeClient（零 token）
    proc = subprocess.Popen(
        [PY, str(tmp / "scripts" / "nf_api.py"), "--port", str(PORT), "--root", str(tmp)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, cwd=str(tmp))
    try:
        if not wait_up():
            print("\n[!] 服务没起来，跳过 HTTP 断言")
            check("服务起来（127.0.0.1:%d）" % PORT, False, "探活超时")
            return
        check("服务起来（127.0.0.1:%d）" % PORT, True)

        # ---------------- 只读 ----------------
        print("\n[G1] GET /qa/list（空）")
        st, d = req("GET", "/qa/list")
        check("G1 200 且 decks=[]", st == 200 and d.get("ok") and d.get("decks") == [], (st, d))
        st, d = req("GET", "/qa/list?scope=weird")
        check("G1 scope 非法 → 400", st == 400, (st, d))
        st, d = req("GET", "/qa/read?deck=qa-nope-0000")
        check("G1 不存在的卷 → 404", st == 404, (st, d))
        st, d = req("GET", "/qa/read")
        check("G1 缺 deck → 400", st == 400, (st, d))

        # ---------------- AI 出题（假客户端） ----------------
        print("\n[P1] POST /qa/generate（AI 出题；FakeClient；count=9 证不再 ≤6）")
        st, d = req("POST", "/qa/generate", {"scope": "book", "mode": "batch",
                                             "count": 9, "topic": "角色"})
        check("P1 200", st == 200 and d.get("ok"), (st, str(d)[:180]))
        deck = (d or {}).get("deck") or {}
        did = deck.get("id") or ""
        check("P1 出了 9 题（不再 ≤6）", len(deck.get("questions") or []) == 9,
              len(deck.get("questions") or []))
        check("P1 卷落 data/qa/decks/（不是方寸，不是 spec）",
              did and (tmp / "data" / "qa" / "decks" / (did + ".json")).is_file()
              and not (tmp / "data" / "spec" / "spec.json").exists(), did)
        check("P1 answers 文件同时建好",
              (tmp / "data" / "qa" / "answers" / (did + ".json")).is_file())
        q1 = (deck.get("questions") or [{}])[0]
        check("P1 每题带 src/opinion/line/now/notAnswer 与 2 选项",
              bool(q1.get("src")) and bool(q1.get("opinion")) and bool(q1.get("line"))
              and bool(q1.get("now")) and bool(q1.get("notAnswer"))
              and len(q1.get("options") or []) == 2, q1.get("id"))
        check("P1 回执带 usage（token 照记）",
              isinstance((d or {}).get("usage"), dict) and "prompt_tokens" in d["usage"],
              (d or {}).get("usage"))
        st, d = req("POST", "/qa/generate", {"scope": "general", "mode": "step", "count": 2})
        check("P1 总则出题 200 且落 data/preferences/",
              st == 200 and (tmp / "data" / "preferences" / "decks"
                             / ((d.get("deck") or {}).get("id", "") + ".json")).is_file(),
              (st, str(d)[:120]))
        gid = (d.get("deck") or {}).get("id") or ""
        # 参数校验
        st, d = req("POST", "/qa/generate", {"count": 999})
        check("P1 count 越界 → 400", st == 400, (st, d))
        st, d = req("POST", "/qa/generate", {"mode": "weird"})
        check("P1 mode 非法 → 400", st == 400, (st, d))

        # ---------------- 列表 / 读 ----------------
        print("\n[G2] GET /qa/list /qa/read")
        st, d = req("GET", "/qa/list?scope=book")
        check("G2 书内 1 卷且 total=9 / answered=0",
              st == 200 and len(d.get("decks") or []) == 1
              and d["decks"][0]["total"] == 9 and d["decks"][0]["answered"] == 0,
              d.get("decks"))
        st, d2 = req("GET", "/qa/list?scope=general")
        check("G2 总则 1 卷", st == 200 and len(d2.get("decks") or []) == 1, d2.get("decks"))
        st, d = req("GET", "/qa/read?deck=" + did)
        check("G2 read 200：9 题全 open + summary.open=9",
              st == 200 and len(d["deck"]["questions"]) == 9
              and len(d["summary"]["open"]) == 9, (st, len(d.get("deck", {}).get("questions", []))))
        qids = [q["id"] for q in d["deck"]["questions"]]
        check("G2 题号 Q1..Q9 且唯一", qids == ["Q%d" % i for i in range(1, 10)], qids)
        check("G2 外部来源也能读（Agent 可读）", st == 200)

        # ---------------- 作答：外部 403 / GUI 200 ----------------
        print("\n[P2] POST /qa/answer（六态；外部 403；GUI 双因子 200）")
        st, d = req("POST", "/qa/answer", {"deck": did, "qid": "Q1", "kind": "pick", "k": "A"})
        check("P2 外部来源作答 → 403（Agent 不能替作者点选）",
              st == 403 and ("只允许用户本人" in str(d.get("error") or "")
                             or "Agent" in str(d.get("error") or "")),
              (st, d))
        st, d = req("POST", "/qa/answer", {"deck": did, "qid": "Q1", "kind": "pick", "k": "A"},
                    gui=True)
        check("P2 GUI 作答 200：answered=1、历史 1 条",
              st == 200 and d.get("answered") == 1 and len(d.get("history") or []) == 1,
              (st, str(d)[:140]))
        st, d = req("POST", "/qa/answer", {"deck": did, "qid": "Q2", "kind": "amend",
                                           "text": "我自己改一句"}, gui=True)
        check("P2 amend 200 → answered=2", st == 200 and d.get("answered") == 2, (st, d.get("answered")))
        st, d = req("POST", "/qa/answer", {"deck": did, "qid": "Q3", "kind": "reject",
                                           "k": "B", "reason": ""}, gui=True)
        check("P2 reject 空理由 200（理由可选）",
              st == 200 and d.get("event", {}).get("kind") == "reject"
              and d.get("answered") == 2, (st, str(d)[:140]))
        st, d = req("POST", "/qa/answer", {"deck": did, "qid": "Q4", "kind": "askback",
                                           "text": ""}, gui=True)
        check("P2 askback 空理由 400", st == 400, (st, d))
        st, d = req("POST", "/qa/answer", {"deck": did, "qid": "Q4", "kind": "askback",
                                           "text": "这题问错了：应该先问读者"}, gui=True)
        check("P2 askback 200", st == 200 and d.get("event", {}).get("kind") == "askback",
              (st, str(d)[:120]))
        st, d = req("POST", "/qa/answer", {"deck": did, "qid": "Q5", "kind": "skip"}, gui=True)
        check("P2 skip 200", st == 200 and d.get("event", {}).get("kind") == "skip", (st, d.get("answered")))
        st, d = req("POST", "/qa/answer", {"deck": did, "qid": "Q6", "kind": "self",
                                           "text": "我自判"}, gui=True)
        check("P2 self 200", st == 200 and d.get("event", {}).get("kind") == "self", (st, d.get("answered")))
        st, d = req("POST", "/qa/answer", {"deck": did, "qid": "Q1", "kind": "pick", "k": "Z"},
                    gui=True)
        check("P2 选不存在的选项 → 400", st == 400, (st, str(d)[:100]))
        ans_file = json.loads((tmp / "data" / "qa" / "answers" / (did + ".json"))
                              .read_text(encoding="utf-8"))
        check("P2 作答记录落在 answers 文件（Q1 history 1 条、Q2 1 条、Q3 1 条）",
              len(ans_file["answers"]["Q1"]["history"]) == 1
              and len(ans_file["answers"]["Q2"]["history"]) == 1
              and ans_file["answers"]["Q3"]["current"]["kind"] == "reject",
              list(ans_file["answers"].keys()))
        st, d = req("GET", "/qa/read?deck=" + did)
        s = d.get("summary") or {}
        check("G2 读回 summary：locked 2 / askback 1 / rejected 1 / skipped 1 / self 1 / open 3",
              len(s.get("locked") or []) == 2 and len(s.get("askback") or []) == 1
              and len(s.get("rejected") or []) == 1 and len(s.get("skipped") or []) == 1
              and len(s.get("self") or []) == 1 and len(s.get("open") or []) == 3,
              {k: len(v) for k, v in (s or {}).items()})

        # ---------------- 重摆一题（再摆几个 / 撕题反问后重出） ----------------
        print("\n[P3] POST /qa/repose（FakeClient；旧版进 variants）")
        st, d = req("POST", "/qa/repose", {"deck": did, "qid": "Q4",
                                           "tip": "问错了：先问读者"}, gui=True)
        check("P3 200 且 variant=2", st == 200 and d.get("variant") == 2, (st, str(d)[:160]))
        check("P3 题面换成重摆版（ask 变了）",
              str((d.get("question") or {}).get("ask") or "").startswith("（重摆版）"),
              (d.get("question") or {}).get("ask"))
        st, d = req("GET", "/qa/read?deck=" + did)
        qq = [q for q in d["deck"]["questions"] if q["id"] == "Q4"][0]
        check("P3 旧版归档在 variants（1 条）", len(qq.get("variants") or []) == 1,
              len(qq.get("variants") or []))
        st, d = req("POST", "/qa/repose", {"deck": did, "qid": "Q999"}, gui=True)
        check("P3 不存在的题 → 404", st == 404, (st, d))

        # ---------------- 并进 ----------------
        print("\n[P4] POST /qa/merge（外部 403；GUI 200；只取 pick/amend）")
        st, d = req("POST", "/qa/merge", {"deck": did, "target": "discuss"})
        check("P4 外部来源并进 → 403（作者本人点）", st == 403, (st, d))
        st, d = req("POST", "/qa/merge", {"deck": did, "target": "discuss"}, gui=True)
        check("P4 GUI 并进讨论 200 且只取 2 条 pick/amend",
              st == 200 and d.get("locked") == 2 and len(d.get("lines") or []) == 2,
              (st, str(d)[:160]))
        blob = "\n".join(d.get("lines") or [])
        check("P4 线条目带 Q1/Q2 且不含未答/被否/反问/跳过/自判",
              "Q1" in blob and "Q2" in blob and "这题问错了" not in blob
              and "整题" not in blob and "Q4" not in blob and "Q5" not in blob
              and "Q6" not in blob, blob[:160])
        disc_dir = tmp / "data" / "discuss" / "book"
        jss = [p for p in disc_dir.glob("*.json") if not p.name.endswith(".actions.json")]
        st_disc = json.loads(jss[0].read_text(encoding="utf-8")) if jss else {}
        check("P4 书级讨论落盘且 decided、constraints.must=2",
              len(jss) == 1 and st_disc.get("status") == "decided"
              and len((st_disc.get("constraints") or {}).get("must") or []) == 2,
              (len(jss), st_disc.get("status")))
        check("P4 讨论落盘只在临时根（真实仓库没有这卷问答的讨论）",
              not any("假客户端" in p.name for p in
                      (ROOT / "data" / "discuss" / "book").glob("*"))
              if (ROOT / "data" / "discuss" / "book").is_dir() else True)
        st, d = req("POST", "/qa/merge", {"deck": did, "target": "spec"}, gui=True)
        spec_p = tmp / "data" / "spec" / "spec.json"
        check("P4 GUI 并进规格书 200 且 spec.json 出现",
              st == 200 and spec_p.is_file(), (st, str(d)[:140]))
        spec = json.loads(spec_p.read_text(encoding="utf-8")) if spec_p.is_file() else {}
        rules = (spec.get("brain") or {}).get("rules") or []
        check("P4 spec.brain.rules 有 2 行且带讨论来源 tag",
              len(rules) == 2 and all("写作讨论" in str(r) for r in rules), rules)
        st, d = req("POST", "/qa/merge", {"scope": "general", "deck": gid}, gui=True)
        check("P4 总则卷并进 → 400 且说清总则跨书（跨书不进某本书）",
              st == 400 and "总则" in str(d.get("error") or ""), (st, str(d)[:120]))
        st, d = req("POST", "/qa/merge", {"deck": did, "target": "weird"}, gui=True)
        check("P4 target 非法 → 400", st == 400, (st, d))

        # ---------------- 未配置读数不冒充 ----------------
        st, d = req("GET", "/qa/list?scope=book")
        check("G3 书内列表仍只有 1 卷（没有别处偷写）",
              st == 200 and len(d.get("decks") or []) == 1, len(d.get("decks") or []))
    finally:
        try:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except Exception:                                  # noqa: BLE001
                proc.kill()
        except Exception:                                      # noqa: BLE001
            pass
        shutil.rmtree(tmp, ignore_errors=True)

    print("-" * 68)
    print("通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    if FAIL:
        print("未通过：" + "、".join(FAIL))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
