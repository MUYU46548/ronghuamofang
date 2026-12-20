// 关系类型枚举 + 关系覆盖层 + buildGraph 覆盖应用（D-570 / 关系编辑器）
// 运行：node console/tests/relationOverrides.test.mjs（退出码 0 = 全过）
import {
  RELATION_TYPES, relationTypeOf, classifyRelation, canonicalRelationType,
} from "../src/relationTypes.js";
import {
  emptyOverrides, normalizeOverrides, pairKey, findOverride, setLinkOverride, displayStrength,
} from "../src/relationOverrides.js";
import { buildGraph, relationText } from "../src/roleGraphData.js";

let pass = 0;
const fails = [];
function ok(name, cond, extra) {
  if (cond) { pass += 1; console.log("  [PASS] " + name); }
  else { fails.push(name); console.log("  [FAIL] " + name + (extra ? "  -> " + extra : "")); }
}

console.log("=== 1. 类型枚举（D-570：现有 7 键 + custom + dir） ===");
const keys = RELATION_TYPES.map((t) => t.key);
ok("现有 7 键一个不少，custom 排最后（7+1=8）",
  JSON.stringify(keys) === JSON.stringify([
    "created", "kin", "master", "love", "hostile", "ally", "other", "custom",
  ]), keys.join(","));
ok("8 个类型全部有 dir（one / none）",
  RELATION_TYPES.every((t) => t.dir === "one" || t.dir === "none"));
ok("有向：created / master / custom；其余无向",
  ["created", "master", "custom"].every((k) => relationTypeOf(k).dir === "one")
  && RELATION_TYPES.filter((t) => !["created", "master", "custom"].includes(t.key))
       .every((t) => t.dir === "none"));
ok("custom 无关键词（不参与自动分类）", relationTypeOf("custom").keywords.length === 0);
ok("旧分类行为不变：实验体/父亲/师父/恋人/宿敌/同僚/其他",
  classifyRelation("某甲: 实验体") === "created"
  && classifyRelation("某乙: 父亲") === "kin"
  && classifyRelation("某丙: 师父") === "master"
  && classifyRelation("某丁: 恋人") === "love"
  && classifyRelation("某戊: 宿敌") === "hostile"
  && classifyRelation("某己: 同僚") === "ally"
  && classifyRelation("某庚: 随便写写") === "other");
ok("词序不变：实验体先于同僚", classifyRelation("实验体，也是同僚") === "created");
ok("原型 key 兼容映射：family/lover/enemy/mentor/friend/work",
  canonicalRelationType("family") === "kin"
  && canonicalRelationType("lover") === "love"
  && canonicalRelationType("enemy") === "hostile"
  && canonicalRelationType("mentor") === "master"
  && canonicalRelationType("friend") === "ally"
  && canonicalRelationType("work") === "ally"
  && canonicalRelationType("nonsense") === "other");

console.log("\n=== 2. 覆盖层纯函数 ===");
ok("空覆盖层形状", JSON.stringify(emptyOverrides())
  === JSON.stringify({ version: 1, kind: "relation-overrides", links: [] }));
ok("pairKey 不依赖顺序", pairKey("乙", "甲") === pairKey("甲", "乙"));
const n = normalizeOverrides({ links: [
  { source: "乙", target: "甲", type: "mentor", strength: 999, hidden: "yes", label: "不该留" },
  { source: "甲", target: "乙", type: "custom", label: "旧识", strength: -200 },
  { source: "甲", target: "甲", type: "other" },
  { source: "丙", target: "丁", type: "friend", hidden: true },
  null,
] });
ok("重复 pair 后者覆盖前者，自环与坏条丢弃", n.links.length === 2, JSON.stringify(n.links));
const l1 = n.links.find((x) => pairKey(x.source, x.target) === pairKey("甲", "乙"));
const l2 = n.links.find((x) => pairKey(x.source, x.target) === pairKey("丙", "丁"));
ok("source/target 按 JS 码位排序 + 同名对后者覆盖", l1.source <= l1.target
  && l1.type === "custom", JSON.stringify(l1));
ok("原型 friend 映射 ally + hidden；非 custom 不留 label", l2.type === "ally"
  && l2.label === "" && l2.hidden === true, JSON.stringify(l2));
ok("custom 保留 label 并裁 80 字", l1.label === "旧识"
  && normalizeOverrides({ links: [{ source: "x", target: "y", type: "custom", label: "a".repeat(100) }] })
       .links[0].label === "a".repeat(80));
ok("strength 夹在 -100..100 并取整", l1.strength === -100, l1.strength);
ok("hidden 只认 true", n.links[0].hidden === undefined
  && l2.hidden === true);
ok("findOverride 命中/未命中", findOverride(n, "乙", "甲") === l1 && findOverride(n, "甲", "丙") === null);
const old = JSON.parse(JSON.stringify(n));
const n2 = setLinkOverride(n, { source: "甲", target: "乙", type: "love", strength: 70 });
ok("setLinkOverride 不可变（旧对象不变）", JSON.stringify(n) === JSON.stringify(old));
ok("setLinkOverride 替换同 pair", n2.links.length === 2
  && findOverride(n2, "甲", "乙").type === "love"
  && findOverride(n2, "甲", "乙").strength === 70);
const n3 = setLinkOverride(n2, { source: "丙", target: "丁", type: "ally", hidden: false });
ok("hidden:false 会去掉隐藏标记", !n3.links.find((x) => pairKey(x.source, x.target) === pairKey("丙", "丁")).hidden);
ok("displayStrength 缺省 50", displayStrength({}) === 50 && displayStrength({ strength: -20 }) === -20);

console.log("\n=== 3. buildGraph：dict 关系 + 覆盖层 ===");
const setting = {
  characters: [
    { name: "甲", role: "主角", relations: [
      "乙: 师父",
      { to: "丙", type: "宿敌" },
      { with: "丁", desc: "旧识" },
    ] },
    { name: "乙", role: "师父", relations: ["甲: 徒弟"] },
    { name: "丙", role: "反派", relations: ["甲: 仇敌"] },
    { name: "丁", role: "配角", relations: [] },
  ],
};
const base = buildGraph(setting, null, {});
ok("dict 关系不再变 [object Object]",
  !base.nodes.some((x) => x.name === "[object Object]")
  && base.nodes.some((x) => x.name === "丁")
  && base.links.some((l) => pairKey(l.source, l.target) === pairKey("甲", "丙")),
  JSON.stringify(base.nodes.map((x) => x.name)));
ok("relationText 兼容 to/type 与 with/desc",
  relationText({ to: "丙", type: "宿敌" }) === "丙: 宿敌"
  && relationText({ with: "丁", desc: "旧识" }) === "丁: 旧识");
const baseAB = base.links.find((l) => pairKey(l.source, l.target) === pairKey("甲", "乙"));
ok("覆盖前：甲-乙 = master（关键词分类），entries 保留", baseAB.type === "master" && baseAB.entries.length >= 1);
const ov = normalizeOverrides({ links: [
  { source: "甲", target: "乙", type: "custom", label: "生死之交", strength: -30 },
  { source: "甲", target: "丙", type: "other", hidden: true },
  { source: "乙", target: "丁", type: "ally", strength: 75 },
] });
const g = buildGraph(setting, null, {}, ov);
const gAB = g.links.find((l) => pairKey(l.source, l.target) === pairKey("甲", "乙"));
ok("覆盖 type/custom label/strength 生效", gAB.type === "custom" && gAB.label === "生死之交"
  && gAB.strength === -30, JSON.stringify(gAB));
ok("覆盖不改 entries（setting 原文仍在）", gAB.entries.length === baseAB.entries.length);
ok("hidden 边从结果里消失", !g.links.some((l) => pairKey(l.source, l.target) === pairKey("甲", "丙")));
const gBD = g.links.find((l) => pairKey(l.source, l.target) === pairKey("乙", "丁"));
ok("extra 新边出现（entries 为空、extra=true）", gBD && gBD.extra === true
  && gBD.entries.length === 0 && gBD.type === "ally" && gBD.strength === 75, JSON.stringify(gBD));
ok("stats.linkCount / degree 按覆盖后算",
  g.stats.linkCount === g.links.length
  && g.nodes.find((x) => x.name === "甲").degree === g.links.filter((l) => l.source === "甲" || l.target === "甲").length);
const g2 = buildGraph(setting, null, {}, normalizeOverrides({ links: [
  { source: "甲", target: "不存在", type: "ally" },
] }));
ok("指向不存在角色的 extra 边被跳过（不造幽灵）", g2.links.length === base.links.length);

console.log("\n" + "=".repeat(56));
console.log("合计: " + pass + " 通过 / " + fails.length + " 失败");
if (fails.length) console.log("失败项: " + fails.join("、"));
process.exit(fails.length ? 1 : 0);
