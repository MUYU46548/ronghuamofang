<script setup>
// 角色关系可视化的**渲染层 + 关系编辑**（2026-12-20，问卷 T2=A；2026-12-21 扩 P3）。
//
// 设计取舍：
// - 保留只读渲染器的取数/别名/幽灵/分级/locked：纯展示组件取数在父级 App.vue，props 收
//   `setting` / `appearances` / `alias` / `api`；数据装配全部委托 roleGraphData.js；
// - 关系编辑改的是**覆盖层**（relationOverrides.js -> data/setting/relationOverrides.json），
//   不改 setting.json 原文；buildGraph 装配后把类型/自定义名/强度/隐藏/章节/阵营/平行边盖上去；
// - 人物编辑（加人 / 改名 / 删人）走 `POST /setting/character`（写回 setting.json，带备份与
//   引用同步）；**不进撤销栈**，界面明说；
// - SVG 由 d3 直接持有（命令式），不用 Vue 渲染每次 tick —— 60fps 下 Vue 重渲染不值当；
//   只有“选中角色 / 选中的关系 / 搜索 / 面板 / 时间轴”走 Vue 响应式；
// - 主题色一律走 style.css 的 --viz-* / --accent / --border / --muted 等变量；阵营/类型色在 .js。
import { ref, computed, watch, onMounted, onUnmounted, nextTick } from "vue";
import {
  forceSimulation, forceLink, forceManyBody, forceCenter, forceCollide, forceX, forceY,
} from "d3-force";
import { drag } from "d3-drag";
import { zoom, zoomIdentity, zoomTransform } from "d3-zoom";
import { scaleSqrt } from "d3-scale";
import { select } from "d3-selection";
import {
  buildGraph, levelStyle, neighborsOf, chapterActive, groupColor, nameCandidates,
} from "./roleGraphData.js";
import { RELATION_TYPES, relationTypeOf } from "./relationTypes.js";
import {
  emptyOverrides, normalizeOverrides, findOverride, findExtraOverride, setLinkOverride,
  removeLinkOverride, setExtraOverride, removeExtraOverride, nextExtraId, displayStrength,
  pairKey, setNodeGroup,
} from "./relationOverrides.js";
import { parseBulkLines, parsePrototypeGraph } from "./relationBulk.js";
import UiButton from "./components/ui/UiButton.vue";

const props = defineProps({
  setting: { type: Object, default: null },
  appearances: { type: Object, default: null },
  alias: { type: Object, default: () => ({}) },
  api: { type: Function, default: null },
  settingStamp: { type: Number, default: null },
  settingDirty: { type: Boolean, default: false },
  bookChapters: { type: Number, default: 0 },
  bookTitle: { type: String, default: "" },
});
const emit = defineEmits(["refresh", "setting-changed"]);

const wrap = ref(null);
const svgHost = ref(null);
const err = ref("");
const showUnmatched = ref(false);
const busyRefresh = ref(false);

const typeChoices = RELATION_TYPES;

// ---------- 覆盖层 / 编辑状态 ----------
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
const fromDraft = ref(1);
const toDraft = ref("");
const savedSnapshot = ref(JSON.stringify(emptyOverrides()));
let saveTimer = null;
let inflightSave = null;

// ---------- P3 新状态 ----------
const curChapter = ref(null);           // null = 全部
const showLabels = ref(true);
// 连线样式 / 双向箭头（2026-12-22，12-13 报告卡 8）：显示偏好，默认保持旧行为
const linkStyle = ref(localStorage.getItem("mofang_rg_link_style") === "straight"
  ? "straight" : "curve");
const arrowBoth = ref(localStorage.getItem("mofang_rg_arrow_both") === "1");
// 节点位置按世界观（书名）持久化：重开关系图不乱；隐藏关系不改其他节点位置。
// 2026-12-23：项目数据 `data/setting/graphPositions.json` 是真源（跨机器/清缓存仍在），
// localStorage 仍写一份作离线缓存；旧数据首次读到空服务器时自动迁一次。
const posBookName = () => String(props.bookTitle || "").trim() || "__default__";
const posKey = computed(() => "mofang_rg_positions::" + posBookName());
const positionsByBook = ref({});
let posLoaded = false;
let posSaveTimer = null;
let posInflight = null;
const lastPosSaved = {};

function normalizePosObj(raw) {
  const out = {};
  if (!raw || typeof raw !== "object") return out;
  for (const [k, v] of Object.entries(raw)) {
    let x;
    let y;
    if (Array.isArray(v) && v.length === 2) {
      x = Number(v[0]); y = Number(v[1]);
    } else if (v && typeof v === "object") {
      x = Number(v.x); y = Number(v.y);
    } else {
      continue;
    }
    if (Number.isFinite(x) && Number.isFinite(y)) {
      out[k] = [Math.round(x * 10) / 10, Math.round(y * 10) / 10];
    }
  }
  return out;
}

function readLocalPositions() {
  try {
    return normalizePosObj(JSON.parse(localStorage.getItem(posKey.value) || "{}"));
  } catch {
    return {};
  }
}

function loadSavedPositions() {
  const book = posBookName();
  const server = positionsByBook.value[book];
  const obj = (server && Object.keys(server).length) ? server : readLocalPositions();
  const out = new Map();
  for (const [k, v] of Object.entries(obj || {})) {
    out.set(k, { x: Number(v[0]), y: Number(v[1]) });
  }
  return out;
}

async function postPositions(book, obj) {
  if (!props.api) return false;
  const s = JSON.stringify(obj);
  if (lastPosSaved[book] === s) return true;
  try {
    const r = await props.api("/setting/graph_positions", "POST", { book, positions: obj });
    if (r && r.status === 200 && r.data && r.data.ok !== false) {
      lastPosSaved[book] = s;
      return true;
    }
  } catch { /* 存不上不影响当前图，本地缓存还在 */ }
  return false;
}

async function loadPositions() {
  const book = posBookName();
  const local = readLocalPositions();
  if (!props.api) { posLoaded = true; return; }
  try {
    const r = await props.api("/setting/graph_positions");
    const d = (r && r.data) || {};
    if (r && r.status === 200 && d.ok) {
      const books = (d.books && typeof d.books === "object") ? d.books : {};
      const srv = normalizePosObj(books[book]);
      if (Object.keys(srv).length) {
        positionsByBook.value = { ...positionsByBook.value, [book]: srv };
        lastPosSaved[book] = JSON.stringify(srv);
      } else if (Object.keys(local).length) {
        // 旧版只存 localStorage：首次读到空服务器时迁上去（失败则继续用本地缓存）
        positionsByBook.value = { ...positionsByBook.value, [book]: local };
        await postPositions(book, local);
      }
    }
  } catch { /* 读不到就用本地缓存 */ }
  posLoaded = true;
}

function flushPositionsSave() {
  if (!props.api || !posLoaded || posInflight) return;
  const book = posBookName();
  const obj = positionsByBook.value[book] || {};
  posInflight = postPositions(book, obj).finally(() => { posInflight = null; });
}

function schedulePositionsSave() {
  if (!props.api || !posLoaded) return;
  if (posSaveTimer) clearTimeout(posSaveTimer);
  posSaveTimer = setTimeout(() => {
    posSaveTimer = null;
    flushPositionsSave();
  }, 500);
}

function savePositions() {
  if (!sim) return;
  try {
    const out = {};
    for (const n of sim.nodes()) {
      if (Number.isFinite(n.x) && Number.isFinite(n.y)) {
        out[n.key] = [Math.round(n.x * 10) / 10, Math.round(n.y * 10) / 10];
      }
    }
    localStorage.setItem(posKey.value, JSON.stringify(out));
    const book = posBookName();
    positionsByBook.value = { ...positionsByBook.value, [book]: normalizePosObj(out) };
    schedulePositionsSave();
  } catch { /* 存不下不影响当前图 */ }
}

function toggleLinkStyle() {
  linkStyle.value = linkStyle.value === "straight" ? "curve" : "straight";
  try { localStorage.setItem("mofang_rg_link_style", linkStyle.value); } catch { /* 忽略 */ }
  paintFrame();
}

function arrowAttrs() {
  const url = (d) => `url(#rg-arw-${relationTypeOf(d.type).key})`;
  return {
    end: (d) => (d.dir === "one" || arrowBoth.value ? url(d) : null),
    start: (d) => (arrowBoth.value && d.dir !== "one" ? url(d) : null),
  };
}

function toggleArrowBoth() {
  arrowBoth.value = !arrowBoth.value;
  try { localStorage.setItem("mofang_rg_arrow_both", arrowBoth.value ? "1" : "0"); } catch { /* 忽略 */ }
  if (linkSel) {
    const a = arrowAttrs();
    linkSel.attr("marker-end", (d) => a.end(d)).attr("marker-start", (d) => a.start(d));
  }
}
const searchQ = ref("");
const searchFocused = ref(false);
const searchInput = ref(null);
const bulkOpen = ref(false);
const bulkText = ref("");
const bulkMsg = ref("");
const bulkErrors = ref([]);
const bulkBusy = ref(false);
const importInput = ref(null);
const pendingImport = ref(null);
const importBusy = ref(false);
const importError = ref("");
const nameInput = ref(null);            // { x, y, value }
const nameInputEl = ref(null);
const groupDraft = ref("");
const renameDraft = ref("");
const renameConfirm = ref(false);
const deleteConfirm = ref(false);
const deleteChecked = ref(false);
const charBusy = ref(false);
const charError = ref("");
const charNotice = ref("");
const pendingSelectKey = ref("");
let noticeTimer = null;

const graph = computed(() => buildGraph(props.setting, props.appearances, props.alias, overrides.value));
const stats = computed(() => graph.value.stats);
const candidates = computed(() => graph.value.candidates);
const overrideCount = computed(() => (overrides.value.links || []).length
  + (overrides.value.extra_links || []).length);
const groups = computed(() => {
  const seen = [];
  for (const n of graph.value.nodes) {
    if (n.group && !seen.includes(n.group)) seen.push(n.group);
  }
  return seen.sort((a, b) => a.localeCompare(b, "zh"));
});
const denseMode = computed(() => graph.value.nodes.length > 24);
const dirty = computed(() => JSON.stringify(overrides.value) !== savedSnapshot.value);
const canEdit = computed(() => !!props.api && overridesLoaded.value);

// 时间轴最大章：书章数（App 传入）> 出场统计里的最大章数 > 覆盖层写的区间，至少 10（原型口径）。
const maxChapter = computed(() => {
  let m = Math.max(10, Number(props.bookChapters) || 0);
  const ap = (props.appearances && props.appearances.characters) || {};
  for (const a of Object.values(ap)) m = Math.max(m, Number(a && a.chapters) || 0);
  for (const lk of graph.value.links) {
    m = Math.max(m, Number(lk.from_ch) || 1, Number(lk.to_ch) || 0);
  }
  return m;
});
const chapterSliderValue = computed(() => (curChapter.value == null
  ? maxChapter.value : Math.min(curChapter.value, maxChapter.value)));
const chapterLabel = computed(() => (curChapter.value == null ? "全部" : "第 " + curChapter.value + " 章"));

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

const searchHits = computed(() => {
  const q = searchQ.value.trim().toLowerCase();
  if (!q) return [];
  return graph.value.nodes
    .filter((n) => n.name.toLowerCase().includes(q))
    .slice(0, 8)
    .map((n) => ({ key: n.key, name: n.name, degree: n.degree, ghost: n.ghost }));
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
    .sort((a, b) => a.other.localeCompare(b.other, "zh") || a.key.localeCompare(b.key, "zh"));
});

const hiddenEntries = computed(() => {
  const out = [];
  for (const entry of overrides.value.links || []) {
    if (entry.hidden === true) {
      out.push({ kind: "primary", entry, key: pairKey(entry.source, entry.target) });
    }
  }
  for (const entry of overrides.value.extra_links || []) {
    if (entry.hidden === true) out.push({ kind: "extra", entry, key: entry.id });
  }
  return out;
});

const recentCustomLabels = computed(() => {
  const set = new Set();
  for (const l of graph.value.links) {
    if (l.type === "custom" && l.label) set.add(l.label);
  }
  for (const l of overrides.value.links || []) {
    if (l.type === "custom" && l.label) set.add(l.label);
  }
  return [...set].filter((x) => x !== customLabelDraft.value).slice(0, 6);
});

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

function linkLabelText(l) {
  if (l.type === "custom") return l.label || relationTypeOf("custom").label;
  return relationTypeOf(l.type).label;
}

function setCharError(msg) {
  charError.value = msg || "";
}

function setCharNotice(msg) {
  charNotice.value = msg || "";
  if (noticeTimer) clearTimeout(noticeTimer);
  if (msg) {
    noticeTimer = setTimeout(() => { charNotice.value = ""; noticeTimer = null; }, 9000);
  }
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

async function doSaveOnce() {
  if (!props.api || !overridesLoaded.value) return true;
  const payload = normalizeOverrides(overrides.value);
  const payloadStr = JSON.stringify(payload);
  if (payloadStr === savedSnapshot.value && saveState.value !== "error") {
    saveState.value = "saved";
    return true;
  }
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
      return true;
    }
    saveState.value = "error";
    saveError.value = (r.data?.error ? r.data.error : ("保存失败（HTTP " + r.status + "）"))
      + (r.data?.hint ? "；" + r.data.hint : "");
    return false;
  } catch (e) {
    saveState.value = "error";
    saveError.value = "保存失败：" + (e?.message || e);
    return false;
  }
}

function flushSave() {
  if (!props.api || !overridesLoaded.value) return Promise.resolve(true);
  if (inflightSave) {
    return inflightSave.then(() => flushSave(), () => flushSave());
  }
  inflightSave = doSaveOnce().finally(() => { inflightSave = null; });
  return inflightSave.then((ok) => {
    if (!ok) return false;
    if (JSON.stringify(normalizeOverrides(overrides.value)) !== savedSnapshot.value) {
      return flushSave();
    }
    return true;
  });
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

async function saveNow() {
  if (saveTimer) { clearTimeout(saveTimer); saveTimer = null; }
  return flushSave();
}

async function reloadOverrides() {
  if (saveTimer) { clearTimeout(saveTimer); saveTimer = null; }
  await loadOverrides();
}

// ---------- 覆盖层编辑操作（不改 setting.json） ----------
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
function entryForLink(link, patch = {}, ov = overrides.value) {
  const existing = link.extra_id
    ? (findExtraOverride(ov, link.extra_id) || {})
    : (findOverride(ov, link.source, link.target) || {});
  const type = patch.type !== undefined ? patch.type : (existing.type || link.type || "other");
  const label = type === "custom"
    ? String(patch.label !== undefined ? patch.label : (link.label || existing.label || "")).trim()
    : "";
  const strength = patch.strength !== undefined
    ? patch.strength
    : (typeof link.strength === "number" ? link.strength
      : (typeof existing.strength === "number" ? existing.strength : undefined));
  const entry = {
    source: existing.source || link.source,
    target: existing.target || link.target,
    type,
    label,
  };
  if (link.extra_id) entry.id = link.extra_id;
  if (strength !== undefined) entry.strength = Number(strength);
  const fromCh = Object.prototype.hasOwnProperty.call(patch, "from_ch") ? patch.from_ch
    : (existing.from_ch !== undefined ? existing.from_ch : link.from_ch);
  let toCh;
  if (Object.prototype.hasOwnProperty.call(patch, "to_ch")) toCh = patch.to_ch;
  else if (existing.to_ch !== undefined) toCh = existing.to_ch;
  else toCh = link.to_ch;
  if (fromCh != null) entry.from_ch = fromCh;
  if (toCh != null) entry.to_ch = toCh;
  // 换类型时清掉旧类型的显式方向，让新类型自己的 dir 说了算（除非 patch 指定 dir）。
  const dir = patch.dir !== undefined ? patch.dir
    : (patch.type !== undefined ? undefined : existing.dir);
  if (dir) entry.dir = dir;
  if (patch.hidden === true || (patch.hidden === undefined && existing.hidden === true)) {
    entry.hidden = true;
  }
  return entry;
}

function storeLink(entry, ov) {
  return entry.id ? setExtraOverride(ov, entry) : setLinkOverride(ov, entry);
}

function updateLink(link, patch) {
  if (!link) return;
  applyOverrideChange(storeLink(entryForLink(link, patch), overrides.value));
}

function updateLinks(links, patchFor) {
  let next = overrides.value;
  for (const link of links) next = storeLink(entryForLink(link, patchFor(link), next), next);
  applyOverrideChange(next);
}

function toggleEditMode() {
  if (!editMode.value && !canEdit.value) return;
  editMode.value = !editMode.value;
  if (!editMode.value) {
    batchKeys.value = [];
    selLinkKey.value = "";
    bulkOpen.value = false;
    renameConfirm.value = false;
    deleteConfirm.value = false;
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
  renameConfirm.value = false;
  deleteConfirm.value = false;
  deleteChecked.value = false;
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
  const existing = graph.value.links.find((l) => pairKey(l.source, l.target) === pairKey(a, b));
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
  applyHighlight();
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

function applyRecentLabel(x) {
  const l = selLink.value;
  if (!l) return;
  customLabelDraft.value = x;
  updateLink(l, { type: "custom", label: x });
}

function commitStrength() {
  const l = selLink.value;
  if (!l) return;
  updateLink(l, { strength: Number(strengthDraft.value) });
}

function commitRange() {
  const l = selLink.value;
  if (!l) return;
  const f = Math.max(1, Math.round(Number(fromDraft.value) || 1));
  const rawTo = String(toDraft.value == null ? "" : toDraft.value).trim();
  let t = rawTo === "" ? null : Math.max(1, Math.round(Number(rawTo) || 1));
  if (t != null && t < f) t = f;
  fromDraft.value = f;
  toDraft.value = t == null ? "" : t;
  const same = t == null
    ? ((l.from_ch == null ? 1 : l.from_ch) === f && l.to_ch == null)
    : ((l.from_ch == null ? 1 : l.from_ch) === f && l.to_ch === t);
  if (same) return;
  updateLink(l, { from_ch: f, to_ch: t });
}

function hideSelectedLink() {
  const l = selLink.value;
  if (!l) return;
  applyOverrideChange(storeLink(entryForLink(l, { hidden: true }), overrides.value));
  selLinkKey.value = "";
  batchKeys.value = [];
  applyHighlight();
}

function deleteSelectedLink() {
  const l = selLink.value;
  if (!l) return;
  if (!l.extra_id && l.entries && l.entries.length) {
    hideSelectedLink();
    return;
  }
  if (l.extra_id) applyOverrideChange(removeExtraOverride(overrides.value, l.extra_id));
  else applyOverrideChange(removeLinkOverride(overrides.value, l.source, l.target));
  selLinkKey.value = "";
  batchKeys.value = [];
  applyHighlight();
}

function addParallelLink() {
  const l = selLink.value;
  if (!l) return;
  const [x, y] = l.source < l.target ? [l.source, l.target] : [l.target, l.source];
  const id = nextExtraId(overrides.value);
  applyOverrideChange(setExtraOverride(overrides.value, {
    id, source: x, target: y, type: "other", label: "", strength: 50,
  }));
  selNodeKey.value = "";
  selLinkKey.value = "x:" + id;
  batchKeys.value = [];
  applyHighlight();
}

function restoreHidden(h) {
  if (!h || !h.entry) return;
  if (h.kind === "extra") {
    applyOverrideChange(setExtraOverride(overrides.value, { ...h.entry, hidden: false }));
  } else {
    applyOverrideChange(setLinkOverride(overrides.value, { ...h.entry, hidden: false }));
  }
}

function commitGroup() {
  const n = sel.value;
  if (!n || n.ghost) return;
  const g = String(groupDraft.value || "").trim().slice(0, 40);
  if (g === (n.group || "")) return;
  groupDraft.value = g;
  applyOverrideChange(setNodeGroup(overrides.value, n.key, g));
}

// ---------- 图上人物编辑（写回 setting.json；不进撤销栈） ----------
function guardCharacterEdit() {
  if (!props.api) { setCharError("未连接本机服务"); return false; }
  if (props.settingDirty) {
    setCharError("角色页签有未保存的修改：先在角色页签保存或点刷新，再在图上改人物。");
    return false;
  }
  return true;
}

async function postCharacter(body) {
  if (!guardCharacterEdit()) throw new Error(charError.value);
  if (saveTimer || JSON.stringify(normalizeOverrides(overrides.value)) !== savedSnapshot.value) {
    const ok = await saveNow();
    if (!ok) throw new Error("关系覆盖层还没保存成功：先处理上面的保存错误，再改人物。");
  }
  const payload = { ...body };
  if (props.settingStamp != null) payload.expected_mtime = props.settingStamp;
  if (overridesMtime.value != null) payload.expected_overrides_mtime = overridesMtime.value;
  const r = await props.api("/setting/character", "POST", payload);
  if (r.status === 200 && r.data && r.data.ok) {
    if (r.data.overrides) {
      const nextOv = normalizeOverrides(r.data.overrides);
      const nextStr = JSON.stringify(nextOv);
      if (nextStr !== JSON.stringify(normalizeOverrides(overrides.value))) {
        overrides.value = nextOv;
        undoStack.value = [];
        redoStack.value = [];
      }
      overridesMtime.value = r.data.overrides_mtime ?? null;
      savedSnapshot.value = nextStr;
      saveState.value = "saved";
    }
    if (r.data.hint) setCharNotice(r.data.hint);
    emit("setting-changed", r.data);
    return r.data;
  }
  throw new Error((r.data && (r.data.error || r.data.hint)) || ("改人物失败（HTTP " + r.status + "）"));
}

function openNameInput(x, y) {
  if (!editMode.value) return;
  const w = wrap.value;
  const left = Math.max(8, Math.min((w?.clientWidth || 600) - 220, x));
  const top = Math.max(8, Math.min((w?.clientHeight || 500) - 90, y));
  nameInput.value = { x: left, y: top, value: "" };
  nextTick(() => { if (nameInputEl.value) nameInputEl.value.focus(); });
}

function closeNameInput() {
  nameInput.value = null;
}

function openNameInputCenter() {
  const w = wrap.value;
  openNameInput(Math.round((w?.clientWidth || 600) / 2 - 90), 60);
}

function onNameBlur() {
  setTimeout(() => {
    if (nameInput.value && nameInputEl.value && document.activeElement !== nameInputEl.value) {
      closeNameInput();
    }
  }, 130);
}

async function addCharacter(name) {
  const nm = String(name == null ? "" : name).trim();
  if (!nm) { closeNameInput(); return; }
  if (nm.length > 80) { setCharError("名字最多 80 字"); return; }
  const aliasTarget = (props.alias && typeof props.alias[nm] === "string") ? props.alias[nm] : "";
  const existing = graph.value.nodes.find((n) => n.key === (aliasTarget || nm));
  if (existing) {
    closeNameInput();
    focusNode(existing);
    setCharNotice("“" + nm + "”已经在了，已定位过去");
    return;
  }
  if (charBusy.value) return;
  if (!guardCharacterEdit()) return;
  charBusy.value = true;
  charError.value = "";
  pendingSelectKey.value = nm;
  try {
    await postCharacter({ op: "add", name: nm });
    closeNameInput();
  } catch (e) {
    pendingSelectKey.value = "";
    setCharError(e?.message || String(e));
  } finally {
    charBusy.value = false;
  }
}

function submitNameInput() {
  if (!nameInput.value) return;
  addCharacter(nameInput.value.value);
}

function promoteGhost() {
  const n = sel.value;
  if (!n || !n.ghost || charBusy.value) return;
  if (!guardCharacterEdit()) return;
  charBusy.value = true;
  charError.value = "";
  pendingSelectKey.value = n.key;
  postCharacter({ op: "add", name: n.key })
    .catch((e) => { pendingSelectKey.value = ""; setCharError(e?.message || String(e)); })
    .finally(() => { charBusy.value = false; });
}

function askRename() {
  const n = sel.value;
  if (!n || n.ghost) return;
  const nn = renameDraft.value.trim();
  if (!nn) { setCharError("新名字不能为空"); return; }
  if (nn.length > 80) { setCharError("名字最多 80 字"); return; }
  if (nn === n.key) { renameConfirm.value = false; return; }
  if (!guardCharacterEdit()) return;
  charError.value = "";
  renameConfirm.value = true;
}

async function confirmRename() {
  const n = sel.value;
  if (!n || n.ghost) return;
  const nn = renameDraft.value.trim();
  if (!nn || nn === n.key) { renameConfirm.value = false; return; }
  if (!guardCharacterEdit()) return;
  if (charBusy.value) return;
  charBusy.value = true;
  charError.value = "";
  pendingSelectKey.value = nn;
  try {
    await postCharacter({ op: "rename", name: n.key, new_name: nn });
    renameConfirm.value = false;
  } catch (e) {
    pendingSelectKey.value = "";
    setCharError(e?.message || String(e));
  } finally {
    charBusy.value = false;
  }
}

function askDelete() {
  const n = sel.value;
  if (!n || n.ghost) return;
  if (n.locked) {
    setCharError("locked 角色不能在关系图上删除；请到角色页签处理。");
    return;
  }
  if (!guardCharacterEdit()) return;
  charError.value = "";
  deleteConfirm.value = true;
  deleteChecked.value = false;
}

async function confirmDelete() {
  const n = sel.value;
  if (!n || n.ghost || !deleteChecked.value) return;
  if (!guardCharacterEdit()) return;
  if (charBusy.value) return;
  charBusy.value = true;
  charError.value = "";
  try {
    await postCharacter({ op: "delete", name: n.key });
    selNodeKey.value = "";
    deleteConfirm.value = false;
    deleteChecked.value = false;
    applyHighlight();
  } catch (e) {
    setCharError(e?.message || String(e));
  } finally {
    charBusy.value = false;
  }
}

// ---------- 批量导入 / 原型 JSON 导入 ----------
function nodeKeyFor(name) {
  const raw = String(name == null ? "" : name).trim();
  if (!raw) return "";
  for (const cand of nameCandidates(raw)) {
    const direct = graph.value.nodes.find((n) => n.key === cand);
    if (direct) return direct.key;
    const a = props.alias && typeof props.alias[cand] === "string" ? props.alias[cand] : "";
    if (a) {
      const hit = graph.value.nodes.find((n) => n.key === a);
      if (hit) return hit.key;
    }
  }
  return "";
}

function missingPeopleFor(people) {
  const existing = new Set(graph.value.nodes.map((n) => n.key));
  const aliasKeys = new Set(Object.keys(props.alias || {}));
  return people.filter((n) => !existing.has(n) && !aliasKeys.has(n));
}

function linkSignature(source, target, type, label) {
  return pairKey(source, target) + "|" + type + "|" + (type === "custom" ? (label || "") : "");
}

/**
 * 把解析出来的一组关系落进覆盖层（不动 setting.json 原文）。
 * mode=bulk：同 pair 已有边 → 追加平行边（原型 addLink 口径；完全重复的跳过）
 * mode=json：同一对的第一条覆盖主边（导入的图优先），多的进 extra_links。
 */
function applyLinkPlan(items, mode, nodeGroups = []) {
  let next = normalizeOverrides(overrides.value);
  const errors = [];
  const addedSigs = new Set();
  const existingSigs = new Set();
  for (const l of graph.value.links) existingSigs.add(linkSignature(l.source, l.target, l.type, l.label));
  for (const o of next.links) {
    if (o.hidden) existingSigs.add(linkSignature(o.source, o.target, o.type, o.label));
  }
  for (const o of next.extra_links) {
    if (o.hidden) existingSigs.add(linkSignature(o.source, o.target, o.type, o.label));
  }
  const pairCounts = new Map();
  let added = 0;
  let skipped = 0;
  for (const g of nodeGroups || []) {
    const k = nodeKeyFor(g.name);
    if (k) next = setNodeGroup(next, k, g.group);
  }
  for (const item of items) {
    const s = nodeKeyFor(item.source);
    const t = nodeKeyFor(item.target);
    if (!s || !t) { errors.push("找不到角色：" + item.source + " / " + item.target); continue; }
    if (s === t) { errors.push("跳过自环：" + s); continue; }
    const sig = linkSignature(s, t, item.type, item.label || "");
    if (mode === "bulk" && (existingSigs.has(sig) || addedSigs.has(sig))) { skipped += 1; continue; }
    const pair = pairKey(s, t);
    const count = pairCounts.get(pair) || 0;
    const hasGraphPair = graph.value.links.some((l) => pairKey(l.source, l.target) === pair);
    const useExtra = count > 0 || (mode === "bulk" && hasGraphPair);
    const entry = {
      source: s,
      target: t,
      type: item.type,
      label: item.label || "",
      strength: typeof item.strength === "number" ? item.strength : 50,
    };
    if (item.from_ch != null) entry.from_ch = item.from_ch;
    if (item.to_ch != null) entry.to_ch = item.to_ch;
    if (item.dir) entry.dir = item.dir;
    if (useExtra) {
      entry.id = nextExtraId(next);
      next = setExtraOverride(next, entry);
    } else if (mode === "json" || count === 0) {
      next = setLinkOverride(next, entry);
    } else {
      entry.id = nextExtraId(next);
      next = setExtraOverride(next, entry);
    }
    pairCounts.set(pair, count + 1);
    addedSigs.add(sig);
    added += 1;
  }
  if (JSON.stringify(next) !== JSON.stringify(normalizeOverrides(overrides.value))) {
    applyOverrideChange(next);
  }
  return { added, skipped, errors };
}

function toggleBulk() {
  bulkOpen.value = !bulkOpen.value;
  if (bulkOpen.value) {
    pendingImport.value = null;
    bulkMsg.value = "";
    bulkErrors.value = [];
  }
}

function closeBulk() {
  bulkOpen.value = false;
}

async function runBulkImport() {
  if (bulkBusy.value) return;
  const parsed = parseBulkLines(bulkText.value);
  bulkErrors.value = parsed.errors.slice();
  bulkMsg.value = "";
  if (!parsed.links.length && !parsed.people.length) {
    if (!bulkErrors.value.length) bulkErrors.value = ["没解析出任何关系或人名"];
    return;
  }
  bulkBusy.value = true;
  try {
    const missing = missingPeopleFor(parsed.people);
    if (missing.length) {
      pendingSelectKey.value = "";
      await postCharacter({ op: "ensure", names: missing });
      await nextTick();
      await nextTick();
    } else if (!props.api || !overridesLoaded.value) {
      bulkErrors.value = bulkErrors.value.concat(["关系覆盖层不可用：先重试读取"]);
      return;
    }
    const res = applyLinkPlan(parsed.links, "bulk");
    bulkErrors.value = parsed.errors.concat(res.errors);
    bulkMsg.value = "已导入：新增 " + res.added + " 条关系，跳过 " + res.skipped + " 条重复"
      + (missing.length ? "；补进设定集 " + missing.length + " 人" : "");
    if (res.added) await saveNow();
  } catch (e) {
    bulkErrors.value = parsed.errors.concat([e?.message || String(e)]);
  } finally {
    bulkBusy.value = false;
  }
}

function pickImportFile() {
  importError.value = "";
  if (importInput.value) importInput.value.click();
}

async function onImportFile(ev) {
  const file = ev.target && ev.target.files && ev.target.files[0];
  if (ev.target) ev.target.value = "";
  if (!file) return;
  importError.value = "";
  try {
    const text = await file.text();
    const raw = JSON.parse(text);
    const parsed = parsePrototypeGraph(raw);
    const missing = missingPeopleFor(parsed.people);
    pendingImport.value = { parsed, missing, dropped: parsed.dropped, fileName: file.name };
  } catch (e) {
    pendingImport.value = null;
    importError.value = "导入失败：" + (e?.message || e);
  }
}

async function applyImport() {
  const p = pendingImport.value;
  if (!p || importBusy.value) return;
  if (!props.api || !overridesLoaded.value) { importError.value = "关系覆盖层不可用：先重试读取"; return; }
  if (p.missing.length && !guardCharacterEdit()) return;
  importBusy.value = true;
  importError.value = "";
  try {
    if (p.missing.length) {
      await postCharacter({ op: "ensure", names: p.missing });
      await nextTick();
      await nextTick();
    } else if (saveTimer || JSON.stringify(normalizeOverrides(overrides.value)) !== savedSnapshot.value) {
      const ok = await saveNow();
      if (!ok) throw new Error("关系覆盖层还没保存成功：先处理保存错误再导入。");
    }
    const res = applyLinkPlan(p.parsed.links, "json", p.parsed.nodes);
    if (res.added || p.parsed.nodes.length) await saveNow();
    setCharNotice("已导入 " + p.parsed.people.length + " 人、" + res.added + " 条关系"
      + (res.errors.length ? "（" + res.errors.length + " 条未导入）" : ""));
    if (res.errors.length) importError.value = res.errors.slice(0, 6).join("；");
    pendingImport.value = null;
  } catch (e) {
    importError.value = e?.message || String(e);
  } finally {
    importBusy.value = false;
  }
}

// ---------- 搜索定位 ----------
function openSearch() {
  searchFocused.value = true;
  nextTick(() => { if (searchInput.value) searchInput.value.focus(); });
}

function pickSearch(hit) {
  if (!hit) return;
  const n = graph.value.nodes.find((x) => x.key === hit.key);
  if (n) focusNode(n);
  searchQ.value = "";
  searchFocused.value = false;
}

function onSearchEnter() {
  if (searchHits.value.length) pickSearch(searchHits.value[0]);
}

function onSearchBlur() {
  setTimeout(() => { searchFocused.value = false; }, 120);
}

function focusNode(n) {
  if (!n) return;
  const sn = sim ? sim.nodes().find((x) => x.key === n.key) : null;
  if (sn && zoomBeh && svgHost.value) {
    const cur = zoomTransform(svgHost.value);
    const k = Math.max(1.15, Number(cur.k) || 1);
    const t = zoomIdentity
      .translate(viewW / 2 - sn.x * k, viewH / 2 - sn.y * k)
      .scale(k);
    select(svgHost.value).call(zoomBeh.transform, t);
    userInteracted = true;
  }
  selLinkKey.value = "";
  batchKeys.value = [];
  selNodeKey.value = n.key;
  searchQ.value = "";
  searchFocused.value = false;
  applyHighlight();
}

// ---------- 时间轴 ----------
function onChapterInput(ev) {
  const v = Number(ev.target.value);
  const mx = Math.max(1, Number(ev.target.max) || maxChapter.value);
  curChapter.value = (v >= mx) ? null : v;
}

// ---------- 导出 ----------
function linkEndName(x) {
  if (x && typeof x === "object") return x.name || x.key || "";
  return String(x == null ? "" : x);
}

function backgroundColor() {
  const card = (wrap.value && wrap.value.closest && wrap.value.closest(".card")) || wrap.value;
  if (!card) return "#ffffff";
  return getComputedStyle(card).backgroundColor || "#ffffff";
}

function buildExportSvgText(scale = 1) {
  const host = svgHost.value;
  if (!host || !sim) return "";
  const ns = sim.nodes();
  if (!ns.length) return "";
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  for (const n of ns) {
    minX = Math.min(minX, n.x - n.r - 24);
    maxX = Math.max(maxX, n.x + n.r + 24);
    minY = Math.min(minY, n.y - n.r - 24);
    maxY = Math.max(maxY, n.y + n.r + 40);
  }
  const pad = 32;
  const vbX = minX - pad;
  const vbY = minY - pad;
  const vbW = Math.max(1, maxX - minX + pad * 2);
  const vbH = Math.max(1, maxY - minY + pad * 2);

  // 导出不要带选中态（选中会改描边/压暗）
  const savedNode = selNodeKey.value;
  const savedLink = selLinkKey.value;
  if (savedNode || savedLink) {
    selNodeKey.value = "";
    selLinkKey.value = "";
    applyHighlight();
  }
  try {
    const clone = host.cloneNode(true);
    const origEls = [host, ...host.querySelectorAll("*")];
    const cloneEls = [clone, ...clone.querySelectorAll("*")];
    const PROPS = [
      "fill", "fill-opacity", "stroke", "stroke-width", "stroke-dasharray", "stroke-linecap",
      "stroke-linejoin", "stroke-opacity", "font-family", "font-size", "font-weight",
      "font-style", "text-anchor", "paint-order", "display",
    ];
    for (let i = 0; i < origEls.length && i < cloneEls.length; i += 1) {
      const cel = cloneEls[i];
      if (!cel.style) continue;
      const cs = getComputedStyle(origEls[i]);
      for (const p of PROPS) {
        const v = cs.getPropertyValue(p);
        if (v) cel.style.setProperty(p, v);
      }
    }
    clone.querySelectorAll(".rg-link-hit, [data-hit]").forEach((el) => el.remove());
    // data-key 里是 pairKey（用 \u0000 拼的）—— NUL 是 XML 非法字符，留着会让 PNG 的
    // Image 加载直接失败（SVG 文件也会是坏的）；导出物不需要这个交互锚点。
    clone.querySelectorAll("[data-key]").forEach((el) => el.removeAttribute("data-key"));
    const rootClone = clone.querySelector(".rg-root");
    if (rootClone) rootClone.removeAttribute("transform");
    clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
    clone.setAttribute("viewBox", vbX + " " + vbY + " " + vbW + " " + vbH);
    clone.setAttribute("width", String(Math.round(vbW * scale)));
    clone.setAttribute("height", String(Math.round(vbH * scale)));
    const bg = document.createElementNS("http://www.w3.org/2000/svg", "rect");
    bg.setAttribute("x", String(vbX));
    bg.setAttribute("y", String(vbY));
    bg.setAttribute("width", String(vbW));
    bg.setAttribute("height", String(vbH));
    bg.setAttribute("fill", backgroundColor());
    const anchor = rootClone || clone.firstChild;
    if (anchor) clone.insertBefore(bg, anchor); else clone.appendChild(bg);
    const xml = new XMLSerializer().serializeToString(clone);
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + xml;
  } finally {
    if (savedNode || savedLink) {
      selNodeKey.value = savedNode;
      selLinkKey.value = savedLink;
      applyHighlight();
    }
  }
}

function downloadBlob(filename, blob) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

function exportBaseName() {
  const raw = String(props.bookTitle || "关系图").trim();
  return (raw || "关系图").replace(/[\\/:*?"<>|]/g, "_").slice(0, 60);
}

function exportSvg() {
  const text = buildExportSvgText(1);
  if (!text) { setCharError("没有可导出的关系图"); return; }
  downloadBlob(exportBaseName() + "-关系图.svg", new Blob([text], { type: "image/svg+xml;charset=utf-8" }));
}

async function exportPng() {
  const text = buildExportSvgText(2);
  if (!text) { setCharError("没有可导出的关系图"); return; }
  const blob = new Blob([text], { type: "image/svg+xml;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  try {
    await new Promise((resolve, reject) => {
      const img = new Image();
      img.onload = () => {
        try {
          const c = document.createElement("canvas");
          c.width = Math.max(1, Math.round(img.naturalWidth || img.width || 600));
          c.height = Math.max(1, Math.round(img.naturalHeight || img.height || 400));
          const ctx = c.getContext("2d");
          ctx.fillStyle = backgroundColor();
          ctx.fillRect(0, 0, c.width, c.height);
          ctx.drawImage(img, 0, 0, c.width, c.height);
          c.toBlob((b) => {
            if (b) {
              downloadBlob(exportBaseName() + "-关系图.png", b);
              resolve();
            } else reject(new Error("PNG 导出失败，请改用 SVG"));
          }, "image/png");
        } catch (e) { reject(e); }
      };
      img.onerror = () => reject(new Error("PNG 导出失败，请改用 SVG"));
      img.src = url;
    });
  } catch (e) {
    setCharError(e?.message || String(e));
  } finally {
    URL.revokeObjectURL(url);
  }
}

function exportJson() {
  const data = {
    version: 2,
    kind: "character-relations",
    meta: {
      exported: new Date().toISOString(),
      maxChapter: maxChapter.value,
      title: props.bookTitle || "关系图",
    },
    nodes: graph.value.nodes.map((n) => ({ id: n.key, name: n.name, group: n.group || "" })),
    links: graph.value.links.map((l) => ({
      source: l.source,
      target: l.target,
      type: l.type,
      label: l.type === "custom" ? (l.label || "") : "",
      dir: l.dir || null,
      strength: typeof l.strength === "number" ? l.strength : 50,
      from: l.from_ch == null ? 1 : l.from_ch,
      to: l.to_ch == null ? null : l.to_ch,
      entries: (l.entries || []).map((e) => ({ from: e.from, text: e.text })),
      ...(l.extra ? { extra: true } : {}),
    })),
  };
  downloadBlob("relations.json", new Blob([JSON.stringify(data, null, 2)],
    { type: "application/json;charset=utf-8" }));
}

// ---------- 键盘 ----------
function onKeydown(e) {
  const t = e.target;
  const typing = t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT"
    || t.isContentEditable);
  const meta = e.ctrlKey || e.metaKey;
  if (meta && e.key.toLowerCase() === "f") {
    e.preventDefault();
    openSearch();
    return;
  }
  if (!typing && e.key === "/") {
    e.preventDefault();
    openSearch();
    return;
  }
  if (!typing && meta && e.key.toLowerCase() === "z") {
    e.preventDefault();
    if (e.shiftKey) redo(); else undo();
    return;
  }
  if (!typing && meta && e.key.toLowerCase() === "y") {
    e.preventDefault();
    redo();
    return;
  }
  if (e.key === "Escape") {
    if (nameInput.value) { closeNameInput(); return; }
    if (bulkOpen.value) { closeBulk(); return; }
    if (pendingImport.value) { pendingImport.value = null; return; }
    if (selNodeKey.value || selLinkKey.value) clearSelection();
  }
}

// ---------- d3 渲染 ----------
const STATUS_FILL = {
  major: "var(--viz-node-1)", minor: "var(--viz-node-2)", background: "var(--viz-node-3)",
  absent: "var(--viz-node-4)", ghost: "var(--viz-node-5)",
};

let sim = null, gRoot = null, nodeSel = null, linkSel = null, linkHitSel = null, labelSel = null;
let dragMoved = false;
let linkCopy = [];
let zoomBeh = null, viewW = 900, viewH = 580;
let userInteracted = false;
let teardown = false;

function radiusScale(maxTotal) {
  return scaleSqrt().domain([0, Math.max(1, maxTotal)]).range([8, 30]);
}

function lockBadge(g, r) {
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
  const arrow = d.dir === "one" ? "→" : "↔";
  const lines = [`${endName(d.source)} ${arrow} ${endName(d.target)} · ${linkTypeLabel(d)}`];
  if (typeof d.strength === "number") lines.push("强度：" + d.strength);
  if (d.from_ch != null || d.to_ch != null) {
    lines.push("章节：" + (d.from_ch == null ? 1 : d.from_ch) + " - "
      + (d.to_ch == null ? "至今" : d.to_ch));
  }
  if (d.entries && d.entries.length) {
    lines.push(...d.entries.map((e) => `${e.from} → ${e.text}`));
  } else if (d.extra) {
    lines.push("（手动补充的关系；设定集原文未改）");
  }
  return lines.join("\n");
}

function linkPath(d) {
  const a = d.source, b = d.target;
  if (!a || !b || typeof a !== "object" || typeof b !== "object") return "";
  const dx = b.x - a.x, dy = b.y - a.y;
  const len = Math.hypot(dx, dy) || 0.01;
  const ux = dx / len, uy = dy / len;
  const ar = a.r || 8, br = b.r || 8;
  const x1 = a.x + ux * (ar + 2), y1 = a.y + uy * (ar + 2);
  const x2 = b.x - ux * (br + 2), y2 = b.y - uy * (br + 2);
  const nx = -uy, ny = ux;
  const off = d._off || 0;
  const cx = (x1 + x2) / 2 + nx * off;
  const cy = (y1 + y2) / 2 + ny * off;
  d._cx = cx; d._cy = cy;
  if (linkStyle.value === "straight") {
    return "M " + (x1 + nx * off) + " " + (y1 + ny * off)
      + " L " + (x2 + nx * off) + " " + (y2 + ny * off);
  }
  return "M " + x1 + " " + y1 + " Q " + cx + " " + cy + " " + x2 + " " + y2;
}

function labelAnchor(d) {
  const a = d.source, b = d.target;
  if (!a || !b || typeof a !== "object" || typeof b !== "object") return null;
  const dx = b.x - a.x, dy = b.y - a.y;
  const len = Math.hypot(dx, dy) || 0.01;
  const ux = dx / len, uy = dy / len;
  const nx = -uy, ny = ux;
  const ar = a.r || 8, br = b.r || 8;
  const x1 = a.x + ux * (ar + 2), y1 = a.y + uy * (ar + 2);
  const x2 = b.x - ux * (br + 2), y2 = b.y - uy * (br + 2);
  const off = d._off || 0;
  const cx = d._cx != null ? d._cx : (x1 + x2) / 2 + nx * off;
  const cy = d._cy != null ? d._cy : (y1 + y2) / 2 + ny * off;
  return { x1, y1, x2, y2, cx, cy, nx, ny };
}

function paintFrame() {
  if (!sim || !nodeSel || !linkSel || teardown) return;
  const ch = curChapter.value;
  const dense = denseMode.value;
  const selKey = selNodeKey.value;
  const selLk = selLinkKey.value;
  linkSel.each(function (d) {
    const dd = linkPath(d);
    d._path = dd;
    select(this).attr("d", dd)
      .style("display", chapterActive(d, ch) ? null : "none");
  });
  if (linkHitSel) {
    linkHitSel.each(function (d) {
      select(this).attr("d", d._path || linkPath(d))
        .style("display", chapterActive(d, ch) ? null : "none");
    });
  }
  if (labelSel) {
    const placed = [];
    const ns = sim.nodes();
    labelSel.each(function (d) {
      const g = labelAnchor(d);
      if (!g) return;
      const cands = [0.5, 0.38, 0.62, 0.28, 0.72, 0.2, 0.8];
      let lx = (g.x1 + 2 * g.cx + g.x2) / 4;
      let ly = (g.y1 + 2 * g.cy + g.y2) / 4;
      let picked = false;
      for (const tt of cands) {
        const mt = 1 - tt;
        const px = mt * mt * g.x1 + 2 * mt * tt * g.cx + tt * tt * g.x2;
        const py = mt * mt * g.y1 + 2 * mt * tt * g.cy + tt * tt * g.y2;
        let blocked = false;
        for (const n of ns) {
          if (Math.hypot(n.x - px, n.y - py) < n.r + 14) { blocked = true; break; }
        }
        if (!blocked && placed.some((p) => Math.hypot(p.x - px, p.y - py) < 40)) blocked = true;
        if (blocked) continue;
        lx = px; ly = py;
        placed.push({ x: px, y: py });
        picked = true;
        break;
      }
      if (!picked) placed.push({ x: lx, y: ly });
      const active = chapterActive(d, ch);
      const related = selKey ? (d.source.key === selKey || d.target.key === selKey) : false;
      const visible = showLabels.value && active && d.type !== "other"
        && (!dense || related || d.key === selLk);
      select(this)
        .attr("x", lx + g.nx * 10)
        .attr("y", ly + g.ny * 10 + 4)
        .style("display", visible ? null : "none");
    });
  }
  nodeSel.attr("transform", (d) => `translate(${d.x},${d.y})`);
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
        const active = (d.source.key === k || d.target.key === k)
          && nbr.has(d.source.key) && nbr.has(d.target.key);
        c += active ? " hl" : " dim";
      }
      return c;
    });
    if (labelSel) {
      labelSel.attr("class", (d) => {
        let c = "rg-link-label";
        if (nbr) {
          const k = sel.value.key;
          const active = (d.source.key === k || d.target.key === k);
          c += active ? " hl" : " dim";
        }
        return c;
      });
    }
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
    if (labelSel) {
      labelSel.attr("class", (d) => "rg-link-label" + (d.key === k ? " hl" : " dim"));
    }
  } else {
    nodeSel.attr("class", (d) => "rg-node" + (d.ghost ? " ghost" : ""));
    linkSel.attr("class", (d) => "rg-link" + (d.ghost ? " ghostlink" : ""));
    if (labelSel) labelSel.attr("class", "rg-link-label");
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
  const savedPositions = loadSavedPositions();

  const data = graph.value;
  const w = Math.max(560, wrap.value?.clientWidth || 900);
  const h = Math.round(Math.min(640, Math.max(460, w * 0.5)));
  const root = select(host);
  root.selectAll("*").remove();
  const svg = root
    .attr("viewBox", `0 0 ${w} ${h}`)
    .attr("width", "100%")
    .attr("height", h);
  viewW = w;
  viewH = h;

  const dense = data.nodes.length > 24;
  const shrink = dense ? Math.max(0.5, 24 / data.nodes.length) : 1;
  const rScale = radiusScale(data.stats.maxTotal);
  const nodes = data.nodes.map((n) => {
    const nn = { ...n, r: rScale(n.total) * shrink };
    const p = oldPositions.get(n.key);
    if (p) { nn.x = p.x; nn.y = p.y; nn.fx = p.fx; nn.fy = p.fy; }
    else {
      const sp = savedPositions.get(n.key);
      if (sp) { nn.x = sp.x; nn.y = sp.y; nn.fx = sp.x; nn.fy = sp.y; }
    }
    return nn;
  });
  linkCopy = data.links.map((l) => ({ ...l }));
  // 平行边：同一对的多条线沿垂直方向错开（弧线）
  const pairGroups = new Map();
  for (const l of linkCopy) {
    const k = pairKey(l.source, l.target);
    if (!pairGroups.has(k)) pairGroups.set(k, []);
    pairGroups.get(k).push(l);
  }
  for (const arr of pairGroups.values()) {
    arr.forEach((l, i) => {
      l._off = arr.length > 1 ? (i - (arr.length - 1) / 2) * 36 : 0;
    });
  }

  // 箭头 marker（每个类型一条；fill 用该类型色）
  const defs = svg.append("defs");
  for (const t of RELATION_TYPES) {
    const m = defs.append("marker")
      .attr("id", "rg-arw-" + t.key)
      .attr("viewBox", "0 0 10 10")
      .attr("refX", 9).attr("refY", 5)
      .attr("markerWidth", 6).attr("markerHeight", 6)
      .attr("orient", "auto-start-reverse");
    m.append("path").attr("d", "M 0 0 L 10 5 L 0 10 z").style("fill", t.color);
  }

  gRoot = svg.append("g").attr("class", "rg-root");
  const gLinks = gRoot.append("g").attr("class", "rg-links");
  const gNodes = gRoot.append("g").attr("class", "rg-nodes");
  const gLabels = gRoot.append("g").attr("class", "rg-link-labels");

  if (!keepView) userInteracted = false;
  zoomBeh = zoom().scaleExtent([0.3, 3]).on("zoom", (ev) => {
    if (ev.sourceEvent) userInteracted = true;
    gRoot.attr("transform", ev.transform);
  });
  svg.call(zoomBeh);
  // d3-zoom 自带“双击放大”——关掉它，双击空白处留给“加人”（2026-12-21 P3）。
  svg.on("dblclick.zoom", null);
  if (oldZoom) svg.call(zoomBeh.transform, oldZoom);

  const arrowA = arrowAttrs();
  linkSel = gLinks
    .selectAll("path.rg-link")
    .data(linkCopy)
    .join("path")
    .attr("class", (d) => "rg-link" + (d.ghost ? " ghostlink" : ""))
    .attr("data-src", (d) => endName(d.source))
    .attr("data-tgt", (d) => endName(d.target))
    .attr("data-key", (d) => d.key)
    .attr("fill", "none")
    .style("stroke", (d) => relationTypeOf(d.type).color)
    .attr("stroke-width", (d) => linkWidth(d))
    .attr("stroke-linecap", "round")
    .attr("opacity", 0.55)
    .attr("stroke-dasharray", (d) => (typeof d.strength === "number" && d.strength < 0 ? "5 4" : null))
    .attr("marker-end", (d) => arrowA.end(d))
    .attr("marker-start", (d) => arrowA.start(d))
    .style("pointer-events", "none");

  linkSel.append("title").text((d) => linkTitle(d));

  linkHitSel = gLinks
    .selectAll("path.rg-link-hit")
    .data(linkCopy)
    .join("path")
    .attr("class", "rg-link-hit")
    .attr("data-src", (d) => endName(d.source))
    .attr("data-tgt", (d) => endName(d.target))
    .attr("data-key", (d) => d.key)
    .attr("fill", "none")
    .attr("stroke-width", 18)
    .style("stroke", "transparent")
    .style("pointer-events", "stroke")
    .style("cursor", "pointer")
    .on("click", (ev, d) => {
      ev.stopPropagation();
      if (dragMoved) return;
      onLinkClick(d);
    });

  labelSel = gLabels
    .selectAll("text.rg-link-label")
    .data(linkCopy)
    .join("text")
    .attr("class", "rg-link-label")
    .attr("text-anchor", "middle")
    .text((d) => linkLabelText(d));

  nodeSel = gNodes
    .selectAll("g")
    .data(nodes, (d) => d.key)
    .join("g")
    .attr("class", (d) => "rg-node" + (d.ghost ? " ghost" : ""))
    .style("cursor", (d) => (d.ghost ? "default" : "pointer"));

  nodeSel
    .append("circle")
    .attr("r", (d) => d.r)
    .style("fill", (d) => (d.group ? groupColor(d.group) : (STATUS_FILL[d.level] || "var(--viz-node-3)")))
    .style("stroke", (d) => levelStyle(d.level).stroke)
    .attr("stroke-width", (d) => levelStyle(d.level).width)
    .attr("stroke-dasharray", (d) => levelStyle(d.level).dash);

  nodeSel
    .append("text")
    .attr("class", "rg-label")
    .attr("text-anchor", "middle")
    .attr("dy", (d) => d.r + 13)
    .text((d) => d.name);
  nodeSel.each(function (d) {
    if (d.locked && !d.ghost) lockBadge(select(this), d.r);
    select(this).append("title").text(
      [
        d.name + (d.ghost ? "（未入册，仅出现在别人的关系描述里）" : ""),
        d.role ? "定位：" + d.role : "",
        d.group ? "阵营：" + d.group : "",
        d.locked ? "🔒 锁定（设定集里写死，不可违逆）" : "",
        `出场：${d.total} 次 / ${d.chapters} 章` + (d.first ? `（首见第 ${d.first} 章）` : ""),
        `分级：${levelStyle(d.level).label}`,
        `关系数：${d.degree}`,
      ].filter(Boolean).join("\n")
    );
  });

  const dragBeh = drag()
    .filter((ev, d) => !d.ghost)
    .on("start", (ev, d) => {
      dragMoved = false;
      userInteracted = true;
      if (!ev.active) sim.alphaTarget(0.25).restart();
      d.fx = d.x; d.fy = d.y;
    })
    .on("drag", (ev, d) => {
      dragMoved = true;
      d.fx = ev.x; d.fy = ev.y;
    })
    .on("end", (ev, d) => {
      if (!ev.active) sim.alphaTarget(0);
      savePositions();
    });
  nodeSel.call(dragBeh);

  nodeSel.on("click", (ev, d) => {
    ev.stopPropagation();
    if (dragMoved) return;
    onNodeClick(d);
  });
  svg.on("click", () => { onBlankClick(); });
  svg.on("dblclick", (ev) => {
    if (!editMode.value) return;
    const target = ev.target;
    if (target && target.closest && (target.closest(".rg-node") || target.closest(".rg-side"))) return;
    const rect = wrap.value ? wrap.value.getBoundingClientRect() : { left: 0, top: 0 };
    openNameInput(Math.round(ev.clientX - rect.left), Math.round(ev.clientY - rect.top));
  });

  sim = forceSimulation(nodes)
    .force("link", forceLink(linkCopy).id((d) => d.key)
      .distance((l) => 96 + 26 * Math.min(3, (l.entries || []).length))
      .strength(0.35))
    .force("charge", forceManyBody().strength((d) => -300 - (d.r || 8) * 6))
    .force("center", forceCenter(w / 2, h / 2))
    .force("collide", forceCollide().radius((d) => (d.r || 8) + 16))
    .force("x", forceX(w / 2).strength(0.035))
    .force("y", forceY(h / 2).strength(0.095))
    .alphaDecay(0.035)
    .on("tick", paintFrame)
    .on("end", () => {
      if (teardown) return;
      savePositions();
      if (!userInteracted) fitToContent();
    });

  sim.stop();
  if (settle) {
    for (let i = 0; i < 320; i++) sim.tick();
  } else {
    sim.alpha(0);
    sim.tick();
  }
  paintFrame();
  savePositions();
  if (!keepView) fitToContent();
  applyHighlight();
}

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

// ---------- 监听 ----------
onMounted(async () => {
  window.addEventListener("keydown", onKeydown);
  await nextTick();
  await loadPositions();
  safeBuild();
  await loadOverrides();
});

onUnmounted(() => {
  teardown = true;
  window.removeEventListener("keydown", onKeydown);
  if (sim) sim.stop();
  if (saveTimer) { clearTimeout(saveTimer); saveTimer = null; }
  if (posSaveTimer) { clearTimeout(posSaveTimer); posSaveTimer = null; }
  if (noticeTimer) { clearTimeout(noticeTimer); noticeTimer = null; }
  if (props.api) flushPositionsSave();
  if (props.api && overridesLoaded.value && (dirty.value || saveState.value === "error")) {
    flushSave().catch(() => {});
  }
});

watch(() => props.bookTitle, async () => {
  if (teardown) return;
  await loadPositions();
  await nextTick();
  safeBuild({ settle: false, keepView: true });
});

watch(sel, (n) => {
  renameDraft.value = n ? n.name : "";
  groupDraft.value = n ? (n.group || "") : "";
  renameConfirm.value = false;
  deleteConfirm.value = false;
  deleteChecked.value = false;
}, { immediate: true });

watch(selLink, (l) => {
  if (l) {
    customLabelDraft.value = l.type === "custom" ? (l.label || "") : "";
    strengthDraft.value = displayStrength(l);
    fromDraft.value = l.from_ch == null ? 1 : l.from_ch;
    toDraft.value = l.to_ch == null ? "" : l.to_ch;
  } else {
    customLabelDraft.value = "";
    strengthDraft.value = 50;
    fromDraft.value = 1;
    toDraft.value = "";
  }
}, { immediate: true });

watch([() => props.setting, () => props.appearances, () => props.alias], async () => {
  const pending = pendingSelectKey.value;
  selNodeKey.value = "";
  selLinkKey.value = "";
  batchKeys.value = [];
  renameConfirm.value = false;
  deleteConfirm.value = false;
  await nextTick();
  safeBuild();
  if (pending && graph.value.nodes.some((n) => n.key === pending)) {
    pendingSelectKey.value = "";
    selNodeKey.value = pending;
    applyHighlight();
  } else if (pending) {
    pendingSelectKey.value = "";
  }
});

watch(overrides, async () => {
  if (teardown) return;
  await nextTick();
  softBuild();
});

watch([curChapter, showLabels, denseMode], async () => {
  if (teardown) return;
  await nextTick();
  if (selLinkKey.value) {
    const l = graph.value.links.find((x) => x.key === selLinkKey.value);
    if (l && !chapterActive(l, curChapter.value)) selLinkKey.value = "";
  }
  paintFrame();
  applyHighlight();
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
  <div class="rg-wrap" :class="{ 'rg-dense': denseMode }" ref="wrap">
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
        <UiButton class="rg-add-person" :disabled="charBusy" @click="openNameInputCenter"
                  title="在图上加一个新人物（写回设定集，自动备份）">＋加人</UiButton>
        <UiButton class="rg-bulk-toggle" :variant="bulkOpen ? 'on' : 'default'" @click="toggleBulk"
                  title="按文本批量加人物与关系">批量导入</UiButton>
      </template>
      <span class="spacer"></span>
      <div class="rg-search-wrap">
        <input ref="searchInput" v-model="searchQ" class="rg-search" type="search"
               placeholder="找人名（Ctrl+F）" aria-label="在关系图里找人名" autocomplete="off"
               @focus="searchFocused = true" @blur="onSearchBlur"
               @keydown.enter.prevent="onSearchEnter" @keydown.esc.prevent="searchQ = ''; $event.target.blur()" />
        <div v-if="searchFocused && searchQ.trim()" class="rg-search-list">
          <div v-if="!searchHits.length" class="rg-search-empty meta">没有匹配的名字</div>
          <button v-for="h in searchHits" :key="h.key" type="button" class="rg-search-hit"
                  @mousedown.prevent="pickSearch(h)">
            <span>{{ h.name }}</span>
            <span class="meta">{{ h.ghost ? "未入册" : h.degree + " 条关系" }}</span>
          </button>
        </div>
      </div>
      <button class="mini rg-label-toggle" :class="{ on: showLabels }" type="button"
              :aria-pressed="showLabels" @click="showLabels = !showLabels"
              title="显示 / 隐藏关系线旁的名称">关系名</button>
      <button class="mini rg-link-style" :class="{ on: linkStyle === 'straight' }" type="button"
              data-cl="rg-link-style" :aria-pressed="linkStyle === 'straight'"
              @click="toggleLinkStyle" title="关系线在曲线与直线之间切换">
        {{ linkStyle === "straight" ? "连线：直线" : "连线：曲线" }}
      </button>
      <button class="mini rg-arrow-both" :class="{ on: arrowBoth }" type="button"
              data-cl="rg-arrow-both" :aria-pressed="arrowBoth"
              @click="toggleArrowBoth" title="对称关系两端都画箭头">双向箭头</button>
      <span class="rg-export-group">
        <button class="mini rg-export-svg" type="button" @click="exportSvg" title="导出当前关系图为 SVG">SVG</button>
        <button class="mini rg-export-png" type="button" @click="exportPng" title="导出当前关系图为 PNG">PNG</button>
        <button class="mini rg-export-json" type="button" @click="exportJson" title="导出关系图 JSON（可再导入）">JSON</button>
        <button class="mini rg-import-json" type="button" @click="pickImportFile" title="导入原型 / 关系图 JSON">导入</button>
      </span>
      <input ref="importInput" class="rg-file" type="file" accept=".json,application/json"
             aria-label="选择要导入的关系图 JSON" @change="onImportFile" />
      <button class="mini rg-unmatched-toggle" @click="showUnmatched = !showUnmatched">
        未匹配清单 ({{ stats.ghostCount }} 名 / {{ stats.unmatchedCount }} 条)
      </button>
      <button class="mini rg-relayout" @click="relayout">重新布局</button>
      <button class="mini rg-refresh" :disabled="busyRefresh" @click="refreshData">
        {{ busyRefresh ? "刷新中…" : "刷新出场数据" }}
      </button>
    </div>

    <div class="rg-timeline">
      <label class="rg-timeline-label" for="rg-ch">按章看关系</label>
      <input id="rg-ch" class="rg-range rg-ch" type="range" min="1" :max="maxChapter"
             :value="chapterSliderValue" @input="onChapterInput" aria-label="按章节筛选关系" />
      <span class="rg-ch-val meta">{{ chapterLabel }}</span>
      <span class="meta">拉到最右 = 全部</span>
    </div>

    <div v-if="editMode" class="rg-edit-hint meta">
      <span>编辑中：点角色看关系；先点一个角色再点另一个可连线；点关系线改类型/强度/章节；双击空白处加人；人物改名/删除在右侧。人物改动不进撤销栈，保存前自动备份。</span>
      <span class="rg-save-state" :class="{ 'rg-save-bad': saveState === 'error' }">{{ saveLabel }}</span>
    </div>

    <div v-if="charError" class="rg-alert rg-char-error">
      <span>{{ charError }}</span>
      <span class="spacer"></span>
      <UiButton @click="charError = ''">知道了</UiButton>
    </div>
    <div v-if="charNotice" class="rg-notice rg-char-notice">{{ charNotice }}</div>

    <div v-if="bulkOpen" class="rg-bulk">
      <div class="rg-bulk-head">
        <b>批量导入</b>
        <span class="meta">每行一条：甲 --师徒--> 乙；关系可带章节区间 甲 --恋人(3-12)--> 乙；只写名字 = 加人</span>
      </div>
      <textarea v-model="bulkText" class="prompt-text rg-bulk-text" rows="4"
                placeholder="沈砚 --师徒--> 老韩&#10;林晚晴 --恋人(3-12)--> 沈砚&#10;周决 -> 苏离"
                aria-label="批量导入关系文本"></textarea>
      <div class="row-wrap rg-bulk-actions">
        <UiButton variant="primary" class="rg-bulk-apply" :disabled="bulkBusy" @click="runBulkImport">
          {{ bulkBusy ? "导入中…" : "导入" }}
        </UiButton>
        <UiButton class="rg-bulk-cancel" @click="closeBulk">取消</UiButton>
        <span class="meta rg-bulk-msg">{{ bulkMsg }}</span>
      </div>
      <ul v-if="bulkErrors.length" class="rg-bulk-errors">
        <li v-for="(e, i) in bulkErrors" :key="i" class="meta">{{ e }}</li>
      </ul>
    </div>

    <div v-if="pendingImport" class="rg-import-preview">
      <b>导入 {{ pendingImport.fileName }}</b>
      <div class="meta">
        JSON 图：{{ pendingImport.parsed.people.length }} 人 / {{ pendingImport.parsed.links.length }} 条关系<template
        v-if="pendingImport.missing.length">；其中 {{ pendingImport.missing.length }} 个新人物会补进设定集（会保存，自动备份）</template>。
        已有设定集关系里没出现在 JSON 的会保留（不删原文）。
      </div>
      <div v-if="pendingImport.dropped.length" class="meta">
        跳过无法识别的端点 {{ pendingImport.dropped.length }} 条：{{ pendingImport.dropped.slice(0, 4).join("、") }}
      </div>
      <div class="row-wrap rg-import-actions">
        <UiButton variant="primary" class="rg-import-apply" :disabled="importBusy" @click="applyImport">
          {{ importBusy ? "导入中…" : "确认导入" }}
        </UiButton>
        <UiButton class="rg-import-cancel" @click="pendingImport = null">取消</UiButton>
      </div>
    </div>
    <div v-if="importError" class="rg-alert rg-import-error">
      <span>{{ importError }}</span>
      <span class="spacer"></span>
      <UiButton @click="importError = ''">知道了</UiButton>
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
          <code>{ "未匹配名": "正式角色名" }</code> 后刷新；也可以在编辑模式下选中它，点“补进设定集”。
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
            <b>{{ selLink.source }} {{ selLink.dir === "one" ? "→" : "↔" }} {{ selLink.target }}</b>
            <span v-if="selLink.ghost" class="pill st-gate">含未入册</span>
            <span class="pill">{{ linkTypeLabel(selLink) }}</span>
          </div>

          <template v-if="!editMode">
            <div v-if="selLink.extra" class="meta">这条关系是手动补的，设定集里还没有原文。</div>
            <div v-else class="rg-field">
              <label>设定集原文</label>
              <div v-for="(e, i) in selLink.entries" :key="i" class="meta">{{ e.from }} → {{ e.text }}</div>
            </div>
            <div class="meta">方向：{{ selLink.dir === "one" ? "有向（画了箭头）" : "对称（不画箭头）" }}</div>
            <div class="meta">
              章节：第 {{ selLink.from_ch == null ? 1 : selLink.from_ch }} 章
              {{ selLink.to_ch == null ? "起至今" : "到第 " + selLink.to_ch + " 章" }}
            </div>
            <div v-if="typeof selLink.strength === 'number'" class="meta">
              强度 {{ selLink.strength }}（负值在图上画虚线）
            </div>
            <div class="meta">切到“编辑关系”可以改类型、强度、章节与隐藏。</div>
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
                <div v-if="recentCustomLabels.length" class="rg-recent">
                  <span class="meta">用过：</span>
                  <button v-for="x in recentCustomLabels" :key="x" type="button" class="rg-recent-tag"
                          @mousedown.prevent="applyRecentLabel(x)">{{ x }}</button>
                </div>
              </div>

              <div class="rg-field">
                <label for="rg-strength">关系强度：<b>{{ strengthDraft }}</b></label>
                <input id="rg-strength" type="range" class="rg-range" min="-100" max="100" step="5"
                       v-model.number="strengthDraft" @change="commitStrength" />
                <div class="meta">正值为亲近；负值画成虚线（疏离 / 敌对）。</div>
              </div>

              <div class="rg-field">
                <label>章节区间（起 - 止，止留空 = 至今）</label>
                <div class="row-wrap rg-range-row">
                  <input id="rg-from-ch" type="number" min="1" step="1" class="rg-input rg-num"
                         v-model="fromDraft" aria-label="起始章" @change="commitRange" />
                  <span>—</span>
                  <input id="rg-to-ch" type="number" min="1" step="1" class="rg-input rg-num"
                         v-model="toDraft" placeholder="至今" aria-label="结束章" @change="commitRange" />
                </div>
                <div class="meta">拉到时间轴第几章，就能看到那时还存在的关系。</div>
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
                <UiButton v-if="selLink.extra" class="rg-delete-link" variant="danger-ghost"
                          @click="deleteSelectedLink">删除这条关系</UiButton>
                <UiButton class="rg-add-parallel" @click="addParallelLink"
                          title="同一对角色再连一条关系（平行边）">再加一条</UiButton>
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
            <span v-if="sel.group" class="pill">{{ sel.group }}</span>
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

          <template v-if="editMode">
            <template v-if="sel.ghost">
              <div class="rg-field">
                <label>未入册</label>
                <div class="meta">只在别人关系描述里出现，设定集里没有角色卡。</div>
                <UiButton class="rg-promote-ghost" :disabled="charBusy" @click="promoteGhost"
                          title="把这个名字补成设定集里的正式角色（会保存，自动备份）">补进设定集</UiButton>
              </div>
            </template>
            <template v-else>
              <div class="rg-field">
                <label for="rg-rename-input">名字</label>
                <div class="row-wrap rg-rename-row">
                  <input id="rg-rename-input" class="text-input rg-input rg-input-inline" maxlength="80"
                         v-model="renameDraft" :disabled="charBusy" aria-label="角色名"
                         @keydown.enter.prevent="askRename" />
                  <UiButton class="rg-rename-btn" :disabled="charBusy || renameDraft.trim() === sel.name"
                            @click="askRename">改名</UiButton>
                </div>
                <div v-if="renameConfirm" class="rg-confirm rg-rename-confirm">
                  把“{{ sel.name }}”改成“{{ renameDraft.trim() }}”：会同步改写其他人关系里指向旧名的条目，
                  覆盖层也会一起改；保存前自动备份，不进撤销栈。
                  <div class="row-wrap rg-confirm-actions">
                    <UiButton variant="primary" class="rg-rename-confirm-btn" :disabled="charBusy"
                              @click="confirmRename">确认改名</UiButton>
                    <UiButton class="rg-rename-cancel" @click="renameConfirm = false">取消</UiButton>
                  </div>
                </div>
              </div>

              <div class="rg-field">
                <label for="rg-group-input">阵营（只存在覆盖层，不改设定集原文）</label>
                <input id="rg-group-input" class="text-input rg-input rg-input-inline" maxlength="40"
                       list="rg-group-list" v-model="groupDraft" placeholder="留空 = 不分阵营"
                       aria-label="阵营名" @change="commitGroup" @keydown.enter.prevent="commitGroup" />
                <datalist id="rg-group-list">
                  <option v-for="g in groups" :key="g" :value="g"></option>
                </datalist>
              </div>
            </template>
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
                          title="打开这条关系的强度 / 章节 / 自定义名">详情</UiButton>
              </div>
              <div v-if="batchKeys.length" class="rg-batch">
                <span class="meta">已选 {{ batchKeys.length }}</span>
                <select v-model="batchType" class="rg-select" aria-label="批量关系类型">
                  <option v-for="t in typeChoices" :key="t.key" :value="t.key">{{ t.label }}</option>
                </select>
                <UiButton class="rg-batch-apply" @click="applyBatchType">应用</UiButton>
                <UiButton variant="danger-ghost" class="rg-batch-hide" @click="hideBatch">隐藏</UiButton>
              </div>
              <div class="meta">点“详情”或图上的关系线，可改强度、章节与自定义名；同一对可再加平行关系。</div>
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

          <template v-if="editMode && !sel.ghost">
            <div class="rg-danger-zone">
              <UiButton v-if="!deleteConfirm" class="rg-delete-person" variant="danger-ghost"
                        :disabled="charBusy || sel.locked" @click="askDelete"
                        :title="sel.locked ? 'locked 角色请到角色页签处理' : '从设定集删掉这个角色（自动备份）'">
                删除人物
              </UiButton>
              <div v-if="sel.locked" class="meta">locked 角色不能在关系图上删除；请到角色页签处理。</div>
              <div v-if="deleteConfirm" class="rg-confirm rg-delete-confirm">
                删除“{{ sel.name }}”会从设定集移出这个角色，并删掉其他角色关系里指向 TA 的条目
                （保存前自动备份，不进撤销栈）。
                <label class="rg-confirm-check">
                  <input type="checkbox" v-model="deleteChecked" /> 我确认删除这个角色
                </label>
                <div class="row-wrap rg-confirm-actions">
                  <UiButton variant="danger" class="rg-delete-confirm-btn" :disabled="charBusy || !deleteChecked"
                            @click="confirmDelete">确认删除</UiButton>
                  <UiButton class="rg-delete-cancel" @click="deleteConfirm = false; deleteChecked = false">取消</UiButton>
                </div>
              </div>
            </div>
          </template>
        </template>

        <div v-else class="empty">
          <template v-if="editMode">
            点一个角色查看 / 修改关系；先点一个角色再点另一个，会连一条新关系；点关系线可改类型、强度、章节。
            双击空白处可以加人；角色面板里能改名、填阵营、删除人物（有确认与备份）。
          </template>
          <template v-else>
            点节点查看详情；拖拽可固定位置；滚轮缩放、空白处拖拽平移。用上方搜索框或 Ctrl+F 可以找人。
          </template>
        </div>

        <div v-if="editMode && hiddenEntries.length" class="rg-hidden-list">
          <b class="meta">已隐藏的关系（{{ hiddenEntries.length }}）</b>
          <div v-for="h in hiddenEntries" :key="h.kind + ':' + h.key" class="rg-hidden-row row-wrap">
            <span>{{ h.entry.source }} ↔ {{ h.entry.target }}</span>
            <span class="meta">{{ typeLabelOf(h.entry.type, h.entry.label) }}</span>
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
      <div v-if="groups.length" class="rg-legend row-wrap rg-group-legend">
        <b class="meta">阵营</b>
        <span v-for="g in groups" :key="g" class="rg-legend-item rg-group-legend-item">
          <span class="rg-dot" :style="{ background: groupColor(g) }"></span>{{ g }}
        </span>
      </div>
      <div class="rg-legend row-wrap">
        <b class="meta">描边分级 / 圆大小 = 出场次数</b>
        <span v-for="l in levelLegend" :key="l.k" class="rg-legend-item">{{ l.label }}</span>
      </div>
    </div>

    <div v-if="nameInput" class="rg-name-pop" :style="{ left: nameInput.x + 'px', top: nameInput.y + 'px' }">
      <input ref="nameInputEl" v-model="nameInput.value" class="text-input rg-input rg-name-input"
             maxlength="80" placeholder="人物名" aria-label="新人物名" autocomplete="off"
             @keydown.enter.prevent="submitNameInput" @keydown.esc.prevent="closeNameInput"
             @blur="onNameBlur" />
      <div class="meta">回车确认 · Esc 取消</div>
      <div v-if="nameInput.error" class="meta rg-name-error">{{ nameInput.error }}</div>
    </div>
  </div>
</template>

<style scoped>
.rg-wrap { position: relative; min-width: 0; }
.rg-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 8px; }
.rg-body { display: grid; grid-template-columns: minmax(0, 1fr) 320px; gap: 16px; align-items: start; }
.rg-svg { width: 100%; display: block; background: var(--card); border: 1px solid var(--border);
          border-radius: 12px; }
.rg-side { border: 1px solid var(--border); border-radius: 12px; padding: 12px; background: var(--card);
           max-height: 640px; overflow: auto; }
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

.rg-search-wrap { position: relative; }
.rg-search { width: 176px; height: 30px; padding: 0 8px; box-sizing: border-box; border: 1px solid var(--border);
             border-radius: 8px; background: var(--field); color: var(--ink); font-size: 13px; }
.rg-search:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.rg-search-list { position: absolute; top: 34px; left: 0; z-index: 20; width: 220px; max-height: 260px;
                  overflow: auto; border: 1px solid var(--border); border-radius: 8px; background: var(--card);
                  box-shadow: var(--shadow); padding: 4px; }
.rg-search-hit { display: flex; align-items: center; justify-content: space-between; gap: 8px; width: 100%;
                 min-height: 30px; padding: 0 8px; border: 0; border-radius: 6px; background: transparent;
                 color: var(--ink); font-size: 13px; cursor: pointer; text-align: left; }
.rg-search-hit:hover, .rg-search-hit:focus-visible { background: var(--field-hover); outline: none; }
.rg-search-empty { padding: 6px 8px; }
.rg-export-group { display: inline-flex; gap: 4px; flex-wrap: wrap; }
.rg-file { display: none; }

.rg-timeline { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 8px; }
.rg-timeline-label { font-size: 13px; color: var(--muted); }
.rg-ch { width: 220px; height: 24px; accent-color: var(--accent); }
.rg-ch-val { min-width: 48px; }

.rg-edit-hint { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; margin-bottom: 8px; }
.rg-save-state { color: var(--muted); }
.rg-save-bad { color: var(--ink-bad); }
.rg-alert { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; margin-bottom: 8px;
            padding: 8px 12px; border: 1px solid var(--bad); border-radius: 8px;
            background: var(--card); color: var(--ink-bad); font-size: 13px; line-height: 1.6; }
.rg-notice { margin-bottom: 8px; padding: 8px 12px; border: 1px solid var(--ok); border-radius: 8px;
             background: var(--field); color: var(--ink); font-size: 13px; line-height: 1.6; }

.rg-bulk, .rg-import-preview { border: 1px solid var(--border); border-radius: 8px; padding: 12px;
                               margin-bottom: 8px; background: var(--field); }
.rg-bulk-head { display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; margin-bottom: 8px; }
.rg-bulk-text { width: 100%; min-height: 96px; box-sizing: border-box; margin-bottom: 8px; }
.rg-bulk-errors { margin: 8px 0 0; padding-left: 20px; }
.rg-import-actions, .rg-bulk-actions { margin-top: 8px; }

.rg-type-grid { display: flex; flex-wrap: wrap; gap: 8px; }
.rg-type-btn { display: inline-flex; align-items: center; gap: 8px; min-height: 30px;
               padding: 0 8px; border: 1px solid var(--border); border-radius: 8px;
               background: var(--field); color: var(--ink); font-size: 13px; cursor: pointer; }
.rg-type-btn:hover { border-color: var(--accent); }
.rg-type-btn.on { border-color: var(--accent); background: var(--field-hover); }
.rg-type-btn:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.rg-input { width: 100%; height: 30px; padding: 0 8px; box-sizing: border-box; }
.rg-input-inline { width: auto; flex: 1 1 140px; min-width: 100px; }
.rg-num { width: 80px; }
.rg-select { height: 30px; min-height: 30px; padding: 0 8px; border: 1px solid var(--border);
             border-radius: 8px; background: var(--field); color: var(--ink); font-size: 13px; }
.rg-select:focus-visible, .rg-input:focus-visible, .rg-range:focus-visible {
  outline: 2px solid var(--accent); outline-offset: 2px;
}
.rg-range { width: 100%; accent-color: var(--accent); height: 24px; }
.rg-timeline .rg-ch { width: 240px; flex: 0 0 240px; }
.rg-link-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-top: 4px; }
.rg-batch { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin: 8px 0;
            padding: 8px; border: 1px solid var(--border); border-radius: 8px; background: var(--field); }
.rg-rel-type { flex: 1 1 96px; min-width: 96px; max-width: 150px; }
.rg-hidden-list { margin-top: 12px; padding-top: 8px; border-top: 1px solid var(--border);
                  display: flex; flex-direction: column; gap: 8px; }
.rg-recent { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin-top: 6px; }
.rg-recent-tag { min-height: 28px; padding: 0 8px; border: 1px solid var(--border); border-radius: 6px;
                 background: var(--field); color: var(--ink); font-size: 12px; cursor: pointer; }
.rg-recent-tag:hover { border-color: var(--accent); }
.rg-recent-tag:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }

.rg-rename-row { margin-top: 4px; }
.rg-confirm { margin-top: 8px; padding: 8px; border: 1px solid var(--border); border-radius: 8px;
              background: var(--card); font-size: 13px; line-height: 1.6; color: var(--ink); }
.rg-confirm-actions { margin-top: 8px; }
.rg-confirm-check { display: inline-flex; align-items: center; gap: 8px; margin-top: 8px;
                    font-size: 13px; color: var(--ink); cursor: pointer; }
.rg-danger-zone { margin-top: 12px; padding-top: 12px; border-top: 1px dashed var(--border); }

.rg-name-pop { position: absolute; z-index: 30; width: 208px; padding: 8px; border: 1px solid var(--border);
               border-radius: 8px; background: var(--card); box-shadow: var(--shadow); }
.rg-name-input { margin-bottom: 4px; }

/* d3 创建的元素没有 Vue 的 scoped 属性，必须用 :deep() 才会命中 */
:deep(.rg-link) { stroke-linecap: round; }
:deep(.rg-link.ghostlink) { stroke-dasharray: 3 3; opacity: 0.35; }
:deep(.rg-link.dim) { opacity: 0.1; }
:deep(.rg-link.hl) { opacity: 0.95; stroke-width: 2.4; }
:deep(.rg-link-label) { font-size: 11px; fill: var(--ink); pointer-events: none;
                        paint-order: stroke; stroke: var(--card); stroke-width: 3px; stroke-linejoin: round; }
:deep(.rg-link-label.dim) { opacity: 0.12; }
:deep(.rg-link-label.hl) { opacity: 1; }
:deep(.rg-node circle) { transition: fill 0.12s ease; }
:deep(.rg-node .rg-label) {
  font-size: 12px; fill: var(--ink); pointer-events: none;
  paint-order: stroke; stroke: var(--card); stroke-width: 3px; stroke-linejoin: round;
}
:deep(.rg-node.ghost .rg-label) { fill: var(--muted); font-style: italic; }
:deep(.rg-node.dim) { opacity: 0.22; }
:deep(.rg-node.hl circle) { stroke: var(--accent); stroke-width: 2.6; }
:deep(.rg-node.sel circle) { fill: var(--viz-node-5); stroke: var(--accent); stroke-width: 3; }

/* 密集模式（>24 人）：标签收起，选中或悬停时再露出（原型口径） */
.rg-wrap.rg-dense :deep(.rg-node .rg-label) { display: none; }
.rg-wrap.rg-dense :deep(.rg-node.sel .rg-label), .rg-wrap.rg-dense :deep(.rg-node:hover .rg-label) { display: inline; }
</style>
