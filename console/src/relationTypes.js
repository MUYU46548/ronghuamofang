// 角色关系类型归类表（独立文件，便于调优 —— 改这里不影响渲染逻辑）
//
// 数据来源：setting.json 的 characters[].relations，是**字符串数组**且形如
//   "角色甲: 侍从/徒弟/继承者/眷属/实验对象，对角色乙宠爱万分…"
// 左半是“对端名称”，右半是自由描述。类型只能从**描述文本**关键词启发式归类。
//
// 匹配顺序即优先级：越具体的类型放前面（如"实验体"要先于"同僚"，
// 否则"眷属/实验对象"会被"伙伴"误判成同僚）。

export const RELATION_TYPES = [
  {
    key: "created",
    label: "实验体/创造物",
    color: "#7fae9f",
    dir: "one",
    keywords: ["实验体", "实验对象", "创造物", "造物", "造出", "制造", "复制",
               "样本", "产物", "眷属", "版本实验", "研制"],
  },
  {
    key: "kin",
    label: "亲属",
    color: "#c98fa8",
    dir: "none",
    keywords: ["父亲", "母亲", "父母", "兄长", "弟弟", "姐姐", "妹妹", "兄弟", "姐妹",
               "儿子", "女儿", "丈夫", "妻子", "夫妻", "家族", "血亲", "血脉", "亲族",
               "叔", "舅", "姨", "祖母", "祖父", "孙"],
  },
  {
    key: "master",
    label: "师徒/侍从",
    color: "#9b8fc4",
    dir: "one",
    keywords: ["师父", "师傅", "师尊", "徒弟", "弟子", "学生", "侍从", "仆", "属下",
               "部下", "继承者", "继承", "导师", "教导", "授业", "供差遣"],
  },
  {
    key: "love",
    label: "恋慕/伴侣",
    color: "#d0889b",
    dir: "none",
    keywords: ["恋慕", "爱慕", "恋人", "伴侣", "心上人", "暗恋", "婚", "钟情", "宠爱"],
  },
  {
    key: "hostile",
    label: "敌对",
    color: "#c47f7f",
    dir: "none",
    keywords: ["敌对", "宿敌", "仇", "对手", "對手", "追杀", "背叛", "对立", "冲突",
               "诅咒", "戒备", "误解", "创伤", "戒备心"],
  },
  {
    key: "ally",
    label: "同僚/组织",
    color: "#7f9fc4",
    dir: "none",
    keywords: ["同僚", "同事", "盟友", "同伴", "伙伴", "成员", "组织", "委员会", "机关",
               "部队", "军团", "军", "阵营", "团队", "小组", "文明", "奠基", "营救", "同乡"],
  },
  {
    key: "other",
    label: "其他",
    color: "#a8adba",
    dir: "none",
    keywords: [],   // 兜底：无任何关键词命中
  },
  {
    // 2026-12-20（D-570）：手动编辑时可写“自定义关系名”。不参与关键词归类。
    // dir = one：自定义关系按有向处理（与师徒/创造物同档）。
    key: "custom",
    label: "自定义",
    color: "#5f9e93",
    dir: "one",
    keywords: [],
  },
];

const TYPE_BY_KEY = Object.fromEntries(RELATION_TYPES.map((t) => [t.key, t]));

/** 按 key 取类型定义（未知 key 回退“其他”）。 */
export function relationTypeOf(key) {
  return TYPE_BY_KEY[key] || TYPE_BY_KEY.other;
}

// 原型/旧数据里的类型名 -> 现有权威 key（2026-12-20，问卷 T1=A）。
// 编辑器只认 RELATION_TYPES；这里是读旧数据时的兼容映射，不是第二套界面上可选的类型表：
//   family -> kin · lover -> love · enemy -> hostile · mentor -> master
//   friend/work -> ally（问卷决定先不拆，旧 ally 不迁移）
const TYPE_ALIASES = {
  family: "kin",
  lover: "love",
  enemy: "hostile",
  mentor: "master",
  friend: "ally",
  work: "ally",
};

/** 把读到的类型名（可能是原型名）归一成现有 key；未知值交回 other（不静默造新类型）。 */
export function canonicalRelationType(key) {
  const raw = String(key == null ? "" : key).trim();
  if (!raw) return "other";
  if (TYPE_BY_KEY[raw]) return raw;
  const alias = TYPE_ALIASES[raw];
  return alias && TYPE_BY_KEY[alias] ? alias : "other";
}

/**
 * 从关系描述文本归类。传入整条关系字符串（左名 + 右描述）即可 ——
 * 左侧的组织名（如“某作战部队”）也算有效线索。
 */
export function classifyRelation(text) {
  const s = String(text || "");
  if (!s) return "other";
  for (const t of RELATION_TYPES) {
    if (!t.keywords.length) continue;
    for (const kw of t.keywords) {
      if (s.includes(kw)) return t.key;
    }
  }
  return "other";
}
