/**
 * 导航布局（2026-12-02 · 作者问卷 S9 定案）
 *
 * 作者原话（S9 修正）：“在 C 的基础上参考方寸现有实现（若干个工作区预设分组 +
 * 自定义功能排序）。实际上 A 也不错，但“跑”、“料”、“改”不是人话，不是中文，
 * 用户看不懂。这种东西正是绒花墨坊要治的。”
 *
 * ## 与方寸的同与不同
 *
 * **同**（照抄它的三条硬规矩，那套被 bug 磨过一遍）：
 *   ① 下限 `MIN_VISIBLE`：顶栏至少留几个，否则工具会被折叠藏没；
 *   ② 上限 `MAX_VISIBLE`：再多就把页面挤爆；
 *   ③ 未知 id 一律丢弃，但**不许因为一个坏值就整体回落**（用户拖了半天的成果不该被脏数据抹掉）。
 *
 * **不同**：墨坊的导航是**三层分组**（写作 / 审校 / 系统，见 App.vue 的 `.tab-group`），
 * 而方寸是单排平铺。所以这里的数据单位是“组 + 组内项”：
 *   - 收起是**按项**收（组标题始终保留，组内可以全收起 → 该组只显示标题）
 *   - 顺序是**组内排序**；组的先后顺序本期不改（改组的语义是“重新分类”，
 *     那是另一件事，见下方 `GROUP_ORDER_FIXED`）
 *
 * ## 为什么逻辑单独在这儿（不埋在 App.vue 里）
 *
 * 与方寸同一个理由：拖拽画布最容易出的是“边界没夹住”，而在界面上只表现为
 * “拖了一下没反应”或“页签凭空少一个”，肉眼抓不住。抽成纯函数就能逐条钉住，
 * 不用起浏览器。判据在 `tests/unit/test_nav_layout.py`。
 */

/** 顶栏（导航）至少留几个项在外面。少于这个数就是“工具被藏没了”。 */
export const MIN_VISIBLE = 6;

/**
 * 导航最多放几个项在外面（**仅约束手动收放**，不约束预设）。
 *
 * ## 2026-12-02：这个上限从 14 改成 18，等于取消
 *
 * 上一稿定 16，理由是“默认想收 2 个”。**那个理由不成立**：默认收几个该由
 * `DEFAULT_HIDDEN` 决定，不该由上限倒推 —— 上限一低，“全量”预设就被夹到 16/18，
 * 界面上出现“全量 · 18 个在外”与“最多放 16 个”的自相矛盾（作者截图当场抓到）。
 *
 * 现在 18 = `NAV_ITEMS.length`，含义是“没有人为上限”：
 *   · 左侧竖排（宽屏）18 项放得下（实测 768 高也不折列，有底部渐隐提示）；
 *   · 顶部横排（窄屏 <900px）会换行，但那是**布局自己该处理**的事，
 *     用“不许放”来掩盖换行问题，等于把布局缺陷转嫁给用户。
 *
 * ⚠️ 保留这个常量而不是删掉它：`toggleVisible` 仍需一个可配的上限，
 * 将来若要按屏宽动态算（比如窄屏上限更小），改这里的值即可，判据已覆盖。
 */
export const MAX_VISIBLE = 19;

/**
 * 三个组的 id 与显示名。
 *
 * ⚠ **组名必须是人话**：作者点名批评过“跑 / 料 / 改”这类缩写。
 * “写作 / 审校 / 系统”是既有分组（2026-11-04 用户拍板 A），沿用不改。
 */
export const GROUPS = [
  { id: "writing", label: "写作" },
  { id: "review", label: "审校" },
  { id: "system", label: "系统" },
];

/**
 * 组与组之间的先后**本期固定**。
 *
 * 为什么不做“拖组”：拖组等于重新分类（把“审稿”从审校拖到写作），
 * 那是语义变更，不是布局偏好 —— 换一本项目它可能就不该在那儿了。
 * 作者 S9 要的是“预设分组 + 自定义**功能排序**”，排序指组内。
 */
export const GROUP_ORDER_FIXED = true;

/** 每一项的定义：id / 显示名 / 属于哪个组。**顺序即源码顺序**（组的默认顺序取自这里）。 */
export const NAV_ITEMS = [
  // ---- 写作 ----
  { id: "pipeline", label: "流水线", group: "writing" },
  { id: "chapters", label: "章节", group: "writing" },
  { id: "materials", label: "素材", group: "writing" },
  { id: "story", label: "设定", group: "writing" },
  { id: "outline", label: "大纲", group: "writing" },
  { id: "outline_chapters", label: "分章", group: "writing" },
  // 2026-12-02 新增：写作讨论（书级讨论，S1 定案为独立页签）
  { id: "discuss_book", label: "写作讨论", group: "writing", isNew: true },
  // ---- 审校 ----
  { id: "review", label: "审稿", group: "review" },
  { id: "refine", label: "精修", group: "review" },
  { id: "sandbox", label: "改稿审核", group: "review" },
  { id: "proofread", label: "校对", group: "review" },
  { id: "style", label: "文风", group: "review" },
  // 2026-12-05 作者问卷 Q6：新开一个页签，名字叫“提炼整理”（防歧义）。
  // 语义：全书完成之后才做（否则都是中间态，不稳定）。
  { id: "refine_organize", label: "提炼整理", group: "review", isNew: true },
  // ---- 系统 ----
  { id: "cost", label: "成本", group: "system" },
  { id: "asks", label: "要你定的事", group: "system" },
  { id: "inbox", label: "收件箱", group: "system" },
  { id: "project", label: "项目", group: "system" },
  { id: "settings", label: "设置", group: "system" },
  { id: "export", label: "导出", group: "system" },
];

/** 全部 id（源码顺序）。判据会比对它和 App.vue 的真实页签表。 */
export const ALL_IDS = NAV_ITEMS.map((x) => x.id);

/**
 * 四套预设。
 *
 * ⚠ 设计口径（照方寸的教训，2026-11-18 那条）：
 *   第一套“日常”必须是**现有观感的原样 + 只收真正低频的**，不能顺手替作者改默认。
 *   想更简就让他自己点“专注”—— 那才是"收敛"那一套，由作者选，不由我替他选。
 */
export const PRESETS = [
  {
    id: "daily",
    label: "日常",
    desc: "默认：写作 + 审校全在外面，只把“要你定的事 / 导出”收进“更多”",
    // 18 项里列 16 个 —— 恰好等于 MAX_VISIBLE。
    // 2026-12-02 修：上一稿只列了 14 个，于是 defaultLayout() 把剩下的 4 个全收起来，
    // 与 DEFAULT_HIDDEN（2 个）对不上。**预设列表必须与"想收几个"逐项对得上**，
    // 否则"默认"这件事由数量差偷偷决定，不由设计决定。
    visible: [
      // 写作 7
      "pipeline", "chapters", "materials", "story", "outline", "outline_chapters",
      "discuss_book",
      // 审校 6（2026-12-05 加“提炼整理”：新页作者要能看见，不然等于藏起来）
      "review", "refine", "sandbox", "proofread", "style", "refine_organize",
      // 系统 4（asks / export 收起）
      "cost", "inbox", "project", "settings",
    ],
  },
  {
    id: "writing",
    label: "写书",
    desc: "从素材到正文那条线：流水线 / 章节 / 素材 / 设定 / 大纲 / 分章 / 写作讨论 + 收件箱",
    visible: [
      "pipeline", "chapters", "materials", "story", "outline", "outline_chapters",
      "discuss_book", "inbox",
    ],
  },
  {
    id: "revise",
    label: "改稿",
    desc: "稿子已经在手上了：章节 / 审稿 / 精修 / 改稿审核 / 校对 / 文风 / 写作讨论",
    visible: [
      "chapters", "discuss_book", "review", "refine", "sandbox", "proofread", "style",
      "refine_organize",
    ],
  },
  {
    id: "full",
    label: "全量",
    desc: "全都放出来（宁可变窄也别找不到东西）",
    // 列满 18 项 —— 与 MAX_VISIBLE（16）的关系：18 > 16，所以 applyPreset 会
    // 依上限夹到 16 个可见，剩下 2 个按表尾优先留下。这比“只列 14 个”诚实：
    // 用户点“全量”就是**不想再找**，不该还藏 4 个。
    visible: [
      "pipeline", "chapters", "materials", "story", "outline", "outline_chapters",
      "discuss_book", "review", "refine", "sandbox", "proofread", "style",
      "refine_organize",
      "cost", "inbox", "asks", "project", "settings", "export",
    ],
  },
];

/**
 * 默认收起：2026-12-02 定“系统组里真正低频的两个”。
 *
 * 为什么是这两个：`asks`（要你定的事）是**抽屉入口不是页签**（2026-11-21 问题表 P1-3
 * 就点过它混在页签里让人以为坏了），`export`（导出）只在成书时用一次。
 * 其余（成本 / 收件箱 / 项目 / 设置）都留在外面。
 */
export const DEFAULT_HIDDEN = ["asks", "export"];

/** 新用户的默认布局 = 第一套预设“日常”+ 上面的 DEFAULT_HIDDEN。 */
export function defaultLayout() {
  const p = PRESETS.find((x) => x.id === "daily") || PRESETS[0];
  const visible = new Set(p.visible.filter((id) => ALL_IDS.includes(id)));
  // ⚠ order 留空：默认就是“源码顺序”，不是“把预设里那几个提到前面”。
  //   两者界面看起来一样，但留空让 isDefaultLayout() 与 normalizeLayout(空) 得到
  //   同一个结果 —— 否则"什么也没动过"和"点了恢复默认"会算出两种布局，禁用态永远不对。
  const hidden = ALL_IDS.filter((id) => !visible.has(id));
  return { order: {}, hidden, preset: p.id };
}

/** 只保留已知 id，顺序按传入顺序，去重。坏值丢弃但**不整体回落**。 */
function cleanIds(raw, known) {
  if (!Array.isArray(raw)) return [];
  const out = [];
  for (const x of raw) {
    const id = typeof x === "string" ? x : "";
    if (!id || !known.has(id) || out.includes(id)) continue;
    out.push(id);
  }
  return out;
}

/**
 * 规整从盘上读到的布局（可能是任何东西）。
 *
 * 三条来源要分得清（混成一条就会“每次启动都在改用户的布局”）：
 *   ① 有存过的 → 用它（哪怕内容坏，也只在**这个来源**里夹取，不整体回落）
 *   ② 没有 → 从没存过 = 默认布局。**必须与 `defaultLayout()` 完全一致**。
 */
export function normalizeLayout(raw, allIds = ALL_IDS) {
  const known = new Set(allIds);
  const src = raw && typeof raw === "object" && !Array.isArray(raw) ? raw : null;
  if (!src) {
    const def = defaultLayout();
    return { order: {}, hidden: def.hidden.filter((id) => known.has(id)), preset: def.preset };
  }

  // ① 组内顺序：{ 组id: [项id...] }；每组只留本组的已知 id
  const order = {};
  const rawOrder = src.order && typeof src.order === "object" && !Array.isArray(src.order)
    ? src.order : {};
  for (const g of GROUPS) {
    const groupIds = new Set(NAV_ITEMS.filter((x) => x.group === g.id).map((x) => x.id));
    const cleaned = cleanIds(rawOrder[g.id], groupIds);
    if (cleaned.length) order[g.id] = cleaned;
  }

  // ② 收起项
  let hidden = cleanIds(src.hidden, known);

  // ③ 夹进 [MIN, MAX]
  const total = allIds.length;
  const cap = Math.min(MAX_VISIBLE, total);
  const floorHidden = Math.max(0, total - cap);
  const maxHidden = Math.max(0, total - MIN_VISIBLE);
  if (hidden.length < floorHidden) {
    const rest = allIds.filter((id) => !hidden.includes(id));
    hidden = hidden.concat(rest.slice(rest.length - (floorHidden - hidden.length)));
  } else if (hidden.length > maxHidden) {
    const back = allIds.filter((id) => hidden.includes(id)).slice(0, hidden.length - maxHidden);
    hidden = hidden.filter((id) => !back.includes(id));
  }

  const preset = typeof src.preset === "string" && src.preset ? src.preset : "daily";
  return { order, hidden, preset };
}

/** 某一组的真实显示顺序：用户动过的在前，没提到的按源码顺序跟在后面。 */
export function resolveGroupOrder(layout, groupId) {
  const sourceIds = NAV_ITEMS.filter((x) => x.group === groupId).map((x) => x.id);
  const known = new Set(sourceIds);
  const head = cleanIds((layout.order || {})[groupId], known);
  const tail = sourceIds.filter((id) => !head.includes(id));
  return head.concat(tail);
}

/** 全部项的显示顺序（按组：组的先后固定，组内按 resolveGroupOrder）。 */
export function resolveOrder(layout) {
  const out = [];
  for (const g of GROUPS) out.push(...resolveGroupOrder(layout, g.id));
  return out;
}

/** 可见 / 收起两组，都保持 resolveOrder 的顺序。 */
export function splitVisible(layout) {
  const seq = resolveOrder(layout);
  const hide = new Set(layout.hidden || []);
  return { visible: seq.filter((id) => !hide.has(id)), hidden: seq.filter((id) => hide.has(id)) };
}

/** 某一组里：可见几项、收起几项。 */
export function groupCounts(layout, groupId) {
  const ids = resolveGroupOrder(layout, groupId);
  const hide = new Set(layout.hidden || []);
  const visible = ids.filter((id) => !hide.has(id));
  return { total: ids.length, visible: visible.length, hidden: ids.length - visible.length };
}

/**
 * 勾上 / 取消一个项。
 *
 * 返回而不是抛，是因为界面要**当场把人话弹出来**（“导航至少留 6 个”），
 * 而不是默默不改 —— 默默不改就是“点了没反应”。
 */
export function toggleVisible(layout, id, allIds = ALL_IDS) {
  const known = new Set(allIds);
  if (!known.has(id)) return { ok: false, layout, error: "没有这个页签" };
  const hide = new Set(layout.hidden || []);
  const total = allIds.length;
  const visibleCount = total - hide.size;
  if (hide.has(id)) {
    if (visibleCount >= Math.min(MAX_VISIBLE, total)) {
      return {
        ok: false, layout,
        error: `导航最多放 ${Math.min(MAX_VISIBLE, total)} 个（再放就挤了）—— 先收一个再放`,
      };
    }
    hide.delete(id);
  } else {
    if (visibleCount <= MIN_VISIBLE) {
      return {
        ok: false, layout,
        error: `导航至少留 ${MIN_VISIBLE} 个（收起来后就只剩 ${visibleCount - 1} 个了）—— 先放回几个再收`,
      };
    }
    hide.add(id);
  }
  return { ok: true, layout: { ...layout, hidden: [...hide], preset: "custom" }, error: "" };
}

/**
 * 组内拖拽改顺序：把 `dragId` 放到该组第 `targetIndex` 位。
 *
 * 用 id 而不是下标，是因为界面上拖完一次列表会重排，下标立刻就不准了。
 * 跨组拖**不接受**（返回原布局 + 人话原因）：跨组等于重新分类，见 GROUP_ORDER_FIXED。
 */
export function moveItem(layout, dragId, targetIndex, groupId) {
  const item = NAV_ITEMS.find((x) => x.id === dragId);
  if (!item || item.group !== groupId) {
    return { ok: false, layout, error: "只能在本组内调整顺序" };
  }
  const seq = resolveGroupOrder(layout, groupId);
  const from = seq.indexOf(dragId);
  if (from < 0) return { ok: false, layout, error: "没有这一项" };
  const rest = seq.filter((_, i) => i !== from);
  const to = Math.max(0, Math.min(rest.length, targetIndex));
  rest.splice(to, 0, dragId);
  return {
    ok: true,
    layout: { ...layout, order: { ...(layout.order || {}), [groupId]: rest }, preset: "custom" },
    error: "",
  };
}

/** 套用一套预设。 */
export function applyPreset(presetId, allIds = ALL_IDS, presets = PRESETS) {
  const p = presets.find((x) => x.id === presetId);
  if (!p) return { ok: false, layout: defaultLayout(), error: "没有这套预设" };
  const known = new Set(allIds);
  // 预设**不被 MAX_VISIBLE 夹取**（2026-12-02 修）：
  //   上限管的是“用户手动一个个放”的数量，不是预设本身的设计。
  //   否则“全量”永远只能放 16/18 —— 点了“全量”还剩 2 个藏着，名字就是骗人。
  //   预设怎么写就怎么生效；只有手动 toggle 才受 MIN/MAX 约束。
  const visible = cleanIds(p.visible, known);
  const hidden = allIds.filter((id) => !visible.includes(id));
  // 预设自身设计可能低于下限 —— 那是预设写错了，不是用户操作错了
  if (visible.length < MIN_VISIBLE) {
    return {
      ok: false, layout: defaultLayout(),
      error: `这套预设只有 ${visible.length} 个，少于下限 ${MIN_VISIBLE} —— 预设写错了`,
    };
  }
  return { ok: true, layout: { order: {}, hidden, preset: p.id }, error: "" };
}

function sameSeq(a, b) {
  return a.length === b.length && a.every((x, i) => x === b[i]);
}

/**
 * 预设身份必须**从内容反推**，不能只信存下来的 `preset` 字段。
 *
 * 这是方寸 2026-11-27 踩过并修掉的坑：只要任一条保存路径漏了把 `preset` 改成
 * `custom`，一个被改过的布局仍自称“日常”—— 用户点“日常”再也回不到出厂那一套，
 * 而且看起来像预设本身被改了。
 *
 * 所以：与哪套预设的**可见顺序 + 收起顺序**逐项相同就叫哪套；都不相同 = `custom`。
 */
export function canonicalPreset(layout, allIds = ALL_IDS, presets = PRESETS) {
  const a = splitVisible(layout);
  for (const p of presets) {
    const r = applyPreset(p.id, allIds, presets);
    if (!r.ok) continue;
    const b = splitVisible(r.layout);
    if (sameSeq(a.visible, b.visible) && sameSeq(a.hidden, b.hidden)) return p.id;
  }
  return "custom";
}

/** 规整 + 把 preset 校正成与内容一致的那一套（启动与保存都走它）。 */
export function canonicalLayout(layout, allIds = ALL_IDS) {
  return { ...layout, preset: canonicalPreset(layout, allIds) };
}

/** 布局是不是“什么都没动过”（用于“恢复默认”按钮的禁用态）。 */
export function isDefaultLayout(layout) {
  const hasOrder = Object.values(layout.order || {}).some(
    (v) => Array.isArray(v) && v.length > 0,
  );
  if (hasOrder) return false;
  if (layout.preset !== "daily") return false;
  const def = defaultLayout();
  const a = [...(layout.hidden || [])].sort().join("|");
  const b = [...def.hidden].sort().join("|");
  return a === b;
}

/** 一句话说清当前布局（导航按钮与设置页共用，避免两处各写一份文案）。 */
export function describeLayout(layout, presets = PRESETS) {
  if (layout.preset === "custom") return "自定义";
  const p = presets.find((x) => x.id === layout.preset);
  return p ? p.label : "自定义";
}
