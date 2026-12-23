# -*- coding: utf-8 -*-
"""章后检查面板真机验收（2026-12-23，第十三批接线）。

自起临时工作区（设定 + 规则 + 一条章后心理状态记录 + 正文）+ nf_api
（NF_API_ALLOW_FAKE=1，安全假模型）+ 构建好的 renderer/dist，用 Playwright 真实点击：
- 章节列表 → “章后检查”面板出现；读章号 1 的 options：2 条世界规则 + 1 条心理状态记录；
- 不勾任何资料时“开始检查”禁用（不会自动调模型）；
- 勾选规则 + 记录 → 点“开始检查” → 后台 job（假模型）→ 结果区显示 2 条疑点、
  丢弃 0 条、固定版本 revision、引文/来源；其余类别显示“没有疑点”；
- 只读：chapter_records.json / 正文 / 设定原字节不变；
- 布局：按钮/下拉 ≥ 28px、无横向溢出；刷新页面后选项仍在；
- 截图落盘 Temp/gui_verify/chapter_check/。

改前基线：`python tests/e2e/e2e_chapter_check.py --before-only`（同 fixture、同视口）。
用法：python tests/e2e/e2e_chapter_check.py
缺 playwright 时干净 SKIP（退出 0）。
"""
import hashlib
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
    print("[SKIP] 未安装 playwright —— 章后检查面板是真机视觉验收。")
    sys.exit(0)

TEST_TOKEN = "nf-test-gui-token-" + "0123456789abcdef" * 2
OUT = ROOT / "Temp" / "gui_verify" / "chapter_check"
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


def _hash(path):
    p = Path(path)
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None


def build_workspace():
    from utils import chapter_records as CR
    tmp = Path(tempfile.mkdtemp(prefix="nf_chcheck_ui_"))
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
        "    forbidden: [外包]\n"
        "    severity: error\n"
        "    exceptions: [\"战时紧急：可临时以物易物\"]\n"
        "  - name: 夜间宵禁\n"
        "    statement: 入夜后不得在闸口外点灯。\n"
        "    forbidden: [夜灯]\n"
        "    severity: warn\n",
        encoding="utf-8")
    # 规则源优先级（2026-12-23）：确认规则卡 → 章后检查；这里两张都确认，
    # 验证界面读的是确认卡而不是旧规则表。
    from utils import world_rule_cards as WRC
    okd, draft = WRC.draft_from_sources(tmp, confirmed=True)
    assert okd and draft.get("created") == 2, draft
    for card in draft.get("cards") or []:
        okc, _ = WRC.confirm_card(tmp, card.get("id"), confirmed=True)
        assert okc, card
    (tmp / "data/setting/setting.json").write_text(json.dumps({
        "characters": [
            {"id": "c001", "name": "岑渡", "role": "引航员"},
            {"id": "c002", "name": "沈灯", "role": "记录员"},
        ],
        "world": {"locations": [{"id": "loc1", "name": "灰闸口"}],
                  "factions": [], "items": [], "magic_system": [], "rules": []},
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    (tmp / "data/chapters/raw/01.md").write_text(
        "第一章\n岑渡在灰闸口捡到旧钥匙。\n", encoding="utf-8")
    ok, res = CR.save_state_change(
        tmp, chapter=1, kind="mental", subject_id="character:c001",
        quote="岑渡在灰闸口捡到旧钥匙。", from_value="警觉", to_value="慌乱",
        confirmed=True)
    assert ok, res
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
    env = dict(os.environ, NF_GUI_TOKEN=TEST_TOKEN, NF_LICENSE_ACK="1",
               NF_API_ALLOW_FAKE="1")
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


def layout_metrics(page):
    return page.evaluate("""() => {
      const root = document.querySelector('[data-cl="chapter-check"]');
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


def main():
    before_only = "--before-only" in sys.argv
    tmp = build_workspace()
    watched = ("data/state/chapter_records.json", "data/chapters/raw/01.md",
               "data/setting/setting.json")
    before = {rel: _hash(tmp / rel) for rel in watched}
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
                anchor = page.locator('[data-cl="layered-cards"]')
                if anchor.count():
                    anchor.scroll_into_view_if_needed()
                page.wait_for_timeout(700)
                page.screenshot(path=str(OUT / "before_chapters_list_1280.png"))
                print("before shot:", OUT / "before_chapters_list_1280.png",
                      "panel count:", page.locator('[data-cl="chapter-check"]').count())
                browser.close()
                return 0

            panel = page.locator('[data-cl="chapter-check"]')
            check("章节列表里出现章后检查面板", panel.count() == 1,
                  "count=%d" % panel.count())
            if panel.count() != 1:
                print("console errors:", console_errs[:8])
                print("bad responses:", bad[:8])
                return 1
            panel.scroll_into_view_if_needed()
            page.wait_for_selector('[data-cl="cc-rule"]', timeout=15000)
            page.wait_for_selector('[data-cl="cc-record"][data-kind="mental_state"]',
                                   timeout=15000)
            page.wait_for_timeout(400)
            body = panel.inner_text()
            check("读章号 1 的 options：2 条世界规则 + 1 条心理状态记录",
                  page.locator('[data-cl="cc-rule"]').count() == 2
                  and page.locator('[data-cl="cc-record"][data-kind="mental_state"]').count() == 1,
                  (page.locator('[data-cl="cc-rule"]').count(),
                   page.locator('[data-cl="cc-record"]').count()))
            check("界面标出规则来自已确认的世界规则卡",
                  "规则来自已确认的世界规则卡" in body, body[:300])
            check("本章有正文提示 + 初始空态 + 未勾选",
                  "本章有正文" in body and "先勾选要对照的规则或状态记录" in body
                  and "已勾选 0 条资料" in body, body[:220])
            check("没勾资料时“开始检查”禁用（不会自动调模型）",
                  page.locator('[data-cl="cc-run"]').is_disabled())
            check("没有可勾选的类别显示说明（物品归属/人物关系）",
                  "还没有可勾选的物品归属记录" in body
                  and "还没有可勾选的人物关系状态记录" in body, body[:400])
            check("心里状态记录显示人物与起止状态",
                  "岑渡：警觉 → 慌乱" in page.locator(
                      '[data-cl="cc-record"][data-kind="mental_state"]').inner_text())
            page.screenshot(path=str(OUT / "after_chapters_list_1280.png"))
            panel.screenshot(path=str(OUT / "after_panel_options_1280.png"))

            print("\n[1] 勾选资料（不点按钮不会调模型）")
            page.locator('[data-cl="cc-rule"] input').first.check()
            page.locator('[data-cl="cc-record"][data-kind="mental_state"] input').first.check()
            page.wait_for_timeout(300)
            check("勾选 2 条后按钮可用、计数正确",
                  "已勾选 2 条资料" in panel.inner_text()
                  and not page.locator('[data-cl="cc-run"]').is_disabled())
            check("勾选后仍未出现检查结果（没点按钮不发请求）",
                  page.locator('[data-cl="cc-result"]').count() == 0)
            panel.screenshot(path=str(OUT / "after_panel_selected_1280.png"))

            print("\n[2] 开始检查（假模型）→ 疑点 + 丢弃计数 + 固定版本")
            page.locator('[data-cl="cc-run"]').click()
            page.wait_for_selector('[data-cl="cc-result"]', timeout=20000)
            page.wait_for_timeout(400)
            rtext = page.locator('[data-cl="cc-result"]').inner_text()
            findings = page.locator('[data-cl="cc-finding"]')
            check("结果区：2 条疑点 / 丢弃 0 条",
                  "疑点 2 条" in rtext and "丢弃 0 条" in rtext and findings.count() == 2,
                  rtext[:240])
            cats = findings.evaluate_all("els => els.map(e => e.getAttribute('data-category'))")
            check("疑点分到世界规则与人物心理状态两类",
                  sorted(cats) == ["mental_state", "world_rules"], cats)
            check("结果带固定版本 revision 且显示逐字引文/来源/说明",
                  "revision" in rtext and "第一章" in rtext
                  and "来源：rule:" in rtext and "（假客户端）" in rtext, rtext[:500])
            check("其余两类显示“这一类没有疑点”",
                  rtext.count("这一类没有疑点") == 2, rtext[-300:])
            check("假模型没有返回心理状态建议（结果不虚构）",
                  page.locator('[data-cl="cc-suggestion"]').count() == 0)
            check("结果区写明只读、要点确认才入账",
                  "只读" in rtext and "确认并保存" in rtext and "才入账" in rtext)
            panel.screenshot(path=str(OUT / "after_panel_result_1280.png"))

            print("\n[2b] 带去章后记录：只填草稿、不自动保存")
            check("每条疑点都有“带去章后记录”按钮",
                  page.locator('[data-cl="cc-carry-finding"]').count() == findings.count(),
                  page.locator('[data-cl="cc-carry-finding"]').count())
            page.locator('[data-cl="cc-carry-finding"]').first.click()
            page.wait_for_selector('[data-cl="cr-draft-hint"]', timeout=10000)
            page.wait_for_timeout(300)
            hint = page.locator('[data-cl="cr-draft-hint"]').inner_text()
            issues_val = page.locator('[data-cl="cr-report-issues"]').input_value()
            quote_val = page.locator('[data-cl="cr-report-quote"]').input_value()
            check("带来后出现草稿提示，写明还没有入账",
                  "草稿" in hint and "还没有入账" in hint, hint)
            check("章报告草稿预填了疑点说明与原文引文",
                  len(issues_val.strip()) > 0 and "第一章" in quote_val,
                  (issues_val[:80], quote_val[:80]))
            check("只填表单、没有自动保存新记录",
                  page.locator('[data-cl="cr-record"]').count() == 0)
            page.locator('[data-cl="chapter-records"]').screenshot(
                path=str(OUT / "after_records_draft_1280.png"))

            print("\n[3] 只读：状态/正文/设定原字节不变")
            after = {rel: _hash(tmp / rel) for rel in watched}
            check("chapter_records.json / 正文 / 设定未被改", before == after,
                  {k: (before[k], after[k]) for k in before if before[k] != after[k]})

            print("\n[4] 布局量测")
            m = layout_metrics(page)
            check("面板内按钮/下拉都不小于 28px", m and not m["small"],
                  m and m["small"])
            check("面板无横向溢出", bool(m) and m["overflow"] <= 1,
                  m and m["overflow"])

            print("\n[5] 刷新页面后选项仍在（面板重新读 options）")
            page.reload(wait_until="domcontentloaded")
            page.wait_for_timeout(2500)
            page.locator("nav.tabs button", has_text="章节").first.click()
            page.wait_for_timeout(1200)
            back = page.locator("button:has-text('回到列表')")
            if back.count():
                back.first.click()
                page.wait_for_timeout(900)
            page.wait_for_selector('[data-cl="cc-rule"]', timeout=15000)
            page.wait_for_timeout(400)
            check("刷新后 options 重新读出 2 条规则 + 1 条记录",
                  page.locator('[data-cl="cc-rule"]').count() == 2
                  and page.locator('[data-cl="cc-record"][data-kind="mental_state"]').count() == 1)
            panel = page.locator('[data-cl="chapter-check"]')
            panel.scroll_into_view_if_needed()
            page.wait_for_timeout(500)
            page.screenshot(path=str(OUT / "after_chapters_list_1280.png"))
            panel.screenshot(path=str(OUT / "after_panel_reloaded_1280.png"))

            bad_cc = [x for x in bad if "/chapter_check" in x or "/jobs/" in x]
            check("章后检查相关请求没有 4xx/5xx", bad_cc == [], bad_cc)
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
