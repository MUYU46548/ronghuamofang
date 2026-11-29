<script setup>
/**
 * 章节编辑器 + 段落批改（2026-10-26）。
 *
 * 用户第 1 条：“我之前提的画线批改之类的都没有，而且编辑还要强制用外部编辑器
 * 打开，没有自带编辑器。”
 * 第 2 条：“完全不是一个适合审阅、适合精修、适合讨论的形态。”
 *
 * ## 它解决什么
 *
 * 此前“章节”页签每章只有 原稿/检查稿/润色稿/对比/历史 五个按钮，全是**只读预览**；
 * 要改一个字必须打开外部编辑器，改完还得自己把标点洗干净（否则成品带半角引号）。
 * 这个组件把三件事放在同一个界面里：
 *
 *   1. 就地编辑 + 保存（零 token，写前自动备份，Ctrl+S）
 *   2. 按段落挑选 + 写意见 → 交给模型重写这一段（花 token，但只改你选的那段）
 *   3. 每层字数 / 篇幅下限实时反馈（写短了当场知道，而不是等体检）
 *
 * ## 两个刻意的取舍
 *
 * **层要一致**：批注只在“当前层”（= 后端 refine_paragraph 会选中的那层，即
 * refined > checked > raw 里最高的）上开放。三层段落数常常不同，让批注作用在
 * 另一层上 = 一定会改错段。切到别的层时批注区直接禁用并说明原因。
 *
 * **保存不等于通过**：保存只落盘，不改 progress、不打分、不跑体检。用户改完
 * 仍要自己决定要不要重跑阶段 7/8。界面不假装"改完就好了"。
 *
 * ## 与 ParagraphRefinePanel 的分工
 *
 * 那个是“独立精修工作台”（可切章、看风格偏差、批量重写），住在“精修”页签；
 * 这里是“审阅时顺手改”——读着正文发现问题就地处理，不必先切页签、再手输章号。
 * 两者共用同一组后端端点，判据只有一份。
 */
import { ref, computed, onMounted, onUnmounted, nextTick, watch } from "vue";
import { charDiff, splitParagraphs } from "./diff.js";

const props = defineProps({
  api: { type: Function, required: true },
  n: { type: Number, required: true },
  // 自任务引擎（engine: self）：段落重写要调模型，必然失败 —— 按钮直接禁用并说清原因
  // （2026-11-08，0.9.1 验收第 16 条：作者点“让 AI 只改这一段”只得到一句“用不了”）。
  selfEngine: { type: Boolean, default: false },
  // embedded=true：不画遮罩、不占满屏，作为“审阅台”的中栏内联使用。
  // 同一份实现服务两个场景，避免“抽屉版”和“内联版”两份代码漂移。
  embedded: { type: Boolean, default: false },
  // 外部写盘计数器（问题总账第 7 条）：父组件在“历史回退 / 整章重写 / 别处改稿”
  // 之后 +1。没有它，本组件里的 `text` 就是第二份真源：盘上已回退，界面还显示旧稿。
  epoch: { type: Number, default: 0 },
});
const emit = defineEmits(["say", "close", "saved", "queue"]);

const LAYER_LABEL = { raw: "原稿", checked: "检查稿", refined: "润色稿" };
const LAYER_HINT = {
  raw: "模型初稿，未做逻辑检查",
  checked: "逻辑检查后，尚未润色",
  refined: "润色后（成品层）",
};

const loading = ref(true);
const busy = ref(false);
const err = ref("");
const warn = ref("");
const layers = ref({});
const layer = ref("refined");
const currentLayer = ref("");
const target = ref([0, 0]);
const mtime = ref(0);
const mtimeText = ref("");

/* 默认模式（2026-11-25）：**内嵌进审阅台时默认“阅读”**，抽屉里仍默认“编辑”。
   为什么：审阅台是改稿平台的主界面，打开一章第一件事是**读**（纲领第四节第 1 条
   “打开就能读当前章”），行内批注标记也只在阅读态出现；想看字就点“编辑”。
   抽屉是跨页快速改一眼的通道，那种场景下直接进编辑更省一步。 */
const mode = ref(props.embedded ? "read" : "edit");   // edit | read | batch
const text = ref("");
const savedText = ref("");
const dirty = computed(() => text.value !== savedText.value);
// 审阅台切章前要能问一句“有未保存的改动”——把 dirty 暴露出去，
// 不让父组件靠猜（猜错就是用户改的一整章凭空消失）。
// reload：外部写盘后按盘上重读（父组件也可以用 epoch 触发，见 watch）；dirty 时不静默覆盖。
defineExpose({ dirty, save, reload: () => reloadFromDisk() });

const paras = ref([]);
const parasLoading = ref(false);
const selPara = ref(null);
const feedback = ref("");
/* 快捷改法（2026-11-07 起；2026-11-13 改成“点了就发”）：
 * 选中一段 → 润色 / 更短 / 更多描写 / 换成动作 / 改成对话 / 去掉总结句 / 往下续。
 * 不另开一条改写通道：档位只是把意见填进 feedback，然后走同一个 submitRefine
 * （同一条 /chapters/paragraph/preview 链路、同一份候选/采用/回退护栏）。
 * 以前“只填不发”是为了防误点花钱；现在多一次点击就多一份摩擦（L2 判据是
 * “改一章 < 手写三分之一”），改成点一下就发，误点风险由 ①首次提示 + ②“只填入”开关兜。 */
const QUICK_EDITS = [
  { label: "润色", text: "润色这一段：保留全部信息与事实，只收紧句子、去掉重复的形容，不新增情节。" },
  { label: "更短", text: "把这一段压短：保留事件与信息，删掉解释性旁白和重复的修饰，目标字数减到原来的三分之二以内。" },
  { label: "更多描写", text: "扩写这一段：补具体的感官细节（看到/听到/手上的触感/气味），不新增人物与情节，篇幅增加不超过三成。" },
  { label: "换成动作（别解释）", text: "把这一段里的解释性旁白改成动作或可见的细节：不要告诉读者她怎么想，写她做了什么。信息与顺序不变。" },
  { label: "改成对话", text: "把这一段改成两人对话：保留原有信息与顺序，用说话人的动作代替旁白说明。" },
  { label: "去掉总结句", text: "删掉这一段结尾的总结句/金句式收尾，停在具体动作或对白上，不要升华、不要点题。" },
  { label: "往下续", text: "保留原段落不动，在它后面接着往下写两百字左右：动作或对话推进，不要总结，不要煽情。" },
];
/* 点一下就真的发（2026-11-13，L2 补齐）：此前四个档位只把意见填进输入框 --
 * 用户按竞品对表的判据是"改一章的时间 < 手写同章的三分之一"，多一次点击就多一份摩擦。
 * 两条护栏保留：
 *   ① 第一次点会问一次"点一下就真的改（一次调用）"，同意后不再问（localStorage）；
 *   ② 想先改字的人打开"只填入"开关，档位退回只填不发的行为。
 * 自任务引擎（engine: self）下不提交：那个端点必然拒绝，点了只会得到一句"用不了"。 */
const SELF_HINT = "当前引擎是自任务（engine: self，只出任务书、不调模型），段落重写要用模型。"
  + "到“设置 → 引擎与模型”切到 direct / DSH 再用。";
const quickFillOnly = ref(localStorage.getItem("mofang_quick_fill_only") === "1");
const quickWarned = ref(localStorage.getItem("mofang_quick_warned") === "1");
function setQuickFillOnly(v) {
  quickFillOnly.value = !!v;
  localStorage.setItem("mofang_quick_fill_only", quickFillOnly.value ? "1" : "0");
}
function quickEdit(q) {
  feedback.value = q.text;
  if (quickFillOnly.value) {
    emit("say", "已填进批注框（“只填入”模式）—— 改完再点“让 AI 只改这一段”");
    return;
  }
  if (selPara.value === null) {
    emit("say", "先在左边点选一个段落，再点“" + q.label + "”");
    return;
  }
  if (props.selfEngine) {
    emit("say", SELF_HINT);
    return;
  }
  if (!quickWarned.value) {
    const ok = window.confirm(
      "点“" + q.label + "”就真的改这一段：一次模型调用，结果是**候选**，"
      + "不点“采用”正文一个字不动。\n\n以后不再问？");
    if (!ok) return;
    quickWarned.value = true;
    localStorage.setItem("mofang_quick_warned", "1");
  }
  submitRefine();
}
const refining = ref(false);
const refineElapsed = ref(0);
const refineResult = ref(null);
let refineTimer = null;

const areaRef = ref(null);
/* 侧栏开关（B7，2026-11-06）：内联进审阅台时**默认收起**。
 * 理由与编辑态同一句（见模板 496 行注释）：审阅台本身已经有右栏，再并一列，
 * 正文就被挤到 27 字/行（1680 视口实测）。侧栏内容不是没了 —— 点名字看卡、
 * 切到“段落批注”都会自动展开，也可以手动点开。
 * 抽屉形态（非内联）默认展开：那里只有它一个侧栏。 */
const sideOpen = ref(!props.embedded);
// 用户手动动过侧栏没有：动过就一直尊重（切模式不再擅自收起/展开）。
const sideTouched = ref(false);
function toggleSide() {
  sideOpen.value = !sideOpen.value;
  sideTouched.value = true;
}

/* ---------- 设定卡与正文高亮（2026-11-05，SP-1026 工作台收尾） ----------
 * 用户要的是“读正文时点人名就能看卡”，而不是切到设定页签再搜。
 * 实现刻意**不动编辑态**：textarea 里没法做富文本高亮，硬做（contenteditable /
 * 透明层叠字）会牺牲输入法与撤销。所以加一个只读的“阅读”模式：
 *   · 名字来自 /setting/current（角色含别名、物品、地点、势力）；
 *   · 点击名字 → 右栏出这张卡的关键字段（不跳页）；
 *   · 名字按长度降序匹配，长名优先（“总账房”不该被“总账”劈开）。
 */
const settingCards = ref({});      // name -> {kind, label, lines}
const cardSel = ref("");           // 当前点开的设定名
const settingLoad = ref({ loading: false, error: "", count: 0 });

function _cardLines(e, kind) {
  const out = [];
  if (kind === "角色") {
    if (e.role) out.push(["定位", String(e.role)]);
    if (Array.isArray(e.traits) && e.traits.length) out.push(["特征", e.traits.join("；")]);
    if (Array.isArray(e.relations) && e.relations.length) {
      out.push(["关系", e.relations.map((r) => (r.with || r.name || "?") + "：" + (r.desc || r.type || "")).join("；")]);
    }
    if (e.experience) out.push(["经历", String(e.experience)]);
  } else {
    for (const k of ["desc", "detail", "summary", "type", "note"]) {
      if (e[k]) { out.push(["说明", String(e[k])]); break; }
    }
    if (e.parent) out.push(["归属", String(e.parent)]);
  }
  return out;
}

function _put(map, name, card) {
  const n = String(name || "").trim();
  if (!n || n.length < 2) return;      // 单字名会把正文切碎（“风”“雨”），不做高亮
  if (!map[n]) map[n] = card;
}

async function loadSettingCards() {
  if (settingLoad.value.count) return;         // 一次会话读一次就够
  settingLoad.value = { loading: true, error: "", count: 0 };
  const r = await props.api("/setting/current");
  if (r.status !== 200 || !r.data || !r.data.ok) {
    settingLoad.value = { loading: false, count: 0,
                          error: (r.data && r.data.error) || "读取设定集失败（阶段 1 还没跑？）" };
    return;
  }
  const s = r.data.setting || {};
  const map = {};
  for (const c of s.characters || []) {
    if (!c || typeof c !== "object") continue;
    const card = { kind: "角色", label: c.name || "", lines: _cardLines(c, "角色") };
    _put(map, c.name, card);
    for (const al of c.aliases || []) {
      if (al && al !== c.name) _put(map, al, { ...card, label: c.name, alias: al });
    }
  }
  const world = s.world || {};
  for (const [key, kind] of [["items", "物品"], ["locations", "地点"], ["factions", "势力"]]) {
    for (const e of world[key] || []) {
      if (e && typeof e === "object") _put(map, e.name, { kind, label: e.name, lines: _cardLines(e, kind) });
    }
  }
  settingCards.value = map;
  settingLoad.value = { loading: false, error: "", count: Object.keys(map).length };
}

const nameRe = computed(() => {
  const names = Object.keys(settingCards.value).sort((a, b) => b.length - a.length);
  if (!names.length) return null;
  const esc = (x) => x.split("").map((ch) => ("^$.*+?()[]{}|" + String.fromCharCode(92)).includes(ch) ? String.fromCharCode(92) + ch : ch).join("");
  try { return new RegExp(names.map(esc).join("|"), "g"); } catch (e) { return null; }
});

/* 阅读模式的分段：每段文字切成 [{t, hit}]，点 hit 的 span 看卡。
   用 exec 循环而不是 split（split 带捕获组时，段首命中会多出一个空串，奇偶就错了）。 */
function segments(p) {
  const re = nameRe.value;
  if (!re) return [{ t: p, hit: false }];
  re.lastIndex = 0;
  const out = [];
  let last = 0, m;
  while ((m = re.exec(p)) !== null) {
    if (m.index > last) out.push({ t: p.slice(last, m.index), hit: false });
    out.push({ t: m[0], hit: true });
    last = m.index + m[0].length;
    if (!m[0].length) re.lastIndex += 1;    // 防御：空匹配不卡死
  }
  if (last < p.length) out.push({ t: p.slice(last), hit: false });
  return out;
}
/* 阅读模式不吃 Markdown 记号（2026-11-08，0.9.1 验收第 15 条同族）：
   原来标题行原样显示成“## 第1章 验收章”—— 读者看到的是源文件的记号，不是正文。
   这里把标题行单独认出来：去掉 # 记号，按标题排版（正文仍逐字不变）。

   ⚠️ 段号必须与后端同源（2026-11-29，F2 修）：此前这里用 `split(/\n+/)` 按**任意换行**
   切段，而后端批注/判定都按**空行**切 —— 实测 54 份历史稿里 50 份的段数互不相等
   （最大差 3 段）。行内标记用 `marks[段号]` 定位，段号一错竖条就贴到别的段上。
   现在统一走 `diff.js` 的 `splitParagraphs`（全项目唯一口径，判据
   `tests/unit/test_paragraph_caliber.py`）。 */
const readParas = computed(() => {
  const body = splitParagraphs(text.value || "", { dropHeadings: false });
  return body.map((raw) => ({
    t: raw.replace(/^#{1,6}\s*/, ""),
    head: /^#{1,6}\s+/.test(raw),
  }));
});
function pickName(nm) {
  cardSel.value = nm;
  // 侧栏收着的时候点了名字 = 想看这张卡：自动展开，不然点了没反应（2026-11-06 B7）。
  sideOpen.value = true;
}
const cardNow = computed(() => (cardSel.value ? settingCards.value[cardSel.value] : null));

const layerInfo = computed(() => layers.value[layer.value] || {});
const canBatch = computed(() => !!layer.value && layer.value === currentLayer.value);
const words = computed(() => (text.value.match(/[\u4e00-\u9fff]/g) || []).length);
const wordBadge = computed(() => {
  const lo = target.value[0] || 0;
  const hi = target.value[1] || 0;
  if (!lo) return { cls: "", text: words.value + " 字" };
  // 2026-11-21（问题表 P2-7）：原来只写“35 字（下限 4000）”，差一百倍也只有一行灰字。
  // 现在把差额算出来写在脸上，并在样式里加底色（差 4000 字不该靠凑近看）。
  if (words.value < lo) {
    return { cls: "low",
             text: words.value + " 字 · 下限 " + lo + " 字（还差 " + (lo - words.value) + "）" };
  }
  if (hi && words.value > hi) return { cls: "high", text: words.value + " 字（上限 " + hi + "）" };
  return { cls: "ok", text: words.value + " 字" };
});

function fmtElapsed(sec) {
  const s = Math.max(0, Math.floor(sec || 0));
  return s < 60 ? s + " 秒" : Math.floor(s / 60) + " 分 " + (s % 60) + " 秒";
}

async function loadLayers() {
  loading.value = true;
  err.value = "";
  const r = await props.api("/chapters/layers?n=" + props.n);
  loading.value = false;
  if (r.status !== 200 || !r.data.ok) {
    err.value = (r.data && r.data.error) || ("读取失败 HTTP " + r.status);
    return;
  }
  layers.value = r.data.layers || {};
  currentLayer.value = r.data.current_layer || "";
  target.value = r.data.target_words || [0, 0];
  const want = layer.value && layers.value[layer.value] && layers.value[layer.value].exists
    ? layer.value : currentLayer.value;
  layer.value = want || "refined";
  await loadContent();
}

/* ---------- 这一章的改动流水（2026-11-15，P2-2 的“一任务一记录”） ----------
 * 审稿时最常问的一句是“这一段怎么变成这样了”。答案原来散在三处（段落历史记内容、
 * 候选区记待采用、快照记整章），没有一份按时间的流水 —— 这里就只读那份流水。
 * 只读、零 token；正文真源仍是 data/chapters/，账本里不存正文。 */
const wlog = ref([]);
const wlogBusy = ref(false);
async function loadWriteLog() {
  wlogBusy.value = true;
  try {
    const r = await props.api("/chapters/write_log?n=" + props.n + "&limit=20");
    wlog.value = (r.status === 200 && r.data && r.data.ok) ? (r.data.entries || []) : [];
  } catch (e) {
    wlog.value = [];
  } finally {
    wlogBusy.value = false;
  }
}

async function loadContent() {
  const r = await props.api(
    "/chapters/content?n=" + props.n + "&layer=" + encodeURIComponent(layer.value));
  if (r.status !== 200 || !r.data.ok) {
    err.value = (r.data && r.data.error) || ("读取正文失败 HTTP " + r.status);
    text.value = "";
    savedText.value = "";
    return;
  }
  err.value = "";
  text.value = r.data.content || "";
  savedText.value = text.value;
  mtime.value = r.data.mtime || 0;
  mtimeText.value = r.data.mtime_text || "";
  target.value = r.data.target_words || target.value;
  refineResult.value = null;
  selPara.value = null;
  // 批注跟着章节/层走（B5）：换了章或换了层，右侧那份列表必须跟着换。
  loadAnnotations();
}

async function loadParas() {
  parasLoading.value = true;
  const r = await props.api(
    "/chapters/paragraphs?n=" + props.n + "&layer=" + encodeURIComponent(layer.value));
  parasLoading.value = false;
  if (r.status === 200 && r.data.ok) {
    paras.value = r.data.paragraphs || [];
  } else {
    paras.value = [];
    err.value = (r.data && r.data.error) || "读取段落失败";
  }
}

async function switchLayer(l) {
  if (l === layer.value) return;
  if (dirty.value && !window.confirm("当前改动尚未保存，切换层会丢弃。继续？")) return;
  layer.value = l;
  await loadContent();
  if (mode.value === "batch") await loadParas();
}

/* 按盘上重读（外部写盘后用）。**有未保存改动时不静默覆盖** —— 直接覆盖等于把
   作者刚打的字丢掉，而这正是“两份真源”最伤人的那一种表现。 */
async function reloadFromDisk() {
  if (dirty.value) {
    warn.value = "盘上这一章已经被别的操作改过，但你这里有未保存的改动 —— "
      + "先保存或丢弃，再点“重新加载”。";
    return false;
  }
  await loadLayers();
  return true;
}

async function save() {
  if (busy.value || !dirty.value) return;
  busy.value = true;
  err.value = "";
  warn.value = "";
  try {
    const r = await props.api("/chapters/save", "POST", {
      n: props.n, layer: layer.value, content: text.value, expected_mtime: mtime.value,
    });
    if (r.status === 409) {
      err.value = (r.data && r.data.error) ||
        "这一章刚被其他操作改写过，请重新加载后再保存";
      return;
    }
    if (r.status !== 200 || !r.data.ok) {
      err.value = (r.data && r.data.error) || ("保存失败 HTTP " + r.status);
      return;
    }
    // 服务端会做标点归一化、缺章标题自动补 —— **落盘的才是真相**，所以重读一次
    // （以前这里写的是 `text.value = text.value;`，看着像重读，其实什么也没做）。
    await loadContent();
    if (r.data.title_added) {
      emit("say", "已保存（缺章标题，已按格式自动补上）");
    } else {
      emit("say", "已保存第 " + props.n + " 章" + (LAYER_LABEL[layer.value] || ""));
    }
    if (r.data.warning) warn.value = r.data.warning;
    if (r.data.backup) warn.value = (warn.value ? warn.value + "；" : "") + "旧稿已备份为 " + r.data.backup;
    emit("saved", props.n);
    await loadLayersQuiet();
    await loadWriteLog();
  } catch (e) {
    err.value = "保存出错：" + (e && e.message ? e.message : e);
  } finally {
    busy.value = false;
  }
}

async function loadLayersQuiet() {
  const r = await props.api("/chapters/layers?n=" + props.n);
  if (r.status === 200 && r.data.ok) {
    layers.value = r.data.layers || {};
    currentLayer.value = r.data.current_layer || currentLayer.value;
  }
}

/* ---------- 段落批注（B5，2026-11-06） ----------
 * 改之前：意见写完就交给模型，**一个字都不留**；正文一改，谁也不知道昨天的意见指哪。
 * 现在：批注存“引用原文 + 段落号 + 前后文指纹”，打开章节时按当前正文重定位 ——
 *   命中原文 → 位置更新；只有前后文对得上 → 标“这一段被改过”；
 *   都对不上 → 标红“引用的原句已改/已删”，不悄悄指到别的段。
 * 只提示、不自动改批注内容（改不改是作者的决定）。
 */
const ann = ref({ loading: false, items: [], drifted: 0, missing: 0, total: 0, msg: "" });

async function loadAnnotations() {
  ann.value = { ...ann.value, loading: true, msg: "" };
  const r = await props.api("/chapters/annotations?n=" + props.n + "&layer=" + encodeURIComponent(layer.value));
  if (r.status === 200 && r.data && r.data.ok) {
    ann.value = { loading: false, items: r.data.annotations || [], total: r.data.total || 0,
                  drifted: r.data.drifted || 0, missing: r.data.missing || 0, msg: "" };
  } else {
    ann.value = { loading: false, items: [], total: 0, drifted: 0, missing: 0,
                  msg: (r.data && r.data.error) || "读取批注失败" };
  }
}

async function saveAnnotation() {
  if (selPara.value === null) {
    emit("say", "先在左边点选一个段落，再记批注");
    return;
  }
  const note = feedback.value.trim();
  if (!note) {
    emit("say", "批注内容是空的 —— 先写一句要改什么");
    return;
  }
  const r = await props.api("/chapters/annotations", "POST",
                            { n: props.n, action: "add", para_index: selPara.value,
                              note, layer: layer.value });
  if (r.status === 200 && r.data && r.data.ok) {
    emit("say", "已记下这条批注（不交给模型，稍后可在右侧列表回看）");
    await loadAnnotations();
  } else {
    emit("say", "记批注失败：" + ((r.data && r.data.error) || ("HTTP " + r.status)));
  }
}

async function resolveAnnotation(a) {
  const r = await props.api("/chapters/annotations", "POST",
                            { n: props.n, action: "resolve", id: a.id });
  if (r.status === 200 && r.data && r.data.ok) await loadAnnotations();
  else emit("say", "标记失败：" + ((r.data && r.data.error) || ("HTTP " + r.status)));
}

/* 重新打开（2026-11-20）：采用候选后批注会按“你采纳了”自动收口（resolved_by=apply），
   但作者常在采用之后才发现这版只对了一半。重开回到未收口，接着改；
   必须真的调后端 —— 只在界面上改状态的话，刷新一次就变回去了。 */
async function reopenAnnotation(a) {
  const r = await props.api("/chapters/annotations", "POST",
                            { n: props.n, action: "reopen", id: a.id });
  if (r.status === 200 && r.data && r.data.ok) {
    emit("say", "已重新打开这条批注（回到未收口）");
    await loadAnnotations();
  } else emit("say", "重新打开失败：" + ((r.data && r.data.error) || ("HTTP " + r.status)));
}

function pickPara(p) {
  selPara.value = p.index;
  refineResult.value = null;
  // 换段落就收起上一段的历史，免得“回到这版”打在同号不同段的版本上
  histOpen.value = false;
  histConfirm.value = 0;
  histBusy.value = false;
}

/* 批注分组（2026-11-17，P1-9）：以前一条平铺，处理过的和没动的混在一起，
   “还剩几条没改”得自己数。现在未收口在前、已收口折叠在后。
   跳转用 current_index（正文改过后重定位到的段号），没有就退回原来的 para_index。 */
/* ---- 阅读态的行内标记（2026-11-25，总账 F1/F2）----
   数据用**已有的批注**，不新造一套：一条未收口的批注 = 那一段旁的一根竖条。
   为什么不标“机器判据命中”：判据需要跑一次检查才有结果，而批注是作者自己攒的、
   打开就在。等 L2 第二张面（改一句）时再把判据命中并进同一套标记。
   `pureRead` 只控制标记的显隐，正文一个字都不动。 */
const pureRead = ref(false);
const queueOpen = ref(false);   // 待改清单细栏是否展开（内联形态）
/* 展开清单要告诉审阅台一声：它会自动收起右侧依据栏（同一时刻只开一个侧栏）。
   否则 1440 下 660 的中栏再减 288，正文只剩 372（≈22 汉字/行），读不下去。 */
watch(queueOpen, (v) => emit("queue", v));

/* 选区动作带（2026-11-25）：**选中文字才浮出**，不选中就不存在 —— 零常驻高度。
   为什么不在阅读态常驻一个“写意见”框：读者多数时候只是读，常驻的输入框会把
   “读”这件事变成“准备改”。选中了才问，是这一条的全部理由。 */
const sel = ref(null);        // {para, top, left}
const selNote = ref("");
const selBusy = ref(false);
function onReadMouseUp() {
  const s = window.getSelection();
  if (!s || s.isCollapsed) { sel.value = null; return; }
  const anchor = s.anchorNode;
  const el = anchor && (anchor.nodeType === 3 ? anchor.parentElement : anchor);
  const p = el && el.closest && el.closest(".ce-read-p");
  if (!p || !p.parentElement) { sel.value = null; return; }
  const all = [...p.parentElement.querySelectorAll(".ce-read-p")];
  const rect = s.getRangeAt(0).getBoundingClientRect();
  sel.value = {
    para: all.indexOf(p),
    top: Math.min(rect.bottom + 8, window.innerHeight - 120),
    left: Math.max(12, Math.min(rect.left, window.innerWidth - 380)),
  };
  selNote.value = "";
}
function clearSel() {
  sel.value = null; selNote.value = "";
  const s = window.getSelection();
  if (s) s.removeAllRanges();
}
/* ---- 派单确认（2026-11-25）----
   作者定：**一次调用改多段**（“否则成本会增加三五倍”）。
   所以确认页要把“几段、多少字、占本章多少、估多少 token、什么风险”一次说清。 */
const dispatch = ref(null);
/* 派单候选（2026-11-25）：外部（CLI / DSH / 将来的后端）跑完一次多段改写后，
   把结果写进 `data/state/dispatch/chNN.json`；这里读出来逐条采用。
   采用 = 调 `/chapters/dispatch apply` → 走 save_paragraph_text（与手改同一路径）。 */
const dsp = ref({ exists: false, items: [] });
async function loadDispatch() {
  try {
    const r = await props.api("/chapters/dispatch?n=" + props.n);
    dsp.value = (r.status === 200 && r.data && r.data.exists)
      ? r.data : { exists: false, items: [] };
  } catch (e) {
    dsp.value = { exists: false, items: [] };
  }
}
async function adoptCand(it) {
  const r = await props.api("/chapters/dispatch", "POST",
    { n: props.n, action: "apply", id: it.id });
  if (r.status === 200 && r.data && r.data.ok) {
    emit("say", r.data.message || "已采用");
    await loadDispatch();
    await loadContent();       // 正文按盘上回读
    await loadAnnotations();
  } else {
    emit("say", "采用失败：" + ((r.data && r.data.error) || ("HTTP " + r.status)));
  }
}
async function rejectCand(it) {
  const r = await props.api("/chapters/dispatch", "POST",
    { n: props.n, action: "reject", id: it.id });
  if (r.status === 200 && r.data && r.data.ok) {
    emit("say", r.data.message || "已驳回");
    await loadDispatch();
  } else {
    emit("say", "驳回失败：" + ((r.data && r.data.error) || ("HTTP " + r.status)));
  }
}
const layerLabel = computed(() => LAYER_LABEL[layer.value] || layer.value);
const dispatchItems = computed(() => annOpen.value
  .filter((a) => a.status !== "missing")
  .map((a) => ({
    id: a.id,
    note: a.note,
    para: (a.current_index !== undefined && a.current_index !== null)
      ? a.current_index : a.para_index,
    quoteChars: (a.quote || "").replace(/\s/g, "").length,
  }))
  .sort((x, y) => x.para - y.para));
const dispatchChars = computed(() => dispatchItems.value.reduce((s2, it) => s2 + it.quoteChars, 0));
const chapterChars = computed(() => (layers.value[layer.value] || {}).words || 0);
const pct = computed(() => {
  if (!chapterChars.value) return "—";
  return Math.round((dispatchChars.value / chapterChars.value) * 100) + "%";
});
// 粗算口径（写进确认页，别让人以为这是精确值）：中文按 1 字≈1 token，
// 加固定提示词约 1500 token；输出按原文 1.15 倍（整段重写通常略长）。
const estIn = computed(() => dispatchChars.value +
  dispatchItems.value.reduce((s2, it) => s2 + (it.note || "").length, 0) + 1500);
const estOut = computed(() => Math.round(dispatchChars.value * 1.15));
function openDispatch() {
  if (!dispatchItems.value.length) { emit("say", "清单是空的，没有可派单的段落"); return; }
  dispatch.value = true;
}
function buildTaskBook() {
  const lines = [
    "# 派单任务书 · 第 " + props.n + " 章（" + layerLabel.value + "）",
    "",
    "一次调用改以下 " + dispatchItems.value.length + " 段，其余段落一个字都不许动。",
    "每段按整段重写处理；段数、顺序、章节标题保持不变。",
    "",
  ];
  for (const it of dispatchItems.value) {
    lines.push("## 第 " + (it.para + 1) + " 段（" + it.quoteChars + " 字）");
    lines.push("意见：" + it.note);
    lines.push("");
  }
  lines.push("产出：改后的完整段落文本，按上面的顺序，用“=== 第N段 ===”分隔。");
  return lines.join("\n");
}
async function copyTaskBook() {
  try {
    await navigator.clipboard.writeText(buildTaskBook());
    emit("say", "任务书已复制（" + dispatchItems.value.length + " 段，1 次调用）");
  } catch (e) {
    emit("say", "复制失败：" + (e.message || e));
  }
}

async function addSelNote() {
  const note = selNote.value.trim();
  if (!note || !sel.value) { emit("say", "先写一句要改什么"); return; }
  selBusy.value = true;
  const r = await props.api("/chapters/annotations", "POST",
    { n: props.n, action: "add", para_index: sel.value.para, note, layer: layer.value });
  selBusy.value = false;
  if (r.status === 200 && r.data && r.data.ok) {
    emit("say", "已记进待改清单（第 " + (sel.value.para + 1) + " 段）");
    clearSel();
    await loadAnnotations();
    queueOpen.value = true;   // 记完顺手把清单展开，让人看见它确实进去了
  } else {
    emit("say", "记失败：" + ((r.data && r.data.error) || ("HTTP " + r.status)));
  }
}
const markOpen = ref(-1);
/* 行内标记 = 批注 + 机器判据命中（2026-11-29，总账 F2 收口）。
   两类的定位都归结到“段号”这一个坐标上，但**来源与颜色必须能分辨**：
     - 批注（作者自己攒的）：琥珀色竖条，可展开、可“标为已处理”
     - 判据命中（机器算的）：青色短条，只说明“这里被哪条规则点名”，
       是否算问题、要不要改，由作者定（判据只提示不给结论）
   判据的数据来自 `GET /judge/inline_marks`（按**当前层**跑规则），
   段号已由后端换算成 0 起，与阅读态数组下标同源。 */
const judgeMarks = ref({});     // {段号: [命中项]}
const judgeMarksInfo = ref({ loading: false, ready: true, reason: "", layer: "" });

async function loadJudgeMarks() {
  judgeMarksInfo.value = { loading: true, ready: true, reason: "", layer: "" };
  const r = await props.api(
    "/judge/inline_marks?n=" + props.n + "&layer=" + encodeURIComponent(layer.value));
  if (r.status === 200 && r.data && r.data.ok) {
    const grouped = {};
    for (const m of r.data.marks || []) {
      const i = m.para_index;
      if (typeof i !== "number" || i < 0) continue;
      (grouped[i] = grouped[i] || []).push(m);
    }
    judgeMarks.value = grouped;
    judgeMarksInfo.value = {
      loading: false,
      ready: r.data.ready !== false,
      reason: r.data.reason || "",
      layer: r.data.layer || layer.value,
    };
  } else {
    // 取不到判据 ≠ 没有命中。如实说“这条链没通”，不静默当成零命中。
    judgeMarks.value = {};
    judgeMarksInfo.value = {
      loading: false, ready: false,
      reason: (r.data && r.data.error) || ("HTTP " + r.status), layer: "",
    };
  }
}

const marks = computed(() => {
  const out = {};
  for (const a of annOpen.value) {
    if (a.status === "missing") continue;          // 找不到原句的不往正文上贴
    const i = (a.current_index !== undefined && a.current_index !== null)
      ? a.current_index : a.para_index;
    if (i === undefined || i === null || i < 0) continue;
    (out[i] = out[i] || []).push({ kind: "ann", item: a });
  }
  for (const k of Object.keys(judgeMarks.value)) {
    const i = Number(k);
    for (const m of judgeMarks.value[k]) {
      (out[i] = out[i] || []).push({ kind: "judge", item: m });
    }
  }
  return out;
});
/** 这一段有哪几类标记（决定竖条颜色与展开内容） */
function markKinds(list) {
  if (!list || !list.length) return "";
  const hasAnn = list.some((x) => x.kind === "ann");
  const hasJudge = list.some((x) => x.kind === "judge");
  if (hasAnn && hasJudge) return "both";
  return hasAnn ? "ann" : "judge";
}
/** 竖条悬停说明：用中文说清“几条批注 / 几条判据”，不说字段名 */
function markTitle(list) {
  const na = (list || []).filter((x) => x.kind === "ann").length;
  const nj = (list || []).filter((x) => x.kind === "judge").length;
  const parts = [];
  if (na) parts.push(na + " 条批注");
  if (nj) parts.push(nj + " 条机器检查标出的地方");
  return parts.join("，") + "，点开看";
}
watch([() => mode.value, () => props.n], () => {
  markOpen.value = -1;
  if (mode.value === "read") loadJudgeMarks();
});
watch(layer, () => {
  if (mode.value === "read") loadJudgeMarks();
});

const annOpen = computed(() => ann.value.items.filter((a) => a.status !== "resolved"));
const annDone = computed(() => ann.value.items.filter((a) => a.status === "resolved"));
const annDoneOpen = ref(false);
const annGroups = computed(() => [
  { key: "open", title: "未收口", items: annOpen.value },
  { key: "done", title: "已收口", items: annDone.value },
]);
async function jumpToAnnotation(a) {
  if (!a) return;
  if (a.status === "missing") {
    emit("say", "这条批注引用的原句已经找不到（正文改过），没法跳过去");
    return;
  }
  const pi = a.current_index !== undefined && a.current_index !== null
    ? Number(a.current_index) : Number(a.para_index);
  if (Number.isNaN(pi) || pi < 0) return;
  if (mode.value !== "batch") {
    await switchMode("batch");
    if (mode.value !== "batch") return;      // 当前层不能批注时 switchMode 已经说明原因
  }
  const hit = (paras.value || []).find((p) => p.index === pi);
  if (!hit) {
    emit("say", "第 " + (pi + 1) + " 段现在找不到了（段落数变过），批注位置可能已失效");
    return;
  }
  pickPara(hit);
  emit("say", "已跳到第 " + (pi + 1) + " 段");
}

/* 改一段：候选 → 采用（2026-11-08，P1-5）。
   以前模型改完直接写盘，作者只能事后去历史里退回。现在改成“只算不落”：
   候选进 para_pending.json（self 模式是外部写的草稿），看着改前/改后点采用才写。 */
const cand = ref(null);        // {exists, rec:{...}, candidates:[{cid,after,feedback,at,context}]}
/* 多候选（2026-11-13，L2）：点一次出一条，最多留 3 条并排比。
 * 刻意**不**在提交时一次要两条 —— 那等于每次点击翻倍花钱（成本口径见账本）。
 * `rec` 仍是最新那条（老界面/老调用方照旧），`candidates` 给选择器用。 */
const candList = computed(() => {
  const c = cand.value;
  return c && Array.isArray(c.candidates) ? c.candidates : [];
});
const pickCid = ref("");
const activeCid = computed(() => pickCid.value
  || ((cand.value && cand.value.rec && cand.value.rec.cid) || ""));
const activeRec = computed(() => {
  const r = (cand.value && cand.value.rec) || null;
  if (!r) return null;
  const hit = candList.value.find((c) => c.cid === pickCid.value);
  if (!hit) return r;
  // 改前永远是这一段的原文（没采用就没人动过它），换的只是"改后"
  return Object.assign({}, r, {
    cid: hit.cid,
    after: hit.after || r.after,
    feedback: hit.feedback || r.feedback,
    intent: hit.intent !== undefined && hit.intent !== null ? hit.intent : (r.intent || ""),
    variant: hit.variant || r.variant,
    context: (hit.context && hit.context.length) ? hit.context : r.context,
  });
});
/* 上下文 chiclets 的取值（2026-11-13）：带了的标签单列，没带的加“没带”前缀灰掉，
   “这次没带”那条只当后缀说明 —— 混在一起会读成“设定集/这次没带”是一件事。 */
const ctxItems = computed(() => ((activeRec.value && activeRec.value.context) || []));
const ctxOn = computed(() => ctxItems.value.filter((c) => c.ok !== false && c.key !== "not_included"));
const ctxOff = computed(() => ctxItems.value.filter((c) => c.ok === false));
const ctxNote = computed(() => ((ctxItems.value.find((c) => c.key === "not_included") || {}).note) || "");
/* 候选的字符级差异（2026-11-13，L2 补齐）：以前两栏并排全文，看不出改了哪几个字 —
 * 作者要的是“扫一眼就知道动过什么”。复用 diff.js 的 charDiff（大纲精修用的是同一份实现）。 */
const candDiff = computed(() => {
  const rec = activeRec.value || {};
  const b = rec.before || "", a = rec.after || "";
  if (!b || !a) return { before: [], after: [] };
  const ops = charDiff(b, a);
  return {
    before: ops.filter((o) => o.op !== "add").map((o) => ({ text: o.text, del: o.op === "del" })),
    after: ops.filter((o) => o.op !== "del").map((o) => ({ text: o.text, ins: o.op === "add" })),
  };
});
const candBusy = ref(false);
/* 冲突（2026-11-15，Papilot ⑧）：候选生成之后这一段被改过 → 不覆盖，
   把“现在的正文 / 候选基于的正文 / 候选”摊给作者，由他决定覆盖还是重出。
   后端 `/chapters/paragraph/apply` 此时回 409 + conflict。 */
const conflict = ref(null);
async function loadCandidate() {
  if (selPara.value === null) { cand.value = null; pickCid.value = ""; return; }
  try {
    const r = await props.api("/chapters/paragraph/pending?chapter=" + props.n
                              + "&index=" + selPara.value);
    cand.value = (r.status === 200 && r.data && r.data.exists) ? r.data : null;
    // 刚点出来的那条就是最新条 → 默认选中它；换段/换章时也靠这行归零
    pickCid.value = "";
  } catch (e) { cand.value = null; pickCid.value = ""; }
}
async function applyCandidate(force = false) {
  // 段号以候选记录为准（selPara 可能已被 loadContent 清空 —— 旧写法会静默 return，
  // 表现就是“点了采用没反应”）。
  const pi = (cand.value && cand.value.rec && typeof cand.value.rec.index === "number")
    ? cand.value.rec.index : selPara.value;
  if (pi === null || pi === undefined) return;
  candBusy.value = true;
  conflict.value = null;
  try {
    const r = await props.api("/chapters/paragraph/apply", "POST",
                              { chapter: props.n, paragraph_index: pi,
                                confirm: true, cid: activeCid.value || null,
                                force: force === true });
    if (r.status === 409 && r.data && r.data.conflict) {
      // 冲突：**不覆盖**，把证据摊开让作者选。这一步不能自动重试，
      // 重试就等于默默把作者刚写的正文换掉。
      conflict.value = r.data.conflict;
      emit("say", "这一段在你出候选之后变过 —— 没有覆盖。看一眼再决定");
      return;
    }
    if (r.status === 200 && r.data && r.data.ok) {
      // 采用之后系统会按原批注重算那一个指标（2026-11-17）：达标自动收口，不达标明说仍越线。
      // 这里必须把结论说出来 —— 否则“还要不要再改”又回到靠作者猜。
      const rc = r.data.recheck || null;
      const st = r.data.settled || null;
      if (rc && rc.error) emit("say", "已采用这一段，但重算没跑成：" + rc.error);
      else if (rc && rc.resolved === true) emit("say", "已采用这一段 · " + rc.evidence);
      else if (rc && rc.resolved === false) emit("say", "已采用这一段 · " + rc.evidence + "（这条批注仍未收口）");
      // 手写批注（2026-11-20）：改完不再停在“已出候选，待采用”等作者手点 ——
      // 依据是“你采用了这一版”，不是系统判了好坏，所以文案里把依据说出来。
      else if (st && st.error) emit("say", "已采用这一段，但批注收口没跑成：" + st.error);
      else if (st && st.resolved) emit("say", "已采用这一段 · " + st.evidence);
      else emit("say", "已采用这一段（旧版进了段落历史，可回退）");
      cand.value = null;
      conflict.value = null;
      await loadWriteLog();
      await loadContent();
      await loadLayersQuiet();
      if (mode.value === "batch") await loadParas();
      emit("saved", props.n);
    } else {
      emit("say", "采用失败：" + ((r.data && (r.data.error || r.data.message)) || r.status));
    }
  } finally { candBusy.value = false; }
}
/** 冲突时“按现在的正文重新出候选”：带着原来那条意见重跑一次（花一次调用，作者自己点的）。 */
async function regenAfterConflict() {
  const rec = (cand.value && cand.value.rec) || {};
  const pi = typeof rec.index === "number" ? rec.index : selPara.value;
  const fb = String(rec.feedback || feedback.value || "").trim();
  conflict.value = null;
  if (pi === null || pi === undefined) return;
  if (!fb) { emit("say", "这条候选没记下当时的意见，请在意见框写一句再改"); return; }
  await submitRefine({ para_index: pi, feedback: fb });
}

async function dropCandidate() {
  const pi = (cand.value && cand.value.rec && typeof cand.value.rec.index === "number")
    ? cand.value.rec.index : selPara.value;
  if (pi === null || pi === undefined) return;
  candBusy.value = true;
  try {
    // 只丢当前选中的那一条（多候选下“放弃”不该把别的候选一起清掉）
    const r = await props.api("/chapters/paragraph/drop", "POST",
                              { chapter: props.n, paragraph_index: pi,
                                cid: activeCid.value || null });
    emit("say", r.status === 200 ? "已放弃这条候选（正文一个字没动）" : "放弃失败");
    pickCid.value = "";
    await loadCandidate();          // 按盘上重读：剩下的候选还在不在，以文件为准
  } finally { candBusy.value = false; }
}

/* 回到上一版（2026-11-11，0.9.1“让界面不撒谎”）。
   候选卡上那句“旧版进段落历史，可回退”此前只兑现了一半：历史确实在存，
   但回退按钮住在“精修”页签 —— 承诺与入口分居两屏，改一句话最后还是得换页签。
   这里就地读同一份历史、就地回退：复用 GET /chapters/paragraph/history
   与已有的 POST /chapters/paragraph/restore，**不新建端点、不新建页面**。
   回退语义按后端实现：恢复到那条历史记录的“改前”版本，且当前这段会先存成
   一条新历史（回退本身也能退）。 */
const paraHist = ref([]);
const histOpen = ref(false);
const histBusy = ref(false);
const histConfirm = ref(0);        // 两步确认：第一次点只问，第二次才动手

function cut(s, n) {
  const t = String(s || "").replace(/\s+/g, " ").trim();
  return t.length > n ? t.slice(0, n) + "…" : t;
}

async function toggleParaHistory() {
  if (selPara.value === null) { emit("say", "先点选一个段落"); return; }
  if (histOpen.value) { histOpen.value = false; return; }
  histBusy.value = true;
  try {
    const r = await props.api("/chapters/paragraph/history?n=" + props.n + "&p=" + selPara.value);
    if (r.status === 200 && r.data && r.data.ok) {
      paraHist.value = r.data.history || [];
      histOpen.value = true;
      if (!paraHist.value.length) emit("say", "这一段还没有历史版本 —— 采用过或回退过才会留下");
    } else {
      emit("say", "读历史失败：" + ((r.data && r.data.error) || ("HTTP " + r.status)));
    }
  } catch (e) {
    emit("say", "读历史出错：" + (e && e.message ? e.message : e));
  } finally {
    histBusy.value = false;
  }
}

async function restorePara(h) {
  if (histConfirm.value !== h.id) {
    histConfirm.value = h.id;
    emit("say", "再点一次就回到 h" + h.id + " 的改前版本（当前这段会先存成一条新历史，回退本身也能退）");
    return;
  }
  histConfirm.value = 0;
  histBusy.value = true;
  try {
    const r = await props.api("/chapters/paragraph/restore", "POST", {
      chapter: props.n, paragraph_index: selPara.value, history_id: h.id,
    });
    if (r.status === 200 && r.data && r.data.ok) {
      emit("say", "已回到 h" + h.id + " 的改前版本（当前这段已先存为一条新历史）");
      cand.value = null;
      histOpen.value = false;
      await loadContent();
      await loadLayersQuiet();
      if (mode.value === "batch") await loadParas();
      emit("saved", props.n);
    } else {
      emit("say", "回退失败：" + ((r.data && (r.data.message || r.data.error)) || ("HTTP " + r.status)));
    }
  } finally {
    histBusy.value = false;
  }
}

async function submitRefine(override = null) {
  if (refining.value) return;
  /* 批注驱动改稿（2026-11-14，P0-2）：`override` 从批注列表进来时带段落号与批注内容，
     不去动作者手写的意见框（那条批注本来就该原样交给模型）。
     ⚠️ 2026-11-15 修：这个参数原来**没有声明**（`async function submitRefine()` 里直接读
     `override`）→ 点“改这一处”当场 `ReferenceError: override is not defined`，
     一个请求都发不出去。而单测只覆盖后端，看不出界面这一层 —— 补视觉验收时才暴露。 */
  const src = override || {};
  const pi = src.para_index !== undefined && src.para_index !== null
    ? Number(src.para_index) : selPara.value;
  const fb = String(src.feedback !== undefined ? src.feedback : feedback.value || "").trim();
  const annId = src.annotation_id || "";
  if (pi === null || pi === undefined || Number.isNaN(pi)) {
    emit("say", "先在左边点选一个段落");
    return;
  }
  if (!fb) {
    emit("say", "请写清楚这一段要怎么改（批注会原样交给模型）");
    return;
  }
  refining.value = true;
  refineElapsed.value = 0;
  refineResult.value = null;
  if (dirty.value) emit("say", "提示：正文有未保存改动，模型改的是盘上那一版");
  clearInterval(refineTimer);
  refineTimer = setInterval(() => { refineElapsed.value += 1; }, 1000);
  try {
    const r = await props.api("/chapters/paragraph/preview", "POST", {
      chapter: props.n,
      paragraph_index: pi,
      feedback: fb,
      annotation_id: annId,
    });
    if (r.status !== 202) {
      err.value = (r.data && r.data.error) || ("提交失败 HTTP " + r.status);
      return;
    }
    if (r.data && r.data.mode === "self") {
      emit("say", "已出这一段的任务书（不调用模型）：" + (r.data.task || "")
        + " —— 外部写到 " + (r.data.draft || "") + "，写完回这里点“看候选”。");
      await loadCandidate();
      return;
    }
    const jid = r.data.job_id;
    emit("say", "已提交段落重写（任务号 " + jid + "）—— 只改第 " + (selPara.value + 1) + " 段");
    let polls = 0;
    await new Promise((resolve) => {
      const poll = setInterval(async () => {
        polls += 1;
        if (polls > 600) {
          clearInterval(poll);
          err.value = "段落重写等待超时（10 分钟），请查看日志";
          resolve();
          return;
        }
        let j;
        try {
          j = await props.api("/jobs/" + jid);
        } catch (e) { return; }
        if (!j || j.status !== 200 || (j.data && j.data.state === "running")) return;
        clearInterval(poll);
        const st = j.data && j.data.state;
        if (st === "ok") {
          await loadCandidate();
          if (!cand.value) {
            err.value = "候选没生成（详情看日志）";
          } else {
            refineResult.value = j.data.result || { ok: true };
            feedback.value = "";
          }
        } else {
          err.value = "段落重写失败：" + ((j.data && j.data.result) || "未知错误");
        }
        resolve();
      }, 1500);
    });
    await loadContent();
    await loadLayersQuiet();
    if (mode.value === "batch") await loadParas();
    // loadContent 会清空选中段落；但这一段刚改完，选中态要留在原地 ——
    // 否则候选卡上“采用/放弃”点了没反应（selPara 为 null，applyCandidate 第一行就 return）。
    if (cand.value) { selPara.value = pi; await loadCandidate(); }
  } catch (e) {
    err.value = "提交出错：" + (e && e.message ? e.message : e);
  } finally {
    clearInterval(refineTimer);
    refineTimer = null;
    refining.value = false;
  }
}

async function refineFromAnnotation(a) {
  if (!a || a.status === "missing") {
    emit("say", "这条批注引用的原句已经找不到了，先重新选一段再记一次");
    return;
  }
  const pi = a.current_index !== undefined && a.current_index !== null
    ? a.current_index : a.para_index;
  selPara.value = Number(pi);
  emit("say", "按这条批注改第 " + (Number(pi) + 1) + " 段：一次调用出 3 条候选");
  await submitRefine({ para_index: pi, feedback: a.note, annotation_id: a.id });
}

async function switchMode(m) {
  if (m === "batch" && !canBatch.value) {
    emit("say", "批注只对“当前层”" + (currentLayer.value ? "（" + LAYER_LABEL[currentLayer.value] + "）" : "")
      + "开放 —— 不同层的段落数不一样，改错层会改错段");
    return;
  }
  mode.value = m;
  // 批注框住在侧栏里 —— 批注态强制展开，否则“收起侧栏”会把它一起收掉，等于没入口。
  if (m === "batch") { sideOpen.value = true; await loadParas(); }
  if (m === "read") {
    // 阅读态默认让正文吃满（这是用户抱怨 27 字/行的那一屏）；用户自己开过就不动他。
    if (!sideTouched.value) sideOpen.value = false;
    await loadSettingCards();
  }
}

function tryClose() {
  if (dirty.value && !window.confirm("正文有未保存的改动，确定关闭？")) return;
  if (refining.value) {
    emit("say", "段落重写还在跑，完成后再关闭（或去看日志）");
    return;
  }
  emit("close");
}

function onKey(e) {
  if ((e.ctrlKey || e.metaKey) && (e.key === "s" || e.key === "S")) {
    e.preventDefault();
    save();
  }
}

watch(mode, () => { nextTick(() => { if (areaRef.value) areaRef.value.focus(); }); });
// 外部写盘（问题总账第 7 条）：历史回退 / 整章重写 / 别处改稿 → 父组件 +1 epoch。
// 有未保存改动时**不覆盖**，只在告知栏里说清（静默覆盖 = 作者的字凭空消失）。
watch(() => props.epoch, async (nv, ov) => {
  if (nv === ov) return;
  const ok = await reloadFromDisk();
  if (ok) emit("say", "盘上这一章变了，已按最新内容重新读取");
});
// 审阅台里左右栏切换章号 → 同一实例换内容（不重建组件，避免遮罩闪一下）
watch(() => props.n, async (nv, ov) => {
  if (nv === ov) return;
  if (dirty.value && !window.confirm("当前改动尚未保存，切换章节会丢弃。继续？")) return;
  layer.value = "";
  refineResult.value = null;
  selPara.value = null;
  feedback.value = "";
  cardSel.value = "";
  await loadLayers();
});

onMounted(async () => {
  window.addEventListener("keydown", onKey);
  await loadLayers();
  await loadWriteLog();
  await loadDispatch();
  nextTick(() => { if (areaRef.value) areaRef.value.focus(); });
});
onUnmounted(() => {
  window.removeEventListener("keydown", onKey);
  clearInterval(refineTimer);
});
</script>

<template>
  <div :class="embedded ? 'ce-embed' : 'drawer-mask'"
       @click.self="embedded ? null : tryClose()">
    <div :class="embedded ? 'ce ce-embedded' : 'drawer drawer-xwide ce'">
      <div class="drawer-head">
        <!-- 两行是显式的（2026-11-25）：原来靠 flex-wrap 自动折，结果“编辑”被挤到第一行末尾、
             “阅读 / 段落批注”掉到第二行开头 —— 同一组模式按钮被拆在两行，
             看着像两组不同的东西。现在信息一行、动作一行，谁来都不换位。 -->
        <div class="ce-head-info">
        <b>第 {{ n }} 章</b>
        <span class="ce-layer-pills">
          <button v-for="l in ['raw', 'checked', 'refined']" :key="l"
                  class="mini ce-pill"
                  :class="{ on: layer === l, ghost: !(layers[l] && layers[l].exists) }"
                  :disabled="!(layers[l] && layers[l].exists)"
                  :title="(layers[l] && layers[l].exists) ? LAYER_HINT[l] : ('没有' + LAYER_LABEL[l])"
                  @click="switchLayer(l)">
            {{ LAYER_LABEL[l] }}
            <span v-if="layers[l] && layers[l].exists" class="ce-pill-n">{{ layers[l].words }}字</span>
          </button>
        </span>
        <span class="ce-wordbadge" :class="wordBadge.cls">{{ wordBadge.text }}</span>
        <span v-if="dirty" class="ce-dirty">未保存</span>
        </div>
        <div class="ce-head-acts">
        <!-- C3（2026-11-07）：跑完流水线/重写后，之前挂在这段上的批注会失效或漂移。
             以前这件事**只有点进“段落批注”才知道**，等于没告知；这里在标题行直接点名。 -->
        <button v-if="ann.missing" class="mini ce-ann-alert"
                :title="'正文被重写过，' + ann.missing + ' 条批注引用的原句已经找不到；点一下看是哪几条'"
                @click="switchMode('batch')">{{ ann.missing }} 条批注已失效</button>
        <button v-else-if="ann.drifted" class="mini ce-ann-alert warn"
                :title="ann.drifted + ' 条批注的位置变了（正文改过），点一下看是哪几条'"
                @click="switchMode('batch')">{{ ann.drifted }} 条批注位置变了</button>
        <!-- 选中态要有两种证据（2026-11-08，0.9.1 验收第 14 条）：样式（.mini.on 实心强调色）
             + aria-pressed。此前只剩 :hover 的一点色差，作者点四次也不知道选没选中。 -->
        <button class="btn" :disabled="refining" :class="{ 'btn-on': mode === 'edit' }"
                :aria-pressed="mode === 'edit'" @click="switchMode('edit')">编辑</button>
        <!-- 阅读模式（2026-11-05）：只读正文 + 设定名高亮，点名字看卡。
             单开一个模式而不是把 textarea 换成富文本：输入法/撤销不能牺牲。 -->
        <button class="btn" :disabled="refining" :class="{ 'btn-on': mode === 'read' }"
                :aria-pressed="mode === 'read'"
                :title="'只读正文，设定名可点（' + (settingLoad.count || 0) + ' 张卡）'"
                @click="switchMode('read')">阅读</button>
        <button class="btn" :disabled="refining" :class="{ 'btn-on': mode === 'batch' }"
                :aria-pressed="mode === 'batch'"
                :title="canBatch ? '按段落挑选并提意见，让模型只重写这一段' : '批注只在当前层开放'"
                @click="switchMode('batch')">段落批注</button>
        <span class="spacer"></span>
        <!-- 纯净阅读（总账 F1）：一键关掉全部行内标记，正文与成稿完全一致。
             只在阅读态出现 —— 编辑态的标记是“要改的东西”，不该被藏。 -->
        <button v-if="mode === 'read'" class="btn" :class="{ 'btn-on': pureRead }"
                :aria-pressed="pureRead"
                :title="pureRead ? '现在没有任何标记（复制出去的也是干净正文）' : '关掉全部行内标记，只看正文'"
                @click="pureRead = !pureRead">{{ pureRead ? "显示标记" : "纯净阅读" }}</button>
        <!-- 侧栏开关（B7）：内联时默认收起，正文优先；点名字看卡会自动展开它。
             批注态禁用 —— 批注框在侧栏里，收起它等于把唯一入口收没了。 -->
        <button v-if="embedded && mode !== 'edit'" class="btn" :class="{ 'btn-on': sideOpen }"
                :disabled="mode === 'batch'"
                :title="mode === 'batch' ? '批注框在侧栏里，这一态不能收'
                       : (sideOpen ? '收起侧栏，正文更宽' : '展开侧栏（设定卡 / 这一层 / 段落批注框）')"
                @click="toggleSide">{{ sideOpen ? "收起侧栏" : "侧栏" }}</button>
        <button class="btn btn-primary" :disabled="!dirty || busy" @click="save">
          {{ busy ? "保存中…" : "保存" }}
        </button>
        <button class="btn" :disabled="busy" @click="loadContent">重新加载</button>
        <button v-if="!embedded" class="btn btn-ghost" @click="tryClose">关闭</button>
        </div>
      </div>

      <!-- 派单确认（2026-11-25）：覆盖层，用完即走。
           为什么要有这一步：一次调用改多段，改坏了是**整批**重来，
           所以下单前必须看见“改哪些、影响多大、大约花多少”。 -->
      <div v-if="dispatch" class="ce-dispatch-mask" @click.self="dispatch = null">
        <div class="ce-dispatch">
          <div class="ce-dispatch-head">
            <b>派单确认 · 第 {{ n }} 章 {{ layerLabel }}</b>
            <span class="spacer"></span>
            <button class="btn btn-ghost" @click="dispatch = null">取消</button>
          </div>
          <div class="ce-dispatch-body">
            <div class="ce-dispatch-sect">
              <div class="ce-dispatch-k">要改 {{ dispatchItems.length }} 段</div>
              <div v-for="it in dispatchItems" :key="it.id" class="ce-dispatch-row">
                <span class="ce-dispatch-no">第 {{ it.para + 1 }} 段 · {{ it.quoteChars }} 字</span>
                <span class="ce-dispatch-note">{{ it.note }}</span>
              </div>
            </div>

            <div class="ce-dispatch-sect">
              <div class="ce-dispatch-k">影响面</div>
              <div class="ce-dispatch-line">
                涉及原文字数 <b>{{ dispatchChars }}</b>，占本章 {{ chapterChars }} 字的
                <b>{{ pct }}</b>；其余段落不动。
              </div>
              <div class="ce-dispatch-line">
                每段按“整段重写”处理（不是逐句替换）——段内措辞可能整体变，
                段数、顺序、章节标题不变。
              </div>
            </div>

            <div class="ce-dispatch-sect">
              <div class="ce-dispatch-k">成本与调用</div>
              <div class="ce-dispatch-line">
                模型调用 <b>1 次</b>（多段合并成一次）；
                估算 token：输入 <b>{{ estIn }}</b> · 输出 <b>{{ estOut }}</b> 左右（±30%）。
              </div>
              <div class="ce-dispatch-line">
                估算方式：中文按 1 字 ≈ 1 token 粗算，含固定提示词约 1500 token；
                实际以模型返回的 usage 为准。
              </div>
            </div>

            <div class="ce-dispatch-sect">
              <div class="ce-dispatch-k">风险</div>
              <div class="ce-dispatch-line">
                · 一次改多段，某一段跑偏会让整批结果都要重看；<br />
                · 改稿先落候选（沙盒），不直接覆盖正文 —— 你逐条采用才写回；<br />
                · 动手前建议先存快照（有改动时顶部会提示）。
              </div>
            </div>
          </div>
          <div class="ce-dispatch-foot">
            <span class="ce-dispatch-warn">执行接口还没接（总账 F7）。现在能先拿走任务书，用 CLI / DSH 跑同一份。</span>
            <button class="btn" @click="copyTaskBook">复制任务书</button>
            <button class="btn btn-primary" disabled title="这一步还没接上，见总账 F7">派单执行（未接）</button>
          </div>
        </div>
      </div>

      <div v-if="sel" class="ce-selbar" :style="{ top: sel.top + 'px', left: sel.left + 'px' }">
        <span class="ce-selbar-no">第 {{ sel.para + 1 }} 段</span>
        <input v-model="selNote" class="ce-selbar-in" placeholder="这段要改什么？回车记下"
               @keyup.enter="addSelNote" />
        <button class="btn btn-primary" :disabled="selBusy" @click="addSelNote">记下</button>
        <button class="btn btn-ghost" title="关掉" @click="clearSel">×</button>
      </div>

      <div v-if="loading" class="ce-empty">读取中…</div>
      <div v-else-if="err" class="ce-err">{{ err }}</div>

      <div v-else class="ce-body">
        <!-- 左：正文编辑 / 段落挑选 -->
        <div class="ce-main">
          <div v-if="mode === 'edit'" class="ce-edit-wrap">
            <textarea ref="areaRef" v-model="text" class="ce-textarea" spellcheck="false"
                      placeholder="正文（Ctrl+S 保存）。缺“## 第N章”会自动补。"></textarea>
          </div>
          <div v-else-if="mode === 'read'" class="ce-read" :class="{ 'ce-pure': pureRead }"
               @mouseup="onReadMouseUp" @scroll="clearSel">
            <div v-if="settingLoad.loading" class="meta">读取设定集…</div>
            <div v-else-if="settingLoad.error" class="meta">{{ settingLoad.error }}</div>
            <div v-else-if="!settingLoad.count" class="meta">
              设定集里没有可高亮的条目（角色 / 物品 / 地点 / 势力都为空）。
            </div>
            <div v-else class="meta ce-read-hint">
              点文中的名字看设定卡（共 {{ settingLoad.count }} 个可点名，含别名）。
            </div>
            <!-- 判据那条链断了要说出来（2026-11-29）：取不到 ≠ 没有命中。
                 闷着不显示，作者会以为“这段机器看了，没问题”。 -->
            <div v-if="!judgeMarksInfo.ready" class="meta ce-mark-warn">
              这次的机器检查没跑起来（{{ judgeMarksInfo.reason }}）—— 下面只有你自己的批注，
              不代表这段没问题。
            </div>
            <!-- 行内标记（2026-11-25，总账 F1/F2）：
                 段旁的竖条**绝对定位**，只占左边距，不参与行内排版 ——
                 标记出现/消失时，行高与行宽一个像素都不变（F2 验收线）。
                 点竖条才展开那条批注；关掉全部标记就是“纯净阅读”（F1）。 -->
            <template v-for="(p, i) in readParas" :key="i">
              <p class="ce-read-p"
                 :class="{ 'ce-read-h': p.head, 'ce-has-mark': marks[i] && !p.head }">
                <span v-if="marks[i] && !p.head" class="ce-mark-dot"
                      :class="'mk-' + markKinds(marks[i])"
                      :title="markTitle(marks[i])"
                      @click="markOpen = markOpen === i ? -1 : i"></span>
                <template v-for="(sg, j) in segments(p.t)" :key="j">
                  <span v-if="sg.hit" class="ce-name" :title="'看设定卡：' + sg.t" @click="pickName(sg.t)">{{ sg.t }}</span>
                  <template v-else>{{ sg.t }}</template>
                </template>
              </p>
              <!-- 展开内容分两组，来源可分辨：作者批注（可标已处理）在上，
                   机器判据命中（只说明、不代你决定）在下。 -->
              <div v-if="marks[i] && markOpen === i" class="ce-mark-note">
                <div v-for="w in marks[i].filter((x) => x.kind === 'ann')" :key="'a-' + w.item.id"
                     class="ce-mark-item">
                  <span class="ce-mark-para">第 {{ i + 1 }} 段</span>
                  <span class="ce-mark-text">{{ w.item.note }}</span>
                  <button class="btn btn-ghost ce-mark-act"
                          title="标为已处理（正文一个字不动）"
                          @click="resolveAnnotation(w.item)">标为已处理</button>
                </div>
                <div v-for="w in marks[i].filter((x) => x.kind === 'judge')"
                     :key="'j-' + w.item.rule_id + '-' + w.item.sentence"
                     class="ce-mark-item ce-mark-judge">
                  <span class="ce-mark-para">第 {{ i + 1 }} 段</span>
                  <span class="ce-mark-rule">{{ w.item.rule_name }}</span>
                  <span class="ce-mark-text">{{ w.item.why || w.item.sentence }}</span>
                </div>
                <div v-if="marks[i].some((x) => x.kind === 'judge')" class="ce-mark-foot">
                  机器只标出位置，算不算问题由你定；要改它就切到上一层按段提意见。
                </div>
              </div>
            </template>
          </div>
          <div v-else class="ce-paras">
            <div v-if="parasLoading" class="meta">读取段落…</div>
            <div v-else-if="!paras.length" class="meta">这一段没有可编辑的段落</div>
            <div v-for="p in paras" :key="p.index" class="ce-para"
                 :class="{ on: selPara === p.index }" @click="pickPara(p)">
              <span class="ce-para-no">{{ p.index + 1 }}</span>
              <span class="ce-para-text">{{ p.text }}</span>
            </div>
          </div>
        </div>

          <!-- 待改清单（2026-11-25）：中栏右缘一条可收起的细栏。
               为什么不做成第三栏：正文只有 660，再并一列就把字挤没了。
               收起时只留 28px 竖排数字，点开滑出 260px；清单内容就是未收口的批注。 -->
          <aside v-if="embedded && annOpen.length" class="ce-queue" :class="{ open: queueOpen }">
            <button class="ce-queue-h" :title="queueOpen ? '收起待改清单' : '展开待改清单（' + annOpen.length + ' 条）'"
                    @click="queueOpen = !queueOpen">
              <span class="ce-queue-h-t">待改 {{ annOpen.length }}</span>
            </button>
            <div v-if="queueOpen" class="ce-queue-body">
              <div class="ce-queue-title">待改清单 · 共 {{ annOpen.length }} 条</div>
              <div v-for="a in annOpen" :key="a.id" class="ce-queue-item">
                <b>第 {{ (a.current_index ?? a.para_index) + 1 }} 段</b>
                <span>{{ a.note }}</span>
                <button class="btn btn-ghost ce-queue-act" @click="jumpToAnnotation(a)">跳到这段</button>
              </div>
              <div v-if="dsp.exists && dsp.items.length" class="ce-queue-cands">
                <div class="ce-queue-title">派单候选 · {{ dsp.items.length }} 段</div>
                <div v-for="it in dsp.items" :key="it.id" class="ce-cand" :class="it.status">
                  <b>第 {{ it.para + 1 }} 段</b>
                  <span class="ce-cand-note">{{ it.note }}</span>
                  <div class="ce-cand-after">{{ it.after }}</div>
                  <div class="ce-cand-acts">
                    <button class="btn btn-primary" :disabled="it.status !== 'open'"
                            @click="adoptCand(it)">采用</button>
                    <button class="btn" :disabled="it.status !== 'open'"
                            @click="rejectCand(it)">驳回</button>
                    <span v-if="it.status !== 'open'" class="ce-cand-st">
                      {{ it.status === "adopted" ? "已采用" : "已驳回" }}
                    </span>
                  </div>
                </div>
              </div>
              <div class="ce-queue-foot">
                <button class="btn btn-primary ce-queue-send" :disabled="!annOpen.length"
                        @click="openDispatch">派单改写（{{ annOpen.length }} 段）</button>
                <span class="ce-queue-hint">一次调用改多段：分 3 次调用的钱，一次花完。</span>
              </div>
            </div>
          </aside>
        <!-- 右：批注 / 设定卡 / 字数 / 版本信息
             ⚠️ 内联进审阅台时**编辑模式不出现侧栏**：审阅台本身已有右栏
             （本章出场 / 大纲 / 七维），再并一列卡会变成四列“一堆重叠的卡片”
             （2026-11-05 用户实测原话）。编辑模式让正文吃满宽度；
             “段落批注”与“阅读”（点名字看卡）才需要这一列。 -->
        <div v-if="(!embedded || mode !== 'edit') && sideOpen" class="ce-side">
          <!-- 设定卡（2026-11-05）：阅读模式点名字后出现在这里。
               与正文同屏，不跳页 —— 否则“查一下这个人是谁”要先离开这一章。 -->
          <div v-if="cardNow" class="ce-side-block ce-card">
            <div class="ce-side-title">
              <span class="pill">{{ cardNow.kind }}</span>
              {{ cardNow.label }}
              <span v-if="cardNow.alias" class="meta">（别名 {{ cardNow.alias }}）</span>
            </div>
            <div v-for="(kv, i) in cardNow.lines" :key="i" class="ce-card-row">
              <b>{{ kv[0] }}</b><span>{{ kv[1] }}</span>
            </div>
            <div v-if="!cardNow.lines.length" class="meta">这张卡没有可展示的字段（设定集里只登记了名字）。</div>
            <button class="mini ce-card-close" @click="cardSel = ''">关闭卡片</button>
          </div>
          <div class="ce-side-block">
            <div class="ce-side-title">这一层</div>
            <div class="meta">{{ LAYER_LABEL[layer] }} · {{ LAYER_HINT[layer] }}</div>
            <div class="meta">字数 {{ words }}<span v-if="target[0]"> / 目标 {{ target[0] }}–{{ target[1] }}</span></div>
            <div v-if="mtimeText" class="meta">最后写入 {{ mtimeText }}</div>
            <div v-if="currentLayer && layer !== currentLayer" class="ce-tip">
              当前稿是“{{ LAYER_LABEL[currentLayer] }}”。你正在改的是{{ LAYER_LABEL[layer] }}，
              批注功能对它关闭（会在“{{ LAYER_LABEL[currentLayer] }}”上改错段）。
            </div>
            <div v-if="warn" class="ce-warn">{{ warn }}</div>
          </div>

          <div class="ce-side-block">
            <div class="ce-side-title">段落批注</div>
            <template v-if="!canBatch">
              <div class="meta">切到“{{ LAYER_LABEL[currentLayer] }}”层才能批注。</div>
            </template>
            <template v-else>
              <div class="meta" v-if="selPara === null">在左边点选一个段落</div>
              <div class="meta" v-else>
                已选第 <b>{{ selPara + 1 }}</b> 段（{{ paras[selPara] ? paras[selPara].chars : 0 }} 字）
              </div>
              <div class="ce-quick">
                <button v-for="q in QUICK_EDITS" :key="q.label" class="mini ce-quick-btn"
                        :disabled="refining || selPara === null || (props.selfEngine && !quickFillOnly)"
                        :title="props.selfEngine ? SELF_HINT : (q.text + '（点一下就直接改，结果先给你看，采用才进正文）')"
                        @click="quickEdit(q)">{{ q.label }}</button>
                <label class="ce-quick-toggle" title="勾上以后，点档位只把意见填进输入框，不提交（想改字时用）">
                  <input type="checkbox" :checked="quickFillOnly"
                         @change="setQuickFillOnly($event.target.checked)" />
                  只填入
                </label>
                <span class="meta">{{ quickFillOnly
                  ? "点档位只填进下面的框，改完自己点“让 AI 只改这一段”"
                  : "点一下就改这一段（先出候选，点“采用”才进正文）" }}</span>
              </div>
              <textarea v-model="feedback" class="ce-feedback" :disabled="refining"
                        placeholder="这一段要怎么改？例如：把结尾的总结句删掉，改成她没说出口的动作描写。"></textarea>
              <button class="mini primary ce-batch-btn"
                      :disabled="refining || selPara === null || props.selfEngine"
                      :title="props.selfEngine ? '当前引擎是自任务（engine: self，不调模型），段落重写要用模型。切到 direct / DSH 再用。' : ''"
                      @click="submitRefine()">
                {{ refining ? ("重写中… 已 " + fmtElapsed(refineElapsed)) : "让 AI 只改这一段" }}
              </button>
              <!-- 只为记下来、不交给模型（B5）：批注以前写完就没了 -->
              <button class="mini ce-batch-btn" :disabled="refining || selPara === null || !feedback.trim()"
                      title="只记下来：不调用模型、不改正文，稍后在这块列表里回看"
                      @click="saveAnnotation">只记下这条批注</button>
              <div v-if="refining" class="meta">只重写选中的那一段；生成的是**候选**，你点“采用”才写进正文。</div>
              <!-- 改一段：改前/改后并排 + 采用/放弃（2026-11-08，P1-5）
                   2026-11-11 补第三个动作“回到上一版”：历史一直在存，入口原来在“精修”页签
                   —— 承诺与按钮分居两屏。现在整块的条件是 cand || histOpen：采用之后
                   候选没了，历史仍可展开（“后悔”最常发生在点完采用之后）。 -->
              <div v-if="cand || histOpen" class="ce-cand">
                <div class="ce-cand-head">
                  <b v-if="cand">这一段：改前 / 改后</b>
                  <b v-else>这一段的历史</b>
                  <span v-if="cand && activeRec && activeRec.ok === false" class="ce-cand-bad">
                    还不能采用：{{ (activeRec.reasons || []).join("；") }}</span>
                  <span class="spacer"></span>
                  <button v-if="cand" class="mini" :disabled="candBusy" @click="loadCandidate"
                          title="重新读一次候选（自任务模式下，外部刚写完草稿时用）">刷新候选</button>
                  <button class="mini" :disabled="candBusy || histBusy || selPara === null"
                          @click="toggleParaHistory"
                          title="这一段的历次改动都在段落历史里；点开就地回退，不用切到“精修”页签">
                    {{ histOpen ? "收起历史" : "回到上一版" }}
                  </button>
                  <!-- 有冲突时**不给**“采用”：直接覆盖是危险动作，只能走冲突块里那句
                       “仍然采用这条”（目检 2026-11-15 提的：危险动作不该是主按钮）。 -->
                  <button v-if="cand && !conflict" class="mini primary"
                          :disabled="candBusy || (activeRec && activeRec.ok === false)"
                          @click="applyCandidate()">采用</button>
                  <button v-if="cand && !conflict" class="mini" :disabled="candBusy" @click="dropCandidate">放弃</button>
                </div>
                <!-- 多候选（2026-11-13，L2）：点一次出一条，最多留 3 条。多一条的代价是
                    你自己再点一次 —— 不搞“一次调用出两条”（那等于每次点击翻倍花钱）。 -->
                <div v-if="cand && candList.length >= 1" class="ce-cand-pick">
                  <span class="ce-ctx-k">候选</span>
                  <button v-for="(c, i) in candList" :key="c.cid || i"
                          class="mini ce-cand-tab"
                          :class="{ on: (pickCid || (cand.rec && cand.rec.cid)) === c.cid }"
                          :title="i === candList.length - 1 ? '最新这条（大多数时候就是刚生成的那条）' : '第 ' + (i + 1) + ' 条候选'"
                          @click="pickCid = c.cid">
                    {{ i + 1 }}<span v-if="i === candList.length - 1" class="ce-cand-new">最新</span>
                  </button>
                  <!-- 一次调用就出多条（2026-11-14，P0-1）：切换没有任何花费，
                       不再要求作者“再点一次同一个档位”去换一条（那是把花钱当可控性）。 -->
                  <span class="meta">这次一次出了 {{ candList.length }} 条 · 切换不花钱</span>
                </div>
                <!-- 模型先复述“它理解要改什么”（2026-11-17，P1-6）：以前作者只能对着 diff
                     猜模型有没有听懂意见。模型没写就**显式**标“未复述”——不许静默空白，
                     空白会让作者以为模型理解了。 -->
                <div v-if="cand" class="ce-cand-intent">
                  <span class="ce-ctx-k">模型的理解</span>
                  <span v-if="activeRec && activeRec.intent" class="ce-intent-text">{{ activeRec.intent }}</span>
                  <span v-else class="ce-intent-missing">未复述（模型没先说它打算改什么，只能对着下面的 diff 自己判断）</span>
                </div>
                <div v-if="cand" class="ce-ctx-row">
                  <template v-if="ctxItems.length">
                    <span class="ce-ctx-k">这次带了</span>
                    <span v-for="c in ctxOn" :key="c.key" class="ce-ctx" :title="c.note">{{ c.label }}</span>
                    <span v-for="c in ctxOff" :key="c.key" class="ce-ctx off" :title="c.note">没带{{ c.label }}</span>
                    <span v-if="ctxNote" class="ce-ctx-note" :title="ctxNote">这次没带：{{ ctxNote }}</span>
                  </template>
                  <span v-else class="meta">（这次没有上下文说明）</span>
                </div>
                <div v-if="cand" class="ce-diff">
                  <div class="ce-diff-col">
                    <div class="ce-diff-t">改前<span v-if="candDiff.before.some(s => s.del)" class="ce-diff-k">（划掉的是这段被删的字）</span></div>
                    <p><span v-for="(s, i) in candDiff.before" :key="'b' + i"
                             :class="{ 'ce-del': s.del }">{{ s.text }}</span></p>
                  </div>
                  <div class="ce-diff-col">
                    <div class="ce-diff-t">改后<span v-if="candDiff.after.some(s => s.ins)" class="ce-diff-k">（标出来的是新加的字）</span></div>
                    <p><span v-for="(s, i) in candDiff.after" :key="'a' + i"
                             :class="{ 'ce-ins': s.ins }">{{ s.text }}</span></p>
                  </div>
                </div>
                <div v-if="cand" class="meta">采用 = 换进正文（旧版进段落历史，用“回到上一版”就地退）；放弃 = 正文一个字不动。</div>
                <!-- 冲突摊开、不覆盖（2026-11-15，Papilot ⑧）：候选出来之后这一段被改过。 -->
                <div v-if="conflict" class="ce-conflict">
                  <div class="ce-conflict-head">
                    <b>这一段在你出候选之后变过</b>
                    <span class="ce-conflict-note">没有覆盖 —— 直接采用会把你现在写的内容换掉</span>
                  </div>
                  <div class="ce-diff">
                    <div class="ce-diff-col">
                      <div class="ce-diff-t">现在的正文</div>
                      <p>{{ conflict.current }}</p>
                    </div>
                    <div class="ce-diff-col">
                      <div class="ce-diff-t">候选基于的正文</div>
                      <p>{{ conflict.before }}</p>
                    </div>
                  </div>
                  <div class="ce-conflict-acts">
                    <button class="mini primary" :disabled="candBusy" @click="regenAfterConflict">按现在的正文重新出候选</button>
                    <button class="mini danger" :disabled="candBusy" @click="applyCandidate(true)">仍然采用（覆盖这段）</button>
                    <button class="mini" @click="conflict = null">先不决定</button>
                  </div>
                </div>
                <div v-if="histOpen" class="ce-hist">
                  <div v-if="!paraHist.length" class="meta">
                    这一段还没有历史版本 —— 采用过、回退过才会留下。
                  </div>
                  <div v-for="h in paraHist" :key="h.id" class="ce-hist-item">
                    <span class="pill">h{{ h.id }}</span>
                    <span class="meta">{{ h.timestamp }}</span>
                    <span class="meta">{{ h.original_chars }} → {{ h.rewritten_chars }} 字</span>
                    <span class="ce-hist-text" :title="h.original">{{ cut(h.original, 40) }}</span>
                    <button class="mini" :disabled="histBusy"
                            :class="{ danger: histConfirm === h.id }"
                            :title="'恢复到 h' + h.id + ' 的改前版本；当前这段会先存成一条新历史'"
                            @click="restorePara(h)">
                      {{ histConfirm === h.id ? "确认回到这版？" : "回到这版" }}
                    </button>
                  </div>
                </div>
              </div>
            </template>
          </div>

          <div class="ce-side-block">
            <div class="ce-side-title">
              记下的批注
              <span class="meta" v-if="ann.total">（{{ ann.total }} 条<template v-if="ann.missing"> · <b class="ce-ann-bad">{{ ann.missing }} 条已失效</b></template><template v-if="ann.drifted"> · {{ ann.drifted }} 条位置变了</template>）</span>
            </div>
            <div v-if="ann.loading" class="meta">读取中…</div>
            <div v-else-if="ann.msg" class="meta">{{ ann.msg }}</div>
            <div v-else-if="!ann.items.length" class="meta">
              还没记过。选了段落、写好意见后点“只记下这条批注”就会留在这里（不调用模型）。
            </div>
            <div v-else class="ce-ann-wrap stack">
              <!-- 分组（2026-11-17，P1-9）：先看“还没改的”，已收口的折叠起来自己展开。 -->
              <template v-for="g in annGroups" :key="g.key">
                <div class="ce-ann-group-t">
                  {{ g.title }} <b class="ce-ann-group-n">{{ g.items.length }}</b> 条
                  <button v-if="g.key === 'done'" class="mini ce-ann-group-btn"
                          @click="annDoneOpen = !annDoneOpen">
                    {{ annDoneOpen ? "收起" : "展开" }}
                  </button>
                  <span v-if="g.key === 'open' && !g.items.length" class="meta">（都收口了）</span>
                </div>
                <div v-if="g.key === 'open' || annDoneOpen" class="ce-ann-list">
                  <div v-for="a in g.items" :key="a.id" class="ce-ann"
                       :class="{ bad: a.status === 'missing', warn: a.drift && a.status !== 'missing',
                                 done: a.status === 'resolved' }">
                    <div class="ce-ann-head">
                      <!-- 一键跳到段落（P1-9）：以前只能自己滚到左边数第几段。 -->
                      <button class="pill ce-ann-jump" :disabled="a.status === 'missing'"
                              :title="a.status === 'missing' ? '引用的原句已改/已删，跳不过去'
                                                             : '跳到这一段（在正文里选中它）'"
                              @click="jumpToAnnotation(a)">第 {{ (a.para_index || 0) + 1 }} 段</button>
                      <span class="meta">{{ a.created_at }}</span>
                      <span v-if="a.status === 'missing'" class="ce-ann-bad">引用的原句已改/已删</span>
                      <span v-else-if="a.drift" class="ce-ann-warn">{{ a.why || "位置变了" }}</span>
                      <span v-if="a.status === 'resolved'" class="meta">· 已处理<template
                        v-if="a.resolved_by === 'apply'">（采用候选时收口）</template></span>
                    </div>
                    <div class="ce-ann-note">{{ a.note }}</div>
                    <div class="ce-ann-quote" v-if="a.current_text">
                      现在这一段：{{ a.current_text.slice(0, 60) }}…
                    </div>
                    <div class="ce-ann-acts">
                      <!-- 批注 → 改稿（2026-11-14，P0-2）：这条批注就是意见，只改它指的那一段；
                           生成的候选带 annotation_id，点批注能只看它引起的改动。 -->
                      <button v-if="a.status !== 'missing'" class="mini primary"
                              :disabled="refining || !canBatch"
                              :title="canBatch ? '用这条批注只改这一段（生成候选，正文不动）'
                                               : '批注只在当前层开放'"
                              @click="refineFromAnnotation(a)">{{ a.status === 'addressed' ? '再改一版' : '改这一处' }}</button>
                      <button v-if="a.status === 'open' || a.status === 'addressed'" class="mini"
                              @click="resolveAnnotation(a)">
                        标为已处理
                      </button>
                      <!-- 已收口可回退（2026-11-20）：采用候选后系统会按“你采纳了”自动收口，
                           常有人事后才看出“这版只对了一半”。重开保住这条批注的时间线，不用删了重记。 -->
                      <button v-if="a.status === 'resolved'" class="mini" @click="reopenAnnotation(a)"
                              title="回到未收口，接着改（这条批注的来龙去脉都保留）">
                        重新打开
                      </button>
                      <!-- 状态要“看得见的一档”，不能是灰色小字（目检 2026-11-15 提的）：
                           改过但还没采用，和“改这一处”是两个概念，别让人以为已经处理完了。 -->
                      <span v-if="a.status === 'addressed'" class="pill st-gate">已出候选，待采用</span>
                    </div>
                  </div>
                </div>
              </template>
            </div>
          </div>

          <div class="ce-side-block">
            <div class="ce-side-title">这一章的改动<span v-if="wlog.length" class="ce-wlog-num">{{ wlog.length }}</span></div>
            <div v-if="!wlog.length" class="meta">
              还没有记录 —— 改过这一段（手改 / 采用候选 / 回退）之后这里会列出时间与来源。
            </div>
            <!-- 固定两行，字段位置不动（目检 2026-11-15 提的：来源短的那条会挤到第一行，
                 三条记录读起来不一致）。 -->
            <div v-for="(e, i) in wlog" :key="i" class="ce-wlog">
              <div class="ce-wlog-l1">
                <span class="meta">{{ String(e.at || '').slice(5, 16) }}</span>
                <span class="ce-wlog-note">{{ e.note || "改动" }}</span>
              </div>
              <div class="ce-wlog-l2">
                <span v-if="e.paragraph !== null && e.paragraph !== undefined" class="meta">第 {{ e.paragraph + 1 }} 段</span>
                <span class="meta">{{ e.before_chars }} → {{ e.after_chars }} 字</span>
              </div>
            </div>
            <button class="mini" :disabled="wlogBusy" @click="loadWriteLog">刷新</button>
          </div>

          <div class="ce-side-block">
            <div class="ce-side-title">说明</div>
            <div class="meta">
              保存只写文件：不改阶段状态、不打分、不跑体检。旧稿会自动留底，用“章节 → 历史”可回退。
            </div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.ce { position: relative; width: min(1280px, 96vw); height: min(88vh, 900px); display: flex; flex-direction: column; }
/* 内联形态（审阅台中栏）：尺寸由父容器决定，不设遮罩 */
.ce-embed { flex: 1; min-width: 0; min-height: 0; display: flex; }
.ce-embedded { width: 100%; height: 100%; min-height: 0; }
/* 内联进审阅台时，中栏本来就只有 1fr，再让侧卡占 300px 会把正文压到 400px 宽
   （2026-11-05 截图目检：正文区不宽反而一堆辅助卡，正是“更难用”的来源）。
   内联形态把侧卡收到 240、内边距收到 8px，正文多出约 100px。 */
.ce-embedded .ce-body { padding: 8px 10px 10px; gap: 8px; }
.ce-embedded .ce-side { width: 240px; gap: 8px; }
/* 快捷改法在**内联侧栏**里只有 240px 宽：4 个按钮按 12px 字号会挤到第二行，
   留一个孤零零的“往下续”很难看（2026-11-08 截图目检）。11px + 紧内边距一行放得下。 */
.ce-quick { display: flex; flex-wrap: wrap; gap: 4px; align-items: center; margin: 4px 0 6px; }
.ce-quick-btn { font-size: 12px; padding: 2px 6px; }
.ce-quick-toggle { display: inline-flex; align-items: center; gap: 3px; font-size: 12px; color: var(--muted); cursor: pointer; }
.ce-layer-pills { display: inline-flex; gap: 6px; margin-left: 4px; flex-shrink: 0; }
/* 派单确认覆盖层（2026-11-25）：盖住中栏，不盖整页 —— 它是“这一章的派单”，
   不是全局操作；同时保留左右两栏可见，方便对照着看清单。 */
.ce-dispatch-mask {
  position: absolute; inset: 0; z-index: 45;
  background: color-mix(in srgb, var(--ink) 24%, transparent);
  display: flex; align-items: center; justify-content: center; padding: 16px;
}
.ce-dispatch {
  width: min(560px, 100%); max-height: 100%; display: flex; flex-direction: column;
  background: var(--card); border: 1px solid var(--border); border-radius: var(--r-lg);
  box-shadow: var(--shadow);
}
.ce-dispatch-head {
  display: flex; align-items: center; gap: 8px; padding: 10px 14px;
  border-bottom: 1px solid var(--border); font-size: 13px;
}
.ce-dispatch-body { overflow-y: auto; padding: 12px 14px; display: flex; flex-direction: column; gap: 14px; }
.ce-dispatch-k { font-size: 12px; color: var(--muted); margin-bottom: 6px; letter-spacing: 0.04em; }
.ce-dispatch-row {
  display: flex; gap: 8px; align-items: baseline; padding: 6px 0;
  border-bottom: 1px dashed var(--border); font-size: 13px;
}
.ce-dispatch-no { flex: none; font-size: 12px; color: var(--warn); white-space: nowrap; }
.ce-dispatch-note { color: var(--ink); line-height: 1.55; }
.ce-dispatch-line { font-size: 13px; line-height: 1.7; color: var(--ink); }
.ce-dispatch-line b { font-variant-numeric: tabular-nums; }
.ce-dispatch-foot {
  display: flex; align-items: center; gap: 8px; padding: 10px 14px;
  border-top: 1px solid var(--border); flex-wrap: wrap;
}
.ce-dispatch-warn { flex: 1; min-width: 180px; font-size: 12px; color: var(--warn); line-height: 1.5; }
.ce-queue-send { width: 100%; }
.ce-queue-hint { font-size: 12px; color: var(--muted); line-height: 1.5; }

/* 选区动作带：贴着选区浮出，用完即走。 */
.ce-selbar {
  position: fixed; z-index: 40; display: flex; align-items: center; gap: 6px;
  padding: 6px 8px; border-radius: 10px;
  background: var(--card); border: 1px solid var(--border); box-shadow: var(--shadow);
  max-width: 360px;
}
.ce-selbar-no { font-size: 12px; color: var(--warn); white-space: nowrap; }
.ce-selbar-in {
  width: 200px; height: 26px; border-radius: 6px;
  border: 1px solid var(--border); background: var(--field); color: var(--ink);
  font-size: 13px; padding: 0 8px;
}
.ce-selbar-in:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
.ce-selbar .btn { height: 26px; padding: 0 9px; font-size: 12px; }

/* 待改清单细栏（2026-11-25）：内联进审阅台时才出现。
   收起 28px、展开 260px，是 `.ce-body` 的**真实列**（不是浮层）——
   浮层会盖住正文，而这里正文字宽只有 660，盖一半等于不能用。 */
.ce-queue {
  flex: none; display: flex; align-items: stretch;
  border-left: 1px solid var(--border); min-width: 0;
}
.ce-queue-h {
  flex: none; width: 28px; border: 0; background: var(--field-dim); color: var(--muted);
  cursor: pointer; padding: 0; display: flex; align-items: center; justify-content: center;
  border-radius: 0 8px 8px 0;
}
.ce-queue-h:hover { color: var(--accent); }
.ce-queue-h-t { writing-mode: vertical-rl; font-size: 12px; letter-spacing: 0.08em; }
.ce-queue-body {
  width: 260px; min-width: 0; overflow-y: auto; padding: 10px 12px;
  background: var(--field-dim); display: flex; flex-direction: column; gap: 8px;
  border-radius: 0 8px 8px 0;
}
.ce-queue-title { font-size: 12px; color: var(--muted); }
.ce-queue-item {
  display: flex; flex-direction: column; gap: 3px; padding: 8px 9px;
  border: 1px solid var(--border); border-radius: 8px; background: var(--card);
  font-size: 13px; line-height: 1.55;
}
.ce-queue-item b { font-size: 12px; color: var(--warn); font-weight: 600; }
.ce-queue-act { align-self: flex-start; height: 24px; padding: 0 8px; font-size: 12px; }
.ce-queue-cands { display: flex; flex-direction: column; gap: 8px; }
.ce-cand {
  display: flex; flex-direction: column; gap: 4px; padding: 8px 9px;
  border: 1px solid var(--border); border-radius: 8px; background: var(--card);
  font-size: 13px; line-height: 1.55;
}
.ce-cand b { font-size: 12px; color: var(--ink-accent); font-weight: 600; }
.ce-cand-note { font-size: 12px; color: var(--muted); }
.ce-cand-after {
  color: var(--ink); max-height: 96px; overflow: auto;
  padding: 6px 7px; border-radius: 6px;
  background: color-mix(in srgb, var(--ok) 8%, transparent);
}
.ce-cand-acts { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
.ce-cand-acts .btn { height: 24px; padding: 0 9px; font-size: 12px; }
.ce-cand-st { font-size: 12px; color: var(--muted); }
.ce-cand.adopted { opacity: 0.6; }
.ce-queue-foot { margin-top: auto; font-size: 12px; color: var(--muted); line-height: 1.6; }

.ce-head-info,
.ce-head-acts {
  display: flex; align-items: center; gap: 8px;
  flex-wrap: wrap; width: 100%; min-width: 0;
}
.ce-head-acts { padding-top: 6px; border-top: 1px solid var(--border); }
.ce-head-info { row-gap: 6px; }
.ce-pill { padding: 2px 8px; }
/* 选中态与全局同一条语言（2026-11-25 作者定）：中性反色 = 你在这一层；
   强调色填充只留给“现在就点这个”的主按钮，两者不再长得一样。 */
.ce-pill.on { background: var(--ink); color: var(--bg); border-color: transparent; }
.ce-pill-n { opacity: 0.75; margin-left: 4px; font-size: 12px; }
.ce-wordbadge { margin-left: 10px; font-size: 13px; color: var(--muted, #888); white-space: nowrap; }
.ce-wordbadge.low {
  color: var(--warn, #b8860b); background: rgba(201, 162, 106, 0.18);
  border: 1px solid var(--warn, #b8860b); border-radius: 999px;
  padding: 1px 8px; font-weight: 600;
}
.ce-wordbadge.high { color: var(--warn, #b8860b); }
.ce-wordbadge.ok { color: var(--ok, #2e8b57); }
.ce-dirty { margin-left: 8px; font-size: 13px; color: var(--warn, #b8860b); }
.ce-empty, .ce-err { padding: 24px; }
.ce-err { color: var(--bad); }

.ce-body { flex: 1; display: flex; min-height: 0; gap: 12px; padding: 10px 12px 12px; }
.ce-main { flex: 1; min-width: 0; display: flex; }
.ce-edit-wrap { flex: 1; display: flex; }
/* 正文测量上限（B7，2026-11-06；L1-a2，2026-11-25 改为令牌）
   原来写死 730px / 15px，靠“730÷15≈46 汉字”这条注释维持口径 —— 一旦改字号，
   注释就变成谎话（实测 15px 下是 46 汉字/行，不是注释以外任何人以为的数）。
   现在：行宽 = `--read-measure`（40em，随字号走），字号 = `--fs-read`（17px）。
   40em 在 17px 下 = 680px，正好 40 个汉字 —— 作者 2026-11-25 定的口径，
   与他在 Word 里改稿时把字调大是同一件事（他说“实际改稿时文字差不多也这么大”）。 */
.ce-textarea {
  flex: 1; width: 100%; max-width: var(--read-measure); margin: 0 auto; resize: none; padding: 14px 16px;
  font-family: "Source Han Serif SC", "Noto Serif SC", "Songti SC", serif;
  font-size: var(--fs-read); line-height: var(--lh-read);
  border: 1px solid var(--border); border-radius: 8px;
  background: var(--field-inset, #fff); color: var(--ink);
}
/* 阅读模式（2026-11-05）：与编辑态同一套排版，正文可点名字。
   L1-a2：字号/行高/行宽一律走令牌，读与写两态用同一档 —— 否则“读着舒服、
   一进编辑就变小”这种落差，正是改稿时最烦的那种不一致。 */
.ce-read {
  flex: 1; min-width: 0; overflow: auto; padding: 12px 16px;
  max-width: var(--read-measure); margin: 0 auto;
  border: 1px solid var(--border); border-radius: 8px;
  background: var(--field-inset, #fff);
  font-family: "Source Han Serif SC", "Noto Serif SC", "Songti SC", serif;
  font-size: var(--fs-read); line-height: var(--lh-read); color: var(--ink);
}
/* 行内标记（2026-11-25，总账 F1/F2）
   竖条与批注块都**不参与行内排版**：竖条绝对定位在左边距里，
   关掉标记（.ce-pure）时行高行宽与纯净正文逐像素一致 —— 这是 F2 的验收线。
   颜色用 --warn：批注是“待办”，不是错误；用红色会把作者的笔记读成报错。 */
.ce-has-mark { position: relative; }
.ce-mark-dot {
  position: absolute; left: -11px; top: 0.35em;
  width: 3px; height: 1.15em; border-radius: 2px;
  background: var(--warn); cursor: pointer;
  transition: width var(--motion-fast);
}
.ce-mark-dot:hover { width: 5px; }
/* 两类标记必须能分辨（2026-11-29，F2 收口）：批注是作者的待办（琥珀），
   判据是机器的提示（青）。同段两类都有时用**双色渐变**，一眼看出两种都在。
   颜色只换色相，不动尺寸 —— F1/F2 的验收线是“行高行宽一个像素都不变”。
   ⚠ 判据竖条不用 `background: var(--accent)` 实心（那会让“强调色用满 = 没有强调”，
   test_ui_style_rules【2】会拦）：这里用柔色底 + 强调色描边，视觉照样分得开。 */
.ce-mark-dot.mk-judge {
  background: var(--accent-soft);
  box-shadow: inset 2px 0 0 var(--accent);
}
.ce-mark-dot.mk-both {
  background: linear-gradient(to bottom, var(--warn) 0 50%, var(--accent-soft) 50% 100%);
}
.ce-pure .ce-mark-dot,
.ce-pure .ce-mark-note { display: none; }
.ce-mark-note {
  margin: -0.4em 0 1em; padding: 8px 10px;
  border-left: 2px solid var(--warn);
  background: color-mix(in srgb, var(--warn) 8%, transparent);
  border-radius: 0 var(--r-sm) var(--r-sm) 0;
  font-size: 13px; line-height: 1.6;
}
.ce-mark-item { display: flex; gap: 8px; align-items: baseline; flex-wrap: wrap; }
.ce-mark-para { font-size: 12px; color: var(--muted); }
.ce-mark-text { flex: 1; min-width: 160px; color: var(--ink); }
.ce-mark-act { height: 24px; padding: 0 8px; font-size: 12px; }
/* 判据命中的那一行：青色左边线 + 规则名，和作者批注在同一块里也能分得开 */
.ce-mark-judge {
  margin-top: 6px; padding-top: 6px;
  border-top: 1px dashed color-mix(in srgb, var(--accent) 35%, transparent);
}
.ce-mark-rule {
  font-size: 12px; font-weight: 600; color: var(--accent);
  white-space: nowrap;
}
.ce-mark-foot { margin-top: 6px; font-size: 12px; color: var(--muted); }
.ce-mark-warn {
  margin-bottom: 8px; padding: 6px 8px; border-radius: var(--r-sm);
  border: 1px solid var(--warn);
  background: color-mix(in srgb, var(--warn) 10%, transparent);
  color: var(--ink);
}
.ce-read-hint { margin-bottom: 8px; }
.ce-read-p { margin: 0 0 0.85em; text-indent: 2em; }
/* 冲突块（Papilot ⑧）：用中性的警示色，不做成错误红 —— 这不是失败，是要你选 */
.ce-conflict {
  margin-top: 8px; padding: 8px; border-radius: 6px;
  border: 1px solid var(--warn);
  background: color-mix(in srgb, var(--warn) 10%, transparent);
}
.ce-conflict-head { display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; margin-bottom: 6px; }
.ce-conflict-head b { color: var(--ink-warn); }
.ce-conflict-note { font-size: 13px; font-weight: 600; color: var(--ink-warn); }
.ce-conflict-acts { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 6px; }
/* 按钮别被窄栏切掉字（目检 2026-11-15）：宁可换行，不要截断 */
.ce-conflict-acts button { white-space: nowrap; max-width: 100%; }
.ce-read-h { text-indent: 0; font-weight: 700; font-size: 1.3em; margin: 0 0 1em; letter-spacing: 0.02em; }
/* 设定名高亮（2026-11-08 改，0.9.1 验收第 15 条）。
   原来给每个名字都加“虚线下划线 + 淡紫底”—— 一页正文里几十条横线，
   读起来像校样符号，作者原话：“这种东西就不该在任何正经文本里出现，完全不符合书面用法”。
   现在默认**与正文一模一样**（不画线、不改底色），只在鼠标移上去时才提示可点；
   可点与否由光标 + 面板顶部的说明（共 N 个可点名）承担，不靠给正文画线。 */
.ce-name {
  cursor: pointer; text-indent: 0; border-radius: 2px;
}
.ce-name:hover {
  background: rgba(155, 143, 196, 0.16);
  box-shadow: inset 0 -1px 0 rgba(155, 143, 196, 0.55);
}
/* 改一段的候选对比（P1-5）：两栏并排，窄了就上下堆 */
.ce-cand { border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; margin-top: 10px; }
.ce-cand-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 8px; }
.ce-cand-head .spacer { flex: 1; }
.ce-cand-bad { color: var(--bad, #c77); font-size: 13px; }
.ce-diff { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
@media (max-width: 900px) { .ce-diff { grid-template-columns: 1fr; } }
.ce-diff-col { border: 1px solid var(--border); border-radius: 6px; padding: 8px 10px; background: var(--bg); }
.ce-diff-col p { margin: 6px 0 0; font-size: 13px; line-height: 1.75; white-space: pre-wrap; }
.ce-diff-t { font-size: 12px; color: var(--muted); letter-spacing: 0.08em; }
.ce-diff-k { margin-left: 6px; letter-spacing: 0; font-size: 11px; opacity: 0.8; }
/* 字符级差异（2026-11-13）：改前划掉被删的字，改后给新加的字上底色。
   用主题变量 + color-mix —— 暗色主题下硬编码色值会看不清（GUI 交互纪律③）。 */
.ce-del { text-decoration: line-through; text-decoration-color: var(--bad);
          background: color-mix(in srgb, var(--bad) 14%, transparent); border-radius: 2px; }
.ce-ins { background: color-mix(in srgb, var(--ok) 22%, transparent); border-radius: 2px; }
/* 上下文 chiclets（2026-11-13，L2）：说清这次改一段带了什么 —— 作者不用猜模型读了什么。
   off = 这一项这次没有（缺文件），灰掉而不是假装带了。 */
.ce-ctx-row { display: flex; flex-wrap: wrap; gap: 5px; align-items: center; margin: 8px 0 4px; }
.ce-ctx-k { font-size: 12px; color: var(--muted); }
.ce-ctx {
  font-size: 12px; padding: 2px 8px; border-radius: 9px; cursor: help; font-weight: 500;
  border: 1px solid color-mix(in srgb, var(--accent) 55%, var(--border));
  background: color-mix(in srgb, var(--accent) 14%, transparent);
}
.ce-ctx.off { border-style: dashed; border-color: var(--border); background: transparent;
              color: var(--muted); font-weight: 400; margin-left: 8px; }
.ce-ctx-note {
  flex-basis: 100%; font-size: 12px; color: var(--muted); margin-top: 2px; cursor: help;
}
/* 候选选择器（2026-11-13）：一条一个按钮，最新那条带“最新”。 */
.ce-cand-pick { display: flex; flex-wrap: wrap; gap: 5px; align-items: center; margin: 6px 0 2px; }
.ce-ann-acts { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin-top: 4px; }
.ce-cand-tab { font-size: 12px; padding: 1px 8px; }
.ce-cand-tab.on { border-color: var(--accent); background: color-mix(in srgb, var(--accent) 18%, transparent); }
.ce-cand-new { margin-left: 4px; font-size: 11px; color: var(--muted); }
/* 段落历史（2026-11-11）：一行一版，就地回退。刻意不用表格 —— 侧栏很窄，表格会横滚。 */
.ce-hist { margin-top: 10px; border-top: 1px dashed var(--border); padding-top: 8px; }
.ce-hist-item {
  display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
  padding: 5px 0; border-bottom: 1px solid var(--border);
}
.ce-hist-item:last-child { border-bottom: none; }
.ce-hist-text {
  flex: 1; min-width: 120px; font-size: 13px; color: var(--muted);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.ce-card { border-color: rgba(155, 143, 196, 0.6); }
.ce-card-row { font-size: 13px; line-height: 1.65; margin-top: 4px; }
.ce-card-row b { display: inline-block; min-width: 34px; color: var(--muted); font-weight: 600; }
.ce-card-close { margin-top: 8px; }
.ce-paras {
  flex: 1; overflow: auto; border: 1px solid var(--border); border-radius: 8px;
  background: var(--field-inset, #fff);
}
.ce-para {
  display: flex; gap: 10px; padding: 10px 12px; cursor: pointer;
  border-bottom: 1px solid var(--border);
}
.ce-para:hover { background: rgba(107, 138, 253, 0.06); }
.ce-para.on { background: rgba(107, 138, 253, 0.16); }
.ce-para-no {
  flex: none; width: 26px; text-align: right; font-size: 12px;
  color: var(--muted, #888); padding-top: 3px;
}
.ce-para-text { flex: 1; font-size: 14px; line-height: 1.85; white-space: pre-wrap; }

.ce-side { flex: none; width: 300px; overflow: auto; display: flex; flex-direction: column; gap: 12px; }
.ce-side-block {
  padding: 10px 12px; border: 1px solid var(--border); border-radius: 8px;
}
.ce-wlog-num { margin-left: 6px; font-size: 12px; padding: 0 5px; border-radius: 8px;
  background: color-mix(in srgb, var(--accent) 18%, transparent); color: var(--ink-accent); }
.ce-wlog { display: flex; flex-direction: column; gap: 2px; padding: 4px 0;
  border-bottom: 1px dashed var(--border); }
.ce-wlog-l1, .ce-wlog-l2 { display: flex; gap: 6px; align-items: baseline; flex-wrap: wrap; }
.ce-wlog:last-of-type { border-bottom: 0; }
.ce-wlog-note { font-size: 13px; color: var(--ink); }
.ce-side-title { font-weight: 600; margin-bottom: 6px; }
.ce-tip {
  margin-top: 6px; padding: 6px 8px; font-size: 13px; line-height: 1.6;
  border-left: 2px solid var(--warn, #b8860b); background: rgba(184, 134, 11, 0.08);
}
.ce-warn {
  margin-top: 6px; padding: 6px 8px; font-size: 13px; line-height: 1.6;
  border-left: 2px solid var(--warn, #b8860b); background: rgba(184, 134, 11, 0.08);
}
.ce-feedback {
  width: 100%; height: 96px; margin-top: 8px; padding: 8px 10px; resize: vertical;
  font-size: 13px; line-height: 1.7;
  border: 1px solid var(--border); border-radius: 6px;
  background: var(--field-inset, #fff); color: var(--ink);
}
.ce-batch-btn { margin-top: 8px; width: 100%; }
/* 记下的批注（B5）：失效的必须**看得见**（红），位置变了是提醒（黄）。 */
.ce-ann-list { display: flex; flex-direction: column; gap: 6px; margin-top: 4px; }
/* 分组标题（2026-11-17，P1-9）：未收口在前，已收口折叠 —— 一眼能看出还剩几条要改。 */
.ce-ann-group-t { display: flex; align-items: center; gap: 6px; margin-top: 6px;
  font-size: 12px; color: var(--muted, #888); }
.ce-ann-group-n { color: var(--ink, inherit); }
.ce-ann-group-btn { padding: 0 6px; font-size: 12px; }
.ce-ann-jump { border: 0; cursor: pointer; font-family: inherit; }
.ce-ann-jump:disabled { cursor: default; opacity: 0.6; }
/* 模型对意见的理解（P1-6）：有就显示原话，没有就显式标“未复述”。 */
.ce-cand-intent { display: flex; gap: 8px; align-items: baseline; margin-top: 6px; font-size: 13px; }
.ce-intent-text { line-height: 1.6; }
.ce-intent-missing { color: var(--warn, #b8860b); }
.ce-ann {
  padding: 6px 8px; border: 1px solid var(--border); border-radius: 7px;
  display: flex; flex-direction: column; gap: 4px;
}
.ce-ann.bad { border-color: var(--bad); background: rgba(200, 60, 60, 0.06); }
.ce-ann.warn { border-color: var(--warn, #b8860b); background: rgba(184, 134, 11, 0.06); }
.ce-ann.done { opacity: 0.6; }
.ce-ann-head { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; font-size: 12px; }
.ce-ann-note { font-size: 13px; line-height: 1.6; }
.ce-ann-quote { font-size: 12px; line-height: 1.5; color: var(--muted, #888); }
.ce-ann-bad { color: var(--bad); }
.ce-ann-warn { color: var(--warn, #b8860b); }
.ce-ann-alert { color: var(--bad); border-color: var(--bad); }
.ce-ann-alert.warn { color: var(--warn, #b8860b); border-color: var(--warn, #b8860b); }
.ce-ok {
  margin-top: 8px; padding: 6px 8px; font-size: 13px;
  border-left: 2px solid var(--ok, #2e8b57); background: rgba(46, 139, 87, 0.1);
}
code { font-size: 12px; }
</style>
