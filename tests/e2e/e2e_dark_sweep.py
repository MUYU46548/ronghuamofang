# -*- coding: utf-8 -*-
"""暗色主题逐页目检（2026-12-07，作者第 8 条：“深色模式全做好了没？”）。

## 判据（机器能判的部分）

对每个主要页面，在**暗色主题**下取三件事：

1. **对比度**：正文文字与其底色 ≥ 4.5:1，次要文字 ≥ 3:1（ui-loop 的硬基线）；
2. **没被漏掉的面板**：不能出现“浅底 + 浅字”（暗色下最常见的坏法），判据是
   任何不小于 200×40 的可见块，其文字色与背景色的对比度不得低于 2.0:1；
3. **一个都不许漏**：页面清单写死在这里，漏页本身就是缺陷。

截图落 `docs/screens/dark/`，供人复看。全程临时项目根，不碰作者工作区。

用法：
    python tests/e2e/e2e_dark_sweep.py
"""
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
VIEWPORT = {"width": 1440, "height": 900}

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PAGES = [
    ("pipeline", "流水线"),
    ("chapters", "章节"),
    ("materials", "素材"),
    ("story", "设定"),
    ("outline", "大纲"),
    ("review", "审稿"),
    ("refine", "精修"),
    ("style", "文风"),
    ("project", "项目"),
    ("settings", "设置"),
    ("cost", "成本"),
    ("inbox", "收件箱"),
]

PASS, FAIL = [], []


def check(name, cond, extra=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(extra)[:260]) if extra else ""))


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
    root = Path(tempfile.mkdtemp(prefix="nf_ui_dark_"))
    vault = root / "假库"
    (vault / "人物").mkdir(parents=True)
    (vault / "人物" / "沈砚.md").write_text(
        "---\nname: 沈砚\n---\n\n# 沈砚\n\n旧城修表匠。\n", encoding="utf-8")
    (root / "config").mkdir()
    (root / "config" / "project.yaml").write_text(
        "book:\n  name: 雾港纪\n  genre: 悬疑\n  chapters: 12\n  target_words: 90000\n",
        encoding="utf-8")
    (root / "config" / "system.yaml").write_text(
        "engine: dsh\ndsh:\n  profile: headless\n"
        "chapter:\n  target_words: [4000, 7200]\n", encoding="utf-8")
    (root / "config" / "system.local.yaml").write_text(
        "obsidian:\n  vault_path: %s\n  skip_dirs: []\n"
        % json.dumps(vault.as_posix()), encoding="utf-8")
    (root / "data" / "state").mkdir(parents=True)
    (root / "data" / "setting").mkdir(parents=True)
    (root / "data" / "setting" / "setting.json").write_text(
        json.dumps({"characters": [{"name": "沈砚", "identity": "修表匠"}],
                    "world": [], "plot_fragments": [], "timeline": []},
                   ensure_ascii=False), encoding="utf-8")
    for d in ("chapters/raw", "chapters/checked", "chapters/refined",
              "outline/chapters", "summaries", "merged", "review"):
        (root / "data" / d).mkdir(parents=True, exist_ok=True)
    (root / "data" / "chapters" / "raw" / "01.md").write_text(
        "# 第1章 雾起\n\n" + ("雾从港口爬上来，停在窗棂上。" * 60) + "\n", encoding="utf-8")
    (root / "materials" / "raw").mkdir(parents=True)
    (root / "materials" / "raw" / "素材.md").write_text(
        "# 角色：沈砚\n\n## 基本信息\n\n- 身份：修表匠\n", encoding="utf-8")
    return root


# 逐页量：对比度 + “浅底浅字”块
JS_CONTRAST = r"""
() => {
  const parse = (c) => {
    const m = String(c || '').match(/rgba?\(([\d.]+),\s*([\d.]+),\s*([\d.]+)(?:,\s*([\d.]+))?\)/);
    if (!m) return null;
    return { r: parseFloat(m[1]), g: parseFloat(m[2]), b: parseFloat(m[3]),
             a: m[4] === undefined ? 1 : parseFloat(m[4]) };
  };
  // 正确做法：把半透明层层**合成**到底色上（旧版直接拿 alpha<1 的 rgba 当不透明算，
  // 于是 rgba(155,143,196,0.08) 这种 8% 的淡色被当成一整块中灰 —— 全站假红）。
  const over = (top, bottom) => {
    const a = top.a + bottom.a * (1 - top.a);
    if (a === 0) return { r: 0, g: 0, b: 0, a: 0 };
    const mix = (t, b) => (t * top.a + b * bottom.a * (1 - top.a)) / a;
    return { r: mix(top.r, bottom.r), g: mix(top.g, bottom.g),
             b: mix(top.b, bottom.b), a: a };
  };
  const lum = (c) => {
    const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(c.r) + 0.7152 * f(c.g) + 0.0722 * f(c.b);
  };
  const ratio = (fg, bg) => {
    const a = lum(fg), b = lum(bg);
    const hi = Math.max(a, b), lo = Math.min(a, b);
    return (hi + 0.05) / (lo + 0.05);
  };
  // 元素的实际底色：把自己的背景与所有祖先背景（含 body）逐层合成
  const effBg = (el) => {
    const layers = [];
    let n = el;
    while (n) {
      const cs = getComputedStyle(n);
      const c = parse(cs.backgroundColor);
      if (c && c.a > 0) layers.push(c);
      if (c && c.a >= 1) break;
      n = n.parentElement;
    }
    const root = parse(getComputedStyle(document.documentElement).backgroundColor);
    if (layers.length === 0 || layers[layers.length - 1].a < 1) {
      layers.push(root && root.a > 0 ? root : { r: 255, g: 255, b: 255, a: 1 });
    }
    let acc = layers[layers.length - 1];
    for (let i = layers.length - 2; i >= 0; i--) acc = over(layers[i], acc);
    return acc;
  };

  const bad = [];
  const small = [];
  const els = [...document.querySelectorAll('body *')];
  for (const el of els) {
    const r = el.getBoundingClientRect();
    if (r.width < 40 || r.height < 16) continue;
    if (r.bottom < 0 || r.top > window.innerHeight * 3) continue;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none' || parseFloat(cs.opacity) === 0) continue;
    const own = [...el.childNodes].some(n => n.nodeType === 3 && (n.textContent || '').trim());
    if (!own) continue;
    const fg0 = parse(cs.color);
    if (!fg0) continue;
    const bg = effBg(el);
    const fg = fg0.a < 1 ? over(fg0, bg) : fg0;
    const cr = ratio(fg, bg);
    const size = parseFloat(cs.fontSize);
    const bold = parseInt(cs.fontWeight, 10) >= 600;
    const need = (size >= 24 || (size >= 18.66 && bold)) ? 3.0 : 4.5;
    const rec = {
      text: (el.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 40),
      fg: cs.color, bg: 'rgb(' + Math.round(bg.r) + ' ' + Math.round(bg.g) + ' ' + Math.round(bg.b) + ')',
      cr: Math.round(cr * 100) / 100, size: size, need: need,
      cls: String(el.className || '').slice(0, 60),
    };
    if (cr < 2.0) bad.push(rec);
    else if (cr < need) small.push(rec);
  }
  const bodyBg = effBg(document.body);
  return {
    body_bg: 'rgb(' + Math.round(bodyBg.r) + ' ' + Math.round(bodyBg.g) + ' ' + Math.round(bodyBg.b) + ')',
    body_fg: getComputedStyle(document.body).color,
    is_dark: lum(bodyBg) < 0.16,
    low_2: bad.slice(0, 8),
    below_target: small.slice(0, 8),
    counts: {low_2: bad.length, below_target: small.length},
  };
}
"""


def main():
    if not (DIST / "index.html").is_file():
        print("[SKIP] 没有构建产物（先在 console 里 npm run build）")
        return 0

    out_dir = ROOT / "docs" / "screens" / "dark"
    out_dir.mkdir(parents=True, exist_ok=True)

    site_port = free_port(8330)
    api_port = free_port(9040)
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

    report = {"pages": {}}
    try:
        import urllib.request
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(api + "/health", timeout=0.6):
                    break
            except Exception:                                # noqa: BLE001
                if api_proc.poll() is not None:
                    print("[FAIL] nf_api 起不来")
                    return 1
                time.sleep(0.3)

        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, args=["--no-proxy-server"])
            ctx = browser.new_context(viewport=VIEWPORT, device_scale_factor=1)
            ctx.add_init_script(
                "window.__NF_API_BASE__ = %s;" % json.dumps(api)
                + "try { localStorage.setItem('mofang_theme','dark'); } catch(e) {}")
            page = ctx.new_page()
            errors, console_errors = [], []
            page.on("pageerror", lambda e: errors.append(str(e)[:200]))
            page.on("console", lambda m: console_errors.append(m.text[:200])
                    if m.type == "error" else None)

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
                page.wait_for_timeout(600)

            theme = page.evaluate("() => localStorage.getItem('mofang_theme')")
            check("主题确实切到暗色（localStorage=dark）", theme == "dark", theme)

            for key, label in PAGES:
                nav = page.locator("nav.tabs button", has_text=label).first
                if nav.count() == 0:
                    # 折叠进“更多”的页签
                    more = page.locator("nav.tabs button", has_text="更多").first
                    if more.count():
                        more.click()
                        page.wait_for_timeout(400)
                    nav = page.locator("button", has_text=label).last
                if nav.count() == 0:
                    check("%s 页能打开" % label, False, "找不到导航按钮")
                    continue
                nav.click()
                page.wait_for_timeout(1200)
                data = page.evaluate(JS_CONTRAST)
                data["errors"] = len(errors)
                report["pages"][key] = data
                page.screenshot(path=str(out_dir / ("%s_dark.png" % key)))
                check("%s 页真的是暗底" % label, bool(data.get("is_dark")), data.get("body_bg"))
                check("%s 页没有浅底浅字（<2.0:1）区块" % label,
                      data["counts"]["low_2"] == 0, data["low_2"][:3])
                check("%s 页正文都达 4.5:1" % label,
                      data["counts"]["below_target"] == 0,
                      ["%.2f:%s" % (i["cr"], i["text"][:20])
                       for i in data["below_target"][:4]])

            check("全程没有 JS 异常", not errors, errors[:3])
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

    (out_dir / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n报告：", out_dir / "report.json")
    print("%d 通过 / %d 失败" % (len(PASS), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
