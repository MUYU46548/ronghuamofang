# -*- coding: utf-8 -*-
"""人物关系编辑器（2026-12-20，问卷 T2=A）——真浏览器：只读 / 编辑 / 保存 / 刷新保留。

跑法：.venv/Scripts/python.exe tests/e2e/e2e_relation_editor.py

用 dist 真产物 + 内置静态服务器 + Playwright 路由桩（不碰真实 data/）。
覆盖：
  A 默认只读（编辑按钮存在但未进入编辑模式）+ 图/节点数与数据层一致
  B 切编辑：改已有关系类型 → 自动保存走 POST + expected_mtime + 图颜色变
  C 撤销/重做（改的是覆盖层，不是 setting.json）
  D 点关系线 → 链接面板：自定义类型 + 自定义名 + 强度负值虚线
  E 先点 A 再点 B 连新边 → 隐藏 → 恢复
  F 刷新页面后覆盖层仍在（GET 回读 + buildGraph 重算）
  G 截图：before-readonly（改前，同一 fixture）/ after-readonly / after-edit / after-link-editor
  H 无未捕获 JS 错误；关键按钮点击高度 ≥28px
"""
import functools
import http.server
import json
import pathlib
import re
import socketserver
import sys
import threading
import time
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parents[2]
DIST = ROOT / "console" / "renderer" / "dist"
SHOT_DIR = ROOT / "docs" / "screens" / "relation-editor-20261220"
SHOT_DIR.mkdir(parents=True, exist_ok=True)

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:240]) if detail else ""))


SETTING = {
    "characters": [
        {"id": "c1", "name": "沈砚", "role": "主角", "traits": ["克制", "寡言"], "relations": [
            "林晚晴: 恋人，约定战后成婚",
            "程砧: 宿敌，早已决裂",
            "崔无咎: 杀父仇人",
            "老韩: 师父，教他识字",
            "苏离: 同僚，并肩查案",
        ]},
        {"id": "c2", "name": "林晚晴", "role": "女主角", "relations": ["沈砚: 心上人"]},
        {"id": "c3", "name": "程砧", "role": "师兄", "relations": ["沈砚: 师弟", "林晚晴: 同门"]},
        {"id": "c4", "name": "崔无咎", "role": "反派", "relations": ["沈砚: 仇敌"]},
        {"id": "c5", "name": "老韩", "role": "师父", "relations": ["沈砚: 徒弟"]},
        {"id": "c6", "name": "苏离", "role": "同僚", "relations": ["沈砚: 同僚", "林晚晴: 伙伴", "无名氏: 旧识"]},
        {"id": "c7", "name": "周决", "role": "配角", "locked": True, "relations": ["沈砚: 敌对"]},
        {"id": "c8", "name": "雾港守备", "role": "势力", "relations": []},
    ],
    "world": {"locations": [], "items": [], "factions": []},
    "plot_fragments": [],
    "timeline": [],
}
APPEARANCES = {
    "alias": {"晚晴": "林晚晴"},
    "characters": {
        "沈砚": {"total": 120, "level": "major", "chapters": 12, "first": 1},
        "林晚晴": {"total": 96, "level": "major", "chapters": 12, "first": 1},
        "程砧": {"total": 45, "level": "minor", "chapters": 9, "first": 2},
        "崔无咎": {"total": 33, "level": "minor", "chapters": 7, "first": 3},
        "老韩": {"total": 28, "level": "minor", "chapters": 6, "first": 2},
        "苏离": {"total": 18, "level": "background", "chapters": 5, "first": 4},
        "周决": {"total": 0, "level": "absent", "chapters": 0, "first": None},
        "雾港守备": {"total": 3, "level": "background", "chapters": 2, "first": 10},
    },
    "new_candidates": ["雾港守备"],
}


class ApiState:
    def __init__(self):
        self.overrides = {"version": 1, "kind": "relation-overrides", "links": []}
        self.mtime = None
        self.posts = 0
        self.conflicts = []
        self.graph_positions = {}
        self.graph_position_posts = 0

    def handle_post(self, body):
        expected = body.get("expected_mtime")
        if expected is not None:
            if self.mtime is None or abs(float(expected) - float(self.mtime)) > 0.001:
                self.conflicts.append({"expected": expected, "disk": self.mtime})
                return 409, {"ok": False, "error": "盘上关系覆盖层已被改过（测试桩）",
                             "hint": "点“重新读取”拿到盘上版本", "mtime": self.mtime}
        self.posts += 1
        self.mtime = float(time.time()) + self.posts * 0.01
        self.overrides = body.get("overrides") or {"version": 1, "kind": "relation-overrides", "links": []}
        return 200, {"ok": True, "mtime": self.mtime}

    def handle_post_positions(self, body):
        book = str((body or {}).get("book") or "")
        pos = (body or {}).get("positions") or {}
        if not book:
            return 400, {"ok": False, "error": "book 必填"}
        self.graph_positions[book] = pos
        self.graph_position_posts += 1
        return 200, {"ok": True, "book": book, "count": len(pos)}

    def get(self, path):
        if path == "/state":
            return {"book": "关系图截图样本", "stages": [], "gates": {},
                    "cost": {}, "latest_job": {}, "current_job": None,
                    "approval_stages": [], "budget": {}, "has_work": True}
        if path == "/health":
            return {"ok": True}
        if path == "/license":
            return {"ok": True, "acked": True, "required": False, "stale": False}
        if path == "/config/project":
            return {"ok": True, "config": {"book": "关系图截图样本", "chapters": 12}}
        if path == "/setting/current":
            return {"ok": True, "mtime": 1700000000.0, "setting": SETTING}
        if path == "/setting/appearances":
            return {"ok": True, **APPEARANCES}
        if path == "/setting/versions":
            return {"ok": True, "items": [],
                    "live": {"exists": False, "counts": {}}, "note": ""}
        if path == "/setting/relation_overrides":
            return {"ok": True, "mtime": self.mtime, "overrides": self.overrides}
        if path == "/setting/graph_positions":
            return {"ok": True, "books": self.graph_positions}
        return None


class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def start_server():
    handler = functools.partial(Handler, directory=str(DIST))
    socketserver.TCPServer.allow_reuse_address = True
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, "http://127.0.0.1:%d" % httpd.server_address[1]


def open_relation_tab(page):
    page.wait_for_timeout(1200)
    page.evaluate("""() => {
      const d = document.querySelector('.init-dlg');
      if (d) {
        const b = [...d.querySelectorAll('button')].find(x => /[\\u2715\\u2716\\u00d7关闭]/.test(x.textContent || ''));
        if (b) b.click();
      }
    }""")
    page.wait_for_timeout(300)
    page.evaluate("""() => {
      const b = [...document.querySelectorAll('.tabs button')].find(x => x.textContent.trim().startsWith('设定'));
      if (b) b.click();
    }""")
    page.wait_for_timeout(1000)
    page.evaluate("""() => {
      const b = [...document.querySelectorAll('.tabs-sub button')].find(x => x.textContent.trim() === '关系图');
      if (b) b.click();
    }""")
    page.wait_for_function("() => document.querySelectorAll('.rg-node').length > 0", timeout=15000)
    page.wait_for_timeout(1000)


def tap_node(page, name):
    ok = page.evaluate("""(name) => {
      const g = [...document.querySelectorAll('.rg-node')]
        .find((n) => ((n.querySelector('.rg-label') || {}).textContent || '') === name);
      if (!g) return false;
      g.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
      return true;
    }""", name)
    page.wait_for_timeout(350)
    return ok


def click_blank(page):
    page.evaluate("""() => {
      const svg = document.querySelector('svg.rg-svg');
      if (svg) svg.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
    }""")
    page.wait_for_timeout(250)


def click_link_hit(page, a, b):
    ok = page.evaluate("""({a, b}) => {
      const ls = [...document.querySelectorAll('.rg-link-hit')];
      const l = ls.find((x) => {
        const s = x.getAttribute('data-src'), t = x.getAttribute('data-tgt');
        return (s === a && t === b) || (s === b && t === a);
      });
      if (!l) return false;
      l.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
      return true;
    }""", {"a": a, "b": b})
    page.wait_for_timeout(350)
    return ok


def wait_saved(page, timeout=8000):
    page.wait_for_function("""() => {
      const e = document.querySelector('.rg-save-state');
      return e && /已保存/.test(e.textContent || '');
    }""", timeout=timeout)
    page.wait_for_timeout(250)


def card(page):
    return page.locator("section.card").filter(has_text="设定集（角色").first


def main():
    httpd, base = start_server()
    state = ApiState()
    page_errors = []
    console_errors = []

    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1)
        ctx.add_init_script("window.__NF_API_BASE__ = %s;" % json.dumps(base))
        page = ctx.new_page()
        page.on("pageerror", lambda e: page_errors.append(str(e)))
        page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)

        def handle(route, request):
            path = urlparse(request.url).path
            if request.method == "POST" and path == "/setting/relation_overrides":
                status, data = state.handle_post(request.post_data_json or {})
                route.fulfill(status=status, content_type="application/json",
                              body=json.dumps(data, ensure_ascii=False))
                return
            data = state.get(path)
            if data is None:
                route.continue_()
                return
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(data, ensure_ascii=False))

        ctx.route(re.compile(
            r".*/(state|health|license|config/project|setting/current|setting/appearances|setting/versions|setting/relation_overrides)$"),
            handle)

        page.goto(base + "/")
        open_relation_tab(page)

        print("\n[A] 默认只读 + 同数据 after-readonly 截图")
        n_nodes = page.locator(".rg-node").count()
        n_links = page.locator(".rg-link").count()
        check("节点数 = 9（8 已入册 + 1 未入册）", n_nodes == 9, n_nodes)
        check("关系数 = 9", n_links == 9, n_links)
        toggle = page.locator(".rg-edit-toggle")
        check("有编辑入口，默认文案是“编辑关系”", toggle.count() == 1 and toggle.inner_text().strip() == "编辑关系")
        check("只读：未显示编辑提示",
              page.locator(".rg-edit-hint").count() == 0)
        # 首启向导弹过时会弹一条全局 toast；等它退场再截“同数据”的 after-readonly
        page.wait_for_timeout(2800)
        card(page).screenshot(path=str(SHOT_DIR / "after-readonly.png"))
        check("after-readonly 截图已生成", (SHOT_DIR / "after-readonly.png").is_file())

        print("\n[B] 进入编辑：节点关系列表改类型 → 自动保存")
        toggle.click()
        page.wait_for_timeout(400)
        check("编辑模式有提示与保存状态",
              page.locator(".rg-edit-hint").count() == 1
              and page.locator(".rg-save-state").count() == 1)
        check("编辑模式出现撤销/重做/立即保存按钮",
              page.locator(".rg-undo").count() == 1
              and page.locator(".rg-redo").count() == 1
              and page.locator(".rg-save").count() == 1)
        check("点角色 沈砚 后出现可编辑关系列表", tap_node(page, "沈砚")
              and page.locator(".rg-rel-edit").count() >= 4)
        row = page.locator(".rg-rel-edit").filter(has_text="林晚晴").first
        sel = row.locator("select.rg-rel-type")
        check("林晚晴那条现有类型 = love", sel.input_value() == "love", sel.input_value())
        sel.select_option("ally")
        wait_saved(page)
        check("POST 已发生（1 次）", state.posts == 1, state.posts)
        lk = next((x for x in state.overrides["links"]
                   if {x["source"], x["target"]} == {"沈砚", "林晚晴"}), None)
        check("落盘覆盖层：沈砚-林晚晴 type=ally", lk and lk["type"] == "ally", state.overrides)
        stroke = page.evaluate("""() => {
          const l = [...document.querySelectorAll('.rg-link')].find((x) => {
            const s = x.getAttribute('data-src'), t = x.getAttribute('data-tgt');
            return (s === '沈砚' && t === '林晚晴') || (s === '林晚晴' && t === '沈砚');
          });
          return l ? l.style.stroke : '';
        }""")
        check("图上那条线颜色换成 ally 的 #7f9fc4",
              stroke.lower() in ("#7f9fc4", "rgb(127, 159, 196)"), stroke)

        print("\n[C] 撤销 / 重做")
        before_undo = state.posts
        page.locator(".rg-undo").click()
        page.wait_for_timeout(900)
        lk_undo = next((x for x in state.overrides["links"]
                         if {x["source"], x["target"]} == {"沈砚", "林晚晴"}), None)
        check("撤销后该覆盖条目消失（回到 love）", lk_undo is None, state.overrides)
        check("撤销也自动保存", state.posts > before_undo, (before_undo, state.posts))
        page.locator(".rg-redo").click()
        page.wait_for_timeout(900)
        lk_redo = next((x for x in state.overrides["links"]
                         if {x["source"], x["target"]} == {"沈砚", "林晚晴"}), None)
        check("重做后 type=ally 回来", lk_redo and lk_redo["type"] == "ally", state.overrides)

        print("\n[D] 点关系线：自定义类型 + 自定义名 + 强度负值")
        check("点关系线选中 沈砚-老韩", click_link_hit(page, "沈砚", "老韩"))
        page.wait_for_timeout(400)
        check("右侧出现链接编辑面板", page.locator(".rg-link-editor").count() == 1)
        check("类型按钮数量 = RELATION_TYPES 8 类",
              page.locator(".rg-type-btn").count() == 8,
              page.locator(".rg-type-btn").count())
        page.locator(".rg-type-btn").filter(has_text="自定义").click()
        page.wait_for_timeout(250)
        check("选 custom 后出现自定义名输入", page.locator("#rg-custom-label").count() == 1)
        page.fill("#rg-custom-label", "师徒")
        page.locator("#rg-custom-label").press("Tab")
        page.wait_for_timeout(300)
        page.eval_on_selector("#rg-strength", """(e) => {
          e.value = -40;
          e.dispatchEvent(new Event('input', { bubbles: true }));
          e.dispatchEvent(new Event('change', { bubbles: true }));
        }""")
        wait_saved(page)
        lk2 = next((x for x in state.overrides["links"]
                    if {x["source"], x["target"]} == {"沈砚", "老韩"}), None)
        check("覆盖层：沈砚-老韩 custom/师徒/-40",
              lk2 and lk2["type"] == "custom" and lk2["label"] == "师徒"
              and lk2.get("strength") == -40, lk2)
        dash = page.evaluate("""() => {
          const l = [...document.querySelectorAll('.rg-link')].find((x) => {
            const s = x.getAttribute('data-src'), t = x.getAttribute('data-tgt');
            return (s === '沈砚' && t === '老韩') || (s === '老韩' && t === '沈砚');
          });
          return l ? l.getAttribute('stroke-dasharray') || '' : 'missing';
        }""")
        check("负强度在图上画虚线（5 4）", dash == "5 4", dash)

        print("\n[E] 先点 A 再点 B 连新边 → 隐藏 → 恢复")
        click_blank(page)
        check("先点 苏离 选中", tap_node(page, "苏离"))
        check("再点 周决 生成新边", tap_node(page, "周决"))
        wait_saved(page)
        check("图上新增到 10 条关系", page.locator(".rg-link").count() == 10,
              page.locator(".rg-link").count())
        lk3 = next((x for x in state.overrides["links"]
                    if {x["source"], x["target"]} == {"苏离", "周决"}), None)
        check("新边写进覆盖层 extra（type=other，strength=50）",
              lk3 and lk3["type"] == "other" and lk3.get("strength") == 50, lk3)
        check("自动打开新边的链接编辑面板", page.locator(".rg-link-editor").count() == 1)
        page.locator(".rg-hide-link").click()
        wait_saved(page)
        check("隐藏后回到 9 条关系", page.locator(".rg-link").count() == 9,
              page.locator(".rg-link").count())
        hidden_row = page.locator(".rg-hidden-row").filter(has_text="周决")
        check("已隐藏列表出现 周决↔苏离", hidden_row.count() == 1)
        hidden_row.locator(".rg-restore-link").click()
        wait_saved(page)
        check("恢复后 10 条关系", page.locator(".rg-link").count() == 10,
              page.locator(".rg-link").count())
        check("已隐藏列表清空", page.locator(".rg-hidden-list").count() == 0)

        print("\n[F] 刷新页面：覆盖层从接口回读并重新生效")
        page.reload()
        open_relation_tab(page)
        check("刷新后仍 10 条关系（extra 仍在）", page.locator(".rg-link").count() == 10,
              page.locator(".rg-link").count())
        check("刷新后 沈砚-老韩 仍是自定义 + 虚线", page.evaluate("""() => {
          const l = [...document.querySelectorAll('.rg-link')].find((x) => {
            const s = x.getAttribute('data-src'), t = x.getAttribute('data-tgt');
            return (s === '沈砚' && t === '老韩') || (s === '老韩' && t === '沈砚');
          });
          const c = (l && l.style.stroke || '').toLowerCase();
          return l && (c === '#5f9e93' || c === 'rgb(95, 158, 147)')
            && l.getAttribute('stroke-dasharray') === '5 4';
        }"""))
        check("刷新后 POST 冲突 = 0（expected_mtime 全部对得上）", not state.conflicts, state.conflicts)

        print("\n[G] after 截图（同视口、同 fixture）")
        page.locator(".rg-edit-toggle").click()
        page.wait_for_timeout(400)
        tap_node(page, "沈砚")
        card(page).screenshot(path=str(SHOT_DIR / "after-edit.png"))
        check("after-edit 截图生成", (SHOT_DIR / "after-edit.png").is_file())
        row = page.locator(".rg-rel-edit").filter(has_text="老韩").first
        row.locator(".rg-rel-open").click()
        page.wait_for_timeout(400)
        check("从节点列表点“详情”打开链接编辑面板",
              page.locator(".rg-link-editor").count() == 1)
        card(page).screenshot(path=str(SHOT_DIR / "after-link-editor.png"))
        check("after-link-editor 截图生成", (SHOT_DIR / "after-link-editor.png").is_file())

        print("\n[H] 点击高度（≥28px） + JS 错误")
        heights = page.evaluate("""() => {
          const h = (sel) => [...document.querySelectorAll(sel)]
            .map((e) => Math.round(e.getBoundingClientRect().height));
          return {
            edit: h('.rg-edit-toggle'), type: h('.rg-type-btn'),
            save: h('.rg-save'), undo: h('.rg-undo'),
          };
        }""")
        flat = [x for arr in heights.values() for x in arr]
        check("编辑按钮 / 类型按钮 / 保存 / 撤销高度均 ≥28",
              flat and min(flat) >= 28, heights)
        check("无未捕获 JS 错误", not page_errors, page_errors[:5])
        page_errors_clean = [e for e in console_errors
                             if "Failed to load resource" not in e and "404" not in e]
        check("无行为型 console error（忽略桩未覆盖的 404 资源）", not page_errors_clean,
              page_errors_clean[:5])

        browser.close()
    httpd.shutdown()
    print("\n" + "=" * 64)
    print("合计: %d 通过 / %d 失败" % (len(PASS), len(FAIL)))
    if FAIL:
        print("失败项: " + "、".join(FAIL))
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
