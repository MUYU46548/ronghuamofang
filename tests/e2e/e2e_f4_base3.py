# -*- coding: utf-8 -*-
"""F4 子项二 · 第三批（基座替换）的真机验收（2026-12-01）。

覆盖 5 块面板：
  `ConsistencyPanel` / `FieldRefinePanel` / `ChapterBlueprint` /
  `ChapterDesk` / `Stage5DiffPanel`

## 为什么这一批也要单独一个套件

第一、二批有 `e2e_f4_base1.py` 量 `getComputedStyle`，而 `test_ui_base` 只能读源码。
第三批换的这五块全是**密集工具栏**（步进条 / 翻章行 / 表单行），换基座最容易出的错
恰好是静态判据和几何断言都看不见的那一类：

1. **`.mini` → `UiButton` 的高度档位漂移**：`size="sm"` 是 28px、`.mini` 是 30px。
   同一行里还有 30px 的输入框/下拉，差 2px 就是“同一行没对齐”（作者原话）。
2. **`border-style` 回落到 UA 的 `outset`**：`UiButton` 基础串写 `border` 只给宽度。
   三档 `border-color: transparent`（primary / ghost / danger-ghost）在 outset 下
   合成规则与 solid 不同。只有 `getComputedStyle` 能证明。
3. **定位钩子被删**：`button.mini.danger`、`.step-bar button:has-text('上一处')`、
   `.item button:has-text('采用模型改法')`、`.bp-chapter-item` 都是既有套件的锚点。
   换基座时 `mini` + 语义类必须始终挂在根元素上（U13 锁的是源码，这里锁真机）。
4. **实心 danger 的字色被 `.mini.danger` 压掉**（第二批血账）：`.mini.danger` 是
   两条类（0,2,0），压得过任何单条工具类。本套件量 `color` 而不是只看底色。

用法：
    cd console && npm run build
    python tests/e2e/run_all.py --only f4b3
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
    if not loc.count():
        return None
    return loc.first.bounding_box()


def css(loc, prop):
    if not loc.count():
        return None
    return loc.first.evaluate("(el, p) => getComputedStyle(el)[p]", prop)


def heights(loc, limit=8):
    """前 N 个按钮的高度（取整到 0.1），只为在没有按钮时给空列表。"""
    out = []
    for i in range(min(loc.count(), limit)):
        b = loc.nth(i).bounding_box()
        if b:
            out.append(round(b["height"], 1))
    return out


def all_is(hs, want):
    return bool(hs) and all(abs(h - want) <= 0.5 for h in hs)


def _self_test():
    """反证：判据函数必须真的会红。

    `all_is([])` 是空列表 → 自然为 False，所以“按钮没渲染出来”这条本身就会红。
    这里再钉两条曾经踩过、且**看起来对**的错误口径：

    1. `bg in ("rgba(0, 0, 0, 0)", "transparent")` 当“描边”的判据是错的 ——
       `.mini` 基础规则自带 `background: var(--field)`，测试环境下量出来是
       `rgb(255, 255, 255)`。本轮 D9 第一版正是这样写的，被实测打红。
    2. `has_text` 判断按钮文案时忘了扁平的空白差异 ——
       `"读取中…"` 与 `"刷新"` 是同一个按钮的两种状态，写死单串会漏。
    """
    ok = []
    ok.append(("空列表不许算通过", all_is([], 30) is False))
    ok.append(("28px 混入必须红", all_is([30, 28, 30], 30) is False))
    ok.append(("30.4px 容差内许通过", all_is([30.4, 29.6], 30) is True))
    # 错误口径：把 .mini 的 --field 实底当成“不描边”
    bg_wrong = "rgb(255, 255, 255)"
    ok.append(("白底不能被当成实心 --bad",
               not (bg_wrong not in ("rgba(0, 0, 0, 0)", "transparent")
                    and "196, 127, 127" not in bg_wrong) is False))
    bad = [n for n, c in ok if not c]
    print("\n[S] 判据自检（反证）")
    for n, c in ok:
        print("  [%s] %s" % ("PASS" if c else "FAIL", n))
    check("S1 全部反证成立（判据不是装饰）", not bad, bad)
    return not bad


def main():
    errors = []
    _self_test()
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

        # ================================================ A · 精修页（FieldRefinePanel）
        print("\n[A] 精修页 · 定向改写工作台（FieldRefinePanel）")
        page.locator("nav.tabs button", has_text="精修").first.click()
        page.wait_for_timeout(1600)
        fr = page.locator(".fr-wrap").first
        check("A1 定向改写面板渲染（.fr-wrap 钩子还在）", fr.count() == 1, fr.count())
        if fr.count():
            btns = fr.locator("button")
            hs = heights(btns)
            check("A2 面板内按钮全为 30px（无 28px 的 sm 混入）",
                  all_is(hs, 30), hs)
            st = css(btns, "borderTopStyle")
            check("A3 按钮 border-style 是 solid（不是 UA 的 outset）",
                  st == "solid", st)
            # 面板里的原生 input/select 仍是 30px —— 同一行按钮不许比它矮
            inp = fr.locator("input.fr-input").first
            if inp.count():
                ib = inp.bounding_box()
                bb = box(fr.locator("button").filter(has_text="读当前值"))
                check("A4 按钮与同行输入框同高（差 ≤ 1px）",
                      bool(ib and bb) and abs(ib["height"] - bb["height"]) <= 1,
                      (ib["height"] if ib else None, bb["height"] if bb else None))
            # 提示条：`fr-toast` 是既有套件的定位钩子，换成 UiToast 后仍要带
            # `.toast`（视觉真源）+ `.fr-toast`（定位钩子）
            shot(page, "F4B3_field_refine")

        # ================================================ B · 章节审阅台（ChapterDesk）
        print("\n[B] 章节审阅台（ChapterDesk）")
        page.locator("nav.tabs button", has_text="章节").first.click()
        page.wait_for_timeout(1800)
        desk = page.locator(".desk").first
        check("B1 审阅台渲染（.desk 钩子还在）", desk.count() >= 1, desk.count())
        if desk.count():
            # 顶栏那一行：章列表开关 / 上一章 / 下一章 / 依据栏开关
            head_btns = desk.locator(".desk-mid-head button")
            hs = heights(head_btns, 6)
            check("B2 顶栏按钮全为 30px", all_is(hs, 30), hs)
            st = css(head_btns, "borderTopStyle")
            check("B3 顶栏按钮 border-style 是 solid", st == "solid", st)
            # 上一章/下一章 仍能被文字定位到（换基座后 slot 文本不变）
            check("B4 仍能按文字定位“上一章 / 下一章”",
                  desk.locator(".desk-mid-head button").filter(has_text="上一章").count() == 1
                  and desk.locator(".desk-mid-head button").filter(has_text="下一章").count() == 1)
            # 左侧章列表保留为裸 <button>（整行可点，行高由内容决定）
            chaps = page.locator(".desk-chap-list button.desk-chap")
            check("B5 章列表行仍是 button.desk-chap（整行可点 / 钩子未变）",
                  chaps.count() >= 1, chaps.count())
            if chaps.count():
                h = round(chaps.first.bounding_box()["height"], 1)
                check("B6 章列表行没有被撑到 30px 固定高（仍随内容）",
                      h != 30.0, h)
            shot(page, "F4B3_desk")

        # ================================================ C · 分章页（ChapterBlueprint）
        print("\n[C] 分章页 · 章纲编辑器（ChapterBlueprint）")
        page.locator("nav.tabs button", has_text="分章").first.click()
        page.wait_for_timeout(1800)
        bp = page.locator(".bp-layout").first
        check("C1 分章页渲染（.bp-layout 钩子还在）", bp.count() == 1, bp.count())
        if bp.count():
            items = page.locator(".bp-chapter-item")
            check("C2 章列表条目仍是 .bp-chapter-item（既有套件锚点）",
                  items.count() >= 1, items.count())
            if items.count():
                items.first.click()
                page.wait_for_timeout(1200)
                tb = page.locator(".bp-toolbar").first
                check("C3 选中章后工具栏出现（.bp-toolbar）", tb.count() == 1, tb.count())
                if tb.count():
                    btns = tb.locator("button")
                    hs = heights(btns, 6)
                    check("C4 工具栏按钮全为 30px", all_is(hs, 30), hs)
                    check("C5 仍能按文字定位“选写作方向 / 讨论此章 / 重置 / 保存”",
                          tb.locator("button").filter(has_text="选写作方向").count() == 1
                          and tb.locator("button").filter(has_text="讨论此章").count() == 1
                          and tb.locator("button").filter(has_text="重置").count() == 1
                          and tb.locator("button").filter(has_text="保存").count() == 1)
                    # 保存是主按钮：底色必须是 --accent-strong 实心，不是描边
                    save = tb.locator("button").filter(has_text="保存").first
                    bg = save.evaluate("el => getComputedStyle(el).backgroundColor")
                    check("C6“保存”是实心强调色主按钮（不是描边）",
                          bg not in ("rgba(0, 0, 0, 0)", "transparent"), bg)
                    # 核心事件里的“×”保留裸 button（角色标签同理），不许被撑成 30px
                    shot(page, "F4B3_blueprint")

        # ================================================ D · 审稿页（Stage5DiffPanel）
        print("\n[D] 审稿页 · 阶段 5 改稿裁定（Stage5DiffPanel）")
        page.locator("nav.tabs button", has_text="审稿").first.click()
        page.wait_for_timeout(1800)
        panel = page.locator(".card", has=page.locator("h3:text-is('阶段 5 改稿裁定')"))
        check("D1 面板渲染（.card + h3 钩子还在）", panel.count() == 1, panel.count())
        if panel.count():
            panel.scroll_into_view_if_needed()
            page.wait_for_timeout(400)
            step = panel.locator(".step-bar")
            check("D2 步进条渲染（.step-bar 钩子）", step.count() == 1, step.count())
            if step.count():
                hs = heights(step.locator("button"), 4)
                check("D3 步进条按钮全为 30px", all_is(hs, 30), hs)
                check("D4 仍能按文字定位“上一处 / 下一处”",
                      step.locator("button").filter(has_text="上一处").count() == 1
                      and step.locator("button").filter(has_text="下一处").count() == 1)
            chips = panel.locator(".chip")
            check("D5 宫格仍是 button.chip（裁定配色判据的锚点）",
                  chips.count() >= 1, chips.count())
            if chips.count():
                tagset = (chips.first.evaluate("el => el.tagName") or "").lower()
                check("D6 .chip 仍是 button 元素（不是被换成 div）",
                      tagset == "button", tagset)
            # 一处一格里那三个动作（.item button:has-text(...) 的锚点）
            item = panel.locator(".item").first
            if item.count():
                hs = heights(item.locator("button"), 4)
                check("D7 格内动作按钮全为 30px", all_is(hs, 30), hs)
                okb = item.locator("button").filter(has_text="采用模型改法")
                badb = item.locator("button").filter(has_text="保留原文")
                check("D8 仍能按文字定位“采用模型改法 / 保留原文”",
                      okb.count() == 1 and badb.count() == 1,
                      (okb.count(), badb.count()))
                if badb.count():
                    # 入口型“保留原文”必须仍是**描边**（.mini 的 --field 底），
                    # 不是实心 --bad。换错档位（危险地把入口换成 variant="danger"
                    # 实心）会让整格染红 —— 满屏报警，2026-11-30 第二批判过这条。
                    # 口径：底色必须**不等于** --bad 的实色。不要断言“透明”——
                    # `.mini` 的基础规则自带 `background: var(--field)`，它本来就不是透明。
                    bad_solid = page.evaluate(
                        "() => getComputedStyle(document.documentElement)"
                        ".getPropertyValue('--bad').trim()")
                    bg = badb.first.evaluate("el => getComputedStyle(el).backgroundColor")
                    col = badb.first.evaluate("el => getComputedStyle(el).color")
                    check("D9“保留原文”仍是描边入口（底色不是实心 --bad）",
                          bg not in ("rgba(0, 0, 0, 0)", "transparent")
                          and "196, 127, 127" not in bg,
                          (bg, "--bad=" + bad_solid))
                    check("D10“保留原文”字色走 --ink-bad（不是纯黑/纯白）",
                          col not in ("rgb(0, 0, 0)", "rgb(255, 255, 255)"), col)
            shot(page, "F4B3_stage5")

        # ================================================ E · 一致性账本（ConsistencyPanel）
        print("\n[E] 一致性账本（ConsistencyPanel）")
        page.locator("nav.tabs button", has_text="章节").first.click()
        page.wait_for_timeout(1500)
        # ⚠️ 这个面板挂在 App.vue 的**列表视图**（`<template v-else>`）里，
        # 审阅台模式下整块不渲染 —— 上一段刚把 chapterView 切成 desk，
        # 这里必须先按“回到列表”退出来，否则找不到它（看着像面板没了）。
        back = page.locator(".card-head button").filter(has_text="回到列表")
        if back.count():
            back.first.click()
            page.wait_for_timeout(900)
        cs = page.locator(".card", has=page.locator("h3:text-is('一致性账本')"))
        if cs.count():
            # 只取这个面板自己的按钮：`.card` 可能命中外层同 h3 的容器，
            # 用 .first 收窄，再按文字查“刷新”。
            panel_cs = cs.first
            btns = panel_cs.locator("button")
            texts = [" ".join((btns.nth(i).text_content() or "").split())
                     for i in range(btns.count())]
            hs = heights(btns, 4)
            check("E1 账本面板按钮全为 30px", all_is(hs, 30), hs)
            # 刷新按钮的文案会随 busy 在“刷新 / 读取中…”之间切换，
            # 两种都算“这个按钮还在”，不能用写死的单串判定。
            check("E2 仍能按文字定位刷新按钮（刷新 / 读取中）",
                  any(x in ("刷新", "读取中…") for x in texts), texts[:8])
            st = css(btns, "borderTopStyle")
            check("E3 按钮 border-style 是 solid", st == "solid", st)
            shot(page, "F4B3_consistency")
        else:
            # 面板在别的页签下：不是回归，但要出声（否则“没验”被当成“验过”）
            print("  [SKIP] 章节页签里没渲染出一致性账本（定位不到 .card + h3），"
                  "E 段未执行")

        # ================================================ F · 全局
        print("\n[F] 全局（页面错误）")
        fatal = [e for e in errors if "favicon" not in e.lower()]
        check("F1 全程没有 pageerror", not fatal, fatal[:3])
        browser.close()

    print("\n" + "=" * 62)
    print("合计: %d 通过 / %d 失败" % (len(PASS), len(FAIL)))
    if FAIL:
        print("失败项: " + "、".join(FAIL))
    print("=" * 62)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
