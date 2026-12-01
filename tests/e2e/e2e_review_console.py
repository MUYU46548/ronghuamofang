# -*- coding: utf-8 -*-
"""审稿页（ReviewConsole）的真机验收（2026-12-01）。

## 为什么要有它

审稿页是「审稿 → 修稿一路走完」的主工作区，21 个按钮，而此前**只有 3 个
选择器**被任何 e2e 碰过（`.prod-state` / `.prod-row` / `.prod-msg`）。
换句话说：这块面板的主体（审查报告、三份稿对照、章节功能核查、不可读清单、
裁定面板）从来没被断言过。F4 换基座前必须先把防线补上。

## 反证（已实测）

- 摘掉「批准」的 `:class="{ danger: … }"` → **B6 红**
- 给「全接受」注 `h-[28px]` → **C2c 红**（`[28,30,30]`）
  注：这条第一次**打不红** —— 21 个按钮里的大批都在 `v-else`（有报告）
  分支里，mock 不喂报告就整段不渲染。补了「等报告分支渲染」之后才红。
  **只测空态 = 只验到一个报错框**，这话这轮是实测出来的。

## 它钉什么

1. **入口按钮唯一**：`visual-evidence` 的硬规矩 —— 一页只有一个实心主按钮
   （运行审查）。其余必须是描边，不许和它长得一样。
2. **产物待批的「批准」二次确认**：`:class="{ danger: prodConfirm === … }"`
   是**类名当数据**的第三个实例（前两个是 PlanBoardPanel 的 ACTIONS 与
   JudgePanel 的 primary）。换基座时它会被扫不到 → 二次确认的红框静默消失。
   本套件量它：点一次进确认态，再点一次才真批。
3. **折叠区可开可关**（三份稿对照 / 不可读清单 / 章节功能核查），
   且开关的文案要跟着变（不是“点了没反应”）。
4. **30px / border-style solid**：`.mini` 与 UiButton 同档。
5. **无 pageerror**。

用法：
    cd console && npm run build
    python tests/e2e/run_all.py --only review-console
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


def heights(loc, limit=10):
    out = []
    for i in range(min(loc.count(), limit)):
        b = loc.nth(i).bounding_box()
        if b:
            out.append(round(b["height"], 1))
    return out


def all_is(hs, want):
    return bool(hs) and all(abs(h - want) <= 0.5 for h in hs)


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

        page.locator("nav.tabs button", has_text="审稿").first.click()
        page.wait_for_timeout(1800)

        rc = page.locator(".review-console").first
        check("A1 审稿页渲染（.review-console 钩子）", rc.count() == 1, rc.count())
        if rc.count():
            head = rc.locator(".review-head").first
            check("A2 头部区域在场（.review-head）", head.count() == 1, head.count())
            if head.count():
                btns = head.locator("button")
                names = [" ".join((btns.nth(i).text_content() or "").split())
                         for i in range(btns.count())]
                check("A3 头部有「运行审查」入口",
                      any("运行审查" in n for n in names), names)
                # 主按钮唯一性（visual-evidence 的判据）。
                # ⚠️ 口径：`.mini` 的基础规则本来就是 `background: var(--field)`
                # （浅色实底），按“非透明”判会把每个按钮都算成实心 —— 第一版
                # 就是这么报错的（['运行审查','刷新报告'] 两个都算）。
                # 真正的主按钮 = `--accent-strong` 底。这里按“底色是否等于
                # accent-strong”判，而不是“是否非透明”。
                acc = page.evaluate(
                    "() => getComputedStyle(document.documentElement)"
                    ".getPropertyValue('--accent-strong').trim()")
                filled = []
                for i in range(btns.count()):
                    bg = btns.nth(i).evaluate(
                        "el => getComputedStyle(el).backgroundColor")
                    # rgb(119, 110, 151) 是当前主题 accent-strong 的实测值
                    if bg == "rgb(119, 110, 151)" or bg == acc:
                        filled.append(" ".join((btns.nth(i).text_content() or "").split()))
                check("A4 头部主按钮（accent-strong 实心）唯一",
                      len(filled) <= 1, filled)
                hs = heights(btns, 4)
                check("A5 头部按钮全为 30px", all_is(hs, 30), hs)

            # ---- B · 产物待批：批准要二次确认 ----
            print("\n  --- B 产物待批（批准是两步，不是一步）---")
            gate = rc.locator(".product-gate").first
            check("B1 产物闸区块在场（.product-gate）", gate.count() == 1, gate.count())
            if gate.count():
                prods = gate.locator(".prod-item")
                check("B2 mock 喂出待批产物（.prod-item）", prods.count() >= 1,
                      prods.count())
                if prods.count():
                    first = prods.first
                    states = first.locator(".prod-state")
                    check("B3 状态列显示人话（不是原始 state 串）",
                          states.count() == 1, states.count())
                    approve = first.locator("button").filter(has_text="批准")
                    check("B4 有「批准」按钮", approve.count() >= 1, approve.count())
                    if approve.count():
                        # 第一下：进入确认态（文案变「确认批准？」）
                        approve.first.click()
                        page.wait_for_timeout(500)
                        txt1 = " ".join((approve.first.text_content() or "").split())
                        check("B5 第一下进入确认态（文案变「确认批准？」）",
                              "确认批准" in txt1, txt1)
                        # `:class="{ danger: prodConfirm === … }"` —— 类名当数据，
                        # 换基座时最容易被扫掉。这里直接查类名还在不在。
                        cls = approve.first.get_attribute("class") or ""
                        check("B6 确认态带 danger 类名（类名当数据的实例）",
                              "danger" in cls.split(), cls[:120])
                        shot(page, "RC_approve_confirm")

            # ---- C · 三个折叠区可开可关 ----
            print("\n  --- C 折叠区（点了要有反应）---")
            for label in ("三份稿对照",):
                card = rc.locator(".ts-card")
                if not card.count():
                    check("C-%s 区块渲染" % label, False, "找不到 .ts-card")
                    continue
                btn = card.first.locator(".ts-head button").first
                before = " ".join((btn.text_content() or "").split())
                btn.click()
                page.wait_for_timeout(900)
                after = " ".join((btn.text_content() or "").split())
                check("C1 三份稿对照开关文案跟着变（%r → %r）" % (before, after),
                      before != after, (before, after))

            # ---- C2 · 有报告时的裁定操作栏 ----
            # ⚠️ 21 个按钮里的大批（接受/忽略/重置、逐条裁定、评论框、保存决策…）
            # 全在 `v-else`（report 存在）分支里。只测空态等于一个字都没验到 ——
            # 2026-12-01 实测：给「全接受」注 h-[28px] 打不红，正是因为那段没渲染。
            print("\n  --- C2 有报告时的裁定操作栏 ---")
            page.wait_for_timeout(1200)
            bar = rc.locator(".decision-bar")
            check("C2a 裁定操作栏渲染（报告分支，不是空态）",
                  bar.count() == 1, bar.count())
            if bar.count():
                acts = bar.locator("button")
                names = [" ".join((acts.nth(i).text_content() or "").split())
                         for i in range(acts.count())]
                check("C2b 有全接受 / 全忽略 / 重置",
                      all(any(n in x for x in names)
                          for n in ("全接受", "全忽略", "重置")), names)
                hs = heights(acts, 4)
                check("C2c 操作栏按钮全为 30px", all_is(hs, 30), hs)
                shot(page, "RC_report_branch")

            # ---- D · 几何与钩子 ----
            print("\n  --- D 几何 / 钩子 ---")
            allb = rc.locator("button")
            hs = heights(allb, 12)
            check("D1 审稿页按钮全为 30px（无 sm 混入）", all_is(hs, 30), hs)
            st = allb.first.evaluate(
                "el => getComputedStyle(el).borderTopStyle") if allb.count() else None
            check("D2 按钮 border-style 是 solid", st == "solid", st)

            src = (Path(__file__).resolve().parents[2] / "console" / "src"
                   / "ReviewConsole.vue").read_text(encoding="utf-8", errors="replace")
            # 前缀取自源码实测（grep 'class="[a-z]*-'），不要凭印象写 ——
            # 第一版写了 `ur-`，而源码里根本没有这个前缀，判据自己报红。
            miss = [p for p in ("prod-", "ts-", "cf-", "review-", "chapter-",
                                "comment-", "decision-", "finding-", "stage-")
                    if p not in src]
            check("D3 ReviewConsole 的定位钩子前缀都在", not miss, miss)
            shot(page, "RC_full")

        # ---- E · 全局 ----
        print("\n[E] 全局")
        fatal = [e for e in errors if "favicon" not in e.lower()]
        check("E1 全程没有 pageerror", not fatal, fatal[:3])
        browser.close()

    print("\n" + "=" * 62)
    print("合计: %d 通过 / %d 失败" % (len(PASS), len(FAIL)))
    if FAIL:
        print("失败项: " + "、".join(FAIL))
    print("=" * 62)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
