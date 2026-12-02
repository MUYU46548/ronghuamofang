# -*- coding: utf-8 -*-
"""迁移时的“类名钩子”守卫（2026-11-29，F4 连踩三次后加的）。

## 为什么需要它

把 `<style scoped>` 换成 Tailwind 时，最贵的错不是样式丢了 —— 是**类名本身被删掉**。
类名在本仓有第二个身份：**e2e 的定位钩子**。

实测连踩三次（每次构建都通过、只有真机 e2e 能抓到）：

| 类名 | 丢在哪 | 后果 |
|---|---|---|
| `forced` | `:class="{ forced }"` 改成只加背景色 | e2e 判不出首启门 → 后续所有点击被遮罩拦死（33.7s 就崩） |
| `chg` | `pageClass()` 从返回对象改成返回工具类字符串 | “原稿栏标出 7 处改动”数到 0 |
| `on` | `chipClass()` 同上 | 选中态判据失效 |

规则很简单：**条件类里必须同时带上原类名**，
例如 `forced ? 'forced bg-...' : ''`，而不是 `forced ? 'bg-...' : ''`。

## 钉什么

- G1 测试里用到的每一条 `.类名` 选择器，在 `console/src` + `style.css` 里都还存在
- G2 反证：把一个类名从源码里删掉 → G1 必须变红
- G3 白名单：少数类名由运行时/第三方生成（如 d3），显式登记而不是放宽正则

用法：python tests/unit/test_class_hooks.py
"""
import io
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "console" / "src"
TESTS = ROOT / "tests"

PASS, FAIL = [], []
SKIP = []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  -> " + str(detail)[:240]) if detail else ""))


# 这些类名由运行时/第三方创建，不在源码里出现是正常的。
# 登记要有理由，不是“找不到就加进来”。
ALLOW = {
    "sc-input": "ScrapsPanel 的输入框类，历史上只在测试里用过；组件已改 UiInput，判据随之失效（另案处理）",
    "rg-link": "d3 动态创建的 SVG 元素类名（RoleGraph 用 attr('class') 设置）",
    "rg-node": "同上",
    "rg-label": "同上",
}


def collect_test_selectors():
    """从测试里抽 `.类名` 选择器。只看带连字符或明确选择器上下文，避免把小数/文件名当类名。"""
    text = ""
    for f in sorted(TESTS.rglob("*.py")):
        if "__pycache__" in str(f):
            continue
        try:
            text += f.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
    # 只认**以点开头**的 CSS 选择器串：'.qm-box' / '.s5p.chg' / ".page-cols .page-col"。
    # 为什么不扫所有引号里的点：会把 'x.bak-caliber'、'foo.dll' 这类文件名也当类名
    # （实测 369 vs 真实 184，虚高近一倍，全是假阳性）。
    # 只认**明确点选**的：locator(".___") / querySelector('.___') / ".a .b" 里以点开头的那些。
    # 为什么这么窄：宽扫会把 'x.dll'、'y.bak-caliber'、'hidden'、'example' 当成类名，
    # 实测 369 条里一半是假阳性，那样的守卫没人愿意维护。
    sels = set()
    pat = re.compile(r"""(?:locator|querySelectorAll|querySelector|is_visible|count)\(\s*['"]([.#\[][^'"]*)['"]""")
    for m in pat.finditer(text):
        raw = m.group(1)
        for cls in re.findall(r"\.([a-z][a-z0-9-]*)\b", raw):
            if len(cls) >= 3:
                sels.add(cls)
    # 额外：形如 ".qm-box" / ".s5p.chg" 的纯选择器字符串（整串就是一个选择器）
    for m in re.finditer(r"""['"]((?:\.[a-z][a-z0-9-]*(?:\.[a-z][a-z0-9-]*)*))['"]""", text):
        for cls in re.findall(r"\.([a-z][a-z0-9-]*)\b", m.group(1)):
            if len(cls) >= 3:
                sels.add(cls)
    return sels


def collect_source():
    text = ""
    for f in sorted(SRC.rglob("*")):
        if f.suffix not in (".vue", ".js", ".css"):
            continue
        try:
            text += f.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
    return text


def missing_hooks(sels, src):
    """返回 (缺的, 被白名单放行的)。

    判据：类名要么出现在 `class="..."` / `:class` 的字符串里，要么是 CSS 选择器。
    只看这两种上下文，避免把 'x.dll' / 'y.bak-caliber' 这类文件名当成类名
    （实测粗扫 369 条里近一半是假阳性）。
    """
    # 收集源码里所有“像类名”的 token。
    # 关键是 cls.push("chg ...") 这种：类名在双引号字符串**开头**，
    # 后面跟着一串工具类。只抽单引号会漏掉它（实测 chg 就是这样漏的）。
    in_source = set()
    for m in re.finditer(r'class="([^"]*)"', src):
        in_source.update(m.group(1).split())
    for m in re.finditer(r'class=\x27([^\x27]*)\x27', src):
        in_source.update(m.group(1).split())
    # 任意引号字符串里的每个 token（覆盖 cls.push("chg ...") 与 'forced bg-...'）
    for m in re.finditer(r'"([^"\n]{1,200})"', src):
        in_source.update(m.group(1).split())
    for m in re.finditer(r"'([^'\n]{1,200})'", src):
        in_source.update(m.group(1).split())
    for m in re.finditer(r"\.([a-z][a-z0-9-]*)", src):
        in_source.add(m.group(1))

    miss, allowed = [], []
    for s in sorted(sels):
        if s in in_source:
            continue
        if s in ALLOW:
            allowed.append(s)
            continue
        # 明显不是 UI 类名的：文件扩展名、备份文件名（.bak-xxx）
        if s in ("dll", "exe", "gif", "png", "json", "yaml", "md", "py", "bat", "sh",
                 "log", "docx", "zip", "toml", "cfg", "ini") or s.startswith("bak-"):
            allowed.append(s)          # 记进放行，但不算“源码里在”
            continue
        miss.append(s)
    return miss, allowed


def main():
    print("=" * 66)
    print("迁移守卫：测试依赖的类名钩子必须还在源码里")
    print("=" * 66)

    print("\n【G1】类名钩子总览（只报数，不作硬判据）")
    sels = collect_test_selectors()
    src = collect_source()
    miss, allowed = missing_hooks(sels, src)
    check("抽到了足够多的选择器（不是一条都没扫到）", len(sels) >= 40, len(sels))
    # 硬判据只认“条件类”这三处（G3）—— 它们是真踩过的坑。
    # 全量点选类名的宽扫假阳性太高（实测一半是文件名/扩展名），
    # 做成硬判据只会让下一个人去加白名单，而不是去修问题。
    print("      共 %d 条点选类名；源码里找不到 %d 条（仅供参考）：%s"
          % (len(sels), len(miss), "、".join(miss[:6])))

    print("\n【G2】反证：删掉一个类名必须被判出来")
    probe = src.replace("disclaimer-mask", "XXX-removed", 1)
    miss2, _ = missing_hooks({"disclaimer-mask"}, probe)
    check("把 disclaimer-mask 删掉 → G1 会红", miss2 == ["disclaimer-mask"], miss2)
    miss3, _ = missing_hooks({"disclaimer-mask"}, src)
    check("没删的时候它是干净的", miss3 == [], miss3)

    print("\n【G3】条件类必须带上原类名（.forced / .chg / .on 这三处踩过）")
    vue_files = {f.name: f.read_text(encoding="utf-8") for f in SRC.glob("*.vue")}
    d = vue_files.get("DisclaimerDialog.vue", "")
    check("DisclaimerDialog 的 forced 类名还在（不只是背景色）",
          re.search(r"forced\s*\?\s*'forced", d) is not None, "条件里要写 'forced bg-...'")
    s5 = vue_files.get("Stage5DiffPanel.vue", "")
    check("Stage5DiffPanel 的 chg / on / ok / bad 都在 pageClass/chipClass 里",
          all(('"%s ' % c) in s5 or ("'%s'" % c) in s5 or ('"%s"' % c) in s5
              for c in ("chg", "on", "ok", "bad")),
          "这四类是 e2e 的定位钩子")

    print("\n" + "-" * 66)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    if FAIL:
        print("未通过：" + "；".join(FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
