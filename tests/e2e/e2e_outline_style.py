# -*- coding: utf-8 -*-
"""大纲页（OutlineView）+ 文风页（StylePanel）的真机验收（2026-12-01）。

## 为什么要有它

这两块面板是全仓裸 `<button>` 存量最大的两块之一（OutlineView 31 处、
StylePanel 26 处），而它们**一个像样的套件都没有**：

- `ux` 只碰了 `.ov-multi` 那一小片（多方案抽屉），OutlineView 主视图
  （版本树 / 节点精修 / 趋势建议 / 结构树）完全没断言。
- StylePanel **零覆盖** —— 它有三个子页签（文风特征 / 章节节奏 / 同质化检测），
  一个都没验过。

按项目纪律「没覆盖的先补套件再迁」：先把这个套件写出来、跑绿，后续换基座
才有一道防线。否则 57 个按钮一起换，出问题只能靠人肉点。

## 反证（已实测，不是声称）

写完先证它能红，否则判据是装饰：
- 摘掉 `:class="{ on: ... }"` 里的 `on` 类名 → **B3 红**
- 给「保存」按钮注 `h-[28px]` → **B5 红**（`[30,30,30,28,30,...]`）
  注：这条第一次打不红 —— 因为几何只在默认页签取样。改成**逐页签**量之后才红。
  「三个页签渲染的是不同卡片」这类事，不逐页签验等于没验。

## 它钉什么（都是换基座会静默弄坏的东西）

1. **子页签切换真的生效**：StylePanel 三个页签各自渲染不同卡片，`.tabs-sub
   button.on` 必须跟着走（`:class="{ on: ... }"` 是类名钩子，不是纯样式）。
2. **按钮几何 30px**：`.mini` 与 `UiButton` 同档，混进 28px 的 `sm` 会让
   同一行输入框与按钮差 2px。
3. **定位钩子不丢**：`.ov-wrap` / `.ov-body` / `.ov-issues` / `.tabs-sub` /
   `.ref-*` / `.dec-*`。
4. **没有 pageerror**：这三块都是大组件，setup 里少一个 import 就整块白屏
   （2026-12-01 刚在 ParagraphRefinePanel 上踩过：`watch` 没导入，
   潜伏近一个月，就是因为没有套件碰它）。

用法：
    cd console && npm run build
    python tests/e2e/run_all.py --only outline-style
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


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:300]) if detail else ""))


def box(loc):
    return loc.first.bounding_box() if loc.count() else None


def heights(loc, limit=8):
    out = []
    for i in range(min(loc.count(), limit)):
        b = loc.nth(i).bounding_box()
        if b:
            out.append(round(b["height"], 1))
    return out


def all_is(hs, want):
    return bool(hs) and all(abs(h - want) <= 0.5 for h in hs)


def goto_tab(page, name):
    page.locator("nav.tabs button", has_text=name).first.click()
    page.wait_for_timeout(1500)


def main():
    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1440, "height": 1100})
        ctx.add_init_script("window.__NF_API_BASE__ = %s;" % json.dumps(MOCK_API))
        ctx.add_init_script(PRELOAD_SHIM_JS)
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(SITE, wait_until="domcontentloaded")
        page.wait_for_timeout(2500)
        settle_disclaimer(page, require_first_run=False)

        # ================================================= A · 大纲页（OutlineView）
        print("\n[A] 大纲页（OutlineView）")
        goto_tab(page, "大纲")
        wrap = page.locator(".ov-wrap").first
        check("A1 大纲页渲染（.ov-wrap 钩子）", wrap.count() == 1, wrap.count())
        if wrap.count():
            body = page.locator(".ov-body").first
            check("A2 主体容器 .ov-body 在场", body.count() == 1, body.count())
            # 工具栏一行按钮：全 30px 且 border 是 solid
            btns = wrap.locator("button")
            hs = heights(btns, 8)
            check("A3 大纲页按钮全为 30px（无 28px 的 sm 混入）",
                  all_is(hs, 30), hs)
            st = btns.first.evaluate("el => getComputedStyle(el).borderTopStyle") \
                if btns.count() else None
            check("A4 按钮 border-style 是 solid（不是 UA 的 outset）",
                  st == "solid", st)
            # 版本树 / 结构视图至少有一块渲染出来
            txt = wrap.inner_text()
            check("A5 内容不是空壳（有大纲相关字样）",
                  any(k in txt for k in ("大纲", "版本", "趋势", "结构", "节点")), txt[:160])
            shot(page, "OS_outline")

        # ================================================= B · 文风页（StylePanel）
        print("\n[B] 文风页（StylePanel）")
        goto_tab(page, "文风")
        sp = page.locator(".style-panel").first
        check("B1 文风面板渲染（.style-panel 钩子）", sp.count() == 1, sp.count())
        if sp.count():
            subs = sp.locator(".tabs-sub button")
            names = [" ".join((subs.nth(i).text_content() or "").split())
                     for i in range(subs.count())]
            check("B2 三个子页签都在（文风特征 / 章节节奏 / 同质化检测）",
                  all(any(n in x for x in names) for n in ("文风特征", "章节节奏", "同质化检测")),
                  names)

            # 逐页签：点下去要真的换内容，且选中态类名 on 跟着走
            for label, expect_kw in (("文风特征", "文风规格"),
                                     ("章节节奏", "章节节奏"),
                                     ("同质化检测", "")):
                tab = sp.locator(".tabs-sub button").filter(has_text=label)
                if not tab.count():
                    check("B3-%s 子页签可点" % label, False, "找不到按钮")
                    continue
                tab.first.click()
                page.wait_for_timeout(900)
                # `:class="{ on: sub === '...' }"` —— on 是既有 e2e 的选中态钩子，
                # 换基座时如果只留工具类，这个类名会静默消失（第二批判过）。
                on_cnt = sp.locator(".tabs-sub button.on").count()
                check("B3-%s 点下去之后选中态 .on 唯一" % label, on_cnt == 1, on_cnt)
                if expect_kw:
                    body = sp.inner_text()
                    check("B4-%s 内容真的换了（出现「%s」）"
                          % (label, expect_kw), expect_kw in body, body[:160])
                # 几何**必须逐页签量**：三个页签渲染的是不同卡片，只量默认那个
                # 等于另外两个没验（2026-12-01 实测：给「保存」注 28px 打不红）。
                pbtns = sp.locator("button")
                phs = heights(pbtns, 10)
                check("B5-%s 页内按钮全为 30px" % label, all_is(phs, 30), phs)
                pst = pbtns.first.evaluate(
                    "el => getComputedStyle(el).borderTopStyle") if pbtns.count() else None
                check("B6-%s 页内按钮 border-style 是 solid" % label,
                      pst == "solid", pst)
                shot(page, "OS_style_%s" % label)

            # 静态钩子清单：这几个前缀是既有/未来用例的锚点，换基座不许丢
            src = (Path(__file__).resolve().parents[2] / "console" / "src"
                   / "StylePanel.vue").read_text(encoding="utf-8", errors="replace")
            missing = [p for p in ("ref-", "dec-", "art-", "meter-", "stat-")
                       if p not in src]
            check("B7 StylePanel 的定位钩子前缀都在（ref/dec/art/meter/stat）",
                  not missing, missing)

        # ================================================= C · 全局
        print("\n[C] 全局")
        fatal = [e for e in errors if "favicon" not in e.lower()]
        check("C1 全程没有 pageerror", not fatal, fatal[:3])
        browser.close()

    print("\n" + "=" * 62)
    print("合计: %d 通过 / %d 失败" % (len(PASS), len(FAIL)))
    if FAIL:
        print("失败项: " + "、".join(FAIL))
    print("=" * 62)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
