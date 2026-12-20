// 角色关系图的**纯数据装配**（无 DOM、无 d3 —— 便于用 Node 直接断言）
//
// 为什么单独一层：relations 是自由文本数组，解析/别名匹配/幽灵节点兜底全是确定性逻辑，
// 放在 .vue 里就只能靠 headless 浏览器验证。抽出来后 `Temp/test_role_graph.js` 可直接断言。
//
// 输入：setting.json（characters[].relations）+ appearances.json（出场次数/分级）+ 可选 alias
// 输出：{ nodes, links, unmatched, candidates, stats }

import { classifyRelation } from "./relationTypes.js";
import { normalizeOverrides, pairKey } from "./relationOverrides.js";

/** 节点分级 → 描边样式（浅色主题硬编码，不依赖未实现的 c-* 类）。 */
export const LEVEL_STYLE = {
  major: { label: "主要", stroke: "#6b7180", width: 2.4, dash: null },
  minor: { label: "次要", stroke: "#8b91a0", width: 1.7, dash: null },
  background: { label: "背景/提及", stroke: "#c3c6cf", width: 1.4, dash: null },
  absent: { label: "未出场（写了没用）", stroke: "#c3c6cf", width: 1.4, dash: "3 3" },
  ghost: { label: "未入册（幽灵节点）", stroke: "#cfd2da", width: 1.2, dash: "2 3" },
};

export function levelStyle(level) {
  return LEVEL_STYLE[level] || LEVEL_STYLE.background;
}

/** 拆 "对端名: 描述"。无冒号时整体当对端名，描述为空。 */
export function splitRelation(s) {
  const raw = String(s == null ? "" : s).trim();
  if (!raw) return null;
  const i = raw.search(/[:：]/);
  if (i < 0) return { left: raw, detail: "" };
  return { left: raw.slice(0, i).trim(), detail: raw.slice(i + 1).trim() };
}

/**
 * 关系项归一成文本。
 *
 * setting.json 的 relations 可能是字符串（stage1 / 手写），也可能是对象
 * （`{to,target,name,who}` + `type/kind/rel`，见 Python setting_schema._rel_to_text）。
 * 旧实现直接 String(r)，对象会变成 "[object Object]" 的幽灵节点 —— 这里统一成文本。
 */
export function relationText(rel) {
  if (rel == null) return "";
  if (typeof rel !== "object") return String(rel).trim();
  const other = rel.to ?? rel.target ?? rel.name ?? rel.who ?? rel.with
    ?? rel["对象"] ?? rel.name_en;
  const kind = rel.type ?? rel.kind ?? rel.rel ?? rel["关系"];
  const note = rel.note ?? rel.detail ?? rel.desc ?? rel.description ?? rel["说明"];
  if (other != null && String(other).trim()) {
    const tags = [kind, note].map((v) => (v == null ? "" : String(v).trim())).filter(Boolean);
    return String(other).trim() + (tags.length ? ": " + tags.join("；") : "");
  }
  if (kind != null && String(kind).trim()) return String(kind).trim();
  if (note != null && String(note).trim()) return String(note).trim();
  return Object.entries(rel).filter(([, v]) => v != null && String(v).trim())
    .map(([k, v]) => k + ": " + String(v).trim()).join(" / ");
}

/** 对端名的候选写法：原文 → 去括号 → 括号内别名 → 斜杠/顿号拆分。 */
export function nameCandidates(left) {
  const out = [];
  const push = (x) => {
    const v = String(x == null ? "" : x).trim();
    if (v && !out.includes(v)) out.push(v);
  };
  push(left);
  push(String(left).replace(/[（(].*?[)）]/g, "").trim());
  for (const m of String(left).matchAll(/[（(](.*?)[)）]/g)) push(m[1]);
  for (const base of [...out]) {
    if (/[/、]/.test(base)) base.split(/[/、]/).forEach(push);
  }
  return out;
}

/**
 * 装配图数据。
 * @param {object} setting      setting.json（读 characters[].relations）
 * @param {object|null} appearances  appearances.json（可为 null → 均一节点大小）
 * @param {object} alias        { 别名: 正式名 } 可选，来自 data/setting/alias.json
 * @param {object|null} overrides 关系覆盖层（见 relationOverrides.js）；若提供则在装配后盖上去
 */
export function buildGraph(setting, appearances, alias, overrides) {
  const chars = Array.isArray(setting?.characters) ? setting.characters : [];
  const apChars = (appearances && appearances.characters) || {};
  const aliasMap = alias && typeof alias === "object" ? alias : {};

  const nodes = [];
  const byName = new Map();
  const byId = new Map();
  const rawByName = new Map();

  for (const c of chars) {
    if (!c || !c.name || byName.has(c.name)) continue;
    const ap = apChars[c.name] || (c.id ? apChars[c.id] : null) || null;
    const node = {
      id: c.id || c.name,
      key: c.name,
      name: c.name,
      role: c.role || "",
      traits: c.traits || "",
      appearance: c.appearance || "",
      experience: c.experience || "",
      source: c.source || "",
      locked: !!c.locked,
      ghost: false,
      total: ap ? Number(ap.total || 0) : 0,
      level: ap ? (ap.level || "absent") : "absent",
      chapters: ap ? Number(ap.chapters || 0) : 0,
      first: ap ? ap.first : null,
      degree: 0,
    };
    nodes.push(node);
    byName.set(node.name, node);
    if (node.id) byId.set(String(node.id), node);
    rawByName.set(node.name, c);
  }

  const ghostByName = new Map();
  function ghostFor(name) {
    if (ghostByName.has(name)) return ghostByName.get(name);
    const g = {
      id: "ghost::" + name,
      key: name,
      name,
      role: "",
      traits: "",
      appearance: "",
      experience: "",
      source: "",
      locked: false,
      ghost: true,
      total: 0,
      level: "ghost",
      chapters: 0,
      first: null,
      degree: 0,
    };
    ghostByName.set(name, g);
    nodes.push(g);
    return g;
  }

  function resolve(left) {
    const expanded = [];
    for (const c of nameCandidates(left)) {
      expanded.push(c);
      const a = aliasMap[c];
      if (a) expanded.push(a);
    }
    for (const c of expanded) {
      if (byName.has(c)) return byName.get(c);
      if (byId.has(c)) return byId.get(c);
    }
    return null;
  }

  const linkMap = new Map();
  const unmatched = [];

  for (const [name, c] of rawByName) {
    const rels = Array.isArray(c.relations) ? c.relations : [];
    for (const r of rels) {
      const rawText = relationText(r);
      const sp = splitRelation(rawText);
      if (!sp || !sp.left) continue;
      const hit = resolve(sp.left);
      let target;
      if (hit) {
        target = hit;
      } else {
        target = ghostFor(sp.left);
        unmatched.push({ from: name, name: sp.left, detail: sp.detail });
      }
      if (target.key === name) continue;              // 自环跳过
      const [a, b] = name < target.key ? [name, target.key] : [target.key, name];
      const k = pairKey(a, b);
      let lk = linkMap.get(k);
      if (!lk) {
        lk = { key: k, source: a, target: b, entries: [], type: "other", ghost: false };
        linkMap.set(k, lk);
      }
      lk.entries.push({ from: name, text: sp.detail || sp.left, raw: rawText });
      const t = classifyRelation(rawText);
      if (lk.type === "other" && t !== "other") lk.type = t;   // 取最具体的类型
      if (target.ghost) lk.ghost = true;
    }
  }

  let links = [...linkMap.values()];

  // 关系覆盖层（2026-12-20）：只盖类型/自定义名/强度/隐藏，并在需要时补一条额外边。
  // 原 setting.json 里的 entries 原样保留，绝不回写。
  const ov = normalizeOverrides(overrides);
  if (ov.links.length) {
    const byPair = new Map(ov.links.map((o) => [pairKey(o.source, o.target), o]));
    const kept = [];
    for (const lk of links) {
      const o = byPair.get(lk.key);
      if (o) {
        if (o.hidden) continue;
        lk.type = o.type;
        lk.label = o.type === "custom" ? o.label : "";
        if (typeof o.strength === "number") lk.strength = o.strength;
      }
      kept.push(lk);
    }
    for (const o of ov.links) {
      if (o.hidden) continue;
      const k = pairKey(o.source, o.target);
      if (linkMap.has(k)) continue;
      const hasNode = (name) => byName.has(name) || ghostByName.has(name);
      if (!hasNode(o.source) || !hasNode(o.target)) continue;
      const [a, b] = o.source < o.target ? [o.source, o.target] : [o.target, o.source];
      kept.push({
        key: k,
        source: a,
        target: b,
        entries: [],
        type: o.type,
        label: o.type === "custom" ? o.label : "",
        strength: typeof o.strength === "number" ? o.strength : 50,
        ghost: false,
        extra: true,
      });
    }
    links = kept;
  }
  const deg = new Map();
  for (const lk of links) {
    deg.set(lk.source, (deg.get(lk.source) || 0) + 1);
    deg.set(lk.target, (deg.get(lk.target) || 0) + 1);
  }
  for (const n of nodes) n.degree = deg.get(n.key) || 0;

  const candidates = (appearances && appearances.new_candidates) || [];
  return {
    nodes,
    links,
    unmatched,
    candidates,
    stats: {
      nodeCount: nodes.length,
      realCount: nodes.length - ghostByName.size,
      ghostCount: ghostByName.size,
      linkCount: links.length,
      unmatchedCount: unmatched.length,
      maxTotal: nodes.reduce((m, n) => Math.max(m, n.total), 0),
      maxDegree: nodes.reduce((m, n) => Math.max(m, n.degree), 0),
    },
  };
}

/** 一阶邻居集合（含自身），用于点击高亮。 */
export function neighborsOf(node, links) {
  const set = new Set([node.key]);
  for (const lk of links) {
    const s = typeof lk.source === "object" ? lk.source.key : lk.source;
    const t = typeof lk.target === "object" ? lk.target.key : lk.target;
    if (s === node.key) set.add(t);
    if (t === node.key) set.add(s);
  }
  return set;
}
