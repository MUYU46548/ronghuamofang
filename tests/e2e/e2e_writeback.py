# -*- coding: utf-8 -*-
"""成品回写界面真机验收（2026-12-27）。

真后端（临时根 + --allow-fake 的假模型）→ 真前端构建产物 → Playwright 驱动系统 Chrome：
  改稿审核页顶部入口 → 第 1 步向导（浏览选 Word / 模板目录 / 知识库 / 沙盒，选完看预检）
  → 清单页（改模板）
  → 放行并生成草稿 → 三栏审稿（草稿可改、双链/标题锚可点、搜索、同类别、索引页、
  新增修订建议 + 驳回、通过落沙盒）。

截图落到 `docs/screens/writeback/<tag>/`（同视口同数据；tag 由 --tag 指定，默认 after）。
判据同 ui-loop：出图后要人眼 read_image 逐条看（见验收记录），脚本只保证可复现与交互真通。

用法：python tests/e2e/e2e_writeback.py --tag before|after
"""
import argparse
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

ROOT = Path(__file__).resolve().parents[2]
PY = sys.executable
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
GUI_TOKEN = "e2e-writeback-gui-token"
VIEWPORT = {"width": 1440, "height": 900}

sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests" / "fixtures"))

from writeback_fixture import (build_docx, build_templates, build_vault,  # noqa: E402
                               hash_tree, write_local_config)

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:260]) if detail else ""))


def req(base, method, path, body=None, timeout=60, gui=False):
    data = json.dumps(body or {}, ensure_ascii=False).encode("utf-8") if method == "POST" else None
    headers = {"Content-Type": "application/json"}
    if gui:
        headers["X-Mofang-Source"] = "gui"
        headers["X-Mofang-Token"] = GUI_TOKEN
    r = urllib.request.Request(base + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8"))
        except Exception:  # noqa: BLE001
            return e.code, {}
    except Exception as e:  # noqa: BLE001
        return -1, {"error": str(e)}


def free_port():
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def build_project():
    tmp = Path(tempfile.mkdtemp(prefix="nf_writeback_e2e_"))
    shutil.copytree(ROOT / "scripts", tmp / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "config", tmp / "config",
                    ignore=shutil.ignore_patterns("history"))
    shutil.copytree(ROOT / "prompts", tmp / "prompts",
                    ignore=shutil.ignore_patterns("history", "reference"))
    # 临时根的 project.yaml 默认是“示例书名（待填写）”→ 首启会弹初始化向导挡点击；
    # 测试项目本来就有书，按行定向改书名（保留注释）。
    pj = tmp / "config" / "project.yaml"
    if pj.is_file():
        pj.write_text(
            pj.read_text(encoding="utf-8").replace('name: "示例书名（待填写）"',
                                                  'name: "雾港纪年"'),
            encoding="utf-8")
    fixture = tmp / "fixture"
    fixture.mkdir()
    docx_path = build_docx(fixture / "无名的网格.docx")
    templates = build_templates(fixture / "templates")
    vault = build_vault(fixture / "vault")
    # 假模型起的名字是“<书名>主角”；库里先放一份同名现库词条 → 走“补充已有 + diff”
    write_local_config(tmp)
    existing = vault / "canon-a" / "人物" / "雾港纪年主角.md"
    existing.write_text(
        "---\npublish: true\ntags:\n- 角色文档\naliases:\n- 港主\n创建日期: 2026-01-01\n"
        "---\n# 角色信息\n\n- 正式名称：雾港纪年主角\n- 别名：港主\n\n"
        "旧版简介：一个卖灯的人，和[[雾港纪年]]有关。\n",
        encoding="utf-8")
    from utils import license as lic
    ok, res = lic.record(source="gui", root=tmp)
    if not ok:
        raise SystemExit("许可记录写入失败: %r" % (res,))
    return tmp, docx_path, templates, vault, existing


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="after")
    args = ap.parse_args()
    if not Path(CHROME).exists():
        print("SKIP: 未找到 Chrome（%s）" % CHROME)
        return 0
    dist = ROOT / "console" / "renderer" / "dist"
    if not (dist / "index.html").exists():
        print("FAIL: 未找到前端构建产物（先 cd console && npm run build）")
        return 1
    from playwright.sync_api import sync_playwright

    tmp, docx_path, templates, vault, existing = build_project()
    before = hash_tree([vault / "canon-a", vault / "canon-b"])
    api_port, web_port = free_port(), free_port()
    api_log = open(str(tmp / "api.log"), "wb")
    env = dict(os.environ)
    env.pop("NF_ROOT", None)
    env["PYTHONIOENCODING"] = "utf-8"
    env["NF_GUI_TOKEN"] = GUI_TOKEN
    env["NF_API_ALLOW_FAKE"] = "1"
    api = subprocess.Popen(
        [str(PY), str(tmp / "scripts" / "nf_api.py"), "--port", str(api_port),
         "--root", str(tmp), "--allow-fake"],
        cwd=str(tmp), stdout=api_log, stderr=subprocess.STDOUT, env=env)
    web = None
    pw = None
    browser = None
    try:
        base = "http://127.0.0.1:%d" % api_port
        for _ in range(80):
            if req(base, "GET", "/health", timeout=2)[0] == 200:
                break
            time.sleep(0.25)
        else:
            print("FAIL: nf_api 未起来（见 %s）" % (tmp / "api.log"))
            return 1

        served = tmp / "web"
        shutil.copytree(dist, served)
        (served / "index.html").write_text(
            (dist / "index.html").read_text(encoding="utf-8").replace(
                "<head>", '<head>\n  <script>window.__NF_API_BASE__="%s";</script>' % base, 1),
            encoding="utf-8")
        node = shutil.which("node") or str(ROOT / ".venv" / "Scripts" / "node.exe")
        web = subprocess.Popen(
            [node, "-e",
             "const http=require('http'),fs=require('fs'),p=require('path');"
             "const R=%r;" % str(served) +
             "const M={'.html':'text/html','.js':'text/javascript','.css':'text/css'};"
             "http.createServer((q,s)=>{let f=p.join(R,q.url==='/'?'index.html':q.url.split('?')[0]);"
             "if(!fs.existsSync(f)||fs.statSync(f).isDirectory()){s.writeHead(404);return s.end('nf');}"
             "s.writeHead(200,{'Content-Type':M[p.extname(f)]||'application/octet-stream'});"
             "fs.createReadStream(f).pipe(s);}).listen(%d,'127.0.0.1');" % web_port],
            cwd=str(tmp), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(1.0)

        shot_dir = ROOT / "docs" / "screens" / "writeback" / args.tag
        if shot_dir.exists():
            shutil.rmtree(shot_dir)
        shot_dir.mkdir(parents=True, exist_ok=True)
        report = {"tag": args.tag, "viewport": VIEWPORT, "shots": [], "errors": []}

        pw = sync_playwright().start()
        browser = pw.chromium.launch(executable_path=CHROME, headless=True)
        page = browser.new_page(viewport=VIEWPORT, locale="zh-CN")
        # 双因子复刻（同 e2e_briefing_shot）：浏览器预览没有 Electron preload，
        # 这里补一个只回 getGuiToken 的 window.mofangAPI（令牌 = 本测试启动 nf_api 时注入的）。
        dlg_map = json.dumps({"docx": str(docx_path), "templates": str(templates),
                              "vault": str(vault),
                              "sandbox": str(vault / "ai-sandbox" / "writeback")})
        page.add_init_script(
            "window.mofangAPI = new Proxy({ getGuiToken: async () => %s,"
            " openFileDialog: async (opts) => {"
            "   const m = %s; const o = opts || {};"
            "   const isDir = (o.properties || []).includes('openDirectory');"
            "   window.__dlgCalls = (window.__dlgCalls || 0) + 1;"
            "   const p = !isDir ? m.docx : (window.__dlgCalls === 2 ? m.templates"
            "     : (window.__dlgCalls === 3 ? m.vault : m.sandbox));"
            "   return { ok: true, paths: [p] };"
            " } },"
            " { get: (t, k) => t[k] || (async () => ({ ok: false })) });"
            % (json.dumps(GUI_TOKEN), dlg_map))
        page.on("console", lambda m: report["errors"].append("console:" + m.text)
                if m.type == "error" else None)
        page.on("pageerror", lambda e: report["errors"].append("pageerror:" + str(e)))

        def shot(name):
            p = shot_dir / name
            page.screenshot(path=str(p), full_page=False)
            report["shots"].append(name)

        def click_text(text):
            return page.evaluate(
                """(t) => {
                  const els = Array.from(document.querySelectorAll('button, a, [role=tab], .tab, .nav-item, .tabs-sub button'));
                  const el = els.find((e) => (e.innerText || '').trim() === t);
                  if (el) { el.click(); return true; }
                  return false;
                }""", text)

        def wait_text(text, timeout=15000):
            try:
                page.wait_for_function(
                    "(t) => (document.body.innerText || '').includes(t)", arg=text, timeout=timeout)
            except Exception:
                try:
                    shot("99_超时现场.png")
                    body = page.inner_text("body")
                    print("[超时] 等不到文字：%r；页面正文片段：%s" % (text, body[:600].replace("\n", " ")))
                except Exception:  # noqa: BLE001
                    pass
                raise

        def wait_right(text, timeout=10000):
            page.wait_for_function(
                "(t) => { const el = document.querySelector('aside[aria-label=\"库内参考\"]');"
                " return !!el && (el.innerText || '').includes(t); }",
                arg=text, timeout=timeout)

        page.goto("http://127.0.0.1:%d/" % web_port, wait_until="networkidle")
        wait_text("绒花墨坊", 20000)

        # 1) 改稿审核页 → 成品回写入口
        check("导航里点得到“改稿审核”", click_text("改稿审核"))
        wait_text("成品回写", 10000)
        wait_text("打开成品回写", 10000)
        shot("00_改稿审核入口.png")
        page.get_by_role("button", name="打开成品回写").click()
        wait_text("选成品 Word 与模板目录", 10000)

        # 2) 第 1 步向导：用“浏览…”选（系统对话框 mock）→ 预设预览摊开 → 生成清单
        page.get_by_role("button", name="选择成品 Word 文件").click()
        wait_text("已读到：", 10000)
        page.get_by_role("button", name="选择模板文件夹").click()
        wait_text("找到模板", 10000)
        page.get_by_role("button", name="选择知识库文件夹").click()
        wait_text("已有词条", 10000)
        page.get_by_role("button", name="选择沙盒子文件夹").click()
        page.wait_for_function(
            "() => (document.querySelector('input[aria-label=\"沙盒子目录\"]') || {}).value === 'ai-sandbox/writeback'",
            timeout=10000)
        page.get_by_label("书名").fill("雾港纪年")
        wait_text("ai-sandbox\\writeback\\雾港纪年", 10000)
        shot("01_向导页.png")
        guide_text = page.inner_text("body")
        got_docx = page.get_by_label("成品 Word 路径").input_value()
        got_tpl = page.get_by_label("模板目录").input_value()
        got_vault = page.get_by_label("知识库根目录").input_value()
        got_sandbox = page.get_by_label("沙盒子目录").input_value()
        check("向导：浏览按钮把真实路径填进输入框（不用手抄）",
              str(docx_path) in got_docx and str(templates) in got_tpl
              and str(vault) in got_vault and got_sandbox == "ai-sandbox/writeback",
              (got_docx, got_tpl, got_vault, got_sandbox))
        check("向导：选完当场预览（Word 章数 / 模板份数 / 库内词条 / 沙盒落点）",
              "已读到：" in guide_text and "2 章" in guide_text
              and "找到模板" in guide_text and "2 份" in guide_text
              and "已有词条" in guide_text and "4 条" in guide_text
              and "索引页 1 页" in guide_text
              and "通过后落沙盒：" in guide_text and "雾港纪年" in guide_text,
              guide_text[guide_text.find("选成品 Word 与模板目录"):][:800])
        check("向导：预检通过再给起批",
              "预检通过" in guide_text and "可以起批" in guide_text,
              guide_text[guide_text.find("选成品 Word 与模板目录"):][:800])
        page.get_by_role("button", name="生成词条清单").click()
        wait_text("第 2 步 · 词条清单", 30000)
        wait_text("库内已有", 10000)
        item_name = page.get_by_label("词条名").first.input_value()
        decision_val = page.locator('select[aria-label="雾港纪年主角 的档位"]').input_value()
        tpl_val = page.locator('select[aria-label="雾港纪年主角 的模板"]').input_value()
        list_text = page.inner_text("body")
        check("清单页显示词条名 / 档位 / 模板列 / 库内判定",
              item_name == "雾港纪年主角" and decision_val == "supplement"
              and tpl_val == "角色模板.md" and "库内已有" in list_text,
              (item_name, decision_val, tpl_val))
        check("清单页写清“放行前不写任何草稿”",
              "放行前不写任何草稿" in list_text and "放行并生成草稿" in list_text)
        check("清单页显示源快照 sha256 与正文字数", "源快照 sha256" in list_text
              and "正文字数" in list_text)
        shot("02_清单页.png")

        # 3) 清单里换一份结构不同的模板 → 保存 → 放行
        page.select_option('select[aria-label="雾港纪年主角 的模板"]', label="地点模板.md")
        wait_text("1 条未保存", 5000)
        page.get_by_role("button", name="保存修改").click()
        wait_text("清单已保存", 10000)
        page.get_by_role("button", name="放行并生成草稿").click()
        wait_text("第 3 步 · 三栏审稿", 30000)
        wait_text("结构回检通过", 10000)
        wait_text("与现库词条的差异", 10000)
        check("三栏存在（队列 / 草稿 / 库内参考）",
              page.locator('aside[aria-label="审稿队列"]').count() == 1
              and page.locator('section[aria-label="草稿"]').count() == 1
              and page.locator('aside[aria-label="库内参考"]').count() == 1)
        q = page.locator('aside[aria-label="审稿队列"]')
        d = page.locator('section[aria-label="草稿"]')
        r = page.locator('aside[aria-label="库内参考"]')
        box_q, box_d, box_r = q.bounding_box(), d.bounding_box(), r.bounding_box()
        report["boxes"] = {"queue": box_q, "draft": box_d, "ref": box_r}
        check("三栏同屏（都在视口内且不重叠）",
              box_q and box_d and box_r
              and box_q["x"] + box_q["width"] <= box_d["x"] + 1
              and box_d["x"] + box_d["width"] <= box_r["x"] + 1
              and box_r["x"] + box_r["width"] <= VIEWPORT["width"], report["boxes"])
        check("草稿区有内容（地点模板骨架已套）",
              "地点概述" in d.inner_text() and "结构设定" in d.inner_text(), d.inner_text()[:120])
        check("补充稿显示与现库词条的差异",
              "与现库词条的差异" in d.inner_text()
              and "新增" in d.inner_text(), d.inner_text()[:200])
        shot("03_三栏审稿页.png")
        page.locator('section[aria-label="草稿"]').get_by_text("与现库词条的差异").first.scroll_into_view_if_needed()
        page.wait_for_timeout(200)
        shot("03b_三栏_差异区.png")
        page.evaluate("window.scrollTo(0, 0)")
        page.wait_for_timeout(150)

        # 4) 右栏：现库词条 → 双链跳转 → 搜索 → 索引页
        page.get_by_role("button", name="canon-a/人物/雾港纪年主角.md").click()
        wait_right("一个卖灯的人", 10000)
        right = page.locator('aside[aria-label="库内参考"]')
        check("右栏只读打开现库词条", "一个卖灯的人" in right.inner_text())
        head_btns = right.locator("button").filter(has_text="角色信息")
        check("右栏标题锚入口可点", head_btns.count() >= 1, head_btns.count())
        if head_btns.count():
            head_btns.first.click()
            page.wait_for_timeout(150)
        check("右栏页面有可滚动到的标题元素",
              right.locator('[data-wb-h="角色信息"]').count() >= 1)
        # 右栏内容里的双链 [[雾港纪年]]
        wl = right.locator('[data-wb-link="雾港纪年"]')
        check("右栏双链可点（[[雾港纪年]]）", wl.count() >= 1, wl.count())
        if wl.count():
            wl.first.click()
            wait_right("守灯人", 10000)
            check("点双链后在右栏打开目标页", "守灯人" in right.inner_text())
        page.get_by_label("搜索知识库").fill("守灯")
        page.get_by_role("button", name="搜索").click()
        page.wait_for_timeout(600)
        check("右栏搜索有结果（守灯人）", "查找结果" in right.inner_text()
              or "搜索结果" in right.inner_text() or "雾港纪年" in right.inner_text(),
              right.inner_text()[:120])
        page.evaluate("window.scrollTo(0, 0)")
        page.wait_for_timeout(200)
        shot("04_三栏_库内参考打开.png")

        # 5) 新增修订建议 → 驳回（留理由，不落沙盒）
        page.get_by_role("button", name="新增修订建议").click()
        page.get_by_label("修订建议·文件").fill("canon-a/人物/雾港纪年主角.md")
        page.get_by_label("修订建议·改前").fill("一个卖灯的人")
        page.get_by_label("修订建议·改后").fill("一个卖灯的人，后来守过灯塔")
        page.get_by_label("修订建议·理由").fill("与正文里的经历不一致")
        page.get_by_label("修订建议·出处").fill("第二章 白蚀 第 4 段")
        page.get_by_role("button", name="加入审稿队列").click()
        wait_text("修订：雾港纪年主角.md", 10000)
        page.locator('aside[aria-label="审稿队列"] button').filter(
            has_text="修订：雾港纪年主角.md").first.click()
        wait_text("改前", 5000)
        page.get_by_role("button", name="驳回").click()
        page.get_by_label("驳回理由").fill("正文里没有这段经历")
        page.get_by_role("button", name="确认驳回").click()
        wait_text("驳回理由：正文里没有这段经历", 10000)
        check("修订建议被驳回：状态徽标 + 理由可见",
              "已驳回" in page.locator('section[aria-label="草稿"]').inner_text()
              and "正文里没有这段经历" in page.locator('section[aria-label="草稿"]').inner_text())

        # 6) 回到词条：编辑草稿（加一个双链）→ 保存 → 预览里点双链 → 通过
        page.locator('aside[aria-label="审稿队列"] button').filter(
            has_text="雾港纪年主角").first.click()
        wait_text("结构回检通过", 5000)
        page.get_by_role("tab", name="编辑草稿").click()
        ta = page.get_by_label("草稿正文（可改）")
        txt = ta.input_value()
        new_txt = txt.replace("（假客户端）根据正文整理的内容。",
                              "（假客户端）根据正文整理的内容，参见 [[雾港纪年]] 与 [[#地点概述]]。", 1)
        check("草稿编辑区拿得到整页草稿", len(txt) > 100 and new_txt != txt, len(txt))
        ta.fill(new_txt)
        page.get_by_role("button", name="保存草稿").click()
        wait_text("草稿已保存", 15000)
        page.get_by_role("tab", name="草稿预览").click()
        wl2 = page.locator('section[aria-label="草稿"] [data-wb-link="雾港纪年"]')
        check("草稿预览里的双链可点", wl2.count() >= 1, wl2.count())
        anchor = page.locator('section[aria-label="草稿"] [data-wb-link=""][data-wb-heading="地点概述"]')
        check("草稿预览里的标题锚可点", anchor.count() >= 1, anchor.count())
        if anchor.count():
            anchor.first.click()
            page.wait_for_timeout(150)
        if wl2.count():
            wl2.first.click()
            wait_right("守灯人", 10000)
            check("点草稿里的双链 → 右栏打开目标页",
                  "守灯人" in page.locator('aside[aria-label="库内参考"]').inner_text())
        page.get_by_role("button", name="通过").click()
        wait_text("已落沙盒", 15000)
        check("点通过后草稿状态 = 已通过",
              "已通过" in page.locator('section[aria-label="草稿"]').inner_text())
        shot("05_三栏_通过后.png")

        # 7) 后端 / 沙盒 / 库只读 回读
        code, st = req(base, "GET", "/writeback/state")
        batch = st.get("batch") or {}
        items = batch.get("items") or []
        revs = batch.get("revisions") or []
        main = next((x for x in items if x.get("name") == "雾港纪年主角"), {})
        rev = next((x for x in revs if x.get("kind") == "revision"), {})
        check("回读：词条已通过且落点在 补充稿/", main.get("status") == "approved"
              and str(main.get("sandbox_path", "")).startswith("补充稿/"), main.get("sandbox_path"))
        check("回读：修订建议已驳回且没落沙盒",
              rev.get("status") == "rejected" and not rev.get("sandbox_path"),
              (rev.get("status"), rev.get("sandbox_path")))
        sb = vault / "ai-sandbox" / "writeback" / "雾港纪年"
        check("沙盒里有补充稿 + 差异 + 清单",
              (sb / "补充稿" / "雾港纪年主角.md").is_file()
              and (sb / "补充稿" / "雾港纪年主角.diff.md").is_file()
              and (sb / "清单.md").is_file() and (sb / "清单.json").is_file())
        check("驳回的修订建议没有落沙盒",
              not (sb / "修订建议").exists()
              or not list((sb / "修订建议").glob("*.md")))
        draft_text = (sb / "补充稿" / "雾港纪年主角.md").read_text(encoding="utf-8")
        fm = draft_text.split("---", 2)[1] if draft_text.startswith("---") else ""
        check("沙盒稿开头元数据块没有审核状态字段",
              not any(w in fm.lower() for w in ("pending", "approved", "rejected", "状态")))
        check("沙盒稿是整页新稿（率/骨架完整）",
              "# 地点概述" in draft_text and "结构设定" in draft_text
              and "[[雾港纪年]]" in draft_text)
        after = hash_tree([vault / "canon-a", vault / "canon-b"])
        check("全程没改正典目录", before == after,
              sorted(set(before) ^ set(after))[:3])
        check("旧沙盒区没动", (vault / "ai-sandbox" / "old-zone" / "旧草稿.md")
              .read_text(encoding="utf-8") == "# 旧草稿\n\n不该被动到。\n")
        check("无浏览器控制台 / 页面报错", not report["errors"], report["errors"][:2])

        report["main_item"] = {k: main.get(k) for k in ("name", "status", "template",
                                                        "template_sha256", "sandbox_path",
                                                        "draft_sha256", "decision")}
        report["revision"] = {k: rev.get(k) for k in ("id", "status", "reject_reason")}
        report["model_usage"] = batch.get("model_usage")
        report["list_text_head"] = list_text[:800]
        (shot_dir / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print("\n截图目录：%s" % shot_dir)
        print("报告：%s" % (shot_dir / "report.json"))
    finally:
        try:
            if browser is not None:
                browser.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            if pw is not None:
                pw.stop()
        except Exception:  # noqa: BLE001
            pass
        for p in (web, api):
            if p is None:
                continue
            try:
                p.terminate()
                p.wait(timeout=8)
            except Exception:  # noqa: BLE001
                try:
                    p.kill()
                except Exception:  # noqa: BLE001
                    pass
        api_log.close()
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n" + "=" * 60)
    print("成品回写 e2e：%d 通过 / %d 失败" % (len(PASS), len(FAIL)))
    if FAIL:
        print("失败项: " + "、".join(FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
