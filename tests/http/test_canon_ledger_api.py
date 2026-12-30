# -*- coding: utf-8 -*-
"""写前裁定卡 + 事实台账 HTTP 端到端自检（2026-12-30 · P0-1 第二刀）。

真起 nf_api（临时项目根）；不碰真实仓库。

判据（每条能红）：
1. `GET /canon/ledger` 初始：active=false、台账/卡都不存在、写前检查未启用；chapters 来自 project.yaml；
2. `POST /canon/ledger` 外部来源 → 403（FORBIDDEN_IN_AGENT_MODE），且一个文件都不写；
   GUI 双因子 → 200：facts / cognition 真写盘，回读形状对；check 指出缺本章卡；
3. 坏行（缺 subject）→ 400 带行号，旧文件不变；
4. `POST /canon/card` 外部 → 403；GUI 缺 time_anchor → 400；
   GUI 完整 → 200：data/canon/cards/01.json 真写盘、check 通过、旧版备份出现；
   只传部分字段（location）→ 保留 present / goals 等；
5. `GET /canon/ledger?chapter=2` 读第 2 章卡（不存在时如实说没有）；
   非法 chapter 回落第 1 章；
6. 全程不调模型（不需要 NF_API_ALLOW_FAKE）。

用法：python tests/http/test_canon_ledger_api.py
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
PORT = 8978
BASE = "http://127.0.0.1:%d" % PORT
GUI_TOKEN = "canon-ledger-selftest-token"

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
    print("  写前裁定卡 + 事实台账 HTTP 端到端（2026-12-30）")
    print("=" * 68)

    tmp = Path(tempfile.mkdtemp(prefix="nf_canon_ledger_api_"))
    (tmp / "config").mkdir(parents=True)
    (tmp / "config" / "project.yaml").write_text(
        "book:\n  name: 测试书\n  genre: 悬疑\n  chapters: 2\n", encoding="utf-8")
    (tmp / "config" / "system.yaml").write_text(
        "engine: dsh\ngates:\n  agent_mode: true\n", encoding="utf-8")
    (tmp / "config" / "system.local.yaml").write_text("vault_path: ''\n", encoding="utf-8")
    (tmp / "data").mkdir(parents=True, exist_ok=True)

    env = dict(os.environ)
    env["NF_LICENSE_ACK"] = "1"
    env["NF_GUI_TOKEN"] = GUI_TOKEN
    proc = subprocess.Popen(
        [PY, str(ROOT / "scripts" / "nf_api.py"), "--port", str(PORT),
         "--root", str(tmp)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, cwd=str(tmp))
    try:
        if not wait_up():
            print("\n[!] 服务没起来")
            return 1

        # ---------------- 1. 初始读数 ----------------
        print("\n[1] 初始：未启用，不冒充通过")
        st, d = req("GET", "/canon/ledger?chapter=1")
        check("G1 GET 200 且 ok", st == 200 and d.get("ok") is True, (st, d))
        check("G1 active=false", d.get("active") is False, d.get("active"))
        check("G1 台账不存在（exists=false）",
              (d.get("ledger") or {}).get("exists") is False, d.get("ledger"))
        check("G1 第 1 章卡不存在",
              (d.get("card") or {}).get("exists") is False, d.get("card"))
        check("G1 检查未启用（active=false，ok=true 但不代表通过）",
              (d.get("check") or {}).get("active") is False
              and (d.get("check") or {}).get("ok") is True, d.get("check"))
        check("G1 chapters 来自 project.yaml（2）", d.get("chapters") == 2, d.get("chapters"))

        facts_path = tmp / "data" / "canon" / "facts.json"
        card_path = tmp / "data" / "canon" / "cards" / "01.json"

        # ---------------- 2. 台账写入闸 + 成功写 ----------------
        print("\n[2] POST /canon/ledger：外部 403；GUI 200")
        body_facts = {
            "facts": [
                {"subject": "主角", "attribute": "枪长", "value": "2米",
                 "source": "正文", "state": "settled"},
                {"subject": "主角", "attribute": "称谓", "value": "他",
                 "source": "正文", "state": "settled"},
            ],
            "cognition": [
                {"subject": "主角", "attribute": "随身器物来源",
                 "value": "他记错了", "who": "主角", "source": "第3章"},
            ],
        }
        st, d = req("POST", "/canon/ledger", body_facts)
        check("G2 外部来源 403（Agent 不能替作者写）",
              st == 403, (st, str(d)[:120]))
        check("G2 被拒时 facts.json 没生成", not facts_path.exists(), str(facts_path))
        st, d = req("POST", "/canon/ledger", body_facts, gui=True)
        check("G2 GUI 双因子 200", st == 200 and d.get("ok") is True, (st, str(d)[:160]))
        check("G2 facts.json 真写盘", facts_path.is_file(), str(facts_path))
        led = d.get("ledger") or {}
        check("G2 回读 2 条事实 + 1 条认知",
              len(led.get("facts") or []) == 2
              and len(led.get("cognition") or []) == 1, led)
        chk = d.get("check") or {}
        check("G2 写完有台账没卡 → 检查不通过且点名缺卡",
              chk.get("active") is True and chk.get("ok") is False
              and any((i.get("code") == "no_chapter_card")
                      for i in (chk.get("issues") or [])), chk)

        # ---------------- 3. 坏行拒收，旧文件不变 ----------------
        print("\n[3] 坏行拒收：400 带行号、旧文件不变")
        before = facts_path.read_text(encoding="utf-8")
        st, d = req("POST", "/canon/ledger", {
            "facts": [{"subject": "", "attribute": "签名", "value": "x",
                       "source": "", "state": "open"}],
            "cognition": [],
        }, gui=True)
        check("G3 坏行 → 400", st == 400, (st, str(d)[:120]))
        check("G3 报行号 facts[1]", "facts[1]" in str(d.get("error") or ""), d)
        check("G3 旧文件没被写坏", facts_path.read_text(encoding="utf-8") == before)

        # ---------------- 4. 卡写入：闸 + 必填 + 成功 + 备份 + 不清空 ----------------
        print("\n[4] POST /canon/card：外部 403；缺时间锚 400；GUI 200 + 备份")
        card_body = {
            "chapter": 1, "time_anchor": "2025-11", "location": "旧城档案馆",
            "present": ["主角", "师姐"],
            "knowledge": {"主角": ["任务文书"]},
            "props": {"主角": ["长枪"]},
            "key_values": [{"subject": "主角", "attribute": "枪长", "value": "2米"}],
            "goals": ["接任务"], "locked_quotes": ["踩镲"], "inherit": False,
        }
        st, d = req("POST", "/canon/card", card_body)
        check("G4 外部来源 403", st == 403, (st, str(d)[:120]))
        check("G4 被拒时卡文件没生成", not card_path.exists())
        st, d = req("POST", "/canon/card", {
            "chapter": 1, "time_anchor": "", "location": "旧城档案馆",
        }, gui=True)
        check("G4 缺 time_anchor → 400 且说清",
              st == 400 and "time_anchor" in str(d.get("error") or ""),
              (st, str(d)[:160]))
        st, d = req("POST", "/canon/card", card_body, gui=True)
        check("G4 GUI 200 且保存成功", st == 200 and d.get("ok") is True,
              (st, str(d)[:160]))
        check("G4 01.json 真写盘", card_path.is_file(), str(card_path))
        check("G4 写后检查通过（有事实 + 有卡 + 有锚 + 无冲突）",
              (d.get("check") or {}).get("ok") is True, d.get("check"))
        cd = (d.get("card") or {}).get("data") or {}
        check("G4 回读裁定卡字段齐",
              cd.get("time_anchor") == "2025-11"
              and cd.get("present") == ["主角", "师姐"]
              and cd.get("knowledge") == {"主角": ["任务文书"]}
              and cd.get("key_values") == [{"subject": "主角", "attribute": "枪长",
                                            "value": "2米"}]
              and cd.get("locked_quotes") == ["踩镲"], cd)

        before_card = card_path.read_text(encoding="utf-8")
        st, d = req("POST", "/canon/card", {"chapter": 1, "location": "新地点"}, gui=True)
        check("G4b 只传部分字段 → 200 且其余保留",
              st == 200 and ((d.get("card") or {}).get("data") or {}).get("present") == ["主角", "师姐"],
              (st, str(d)[:160]))
        backs = sorted((tmp / "data" / "canon" / "history").glob("01_*.json"))
        check("G4b 覆盖写前旧卡备份出现（01_*.json）", len(backs) >= 1,
              [p.name for p in backs])
        check("G4b 备份内容 = 旧卡", bool(backs) and backs[0].read_text(
            encoding="utf-8") == before_card)

        # ---------------- 5. 第 2 章/非法章号 ----------------
        print("\n[5] 读第 2 章（没有卡如实说）/ 非法章号回落")
        st, d = req("GET", "/canon/ledger?chapter=2")
        check("G5 第 2 章卡 exists=false，不冒充有",
              st == 200 and (d.get("card") or {}).get("exists") is False, d.get("card"))
        check("G5 第 2 章检查点名缺卡",
              (d.get("check") or {}).get("active") is True
              and (d.get("check") or {}).get("ok") is False, d.get("check"))
        st, d = req("GET", "/canon/ledger?chapter=abc")
        check("G5 非法 chapter 回落第 1 章（200）",
              st == 200 and d.get("chapter") == 1, (st, d.get("chapter")))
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
