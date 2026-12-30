# -*- coding: utf-8 -*-
"""P1-3 HTTP 自检：手改自动写回执 + /rewrite/audit 句级/过程稿序列（2026-12-30）。

真起 nf_api（临时项目根，不碰真实仓库）。
判据：
  1. 外部来源 POST /chapters/save → 403，且不落回执；
  2. GUI 双因子保存 → 200，响应 rewrite_receipt 指向真实文件；
     data/review/rewrite_latest.json 存在且含 how_much/what/next_rules；
  3. GET /rewrite/audit?before=&after= 返回 sentence_audit（旧字段仍在）；
  4. GET /rewrite/audit?series= 返回 rounds/reverts（工作区内目录）。

用法：python tests/http/test_rewrite_receipt_http.py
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
GUI_TOKEN = "rewrite-receipt-selftest-token"
BASE = ""
PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:240]) if detail else ""))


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


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def _write(path, text):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def main():
    global BASE
    tmp = Path(tempfile.mkdtemp(prefix="nf_rw_receipt_"))
    try:
        _write(tmp / "config" / "project.yaml",
               "book:\n  name: 测试书\n  genre: 悬疑\n  chapters: 1\n")
        _write(tmp / "config" / "system.yaml",
               "engine: dsh\ngates:\n  agent_mode: true\n")
        _write(tmp / "config" / "system.local.yaml", "vault_path: ''\n")
        _write(tmp / "data" / "chapters" / "refined" / "01.md",
               "## 第1章 改章\n\n旧句甲。旧句乙。\n")
        _write(tmp / "sample-rewrite" / "before.md",
               "他停好车。他走进楼里。他按下电梯。")
        _write(tmp / "sample-rewrite" / "after.md", "他停好车，走进楼里，按下电梯。")
        A = "\n\n".join("第%d段写的是雨和风，还有一盏灯。" % i * 2 for i in range(1, 13))
        _write(tmp / "sample-rewrite" / "series" / "01.md", A)
        _write(tmp / "sample-rewrite" / "series" / "02.md",
               A.replace("雨和风", "铁和火").replace("一盏灯", "一面墙"))
        _write(tmp / "sample-rewrite" / "series" / "03.md", A + "。")
        # 让 GUI 保存的正文也有一句被删，回执里才有负样本/规则
        content = "## 第1章 改章\n\n旧句甲。新句乙。\n"

        port = _free_port()
        BASE = "http://127.0.0.1:%d" % port
        env = dict(os.environ)
        env["NF_LICENSE_ACK"] = "1"
        env["NF_GUI_TOKEN"] = GUI_TOKEN
        proc = subprocess.Popen(
            [PY, str(ROOT / "scripts" / "nf_api.py"), "--port", str(port),
             "--root", str(tmp)],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, cwd=str(tmp))
        try:
            up = False
            t0 = time.time()
            while time.time() - t0 < 40:
                try:
                    urllib.request.urlopen(BASE + "/health", timeout=2)
                    up = True
                    break
                except Exception:                              # noqa: BLE001
                    time.sleep(0.4)
            if not up:
                print("\n[!] 服务没起来")
                return 1

            print("=== 1. 外部来源 / 手改保存闸 + 自动回执 ===")
            st, d = req("POST", "/chapters/save",
                        {"n": 1, "layer": "refined", "content": content})
            check("外部来源保存 → 403", st == 403, (st, str(d)[:120]))
            check("403 时不落回执",
                  not (tmp / "data" / "review" / "rewrite_receipts").exists())

            st, d = req("POST", "/chapters/save",
                        {"n": 1, "layer": "refined", "content": content}, gui=True)
            check("GUI 保存 → 200", st == 200 and d.get("ok") is True,
                  (st, str(d)[:160]))
            rp = str(d.get("rewrite_receipt") or "")
            check("响应带 rewrite_receipt 路径", bool(rp) and Path(rp).is_file(), rp)
            arp = str(d.get("action_receipt") or "")
            check("响应带 action_receipt 路径", bool(arp) and Path(arp).is_file(), arp)
            if Path(arp).is_file():
                aobj = json.loads(Path(arp).read_text(encoding="utf-8"))
                check("动作回执含时间/操作者/Δ/闸门/canonical 引用",
                      all(k in aobj for k in ("at", "operator", "delta", "gate"))
                      and aobj.get("operator") == "作者"
                      and (aobj.get("canonical") or {}).get("book_sha256"),
                      sorted(aobj))
            can = d.get("canonical") or {}
            check("canonical 清单更新并落盘",
                  bool(can.get("book_sha256"))
                  and Path(can.get("path") or "").is_file(), can)
            latest = tmp / "data" / "review" / "rewrite_latest.json"
            check("rewrite_latest.json 自动生成", latest.is_file(), str(latest))
            if Path(rp).is_file():
                obj = json.loads(Path(rp).read_text(encoding="utf-8"))
                check("回执含 how_much / what / next_rules / negative_sentences",
                      all(k in obj for k in ("how_much", "what", "next_rules",
                                             "negative_sentences")), sorted(obj))
                check("回执来源=作者手改正文", obj.get("source") == "作者手改正文",
                      obj.get("source"))
                check("被删句进入 negative_sentences（供声纹负样本）",
                      any("旧句乙" in s for s in obj.get("negative_sentences") or []),
                      obj.get("negative_sentences"))
            # P2-2：再来一次大改保存 → 结构预警待确认
            big = content + "\n\n" + "\n\n".join(
                "补写的第%d段把码头上的灯、船、绳子和潮声都写了一遍，写得很长很长。" % i
                for i in range(1, 5))
            st2, d2 = req("POST", "/chapters/save",
                          {"n": 1, "layer": "refined", "content": big}, gui=True)
            swobj = d2.get("structure_warning") or {}
            check("大改保存 → 响应带结构预警待确认",
                  st2 == 200 and bool(swobj.get("id"))
                  and swobj.get("needs_confirm") is True,
                  (st2, swobj.get("id"), swobj.get("warnings")))
            swf = tmp / "data" / "state" / "structure_warnings.json"
            check("结构预警账落盘", swf.is_file(), swf)

            print("\n=== 2. GET /rewrite/audit：句级结果 ===")
            st, d = req("GET",
                        "/rewrite/audit?before=sample-rewrite/before.md"
                        "&after=sample-rewrite/after.md&name=fixture")
            check("GET 对比 200", st == 200 and d.get("ok") is True,
                  (st, str(d)[:160]))
            sa = d.get("sentence_audit") or {}
            check("返回 sentence_audit（合并 ≥1）",
                  sa.get("merged_count", 0) >= 1, sa.get("merged_count"))
            check("旧段落级字段仍在（changes/attributions/criteria）",
                  all(k in d for k in ("changes", "attributions", "criteria")))

            print("\n=== 3. GET /rewrite/audit?series=：过程稿回退 ===")
            st, d = req("GET", "/rewrite/audit?series=sample-rewrite/series")
            check("GET 序列 200", st == 200 and d.get("ok") is True,
                  (st, str(d)[:160]))
            check("round_count=2 且 reverts 非空",
                  d.get("round_count") == 2 and d.get("reverts"),
                  (d.get("round_count"), d.get("reverts")))
        finally:
            try:
                proc.terminate()
                proc.wait(timeout=10)
            except Exception:                                  # noqa: BLE001
                try:
                    proc.kill()
                except Exception:                              # noqa: BLE001
                    pass
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print()
    print("test_rewrite_receipt_http: %d passed, %d failed" % (len(PASS), len(FAIL)))
    raise SystemExit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
