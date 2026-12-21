// 关系类型枚举 + 关系覆盖层 + buildGraph 覆盖应用（D-570 / 关系编辑器）
// 运行：node console/tests/relationOverrides.test.mjs（退出码 0 = 全过）
import {
  RELATION_TYPES, relationTypeOf, classifyRelation, canonicalRelationType,
} from "../src/relationTypes.js";
import {
  emptyOverrides, normalizeOverrides, pairKey, findOverride, setLinkOverride, displayStrength,
  removeLinkOverride, findExtraOverride, setExtraOverride, removeExtraOverride, nextExtraId,
  groupFor, setNodeGroup,
} from "../src/relationOverrides.js";
import {
  buildGraph, relationText, chapterActive, linkDirection, groupColor, GROUP_COLORS,
} from "../src/roleGraphData.js";
import { parseBulkLines, parsePrototypeGraph, resolveBulkType } from "../src/relationBulk.js";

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
  === JSON.stringify({
    version: 1, kind: "relation-overrides", links: [], extra_links: [], nodes: [],
  }));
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
ok("有向类型（custom）保留方向 + 同名对后者覆盖", l1.source === "甲" && l1.target === "乙"
  && l1.type === "custom", JSON.stringify(l1));
ok("对称类型（ally）按码位排序：丁 < 丙", l2.source === "丁" && l2.target === "丙",
  JSON.stringify(l2));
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
ok("removeLinkOverride 删掉同 pair 的主覆盖", removeLinkOverride(n2, "乙", "甲").links.length === 1
  && findOverride(removeLinkOverride(n2, "乙", "甲"), "甲", "乙") === null);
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

console.log("\n=== 4. P3：方向 / 平行边 / 章节区间 / 阵营 ===");
ok("linkDirection：覆盖优先，否则看类型表",
  linkDirection("master") === "one" && linkDirection("kin") === "none"
  && linkDirection("kin", "one") === "one" && linkDirection("master", "none") === "none");
const gDir = buildGraph({ characters: [
  { name: "甲", relations: ["乙: 师父"] },
  { name: "乙", relations: [] },
] }, null, {}, null);
const dirEdge = gDir.links.find((l) => pairKey(l.source, l.target) === pairKey("甲", "乙"));
ok("无覆盖的有向边方向 = 写关系的人 → 对端（甲→乙）",
  dirEdge.dir === "one" && dirEdge.source === "甲" && dirEdge.target === "乙",
  JSON.stringify(dirEdge));
const gSym = buildGraph({ characters: [
  { name: "甲", relations: ["乙: 朋友"] },
  { name: "乙", relations: [] },
] }, null, {}, null);
const symEdge = gSym.links.find((l) => pairKey(l.source, l.target) === pairKey("甲", "乙"));
ok("对称边方向 = 码位排序（乙→甲）且 dir=none",
  symEdge.dir === "none" && symEdge.source === "乙" && symEdge.target === "甲",
  JSON.stringify(symEdge));

const nExtra = normalizeOverrides({
  extra_links: [
    { id: "x2", source: "乙", target: "甲", type: "custom", label: "债主", strength: 30,
      from_ch: 3, to_ch: 9, dir: "one" },
    { id: "x1", source: "甲", target: "乙", type: "ally" },
    { source: "甲", target: "乙", type: "ally" },
    { id: "x3", source: "甲", target: "甲", type: "ally" },
  ],
  nodes: [{ name: "甲", group: "主角团" }, { name: "乙", group: "" }, { name: "", group: "x" }],
});
ok("extra_links：保留同 pair 多条、缺 id / 自环丢弃",
  nExtra.extra_links.length === 2 && nExtra.extra_links[0].id === "x2"
  && nExtra.extra_links[1].id === "x1", JSON.stringify(nExtra.extra_links));
const ex0 = nExtra.extra_links[0];
ok("extra：有向保留方向 + 章节区间 + 自定义名",
  ex0.source === "乙" && ex0.target === "甲" && ex0.label === "债主"
  && ex0.from_ch === 3 && ex0.to_ch === 9, JSON.stringify(ex0));
ok("nodes：只留非空阵营",
  nExtra.nodes.length === 1 && nExtra.nodes[0].name === "甲" && nExtra.nodes[0].group === "主角团",
  JSON.stringify(nExtra.nodes));
ok("findExtraOverride / setExtraOverride / removeExtraOverride",
  findExtraOverride(nExtra, "x2") === ex0
  && setExtraOverride(nExtra, { id: "x2", source: "乙", target: "甲", type: "ally", hidden: true })
       .extra_links.find((x) => x.id === "x2").hidden === true
  && removeExtraOverride(nExtra, "x1").extra_links.length === 1);
ok("nextExtraId 不撞已有 id", nextExtraId(nExtra) === "x3");
ok("groupFor / setNodeGroup（空串=清空）",
  groupFor(nExtra, "甲") === "主角团" && groupFor(nExtra, "乙") === ""
  && setNodeGroup(nExtra, "甲", "").nodes.length === 0
  && setNodeGroup(nExtra, "乙", "反派").nodes.some((x) => x.name === "乙" && x.group === "反派"));
ok("groupColor：同名同色、不同名大概率不同色、空串为空",
  groupColor("主角团") === groupColor("主角团") && groupColor("") === ""
  && GROUP_COLORS.includes(groupColor("主角团")));
ok("章节区间倒置被抬到起始章；原型 from/to 也认",
  normalizeOverrides({ links: [{ source: "甲", target: "乙", type: "other", from_ch: 5, to_ch: 2 }] })
    .links[0].to_ch === 5
  && normalizeOverrides({ links: [{ source: "甲", target: "乙", type: "other", from: 4, to: 8 }] })
    .links[0].from_ch === 4 && normalizeOverrides({ links: [{ source: "甲", target: "乙", type: "other", from: 4, to: 8 }] })
    .links[0].to_ch === 8);
ok("chapterActive：区间内外 + 无区间永远有效 + 全部",
  chapterActive({ from_ch: 3, to_ch: 5 }, 2) === false
  && chapterActive({ from_ch: 3, to_ch: 5 }, 3) === true
  && chapterActive({ from_ch: 3, to_ch: 5 }, 5) === true
  && chapterActive({ from_ch: 3, to_ch: 5 }, 6) === false
  && chapterActive({}, 99) === true
  && chapterActive({ from_ch: 3, to_ch: 5 }, null) === true);

const settingP3 = {
  characters: [
    { name: "甲", relations: ["乙: 师父", "丙: 朋友"] },
    { name: "乙", relations: [] },
    { name: "丙", relations: [] },
  ],
};
const ovP3 = normalizeOverrides({
  links: [
    { source: "甲", target: "乙", type: "master", from_ch: 2, to_ch: 6 },
    { source: "甲", target: "丙", type: "ally", strength: 60 },
  ],
  extra_links: [
    { id: "x1", source: "甲", target: "乙", type: "custom", label: "债主", from_ch: 5, to_ch: null,
      dir: "one", strength: -40 },
    { id: "x2", source: "甲", target: "乙", type: "hostile", hidden: true },
  ],
  nodes: [{ name: "甲", group: "主角团" }, { name: "乙", group: "反派" }],
});
const gP3 = buildGraph(settingP3, null, {}, ovP3);
const abEdges = gP3.links.filter((l) => pairKey(l.source, l.target) === pairKey("甲", "乙"));
const acEdge = gP3.links.find((l) => pairKey(l.source, l.target) === pairKey("甲", "丙"));
ok("平行边：甲乙同时有主覆盖 + 1 条可见 extra（hidden 的 x2 不在图里）",
  abEdges.length === 2 && abEdges.some((l) => l.extra === true && l.extra_id === "x1")
  && !gP3.links.some((l) => l.extra_id === "x2"), JSON.stringify(abEdges));
ok("主覆盖章节区间盖到基边 + 强度/类型生效",
  abEdges.some((l) => l.key === pairKey("甲", "乙") && l.type === "master"
    && l.from_ch === 2 && l.to_ch === 6),
  JSON.stringify(abEdges));
ok("extra 边：章节区间 / 方向 / 自定义名 / 强度保留",
  abEdges.some((l) => l.extra_id === "x1" && l.label === "债主" && l.from_ch === 5
    && l.to_ch === undefined && l.dir === "one" && l.source === "甲" && l.target === "乙"
    && l.strength === -40), JSON.stringify(abEdges));
ok("nodes 阵营写入节点（含无阵营的空串）",
  gP3.nodes.find((x) => x.name === "甲").group === "主角团"
  && gP3.nodes.find((x) => x.name === "乙").group === "反派"
  && gP3.nodes.find((x) => x.name === "丙").group === "");
ok("degree 计入平行边（甲连 乙 2 + 丙 1 = 3）",
  gP3.nodes.find((x) => x.name === "甲").degree === 3
  && gP3.stats.linkCount === 3, JSON.stringify(gP3.stats));
ok("时间轴筛选不改变图数据本身（chapterActive 在第 6/7 章的切换）",
  chapterActive(abEdges.find((l) => l.extra_id === "x1"), 6) === true
  && chapterActive(abEdges.find((l) => l.extra_id === "x1"), 4) === false);

console.log("\n=== 5. P3：批量文本 / 原型 JSON 解析 ===");
ok("resolveBulkType：中文标签 / 常见说法 / 未知→custom",
  resolveBulkType("师徒/侍从").type === "master" && resolveBulkType("师徒").type === "master"
  && resolveBulkType("恋人").type === "love" && resolveBulkType("朋友").type === "ally"
  && resolveBulkType("同僚").type === "ally" && resolveBulkType("仇敌").type === "hostile"
  && resolveBulkType("").type === "other"
  && resolveBulkType("债主").type === "custom" && resolveBulkType("债主").label === "债主");
const bulk = parseBulkLines([
  "沈砚 --师徒--> 老韩",
  "林晚晴 --恋人(3-12)--> 沈砚",
  "周决 -> 苏离",
  "雾港守备",
  "这一行没有箭头而且特别长所以不认识超过十二个字",
  "甲 --朋友--> 甲",
  "甲 --恋人(9-2)--> 乙",
  "",
].join("\n"));
ok("批量文本：人物去重（沈砚/老韩/林晚晴/周决/苏离/雾港守备）",
  JSON.stringify(bulk.people) === JSON.stringify(["沈砚", "老韩", "林晚晴", "周决", "苏离", "雾港守备"]),
  JSON.stringify(bulk.people));
ok("批量文本：3 条合法关系（师徒 / 恋人区间 3-12 / 默认其他）",
  bulk.links.length === 3
  && bulk.links[0].type === "master" && bulk.links[0].from_ch === 1 && bulk.links[0].to_ch === null
  && bulk.links[1].type === "love" && bulk.links[1].from_ch === 3 && bulk.links[1].to_ch === 12
  && bulk.links[2].type === "other" && bulk.links[2].label === "",
  JSON.stringify(bulk.links));
ok("批量文本：坏行进 errors 不静默吞（长行 / 自环 / 倒置区间 = 3 条）",
  bulk.errors.length === 3, JSON.stringify(bulk.errors));

const proto = parsePrototypeGraph({
  version: 2, kind: "character-relations",
  nodes: [
    { id: "n1", name: "测试甲", group: "测试组" },
    { id: "n2", name: "测试乙", group: "" },
  ],
  links: [
    { source: "n1", target: "n2", type: "mentor", label: "", strength: 75, from: 1, to: null },
    { source: "n2", target: "n1", type: "friend", weight: 8, from: 2, to: 4 },
    { source: "n1", target: "ghost", type: "other" },
  ],
});
ok("原型 JSON：id→名字（2 人、1 个阵营）+ mentor→master、friend→ally、但两向各保留一条",
  JSON.stringify(proto.people) === JSON.stringify(["测试甲", "测试乙"])
  && proto.nodes.length === 1 && proto.nodes[0].group === "测试组"
  && proto.links.length === 2
  && proto.links[0].type === "master" && proto.links[0].strength === 75
  && proto.links[1].type === "ally" && proto.links[1].from_ch === 2 && proto.links[1].to_ch === 4
  && proto.links[1].strength === 56,
  JSON.stringify(proto));
ok("原型 JSON：坏端点进 dropped", proto.dropped.length === 1, JSON.stringify(proto.dropped));
ok("原型 JSON：缺 nodes 抛错", (() => {
  try { parsePrototypeGraph({ links: [] }); return false; } catch (e) { return /nodes/.test(e.message); }
})());

console.log("\n" + "=".repeat(56));
console.log("合计: " + pass + " 通过 / " + fails.length + " 失败");
if (fails.length) console.log("失败项: " + fails.join("、"));
process.exit(fails.length ? 1 : 0);
