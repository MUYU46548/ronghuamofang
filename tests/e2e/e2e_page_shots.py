# -*- coding: utf-8 -*-
"""页面级截图 + 几何量测（界面回路用：改前 / 改后同一视口、同一数据）。

它不替代 `e2e_ux_verify`（那套是全站功能断言），只负责一件事：
**把“看得见的问题”变成能对比的数字**，并留下真截图给 `read_image` 看。

量四类东西（都是渲染后 `getBoundingClientRect` / `innerText` 实测，不读源码）：

- 工具行折成几层（`rows`）与每行高度；
- 卡片之间的竖直间距（`gaps`，判“页高不匀”）与页面底部空白；
- 同一句话出现几次（例如“已选 N 道”）；
- 可点元素小于 28×28 的清单（触达基线）＋字号档位＋横向溢出。

用法：
    cd console && npm run build            # 先构建（脚本不替你构建，免得改了源码没进产物）
    python tests/e2e/e2e_page_shots.py --tag before
    python tests/e2e/e2e_page_shots.py --tag after

产物：`docs/screens/ui-round/<tag>/*.png` + `<tag>/measure.json`
（docs/ 在本机、不进 Git；截图也复制一份到 Temp/gui_verify/ui-round/ 方便按老路径找）
"""
import argparse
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
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
import urllib.request

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("[SKIP] 未安装 playwright")
    sys.exit(0)

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "console" / "renderer" / "dist"
FIXTURE = ROOT / "tests" / "e2e" / "fixture_project"
VIEWPORT = {"width": 1280, "height": 860}   # “1280 宽”是作者点名的现场尺寸


def free_port(start):
    for p in range(start, start + 60):
        with socket.socket() as s:
            s.settimeout(0.25)
            if s.connect_ex(("127.0.0.1", p)) != 0:
                return p
    raise RuntimeError("找不到空闲端口")


def port_busy(port):
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def build_root():
    """夹具工作区的副本 + 预算暂停态（好让预算弹窗能被真的打开来量）。

    再补一本书的最小正典（设定集 + 三章正文）：好让“设定查询”能真的查出
    “名字 / 首见章 / 交付日期” —— 截图里要有**真答案**，不是空态。
    """
    root = Path(tempfile.mkdtemp(prefix="nf_ui_round_"))
    shutil.copytree(FIXTURE, root, dirs_exist_ok=True)
    prog = root / "data" / "state" / "progress.json"
    try:
        data = json.loads(prog.read_text(encoding="utf-8"))
    except Exception:                                          # noqa: BLE001
        data = {}
    data.setdefault("budget", {})
    data["budget"]["paused"] = True
    data["budget"]["paused_message"] = "夹具：预算已到（量关闭钮用）"
    prog.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    setting = {
        "characters": [{"name": "岑渡", "role": "引航员", "traits": ["寡言"],
                        "snippet": "认得每一道暗礁"}],
        "world": {"locations": [{"name": "灰闸口", "description": "退潮才露出来的旧闸"}],
                  "factions": [{"name": "灯枢堂", "description": "以船运起家的旧商号"}],
                  "items": [], "magic_system": []},
        "plot_fragments": [], "timeline": [],
    }
    sp = root / "data" / "setting" / "setting.json"
    sp.parent.mkdir(parents=True, exist_ok=True)
    sp.write_text(json.dumps(setting, ensure_ascii=False, indent=2), encoding="utf-8")
    chapters = {
        "01": "第一章\n\n灯枢堂的船队靠上灰闸口，岑渡在船头记水位。\n",
        "02": "第二章\n\n灯枢堂那艘专属移动战舰泊在闸外，舰身漆成灰白。\n",
        "03": "第三章\n\n灯枢堂的“灰隼”号战舰首次下水，交付日期定在秋分。\n",
    }
    for stem, text in chapters.items():
        p = root / "data" / "chapters" / "refined" / ("%s.md" % stem)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    # 改稿前后对比的夹具（两稿都放工作区内，端点只读工作区）
    rw_before = (
        "她推开门，屋里似乎没有人，只有一盏灯在窗边亮着，她站了很久才走进去，心里想着昨天的雨。\n\n"
        "她知道，这里发生过什么。就这样，她坐了整整一夜。\n\n"
        "因为下过雨，所以台阶是湿的，于是她放慢了脚步。\n"
    )
    rw_after = (
        "她推开门。屋里没有人。灯在窗边亮着。\n\n"
        "她坐了一夜。\n\n"
        "“几点了？”她问。\n\n"
        "“……不知道。”屋里的人说。\n\n"
        "台阶是湿的。她踩上去，一步一步。\n"
    )
    (root / "sample-rewrite").mkdir(parents=True, exist_ok=True)
    (root / "sample-rewrite" / "before.md").write_text(rw_before, encoding="utf-8")
    (root / "sample-rewrite" / "after.md").write_text(rw_after, encoding="utf-8")
    return root


def serve_dist(port):
    dist_dir = DIST
    dres = dist_dir.resolve()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            u = urlparse(self.path)
            f = dist_dir / "index.html" if u.path == "/" else dist_dir / u.path.lstrip("/")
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

    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


# ---------------------------------------------------------------- 量测脚本

JS_TOOLBAR = r"""
() => {
  const btns = [...document.querySelectorAll('button')];
  const b = btns.find(x => (x.textContent || '').trim() === '盘点');
  if (!b) return null;
  let row = b.parentElement;
  while (row && !String(row.className || '').includes('flex-wrap')) row = row.parentElement;
  if (!row) return null;
  const kids = [...row.children].filter(k => k.getBoundingClientRect().height > 0);
  const tops = [...new Set(kids.map(k => Math.round(k.getBoundingClientRect().top)))];
  return {
    rows: tops.length,
    tops: tops,
    height: Math.round(row.getBoundingClientRect().height),
    width: Math.round(row.getBoundingClientRect().width),
    kids: kids.map(k => ({
      tag: k.tagName.toLowerCase(),
      text: (k.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 24),
      w: Math.round(k.getBoundingClientRect().width),
      h: Math.round(k.getBoundingClientRect().height),
      top: Math.round(k.getBoundingClientRect().top),
    })),
  };
}
"""

JS_CARDS = r"""
() => {
  const c = document.querySelector('.content');
  if (!c) return null;
  const kids = [...c.children].filter(e => e.getBoundingClientRect().height > 0);
  const rects = kids.map(e => e.getBoundingClientRect());
  const gaps = [];
  for (let i = 1; i < rects.length; i++) {
    gaps.push(Math.round(rects[i].top - rects[i - 1].bottom));
  }
  const last = rects[rects.length - 1];
  const contentBox = c.getBoundingClientRect();
  return {
    cards: kids.length,
    gaps: gaps,
    last_bottom: Math.round(last.bottom),
    content_bottom: Math.round(contentBox.bottom),
    viewport_h: window.innerHeight,
    page_h: document.documentElement.scrollHeight,
    empty_below_last_card: Math.max(0, Math.round(window.innerHeight - last.bottom)),
    content_padding: getComputedStyle(c).padding,
  };
}
"""

JS_TEXT_COUNT = r"""
(word) => {
  const t = document.body.innerText || '';
  const re = new RegExp(word, 'g');
  return (t.match(re) || []).length;
}
"""

JS_CARDS_ALL = r"""
() => {
  const c = document.querySelector('.content');
  if (!c) return null;
  return [...c.querySelectorAll('.card')].map(el => {
    const r = el.getBoundingClientRect();
    const t = (el.querySelector('h3') || {}).innerText || '';
    return {title: String(t).trim().slice(0, 20),
            top: Math.round(r.top), bottom: Math.round(r.bottom),
            left: Math.round(r.left), width: Math.round(r.width),
            h: Math.round(r.height)};
  }).filter(x => x.h > 0);
}
"""

JS_CLICKABLES = r"""
() => {
  const sel = 'button, a, [role="button"], summary, .tab-drawer-inner';
  const out = [];
  for (const el of document.querySelectorAll(sel)) {
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    if (r.width < 28 || r.height < 28) {
      out.push({
        tag: el.tagName.toLowerCase(),
        cls: String(el.className || '').slice(0, 60),
        text: (el.innerText || el.getAttribute('title') || '').replace(/\s+/g, ' ').trim().slice(0, 20),
        w: Math.round(r.width), h: Math.round(r.height),
      });
    }
  }
  return out;
}
"""

JS_TYPE_SCALE = r"""
() => {
  const c = document.querySelector('.content');
  const sizes = {};
  for (const el of c.querySelectorAll('*')) {
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    if (!(el.innerText || '').trim()) continue;
    const fs = Math.round(parseFloat(getComputedStyle(el).fontSize) * 10) / 10;
    sizes[fs] = (sizes[fs] || 0) + 1;
  }
  return sizes;
}
"""

JS_OVERFLOW = r"""
() => ({ scroll_w: document.documentElement.scrollWidth, inner_w: window.innerWidth })
"""


def shoot(page, out_dir, name, full=False):
    p = Path(out_dir) / (name + ".png")
    page.screenshot(path=str(p), full_page=full)
    return p


def api_post(api, path, body):
    """从截图脚本直接调本地 API（造“绑了库”的数据状态用，不经过界面）。"""
    data = json.dumps(body or {}, ensure_ascii=False).encode("utf-8")
    r = urllib.request.Request(api + path, data=data, method="POST",
                               headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8"))
        except Exception:                                    # noqa: BLE001
            return e.code, {}
    except Exception:                                        # noqa: BLE001
        return 0, {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="before")
    ap.add_argument("--out", default=str(ROOT / "docs" / "screens" / "ui-round"))
    args = ap.parse_args()

    if not (DIST / "index.html").is_file():
        print("[SKIP] 没有构建产物（先在 console 里 npm run build）")
        return 0

    out_dir = Path(args.out) / args.tag
    out_dir.mkdir(parents=True, exist_ok=True)
    mirror = ROOT / "Temp" / "gui_verify" / "ui-round" / args.tag
    mirror.mkdir(parents=True, exist_ok=True)

    site_port = free_port(8130)
    api_port = free_port(8840)
    site = "http://127.0.0.1:%d" % site_port
    api = "http://127.0.0.1:%d" % api_port

    tmp_root = build_root()
    httpd = serve_dist(site_port)

    log_fh = open(out_dir / "nf_api.log", "wb")
    env = {k: v for k, v in os.environ.items() if k != "NF_ROOT"}
    env["NF_LICENSE_ACK"] = "1"          # e2e 的许可旁路（不是改产品行为）
    api_proc = subprocess.Popen(
        [sys.executable, str(ROOT / "scripts" / "nf_api.py"),
         "--port", str(api_port), "--root", str(tmp_root)],
        stdout=log_fh, stderr=subprocess.STDOUT, cwd=str(ROOT), env=env)

    measure = {"viewport": VIEWPORT, "site": site, "api": api, "pages": {}}
    org_vault = None
    try:
        deadline = time.time() + 30
        while time.time() < deadline and not port_busy(api_port):
            if api_proc.poll() is not None:
                print("[FAIL] nf_api 起不来，日志：", out_dir / "nf_api.log")
                return 1
            time.sleep(0.4)
        if not port_busy(api_port):
            print("[FAIL] nf_api 30s 未就绪")
            return 1

        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, args=["--no-proxy-server"])
            ctx = browser.new_context(viewport=VIEWPORT, device_scale_factor=1)
            ctx.add_init_script(
                "window.__NF_API_BASE__ = %s;" % json.dumps(api))
            page = ctx.new_page()
            page.goto(site, wait_until="domcontentloaded")
            page.wait_for_timeout(1600)

            # 免责门：走真实放行（有才点，没有就跳过）
            if page.locator(".disclaimer-mask").count():
                page.locator(".disclaimer-body").evaluate(
                    "el => { el.scrollTop = el.scrollHeight; }")
                page.wait_for_timeout(300)
                cb = page.locator(".disclaimer-check input")
                if cb.count():
                    cb.first.check()
                    page.wait_for_timeout(150)
                page.locator("button:has-text('我已阅读并同意')").first.click()
                page.wait_for_timeout(600)

            # ---------- 流水线 ----------
            page.click("nav.tabs button:has-text('流水线')")
            page.wait_for_timeout(1500)
            measure["pages"]["pipeline"] = {
                "cards": page.evaluate(JS_CARDS),
                "cards_all": page.evaluate(JS_CARDS_ALL),
                "sel_count": page.evaluate(JS_TEXT_COUNT, "已选"),
                "clickables_small": page.evaluate(JS_CLICKABLES)[:20],
                "type_scale": page.evaluate(JS_TYPE_SCALE),
                "overflow": page.evaluate(JS_OVERFLOW),
            }
            shoot(page, out_dir, "pipeline_1280_top")
            shoot(page, out_dir, "pipeline_1280_full", full=True)

            # ---------- 提炼整理 ----------
            page.click("nav.tabs button:has-text('提炼整理')")
            page.wait_for_timeout(1200)
            measure["pages"]["refine_organize"] = {
                "toolbar": page.evaluate(JS_TOOLBAR),
                "cards": page.evaluate(JS_CARDS),
                "cards_all": page.evaluate(JS_CARDS_ALL),
                "clickables_small": page.evaluate(JS_CLICKABLES)[:20],
                "type_scale": page.evaluate(JS_TYPE_SCALE),
                "overflow": page.evaluate(JS_OVERFLOW),
            }
            shoot(page, out_dir, "refine_organize_1280_top")
            shoot(page, out_dir, "refine_organize_1280_full", full=True)

            # ---------- 提炼整理：候选分页（2026-12-06，60 份 → 两页） ----------
            oc = {"ran": False}
            org_vault = None
            try:
                org_vault = Path(tempfile.mkdtemp(prefix="nf_ui_org_"))
                for i in range(60):
                    d = org_vault / ("资料/组%02d" % (i % 6))
                    d.mkdir(parents=True, exist_ok=True)
                    (d / ("资料%04d.md" % i)).write_text(
                        "---\nname: 资料%04d\n---\n\n# 资料%04d\n\n%s\n"
                        % (i, i, "这是一份用来验证候选分页的资料，正文写足八十个字以上。"
                                 "内容不重要，数量与翻页才是要看的。" * 3), encoding="utf-8")
                inp = page.locator("input[placeholder^='例如：我的文档']")
                if inp.count():
                    inp.first.fill(str(org_vault))
                    page.click("button:has-text('预览候选')")
                    page.wait_for_timeout(1400)
                    body = page.inner_text("body")
                    oc["ran"] = True
                    oc["total_shown"] = "共 60" in body
                    oc["pager"] = "下一页" in body and "上一页" in body
                    oc["first_page"] = "第 1–40 条" in body
                    shoot(page, out_dir, "refine_organize_candidates")
                    nb = page.locator("button:has-text('下一页')")
                    if nb.count() and not nb.first.is_disabled():
                        nb.first.click()
                        page.wait_for_timeout(1200)
                        body2 = page.inner_text("body")
                        oc["page2"] = "第 41–60 条" in body2
                        shoot(page, out_dir, "refine_organize_candidates_page2")
            except Exception as exc:                       # noqa: BLE001
                oc["error"] = "%s: %s" % (type(exc).__name__, exc)
            measure["pages"]["refine_organize_candidates"] = oc

            # ---------- 设定页（设定查询） ----------
            page.click("nav.tabs button:has-text('设定')")
            page.wait_for_timeout(1200)
            measure["pages"]["story"] = {
                "cards": page.evaluate(JS_CARDS),
                "cards_all": page.evaluate(JS_CARDS_ALL),
                "ask_panel": page.evaluate(
                    "() => { const el = [...document.querySelectorAll('.card')]"
                    ".find(c => (c.innerText || '').includes('设定查询'));"
                    " if (!el) return null; const r = el.getBoundingClientRect();"
                    " return {top: Math.round(r.top), h: Math.round(r.height),"
                    " w: Math.round(r.width)}; }"),
                "clickables_small": page.evaluate(JS_CLICKABLES)[:20],
                "type_scale": page.evaluate(JS_TYPE_SCALE),
                "overflow": page.evaluate(JS_OVERFLOW),
            }
            shoot(page, out_dir, "story_1280_top")
            shoot(page, out_dir, "story_1280_full", full=True)

            # ---------- 设定查询：走一次真问题（要有真答案，不是空态） ----------
            ask = {"panel": bool(measure["pages"]["story"]["ask_panel"]), "ran": False}
            if ask["panel"]:
                try:
                    # 2026-12-06：原来的“用示例问题”按钮在 0.10.1 已删（示例里带真书名）。
                    # 现在自己填一句、点“查一下”；夹具正文里有灰隼号的原文。
                    ta = page.locator("textarea[placeholder^='问一件这本书里写过']")
                    if ta.count():
                        ta.first.fill("灯枢堂的移动战舰叫什么？第一次出现在第几章？")
                    page.click("button:has-text('查一下')")
                    page.wait_for_timeout(1500)
                    body = page.inner_text("body")
                    ask["ran"] = "设定查询" in body
                    for mark in ("有记载", "没记载", "全书没有这个对象", "书里有这对象"):
                        if mark in body:
                            ask["verdict_text"] = mark
                            break
                    ask["has_quote"] = "原句" in body or "第 3 章" in body
                    ask["mentions_gray_falcon"] = "灰隼" in body
                    shoot(page, out_dir, "story_ask_result")
                except Exception as exc:                       # noqa: BLE001
                    ask["error"] = "%s: %s" % (type(exc).__name__, exc)
            measure["pages"]["story_ask"] = ask

            # ---------- 正文专名对账：真扫一次 ----------
            drift = {"ran": False}
            try:
                btn = page.locator("button:has-text('扫一遍')")
                if btn.count():
                    btn.first.scroll_into_view_if_needed()
                    btn.first.click()
                    page.wait_for_timeout(1500)
                    body = page.inner_text("body")
                    drift["ran"] = "未登记" in body
                    drift["reports_new_name"] = "灰隼号" in body
                    drift["shows_line"] = "首见" in body and "原句" in body
                    shoot(page, out_dir, "story_entity_drift")
            except Exception as exc:                           # noqa: BLE001
                drift["error"] = "%s: %s" % (type(exc).__name__, exc)
            measure["pages"]["story_entity_drift"] = drift

            # ---------- 设定页：绑定设定库 + 从库同步（2026-12-06） ----------
            # “改前 / 改后”都要能跑：旧界面没有这条，就如实记 bar_visible=false，
            # 截图仍然出（用眼睛看“多了/少了什么”，不靠断言自证）。
            vb = {"ran": False}
            vault_dir = None
            vault2_dir = None
            try:
                vault_dir = Path(tempfile.mkdtemp(prefix="nf_ui_vault_")) / "我的库"
                (vault_dir / "人物").mkdir(parents=True, exist_ok=True)
                (vault_dir / "人物" / "测试库角色.md").write_text(
                    "---\nname: 测试库角色\ndescription: 只在库里有的角色\n---\n库里的角色。\n",
                    encoding="utf-8")
                (vault_dir / ".obsidian").mkdir(exist_ok=True)
                c1, _ = api_post(api, "/config/vault", {"path": str(vault_dir)})
                c2, _ = api_post(api, "/config/vault_dirs", {"characters": "人物"})
                # 第二个库：让“换库”下拉真的出现（只有一个库时它按设计不显示）
                vault2_dir = Path(tempfile.mkdtemp(prefix="nf_ui_vault2_")) / "第二个库"
                (vault2_dir / "人物").mkdir(parents=True, exist_ok=True)
                (vault2_dir / "人物" / "另一个库角色.md").write_text(
                    "---\nname: 另一个库角色\ndescription: 第二个库里的角色\n---\n第二个库。\n",
                    encoding="utf-8")
                c3, _ = api_post(api, "/config/vaults/add", {"path": str(vault2_dir)})
                vb["bind_status"] = [c1, c2, c3]
                # 组件在“进入设定页”时读一次库状态。这里是**先在设定页上**改配置，
                # 所以要主动点条上的“刷新”，等价于用户绑完回来看一眼。
                page.click("nav.tabs button:has-text('设定')")
                page.wait_for_timeout(1200)
                rbtn = page.locator("[data-f='setting-vault-bar'] button:has-text('刷新')")
                if rbtn.count():
                    rbtn.first.click()
                    page.wait_for_timeout(1200)
                body = page.inner_text("body")
                vb["bar_visible"] = "绑定的设定库" in body
                vb["shows_path"] = (str(vault_dir).replace("\\", "/")
                                    in body.replace("\\", "/"))
                vb["has_switch"] = "换到别的库" in body
                shoot(page, out_dir, "story_vault_bound")
                # 换库：选第二个库 → 点“换库”，断言当前库真的换了（不能只看下拉在）
                sel = page.locator("[data-f='setting-vault-bar'] select.model-select")
                sw = page.locator("[data-f='setting-vault-bar'] button:has-text('换库')")
                if sel.count() and sw.count():
                    try:
                        sel.first.select_option(value=vault2_dir.as_posix())
                        page.wait_for_timeout(300)
                        sw.first.click()
                        page.wait_for_timeout(1400)
                        body2 = page.inner_text("body")
                        vb["switched"] = (str(vault2_dir).replace("\\", "/")
                                          in body2.replace("\\", "/"))
                        vb["switched_bar"] = "绑定的设定库" in body2
                        shoot(page, out_dir, "story_vault_switched")
                        body = body2
                    except Exception as exc:               # noqa: BLE001
                        vb["switch_error"] = "%s: %s" % (type(exc).__name__, exc)
                btn = page.locator("button:has-text('从库同步')")
                if btn.count():
                    btn.first.scroll_into_view_if_needed()
                    btn.first.click()
                    page.wait_for_timeout(1600)
                    body = page.inner_text("body")
                    vb["ran"] = True
                    vb["result_shown"] = "已同步" in body
                    vb["new_entry_listed"] = "测试库角色" in body
                    vb["multi_entry_listed"] = "另一个库角色" in body
                    shoot(page, out_dir, "story_vault_sync")

                # 有未保存修改时，“从库同步”必须是灰的（否则盘上结果会盖掉内存稿）
                dv = {"ran": False}
                try:
                    page.click(".setting-row:has-text('岑渡')")
                    page.wait_for_timeout(500)
                    inp = page.locator(".drawer input.text-input").first
                    if inp.count():
                        inp.fill("临时改动（未保存）")
                        page.wait_for_timeout(300)
                    page.click(".drawer button:has-text('关闭')")
                    page.wait_for_timeout(400)
                    sbtn = page.locator(
                        "[data-f='setting-vault-bar'] button:has-text('从库同步')")
                    dv["ran"] = True
                    dv["disabled"] = sbtn.first.is_disabled() if sbtn.count() else None
                    dv["hint"] = "先保存" in page.inner_text("body")
                    shoot(page, out_dir, "story_vault_dirty_disabled")
                except Exception as exc:                   # noqa: BLE001
                    dv["error"] = "%s: %s" % (type(exc).__name__, exc)
                vb["dirty_guard"] = dv
            except Exception as exc:                           # noqa: BLE001
                vb["error"] = "%s: %s" % (type(exc).__name__, exc)
            measure["pages"]["story_vault"] = vb

            # ---------- 项目页：恢复时从设定库带入（勾选默认开） ----------
            pj = {"ran": False}
            try:
                # 造一条归档条目（只写 _meta.json，不搬任何真实数据）
                b = tmp_root / "data" / "books" / "样书归档"
                (b / "data").mkdir(parents=True, exist_ok=True)
                (b / "_meta.json").write_text(json.dumps(
                    {"book": "样书归档", "archived_at": "2026-12-06 21:00:00", "items": []},
                    ensure_ascii=False), encoding="utf-8")
                page.click("nav.tabs button:has-text('项目')")
                page.wait_for_timeout(1500)
                body = page.inner_text("body")
                pj["ran"] = True
                pj["checkbox"] = "恢复时从设定库带入缺失设定" in body
                if pj["checkbox"]:
                    cb = page.locator("label:has-text('恢复时从设定库带入缺失设定') input[type=checkbox]")
                    pj["checked"] = cb.first.is_checked() if cb.count() else None
                shoot(page, out_dir, "project_vault_restore")
            except Exception as exc:                           # noqa: BLE001
                pj["error"] = "%s: %s" % (type(exc).__name__, exc)
            measure["pages"]["project_vault"] = pj

            # ---------- 新建项目向导：第 4 步的“从设定库带入” ----------
            nw = {"ran": False}
            try:
                page.click("button:has-text('新建项目')")
                page.wait_for_timeout(900)
                # 步骤 1（选预设）→ 跳过；步骤 2 填书名 → 步骤 3 → 步骤 4 确认
                page.click("button.mini.primary:has-text('下一步')")
                page.wait_for_timeout(500)
                page.fill("input[placeholder='如：示例书名']", "设定带入演示书")
                page.click("button.mini.primary:has-text('下一步')")
                page.wait_for_timeout(600)
                page.click("button.mini.primary:has-text('下一步')")
                page.wait_for_timeout(800)
                body = page.inner_text("body")
                nw["ran"] = True
                nw["checkbox"] = "从设定库带入设定" in body
                if nw["checkbox"]:
                    cb = page.locator("label:has-text('从设定库带入设定') input[type=checkbox]")
                    nw["checked"] = cb.first.is_checked() if cb.count() else None
                shoot(page, out_dir, "newproject_vault_import")
                page.click("button:has-text('取消')")
                page.wait_for_timeout(300)
            except Exception as exc:                           # noqa: BLE001
                nw["error"] = "%s: %s" % (type(exc).__name__, exc)
                try:
                    page.click("button:has-text('取消')")
                except Exception:                              # noqa: BLE001
                    pass
            measure["pages"]["newproject_vault"] = nw

            # ---------- 写作讨论（D-305 S1 独立页签，验它真的在） ----------
            try:
                page.click("nav.tabs button:has-text('写作讨论')")
                page.wait_for_timeout(1200)
                body = page.inner_text("body")
                measure["pages"]["discuss_book"] = {
                    "has_head": "写作讨论" in body,
                    "has_panel": "讨论" in body,
                    "cards": page.evaluate(JS_CARDS),
                    "overflow": page.evaluate(JS_OVERFLOW),
                }
                shoot(page, out_dir, "discuss_book_1280_top")
            except Exception as exc:                           # noqa: BLE001
                measure["pages"]["discuss_book"] = {"error": "%s: %s" % (type(exc).__name__, exc)}

            # ---------- 审稿页：改稿前后对比（真跑一次） ----------
            rw = {"ran": False}
            try:
                page.click("nav.tabs button:has-text('审稿')")
                page.wait_for_timeout(1200)
                before_input = page.locator("input[placeholder='例：Temp/ob35/改前']")
                after_input = page.locator("input[placeholder='例：Temp/ob35/改后']")
                if before_input.count() and after_input.count():
                    before_input.first.fill("sample-rewrite/before.md")
                    after_input.first.fill("sample-rewrite/after.md")
                    page.click("button:has-text('对比')")
                    page.wait_for_timeout(1500)
                    body = page.inner_text("body")
                    rw["ran"] = "改稿前后对比" in body
                    rw["has_attribution"] = "为什么要重写" in body
                    rw["has_criteria"] = "规则草案" in body
                    rw["has_metric"] = "汉字" in body
                    shoot(page, out_dir, "review_rewrite_audit")
            except Exception as exc:                           # noqa: BLE001
                rw["error"] = "%s: %s" % (type(exc).__name__, exc)
            measure["pages"]["review_rewrite_audit"] = rw

            # ---------- 设置 → Word 模板 → 成品标点修复卡 ----------
            pf = {"ran": False}
            try:
                page.click("nav.tabs button:has-text('设置')")
                page.wait_for_timeout(900)
                page.click("button.set-nav-btn:has-text('Word 模板')")
                page.wait_for_timeout(1200)
                body = page.inner_text("body")
                pf["ran"] = "成品标点修复" in body
                pf["shows_default_on"] = "出厂默认：开" in body
                pf["has_toggle"] = page.locator("input[type=checkbox]").count() > 0
                shoot(page, out_dir, "settings_word_punct")
                # 成品水印入口（2026-12-29）：Word 层水印，不碰 PDF
                pf["has_watermark_section"] = "成品水印（版权声明）" in body
                wm_input = page.locator("input[placeholder='例如：样稿 · 水印']")
                pf["has_watermark_field"] = wm_input.count() > 0
                if wm_input.count():
                    wm_input.first.scroll_into_view_if_needed()
                    page.wait_for_timeout(400)
                    shoot(page, out_dir, "settings_word_watermark")
            except Exception as exc:                           # noqa: BLE001
                pf["error"] = "%s: %s" % (type(exc).__name__, exc)
            measure["pages"]["settings_punct_fix"] = pf

            # ---------- 对话框关闭钮（预算弹窗，真打开再量） ----------
            page.click("nav.tabs button:has-text('流水线')")
            page.wait_for_timeout(900)
            dlg = {"opened": False}
            btn = page.locator("button:has-text('恢复并继续')")
            if btn.count():
                btn.first.click()
                page.wait_for_timeout(700)
                close_x = page.locator("button[title='关闭']")
                dlg["opened"] = close_x.count() > 0
                if close_x.count():
                    r = close_x.first.bounding_box()
                    dlg["close_btn"] = {"w": round(r["width"]), "h": round(r["height"])}
                    shoot(page, out_dir, "dialog_budget_1280")
                    close_x.first.click()       # 顺手验一下点得到（不是只有尺寸）
                    page.wait_for_timeout(300)
                    dlg["closed_by_x"] = page.locator("button[title='关闭']").count() == 0
            else:
                dlg["reason"] = "预算横幅没出现（夹具没进暂停态？）"
            measure["pages"]["dialog"] = dlg

            browser.close()
    finally:
        try:
            api_proc.terminate()
        except Exception:                                      # noqa: BLE001
            pass
        try:
            httpd.shutdown()
        except Exception:                                      # noqa: BLE001
            pass
        shutil.rmtree(tmp_root, ignore_errors=True)
        if vault_dir:
            shutil.rmtree(str(vault_dir.parent), ignore_errors=True)
        if vault2_dir:
            shutil.rmtree(str(vault2_dir.parent), ignore_errors=True)
        if org_vault:
            shutil.rmtree(str(org_vault), ignore_errors=True)
        log_fh.close()

    (out_dir / "measure.json").write_text(
        json.dumps(measure, ensure_ascii=False, indent=2), encoding="utf-8")
    for p in out_dir.glob("*"):
        if p.is_file() and p.suffix != ".log":
            shutil.copy2(p, mirror / p.name)

    print("产物：", out_dir)
    print(json.dumps(measure, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
