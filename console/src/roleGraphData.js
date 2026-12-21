// 角色关系图的**纯数据装配**（无 DOM、无 d3 —— 便于用 Node 直接断言）
//
// 为什么单独一层：relations 是自由文本数组，解析/别名匹配/幽灵节点兜底全是确定性逻辑，
// 放在 .vue 里就只能靠 headless 浏览器验证。抽出来后 `Temp/test_role_graph.js` 可直接断言。
//
// 输入：setting.json（characters[].relations）+ appearances.json（出场次数/分级）+ 可选 alias
//       + 可选 overrides（关系覆盖层，见 relationOverrides.js）
// 输出：{ nodes, links, unmatched, candidates, stats }
//
// 2026-12-20：覆盖层接入（类型/自定义名/强度/隐藏/补边）。
// 2026-12-21（P3）：有向方向、平行边（extra_links）、章节区间、阵营（nodes.group）。

import { classifyRelation, relationTypeOf } from "./relationTypes.js";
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

// 阵营色板（P3，取自原型；同名的阵营永远拿到同一个颜色）。
// 放在 .js 而非 .vue：test_ui_tokens 禁止组件里出现裸色值。
export const GROUP_COLORS = [
  "#4f46e5", "#0ea5e9", "#10b981", "#f59e0b", "#ef4444",
  "#8b5cf6", "#ec4899", "#14b8a6", "#f97316", "#64748b",
];

export function groupColor(name) {
  const s = String(name == null ? "" : name);
  if (!s) return "";
  let h = 0;
  for (const ch of s) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  return GROUP_COLORS[h % GROUP_COLORS.length];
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

/** 关系方向：覆盖层给的 dir 优先；没给就看类型表（RELATION_TYPES[].dir）。 */
export function linkDirection(type, dir) {
  if (dir === "one" || dir === "none") return dir;
  return relationTypeOf(type).dir === "one" ? "one" : "none";
}

/** 时间轴筛选：某条关系在第 ch 章是否仍然存在（null / 9999 = 全部）。 */
export function chapterActive(link, ch) {
  if (ch == null || ch === "") return true;
  const n = Number(ch);
  if (!Number.isFinite(n) || n >= 9999) return true;
  const from = link && link.from_ch != null ? Number(link.from_ch) : 1;
  const to = link && link.to_ch != null ? Number(link.to_ch) : Infinity;
  return n >= from && n <= to;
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
      group: "",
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
      group: "",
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

  // ---------- 覆盖层（2026-12-20 主覆盖；2026-12-21 平行边 / 章节 / 方向） ----------
  const ov = normalizeOverrides(overrides);
  const primaryByPair = new Map();
  for (const o of ov.links) primaryByPair.set(pairKey(o.source, o.target), o);
  const groupByName = new Map();
  for (const n of ov.nodes) groupByName.set(n.name, n.group);

  function exists(name) {
    return byName.has(name) || ghostByName.has(name);
  }

  function oriented(source, target, dir) {
    if (dir === "one") return { source, target };
    return source > target ? { source: target, target: source } : { source, target };
  }

  function withRange(edge, o) {
    if (o.from_ch != null) edge.from_ch = o.from_ch;
    if (o.to_ch != null) edge.to_ch = o.to_ch;
    return edge;
  }

  const outLinks = [];
  for (const lk of linkMap.values()) {
    const o = primaryByPair.get(lk.key);
    if (o && o.hidden) continue;
    const type = o ? o.type : lk.type;
    const dir = linkDirection(type, o ? o.dir : null);
    let source = lk.source, target = lk.target;
    if (o) {
      const od = oriented(o.source, o.target, dir);
      source = od.source; target = od.target;
    } else if (dir === "one") {
      // 没覆盖时，有向边方向取“写这条关系的人 → 对端”（entries[0].from）。
      const owner = lk.entries[0] && lk.entries[0].from;
      if (owner && (owner === lk.source || owner === lk.target)) {
        source = owner;
        target = owner === lk.source ? lk.target : lk.source;
      }
    }
    const label = type === "custom" ? ((o && o.label) || "") : "";
    const edge = {
      key: lk.key,
      source,
      target,
      entries: lk.entries,
      type,
      dir,
      label,
      ghost: lk.ghost,
    };
    if (o && typeof o.strength === "number") edge.strength = o.strength;
    if (o) withRange(edge, o);
    outLinks.push(edge);
  }

  function extraEdge(o, key, extraId) {
    const dir = linkDirection(o.type, o.dir);
    const od = oriented(o.source, o.target, dir);
    const edge = {
      key,
      source: od.source,
      target: od.target,
      entries: [],
      type: o.type,
      dir,
      label: o.type === "custom" ? (o.label || "") : "",
      strength: typeof o.strength === "number" ? o.strength : 50,
      ghost: false,
      extra: true,
    };
    if (extraId) edge.extra_id = extraId;
    return withRange(edge, o);
  }

  // 主覆盖里“原图上没有这对边”的 -> 补一条额外边（旧行为，一对最多一条）。
  for (const o of ov.links) {
    const k = pairKey(o.source, o.target);
    if (linkMap.has(k)) continue;
    if (o.hidden) continue;
    if (!exists(o.source) || !exists(o.target)) continue;
    outLinks.push(extraEdge(o, k, null));
  }

  // 平行边：extra_links 每条独立，可同一对多条。
  for (const o of ov.extra_links) {
    if (o.hidden) continue;
    if (!exists(o.source) || !exists(o.target)) continue;
    outLinks.push(extraEdge(o, "x:" + o.id, o.id));
  }

  const links = outLinks;
  const deg = new Map();
  for (const lk of links) {
    deg.set(lk.source, (deg.get(lk.source) || 0) + 1);
    deg.set(lk.target, (deg.get(lk.target) || 0) + 1);
  }
  for (const n of nodes) {
    n.degree = deg.get(n.key) || 0;
    n.group = groupByName.get(n.key) || "";
  }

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
