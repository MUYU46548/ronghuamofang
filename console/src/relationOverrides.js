// 人物关系覆盖层（2026-12-20，问卷 T2=A；2026-12-21 扩 P3）——**纯函数、无 DOM、无 Vue**。
//
// 为什么单独一层：编辑器改的是“用户对这层关系的判断”（类型 / 自定义名 / 强度 / 隐藏 /
// 章节区间 / 方向 / 平行边 / 阵营），不覆盖 setting.json 里的原始描述。buildGraph 先按
// 原逻辑装配，再把覆盖层盖上去。
//
// 数据落在 data/setting/relationOverrides.json，形如：
//   { version: 1, kind: "relation-overrides",
//     links:       [ { source, target, type, label, strength?, from_ch?, to_ch?, dir?, hidden? } ],
//     extra_links: [ { id, source, target, type, label, strength?, from_ch?, to_ch?, dir?, hidden? } ],
//     nodes:       [ { name, group } ] }
//
// 语义（向后兼容 2026-12-20 的 v1，只有 links 的文件照读）：
// - links 是**一对角色一条主覆盖**（匹配 setting.json 装出来的边；没有原边则补一条 extra）。
// - extra_links 是**同一对角色再加的平行关系**（每条一个 id，可同一对多条）。
// - nodes 只存阵营（group）；打在图上的展示层，不改 setting.json。
// - 对称类型（dir=none）统一排 source/target；有向类型（dir=one，含 custom）保留方向。

import { canonicalRelationType, relationTypeOf } from "./relationTypes.js";

export const OVERRIDES_VERSION = 1;
export const OVERRIDES_KIND = "relation-overrides";
export const MAX_LABEL = 80;
export const MAX_GROUP = 40;
export const MAX_ID = 64;

export function emptyOverrides() {
  return { version: OVERRIDES_VERSION, kind: OVERRIDES_KIND, links: [], extra_links: [], nodes: [] };
}

/** 与 roleGraphData 里的边 key 同一口径：按名字排序后拼空字符。 */
export function pairKey(a, b) {
  const x = String(a == null ? "" : a);
  const y = String(b == null ? "" : b);
  return x < y ? x + "\u0000" + y : y + "\u0000" + x;
}

function text(v, max) {
  return String(v == null ? "" : v).trim().slice(0, max);
}

function clampStrength(v) {
  if (v === "" || v == null) return null;
  const n = Number(v);
  if (!Number.isFinite(n)) return null;
  return Math.max(-100, Math.min(100, Math.round(n)));
}

function normChapter(v) {
  if (v === "" || v == null) return null;
  const n = Number(v);
  if (!Number.isFinite(n)) return null;
  return Math.max(1, Math.round(n));
}

/** 一条覆盖的公共清洗（links 与 extra_links 共用；extra 需要 id）。 */
function cleanLink(raw, needId) {
  if (!raw || typeof raw !== "object") return null;
  let source = text(raw.source, 80);
  let target = text(raw.target, 80);
  if (!source || !target || source === target) return null;
  const type = canonicalRelationType(raw.type);
  const dir = raw.dir === "one" || raw.dir === "none" ? raw.dir : null;
  const tdef = relationTypeOf(type);
  const directed = dir ? dir === "one" : tdef.dir === "one";
  // 对称类型统一排序（避免 A→B / B→A 各存一条）；有向类型保留用户选的方向。
  if (!directed && source > target) { const t = source; source = target; target = t; }
  const out = { source, target, type, label: type === "custom" ? text(raw.label, MAX_LABEL) : "" };
  if (needId) {
    const id = text(raw.id, MAX_ID);
    if (!id) return null;
    out.id = id;
  }
  const strength = clampStrength(raw.strength);
  if (strength != null) out.strength = strength;
  // 兼容原型字段名 from/to；区间倒置时把结束章抬到起始章（后端对坏区间是 400）。
  const from = normChapter(raw.from_ch !== undefined ? raw.from_ch : raw.from);
  const to = normChapter(raw.to_ch !== undefined ? raw.to_ch : raw.to);
  if (from != null) out.from_ch = from;
  if (to != null) {
    const low = from == null ? 1 : from;
    out.to_ch = Math.max(low, to);
  }
  if (dir) out.dir = dir;
  if (raw.hidden === true) out.hidden = true;
  return out;
}

/** 读盘/接口回来的任意对象 -> 合法覆盖层（坏条目丢弃，不抛；source/target 必填）。 */
export function normalizeOverrides(raw) {
  const src = raw && typeof raw === "object" ? raw : {};
  const byPair = new Map();
  for (const item of Array.isArray(src.links) ? src.links : []) {
    const lk = cleanLink(item, false);
    if (lk) byPair.set(pairKey(lk.source, lk.target), lk);
  }
  const byId = new Map();
  for (const item of Array.isArray(src.extra_links) ? src.extra_links : []) {
    const lk = cleanLink(item, true);
    if (lk) byId.set(lk.id, lk);
  }
  const nodeMap = new Map();
  for (const item of Array.isArray(src.nodes) ? src.nodes : []) {
    if (!item || typeof item !== "object") continue;
    const name = text(item.name, 80);
    if (!name) continue;
    const group = text(item.group, MAX_GROUP);
    if (group) nodeMap.set(name, { name, group });
    else nodeMap.delete(name);
  }
  return {
    version: OVERRIDES_VERSION,
    kind: OVERRIDES_KIND,
    links: [...byPair.values()],
    extra_links: [...byId.values()],
    nodes: [...nodeMap.values()],
  };
}

/** 找到某对角色对应的主覆盖条目（没有返回 null）。 */
export function findOverride(overrides, source, target) {
  const list = overrides && Array.isArray(overrides.links) ? overrides.links : [];
  const key = pairKey(source, target);
  for (const lk of list) {
    if (lk && pairKey(lk.source, lk.target) === key) return lk;
  }
  return null;
}

/**
 * 写入/替换一条主覆盖（不可变：返回新对象）。entry.source/target 用规范名（node.key）。
 * 注意：返回的对象会保留 hidden 等字段；编辑器里“隐藏一条关系”就是 hidden:true。
 */
export function setLinkOverride(overrides, entry) {
  const base = normalizeOverrides(overrides);
  const lk = cleanLink(entry, false);
  if (!lk) return base;
  const key = pairKey(lk.source, lk.target);
  let replaced = false;
  const links = base.links.map((old) => {
    if (pairKey(old.source, old.target) !== key) return old;
    replaced = true;
    return lk;
  });
  if (!replaced) links.push(lk);
  return { ...base, links };
}

/** 删掉某对角色的主覆盖（恢复设定集原判 / 删掉没有原文的补边）。不可变。 */
export function removeLinkOverride(overrides, source, target) {
  const base = normalizeOverrides(overrides);
  const key = pairKey(source, target);
  return { ...base, links: base.links.filter((lk) => pairKey(lk.source, lk.target) !== key) };
}

/** 找到一条平行关系（extra_links）覆盖条目；没有返回 null。 */
export function findExtraOverride(overrides, id) {
  const list = overrides && Array.isArray(overrides.extra_links) ? overrides.extra_links : [];
  return list.find((lk) => lk && lk.id === id) || null;
}

/** 写入/替换一条平行关系覆盖（按 id 唯一；不可变）。 */
export function setExtraOverride(overrides, entry) {
  const base = normalizeOverrides(overrides);
  const lk = cleanLink(entry, true);
  if (!lk) return base;
  const i = base.extra_links.findIndex((old) => old.id === lk.id);
  const extra = base.extra_links.slice();
  if (i >= 0) extra[i] = lk;
  else extra.push(lk);
  return { ...base, extra_links: extra };
}

/** 删除一条平行关系覆盖（按 id；不可变）。 */
export function removeExtraOverride(overrides, id) {
  const base = normalizeOverrides(overrides);
  return { ...base, extra_links: base.extra_links.filter((lk) => lk.id !== id) };
}

/** 生成下一条平行关系的 id（x1 / x2 / …；不重名）。 */
export function nextExtraId(overrides) {
  const used = new Set((overrides && Array.isArray(overrides.extra_links) ? overrides.extra_links : [])
    .map((lk) => lk && lk.id));
  let i = 1;
  while (used.has("x" + i)) i += 1;
  return "x" + i;
}

/** 某角色的阵营名（没有返回空串）。 */
export function groupFor(overrides, name) {
  const list = overrides && Array.isArray(overrides.nodes) ? overrides.nodes : [];
  const hit = list.find((n) => n && n.name === name);
  return hit && hit.group ? String(hit.group) : "";
}

/** 设置/清空某角色的阵营（不可变；空串 = 移出该节点条目）。 */
export function setNodeGroup(overrides, name, group) {
  const base = normalizeOverrides(overrides);
  const nm = text(name, 80);
  const g = text(group, MAX_GROUP);
  const nodes = base.nodes.filter((n) => n.name !== nm);
  if (nm && g) nodes.push({ name: nm, group: g });
  return { ...base, nodes };
}

/** 编辑器里显示/渲染用的强度默认值：没写过覆盖就显示 50（中性）。 */
export function displayStrength(link) {
  const n = Number(link && link.strength);
  return Number.isFinite(n) ? n : 50;
}
