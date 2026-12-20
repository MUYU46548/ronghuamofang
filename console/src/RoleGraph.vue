<script setup>
// 角色关系可视化的**渲染层 + 关系编辑**（2026-12-20，问卷 T2=A）。
//
// 设计取舍：
// - 保留只读渲染器的取数/别名/幽灵/分级/locked：纯展示组件取数在父级 App.vue，props 收
//   `setting` / `appearances` / `alias` / `api`；数据装配全部委托 roleGraphData.js；
// - 关系编辑改的是**覆盖层**（relationOverrides.js -> data/setting/relationOverrides.json），
//   不改 setting.json 原文；buildGraph 装配后把类型/自定义名/强度/隐藏盖上去；
// - SVG 由 d3 直接持有（命令式），不用 Vue 渲染每次 tick —— 60fps 下 Vue 重渲染不值当；
//   只有“选中角色 / 选中的关系 / 编辑面板”走 Vue 响应式；
// - 主题色一律走 style.css 的 --viz-* / --accent / --border / --muted 等变量。
import { ref, computed, watch, onMounted, onUnmounted, nextTick } from "vue";
import {
  forceSimulation, forceLink, forceManyBody, forceCenter, forceCollide, forceX, forceY,
} from "d3-force";
import { drag } from "d3-drag";
import { zoom, zoomIdentity, zoomTransform } from "d3-zoom";
import { scaleSqrt } from "d3-scale";
import { select } from "d3-selection";
import { buildGraph, levelStyle, neighborsOf } from "./roleGraphData.js";
import { RELATION_TYPES, relationTypeOf } from "./relationTypes.js";
import {
  emptyOverrides, normalizeOverrides, findOverride, setLinkOverride, displayStrength, pairKey,
} from "./relationOverrides.js";
import UiButton from "./components/ui/UiButton.vue";

const props = defineProps({
  setting: { type: Object, default: null },
  appearances: { type: Object, default: null },
  alias: { type: Object, default: () => ({}) },
  api: { type: Function, default: null },
});
const emit = defineEmits(["refresh"]);

const wrap = ref(null);
const svgHost = ref(null);
const err = ref("");
const showUnmatched = ref(false);
const busyRefresh = ref(false);

const typeChoices = RELATION_TYPES;

// ---------- 覆盖层 / 编辑状态（2026-12-20） ----------
const overrides = ref(emptyOverrides());
const overridesMtime = ref(null);
const overridesLoaded = ref(false);
const loadError = ref("");
const saveState = ref("idle");          // idle | dirty | saving | saved | error
const saveError = ref("");
const editMode = ref(false);
const undoStack = ref([]);
const redoStack = ref([]);
const batchKeys = ref([]);
const batchType = ref("other");
const customLabelDraft = ref("");
const strengthDraft = ref(50);
const savedSnapshot = ref(JSON.stringify(emptyOverrides()));
let saveTimer = null;
let savingNow = false;
let pendingSave = false;

const graph = computed(() => buildGraph(props.setting, props.appearances, props.alias, overrides.value));
const stats = computed(() => graph.value.stats);
const candidates = computed(() => graph.value.candidates);
const overrideCount = computed(() => (overrides.value.links || []).length);
const dirty = computed(() => JSON.stringify(overrides.value) !== savedSnapshot.value);

// 未匹配名按**名称**归并（同一名字可能被多个角色引用），并列出引用来源
const unmatchedGroups = computed(() => {
  const m = new Map();
  for (const u of graph.value.unmatched) {
    if (!m.has(u.name)) m.set(u.name, { name: u.name, from: [], sample: "" });
    const g = m.get(u.name);
    if (!g.from.includes(u.from)) g.from.push(u.from);
    if (!g.sample && u.detail) g.sample = u.detail;
  }
  return [...m.values()].sort((a, b) => b.from.length - a.from.length
    || a.name.localeCompare(b.name, "zh"));
});

// 选中：用 key 指向图里的节点/边，覆盖层变化后仍然是同一对象的新副本
const selNodeKey = ref("");
const selLinkKey = ref("");
const sel = computed(() => (selNodeKey.value
  ? graph.value.nodes.find((n) => n.key === selNodeKey.value) || null : null));
const selLink = computed(() => (selLinkKey.value
  ? graph.value.links.find((l) => l.key === selLinkKey.value) || null : null));

const selLinks = computed(() => {
  if (!sel.value) return [];
  const k = sel.value.key;
  return graph.value.links
    .filter((l) => (l.source === k || l.target === k))
    .map((l) => ({
      key: l.key,
      other: l.source === k ? l.target : l.source,
      entries: l.entries,
      type: l.type,
      link: l,
    }))
    .sort((a, b) => a.other.localeCompare(b.other, "zh"));
});

const hiddenOverrides = computed(() => (overrides.value.links || []).filter((h) => h.hidden === true));
const canEdit = computed(() => !!props.api && overridesLoaded.value);

const saveLabel = computed(() => {
  if (saveState.value === "saving") return "保存中…";
  if (saveState.value === "error") return "保存失败";
  if (dirty.value || saveState.value === "dirty") return "待保存…";
  if (saveState.value === "saved") return "已保存";
  return "";
});

function typeLabelOf(type, label) {
  const t = relationTypeOf(type);
  return type === "custom" && label ? t.label + "：" + label : t.label;
}

function linkTypeLabel(l) {
  return typeLabelOf(l.type, l.label);
}

// ---------- 覆盖层读写（走 nf_api；mtime 指纹 + 备份在服务端） ----------
async function loadOverrides() {
  loadError.value = "";
  if (!props.api) {
    overrides.value = emptyOverrides();
    savedSnapshot.value = JSON.stringify(overrides.value);
    overridesMtime.value = null;
    overridesLoaded.value = true;
    saveState.value = "saved";
    return true;
  }
  try {
    const r = await props.api("/setting/relation_overrides");
    if (r.status === 200 && r.data && r.data.ok !== false) {
      const raw = (r.data.overrides && typeof r.data.overrides === "object")
        ? r.data.overrides : r.data;
      overrides.value = normalizeOverrides(raw);
      overridesMtime.value = (r.data.mtime === undefined ? null : r.data.mtime);
      savedSnapshot.value = JSON.stringify(overrides.value);
      undoStack.value = [];
      redoStack.value = [];
      batchKeys.value = [];
      overridesLoaded.value = true;
      saveState.value = "saved";
      saveError.value = "";
      return true;
    }
    loadError.value = "读不到关系覆盖层（HTTP " + r.status + "）"
      + (r.data?.error ? "：" + r.data.error : "");
    overridesLoaded.value = false;
    return false;
  } catch (e) {
    loadError.value = "读不到关系覆盖层：" + (e?.message || e);
    overridesLoaded.value = false;
    return false;
  }
}

function scheduleSave(delay = 500) {
  if (!props.api || !overridesLoaded.value) return;
  saveState.value = "dirty";
  if (saveTimer) clearTimeout(saveTimer);
  saveTimer = setTimeout(() => {
    saveTimer = null;
    flushSave();
  }, delay);
}

async function flushSave() {
  if (!props.api || !overridesLoaded.value) return;
  if (savingNow) { pendingSave = true; return; }
  const payload = normalizeOverrides(overrides.value);
  const payloadStr = JSON.stringify(payload);
  if (payloadStr === savedSnapshot.value && saveState.value !== "error") {
    saveState.value = "saved";
    return;
  }
  savingNow = true;
  saveState.value = "saving";
  saveError.value = "";
  try {
    const r = await props.api("/setting/relation_overrides", "POST", {
      overrides: payload,
      expected_mtime: overridesMtime.value,
    });
    if (r.status === 200 && r.data && r.data.ok !== false) {
      if (r.data.mtime !== undefined) overridesMtime.value = r.data.mtime;
      savedSnapshot.value = payloadStr;
      saveState.value = "saved";
    } else {
      saveState.value = "error";
      saveError.value = (r.data?.error ? r.data.error : ("保存失败（HTTP " + r.status + "）"))
        + (r.data?.hint ? "；" + r.data.hint : "");
    }
  } catch (e) {
    saveState.value = "error";
    saveError.value = "保存失败：" + (e?.message || e);
  } finally {
    savingNow = false;
    const cur = JSON.stringify(overrides.value);
    if (pendingSave || cur !== payloadStr) {
      pendingSave = false;
      if (saveState.value !== "error") scheduleSave(0);
    }
  }
}

function saveNow() {
  if (saveTimer) { clearTimeout(saveTimer); saveTimer = null; }
  flushSave();
}

async function reloadOverrides() {
  if (saveTimer) { clearTimeout(saveTimer); saveTimer = null; }
  await loadOverrides();
}

// ---------- 编辑操作（全部经覆盖层；不改 setting.json） ----------
function snapshotNow() {
  return JSON.stringify(overrides.value);
}

function applyOverrideChange(next) {
  const prev = snapshotNow();
  const normalized = normalizeOverrides(next);
  const ns = JSON.stringify(normalized);
  if (ns === prev) return;
  undoStack.value = [...undoStack.value, prev].slice(-60);
  redoStack.value = [];
  overrides.value = normalized;
  scheduleSave();
}

function undo() {
  if (!undoStack.value.length) return;
  const cur = snapshotNow();
  const prev = undoStack.value[undoStack.value.length - 1];
  undoStack.value = undoStack.value.slice(0, -1);
  redoStack.value = [...redoStack.value, cur];
  overrides.value = normalizeOverrides(JSON.parse(prev));
  scheduleSave();
}

function redo() {
  if (!redoStack.value.length) return;
  const cur = snapshotNow();
  const next = redoStack.value[redoStack.value.length - 1];
  redoStack.value = redoStack.value.slice(0, -1);
  undoStack.value = [...undoStack.value, cur];
  overrides.value = normalizeOverrides(JSON.parse(next));
  scheduleSave();
}

/** 一条关系的基础覆盖条目：现有覆盖 > 图上的当前值；patch 只写要改的字段。 */
function entryForLink(link, patch = {}) {
  const existing = findOverride(overrides.value, link.source, link.target) || {};
  const type = patch.type !== undefined ? patch.type : (existing.type || link.type || "other");
  const label = type === "custom"
    ? String(patch.label !== undefined ? patch.label : (link.label || existing.label || "")).trim()
    : "";
  const strength = patch.strength !== undefined
    ? patch.strength
    : (typeof link.strength === "number" ? link.strength
      : (typeof existing.strength === "number" ? existing.strength : undefined));
  const entry = { source: link.source, target: link.target, type, label };
  if (strength !== undefined) entry.strength = Number(strength);
  if (patch.hidden === true || (patch.hidden === undefined && existing.hidden === true)) {
    entry.hidden = true;
  }
  return entry;
}

function updateLink(link, patch) {
  if (!link) return;
  applyOverrideChange(setLinkOverride(overrides.value, entryForLink(link, patch)));
}

function updateLinks(links, patchFor) {
  let next = overrides.value;
  for (const link of links) next = setLinkOverride(next, entryForLink(link, patchFor(link)));
  applyOverrideChange(next);
}

function toggleEditMode() {
  if (!editMode.value && !canEdit.value) return;
  editMode.value = !editMode.value;
  if (!editMode.value) {
    batchKeys.value = [];
    selLinkKey.value = "";
    saveNow();
  }
  applyHighlight();
}

function selectNode(key) {
  selLinkKey.value = "";
  selNodeKey.value = (selNodeKey.value === key) ? "" : key;
  batchKeys.value = [];
  applyHighlight();
}

function selectLink(key) {
  batchKeys.value = [];
  selNodeKey.value = "";
  selLinkKey.value = (selLinkKey.value === key) ? "" : key;
  applyHighlight();
}

function clearSelection() {
  selNodeKey.value = "";
  selLinkKey.value = "";
  batchKeys.value = [];
  applyHighlight();
}

/** 编辑模式下：点第一个角色选中；点第二个角色 = 连接/打开已有关系。 */
function onNodeClick(d) {
  if (!editMode.value) {
    selectNode(d.key);
    return;
  }
  if (!selNodeKey.value) {
    selectNode(d.key);
    return;
  }
  if (selNodeKey.value === d.key) {
    selNodeKey.value = "";
    batchKeys.value = [];
    applyHighlight();
    return;
  }
  const a = selNodeKey.value;
  const b = d.key;
  const existing = graph.value.links.find((l) =>
    (l.source === a && l.target === b) || (l.source === b && l.target === a));
  if (existing) {
    selectLink(existing.key);
    return;
  }
  const [x, y] = (a < b) ? [a, b] : [b, a];
  applyOverrideChange(setLinkOverride(overrides.value, {
    source: x, target: y, type: "other", label: "", strength: 50,
  }));
  selNodeKey.value = "";
  selLinkKey.value = pairKey(x, y);
  batchKeys.value = [];
  applyHighlight();
}

function onLinkClick(d) {
  selectLink(d.key);
}

function onBlankClick() {
  clearSelection();
}

function toggleBatch(key) {
  const i = batchKeys.value.indexOf(key);
  if (i >= 0) batchKeys.value = batchKeys.value.filter((k) => k !== key);
  else batchKeys.value = [...batchKeys.value, key];
}

function selectedLinks() {
  const keys = new Set(batchKeys.value);
  return graph.value.links.filter((l) => keys.has(l.key));
}

function onRowTypeChange(link, type) {
  updateLink(link, { type, label: type === "custom" ? (link.label || "") : "" });
}

function applyBatchType() {
  const picked = selectedLinks();
  if (!picked.length) return;
  const type = batchType.value;
  updateLinks(picked, () => ({ type, label: "" }));
  batchKeys.value = [];
}

function hideBatch() {
  const picked = selectedLinks();
  if (!picked.length) return;
  updateLinks(picked, () => ({ hidden: true }));
  batchKeys.value = [];
  if (picked.some((l) => l.key === selLinkKey.value)) selLinkKey.value = "";
}

function setSelectedType(type) {
  const l = selLink.value;
  if (!l) return;
  updateLink(l, { type, label: type === "custom" ? (customLabelDraft.value || l.label || "") : "" });
}

function commitCustomLabel() {
  const l = selLink.value;
  if (!l || l.type !== "custom") return;
  updateLink(l, { label: customLabelDraft.value });
}

function commitStrength() {
  const l = selLink.value;
  if (!l) return;
  updateLink(l, { strength: Number(strengthDraft.value) });
}

function hideSelectedLink() {
  const l = selLink.value;
  if (!l) return;
  updateLink(l, { hidden: true });
  selLinkKey.value = "";
  batchKeys.value = [];
  applyHighlight();
}

function restoreHidden(entry) {
  if (!entry) return;
  applyOverrideChange(setLinkOverride(overrides.value, { ...entry, hidden: false }));
}

function onKeydown(e) {
  const t = e.target;
  if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT"
    || t.isContentEditable)) return;
  const meta = e.ctrlKey || e.metaKey;
  if (meta && e.key.toLowerCase() === "z") {
    e.preventDefault();
    if (e.shiftKey) redo(); else undo();
  } else if (meta && e.key.toLowerCase() === "y") {
    e.preventDefault();
    redo();
  }
}

watch(graph, () => {
  if (selNodeKey.value && !graph.value.nodes.some((n) => n.key === selNodeKey.value)) {
    selNodeKey.value = "";
  }
  if (selLinkKey.value && !graph.value.links.some((l) => l.key === selLinkKey.value)) {
    selLinkKey.value = "";
  }
  if (batchKeys.value.length) {
    const keys = new Set(graph.value.links.map((l) => l.key));
    batchKeys.value = batchKeys.value.filter((k) => keys.has(k));
  }
});

watch(selLink, (l) => {
  if (l) {
    customLabelDraft.value = l.type === "custom" ? (l.label || "") : "";
    strengthDraft.value = displayStrength(l);
  } else {
    customLabelDraft.value = "";
    strengthDraft.value = 50;
  }
}, { immediate: true });

// ---------- d3 渲染 ----------
const STATUS_FILL = {
  // B4：节点底色改引用 --viz-node-*（暗色主题下由 style.css 换成 accent 调出来的深色），
  // 原来的近白 fill 在暗色主题上是一块块白斑。
  major: "var(--viz-node-1)", minor: "var(--viz-node-2)", background: "var(--viz-node-3)",
  absent: "var(--viz-node-4)", ghost: "var(--viz-node-5)",
};

let sim = null, gRoot = null, nodeSel = null, linkSel = null, linkHitSel = null, dragMoved = false;
let linkCopy = [];
let zoomBeh = null, viewW = 900, viewH = 580;
let userInteracted = false;   // 用户缩放/拖拽过之后就不再自动适配视口
let teardown = false;

function radiusScale(maxTotal) {
  // 出场次数 → 半径；无数据时全部同尺寸（8px）
  return scaleSqrt().domain([0, Math.max(1, maxTotal)]).range([8, 30]);
}

function lockBadge(g, r) {
  // 右上角锁形标（设定集 locked 硬约束可视化）：锁体 rect + 锁梁半圆
  const bw = Math.max(6.5, r * 0.55), bh = bw * 0.72;
  const bx = r * 0.45, by = -r - bh * 0.1;
  g.append("rect")
    .attr("x", bx).attr("y", by).attr("width", bw).attr("height", bh)
    .attr("rx", 1.5).style("fill", "var(--viz-gold)");
  g.append("path")
    .attr("d", `M${bx + bw * 0.2},${by} a${bw * 0.3},${bw * 0.3} 0 0 1 ${bw * 0.6},0`)
    .style("fill", "none").style("stroke", "var(--viz-gold)").attr("stroke-width", 1.2);
}

function endName(x) {
  if (x && typeof x === "object") return x.name || x.key || "";
  return String(x == null ? "" : x);
}

function linkWidth(d) {
  if (typeof d.strength === "number") {
    return 1.1 + Math.min(2.4, Math.abs(d.strength) / 40);
  }
  return d.entries && d.entries.length > 1 ? 2 : 1.4;
}

function linkTitle(d) {
  const lines = [`${endName(d.source)} ↔ ${endName(d.target)} · ${linkTypeLabel(d)}`];
  if (typeof d.strength === "number") lines.push("强度：" + d.strength);
  if (d.entries && d.entries.length) {
    lines.push(...d.entries.map((e) => `${e.from} → ${e.text}`));
  } else if (d.extra) {
    lines.push("（手动补充的关系；设定集原文未改）");
  }
  return lines.join("\n");
}

function applyHighlight() {
  if (!nodeSel || !linkSel) return;
  if (sel.value) {
    const nbr = neighborsOf(sel.value, linkCopy);
    nodeSel.attr("class", (d) => {
      let c = "rg-node" + (d.ghost ? " ghost" : "");
      if (nbr) c += nbr.has(d.key) ? (d.key === sel.value.key ? " sel" : " hl") : " dim";
      return c;
    });
    linkSel.attr("class", (d) => {
      let c = "rg-link" + (d.ghost ? " ghostlink" : "");
      if (nbr) {
        const k = sel.value.key;
        const active = (d.source.key === k || d.target.key === k) && nbr.has(d.source.key) && nbr.has(d.target.key);
        c += active ? " hl" : " dim";
      }
      return c;
    });
  } else if (selLink.value) {
    const k = selLink.value.key;
    const ends = new Set([selLink.value.source, selLink.value.target]);
    nodeSel.attr("class", (d) => {
      let c = "rg-node" + (d.ghost ? " ghost" : "");
      c += ends.has(d.key) ? " hl" : " dim";
      return c;
    });
    linkSel.attr("class", (d) => {
      let c = "rg-link" + (d.ghost ? " ghostlink" : "");
      c += d.key === k ? " sel hl" : " dim";
      return c;
    });
  } else {
    nodeSel.attr("class", (d) => "rg-node" + (d.ghost ? " ghost" : ""));
    linkSel.attr("class", (d) => "rg-link" + (d.ghost ? " ghostlink" : ""));
  }
}

function build(opts = {}) {
  err.value = "";
  const host = svgHost.value;
  if (!host) return;
  const settle = opts.settle !== false;
  const keepPositions = !!opts.keepPositions;
  const keepView = !!opts.keepView;

  const oldPositions = new Map();
  if (keepPositions && sim) {
    for (const n of sim.nodes()) {
      oldPositions.set(n.key, { x: n.x, y: n.y, fx: n.fx, fy: n.fy });
    }
  }
  const oldZoom = (keepView && zoomBeh) ? zoomTransform(host) : null;
  if (sim) { sim.stop(); sim = null; }

  const data = graph.value;
  const w = Math.max(560, wrap.value?.clientWidth || 900);
  // 画布高度跟着宽度走：太扁/太方都会让力导向图适配后两侧留大空白
  const h = Math.round(Math.min(640, Math.max(460, w * 0.5)));
  const root = select(host);
  root.selectAll("*").remove();
  const svg = root
    .attr("viewBox", `0 0 ${w} ${h}`)
    .attr("width", "100%")
    .attr("height", h);
  viewW = w;
  viewH = h;

  const nodes = data.nodes.map((n) => {
    const nn = { ...n };
    const p = oldPositions.get(n.key);
    if (p) { nn.x = p.x; nn.y = p.y; nn.fx = p.fx; nn.fy = p.fy; }
    return nn;
  });
  linkCopy = data.links.map((l) => ({ ...l }));
  const rScale = radiusScale(data.stats.maxTotal);

  // 缩放/平移容器
  gRoot = svg.append("g");
  let gLinks = gRoot.append("g").attr("class", "rg-links");
  let gNodes = gRoot.append("g").attr("class", "rg-nodes");

  if (!keepView) userInteracted = false;
  zoomBeh = zoom().scaleExtent([0.3, 3]).on("zoom", (ev) => {
    if (ev.sourceEvent) userInteracted = true;   // 只有用户操作才算，程序化 fit 不算
    gRoot.attr("transform", ev.transform);
  });
  svg.call(zoomBeh);
  if (oldZoom) svg.call(zoomBeh.transform, oldZoom);

  // 边：可见线只负责画，点击热区由下面的透明 line 承担
  linkSel = gLinks
    .selectAll("line.rg-link")
    .data(linkCopy)
    .join("line")
    .attr("class", (d) => "rg-link" + (d.ghost ? " ghostlink" : ""))
    .attr("data-src", (d) => endName(d.source))
    .attr("data-tgt", (d) => endName(d.target))
    .style("stroke", (d) => relationTypeOf(d.type).color)
    .attr("stroke-width", (d) => linkWidth(d))
    .attr("stroke-linecap", "round")
    .attr("opacity", 0.55)
    .attr("stroke-dasharray", (d) => (typeof d.strength === "number" && d.strength < 0 ? "5 4" : null))
    .style("pointer-events", "none");

  linkSel.append("title").text((d) => linkTitle(d));

  linkHitSel = gLinks
    .selectAll("line.rg-link-hit")
    .data(linkCopy)
    .join("line")
    .attr("class", "rg-link-hit")
    .attr("data-src", (d) => endName(d.source))
    .attr("data-tgt", (d) => endName(d.target))
    .attr("stroke-width", 18)
    .style("stroke", "transparent")
    .style("pointer-events", "stroke")
    .style("cursor", "pointer")
    .on("click", (ev, d) => {
      ev.stopPropagation();
      if (dragMoved) return;
      onLinkClick(d);
    });

  // 节点
  nodeSel = gNodes
    .selectAll("g")
    .data(nodes, (d) => d.key)
    .join("g")
    .attr("class", (d) => "rg-node" + (d.ghost ? " ghost" : ""))
    .style("cursor", (d) => (d.ghost ? "default" : "pointer"));

  nodeSel
    .append("circle")
    .attr("r", (d) => rScale(d.total))
    .style("fill", (d) => STATUS_FILL[d.level] || "var(--viz-node-3)")
    .style("stroke", (d) => levelStyle(d.level).stroke)
    .attr("stroke-width", (d) => levelStyle(d.level).width)
    .attr("stroke-dasharray", (d) => levelStyle(d.level).dash);

  nodeSel
    .append("text")
    .attr("class", "rg-label")
    .attr("text-anchor", "middle")
    .attr("dy", (d) => rScale(d.total) + 13)
    .text((d) => d.name);
  nodeSel.each(function (d) {
    if (d.locked && !d.ghost) lockBadge(select(this), rScale(d.total));
    select(this).append("title").text(
      [
        d.name + (d.ghost ? "（未入册，仅出现在别人的关系描述里）" : ""),
        d.role ? "定位：" + d.role : "",
        d.locked ? "🔒 锁定（设定集里写死，不可违逆）" : "",
        `出场：${d.total} 次 / ${d.chapters} 章` + (d.first ? `（首见第 ${d.first} 章）` : ""),
        `分级：${levelStyle(d.level).label}`,
        `关系数：${d.degree}`,
      ].filter(Boolean).join("\n")
    );
  });

  // 拖拽（幽灵节点不可拖）
  const dragBeh = drag()
    .filter((ev, d) => !d.ghost)
    .on("start", (ev, d) => {
      dragMoved = false;
      userInteracted = true;          // 用户手工排布后不再自动适配视口
      if (!ev.active) sim.alphaTarget(0.25).restart();
      d.fx = d.x; d.fy = d.y;
    })
    .on("drag", (ev, d) => {
      dragMoved = true;
      d.fx = ev.x; d.fy = ev.y;
    })
    .on("end", (ev, d) => {
      if (!ev.active) sim.alphaTarget(0);
      // 拖拽固定：保留 fx/fy，方便用户手工布局；“重新布局”按钮释放
    });
  nodeSel.call(dragBeh);

  // 选中 / 连线 / 取消
  nodeSel.on("click", (ev, d) => {
    ev.stopPropagation();
    if (dragMoved) return;
    onNodeClick(d);
  });
  svg.on("click", () => {
    onBlankClick();
  });

  // 力导向：先**离线收敛**到稳定布局（确定性、可断言），再一次性绘制并适配视口。
  // 覆盖层软更新时保留节点位置与当前缩放，不重新布局。
  const draw = () => {
    linkSel
      .attr("x1", (d) => d.source.x).attr("y1", (d) => d.source.y)
      .attr("x2", (d) => d.target.x).attr("y2", (d) => d.target.y);
    if (linkHitSel) {
      linkHitSel
        .attr("x1", (d) => d.source.x).attr("y1", (d) => d.source.y)
        .attr("x2", (d) => d.target.x).attr("y2", (d) => d.target.y);
    }
    nodeSel.attr("transform", (d) => `translate(${d.x},${d.y})`);
  };
  sim = forceSimulation(nodes)
    .force("link", forceLink(linkCopy).id((d) => d.key)
      .distance((l) => 96 + 26 * Math.min(3, (l.entries || []).length))
      .strength(0.35))
    .force("charge", forceManyBody().strength((d) => -300 - rScale(d.total) * 6))
    .force("center", forceCenter(w / 2, h / 2))
    .force("collide", forceCollide().radius((d) => rScale(d.total) + 16))
    // 横向弱、纵向强 → 布局偏扁，正好填满宽面板（否则适配后左右留大空白）
    .force("x", forceX(w / 2).strength(0.035))
    .force("y", forceY(h / 2).strength(0.095))
    .alphaDecay(0.035)
    .on("tick", draw)
    .on("end", () => { if (!teardown && !userInteracted) fitToContent(); });

  sim.stop();
  if (settle) {
    for (let i = 0; i < 320; i++) sim.tick();
  } else {
    sim.alpha(0);
    sim.tick();      // 初始化 forceLink 的 source/target 对象，不移动已有布局
  }
  draw();
  if (!keepView) fitToContent();
  applyHighlight();
}

/** 按节点包围盒把图缩放到视口内，避免挤在角落 + 大片空白。
 *  pad 取得比较大：节点标签是居中的文本，可能比节点本身宽得多，
 *  只按圆心算包围盒会把边缘的长标签裁掉。 */
function fitToContent() {
  if (!sim || !gRoot || !svgHost.value || teardown) return;
  const ns = sim.nodes();
  if (!ns.length) return;
  const pad = 96;
  const xs = ns.map((n) => n.x), ys = ns.map((n) => n.y);
  const minX = Math.min(...xs), maxX = Math.max(...xs);
  const minY = Math.min(...ys), maxY = Math.max(...ys);
  const bw = Math.max(1, maxX - minX), bh = Math.max(1, maxY - minY);
  const k = Math.min(1.3, Math.max(0.35,
    Math.min((viewW - pad * 2) / bw, (viewH - pad * 2) / bh)));
  const t = zoomIdentity
    .translate(viewW / 2 - (k * (minX + maxX)) / 2, viewH / 2 - (k * (minY + maxY)) / 2)
    .scale(k);
  select(svgHost.value).call(zoomBeh.transform, t);
}

function relayout() {
  if (!sim) return;
  for (const n of sim.nodes()) { n.fx = null; n.fy = null; }
  userInteracted = false;
  sim.alpha(1).restart();
}

async function refreshData() {
  busyRefresh.value = true;
  try { emit("refresh"); } finally { busyRefresh.value = false; }
}

onMounted(async () => {
  window.addEventListener("keydown", onKeydown);
  await nextTick();
  safeBuild();
  await loadOverrides();
});

onUnmounted(() => {
  teardown = true;
  window.removeEventListener("keydown", onKeydown);
  if (sim) sim.stop();
  if (saveTimer) { clearTimeout(saveTimer); saveTimer = null; }
  if (props.api && overridesLoaded.value && (saveState.value === "dirty" || saveState.value === "error")) {
    flushSave().catch(() => {});
  }
});

watch([() => props.setting, () => props.appearances, () => props.alias], async () => {
  selNodeKey.value = "";
  selLinkKey.value = "";
  batchKeys.value = [];
  await nextTick();
  safeBuild();
});

watch(overrides, async () => {
  if (teardown) return;
  await nextTick();
  softBuild();
});

/** 渲染失败必须被吞掉：关系图挂了不能让其他页签受影响。 */
function safeBuild(opts) {
  try {
    build(opts);
  } catch (e) {
    err.value = (e && e.message ? e.message : String(e)).slice(0, 200);
    if (sim) { sim.stop(); sim = null; }
    console.error("[RoleGraph] 渲染失败", e);
  }
}

/** 覆盖层改动后的软重建：保留节点位置与当前缩放，不重新排布。 */
function softBuild() {
  if (teardown) return;
  if (!sim) { safeBuild(); return; }
  safeBuild({ settle: false, keepPositions: true, keepView: true });
}

const legend = RELATION_TYPES;
const levelLegend = [
  { k: "major", label: "主要（实线粗）" },
  { k: "minor", label: "次要（实线）" },
  { k: "background", label: "背景/提及（细灰）" },
  { k: "absent", label: "未出场（虚线，写了没用）" },
  { k: "ghost", label: "未入册（灰色点线）" },
];
</script>

<template>
  <div class="rg-wrap" ref="wrap">
    <div v-if="err" class="empty">关系图渲染失败：{{ err }}</div>

    <div class="rg-head">
      <span class="meta">
        {{ stats.nodeCount }} 节点（{{ stats.realCount }} 已入册 + {{ stats.ghostCount }} 未入册）
        · {{ stats.linkCount }} 条关系<template v-if="overrideCount"> · 覆盖 {{ overrideCount }} 条</template>
      </span>
      <span v-if="!appearances" class="pill st-gate">无出场数据 · 节点均一尺寸</span>
      <UiButton class="rg-edit-toggle" :variant="editMode ? 'on' : 'default'"
                :disabled="!canEdit" @click="toggleEditMode"
                :title="canEdit ? '在图上手动整理人物关系（写入关系覆盖层，不改设定集原文）' : '关系覆盖层不可用，先重试读取'">
        {{ editMode ? "完成编辑" : "编辑关系" }}
      </UiButton>
      <template v-if="editMode">
        <UiButton class="rg-undo" :disabled="!undoStack.length" @click="undo"
                  title="撤销最近一次关系改动（Ctrl+Z）">撤销</UiButton>
        <UiButton class="rg-redo" :disabled="!redoStack.length" @click="redo"
                  title="重做（Ctrl+Shift+Z）">重做</UiButton>
        <UiButton class="rg-save" :disabled="!dirty && saveState !== 'error'" @click="saveNow"
                  title="立即保存（改动默认会自动保存）">立即保存</UiButton>
      </template>
      <span class="spacer"></span>
      <button class="mini" @click="showUnmatched = !showUnmatched">
        未匹配清单 ({{ stats.ghostCount }} 名 / {{ stats.unmatchedCount }} 条)
      </button>
      <button class="mini" @click="relayout">重新布局</button>
      <button class="mini" :disabled="busyRefresh" @click="refreshData">
        {{ busyRefresh ? "刷新中…" : "刷新出场数据" }}
      </button>
    </div>

    <div v-if="editMode" class="rg-edit-hint meta">
      <span>编辑中：点角色看关系；先点一个角色再点另一个可连线；点关系线改类型与强度；点空白取消。</span>
      <span class="rg-save-state" :class="{ 'rg-save-bad': saveState === 'error' }">{{ saveLabel }}</span>
    </div>

    <div v-if="loadError" class="rg-alert">
      <span>{{ loadError }}（为避免覆盖盘上数据，编辑已暂停）</span>
      <UiButton class="rg-reload-overrides" @click="reloadOverrides">重试</UiButton>
    </div>
    <div v-if="saveError" class="rg-alert">
      <span>{{ saveError }}</span>
      <UiButton v-if="saveState === 'error'" class="rg-retry-save" @click="saveNow">重试保存</UiButton>
      <UiButton class="rg-reload-overrides" @click="reloadOverrides">重新读取并丢弃本页改动</UiButton>
    </div>

    <div v-if="showUnmatched" class="rg-unmatched">
      <div v-if="!unmatchedGroups.length" class="meta">所有关系都对上了角色名 ✅</div>
      <template v-else>
        <div class="meta">
          {{ unmatchedGroups.length }} 个对端名没在设定集里找到同名角色（共
          {{ stats.unmatchedCount }} 条关系），已画成灰色虚线“未入册”节点（不可拖拽）。
          若其实是别名，可在 <code>data/setting/alias.json</code> 里写
          <code>{ "未匹配名": "正式角色名" }</code> 后刷新。
        </div>
        <div v-for="g in unmatchedGroups" :key="g.name" class="rg-unmatched-row">
          <b>{{ g.name }}</b>
          <span class="meta">← 出现在“{{ g.from.join("、") }}”的关系里</span>
        </div>
      </template>
    </div>

    <div v-if="candidates.length" class="meta rg-cand">
      出场统计发现的新角色候选（大纲有、设定集无）：{{ candidates.join("、") }}
      —— 可以先把这些名字补进设定集，再回来看关系图。
    </div>

    <div class="rg-body">
      <svg ref="svgHost" class="rg-svg"></svg>

      <aside class="rg-side">
        <!-- 选中的是一条关系 -->
        <template v-if="selLink">
          <div class="card-head">
            <b>{{ selLink.source }} ↔ {{ selLink.target }}</b>
            <span v-if="selLink.ghost" class="pill st-gate">含未入册</span>
            <span class="pill">{{ linkTypeLabel(selLink) }}</span>
          </div>

          <template v-if="!editMode">
            <div v-if="selLink.extra" class="meta">这条关系是手动补的，设定集里还没有原文。</div>
            <div v-else class="rg-field">
              <label>设定集原文</label>
              <div v-for="(e, i) in selLink.entries" :key="i" class="meta">{{ e.from }} → {{ e.text }}</div>
            </div>
            <div v-if="typeof selLink.strength === 'number'" class="meta">
              强度 {{ selLink.strength }}（负值在图上画虚线）
            </div>
            <div class="meta">切到“编辑关系”可以改类型、强度和隐藏。</div>
          </template>

          <template v-else>
            <div class="rg-link-editor stack">
              <div class="rg-field">
                <label>关系类型</label>
                <div class="rg-type-grid">
                  <button v-for="t in typeChoices" :key="t.key" type="button" class="rg-type-btn"
                          :class="{ on: selLink.type === t.key }" :aria-pressed="selLink.type === t.key"
                          @click="setSelectedType(t.key)">
                    <span class="rg-dot" :style="{ background: t.color }"></span>{{ t.label }}
                  </button>
                </div>
              </div>

              <div v-if="selLink.type === 'custom'" class="rg-field">
                <label for="rg-custom-label">自定义关系名</label>
                <input id="rg-custom-label" class="text-input rg-input" maxlength="80"
                       v-model="customLabelDraft" @change="commitCustomLabel" @blur="commitCustomLabel"
                       placeholder="例如：债主 / 青梅竹马 / 旧识" />
              </div>

              <div class="rg-field">
                <label for="rg-strength">关系强度：<b>{{ strengthDraft }}</b></label>
                <input id="rg-strength" type="range" class="rg-range" min="-100" max="100" step="5"
                       v-model.number="strengthDraft" @change="commitStrength" />
                <div class="meta">正值为亲近；负值画成虚线（疏离 / 敌对）。</div>
              </div>

              <div v-if="selLink.entries && selLink.entries.length" class="rg-field">
                <label>设定集原文（不会被改动）</label>
                <div v-for="(e, i) in selLink.entries" :key="i" class="meta">{{ e.from }} → {{ e.text }}</div>
              </div>
              <div v-else class="meta">这条关系是手动补的，设定集里还没有原文。</div>

              <div class="rg-link-actions">
                <UiButton class="rg-hide-link" variant="danger-ghost" @click="hideSelectedLink">
                  隐藏这条关系
                </UiButton>
                <span class="spacer"></span>
                <UiButton @click="clearSelection">取消</UiButton>
              </div>
            </div>
          </template>
        </template>

        <!-- 选中的是一个角色 -->
        <template v-else-if="sel">
          <div class="card-head">
            <b>{{ sel.name }}</b>
            <span v-if="sel.locked" class="pill st-gate">locked</span>
            <span v-if="sel.ghost" class="pill st-gate">未入册</span>
          </div>
          <div class="meta" style="margin-bottom: 8px;">
            {{ levelStyle(sel.level).label }} · 出场 {{ sel.total }} 次 / {{ sel.chapters }} 章
            <template v-if="sel.first"> · 首见第 {{ sel.first }} 章</template>
          </div>
          <div v-if="sel.ghost" class="meta">
            这个名字只出现在别人的关系描述里，设定集中没有对应角色卡。
          </div>
          <template v-else>
            <div class="rg-field"><label>定位</label><div>{{ sel.role || "（无）" }}</div></div>
            <div class="rg-field"><label>特征</label><div>{{ sel.traits || "（无）" }}</div></div>
            <div class="rg-field"><label>形象</label><div>{{ sel.appearance || "（无）" }}</div></div>
            <div class="rg-field"><label>经历</label><div>{{ sel.experience || "（无）" }}</div></div>
          </template>
          <div class="rg-field">
            <label>关系（{{ selLinks.length }}）</label>

            <template v-if="editMode">
              <div v-for="l in selLinks" :key="l.key" class="rg-rel rg-rel-edit row-wrap">
                <input type="checkbox" class="rg-rel-cb" :checked="batchKeys.includes(l.key)"
                       :aria-label="'选择与 ' + l.other + ' 的关系'"
                       @change="toggleBatch(l.key)" />
                <span class="rg-dot" :style="{ background: relationTypeOf(l.type).color }"></span>
                <b class="rg-rel-other">{{ l.other }}</b>
                <select class="rg-select rg-rel-type" :value="l.type"
                        :aria-label="'把与 ' + l.other + ' 的关系设为'"
                        @change="onRowTypeChange(l.link, $event.target.value)">
                  <option v-for="t in typeChoices" :key="t.key" :value="t.key">{{ t.label }}</option>
                </select>
                <UiButton class="rg-rel-open" @click="selectLink(l.key)"
                          title="打开这条关系的强度 / 自定义名">详情</UiButton>
              </div>
              <div v-if="batchKeys.length" class="rg-batch">
                <span class="meta">已选 {{ batchKeys.length }}</span>
                <select v-model="batchType" class="rg-select" aria-label="批量关系类型">
                  <option v-for="t in typeChoices" :key="t.key" :value="t.key">{{ t.label }}</option>
                </select>
                <UiButton class="rg-batch-apply" @click="applyBatchType">应用</UiButton>
                <UiButton variant="danger-ghost" class="rg-batch-hide" @click="hideBatch">隐藏</UiButton>
              </div>
              <div class="meta">点“详情”或图上的关系线，可改强度与自定义名。</div>
            </template>

            <template v-else>
              <div v-for="(l, i) in selLinks" :key="i" class="rg-rel">
                <span class="rg-dot" :style="{ background: relationTypeOf(l.type).color }"></span>
                <b>{{ l.other }}</b>
                <span class="meta">{{ linkTypeLabel(l.link) }}</span>
                <div class="meta">{{ l.entries.map(e => e.text).join("；") }}</div>
              </div>
            </template>
            <div v-if="!selLinks.length" class="meta">（无已解析关系）</div>
          </div>
        </template>

        <div v-else class="empty">
          <template v-if="editMode">
            点一个角色查看 / 修改关系；先点一个角色再点另一个，会连一条新关系；点关系线可改类型和强度。
          </template>
          <template v-else>
            点节点查看详情；拖拽可固定位置；滚轮缩放、空白处拖拽平移。
          </template>
        </div>

        <div v-if="editMode && hiddenOverrides.length" class="rg-hidden-list">
          <b class="meta">已隐藏的关系（{{ hiddenOverrides.length }}）</b>
          <div v-for="h in hiddenOverrides" :key="h.source + '\u0000' + h.target" class="rg-hidden-row row-wrap">
            <span>{{ h.source }} ↔ {{ h.target }}</span>
            <span class="meta">{{ typeLabelOf(h.type, h.label) }}</span>
            <UiButton class="rg-restore-link" @click="restoreHidden(h)">恢复</UiButton>
          </div>
        </div>
      </aside>
    </div>

    <div class="rg-legends">
      <div class="rg-legend row-wrap">
        <b class="meta">关系类型</b>
        <span v-for="t in legend" :key="t.key" class="rg-legend-item">
          <span class="rg-dot" :style="{ background: t.color }"></span>{{ t.label }}
        </span>
      </div>
      <div class="rg-legend row-wrap">
        <b class="meta">描边分级 / 圆大小 = 出场次数</b>
        <span v-for="l in levelLegend" :key="l.k" class="rg-legend-item">{{ l.label }}</span>
      </div>
    </div>
  </div>
</template>

<style scoped>
.rg-wrap { min-width: 0; }
.rg-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 8px; }
.rg-body { display: grid; grid-template-columns: minmax(0, 1fr) 300px; gap: 16px; align-items: start; }
.rg-svg { width: 100%; display: block; background: var(--card); border: 1px solid var(--border);
          border-radius: 12px; }
.rg-side { border: 1px solid var(--border); border-radius: 12px; padding: 12px; background: var(--card);
           max-height: 580px; overflow: auto; }
.rg-unmatched { border: 1px solid var(--border); border-radius: 12px; padding: 12px;
                background: var(--card); margin-bottom: 8px; }
.rg-unmatched-row { display: flex; gap: 8px; align-items: baseline; padding: 2px 0; }
.rg-cand { margin-bottom: 8px; }
.rg-field { margin-bottom: 12px; }
.rg-field > label { display: block; color: var(--muted); font-size: 13px; margin-bottom: 4px; }
.rg-rel { border-top: 1px dashed var(--border); padding: 8px 0; }
.rg-rel-other { flex: 1 1 64px; min-width: 64px; }
.rg-rel-cb { width: 18px; height: 18px; margin: 0; flex: none; accent-color: var(--accent); }
.rg-rel-open { flex: none; }
.rg-legends { display: flex; flex-direction: column; gap: 4px; margin-top: 8px; }
.rg-legend-item { display: inline-flex; align-items: center; gap: 4px; font-size: 13px; color: var(--muted); }
.rg-dot { width: 9px; height: 9px; border-radius: 50%; display: inline-block; flex: none; }

.rg-edit-hint { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; margin-bottom: 8px; }
.rg-save-state { color: var(--muted); }
.rg-save-bad { color: var(--ink-bad); }
.rg-alert { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; margin-bottom: 8px;
            padding: 8px 12px; border: 1px solid var(--bad); border-radius: 8px;
            background: var(--card); color: var(--ink-bad); font-size: 13px; line-height: 1.6; }

.rg-type-grid { display: flex; flex-wrap: wrap; gap: 8px; }
.rg-type-btn { display: inline-flex; align-items: center; gap: 8px; min-height: 30px;
               padding: 0 8px; border: 1px solid var(--border); border-radius: 8px;
               background: var(--field); color: var(--ink); font-size: 13px; cursor: pointer; }
.rg-type-btn:hover { border-color: var(--accent); }
.rg-type-btn.on { border-color: var(--accent); background: var(--field-hover); }
.rg-type-btn:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.rg-input { width: 100%; height: 30px; padding: 0 8px; box-sizing: border-box; }
.rg-select { height: 30px; min-height: 30px; padding: 0 8px; border: 1px solid var(--border);
             border-radius: 8px; background: var(--field); color: var(--ink); font-size: 13px; }
.rg-select:focus-visible, .rg-input:focus-visible, .rg-range:focus-visible {
  outline: 2px solid var(--accent); outline-offset: 2px;
}
.rg-range { width: 100%; accent-color: var(--accent); height: 24px; }
.rg-link-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-top: 4px; }
.rg-batch { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin: 8px 0;
            padding: 8px; border: 1px solid var(--border); border-radius: 8px; background: var(--field); }
.rg-rel-type { flex: 1 1 96px; min-width: 96px; max-width: 150px; }
.rg-hidden-list { margin-top: 12px; padding-top: 8px; border-top: 1px solid var(--border);
                  display: flex; flex-direction: column; gap: 8px; }

/* d3 创建的元素没有 Vue 的 scoped 属性，必须用 :deep() 才会命中 */
:deep(.rg-link) { stroke-linecap: round; }
:deep(.rg-link.ghostlink) { stroke-dasharray: 3 3; opacity: 0.35; }
:deep(.rg-link.dim) { opacity: 0.1; }
:deep(.rg-link.hl) { opacity: 0.95; stroke-width: 2.4; }
:deep(.rg-node circle) { transition: fill 0.12s ease; }
:deep(.rg-node .rg-label) {
  font-size: 12px; fill: var(--ink); pointer-events: none;
  /* 白色描边垫底：节点密集时标签互相压字也能读 */
  paint-order: stroke; stroke: #fff; stroke-width: 3px; stroke-linejoin: round;
}
:deep(.rg-node.ghost .rg-label) { fill: var(--muted); font-style: italic; }
:deep(.rg-node.dim) { opacity: 0.22; }
:deep(.rg-node.hl circle) { stroke: var(--accent); stroke-width: 2.6; }
:deep(.rg-node.sel circle) { fill: var(--viz-node-5); stroke: var(--accent); stroke-width: 3; }
</style>
