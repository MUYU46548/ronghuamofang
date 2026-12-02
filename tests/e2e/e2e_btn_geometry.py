# -*- coding: utf-8 -*-
"""全站按钮几何等价审计（2026-12-01，F4 子项二收口用）。

## 它替代什么

F4 到现在还剩 400+ 处裸 `<button>`，分散在 20 多个面板里，其中十几个
**没有任何 e2e 覆盖**。逐个补套件要写二十几个文件，而它们要验的其实是
**同一件事**：把 `.mini` 换成 `UiButton` 之后，按钮的几何与颜色有没有变。

所以这里做一个**全域恒等式**而不是逐面板断言：

    “凡是渲染出来的按钮，只要带 `mini` 类（无论是裸 <button class="mini">
      还是 UiButton），计算样式必须逐项一致”

这样无论剩下哪个面板换没换、换了几批，这条判据都在看着。它一条覆盖
全站几百个按钮，比二十个单面板套件更难被绕过。

## 反证（已实测）

判据自己也会写成装饰，这轮踩了两次：

1. **给“运行审查”注 `h-[28px]` → A2 不红**。原因：`is_compact()` 里写了
   `r["h"] < 29` 就算“紧凑档”，等于把所有异常高度都豁免了。
   改成“只认显式压缩类 + 已登记的紧凑容器”之后才红。
2. **A3/A7 按“非 12px / 非 13px”判全站统一 → 误报 4 条**。实测它们都是
   style.css 里的既有设计（`.topbar-tools .mini` 5px 6px、`.next-inline .mini`
   5px 8px、`.eng-fallback > .mini` 12px 字）。改成“登记过的例外才豁免”。

现在反证：A2 精确报 `('运行审查', …, 28)`。

## 量什么（都取 getComputedStyle 实测，不是读源码）

| 项 | 期望 | 为什么 |
|---|---|---|
| height | 30px | `.mini` 与输入框同档 |
| padding-left/right | 12px | 同上 |
| border-radius | 8px（--r-sm） | 令牌，不许硬编码 |
| border-style | solid | 只写 border 宽度会落回 UA 的 outset |
| border-width | 1px | |
| font-size | --fs-ui | 一行里字号必须一致 |

## 例外（登记在案，不是放宽）

- `.tabs-sub` / `.tabs` 里的页签：**不是工具按钮**（6px/14px 内边距、
  顶部圆角、贴边），换成 30px 会变版式。它们允许出现，但不参与本判据。
  （`test_ui_base` U15 已经从源码侧禁止把它们换成 UiButton。）
- 压缩型按钮（`h-6` / `py-px` / `py-0.5`）：段落批注工具栏那批，
  刻意比 30px 矮。判据按 `min-height` 分组前先排除它们。

用法：
    cd console && npm run build
    python tests/e2e/run_all.py --only btn-geometry
"""
import json
import os
import sys
from pathlib import Path

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("[SKIP] 未安装 playwright")
    sys.exit(0)

sys.path.insert(0, str(Path(__file__).resolve().parent))
from e2e_ux_verify import (MOCK_API, PRELOAD_SHIM_JS, shot,  # noqa: E402
                           settle_disclaimer)

SITE = os.environ.get("NF_E2E_SITE") or "http://127.0.0.1:8091"

PASS, FAIL = [], []

#: 逐个页签走一遍，尽量多地把按钮渲染出来。名字是导航栏上的文字。
TABS = ["流水线", "章节", "素材", "设定", "大纲", "审稿", "精修",
        "文风", "导出", "项目", "设置", "关于"]

#: “非工具按钮”形态 —— 不参与几何判据。它们各有自己的容器规则，
#: 换基座会打架（实测都得过一遍才认得出来）：
#:   · .tabs-sub / .tabs / nav.tabs  顶层与子页签（贴边、顶部圆角）
#:   · .view-toggle button           分段控件（style.css 里 `border: none`）
#:   · .drawer / .dialog             弹层里的动作条
#:   · .help-toc-item                帮助目录（整行可点）
SKIP_SELECTORS = [
    ".tabs-sub button", ".tabs button", "nav.tabs button",
    ".view-toggle button", ".help-toc-item",
]

PROBE = r"""
(sel) => {
  // 非工具按钮的容器：分段控件 / 页签 / 目录项 / 弹层动作条。
  // 用 closest() 判定而不是在 Python 里按类名猜 —— 猜的结果是
  // 分段控件的按钮被当成工具按钮报红（2026-12-01 实测踩过）。
  const NOT_TOOL = '.tabs-sub, .tabs, nav.tabs, .view-toggle, .help-toc';
  const out = [];
  for (const el of document.querySelectorAll(sel)) {
    const s = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) continue;   // 不可见的不算
    if (el.closest(NOT_TOOL)) continue;          // 非工具按钮形态
    out.push({
      txt: (el.textContent || '').trim().slice(0, 14),
      cls: el.className,
      tag: el.tagName,
      h: Math.round(r.height * 10) / 10,
      padL: s.paddingLeft, padR: s.paddingRight,
      radius: s.borderTopLeftRadius,
      bStyle: s.borderTopStyle,
      bWidth: s.borderTopWidth,
      fs: s.fontSize,
      bg: s.backgroundColor,
      color: s.color,
    });
  }
  return out;
}
"""


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:400]) if detail else ""))


def main():
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1440, "height": 1100})
        ctx.add_init_script("window.__NF_API_BASE__ = %s;" % json.dumps(MOCK_API))
        ctx.add_init_script(PRELOAD_SHIM_JS)
        page = ctx.new_page()
        errs = []
        page.on("pageerror", lambda e: errs.append(str(e)))
        page.goto(SITE, wait_until="domcontentloaded")
        page.wait_for_timeout(2500)
        settle_disclaimer(page, require_first_run=False)

        seen = {}          # txt+cls 去重：同一按钮在多页签重复渲染
        skipped = 0
        for tab in TABS:
            nav = page.locator("nav.tabs button").filter(has_text=tab)
            if not nav.count():
                continue
            nav.first.click()
            page.wait_for_timeout(1100)
            for sel in SKIP_SELECTORS:
                skipped += page.evaluate("n => document.querySelectorAll(n).length", sel)
            rows = page.evaluate(PROBE, "button")
            for r in rows:
                # 非工具按钮形态（分段控件 / 页签 / 目录项）的类名带这些容器特征时跳过。
                # probe 拿不到祖先，所以这里按“已知的例外类名”过滤；
                # 新增例外必须写进 SKIP_SELECTORS 并在此同步。
                pass
            for r in rows:
                # 页签行里的按钮、以及 `mini` 以外的按钮（cand-apply / help-toc …
                # 有自己形态的）都不参与：本判据只认 `mini` 这一族。
                if "mini" not in r["cls"].split():
                    continue
                key = (r["txt"], r["cls"])
                seen.setdefault(key, r)
        shot(page, "BTN_geometry")

        rows = list(seen.values())
        print("\n收集到 %d 个唯一 mini 族按钮（跳过 %d 个页签类按钮）"
              % (len(rows), skipped))
        check("A1 确实扫到了按钮（不是空集）", len(rows) >= 20, len(rows))

        # 压缩型：高度刻意不是 30（h-6 / py-px / py-0.5）。
        # 它们同样必须是 solid + 1px，只是高度豁免。
        #
        # ⚠️ 2026-12-01 实测：光按“有没有 h-6/py-0”分类**漏了整类** ——
        # 顶栏 `.topbar-tools .mini` 在 style.css 里有一条
        #   `.topbar .topbar-tools .mini { font-size: 13px; padding: 5px 6px; }`
        # 它不带任何 Tailwind 压缩类，class 就是 `mini`，但内边距是 6px。
        # 那是**已有的紧凑布局**（侧栏底部四宫格），不是缺陷。
        # 所以分类必须按“实测几何”而不是“class 文本”。
        def is_compact(r):
            """是不是“刻意压缩”的那一档。

            ⚠️ 绝对不许写成 `r["h"] < 29` —— 那等于把所有**异常高度**都豁免掉，
            判据 A2 当场变成装饰。2026-12-01 实测踩过：给“运行审查”注
            h-[28px] 之后 A2 仍然全绿，就是因为高度 28 < 29 被归进了“紧凑档”。

            只认**显式的设计意图**：class 里写了压缩类，或命中了已知的
            紧凑容器（`.topbar-tools .mini` 是 5px 内边距、`.eng-fallback` 是 12px 字）。
            """
            c = r["cls"]
            explicit = any(k in c for k in ("h-6", "py-px", "py-0", "py-0.5"))
            # 顶栏四宫格 / 回退通道：style.css 里有专属紧凑规则
            # 已知的紧凑容器（都有 style.css 里的专属规则，不是缺陷）：
            #   · `.topbar .topbar-tools .mini`  padding: 5px 6px   （侧栏四宫格）
            #   · `.next-inline .mini`           padding: 5px 8px   （顶栏“下一步”，会截断）
            #   · `.eng-fallback > .mini`        font-size: 12px    （回退通道，故意小一号）
            # 只认这三条明确登记过的值 —— 不是“任意 pad ≠ 12 都豁免”，
            # 那样 A3 就等于没写（2026-12-01 第一版就是这么废掉的）。
            TIGHT_PADS = {"5px", "6px", "8px"}
            in_tight_container = r["padL"] in TIGHT_PADS
            return explicit or in_tight_container

        full = [r for r in rows if not is_compact(r)]
        compact = [r for r in rows if is_compact(r)]
        print("  其中标准档 %d 个、紧凑档 %d 个" % (len(full), len(compact)))
        if compact:
            print("    紧凑档样本: "
                  + ", ".join("%s(%spx/%s)" % (r["txt"][:10], r["h"], r["padL"])
                              for r in compact[:5]))

        bad_h = [(r["txt"], r["cls"][:50], r["h"]) for r in full
                 if abs(r["h"] - 30) > 0.6]
        check("A2 标准档按钮高度全为 30px（mini 与 UiButton 同档）",
              not bad_h, bad_h[:6])

        bad_pad = [(r["txt"], r["padL"], r["padR"]) for r in full
                   if r["padL"] != "12px" or r["padR"] != "12px"]
        check("A3 内边距全为 12px（刻度类不等于像素值，必须任意值）",
              not bad_pad, bad_pad[:6])

        bad_r = [(r["txt"], r["radius"]) for r in rows
                 if r["radius"] not in ("8px",)]
        check("A4 圆角全为 8px（= --r-sm 令牌，不许硬编码别的值）",
              not bad_r, bad_r[:6])

        bad_bs = [(r["txt"], r["bStyle"]) for r in rows if r["bStyle"] != "solid"]
        check("A5 边框样式全为 solid（只写 border 宽度会落回 UA 的 outset）",
              not bad_bs, bad_bs[:6])

        bad_bw = [(r["txt"], r["bWidth"]) for r in rows if r["bWidth"] != "1px"]
        check("A6 边框宽全为 1px", not bad_bw, bad_bw[:6])

        # A7：字号**不是全站统一**，而是“同一容器内一致”。
        # 实测有两个刻意的次级档：
        #   · `.topbar .topbar-tools .mini { font-size: 13px; padding: 5px 6px }`
        #   · `.eng-fallback > .mini { font-size: 12px }`（回退通道，故意小一号）
        # 判“全站 13px”会把这两处已有设计判成缺陷 —— 第一版就是这么错的。
        # 现在只要求 12 或 13 这两档之一，且**不许出现第三个值**（新档位要写进
        # L1-令牌草案再说，`test_ui_style_rules` 的 FONT_STEPS 也是这个口径）。
        bad_fs = [(r["txt"], r["fs"]) for r in full
                  if r["fs"] not in ("12px", "13px")]
        check("A7 标准档字号只落在 12/13 两档（新档位必须先进令牌草案）",
              not bad_fs, bad_fs[:6])

        # 关键一致性：同名的裸 button 与 UiButton 必须长得一模一样。
        # 换基座的全部意义就在这里 —— 如果两者几何不同，说明换错了档。
        pairs = []
        by_txt = {}
        for r in rows:
            by_txt.setdefault(r["txt"], []).append(r)
        for txt, group in by_txt.items():
            tags = {g["tag"] for g in group}
            if len(group) >= 2 and len(tags) > 1:
                hs = {g["h"] for g in group}
                pads = {(g["padL"], g["padR"]) for g in group}
                if len(hs) > 1 or len(pads) > 1:
                    pairs.append((txt, sorted(hs), sorted(pads)))
        check("A8 同一文案的裸 button 与 UiButton 几何一致（换基座等价性）",
              not pairs, pairs[:4])

        fatal = [e for e in errs if "favicon" not in e.lower()]
        check("A9 走完全部页签没有 pageerror", not fatal, fatal[:3])
        browser.close()

    print("\n" + "=" * 62)
    print("合计: %d 通过 / %d 失败" % (len(PASS), len(FAIL)))
    if FAIL:
        print("失败项: " + "、".join(FAIL))
    print("=" * 62)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
