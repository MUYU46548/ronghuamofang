# -*- coding: utf-8 -*-
"""F3 12 栏栅格：静态判据（含反证）。

为什么需要这组用例：栅格是“页面级刻度”，一旦被人改回每页自己写
`grid-template-columns: 1.25fr 1fr` 这类硬编码，整套刻度就白建了 ——
这正是 `test_ui_unified.py` E1 治的那个病（“长回去”）的同一族。

判据分三类：
  G1 基座存在：`.grid12` 与 `.content > .span-*` 两套刻度都在
  G2 页面真在用：流水线页那一块用的是 span-7/span-5，不是 grid-2 硬编码
  G3 反证：把 span-7 改回 1.25fr 1fr 之后，G2 必须变红

用法：python tests/unit/test_f3_grid.py
"""
import io
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CSS = (ROOT / "console" / "src" / "style.css").read_text(encoding="utf-8")
APP = (ROOT / "console" / "src" / "App.vue").read_text(encoding="utf-8")

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  -> " + str(detail)[:200]) if detail else ""))


def has_grid12(src):
    """页面级栅格基座是否完整（12 档 span + :has 触发 + 断点）。"""
    need = [
        '.content { --grid-cols: 12;',
        'repeat(var(--grid-cols), minmax(0, 1fr))',
        '.content:has(> [class*="span-"])',
    ]
    return all(k in src for k in need) and src.count('--span:') >= 12


def has_inner_grid(src):
    """区块内部栅格（.grid12）是否完整。"""
    need = [
        '.grid12 {',
        'grid-template-columns: repeat(12, minmax(0, 1fr))',
        '.grid12 > [class*="span-"]',
        '@media (max-width: 979px)',
    ]
    return all(k in src for k in need)


def pipeline_uses_spans(src):
    """流水线那一块用的是 span-7/span-5 + grid12，而不是 grid-2 硬编码。"""
    i = src.find('data-f3="pipeline"')
    if i < 0:
        return False, "找不到 data-f3=pipeline 标记"
    # 容器那一行（data-f3 与 <section 同行）
    line_start = src.rfind("\n", 0, i) + 1
    line_end = src.find("\n", i)
    container = src[line_start:line_end]
    seg = src[i:i + 12000]
    has7 = 'class="card span-7"' in seg
    has5 = 'class="card span-5"' in seg
    # 容器必须是 grid12，且不能还是 grid-2
    container_ok = "grid12" in container and "grid-2" not in container
    return (has7 and has5 and container_ok), (
        "span-7=%s span-5=%s 容器=%s" % (has7, has5, container.strip()[:90]))


def main():
    print("=== F3 12 栏栅格：静态判据 ===")

    print("\n--- G1 基座 ---")
    check("G1a 页面级栅格基座完整（12 档 + :has 触发 + 断点）", has_grid12(CSS))
    check("G1b 区块内部栅格 .grid12 完整", has_inner_grid(CSS))
    check("G1c 没有 span-* 的页面不受影响（可选层设计）",
          'display: block' not in CSS.split(".grid12 {")[0][-600:]
          or '.content { position: relative' in CSS,
          "`.content` 自身未被改成 grid（只在 :has 命中时才 grid）")
    # 反向：`.content` 的原始块级声明必须还在（否则所有页面都被强行网格化）
    check("G1d `.content` 原始 display 未被强改为 grid",
          not re.search(r"^\.content \{[^}]*display:\s*grid", CSS, re.M),
          "见 style.css 的 .content 规则")

    print("\n--- G2 页面真的在用 ---")
    ok, why = pipeline_uses_spans(APP)
    check("G2a 流水线那一块用 span-7 : span-5", ok, why)
    check("G2b 那一块带 data-f3 标记（可被本用例稳定定位）",
          'data-f3="pipeline"' in APP)
    # 断点：窄屏单列
    check("G2c 窄屏（<980）全部单列",
          re.search(r"@media \(max-width: 979px\) \{[\s\S]{0,300}--span: 12", CSS)
          is not None)

    print("\n--- G3 反证：改回硬编码后必须变红 ---")
    tampered = APP.replace('class="card span-7"', 'class="card"', 1)
    ok2, why2 = pipeline_uses_spans(tampered)
    check("G3 把 span-7 去掉 → G2a 变红（判据真的在管这件事）",
          ok2 is False, why2)
    # 反向再验一次：把 grid-2 塞回去
    tampered2 = APP.replace('class="span-12 grid12"', 'class="grid-2"', 1)
    ok3, why3 = pipeline_uses_spans(tampered2)
    check("G3b 把容器改回 grid-2 → G2a 变红", ok3 is False, why3)

    print("\n" + "=" * 60)
    print("通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    if FAIL:
        print("未通过：" + "；".join(FAIL))
    print("=" * 60)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
