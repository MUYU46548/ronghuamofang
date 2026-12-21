# -*- coding: utf-8 -*-
"""人物关系编辑器 P3（2026-12-21）——真浏览器：不用真实 data/（路由桩 + 自带 fixture）。

覆盖原型剩下的能力：
  A 箭头（按类型 dir）+ 关系名标签开关 + 新工具栏（时间轴 / 搜索 / 导出 / 导入 / 加人 / 批量）
  B 搜索定位（Ctrl+F）→ 选中节点 + 视图缩放跟随
  C 阵营（节点着色 + 图例 + 写覆盖层）
  D 平行边（extra_links + 两条弧线分开）+ 章节区间 + 时间轴筛选
  E 批量文本导入（自动补人）+ 改名（确认块）+ 删人（勾选确认 / locked 禁用）+ 加人
  F 导出 SVG / PNG / JSON（真实 download 事件 + 文件内容检查）
  G 导入原型 JSON（补人 + 阵营 + 平行边）
  H 截图 + 点击高度 + JS 错误
"""
import copy
import json
import pathlib
import re
import shutil
import sys
import tempfile
import time
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import e2e_relation_editor as base  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[2]
SHOT_DIR = ROOT / "docs" / "screens" / "relation-editor-p3-20261221"
SHOT_DIR.mkdir(parents=True, exist_ok=True)

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  → " + str(detail)[:260]) if detail else ""))


GROUP_PALETTE = [
    "#4f46e5", "#0ea5e9", "#10b981", "#f59e0b", "#ef4444",
    "#8b5cf6", "#ec4899", "#14b8a6", "#f97316", "#64748b",
]


def group_color(name):
    h = 0
    for ch in name:
        h = (h * 31 + ord(ch)) & 0xFFFFFFFF
    return GROUP_PALETTE[h % len(GROUP_PALETTE)]


def hex_to_rgb(h):
    h = h.lstrip("#")
    return "rgb(%d, %d, %d)" % (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


class ApiState:
    def __init__(self):
        self.setting = copy.deepcopy(base.SETTING)
        self.setting_mtime = 1700000000.0
        self.alias = dict(base.APPEARANCES.get("alias") or {})
        self.overrides = {"version": 1, "kind": "relation-overrides",
                          "links": [], "extra_links": [], "nodes": []}
        self.overrides_mtime = None
        self.posts = 0
        self.char_ops = []
        self.conflicts = []

    def touch_setting(self):
        self.setting_mtime = float(time.time())

    def touch_overrides(self):
        self.overrides_mtime = float(time.time())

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
        if path == "/config/book_fields":
            return {"ok": True, "current": {"name": "关系图截图样本", "genre": "奇幻", "chapters": 12}}
        if path == "/setting/current":
            return {"ok": True, "mtime": self.setting_mtime, "setting": copy.deepcopy(self.setting)}
        if path == "/setting/appearances":
            return {"ok": True, "alias": dict(self.alias), **copy.deepcopy(base.APPEARANCES)}
        if path == "/setting/versions":
            return {"ok": True, "items": [], "live": {"exists": False, "counts": {}}, "note": ""}
        if path == "/setting/relation_overrides":
            return {"ok": True, "mtime": self.overrides_mtime,
                    "overrides": copy.deepcopy(self.overrides)}
        return None

    def handle_overrides_post(self, body):
        expected = body.get("expected_mtime")
        if expected is not None:
            if self.overrides_mtime is None or abs(float(expected) - float(self.overrides_mtime)) > 0.001:
                self.conflicts.append({"expected": expected, "disk": self.overrides_mtime})
                return 409, {"ok": False, "error": "盘上关系覆盖层已被改过（测试桩）",
                             "hint": "点“重新读取”拿到盘上版本", "mtime": self.overrides_mtime}
        self.posts += 1
        ov = body.get("overrides") or {"version": 1, "kind": "relation-overrides",
                                       "links": [], "extra_links": [], "nodes": []}
        self.overrides = {
            "version": 1, "kind": "relation-overrides",
            "links": copy.deepcopy(ov.get("links") or []),
            "extra_links": copy.deepcopy(ov.get("extra_links") or []),
            "nodes": copy.deepcopy(ov.get("nodes") or []),
        }
        self.touch_overrides()
        return 200, {"ok": True, "mtime": self.overrides_mtime}

    def handle_character(self, body):
        self.char_ops.append(copy.deepcopy(body))
        expected = body.get("expected_mtime")
        if expected is not None and abs(float(expected) - float(self.setting_mtime)) > 0.001:
            return 409, {"ok": False, "error": "盘上设定集已被改过（测试桩）", "mtime": self.setting_mtime}
        op = str(body.get("op") or "")
        chars = self.setting.setdefault("characters", [])
        names = [c.get("name") for c in chars]
        if op in ("rename", "delete"):
            eov = body.get("expected_overrides_mtime")
            if eov is not None and (self.overrides_mtime is None
                                    or abs(float(eov) - float(self.overrides_mtime)) > 0.001):
                return 409, {"ok": False, "error": "盘上关系覆盖层已被改过（测试桩）",
                             "mtime": self.overrides_mtime}
        if op == "add":
            nm = str(body.get("name") or "").strip()
            if not nm or len(nm) > 80:
                return 400, {"ok": False, "error": "name 必填且不超过 80 字"}
            if nm in names:
                return 409, {"ok": False, "error": "设定集里已经有“%s”" % nm}
            if nm in self.alias:
                return 409, {"ok": False, "error": "“%s”是别名" % nm}
            chars.append({"name": nm, "role": "", "traits": [], "relations": [], "locked": False})
            self.touch_setting()
            hint = "已补进设定集：" + nm
        elif op == "ensure":
            added = []
            for raw in body.get("names") or []:
                nm = str(raw or "").strip()
                if not nm or len(nm) > 80:
                    return 400, {"ok": False, "error": "名字不合法"}
                if nm in names or nm in self.alias:
                    continue
                chars.append({"name": nm, "role": "", "traits": [], "relations": [], "locked": False})
                names.append(nm)
                added.append(nm)
            if added:
                self.touch_setting()
            hint = ("已补进设定集：" + "、".join(added)) if added else ""
        elif op == "rename":
            old = str(body.get("name") or "").strip()
            new = str(body.get("new_name") or "").strip()
            idx = next((i for i, c in enumerate(chars) if c.get("name") == old), -1)
            if idx < 0:
                return 404, {"ok": False, "error": "设定集里没有角色“%s”" % old}
            if not new:
                return 400, {"ok": False, "error": "new_name 必填"}
            if new in names:
                return 409, {"ok": False, "error": "设定集里已经有同名角色“%s”" % new}
            chars[idx]["name"] = new
            for c in chars:
                rels = c.get("relations")
                if not isinstance(rels, list):
                    continue
                out = []
                for r in rels:
                    if isinstance(r, str):
                        cut = -1
                        for sep in (":", "："):
                            i = r.find(sep)
                            if i >= 0:
                                cut = i
                                break
                        left = r[:cut].strip() if cut >= 0 else r.strip()
                        if left == old:
                            r = new + (r[cut:] if cut >= 0 else "")
                    elif isinstance(r, dict):
                        for k in ("to", "target", "name", "who", "with"):
                            if r.get(k) == old:
                                r[k] = new
                    out.append(r)
                c["relations"] = out
            for k, v in list(self.alias.items()):
                if v == old:
                    self.alias[k] = new
            for key in ("links", "extra_links"):
                items = self.overrides.get(key) or []
                for e in items:
                    for side in ("source", "target"):
                        if e.get(side) == old:
                            e[side] = new
                self.overrides[key] = [e for e in items if e.get("source") != e.get("target")]
            for n in self.overrides.get("nodes") or []:
                if n.get("name") == old:
                    n["name"] = new
            self.touch_setting()
            self.touch_overrides()
            hint = "已改名为“%s”" % new
        elif op == "delete":
            old = str(body.get("name") or "").strip()
            idx = next((i for i, c in enumerate(chars) if c.get("name") == old), -1)
            if idx < 0:
                return 404, {"ok": False, "error": "设定集里没有角色“%s”" % old}
            if chars[idx].get("locked"):
                return 409, {"ok": False,
                             "error": "“%s”带 locked，不能在关系图上删除" % old}
            chars.pop(idx)
            for c in chars:
                rels = c.get("relations")
                if not isinstance(rels, list):
                    continue
                kept = []
                for r in rels:
                    if isinstance(r, str):
                        cut = -1
                        for sep in (":", "："):
                            i = r.find(sep)
                            if i >= 0:
                                cut = i
                                break
                        left = r[:cut].strip() if cut >= 0 else r.strip()
                        if left == old:
                            continue
                    elif isinstance(r, dict) and any(
                            r.get(k) == old for k in ("to", "target", "name", "who", "with")):
                        continue
                    kept.append(r)
                c["relations"] = kept
            self.alias = {k: v for k, v in self.alias.items() if v != old}
            self.overrides["links"] = [e for e in self.overrides.get("links", [])
                                       if e.get("source") != old and e.get("target") != old]
            self.overrides["extra_links"] = [e for e in self.overrides.get("extra_links", [])
                                             if e.get("source") != old and e.get("target") != old]
            self.overrides["nodes"] = [n for n in self.overrides.get("nodes", [])
                                       if n.get("name") != old]
            self.touch_setting()
            self.touch_overrides()
            hint = "已从设定集删除“%s”" % old
        else:
            return 400, {"ok": False, "error": "op 不支持"}
        return 200, {
            "ok": True,
            "setting": copy.deepcopy(self.setting),
            "mtime": self.setting_mtime,
            "alias": dict(self.alias),
            "overrides": copy.deepcopy(self.overrides),
            "overrides_mtime": self.overrides_mtime,
            "hint": hint,
        }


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


def wait_saved(page, timeout=8000):
    page.wait_for_function("""() => {
      const e = document.querySelector('.rg-save-state');
      return !e || /已保存/.test(e.textContent || '');
    }""", timeout=timeout)
    page.wait_for_timeout(350)


def link_count(page):
    return page.locator(".rg-link").count()


def node_count(page):
    return page.locator(".rg-node").count()


def click_link_path(page, a, b):
    ok = page.evaluate("""({a, b}) => {
      const hs = [...document.querySelectorAll('.rg-link-hit')];
      const l = hs.find((x) => {
        const s = x.getAttribute('data-src'), t = x.getAttribute('data-tgt');
        return (s === a && t === b) || (s === b && t === a);
      });
      if (!l) return false;
      l.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
      return true;
    }""", {"a": a, "b": b})
    page.wait_for_timeout(400)
    return ok


def set_slider(page, v):
    page.evaluate("""(v) => {
      const el = document.querySelector('#rg-ch');
      el.value = String(v);
      el.dispatchEvent(new Event('input', { bubbles: true }));
    }""", v)
    page.wait_for_timeout(400)


def main():
    httpd, base_url = base.start_server()
    state = ApiState()
    page_errors = []
    console_errors = []
    tmpdir = pathlib.Path(tempfile.mkdtemp(prefix="nf_rel_p3_"))

    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1,
                                  accept_downloads=True)
        ctx.add_init_script("window.__NF_API_BASE__ = %s;" % json.dumps(base_url))
        page = ctx.new_page()
        page.on("pageerror", lambda e: page_errors.append(str(e)))
        page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)

        def handle(route, request):
            path = urlparse(request.url).path
            if request.method == "POST" and path == "/setting/relation_overrides":
                status, data = state.handle_overrides_post(request.post_data_json or {})
                route.fulfill(status=status, content_type="application/json",
                              body=json.dumps(data, ensure_ascii=False))
                return
            if request.method == "POST" and path == "/setting/character":
                status, data = state.handle_character(request.post_data_json or {})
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
            r".*/(state|health|license|config/project|config/book_fields|setting/current|"
            r"setting/appearances|setting/versions|setting/relation_overrides|setting/character)$"),
            handle)

        page.goto(base_url + "/")
        base.open_relation_tab(page)

        print("\n[A] 新工具栏 + 箭头 + 关系名标签")
        check("时间轴存在（默认全部）",
              page.locator("#rg-ch").count() == 1
              and page.locator(".rg-ch-val").inner_text().strip() == "全部")
        check("搜索框 / 关系名开关 / 导出导入按钮都在",
              page.locator(".rg-search").count() == 1
              and page.locator(".rg-label-toggle").count() == 1
              and page.locator(".rg-export-svg").count() == 1
              and page.locator(".rg-export-png").count() == 1
              and page.locator(".rg-export-json").count() == 1
              and page.locator(".rg-import-json").count() == 1
              and page.locator("input.rg-file").count() == 1)
        check("默认只读：编辑专属按钮（加人/批量）未出现",
              page.locator(".rg-add-person").count() == 0
              and page.locator(".rg-bulk-toggle").count() == 0)
        markers = page.locator("svg.rg-svg defs marker").count()
        arrows = page.locator(".rg-link[marker-end]").count()
        arrow_src = page.evaluate("""() => [...document.querySelectorAll('.rg-link[marker-end]')]
            .map(x => [x.getAttribute('data-src'), x.getAttribute('data-tgt'),
                       x.getAttribute('marker-end')])""")
        check("8 个类型的箭头 marker；有向边（沈砚-老韩 师徒）画箭头、对称边不画",
              markers == 8 and arrows >= 1
              and any(set([a, b]) == {"沈砚", "老韩"} and "rg-arw-master" in (m or "")
                      for a, b, m in arrow_src), (markers, arrows, arrow_src[:4]))
        labels_visible = page.evaluate("""() => [...document.querySelectorAll('.rg-link-label')]
            .filter(x => getComputedStyle(x).display !== 'none').length""")
        check("关系名标签默认显示（非“其他”类型）", labels_visible >= 4, labels_visible)
        page.locator(".rg-label-toggle").click()
        page.wait_for_timeout(300)
        labels_off = page.evaluate("""() => [...document.querySelectorAll('.rg-link-label')]
            .filter(x => getComputedStyle(x).display !== 'none').length""")
        check("点“关系名”开关后标签全隐藏", labels_off == 0, labels_off)
        page.locator(".rg-label-toggle").click()
        page.wait_for_timeout(300)
        page.wait_for_timeout(2800)   # 等首启 toast 退场再截 overview
        base.card(page).screenshot(path=str(SHOT_DIR / "after-readonly-p3.png"))
        check("after-readonly-p3 截图生成", (SHOT_DIR / "after-readonly-p3.png").is_file())

        print("\n[B] 搜索定位（Ctrl+F）")
        page.keyboard.press("Control+f")
        page.wait_for_timeout(250)
        focused = page.evaluate("() => document.activeElement && document.activeElement.className || ''")
        check("Ctrl+F 把焦点给到搜索框", "rg-search" in focused, focused)
        page.fill(".rg-search", "沈砚")
        page.wait_for_timeout(250)
        check("出现搜索命中", page.locator(".rg-search-hit").count() >= 1)
        before_tf = page.evaluate("() => (document.querySelector('.rg-root') || {}).getAttribute"
                                  " && document.querySelector('.rg-root').getAttribute('transform') || ''")
        page.locator(".rg-search").press("Enter")
        page.wait_for_timeout(500)
        sel_name = page.evaluate("""() => {
          const g = document.querySelector('.rg-node.sel');
          return g ? (g.querySelector('.rg-label') || {}).textContent || '' : '';
        }""")
        after_tf = page.evaluate("() => (document.querySelector('.rg-root') || {}).getAttribute"
                                 " && document.querySelector('.rg-root').getAttribute('transform') || ''")
        check("回车选中沈砚并居中（视图变换变化）",
              sel_name == "沈砚" and after_tf != before_tf, (sel_name, before_tf, after_tf))
        click_blank(page)

        print("\n[C] 编辑：阵营着色 + 图例")
        page.locator(".rg-edit-toggle").click()
        page.wait_for_timeout(400)
        check("编辑模式出现加人 / 批量导入 / 撤销 / 保存",
              page.locator(".rg-add-person").count() == 1
              and page.locator(".rg-bulk-toggle").count() == 1
              and page.locator(".rg-undo").count() == 1
              and page.locator(".rg-save").count() == 1)
        check("点 沈砚 出现编辑面板与阵营输入", tap_node(page, "沈砚")
              and page.locator("#rg-group-input").count() == 1)
        page.fill("#rg-group-input", "主角团")
        page.locator("#rg-group-input").press("Enter")
        wait_saved(page)
        check("覆盖层 nodes 写入 沈砚→主角团",
              state.overrides["nodes"] == [{"name": "沈砚", "group": "主角团"}], state.overrides)
        fill = page.evaluate("""() => {
          const g = [...document.querySelectorAll('.rg-node')]
            .find(n => (n.querySelector('.rg-label') || {}).textContent === '沈砚');
          const c = g && g.querySelector('circle');
          return c ? c.style.fill : '';
        }""")
        expected_fill = hex_to_rgb(group_color("主角团"))
        check("节点圆按阵营色着色", fill == expected_fill, (fill, expected_fill))
        check("图例出现 阵营 / 主角团",
              page.locator(".rg-group-legend-item").count() == 1
              and "主角团" in page.locator(".rg-group-legend").inner_text())

        print("\n[D] 平行边 + 章节区间 + 时间轴筛选")
        click_blank(page)
        check("点关系线选中 沈砚-老韩", click_link_path(page, "沈砚", "老韩")
              and page.locator(".rg-link-editor").count() == 1)
        before_links = link_count(page)
        page.locator(".rg-add-parallel").click()
        wait_saved(page)
        check("“再加一条”生成 extra_links（x1）且图上多一条",
              len(state.overrides["extra_links"]) == 1
              and state.overrides["extra_links"][0]["id"] == "x1"
              and link_count(page) == before_links + 1,
              (state.overrides["extra_links"], before_links, link_count(page)))
        paths = page.evaluate("""() => [...document.querySelectorAll('.rg-link')]
            .filter(x => new Set([x.getAttribute('data-src'), x.getAttribute('data-tgt')])
              .size === 2 && ['沈砚','老韩'].every(n => [x.getAttribute('data-src'),
                x.getAttribute('data-tgt')].includes(n)))
            .map(x => x.getAttribute('d'))""")
        check("同一对多条线用不同弧线（d 不同）", len(paths) == 2 and paths[0] != paths[1], paths)
        check("选中新平行边时出现“删除这条关系”", page.locator(".rg-delete-link").count() == 1)
        page.fill("#rg-from-ch", "2")
        page.locator("#rg-from-ch").dispatch_event("change")
        page.fill("#rg-to-ch", "4")
        page.locator("#rg-to-ch").dispatch_event("change")
        wait_saved(page)
        ex = state.overrides["extra_links"][0]
        check("章节区间写入覆盖层（2-4）", ex.get("from_ch") == 2 and ex.get("to_ch") == 4, ex)
        set_slider(page, 3)
        check("时间轴第 3 章：该平行边可见 + 标签显示第 3 章",
              page.evaluate("""() => {
                const x = [...document.querySelectorAll('.rg-link')].find(e => e.getAttribute('data-key') === 'x:x1');
                return !!x && getComputedStyle(x).display !== 'none';
              }""") and page.locator(".rg-ch-val").inner_text().strip() == "第 3 章")
        set_slider(page, 5)
        check("时间轴第 5 章：该平行边隐藏",
              page.evaluate("""() => {
                const x = [...document.querySelectorAll('.rg-link')].find(e => e.getAttribute('data-key') === 'x:x1');
                return !!x && getComputedStyle(x).display === 'none';
              }"""))
        set_slider(page, 12)
        check("拉到底回到全部",
              page.locator(".rg-ch-val").inner_text().strip() == "全部"
              and page.evaluate("""() => {
                const x = [...document.querySelectorAll('.rg-link')].find(e => e.getAttribute('data-key') === 'x:x1');
                return !!x && getComputedStyle(x).display !== 'none';
              }"""))

        print("\n[E] 批量导入（补人）+ 改名 + 删人 + 加人")
        nodes_before = node_count(page)
        page.locator(".rg-bulk-toggle").click()
        page.wait_for_timeout(250)
        page.fill(".rg-bulk-text",
                  "云舟 --师徒--> 沈砚\n云舟 --朋友--> 林晚晴\n新人甲")
        page.locator(".rg-bulk-apply").click()
        page.wait_for_function("() => /已导入/.test((document.querySelector('.rg-bulk-msg') || {}).textContent || '')",
                               timeout=12000)
        page.wait_for_timeout(1200)
        names = [c.get("name") for c in state.setting["characters"]]
        check("批量导入自动把 云舟 / 新人甲 补进设定集",
              "云舟" in names and "新人甲" in names, names)
        check("批量导入写出 2 条关系、图上节点 +2",
              node_count(page) == nodes_before + 2
              and len(state.overrides["links"]) >= 2, (nodes_before, node_count(page)))
        page.locator(".rg-bulk-cancel").click() if page.locator(".rg-bulk-cancel").count() else None
        if page.locator(".rg-bulk").count():
            page.locator(".rg-bulk-toggle").click()
        page.wait_for_timeout(300)

        click_blank(page)
        check("点 云舟 选中", tap_node(page, "云舟"))
        page.fill("#rg-rename-input", "云舟2")
        page.locator(".rg-rename-btn").click()
        check("改名先出确认块（不直接改）", page.locator(".rg-rename-confirm").count() == 1
              and "云舟" in [c.get("name") for c in state.setting["characters"]])
        page.locator(".rg-rename-confirm-btn").click()
        page.wait_for_timeout(1200)
        check("确认后 云舟→云舟2：设定集与图上名字都变，选中新名",
              "云舟2" in [c.get("name") for c in state.setting["characters"]]
              and "云舟" not in [c.get("name") for c in state.setting["characters"]]
              and page.evaluate("""() => [...document.querySelectorAll('.rg-node .rg-label')]
                .some(x => x.textContent === '云舟2')""")
              and page.evaluate("""() => {
                const g = document.querySelector('.rg-node.sel');
                return g ? (g.querySelector('.rg-label') || {}).textContent : '';
              }""") == "云舟2")
        check("改名请求带上 expected_mtime / expected_overrides_mtime",
              state.char_ops and state.char_ops[-1].get("op") == "rename"
              and "expected_mtime" in state.char_ops[-1]
              and "expected_overrides_mtime" in state.char_ops[-1], state.char_ops[-1])

        click_blank(page)
        check("点 新人甲 选中", tap_node(page, "新人甲"))
        page.locator(".rg-delete-person").click()
        check("删人先出确认块 + 确认按钮未勾时禁用",
              page.locator(".rg-delete-confirm").count() == 1
              and page.locator(".rg-delete-confirm-btn").is_disabled())
        page.locator(".rg-confirm-check input").check()
        check("勾选后确认按钮可用", not page.locator(".rg-delete-confirm-btn").is_disabled())
        nodes_before_del = node_count(page)
        page.locator(".rg-delete-confirm-btn").click()
        page.wait_for_timeout(1200)
        check("确认删人：设定集移除 新人甲，图上少一个节点",
              "新人甲" not in [c.get("name") for c in state.setting["characters"]]
              and node_count(page) == nodes_before_del - 1)

        click_blank(page)
        check("点 locked 的 周决：删除按钮禁用",
              tap_node(page, "周决")
              and page.locator(".rg-delete-person").is_disabled())
        click_blank(page)

        page.locator(".rg-add-person").click()
        page.wait_for_timeout(200)
        check("“＋加人”弹出名字输入框", page.locator(".rg-name-pop").count() == 1)
        page.fill(".rg-name-input", "小满")
        page.locator(".rg-name-input").press("Enter")
        page.wait_for_timeout(1200)
        check("加人：小满 写进设定集并出现在图上",
              "小满" in [c.get("name") for c in state.setting["characters"]]
              and page.evaluate("""() => [...document.querySelectorAll('.rg-node .rg-label')]
                .some(x => x.textContent === '小满')"""))
        # 双击空白处打开加人框（Esc 关闭，不加）
        dbl_opened = page.evaluate("""() => {
          const svg = document.querySelector('svg.rg-svg');
          const r = svg.getBoundingClientRect();
          svg.dispatchEvent(new MouseEvent('dblclick', { bubbles: true, cancelable: true,
            clientX: r.left + 24, clientY: r.bottom - 24 }));
          return true;
        }""")
        page.wait_for_timeout(300)
        check("双击空白处打开加人框", dbl_opened and page.locator(".rg-name-pop").count() == 1)
        page.keyboard.press("Escape")
        page.wait_for_timeout(200)
        check("Esc 关闭加人框且没多出人物", page.locator(".rg-name-pop").count() == 0
              and "小满" in [c.get("name") for c in state.setting["characters"]])
        click_blank(page)
        check("点未入册的 无名氏 选中并出现补进设定集",
              tap_node(page, "无名氏") and page.locator(".rg-promote-ghost").count() == 1)
        ghost_before = page.locator(".rg-node.ghost").count()
        page.locator(".rg-promote-ghost").click()
        page.wait_for_timeout(1200)
        check("补进设定集：无名氏 成为正式角色、幽灵节点消失",
              "无名氏" in [c.get("name") for c in state.setting["characters"]]
              and ghost_before >= 1 and page.locator(".rg-node.ghost").count() == ghost_before - 1)

        print("\n[F] 导出 SVG / PNG / JSON")
        with page.expect_download(timeout=15000) as dl:
            page.locator(".rg-export-svg").click()
        d = dl.value
        svg_path = tmpdir / "out.svg"
        d.save_as(str(svg_path))
        content = svg_path.read_text(encoding="utf-8")
        check("导出 SVG：文件 .svg、含 svg 与节点、不含点击热区",
              d.suggested_filename.endswith(".svg") and "<svg" in content
              and "rg-node" in content and "rg-link-hit" not in content
              and "rg-link-label" in content and "\u0000" not in content,
              (d.suggested_filename, len(content)))
        with page.expect_download(timeout=20000) as dl:
            page.locator(".rg-export-png").click()
        d = dl.value
        png_path = tmpdir / "out.png"
        d.save_as(str(png_path))
        raw = png_path.read_bytes()
        check("导出 PNG：PNG 魔数 + 有像素",
              d.suggested_filename.endswith(".png") and raw[:8] == b"\x89PNG\r\n\x1a\n"
              and len(raw) > 5000, (d.suggested_filename, len(raw)))
        with page.expect_download(timeout=15000) as dl:
            page.locator(".rg-export-json").click()
        d = dl.value
        jpath = tmpdir / "out.json"
        d.save_as(str(jpath))
        data = json.loads(jpath.read_text(encoding="utf-8"))
        check("导出 JSON：version 2 / character-relations / 节点与图上一致 / maxChapter 12",
              d.suggested_filename == "relations.json"
              and data.get("version") == 2 and data.get("kind") == "character-relations"
              and data.get("meta", {}).get("maxChapter") == 12
              and len(data.get("nodes", [])) == node_count(page)
              and len(data.get("links", [])) == link_count(page)
              and any(l.get("extra") for l in data.get("links", [])),
              (d.suggested_filename, len(data.get("nodes", [])), len(data.get("links", []))))

        print("\n[G] 导入原型 JSON（补人 + 阵营 + 平行边）")
        proto = {
            "version": 2, "kind": "character-relations", "meta": {"title": "测试"},
            "nodes": [
                {"id": "n1", "name": "沈砚", "group": "主角团"},
                {"id": "n2", "name": "新客", "group": "过客"},
            ],
            "links": [
                {"source": "n1", "target": "n2", "type": "friend", "label": "",
                 "strength": 80, "from": 2, "to": 6},
                {"source": "n2", "target": "n1", "type": "mentor", "label": "",
                 "strength": 40, "from": 1, "to": 3},
            ],
        }
        proto_path = tmpdir / "proto.json"
        proto_path.write_text(json.dumps(proto, ensure_ascii=False), encoding="utf-8")
        page.locator("input.rg-file").set_input_files(str(proto_path))
        page.wait_for_timeout(400)
        check("选 JSON 后先出预览（不直接写）",
              page.locator(".rg-import-preview").count() == 1
              and "新客" not in [c.get("name") for c in state.setting["characters"]])
        nodes_before_import = node_count(page)
        page.locator(".rg-import-apply").click()
        page.wait_for_timeout(1800)
        check("确认导入：新客 补进设定集，节点 +1",
              "新客" in [c.get("name") for c in state.setting["characters"]]
              and node_count(page) == nodes_before_import + 1)
        ov = state.overrides
        nodes_ov = {n["name"]: n["group"] for n in ov.get("nodes", [])}
        link_xk = next((e for e in ov.get("links", []) if {e.get("source"), e.get("target")}
                        == {"沈砚", "新客"}), None)
        extra_xk = [e for e in ov.get("extra_links", [])
                    if {e.get("source"), e.get("target")} == {"沈砚", "新客"}]
        check("导入写入阵营（主角团/过客）+ 主覆盖（ally 80 章 2-6）+ 平行边（master 40）",
              nodes_ov.get("沈砚") == "主角团" and nodes_ov.get("新客") == "过客"
              and link_xk and link_xk.get("type") == "ally"
              and link_xk.get("strength") == 80
              and link_xk.get("from_ch") == 2 and link_xk.get("to_ch") == 6
              and len(extra_xk) == 1 and extra_xk[0].get("type") == "master"
              and extra_xk[0].get("strength") == 40,
              (nodes_ov, link_xk, extra_xk))
        check("导入后图例多出 过客 阵营",
              page.locator(".rg-group-legend").count() == 1
              and "过客" in page.locator(".rg-group-legend").inner_text())

        print("\n[H] 密集模式 + 截图 + 点击高度 + JS 错误")
        # 批量只写名字，把节点数拉到 >24 → 密集模式
        page.locator(".rg-bulk-toggle").click()
        page.wait_for_timeout(200)
        many = "\n".join("路人%02d" % i for i in range(1, 16))
        page.fill(".rg-bulk-text", many)
        page.locator(".rg-bulk-apply").click()
        page.wait_for_function("() => document.querySelectorAll('.rg-node').length > 24",
                               timeout=15000)
        page.wait_for_timeout(800)
        check("节点 >24 自动进入密集模式（rg-dense）",
              page.locator(".rg-wrap.rg-dense").count() == 1
              and page.locator(".rg-node").count() > 24, page.locator(".rg-node").count())
        dense_label_display = page.evaluate("""() => {
          const g = [...document.querySelectorAll('.rg-node')].find(n => !n.classList.contains('sel'));
          const t = g && g.querySelector('.rg-label');
          return t ? getComputedStyle(t).display : '';
        }""")
        check("密集模式下非选中节点标签收起", dense_label_display == "none", dense_label_display)
        page.wait_for_timeout(400)
        base.card(page).screenshot(path=str(SHOT_DIR / "after-edit-bulk-import.png"))
        check("after-edit-bulk-import 截图生成",
              (SHOT_DIR / "after-edit-bulk-import.png").is_file())

        heights = page.evaluate("""() => {
          const h = (sel) => [...document.querySelectorAll(sel)]
            .map((e) => Math.round(e.getBoundingClientRect().height));
          return {
            edit: h('.rg-edit-toggle'), add: h('.rg-add-person'), bulk: h('.rg-bulk-toggle'),
            search: h('.rg-search'), label: h('.rg-label-toggle'), svg: h('.rg-export-svg'),
            type: h('.rg-type-btn'), save: h('.rg-save'), undo: h('.rg-undo'),
          };
        }""")
        flat = [x for arr in heights.values() for x in arr]
        check("关键按钮/输入高度均 ≥28", flat and min(flat) >= 28, heights)
        check("无未捕获 JS 错误", not page_errors, page_errors[:5])
        clean = [e for e in console_errors if "Failed to load resource" not in e and "404" not in e]
        check("无行为型 console error", not clean, clean[:5])

        browser.close()
    httpd.shutdown()
    shutil.rmtree(tmpdir, ignore_errors=True)
    print("\n" + "=" * 64)
    print("合计: %d 通过 / %d 失败" % (len(PASS), len(FAIL)))
    if FAIL:
        print("失败项: " + "、".join(FAIL))
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
