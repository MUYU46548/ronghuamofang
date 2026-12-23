# -*- coding: utf-8 -*-
"""批评地图可视化：把 IBIS 结构渲染成一张可折叠的 issue map（单文件 HTML）。

注意：页面文案本身也要过 AI 腔检查 —— 2026-12-12 作者指出"这是证据，不是结论"
就是"不是 X 而是 Y"的平衡句式，正是 ai_voice 要杀的东西。写 UI 文案时别用对仗。

## 为什么是 HTML 而不是接进 Electron

前端要能先看见形状，才谈得上接进壳里。本模块只**生成一个自包含 HTML**：
内嵌数据、内嵌样式、不引任何 CDN、不需要服务，双击就能看。
接 Electron / nf_api 是产品决定，这里不做。

## 画什么

- **地图视图（默认）**：问题 / 写法 / 理由三类节点按左→右三列摆开，连线表示层级；
  可拖动节点、拖空白平移、滚轮或按钮缩放、点节点看详情与相邻节点。
- **列表视图**：每个 **issue** 一块，按层级排序（根基 → 结构 → 表层）；
  块内每个 **position** 一张卡，带状态徽章：待定 / 已定 / 已否 / 已被取代 / 部分修订；
  每个 position 下列出 **argument**：支持 / 反对，反对标红。
- 顶部是一条**证据栏**：明写"这是证据，不是结论，收敛要作者签字"

两种视图都是只读：不结案、不改状态、不写任何文件。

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
--edge:#666a7a;--ok:#6fcf97;--no:#a0a0a8;--old:#8a8a92;--open:#7fb2e5;--amend:#e0b85c}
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
.mapview,#viewport{background:#1b1b1e}
.gnode{background:#26262a}
.gnode.dim{opacity:.34}
.maptool button,.tabs button,#insp .irel button{background:#26262a;color:var(--ink)}
"""

# 地图视图静态样式（在 `%` 格式化之后追加；可以用 % 单位）
_MAP_CSS = """
.tabs{display:flex;gap:6px;margin-top:12px}
.tabs button{font:inherit;font-size:12.5px;padding:4px 12px;border:1px solid var(--line);
border-radius:6px;background:var(--card);color:var(--ink);cursor:pointer}
.tabs button[aria-pressed="true"]{background:var(--ink);color:var(--bg);border-color:var(--ink)}
.mapview{margin-top:12px;border:1px solid var(--line);border-radius:10px;background:var(--card);overflow:hidden}
.maptool{display:flex;gap:8px;align-items:center;flex-wrap:wrap;padding:8px 12px;
border-bottom:1px solid var(--line);font-size:12.5px;color:var(--mute)}
.maptool button{font:inherit;font-size:12.5px;padding:3px 10px;border:1px solid var(--line);
border-radius:6px;background:var(--card);color:var(--ink);cursor:pointer}
.maptool button:hover{background:var(--bg)}
.maptool .sp{flex:1}
.mapbody{display:flex;height:62vh;min-height:420px}
#viewport{position:relative;flex:1;min-width:0;overflow:hidden;background:#fbfaf8;
cursor:grab;touch-action:none}
#viewport.panning{cursor:grabbing}
#world{position:absolute;left:0;top:0;transform-origin:0 0}
#edges{position:absolute;left:0;top:0;overflow:visible;pointer-events:none}
#edges path{fill:none;stroke:var(--edge,#c6c0b5);stroke-width:1.8}
#edges path.active{stroke:var(--open);stroke-width:2.5}
#edges path.superseded{stroke-dasharray:4 3}
.gnode{position:absolute;box-sizing:border-box;padding:8px 10px;border:1px solid var(--line);
border-radius:8px;background:var(--card);color:var(--ink);cursor:grab;user-select:none;
font:13px/1.5 system-ui,-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;
box-shadow:0 1px 2px rgba(0,0,0,.06)}
.gnode:active{cursor:grabbing}
.gnode.sel{outline:2px solid var(--open);border-color:var(--open)}
.gnode.dim{opacity:.38}
.gnode .gt{display:flex;gap:6px;align-items:center;margin-bottom:4px;font-size:11.5px;color:var(--mute)}
.gnode .gt b{font-weight:600;color:var(--ink)}
.gnode .gt .gbadge{margin-left:auto;padding:0 6px;border:1px solid var(--line);border-radius:4px;
font-size:11px;white-space:nowrap}
.gnode.pos{border-left:4px solid var(--open)}
.gnode.pos.st-ok{border-left-color:var(--ok)}
.gnode.pos.st-no{border-left-color:var(--no)}
.gnode.pos.st-old{border-left-color:var(--old);opacity:.78}
.gnode.pos.st-amend{border-left-color:var(--amend)}
.gnode.arg{border-left:4px solid var(--line)}
.gnode.arg.pro{border-left-color:var(--ok)}
.gnode.arg.con{border-left-color:#a33}
.gnode .gx{white-space:pre-wrap;overflow-wrap:anywhere}
.gnode .gwhere{color:var(--mute);font-size:12px;margin-top:3px}
#insp{width:260px;flex:none;border-left:1px solid var(--line);padding:12px;
overflow:auto;font-size:13px;line-height:1.55}
#insp h4{margin:0 0 6px;font-size:14px}
#insp .imeta{color:var(--mute);font-size:12px;margin-bottom:8px}
#insp .itext{white-space:pre-wrap;overflow-wrap:anywhere}
#insp .irel{margin-top:12px;display:flex;flex-direction:column;gap:4px}
#insp .irel button{text-align:left;font:inherit;font-size:12.5px;padding:5px 8px;
border:1px solid var(--line);border-radius:6px;background:var(--card);color:var(--ink);cursor:pointer}
#insp .irel button:hover{background:var(--bg)}
.mapempty{padding:24px;color:var(--mute);font-size:13px}
@media(max-width:760px){.mapbody{flex-direction:column;height:auto}
#viewport{height:52vh}#insp{width:auto;border-left:0;border-top:1px solid var(--line);max-height:180px}}
"""

_MAP_HTML = """
<section id="view-map" class="mapview" data-f="critique-map-view">
  <div class="maptool">
    <span>拖动节点摆位置 · 拖空白平移 · 滚轮或按钮缩放 · 点节点看详情</span>
    <span class="sp"></span>
    <button type="button" id="map-zoom-out" title="缩小">－</button>
    <button type="button" id="map-zoom-in" title="放大">＋</button>
    <button type="button" id="map-fit">适应窗口</button>
  </div>
  <div class="mapbody">
    <div id="viewport" data-f="critique-map-canvas">
      <div id="world">
        <svg id="edges" aria-hidden="true"></svg>
        <div id="nodes"></div>
      </div>
    </div>
    <aside id="insp" aria-live="polite">
      <div class="imeta">点一个节点，这里显示全文与相邻节点。</div>
    </aside>
  </div>
</section>
"""


def _e(text, n=0):
    s = html.escape(str(text or ""))
    return s if not n or len(s) <= n else s[:n] + "…"


def _model(rows):
    """地图节点模型：issue → position → argument。只带只读展示需要的字段。"""
    out = []
    for iss in rows:
        ia = iss.get("anchor") or {}
        poss = []
        for p in iss.get("positions") or []:
            pa = p.get("anchor") or {}
            poss.append({
                "id": p.get("id") or "",
                "text": p.get("text") or "",
                "status": p.get("status") or "open",
                "version": p.get("version") or 1,
                "chapter": pa.get("chapter"),
                "term": pa.get("term") or "",
                "quote": pa.get("quote") or "",
                "args": [{"text": x.get("text") or "",
                          "stance": x.get("stance") or "con"}
                         for x in (p.get("arguments") or [])],
            })
        out.append({
            "id": iss.get("id") or "",
            "text": iss.get("text") or "",
            "depth": iss.get("depth") or "surface",
            "status": iss.get("status") or "open",
            "parent": iss.get("parent") or "",
            "chapter": ia.get("chapter"),
            "term": ia.get("term") or "",
            "quote": ia.get("quote") or "",
            "positions": poss,
        })
    return out


def _model_json(model):
    """塞进 <script type="application/json">：转义 `<` 防提前闭合脚本标签。"""
    return json.dumps(model, ensure_ascii=False).replace("<", "\\u003c")


_MAP_JS = r"""
(function(){
  var dataEl = document.getElementById('map-data');
  var model = [];
  try { model = JSON.parse((dataEl && dataEl.textContent) || '[]'); } catch (e) { model = []; }
  var viewport = document.getElementById('viewport');
  var world = document.getElementById('world');
  var svg = document.getElementById('edges');
  var nodesEl = document.getElementById('nodes');
  var insp = document.getElementById('insp');
  if (!viewport || !world || !svg || !nodesEl || !insp) return;

  var W = { issue: 250, position: 280, argument: 250 };
  var COL = { issue: 30, position: 330, argument: 690 };
  var byId = {};
  var nodes = [];
  var edges = [];
  var view = { x: 0, y: 0, s: 1 };
  var worldW = 0, worldH = 0;
  var selected = null;
  var STATUS = { open:'待定', accepted:'已定', rejected:'已否', superseded:'已被取代',
                 amended:'部分修订', settled:'已结案' };
  var DEPTH = { root:'根基', structure:'结构', surface:'表层' };

  function el(tag, cls, text) {
    var d = document.createElement(tag);
    if (cls) d.className = cls;
    if (text != null) d.textContent = text;
    return d;
  }
  function addNode(o) {
    var d = el('div', 'gnode ' + o.type + (o.cls ? ' ' + o.cls : ''));
    d.style.width = o.w + 'px';
    d.setAttribute('data-node-id', o.id);
    d.setAttribute('role', 'button');
    d.setAttribute('tabindex', '0');
    var head = el('div', 'gt');
    head.appendChild(el('b', '', o.kind));
    if (o.where) head.appendChild(el('span', '', o.where));
    if (o.badge) head.appendChild(el('span', 'gbadge', o.badge));
    d.appendChild(head);
    d.appendChild(el('div', 'gx', o.text));
    if (o.quote) d.appendChild(el('div', 'gwhere', '原句：' + o.quote));
    nodesEl.appendChild(d);
    o.el = d;
    o.w = o.w;
    o.h = d.offsetHeight || 54;
    o.x = 0; o.y = 0;
    byId[o.id] = o;
    nodes.push(o);
    d.addEventListener('pointerdown', function(ev){ startNodeDrag(ev, o); });
    d.addEventListener('keydown', function(ev){
      if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); select(o); }
    });
    d.addEventListener('click', function(ev){
      if (o._moved) { o._moved = false; return; }
      select(o);
    });
    return o;
  }

  model.forEach(function(iss){
    var where = [];
    if (iss.chapter != null && iss.chapter !== '') where.push('第 ' + iss.chapter + ' 章');
    if (iss.term) where.push('词：' + iss.term);
    addNode({ id: iss.id, type:'issue', kind:'问题', text: iss.text,
      where: [DEPTH[iss.depth] || iss.depth, where.join(' · ')].filter(Boolean).join(' · '),
      badge: iss.status === 'settled' ? '已结案' : '未结', quote: iss.quote || '',
      w: W.issue, raw: iss, parent: iss.parent || '' });
    (iss.positions || []).forEach(function(p){
      var pw = [];
      if (p.chapter != null && p.chapter !== '') pw.push('第 ' + p.chapter + ' 章');
      if (p.term) pw.push('词：' + p.term);
      var pn = addNode({ id: p.id, type:'position', kind:'写法',
        cls: ({ open:'st-open', accepted:'st-ok', rejected:'st-no',
                superseded:'st-old', amended:'st-amend' })[p.status] || 'st-open',
        text: p.text, where: pw.join(' · '),
        badge: STATUS[p.status] || p.status,
        quote: p.quote || '', w: W.position, raw: p, issue: iss.id, args: [] });
      pn.args = [];
      (p.args || []).forEach(function(a, i){
        var aid = 'arg::' + p.id + '::' + i;
        var an = addNode({ id: aid, type:'argument',
          cls: a.stance === 'pro' ? 'pro' : 'con', kind:'理由',
          text: a.text, where: '', badge: a.stance === 'pro' ? '支持' : '反对',
          quote: '', w: W.argument, raw: a, parent: p.id });
        pn.args.push(an);
        edges.push({ from: pn, to: an, kind: 'arg' });
      });
      edges.push({ from: byId[iss.id], to: pn, kind: 'pos' });
    });
  });
  model.forEach(function(iss){
    if (iss.parent && byId[iss.parent] && byId[iss.id]) {
      edges.push({ from: byId[iss.parent], to: byId[iss.id], kind: 'issue' });
    }
  });

  function layout() {
    var y = 24;
    model.forEach(function(iss){
      var inode = byId[iss.id];
      if (!inode) return;
      var pnodes = (iss.positions || []).map(function(p){ return byId[p.id]; }).filter(Boolean);
      if (!pnodes.length) {
        inode.x = COL.issue; inode.y = y;
        y += inode.h + 26;
        return;
      }
      var py = y;
      pnodes.forEach(function(pn){
        pn.x = COL.position; pn.y = py;
        var ay = py;
        (pn.args || []).forEach(function(an){
          an.x = COL.argument; an.y = ay;
          ay += an.h + 8;
        });
        var argH = (pn.args && pn.args.length) ? (ay - py - 8) : 0;
        py += Math.max(pn.h, argH) + 12;
      });
      inode.x = COL.issue; inode.y = y;
      y += Math.max(inode.h, py - y) + 28;
    });
    applyPositions();
    worldW = 0; worldH = 0;
    nodes.forEach(function(n){
      n.el.style.left = n.x + 'px';
      n.el.style.top = n.y + 'px';
      worldW = Math.max(worldW, n.x + n.w);
      worldH = Math.max(worldH, n.y + n.h);
    });
    worldW += 40; worldH += 40;
    world.style.width = worldW + 'px';
    world.style.height = worldH + 'px';
    svg.setAttribute('width', worldW);
    svg.setAttribute('height', worldH);
    svg.setAttribute('viewBox', '0 0 ' + worldW + ' ' + worldH);
    drawEdges();
  }

  function edgeD(a, b) {
    if (a.x === undefined || !b) return '';
    if (b.x < a.x + a.w - 4) {
      var x1 = a.x + a.w / 2, y1 = a.y + a.h, x2 = b.x + b.w / 2, y2 = b.y;
      var dy = Math.max(18, Math.abs(y2 - y1) / 2);
      return 'M' + x1 + ',' + y1 + ' C' + x1 + ',' + (y1 + dy) + ' ' +
        x2 + ',' + (y2 - dy) + ' ' + x2 + ',' + y2;
    }
    var sx = a.x + a.w, sy = a.y + a.h / 2, tx = b.x, ty = b.y + b.h / 2;
    var dx = Math.max(26, (tx - sx) / 2);
    return 'M' + sx + ',' + sy + ' C' + (sx + dx) + ',' + sy + ' ' +
      (tx - dx) + ',' + ty + ' ' + tx + ',' + ty;
  }

  function drawEdges() {
    while (svg.firstChild) svg.removeChild(svg.firstChild);
    edges.forEach(function(e){
      var p = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      p.setAttribute('d', edgeD(e.from, e.to));
      if (e.kind === 'issue') p.setAttribute('class', 'superseded');
      e.el = p;
      e.from.edges = e.from.edges || [];
      e.to.edges = e.to.edges || [];
      e.from.edges.push(e);
      e.to.edges.push(e);
      svg.appendChild(p);
    });
    // 重绘后按当前选中恢复高亮
    if (selected) highlight(selected);
  }

  function applyPositions() {
    nodes.forEach(function(n){
      n.el.style.left = n.x + 'px';
      n.el.style.top = n.y + 'px';
    });
    edges.forEach(function(e){
      if (e.el) e.el.setAttribute('d', edgeD(e.from, e.to));
    });
  }

  function setView() {
    world.style.transform = 'translate(' + view.x + 'px,' + view.y + 'px) scale(' + view.s + ')';
  }

  function fit() {
    if (!nodes.length) { view = { x: 0, y: 0, s: 1 }; setView(); return; }
    var vw = viewport.clientWidth || 800, vh = viewport.clientHeight || 500;
    var s = Math.min(1.1, Math.max(0.35, Math.min((vw - 20) / worldW, (vh - 20) / worldH)));
    view = { x: 8, y: 8, s: s };
    setView();
  }

  function highlight(node) {
    selected = node;
    nodes.forEach(function(n){
      n.el.classList.toggle('sel', n === node);
      n.el.classList.remove('dim');
    });
    var near = {};
    if (node) near[node.id] = true;
    edges.forEach(function(e){
      var hit = node && (e.from === node || e.to === node);
      if (e.el) e.el.classList.toggle('active', !!hit);
      if (hit) { near[e.from.id] = true; near[e.to.id] = true; }
    });
    if (node) {
      nodes.forEach(function(n){ if (!near[n.id]) n.el.classList.add('dim'); });
    }
    renderInspector(node);
  }

  function renderInspector(node) {
    insp.innerHTML = '';
    if (!node) {
      insp.appendChild(el('div', 'imeta', '点一个节点，这里显示全文与相邻节点。'));
      return;
    }
    insp.appendChild(el('h4', '', node.kind + ' · ' + (node.badge || '')));
    var meta = [];
    if (node.where) meta.push(node.where);
    if (node.quote) meta.push('原句：' + node.quote);
    if (node.type === 'position' && node.raw && node.raw.version > 1) {
      meta.push('第 ' + node.raw.version + ' 版');
    }
    if (meta.length) insp.appendChild(el('div', 'imeta', meta.join(' · ')));
    insp.appendChild(el('div', 'itext', node.text));
    var rel = nodes.filter(function(n){
      if (n === node) return false;
      return edges.some(function(e){
        return (e.from === node && e.to === n) || (e.to === node && e.from === n);
      });
    });
    if (rel.length) {
      var box = el('div', 'irel');
      box.appendChild(el('div', 'imeta', '连到（' + rel.length + '）'));
      rel.forEach(function(n){
        var b = el('button', '', n.kind + '：' + n.text);
        b.type = 'button';
        b.addEventListener('click', function(){ select(n); });
        box.appendChild(b);
      });
      insp.appendChild(box);
    }
  }

  function select(node) {
    highlight(node);
  }

  var drag = null;
  function startNodeDrag(ev, node) {
    if (ev.button !== 0) return;
    ev.stopPropagation();
    var rect = world.getBoundingClientRect();
    drag = { node: node, sx: ev.clientX, sy: ev.clientY, nx: node.x, ny: node.y,
             scale: view.s, moved: false };
    try { node.el.setPointerCapture(ev.pointerId); } catch (e) {}
  }
  document.addEventListener('pointermove', function(ev){
    if (drag) {
      var dx = (ev.clientX - drag.sx) / drag.scale;
      var dy = (ev.clientY - drag.sy) / drag.scale;
      if (Math.abs(dx) + Math.abs(dy) > 2) { drag.moved = true; drag.node._moved = true; }
      drag.node.x = Math.max(0, drag.nx + dx);
      drag.node.y = Math.max(0, drag.ny + dy);
      applyPositions();
      return;
    }
    if (pan) {
      view.x = pan.vx + (ev.clientX - pan.sx);
      view.y = pan.vy + (ev.clientY - pan.sy);
      pan.moved = true;
      setView();
    }
  });
  document.addEventListener('pointerup', function(ev){
    if (drag) {
      var n = drag.node;
      setTimeout(function(){ n._moved = false; }, 0);
      drag = null;
    }
    if (pan) {
      viewport.classList.remove('panning');
      pan = null;
    }
  });

  var pan = null;
  viewport.addEventListener('pointerdown', function(ev){
    if (ev.button !== 0) return;
    if (ev.target && ev.target.closest && ev.target.closest('.gnode')) return;
    pan = { sx: ev.clientX, sy: ev.clientY, vx: view.x, vy: view.y };
    viewport.classList.add('panning');
  });

  viewport.addEventListener('wheel', function(ev){
    ev.preventDefault();
    var rect = viewport.getBoundingClientRect();
    var mx = ev.clientX - rect.left, my = ev.clientY - rect.top;
    var old = view.s;
    var next = Math.max(0.3, Math.min(2.2, old * (ev.deltaY < 0 ? 1.1 : 0.9)));
    view.x = mx - (mx - view.x) * (next / old);
    view.y = my - (my - view.y) * (next / old);
    view.s = next;
    setView();
  }, { passive: false });

  function zoomBy(f) {
    var vw = viewport.clientWidth || 800, vh = viewport.clientHeight || 500;
    var old = view.s;
    var next = Math.max(0.3, Math.min(2.2, old * f));
    view.x = vw / 2 - (vw / 2 - view.x) * (next / old);
    view.y = vh / 2 - (vh / 2 - view.y) * (next / old);
    view.s = next;
    setView();
  }
  var zin = document.getElementById('map-zoom-in');
  var zout = document.getElementById('map-zoom-out');
  var fitBtn = document.getElementById('map-fit');
  if (zin) zin.addEventListener('click', function(){ zoomBy(1.18); });
  if (zout) zout.addEventListener('click', function(){ zoomBy(1 / 1.18); });
  if (fitBtn) fitBtn.addEventListener('click', function(){ fit(); });

  var tabMap = document.getElementById('tab-map');
  var tabList = document.getElementById('tab-list');
  var viewMap = document.getElementById('view-map');
  var viewList = document.getElementById('view-list');
  function show(v) {
    var isMap = v === 'map';
    if (viewMap) viewMap.hidden = !isMap;
    if (viewList) viewList.hidden = isMap;
    if (tabMap) tabMap.setAttribute('aria-pressed', isMap ? 'true' : 'false');
    if (tabList) tabList.setAttribute('aria-pressed', isMap ? 'false' : 'true');
    if (isMap) { layout(); fit(); }
  }
  if (tabMap) tabMap.addEventListener('click', function(){ show('map'); });
  if (tabList) tabList.addEventListener('click', function(){ show('list'); });

  layout();
  fit();
  window.addEventListener('resize', function(){ /* 保持当前视图，仅重算画布 */ layout(); });
})();
"""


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

    model = _model(rows)
    map_data = _model_json(model)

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
<div class="tabs" role="tablist" aria-label="视图">
  <button type="button" id="tab-map" data-f="critique-map-tab" aria-pressed="true">地图</button>
  <button type="button" id="tab-list" data-f="critique-list-tab" aria-pressed="false">列表</button>
</div>
</header>
__MAP_BLOCK__
<main id="view-list" hidden>__LIST_BLOCK__</main>
<script type="application/json" id="map-data">__MAP_DATA__</script>
<footer>数据来自 data/critique/nodes.jsonl。这一页只看，不改任何文件。</footer>
</body></html>""" % (
        _e(title),
        _e(title),
        st["total"], by.get("issue", 0), by.get("position", 0), by.get("argument", 0),
        bars or '<span class="bar">暂无数据</span>',
    )
    html_out = (html_out
                .replace("__MAP_BLOCK__", _MAP_HTML)
                .replace("__LIST_BLOCK__",
                         "".join(blocks) or '<p class="sub">账是空的：还没有任何 issue。</p>')
                .replace("__MAP_DATA__", map_data))
    # 顺序要紧：地图样式先、暗色覆盖后 —— 反过来会让 #viewport 的浅底压过暗色
    if dark:
        html_out = html_out.replace("</style></head>",
                                    _MAP_CSS + _DARK_CSS + "</style></head>")
    else:
        html_out = html_out.replace("</style></head>", _MAP_CSS + "</style></head>")
    html_out = html_out.replace("</body></html>",
                                "<script>" + _MAP_JS + "</script>\n</body></html>")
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
