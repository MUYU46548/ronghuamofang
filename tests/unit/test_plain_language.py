# -*- coding: utf-8 -*-
"""界面诚实性判据：用户看得见的地方不许露出内部名。

起因（2026-12-02 全面界面审计）：空工作区打开“章节”页，中间一行红字写着
**“第 1 章的 refined 稿不存在”**。作者看不懂 `refined` 是什么 ——
前端全篇叫它“润色稿”。

这类问题的特点是**自动化测试抓不到**：接口返回 404 是"对"的，
判据只看状态码就绿灯；要有人真去看那一行字才发现措辞不对。

    python tests/unit/test_plain_language.py
"""
from __future__ import annotations

import io
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

OK, BAD, FAILS = 0, 0, []


def check(name, cond, detail=""):
    global OK, BAD
    if cond:
        OK += 1
        print(f"  [PASS] {name}")
    else:
        BAD += 1
        FAILS.append(name)
        print(f"  [FAIL] {name}" + (f"  -> {detail}" if detail else ""))


def main():
    print("=" * 68)
    print("  界面诚实性：不露出内部名")
    print("=" * 68)

    # ---------------------------------------------------------------- P1 层名翻译
    print("\n[P1] 三层正文的内部名必须翻成人话")
    from nf_api_domains import chapters as C
    check("P1 chapters 有 _layer_label", hasattr(C, "_layer_label"))
    if hasattr(C, "_layer_label"):
        check("P1 raw → 原稿", C._layer_label("raw") == "原稿", C._layer_label("raw"))
        check("P1 checked → 检查稿", C._layer_label("checked") == "检查稿",
              C._layer_label("checked"))
        check("P1 refined → 润色稿", C._layer_label("refined") == "润色稿",
              C._layer_label("refined"))
        check("P1 认不出来的原样返回（不瞎猜）",
              C._layer_label("weird") == "weird", C._layer_label("weird"))

    # ---------------------------------------------------------------- P2 404 文案
    print("\n[P2] 404 文案里不许出现 raw / checked / refined")
    for f in ("nf_api_domains/chapters.py", "nf_api_domains/judge.py"):
        src = (ROOT / "scripts" / f).read_text(encoding="utf-8")
        # 剥掉注释，只看活跃代码
        code = re.sub(r"^\s*#.*$", "", src, flags=re.M)
        bad = []
        for m in re.finditer(r'"第 %d 章的[^"]*"', code):
            seg = m.group(0)
            for w in ("raw", "checked", "refined"):
                if w in seg:
                    bad.append((f, w, seg[:60]))
        check("P2 %s 的提示文案不含内部层名" % f.split("/")[-1], not bad, bad)
        check("P2 %s 用的是人话措辞" % f.split("/")[-1],
              "还没生成" in code or "原稿" in code, code[:60])

    # ---------------------------------------------------------------- P3 真的返回人话
    print("\n[P3] 真起服务看返回（不只看源码）")
    import json
    import os
    import shutil
    import subprocess
    import tempfile
    import time
    import urllib.error
    import urllib.request

    d = Path(tempfile.mkdtemp(prefix="nf_plain_"))
    for s in ("config", "data/chapters/raw", "data/state", "logs", "materials/raw"):
        (d / s).mkdir(parents=True, exist_ok=True)
    (d / "config" / "project.yaml").write_text(
        'book:\n  name: "t"\n  chapters: 2\n', encoding="utf-8")
    (d / "config" / "system.yaml").write_text("{}\n", encoding="utf-8")

    import socket
    sk = socket.socket()
    sk.bind(("127.0.0.1", 0))
    port = sk.getsockname()[1]
    sk.close()
    env = dict(os.environ, NF_GUI_TOKEN="t", NF_LICENSE_ACK="1",
               PYTHONIOENCODING="utf-8")
    srv = subprocess.Popen(
        [sys.executable, str(ROOT / "scripts" / "nf_api.py"),
         "--port", str(port), "--root", str(d)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
    api = "http://127.0.0.1:%d" % port
    try:
        for _ in range(50):
            try:
                urllib.request.urlopen(api + "/health", timeout=2).read()
                break
            except Exception:                                   # noqa: BLE001
                time.sleep(0.4)
        got = ""
        try:
            urllib.request.urlopen(
                api + "/chapters/content?n=1&layer=refined", timeout=4).read()
        except urllib.error.HTTPError as e:
            got = e.read().decode("utf-8", "replace")
        except Exception as e:                                  # noqa: BLE001
            got = str(e)
        check("P3 真返回里不含 refined 这个词", "refined" not in got, got[:150])
        check("P3 真返回说的是人话",
              "润色稿" in got or "还没生成" in got, got[:150])
        print("      实际返回：" + got[:140])
    finally:
        try:
            srv.terminate(); srv.wait(timeout=6)
        except Exception:                                       # noqa: BLE001
            try:
                srv.kill()
            except Exception:                               # noqa: BLE001
                pass
        shutil.rmtree(d, ignore_errors=True)

    print("\n" + "=" * 68)
    print("  通过 %d / 失败 %d" % (OK, BAD))
    for f in FAILS:
        print("   x " + f)
    print("=" * 68)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
