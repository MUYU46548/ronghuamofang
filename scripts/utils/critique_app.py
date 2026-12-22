# -*- coding: utf-8 -*-
"""批评账原型服务：本地可用的录入与操作界面（不接主流程）。

## 它是什么

一个只用标准库的本地 HTTP 服务 + 单页界面，读写 `data/critique/nodes.jsonl`。
**不 import nf_api、不改 console/**，与绒花墨坊只共用那个数据文件。

- 录入：一句话 + 层级 + 章节/词 → 落 issue
- 操作：提候选写法、写支持/反对、定为现行、否掉、取代、结案、重开
- 规则在服务端强制（前端绕不过去）：
  * `accepted / rejected / amended / settle / reopen / supersede` 一律写 `by=author`
  * **同一个 issue 下同时只能有一条现行**（再定就 409，要求先取代）
- 只监听 127.0.0.1，无鉴权（本机原型）

## 为什么前端在 Python 里

原型阶段前后端放一个文件，改一处就能跑；接 Electron 是另一件事。
界面文案要求朴素：不用"不是 X 而是 Y"这种对仗（2026-12-12 作者指出的 AI 腔）。

用法：

    python -m utils.critique_app --root . --port 8767
    然后浏览器打开 http://127.0.0.1:8767
"""
from __future__ import annotations

import argparse
import json
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from utils import critique_map as CM
from utils import critique_source as CS

PAGE = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>批评账</title>
<style>
:root{--bg:#f7f6f3;--card:#fff;--ink:#1f2328;--mute:#6b7280;--line:#e3e0d9;
--ok:#1f7a4d;--no:#8a8f98;--old:#b0a9a0;--open:#2c5d9e;--amend:#9a6b12;--warn:#a33}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);
font:14px/1.6 system-ui,-apple-system,"Segoe UI","Microsoft YaHei",sans-serif}
header{padding:18px 22px 6px}
h1{margin:0 0 4px;font-size:18px;font-weight:650}
.sub{color:var(--mute);font-size:12.5px}
.wrap{display:grid;grid-template-columns:340px 1fr;gap:14px;padding:6px 22px 30px;
max-width:1240px;align-items:start}
.panel{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px}
label{display:block;font-size:12px;color:var(--mute);margin:8px 0 3px}
textarea,input,select{width:100%;font:inherit;padding:6px 8px;border:1px solid var(--line);
border-radius:6px;background:#fff;color:var(--ink)}
textarea{resize:vertical;min-height:64px}
button{font:inherit;padding:4px 10px;border:1px solid var(--line);border-radius:6px;
background:#fff;cursor:pointer}
button:hover{border-color:#c9c4b8}
button.primary{background:#1f2328;color:#fff;border-color:#1f2328}
.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.hint{font-size:11.5px;color:var(--mute)}
.issue{border:1px solid var(--line);border-radius:8px;padding:8px 10px;margin:7px 0;
cursor:pointer;background:#fcfcfa}
.issue:hover{border-color:#c9c4b8}
.issue.sel{border-color:#1f2328;box-shadow:0 0 0 1px #1f2328 inset}
.badge{font-size:11px;padding:1px 6px;border-radius:4px;border:1px solid var(--line);
color:var(--mute);white-space:nowrap}
.b-open{color:var(--open);border-color:#c4d5ea}
.b-ok{color:var(--ok);border-color:#bfe0cd}
.b-no{color:var(--no)}
.b-old{color:var(--old);border-color:#ddd6cc}
.b-amend{color:var(--amend);border-color:#e7d9b5}
.d-root{background:#8c3b3b;color:#fff}.d-structure{background:#3f5f8a;color:#fff}
.d-surface{background:#7a7468;color:#fff}
.depth{font-size:11px;padding:1px 6px;border-radius:4px}
.pos{border:1px solid var(--line);border-radius:8px;padding:9px 11px;margin:9px 0;background:#fff}
.pos.st-ok{border-left:4px solid var(--ok)}
.pos.st-no{border-left:4px solid var(--no)}
.pos.st-old{border-left:4px solid var(--old);opacity:.72}
.pos.st-amend{border-left:4px solid var(--amend)}
.ptext{font-weight:560}
.ptext.struck{text-decoration:line-through}
.arg{margin:5px 0 0;font-size:13px}
.arg .mark{display:inline-block;min-width:32px;font-size:11px;margin-right:6px;padding:0 5px;
border-radius:3px;text-align:center}
.arg.pro .mark{background:#e7f4ec;color:var(--ok)}
.arg.con .mark{background:#fbecec;color:var(--warn)}
.meta{color:var(--mute);font-size:11.5px;margin-top:4px}
.ev{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px}
.ev span{padding:2px 8px;border-radius:999px;background:#fff;border:1px solid var(--line);font-size:12px}
.empty{color:var(--mute);font-size:13px}
#toast{position:fixed;left:50%;bottom:20px;transform:translateX(-50%);background:#1f2328;
color:#fff;padding:7px 14px;border-radius:8px;font-size:13px;opacity:0;transition:.18s}
#toast.on{opacity:1}
.skel{height:54px;border-radius:8px;margin:7px 0;
background:linear-gradient(90deg,#ecebe7 25%,#f6f5f1 37%,#ecebe7 63%);
background-size:400% 100%;animation:sk 1.2s ease-in-out infinite}
@keyframes sk{0%{background-position:100% 50%}100%{background-position:0 50%}}
</style></head><body>
<header>
<h1>批评账</h1>
<div class="sub">一句话就能记。记下来的是过程，哪条算数由你点。</div>
<div class="row" style="margin-top:8px">
  <button id="undobtn" onclick="undo()">撤销上一步</button>
  <button onclick="verifyAll()">复验锚点</button>
  <button onclick="selfCheck()">自检</button>
  <button id="viewbtn" onclick="toggleView()">看时间线</button>
  <span class="hint" id="anch"></span>
  <button onclick="location='/api/export?fmt=md&verify=1'">导出报告</button>
  <button onclick="location='/api/export?fmt=prompt'">导出注入块</button>
  <button onclick="location='/api/snapshot'">存快照</button>
  <button onclick="showPrompt()">看注入块</button>
  <button onclick="showPrompt(true)">只看未结</button>
  <button onclick="copyPrompt()">复制注入块</button>
  <span class="hint">撤销只追加一条反方向记录，不删历史</span>
</div>
<div class="ev" id="ev"></div>
<div id="warn"></div>
<div id="drift"></div>
</header>
<div class="wrap">
  <div class="panel">
    <label>这处哪里不对</label>
    <textarea id="txt" placeholder="直接写，别客气。Ctrl+Enter 提交"></textarea>
    <div class="row" style="margin-top:8px">
      <select id="depth" style="width:88px">
        <option value="surface">表层</option>
        <option value="structure">结构</option>
        <option value="root">根基</option>
      </select>
      <select id="book" onchange="fillChapters()" style="width:126px"></select>
      <select id="chapter" style="width:92px"></select>
      <input id="term" placeholder="某个词（可空）" style="flex:1;min-width:90px">
      <button class="primary" onclick="addIssue()">记下</button>
    </div>
    <div class="row" style="margin-top:6px">
      <input id="quote" placeholder="原文原句（可空；填了以后能查出它被改掉没有）" style="flex:1">
    </div>
    <div class="row" style="margin-top:6px">
      <button onclick="togglePick()">从正文取句</button>
      <span class="hint">不用手打原句，点一段就填进去</span>
    </div>
    <div id="picker" style="display:none;margin-top:6px">
      <select id="pfile" onchange="loadParas()" style="width:100%"></select>
      <div id="paras" style="max-height:200px;overflow:auto;border:1px solid var(--line);
        border-radius:6px;margin-top:6px;padding:4px"></div>
    </div>
    <div class="hint" style="margin-top:6px">层级指这一否动到哪：这个词不好是表层，这一章的功能不该存在是根基。</div>
    <div style="margin-top:14px;border-top:1px dashed var(--line);padding-top:10px">
      <div class="row" style="margin-top:12px">
      <strong style="font-size:13px;cursor:pointer" onclick="toggleRecent()">最近</strong>
      <span class="hint" id="rcnt"></span>
      <button style="margin-left:auto" onclick="toggleView()">全部</button></div>
      <div id="recent"></div>
      <div class="row" style="margin-top:12px"><strong style="font-size:13px">问题</strong>
      <span class="hint" id="cnt"></span>
      <button style="margin-left:auto" onclick="settlePage()">结案本页</button></div>
      <input id="q" placeholder="搜问题里的字" oninput="LIMIT=50;render()" style="margin-top:6px">
      <div class="row" style="margin-top:6px">
        <select id="fdepth" onchange="LIMIT=50;render()" style="width:104px">
          <option value="">全部层级</option><option value="root">根基</option>
          <option value="structure">结构</option><option value="surface">表层</option>
        </select>
        <select id="fstatus" onchange="LIMIT=50;render()" style="width:104px">
          <option value="">全部状态</option><option value="open">未结</option>
          <option value="settled">已结案</option>
        </select>
        <select id="fbook" onchange="LIMIT=50;render()" style="width:140px">
          <option value="">全部书</option>
        </select>
        <select id="fgroup" onchange="render()" style="width:96px">
          <option value="">不分组</option>
          <option value="book">按书</option>
          <option value="chapter">按章</option>
        </select>
      </div>
      <div id="issues"><div class="skel"></div><div class="skel"></div><div class="skel"></div></div>
    </div>
  </div>
  <div class="panel" id="detail"><div class="empty">左边选一个问题。</div></div>
</div>
<div id="toast"></div>
<script>
let MAP = {issues: [], evidence: {}, stats: {}};
let SEL = null;
let LIMIT = 50;
let VIEW = "issues";
let TIMELINE = [];
let ALL = [];

function esc(s){return (s||"").replace(/[&<>"]/g, c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]))}
function toast(m){const t=document.getElementById("toast");t.textContent=m;t.className="on";
 setTimeout(()=>t.className="",1400)}
const DEP={root:"根基",structure:"结构",surface:"表层"};
const ST={open:"待定",accepted:"已定",rejected:"已否",superseded:"已被取代",amended:"部分修订",settled:"已结案"};
const SC={open:"b-open",accepted:"b-ok",rejected:"b-no",superseded:"b-old",amended:"b-amend",settled:"b-ok"};

async function api(path, body){
  const r = await fetch(path, {method: body ? "POST" : "GET",
    headers: {"Content-Type": "application/json"},
    body: body ? JSON.stringify(body) : undefined});
  const j = await r.json().catch(()=>({error:"返回不是 JSON"}));
  if(!r.ok){ toast(j.error || ("失败 " + r.status)); return null; }
  return j;
}

async function reload(keep){
  const j = await api("/api/map");
  if(!j) return;
  MAP = j;
  if(keep && !MAP.issues.some(i=>i.id===SEL)) SEL = null;
  try {
    const t = await api("/api/timeline?n=300");
    ALL = (t && t.timeline) || [];
  } catch(e){ ALL = []; }
  render();
}

function saveUI(){
  try{
    localStorage.setItem("critique_ui", JSON.stringify({
      sel: SEL,
      q: document.getElementById("q") ? document.getElementById("q").value : "",
      fd: document.getElementById("fdepth") ? document.getElementById("fdepth").value : "",
      fs: document.getElementById("fstatus") ? document.getElementById("fstatus").value : "",
      fb: document.getElementById("fbook") ? document.getElementById("fbook").value : ""
    }));
  }catch(e){}
}

function restoreUI(){
  try{
    const u = JSON.parse(localStorage.getItem("critique_ui") || "{}");
    if(u.q && document.getElementById("q")) document.getElementById("q").value = u.q;
    if(u.fd && document.getElementById("fdepth")) document.getElementById("fdepth").value = u.fd;
    if(u.fs && document.getElementById("fstatus")) document.getElementById("fstatus").value = u.fs;
    if(u.fb && document.getElementById("fbook")) document.getElementById("fbook").value = u.fb;
    if(u.sel) SEL = u.sel;
  }catch(e){}
}

function issueHtml(i){
  return '<div class="issue '+(i.id===SEL?"sel":"")+'" style="'+(i.parent?"margin-left:18px;":"")+'" onclick="pick(\\''+i.id+'\\')">'
    + '<span class="depth d-'+(i.depth||"surface")+'">'+(DEP[i.depth]||"?")+'</span> '
    + '<span class="badge '+(i.status==="settled"?"b-ok":"b-open")+'">'+(i.status==="settled"?"已结案":"未结")+'</span>'
    + (i.book ? '<span class="badge" style="margin-left:4px">'+esc(i.book)+'</span>' : '')
    + (i.chapter ? '<span class="badge" style="margin-left:4px">第 '+esc(i.chapter)+' 章</span>' : '')
    + '<div style="margin-top:3px">'+esc(i.text)+'</div></div>';
}

function renderIssues(shown){
  const el = document.getElementById("fgroup");
  const g = el ? el.value : "";
  if(g !== "book" && g !== "chapter") return shown.map(issueHtml).join("");
  const buckets = {}, order = [];
  shown.forEach(i => {
    const k = g === "book" ? (i.book || "未标书")
      : ((i.book ? i.book + " · " : "") + "第 " + (i.chapter || "?") + " 章");
    if(!buckets[k]){ buckets[k] = []; order.push(k); }
    buckets[k].push(i);
  });
  return order.map(k => '<div class="hint" style="margin:10px 0 4px;font-weight:600">'
    + esc(k) + '（' + buckets[k].length + '）</div>'
    + buckets[k].map(issueHtml).join("")).join("");
}

function visible(){
  const q = (document.getElementById("q").value || "").trim();
  const fd = document.getElementById("fdepth").value;
  const fs = document.getElementById("fstatus").value;
  const fb = document.getElementById("fbook") ? document.getElementById("fbook").value : "";
  return (MAP.issues || []).filter(i => {
    const hay = i.text + " " + (i.positions || []).map(p => p.text).join(" ");
    return (!q || hay.indexOf(q) >= 0) && (!fd || i.depth === fd)
      && (!fs || i.status === fs) && (!fb || i.book === fb);
  });
}

function render(){
  if(VIEW === "timeline"){ renderTimeline(); return; }
  const e = MAP.evidence || {};
  const h = MAP.health || {};
  let warn = "";
  if(h.ok === false) warn += '<div class="note">账本有 ' + h.problems + ' 个结构问题，点上面的"自检"看。</div>';
  if(MAP.archive_due) warn += '<div class="note">有 ' + MAP.archive_due
    + ' 个已结案的问题闲置够久，可以收起（<a href="#" onclick="archiveDue();return false">一次收起</a>）。</div>';
  if((MAP.size_kb || 0) > 2048) warn += '<div class="note">账已经 ' + MAP.size_kb + ' KB，该考虑归档了。</div>';
  document.getElementById("warn").innerHTML = warn;

  const uh = (MAP.undo && MAP.undo[0]) ? MAP.undo[0].label : "";
  const ub = document.getElementById("undobtn");
  if(ub){ ub.textContent = uh ? ("撤销：" + uh) : "撤销上一步"; ub.title = uh || "没有可撤销的操作"; }
  document.getElementById("ev").innerHTML = [
    (e.rounds||0) + " 个问题",
    (MAP.stats && MAP.stats.by_type ? (MAP.stats.by_type.position||0) : 0) + " 条说法",
    (e.settled_positions||0) + " 条已定",
    (e.open_issues||0) + " 个未结"
  ].map(x=>"<span>"+esc(x)+"</span>").join("");

  renderRecent();
  const fbSel = document.getElementById("fbook");
  if(fbSel){
    const books = [];
    (MAP.issues||[]).forEach(i => { if(i.book && books.indexOf(i.book) < 0) books.push(i.book); });
    const cur = fbSel.value;
    fbSel.innerHTML = '<option value="">全部书</option>'
      + books.map(b => '<option>'+esc(b)+'</option>').join("");
    fbSel.value = cur && books.indexOf(cur) >= 0 ? cur : "";
  }
  const openN = (MAP.issues || []).filter(i => i.status !== "settled").length;
  document.title = "批评账" + (openN ? " (" + openN + ")" : "");
  const vis = visible();
  const shown = vis.slice(0, LIMIT);
  saveUI();
  document.getElementById("cnt").textContent = vis.length + " / " + (MAP.issues||[]).length + " 个";
  const listHtml = renderIssues(shown);
  document.getElementById("issues").innerHTML = (listHtml
    || '<div class="empty">没有符合条件的。清空搜索试试。</div>')
    + (vis.length > LIMIT
        ? '<button style="width:100%;margin-top:6px" onclick="more()">还有 '
          + (vis.length - LIMIT) + ' 个，加载更多</button>' : '');

  if(!SEL){ document.getElementById("detail").innerHTML=
    '<div class="empty"><strong>三步就能用：</strong><ol style="margin:8px 0 0 18px;padding:0">'
    +'<li>左上写一句"这处哪里不对"，点记下</li>'
    +'<li>点开这个问题，写一条具体写法</li>'
    +'<li>觉得哪条对，点定为现行；不对就否掉</li></ol>'
    +'<p style="margin-top:10px">拿不准层级就先记表层，之后能改。</p></div>'; return; }
  const iss = (MAP.issues||[]).find(x=>x.id===SEL);
  if(!iss){ document.getElementById("detail").innerHTML='<div class="empty">左边选一个问题。</div>'; return; }

  const others = (iss.positions||[]).filter(p=>p.status!=="superseded");
  const posHtml = (iss.positions||[]).length ? (iss.positions||[]).map(p=>{
    const args = (p.args||[]).map(a=>'<div class="arg '+(a.stance==="pro"?"pro":"con")+'">'
      +'<span class="mark">'+(a.stance==="pro"?"支持":"反对")+'</span>'+esc(a.text)+'</div>').join("");
    const opts = others.filter(o=>o.id!==p.id)
      .map(o=>'<option value="'+o.id+'">'+esc(o.text.slice(0,18))+'</option>').join("");
    const canSup = opts ? '<select id="sp-'+p.id+'" style="width:150px"><option value="">被哪条取代？</option>'+opts+'</select>'
      +'<button onclick="supersede(\\''+p.id+'\\')">取代它</button>' : "";
    return '<div class="pos '+(p.status==="accepted"?"st-ok":p.status==="rejected"?"st-no":p.status==="superseded"?"st-old":"")+'">'
      +'<div class="row"><span class="badge '+(SC[p.status]||"")+'">'+(ST[p.status]||p.status)+'</span>'
      +'<span class="ptext '+(p.status==="superseded"?"struck":"")+'">'+esc(p.text)+'</span></div>'
      +(p.where ? '<div class="meta">'+esc(p.where)+'</div>' : '')
      +(p.quote ? '<div class="row" style="margin-top:4px"><span class="hint">原文：'+esc(p.quote.slice(0,40))+'</span>'
        + '<button onclick="showContext(\''+p.id+'\')">看上下文</button></div>' : '')
      +args
      +'<div class="row" style="margin-top:7px">'
      +'<input id="ag-'+p.id+'" placeholder="支持或反对它的理由" style="flex:1;min-width:140px">'
      +'<select id="st-'+p.id+'" style="width:74px"><option value="con">反对</option><option value="pro">支持</option></select>'
      +'<button onclick="argue(\\''+p.id+'\\')">写进</button>'
      +'<button onclick="decide(\\''+p.id+'\\',\\'accepted\\')">定为现行</button>'
      +'<button onclick="decide(\\''+p.id+'\\',\\'rejected\\')">否掉</button>'
      +'<button onclick="revise(\\''+p.id+'\\')">改这条</button>'
      +'<button onclick="showVersions(\\''+p.id+'\\')">版本</button>'
      +canSup+'</div></div>';
  }).join("") : '<div class="empty">还没有候选写法。在下面写第一条。</div>';

  const open = iss.status !== "settled";
  document.getElementById("detail").innerHTML =
    '<div class="row"><span class="depth d-'+(iss.depth||"surface")+'">'+(DEP[iss.depth]||"?")+'</span>'
    +'<strong style="flex:1;font-size:15px">'+esc(iss.text)+'</strong>'
    +'<button onclick="'+(open?"settle":"reopen")+'(\\''+iss.id+'\\')">'+(open?"结案":"重开")+'</button></div>'
    +'<div class="meta">'+iss.id+'</div>'
    +'<div style="margin-top:12px">'+posHtml+'</div>'
    +'<div style="margin-top:12px;border-top:1px dashed var(--line);padding-top:10px">'
    +'<label>给这个问题提一条写法</label>'
    +'<div class="row"><input id="newpos" placeholder="具体怎么写（例如：删掉点题段，只留物象）" style="flex:1">'
    +'<button class="primary" onclick="addPos(\\''+iss.id+'\\')">加进去</button></div></div>';
}

function more(){ LIMIT += 50; render(); }

function toggleRecent(){
  const b = document.getElementById("recent");
  b.style.display = (b.style.display === "none") ? "block" : "none";
}

function pick(id){ SEL = id; render(); }

async function togglePick(){
  const box = document.getElementById("picker");
  if(box.style.display !== "none"){ box.style.display = "none"; return; }
  box.style.display = "block";
  const j = await api("/api/sources");
  if(!j) return;
  const rows = j.sources || [];
  document.getElementById("pfile").innerHTML = rows.length
    ? rows.map(s => '<option value="'+esc(s.path)+'">'+esc(s.name)+'（'+s.paragraphs+' 段）</option>').join("")
    : '<option value="">启动时没给 --texts，读不到正文</option>';
  loadParas();
}

async function loadParas(){
  const f = document.getElementById("pfile").value;
  const box = document.getElementById("paras");
  if(!f){ box.innerHTML = ""; return; }
  const j = await api("/api/paragraphs?file=" + encodeURIComponent(f));
  if(!j || !j.paragraphs){ box.innerHTML = '<div class="empty">读不到段落</div>'; return; }
  window.__paras = j.paragraphs;
  box.innerHTML = j.paragraphs.map((t2, i) =>
    '<div class="issue" onclick="usePara('+i+')">'+esc(t2.slice(0, 70))+'</div>').join("")
    || '<div class="empty">这篇没有段落</div>';
}

function usePara(i){
  const t2 = (window.__paras || [])[i] || "";
  if(window.__pickFor){
    const pid = window.__pickFor;
    window.__pickFor = null;
    document.getElementById("picker").style.display = "none";
    api("/api/requote", {position: pid, quote: t2.slice(0, 200)}).then(ok => {
      if(ok){ toast("锚点已换成这句"); reload(true); }
    });
    return;
  }
  document.getElementById("quote").value = t2.slice(0, 160);
  toast("已填入原文");
}

async function requoteFor(pid){
  window.__pickFor = pid;
  const box = document.getElementById("picker");
  box.style.display = "block";
  const j = await api("/api/sources");
  if(!j) return;
  const rows = j.sources || [];
  document.getElementById("pfile").innerHTML = rows.length
    ? rows.map(s => '<option value="'+esc(s.path)+'">'+esc(s.name)+'（'+s.paragraphs+' 段）</option>').join("")
    : '<option value="">启动时没给 --texts，读不到正文</option>';
  loadParas();
}

async function showContext(pid){
  const j = await api("/api/context?position=" + encodeURIComponent(pid));
  if(!j) return;
  const box = document.getElementById("drift");
  if(!j.found){ box.innerHTML = '<div class="hint" style="margin-top:6px">'+esc(j.why || "找不到")+'</div>'; return; }
  box.innerHTML = '<div class="pos"><div class="meta">'+esc(j.name)+' · 第 '+(j.index+1)+' 段</div>'
    + (j.before ? '<div class="meta">… '+esc(j.before.slice(0,70))+'</div>' : '')
    + '<div class="ptext">'+esc(j.text.slice(0,200))+'</div>'
    + (j.after ? '<div class="meta">'+esc(j.after.slice(0,70))+' …</div>' : '')
    + '</div>';
}

let CH = [];
async function loadChapters(){
  const j = await api("/api/chapters");
  if(!j) return;
  CH = j.chapters || [];
  const books = [];
  CH.forEach(x => { if(books.indexOf(x.book) < 0) books.push(x.book); });
  const sel = document.getElementById("book");
  sel.innerHTML = '<option value="">不指定书</option>'
    + books.map(b => '<option>'+esc(b)+'</option>').join("");
  fillChapters();
}
function fillChapters(){
  const b = document.getElementById("book").value;
  const cs = CH.filter(x => x.book === b).map(x => x.chapter);
  document.getElementById("chapter").innerHTML = '<option value="">不指定章</option>'
    + cs.map(c => '<option>'+esc(c)+'</option>').join("");
}

async function addIssue(){
  const t = document.getElementById("txt").value.trim();
  if(!t){ toast("先写一句"); return; }
  const body = {text: t, depth: document.getElementById("depth").value, scope: "book"};
  const book = document.getElementById("book").value;
  const ch = document.getElementById("chapter").value.trim();
  const term = document.getElementById("term").value.trim();
  const quote = document.getElementById("quote").value.trim();
  if(book) body.book = book;
  if(ch){ body.chapter = parseInt(ch,10); body.scope = term ? "term" : "chapter"; }
  if(term) body.term = term;
  if(quote) body.quote = quote;
  if(!(await api("/api/issue", body))) return;
  document.getElementById("txt").value = "";
  document.getElementById("term").value = "";
  document.getElementById("quote").value = "";
  toast("记下了");
  reload(true);
}

async function addPos(issue){
  const v = document.getElementById("newpos").value.trim();
  if(!v){ toast("写一条写法"); return; }
  if(!(await api("/api/position", {issue: issue, text: v}))) return;
  reload(true);
}

async function argue(pid){
  const v = document.getElementById("ag-" + pid).value.trim();
  if(!v){ toast("写一句理由"); return; }
  const stance = document.getElementById("st-" + pid).value;
  if(!(await api("/api/argument", {position: pid, text: v, stance: stance}))) return;
  reload(true);
}

async function decide(pid, status){
  if(!(await api("/api/decide", {position: pid, status: status}))) return;
  toast(status === "accepted" ? "已定为现行" : "已否");
  reload(true);
}

async function supersede(pid){
  const sel = document.getElementById("sp-" + pid);
  const oldId = sel ? sel.value : "";
  if(!oldId){ toast("先选被取代的那条"); return; }
  if(!(await api("/api/supersede", {old: oldId, new: pid}))) return;
  toast("已标注取代");
  reload(true);
}

async function toggleView(){
  const btn = document.getElementById("viewbtn");
  if(VIEW === "issues"){
    VIEW = "timeline"; TIMELINE = ALL.slice().reverse();
    btn.textContent = "回问题列表";
    renderTimeline();
  } else {
    VIEW = "issues";
    btn.textContent = "看时间线";
    render();
  }
}

function renderRecent(){
  const box = document.getElementById("recent");
  if(!box) return;
  const rows = ALL.slice(-5).reverse();
  document.getElementById("rcnt").textContent = ALL.length ? ("共 " + ALL.length + " 步") : "";
  box.innerHTML = rows.map(r =>
    '<div class="issue" onclick="pick(\\''+r.issue+'\\')">'
    + '<span class="hint">'+esc((r.at||"").slice(5,16))+'</span> '
    + '<span class="badge">'+esc(r.label)+(r.version > 1 ? ' v'+r.version : '')+'</span> '
    + esc(r.text) + '</div>').join("") || '<div class="empty">还没有动作</div>';
}

function renderTimeline(){
  document.getElementById("cnt").textContent = TIMELINE.length + " 步";
  document.getElementById("issues").innerHTML = TIMELINE.map(r =>
    '<div class="issue" onclick="pick(\\''+r.issue+'\\')">'
    + '<span class="hint">'+esc((r.at||"").slice(5,16))+'</span> '
    + '<span class="badge">'+esc(r.label)+(r.version > 1 ? ' v'+r.version : '')+'</span> '
    + esc(r.text) + '</div>').join("")
    || '<div class="empty">还没有记录</div>';
}

async function copyPrompt(){
  const j = await api("/api/prompt");
  if(!j) return;
  try{
    await navigator.clipboard.writeText(j.text || "");
    toast("已复制，可以直接贴");
  }catch(e){
    const ta = document.createElement("textarea");
    ta.value = j.text || "";
    document.body.appendChild(ta);
    ta.select();
    try{ document.execCommand("copy"); toast("已复制"); }
    catch(e2){ toast("复制失败，用"看注入块"手动选"); }
    ta.remove();
  }
}

async function showPrompt(onlyOpen){
  const j = await api("/api/prompt" + (onlyOpen ? "?only=open" : ""));
  if(!j) return;
  document.getElementById("drift").innerHTML =
    '<div class="hint" style="margin-top:6px">'
    + (onlyOpen ? "只带未结问题的版本：" : "下一次讨论会带上的内容：") + '</div>'
    + '<pre style="white-space:pre-wrap;background:#fff;border:1px solid var(--line);'
    + 'border-radius:8px;padding:10px;margin-top:6px;font-size:12.5px">'
    + esc(j.text || "（账是空的）") + '</pre>';
}

async function selfCheck(){
  const j = await api("/api/repair");
  if(!j) return;
  const box = document.getElementById("drift");
  if(j.ok){ box.innerHTML = ""; toast("账本没问题（" + j.nodes + " 个节点）"); return; }
  box.innerHTML = '<div class="hint" style="margin-top:6px">自检发现 '
    + j.problems.length + ' 个问题（能就地处理的给了按钮）：</div>'
    + j.problems.map(p => '<div class="issue"><span class="badge b-no">' + esc(p.kind)
      + '</span> ' + esc(p.detail)
      + (p.options || []).filter(o => o.action === "reattach").map(o =>
          '<div style="margin-top:4px"><button onclick="reattach(\\''+p.target+'\\',\\''+o.issue+'\\')">'
          + esc(o.label) + '</button></div>').join("")
      + (p.options || []).filter(o => o.action === "resolve_double").map(o =>
          '<div style="margin-top:4px"><button onclick="resolveDouble(\\''+o.issue+'\\',\\''+o.keep+'\\')">'
          + esc(o.label) + '</button></div>').join("")
      + '</div>').join("");
}

async function resolveDouble(issue, keep){
  if(!(await api("/api/resolve_double", {issue: issue, keep: keep}))) return;
  toast("已定夺");
  selfCheck();
  reload(true);
}

async function reattach(pid, iid){
  if(!(await api("/api/reattach", {position: pid, issue: iid}))) return;
  toast("已重新挂接");
  selfCheck();
  reload(true);
}

async function verifyAll(){
  document.getElementById("anch").textContent = "正在查…";
  const j = await api("/api/verify");
  if(!j){ document.getElementById("anch").textContent = ""; return; }
  if(!j.checked){
    document.getElementById("anch").textContent = "账里还没有带原文的写法";
    return;
  }
  document.getElementById("anch").textContent =
    "锚点：查 " + j.checked + "，对上 " + j.ok + "，漂了 " + j.missing.length
    + "（语料 " + j.corpus_files + " 份）";
  if(j.missing.length){
    document.getElementById("drift").innerHTML =
      '<div class="hint" style="margin-top:6px">锚点在正文里找不到了（点一条去处理）：</div>'
      + j.missing.map(m => '<div class="issue" onclick="pick(\''+m.issue+'\')">'
        + '<span class="badge b-no">漂了</span> ' + esc(m.text)
        + (m.book ? ' · ' + esc(m.book) : '') + '</div>').join("");
    toast("有 " + j.missing.length + " 条在正文里找不到了");
  } else {
    document.getElementById("drift").innerHTML = "";
  }
}

async function revise(pid){
  const v = prompt("改成什么：", "");
  if(v === null) return;
  if(!v.trim()){ toast("空的，不算改"); return; }
  if(!(await api("/api/revise", {position: pid, text: v.trim()}))) return;
  toast("已生成新版本，旧的作废");
  reload(true);
}

async function showVersions(pid){
  const j = await api("/api/versions?position=" + encodeURIComponent(pid));
  if(!j) return;
  const rows = j.versions || [];
  document.getElementById("drift").innerHTML = '<div class="hint" style="margin-top:6px">版本链（从旧到新）：</div>'
    + rows.map((v, i) => '<div class="issue"><span class="badge">' + (i+1) + '</span> '
      + esc(v.text.slice(0, 70)) + ' <span class="hint">' + esc(v.status) + '</span></div>').join("")
    || '<div class="empty">没有版本</div>';
}

async function settlePage(){
  const ids = visible().filter(i => i.status !== "settled").map(i => i.id);
  if(!ids.length){ toast("本页没有未结的"); return; }
  if(!(await api("/api/settle_many", {issues: ids}))) return;
  toast("已结案 " + ids.length + " 个");
  reload(true);
}

async function undo(){
  if(!(await api("/api/undo", {}))) return;
  toast("已撤销上一步");
  reload(true);
}

async function archiveDue(){
  if(!(await api("/api/archive_due", {}))) return;
  toast("已收起到期的问题");
  reload(true);
}

async function archiveIssue(id){
  if(!(await api("/api/archive", {issue: id}))) return;
  toast("已收起（账还在，只是列表不显示）");
  SEL = null;
  reload(true);
}

async function settle(id){ if(await api("/api/settle", {issue: id})){ toast("已结案"); reload(true); } }
async function reopen(id){ if(await api("/api/reopen", {issue: id})){ toast("已重开"); reload(true); } }

let SIG = "";
async function poll(){
  const j = await api("/api/signature");
  if(j && j.sig && j.sig !== "empty"){
    if(SIG && j.sig !== SIG) reload(true);
    SIG = j.sig;
  }
  setTimeout(poll, 8000);
}

window.addEventListener("scroll", ()=>{
  if(VIEW !== "issues") return;
  if(window.innerHeight + window.scrollY >= document.body.offsetHeight - 320) more();
});

document.addEventListener("keydown", e=>{
  const tag = (e.target.tagName || "").toUpperCase();
  if(tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
  const openN = (MAP.issues || []).filter(i => i.status !== "settled").length;
  document.title = "批评账" + (openN ? " (" + openN + ")" : "");
  const vis = visible();
  if(!vis.length) return;
  const i = vis.findIndex(x => x.id === SEL);
  if(e.key === "ArrowDown" || e.key === "j"){
    e.preventDefault(); SEL = vis[(i + 1 + vis.length) % vis.length].id; render();
  } else if(e.key === "ArrowUp" || e.key === "k"){
    e.preventDefault(); SEL = vis[(i - 1 + vis.length) % vis.length].id; render();
  } else if(e.key === "n"){
    e.preventDefault(); document.getElementById("txt").focus();
  } else if(e.key === "/"){
    e.preventDefault(); document.getElementById("q").focus();
  } else if(e.key === "Escape"){
    SEL = null; document.getElementById("q").value = "";
    document.getElementById("drift").innerHTML = ""; render();
  }
});

document.getElementById("txt").addEventListener("keydown", e=>{
  if((e.ctrlKey||e.metaKey) && e.key === "Enter") addIssue();
});
loadChapters();
restoreUI();
reload(false);
poll();
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    root = "."
    books = ""
    texts = ""

    def log_message(self, *a):
        pass

    def _json(self, code, obj):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b"{}"
        try:
            obj = json.loads(raw.decode("utf-8"))
        except ValueError:
            return None
        return obj if isinstance(obj, dict) else None

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            data = PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if self.path.startswith("/api/sources"):
            rows = CS.list_sources(self.texts) if self.texts else []
            return self._json(200, {"sources": rows, "texts": self.texts or ""})

        if self.path.startswith("/api/paragraphs"):
            q = parse_qs(urlparse(self.path).query)
            raw = (q.get("file") or [""])[0]
            try:
                path = self._inside(raw)
            except ValueError as exc:
                return self._json(400, {"error": str(exc)})
            return self._json(200, {"paragraphs": CS.paragraphs(path)})

        if self.path.startswith("/api/prompt"):
            q = parse_qs(urlparse(self.path).query)
            try:
                b2 = int((q.get("budget") or ["1500"])[0])
            except ValueError:
                b2 = 1500
            only = "only=open" in self.path
            return self._json(200, {"text": CM.for_prompt(
                self.root, max(200, min(b2, 8000)), only), "only_open": only})

        if self.path.startswith("/api/archive_plan"):
            return self._json(200, {"plan": CM.archive_plan(self.root)})

        if self.path.startswith("/api/signature"):
            return self._json(200, CM.signature(self.root))

        if self.path.startswith("/api/chapters"):
            if "stats=1" in self.path:
                return self._json(200, {"chapters": CM.by_chapter(self.root)})
            return self._json(200, {"chapters": CM.list_chapters(
                self.root, self.books or None)})

        if self.path.startswith("/api/snapshot"):
            from utils import critique_map_viz as VIZ
            data = VIZ.build_html(self.root).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Disposition", "attachment; filename=critique-map.html")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if self.path.startswith("/api/timeline"):
            q = parse_qs(urlparse(self.path).query)
            try:
                n = int((q.get("n") or ["120"])[0])
            except ValueError:
                n = 120
            order = (q.get("order") or ["asc"])[0]
            return self._json(200, {"timeline": CM.timeline(
                self.root, max(1, min(n, 500)), "desc" if order == "desc" else "asc")})

        if self.path.startswith("/api/versions"):
            q = parse_qs(urlparse(self.path).query)
            pid = (q.get("position") or [""])[0]
            return self._json(200, {"versions": CM.versions(self.root, pid)})

        if self.path.startswith("/api/context"):
            q = parse_qs(urlparse(self.path).query)
            pid = (q.get("position") or [""])[0]
            nodes, _ = CM.load(self.root)
            pos = nodes.get(pid)
            if not pos or pos.get("type") != "position":
                return self._json(404, {"error": "找不到这条写法"})
            a = pos.get("anchor") or {}
            if not self.texts:
                return self._json(200, {"found": False, "why": "启动时没给 --texts"})
            hit = CS.locate(self.texts, a.get("quote") or "", a.get("book") or "")
            if not hit:
                return self._json(200, {"found": False, "why": "正文里找不到这句"})
            hit["found"] = True
            return self._json(200, hit)

        if self.path.startswith("/api/repair"):
            return self._json(200, CM.repair_options(self.root))
        if self.path.startswith("/api/doctor"):
            return self._json(200, CM.doctor(self.root))
        if self.path.startswith("/api/verify"):
            return self._json(200, CM.verify_anchors(
                self.root, self.texts or None, self.books or None))
        if self.path.startswith("/api/export"):
            fmt = "prompt" if "fmt=prompt" in self.path else "md"
            if fmt == "prompt":
                q = parse_qs(urlparse(self.path).query)
                try:
                    budget = int((q.get("budget") or ["1500"])[0])
                except ValueError:
                    budget = 1500
                text, name = CM.for_prompt(self.root, max(200, min(budget, 8000))), "critique-prompt.txt"
            else:
                verified = None
                if "verify=1" in self.path:
                    vr = CM.verify_anchors(self.root, self.texts or None)
                    verified = {x["position"]: x["state"] for x in vr["rows"]}
                text, name = CM.export_markdown(self.root, verified), "critique.md"
            data = (text or "").encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Disposition", "attachment; filename=%s" % name)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if self.path.startswith("/api/map"):
            return self._json(200, self._map())
        self._json(404, {"error": "没有这个路径"})

    def do_POST(self):
        body = self._body()
        if body is None:
            return self._json(400, {"error": "请求体不是 JSON 对象"})
        try:
            return self._dispatch(self.path, body)
        except ValueError as exc:
            return self._json(400, {"error": str(exc)})

    # ------------------------------------------------------------ 组装
    def _inside(self, raw):
        """文件必须在 --texts 目录内，防越界读。"""
        if not self.texts:
            raise ValueError("启动时没给 --texts")
        base = Path(self.texts).resolve()
        p = Path(raw).resolve()
        try:
            p.relative_to(base)
        except ValueError:
            raise ValueError("文件不在正文目录里")
        if not p.is_file():
            raise ValueError("文件不存在")
        return p

    def _map(self):
        rows = CM.tree(self.root)
        issues = []
        for iss in rows:
            shots = []
            for p in iss.get("positions") or []:
                a = p.get("anchor") or {}
                where = []
                if a.get("book"):
                    where.append(a["book"])
                if a.get("chapter"):
                    where.append("第 %s 章" % a["chapter"])
                if a.get("term"):
                    where.append("词：" + a["term"])
                shots.append({
                    "id": p["id"], "text": p["text"], "status": p.get("status"),
                    "quote": a.get("quote") or "",
                    "version": p.get("version") or 1,
                    "where": " · ".join(where),
                    "args": [{"text": x["text"], "stance": x["stance"]}
                             for x in p.get("arguments") or []],
                })
            ia = iss.get("anchor") or {}
            issues.append({
                "id": iss["id"], "text": iss["text"], "depth": iss.get("depth"),
                "status": iss.get("status"), "book": ia.get("book") or "",
                "parent": iss.get("parent") or "",
                "chapter": ia.get("chapter"), "positions": shots,
            })
        d = CM.doctor(self.root)
        sig = CM.signature(self.root)
        return {"issues": issues, "evidence": CM.evidence(self.root),
                "stats": CM.stats(self.root),
                "health": {"ok": d["ok"], "problems": len(d["problems"])},
                "archive_due": len(CM.archive_plan(self.root)),
                "size_kb": round(sig["size"] / 1024.0, 1),
                "undo": CM.undo_history(self.root, 1)}

    def _dispatch(self, path, b):
        if path == "/api/issue":
            e = CM.say(self.root, b.get("text", ""),
                       depth=b.get("depth") or "surface",
                       scope=b.get("scope") or "book",
                       chapter=b.get("chapter"), term=b.get("term") or "",
                       quote=b.get("quote") or "", book=b.get("book") or "")
            return self._json(200, {"ok": True, "id": e["id"]})

        if path == "/api/position":
            e = CM.propose(self.root, b.get("issue", ""), b.get("text", ""))
            return self._json(200, {"ok": True, "id": e["id"]})

        if path == "/api/argument":
            e = CM.argue(self.root, b.get("position", ""), b.get("text", ""),
                         stance=b.get("stance") or "con")
            return self._json(200, {"ok": True, "id": e["id"]})

        if path == "/api/decide":
            pid, st = b.get("position", ""), b.get("status", "")
            if st == "accepted":
                conflict = self._current_conflict(pid)
                if conflict:
                    return self._json(409, {
                        "error": "这个问题已有一条现行说法，先让新的取代旧的",
                        "conflict": conflict})
            CM.decide(self.root, pid, st, by="author")
            return self._json(200, {"ok": True})

        if path == "/api/archive_due":
            r = CM.archive_all_due(self.root)
            return self._json(200, {"ok": True, "archived": r["archived"]})

        if path == "/api/requote":
            CM.requote(self.root, b.get("position", ""), b.get("quote", ""),
                       b.get("chapter"))
            return self._json(200, {"ok": True})

        if path == "/api/archive":
            CM.archive(self.root, b.get("issue", ""))
            return self._json(200, {"ok": True})

        if path == "/api/resolve_double":
            r = CM.resolve_double(self.root, b.get("issue", ""), b.get("keep", ""))
            return self._json(200, {"ok": True, "superseded": r["superseded"]})

        if path == "/api/reattach":
            CM.reattach(self.root, b.get("position", ""), b.get("issue", ""))
            return self._json(200, {"ok": True})

        if path == "/api/revise":
            e = CM.revise(self.root, b.get("position", ""), b.get("text", ""),
                          quote=b.get("quote") or "")
            return self._json(200, {"ok": True, "id": e["id"]})

        if path == "/api/settle_many":
            return self._json(200, CM.settle_many(self.root, b.get("issues") or []))

        if path == "/api/supersede":
            CM.supersede(self.root, b.get("old", ""), b.get("new", ""), by="author")
            return self._json(200, {"ok": True})

        if path == "/api/undo":
            return self._json(200, CM.undo(self.root, by="author"))

        if path == "/api/settle":
            CM.settle_issue(self.root, b.get("issue", ""), by="author")
            return self._json(200, {"ok": True})

        if path == "/api/reopen":
            CM.reopen(self.root, b.get("issue", ""), by="author",
                      reason=b.get("reason") or "")
            return self._json(200, {"ok": True})

        return self._json(404, {"error": "没有这个接口"})

    def _current_conflict(self, pid):
        """同一个 issue 下只能有一条现行。"""
        nodes, _ = CM.load(self.root)
        me = nodes.get(pid)
        if not me:
            return None
        for n in nodes.values():
            if (n["type"] == "position" and n.get("issue") == me.get("issue")
                    and n.get("status") == "accepted" and n["id"] != pid
                    and not n.get("superseded_by")):
                return n["id"]
        return None


def make_server(root=".", port=0, books="", texts=""):
    handler = type("H", (Handler,), {"root": str(root), "books": str(books or ""),
                                     "texts": str(texts or "")} )
    return ThreadingHTTPServer(("127.0.0.1", port), handler)


def main(argv=None):
    ap = argparse.ArgumentParser(description="批评账本地原型（只监听 127.0.0.1）")
    ap.add_argument("--root", default=".")
    ap.add_argument("--port", type=int, default=8767)
    ap.add_argument("--books", default="", help="真实书的目录（默认 <root>/data/books）")
    ap.add_argument("--texts", default="", help="正文语料目录，供锚点复验（可含 docx）")
    a = ap.parse_args(argv)
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        busy = probe.connect_ex(("127.0.0.1", a.port)) == 0
    finally:
        probe.close()
    if busy:
        print("端口 %d 已被占用 —— 可能上一次没关。先关掉那个窗口再起。" % a.port)
        return 3
    srv = make_server(a.root, a.port, a.books, a.texts)
    host, port = srv.server_address
    print("批评账原型已起： http://%s:%d" % (host, port))
    print("数据：%s" % (Path(a.root) / CM.REL_PATH))
    print("Ctrl+C 结束（不会写回任何其它文件）")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已停。")
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
