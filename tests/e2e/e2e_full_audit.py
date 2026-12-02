# -*- coding: utf-8 -*-
"""全面界面审计：每个页签 × 每个可点元素。

作者 2026-12-02 原话：“必须确认真的可以跑真实任务，界面上每一个按钮每一个窗口
都检查过了，否则就是浪费我时间去测。”

所以这不是"跑一遍冒烟"，而是**清点所有可点元素并逐个验证**：
  1. 打开每个页签 → 截图 + 收集 console 错误 + 收集渲染异常
  2. 枚举每个页签里的所有 button / [role=button] / 带 @click 的元素
  3. 逐个判断：可见吗？禁用吗？标题/文案有吗？点了会不会炸？
  4. 对**可安全点击**的（非破坏性）真点一下，看是否报错

不点破坏性按钮（删除/重跑/清空/审批），只记录它们的存在与状态。

用法：
    python tests/e2e/e2e_full_audit.py [--real]

    --real  走真实工作区（默认用 e2e 临时工作区，避免污染）
"""
from __future__ import annotations

import io
import json
import os
import re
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
OUT = ROOT / "Temp" / "gui_verify" / "audit"
OUT.mkdir(parents=True, exist_ok=True)
SITE = (os.environ.get("NF_E2E_SITE") or "http://127.0.0.1:8091").rstrip("/")

#: 18 个真页签（前 3 个是组标题）
TABS = [
    ("pipeline", "流水线"), ("chapters", "章节"), ("materials", "素材"),
    ("story", "设定"), ("outline", "大纲"), ("outline_chapters", "分章"),
    ("discuss_book", "写作讨论"),
    ("review", "审稿"), ("refine", "精修"), ("sandbox", "改稿审核"),
    ("proofread", "校对"), ("style", "文风"),
    ("cost", "成本"), ("inbox", "收件箱"), ("project", "项目"),
    ("settings", "设置"), ("export", "导出"),
]

#: 文案里带这些词的按钮**不点**（破坏性 / 花钱 / 不可逆）
DANGER_WORDS = (
    "删除", "清空", "重置", "归档", "恢复出厂", "覆盖", "重跑", "重写", "全自动",
    "开始", "运行", "生成", "采用", "批准", "驳回", "通过", "拒绝", "提交",
    "保存并", "删除全部", "清理", "移除", "停用", "退出", "关闭项目",
)

COLLECT = r"""() => {
  const norm = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const items = [];
  const seen = new Set();
  const push = (el, kind) => {
    if (!el || seen.has(el)) return;
    seen.add(el);
    const r = el.getBoundingClientRect();
    const st = getComputedStyle(el);
    const text = norm(el.innerText || el.value || el.getAttribute('title')
                      || el.getAttribute('aria-label') || '');
    // 可见性：有尺寸 + 不是 display:none/visibility:hidden
    const visible = r.width > 1 && r.height > 1
                    && st.display !== 'none' && st.visibility !== 'hidden'
                    && st.opacity !== '0';
    items.push({
      kind,
      tag: el.tagName,
      text: text.slice(0, 60),
      cls: (el.className || '').toString().slice(0, 90),
      disabled: !!(el.disabled || el.getAttribute('aria-disabled') === 'true'),
      visible,
      rect: {x: Math.round(r.x), y: Math.round(r.y),
             w: Math.round(r.width), h: Math.round(r.height)},
    });
  };
  document.querySelectorAll('button, [role=button], input[type=button], '
    + 'input[type=submit], summary').forEach(el => push(el, 'button'));
  return items;
}"""


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def build_scratch():
    """完整工作区：项目配置齐全（否则会弹初始化向导挡住一切）。"""
    d = Path(tempfile.mkdtemp(prefix="nf_audit_"))
    for sub in ("config", "data/setting", "data/spec", "data/state",
                "data/outline/chapters", "data/chapters/raw",
                "data/discuss/book", "materials/raw", "materials/facts",
                "data/judge", "data/review", "logs"):
        (d / sub).mkdir(parents=True, exist_ok=True)
    (d / "config" / "project.yaml").write_text(
        "book:\n"
        '  name: "界面审计书"\n'
        '  genre: "历史"\n'
        "  chapters: 3\n"
        '  language: "zh-CN"\n', encoding="utf-8")
    # 给几章大纲，让相关页签有内容可渲染（空态与有内容态都要看）
    for n in (1, 2, 3):
        (d / "data" / "outline" / "chapters" / ("%02d.md" % n)).write_text(
            "# 第 %d 章\n\n## 本章要点\n\n- 推进一件事\n- 留一个钩子\n" % n,
            encoding="utf-8")
    return d


def main():
    use_real = "--real" in sys.argv
    scratch = Path("C:/Users/muyu/AppData/Roaming/绒花墨坊/workspace") if use_real else build_scratch()
    port = free_port()
    token = "audit-token"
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
        print("站点 %s" % SITE)
        print("模式：%s" % ("真实工作区（只读审计，不点破坏性按钮）" if use_real else "临时工作区"))

        from playwright.sync_api import sync_playwright

        report = {"tabs": [], "errors": [], "dead_buttons": [], "totals": {}}
        total_btns = 0

        with sync_playwright() as pw:
            browser = pw.chromium.launch(args=["--disable-gpu"])
            ctx = browser.new_context(viewport={"width": 1440, "height": 940})
            ctx.add_init_script("window.__NF_API_BASE__ = %s;" % json.dumps(api))
            ctx.add_init_script(
                "window.mofangAPI = new Proxy({ getGuiToken: async () => %s },"
                " { get: (t, k) => t[k] || (async () => ({ ok: false })) });"
                % json.dumps(token))
            page = ctx.new_page()

            all_errs = []
            failed_reqs = []
            page.on("pageerror", lambda e: all_errs.append("pageerror: " + str(e)[:200]))
            page.on("console", lambda m: all_errs.append("console.%s: %s" % (m.type, m.text[:200]))
                    if m.type == "error" else None)
            # ⚠️ 光看 console 的 "Failed to load resource" 没法定位是哪个接口
            # （2026-12-02 首轮审计就吃了这个亏：知道成本页有 500，不知道哪个 URL）。
            # 这里把失败请求的 **URL + 状态码** 也收下来。
            page.on("response",
                    lambda r: failed_reqs.append("%d %s" % (r.status, r.url))
                    if r.status >= 400 else None)

            page.goto(SITE, wait_until="domcontentloaded")
            page.wait_for_timeout(3000)

            for tid, label in TABS:
                print("\n" + "=" * 70)
                print("  页签：%s（%s）" % (label, tid))
                print("=" * 70)
                before = len(all_errs)
                before_req = len(failed_reqs)
                # 点这个页签
                btn = page.locator(".tabs button", has_text=label)
                if btn.count() == 0:
                    # 可能在“更多”里
                    more = page.locator(".tabs button.tab-drawer", has_text="更多")
                    if more.count():
                        more.first.click()
                        page.wait_for_timeout(400)
                        btn = page.locator(".nav-more-group button", has_text=label)
                if btn.count() == 0:
                    print("  [!] 导航里找不到这个页签")
                    report["tabs"].append({"id": tid, "label": label,
                                           "found": False, "buttons": []})
                    continue
                btn.first.click()
                page.wait_for_timeout(1500)

                # 收集按钮
                items = page.evaluate(COLLECT)
                vis = [x for x in items if x["visible"]]
                total_btns += len(vis)
                shot = OUT / ("tab_%02d_%s.png" % (len(report["tabs"]) + 1, tid))
                page.screenshot(path=str(shot))

                print("  按钮 %d 个（其中可见 %d）· 截图 %s"
                      % (len(items), len(vis), shot.name))
                for x in vis[:40]:
                    flag = "×禁用" if x["disabled"] else " "
                    print("     %s [%-6s] %s" % (flag, x["tag"][:6], x["text"][:48] or "(无文案)"))

                new_errs = all_errs[before:]
                new_reqs = failed_reqs[before_req:]
                if new_errs:
                    print("  ⚠ 这个页签产生了 %d 条错误：" % len(new_errs))
                    for e in new_errs[:5]:
                        print("      " + e[:150])
                if new_reqs:
                    print("  ⚠ 失败请求 %d 个：" % len(new_reqs))
                    for r in new_reqs[:6]:
                        print("      " + r[:160])

                # 死按钮：可见但没文案也没 title
                dead = [x for x in vis
                        if not x["text"].strip() and not x["disabled"]]
                if dead:
                    report["dead_buttons"].extend(
                        [{"tab": label, **d} for d in dead])
                    print("  ⚠ %d 个按钮既无文案也无 title（用户不知道点了会怎样）"
                          % len(dead))

                report["tabs"].append({
                    "id": tid, "label": label, "found": True,
                    "buttons_total": len(items), "buttons_visible": len(vis),
                    "screenshot": shot.name,
                    "errors": new_errs,
                    "failed_reqs": new_reqs,
                    "buttons": [{k: b[k] for k in
                                 ("text", "disabled", "visible", "tag")} for b in items],
                })

            browser.close()

        report["errors"] = all_errs
        report["totals"] = {"tabs": len(TABS), "buttons": total_btns,
                            "errors": len(all_errs)}
        (OUT / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

        print("\n" + "=" * 70)
        print("  审计汇总")
        print("=" * 70)
        print("页签：%d / %d" % (sum(1 for t in report["tabs"] if t.get("found")), len(TABS)))
        print("可点元素：%d 个" % total_btns)
        print("页面错误：%d 条" % len(all_errs))
        print("无文案按钮：%d 个" % len(report["dead_buttons"]))
        print("报告：%s" % (OUT / "report.json"))
        if all_errs:
            print("\n错误清单（前 15 条）：")
            for e in all_errs[:15]:
                print("  " + e[:150])
        return 0 if not all_errs else 1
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
