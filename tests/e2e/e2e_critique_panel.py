# -*- coding: utf-8 -*-
"""批评账面板（写作讨论页 → 批评记录）真机验收，2026-12-22。

跑法：
  .venv\\Scripts\\python.exe tests\\e2e\\e2e_critique_panel.py --before-only
  .venv\\Scripts\\python.exe tests\\e2e\\e2e_critique_panel.py

自起：临时工作区 + 真实 nf_api（空闲端口）+ renderer/dist 静态服务 + Playwright。
不碰真实 data/。截图两态同视口 1440x940、同账本数据。
"""
import functools
import http.server
import json
import os
import pathlib
import re
import shutil
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[2]
DIST = ROOT / "console" / "renderer" / "dist"
SHOT_DIR = ROOT / "docs" / "screens" / "critique-ledger-20261222"
SHOT_DIR.mkdir(parents=True, exist_ok=True)

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
os.environ["NF_E2E_NO_FIRST_RUN"] = "1"

try:
    from playwright.sync_api import sync_playwright                         # noqa: E402
except ImportError:
    print("[SKIP] 未安装 playwright —— 本脚本是真机验收，不是离线用例。")
    sys.exit(0)

import e2e_ux_verify as UX                                              # noqa: E402

PASS, FAIL = [], []
GUI_TOKEN = "e2e-critique-token"
BOOK = "批评账验收书"


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                          ("  → " + str(detail)[:240]) if detail else ""))


def write(ws, rel, text):
    p = ws / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def ledger_fixture():
    """固定账本（只写临时工作区，绝不碰真实 data/）。"""
    i1 = "n-20261222-120000-aaaaaa"
    i2 = "n-20261222-120001-bbbbbb"
    rows = [
        {"id": i1, "type": "issue", "text": "结尾该怎么收", "depth": "structure",
         "parent": "", "scope": "chapter", "status": "open", "by": "author",
         "anchor": {"book": BOOK, "chapter": 1, "term": "", "quote": "",
                    "para_hash": ""}, "at": "2026-12-22T12:00:00"},
        {"id": "n-20261222-120002-cccccc", "type": "position",
         "text": "结尾再点一次题", "issue": i1, "status": "rejected",
         "scope": "chapter", "by": "ai", "supersedes": [],
         "anchor": {"book": BOOK, "chapter": 1, "term": "",
                    "quote": "", "para_hash": ""}, "at": "2026-12-22T12:00:01"},
        {"id": "n-20261222-120003-dddddd", "type": "argument",
         "text": "它在替读者算账", "position": "n-20261222-120002-cccccc",
         "stance": "con", "by": "author", "at": "2026-12-22T12:00:02"},
        {"id": "n-20261222-120004-eeeeee", "type": "position",
         "text": "结尾只留一个具体物象", "issue": i1, "status": "open",
         "scope": "chapter", "by": "ai", "supersedes": [],
         "anchor": {"book": BOOK, "chapter": 1, "term": "",
                    "quote": "", "para_hash": ""}, "at": "2026-12-22T12:00:03"},
        {"id": "n-20261222-120005-ffffff", "type": "position",
         "text": "旧稿里的原句会漂", "issue": i1, "status": "open",
         "scope": "chapter", "by": "ai", "supersedes": [],
         "anchor": {"book": BOOK, "chapter": 1, "term": "",
                    "quote": "旧稿里已经删掉的一句", "para_hash": ""},
         "at": "2026-12-22T12:00:05"},
        {"id": i2, "type": "issue", "text": "整本书的前提站不站得住",
         "depth": "root", "parent": "", "scope": "book", "status": "open",
         "by": "author", "anchor": {"book": BOOK, "chapter": None, "term": "",
                                    "quote": "", "para_hash": ""},
         "at": "2026-12-22T12:00:04"},
    ]
    return "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n"


def build_workspace():
    ws = pathlib.Path(tempfile.mkdtemp(prefix="nf_critique_ui_"))
    (ws / "config").mkdir()
    for n in ("system.yaml", "project.yaml"):
        src = ROOT / "config" / n
        if not src.exists():
            src = ROOT / "config" / (n + ".example")
        shutil.copy2(src, ws / "config" / n)
    proj = (ws / "config" / "project.yaml").read_text(encoding="utf-8")
    proj = re.sub(r"(?m)^(\s*name:\s*).*$", r'\1"%s"' % BOOK, proj, count=1)
    proj = re.sub(r"(?m)^(\s*chapters:\s*)\d+", r"\g<1>4", proj, count=1)
    (ws / "config" / "project.yaml").write_text(proj, encoding="utf-8")
    try:
        (ws / "prompts").symlink_to(ROOT / "prompts", target_is_directory=True)
    except OSError:
        shutil.copytree(ROOT / "prompts", ws / "prompts", dirs_exist_ok=True)
    write(ws, "data/setting/setting.json", json.dumps({
        "characters": [{"id": "c1", "name": "白塔", "role": "主角", "traits": ["寡言"]}],
        "world": {"locations": [], "factions": [], "items": [], "magic_system": []},
        "plot_fragments": [], "timeline": [],
    }, ensure_ascii=False, indent=2))
    write(ws, "data/critique/nodes.jsonl", ledger_fixture())
    write(ws, "data/chapters/raw/01.md", "改稿后还留在正文里的一句话。\n")
    write(ws, "data/rejects/dislikes.jsonl", json.dumps({
        "id": "d-20261222-120000-ffffff", "kind": "suggestion",
        "claim": "不要在结尾解释主题", "reason": "像作文", "chapter": 1,
        "para_hash": "", "raw": "", "at": "2026-12-22T12:00:00",
    }, ensure_ascii=False) + "\n")
    (ws / "materials" / "raw").mkdir(parents=True, exist_ok=True)
    (ws / "data" / "state").mkdir(parents=True, exist_ok=True)
    return ws


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def wait_port(port, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.25)
    return False


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def start_static():
    handler = functools.partial(QuietHandler, directory=str(DIST))
    socketserver.TCPServer.allow_reuse_address = True
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, "http://127.0.0.1:%d" % httpd.server_address[1]


def start_api(ws):
    port = free_port()
    log = pathlib.Path(tempfile.mkstemp(prefix="nf_critique_api_", suffix=".log")[1])
    env = dict(os.environ)
    env["NF_LICENSE_ACK"] = "1"
    env["NF_GUI_TOKEN"] = GUI_TOKEN
    p = subprocess.Popen(
        [sys.executable, str(ROOT / "scripts" / "nf_api.py"),
         "--port", str(port), "--root", str(ws)],
        cwd=str(ROOT), env=env, stdout=open(log, "w", encoding="utf-8"),
        stderr=subprocess.STDOUT)
    if not wait_port(port):
        print("---- nf_api log ----")
        print(log.read_text(encoding="utf-8", errors="replace")[-2000:])
    return p, "http://127.0.0.1:%d" % port, log


def shot(page, name, clip=None):
    page.wait_for_timeout(450)
    p = SHOT_DIR / ("%s.png" % name)
    page.screenshot(path=str(p), full_page=False, clip=clip)
    print("      shot → %s" % p)
    return p


def open_discuss(page):
    page.locator("nav.tabs button", has_text="写作讨论").first.click()
    page.wait_for_timeout(1400)


def api_get(api, path):
    with urllib.request.urlopen(api + path, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def wait_map(api, predicate, timeout=20):
    """等 API 的 critique map 满足条件（避免和 DOM 重绘抢时序）。"""
    t0 = time.time()
    last = None
    while time.time() - t0 < timeout:
        try:
            last = api_get(api, "/critique/map")
            if predicate(last):
                return last
        except Exception:                                      # noqa: BLE001
            pass
        time.sleep(0.25)
    return last or {}


def main(argv=None):
    before_only = "--before-only" in (argv if argv is not None else sys.argv[1:])
    ws = build_workspace()
    api_proc = None
    httpd = None
    try:
        httpd, site = start_static()
        api_proc, api, api_log = start_api(ws)
        UX.SITE = site
        UX.GUI_TOKEN = GUI_TOKEN
        with sync_playwright() as p:
            browser = p.chromium.launch()
            ctx, page, errs, bad = UX.new_page(browser, api, "critique")
            open_discuss(page)
            if before_only:
                shot(page, "before_discuss")
                btn = page.locator('[data-f="open-critique"]')
                if btn.count():
                    btn.first.click()
                    d = page.locator('[data-f="critique-dialog"]')
                    d.wait_for(timeout=15000)
                    d.get_by_text("结尾该怎么收", exact=False).first.wait_for(timeout=15000)
                    shot(page, "before_dialog")
                check("改前截图已生成（写作讨论页 / 批评记录）",
                      (SHOT_DIR / "before_discuss.png").is_file()
                      and (SHOT_DIR / "before_dialog.png").is_file())
                print("\n== 改前截图模式：%d 通过 / %d 失败 ==" % (len(PASS), len(FAIL)))
                return 0 if not FAIL else 1

            page.wait_for_timeout(600)
            check("写作讨论页已打开",
                  page.locator(".db-wrap").count() >= 1)

            btn = page.locator('[data-f="open-critique"]')
            check("写作讨论页有“批评记录”入口", btn.count() == 1, btn.count())
            shot(page, "after_discuss")

            btn.first.click()
            dialog = page.locator('[data-f="critique-dialog"]')
            dialog.wait_for(timeout=15000)
            dialog.get_by_text("结尾该怎么收", exact=False).first.wait_for(timeout=15000)
            check("弹层打开并读到账本（已有问题显示出来）", True)
            check("弹层标题/说明不含黑话、说清会进提示词",
                  "写作前" in dialog.inner_text() and "已否的不要再提" in dialog.inner_text())
            shot(page, "after_dialog")

            print("\n=== B0. 原句复验 + 换原句（真实 GUI） ===")
            dialog.locator('[data-f="critique-anchor-missing"]').wait_for(timeout=15000)
            drift_pos = dialog.locator(".cq-pos", has_text="旧稿里的原句会漂").first
            drift_pos.locator('[data-f="critique-anchor-missing-row"]').wait_for(timeout=15000)
            check("正文里找不到原句时标出来",
                  drift_pos.locator('[data-f="critique-anchor-missing-row"]').count() == 1)
            shot(page, "after_anchor_missing")
            drift_pos.locator('input[placeholder^="贴一句改稿后"]').fill(
                "改稿后还留在正文里的一句话。")
            drift_pos.get_by_role("button", name="换原句").click()
            drift_pos.locator('[data-f="critique-anchor-missing-row"]').wait_for(
                state="detached", timeout=15000)
            m_anchor = wait_map(api, lambda m: any(
                p.get("text") == "旧稿里的原句会漂"
                and p.get("quote") == "改稿后还留在正文里的一句话。"
                for i in (m.get("issues") or []) for p in (i.get("positions") or [])))
            check("换原句后账本换成新原句、标记消失",
                  drift_pos.locator('[data-f="critique-anchor-missing-row"]').count() == 0
                  and any(p.get("quote") == "改稿后还留在正文里的一句话。"
                          for i in (m_anchor.get("issues") or [])
                          for p in (i.get("positions") or [])
                          if p.get("text") == "旧稿里的原句会漂"))
            shot(page, "after_anchor_requoted")

            print("\n=== A0. 默认一句话 → 展开三层（真实 GUI） ===")
            dialog.get_by_role("button", name="展开三层（可选）").click()
            dialog.locator('[data-f="critique-expand"]').wait_for(timeout=5000)
            check("展开三层后出现候选写法与理由输入",
                  dialog.locator('input[placeholder^="候选写法"]').count() == 1
                  and dialog.locator('[data-f="critique-expand"] select').count() == 1)
            shot(page, "after_expand")
            dialog.locator("textarea").fill("结尾要不要把主题说透")
            dialog.locator('input[placeholder^="候选写法"]').fill("结尾不解释主题，只留一个动作")
            dialog.locator('[data-f="critique-expand"] select').select_option("pro")
            dialog.locator('input[placeholder="理由（可选）"]').fill("解释会把余味说没")
            dialog.get_by_role("button", name="记下这个问题").click()
            m0 = wait_map(api, lambda m: any(
                i.get("text") == "结尾要不要把主题说透"
                and any(p.get("text") == "结尾不解释主题，只留一个动作"
                        and any(a.get("stance") == "pro" and "余味" in a.get("text", "")
                                for a in (p.get("args") or []))
                        for p in (i.get("positions") or []))
                for i in (m.get("issues") or [])))
            issue0 = next((i for i in (m0.get("issues") or [])
                           if i.get("text") == "结尾要不要把主题说透"), {})
            pos0 = next((p for p in (issue0.get("positions") or [])
                         if p.get("text") == "结尾不解释主题，只留一个动作"), {})
            check("展开三层一次落下 issue/position/argument",
                  issue0.get("by") == "author" and pos0.get("status") == "open"
                  and any(a.get("stance") == "pro" and "余味" in a.get("text", "")
                          for a in (pos0.get("args") or [])),
                  (issue0.get("by"), pos0.get("status"), pos0.get("args")))
            dialog.locator('[data-f="critique-expand"]').wait_for(
                state="detached", timeout=5000)
            check("展开三层后表单收起，默认仍是一句话",
                  dialog.locator('[data-f="critique-expand"]').count() == 0)
            new_issue = dialog.locator(".cq-issue", has_text="结尾要不要把主题说透").first
            new_pos = new_issue.locator(".cq-pos", has_text="结尾不解释主题，只留一个动作").first
            new_pos.locator(".cq-addarg select").select_option("con")
            new_pos.locator(".cq-addarg input").fill("动作太少读者可能看不懂")
            new_pos.get_by_role("button", name="记理由").click()
            m0b = wait_map(api, lambda m: any(
                p.get("text") == "结尾不解释主题，只留一个动作"
                and len(p.get("args") or []) >= 2
                and any(a.get("stance") == "con" and "看不懂" in a.get("text", "")
                        for a in (p.get("args") or []))
                for i in (m.get("issues") or []) for p in (i.get("positions") or [])))
            check("给已有写法补一条反对理由",
                  any(len(p.get("args") or []) >= 2
                      for i in (m0b.get("issues") or []) for p in (i.get("positions") or [])
                      if p.get("text") == "结尾不解释主题，只留一个动作"))
            shot(page, "after_three_layers")

            print("\n=== A. 记录问题 → 提写法 → 否掉（真实 GUI） ===")
            dialog.locator("textarea").fill("主角每次选择都要有代价")
            dialog.locator("select").nth(0).select_option("structure")
            dialog.locator("select").nth(1).select_option("chapter")
            dialog.get_by_placeholder("章号").fill("2")
            dialog.get_by_placeholder("原句（可选，用来钉住位置）").fill(
                "他把选择说成了结局")
            dialog.get_by_role("button", name="记下这个问题").click()
            dialog.locator(".cq-issue", has_text="主角每次选择都要有代价").first.wait_for(
                timeout=15000)
            m1 = wait_map(api, lambda m: any(
                i.get("text") == "主角每次选择都要有代价" for i in (m.get("issues") or [])))
            issue_row = next((i for i in (m1.get("issues") or [])
                              if i.get("text") == "主角每次选择都要有代价"), {})
            check("新问题写进账本且是作者签", m1.get("health", {}).get("ok") is True
                  and issue_row.get("by") == "author", issue_row.get("by"))
            check("新问题锚定当前章/当前书",
                  issue_row.get("scope") == "chapter" and issue_row.get("chapter") == 2
                  and issue_row.get("book") == BOOK,
                  (issue_row.get("scope"), issue_row.get("chapter"), issue_row.get("book")))
            shot(page, "after_record")

            issue = dialog.locator(".cq-issue", has_text="主角每次选择都要有代价").first
            issue.locator('input[placeholder^="给这个问题提一种具体写法"]').fill(
                "让代价落在下一章的行动上")
            issue.get_by_role("button", name="提一个写法").click()
            issue.locator(".cq-pos", has_text="让代价落在下一章的行动上").first.wait_for(
                timeout=15000)
            m2 = wait_map(api, lambda m: any(
                p.get("text") == "让代价落在下一章的行动上"
                for i in (m.get("issues") or []) for p in (i.get("positions") or [])))
            pos_row = next((p for i in (m2.get("issues") or [])
                            for p in (i.get("positions") or [])
                            if p.get("text") == "让代价落在下一章的行动上"), {})
            check("提写法成功且为待定", pos_row.get("status") == "open", pos_row.get("status"))

            pos = issue.locator(".cq-pos", has_text="让代价落在下一章的行动上").first
            pos.locator('input[placeholder^="否掉时写一句理由"]').fill("空喊代价太像说教")
            pos.get_by_role("button", name="否掉").click()
            m3 = wait_map(api, lambda m: any(
                p.get("text") == "让代价落在下一章的行动上"
                and p.get("status") == "rejected"
                for i in (m.get("issues") or []) for p in (i.get("positions") or [])))
            rej = next((p for i in (m3.get("issues") or [])
                        for p in (i.get("positions") or [])
                        if p.get("text") == "让代价落在下一章的行动上"), {})
            check("否掉成功且带上了理由",
                  rej.get("status") == "rejected"
                  and any("空喊代价太像说教" in a.get("text", "")
                          for a in (rej.get("args") or [])),
                  rej.get("args"))
            check("否掉后 doctor 仍 ok", (m3.get("health") or {}).get("ok") is True,
                  (m3.get("health") or {}).get("problems"))

            print("\n=== B. 定为现行 → 取代现行（真实 GUI） ===")
            issue2 = dialog.locator(".cq-issue", has_text="结尾该怎么收").first
            issue2.locator(".cq-pos", has_text="结尾只留一个具体物象").first \
                .get_by_role("button", name="定为现行").click()
            m4 = wait_map(api, lambda m: any(
                p.get("text") == "结尾只留一个具体物象" and p.get("status") == "accepted"
                for i in (m.get("issues") or []) for p in (i.get("positions") or [])))
            check("定为现行成功", (m4.get("health") or {}).get("ok") is True,
                  (m4.get("health") or {}).get("problems"))

            issue2 = dialog.locator(".cq-issue", has_text="结尾该怎么收").first
            issue2.locator('input[placeholder^="给这个问题提一种具体写法"]').fill(
                "结尾用一句未完成的对白收尾")
            issue2.get_by_role("button", name="提一个写法").click()
            issue2.locator(".cq-pos", has_text="结尾用一句未完成的对白收尾").first.wait_for(
                timeout=15000)
            issue2.locator(".cq-pos", has_text="结尾用一句未完成的对白收尾").first \
                .get_by_role("button", name="取代现行").click()
            m5 = wait_map(api, lambda m: any(
                p.get("text") == "结尾用一句未完成的对白收尾"
                and p.get("status") == "accepted"
                for i in (m.get("issues") or []) for p in (i.get("positions") or [])))
            old = next((p for i in (m5.get("issues") or [])
                        for p in (i.get("positions") or [])
                        if p.get("text") == "结尾只留一个具体物象"), {})
            new = next((p for i in (m5.get("issues") or [])
                        for p in (i.get("positions") or [])
                        if p.get("text") == "结尾用一句未完成的对白收尾"), {})
            check("取代现行：旧=已被取代、新=已定", old.get("status") == "superseded"
                  and new.get("status") == "accepted",
                  (old.get("status"), new.get("status")))
            check("取代现行后 doctor 仍 ok（双向）",
                  (m5.get("health") or {}).get("ok") is True,
                  (m5.get("health") or {}).get("problems"))
            shot(page, "after_actions")

            print("\n=== B2. 批评地图只读快照 ===")
            dialog.locator('[data-f="critique-map-btn"]').click()
            dialog.locator('[data-f="critique-map-frame"]').wait_for(timeout=15000)
            map_frame = page.frame_locator('[data-f="critique-map-frame"]')
            map_text = map_frame.locator("body").inner_text()
            check("批评地图打开并含账本内容",
                  "批评地图" in map_text and "结尾该怎么收" in map_text)
            check("地图默认是节点连线视图（列表隐藏）",
                  map_frame.locator('[data-f="critique-map-view"]').is_visible()
                  and map_frame.locator("#view-list").is_hidden())
            node_count = map_frame.locator(".gnode").count()
            edge_count = map_frame.locator("#edges path").count()
            check("地图画出问题/写法/理由节点与连线",
                  node_count >= 4 and edge_count >= 3, (node_count, edge_count))
            map_frame.locator(".gnode.issue").filter(has_text="结尾该怎么收").first.click()
            insp_text = map_frame.locator("#insp").inner_text()
            check("点节点在右侧显示详情与相邻节点",
                  "问题" in insp_text and "结尾该怎么收" in insp_text
                  and "连到" in insp_text, insp_text[:120])
            before_style = map_frame.locator("#world").get_attribute("style") or ""
            map_frame.locator("#map-zoom-in").click()
            after_style = map_frame.locator("#world").get_attribute("style") or ""
            check("缩放按钮改变画布视图", before_style != after_style,
                  (before_style, after_style))
            map_frame.locator("#tab-list").click()
            check("地图顶部可切回列表视图",
                  map_frame.locator("#view-list").is_visible()
                  and map_frame.locator("details.issue").count() >= 1)
            map_frame.locator("#tab-map").click()
            check("列表可再切回地图视图",
                  map_frame.locator('[data-f="critique-map-view"]').is_visible())
            shot(page, "after_map")
            dialog.get_by_role("button", name="返回列表").click()
            dialog.locator(".cq-issue").first.wait_for(timeout=10000)
            check("地图可返回列表",
                  dialog.locator('[data-f="critique-map-frame"]').count() == 0)

            print("\n=== C. 守卫：无来自 /critique 的失败请求 / console 错误 ===")
            check("没有来自 /critique 的失败请求",
                  not [b for b in bad if "/critique" in b], bad[:10])
            check("没有未捕获的 console/page 错误",
                  not [e for e in errs if "Failed to load resource" not in e
                       and "favicon" not in e], errs[:6])

            print("\n=== D. 暗色主题目检（同数据） ===")
            page.evaluate("() => localStorage.setItem('mofang_theme', 'dark')")
            page.reload(wait_until="domcontentloaded")
            page.wait_for_timeout(2500)
            open_discuss(page)
            page.locator('[data-f="open-critique"]').first.click()
            dialog = page.locator('[data-f="critique-dialog"]')
            dialog.wait_for(timeout=15000)
            dialog.get_by_text("主角每次选择都要有代价", exact=False).first.wait_for(
                timeout=15000)
            shot(page, "after_dark")
            check("暗色主题下弹层仍渲染、按钮可点",
                  "记下这个问题" in dialog.inner_text()
                  and dialog.get_by_role("button", name="记下这个问题").count() == 1)
            dialog.locator('[data-f="critique-map-btn"]').click()
            dialog.locator('[data-f="critique-map-frame"]').wait_for(timeout=15000)
            dark_map_text = page.frame_locator(
                '[data-f="critique-map-frame"]').locator("body").inner_text()
            check("暗色主题下批评地图可打开并含账本内容",
                  "批评地图" in dark_map_text and "结尾该怎么收" in dark_map_text)
            dark_canvas_bg = page.frame_locator(
                '[data-f="critique-map-frame"]').locator("#viewport").evaluate(
                    "el => getComputedStyle(el).backgroundColor")
            check("暗色主题下地图画布不再白底",
                  dark_canvas_bg == "rgb(27, 27, 30)", dark_canvas_bg)
            shot(page, "after_dark_map")
            dialog.get_by_role("button", name="返回列表").click()
            browser.close()

            print("\n== 通过 %d / 失败 %d ==" % (len(PASS), len(FAIL)))
            for x in FAIL:
                print("   x " + x)
            return 0 if not FAIL else 1
    finally:
        try:
            if api_proc:
                api_proc.terminate()
                api_proc.wait(timeout=10)
        except Exception:                                      # noqa: BLE001
            try:
                if api_proc:
                    api_proc.kill()
            except Exception:                                  # noqa: BLE001
                pass
        try:
            if httpd:
                httpd.shutdown()
                httpd.server_close()
        except Exception:                                      # noqa: BLE001
            pass
        shutil.rmtree(ws, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
