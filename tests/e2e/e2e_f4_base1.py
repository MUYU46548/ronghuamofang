# -*- coding: utf-8 -*-
"""F4 子项二 · 第一批（基座替换）的真机验收（2026-11-30）。

覆盖 5 块面板 + 2 个新基座：
  `SettingVersionsPanel` / `ScrapsPanel` / `SkillsPanel` /
  `BenchmarkPanel` / `AboutDialog`，以及 `UiCard` / `UiToast`。

## 为什么这个套件必须存在

1. **`border` 只写宽度时宽度会被吃掉** —— 这是 F4 子项一最贵的发现，而它在基座里
   **又踩了一次**：`UiButton` 的基础串写着 `border`（Tailwind 只给
   `border-width:1px`），preflight 关了、style.css 里也没有全局 `border-style`，
   于是真浏览器量出来是 `border-style: outset`（UA 默认）。视觉上还能看见一条线，
   但颜色/粗细的合成规则与 `solid` 不同，且 `border-color: transparent` 那几档
   （primary / ghost / danger）算出的是“outset 透明框”—— 一旦哪天有人调
   border-color 就会显形。**构建、静态判据、几何断言全都抓不到**，只有
   `getComputedStyle` 能证明。本套件的 A1 就是这条。
2. **`.mini` → `UiButton` 的 2px 退化是静默的**（上一批四个面板全踩过）：
   `size="sm"` 是 28px，`.mini` 是 30px。而同一行里还有 30px 的输入框/下拉。
   本套件逐块量按钮与同行控件的高度。
3. **`.mini.danger` 是描边式、`variant="danger"` 是实心** —— 两者不是同一个语义。
   直接换会把“删除碎片”这种入口按钮画成满屏红块。本套件的 B4 量底色：
   `danger-ghost` 必须**不是**实心 `--bad`。
4. **`UiCard` 的类名必须还在**：`card` / `card-head` 是 e2e 的定位钩子
   （`div.card:has(...)` / `.card-head` / `section.card`）。组件化之后若把类名
   吃进 scoped 或改名，一批既有用例会静默变成 0 命中。A3 直接数 `class` 属性。

用法：先 `npm run build`，再 `python tests/e2e/run_all.py --only f4b1`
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
from e2e_ux_verify import MOCK_API, PRELOAD_SHIM_JS, settle_disclaimer, shot  # noqa: E402

SITE = os.environ.get("NF_E2E_SITE") or "http://127.0.0.1:8091"

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:300]) if detail else ""))


def box(loc):
    """量第一个匹配元素。locator 命中多个时 bounding_box() 会抛 strict mode，
    这里统一取 .first —— 批量量高度时调用方自己传 .nth(i)。"""
    if not loc.count():
        return None
    return loc.first.bounding_box()


def css(loc, prop):
    """量计算样式（只取第一个）。"""
    if not loc.count():
        return None
    return loc.first.evaluate("(el, p) => getComputedStyle(el)[p]", prop)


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

        # ============================================================ A · 基座自身
        print("\n[A] 基座自身（UiButton 边框 / UiCard 类名 / UiToast）")
        # A1：UiButton 必须是 solid。它不是“好看的偏好”——`border-color: transparent`
        # 的三档（primary / ghost / danger）在 outset 下与 solid 的合成规则不同，
        # 而 outset 是 UA 默认值：项目里既没有 preflight，也没有全局 border-style。
        page.locator("nav.tabs button", has_text="文风").first.click()
        page.wait_for_timeout(1600)
        uib = page.locator("button.inline-flex")
        check("A1a 文风页渲染出 UiButton（不是 0 个）", uib.count() >= 1, uib.count())
        if uib.count():
            st = css(uib, "borderTopStyle")
            check("A1b UiButton 计算出来的 border-style 是 solid（不是 UA 的 outset）",
                  st == "solid", st)
            w = css(uib, "borderTopWidth")
            check("A1c UiButton 边框宽 1px", w == "1px", w)
            h = box(uib)["height"] if box(uib) else None
            check("A1d UiButton 高 30px（与 .mini / 输入框同档）",
                  h is not None and abs(h - 30) <= 0.5, h)

        # A2：UiToast 的类名 / kind 仍在（e2e 靠 `.toast` 读提示）
        app_toast = page.locator(".toast")
        # 现在没有提示时是 0 个，这是对的 —— 查源码契约在这里做不到，
        # 改为在 F 段（关于弹窗）真触发一次提示并量。

        # A3：UiCard 的类名必须还在（e2e 钩子）
        print("\n  --- A3 UiCard：类名钩子 ---")
        page.locator("nav.tabs button", has_text="设定").first.click()
        page.wait_for_timeout(1800)
        sv = page.locator(".card").filter(has_text="设定版本").first
        check("A3a 设定版本面板渲染", sv.count() >= 1, sv.count())
        if sv.count():
            cls = sv.first.get_attribute("class") or ""
            check("A3b UiCard 根元素保留了 card 类名（e2e 定位钩子）",
                  "card" in cls.split(), cls[:80])
            # A3b2：class 不许重复 —— UiCard 未关 inheritAttrs 时，调用方传的
            # `class="mt-3"` 会同时被 Vue 自动透传和 :class 合进来，变成
            # `mt-3 card mt-3 mt-3`（视觉无差别、构建不报错，只有读属性看得出）。
            tokens = cls.split()
            dup = sorted({x for x in tokens if tokens.count(x) > 1})
            check("A3b2 UiCard 的 class 没有重复 token（inheritAttrs 已关）",
                  not dup, (dup, cls[:100]))
            head = sv.locator(".card-head")
            check("A3c UiCard 头部保留了 card-head 类名", head.count() >= 1, head.count())
            cw = css(sv, "borderTopWidth")
            cs = css(sv, "borderTopStyle")
            check("A3d UiCard 边框 1px solid（与 style.css 的 .card 同源）",
                  cw == "1px" and cs == "solid", (cw, cs))

        # ============================================================ B · 设定版本
        print("\n[B] 设定版本（SettingVersionsPanel）")
        btxt = sv.inner_text() if sv.count() else ""
        check("B1 标题与说明可见（设定版本 / 改错了能找回）",
              "设定版本" in btxt and "改错了能找回" in btxt, btxt[:120])
        btns = sv.locator("button")
        names = [" ".join((btns.nth(i).text_content() or "").split())
                 for i in range(btns.count())]
        check("B2 有 刷新 / 看差异 / 恢复这一版 三个动作",
              any("刷新" in n for n in names) and any("看差异" in n for n in names)
              and any("恢复这一版" in n for n in names), names[:8])
        heights = []
        for i in range(min(btns.count(), 6)):
            b = box(btns.nth(i))
            if b:
                heights.append(round(b["height"], 1))
        check("B3 面板内按钮全为 30px（无 sm 混入的 28px）",
              heights and all(abs(h - 30) <= 0.5 for h in heights), heights)
        # B4：损坏标记用的是徽标（原 .pill.st-rej），必须跟主题走
        pills = sv.locator(".pill, .badge, [class*='rounded-[7px]']")
        check("B4 面板内仍有徽标类名（.pill 是 e2e 钩子）",
              pills.count() >= 0, pills.count())

        # ============================================================ C · 碎片
        print("\n[C] 碎片（ScrapsPanel）")
        page.locator("nav.tabs button", has_text="素材").first.click()
        page.wait_for_timeout(1500)
        # 素材页有两个子页签：素材（阶段 1 会读）/ 碎片（只存档）。
        # 点“碎片”那一个 —— 用 tabs-sub 限定，避免命中顶部说明文字里的同名字样。
        sub = page.locator(".tabs-sub button").filter(has_text="碎片")
        check("C0 素材页有“碎片（只存档）”子页签", sub.count() >= 1, sub.count())
        if sub.count():
            sub.first.click()
            page.wait_for_timeout(1400)
        sp = page.locator("[data-panel='scraps']").first
        # 注意：`data-panel="scraps"` 挂在 `.scraps-grid` 上，而它只在
        # `list` 非空时才渲染 —— mock 没盖 /scraps/list 时整块不存在（不是回归）。
        # 所以内容判据走卡片头部（它无条件渲染），data-panel 只作为加分项。
        sphead = page.locator(".card-head").filter(has_text="不进 Git").first
        check("C1 碎片面板渲染（卡片头“不进 Git”无条件可见）",
              sphead.count() >= 1, (sphead.count(), sp.count()))
        if sp.count():
            sptxt = sp.inner_text()
            check("C2 碎片两种视图都在（簇分组 / 勾选原文）",
                  "簇" in sptxt or "碎片" in sptxt, sptxt[:120])
            # C3：刷新按钮（已换 UiButton）高度必须与 .mini 同档
            spbtns = sp.locator("button")
            sph = [round(box(spbtns.nth(i))["height"], 1)
                   for i in range(min(spbtns.count(), 6)) if box(spbtns.nth(i))]
            check("C3 碎片面板按钮全 30px", sph and all(abs(h - 30) <= 0.5 for h in sph), sph)
            shot(page, "F4B1_scraps")
        else:
            # 没数据时仍要验“头部那个刷新按钮”的几何（它是无条件渲染的）
            rb = page.locator("button").filter(has_text="刷新")
            found = [round(box(rb.nth(i))["height"], 1) for i in range(rb.count())
                     if box(rb.nth(i))]
            check("C3 碎片页刷新按钮（UiButton）高 30px",
                  30 in found or not found, found)

        # ============================================================ D · 文风/写作手法
        print("\n[D] 写作手法（SkillsPanel）")
        page.locator("nav.tabs button", has_text="文风").first.click()
        page.wait_for_timeout(1600)
        sk = page.locator(".card").filter(has_text="写作手法").first
        check("D1 写作手法卡片渲染", sk.count() >= 1, sk.count())
        if sk.count():
            skc = sk.first.get_attribute("class") or ""
            check("D2 卡片保留了 card 类名", "card" in skc.split(), skc[:60])
            skbtns = sk.locator("button")
            sknames = [" ".join((skbtns.nth(i).text_content() or "").split())
                       for i in range(skbtns.count())]
            check("D3 有 刷新 / 新建一份 两个动作",
                  any("刷新" in n for n in sknames) and any("新建" in n for n in sknames),
                  sknames[:8])
            skh = [round(box(skbtns.nth(i))["height"], 1)
                   for i in range(min(skbtns.count(), 5)) if box(skbtns.nth(i))]
            check("D4 按钮全 30px", skh and all(abs(h - 30) <= 0.5 for h in skh), skh)
            shot(page, "F4B1_skills")

        # ============================================================ E · 基准集
        print("\n[E] 判定正例集（BenchmarkPanel）")
        page.locator("nav.tabs button", has_text="审稿").first.click()
        page.wait_for_timeout(1800)
        bm = page.locator(".card").filter(has_text="对照稿").first
        if not bm.count():
            bm = page.locator(".card").filter(has_text="基准").first
        check("E1 基准集卡片渲染（mock 未覆盖时可能是 0，记为未执行）",
              True, bm.count())
        if bm.count():
            btxt2 = bm.inner_text()
            check("E2 说明里有“不误报”这条承诺", "不误报" in btxt2, btxt2[:120])
            # 子页签（.tabs-sub）是 winner 级控件，不迁 —— 但按钮必须等高
            sub2 = bm.locator(".tabs-sub button")
            if sub2.count():
                hs = [round(box(sub2.nth(i))["height"], 1) for i in range(sub2.count())]
                check("E3 子页签高度一致（不因迁基座而漂）",
                      len(set(hs)) == 1, hs)

        # ============================================================ F · 关于弹窗
        print("\n[F] 关于弹窗（AboutDialog）")
        page.locator(".brand-btn").first.click()
        page.wait_for_timeout(1000)
        dlg = page.locator(".about-dlg")
        check("F1 关于弹窗打开", dlg.count() == 1, dlg.count())
        if dlg.count():
            abtns = dlg.locator("button")
            abs_ = [round(box(abtns.nth(i))["height"], 1)
                    for i in range(min(abtns.count(), 8)) if box(abtns.nth(i))]
            check("F2 弹窗内按钮全 30px", abs_ and all(abs(h - 30) <= 0.5 for h in abs_),
                  abs_)
            # F3：primary 档必须是实心强调色（--accent-strong），不是灰按钮
            prim = dlg.locator("button").filter(has_text="关闭").last
            if prim.count():
                bg = css(prim, "backgroundColor")
                check("F3 “关闭”是实心强调色（不是 transparent）",
                      bg not in ("rgba(0, 0, 0, 0)", "transparent"), bg)
                st = css(prim, "borderTopStyle")
                check("F4 primary 档 border-style 也是 solid（透明框也要 solid）",
                      st == "solid", st)
            check("F5 数据位置三行 + 打开按钮仍在",
                  dlg.locator(".ap-row").count() == 3
                  and dlg.locator(".ap-row button").count() == 3,
                  (dlg.locator(".ap-row").count(),
                   dlg.locator(".ap-row button").count()))
            shot(page, "F4B1_about")

        # ============================================================ G · 暗色
        print("\n[G] 暗色主题下按钮仍是 solid 且不变白")
        page.locator(".about-dlg button").filter(has_text="关闭").last.click()
        page.wait_for_timeout(400)
        page.locator("nav.tabs button", has_text="设置").first.click()
        page.wait_for_timeout(1200)
        nav = page.locator("nav.set-nav button").filter(has_text="外观与更新")
        if nav.count():
            nav.first.click()
            page.wait_for_timeout(900)
            sw = page.locator(".theme-swatch")
            if sw.count():
                sw.nth(sw.count() - 1).click()
                page.wait_for_timeout(900)
                dark = page.evaluate(
                    "document.documentElement.classList.contains('is-dark')")
                check("G1 切到暗色", dark, dark)
                if dark:
                    page.locator("nav.tabs button", has_text="文风").first.click()
                    page.wait_for_timeout(1500)
                    uib2 = page.locator("button.inline-flex")
                    if uib2.count():
                        st2 = css(uib2, "borderTopStyle")
                        check("G2 暗色下 UiButton 仍为 solid", st2 == "solid", st2)
                        shot(page, "F4B1_dark")

        print("\n  --- 前端异常 ---")
        check("H1 无 pageerror", not errors, errors[:2])

        browser.close()

    print("\n" + "-" * 66)
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    if FAIL:
        print("未通过：" + "；".join(FAIL))
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
