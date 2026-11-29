# -*- coding: utf-8 -*-
"""错误话术：界面不许把裸技术码摆给用户（2026-11-29，总账 F6 第二批）。

## 治什么

作者对文案的要求：“一堆不说人话，像哪个小孩随便填的文案”。

界面上曾有 **41 处**写成 `(r.data && r.data.error) || ("HTTP " + r.status)`：
后端没给理由时，用户看到的就是 `HTTP 500`。它说明的是“我怎么失败的”，
不是“你该怎么办”。

## 做法

新增 `console/src/humanError.js`：后端给了 `error` 就原样用（那是具体原因）；
没给就按状态码翻成一句**能行动**的话（“服务器出错了，不是你操作的问题。稍等十秒再点一次”）。

## 判据

- H1 模块行为（node 跑真实现）：各状态码都给出人话、后端理由优先、连不上有专门话术
- H2 界面不再有裸 `"HTTP " + status` 拼进提示（`throw new Error` 除外 —— 那是内部逻辑，
  不进界面）
- H3 反证：把一处改回 `("HTTP " + r.status)` → H2 必须变红
- H4 `looksTechnical` 这个判断本身可靠（防止判据自己被蒙混过去）

用法：python tests/unit/test_human_error.py
"""
import io
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "console" / "src"
PASS, FAIL, SKIP = [], [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  -> " + str(detail)[:240]) if detail else ""))


def skip(name, why):
    SKIP.append(name)
    print("  [SKIP] %s  -> %s" % (name, why))


def vue_files():
    return sorted(SRC.glob("*.vue"))


# ---------------------------------------------------------------- H1 模块行为
def case_module():
    print("\n【H1】humanError 的行为（node 跑真实现）")
    node = shutil.which("node")
    if not node:
        skip("H1", "本机没装 node")
        return
    probe = SRC / "__probe_human_error.mjs"
    js = (
        'import { humanError, looksTechnical } from "./humanError.js";\n'
        "const out = [];\n"
        "const push = (r, what) => out.push(humanError(r, what));\n"
        "push({ status: 500, data: {} }, '读取正文');\n"
        "push({ status: 404, data: {} }, '保存批注');\n"
        "push({ status: 403, data: {} }, '确认放行');\n"
        "push({ status: 0, data: {} }, '连接服务');\n"
        "push({ status: 200, data: { error: '书名为空' } }, '新建项目');\n"
        "push({ status: 200, data: { error: '书名为空' } }, '');\n"
        "const tech = out.filter(looksTechnical).length;\n"
        "const sane = looksTechnical('HTTP 500');\n"
        "console.log(JSON.stringify({ out, tech, sane }));\n"
    )
    probe.write_text(js, encoding="utf-8")
    try:
        p = subprocess.run([node, str(probe)], capture_output=True, text=True,
                           encoding="utf-8", timeout=60)
        got = json.loads(p.stdout.strip()) if p.returncode == 0 else {}
    finally:
        try:
            probe.unlink()
        except OSError:
            pass
    out = got.get("out") or []
    check("六种情形都产出了文字", len(out) == 6, len(out))
    check("没有一条带技术味（looksTechnical 全 false）", got.get("tech") == 0,
          [t for t in out if "HTTP" in t or "Error" in t])
    check("500 → 说清“不是你操作的问题”",
          any("不是你操作的问题" in t for t in out),
          [t for t in out if "500" in t or "服务器" in t][:1])
    check("连不上有专门话术（不是空）",
          any("连不上本机服务" in t for t in out))
    check("后端给了 error 就原样用（不覆盖具体原因）",
          any("书名为空" in t for t in out))
    check("不传动作名时不拼“失败：”（避免“失败失败”）",
          any(t.startswith("书名为空") for t in out))
    check("looksTechnical 认得出裸 HTTP 码（判据自己不会瞎）",
          got.get("sane") is True)


# ---------------------------------------------------------------- H2 界面不裸抛
BARE = re.compile(r'"HTTP "\s*\+\s*(r|rr|bad)\.status')


def scan_bare(text):
    """返回 [(行号, 行内容)]：把裸 HTTP 码拼进界面提示的地方。

    放行 `throw new Error(...)`：那是内部逻辑，异常会走 catch 再翻成人话，
    不属于“直接摆给用户看”。
    """
    bad = []
    for i, ln in enumerate(text.splitlines(), 1):
        if not BARE.search(ln):
            continue
        if "throw new Error" in ln:
            continue
        bad.append((i, ln.strip()[:100]))
    return bad


def case_ui():
    print("\n【H2】界面不再把裸 HTTP 码拼进提示")
    hits = []
    for f in vue_files():
        for no, ln in scan_bare(f.read_text(encoding="utf-8")):
            hits.append("%s:%d  %s" % (f.name, no, ln))
    check("全部 .vue 里没有裸 HTTP 码拼进提示（throw 除外）", not hits, hits[:4])

    mod = (SRC / "humanError.js").read_text(encoding="utf-8")
    check("话术模块存在且被真用着（不是写了不用）",
          "export function humanError" in mod
          and sum(f.read_text(encoding="utf-8").count("humanError(")
                  for f in vue_files()) >= 10,
          sum(f.read_text(encoding="utf-8").count("humanError(") for f in vue_files()))


# ---------------------------------------------------------------- H3 反证
def case_counter():
    print("\n【H3】反证：写回裸 HTTP 码，H2 必须变红")
    sample = 'err.value = (r.data && r.data.error) || ("HTTP " + r.status);'
    got = scan_bare(sample)
    check("裸 HTTP 兜底能被抓出来", len(got) == 1, got)
    sample_ok = 'err.value = humanError(r, "读取正文");'
    check("换成 humanError 后就干净", scan_bare(sample_ok) == [])
    sample_throw = 'if (r.status !== 200) throw new Error("HTTP " + r.status);'
    check("throw 内部逻辑放行（不进界面）", scan_bare(sample_throw) == [])
    # 再验一个容易漏的变体
    got2 = scan_bare('reason: "HTTP " + rr.status,')
    check("变量名 rr 的变体也认", len(got2) == 1, got2)


# ---------------------------------------------------------------- H4 话术质量
def case_quality():
    print("\n【H4】话术本身：说“能做什么”，不复述技术细节")
    mod = (SRC / "humanError.js").read_text(encoding="utf-8")
    for code in ("500", "404", "403", "429", "503"):
        check("状态码 %s 有专门话术" % code, ("%s:" % code) in mod or ("  %s:" % code) in mod)
    check("话术里不出现 HTTP 字样（那是技术细节）",
          not re.search(r'^\s*\d{3}:\s*"[^"]*\bHTTP\b', mod, re.M)
          and not re.search(r'return\s+h[^\n]*\bHTTP\b', mod),
          "只查会显示给用户的字符串（状态码表与返回值），注释里点名 HTTP 是可读性")
    check("说了“不是你操作的问题”这类免责话（500 场景）",
          "不是你操作的问题" in mod)
    check("给了可执行的下一步（重试/重开/缩小范围）",
          any(k in mod for k in ("再点一次", "重开程序", "缩小范围", "刷新")))


def main():
    print("=" * 66)
    print("错误话术：界面不许把裸技术码摆给用户（F6 第二批）")
    print("=" * 66)
    case_module()
    case_ui()
    case_counter()
    case_quality()
    print("-" * 66)
    print("PASS %d / FAIL %d / SKIP %d" % (len(PASS), len(FAIL), len(SKIP)))
    if FAIL:
        print("未通过：" + "；".join(FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
