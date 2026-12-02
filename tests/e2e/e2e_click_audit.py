# -*- coding: utf-8 -*-
"""界面点击验证：对每个页签里的**安全按钮**真点一遍，看会不会炸。

作者 2026-12-02：“界面上每一个按钮每一个窗口都检查过了”。
上一步（e2e_full_audit）只清点不点击 —— 那能发现"按钮不存在/没文案"，
但发现不了"点了报错/点了白屏"。

这一步补上点击：
  · 只点**安全**按钮（不含删除/清空/重跑/审批/生成这样的破坏性动作）
  · 每次点击后检查：页面是否还活着（有 #app）、有无 pageerror、是否白屏
  · 点完立刻切回原页签，避免状态漂移

    python tests/e2e/e2e_click_audit.py [--real]
"""
from __future__ import annotations

import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "Temp" / "gui_verify" / "click_audit"
OUT.mkdir(parents=True, exist_ok=True)
SITE = (os.environ.get("NF_E2E_SITE") or "http://127.0.0.1:8091").rstrip("/")

TABS = [
    ("pipeline", "流水线"), ("chapters", "章节"), ("materials", "素材"),
    ("story", "设定"), ("outline", "大纲"), ("outline_chapters", "分章"),
    ("discuss_book", "写作讨论"),
    ("review", "审稿"), ("refine", "精修"), ("sandbox", "改稿审核"),
    ("proofread", "校对"), ("style", "文风"),
    ("cost", "成本"), ("inbox", "收件箱"), ("project", "项目"),
    ("settings", "设置"), ("export", "导出"),
]

#: 文案含这些词 = 破坏性 / 花钱 / 不可逆 → **不点**
DANGER = (
    "删除", "清空", "重置", "归档", "恢复出厂", "覆盖", "重跑", "重写", "全自动",
    "开始", "运行", "生成", "采用", "批准", "驳回", "通过", "拒绝", "提交",
    "保存", "清理", "移除", "停用", "退出", "关闭", "新建", "导入", "导出",
    "试写", "补数", "成品", "打开", "复制", "下载",
)

#: 这些是安全的（导航 / 视图切换 / 展开收起 / 刷新）
SAFE_HINT = (
    "刷新", "重新探测", "编辑", "阅读", "侧栏", "展开", "收起", "更多",
    "上一章", "下一章", "回到列表", "看", "切换", "列表", "画布", "依据栏",
)


def _dismiss_overlays(page):
    """关掉点击后可能出现的抽屉/弹窗/遮罩，让后续点击还能点下去。

    只关**能安全关掉**的：找 close 类按钮、按 ESC、点遮罩空白处。
    刻意不关的是“项目初始化向导”—— 那个关了会导致工作区状态不一致，
    遇到它就直接按 ESC + 记录，让审计跑完（它的存在本身会被记进报告）。
    """
    try:
        # 1) 找可见的关闭按钮（✕ / 关闭 / 取消，但**不点**“取消”以外有副作用的）
        for sel in ("button[title*='关闭']", "button:has-text('✕')",
                    ".drawer-head button:has-text('关闭')",
                    ".drawer-mask button:has-text('关闭')"):
            b = page.locator(sel)
            if b.count() and b.first.is_visible():
                try:
                    b.first.click(timeout=1500)
                    page.wait_for_timeout(200)
                except Exception:                               # noqa: BLE001
                    pass
        # 2) 还有遮罩就按 ESC（多数抽屉支持）
        if page.locator(".drawer-mask").count():
            page.keyboard.press("Escape")
            page.wait_for_timeout(250)
        # 3) 点遮罩空白处（@click.self 会关掉）
        if page.locator(".drawer-mask").count():
            try:
                page.locator(".drawer-mask").first.click(
                    position={"x": 5, "y": 5}, timeout=1200)
                page.wait_for_timeout(200)
            except Exception:                                   # noqa: BLE001
                pass
    except Exception:                                           # noqa: BLE001
        pass


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def build_scratch():
    d = Path(tempfile.mkdtemp(prefix="nf_click_"))
    for sub in ("config", "data/setting", "data/spec", "data/state",
                "data/outline/chapters", "data/chapters/raw",
                "data/discuss/book", "materials/raw", "materials/facts",
                "data/judge", "data/review", "logs"):
        (d / sub).mkdir(parents=True, exist_ok=True)
    (d / "config" / "project.yaml").write_text(
        "book:\n"
        '  name: "点击审计书"\n'
        '  genre: "历史"\n'
        "  chapters: 3\n"
        '  language: "zh-CN"\n', encoding="utf-8")
    (d / "config" / "system.yaml").write_text("{}\n", encoding="utf-8")
    for n in (1, 2, 3):
        (d / "data" / "outline" / "chapters" / ("%02d.md" % n)).write_text(
            "# 第 %d 章\n\n## 本章要点\n\n- 推进一件事\n" % n, encoding="utf-8")
    return d


COLLECT = r"""() => {
  const norm = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const out = [];
  const els = [...document.querySelectorAll('button, [role=button], summary')];
  els.forEach((el, i) => {
    const r = el.getBoundingClientRect();
    const st = getComputedStyle(el);
    const visible = r.width > 1 && r.height > 1 && st.display !== 'none'
                    && st.visibility !== 'hidden';
    if (!visible) return;
    out.push({
      idx: i,
      text: norm(el.innerText || el.value || el.getAttribute('title')
                 || el.getAttribute('aria-label') || '').slice(0, 40),
      disabled: !!el.disabled,
    });
  });
  return out;
}"""


def main():
    use_real = "--real" in sys.argv
    scratch = Path("C:/Users/muyu/AppData/Roaming/绒花墨坊/workspace") if use_real else build_scratch()
    port = free_port()
    token = "click-token"
    env = dict(os.environ, NF_GUI_TOKEN=token, NF_LICENSE_ACK="1",
               PYTHONIOENCODING="utf-8")
    srv = subprocess.Popen(
        [str(ROOT / ".venv" / "Scripts" / "python.exe"),
         str(ROOT / "scripts" / "nf_api.py"),
         "--port", str(port), "--root", str(scratch)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
    api = "http://127.0.0.1:%d" % port
    try:
        for _ in range(60):
            try:
                urllib.request.urlopen(api + "/health", timeout=2).read()
                break
            except Exception:                                   # noqa: BLE001
                time.sleep(0.5)
        else:
            print("[SKIP] 后端起不来")
            return 2
        print("后端 %s  root=%s" % (api, scratch))
        print("模式：%s\n" % ("真实工作区（只点安全按钮）" if use_real else "临时工作区"))

        from playwright.sync_api import sync_playwright

        clicked, skipped, broke = [], [], []

        with sync_playwright() as pw:
            browser = pw.chromium.launch(args=["--disable-gpu"])
            ctx = browser.new_context(viewport={"width": 1440, "height": 940})
            ctx.add_init_script("window.__NF_API_BASE__ = %s;" % json.dumps(api))
            ctx.add_init_script(
                "window.mofangAPI = new Proxy({ getGuiToken: async () => %s },"
                " { get: (t, k) => t[k] || (async () => ({ ok: false })) });"
                % json.dumps(token))
            page = ctx.new_page()
            errs = []
            page.on("pageerror", lambda e: errs.append(str(e)[:160]))

            page.goto(SITE, wait_until="domcontentloaded")
            page.wait_for_timeout(3000)

            for tid, label in TABS:
                print("=" * 66)
                print("  %s" % label)
                nav = page.locator(".tabs button", has_text=label)
                if nav.count() == 0:
                    more = page.locator(".tabs button.tab-drawer", has_text="更多")
                    if more.count():
                        more.first.click()
                        page.wait_for_timeout(300)
                        nav = page.locator(".nav-more-group button", has_text=label)
                if nav.count() == 0:
                    print("    [!] 找不到页签")
                    continue
                # 切页签前先收拾现场（上一轮末尾可能留了遮罩）
                _dismiss_overlays(page)
                nav.first.click(timeout=5000)
                page.wait_for_timeout(1200)
                items = page.evaluate(COLLECT)
                # 只挑安全的：不在 DANGER 里，或明确在 SAFE_HINT 里
                picks = []
                for it in items:
                    t = it["text"]
                    if it["disabled"] or not t:
                        skipped.append({"tab": label, "text": t, "why": "禁用/无文案"})
                        continue
                    if any(d in t for d in DANGER) and not any(s in t for s in SAFE_HINT):
                        skipped.append({"tab": label, "text": t, "why": "破坏性"})
                        continue
                    picks.append(it)

                print("    可点 %d 个（安全 %d / 跳过 %d）"
                      % (len(items), len(picks), len(items) - len(picks)))

                tab_clicked = 0
                for it in picks[:12]:          # 每页最多点 12 个，避免状态漂移太远
                    before_err = len(errs)
                    try:
                        # 按文案重新定位（避免用过期索引）
                        loc = page.locator("button, [role=button], summary") \
                            .filter(has_text=it["text"]).first
                        if loc.count() == 0:
                            continue
                        loc.click(timeout=3000)
                        page.wait_for_timeout(450)
                        alive = page.locator("#app").count() > 0
                        blank = page.evaluate(
                            "() => (document.querySelector('#app') || {}).innerText "
                            "? document.querySelector('#app').innerText.trim().length : 0")
                        new_err = errs[before_err:]
                        if not alive or blank < 30 or new_err:
                            broke.append({"tab": label, "text": it["text"],
                                          "alive": alive, "text_len": blank,
                                          "err": new_err[:2]})
                            print("    × 【%s】alive=%s len=%s %s"
                                  % (it["text"][:20], alive, blank,
                                     (new_err[0][:60] if new_err else "")))
                        else:
                            print("    ✓ %s" % it["text"][:36])
                        clicked.append({"tab": label, "text": it["text"], "ok": True})
                        tab_clicked += 1
                    except Exception as e:                      # noqa: BLE001
                        broke.append({"tab": label, "text": it["text"],
                                      "err": [type(e).__name__ + ": " + str(e)[:100]]})
                        print("    × 【%s】点了就异常：%s"
                              % (it["text"][:20], str(e)[:80]))
                    finally:
                        # ⚠️ 点完必须**收拾现场**（2026-12-02 实测踩到）：
                        # 有些按钮点下去会开抽屉/弹窗（新建项目、素材详情、日志…），
                        # 遮罩一出现，后面所有点击都会撞 `#app intercepts pointer
                        # events` 而 30 秒超时 —— 审计会死在中途，一个结果都留不下。
                        # 这不是产品 bug（弹窗本来就该挡住点击），是审计脚本没收拾。
                        _dismiss_overlays(page)

                # 点完回到这个页签（后面按钮可能把它切走了）
                if tab_clicked:
                    nav2 = page.locator(".tabs button", has_text=label)
                    if nav2.count():
                        try:
                            nav2.first.click(timeout=2000)
                            page.wait_for_timeout(400)
                        except Exception:                       # noqa: BLE001
                            pass

            shot = OUT / ("click_%s.png" % ("real" if use_real else "temp"))
            page.screenshot(path=str(shot))
            browser.close()

        print("\n" + "=" * 66)
        print("  点击审计汇总")
        print("=" * 66)
        print("真点了：%d 个" % len(clicked))
        print("跳过（破坏性/禁用）：%d 个" % len(skipped))
        print("出问题：%d 个" % len(broke))
        if broke:
            print("\n出问题的：")
            for b in broke[:20]:
                print("  [%s] %s → %s" % (b["tab"], b["text"][:30],
                                          b.get("err") or b.get("text_len")))
        print("\n截图：%s" % shot)
        (OUT / "report.json").write_text(json.dumps(
            {"clicked": clicked, "skipped": skipped, "broke": broke},
            ensure_ascii=False, indent=1), encoding="utf-8")
        return 0 if not broke else 1
    finally:
        try:
            srv.terminate()
            srv.wait(timeout=8)
        except Exception:                                       # noqa: BLE001
            try:
                srv.kill()
            except Exception:                                   # noqa: BLE001
                pass
        if not use_real:
            shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ImportError as e:
        print(f"[SKIP] 缺依赖：{e}")
        raise SystemExit(2)
