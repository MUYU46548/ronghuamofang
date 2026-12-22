# -*- coding: utf-8 -*-
"""章后记录面板真机验收（12-13 报告卡 3）。

自起临时工作区（两章 + 设定 + 真实章后记录）+ nf_api + 构建好的 renderer/dist，
用 Playwright 真实点击：
- 打开章节列表，确认面板显示作者已保存的事件 / 章报告 / 状态变化；
- 正文后来改过 → 旧记录标“待复核”，已作废记录保留并标“已作废”；
- 章报告版本 1/2 同屏，第二版指向上一次；
- 在界面里用“记一条”真实保存事件、章报告、状态变化，再读回；
- 只记点击后的真实截图，落盘 Temp/gui_verify/chapter_records/。

改前基线截图 before_chapters_list_1280.png 是加入面板前夕同口径拍的。
用法：python tests/e2e/e2e_chapter_records.py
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
    print("[SKIP] 未安装 playwright —— 章后记录面板是真机视觉验收。")
    sys.exit(0)

from utils import chapter_records as CR  # noqa: E402

TEST_TOKEN = "nf-test-gui-token-" + "0123456789abcdef" * 2
OUT = ROOT / "Temp" / "gui_verify" / "chapter_records"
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
    tmp = Path(tempfile.mkdtemp(prefix="nf_chrec_ui_"))
    shutil.copytree(ROOT / "scripts", tmp / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "config", tmp / "config",
                    ignore=shutil.ignore_patterns("history", "system.local.yaml"))
    shutil.copytree(ROOT / "prompts", tmp / "prompts",
                    ignore=shutil.ignore_patterns("history", "reference"))
    for d in ("data/setting", "data/chapters/raw", "data/state"):
        (tmp / d).mkdir(parents=True, exist_ok=True)
    # 两章就够；不拖 40 行章节列表
    pp = tmp / "config" / "project.yaml"
    txt = pp.read_text(encoding="utf-8-sig")
    txt = re.sub(r"(?m)^(\s*chapters:\s*)\d+", r"\g<1>2", txt, count=1)
    pp.write_text(txt, encoding="utf-8")
    (tmp / "data/setting/setting.json").write_text(json.dumps({
        "characters": [
            {"id": "c001", "name": "岑渡", "role": "引航员"},
            {"id": "c002", "name": "周砚清", "role": "巡夜人"},
        ],
        "world": {
            "locations": [{"id": "loc1", "name": "灰闸口"}],
            "items": [{"id": "i001", "name": "旧钥匙"}],
            "factions": [{"id": "f001", "name": "灯枢堂"}],
            "magic_system": [],
            "rules": [],
        },
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    t1 = "第一章\n岑渡在灰闸口捡到旧钥匙。\n他把钥匙收进衣袋。\n"
    t2 = "第二章\n周砚清在灯枢堂门口等他。\n"
    (tmp / "data/chapters/raw/01.md").write_text(t1, encoding="utf-8")
    (tmp / "data/chapters/raw/02.md").write_text(t2, encoding="utf-8")
    q1 = "岑渡在灰闸口捡到旧钥匙。"
    q2 = "他把钥匙收进衣袋。"
    q3 = "周砚清在灯枢堂门口等他。"
    assert CR.save_event(tmp, chapter=1, title="捡到旧钥匙",
                         content="岑渡在灰闸口捡到一把旧钥匙。", quote=q1,
                         related_entities=["character:c001", "item:i001"],
                         confirmed=True)[0]
    assert CR.save_event(tmp, chapter=2, title="门口等候",
                         content="周砚清在灯枢堂门口等岑渡。", quote=q3,
                         related_entities=["character:c002", "faction:f001"],
                         confirmed=True)[0]
    ok, ev3 = CR.save_event(tmp, chapter=1, title="记错的旧事件",
                            content="这条是夹具里的作废样本。", quote=q1,
                            related_entities=["character:c001"], confirmed=True)
    assert ok
    assert CR.void_record(tmp, ev3["id"], "夹具：记录错了", confirmed=True)[0]
    assert CR.save_report(tmp, chapter=1, summary="岑渡带着旧钥匙离开灰闸口。",
                          issues=["钥匙来路不明", "灰闸口是谁的"], quote=q1,
                          related_entities=["character:c001", "item:i001"],
                          confirmed=True)[0]
    assert CR.save_report(tmp, chapter=1, summary="钥匙被收进衣袋。", issues=[],
                          quote=q2, related_entities=["item:i001"],
                          confirmed=True)[0]
    assert CR.save_state_change(tmp, chapter=1, kind="mental",
                                subject_id="character:c001", quote=q1,
                                from_value="平静", to_value="警觉", confirmed=True)[0]
    assert CR.save_state_change(tmp, chapter=2, kind="relationship",
                                subject_id="character:c001", object_id="character:c002",
                                quote=q3, from_value="信任", to_value="戒备",
                                confirmed=True)[0]
    assert CR.save_state_change(tmp, chapter=1, kind="ownership",
                                subject_id="item:i001", quote=q2,
                                from_value="character:c001", to_value="character:c002",
                                confirmed=True)[0]
    # 正文后来加了一句：旧记录应标待复核，新记录可用这句引文。
    (tmp / "data/chapters/raw/01.md").write_text(
        t1 + "他把钥匙上的灰线指给周砚清看。\n", encoding="utf-8")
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
            panel = page.locator('[data-cl="chapter-records"]')
            check("章节列表里出现章后记录面板", panel.count() == 1,
                  "count=%d" % panel.count())
            if panel.count() != 1:
                print("console errors:", console_errs[:8])
                print("bad responses:", bad[:8])
                return 1
            page.wait_for_selector('[data-cl="cr-record"]', timeout=15000)
            body = page.inner_text("body")
            check("面板标出三类摘要与待复核/已作废计数",
                  "第 1 章" in body and "事件 2" in body and "章报告 2" in body
                  and "状态变化 2" in body and "待复核 5" in body and "已作废 1" in body,
                  body[:300])
            layout = page.evaluate("""() => {
              const root = document.querySelector('[data-cl="chapter-records"]');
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
            page.wait_for_timeout(600)
            page.screenshot(path=str(OUT / "after_chapters_list_1280.png"))
            panel.screenshot(path=str(OUT / "after_panel_events_1280.png"))
            print("截图：", OUT / "after_chapters_list_1280.png")

            print("\n[1] 事件显示")
            tab_body = panel.inner_text()
            check("事件标题 / 内容 / 关联实体显示",
                  "捡到旧钥匙" in tab_body and "岑渡在灰闸口捡到一把旧钥匙。" in tab_body
                  and "角色 · 岑渡" in tab_body and "物品 · 旧钥匙" in tab_body, tab_body[:500])
            check("旧记录标待复核（正文后来改过）", "待复核" in tab_body, tab_body[:300])
            check("作废记录仍在且标已作废",
                  "记错的旧事件" in tab_body and "已作废" in tab_body, tab_body[:300])
            check("没有模型调用入口（无“生成”“推荐”按钮）",
                  "重新生成" not in tab_body and "AI 生成" not in tab_body)

            print("\n[2] 章报告版本链")
            page.locator('[data-cl="cr-tab-reports"]').click()
            page.wait_for_timeout(600)
            rep_body = panel.inner_text()
            check("第 1 / 2 版同屏且第二版指上一版",
                  "第 1 版" in rep_body and "第 2 版" in rep_body
                  and "上一版：rp-0001" in rep_body, rep_body[:500])
            check("遗留问题列表显示",
                  "遗留问题（2）" in rep_body and "钥匙来路不明" in rep_body
                  and "灰闸口是谁的" in rep_body, rep_body[:400])
            panel.scroll_into_view_if_needed()
            page.wait_for_timeout(400)
            page.screenshot(path=str(OUT / "after_panel_reports_1280.png"))

            print("\n[3] 状态变化显示")
            page.locator('[data-cl="cr-tab-state_changes"]').click()
            page.wait_for_timeout(600)
            chg_body = panel.inner_text()
            check("心理 + 物品归属显示为类别与从→到",
                  "人物心理状态" in chg_body and "物品归属" in chg_body
                  and "岑渡：平静 → 警觉" in chg_body
                  and "旧钥匙：岑渡 → 周砚清" in chg_body, chg_body[:500])
            panel.scroll_into_view_if_needed()
            page.wait_for_timeout(400)
            page.screenshot(path=str(OUT / "after_panel_changes_1280.png"))

            print("\n[4] 在界面里记一条事件（真实 POST）")
            page.locator('[data-cl="cr-tab-events"]').click()
            page.wait_for_timeout(500)
            page.locator('[data-cl="cr-new"]').click()
            page.wait_for_selector('[data-cl="cr-form"]', timeout=5000)
            page.locator('[data-cl="cr-event-title"]').fill("灰线记号")
            page.locator('[data-cl="cr-event-content"]').fill("岑渡把钥匙上的灰线指给周砚清看。")
            # 相关实体：勾周砚清（角色 id）；只在当前表单里，唯一
            page.locator(
                '[data-cl="cr-related-entity"][data-entity-id="character:c002"] input'
            ).check()
            page.locator('[data-cl="cr-event-quote"]').fill("他把钥匙上的灰线指给周砚清看。")
            panel.scroll_into_view_if_needed()
            page.wait_for_timeout(300)
            page.screenshot(path=str(OUT / "after_panel_event_form_1280.png"))
            page.locator('[data-cl="cr-save"]').click()
            page.wait_for_selector('[data-cl="cr-record"]:has-text("灰线记号")', timeout=15000)
            new_rec = page.locator('[data-cl="cr-record"]', has_text="灰线记号").first
            new_text = new_rec.inner_text()
            check("界面保存事件后新记录出现",
                  "灰线记号" in new_text and "角色 · 周砚清" in new_text, new_text)
            check("新记录没有误标待复核", "待复核" not in new_text, new_text)
            check("摘要里事件数变成 3（旧记录未被覆盖）", "事件 3" in panel.inner_text(),
                  panel.inner_text()[:200])
            page.wait_for_timeout(500)
            panel.screenshot(path=str(OUT / "after_panel_event_saved_1280.png"))

            print("\n[5] 在界面里记一份章报告（版本递增）")
            page.locator('[data-cl="cr-tab-reports"]').click()
            page.wait_for_timeout(500)
            page.locator('[data-cl="cr-new"]').click()
            page.wait_for_selector('[data-cl="cr-report-summary"]', timeout=5000)
            page.locator('[data-cl="cr-report-summary"]').fill("灰线指向周砚清。")
            page.locator('[data-cl="cr-report-issues"]').fill("钥匙的来历还没说\n灰线是什么意思")
            page.locator('[data-cl="cr-report-quote"]').fill("他把钥匙上的灰线指给周砚清看。")
            page.locator('[data-cl="cr-save"]').click()
            page.wait_for_selector('[data-cl="cr-record"]:has-text("第 3 版")', timeout=15000)
            rep_new = page.locator('[data-cl="cr-record"]', has_text="第 3 版").first
            rep_text = rep_new.inner_text()
            check("界面保存报告 v3 且指向 v2",
                  "第 3 版" in rep_text and "上一版：rp-0002" in rep_text
                  and "遗留问题（2）" in rep_text, rep_text)
            page.wait_for_timeout(500)
            panel.screenshot(path=str(OUT / "after_panel_report_saved_1280.png"))

            print("\n[6] 在界面里记一条状态变化")
            page.locator('[data-cl="cr-tab-state_changes"]').click()
            page.wait_for_timeout(500)
            page.locator('[data-cl="cr-new"]').click()
            page.wait_for_selector('[data-cl="cr-change-subject"]', timeout=5000)
            page.locator('[data-cl="cr-change-subject"]').select_option("character:c001")
            page.locator('[data-cl="cr-change-from"]').fill("警觉")
            page.locator('[data-cl="cr-change-to"]').fill("紧张")
            page.locator('[data-cl="cr-change-quote"]').fill("他把钥匙上的灰线指给周砚清看。")
            page.locator('[data-cl="cr-save"]').click()
            page.wait_for_selector('[data-cl="cr-record"]:has-text("岑渡：警觉 → 紧张")',
                                   timeout=15000)
            check("界面保存状态变化后显示新状态", "岑渡：警觉 → 紧张" in panel.inner_text(),
                  panel.inner_text()[:300])
            page.wait_for_timeout(500)
            panel.screenshot(path=str(OUT / "after_panel_change_saved_1280.png"))

            print("\n[7] 类别切换露出对应字段（物品归属）")
            page.locator('[data-cl="cr-new"]').click()
            page.wait_for_selector('[data-cl="cr-change-kind"]', timeout=5000)
            page.locator('[data-cl="cr-change-kind"]').select_option("ownership")
            page.wait_for_timeout(300)
            kind_body = panel.inner_text()
            subj_opts = page.locator('[data-cl="cr-change-subject"] option').all_inner_texts()
            check("物品归属显示物品 / 原归属 / 新归属，且主体下拉为物品",
                  "原归属" in kind_body and "新归属" in kind_body
                  and any("物品 · 旧钥匙" in x for x in subj_opts),
                  (kind_body[:300], subj_opts))
            page.locator('[data-cl="cr-form"] button:has-text("取消")').click()
            page.wait_for_timeout(300)

            print("\n[8] 界面作废一条记录（入口 + 原因 + 原记录保留）")
            page.locator('[data-cl="cr-tab-events"]').click()
            page.wait_for_timeout(500)
            page.locator('[data-cl="cr-record"]', has_text="灰线记号").first \
                .locator('[data-cl="cr-void"]').click()
            page.wait_for_selector('[data-cl="cr-void-box"]', timeout=5000)
            page.locator('[data-cl="cr-void-reason"]').fill("界面自检：这条不需要")
            page.locator('[data-cl="cr-void-confirm"]').click()
            page.wait_for_selector('[data-cl="cr-record"]:has-text("灰线记号"):has-text("已作废")',
                                   timeout=15000)
            voided_rec = page.locator('[data-cl="cr-record"]', has_text="灰线记号").first
            vtext = voided_rec.inner_text()
            check("界面作废后记录保留并标已作废，不再标待复核",
                  "已作废" in vtext and "待复核" not in vtext, vtext)
            page.wait_for_timeout(400)
            panel.screenshot(path=str(OUT / "after_panel_void_saved_1280.png"))

            api_bad = [x for x in bad if "/chapter_records" in x or "/setting" in x
                       and "/chapter_records" in x]
            check("章后记录相关请求没有 4xx/5xx", api_bad == [], api_bad)
            print("console errors（非章后记录噪声允许）：", console_errs[:5])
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
