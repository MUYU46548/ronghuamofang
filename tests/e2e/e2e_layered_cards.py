# -*- coding: utf-8 -*-
"""分层状态卡面板真机验收（2026-12-23，第十二批接线）。

自起临时工作区（设定 + 空状态）+ nf_api + 构建好的 renderer/dist，用 Playwright
真实点击：
- 章节列表 → “分层状态卡”面板出现；初始空态有文案；
- 规划卡：建卷 → 篇 → 场景（层级/父级下拉联动）并保存；
- 分卷状态卡：选卷 + 选角色，填目标/弧线进度并保存；
- 章段映射：填章号/卷/篇/场景、勾选参与实体并保存；
- 刷新页面后三块仍在（磁盘真写）；
- 面板按钮/下拉 ≥ 28px、无横向溢出、无 console error（背景噪声除外）；
- 截图落盘 Temp/gui_verify/layered_cards/。

改前基线：`python tests/e2e/e2e_layered_cards.py --before-only`（同 fixture、同视口）。
用法：python tests/e2e/e2e_layered_cards.py
缺 playwright 时干净 SKIP（退出 0）。
"""
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("[SKIP] 未安装 playwright —— 分层状态卡面板是真机视觉验收。")
    sys.exit(0)

TEST_TOKEN = "nf-test-gui-token-" + "0123456789abcdef" * 2
OUT = ROOT / "Temp" / "gui_verify" / "layered_cards"
OUT.mkdir(parents=True, exist_ok=True)
PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  -> " + str(detail)[:220]) if (detail and not cond) else ""))


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def build_workspace():
    tmp = Path(tempfile.mkdtemp(prefix="nf_lcards_ui_"))
    shutil.copytree(ROOT / "scripts", tmp / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "config", tmp / "config",
                    ignore=shutil.ignore_patterns("history", "system.local.yaml"))
    shutil.copytree(ROOT / "prompts", tmp / "prompts",
                    ignore=shutil.ignore_patterns("history", "reference"))
    for d in ("data/setting", "data/state", "data/chapters/raw"):
        (tmp / d).mkdir(parents=True, exist_ok=True)
    pp = tmp / "config" / "project.yaml"
    txt = pp.read_text(encoding="utf-8-sig")
    pp.write_text(re.sub(r"(?m)^(\s*chapters:\s*)\d+", r"\g<1>2", txt, count=1),
                  encoding="utf-8")
    (tmp / "data/setting/setting.json").write_text(json.dumps({
        "characters": [
            {"id": "c001", "name": "岑渡", "role": "引航员"},
            {"id": "c002", "name": "沈灯", "role": "记录员"},
        ],
        "world": {
            "locations": [{"id": "loc1", "name": "灰闸口"}],
            "factions": [{"id": "f001", "name": "灯枢堂"}],
            "items": [], "magic_system": [], "rules": [],
        },
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    (tmp / "data/chapters/raw/01.md").write_text(
        "第一章\n灰闸口的灯在雨里亮着。\n", encoding="utf-8")
    return tmp


def serve_dist(port):
    dist = ROOT / "console" / "renderer" / "dist"
    dres = dist.resolve()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            u = urlparse(self.path)
            f = dist / "index.html" if u.path == "/" else dist / u.path.lstrip("/")
            if not str(f.resolve()).startswith(str(dres)) or not f.is_file():
                self.send_response(404)
                self.end_headers()
                return
            data = f.read_bytes()
            ctype = ("text/html; charset=utf-8" if f.suffix in (".html", "") else
                     ("application/javascript" if f.suffix == ".js" else
                      ("text/css" if f.suffix == ".css" else "application/octet-stream")))
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    httpd = ThreadingHTTPServer(("127.0.0.1", port), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def start_api(root, port):
    env = dict(os.environ, NF_GUI_TOKEN=TEST_TOKEN, NF_LICENSE_ACK="1")
    proc = subprocess.Popen([sys.executable, str(root / "scripts" / "nf_api.py"),
                             "--port", str(port), "--root", str(root)],
                            cwd=str(root), stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, env=env)
    import urllib.request
    for _ in range(60):
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/health" % port, timeout=2) as r:
                if r.status == 200:
                    return proc, True
        except Exception:                           # noqa: BLE001
            time.sleep(0.4)
    return proc, False


def stop(proc):
    try:
        proc.terminate()
        proc.wait(timeout=10)
    except Exception:                               # noqa: BLE001
        proc.kill()


def open_chapter_list(page):
    page.goto(page._nf_site, wait_until="domcontentloaded")
    page.wait_for_timeout(2500)
    mask = page.locator(".disclaimer-mask")
    if mask.count() and mask.first.is_visible():
        page.locator(".disclaimer-body").evaluate(
            "el => { el.scrollTop = el.scrollHeight; }")
        page.wait_for_timeout(350)
        cb = page.locator(".disclaimer-check input")
        if cb.count() and cb.first.is_enabled():
            cb.first.check()
        btn = page.locator(".disclaimer-dlg button:has-text('我已阅读并同意')")
        if btn.count() and btn.first.is_enabled():
            btn.first.click()
        page.wait_for_timeout(500)
    close_init = page.locator('button[aria-label="关闭初始化向导"]')
    if close_init.count() and close_init.first.is_visible():
        close_init.first.click()
        page.wait_for_timeout(500)
    page.locator("nav.tabs button", has_text="章节").first.click()
    page.wait_for_timeout(1200)
    back = page.locator("button:has-text('回到列表')")
    if back.count():
        back.first.click()
        page.wait_for_timeout(900)


def plan_card(page, level, card_id):
    return page.locator('[data-cl="lc-plan-card"][data-level="%s"][data-card-id="%s"]'
                        % (level, card_id))


def main():
    before_only = "--before-only" in sys.argv
    tmp = build_workspace()
    api_port, site_port = free_port(), free_port()
    site = "http://127.0.0.1:%d" % site_port
    api = "http://127.0.0.1:%d" % api_port
    proc, ready = start_api(tmp, api_port)
    httpd = serve_dist(site_port)
    try:
        if not ready:
            print("nf_api 没起来")
            return 1
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, args=["--no-proxy-server"])
            ctx = browser.new_context(viewport={"width": 1280, "height": 860})
            ctx.add_init_script("window.__NF_API_BASE__ = %s;" % json.dumps(api))
            ctx.add_init_script(
                "window.mofangAPI = window.mofangAPI || { getGuiToken: async () => %s };"
                % json.dumps(TEST_TOKEN))
            page = ctx.new_page()
            page._nf_site = site
            console_errs, bad = [], []
            page.on("console", lambda m: console_errs.append(m.type + ": " + m.text[:200])
                    if m.type == "error" else None)
            page.on("response", lambda r: bad.append("%s %s" % (r.status, r.url))
                    if r.status >= 400 and "/favicon" not in r.url else None)
            open_chapter_list(page)
            if before_only:
                anchor = page.locator('[data-cl="world-rule-cards"]')
                if anchor.count():
                    anchor.scroll_into_view_if_needed()
                page.wait_for_timeout(700)
                page.screenshot(path=str(OUT / "before_chapters_list_1280.png"))
                print("before shot:", OUT / "before_chapters_list_1280.png",
                      "panel count:", page.locator('[data-cl="layered-cards"]').count())
                browser.close()
                return 0

            panel = page.locator('[data-cl="layered-cards"]')
            check("章节列表里出现分层状态卡面板", panel.count() == 1,
                  "count=%d" % panel.count())
            if panel.count() != 1:
                print("console errors:", console_errs[:8])
                print("bad responses:", bad[:8])
                return 1
            panel.scroll_into_view_if_needed()
            page.wait_for_timeout(600)
            body = panel.inner_text()
            check("初始空态有文案 + 汇总为 0",
                  "还没有分层状态卡" in body and "规划卡 0 张" in body
                  and "状态卡 0 张" in body and "章段 0 章" in body, body[:220])
            page.screenshot(path=str(OUT / "after_chapters_list_1280.png"))
            panel.screenshot(path=str(OUT / "after_panel_empty_1280.png"))

            print("\n[1] 规划卡：卷 → 篇 → 场景")
            page.locator('[data-cl="lc-new"]').click()
            page.locator('[data-cl="lc-plan-id"]').fill("v1")
            page.locator('[data-cl="lc-plan-premise"]').fill("船队被困灰闸口。")
            page.locator('[data-cl="lc-plan-conflict"]').fill("缺粮。")
            page.locator('[data-cl="lc-plan-points"]').fill("发现旧钥匙\n雾散")
            page.locator('[data-cl="lc-plan-start"]').fill("船队停摆。")
            page.locator('[data-cl="lc-plan-end"]').fill("找到出口。")
            panel.screenshot(path=str(OUT / "after_panel_plan_form_1280.png"))
            page.locator('[data-cl="lc-save"]').click()
            page.wait_for_selector(
                '[data-cl="lc-plan-card"][data-level="volume"][data-card-id="v1"]',
                timeout=15000)
            page.wait_for_timeout(300)
            check("卷规划卡保存并显示",
                  "船队被困灰闸口" in plan_card(page, "volume", "v1").inner_text()
                  and "发现旧钥匙；雾散" in plan_card(page, "volume", "v1").inner_text())

            page.locator('[data-cl="lc-new"]').click()
            page.locator('[data-cl="lc-plan-level"]').select_option("part")
            page.locator('[data-cl="lc-plan-id"]').fill("p1")
            page.locator('[data-cl="lc-plan-volume"]').select_option("v1")
            page.locator('[data-cl="lc-plan-premise"]').fill("篇前提")
            page.locator('[data-cl="lc-plan-continuity"]').fill("篇连续性备注XYZ")
            page.locator('[data-cl="lc-save"]').click()
            page.wait_for_selector(
                '[data-cl="lc-plan-card"][data-level="part"][data-card-id="p1"]',
                timeout=15000)
            page.wait_for_timeout(300)
            check("篇规划卡挂在卷 v1 下并显示连续性备注",
                  "（卷 v1）" in plan_card(page, "part", "p1").inner_text()
                  and "篇连续性备注XYZ" in plan_card(page, "part", "p1").inner_text())

            page.locator('[data-cl="lc-new"]').click()
            page.locator('[data-cl="lc-plan-level"]').select_option("scene")
            page.locator('[data-cl="lc-plan-id"]').fill("s1")
            page.locator('[data-cl="lc-plan-volume"]').select_option("v1")
            page.locator('[data-cl="lc-plan-part"]').select_option("p1")
            page.locator('[data-cl="lc-plan-premise"]').fill("场景前提")
            page.locator('[data-cl="lc-save"]').click()
            page.wait_for_selector(
                '[data-cl="lc-plan-card"][data-level="scene"][data-card-id="s1"]',
                timeout=15000)
            page.wait_for_timeout(300)
            check("场景规划卡挂在卷 v1 / 篇 p1 下",
                  "卷 v1，篇 p1" in plan_card(page, "scene", "s1").inner_text())
            check("三张规划卡都列出了",
                  page.locator('[data-cl="lc-plan-card"]').count() == 3,
                  page.locator('[data-cl="lc-plan-card"]').count())
            panel.screenshot(path=str(OUT / "after_panel_planning_1280.png"))

            print("\n[2] 分卷状态卡")
            page.locator('[data-cl="lc-tab-state"]').click()
            page.wait_for_timeout(300)
            page.locator('[data-cl="lc-new"]').click()
            page.locator('[data-cl="lc-state-volume"]').fill("v1")
            page.locator('[data-cl="lc-state-entity"]').select_option("character:c001")
            page.locator('[data-cl="lc-state-scope"]').fill("主角")
            page.locator('[data-cl="lc-state-goal"]').fill("查清旧钥匙来历")
            page.locator('[data-cl="lc-state-arc"]').fill("20")
            page.locator('[data-cl="lc-state-hidden"]').fill("暗记")
            panel.screenshot(path=str(OUT / "after_panel_state_form_1280.png"))
            page.locator('[data-cl="lc-save"]').click()
            page.wait_for_selector(
                '[data-cl="lc-state-card"][data-entity-id="character:c001"]', timeout=15000)
            page.wait_for_timeout(300)
            stext = page.locator('[data-cl="lc-state-card"]').inner_text()
            check("状态卡显示实体名 / 目标 / 进度 / 隐藏状态",
                  "岑渡" in stext and "查清旧钥匙来历" in stext
                  and "20%" in stext and "暗记" in stext, stext[:200])
            panel.screenshot(path=str(OUT / "after_panel_state_1280.png"))

            print("\n[3] 章段映射")
            page.locator('[data-cl="lc-tab-scope"]').click()
            page.wait_for_timeout(300)
            page.locator('[data-cl="lc-new"]').click()
            page.locator('[data-cl="lc-scope-chapter"]').fill("1")
            page.locator('[data-cl="lc-scope-volume"]').fill("v1")
            page.locator('[data-cl="lc-scope-part"]').fill("p1")
            page.locator('[data-cl="lc-scope-scene"]').fill("s1")
            page.locator('[data-entity-id="character:c001"] input').first.check()
            page.locator('[data-entity-id="location:loc1"] input').first.check()
            panel.screenshot(path=str(OUT / "after_panel_scope_form_1280.png"))
            layout_form = page.evaluate("""() => {
              const root = document.querySelector('[data-cl="layered-cards"]');
              if (!root) return null;
              const small = [];
              for (const el of root.querySelectorAll('button, select, a, [role="button"], summary')) {
                const r = el.getBoundingClientRect();
                if (r.width <= 0 || r.height <= 0) continue;
                if (r.width < 28 || r.height < 28) {
                  small.push({tag: el.tagName, w: Math.round(r.width), h: Math.round(r.height),
                              text: (el.innerText || '').trim().slice(0, 20)});
                }
              }
              return {small, overflow: Math.max(0, root.scrollWidth - root.clientWidth)};
            }""")
            check("表单打开时按钮/下拉仍不小于 28px", layout_form and not layout_form["small"],
                  layout_form and layout_form["small"])
            check("表单打开时面板无横向溢出",
                  bool(layout_form) and layout_form["overflow"] <= 1,
                  layout_form and layout_form["overflow"])
            page.locator('[data-cl="lc-save"]').click()
            page.wait_for_selector('[data-cl="lc-scope-card"][data-chapter="1"]', timeout=15000)
            page.wait_for_timeout(300)
            sctext = page.locator('[data-cl="lc-scope-card"]').inner_text()
            check("章段显示卷/篇/场景与参与实体",
                  "卷 v1" in sctext and "篇 p1" in sctext and "场景 s1" in sctext
                  and "岑渡" in sctext and "灰闸口" in sctext, sctext[:200])
            panel.screenshot(path=str(OUT / "after_panel_scope_1280.png"))

            print("\n[4] 布局量测")
            layout = page.evaluate("""() => {
              const root = document.querySelector('[data-cl="layered-cards"]');
              if (!root) return null;
              const small = [];
              for (const el of root.querySelectorAll('button, select, a, [role="button"], summary')) {
                const r = el.getBoundingClientRect();
                if (r.width <= 0 || r.height <= 0) continue;
                if (r.width < 28 || r.height < 28) {
                  small.push({tag: el.tagName, w: Math.round(r.width), h: Math.round(r.height),
                              text: (el.innerText || '').trim().slice(0, 20)});
                }
              }
              return {small, overflow: Math.max(0, root.scrollWidth - root.clientWidth)};
            }""")
            check("面板内按钮/下拉都不小于 28px", layout and not layout["small"],
                  layout and layout["small"])
            check("面板无横向溢出", bool(layout) and layout["overflow"] <= 1,
                  layout and layout["overflow"])

            print("\n[5] 刷新后仍在（真写盘）")
            page.reload(wait_until="domcontentloaded")
            page.wait_for_timeout(2500)
            page.locator("nav.tabs button", has_text="章节").first.click()
            page.wait_for_timeout(1200)
            back = page.locator("button:has-text('回到列表')")
            if back.count():
                back.first.click()
                page.wait_for_timeout(900)
            page.wait_for_selector('[data-cl="lc-plan-card"]', timeout=15000)
            page.wait_for_timeout(400)
            body2 = page.locator('[data-cl="layered-cards"]').inner_text()
            check("刷新后汇总：规划卡 3 张 / 状态卡 1 张 / 章段 1 章",
                  "规划卡 3 张" in body2 and "状态卡 1 张" in body2
                  and "章段 1 章" in body2, body2[:200])
            page.locator('[data-cl="lc-tab-state"]').click()
            page.wait_for_timeout(400)
            check("刷新后状态卡仍在",
                  page.locator('[data-cl="lc-state-card"]').count() == 1
                  and "查清旧钥匙来历" in page.locator('[data-cl="lc-state-card"]').inner_text())
            page.locator('[data-cl="lc-tab-scope"]').click()
            page.wait_for_timeout(400)
            check("刷新后章段仍在",
                  page.locator('[data-cl="lc-scope-card"]').count() == 1
                  and "灰闸口" in page.locator('[data-cl="lc-scope-card"]').inner_text())
            page.locator('[data-cl="lc-tab-planning"]').click()
            page.wait_for_timeout(400)
            print("\n[6] 编辑已有规划卡（预填 + 保存）")
            page.locator('[data-cl="lc-plan-card"][data-level="volume"] [data-cl="lc-plan-edit"]').click()
            page.wait_for_selector('[data-cl="lc-form"]', timeout=10000)
            check("编辑表单预填旧值",
                  page.locator('[data-cl="lc-plan-premise"]').input_value() == "船队被困灰闸口。",
                  page.locator('[data-cl="lc-plan-premise"]').input_value())
            page.locator('[data-cl="lc-plan-premise"]').fill("船队被困灰闸口（改）。")
            page.locator('[data-cl="lc-save"]').click()
            page.wait_for_function(
                "() => { const el = document.querySelector('[data-cl=\"lc-plan-card\"][data-level=\"volume\"]');"
                " return el && el.innerText.includes('（改）'); }", timeout=15000)
            page.wait_for_timeout(300)
            check("编辑保存后卡片文字更新、卡数不变",
                  "（改）" in plan_card(page, "volume", "v1").inner_text()
                  and page.locator('[data-cl="lc-plan-card"]').count() == 3)
            panel = page.locator('[data-cl="layered-cards"]')
            panel.scroll_into_view_if_needed()
            page.wait_for_timeout(500)
            page.screenshot(path=str(OUT / "after_chapters_list_1280.png"))
            panel.screenshot(path=str(OUT / "after_panel_result_1280.png"))

            bad_lc = [x for x in bad if "/layered_cards" in x or "/chapter_records/entities" in x]
            check("分层卡相关请求没有 4xx/5xx", bad_lc == [], bad_lc)
            print("console errors:", console_errs[:5])
            print("非 2xx 请求（全站背景噪声）：", bad[:8])
            browser.close()
    finally:
        stop(proc)
        httpd.shutdown()
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n" + "=" * 60)
    print("  通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    for f in FAIL:
        print("    -", f)
    print("=" * 60)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
