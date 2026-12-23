# -*- coding: utf-8 -*-
"""一致性检查面板（2026-12-22）真机验收：API + 真浏览器截图。

跑法：
  .venv\\Scripts\\python.exe tests\\e2e\\e2e_consistency_lint.py
  .venv\\Scripts\\python.exe tests\\e2e\\e2e_consistency_lint.py --before-only   # 改前截图

自己起：临时工作区（21 章、6 个角色、别名、重复句、名字变体、断线、伏笔）+
真实 nf_api（空闲端口）+ 静态服务器（console/renderer/dist）+ Playwright。
不碰真实 data/。

覆盖：
  A  API `/consistency/report` 规则命中与统计（重复句 / 名字变体 / 断线 / 从未同章 / 伏笔回验）
  B  章节页签里渲染“一致性检查”卡：摘要、发现列表、出场分布、从未同章、说明
  C  点“存为对比起点”→ POST 落盘 → 页面显示新增 0 / 未变 N
  D  改前 / 改后同视口截图（before_chapters / after_chapters / after_findings / after_heatmap）
  E  没有来自 /consistency 的失败请求 / 4xx/5xx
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
SHOT_DIR = ROOT / "docs" / "screens" / "consistency-lint-20261222"
SHOT_DIR.mkdir(parents=True, exist_ok=True)

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
os.environ["NF_E2E_NO_FIRST_RUN"] = "1"

from playwright.sync_api import sync_playwright                         # noqa: E402
import e2e_ux_verify as UX                                              # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                          ("  → " + str(detail)[:240]) if detail else ""))


# ---------------------------------------------------------------- fixture
SETTING = {
    "characters": [
        {"id": "c1", "name": "顾北", "role": "剑客", "traits": ["寡言"]},
        {"id": "c2", "name": "沈砚", "role": "主角", "traits": ["克制"]},
        {"id": "c3", "name": "程砧", "role": "同门", "traits": ["认真"]},
        {"id": "c4", "name": "许眠", "role": "茶肆老板", "traits": ["温和"]},
        {"id": "c5", "name": "宋迟", "role": "过客", "traits": ["匆忙"]},
        {"id": "c6", "name": "周决", "role": "未登场", "traits": []},
    ],
    "world": {"locations": [], "factions": [], "items": [], "magic_system": []},
    "plot_fragments": [],
    "timeline": [],
}
ALIAS = {"小顾": "顾北"}

GLOBAL_OUTLINE = """# 一致性检查验收书

## 伏笔清单
- f001 | 起 | 埋：船头的灯五年只灭过两次 | 收：第 12 章 | 状态：未回收
- f002 | 起 | 埋：门后那盏灯 | 收：第 12 章 | 状态：未回收
- f003 | 起 | 埋：抽屉里的旧钥匙 | 收：第 12 章 | 状态：未回收
"""

OUTLINE_01 = """## 第1章 灯

- 核心事件：顾北在灯下擦剑
- 涉及角色：顾北
- 小目标：等到天亮
- 悬念钩子：谁把灯留在了门外
- 功能：铺垫
- 衔接：开篇
"""

STATUS = {
    "f001": {"status": "open", "reason": "", "at": "2026-12-22 10:00",
             "plantedChapter": 1, "evidence": "船头的灯五年只灭过两次"},
    "f002": {"status": "open", "reason": "", "at": "2026-12-22 10:00",
             "plantedChapter": 1, "evidence": "门后那盏灯从来没有亮过"},
    "f003": {"status": "open", "reason": "", "at": "2026-12-22 10:00",
             "plantedChapter": 1},
}

REPEAT_SENTENCE = "窗外的雨落了一夜，院墙上的青苔全被打湿了。"


def chapter_text(n):
    lines = ["## 第%d章 %s" % (n, ["灯", "雨", "门", "剑", "茶", "信"][(n - 1) % 6]), ""]
    if n == 1:
        lines.append("船头的灯五年只灭过两次。")
        lines.append("")
        lines.append("小顾把伞递了过去。")
        lines.append("")
    if n == 2:
        lines.append(REPEAT_SENTENCE)
        lines.append("")
        lines.append("程砧把册子翻到最后一页。")
        lines.append("")
        lines.append(REPEAT_SENTENCE)
        lines.append("")
    if n == 3:
        lines.append("顾白说：“我不去。”")
        lines.append("")
        lines.append("顾白在门口站了很久。")
        lines.append("")
    if n == 5:
        lines.append("顾白说：“等等。”")
        lines.append("")
    if n % 2 == 1 and n <= 19:
        lines.append("沈砚推门进来，把伞靠在门边。")
        lines.append("")
        lines.append("沈砚说：“今天到这里。”")
        lines.append("")
    if n % 2 == 0 and n <= 20:
        lines.append("程砧在灯下翻着册子。")
        lines.append("")
        lines.append("程砧说：“还差一页。”")
        lines.append("")
    if n <= 10:
        lines.append("顾北把剑横在膝上。")
        lines.append("")
        lines.append("顾北说：“再等一等。”")
        lines.append("")
    if 5 <= n <= 21:
        lines.append("许眠替众人把茶斟满。")
        lines.append("")
    if n in (2, 3):
        lines.append("宋迟只露了一面。")
        lines.append("")
    lines.append("风从巷口吹进来，灯影晃了晃。")
    lines.append("")
    lines.append("这一夜没有人再开口。")
    return "\n".join(lines) + "\n"


def write(ws, rel, text):
    p = ws / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def build_workspace():
    ws = pathlib.Path(tempfile.mkdtemp(prefix="nf_consistency_ui_"))
    (ws / "config").mkdir()
    for n in ("system.yaml", "project.yaml"):
        src = ROOT / "config" / n
        if not src.exists():
            src = ROOT / "config" / (n + ".example")
        shutil.copy2(src, ws / "config" / n)
    proj = (ws / "config" / "project.yaml").read_text(encoding="utf-8")
    proj = re.sub(r'name:\s*"[^"]*"', 'name: "一致性检查验收书"', proj, count=1)
    proj = re.sub(r"(?m)^(\s*chapters:\s*)\d+", r"\g<1>21", proj, count=1)
    (ws / "config" / "project.yaml").write_text(proj, encoding="utf-8")
    write(ws, "data/setting/setting.json", json.dumps(SETTING, ensure_ascii=False, indent=2))
    write(ws, "data/setting/alias.json", json.dumps(ALIAS, ensure_ascii=False, indent=2))
    for n in range(1, 22):
        write(ws, "data/chapters/raw/%02d.md" % n, chapter_text(n))
    write(ws, "data/outline/global.md", GLOBAL_OUTLINE)
    write(ws, "data/outline/chapters/01.md", OUTLINE_01)
    # f001 带锚定原句（12-23 起面板以 evidence_anchor 判定“已记原句”；纯 evidence 字符串
    # 是旧夹具残留，曾让「有原句的条目显示已记原句」变红）。
    status = json.loads(json.dumps(STATUS, ensure_ascii=False))
    try:
        from utils import evidence_anchor as EA
        status["f001"]["evidence_anchor"] = EA.make_anchor(ws, 1, "船头的灯五年只灭过两次")
    except Exception:                                          # noqa: BLE001
        pass
    write(ws, "data/state/foreshadow_status.json", json.dumps(status, ensure_ascii=False, indent=2))
    write(ws, "data/state/consistency/latest.json", json.dumps({
        "version": 1, "saved_at": "2026-12-23T10:00:00", "trigger": "stage4",
        "chapter": 21, "chapter_count": 21,
        "summary": {"total": 4, "error": 1, "warn": 1, "info": 2},
        "findings": [], "notes": [],
    }, ensure_ascii=False, indent=2))
    # prompts 供 UI 读取（如首页步骤）：符号链接或拷贝
    try:
        (ws / "prompts").symlink_to(ROOT / "prompts", target_is_directory=True)
    except OSError:
        shutil.copytree(ROOT / "prompts", ws / "prompts", dirs_exist_ok=True)
    (ws / "materials" / "raw").mkdir(parents=True, exist_ok=True)
    return ws


# ---------------------------------------------------------------- servers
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


def api_get(api, path):
    with urllib.request.urlopen(api + path, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def start_api(ws):
    port = free_port()
    log = pathlib.Path(tempfile.mkstemp(prefix="nf_consistency_api_", suffix=".log")[1])
    env = dict(os.environ)
    env["NF_LICENSE_ACK"] = "1"
    env["NF_GUI_TOKEN"] = "e2e-consistency-token"
    p = subprocess.Popen(
        [sys.executable, str(ROOT / "scripts" / "nf_api.py"),
         "--port", str(port), "--root", str(ws)],
        cwd=str(ROOT), env=env, stdout=open(log, "w", encoding="utf-8"),
        stderr=subprocess.STDOUT)
    ok = wait_port(port)
    if not ok:
        try:
            print("---- nf_api log ----")
            print(log.read_text(encoding="utf-8", errors="replace")[-2000:])
        finally:
            pass
    return p, "http://127.0.0.1:%d" % port, log


def shot(page, name, scroll_to=None):
    if scroll_to is not None:
        page.evaluate(scroll_to)
        page.wait_for_timeout(450)
    p = SHOT_DIR / ("%s.png" % name)
    page.screenshot(path=str(p), full_page=False)
    print("      shot → %s" % p)
    return p


SCROLL_TO_LEDGER = """
() => {
  const h = [...document.querySelectorAll('div.card h3')]
    .find(x => x.textContent.trim() === '一致性账本');
  if (h) { h.scrollIntoView({block: 'start'}); window.scrollBy(0, -96); }
}
"""

SCROLL_TO_FORESHADOW = """
() => {
  const h = [...document.querySelectorAll('b')]
    .find(x => x.textContent.trim() === '伏笔清单');
  if (h) { h.scrollIntoView({block: 'start'}); window.scrollBy(0, -96); }
}
"""


def open_chapters(page):
    if hasattr(UX, "goto_chapter_list"):
        UX.goto_chapter_list(page)
    else:
        page.locator("nav.tabs button", has_text="章节").first.click()
        page.wait_for_timeout(900)
        back = page.locator("button:has-text('回到列表')")
        if back.count():
            back.first.click()
            page.wait_for_timeout(700)


def main(argv=None):
    before_only = "--before-only" in (argv if argv is not None else sys.argv[1:])
    before_foreshadow = "--before-foreshadow-only" in (argv if argv is not None else sys.argv[1:])
    ws = build_workspace()
    print("工作区：%s" % ws)
    api_proc = None
    httpd = None
    try:
        httpd, site = start_static()
        api_proc, api, api_log = start_api(ws)
        if not wait_port(int(api.rsplit(":", 1)[1])):
            print("[FAIL] nf_api 起不来")
            return 1
        UX.SITE = site
        UX.GUI_TOKEN = "e2e-consistency-token"
        with sync_playwright() as p:
            browser = p.chromium.launch()
            ctx, page, errs, bad = UX.new_page(browser, api, "consistency")
            open_chapters(page)
            page.wait_for_timeout(1200)

            if before_only:
                shot(page, "before_chapters", SCROLL_TO_LEDGER)
                check("改前截图已生成（章节页 · 一致性账本附近）",
                      (SHOT_DIR / "before_chapters.png").is_file())
                print("\n== 改前截图模式：%d 通过 / %d 失败 ==" % (len(PASS), len(FAIL)))
                return 0 if not FAIL else 1
            if before_foreshadow:
                page.wait_for_function(
                    "() => [...document.querySelectorAll('b')].some(x => x.textContent.trim() === '伏笔清单')",
                    timeout=20000)
                page.evaluate("""() => {
                  const h = [...document.querySelectorAll('b')]
                    .find(x => x.textContent.trim() === '伏笔清单');
                  if (h) { h.scrollIntoView({block: 'start'}); window.scrollBy(0, -96); }
                }""")
                page.wait_for_timeout(500)
                shot(page, "before_foreshadow")
                check("改前截图已生成（伏笔清单）",
                      (SHOT_DIR / "before_foreshadow.png").is_file())
                print("\n== 改前伏笔截图模式：%d 通过 / %d 失败 ==" % (len(PASS), len(FAIL)))
                return 0 if not FAIL else 1

            print("\n=== A. API /consistency/report（真实 nf_api，不靠 mock） ===")
            rep = api_get(api, "/consistency/report")
            check("报告 200 + ok", rep.get("ok") is True)
            check("21 章 / 6 个设定角色", rep.get("chapter_count") == 21
                  and (rep.get("lore") or {}).get("character_count") == 6,
                  (rep.get("chapter_count"), rep.get("lore")))
            rules = {}
            for f in rep.get("findings") or []:
                rules[f.get("rule")] = rules.get(f.get("rule"), 0) + 1
            check("同章重复句命中（第 2 章）", rules.get("repeated-sentence") == 1, rules)
            check("名字变体命中（顾白 → 顾北）", rules.get("name-drift") == 1, rules)
            check("角色断线命中（顾北第 10 章后再未出现）", rules.get("character-dropout") == 1, rules)
            check("伏笔埋点原文回验命中（f002 原文找不到）",
                  rules.get("foreshadow-evidence") == 1, rules)
            check("没有把 planted=None 误报为章号不存在",
                  not rules.get("foreshadow-ledger"), rules)
            st = (rep.get("foreshadow") or {}).get("stats") or {}
            check("伏笔统计：2 条有原句 / 1 条对 / 1 条无原句",
                  st.get("evidence_checked") == 2 and st.get("evidence_ok") == 1
                  and st.get("evidence_missing") >= 1, st)
            matrix = rep.get("matrix") or {}
            rows = matrix.get("rows") or []
            byrow = {r["name"]: r for r in rows}
            check("出场矩阵 6 行 × 21 列", len(rows) == 6 and len(matrix.get("cols") or []) == 21,
                  (len(rows), len(matrix.get("cols") or [])))
            check("别名归并：顾北第 1 章含“小顾”共 3 次（顾北×2 + 小顾×1）",
                  (byrow.get("顾北") or {}).get("per_chapter", {}).get("1") == 3,
                  (byrow.get("顾北") or {}).get("per_chapter"))
            check("从未同章：沈砚与程砧一对",
                  {"沈砚", "程砧"} in [set(p) for p in (rep.get("never_met") or [])],
                  rep.get("never_met"))
            check("notes 如实说无原句的伏笔未回验",
                  any("埋点原句" in n for n in (rep.get("notes") or [])), rep.get("notes"))

            print("\n=== B. 章节页签面板 ===")
            page.evaluate("""() => {
              const h = [...document.querySelectorAll('div.card h3')]
                .find(x => x.textContent.trim() === '一致性检查');
              if (h) { h.scrollIntoView({block: 'start'}); window.scrollBy(0, -96); }
            }""")
            page.wait_for_timeout(3500)
            card = page.locator('[data-cl="card"]')
            check("一致性检查卡片渲染", card.count() == 1, card.count())
            if card.count() == 0:
                shot(page, "after_failed", SCROLL_TO_LEDGER)
                print(card.evaluate("el => el.outerHTML.slice(0, 500)") if card.count() else "")
                print("bad requests:", bad[:10])
                return 1
            text = card.inner_text()
            check("标题/摘要写清章节与角色数", "21" in text and "6" in text, text[:160])
            findings = card.locator('[data-cl="finding"]')
            check("发现列表 4 条（重复句 / 名字变体 / 断线 / 伏笔原文）",
                  findings.count() == 4, findings.count())
            check("标签：重复句 / 名字变体 / 角色断线 / 伏笔原文都在",
                  all(k in text for k in ("重复句", "名字变体", "角色断线", "伏笔原文")), text[:300])
            check("带原句/文件/行号",
                  "窗外的雨落了一夜" in text and "01.md" in text, text[:300])
            check("空态/说明：只做字面核对，不修改正文",
                  "不生成也不修改正文" in text or "不修改正文" in text, text[:200])
            heat = card.locator('[data-cl="heat-cell"]')
            heat_rows = card.locator('[data-cl="heat-row"]')
            check("出场热力图 6 行 × 21 格", heat_rows.count() == 6 and heat.count() == 126,
                  (heat_rows.count(), heat.count()))
            first_cell = heat.first
            check("热力图每格有可读说明（章号 + 次数）",
                  "第 1 章" in (first_cell.get_attribute("title") or ""),
                  first_cell.get_attribute("title") if heat.count() else "")
            check("从未同章展示沈砚/程砧",
                  card.locator('[data-cl="never-met-pair"]').count() >= 1
                  and "沈砚" in card.locator('[data-cl="never-met"]').inner_text()
                  and "程砧" in card.locator('[data-cl="never-met"]').inner_text(),
                  card.locator('[data-cl="never-met"]').inner_text()[:120] if card.locator('[data-cl="never-met"]').count() else "无")
            check("notes 展示无原句的那条说明",
                  "埋点原句" in text and "未做原文回验" in text, text[-300:])
            check("展示每章写完后自动复查的记录",
                  card.locator('[data-cl="auto-snapshot"]').count() == 1
                  and "第 21 章写完后" in text and "上次自动复查" in text,
                  text[:400])

            # 截图：同视口 scroll 到同一锚点（一致性账本）——与改前同图；另拍新面板
            shot(page, "after_chapters", SCROLL_TO_LEDGER)
            page.evaluate("""() => {
              const c = document.querySelector('[data-cl="card"]');
              if (c) { c.scrollIntoView({block: 'start'}); window.scrollBy(0, -96); }
            }""")
            page.wait_for_timeout(450)
            shot(page, "after_findings")
            page.evaluate("""() => {
              const c = document.querySelector('[data-cl="heat"]');
              if (c) { c.scrollIntoView({block: 'start'}); window.scrollBy(0, -96); }
            }""")
            page.wait_for_timeout(450)
            shot(page, "after_heatmap")

            print("\n=== C. 存对比起点（POST） ===")
            save_btn = card.locator('[data-cl="baseline-save"]')
            check("有“存为对比起点”按钮", save_btn.count() == 1, save_btn.count())
            if save_btn.count():
                with page.expect_response(
                        lambda r: "/consistency/baseline" in r.url and r.request.method == "POST",
                        timeout=30000) as resp_info:
                    save_btn.first.click()
                resp = resp_info.value
                check("POST /consistency/baseline → 200", resp.status == 200, resp.status)
                page.wait_for_timeout(900)
                check("对比起点文件落盘",
                      (ws / "data" / "state" / "consistency_baseline.json").is_file())
                rep2 = api_get(api, "/consistency/report")
                d = rep2.get("baseline_diff") or {}
                check("再取报告：新增 0 / 已解决 0 / 未变 = 全部",
                      d.get("added") == [] and d.get("fixed") == []
                      and d.get("unchanged") == len(rep2.get("findings") or []), d)
                t2 = card.inner_text()
                check("页面显示对比起点与新增 0",
                      "新增 0" in t2 and ("未变" in t2), t2[:300])
                shot(page, "after_saved_baseline")

            print("\n=== D. 伏笔面板：给没原句的条目记埋点原句 ===")
            shot(page, "after_foreshadow", SCROLL_TO_FORESHADOW)
            page.wait_for_timeout(400)
            fs = page.locator('[data-cl="foreshadow"]')
            fs_row = fs.locator('[data-cl="foreshadow-table"] tbody tr').filter(
                has_text="抽屉里的旧钥匙").first
            check("伏笔清单渲染（含 f003 一行）",
                  fs.count() >= 1 and fs_row.count() == 1,
                  (fs.count(), fs_row.count()))
            check("没原句的条目显示“未记原句”", "未记原句" in fs_row.inner_text(),
                  fs_row.inner_text()[:120])
            check("有原句的条目显示“已记原句”",
                  "已记原句" in fs.inner_text(), fs.inner_text()[:200])
            fs_row.get_by_role("button", name="记原句").click()
            editor = fs.locator('[data-cl="evidence-editor"]')
            check("点“记原句”出现原句编辑区（章号 + 原句 + 保存）",
                  editor.count() == 1
                  and editor.locator('[data-cl="evidence-chapter"]').count() == 1
                  and editor.locator('[data-cl="evidence-text"]').count() == 1
                  and editor.locator('[data-cl="evidence-save"]').count() == 1,
                  editor.count())
            editor.locator('[data-cl="evidence-chapter"]').fill("1")
            editor.locator('[data-cl="evidence-text"]').fill("船头的灯五年只灭过两次")
            shot(page, "after_foreshadow_editor", SCROLL_TO_FORESHADOW)
            with page.expect_response(
                    lambda r: "/foreshadow/evidence" in r.url and r.request.method == "POST",
                    timeout=30000) as ev_resp_info:
                editor.locator('[data-cl="evidence-save"]').click()
            ev_resp = ev_resp_info.value
            check("POST /foreshadow/evidence → 200", ev_resp.status == 200, ev_resp.status)
            page.wait_for_timeout(1200)
            rep3 = api_get(api, "/consistency/report")
            st3 = (rep3.get("foreshadow") or {}).get("stats") or {}
            check("记下原句后：有原句可核对的条目 +1，无原句的少 1",
                  st3.get("evidence_checked") == 3 and st3.get("evidence_ok") == 2
                  and st3.get("evidence_missing") == 1, st3)
            fs_row2 = fs.locator('[data-cl="foreshadow-table"] tbody tr').filter(
                has_text="抽屉里的旧钥匙").first
            check("保存后该行变为“已记原句”，编辑区关闭",
                  "已记原句" in fs_row2.inner_text()
                  and fs.locator('[data-cl="evidence-editor"]').count() == 0,
                  fs_row2.inner_text()[:120])
            shot(page, "after_foreshadow_saved", SCROLL_TO_FORESHADOW)

            check("没有来自 /consistency 的失败请求",
                  not [b for b in bad if "/consistency" in b], bad[:10])
            check("没有未捕获的 console/page 错误",
                  not [e for e in errs if "Failed to load resource" not in e and
                       "favicon" not in e], errs[:6])

            print("\n=== E. 暗色主题目检（同数据） ===")
            page.evaluate("() => localStorage.setItem('mofang_theme', 'dark')")
            page.reload(wait_until="domcontentloaded")
            page.wait_for_timeout(2500)
            open_chapters(page)
            page.wait_for_timeout(800)
            page.wait_for_selector('[data-cl="finding"]', timeout=20000)
            page.evaluate("""() => {
              const c = document.querySelector('[data-cl="card"]');
              if (c) { c.scrollIntoView({block: 'start'}); window.scrollBy(0, -96); }
            }""")
            page.wait_for_timeout(450)
            shot(page, "after_dark")
            check("暗色主题下卡片仍渲染（发现 + 出场分布都在）",
                  page.locator('[data-cl="card"]').count() == 1
                  and "出场分布" in page.locator('[data-cl="card"]').inner_text())
            browser.close()

            print("\n" + "=" * 70)
            print("结果：%d 通过 / %d 失败" % (len(PASS), len(FAIL)))
            if FAIL:
                for n in FAIL:
                    print("  - " + n)
            print("=" * 70)
            return 0 if not FAIL else 1
    finally:
        try:
            if api_proc is not None:
                api_proc.terminate()
                try:
                    api_proc.wait(timeout=5)
                except Exception:
                    api_proc.kill()
        except Exception:
            pass
        try:
            if httpd is not None:
                httpd.shutdown()
                httpd.server_close()
        except Exception:
            pass
        shutil.rmtree(ws, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
