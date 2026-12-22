# -*- coding: utf-8 -*-
"""开卷前体检面板真机验收（12-13 报告卡 6）。

自起临时工作区（设定 + 分层状态卡 + 章段映射 + 章后记录）+ nf_api + 构建好的
renderer/dist，用 Playwright 真实点击：
- 打开章节列表 → 章后记录下面出现“开卷前体检”；
- 选中卷 → 点“开始体检” → 六种原因都出现在界面上；健康实体不出现；
- 每条问题显示阻断来源编号；只读（点击前后资料文件字节不变）；
- 截图落盘 Temp/gui_verify/volume_health/。

改前基线截图 before_chapters_list_1280.png 是加入面板前同口径拍的。
用法：python tests/e2e/e2e_volume_health.py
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
    print("[SKIP] 未安装 playwright —— 开卷前体检面板是真机视觉验收。")
    sys.exit(0)

from utils import chapter_records as CR      # noqa: E402
from utils import evidence_anchor as EA      # noqa: E402
from utils import layered_cards as LC        # noqa: E402

TEST_TOKEN = "nf-test-gui-token-" + "0123456789abcdef" * 2
OUT = ROOT / "Temp" / "gui_verify" / "volume_health"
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


def _data_hash(root):
    out = {}
    for rel in ("data/setting/setting.json", "data/state/chapter_records.json",
                "data/state/layered_cards.json", "data/state/story_state.json",
                "data/state/foreshadow_ledger.json"):
        p = Path(root) / rel
        if p.is_file():
            out[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def build_workspace():
    tmp = Path(tempfile.mkdtemp(prefix="nf_vhealth_ui_"))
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
            {"id": "c002", "name": "周砚清", "role": "巡夜人"},
            {"id": "c003", "name": "沈灯", "role": "记录员"},
            {"id": "c004", "name": "老葛", "role": "守闸人"},
            {"id": "c005", "name": "已删角色", "role": "临时"},
        ],
        "world": {"locations": [{"id": "loc1", "name": "灰闸口"}],
                  "factions": [{"id": "f001", "name": "灯枢堂"}],
                  "items": [], "magic_system": [], "rules": []},
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    t1 = "第一章\n灰闸口的灯在雨里亮着。\n"
    t2 = "第二章\n岑渡在灰闸口捡到旧钥匙。\n"
    t3 = "第三章\n老葛说关闸的人还没来。\n"
    (tmp / "data/chapters/raw/01.md").write_text(t1, encoding="utf-8")
    (tmp / "data/chapters/raw/02.md").write_text(t2, encoding="utf-8")
    (tmp / "data/chapters/raw/03.md").write_text(t3, encoding="utf-8")

    assert LC.save_planning_card(tmp, "volume", "1", premise="船队被困在灰闸口。",
                                 confirmed=True)[0]
    for eid in ("character:c001", "character:c003", "character:c004", "character:c005"):
        assert LC.save_entity_state_card(tmp, "1", eid, participation_scope="本卷参与",
                                         arc_progress=20, confirmed=True)[0]
    assert LC.set_chapter_scope(tmp, 2, volume="1", participants=[
        "character:c001", "character:c002", "character:c003", "location:loc1"],
        confirmed=True)[0]
    assert LC.set_chapter_scope(tmp, 3, volume="1", participants=["character:c004"],
                                confirmed=True)[0]
    q2 = "岑渡在灰闸口捡到旧钥匙。"
    q3 = "老葛说关闸的人还没来。"
    ok, e1 = CR.save_event(tmp, chapter=2, title="捡到钥匙", content="岑渡捡到旧钥匙。",
                           quote=q2, related_entities=["character:c001"], confirmed=True)
    assert ok
    ok, e2 = CR.save_event(tmp, chapter=2, title="旧事重提", content="周砚清的旧事。",
                           quote=q2, related_entities=["character:c002"], confirmed=True)
    assert ok
    ok, e3 = CR.save_event(tmp, chapter=3, title="门", content="老葛说关闸的人还没来。",
                           quote=q3, related_entities=["character:c004"], confirmed=True)
    assert ok
    assert CR.void_record(tmp, e2["id"], "夹具：作废", confirmed=True)[0]
    data = json.loads(CR.records_path(tmp).read_text(encoding="utf-8"))
    for ev in data["chapters"]["2"]["events"]:
        if ev["id"] == e1["id"]:
            ev["related_entities"] = list(ev["related_entities"]) + ["character:ghost_ref"]
    for ev in data["chapters"]["3"]["events"]:
        if ev["id"] == e3["id"]:
            ev["evidence"] = EA.make_anchor(tmp, 1, "灰闸口的灯在雨里亮着。")
    CR.records_path(tmp).write_text(json.dumps(data, ensure_ascii=False, indent=2),
                                    encoding="utf-8")
    (tmp / "data/chapters/raw/02.md").write_text(t2 + "又添了一句。\n", encoding="utf-8")
    sp = tmp / "data/setting/setting.json"
    setting = json.loads(sp.read_text(encoding="utf-8"))
    setting["characters"] = [c for c in setting["characters"] if c.get("id") != "c005"]
    sp.write_text(json.dumps(setting, ensure_ascii=False, indent=2), encoding="utf-8")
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


def main():
    tmp = build_workspace()
    before = _data_hash(tmp)
    api_port, site_port = free_port(), free_port()
    site = "http://127.0.0.1:%d" % site_port
    api = "http://127.0.0.1:%d" % api_port
    proc, ready = start_api(tmp, api_port)
    httpd = serve_dist(site_port)
    try:
        check("nf_api 起来了", ready)
        if not ready:
            return 1
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, args=["--no-proxy-server"])
            ctx = browser.new_context(viewport={"width": 1280, "height": 860})
            ctx.add_init_script("window.__NF_API_BASE__ = %s;" % json.dumps(api))
            ctx.add_init_script(
                "window.mofangAPI = window.mofangAPI || { getGuiToken: async () => %s };"
                % json.dumps(TEST_TOKEN))
            page = ctx.new_page()
            console_errs, bad = [], []
            page.on("console", lambda m: console_errs.append(m.type + ": " + m.text[:200])
                    if m.type == "error" else None)
            page.on("response", lambda r: bad.append("%s %s" % (r.status, r.url))
                    if r.status >= 400 and "/favicon" not in r.url else None)
            page.goto(site, wait_until="domcontentloaded")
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

            panel = page.locator('[data-cl="volume-health"]')
            check("章节列表里出现开卷前体检面板", panel.count() == 1,
                  "count=%d" % panel.count())
            if panel.count() != 1:
                print("console errors:", console_errs[:8])
                print("bad responses:", bad[:8])
                return 1
            page.wait_for_function(
                "() => document.querySelectorAll('[data-cl=vh-volume] option').length > 0",
                timeout=15000)
            opts = page.locator('[data-cl="vh-volume"] option').all_inner_texts()
            check("卷下拉加载出第 1 卷", "1" in opts, opts)

            panel.scroll_into_view_if_needed()
            page.wait_for_timeout(500)
            page.screenshot(path=str(OUT / "after_chapters_list_1280.png"))
            panel.screenshot(path=str(OUT / "after_panel_before_run_1280.png"))

            page.locator('[data-cl="vh-run"]').click()
            page.wait_for_selector('[data-cl="vh-entity"]', timeout=15000)
            page.wait_for_timeout(500)
            text = panel.inner_text()
            check("体检摘要显示参与/有问题/健康",
                  "第 1 卷" in text and "起点章：第 2 章" in text
                  and "参与实体" in text and "有问题" in text and "健康" in text, text[:300])

            reasons = page.locator('[data-cl="vh-problem"]').evaluate_all(
                "els => els.map(e => e.getAttribute('data-reason'))")
            check("六种原因都出现在界面上",
                  {"missing_source", "unclaimed", "before_start", "voided",
                   "needs_review", "unresolved_reference"} <= set(reasons),
                  sorted(set(reasons)))
            ents = page.locator('[data-cl="vh-entity"]').evaluate_all(
                "els => els.map(e => e.getAttribute('data-entity-id'))")
            check("六种原因样例实体都列出，健康实体不出现",
                  {"character:c001", "character:c002", "character:c004",
                   "character:c005", "character:ghost_ref"} <= set(ents)
                  and "character:c003" not in ents, ents)
            check("显示阻断来源编号",
                  "阻断来源：character:ghost_ref" in text
                  and "阻断来源：volume:1" in text
                  and "阻断来源：character:c005" in text, text[:400])

            layout = page.evaluate("""() => {
              const root = document.querySelector('[data-cl="volume-health"]');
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

            panel.scroll_into_view_if_needed()
            page.wait_for_timeout(400)
            page.screenshot(path=str(OUT / "after_chapters_list_1280.png"))
            panel.screenshot(path=str(OUT / "after_panel_result_1280.png"))
            print("截图：", OUT / "after_chapters_list_1280.png")

            print("\n[2] 切换卷 → 空结果有文案")
            page.evaluate("""() => {
              const s = document.querySelector('[data-cl="vh-volume"]');
              if (!s) return;
              const o = document.createElement('option');
              o.value = '9'; o.textContent = '9'; s.appendChild(o);
              s.value = '9';
              s.dispatchEvent(new Event('change', {bubbles: true}));
            }""")
            page.locator('[data-cl="vh-run"]').click()
            page.wait_for_function(
                "() => !document.querySelector('[data-cl=vh-run]').disabled")
            page.wait_for_timeout(800)
            empty_text = panel.inner_text()
            check("不存在的卷：空结果有文案、不显示旧实体",
                  "没有需要处理" in empty_text
                  and page.locator('[data-cl="vh-entity"]').count() == 0,
                  empty_text[:300])

            check("体检只读：资料文件字节不变", _data_hash(tmp) == before,
                  (before, _data_hash(tmp)))
            vh_bad = [x for x in bad if "/volume_health" in x]
            check("体检相关请求没有 4xx/5xx", vh_bad == [], vh_bad)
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
