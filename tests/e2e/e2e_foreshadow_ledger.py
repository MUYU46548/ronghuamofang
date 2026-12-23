# -*- coding: utf-8 -*-
"""伏笔账本 / 旧伏笔面板 / 一致性待复核 / 章后检查规则源 真机验收（2026-12-23）。

自带 fixture 工作区 + nf_api（NF_API_ALLOW_FAKE=1）+ 构建好的 renderer/dist：
- 旧伏笔面板：已记下原句且正文改过 → 标“待复核”，只给“作废原句”（不给“改原句”）；
  作废必须写原因；作废后标“已作废”；
- 新伏笔账本：空态 → 新建 → 没证据不能标已埋设 → 记埋设证据 → 标已埋设 →
  标记范围已写完出现超期 → 记收回证据 → 标已收回 → 超期消失 → 作废收回证据（必填原因）；
- 一致性账本：展示“待复核 N 条”与涉及章号；
- 章后检查：世界规则标明来自“已确认的世界规则卡”；
- 布局：可点元素 ≥ 28px、无横向溢出；截图落 Temp/gui_verify/foreshadow_ledger/。

改前基线：`python tests/e2e/e2e_foreshadow_ledger.py --before-only --dist <HEAD 构建的 dist 目录>`
用法：python tests/e2e/e2e_foreshadow_ledger.py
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
    print("[SKIP] 未安装 playwright —— 伏笔账本是真机视觉验收。")
    sys.exit(0)

TEST_TOKEN = "nf-test-gui-token-" + "0123456789abcdef" * 2
OUT = ROOT / "Temp" / "gui_verify" / "foreshadow_ledger"
OUT.mkdir(parents=True, exist_ok=True)
PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  -> " + str(detail)[:240]) if (detail and not cond) else ""))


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
    from utils import evidence_anchor as EA
    from utils import foreshadow as FS
    from utils import story_state as SS
    from utils import world_rule_cards as WRC

    tmp = Path(tempfile.mkdtemp(prefix="nf_fl_ui_"))
    shutil.copytree(ROOT / "scripts", tmp / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "config", tmp / "config",
                    ignore=shutil.ignore_patterns("history", "system.local.yaml"))
    shutil.copytree(ROOT / "prompts", tmp / "prompts",
                    ignore=shutil.ignore_patterns("history", "reference"))
    for d in ("data/setting", "data/state", "data/chapters/raw",
              "data/outline/chapters"):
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
    ch1_old = "第一章\n岑渡在灰闸口捡到旧钥匙。\n"
    (tmp / "data/chapters/raw/01.md").write_text(ch1_old, encoding="utf-8")
    (tmp / "data/chapters/raw/02.md").write_text(
        "第二章\n沈灯把旧钥匙交给岑渡。\n", encoding="utf-8")
    (tmp / "data/outline/chapters/01.md").write_text(
        "# 第1章 起点\n\n"
        "- 核心事件：岑渡在灰闸口捡到旧钥匙\n"
        "- 涉及角色：岑渡\n"
        "- 悬念钩子：旧钥匙的下落\n",
        encoding="utf-8")
    ok, res = CR.save_state_change(
        tmp, chapter=1, kind="mental", subject_id="character:c001",
        quote="岑渡在灰闸口捡到旧钥匙。", from_value="警觉", to_value="慌乱",
        confirmed=True)
    assert ok, res
    # 旧伏笔面板：先记原句（钉到旧正文），再把正文改掉 → 待复核
    ok, msg = FS.set_evidence(
        "ch01-1", "岑渡在灰闸口捡到旧钥匙。", planted_chapter=1,
        outline_dir=str(tmp / "data/outline/chapters"),
        global_outline=str(tmp / "data/outline/global.md"),
        status_path=str(tmp / "data/state/foreshadow_status.json"))
    assert ok, msg
    # 一致性账本：先钉锚点再改正文 → needs_review
    anchor = EA.make_anchor(tmp, 1, "岑渡在灰闸口捡到旧钥匙。")
    SS.save_state(tmp, {
        "events": [{
            "chapter": 1, "type": "death", "who": "岑渡", "item": "",
            "evidence": "岑渡在灰闸口捡到旧钥匙。", "anchor": anchor,
        }],
        "conflicts": [],
    })
    # 正文改过（旧引文仍在，但版本变了）
    (tmp / "data/chapters/raw/01.md").write_text(
        "第一章\n岑渡在灰闸口捡到旧钥匙。\n后来下起了雨。\n", encoding="utf-8")
    return tmp


def serve_dist(port, dist_dir=None):
    dist = Path(dist_dir) if dist_dir else (ROOT / "console" / "renderer" / "dist")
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


def layout_metrics(page, root_sel):
    return page.evaluate("""(sel) => {
      const root = document.querySelector(sel);
      if (!root) return null;
      const small = [];
      for (const el of root.querySelectorAll('button, select, input, textarea, a, [role="button"], summary')) {
        const r = el.getBoundingClientRect();
        if (r.width <= 0 || r.height <= 0) continue;
        if (r.width < 28 || r.height < 28) {
          small.push({tag: el.tagName, w: Math.round(r.width), h: Math.round(r.height),
                      text: (el.innerText || el.getAttribute('placeholder') || '').trim().slice(0, 20)});
        }
      }
      return {small, overflow: Math.max(0, root.scrollWidth - root.clientWidth)};
    }""", root_sel)


def main():
    before_only = "--before-only" in sys.argv
    dist_arg = ""
    for i, a in enumerate(sys.argv):
        if a == "--dist" and i + 1 < len(sys.argv):
            dist_arg = sys.argv[i + 1]
    tmp = build_workspace()
    watched = ("data/chapters/raw/01.md", "data/setting/setting.json",
               "data/state/story_state.json")
    before = {rel: _hash(tmp / rel) for rel in watched}
    api_port, site_port = free_port(), free_port()
    site = "http://127.0.0.1:%d" % site_port
    api = "http://127.0.0.1:%d" % api_port
    proc, ready = start_api(tmp, api_port)
    httpd = serve_dist(site_port, dist_arg or None)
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
                cons = page.locator("h3:has-text('一致性账本')").first
                cons.evaluate("el => el.closest('.card').scrollIntoView({block: 'start'})")
                page.wait_for_timeout(600)
                page.screenshot(path=str(OUT / "before_consistency_1280.png"))
                panel = page.locator('[data-cl="foreshadow"]').first
                panel.scroll_into_view_if_needed()
                page.wait_for_timeout(800)
                page.screenshot(path=str(OUT / "before_foreshadow_1280.png"))
                cc = page.locator('[data-cl="chapter-check"]').first
                cc.scroll_into_view_if_needed()
                page.wait_for_timeout(800)
                page.screenshot(path=str(OUT / "before_chapter_check_1280.png"))
                print("before shots:", OUT)
                browser.close()
                return 0

            print("\n[1] 一致性账本：待复核展示")
            page.wait_for_timeout(1200)
            nr = page.locator('[data-cl="cs-needs-review"]')
            check("一致性账本出现“待复核”提醒", nr.count() == 1, nr.count())
            if nr.count():
                t = nr.inner_text()
                check("提醒写明条数与章号",
                      "1" in t and "第 1 章" in t and "旧引文" in t, t)
            page.locator("h3:has-text('一致性账本')").first.evaluate(
                "el => el.closest('.card').scrollIntoView({block: 'start'})")
            page.wait_for_timeout(500)
            page.screenshot(path=str(OUT / "after_consistency_1280.png"))

            print("\n[2] 旧伏笔面板：已记原句 → 待复核 / 只能作废")
            fp = page.locator('[data-cl="foreshadow"]').first
            fp.scroll_into_view_if_needed()
            page.wait_for_selector('[data-cl="evidence-badge-ch01-1"]', timeout=15000)
            page.wait_for_timeout(500)
            body = fp.inner_text()
            check("待复核条目标“待复核”", "待复核" in body, body[:200])
            check("不再提供“改原句”", fp.locator("button:has-text('改原句')").count() == 0)
            check("提供“作废原句”入口", fp.locator('[data-cl="evidence-void-open"]').count() == 1)
            page.screenshot(path=str(OUT / "after_foreshadow_1280.png"))
            fp.locator('[data-cl="evidence-void-open"]').click()
            page.wait_for_selector('[data-cl="evidence-void-editor"]', timeout=5000)
            fp.locator('[data-cl="evidence-void-confirm"]').click()
            page.wait_for_timeout(300)
            check("作废不写原因被拦住",
                  "必须写原因" in fp.locator('[data-cl="evidence-void-error"]').inner_text())
            fp.locator('[data-cl="evidence-void-reason"]').fill("夹具：旧引文已换版本")
            fp.locator('[data-cl="evidence-void-confirm"]').click()
            page.wait_for_timeout(1200)
            badge = fp.locator('[data-cl="evidence-badge-ch01-1"]')
            check("作废后标“已作废”", "已作废" in badge.inner_text(), badge.inner_text())

            print("\n[3] 新伏笔账本：空态 → 新建 → 证据 → 状态 → 超期 → 作废")
            panel = page.locator('[data-cl="foreshadow-ledger"]')
            check("章节列表出现伏笔账本面板", panel.count() == 1, panel.count())
            if panel.count() != 1:
                print("console errors:", console_errs[:8])
                print("bad responses:", bad[:8])
                return 1
            panel.scroll_into_view_if_needed()
            page.wait_for_timeout(600)
            check("空态有文案", "账本还是空的" in panel.inner_text(),
                  panel.inner_text()[:200])
            page.screenshot(path=str(OUT / "after_ledger_empty_1280.png"))

            panel.locator('[data-cl="fl-create-open"]').click()
            page.wait_for_selector('[data-cl="fl-create-form"]', timeout=5000)
            panel.locator('[data-cl="fl-create-title"]').fill("旧钥匙的来历")
            panel.locator('[data-cl="fl-create-content"]').fill("旧钥匙连着二十年前的船队。")
            panel.locator('[data-cl="fl-create-effect"]').fill("雾散时回收")
            panel.locator('[data-cl="fl-create-planting-id"]').fill("1")
            panel.locator('[data-cl="fl-create-resolution-id"]').fill("1")
            panel.locator('[data-cl="fl-create-submit"]').click()
            page.wait_for_selector('[data-cl="fl-record-fl-0001"]', timeout=8000)
            page.wait_for_timeout(400)
            check("新建后记录出现（已计划）",
                  "旧钥匙的来历" in panel.inner_text()
                  and "已计划" in panel.inner_text(), panel.inner_text()[:200])

            print("\n[4] 没证据不能标已埋设；记埋设证据后可以")
            panel.locator('[data-cl="fl-status-planted"]').click()
            page.wait_for_timeout(900)
            check("无证据标已埋设被拒（仍是已计划）",
                  "已计划" in panel.locator('[data-cl="fl-record-fl-0001"]').inner_text(),
                  panel.locator('[data-cl="fl-record-fl-0001"]').inner_text()[:160])
            panel.locator('[data-cl="fl-ev-open-planted"]').click()
            page.wait_for_selector('[data-cl="fl-ev-form"]', timeout=5000)
            panel.locator('[data-cl="fl-ev-chapter"]').fill("1")
            panel.locator('[data-cl="fl-ev-quote"]').fill("岑渡在灰闸口捡到旧钥匙。")
            panel.locator('[data-cl="fl-ev-submit"]').click()
            page.wait_for_timeout(1200)
            rec = panel.locator('[data-cl="fl-record-fl-0001"]')
            check("埋设证据记下并显示章节/引文",
                  "已记下" in rec.inner_text() and "第 1 章" in rec.inner_text()
                  and "岑渡在灰闸口捡到旧钥匙。" in rec.inner_text(),
                  rec.inner_text()[:240])
            panel.locator('[data-cl="fl-status-planted"]').click()
            page.wait_for_timeout(1200)
            check("标为已埋设成功",
                  "已埋设" in panel.locator('[data-cl="fl-record-fl-0001"]').inner_text())

            print("\n[5] 标记范围已写完 → 超期；补收回证据并收回 → 超期消失")
            panel.locator('[data-cl="fl-scope-id"]').fill("1")
            panel.locator('[data-cl="fl-scope-mark"]').click()
            page.wait_for_timeout(1200)
            od = panel.locator('[data-cl="fl-overdue-list"]')
            check("超期清单出现并点名该条",
                  od.count() == 1 and "旧钥匙的来历" in od.inner_text(),
                  od.inner_text()[:200] if od.count() else panel.inner_text()[:200])
            page.screenshot(path=str(OUT / "after_ledger_overdue_1280.png"))
            panel.locator('[data-cl="fl-ev-open-resolved"]').click()
            page.wait_for_selector('[data-cl="fl-ev-form"]', timeout=5000)
            panel.locator('[data-cl="fl-ev-chapter"]').fill("2")
            panel.locator('[data-cl="fl-ev-quote"]').fill("沈灯把旧钥匙交给岑渡。")
            panel.locator('[data-cl="fl-ev-submit"]').click()
            page.wait_for_timeout(1200)
            panel.locator('[data-cl="fl-status-resolved"]').click()
            page.wait_for_timeout(1200)
            check("标为已收回成功且超期消失",
                  "已收回" in panel.locator('[data-cl="fl-record-fl-0001"]').inner_text()
                  and panel.locator('[data-cl="fl-overdue-list"]').count() == 0,
                  panel.locator('[data-cl="fl-record-fl-0001"]').inner_text()[:200])

            print("\n[6] 作废收回证据：必填原因，作废后标“已作废”")
            panel.locator('[data-cl="fl-void-open-resolved"]').click()
            page.wait_for_selector('[data-cl="fl-void-form"]', timeout=5000)
            panel.locator('[data-cl="fl-void-submit"]').click()
            page.wait_for_timeout(300)
            check("作废不写原因被拦住",
                  "必须写原因" in panel.locator('[data-cl="fl-void-error"]').inner_text())
            panel.locator('[data-cl="fl-void-reason"]').fill("夹具：收回证据记错了")
            panel.locator('[data-cl="fl-void-submit"]').click()
            page.wait_for_timeout(1200)
            rec = panel.locator('[data-cl="fl-record-fl-0001"]')
            check("收回证据作废后标“已作废”并显示原因",
                  "已作废" in rec.inner_text() and "夹具：收回证据记错了" in rec.inner_text(),
                  rec.inner_text()[:260])
            panel.scroll_into_view_if_needed()
            page.wait_for_timeout(500)
            page.screenshot(path=str(OUT / "after_ledger_filled_1280.png"))

            print("\n[7] 章后检查：规则来源标注")
            cc = page.locator('[data-cl="chapter-check"]').first
            cc.scroll_into_view_if_needed()
            page.wait_for_selector('[data-cl="cc-rules-source"]', timeout=15000)
            page.wait_for_timeout(500)
            check("章后检查标出规则来自已确认的世界规则卡",
                  "规则来自已确认的世界规则卡" in cc.inner_text(), cc.inner_text()[:220])
            page.screenshot(path=str(OUT / "after_chapter_check_1280.png"))

            print("\n[8] 布局量测")
            m = layout_metrics(page, '[data-cl="foreshadow-ledger"]')
            check("账本内可点元素都不小于 28px", m and not m["small"], m and m["small"])
            check("账本无横向溢出", bool(m) and m["overflow"] <= 1, m and m["overflow"])
            m2 = layout_metrics(page, '[data-cl="foreshadow"]')
            check("旧伏笔面板可点元素都不小于 28px", m2 and not m2["small"], m2 and m2["small"])

            print("\n[9] 只读边界：正文/设定/事实账本未被改")
            after = {rel: _hash(tmp / rel) for rel in watched}
            check("正文 / 设定 / story_state 原字节不变", before == after,
                  {k: (before[k], after[k]) for k in before if before[k] != after[k]})

            bad_fl = [x for x in bad if "/foreshadow" in x or "/chapter_check" in x]
            check("伏笔/章后检查相关请求没有 5xx（刻意触发的 400 除外）",
                  all(not x.startswith("5") for x in bad_fl), bad_fl)
            print("console errors:", console_errs[:5])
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
