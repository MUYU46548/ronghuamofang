# -*- coding: utf-8 -*-
"""关系图（12-13 报告卡 8）行为自检：在已有关系编辑器上补的卡 8 缺口。

复用 e2e_relation_editor 的静态站 + 假 API（不碰真实工作区）。检查：
- 复用现有节点图组件 RoleGraph（SVG + d3-force）；关系类型 ≥ 6（8 个 marker）；
- 连线“曲线 / 直线”可切换，切换不移动节点；
- “双向箭头”开关：对称关系两端都画箭头，有向关系保持单向；
- 节点位置按世界观（书名）存进 localStorage：刷新/重开后位置一致；
- 隐藏一条关系后其他节点位置不变；
- “加一条 / 删除这条关系”后图自动更新；
- 截图存 Temp/gui_verify/relation_card8/。

改前（旧工具栏）截图：docs/screens/relation-editor-20261220/after-readonly.png。
用法：python tests/e2e/e2e_relation_card8.py
"""
import io
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))

from playwright.sync_api import sync_playwright  # noqa: E402

import e2e_relation_editor as base  # noqa: E402

OUT = ROOT / "Temp" / "gui_verify" / "relation_card8"
OUT.mkdir(parents=True, exist_ok=True)
PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                          ("  -> " + str(detail)[:220]) if (detail and not cond) else ""))


POS_JS = """() => {
  const out = {};
  for (const g of document.querySelectorAll('.rg-node')) {
    const label = (g.querySelector('.rg-label') || {}).textContent || '';
    const tr = g.getAttribute('transform') || '';
    const m = tr.match(/translate\\(([-\\d.]+),([-\\d.]+)\\)/);
    if (label) out[label.trim()] = m ? [Number(m[1]), Number(m[2])] : null;
  }
  return out;
}"""


def positions(page):
    return page.evaluate(POS_JS)


def same_positions(a, b, tol=0.6):
    if set(a) != set(b):
        return False, "keys differ"
    for k in a:
        if not a[k] or not b[k]:
            return False, (k, a[k], b[k])
        if abs(a[k][0] - b[k][0]) > tol or abs(a[k][1] - b[k][1]) > tol:
            return False, (k, a[k], b[k])
    return True, ""


def open_relation(page):
    base.open_relation_tab(page)


def main():
    httpd, base_url = base.start_server()
    state = base.ApiState()
    page_errors, console_errors = [], []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            ctx = browser.new_context(viewport={"width": 1440, "height": 900},
                                      device_scale_factor=1)
            ctx.add_init_script("window.__NF_API_BASE__ = %s;" % json.dumps(base_url))
            page = ctx.new_page()
            page.on("pageerror", lambda e: page_errors.append(str(e)))
            page.on("console", lambda m: console_errors.append(m.text)
                    if m.type == "error" else None)

            def handle(route, request):
                path = urlparse(request.url).path
                if request.method == "POST" and path == "/setting/relation_overrides":
                    status, data = state.handle_post(request.post_data_json or {})
                    route.fulfill(status=status, content_type="application/json",
                                  body=json.dumps(data, ensure_ascii=False))
                    return
                if request.method == "POST" and path == "/setting/graph_positions":
                    status, data = state.handle_post_positions(request.post_data_json or {})
                    route.fulfill(status=status, content_type="application/json",
                                  body=json.dumps(data, ensure_ascii=False))
                    return
                data = state.get(path)
                if data is None:
                    route.continue_()
                    return
                route.fulfill(status=200, content_type="application/json",
                              body=json.dumps(data, ensure_ascii=False))

            ctx.route(re.compile(
                r".*/(state|health|license|config/project|setting/current|"
                r"setting/appearances|setting/versions|setting/relation_overrides|"
                r"setting/graph_positions)$"),
                handle)

            page.goto(base_url + "/")
            open_relation(page)

            print("\n[A] 复用现有节点图组件 + 关系类型 ≥ 6")
            check("节点图是现有 RoleGraph（SVG 渲染，9 个节点）",
                  page.locator("svg.rg-svg").count() == 1
                  and page.locator(".rg-node").count() == 9,
                  page.locator(".rg-node").count())
            markers = page.locator("svg.rg-svg defs marker").count()
            check("关系类型至少 6 种（8 个箭头 marker）", markers == 8, markers)
            check("工具条有“连线：曲线”与“双向箭头”开关",
                  page.locator('[data-cl="rg-link-style"]').count() == 1
                  and page.locator('[data-cl="rg-arrow-both"]').count() == 1)
            check("空间先确认节点位置有值",
                  all(positions(page).values()), positions(page))
            page.screenshot(path=str(OUT / "after_relation_1440.png"))

            print("\n[B] 曲线 ↔ 直线：切换不移动节点")
            d_curve = page.locator(".rg-link").evaluate_all(
                "els => els.map(e => e.getAttribute('d') || '')")
            check("默认曲线（路径含 Q）",
                  len(d_curve) >= 9 and all("Q" in d for d in d_curve), d_curve[:2])
            pos0 = positions(page)
            page.locator('[data-cl="rg-link-style"]').click()
            page.wait_for_timeout(300)
            d_line = page.locator(".rg-link").evaluate_all(
                "els => els.map(e => e.getAttribute('d') || '')")
            check("切到直线后路径全为 L、没有 Q",
                  len(d_line) == len(d_curve) and all("L" in d and "Q" not in d
                                                      for d in d_line), d_line[:2])
            eq, why = same_positions(pos0, positions(page))
            check("曲线→直线：节点位置不变", eq, why)
            page.locator('[data-cl="rg-link-style"]').click()
            page.wait_for_timeout(300)
            d_back = page.locator(".rg-link").evaluate_all(
                "els => els.map(e => e.getAttribute('d') || '')")
            check("切回曲线（路径含 Q）", all("Q" in d for d in d_back), d_back[:2])

            print("\n[C] 双向箭头：对称关系两端都画箭头，有向关系保持单向")
            start0 = page.locator(".rg-link[marker-start]").count()
            end0 = page.locator(".rg-link[marker-end]").count()
            check("默认：对称边无 marker-start（有向边有 marker-end）",
                  start0 == 0 and end0 >= 1, (start0, end0))
            page.locator('[data-cl="rg-arrow-both"]').click()
            page.wait_for_timeout(300)
            start1 = page.locator(".rg-link[marker-start]").count()
            end1 = page.locator(".rg-link[marker-end]").count()
            check("打开双向箭头：对称边多出 marker-start",
                  start1 >= 1 and end1 > end0, (start0, end0, start1, end1))
            one_has_start = page.evaluate("""() => {
              const x = [...document.querySelectorAll('.rg-link')]
                .find(e => {
                  const t = (e.querySelector('title') || {}).textContent || '';
                  const head = t.split(String.fromCharCode(10))[0];
                  return head.includes(' → ') && !head.includes('↔');
                });
              return x ? !!x.getAttribute('marker-start') : null;
            }""")
            check("有向边仍只画单向（无 marker-start）", one_has_start is False, one_has_start)
            page.locator('[data-cl="rg-arrow-both"]').click()
            page.wait_for_timeout(300)
            check("关闭双向箭头后 marker-start 归零",
                  page.locator(".rg-link[marker-start]").count() == 0)
            page.screenshot(path=str(OUT / "after_relation_toolbar_1440.png"))

            print("\n[D] 节点位置按世界观持久化：刷新后位置一致")
            pos_before = positions(page)
            keys = page.evaluate("""() => Object.keys(localStorage)
              .filter(k => k.startsWith('mofang_rg_positions::'))""")
            check("位置写进按书名区分的 localStorage 键",
                  len(keys) == 1 and "mofang_rg_positions::" in keys[0], keys)
            page.reload()
            open_relation(page)
            page.wait_for_timeout(600)
            pos_after = positions(page)
            eq, why = same_positions(pos_before, pos_after, tol=1.5)
            check("刷新重开关系图：节点位置与刷新前一致", eq, why)
            check("节点位置已写进项目数据（假后端收到 POST）",
                  state.graph_position_posts >= 1
                  and any(state.graph_positions.values()),
                  (state.graph_position_posts, list(state.graph_positions)))
            # 模拟换机器 / 清缓存：只清 localStorage，仍能从项目数据恢复
            page.evaluate("""() => Object.keys(localStorage)
              .filter(k => k.startsWith('mofang_rg_positions::'))
              .forEach(k => localStorage.removeItem(k))""")
            page.reload()
            open_relation(page)
            page.wait_for_timeout(600)
            pos_from_server = positions(page)
            eq3, why3 = same_positions(pos_before, pos_from_server, tol=1.5)
            check("清掉 localStorage 后仍从项目数据恢复节点位置", eq3, why3)

            print("\n[E] 隐藏一条关系：其他节点位置不变")
            pos_hide0 = positions(page)
            page.locator(".rg-edit-toggle").click()
            page.wait_for_timeout(400)
            check("进入编辑模式", page.locator(".rg-undo").count() == 1)
            ok = base.click_link_hit(page, "沈砚", "老韩")
            check("选中一条关系（出现隐藏按钮）",
                  ok and page.locator(".rg-hide-link").count() == 1)
            n_links0 = page.locator(".rg-link").count()
            page.locator(".rg-hide-link").click()
            page.wait_for_timeout(800)
            ok2, why2 = same_positions(pos_hide0, positions(page))
            check("隐藏后图仍渲染且节点位置不变", ok2, why2)
            check("被隐藏的关系不再画出来（含隐藏覆盖层）",
                  page.locator(".rg-link").count() < n_links0
                  or bool((state.overrides.get("links") or [])
                          and any(l.get("hidden") for l in state.overrides["links"])),
                  (n_links0, page.locator(".rg-link").count(), state.overrides.get("links")))

            print("\n[F] 新增 / 删除关系后图自动更新")
            before_links = page.locator(".rg-link").count()
            ok_sel = base.click_link_hit(page, "林晚晴", "程砧")
            check("选中林晚晴-程砧（另一对未隐藏的关系）",
                  ok_sel and page.locator(".rg-add-parallel").count() == 1)
            page.locator(".rg-add-parallel").click()
            base.wait_saved(page)
            after_add = page.locator(".rg-link").count()
            check("加一条后图自动多一条（extra_links x1）",
                  after_add == before_links + 1
                  and len(state.overrides.get("extra_links") or []) == 1,
                  (before_links, after_add, state.overrides.get("extra_links")))
            page.locator(".rg-delete-link").click()
            base.wait_saved(page)
            after_del = page.locator(".rg-link").count()
            check("删除这条关系后图自动少一条",
                  after_del == before_links
                  and not (state.overrides.get("extra_links") or []),
                  (after_add, after_del, state.overrides.get("extra_links")))
            page.wait_for_timeout(400)
            page.screenshot(path=str(OUT / "after_relation_edit_1440.png"))

            check("无未捕获 JS 错误", not page_errors, page_errors[:3])
            bad_console = [e for e in console_errors
                           if "Failed to load resource" not in e and "404" not in e]
            check("无行为型 console error", not bad_console, bad_console[:3])
            browser.close()
    finally:
        httpd.shutdown()

    print("\n" + "=" * 60)
    print("  通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    for f in FAIL:
        print("    -", f)
    print("=" * 60)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
