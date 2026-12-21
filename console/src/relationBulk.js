// 人物关系批量导入 + 原型 JSON 导入的**纯解析**（无 DOM、无 Vue，可 Node 直跑断言）
// 2026-12-21（P3）：把 relations.html 的“批量导入”与“导入 JSON”搬到墨坊。
//
// 分工：这里只把文本 / JSON 解析成“人 + 关系”的计划；写盘（加人物、落覆盖层）在
// RoleGraph.vue 里走 endpoint。解析错了要报在 errors 里，不许静默丢行。

import { RELATION_TYPES, canonicalRelationType } from "./relationTypes.js";

// 原型的关系名与墨坊类型表（D-570 后的 7 类 + custom）的对应。原型是 family/friend 等，
// 墨坊是 kin/ally 等；批量文本里用户多半写中文名，按中文标签与常见说法都认。
const LABEL_ALIASES = [
  [/^实验体|创造物|实验对象$/, "created"],
  [/^亲属|家人$/, "kin"],
  [/^师徒$/, "master"],
  [/^恋人|恋慕|伴侣$/, "love"],
  [/^敌对|仇敌|宿敌$/, "hostile"],
  [/^朋友|同事|同僚|伙伴|盟友$/, "ally"],
  [/^未定|其他$/, "other"],
  [/^自定义$/, "custom"],
];

/** 批量文本里关系名 → 类型 key + 自定义名。 */
export function resolveBulkType(rel) {
  const r = String(rel == null ? "" : rel).trim();
  if (!r) return { type: "other", label: "" };
  const byLabel = RELATION_TYPES.find((t) => t.key !== "custom" && t.label === r);
  if (byLabel) return { type: byLabel.key, label: "" };
  const byKey = RELATION_TYPES.find((t) => t.key === r);
  if (byKey) return { type: byKey.key, label: byKey.key === "custom" ? "" : "" };
  for (const [re, key] of LABEL_ALIASES) {
    if (re.test(r)) {
      if (key === "custom") return { type: "custom", label: "" };
      const t = RELATION_TYPES.find((x) => x.key === key);
      if (t && t.key !== "custom") return { type: t.key, label: "" };
    }
  }
  // 含标签片段（“师徒/侍从”里写“师徒”）也算；其余当自定义关系名。
  const partial = RELATION_TYPES.find((t) => t.key !== "custom" && t.key !== "other" && t.label.includes(r));
  if (partial) return { type: partial.key, label: "" };
  return { type: "custom", label: r.slice(0, 80) };
}

/**
 * 批量文本解析。格式（与原型一致）：
 *   甲 --关系--> 乙        （关系可带章节区间：甲 --师徒(3-12)--> 乙）
 *   甲 -> 乙 / 甲 → 乙      （关系留空 = 其他）
 *   只写一个名字            （长度 ≤ 12 = 只加这个人）
 * 返回 { people:[名字], links:[{source,target,type,label,from_ch,to_ch}], errors:[说明] }。
 */
export function parseBulkLines(text) {
  const people = [];
  const links = [];
  const errors = [];
  const seenPeople = new Set();
  const addPerson = (name) => {
    const n = String(name == null ? "" : name).trim();
    if (!n) return;
    if (!seenPeople.has(n)) { seenPeople.add(n); people.push(n); }
  };
  const lines = String(text == null ? "" : text).split(/\r?\n/);
  lines.forEach((rawLine, idx) => {
    const line = rawLine.trim();
    if (!line) return;
    const at = "第 " + (idx + 1) + " 行";
    let from = "", rel = "", to = "";
    const m3 = line.match(/^(.+?)\s*--\s*(.+?)\s*-->\s*(.+)$/);
    if (m3) {
      from = m3[1].trim(); rel = m3[2].trim(); to = m3[3].trim();
    } else {
      const m2 = line.match(/^(.+?)\s*(?:->|→)\s*(.+)$/);
      if (m2) {
        from = m2[1].trim(); to = m2[2].trim();
      } else if (line.length <= 12) {
        addPerson(line);
        return;
      } else {
    errors.push(at + "不认识：“" + line.slice(0, 30) + "”");
        return;
      }
    }
    if (!from || !to) {
      errors.push(at + "缺人物名");
      return;
    }
    if (from === to) {
      errors.push(at + "两端是同一个人（" + from + "）");
      return;
    }
    let fromCh = 1;
    let toCh = null;
    const rm = rel.match(/^(.+?)[（(]\s*(\d+)\s*[-~到]\s*(\d*)\s*[)）]$/);
    if (rm) {
      rel = rm[1].trim();
      fromCh = Math.max(1, Number(rm[2]) || 1);
      toCh = rm[3] ? Math.max(1, Number(rm[3])) : null;
      if (toCh != null && toCh < fromCh) {
        errors.push(at + "章节区间倒置（" + fromCh + "-" + toCh + "）");
        return;
      }
    }
    const t = resolveBulkType(rel);
    addPerson(from);
    addPerson(to);
    links.push({
      source: from,
      target: to,
      type: t.type,
      label: t.label,
      from_ch: fromCh,
      to_ch: toCh,
    });
  });
  return { people, links, errors };
}

function protoStrength(l) {
  if (l && l.strength != null && l.strength !== "") {
    const n = Number(l.strength);
    if (Number.isFinite(n)) return Math.max(-100, Math.min(100, Math.round(n)));
  }
  if (l && l.weight != null && l.weight !== "") {
    const w = Math.max(1, Number(l.weight) || 1);
    return Math.round(20 + Math.min(80, Math.log2(w) * 12));
  }
  return 50;
}

/**
 * 原型导出的 JSON（version:2, kind:"character-relations"） -> 导入计划。
 * 兼容 links 用内部 id 或直接写名字；认不出端点的边进 dropped（不静默丢）。
 * 返回 { people:[名字], nodes:[{name,group}], links:[...], dropped:[说明] }。
 */
export function parsePrototypeGraph(raw) {
  if (!raw || typeof raw !== "object" || !Array.isArray(raw.nodes)) {
    throw new Error("缺少 nodes 数组");
  }
  const idToName = new Map();
  const people = [];
  const seen = new Set();
  const nodes = [];
  for (const n of raw.nodes) {
    if (!n || typeof n !== "object") continue;
    const name = String(n.name == null ? "" : n.name).trim();
    if (!name || seen.has(name)) continue;
    seen.add(name);
    people.push(name);
    idToName.set(String(n.id == null ? name : n.id), name);
    idToName.set(name, name);
    const group = String(n.group == null ? "" : n.group).trim().slice(0, 40);
    if (group) nodes.push({ name, group });
  }
  const links = [];
  const dropped = [];
  for (const l of Array.isArray(raw.links) ? raw.links : []) {
    if (!l || typeof l !== "object") { dropped.push("坏条目"); continue; }
    const source = idToName.get(String(l.source)) || (seen.has(String(l.source)) ? String(l.source) : "");
    const target = idToName.get(String(l.target)) || (seen.has(String(l.target)) ? String(l.target) : "");
    if (!source || !target || source === target) {
      dropped.push((source || "?") + " ↔ " + (target || "?"));
      continue;
    }
    const type = canonicalRelationType(l.type);
    const label = type === "custom" ? String(l.label == null ? "" : l.label).trim().slice(0, 80) : "";
    const fromCh = Math.max(1, Number(l.from_ch != null ? l.from_ch : l.from) || 1);
    const toRaw = l.to_ch != null ? l.to_ch : l.to;
    let toCh = (toRaw == null || toRaw === "") ? null : Math.max(1, Number(toRaw) || 1);
    if (toCh != null && toCh < fromCh) toCh = fromCh;
    const out = {
      source, target, type, label,
      strength: protoStrength(l),
      from_ch: fromCh,
      to_ch: toCh,
    };
    if (l.dir === "one" || l.dir === "none") out.dir = l.dir;
    links.push(out);
  }
  return { people, nodes, links, dropped };
}
