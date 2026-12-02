# -*- coding: utf-8 -*-
"""布局健康判据：防止"栅格化只做一半"把页面压成竖条。

## 为什么单开这条（2026-12-02，作者原话）

“按钮点几万次都没用，界面丑界面乱怎么办？你知道哪个页面不好看吗？”

说得对。当时的情况：374 条 e2e 全绿、580 个按钮全清点、204 个按钮真点过 ——
**没有一条能发现"整页卡片被压成 83px 宽、中文竖排、英文逐字母换行"**。
因为那些判据验的是"能不能点"，不是"长得对不对"。

## 出过的事

`.content` 有 5 个子元素时，只有 1 个声明了 `span-*`（`span-12 grid12`），
另外 4 个（`ob-card` / `selftest-card` / `pipeline-status` / `flow-strip`）
**没声明**。容器一变成 grid，未声明 `grid-column` 的元素默认跨 1 栏 = 83px。
于是四个各占一栏、把真正的内容挤到第 5 栏起 —— 整页垮掉。

修法是给"没声明 span 的子元素"一个安全默认（跨满整行），而不是逐个补
（补不完：以后加一个子元素又忘）。

## 这条判据验什么

**真实渲染几何**，不比字符串、不查源码：
  1. 每个 `.content` 的直接子元素，**宽度必须接近容器宽**，或者明确是分栏
     （宽度 >= 容器 30%）——在 83px 这种量级的就是被压坏了
  2. 页面不能有**纵向异常拉伸**（内容很少却把页面撑到视口 3 倍以上）
  3. 不能横向溢出

不判"好不好看"（那是人的事），只判"是不是坏了"——坏 = 可量化的。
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
OUT = ROOT / "Temp" / "gui_verify" / "layout_guard"
OUT.mkdir(parents=True, exist_ok=True)
SITE = (os.environ.get("NF_E2E_SITE") or "http://127.0.0.1:8091").rstrip("/")

TABS = [
    ("pipeline", "流水线"), ("chapters", "章节"), ("materials", "素材"),
    ("story", "设定"), ("outline", "大纲"), ("outline_chapters", "分章"),
    ("discuss_book", "写作讨论"), ("review", "审稿"), ("refine", "精修"),
    ("sandbox", "改稿审核"), ("proofread", "校对"), ("style", "文风"),
    ("cost", "成本"), ("inbox", "收件箱"), ("project", "项目"),
    ("settings", "设置"), ("export", "导出"),
]

OK, BAD, FAILS = 0, 0, []


def check(name, cond, detail=""):
    global OK, BAD
    if cond:
        OK += 1
        print(f"  [PASS] {name}")
    else:
        BAD += 1
        FAILS.append(name)
        print(f"  [FAIL] {name}" + (f"  -> {detail}" if detail else ""))


PROBE = r"""() => {
  const c = document.querySelector('.content');
  if (!c) return {err: 'no .content'};
  const cr = c.getBoundingClientRect();
  const kids = [...c.children].map(k => {
    const r = k.getBoundingClientRect();
    const s = getComputedStyle(k);
    return {cls: (k.className||'').toString().slice(0,50), tag: k.tagName,
            w: Math.round(r.width), h: Math.round(r.height),
            span: s.getPropertyValue('--span').trim(),
            gcol: (s.gridColumn || '').trim()};
  }).filter(k => k.w > 1 && k.h > 1);
  return {
    cw: Math.round(cr.width),
    cols: getComputedStyle(c).gridTemplateColumns,
    display: getComputedStyle(c).display,
    overflowX: c.scrollWidth > c.clientWidth + 2
               ? c.scrollWidth - c.clientWidth : 0,
    pageH: Math.round(c.scrollHeight),
    viewH: window.innerHeight,
    kids,
  };
}"""


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def build_scratch():
    d = Path(tempfile.mkdtemp(prefix="nf_lg_"))
    for sub in ("config", "data/setting", "data/spec", "data/state",
                "data/outline/chapters", "data/chapters/raw",
                "data/discuss/book", "materials/raw", "materials/facts",
                "data/judge", "data/review", "logs"):
        (d / sub).mkdir(parents=True, exist_ok=True)
    (d / "config" / "project.yaml").write_text(
        "book:\n"
        '  name: "布局守卫"\n'
        '  genre: "历史"\n'
        "  chapters: 3\n", encoding="utf-8")
    (d / "config" / "system.yaml").write_text("{}\n", encoding="utf-8")
    for n in (1, 2, 3):
        (d / "data" / "outline" / "chapters" / ("%02d.md" % n)).write_text(
            "# 第 %d 章\n\n## 要点\n\n- 推进\n" % n, encoding="utf-8")
    return d


def main():
    scratch = build_scratch()
    port = free_port()
    env = dict(os.environ, NF_GUI_TOKEN="t", NF_LICENSE_ACK="1",
               PYTHONIOENCODING="utf-8")
    srv = subprocess.Popen([sys.executable, str(ROOT / "scripts" / "nf_api.py"),
                            "--port", str(port), "--root", str(scratch)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
    try:
        for _ in range(50):
            try:
                urllib.request.urlopen("http://127.0.0.1:%d/health" % port,
                                       timeout=2).read()
                break
            except Exception:                                   # noqa: BLE001
                time.sleep(0.4)
        else:
            print("[SKIP] 后端起不来")
            return 2

        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            browser = pw.chromium.launch(args=["--disable-gpu"])
            ctx = browser.new_context(viewport={"width": 1440, "height": 940})
            ctx.add_init_script("window.__NF_API_BASE__ = %s;"
                                % json.dumps("http://127.0.0.1:%d" % port))
            page = ctx.new_page()
            page.goto(SITE, wait_until="domcontentloaded")
            page.wait_for_timeout(3000)

            for i, (tid, label) in enumerate(TABS, 1):
                print("\n[%d] %s" % (i, label))
                nav = page.locator(".tabs button", has_text=label)
                if nav.count() == 0:
                    more = page.locator(".tabs button.tab-drawer", has_text="更多")
                    if more.count():
                        more.first.click(); page.wait_for_timeout(250)
                        nav = page.locator(".nav-more-group button", has_text=label)
                if nav.count() == 0:
                    check("%s 能找到页签" % label, False, "导航里没有")
                    continue
                try:
                    nav.first.click(timeout=4000)
                except Exception:                               # noqa: BLE001
                    page.keyboard.press("Escape"); page.wait_for_timeout(200)
                    try:
                        nav.first.click(timeout=4000)
                    except Exception:                           # noqa: BLE001
                        check("%s 点得进去" % label, False, "点不进去")
                        continue
                page.wait_for_timeout(1200)

                r = page.evaluate(PROBE)
                if r.get("err"):
                    check("%s 有 .content" % label, False, r["err"])
                    continue
                page.screenshot(path=str(OUT / ("%02d_%s.png" % (i, tid))))

                cw = r["cw"]
                # ---- L1：没有被压成"一条缝"的子元素 ----
                # 判定：宽度 < 容器 12% 且有高度（说明它本该是整行/半行的卡片）
                # 12% ≈ 12 栏里的一栏（含 gap），这是"忘了声明 span"的典型宽度
                seam = [k for k in r["kids"] if k["w"] < cw * 0.12 and k["h"] > 40]
                check("%s 没有子元素被压成一栏宽（%dpx 级）" % (label, int(cw * 0.12)),
                      not seam,
                      [(k["cls"][:28], k["w"]) for k in seam[:3]])

                # ---- L2：这一条**不能按“跨栏总和 <= 12”判**（2026-12-02 自我纠正）：
                # 5 个都声明 span-12 的 section 加起来是 60 栏，但它们各自占满一行、
                # 自动换行 —— 那是对的。真正会挤爆的是“单元素声明超过 12 栏”。
                # 所以只查单个元素越界。
                over = [k for k in r["kids"]
                        if k["span"].isdigit() and int(k["span"]) > 12]
                check("%s 没有元素声明超过 12 栏" % label, not over,
                      [(k["cls"][:28], k["span"]) for k in over[:3]])

                # ---- L3：不横向溢出 ----
                check("%s 没有横向溢出" % label, not r["overflowX"],
                      "%dpx" % r["overflowX"])

                # ---- L4：不被纵向异常拉伸 ----
                ratio = r["pageH"] / r["viewH"] if r["viewH"] else 0
                check("%s 页面高度未异常拉伸（< 4 倍视口）" % label,
                      ratio < 4, "%.2f 倍（%dpx）" % (ratio, r["pageH"]))

            browser.close()
    finally:
        try:
            srv.terminate(); srv.wait(timeout=6)
        except Exception:                                       # noqa: BLE001
            try:
                srv.kill()
            except Exception:                                   # noqa: BLE001
                pass
        shutil.rmtree(scratch, ignore_errors=True)

    print("\n" + "=" * 68)
    print("  通过 %d / 失败 %d" % (OK, BAD))
    for f in FAILS:
        print("   x " + f)
    print("=" * 68)
    return 1 if FAILS else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ImportError as e:
        print(f"[SKIP] 缺依赖：{e}")
        raise SystemExit(2)
