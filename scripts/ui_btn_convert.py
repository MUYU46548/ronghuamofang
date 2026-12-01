# -*- coding: utf-8 -*-
"""App.vue 的 <button> → <UiButton> 半自动转换（F4 子项二，2026-12-01）。

## 为什么是个脚本而不是逐处手改

`App.vue` 是 9000+ 行单文件、296 个裸 `<button>`。手工改 296 处必然漏。
但**也不能无脑全量替换** —— 前七批反复证明，换基座有四类必须人工判断的形态：

| 形态 | 例 | 为什么不能换 |
|---|---|---|
| 页签行 `.tabs-sub` / `.tabs` / `nav.tabs` | 顶层与子页签 | 贴边 + 顶部圆角，不是 30px 工具按钮（U15 已禁） |
| 分段控件 `.view-toggle` / 视图切换 | 列表/全文 | `style.css` 里有 `border: none` 专属规则 |
| 压缩型 `h-6` / `py-px` / `py-0.5` | 批注工具条 | 刻意比 30px 矮 |
| 浮层/自定义 `float-*` | 精修选中文段 | 有内联 position + 独立配色 |

所以脚本只做**可判定的那部分**（单行、`class="mini*"`、不带上述特征），
其余原样保留并在报告里列出来 —— 让人知道“剩下的是刻意留的，不是漏的”。

## 用法

    python scripts/ui_btn_convert.py --range 6416,7041 --dry-run   # 先看清单
    python scripts/ui_btn_convert.py --range 6416,7041 --write      # 写盘

行号是 1-indexed 的闭区间（`<section v-if="tab === ...">` 的边界）。
"""
import argparse
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from utils.console import ensure_utf8_stdout                      # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "console" / "src" / "App.vue"
IMPORT_LINE = 'import UiButton from "./components/ui/UiButton.vue";'

#: 前面这些容器里的按钮不是工具按钮（见模块 docstring 的表）
NOT_TOOL_ANCESTORS = (".tabs-sub", ".tabs", "nav.tabs", ".view-toggle", ".help-toc")

#: class 里带这些标记的按钮属于“压缩型”，高度刻意不是 30px
COMPACT_MARKS = ("h-6", "py-px", "py-0", "py-0.5")

#: 单行 <button ...>text</button>，且 class 以 mini 开头。
#:
#: ⚠️ `rest` 不能用 `[^>]*` —— 属性值里合法地含 `>`，实测踩过：
#:     :disabled="!factory || !(factory.match_count > 0) || facDlg.busy"
#: 用 `[^>]*` 会在 `match_count >` 处把标签截断，于是这个按钮**被静默漏掉**
#: （干跑清单里只看得到一条 `0) || facDlg.b` 的残片）。
#: 正确写法：属性区允许“引号内的任意字符”，只在引号外遇到 `>` 才收尾。
BTN_RE = re.compile(
    r'<button\s+'
    r'(?:v-if="[^"]*"\s+)?'
    r'class="(?:mini)[^"]*"'
    r'((?:\s+(?:[^>"\']|"[^"]*"|\'[^\']*\')*))'
    r'\s*>\s*(?P<inner>[^<]*?)\s*</button>'
)

#: `:class="{ primary: cond }"` / `:class="{ ghost: cond }"` —— 类名当数据
CLASS_OBJ_RE = re.compile(r':class="\{\s*(primary|ghost|danger|on)\s*:\s*([^}]+?)\s*\}"')


def variant_for(cls_extra):
    """`class="mini primary"` → `variant="primary"`。"""
    toks = cls_extra.split()
    for k, v in (("primary", "primary"), ("ghost", "ghost"),
                 ("danger", "danger-ghost"), ("on", "on")):
        if k in toks:
            return 'variant="%s" ' % v
    return ""


def convert(text, lo, hi):
    """只转换第 lo..hi 行（1-indexed 闭区间）。返回 (新文本, 换了[], 留下[])。"""
    lines = text.split("\n")
    # 逐行扫描：先按“行区间”圈定，再用整段正则替换
    head = "\n".join(lines[:lo - 1])
    body = "\n".join(lines[lo - 1:hi])
    tail = "\n".join(lines[hi:])

    changed, kept = [], []

    def repl(m):
        raw = m.group(0)
        vif_m = re.search(r'v-if="([^"]*)"', raw)
        cls_m = re.search(r'class="(mini[^"]*)"', raw)
        vif, cls = (vif_m.group(1) if vif_m else None,
                    cls_m.group(1) if cls_m else "mini")
        inner = m.group("inner")
        # rest = 去掉 v-if/class 之后的属性串，交给下游判断压缩型/自定义类/动态 variant
        rest = raw[len("<button"):raw.index(">")]
        rest = re.sub(r'\s*v-if="[^"]*"', "", rest)
        rest = re.sub(r'\s*class="mini[^"]*"', "", rest)
        extra = cls[len("mini"):].strip()
        tag = inner.strip()[:14] or "(空文字)"

        # ① 压缩型
        if any(k in rest for k in COMPACT_MARKS) or any(k in extra for k in COMPACT_MARKS):
            kept.append((tag, "压缩型（h-6/py-*）"))
            return m.group(0)
        # ② class 里有非语义的多余类（自定义形态）
        unknown = [t for t in extra.split() if t not in
                   ("primary", "ghost", "danger", "on")]
        if unknown:
            kept.append((tag, "自定义类 " + " ".join(unknown)))
            return m.group(0)
        vif_attr = ('v-if="%s" ' % vif) if vif else ""
        # ③ `:class="{ primary: cond }"` → 动态 variant
        obj = CLASS_OBJ_RE.search(rest)
        if obj:
            semi, cond = obj.group(1), obj.group(2).strip()
            semi_variant = {"primary": "primary", "ghost": "ghost",
                            "danger": "danger-ghost", "on": "on"}[semi]
            dyn = ':variant="(%s) ? \'%s\' : \'default\'"' % (cond, semi_variant)
            rest2 = rest[:obj.start()] + dyn + rest[obj.end():]
            merged = re.sub(r'^\s*class="mini[^"]*"', "", rest2)
            changed.append((tag, "%s → 动态 variant" % semi))
            return "<UiButton " + vif_attr + merged + ">" + inner + "</UiButton>"
        # ④ 普通：class 语义 → variant
        merged = re.sub(r'^\s*class="mini[^"]*"', "", rest)
        changed.append((tag, extra or "default"))
        return ("<UiButton " + vif_attr + variant_for(extra) + merged
                + ">" + inner + "</UiButton>")

    new_body = BTN_RE.sub(repl, body)
    return head + "\n" + new_body + "\n" + tail, changed, kept


def main():
    ensure_utf8_stdout()
    ap = argparse.ArgumentParser(description="App.vue 的 <button> → <UiButton>")
    ap.add_argument("--range", required=True, help="起,止（1-indexed 闭区间）")
    ap.add_argument("--write", action="store_true", help="写盘（默认干跑）")
    a = ap.parse_args()

    lo, hi = (int(x) for x in a.range.split(","))
    text = SRC.read_text(encoding="utf-8")
    new, changed, kept = convert(text, lo, hi)

    print("区间 %d..%d" % (lo, hi))
    print("可替换 %d 处：" % len(changed))
    for tag, why in changed:
        print("   ✓ %-16s %s" % (tag, why))
    print("刻意保留 %d 处：" % len(kept))
    for tag, why in kept:
        print("   · %-16s %s" % (tag, why))

    if not a.write:
        print("\n（干跑，未写盘。确认后加 --write）")
        return 0

    if IMPORT_LINE not in new:
        m = re.search(r'^import .* from ["\']\./.*["\'];$', new, re.M)
        if not m:
            print("✗ 找不到插入 import 的位置")
            return 1
        new = new.replace(m.group(0), m.group(0) + "\n" + IMPORT_LINE, 1)

    bak = SRC.with_suffix(".vue.bak_btn")
    shutil.copy2(SRC, bak)
    SRC.write_text(new, encoding="utf-8")
    print("\n已写盘（备份 %s）" % bak.name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
