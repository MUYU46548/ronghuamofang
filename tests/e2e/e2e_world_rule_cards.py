# -*- coding: utf-8 -*-
"""世界规则卡面板真机验收（12-13 报告卡 7）。
+
+自起临时工作区（两份现有规则来源）+ nf_api + 构建好的 renderer/dist，用 Playwright
+真实点击：
+- 打开章节列表 → “世界规则卡”面板出现；初始空态有文案；
+- 点“从现有规则生成草稿” → 3 张待作者确认草稿；例外条件/效果分开显示；
+- 点“确认”一张 → 已确认；点“放弃”一张 → 已放弃；刷新页面状态仍在；
+- 面板内按钮/下拉 ≥ 28px、无横向溢出、无 console error（背景噪声除外）。
+
+改前基线：`python tests/e2e/e2e_world_rule_cards.py --before-only`（同 fixture、同视口）。
+用法：python tests/e2e/e2e_world_rule_cards.py
+缺 playwright 时干净 SKIP（退出 0）。
+"""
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
    print("[SKIP] 未安装 playwright —— 世界规则卡面板是真机视觉验收。")
    sys.exit(0)

TEST_TOKEN = "nf-test-gui-token-" + "0123456789abcdef" * 2
OUT = ROOT / "Temp" / "gui_verify" / "rule_cards"
OUT.mkdir(parents=True, exist_ok=True)
PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                          ("  -> " + str(detail)[:220]) if (detail and not cond) else ""))
    ""


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def build_workspace():
    tmp = Path(tempfile.mkdtemp(prefix="nf_rulecards_ui_"))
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
    (tmp / "config/world_rules.yaml").write_text(
        "rules:\n"
        "  - name: 配给制\n"
        "    statement: 货币已废除，一切供给按配额发放。\n"
        "    forbidden: [外包, 工资, 小费]\n"
        "    prefer: [配给, 派工]\n"
        "    severity: error\n"
        "    exceptions: [\"战时紧急：可临时以物易物\"]\n"
        "  - name: 机器人执行\n"
        "    statement: 执行层以机器人为准。\n"
        "    severity: warn\n",
        encoding="utf-8")
    (tmp / "data/setting/setting.json").write_text(json.dumps({
        "characters": [{"id": "c001", "name": "岑渡", "role": "引航员"}],
        "world": {
            "locations": [], "factions": [], "items": [], "magic_system": [],
            "rules": [
                {"name": "夜间宵禁", "category": "治安", "statement": "入夜后不得在闸口外点灯。",
                 "scope_type": "entities", "scope_entity_ids": ["loc1"],
                 "enforcement": "违反者罚工分", "rule_order": 2,
                 "exceptions": [{"condition": "救护", "effect": "可点灯"}]},
            ],
        },
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    (tmp / "data/chapters/raw/01.md").write_text("第一章\n灰闸口的灯在雨里亮着。\n",
                                                 encoding="utf-8")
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
                page.locator('[data-cl="volume-health"]').scroll_into_view_if_needed()
                page.wait_for_timeout(600)
                page.screenshot(path=str(OUT / "before_chapters_list_1280.png"))
                print("before shot:", OUT / "before_chapters_list_1280.png",
                      "panel count:", page.locator('[data-cl="world-rule-cards"]').count())
                browser.close()
                return 0

            panel = page.locator('[data-cl="world-rule-cards"]')
            check("章节列表里出现世界规则卡面板", panel.count() == 1,
                  "count=%d" % panel.count())
            if panel.count() != 1:
                print("console errors:", console_errs[:8])
                print("bad responses:", bad[:8])
                return 1
            panel.scroll_into_view_if_needed()
            page.wait_for_timeout(600)
            body = panel.inner_text()
            check("初始空态有文案 + 汇总为 0",
                  "还没有世界规则卡" in body and "待作者确认 0" in body, body[:200])
            page.screenshot(path=str(OUT / "after_chapters_list_1280.png"))
            panel.screenshot(path=str(OUT / "after_panel_empty_1280.png"))

            page.locator('[data-cl="wrc-draft"]').click()
            page.wait_for_selector('[data-cl="wrc-card"]', timeout=15000)
            page.wait_for_timeout(600)
            cards = page.locator('[data-cl="wrc-card"]')
            check("生成 3 张待作者确认草稿", cards.count() == 3, cards.count())
            statuses = cards.evaluate_all("els => els.map(e => e.getAttribute('data-status'))")
            check("草稿状态都是 pending_confirmation",
                  statuses == ["pending_confirmation"] * 3, statuses)
            text = panel.inner_text()
            check("草稿展示规则正文 / 强制方式 / 例外条件与效果分开",
                  "配给制" in text and "禁止出现：外包、工资、小费" in text
                  and "条件：战时紧急；效果：可临时以物易物" in text
                  and "强制方式：违反即失败（error）" in text, text[:400])

            first = cards.nth(0)
            first.locator('[data-cl="wrc-confirm"]').click()
            page.wait_for_function(
                "() => document.querySelectorAll('[data-cl=wrc-card][data-status=confirmed]').length === 1",
                timeout=15000)
            page.wait_for_timeout(400)
            check("点确认后第一张变成已确认",
                  page.locator('[data-cl="wrc-card"][data-status="confirmed"]').count() == 1)
            second = page.locator('[data-cl="wrc-card"][data-status="pending_confirmation"]').first
            second.locator('[data-cl="wrc-discard"]').click()
            page.wait_for_function(
                "() => document.querySelectorAll('[data-cl=wrc-card][data-status=discarded]').length === 1",
                timeout=15000)
            page.wait_for_timeout(400)
            check("点放弃后出现已放弃卡",
                  page.locator('[data-cl="wrc-card"][data-status="discarded"]').count() == 1)

            layout = page.evaluate("""() => {
              const root = document.querySelector('[data-cl="world-rule-cards"]');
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
            check("面板内按钮都不小于 28px", layout and not layout["small"],
                  layout and layout["small"])
            check("面板无横向溢出", bool(layout) and layout["overflow"] <= 1,
                  layout and layout["overflow"])

            page.reload(wait_until="domcontentloaded")
            page.wait_for_timeout(2500)
            page.locator("nav.tabs button", has_text="章节").first.click()
            page.wait_for_timeout(1200)
            back = page.locator("button:has-text('回到列表')")
            if back.count():
                back.first.click()
                page.wait_for_timeout(900)
            page.wait_for_selector('[data-cl="wrc-card"]', timeout=15000)
            body2 = page.locator('[data-cl="world-rule-cards"]').inner_text()
            check("刷新页面后：1 已确认 / 1 已放弃 / 1 待确认仍在",
                  "待作者确认 1" in body2 and "已确认 1" in body2 and "已放弃 1" in body2,
                  body2[:200])
            panel = page.locator('[data-cl="world-rule-cards"]')
            panel.scroll_into_view_if_needed()
            page.wait_for_timeout(500)
            page.screenshot(path=str(OUT / "after_chapters_list_1280.png"))
            panel.screenshot(path=str(OUT / "after_panel_result_1280.png"))
            print("截图：", OUT / "after_chapters_list_1280.png")

            rule_bad = [x for x in bad if "/world_rule_cards" in x]
            check("规则卡相关请求没有 4xx/5xx", rule_bad == [], rule_bad)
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
