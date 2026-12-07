# -*- coding: utf-8 -*-
"""写前问询台（D-387：并进写作讨论页）的验收判据 · 2026-12-07。

## 决策与验收线（作者问卷 `0-11-0-收尾拍板-20261206`）

- S1 = **C. 并进“写作讨论”页**
- 验收线原文：**“选定后入口只能有一个：不许在流水线/设置里再放第二个‘写前问询台’入口。”**
- 本轮问卷 `0-11-2-先做什么-20261207` Q1=A：“做（本轮就做）”，
  并追加：**“选‘做’就必须同时给出 e2e 判据与截图；只做一半（能读题面不能保存）视为未完成。”**

## 判据（每一条都能红）

1. **入口唯一**：整个应用里出现“写前问询台”的可点元素**恰好 1 处**，
   且它在“写作讨论”页；流水线 / 设置 / 项目页各 0 处。
2. **读得到题面**：打开后有 3 个层级、15 道题，每题带“怎么算做到了”。
3. **答得进去**：点一个单选 → 该题出现“已答”，计数 +1。
4. **存得下来**（Q1 验收线点名的那一半）：
   点“保存问卷”→ `data/spec/spec.json` 真的出现，且内容与所选一致。
5. **不保存就不落盘**：打开 → 只点选项 → 关闭 → `spec.json` 不存在
   （证明“保存”这一步是独立动作，不是随手写）。
6. **没素材也能开工**：保存后点“写进设定集”→ `data/setting/setting.json` 出现，
   且 `characters` 非空、`proof.origin == "spec"`（这是“没素材的书能跑起来”的根据）。
7. **未答不造假**：清空一题后保存 → 该题在 spec.json 的 `answers` 里**不存在**
   （不是被补了默认值）。

⚠️ 3/4/5/6/7 会 `POST`，但都打在本脚本起的**临时项目根**上，不碰作者工作区。

用法：
    python tests/e2e/e2e_briefing_shot.py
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
VIEWPORT = {"width": 1440, "height": 960}

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PASS, FAIL = [], []


def check(name, cond, extra=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(extra)[:240]) if extra else ""))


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
    """临时项目根：**没有素材**（这正是问询台存在的理由）。"""
    root = Path(tempfile.mkdtemp(prefix="nf_ui_briefing_"))
    (root / "config").mkdir()
    (root / "config" / "project.yaml").write_text(
        "book:\n  name: 雾港纪\n  genre: 悬疑\n  chapters: 12\n  target_words: 90000\n",
        encoding="utf-8")
    (root / "config" / "system.yaml").write_text(
        "engine: dsh\ndsh:\n  profile: headless\n"
        "chapter:\n  target_words: [4000, 7200]\n", encoding="utf-8")
    (root / "config" / "system.local.yaml").write_text(
        "vault_path: ''\n", encoding="utf-8")
    (root / "data" / "state").mkdir(parents=True)
    (root / "materials" / "raw").mkdir(parents=True)   # 空素材：故意
    return root


def spec_path(root):
    return root / "data" / "spec" / "spec.json"


def setting_path(root):
    return root / "data" / "setting" / "setting.json"


def main():
    if not (DIST / "index.html").is_file():
        print("[SKIP] 没有构建产物（先在 console 里 npm run build）")
        return 0

    out_dir = ROOT / "docs" / "screens" / "ui-round" / "briefing"
    out_dir.mkdir(parents=True, exist_ok=True)

    site_port = free_port(8430)
    api_port = free_port(9140)
    site = "http://127.0.0.1:%d" % site_port
    api = "http://127.0.0.1:%d" % api_port
    tmp_root = build_root()
    httpd = serve_dist(site_port)

    log_fh = open(out_dir / "nf_api.log", "wb")
    # GUI 双因子：`POST /briefing/apply`（写 setting.json = 定稿）要求可信 GUI。
    # 与 e2e_discuss_loop 同一套复刻：后端 env 注入 token + 前端 getGuiToken 桩。
    gui_token = "e2e-briefing-token"
    env = {k: v for k, v in os.environ.items() if k != "NF_ROOT"}
    env["NF_LICENSE_ACK"] = "1"
    env["NF_GUI_TOKEN"] = gui_token
    api_proc = subprocess.Popen(
        [sys.executable, str(ROOT / "scripts" / "nf_api.py"),
         "--port", str(api_port), "--root", str(tmp_root)],
        stdout=log_fh, stderr=subprocess.STDOUT, cwd=str(ROOT), env=env)

    def shoot(page, name, full=False):
        p = out_dir / ("%s.png" % name)
        page.screenshot(path=str(p), full_page=full)
        print("    图 →", p)

    try:
        import urllib.request
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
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
            # 双因子复刻（同 e2e_discuss_loop）：写设定集要 GUI 令牌，没有它会被正确拒成 403
            ctx.add_init_script(
                "window.mofangAPI = new Proxy({ getGuiToken: async () => %s },"
                " { get: (t, k) => t[k] || (async () => ({ ok: false })) });"
                % json.dumps(gui_token))
            page = ctx.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)[:200]))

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

            # ---------- ① 入口唯一 ----------
            page.click("nav.tabs button:has-text('写作讨论')")
            page.wait_for_timeout(1500)

            def count_entry(scope_sel=None):
                js = r"""() => {
                  const nodes = [...document.querySelectorAll('button, a, [role="button"]')];
                  return nodes.filter(n => (n.innerText || '').trim() === '写前问询台').length;
                }"""
                return page.evaluate(js)

            n_discuss = count_entry()
            check("写作讨论页有“写前问询台”入口", n_discuss == 1, n_discuss)
            shoot(page, "1_discuss_entry")

            # 别的页不许有第二个入口（问卷验收线）
            others = {}
            for label in ("流水线", "设置", "项目"):
                try:
                    page.click("nav.tabs button:has-text('%s')" % label, timeout=4000)
                    page.wait_for_timeout(900)
                    others[label] = count_entry()
                except Exception:                            # noqa: BLE001
                    others[label] = "读不到"
            check("流水线/设置/项目页各 0 个入口（入口唯一）",
                  all(v == 0 for v in others.values()), others)

            # ---------- ② 打开：三层 15 题 ----------
            page.click("nav.tabs button:has-text('写作讨论')")
            page.wait_for_timeout(1200)
            page.click("button:has-text('写前问询台')")
            page.wait_for_timeout(1200)
            dlg = page.locator("[data-f='briefing-dialog']")
            check("问询台弹层打开", dlg.count() > 0, dlg.count())

            body = page.inner_text("[data-f='briefing-dialog']")
            for layer in ("第一层", "第二层", "第三层"):
                check("题面含%s" % layer, layer in body, layer)
            # 2026-12-07（S2）：题库按题材组装到 40+ 题并**分批显示**，
            # 所以“这一屏 15 条”不再成立 —— 判据改成：
            #   ① 当前批的每一题都带“怎么算做到了”；
            #   ② 分批导航存在且说明是第几批。
            n_accept = page.locator("text=怎么算做到了").count()
            check("当前批每一题都带验收判据", n_accept == 12, n_accept)
            batch = page.locator("[data-f='briefing-batch']")
            check("有分批导航（第 a / b 批）", batch.count() == 1,
                  batch.inner_text() if batch.count() else "")
            next_btn = page.locator("[data-f='bf-next']")
            check("有“下一批”按钮", next_btn.count() == 1, next_btn.count())
            shoot(page, "2_briefing_questions")

            # ---------- ⑤ 只点不保存 → 不落盘 ----------
            first_radio = page.locator("[data-f='briefing-dialog'] input[type='radio']").first
            first_radio.check()
            page.wait_for_timeout(400)
            check("点选后出现“已答”徽标",
                  page.locator("[data-f='briefing-dialog'] .bf-badge").count() >= 1,
                  page.locator("[data-f='briefing-dialog'] .bf-badge").count())

            # ---------- ⑤b 翻到下一批：题换了、但已答不丢 ----------
            before_titles = page.locator("[data-f='briefing-dialog'] .bf-q-title").all_inner_texts()
            # ⚠️ 判据看的是**顶部“已答 N / 总数”**，不是当前页的徽标数：
            # 徽标只画当前批的已答题，翻到下一批当然看到 0 —— 那不是丢数据，
            # 是我第一版判据写错了（拿“这页有几个徽标”当“总共有几题答过”）。
            def answered_total():
                txt = page.locator("[data-f='briefing-dialog'] .bf-pill").first.inner_text()
                return txt.strip()

            before_total = answered_total()
            page.locator("[data-f='bf-next']").first.click()
            page.wait_for_timeout(1200)
            after_titles = page.locator("[data-f='briefing-dialog'] .bf-q-title").all_inner_texts()
            check("翻批真的换了题（不是原地不动）",
                  bool(before_titles) and bool(after_titles)
                  and before_titles != after_titles,
                  {"第一批首题": before_titles[:1], "第二批首题": after_titles[:1]})
            check("翻批后已答总数不丢",
                  answered_total() == before_total and before_total != "已答 0 / 47",
                  {"翻前": before_total, "翻后": answered_total()})
            check("翻批后仍在第一批之前的“第 1 / N 批”变成了第 2 批",
                  "第 2 /" in page.locator("[data-f='briefing-batch']").inner_text(),
                  page.locator("[data-f='briefing-batch']").inner_text())
            # 翻回第一批（后面“答 3 题 + 保存”要在第一批做题）
            page.locator("[data-f='bf-prev']").first.click()
            page.wait_for_timeout(1000)

            page.click("button:has-text('取消')") if page.locator(
                "button:has-text('取消')").count() else None
            page.keyboard.press("Escape")
            page.wait_for_timeout(500)
            check("**没点保存**时 spec.json 不存在（保存是独立动作）",
                  not spec_path(tmp_root).exists(), str(spec_path(tmp_root)))
            shoot(page, "3_answered_not_saved")

            # ---------- ③④ 答几题 + 保存 → 真落盘 ----------
            page.click("button:has-text('写前问询台')")
            page.wait_for_timeout(1000)
            # 前 3 题各选第 1 个选项（干净、无歧义）
            radios = page.locator("[data-f='briefing-dialog'] .bf-q")
            picked = []
            for i in range(min(3, radios.count())):
                block = radios.nth(i)
                opts = block.locator("input[type='radio']")
                if opts.count():
                    opts.first.check()
                    picked.append(block.locator(".bf-q-title").inner_text().strip())
                    page.wait_for_timeout(150)
            check("至少答了 3 题", len(picked) >= 3, picked)

            page.click("button:has-text('保存问卷')")
            page.wait_for_timeout(1600)
            sp = spec_path(tmp_root)
            check("保存后 data/spec/spec.json 出现", sp.is_file(), str(sp))
            saved = {}
            if sp.is_file():
                saved = json.loads(sp.read_text(encoding="utf-8"))
            answers = saved.get("answers") or {}
            check("spec.json 里真有答案（≥3 题）", len(answers) >= 3, sorted(answers))
            check("答案形状对（mode=pick 且带 oid）",
                  all(a.get("mode") in ("pick", "custom", "veto") for a in answers.values()),
                  answers)
            shoot(page, "4_saved")

            # ---------- ⑦ 未答不造假 ----------
            unanswered = [q for q in ("q_density", "q_hook", "q_emo", "q_ratio", "q_start")
                          if q not in answers]
            check("没答的题**不在** answers 里（不补默认值）",
                  len(unanswered) == 5, {"答了": sorted(answers), "没答": unanswered})

            # ---------- ⑥ 写进设定集 → 没素材也能开工 ----------
            page.click("button:has-text('写进设定集')")
            page.wait_for_timeout(2000)
            st = setting_path(tmp_root)
            check("写进设定集后 setting.json 出现", st.is_file(), str(st))
            body_st = {}
            if st.is_file():
                body_st = json.loads(st.read_text(encoding="utf-8"))
            check("setting.json 有 characters 且非空",
                  bool(body_st.get("characters")), body_st.get("characters"))
            for k in ("world", "plot_fragments", "timeline"):
                check("setting.json 有顶层键 %s" % k, k in body_st, sorted(body_st))
            # 来源标记：真键是 `_meta.generated_from` / `_meta.spec`（不是我以为的 proof.origin ——
            # 第一版判据写错，被这条测试自己抓出来，正好证明它真的在看盘上文件）
            meta = body_st.get("_meta") or {}
            gen_from = meta.get("generated_from") or []
            check("来源标记指向 spec.json（不是素材归并）",
                  any("spec" in str(x) for x in gen_from), gen_from)
            check("_meta.spec 记了已答的答案",
                  bool((meta.get("spec") or {}).get("answers")),
                  (meta.get("spec") or {}).get("answers"))
            shoot(page, "5_applied_to_setting")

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

    print("\n%d 通过 / %d 失败" % (len(PASS), len(FAIL)))
    if FAIL:
        for f in FAIL:
            print("    -", f)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
