# -*- coding: utf-8 -*-
"""批评地图可视化：把 IBIS 结构渲染成一张可折叠的 issue map（单文件 HTML）。

注意：页面文案本身也要过 AI 腔检查 —— 2026-12-12 作者指出"这是证据，不是结论"
就是"不是 X 而是 Y"的平衡句式，正是 ai_voice 要杀的东西。写 UI 文案时别用对仗。

## 为什么是 HTML 而不是接进 Electron

前端要能先看见形状，才谈得上接进壳里。本模块只**生成一个自包含 HTML**：
内嵌数据、内嵌样式、不引任何 CDN、不需要服务，双击就能看。
接 Electron / nf_api 是产品决定，这里不做。

## 画什么

- 每个 **issue** 一块，按层级排序（根基 → 结构 → 表层）
- 块内每个 **position** 一张卡，带状态徽章：待定 / 已定 / 已否 / 已被取代 / 部分修订
- 每个 position 下列出 **argument**：支持 / 反对，反对标红
- 顶部是一条**证据栏**：明写"这是证据，不是结论，收敛要作者签字"

用法：

    python -m utils.critique_map_viz --root . --out data/critique/map.html
"""
from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path

from utils import critique_map as CM

_DEPTH_ORDER = {"root": 0, "structure": 1, "surface": 2}
_DEPTH_LABEL = {"root": "根基", "structure": "结构", "surface": "表层"}
_STATUS_CLASS = {
    "open": "st-open", "accepted": "st-ok", "rejected": "st-no",
    "superseded": "st-old", "amended": "st-amend", "settled": "st-ok",
}
_STATUS_TEXT = {
    "open": "待定", "accepted": "已定", "rejected": "已否",
    "superseded": "已被取代", "amended": "部分修订", "settled": "已结案",
}

_DARK_CSS = """
:root{--bg:#1e1e21;--card:#2a2a2e;--ink:#e8e6e3;--mute:#a9a9b0;--line:#3a3a40;
--ok:#6fcf97;--no:#a0a0a8;--old:#8a8a92;--open:#7fb2e5;--amend:#e0b85c}
.note{background:#3a3324;color:#e6dcc0}
.bar{background:#2a2a2e}
.pos{background:#26262a}
.badge{background:#2a2a2e}
.arg{color:#d8d6d2}
.arg.pro .mark{background:#233a2c;color:#6fcf97}
.arg.con .mark{background:#3a2424;color:#e08a8a}
.badge.st-ok{border-color:#2f5a42}
.badge.st-old{border-color:#44444a}
.badge.st-open{border-color:#35506b}
.badge.st-amend{border-color:#5a4a2a}
"""


def _e(text, n=0):
    s = html.escape(str(text or ""))
    return s if not n or len(s) <= n else s[:n] + "…"


def build_html(root=".", title="批评地图", dark=False):
    rows = CM.tree(root)
    rows.sort(key=lambda x: (_DEPTH_ORDER.get(x.get("depth"), 9), x.get("at") or ""))
    ev = CM.evidence(root)
    st = CM.stats(root)
    by = st.get("by_type") or {}

    blocks = []
    for iss in rows:
        poss = iss.get("positions") or []
        cards = []
        for p in poss:
            args = p.get("arguments") or []
            arg_html = "".join(
                '<div class="arg %s"><span class="mark">%s</span>%s</div>'
                % ("pro" if a.get("stance") == "pro" else "con",
                   "支持" if a.get("stance") == "pro" else "反对",
                   _e(a.get("text"), 160))
                for a in args)
            a = p.get("anchor") or {}
            where = []
            if a.get("chapter"):
                where.append("第 %s 章" % a["chapter"])
            if a.get("term"):
                where.append("词：%s" % _e(a["term"]))
            if a.get("quote"):
                where.append("锚：" + _e(a["quote"], 24))
            cards.append(
                '<div class="pos %s"><div class="poshead">'
                '<span class="badge %s">%s</span><span class="ptext">%s</span></div>%s%s</div>'
                % (_STATUS_CLASS.get(p.get("status"), ""),
                   _STATUS_CLASS.get(p.get("status"), ""),
                   _STATUS_TEXT.get(p.get("status"), p.get("status")),
                   _e(p.get("text"), 200),
                   ("<div class=\"where\">%s</div>" % " · ".join(where)) if where else "",
                   arg_html))
        if not cards:
            cards.append('<div class="pos st-open"><div class="poshead">'
                         '<span class="badge st-open">还没有候选写法</span></div></div>')
        blocks.append(
            '<details class="issue %s" open><summary>'
            '<span class="depth d-%s">%s</span>'
            '<span class="itext">%s</span>'
            '<span class="badge %s">%s</span></summary>'
            '<div class="posbox">%s</div></details>'
            % (_STATUS_CLASS.get(iss.get("status"), ""),
               iss.get("depth") or "surface",
               _DEPTH_LABEL.get(iss.get("depth"), "?"),
               _e(iss.get("text"), 200),
               _STATUS_CLASS.get(iss.get("status"), ""),
               "已结案" if iss.get("status") == "settled" else "未结",
               "".join(cards)))

    bars = "".join(
        '<span class="bar %s">%s %d</span>'
        % (_STATUS_CLASS.get(k, ""), _STATUS_TEXT.get(k, k), n)
        for k, n in _count_by_status(rows).items())

    html_out = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>%s</title>
<style>
:root{--bg:#f7f6f3;--card:#fff;--ink:#1f2328;--mute:#6b7280;--line:#e3e0d9;
--ok:#1f7a4d;--no:#8a8f98;--old:#b0a9a0;--open:#2c5d9e;--amend:#9a6b12}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);
font:14px/1.6 system-ui,-apple-system,"Segoe UI","Microsoft YaHei",sans-serif}
header{padding:20px 24px 8px}
h1{margin:0 0 6px;font-size:19px;font-weight:650}
.sub{color:var(--mute);font-size:12.5px}
.note{margin:10px 0 0;padding:8px 12px;background:#fff8e6;border-left:3px solid var(--amend);
font-size:12.5px;color:#5b4a1f}
.evbar{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
.bar{padding:2px 9px;border-radius:999px;font-size:12px;background:#fff;border:1px solid var(--line)}
main{padding:8px 24px 40px;max-width:1080px}
.issue{background:var(--card);border:1px solid var(--line);border-radius:10px;
margin:14px 0;padding:0 14px 12px}
.issue>summary{cursor:pointer;list-style:none;display:flex;align-items:center;gap:9px;
padding:12px 0 10px;border-bottom:1px dashed var(--line);margin-bottom:10px}
.issue>summary::-webkit-details-marker{display:none}
.itext{flex:1;font-weight:600}
.depth{font-size:11.5px;padding:1px 7px;border-radius:4px;color:#fff}
.d-root{background:#8c3b3b}.d-structure{background:#3f5f8a}.d-surface{background:#7a7468}
.pos{border:1px solid var(--line);border-radius:8px;padding:9px 11px;margin:8px 0;background:#fcfcfa}
.pos.st-ok{border-left:4px solid var(--ok)}
.pos.st-no{border-left:4px solid var(--no)}
.pos.st-old{border-left:4px solid var(--old);opacity:.72}
.pos.st-amend{border-left:4px solid var(--amend)}
.pos.st-open{border-left:4px solid var(--open)}
.poshead{display:flex;gap:8px;align-items:baseline}
.badge{font-size:11.5px;padding:1px 7px;border-radius:4px;border:1px solid var(--line);
background:#fff;color:var(--mute);white-space:nowrap}
.badge.st-ok{color:var(--ok);border-color:#bfe0cd}
.badge.st-no{color:var(--no)}
.badge.st-old{color:var(--old);border-color:#ddd6cc}
.badge.st-open{color:var(--open);border-color:#c4d5ea}
.badge.st-amend{color:var(--amend);border-color:#e7d9b5}
.st-old .ptext{text-decoration:line-through}
.ptext{font-weight:520}
.where{color:var(--mute);font-size:12px;margin-top:3px}
.arg{margin:6px 0 0 2px;font-size:13px;color:#333}
.arg .mark{display:inline-block;min-width:34px;font-size:11px;margin-right:6px;
padding:0 5px;border-radius:3px;text-align:center}
.arg.pro .mark{background:#e7f4ec;color:var(--ok)}
.arg.con .mark{background:#fbecec;color:#a33}
footer{padding:0 24px 30px;color:var(--mute);font-size:12px}
</style></head><body>
<header>
<h1>%s</h1>
<div class="sub">IBIS 结构 · ADR 生命周期 · 节点 %d（issue %d / position %d / argument %d）</div>
<div class="evbar">%s</div>
<div class="note">这一页只把记下来的过程摊开。哪条算数、算不算收敛，作者点过才算。</div>
</header>
<main>%s</main>
<footer>数据来自 data/critique/nodes.jsonl。这一页只看，不改任何文件。</footer>
</body></html>""" % (
        _e(title),
        _e(title),
        st["total"], by.get("issue", 0), by.get("position", 0), by.get("argument", 0),
        bars or '<span class="bar">暂无数据</span>',
        "".join(blocks) or '<p class="sub">账是空的：还没有任何 issue。</p>',
    )
    if dark:
        html_out = html_out.replace("</style></head>", _DARK_CSS + "</style></head>")
    return html_out


def _count_by_status(rows):
    c = {}
    for iss in rows:
        for p in iss.get("positions") or []:
            st = p.get("status") or "open"
            c[st] = c.get(st, 0) + 1
    return {k: c[k] for k in ("accepted", "rejected", "superseded", "amended", "open") if k in c}


def write_html(root=".", out=None):
    out = Path(out) if out else (Path(root) / "data" / "critique" / "map.html")
    out.parent.mkdir(parents=True, exist_ok=True)
    nodes = CM.stats(root)
    out.write_text(build_html(root), encoding="utf-8")
    return out, nodes


def main(argv=None):
    ap = argparse.ArgumentParser(description="把批评账渲染成单文件 issue map")
    ap.add_argument("--root", default=".")
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    out, nodes = write_html(a.root, a.out)
    print("已写 %s" % out)
    print("节点 %s" % json.dumps(nodes, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
