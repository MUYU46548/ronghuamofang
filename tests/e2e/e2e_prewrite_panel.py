# -*- coding: utf-8 -*-
"""写前裁定卡 + 事实记录 · 界面真机验收（2026-12-30 · P0-1 第二刀）。

自带 fixture 工作区 + 真 nf_api + 静态前端 + playwright（不调模型，零 token）。

判据（每条能红）：
1. **入口唯一**：写作讨论页恰有 1 个 `[data-f='open-prewrite']`（文案“写前裁定”）；
   流水线 / 设置 / 项目页各 0 个；写前问询台入口仍在原位；
2. 打开弹层：空书显示“未启用”+ 空态文案（不是空着）；不冒充通过；
3. 填事实记录（2 条事实 + 1 条认知）→ 保存 → 临时根 `data/canon/facts.json` 真落盘、
   弹层回读条数对；人物认知不参与冲突；
4. 本章裁定卡：缺时间锚点保存 → 界面报错“时间锚不能空”且不写文件；
   填齐 → 保存 → `data/canon/cards/01.json` 真落盘、状态变“已启用 · 通过”、
   写前检查列出通过；
5. 换到第 2 章：如实说“还没有裁定卡”（不拿第 1 章的卡冒充）；
6. 截图：改前（before.png）/改后（after.png）同视口 1440×960 同夹具；另出
   dialog_empty / dialog_facts / dialog_saved 三张；
7. 全程无 pageerror；界面文案不出现内部黑话（由 `ui_copy_audit --check` 另跑）。

用法：python tests/e2e/e2e_prewrite_panel.py
"""
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "console" / "renderer" / "dist"
VIEWPORT = {"width": 1440, "height": 960}
OUT_DIR = ROOT / "docs" / "screens" / "ui-round" / "prewrite"
GUI_TOKEN = "e2e-prewrite-token"

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")


def _free_port(start):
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
    """临时项目根：2 章、书级讨论 1 条（前后同数据）。不预置 data/canon。"""
    root = Path(tempfile.mkdtemp(prefix="nf_e2e_prewrite_"))
    (root / "config").mkdir(parents=True)
    (root / "config" / "project.yaml").write_text(
        'book:\n  name: "写前裁定夹具书"\n  genre: "悬疑"\n  chapters: 2\n'
        "  target_words: 20000\n", encoding="utf-8")
    (root / "config" / "system.yaml").write_text(
        "engine: dsh\ndsh:\n  profile: headless\ngates:\n  agent_mode: true\n"
        "chapter:\n  target_words: [4000, 7200]\n", encoding="utf-8")
    (root / "config" / "system.local.yaml").write_text("vault_path: ''\n", encoding="utf-8")
    (root / "data" / "state").mkdir(parents=True)
    (root / "data" / "chapters" / "refined").mkdir(parents=True)
    (root / "data" / "chapters" / "refined" / "01.md").write_text(
        "## 第1章\n\n踩镲声在走廊里响起。\n", encoding="utf-8")
    (root / "data" / "chapters" / "refined" / "02.md").write_text(
        "## 第2章\n\n2026年5月，车窗外的雨还没停。\n", encoding="utf-8")
    (root / "materials" / "raw").mkdir(parents=True)
    dc = root / "data" / "discuss" / "book"
    dc.mkdir(parents=True)
    (dc / "写什么.json").write_text(json.dumps({
        "chapter": "book", "topic": "写什么", "status": "open",
        "created_at": "2026-12-30T09:00:00", "rounds": 1, "last_role": "author",
        "updated_at": "2026-12-30T09:05:00", "constraints": None,
    }, ensure_ascii=False), encoding="utf-8")
    (dc / "写什么.md").write_text(
        "# 整本书讨论：写什么\n\n### 第 1 轮 · 作者（2026-12-30T09:05:00）\n\n"
        "先写一个修表匠，所有修不好的表都停在同一时刻。\n", encoding="utf-8")
    return root


def main():
    if not (DIST / "index.html").is_file():
        print("[SKIP] 没有构建产物（先在 console 里 npm run build）")
        return 0
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    PASS, FAIL = [], []

    def check(name, cond, detail=""):
        (PASS if cond else FAIL).append(name)
        print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                               ("  → " + str(detail)[:220]) if detail else ""))

    tmp = build_root()
    site_port = _free_port(8483)
    api_port = _free_port(9183)
    api = "http://127.0.0.1:%d" % api_port
    site = "http://127.0.0.1:%d" % site_port
    httpd = serve_dist(site_port)
    env = {k: v for k, v in os.environ.items() if k != "NF_ROOT"}
    env["NF_LICENSE_ACK"] = "1"
    env["NF_GUI_TOKEN"] = GUI_TOKEN
    log_fh = open(tmp / "nf_api.log", "wb")
    proc = subprocess.Popen(
        [sys.executable, str(ROOT / "scripts" / "nf_api.py"),
         "--port", str(api_port), "--root", str(tmp)],
        stdout=log_fh, stderr=subprocess.STDOUT, cwd=str(ROOT), env=env)

    def shoot(page, name):
        p = OUT_DIR / ("%s.png" % name)
        page.screenshot(path=str(p), full_page=False)
        print("    图 →", p.relative_to(ROOT))

    try:
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                urllib.request.urlopen(api + "/health", timeout=0.6)
                break
            except Exception:                                  # noqa: BLE001
                if proc.poll() is not None:
                    print("[FAIL] nf_api 起不来:", (tmp / "nf_api.log").read_text(
                        encoding="utf-8", errors="replace")[-800:])
                    return 1
                time.sleep(0.3)

        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, args=["--no-proxy-server"])
            ctx = browser.new_context(viewport=VIEWPORT, device_scale_factor=1)
            ctx.add_init_script("window.__NF_API_BASE__ = %s;" % json.dumps(api))
            ctx.add_init_script(
                "window.mofangAPI = new Proxy({ getGuiToken: async () => %s },"
                " { get: (t, k) => t[k] || (async () => ({ ok: false })) });"
                % json.dumps(GUI_TOKEN))
            page = ctx.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)[:240]))

            page.goto(site, wait_until="domcontentloaded")
            page.wait_for_timeout(1500)
            if page.locator(".disclaimer-mask").count():
                page.locator(".disclaimer-body").evaluate(
                    "el => { el.scrollTop = el.scrollHeight; }")
                page.wait_for_timeout(250)
                cb = page.locator(".disclaimer-check input")
                if cb.count():
                    cb.first.check()
                page.locator("button:has-text('我已阅读并同意')").first.click()
                page.wait_for_timeout(500)

            # ---------- ① 入口唯一 ----------
            page.click("nav.tabs button:has-text('写作讨论')")
            page.wait_for_timeout(1500)
            check("写作讨论页有“写前裁定”入口（data-f=open-prewrite 恰 1 个）",
                  page.locator("[data-f='open-prewrite']").count() == 1,
                  page.locator("[data-f='open-prewrite']").count())
            check("入口文案是“写前裁定”",
                  (page.locator("[data-f='open-prewrite']").first.inner_text() or "").strip()
                  == "写前裁定",
                  page.locator("[data-f='open-prewrite']").first.inner_text())
            check("写前问询台入口仍在原位（唯一 1 个）",
                  page.locator("[data-f='open-briefing']").count() == 1,
                  page.locator("[data-f='open-briefing']").count())
            shoot(page, "after")
            others = {}
            for label in ("流水线", "设置", "项目"):
                try:
                    page.click("nav.tabs button:has-text('%s')" % label, timeout=4000)
                    page.wait_for_timeout(700)
                    others[label] = page.locator("[data-f='open-prewrite']").count()
                except Exception:                              # noqa: BLE001
                    others[label] = "读不到"
            check("流水线 / 设置 / 项目页各 0 个入口",
                  all(v == 0 for v in others.values()), others)

            # ---------- ② 打开弹层：空态 ----------
            page.click("nav.tabs button:has-text('写作讨论')")
            page.wait_for_timeout(1200)
            page.click("[data-f='open-prewrite']")
            page.wait_for_timeout(1200)
            check("写前裁定弹层打开", page.locator("[data-f='pw-dialog']").count() == 1)
            db = page.locator('[role="dialog"]').bounding_box()
            check("弹层完整落在视口内（不溢出屏幕）",
                  bool(db) and db.get("y", -1) >= 0
                  and db.get("y", 0) + db.get("height", 0) <= VIEWPORT["height"] + 1,
                  db)
            check("空书状态是“未启用”（不是通过）",
                  "未启用" in page.locator("[data-f='pw-status']").inner_text(),
                  page.locator("[data-f='pw-status']").inner_text())
            check("空态有文案（还没启用）",
                  "还没启用" in page.locator("[data-f='pw-check']").inner_text(),
                  page.locator("[data-f='pw-check']").inner_text()[:120])
            check("空书有事实空提示",
                  page.locator("[data-f='pw-facts']").inner_text().find("还没有事实") >= 0)
            check("空书有裁定卡空提示",
                  page.locator("[data-f='pw-card-empty']").count() == 1)
            shoot(page, "dialog_empty")

            # ---------- ②b 回归锚界面录入 ----------
            page.locator("[data-f='pw-anchors']").scroll_into_view_if_needed()
            page.wait_for_timeout(250)
            check("回归锚分区存在（未启用状态，不冒充通过）",
                  page.locator("[data-f='pw-anchors']").count() == 1
                  and "未启用" in page.locator("[data-f='pw-anchor-status']").inner_text()
                  and page.locator("[data-f='pw-anchor-empty']").count() == 1,
                  page.locator("[data-f='pw-anchor-status']").inner_text())
            check("回归锚空态有文案（还没有条目）",
                  page.locator("[data-f='pw-anchor-empty']").count() == 1
                  and "还没有回归锚条目"
                  in page.locator("[data-f='pw-anchor-empty']").inner_text())
            page.locator("[data-f='pw-add-anchor']").click()
            ar0 = page.locator("[data-f='pw-anchor-row']").nth(0)
            ar0.locator("[data-f='pw-anchor-text']").fill("后颈的监控术式")
            ar0.locator("[data-f='pw-anchor-kind']").select_option("must_not_exist")
            ar0.locator("[data-f='pw-anchor-scope']").select_option("book")
            ar0.locator("[data-f='pw-anchor-note']").fill("统一前颈")
            page.locator("[data-f='pw-add-anchor']").click()
            ar1 = page.locator("[data-f='pw-anchor-row']").nth(1)
            ar1.locator("[data-f='pw-anchor-text']").fill("2026年5月")
            ar1.locator("[data-f='pw-anchor-kind']").select_option("must_exist")
            ar1.locator("[data-f='pw-anchor-scope']").select_option("chapter")
            check("选指定章后出现章号输入",
                  ar1.locator("[data-f='pw-anchor-chapter']").count() == 1)
            ar1.locator("[data-f='pw-anchor-chapter']").fill("2")
            ar1.locator("[data-f='pw-anchor-note']").fill("第二章时间锚")
            page.locator("[data-f='pw-save-anchors']").click()
            page.wait_for_timeout(1200)
            amsg = page.locator("[data-f='pw-ok']").inner_text() if page.locator("[data-f='pw-ok']").count() else ""
            check("保存回归锚成功（有回执）", "已保存" in amsg, amsg[:160])
            anch_p = tmp / "data" / "canon" / "anchors.json"
            check("anchors.json 真落盘", anch_p.is_file(), str(anch_p))
            adata = json.loads(anch_p.read_text(encoding="utf-8")) if anch_p.is_file() else {}
            aa = adata.get("anchors") or []
            check("落盘 2 条且 kind/scope/chapter 规范",
                  len(aa) == 2
                  and aa[0].get("text") == "后颈的监控术式"
                  and aa[0].get("kind") == "must_not_exist" and aa[0].get("scope") == "book"
                  and aa[1].get("text") == "2026年5月"
                  and aa[1].get("kind") == "must_exist"
                  and aa[1].get("scope") == "chapter" and aa[1].get("chapter") == 2, aa)
            check("保存后状态变“已启用 · 通过”",
                  "已启用 · 通过" in page.locator("[data-f='pw-anchor-status']").inner_text()
                  and page.locator("[data-f='pw-anchor-pass']").count() == 1,
                  page.locator("[data-f='pw-anchor-status']").inner_text())
            page.locator("[data-f='pw-anchors']").scroll_into_view_if_needed()
            page.wait_for_timeout(250)
            shoot(page, "dialog_anchors_saved")

            # ---------- ③ 缺时间锚不能保存 ----------
            page.locator("[data-f='pw-save-card']").click()
            page.wait_for_timeout(600)
            err1 = page.locator("[data-f='pw-err']").inner_text() if page.locator("[data-f='pw-err']").count() else ""
            check("缺时间锚 → 界面报错且不保存", "时间锚不能空" in err1, err1[:120])
            check("缺时间锚时卡文件没生成",
                  not (tmp / "data" / "canon" / "cards" / "01.json").exists())

            # ---------- ④ 填事实记录并保存 ----------
            page.locator("[data-f='pw-add-fact']").click()
            row0 = page.locator("[data-f='pw-fact-row']").nth(0)
            row0.locator("[data-f='pw-fact-subject']").fill("主角")
            row0.locator("[data-f='pw-fact-attribute']").fill("枪长")
            row0.locator("[data-f='pw-fact-value']").fill("2米")
            row0.locator("[data-f='pw-fact-source']").fill("正文")
            row0.locator("[data-f='pw-fact-state']").select_option("settled")
            page.locator("[data-f='pw-add-fact']").click()
            row1 = page.locator("[data-f='pw-fact-row']").nth(1)
            row1.locator("[data-f='pw-fact-subject']").fill("主角")
            row1.locator("[data-f='pw-fact-attribute']").fill("称谓")
            row1.locator("[data-f='pw-fact-value']").fill("他")
            row1.locator("[data-f='pw-fact-source']").fill("正文")
            row1.locator("[data-f='pw-fact-state']").select_option("settled")
            page.locator("[data-f='pw-add-cog']").click()
            crow = page.locator("[data-f='pw-cog-row']").nth(0)
            crow.locator("[data-f='pw-cog-subject']").fill("主角")
            crow.locator("[data-f='pw-cog-attribute']").fill("随身器物来源")
            crow.locator("[data-f='pw-cog-value']").fill("他记错了")
            crow.locator("[data-f='pw-cog-who']").fill("主角")
            crow.locator("[data-f='pw-cog-source']").fill("第3章")
            page.locator("[data-f='pw-save-ledger']").click()
            page.wait_for_timeout(1200)
            okmsg = page.locator("[data-f='pw-ok']").inner_text() if page.locator("[data-f='pw-ok']").count() else ""
            check("保存事实记录成功（有回执）", "已保存" in okmsg, okmsg[:160])
            facts_p = tmp / "data" / "canon" / "facts.json"
            check("facts.json 真落盘", facts_p.is_file(), str(facts_p))
            fdata = json.loads(facts_p.read_text(encoding="utf-8")) if facts_p.is_file() else {}
            check("落盘 2 条事实 + 1 条认知",
                  len(fdata.get("facts") or []) == 2
                  and len(fdata.get("cognition") or []) == 1, fdata)
            check("人物认知保留了 who",
                  (fdata.get("cognition") or [{}])[0].get("who") == "主角",
                  fdata.get("cognition"))
            shoot(page, "dialog_facts")

            # ---------- ⑤ 填本章裁定卡并保存 ----------
            page.locator("[data-f='pw-time-anchor']").fill("2025-11")
            page.locator("[data-f='pw-location']").fill("旧城档案馆")
            page.locator("[data-f='pw-present']").fill("主角\n师姐")
            page.locator("[data-f='pw-knowledge']").fill("主角：任务文书")
            page.locator("[data-f='pw-props']").fill("主角：长枪")
            page.locator("[data-f='pw-add-kv']").click()
            # 关键数值那一行是卡片里第 1 个 row（pw row 在成立卡内）
            kv_inputs = page.locator("[data-f='pw-kv-row']").locator("input")
            if kv_inputs.count() >= 3:
                kv_inputs.nth(0).fill("主角")
                kv_inputs.nth(1).fill("枪长")
                kv_inputs.nth(2).fill("2米")
            page.locator("[data-f='pw-goals']").fill("接任务")
            page.locator("[data-f='pw-locked']").fill("踩镲")
            page.locator("[data-f='pw-save-card']").click()
            page.wait_for_timeout(1400)
            okmsg2 = page.locator("[data-f='pw-ok']").inner_text() if page.locator("[data-f='pw-ok']").count() else ""
            check("保存本章裁定卡成功（有回执）", "已保存" in okmsg2, okmsg2[:160])
            card_p = tmp / "data" / "canon" / "cards" / "01.json"
            check("cards/01.json 真落盘", card_p.is_file(), str(card_p))
            cdata = json.loads(card_p.read_text(encoding="utf-8")) if card_p.is_file() else {}
            check("裁定卡字段落盘齐（时间锚/在场/知情/道具/数值/锁定句）",
                  cdata.get("time_anchor") == "2025-11"
                  and cdata.get("present") == ["主角", "师姐"]
                  and cdata.get("knowledge") == {"主角": ["任务文书"]}
                  and cdata.get("props") == {"主角": ["长枪"]}
                  and cdata.get("key_values") == [{"subject": "主角", "attribute": "枪长",
                                                   "value": "2米"}]
                  and cdata.get("locked_quotes") == ["踩镲"], cdata)
            check("状态变“已启用 · 通过”",
                  "已启用 · 通过" in page.locator("[data-f='pw-status']").inner_text(),
                  page.locator("[data-f='pw-status']").inner_text())
            check("写前检查显示通过",
                  "通过：" in page.locator("[data-f='pw-check']").inner_text(),
                  page.locator("[data-f='pw-check']").inner_text()[:160])
            check("裁定卡空提示消失（已有卡）",
                  page.locator("[data-f='pw-card-empty']").count() == 0)
            shoot(page, "dialog_saved")

            # ---------- ⑥ 换到第 2 章：如实说没有 ----------
            page.locator("[data-f='pw-chapter']").fill("2")
            page.locator("[data-f='pw-chapter']").dispatch_event("change")
            page.wait_for_timeout(1200)
            check("第 2 章如实说还没有裁定卡",
                  page.locator("[data-f='pw-card-empty']").count() == 1
                  and "第 2 章还没有裁定卡" in page.locator("[data-f='pw-card-empty']").inner_text(),
                  page.locator("[data-f='pw-card-empty']").inner_text()
                  if page.locator("[data-f='pw-card-empty']").count() else "")

            check("全程无 pageerror", not errors, errors[:3])
            browser.close()
    finally:
        try:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except Exception:                                  # noqa: BLE001
                proc.kill()
        except Exception:                                      # noqa: BLE001
            pass
        httpd.shutdown()
        shutil.rmtree(tmp, ignore_errors=True)

    print("-" * 68)
    print("通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    if FAIL:
        print("未通过：" + "、".join(FAIL))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
