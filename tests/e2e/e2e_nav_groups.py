# -*- coding: utf-8 -*-
"""新界面目检：导航分组 / 更多下拉 / 写作讨论 / 导航布局设置（2026-12-02）。

**为什么单独写一个**：`ux` 那 374 条是既有页面的回归，它不知道“更多”和“写作讨论”
是新东西，只会说“没坏”。本脚本补的是**新功能的真机存在性与可用性**：
点得开、看得见、文案是人话、窄屏不塌。

用法（通常由 run_all 调；也可单跑）：
    python tests/e2e/e2e_nav_groups.py
环境变量（run_all 会注入）：
    NF_E2E_SITE     静态站端口（默认 8091）
    NF_E2E_OUT      截图目录
"""
from __future__ import annotations

import io
import json
import os
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

# run_all 注入的是**完整 URL**（NF_E2E_SITE=http://127.0.0.1:port），
# 单跑时允许直接给端口或 URL —— 两种都认，免得下次又踩。
_site = os.environ.get("NF_E2E_SITE", "8091").strip()
if _site.startswith("http"):
    BASE = _site if _site.endswith("/") else _site + "/"
else:
    BASE = f"http://127.0.0.1:{_site}/"
ROOT = Path(__file__).resolve().parents[2]
OUT = Path(os.environ.get("NF_E2E_OUT", ROOT / "Temp" / "gui_verify" / "nav"))
OUT.mkdir(parents=True, exist_ok=True)

OK = 0
BAD = 0
FAILS = []


def check(name, cond, detail=""):
    global OK, BAD
    if cond:
        OK += 1
        print(f"  [PASS] {name}")
    else:
        BAD += 1
        FAILS.append(name)
        print(f"  [FAIL] {name}" + (f"  -> {detail}" if detail else ""))


def shot(page, name):
    try:
        page.screenshot(path=str(OUT / f"{name}.png"))
    except Exception as e:                                   # noqa: BLE001
        print(f"    （截图失败 {name}: {e}）")


def main():
    from playwright.sync_api import sync_playwright

    # 2026-12-06：设置页整节是 `v-if="tab === 'settings' && models"`，而 `models` 由 `/state`
    # 回填 —— 没有后端时它永远是空，设置页整页不渲染（本套件因此 4 条红）。
    # run_all 会注入 `NF_E2E_REAL`（真 nf_api + fixture_project）；单跑时没有就退化成
    # 原行为（设置页那几条会红，并如实说明原因），不假装通过。
    real_api = os.environ.get("NF_E2E_REAL", "").strip()
    if not real_api:
        print("    [提示] 没有 NF_E2E_REAL：设置页依赖 /state，设置相关断言会红（单跑属正常）")

    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--disable-gpu"])
        ctx = browser.new_context(viewport={"width": 1440, "height": 940})
        if real_api:
            ctx.add_init_script(
                "window.__NF_API_BASE__ = %s;" % json.dumps(real_api.rstrip("/")))
        page = ctx.new_page()

        # ---------------------------------------------------------------- 1 分组
        print("\n[1] 导航分组（写作 / 审校 / 系统）")
        page.goto(BASE, wait_until="domcontentloaded")
        page.wait_for_timeout(2500)

        groups = page.locator(".tabs .tab-group")
        n_groups = groups.count()
        check("导航有分组容器", n_groups >= 3, f"count={n_groups}")

        titles = page.locator(".tabs .tab-group-title").all_inner_texts()
        titles = [t.strip() for t in titles if t.strip()]
        for want in ("写作", "审校", "系统"):
            check(f"分组标题含“{want}”", want in titles, str(titles))

        # 作者点名批评过这三个字：不许出现
        for bad in ("跑", "料", "改"):
            check(f"分组标题不含缩写“{bad}”", bad not in titles, str(titles))

        # ---------------------------------------------------------------- 2 写作讨论
        print("\n[2] 写作讨论（书级）页签")
        btn = page.locator(".tabs button", has_text="写作讨论")
        check("导航里有“写作讨论”", btn.count() >= 1, f"count={btn.count()}")
        if btn.count():
            btn.first.click()
            page.wait_for_timeout(1800)
            shot(page, "1_discuss_book")

            check("页面出现讨论列表区", page.locator(".db-side").count() >= 1)
            check("页面出现对话区", page.locator(".db-main").count() >= 1)
            check("有开题输入框", page.locator(".db-new input").count() >= 1)
            # 2026-12-03：结论区从“底部覆盖抽屉”改成右栏卡片（`.db-card-toggle`）。
            # 判据不变：能展开、且展开**不挤对话区**（作者原话“防止对话区变矮/被藏起来”）。
            check("有结论卡开关", page.locator(".db-card-toggle").count() >= 1)

            thread = page.locator(".db-thread")
            h1 = thread.bounding_box()["height"] if thread.count() else 0

            bar = page.locator(".db-card-toggle")
            if bar.count():
                bar.first.click()
                page.wait_for_timeout(500)
                shot(page, "2_drawer_open")
                h2 = thread.bounding_box()["height"] if thread.count() else 0
                check("结论区展开后对话区高度不变（不挤对话窗口）",
                      abs(h2 - h1) < 2, f"{h1} → {h2}")

                bar.first.click()
                page.wait_for_timeout(400)
                h3 = thread.bounding_box()["height"] if thread.count() else 0
                check("结论区收起后对话区高度不变", abs(h3 - h1) < 2, f"{h1} → {h3}")

        # ---------------------------------------------------------------- 3 取消更多
        print("\n[3] 取消“更多”：所有页签直接进滚动列表（2026-12-31 第四轮）")
        more = page.locator(".tabs button.tab-drawer", has_text="更多")
        check("侧栏不再有“更多”按钮", more.count() == 0, f"count={more.count()}")
        check("“更多”浮层不再存在", page.locator(".nav-more-pop").count() == 0)
        all_nav = page.locator(".tabs > .tab-group > button")
        nav_texts = all_nav.all_inner_texts()
        check("18 个页签都直接显示在侧栏里（含原收起的 要你定的事 / 导出）",
              all_nav.count() >= 18
              and any("要你定的事" in t for t in nav_texts)
              and any("导出" in t for t in nav_texts),
              f"count={all_nav.count()} texts={nav_texts}")
        check("侧栏靠滚动容纳全部页签（overflow-y auto）",
              page.locator(".tabs").evaluate("el => getComputedStyle(el).overflowY") == "auto")
        sb = page.locator(".tabs").evaluate(
            "el => ({ sw: el.offsetWidth - el.clientWidth, sh: el.scrollHeight, ch: el.clientHeight })")
        check("侧栏自定义滚动条有占位（.scroll-slim 生效）",
              6 <= sb["sw"] <= 14 and sb["sh"] > sb["ch"], sb)

        # ---------------------------------------------------------------- 4 设置面板
        print("\n[4] 导航布局设置面板")
        page.goto(BASE, wait_until="domcontentloaded")
        page.wait_for_timeout(2000)
        setb = page.locator(".tabs button", has_text="设置")
        if setb.count():
            setb.first.click()
            page.wait_for_timeout(1200)
            # 设置页默认可能停在上次页签，点“外观与更新”
            tab = page.locator("button", has_text="外观与更新")
            if tab.count():
                tab.first.click()
                page.wait_for_timeout(900)
            shot(page, "4_nav_settings")

            check("设置页有“导航布局”标题",
                  page.locator("h4", has_text="导航布局").count() >= 1)
            check("有三栏画布", page.locator(".nl-canvas .nl-group").count() >= 3,
                  f"count={page.locator('.nl-canvas .nl-group').count()}")
            check("不再有预设/收起/放回按钮（设置页只留组内排序）",
                  page.locator(".nl-preset").count() == 0
                  and page.locator(".nl-toggle").count() == 0,
                  f"preset={page.locator('.nl-preset').count()} toggle={page.locator('.nl-toggle').count()}")
            check("画布里 18 个页签都在（全部可直接拖排序）",
                  page.locator(".nl-canvas .nl-item").count() >= 18,
                  f"count={page.locator('.nl-canvas .nl-item').count()}")

        # ---------------------------------------------------------------- 5 窄屏
        print("\n[5] 窄屏（<900px）回退成顶部横排")
        # ⚠️ 先复位布局：上面点过“写书”预设，会写进 localStorage。
        # 同一 browser context 里跑的其他套件会读到这个被改过的导航，
        # 造成“看着像产品坏了、其实是上一个套件留下的状态”（2026-12-02 踩过：
        # nav-groups 与 ux 串跑时 ux 红了一次，单跑却全绿）。
        page.set_viewport_size({"width": 1440, "height": 940})
        page.goto(BASE, wait_until="domcontentloaded")
        page.wait_for_timeout(1500)
        try:
            page.evaluate("localStorage.removeItem('mofang_nav_layout')")
        except Exception:
            pass
        page.reload(wait_until="domcontentloaded")
        page.wait_for_timeout(1500)

        page.set_viewport_size({"width": 860, "height": 900})
        page.wait_for_timeout(900)
        shot(page, "6_narrow")
        topbar = page.locator(".topbar").bounding_box()
        check("窄屏下导航横排（高度变小、不再是整列）",
              topbar["height"] < 200, f"height={topbar['height']}")
        check("窄屏下仍能看到分组标题",
              page.locator(".tabs .tab-group").count() >= 3,
              f"count={page.locator('.tabs .tab-group').count()}")

        browser.close()

    print("\n" + "=" * 68)
    print(f"合计: {OK} 通过 / {BAD} 失败")
    if FAILS:
        print("失败项：")
        for f in FAILS:
            print("  -", f)
    print(f"截图目录: {OUT}")
    return 0 if BAD == 0 else 1


def re_has_nav(page):
    """点完预设后，导航条仍在且分组结构在（粗判：有 tabs 有按钮）。"""
    return (page.locator(".tabs").count() >= 1
            and page.locator(".tabs button").count() >= 6)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ImportError as e:
        print(f"[SKIP] 缺依赖（不算失败）：{e}")
        raise SystemExit(2)
