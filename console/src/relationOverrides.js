// 人物关系覆盖层（2026-12-20，问卷 T2=A）——**纯函数、无 DOM、无 Vue**，便于 Node 直接断言。
//
// 为什么单独一层：编辑器改的是“用户对这层关系的判断”（类型 / 自定义名 / 强度 / 隐藏），
// 不覆盖 setting.json 里的原始描述。buildGraph 先按原逻辑装配，再把覆盖层盖上去。
//
// 数据落在 data/setting/relationOverrides.json，形如：
//   { version: 1, kind: "relation-overrides", links: [
//       { source: "沈砚", target: "林晚晴", type: "love", label: "", strength: 70, hidden: false }
//   ] }
// 以 (source, target) 的**无序 pair** 匹配现有边（现有图是一对角色只有一条边）。

import { canonicalRelationType } from "./relationTypes.js";

export const OVERRIDES_VERSION = 1;
export const OVERRIDES_KIND = "relation-overrides";

export function emptyOverrides() {
  return { version: OVERRIDES_VERSION, kind: OVERRIDES_KIND, links: [] };
}

/** 与 roleGraphData 里的边 key 同一口径：按名字排序后拼空字符。 */
export function pairKey(a, b) {
  const x = String(a == null ? "" : a);
  const y = String(b == null ? "" : b);
  return x < y ? x + "\u0000" + y : y + "\u0000" + x;
}

function clampStrength(v) {
  if (v === "" || v == null) return null;
  const n = Number(v);
  if (!Number.isFinite(n)) return null;
  return Math.max(-100, Math.min(100, Math.round(n)));
}

function cleanLink(raw) {
  if (!raw || typeof raw !== "object") return null;
  let source = String(raw.source == null ? "" : raw.source).trim();
  let target = String(raw.target == null ? "" : raw.target).trim();
  if (!source || !target || source === target) return null;
  if (source > target) { const t = source; source = target; target = t; }
  const type = canonicalRelationType(raw.type);
  const label = type === "custom" ? String(raw.label == null ? "" : raw.label).trim().slice(0, 80) : "";
  const strength = clampStrength(raw.strength);
  const out = { source, target, type, label };
  if (strength != null) out.strength = strength;
  if (raw.hidden === true) out.hidden = true;
  return out;
}

/** 读盘/接口回来的任意对象 -> 合法覆盖层（坏条目丢弃，不抛；source/target 必填）。 */
export function normalizeOverrides(raw) {
  const src = raw && typeof raw === "object" ? raw : {};
  const byPair = new Map();
  const list = Array.isArray(src.links) ? src.links : [];
  for (const item of list) {
    const lk = cleanLink(item);
    if (lk) byPair.set(pairKey(lk.source, lk.target), lk);
  }
  return {
    version: OVERRIDES_VERSION,
    kind: OVERRIDES_KIND,
    links: [...byPair.values()],
  };
}

/** 找到某对角色对应的覆盖条目（没有返回 null）。 */
export function findOverride(overrides, source, target) {
  const list = overrides && Array.isArray(overrides.links) ? overrides.links : [];
  const key = pairKey(source, target);
  for (const lk of list) {
    if (lk && pairKey(lk.source, lk.target) === key) return lk;
  }
  return null;
}

/**
 * 写入/替换一条覆盖（不可变：返回新对象）。entry.source/target 用规范名（node.key）。
 * 注意：返回的对象会保留 hidden 等字段；编辑器里“隐藏一条关系”就是 hidden:true。
 */
export function setLinkOverride(overrides, entry) {
  const base = normalizeOverrides(overrides);
  const lk = cleanLink(entry);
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

/** 编辑器里显示/渲染用的强度默认值：没写过覆盖就显示 50（中性）。 */
export function displayStrength(link) {
  const n = Number(link && link.strength);
  return Number.isFinite(n) ? n : 50;
}
