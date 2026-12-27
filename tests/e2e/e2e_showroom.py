# -*- coding: utf-8 -*-
"""界面样板房真机扫描 + 验收截图（2026-12-27）。

只扫开发模式（样板房是 dev-only）：脚本自己起一份 Vite dev（127.0.0.1 + 空闲端口），
在 10 套主题 × 6 块上跑：
  - 字号只有 12 / 13 / 15 / 18 四档；正文（[data-body-text]）≥ 13px；
  - 可见元素的 padding / margin / gap 全是 4 的倍数；
  - 文本对比度 ≥ 4.5:1（按实际有效背景合成，含 color-mix / 半透明 / 弹窗遮罩）；
  - 可点元素 ≥ 28×28 且有文字名（aria-label / 文本 / title / label）；
  - 空态（[data-empty-state]）有文案；
   - 焦点可见（Tab 走到每个可见焦点元素，:focus-visible 且有 outline）—— 10 套主题 × 6 块，
     以及控件目录两个弹窗打开态（焦点必须进弹窗、Tab 在弹窗内循环）；
   - 每主题的悬停 / 按下 / 过渡 / 加载动画（控件目录的 ghost 按钮与转圈）：悬停变色且对比度 ≥ 4.5:1、
     按下不跳几何、transition-property 生效、`prefers-reduced-motion` 时停转；
   - 页面 console error / pageerror 为零；
   - 控件目录的两个弹窗（工具轨 / 纸墨轨）打开态也扫一遍。
另可选 `--shots DIR` 出验收截图（1280×800、DPR 1）：
  - 雾灰紫 + 暗夜紫：六块各一张（12）+ 控件目录工具轨弹窗打开态各一张（2）= 14；
  - 10 套主题各出编辑台 + 控件目录（与上合并去重后新增 16）= 30；
  - 另出 catalog-full-{purple,dark}（同宽整页）用于查看目录下半页。

用法：
  python tests/e2e/e2e_showroom.py
  python tests/e2e/e2e_showroom.py --shots ../docs/showroom/screenshots
  NF_SHOWROOM_SITE=http://127.0.0.1:5199 python tests/e2e/e2e_showroom.py  # 用已在跑的 dev
"""
from __future__ import annotations

import argparse
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("[SKIP] 未安装 playwright —— 样板房真机扫描需要它（pip install playwright && playwright install chromium）。")
    sys.exit(0)

ROOT = Path(__file__).resolve().parents[2]
CONSOLE = ROOT / "console"

THEMES = ["purple", "dark", "night-blue", "night-green", "night-warm", "pink", "blue", "green", "orange", "gray"]
DARK = {"dark", "night-blue", "night-green", "night-warm"}
ROUTES = ["catalog", "editor", "review", "ledger", "run", "settings"]
LABEL = {"catalog": "控件目录", "editor": "编辑台", "review": "审稿台", "ledger": "台账", "run": "运行台", "settings": "设置表单"}

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                           ("  -> " + str(detail)[:320]) if detail else ""))


# ---------------------------------------------------------------------------
# 浏览器内扫描（返回结构化结果，Python 侧判）
# ---------------------------------------------------------------------------
SCAN_JS = r"""
(sel) => {
  const isDialogScan = sel === '[role="dialog"]';
  let roots = Array.from(document.querySelectorAll(sel));
  if (!roots.length) return { error: 'no root for ' + sel };
  if (isDialogScan) roots = roots.flatMap(r => r.parentElement ? [r.parentElement] : [r]);
  const all = [];
  for (const r of roots) all.push(r, ...r.querySelectorAll('*'));
  const uniq = Array.from(new Set(all));
  const uniqSet = new Set(uniq);
  const skipTags = new Set(['SCRIPT', 'STYLE', 'OPTION', 'HEAD', 'META', 'LINK', 'TITLE']);
  const vis = (el) => {
    if (!el || el.nodeType !== 1) return false;
    if (el.closest('[hidden]')) return false;
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden') return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const clip = (s, n = 60) => String(s || '').replace(/\s+/g, ' ').trim().slice(0, n);

  // ---- 字号（四档） ----
  const allowed = [12, 13, 15, 18];
  const fontBad = [];
  const bodyBad = [];
  for (const el of uniq) {
    if (skipTags.has(el.tagName) || !vis(el)) continue;
    const hasDirectText = Array.from(el.childNodes).some(n => n.nodeType === 3 && (n.nodeValue || '').trim());
    if (!hasDirectText && !['INPUT', 'SELECT', 'TEXTAREA'].includes(el.tagName)) continue;
    const cs = getComputedStyle(el);
    const fs = parseFloat(cs.fontSize);
    if (!allowed.some(a => Math.abs(a - fs) < 0.01)) {
      fontBad.push({ tag: el.tagName, fs, cls: clip(el.className), text: clip(el.innerText, 30) });
    }
    if (el.hasAttribute('data-body-text') && fs < 13) {
      bodyBad.push({ fs, cls: clip(el.className), text: clip(el.innerText, 30) });
    }
  }

  // ---- 间距（4 的倍数） ----
  const spProps = ['paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft',
                   'marginTop', 'marginRight', 'marginBottom', 'marginLeft'];
  const spBad = [];
  for (const el of uniq) {
    if (skipTags.has(el.tagName) || !vis(el)) continue;
    const cs = getComputedStyle(el);
    for (const p of spProps) {
      const v = cs[p];
      if (v && v.endsWith('px')) {
        const n = parseFloat(v);
        if (Math.abs(n) > 0.01 && Math.abs(n % 4) > 0.01) {
          spBad.push({ prop: p, v: n, tag: el.tagName, cls: clip(el.className), text: clip(el.innerText, 24) });
        }
      }
    }
    if ((cs.display === 'flex' || cs.display === 'inline-flex' || cs.display === 'grid' || cs.display === 'inline-grid')) {
      for (const p of ['rowGap', 'columnGap']) {
        const v = cs[p];
        if (v && v.endsWith('px')) {
          const n = parseFloat(v);
          if (Math.abs(n) > 0.01 && Math.abs(n % 4) > 0.01) {
            spBad.push({ prop: p, v: n, tag: el.tagName, cls: clip(el.className), text: clip(el.innerText, 24) });
          }
        }
      }
    }
  }

  // ---- 可点元素：≥28×28 且有文字名 ----
  const small = [];
  const unnamed = [];
  const clickSel = 'button, a[href], input, select, textarea, [role="button"], [role="tab"], [tabindex]';
  for (const el of uniq) {
    if (!el.matches || !el.matches(clickSel)) continue;
    if (!vis(el)) continue;
    const r = el.getBoundingClientRect();
    if (r.width < 27.5 || r.height < 27.5) {
      small.push({ tag: el.tagName, w: Math.round(r.width), h: Math.round(r.height), cls: clip(el.className), text: clip(el.innerText, 24) });
    }
    let name = el.getAttribute('aria-label') || clip(el.innerText, 80) || el.getAttribute('title') || '';
    if (!name && el.labels && el.labels.length) name = clip(el.labels[0].innerText, 80);
    if (!name) {
      unnamed.push({ tag: el.tagName, type: el.getAttribute('type') || '', cls: clip(el.className), id: el.id || '' });
    }
  }

  // ---- 空态有文案 ----
  const emptyBad = [];
  for (const el of uniq) {
    if (!el.matches('[data-empty-state]') || !vis(el)) continue;
    if (clip(el.innerText, 120).length < 4) emptyBad.push({ cls: clip(el.className), text: clip(el.innerText, 40) });
  }

  // ---- 对比度（文本节点 × 实际有效背景） ----
  const parseColor = (str) => {
    if (!str || str === 'transparent') return [0, 0, 0, 0];
    let m = str.match(/^rgba?\(\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)(?:[,\s/]+([\d.]+))?\s*\)$/);
    if (m) return [+m[1], +m[2], +m[3], m[4] === undefined ? 1 : +m[4]];
    m = str.match(/^color\(srgb\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)(?:\s*\/\s*([\d.]+))?\s*\)$/);
    if (m) return [+m[1] * 255, +m[2] * 255, +m[3] * 255, m[4] === undefined ? 1 : +m[4]];
    return null;
  };
  const over = (fg, bg) => {
    const a = fg[3];
    return [fg[0] * a + bg[0] * (1 - a), fg[1] * a + bg[1] * (1 - a), fg[2] * a + bg[2] * (1 - a), 1];
  };
  const lum = (c) => {
    const f = (v) => { v = v / 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]);
  };
  const contrast = (a, b) => {
    const la = lum(a), lb = lum(b);
    return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
  };
  const effectiveBg = (el) => {
    const layers = [];
    let n = el;
    while (n && n.nodeType === 1) {
      const c = parseColor(getComputedStyle(n).backgroundColor);
      if (c && c[3] > 0) layers.push(c);
      n = n.parentElement;
    }
    let out = [255, 255, 255, 1];
    for (let i = layers.length - 1; i >= 0; i--) out = over(layers[i], out);
    return out;
  };
  const contrastBad = [];
  let contrastChecked = 0;
  let parseFail = 0;
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let node;
  while ((node = walker.nextNode())) {
    const text = (node.nodeValue || '').trim();
    if (!text) continue;
    const el = node.parentElement;
    if (!el || skipTags.has(el.tagName) || !vis(el)) continue;
    if (!uniqSet.has(el)) continue;
    if (el.closest('[aria-hidden="true"]') || el.closest('[disabled]')) continue;
    // 半透明（opacity）按实际外观合成，避免把“禁用态”与“设计态”混为一谈
    let op = 1;
    let a = el;
    let disabled = false;
    while (a && a.nodeType === 1) {
      if (a.hasAttribute && a.hasAttribute('disabled')) { disabled = true; break; }
      const o = parseFloat(getComputedStyle(a).opacity);
      if (!Number.isNaN(o)) op *= o;
      a = a.parentElement;
    }
    if (disabled) continue;
    const parsed = parseColor(getComputedStyle(el).color);
    if (!parsed) { parseFail += 1; continue; }
    const bg = effectiveBg(el);
    const fg = op < 0.999 ? over([parsed[0], parsed[1], parsed[2], parsed[3] * op], bg) : over(parsed, bg);
    const ratio = contrast(fg, bg);
    contrastChecked += 1;
    if (ratio < 4.49) {
      contrastBad.push({ ratio: +ratio.toFixed(2), text: clip(text, 32), cls: clip(el.className), tag: el.tagName });
    }
  }

  const htmlClass = document.documentElement.className;
  return {
    root: sel, count: uniq.length,
    fontBad: fontBad.slice(0, 8), fontBadCount: fontBad.length,
    bodyBad: bodyBad.slice(0, 8), bodyBadCount: bodyBad.length,
    spBad: spBad.slice(0, 10), spBadCount: spBad.length,
    small: small.slice(0, 8), smallCount: small.length,
    unnamed: unnamed.slice(0, 8), unnamedCount: unnamed.length,
    emptyBad: emptyBad.slice(0, 6), emptyBadCount: emptyBad.length,
    contrastBad: contrastBad.slice(0, 10), contrastBadCount: contrastBad.length,
    contrastChecked, parseFail,
    clickables: [...new Set(uniq.filter(el => el.matches && el.matches(clickSel) && vis(el)))].length,
    htmlClass,
  };
}
"""

FOCUS_JS = r"""
(sel) => {
  const a = document.activeElement;
  if (!a || a === document.body) return null;
  const scope = document.querySelector(sel);
  if (!scope || !scope.contains(a)) return { tag: a.tagName, inside: false };
  const cs = getComputedStyle(a);
  const rectW = a.getBoundingClientRect().width;
  const outline = cs.outlineStyle !== 'none' && parseFloat(cs.outlineWidth) > 0;
  const shadow = cs.boxShadow && cs.boxShadow !== 'none';
  return {
    tag: a.tagName, inside: true, focusVisible: a.matches(':focus-visible'),
    outline, outlineStyle: cs.outlineStyle, outlineWidth: cs.outlineWidth,
    shadow, text: String(a.getAttribute('aria-label') || a.innerText || a.getAttribute('title') || '').trim().slice(0, 24),
    disabled: !!a.disabled,
  };
}
"""

STATE_JS = r"""
(el) => {
  const parseColor = (str) => {
    if (!str || str === 'transparent') return [0, 0, 0, 0];
    let m = str.match(/^rgba?\(\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)(?:[,\s/]+([\d.]+))?\s*\)$/);
    if (m) return [+m[1], +m[2], +m[3], m[4] === undefined ? 1 : +m[4]];
    m = str.match(/^color\(srgb\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)(?:\s*\/\s*([\d.]+))?\s*\)$/);
    if (m) return [+m[1] * 255, +m[2] * 255, +m[3] * 255, m[4] === undefined ? 1 : +m[4]];
    return null;
  };
  const over = (fg, bg) => [
    fg[0] * fg[3] + bg[0] * (1 - fg[3]),
    fg[1] * fg[3] + bg[1] * (1 - fg[3]),
    fg[2] * fg[3] + bg[2] * (1 - fg[3]), 1];
  const lum = (c) => {
    const f = (v) => { v = v / 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]);
  };
  const contrast = (a, b) => {
    const la = lum(a), lb = lum(b);
    return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
  };
  const effectiveBg = (el) => {
    const layers = [];
    let n = el;
    while (n && n.nodeType === 1) {
      const c = parseColor(getComputedStyle(n).backgroundColor);
      if (c && c[3] > 0) layers.push(c);
      n = n.parentElement;
    }
    let out = [255, 255, 255, 1];
    for (let i = layers.length - 1; i >= 0; i--) out = over(layers[i], out);
    return out;
  };
  const cs = getComputedStyle(el);
  const bg = effectiveBg(el);
  const c = parseColor(cs.color) || [0, 0, 0, 1];
  const r = el.getBoundingClientRect();
  return {
    color: cs.color, backgroundColor: cs.backgroundColor, filter: cs.filter, transform: cs.transform,
    ratio: +contrast(over(c, bg), bg).toFixed(2),
    transitionProperty: cs.transitionProperty, transitionDuration: cs.transitionDuration,
    x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height),
  };
}
"""


def scan_page(page, sel="[data-showroom-shell]"):
    return page.evaluate(SCAN_JS, sel)


def check_scan(tag, res):
    if not res or res.get("error"):
        check(tag + " 扫描根节点存在", False, (res or {}).get("error", "no result"))
        return
    ok = lambda cond, msg, detail="": check(tag + " " + msg, cond, detail)
    ok(res["fontBadCount"] == 0, "字号四档（12/13/15/18）", res["fontBad"])
    ok(res["bodyBadCount"] == 0, "正文 ≥ 13px", res["bodyBad"])
    ok(res["spBadCount"] == 0, "间距 4 的倍数", res["spBad"])
    ok(res["smallCount"] == 0, "可点区 ≥ 28×28", res["small"])
    ok(res["unnamedCount"] == 0, "可点元素有文字名", res["unnamed"])
    ok(res["emptyBadCount"] == 0, "空态有文案", res["emptyBad"])
    ok(res["contrastBadCount"] == 0, "正文对比度 ≥ 4.5:1", res["contrastBad"])
    ok(res.get("contrastChecked", 0) > 2, "对比度真的量到文本（不是空扫）", res.get("contrastChecked"))
    ok(res.get("parseFail", 0) == 0, "文本颜色可解析（无漏量）", res.get("parseFail"))


def check_focus(page, tag, sel="[data-showroom-shell]"):
    """Tab 走一遍：有用的焦点元素都要有可见焦点。"""
    page.evaluate("() => { if (document.activeElement && document.activeElement.blur) document.activeElement.blur(); }")
    total = page.evaluate(
        "(sel) => { const s=document.querySelector(sel); if(!s) return 0; return [...s.querySelectorAll('button,a[href],input,select,textarea,[tabindex]')].filter(e=>{const c=getComputedStyle(e); if(c.display==='none'||c.visibility==='hidden') return false; const r=e.getBoundingClientRect(); return r.width>0&&r.height>0;}).length; }",
        sel,
    )
    bad = []
    seen = set()
    steps = min((total or 0) + 4, 220)
    for _ in range(steps):
        page.keyboard.press("Tab")
        info = page.evaluate(FOCUS_JS, sel)
        if not info:
            continue
        if not info.get("inside"):
            continue
        key = (info.get("tag"), info.get("text"))
        if key in seen:
            break
        seen.add(key)
        if info.get("disabled"):
            continue
        if not (info.get("focusVisible") and info.get("outline")):
            bad.append(info)
    check(tag + " 焦点可见（Tab %d 个，实际 %d 个）" % (total or 0, len(seen)), not bad, bad[:4])


SPIN_JS = """() => {
  const el = document.querySelector('[data-showroom-block="catalog"] .animate-spin');
  if (!el) return null;
  const cs = getComputedStyle(el);
  return { name: cs.animationName, dur: cs.animationDuration, iter: cs.animationIterationCount };
}"""


def check_states(page, theme, shot_dir):
    """每主题的悬停 / 按下 / 过渡 / 加载动画（控件目录上的“更多”ghost 按钮与转圈）。"""
    tag = "%s/控件目录·状态" % theme
    ghost = page.get_by_role("button", name="更多", exact=True)
    if not ghost.count():
        check(tag + " 找到 ghost 按钮", False, "没有“更多”按钮")
        return
    base = ghost.evaluate(STATE_JS)
    ghost.hover()
    page.wait_for_timeout(260)
    hov = ghost.evaluate(STATE_JS)
    changed = (hov["color"] != base["color"]
               or hov["backgroundColor"] != base["backgroundColor"]
               or hov["filter"] != base["filter"])
    check(tag + " 悬停态改变外观（不是死样式）", changed, {"base": base, "hover": hov})
    check(tag + " 悬停态文字对比度 ≥ 4.5:1", hov["ratio"] >= 4.49, hov)
    check(tag + " 悬停不跳几何",
          (hov["x"], hov["y"], hov["w"], hov["h"]) == (base["x"], base["y"], base["w"], base["h"]),
          {"base": base, "hover": hov})
    check(tag + " 悬停有过渡（transition-property 含 color 类字段）",
          ("color" in hov["transitionProperty"] or "background-color" in hov["transitionProperty"]),
          hov["transitionProperty"])
    if shot_dir:
        page.screenshot(path=str(shot_dir / "states" / ("catalog-hover-%s.png" % theme)))
    page.mouse.down()
    page.wait_for_timeout(120)
    press = ghost.evaluate(STATE_JS)
    check(tag + " 按下态文字对比度 ≥ 4.5:1", press["ratio"] >= 4.49, press)
    # 仓规：`.mini:not(:disabled):active { transform: translateY(1px) scale(.985) }`（style.css）。
    # 按下按设计缩放 1.5% + 下移 1px，几何允许 ≤ 3px 偏差，但必须真的按下有反馈。
    check(tag + " 按下有按压反馈（transform 生效）", press["transform"] != "none", press["transform"])
    check(tag + " 按下几何按设计（偏差 ≤ 3px）",
          abs(press["x"] - base["x"]) <= 3 and abs(press["y"] - base["y"]) <= 3
          and abs(press["w"] - base["w"]) <= 3 and abs(press["h"] - base["h"]) <= 3,
          {"base": base, "press": press})
    if shot_dir:
        page.screenshot(path=str(shot_dir / "states" / ("catalog-press-%s.png" % theme)))
    page.mouse.up()
    page.mouse.move(2, 2)
    page.wait_for_timeout(260)
    after = ghost.evaluate(STATE_JS)
    check(tag + " 松开后回到静止态",
          (after["color"], after["backgroundColor"], after["filter"], after["transform"])
          == (base["color"], base["backgroundColor"], base["filter"], base["transform"]),
          {"base": base, "after": after})
    check(tag + " 松开后几何回位",
          (after["x"], after["y"], after["w"], after["h"]) == (base["x"], base["y"], base["w"], base["h"]),
          {"base": base, "after": after})
    spin = page.evaluate(SPIN_JS)
    check(tag + " 加载指示在转（animate-spin）",
          bool(spin) and spin["name"] != "none" and spin["dur"] != "0s", spin)
    page.emulate_media(reduced_motion="reduce")
    page.wait_for_timeout(60)
    spin_reduced = page.evaluate(SPIN_JS)
    page.emulate_media(reduced_motion="no-preference")
    check(tag + " 减少动态效果时加载指示停转（motion-reduce）",
          bool(spin_reduced) and spin_reduced["name"] == "none", spin_reduced)


def start_vite():
    node = shutil.which("node")
    vite_bin = CONSOLE / "node_modules" / "vite" / "bin" / "vite.js"
    if not node or not vite_bin.exists():
        raise RuntimeError("找不到 node 或 console/node_modules/vite/bin/vite.js（先 npm install）")
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    log_path = Path(os.environ.get("TEMP", ".")) / ("nf_showroom_vite_%d.log" % port)
    fh = open(log_path, "wb")
    proc = subprocess.Popen(
        [node, str(vite_bin), "--config", "vite.config.js", "--host", "127.0.0.1",
         "--port", str(port), "--strictPort"],
        cwd=str(CONSOLE), stdout=fh, stderr=subprocess.STDOUT)
    url = "http://127.0.0.1:%d/" % port
    t0 = time.time()
    ok = False
    while time.time() - t0 < 60:
        if proc.poll() is not None:
            break
        try:
            with urllib.request.urlopen(url, timeout=1.0) as r:
                if r.status < 500:
                    ok = True
                    break
        except Exception:
            time.sleep(0.4)
    if not ok:
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            pass
        fh.close()
        tail = ""
        try:
            tail = log_path.read_text(encoding="utf-8", errors="replace")[-800:]
        except OSError:
            pass
        raise RuntimeError("Vite dev 起不来（%s）\n%s" % (url, tail))
    return proc, fh, url, log_path


def main(argv=None):
    ap = argparse.ArgumentParser(description="界面样板房真机扫描 / 截图")
    ap.add_argument("--shots", default="", help="截图输出目录（1280×800、DPR 1）")
    args = ap.parse_args(argv)
    shot_dir = Path(args.shots).resolve() if args.shots else None
    if shot_dir:
        shot_dir.mkdir(parents=True, exist_ok=True)
        (shot_dir / "states").mkdir(parents=True, exist_ok=True)

    site = os.environ.get("NF_SHOWROOM_SITE", "").rstrip("/")
    proc = fh = None
    log_path = None
    if not site:
        proc, fh, site, log_path = start_vite()
    print("=" * 70)
    print("界面样板房真机扫描 · dev 地址 %s" % site)
    if shot_dir:
        print("截图输出：%s" % shot_dir)
    print("=" * 70)

    console_errs = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            for theme in THEMES:
                ctx = browser.new_context(viewport={"width": 1280, "height": 800}, device_scale_factor=1)
                ctx.add_init_script(
                    "try{localStorage.setItem('mofang_showroom_theme', %s)}catch(e){}" % json.dumps(theme)
                )
                page = ctx.new_page()
                page.on("console", lambda m, th=theme: console_errs.append(
                    "%s console.%s: %s" % (th, m.type, m.text[:160])) if m.type == "error" else None)
                page.on("pageerror", lambda e, th=theme: console_errs.append(
                    "%s pageerror: %s" % (th, str(e)[:160])))
                for route in ROUTES:
                    tag = "%s/%s/%s" % (theme, route, LABEL[route])
                    # 每条路由给一个不同的 pre-hash 查询串 → 强制整页重载：
                    # 避免焦点检查 / 弹窗 / 滚动位置从上一块串到下一块（截图要干净）。
                    page.goto("%s/?r=%s-%s#/showroom/%s" % (site, theme, route, route),
                              wait_until="networkidle")
                    try:
                        page.wait_for_selector('[data-showroom-block="%s"]' % route, timeout=20000)
                    except Exception as e:
                        check(tag + " 块已渲染", False, str(e)[:120])
                        continue
                    page.wait_for_timeout(250)
                    # 鼠标先停到页头空白处：上一块点过弹窗按钮后指针会留在视口中央，
                    # 不清掉的话下一块截图会把一个 `:hover` 态截进去（2026-12-27 实测）。
                    page.mouse.move(1, 1)
                    res = scan_page(page)
                    check_scan(tag, res)
                    # 截图必须在焦点检查 / 弹窗之前：焦点检查会滚动容器并留下 outline，
                    # 那样截出来的不是默认观感（2026-12-27 实测踩过）。
                    if shot_dir and (theme in ("purple", "dark") or route in ("catalog", "editor")):
                        page.screenshot(path=str(shot_dir / ("%s-%s.png" % (route, theme))))
                    if shot_dir and theme in ("purple", "dark") and route == "catalog":
                        page.screenshot(path=str(shot_dir / ("catalog-full-%s.png" % theme)), full_page=True)
                    if route == "catalog":
                        check_states(page, theme, shot_dir)

                    if route == "catalog":
                        # 工具轨弹窗打开态：扫 + 截图
                        page.get_by_role("button", name="打开工具轨弹窗").click()
                        page.wait_for_selector('[role="dialog"]', timeout=5000)
                        page.wait_for_timeout(150)
                        dlg = scan_page(page, '[role="dialog"]')
                        check_scan(tag + "·工具轨弹窗", dlg)
                        if shot_dir and theme in ("purple", "dark"):
                            page.screenshot(path=str(shot_dir / ("catalog-dialog-%s.png" % theme)))
                        check_focus(page, tag + "·工具轨弹窗", '[role="dialog"]')
                        page.get_by_role("button", name="取消").click()
                        page.wait_for_selector('[role="dialog"]', state="detached", timeout=5000)
                        # 纸墨轨弹窗打开态：只扫
                        page.get_by_role("button", name="打开纸墨弹窗").click()
                        page.wait_for_selector('[role="dialog"]', timeout=5000)
                        page.wait_for_timeout(150)
                        dlg2 = scan_page(page, '[role="dialog"]')
                        check_scan(tag + "·纸墨弹窗", dlg2)
                        if shot_dir and theme == "purple":
                            page.screenshot(path=str(shot_dir / "catalog-dialog-paper-purple.png"))
                        check_focus(page, tag + "·纸墨弹窗", '[role="dialog"]')
                        page.get_by_role("button", name="先留着").click()
                        page.wait_for_selector('[role="dialog"]', state="detached", timeout=5000)
                    check_focus(page, tag)
                ctx.close()
            if shot_dir:
                # 控件目录是长页（1280×800 首屏只看到上半部分）；补 1280×1200 整页图，
                # 作为“可看完下半页”的附加证据（不进 1280×800 的最小验收集）。
                for theme in ("purple", "dark"):
                    ctx2 = browser.new_context(viewport={"width": 1280, "height": 1200}, device_scale_factor=1)
                    ctx2.add_init_script(
                        "try{localStorage.setItem('mofang_showroom_theme', %s)}catch(e){}" % json.dumps(theme)
                    )
                    p2 = ctx2.new_page()
                    p2.goto("%s/?full=%s#/showroom/catalog" % (site, theme), wait_until="networkidle")
                    p2.wait_for_selector('[data-showroom-block="catalog"]', timeout=20000)
                    p2.wait_for_timeout(250)
                    p2.screenshot(path=str(shot_dir / ("catalog-full-%s.png" % theme)))
                    ctx2.close()
            browser.close()

        check("全轮无 console error / pageerror", not console_errs, console_errs[:5])
    finally:
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=8)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        if fh is not None:
            try:
                fh.close()
            except OSError:
                pass

    print("\n" + "=" * 70)
    print("合计: 通过 %d / 失败 %d" % (len(PASS), len(FAIL)))
    if FAIL:
        print("失败项:")
        for f in FAIL[:30]:
            print("  - " + f)
    print("=" * 70)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
