# -*- coding: utf-8 -*-
"""写作讨论问答 P0-B · 界面真机验收（2026-12-30 · 问卷 1230）。

自带 fixture 工作区 + 真 nf_api（NF_API_ALLOW_FAKE=1 走假模型）+ 静态前端 + playwright。

判据（每条能红）：
1. **入口唯一**：写作讨论页恰有 1 个 `[data-f='open-qa']`（文案“问答”），流水线/设置/项目页各 0 个；
   写前问询台入口仍在原位（唯一 1 个）；
2. 打开弹层（`[data-f='qa-dialog']`）：空书显示“还没有问答卷”空态；AP 出题表单（题数/模式/主题）；
3. 让 AI 出题（count=10）：出 10 题（>6）、落在临时根 `data/qa/decks/`；弹层显示进度“已答 0 / 10”、
   一页 8 题 + 翻页（第 1/2 页）→ 第 2 页有 Q9/Q10；
4. 六态在界面真能点并落盘（临时根 answers 文件 / 界面状态与记录）：
   Q1 选这个（已选，已答 1）；Q2 否定选项（空理由也收，已否，记录里能看到）；
   Q3 改一句（已改一句，已答 2）；Q4 这题问错了（空理由报错、填了才收 → 已撕题反问）；
   Q5 跳过；Q6 我自判；再摆几个/重出这道题 → 第 2 版（旧版进 variants）；
5. 并进（D6=B）：一开始没有已答题时并进按钮禁用；答完点“并进书级讨论定稿”→
   临时根 `data/discuss/book/` 多出一条 decided 讨论且 must 只收已答 2 题（未答/被否/反问/跳过/自判不进）；
   点“并进规格书”→ `data/spec/spec.json` 的 brain.rules 有 2 行；
6. 总则（跨书）：切“总则（跨书）”→ 空态 → AI 出一卷 step 题（3 题）→ 逐题一屏 + 上一题/下一题 +
   再摆几个 + 跳过；总则卷没有并进按钮（并说明跨书）；再切回本书仍能看到本书卷；
7. 截图：改前（before.png）/改后（after.png）同视口 1440×960 同数据；另出题面/作答/总则逐题截图；
8. 没有 pageerror；界面文案不出现内部黑话（由 `ui_copy_audit --check` 另跑）。

用法：python tests/e2e/e2e_qa_panel.py
"""
import io
import json
import os
import shutil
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
OUT_DIR = ROOT / "docs" / "screens" / "ui-round" / "qa"
GUI_TOKEN = "e2e-qa-token"

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")


def _free_port(start):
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
    """临时项目根：seed 一条书级讨论（前后同数据）+ 最小配置。"""
    root = Path(tempfile.mkdtemp(prefix="nf_e2e_qa_"))
    (root / "config").mkdir(parents=True)
    (root / "config" / "project.yaml").write_text(
        'book:\n  name: "测试书"\n  genre: "悬疑"\n  chapters: 12\n  target_words: 90000\n',
        encoding="utf-8")
    (root / "config" / "system.yaml").write_text(
        "engine: dsh\ndsh:\n  profile: headless\ngates:\n  agent_mode: true\n"
        "chapter:\n  target_words: [4000, 7200]\n", encoding="utf-8")
    (root / "config" / "system.local.yaml").write_text("vault_path: ''\n", encoding="utf-8")
    (root / "data" / "state").mkdir(parents=True)
    (root / "materials" / "raw").mkdir(parents=True)
    dc = root / "data" / "discuss" / "book"
    dc.mkdir(parents=True)
    (dc / "写什么.json").write_text(json.dumps({
        "chapter": "book", "topic": "写什么", "status": "open",
        "created_at": "2026-12-30T09:00:00", "rounds": 1, "last_role": "author",
        "updated_at": "2026-12-30T09:05:00", "md": "", "decided_at": None,
        "constraints": None,
    }, ensure_ascii=False), encoding="utf-8")
    (dc / "写什么.md").write_text(
        "# 整本书讨论：写什么\n\n**待解决的问题**：这本书讲什么？\n\n"
        "### 第 1 轮 · 作者（2026-12-30T09:05:00）\n\n"
        "先写一个修表匠，所有修不好的表都停在同一时刻。\n",
        encoding="utf-8")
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
                               ("  → " + str(detail)[:240]) if detail else ""))

    tmp = build_root()
    site_port = _free_port(8480)
    api_port = _free_port(9180)
    api = "http://127.0.0.1:%d" % api_port
    site = "http://127.0.0.1:%d" % site_port
    httpd = serve_dist(site_port)
    env = {k: v for k, v in os.environ.items() if k != "NF_ROOT"}
    env["NF_LICENSE_ACK"] = "1"
    env["NF_GUI_TOKEN"] = GUI_TOKEN
    env["NF_API_ALLOW_FAKE"] = "1"
    log_fh = open(tmp / "nf_api.log", "wb")
    proc = subprocess.Popen(
        [sys.executable, str(ROOT / "scripts" / "nf_api.py"),
         "--port", str(api_port), "--root", str(tmp)],
        stdout=log_fh, stderr=subprocess.STDOUT, cwd=str(ROOT), env=env)

    def shoot(page, name):
        p = OUT_DIR / ("%s.png" % name)
        page.screenshot(path=str(p), full_page=False)
        print("    图 →", p.relative_to(ROOT))

    def api_req(method, path, body=None, timeout=40, gui=True):
        data = (json.dumps(body or {}, ensure_ascii=False).encode("utf-8")
                if method == "POST" else None)
        headers = {"Content-Type": "application/json"}
        headers["X-Mofang-Source"] = "gui" if gui else "test"
        if gui:
            headers["X-Mofang-Token"] = GUI_TOKEN
        r = urllib.request.Request(api + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(r, timeout=timeout) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read().decode("utf-8"))
            except Exception:                                  # noqa: BLE001
                return e.code, {}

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
            page.wait_for_timeout(1600)
            if page.locator(".disclaimer-mask").count():
                page.locator(".disclaimer-body").evaluate(
                    "el => { el.scrollTop = el.scrollHeight; }")
                page.wait_for_timeout(250)
                cb = page.locator(".disclaimer-check input")
                if cb.count():
                    cb.first.check()
                page.locator("button:has-text('我已阅读并同意')").first.click()
                page.wait_for_timeout(500)

            # ---------- ① 入口唯一（写作讨论页 1 个；别处 0 个） ----------
            page.click("nav.tabs button:has-text('写作讨论')")
            page.wait_for_timeout(1400)
            check("写作讨论页有“问答”入口（data-f=open-qa 恰 1 个）",
                  page.locator("[data-f='open-qa']").count() == 1,
                  page.locator("[data-f='open-qa']").count())
            check("入口文案是“问答”",
                  (page.locator("[data-f='open-qa']").first.inner_text() or "").strip() == "问答",
                  page.locator("[data-f='open-qa']").first.inner_text())
            check("写前问询台入口仍在原位（唯一 1 个）",
                  page.locator("[data-f='open-briefing']").count() == 1,
                  page.locator("[data-f='open-briefing']").count())
            shoot(page, "after")
            others = {}
            for label in ("流水线", "设置", "项目"):
                try:
                    page.click("nav.tabs button:has-text('%s')" % label, timeout=4000)
                    page.wait_for_timeout(800)
                    others[label] = page.locator("[data-f='open-qa']").count()
                except Exception:                              # noqa: BLE001
                    others[label] = "读不到"
            check("流水线 / 设置 / 项目页各 0 个“问答”入口",
                  all(v == 0 for v in others.values()), others)

            # ---------- ② 打开弹层：空态 + 出题表单 ----------
            page.click("nav.tabs button:has-text('写作讨论')")
            page.wait_for_timeout(1200)
            page.click("[data-f='open-qa']")
            page.wait_for_timeout(1000)
            check("问答弹层打开", page.locator("[data-f='qa-dialog']").count() == 1)
            check("空书有文案（还没有问答卷 —— 不是空着）",
                  page.locator("[data-f='qa-empty']").count() >= 1
                  and "还没有问答卷" in page.locator("[data-f='qa-empty']").first.inner_text(),
                  page.locator("[data-f='qa-empty']").first.inner_text()[:80])
            check("有“让 AI 出题”按钮 / 题数 / 模式",
                  page.locator("[data-f='qa-generate']").count() == 1
                  and page.locator("[data-f='qa-count']").count() == 1
                  and page.locator("[data-f='qa-mode']").count() == 1)
            shoot(page, "dialog_empty")

            # ---------- ③ 让 AI 出题（count=10，>6） ----------
            page.fill("[data-f='qa-count']", "10")
            page.select_option("[data-f='qa-mode']", "batch")
            page.click("[data-f='qa-generate']")
            page.wait_for_timeout(2200)
            check("出题成功：进度“已答 0 / 10”",
                  "0 / 10" in page.locator("[data-f='qa-progress']").first.inner_text(),
                  page.locator("[data-f='qa-progress']").first.inner_text())
            decks_files = sorted((tmp / "data" / "qa" / "decks").glob("*.json"))
            check("题面落到临时根 data/qa/decks/（只 1 卷）", len(decks_files) == 1,
                  [p.name for p in decks_files])
            deck_file = decks_files[0] if decks_files else None
            deck = json.loads(deck_file.read_text(encoding="utf-8")) if deck_file else {}
            did = deck.get("id") or ""
            check("落盘的卷有 10 题（不再 ≤6）", len(deck.get("questions") or []) == 10,
                  len(deck.get("questions") or []))
            check("卷里每题带 src/opinion/line/now/notAnswer 与 2 个选项",
                  all(q.get("src") and q.get("opinion") and q.get("line") and q.get("now")
                      and q.get("notAnswer") and len(q.get("options") or []) == 2
                      for q in (deck.get("questions") or [])),
                  [q.get("id") for q in (deck.get("questions") or [])])
            check("当前页 8 题 + 翻页（第 1 / 2 页）",
                  page.locator("[data-f='qa-q']").count() == 8
                  and "第 1 / 2 页" in page.locator(".qa-pagenav").inner_text(),
                  page.locator("[data-f='qa-q']").count())
            check("没答任何题时并进按钮是禁用的",
                  page.locator("[data-f='qa-merge-discuss']").is_disabled()
                  and page.locator("[data-f='qa-merge-spec']").is_disabled())
            shoot(page, "dialog_questions")
            page.click("[data-f='qa-page-next']")
            page.wait_for_timeout(400)
            check("第 2 页有 Q9 / Q10",
                  page.locator("[data-f='qa-q'][data-qid='Q9']").count() == 1
                  and page.locator("[data-f='qa-q'][data-qid='Q10']").count() == 1
                  and "第 2 / 2 页" in page.locator(".qa-pagenav").inner_text(),
                  page.locator("[data-f='qa-q']").count())
            page.click("[data-f='qa-page-prev']")
            page.wait_for_timeout(400)

            def q(qid):
                return page.locator("[data-f='qa-q'][data-qid='%s']" % qid)

            def progress():
                return page.locator("[data-f='qa-progress']").first.inner_text()

            def state_of(qid):
                return q(qid).locator("[data-f='qa-state']").first.inner_text().strip()

            # ---------- ④ 六态在界面上真能点 ----------
            # Q1 选这个
            q("Q1").locator("[data-f='qa-pick'][data-k='A']").click()
            page.wait_for_timeout(900)
            check("Q1 选这个 → 状态“已选”且已答 1",
                  state_of("Q1") == "已选" and "1 / 10" in progress(),
                  (state_of("Q1"), progress()))
            ans_path = tmp / "data" / "qa" / "answers" / (did + ".json")
            check("作答落到 answers 文件（Q1 pick A）",
                  ans_path.is_file() and json.loads(ans_path.read_text(encoding="utf-8"))
                  ["answers"].get("Q1", {}).get("current", {}).get("kind") == "pick",
                  str(ans_path))
            # Q2 否定这个选项（空理由也收）
            q("Q2").locator("[data-f='qa-reject-opt'][data-k='B']").click()
            page.wait_for_timeout(300)
            check("点否定选项出现编辑框", page.locator("[data-f='qa-edit']").count() == 1)
            page.click("[data-f='qa-edit-submit']")
            page.wait_for_timeout(900)
            check("Q2 否定选项（理由留空）→ 状态“已否”；已答仍 1",
                  state_of("Q2") == "已否" and "1 / 10" in progress(),
                  (state_of("Q2"), progress()))
            ans = json.loads(ans_path.read_text(encoding="utf-8"))["answers"]
            ev2 = (ans.get("Q2") or {}).get("current") or {}
            check("Q2 记录：reject + k=B + reason 空",
                  ev2.get("kind") == "reject" and ev2.get("k") == "B"
                  and ev2.get("reason") == "", ev2)
            q("Q2").locator("[data-f='qa-history-toggle']").click()
            page.wait_for_timeout(300)
            hist = q("Q2").locator("[data-f='qa-history']").inner_text()
            check("Q2 记录面板有“已否”与选项快照",
                  "已否" in hist and "走向乙" in hist, hist[:80])
            # Q3 改一句
            q("Q3").locator("[data-f='qa-amend']").click()
            page.wait_for_timeout(250)
            page.fill("[data-f='qa-edit-text']", "我要自己定这一句")
            page.click("[data-f='qa-edit-submit']")
            page.wait_for_timeout(900)
            check("Q3 改一句 → 状态“已改一句”且已答 2",
                  state_of("Q3") == "已改一句" and "2 / 10" in progress(),
                  (state_of("Q3"), progress()))
            # Q4 撕题反问：空理由报错、填了才收
            q("Q4").locator("[data-f='qa-askback']").click()
            page.wait_for_timeout(250)
            page.click("[data-f='qa-edit-submit']")
            page.wait_for_timeout(400)
            check("撕题反问空理由 → 报错且仍未答",
                  page.locator("[data-f='qa-err']").count() >= 1 and state_of("Q4") == "未答",
                  (page.locator("[data-f='qa-err']").first.inner_text()[:60]
                   if page.locator("[data-f='qa-err']").count() else "", state_of("Q4")))
            page.fill("[data-f='qa-edit-text']", "这题问错了：应该先问读者是谁")
            page.click("[data-f='qa-edit-submit']")
            page.wait_for_timeout(900)
            check("Q4 撕题反问 → 状态“已撕题反问”（不算已答）",
                  state_of("Q4") == "已撕题反问" and "2 / 10" in progress(),
                  (state_of("Q4"), progress()))
            # Q5 跳过 / Q6 我自判（自判理由留空可交）
            q("Q5").locator("[data-f='qa-skip']").click()
            page.wait_for_timeout(800)
            check("Q5 跳过 → 状态“已跳过”", state_of("Q5") == "已跳过", state_of("Q5"))
            q("Q6").locator("[data-f='qa-self']").click()
            page.wait_for_timeout(250)
            page.click("[data-f='qa-edit-submit']")
            page.wait_for_timeout(900)
            check("Q6 我自判（理由留空）→ 状态“你自判”",
                  state_of("Q6") == "你自判", state_of("Q6"))
            # Q4 重出这道题（撕题反问后）→ 第 2 版
            q("Q4").locator("[data-f='qa-repose']").click()
            page.wait_for_timeout(1300)
            deck2 = json.loads(deck_file.read_text(encoding="utf-8"))
            q4d = [x for x in deck2["questions"] if x["id"] == "Q4"][0]
            check("重出这道题 → 第 2 版、旧版进 variants",
                  str(q4d.get("ask") or "").startswith("（重摆版）")
                  and len(q4d.get("variants") or []) == 1
                  and "第 2 版" in q("Q4").inner_text(),
                  (q4d.get("ask"), len(q4d.get("variants") or [])))
            shoot(page, "dialog_answered")

            # ---------- ⑤ 并进（只收已答 2 题：Q1 + Q3） ----------
            check("有已答题后并进按钮可点",
                  not page.locator("[data-f='qa-merge-discuss']").is_disabled()
                  and not page.locator("[data-f='qa-merge-spec']").is_disabled())
            page.click("[data-f='qa-merge-discuss']")
            page.wait_for_timeout(1400)
            dc = tmp / "data" / "discuss" / "book"
            jss = [p for p in dc.glob("*.json") if not p.name.endswith(".actions.json")]
            qa_threads = []
            for p in jss:
                try:
                    st = json.loads(p.read_text(encoding="utf-8"))
                except Exception:                              # noqa: BLE001
                    continue
                if str(st.get("topic") or "").startswith("问答："):
                    qa_threads.append((p, st))
            check("并进书级讨论定稿：新一条已定稿讨论落盘", len(qa_threads) == 1,
                  [p.name for p, _ in qa_threads])
            st = qa_threads[0][1] if qa_threads else {}
            must = ((st.get("constraints") or {}).get("must") or [])
            check("只收已答 2 题（Q1 选 + Q3 改一句）；未答/被否/反问/跳过/自判不进",
                  st.get("status") == "decided" and len(must) == 2
                  and any("Q1" in x for x in must) and any("Q3" in x for x in must)
                  and not any(x in "\n".join(must) for x in ("Q2", "Q4", "Q5", "Q6")),
                  must)
            page.click("[data-f='qa-merge-spec']")
            page.wait_for_timeout(1600)
            spec_p = tmp / "data" / "spec" / "spec.json"
            spec = json.loads(spec_p.read_text(encoding="utf-8")) if spec_p.is_file() else {}
            rules = (spec.get("brain") or {}).get("rules") or []
            check("并进规格书：spec.json brain.rules 有 2 行（带来源）",
                  spec_p.is_file() and len(rules) == 2
                  and all("写作讨论" in str(r) for r in rules), rules)
            check("并进回执有文案（qa-ok）",
                  page.locator("[data-f='qa-ok']").count() >= 1
                  and "并进" in page.locator("[data-f='qa-ok']").first.inner_text(),
                  page.locator("[data-f='qa-ok']").first.inner_text()[:80])

            # 再用 AI 出一卷本书题：与已有问答全部重复 → 报错且不新增卷
            page.fill("[data-f='qa-count']", "2")
            page.click("[data-f='qa-generate']")
            page.wait_for_timeout(1800)
            check("重复出题被拒（界面显示报错，卷数不增）",
                  page.locator("[data-f='qa-err']").count() >= 1
                  and len(list((tmp / "data" / "qa" / "decks").glob("*.json"))) == 1,
                  page.locator("[data-f='qa-err']").first.inner_text()[:100]
                  if page.locator("[data-f='qa-err']").count() else "")

            # ---------- ⑥ 总则（跨书）：逐题一屏 + 再摆几个 + 跳过 + 没有并进按钮 ----------
            page.click("[data-f='qa-scope-general']")
            page.wait_for_timeout(1200)
            check("总则空态有文案",
                  page.locator("[data-f='qa-empty']").count() >= 1,
                  page.locator("[data-f='qa-empty']").first.inner_text()[:60]
                  if page.locator("[data-f='qa-empty']").count() else "")
            page.fill("[data-f='qa-count']", "3")
            page.select_option("[data-f='qa-mode']", "step")
            page.click("[data-f='qa-generate']")
            page.wait_for_timeout(2200)
            check("总则 AI 出题成功（0 / 3）",
                  "0 / 3" in progress(), progress())
            gd = sorted((tmp / "data" / "preferences" / "decks").glob("*.json"))
            check("总则卷落 data/preferences/decks/（不放 data/qa）",
                  len(gd) == 1 and not (tmp / "data" / "qa" / "decks" / gd[0].name).exists(),
                  [p.name for p in gd])
            check("总则卷没有并进按钮（跨书不进某本书）",
                  page.locator("[data-f='qa-merge-discuss']").count() == 0
                  and page.locator("[data-f='qa-merge-spec']").count() == 0
                  and "总则跨书" in page.locator(".qa-foot-note").inner_text(),
                  page.locator(".qa-foot-note").inner_text()[:80])
            check("逐题模式：一题一屏 + 上一题/下一题",
                  page.locator("[data-f='qa-q']").count() == 1
                  and page.locator("[data-f='qa-step-prev']").count() == 1
                  and page.locator("[data-f='qa-step-next']").count() == 1)
            gq1 = page.locator("[data-f='qa-q']").get_attribute("data-qid")
            shoot(page, "dialog_general_step")
            page.click("[data-f='qa-step-next']")
            page.wait_for_timeout(300)
            gq2 = page.locator("[data-f='qa-q']").get_attribute("data-qid")
            check("下一题真的换题", gq1 != gq2 and gq2 == "Q2", (gq1, gq2))
            page.click("[data-f='qa-step-prev']")
            page.wait_for_timeout(300)
            check("上一题回到 Q1", page.locator("[data-f='qa-q']").get_attribute("data-qid") == "Q1")
            # 再摆几个（总则 Q1）
            page.locator("[data-f='qa-q']").locator("[data-f='qa-repose']").click()
            page.wait_for_timeout(1300)
            gdf = json.loads(gd[0].read_text(encoding="utf-8"))
            gq = gdf["questions"][0]
            check("总则 Q1 再摆几个 → 第 2 版（旧版进 variants）",
                  str(gq.get("ask") or "").startswith("（重摆版）")
                  and len(gq.get("variants") or []) == 1,
                  (gq.get("ask"), len(gq.get("variants") or [])))
            # 跳过
            page.locator("[data-f='qa-q']").locator("[data-f='qa-skip']").click()
            page.wait_for_timeout(800)
            gdf2 = json.loads(gd[0].read_text(encoding="utf-8"))
            check("总则 Q1 跳过 → answers 里 kind=skip",
                  gdf2.get("id") and json.loads(
                      (tmp / "data" / "preferences" / "answers"
                       / (gdf2["id"] + ".json")).read_text(encoding="utf-8"))
                  ["answers"]["Q1"]["current"]["kind"] == "skip")
            # 切回本书：仍能看到本书卷（且已答 2）
            page.click("[data-f='qa-scope-book']")
            page.wait_for_timeout(1400)
            check("切回本书：本书卷还在、仍显示已答 2 / 10",
                  page.locator("[data-f='qa-deck']").count() == 1
                  and "2 / 10" in progress(),
                  (page.locator("[data-f='qa-deck']").count(), progress()))
            shoot(page, "dialog_back_book")

            check("无 pageerror", not errors, errors[:3])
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
