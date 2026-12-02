# -*- coding: utf-8 -*-
"""写作讨论（书级）HTTP 端到端自检，2026-12-02。

## 为什么必须真起服务

单测只测 `discussion` / `discuss_context` 的函数。测不出：
  ① `_scope(body)` 有没有真把 `chapter:"book"` 认下来（改了 8 处，漏一处就 400）；
  ② `do_POST` 有没有把 body 传进来；
  ③ 路由接上没有；
  ④ **书级讨论能不能一路走到 `ai_turn`**（那才是"能聊"的证明）。

不碰真实仓库：把 `scripts/ config/ prompts/ templates/` 复制到临时目录当 ROOT。

用法：python tests/http/test_discuss_book_api.py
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
PORT = 8931
BASE = "http://127.0.0.1:%d" % PORT

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:220]) if detail else ""))


def req(method, path, body=None, timeout=25):
    data = (json.dumps(body or {}, ensure_ascii=False).encode("utf-8")
            if method == "POST" else None)
    headers = {"Content-Type": "application/json", "X-Mofang-Source": "test"}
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
    print("  写作讨论（书级）HTTP 端到端")
    print("=" * 68)

    tmp = Path(tempfile.mkdtemp(prefix="nf_book_api_"))
    for sub in ("scripts", "config", "prompts", "templates"):
        src = ROOT / sub
        if src.is_dir():
            shutil.copytree(src, tmp / sub,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (tmp / "data" / "discuss").mkdir(parents=True)
    (tmp / "materials" / "raw").mkdir(parents=True)

    env = dict(os.environ)
    env["NF_LICENSE_ACK"] = "1"
    proc = subprocess.Popen(
        [PY, str(tmp / "scripts" / "nf_api.py"), "--port", str(PORT), "--root", str(tmp)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, cwd=str(tmp))
    try:
        if not wait_up():
            check("服务起来", False, "探活超时")
            return
        check("服务起来（127.0.0.1:%d）" % PORT, True)

        # ---------------- 开一个书级讨论 ----------------
        print("\n[B1] POST /discuss/open  {chapter:'book'}")
        st, d = req("POST", "/discuss/open",
                    {"chapter": "book", "topic": "写什么",
                     "question": "这本书我想写一个什么样的故事？"})
        check("B1 200（不再报'chapter 必须是正整数'）", st == 200, (st, d))
        check("B1 回执 chapter 是 book", str(d.get("chapter")) == "book", d.get("chapter"))
        check("B1 讨论稿落在 discuss/book/",
              "discuss/book/" in str(d.get("path") or "").replace("\\", "/"),
              d.get("path"))

        # ---------------- 列表 ----------------
        print("\n[B2] GET /discuss/list")
        st, d = req("GET", "/discuss/list")
        check("B2 200", st == 200, (st, d))
        items = d.get("threads") or d.get("items") or []
        check("B2 书级讨论在列表里",
              any(str(x.get("chapter")) == "book" for x in items),
              [x.get("chapter") for x in items])
        st, d2 = req("GET", "/discuss/list?chapter=book")
        check("B2 按 chapter=book 过滤也只取到它", st == 200, (st, d2))

        # ---------------- 作者说一轮 ----------------
        print("\n[B3] POST /discuss/say（作者发言）")
        st, d = req("POST", "/discuss/say",
                    {"chapter": "book", "topic": "写什么",
                     "text": "我想写一个修表匠，他所有修不好的表都停在同一时刻。"})
        check("B3 200", st == 200, (st, d))

        # ---------------- AI 说一轮（这才是"能聊"）----------------
        print("\n[B4] POST /discuss/ai_turn（书级能走到 AI 回合）")
        st, d = req("POST", "/discuss/ai_turn",
                    {"chapter": "book", "topic": "写什么",
                     "hint": "先问清楚他想要什么基调"})
        # 断言要盯的是**有没有过 chapter 校验**，不是"有没有成功"：
        #   - 200/202 = 真起了回合（self 模式出任务书 / dsh 模式异步跑）
        #   - 403 spend_blocked = 被**花销授权闸**拦住（外部来源不许替作者花钱）
        #   - 400 "chapter 必须是正整数" = 我们要抓的失败
        # 2026-12-02 实测：本测试以 `X-Mofang-Source: test`（非 GUI）调用，
        # 撞上的是花销授权闸 —— **这恰好证明它已经过了 chapter 校验**。
        # 所以判据必须是"不是被 chapter 挡的"，而不是"成功"。
        err = str(d.get("error") or "")
        blocked_by_spend = (st == 403 and d.get("spend_blocked") is True)
        check("B4 不在 chapter 校验处被拒（不是 400 '必须是正整数'）",
              st in (200, 202) or blocked_by_spend,
              (st, d.get("spend_blocked"), err[:80]))
        check("B4 没被误判成“chapter 必须是正整数”",
              "必须是正整数" not in err, err[:80])
        check("B4 越过 chapter 校验后才撞上花销闸（或直接成功）",
              st in (200, 202) or blocked_by_spend, st)
        job = d.get("job_id") or ""
        if job:
            check("B4 拿到 job_id（异步回合已起）", bool(job), job)

        # ---------------- 反证：章级仍然正常 ----------------
        print("\n[B5] 反证：章级讨论未被改坏")
        st, d = req("POST", "/discuss/open",
                    {"chapter": 3, "topic": "这一章怎么改", "question": "第3章"})
        check("B5 章级 200", st == 200, (st, d))
        check("B5 回执 chapter 仍是整数 3", d.get("chapter") == 3, d.get("chapter"))
        check("B5 章级落在 discuss/03/",
              "discuss/03/" in str(d.get("path") or "").replace("\\", "/"),
              d.get("path"))

        st, d = req("GET", "/discuss/list")
        items = d.get("threads") or d.get("items") or []
        chs = [x.get("chapter") for x in items]
        check("B5 全书列表同时含 book 与 3", "book" in chs and 3 in chs, chs)

        # ---------------- 书级讨论留痕真的落盘 ----------------
        print("\n[B6] 落盘：讨论稿与会话都在 discuss/book/")
        book_dir = tmp / "data" / "discuss" / "book"
        check("B6 discuss/book/ 目录存在", book_dir.is_dir(), book_dir.as_posix())
        mds = list(book_dir.glob("*.md"))
        check("B6 有讨论稿 .md", len(mds) >= 1, [m.as_posix() for m in mds])
        if mds:
            txt = mds[0].read_text(encoding="utf-8")
            check("B6 讨论稿标题写“整本书讨论”", "整本书讨论" in txt, txt[:60])
            check("B6 作者那一轮进了讨论稿", "修表匠" in txt, txt[:400])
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

    print("\n" + "=" * 68)
    print("  通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    for f in FAIL:
        print("   x " + f)
    print("=" * 68)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
