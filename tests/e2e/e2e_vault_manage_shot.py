# -*- coding: utf-8 -*-
"""设定库条两个入口的截图验收（2026-12-07，作者第 3/4 条）。

## 要证明的两件事

1. **“管理我的库”落到真地方**：作者原话“点下去后打不开任何管理界面，而是跳转到
   设置中的无关界面”。旧实现只换到设置页（默认停在“引擎与模型”），库列表在
   “风格与提示词”那一页 —— 所以判据是：点完之后**当前设置分类就是
   风格与提示词**，且“我的库/库在哪”这些字真的在屏幕上。
2. **“从库同步”有二次确认**：作者原话“这到底是什么高危操作？是否有二次确认？”
   判据是：点同步 → 出现确认框、**没有**发出 `POST /setting/vault_merge`；
   点“取消”后仍然没有发出。

全程用**临时项目根**（不碰作者的工作区），e2e 许可旁路 `NF_LICENSE_ACK=1`。

用法：
    python tests/e2e/e2e_vault_manage_shot.py --tag after
    python tests/e2e/e2e_vault_manage_shot.py --tag before   # 老代码的对照图
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "console" / "renderer" / "dist"
VIEWPORT = {"width": 1280, "height": 900}

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PASS, FAIL = [], []


def check(name, cond, extra=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(extra)[:220]) if extra else ""))


def free_port(start):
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
    dres = DIST.resolve()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            u = urlparse(self.path)
            f = DIST / "index.html" if u.path == "/" else DIST / u.path.lstrip("/")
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


def build_root():
    """临时项目根：已绑一个**本地假库**（两篇 md），有可合并的设定。"""
    root = Path(tempfile.mkdtemp(prefix="nf_ui_vaultmgr_"))
    vault = root / "假库"
    (vault / "设定" / "人物").mkdir(parents=True)
    (vault / "设定" / "人物" / "沈砚.md").write_text(
        "---\nname: 沈砚\n---\n\n# 沈砚\n\n旧城修表匠。\n", encoding="utf-8")
    (vault / "设定" / "地点").mkdir(parents=True)
    (vault / "设定" / "地点" / "雾港.md").write_text(
        "---\nname: 雾港\n---\n\n# 雾港\n\n终年起雾的港口。\n", encoding="utf-8")

    (root / "config").mkdir()
    (root / "config" / "project.yaml").write_text(
        "book:\n  name: 雾港纪\n  genre: 悬疑\n  chapters: 12\n  target_words: 90000\n",
        encoding="utf-8")
    (root / "config" / "system.yaml").write_text(
        "engine: dsh\n"
        "dsh:\n  profile: headless\n"
        "chapter:\n  target_words: [4000, 7200]\n",
        encoding="utf-8")
    (root / "config" / "system.local.yaml").write_text(
        "obsidian:\n  vault_path: %s\n  skip_dirs: []\n"
        % json.dumps(vault.as_posix()), encoding="utf-8")
    (root / "data" / "state").mkdir(parents=True)
    (root / "data" / "setting").mkdir(parents=True)
    (root / "data" / "setting" / "setting.json").write_text(
        json.dumps({"characters": [{"name": "沈砚", "identity": ""}],
                    "world": [], "plot_fragments": [], "timeline": []},
                   ensure_ascii=False), encoding="utf-8")
    (root / "materials" / "raw").mkdir(parents=True)
    return root


def take(page, out_dir, name, full=False):
    p = out_dir / ("%s.png" % name)
    page.screenshot(path=str(p), full_page=full)
    print("    图 →", p)
    return p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="after")
    ap.add_argument("--out", default=str(ROOT / "docs" / "screens" / "ui-round"))
    args = ap.parse_args()

    if not (DIST / "index.html").is_file():
        print("[SKIP] 没有构建产物（先在 console 里 npm run build）")
        return 0

    out_dir = Path(args.out) / ("vault-manage-" + args.tag)
    out_dir.mkdir(parents=True, exist_ok=True)

    site_port = free_port(8230)
    api_port = free_port(8940)
    site = "http://127.0.0.1:%d" % site_port
    api = "http://127.0.0.1:%d" % api_port
    tmp_root = build_root()
    httpd = serve_dist(site_port)

    log_fh = open(out_dir / "nf_api.log", "wb")
    env = {k: v for k, v in os.environ.items() if k != "NF_ROOT"}
    env["NF_LICENSE_ACK"] = "1"
    api_proc = subprocess.Popen(
        [sys.executable, str(ROOT / "scripts" / "nf_api.py"),
         "--port", str(api_port), "--root", str(tmp_root)],
        stdout=log_fh, stderr=subprocess.STDOUT, cwd=str(ROOT), env=env)

    try:
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                import urllib.request
                with urllib.request.urlopen(api + "/health", timeout=0.6):
                    break
            except Exception:                                # noqa: BLE001
                if api_proc.poll() is not None:
                    print("[FAIL] nf_api 起不来，日志：", out_dir / "nf_api.log")
                    return 1
                time.sleep(0.3)

        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, args=["--no-proxy-server"])
            ctx = browser.new_context(viewport=VIEWPORT, device_scale_factor=1)
            ctx.add_init_script("window.__NF_API_BASE__ = %s;" % json.dumps(api))
            page = ctx.new_page()

            # 记录所有发出去的 POST，用来证明“确认框出现时一个请求都没发”
            posts = []
            page.on("request", lambda r: posts.append(r.url) if r.method == "POST" else None)

            page.goto(site, wait_until="domcontentloaded")
            page.wait_for_timeout(1800)
            if page.locator(".disclaimer-mask").count():
                page.locator(".disclaimer-body").evaluate(
                    "el => { el.scrollTop = el.scrollHeight; }")
                page.wait_for_timeout(250)
                cb = page.locator(".disclaimer-check input")
                if cb.count():
                    cb.first.check()
                page.locator("button:has-text('我已阅读并同意')").first.click()
                page.wait_for_timeout(500)

            # ---------- ① 设定页的“设定库”卡 ----------
            page.click("nav.tabs button:has-text('设定')")
            page.wait_for_timeout(1500)
            bar = page.locator("[data-f='setting-vault-bar']")
            check("设定页出现“设定库”卡", bar.count() > 0, bar.count())
            take(page, out_dir, "1_story_vault_bar")

            # ---------- ② 点“管理我的库” → 必须落到真的管理界面 ----------
            posts.clear()
            page.click("[data-f='setting-vault-bar'] button:has-text('管理我的库')")
            page.wait_for_timeout(1400)
            take(page, out_dir, "2_after_click_manage")

            # 判据：当前设置分类 = 风格与提示词（不是默认的“引擎与模型”）
            nav_on = page.evaluate(
                "() => { const b = document.querySelector('nav.set-nav .set-nav-btn.on');"
                " return b ? (b.textContent || '').trim() : ''; }")
            check("落在设置页的 风格与提示词 分类", nav_on == "风格与提示词", nav_on)
            body = page.inner_text("body")
            check("屏幕上真能看到库管理内容（库在哪 / 我的库 / 设定目录）",
                  ("库在哪" in body) and ("设定目录" in body), body[:160].replace("\n", " | "))

            # 判据不止“同在一页”：**库那一块必须进视口**。作者抱怨的是“跳到了无关
            # 界面”，而风格与提示词那页最上面全是文体/提示词 —— 不滚过去等于没跳对。
            inview = page.evaluate(
                "() => { const el = document.querySelector('.vault-path-box');"
                " if (!el) return null;"
                " const r = el.getBoundingClientRect();"
                " return {top: Math.round(r.top), bottom: Math.round(r.bottom),"
                "         vh: window.innerHeight}; }")
            check("库管理那一块真的滚进了视口（不是停在页首）",
                  bool(inview) and inview["top"] < inview["vh"] and inview["bottom"] > 0,
                  inview)
            take(page, out_dir, "2b_vault_block_in_view")

            # ---------- ③ 同步的二次确认 ----------
            page.click("nav.tabs button:has-text('设定')")
            page.wait_for_timeout(1200)
            if page.locator("[data-f='setting-vault-bar'] button:has-text('从库同步')").count():
                posts.clear()
                page.click("[data-f='setting-vault-bar'] button:has-text('从库同步')")
                page.wait_for_timeout(700)
                take(page, out_dir, "3_after_sync_dialog")

                dlg = page.locator("[role='dialog'], .ui-dialog-close")
                has_dlg = page.locator("text=从设定库同步（合并）到这本书？").count() > 0
                check("点“从库同步”弹出二次确认框", has_dlg, page.inner_text("body")[:120])
                leaked = [u for u in posts if "/setting/vault_merge" in u]
                check("确认之前**没有**发出合并请求", not leaked, leaked[:3])

                # 取消之后也不许发
                if page.locator("button:has-text('取消')").count():
                    posts.clear()
                    page.locator("button:has-text('取消')").first.click()
                    page.wait_for_timeout(600)
                    leaked2 = [u for u in posts if "/setting/vault_merge" in u]
                    check("点“取消”之后仍然没有发出合并请求", not leaked2, leaked2[:3])
            else:
                check("设定库条有“从库同步”按钮", False, "没找到按钮（库未绑定？）")
                take(page, out_dir, "3_no_sync_button")

            browser.close()
    finally:
        try:
            api_proc.terminate()
            api_proc.wait(timeout=8)
        except Exception:                                    # noqa: BLE001
            pass
        log_fh.close()
        try:
            httpd.shutdown()
        except Exception:                                    # noqa: BLE001
            pass
        shutil.rmtree(tmp_root, ignore_errors=True)

    print("\n%d 通过 / %d 失败" % (len(PASS), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
