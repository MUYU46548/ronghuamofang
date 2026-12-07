# -*- coding: utf-8 -*-
"""结构指标闭环的界面判据（2026-12-07）。

## 为什么要这条

后端 `utils/judge/locate.py` 已经能“定位到段 + 改前改后对照”，
但如果界面上没有入口，那它等于不存在。这条验的是**用户真的能看到并用上**：

1. 老口径（15 条，缺 J16–J21）时，审稿页说清“缺哪几项”，并且**有按钮**；
2. 点“补齐口径表”→ 请求真发出去、状态真的变了（缺项消失）；
3. 越线项出现后，有“定位到第几段”按钮；点开能看到**第几段 + 摘录**；
4. 定位结果里没有创作判断词（“该删 / 建议”那类）——那是作者的决定。

## 为什么用 mock 而不是真后端

真实工作区里口径表已经是作者的数据，e2e 不该改它。mock（`mock_nf_api_state.py`）
里加了 `/review/structure`、`/review/structure/locate`、`/judge/caliber/upgrade`
三个端点，形状照真后端。

用法：python tests/e2e/e2e_structure_loop.py
"""
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PASS, FAIL = [], []


def check(name, cond, extra=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(extra)[:220]) if extra else ""))


def free_port(start=8530):
    import socket
    for p in range(start, start + 120):
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", p))
            return p
        except OSError:
            continue
        finally:
            s.close()
    raise RuntimeError("没有空闲端口")


def serve_dist(port):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import threading
    from urllib.parse import urlparse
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


def main():
    dist = ROOT / "console" / "renderer" / "dist"
    if not (dist / "index.html").is_file():
        print("[SKIP] 没有构建产物（先在 console 里 npm run build）")
        return 0

    out_dir = ROOT / "docs" / "screens" / "ui-round" / "structure-loop"
    out_dir.mkdir(parents=True, exist_ok=True)

    # 真前端 + mock 后端（mock 是**真 HTTP**，不是页面内劫持 —— 与 run_all.py 同一套）
    site_port = free_port(8530)
    api_port = free_port(9200)
    site = "http://127.0.0.1:%d" % site_port
    api = "http://127.0.0.1:%d" % api_port

    httpd = serve_dist(site_port)
    log_fh = open(out_dir / "mock.log", "wb")
    mock = subprocess.Popen(
        [sys.executable, str(ROOT / "tests" / "e2e" / "mock_nf_api_state.py"),
         "--port", str(api_port)],
        stdout=log_fh, stderr=subprocess.STDOUT, cwd=str(ROOT),
        env={**{k: v for k, v in __import__("os").environ.items()
                if k not in ("NF_ROOT",)}, "PYTHONIOENCODING": "utf-8"})

    def shoot(page, name):
        p = out_dir / ("%s.png" % name)
        page.screenshot(path=str(p))
        print("    图 →", p)

    try:
        import urllib.request
        deadline = time.time() + 25
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(api + "/health", timeout=0.6):
                    break
            except Exception:                                # noqa: BLE001
                if mock.poll() is not None:
                    print("[FAIL] mock 起不来，日志：", out_dir / "mock.log")
                    return 1
                time.sleep(0.3)

        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, args=["--no-proxy-server"])
            ctx = browser.new_context(viewport={"width": 1440, "height": 960})
            ctx.add_init_script("window.__NF_API_BASE__ = %s;" % json.dumps(api))
            page = ctx.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)[:200]))

            page.goto(site, wait_until="domcontentloaded")
            page.wait_for_timeout(2000)
            if page.locator(".disclaimer-mask").count():
                page.locator(".disclaimer-body").evaluate(
                    "el => { el.scrollTop = el.scrollHeight; }")
                page.wait_for_timeout(250)
                cb = page.locator(".disclaimer-check input")
                if cb.count():
                    cb.first.check()
                page.locator("button:has-text('我已阅读并同意')").first.click()
                page.wait_for_timeout(500)

            # 结构指标块（ReviewLedgerPanel）挂在**章节**页的**列表视图**里，
            # 不在审阅台、也不在审稿页 —— 本轮实测确认：
            #   ① 第一版按“审稿”找 → 那是另一个页面；
            #   ② 章节页默认进的是审阅台三栏 → 也看不到；
            #   ③ 必须点“回到列表”才渲染 `ReviewLedgerPanel`。
            page.click("nav.tabs button:has-text('章节')")
            page.wait_for_timeout(2200)
            back = page.locator("button:has-text('回到列表')")
            if back.count():
                back.first.click()
                page.wait_for_timeout(1500)

            # 它在列表视图的很下面（前面有一致性账本、质量趋势…），
            # `inner_text` 不会自动滚 —— 必须先滚过去，否则判据看到的是页首。
            panel = page.locator(".rl-block-head", has_text="结构指标")
            if panel.count():
                panel.first.scroll_into_view_if_needed()
                page.wait_for_timeout(800)

            # ---------- 1. 老口径：说清缺哪几项 + 有按钮 ----------
            # ⚠️ 判据只认**结构指标这一块**的文字，不拿全页 inner_text 匹配 ——
            # 全页匹配会把别的面板里出现的“第 3 段”“J16”也当命中，判据就假绿。
            blk = page.locator(".rl-block-head", has_text="结构指标").first
            blk_text = blk.evaluate(
                "el => { let n = el.parentElement || el;"
                " return (n.innerText || ''); }")
            # 界面文案已改成大白话（“检查标准里还没有 J16…”）——
            # 判据跟着改，别去匹配一个已经不存在的说法。
            check("结构指标块说清“检查标准里还没有 J16…”",
                  "检查标准里还没有" in blk_text and "J16" in blk_text,
                  blk_text[:260].replace("\n", " | "))

            up_btn = page.locator("[data-f='caliber-upgrade']")
            check("有“补齐检查项”按钮（不是只说“先升级”）", up_btn.count() == 1,
                  up_btn.count())
            shoot(page, "1_missing_criteria_with_button")

            # ---------- 2. 点它 → 状态真变 ----------
            posts = []
            page.on("request", lambda r: posts.append(r.url) if r.method == "POST" else None)
            if up_btn.count():
                up_btn.first.click()
                page.wait_for_timeout(1500)
                check("点了真的发了 /judge/caliber/upgrade",
                      any("/judge/caliber/upgrade" in u for u in posts),
                      [u for u in posts if "caliber" in u][:3])
                blk_text2 = blk.evaluate(
                    "el => (el.parentElement || el).innerText || ''")
                check("补齐后“检查标准里还没有”消失",
                      "检查标准里还没有" not in blk_text2, blk_text2[:260].replace("\n", " | "))
                check("补齐后六项指标露出来（不再是缺口径态）",
                      "对话段占比" in blk_text2 or "问号占对白" in blk_text2, "")
                shoot(page, "2_after_upgrade")

            # ---------- 3. 越线项 → 定位按钮 → 段号 ----------
            loc_btn = page.locator("[data-f='structure-locate']")
            check("有“定位到第几段”按钮", loc_btn.count() == 1, loc_btn.count())
            if loc_btn.count():
                loc_btn.first.click()
                page.wait_for_timeout(1500)
                # 同样只认结构指标块里的文字
                blk_text3 = blk.evaluate(
                    "el => (el.parentElement || el).innerText || ''")
                check("定位结果里出现具体段号（第 N 段）",
                      "第 3 段" in blk_text3 or "第 7 段" in blk_text3,
                      blk_text3[-400:].replace("\n", " | "))
                check("定位结果带摘录（能看到那几段的开头）",
                      "雾从港口爬上来" in blk_text3 or "他把箱子推到墙角" in blk_text3,
                      blk_text3[-300:].replace("\n", " | "))
                shoot(page, "3_located_to_paragraphs")

                # ---------- 4. 不许猜创作结论 ----------
                banned = [w for w in ("该删", "建议删", "应该删掉", "必须删")
                          if w in blk_text3]
                check("定位结果里没有“该删”这类创作判断", not banned, banned)

            check("全程没有 JS 异常", not errors, errors[:3])
            browser.close()
    finally:
        try:
            mock.terminate()
            mock.wait(timeout=6)
        except Exception:                                    # noqa: BLE001
            pass
        log_fh.close()
        try:
            httpd.shutdown()
        except Exception:                                    # noqa: BLE001
            pass

    print("\n%d 通过 / %d 失败" % (len(PASS), len(FAIL)))
    for f in FAIL:
        print("    -", f)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
