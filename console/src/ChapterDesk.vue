<script setup>
/**
 * 审阅台（2026-10-26）。
 *
 * 用户第 2 条：“第二阶段产物依旧令人崩溃，完全不是一个适合审阅、适合精修、
 * 适合讨论的形态。是整个前端的设计有问题。”
 * 第 10 条：“用户依旧不知道跑到哪一步，全过程也几乎没办法介入（我期待的方案
 * 可视化卡片没出现，全过程任何一步需要精修需要处理都找不到入口）。”
 *
 * ## 为什么是“三栏”
 *
 * 审阅一章需要三样东西同时在场，缺一个就要来回切页签：
 *
 *   左  章列表        —— 40 章时"下一章"不该靠回列表页再点
 *   中  正文（编辑器）—— 发现问题就地改；段落批注也在这里
 *   右  写作依据      —— 这一章的大纲（它本来该写成什么）+ 七维评审（它实际写成什么）
 *
 * 之前这三样分散在“章节 / 分章 / 审稿”三个页签，等于每次审阅都要重走一遍导航。
 *
 * ## 它不做什么
 *
 * 不做“自动修好”。右栏只摆事实（大纲要求、七维得分、未举证项），改不改、
 * 怎么改由用户决定 —— 中栏的编辑器与批注就是给他的动作。
 */
import { ref, computed, onMounted, onUnmounted, watch } from "vue";
import ChapterEditor from "./ChapterEditor.vue";
import UiButton from "./components/ui/UiButton.vue";

const props = defineProps({
  api: { type: Function, required: true },
  chapters: { type: Array, default: () => [] },
  quality: { type: Object, default: () => ({}) },
  // 从列表里某一章的“审阅”按钮进来时，中栏直接开这一章（2026-11-08）。
  initialChapter: { type: Number, default: 1 },
  // 透传给内联编辑器：self 引擎下段落重写不可用（按钮禁用 + 说明）
  selfEngine: { type: Boolean, default: false },
  // 外部写盘计数器（问题总账第 7 条）：历史回退 / 整章重写后，中栏编辑器要按盘上重读。
  // 不传下去 = 审阅台上显示的还是回退前的稿子（“两份真源”最典型的一处）。
  epoch: { type: Number, default: 0 },
});
const emit = defineEmits(["say"]);

const n = ref(props.initialChapter > 0 ? props.initialChapter : 1);
const outline = ref({ loading: false, content: "", error: "" });
const ledger = ref({ loading: false, data: null, error: "" });
// 设定卡（2026-11-05，照 SP-1026 的工作台补）：右栏要能同时看到
// “这一章用到哪些设定卡”，否则改正文时还得切到设定页签去查人。
const setting = ref(null);
const appear = ref({});
// 切章前的未保存拦截（2026-11-05）：编辑器里改到一半点“下一章”，此前会直接
// 换章、改动无声消失（顶部只写了一行灰字提醒，等于没拦）。现在先问，再切。
const editorRef = ref(null);
const pendingSwitch = ref(null);

/* ---------- 栏宽（B7，2026-11-06）：让正文成为主视觉 ----------
 * 用户原话“正文不是主视觉”。先量后改（Temp/probe_b7.py 真渲染读数）：
 *   1680 视口 → 审阅台只有 1230 宽（外层 `.content` 卡在 1320），左 220 + 右 280 一夹，
 *   正文列 710；阅读/批注态再减编辑器侧栏 240 → 只剩 408px ≈ **27 字/行**。
 *   而 1920 视口下审阅台**还是** 1230 —— 视口再宽也没用，是外层上限，不是栏宽。
 *
 * 所以三处一起改（任何一处单独改都不够）：
 *   ① 审阅台打开时 `.content` 放宽到 1560（只影响这一视图，不动其它页面的栅格）；
 *   ② 左章列表 / 右依据栏都能收起，状态记 localStorage（下次还是你上次的布局）；
 *   ③ 窗口不够宽（审阅台 < 1220px，正文算下来不足 45 字/行）时**自动收右栏**，
 *      但不覆盖用户手动选择（手动展开过就尊重），且给出可点的解释。
 * 正文列自己有 46 汉字测量上限（ChapterEditor），免得宽屏拉成 70+ 字/行 —— 那是另一头的不适。
 */
const LEFT_KEY = "mofang_desk_left";
const RIGHT_KEY = "mofang_desk_right";
const leftOpen = ref(localStorage.getItem(LEFT_KEY) !== "0");
const rightOpen = ref(localStorage.getItem(RIGHT_KEY) !== "0");
const rightTouched = ref(localStorage.getItem(RIGHT_KEY) != null);
const deskEl = ref(null);
const deskW = ref(0);
const autoNarrow = computed(() => deskW.value > 0 && deskW.value < 1100);
// 用户手动动过 → 完全按他的选择；没动过 → 窄了就自动收右栏（宽度省下来给正文）。
// ⚠️ 这里别写成 `|| rightTouched`：那等于“动过就永远显示”，点收起没反应（2026-11-06 实测抓到）。
const rightShown = computed(() => (rightTouched.value ? rightOpen.value : !autoNarrow.value));
function toggleLeft() {
  leftOpen.value = !leftOpen.value;
  localStorage.setItem(LEFT_KEY, leftOpen.value ? "1" : "0");
}
/* 待改清单展开 → 自动收起依据栏（2026-11-25）：中栏在 1440 下只有 660，
   两个侧栏同时开的话正文只剩 372px。收起不回头自动展开，避免来回抖。 */
function onQueueToggle(open) {
  if (open && rightShown.value) {
    rightTouched.value = true;
    rightOpen.value = false;
    localStorage.setItem(RIGHT_KEY, "0");
  }
}
function toggleRight() {
  // 先按“当前显示状态”取反，再改 touched —— 反了的话状态已经被 touched 改写，
  // 读到的 rightShown 是改后的值，点击会变成空操作（2026-11-06 实测踩到）。
  const next = !rightShown.value;
  rightTouched.value = true;
  rightOpen.value = next;
  localStorage.setItem(RIGHT_KEY, next ? "1" : "0");
}
let deskRO = null;
onUnmounted(() => { if (deskRO) deskRO.disconnect(); });

function requestChapter(x) {
  if (!x || x === n.value) return;
  if (editorRef.value && editorRef.value.dirty) {
    pendingSwitch.value = x;
    return;
  }
  n.value = x;
}
async function saveThenSwitch() {
  try { await editorRef.value?.save?.(); } catch (e) { /* 保存失败就不切，错误在编辑器里 */ return; }
  if (editorRef.value && editorRef.value.dirty) return;
  const t = pendingSwitch.value;
  pendingSwitch.value = null;
  if (t) n.value = t;
}
function discardThenSwitch() {
  const t = pendingSwitch.value;
  pendingSwitch.value = null;
  if (t) n.value = t;
}

async function loadSettingCards() {
  const r = await props.api("/setting/current");
  setting.value = (r.status === 200 && r.data && r.data.ok) ? (r.data.setting || null) : null;
  const a = await props.api("/setting/appearances");
  // ⚠️ 形状是 {ok, alias, generated_at, total_chapters, characters:{名字:{per_chapter}}, new_candidates}。
  // 第一版把**顶层**每个键当角色遍历（characters 是个 dict，没有 per_chapter）→ 恒为 0 个角色。
  // 角色表在 `.characters` 下面（2026-11-05 用户实测“本章出场 0 个角色”抓出）。
  if (a.status === 200 && a.data && a.data.ok) {
    const src = a.data.characters && typeof a.data.characters === "object"
      ? a.data.characters : {};
    const out = {};
    for (const [k, v] of Object.entries(src)) {
      if (!v || typeof v !== "object") continue;
      out[k] = v;
    }
    appear.value = out;
  } else {
    appear.value = {};
  }
}

// 本章出场的设定卡：appearances 的 per_chapter 里有这一章，就算出场。
const chapterCards = computed(() => {
  const per = {};
  for (const [name, st] of Object.entries(appear.value || {})) {
    const hits = (st && st.per_chapter && st.per_chapter[String(n.value)]) || 0;
    if (!hits) continue;
    const card = ((setting.value || {}).characters || [])
      .find((c) => c && (c.name === name || (Array.isArray(c.alias) && c.alias.includes(name))));
    per[name] = { name, hits, level: (st && st.level) || "background",
                  kind: (card && (card.type || card.kind)) || "人物",
                  alias: (card && Array.isArray(card.alias) && card.alias) || [] };
  }
  return Object.values(per).sort((a, b) => (b.hits || 0) - (a.hits || 0));
});

const chapterOptions = computed(() => props.chapters || []);

function qualityOf(no) {
  const q = props.quality ? props.quality[no] : null;
  return q == null ? null : q;
}
// 章状态点（照 SP-1026 的三色点）：绿=润色稿在、橙=只有检查稿、灰=只有原稿
function dotClass(c) {
  const f = c.files || {};
  if (f.refined) return "bg-[color:var(--ok)]";
  if (f.checked) return "bg-[color:var(--warn)]";
  return "bg-[color:var(--border)]";
}
function dotTitle(c) {
  const f = c.files || {};
  if (f.refined) return "润色稿已就绪";
  if (f.checked) return "只有检查稿，未润色";
  return "只有原稿";
}

function qualityClass(q) {
  if (q == null) return "text-[color:var(--muted)]";
  if (q >= 7) return "text-[color:var(--ok)]";
  if (q >= 4) return "text-[color:var(--warn)]";
  return "text-[color:var(--bad)]";
}

async function loadOutline() {
  outline.value = { loading: true, content: "", error: "" };
  const r = await props.api("/outline/chapters/get?n=" + n.value);
  if (r.status === 200 && r.data && r.data.ok) {
    outline.value = { loading: false, content: r.data.content || "", error: "" };
  } else {
    outline.value = {
      loading: false, content: "",
      error: (r.data && r.data.error) || "这一章还没有大纲（它可能不在滚动规划窗口内，写到跟前才会补）",
    };
  }
}

/* 上下文包（2026-11-05，SP-1026）：这一章写作时到底注入了什么。
   数据来自 GET /chapters/context，与 stage4 用的是同一份 memory_policy 统计 ——
   面板不再自己算一遍“大概多少”。 */
const ctx = ref({ loading: false, data: null, error: "" });
const ctxOpen = ref(false);
async function loadContext() {
  ctx.value = { loading: true, data: null, error: "" };
  const r = await props.api("/chapters/context?n=" + n.value);
  if (r.status === 200 && r.data && r.data.ok) {
    ctx.value = { loading: false, data: r.data, error: "" };
  } else {
    ctx.value = { loading: false, data: null,
                  error: (r.data && r.data.error) || "读取这一章的资料清单失败" };
  }
}
const ctxSummary = computed(() => (ctx.value.data && ctx.value.data.summary) || null);
function dimText(by) {
  const L = { foreshadow: "伏笔", character: "角色", state: "状态", relation: "关系" };
  const parts = Object.entries(by || {}).map(([k, v]) => (L[k] || k) + (v || 0));
  return parts.length ? parts.join(" / ") : "无";
}

async function loadLedger() {
  ledger.value = { loading: true, data: null, error: "" };
  const r = await props.api("/review/ledger?chapter=" + n.value);
  if (r.status === 200 && r.data && r.data.ok) {
    // 单章查询返回 {ok, chapter, dims, aesthetic, complete, ...}；汇总查询是另一个形状。
    // 这里只认单章形状，拿不到就明说"未评"，不拿汇总数据冒充单章。
    const d = r.data;
    const single = d.chapter != null && (d.dims || d.aesthetic);
    ledger.value = single
      ? { loading: false, data: d, error: "" }
      : { loading: false, data: null, error: "这一章还没有七维评审（从七个角度做的检查，阶段 5 跑过才有）" };
  } else {
    ledger.value = {
      loading: false, data: null,
      error: (r.data && r.data.error) || "读取评审账本失败",
    };
  }
}

const scoredDims = computed(() => {
  const d = (ledger.value.data && ledger.value.data.dims) || {};
  return Object.entries(d).map(([k, v]) => ({
    code: k,
    label: (v && v.label) || k,
    score: v && typeof v.score === "number" ? v.score : null,
    note: (v && (v.reason || v.note)) || "",
    quote: (v && v.quote) || "",
  }));
});
const aestheticItems = computed(() => {
  const a = (ledger.value.data && ledger.value.data.aesthetic) || {};
  return Object.entries(a).map(([k, v]) => ({
    code: k,
    label: (v && v.label) || k,
    score: v && typeof v.score === "number" ? v.score : null,
    note: (v && (v.reason || v.note)) || "",
  }));
});

function go(delta) {
  const i = chapterOptions.value.findIndex((c) => c.n === n.value);
  const target = chapterOptions.value[i + delta];
  if (target) requestChapter(target.n);
}
const canPrev = computed(() => {
  const i = chapterOptions.value.findIndex((c) => c.n === n.value);
  return i > 0;
});
const canNext = computed(() => {
  const i = chapterOptions.value.findIndex((c) => c.n === n.value);
  return i >= 0 && i < chapterOptions.value.length - 1;
});

watch(n, () => { loadOutline(); loadLedger(); loadContext(); });

onMounted(() => {
  if (chapterOptions.value.length) n.value = chapterOptions.value[0].n;
  loadOutline();
  loadLedger();
  loadContext();
  loadSettingCards();
  // 量的是审阅台自身的宽度（不是视口）：内容区上限一变，这套判据自动跟着变，
  // 不需要再维护一份“多少 px 视口该收哪栏”的魔数表。
  if (typeof ResizeObserver !== "undefined" && deskEl.value) {
    deskRO = new ResizeObserver((ents) => { deskW.value = ents[0].contentRect.width; });
    deskRO.observe(deskEl.value);
  }
});
</script>

<template>
  <div class="desk flex h-[calc(100vh-210px)] min-h-[420px] gap-3 text-[13px]" ref="deskEl">
    <!-- 左：章列表（可收起，见下方 `.desk-rail`） -->
    <aside v-if="leftOpen" class="desk-left flex min-h-0 w-[200px] flex-none flex-col">
      <div class="desk-left-head mb-1.5 flex items-baseline gap-2">
        <b>章节</b>
        <span class="meta">{{ chapterOptions.length }} 章</span>
      </div>
      <div class="desk-chap-list flex-1 overflow-auto rounded-lg border border-[color:var(--border)]">
        <button v-for="c in chapterOptions" :key="c.n" class="desk-chap flex w-full cursor-pointer items-center gap-2 border-0 border-b border-[color:var(--border)] bg-transparent px-2.5 py-1.5 text-left text-[13px] text-[color:var(--ink)] hover:bg-[rgba(107,138,253,0.08)]"
                :class="c.n === n ? 'bg-[rgba(107,138,253,0.16)] font-semibold' : ''" @click="requestChapter(c.n)">
          <span class="desk-chap-dot h-[7px] w-[7px] flex-none rounded-full bg-[color:var(--border)]" :class="dotClass(c)" :title="dotTitle(c)"></span>
          <span class="desk-chap-no w-[22px] flex-none text-right text-xs text-[color:var(--muted)]">{{ c.n }}</span>
          <span class="desk-chap-name flex-1">第 {{ c.n }} 章</span>
          <span v-if="qualityOf(c.n) != null" class="pill" :class="qualityClass(qualityOf(c.n))">
            {{ qualityOf(c.n) }}
          </span>
        </button>
        <div v-if="!chapterOptions.length" class="meta desk-empty p-2.5 leading-[1.7]">
          还没有章节。先在“流水线”跑阶段 4，或者去“章节”点一下“重新探测”。
        </div>
      </div>
    </aside>

    <!-- 中：正文 + 批注（复用章节编辑器，内联形态） -->
    <section class="desk-mid flex min-w-0 flex-1 flex-col">
      <template v-if="chapterOptions.length">
        <div class="desk-mid-head mb-1.5 flex flex-wrap items-center gap-2">
          <UiButton class="desk-toggle flex-none" :title="leftOpen ? '收起章列表，正文更宽' : '展开章列表'"
                  @click="toggleLeft">{{ leftOpen ? "⇤ 章列表" : "⇥ 章列表" }}</UiButton>
          <UiButton :disabled="!canPrev" @click="go(-1)">← 上一章</UiButton>
          <b>第 {{ n }} 章</b>
          <UiButton :disabled="!canNext" @click="go(1)">下一章 →</UiButton>
          <span class="spacer"></span>
          <span v-if="autoNarrow && !rightShown" class="meta">窗口较窄，依据栏已自动收起</span>
          <!-- 这行提示原来常驻，把“依据栏”按钮挤到了第二行（2026-11-25 截图目检）。
               它说的事已经有兜底：有未保存改动时，`.desk-unsaved` 会拦住切章并给三个出口；
               编辑器头部也有“未保存”标记。常驻一句反而占掉一行高度，删掉。 -->
          <UiButton class="desk-toggle flex-none" :title="rightShown ? '收起写作依据栏，正文更宽' : '展开写作依据栏（大纲 / 出场 / 七维）'"
                  @click="toggleRight">{{ rightShown ? "依据栏 ⇥" : "⇤ 依据栏" }}</UiButton>
        </div>
        <div class="desk-mid-body flex min-h-0 flex-1">
          <!-- 未保存拦截条：切章/翻章前出现，三个按钮就是全部出口 -->
          <div v-if="pendingSwitch != null" class="desk-unsaved mb-1.5 flex flex-wrap items-center gap-2 rounded-lg border border-[color:var(--warn)] bg-[rgba(184,134,11,0.08)] px-2.5 py-1.5 text-[13px]">
            <b>这一章有未保存的改动</b>
            <span class="meta">切到第 {{ pendingSwitch }} 章前先决定怎么处理</span>
            <span class="spacer"></span>
            <UiButton @click="pendingSwitch = null">留在这章</UiButton>
            <UiButton variant="danger-ghost" @click="discardThenSwitch">丢弃改动并切换</UiButton>
            <UiButton variant="primary" @click="saveThenSwitch">保存并切换</UiButton>
          </div>
          <ChapterEditor ref="editorRef" :api="api" :n="n" :self-engine="selfEngine" :epoch="epoch" embedded
                         @say="(m) => emit('say', m)" @queue="onQueueToggle" />
        </div>
      </template>
      <!-- 没有章节时不渲染编辑器：否则它会对不存在的章反复报 404，
           让人以为编辑器坏了（实际是这本还没写到那一步）。 -->
      <div v-else class="desk-empty-mid m-auto max-w-[420px] rounded-[10px] border border-dashed border-[color:var(--border)] px-5 py-[18px] leading-[1.9]">
        <b>还没有可以审阅的章节</b>
        <div class="meta">
          先在“流水线”跑阶段 4（逐章写作），或者到“章节 → 列表”用“导入 Word 稿”
          把已有稿件当作已写好的章节导进来。
        </div>
        <div class="meta">
          导好后回到这里，左栏会出现章列表，中栏可以直接改正文、按段落提批注。
        </div>
      </div>
    </section>

    <!-- 右：写作依据（大纲 + 七维评审）。可收起：窗口不宽时它会把正文挤到 27 字/行。 -->
    <!-- 右栏宽度 250 → 300（2026-12-02）：250px 时里面“用到 6 条 · 未回收伏笔 1”
         这种 meta 和后置的“0/2600 字 · 检索 0/2400 字”会被压成两行甚至拆字
         （“检/索”）。右栏装的是资料/摘要/评审三块内容，250px 确实不够。
         用 min-w 而不是写死 w-：窄窗口下允许它先缩到 280 再触发整体换行。 -->
    <aside v-if="rightShown" class="desk-right flex w-[300px] min-w-[280px] flex-none flex-col gap-2.5 overflow-auto">
      <div class="desk-block rounded-lg border border-[color:var(--border)] px-3 py-2.5">
        <div class="desk-block-title mb-1.5 flex items-center gap-1.5 font-semibold">
          本章出场
          <span class="meta">{{ chapterCards.length }} 个角色</span>
        </div>
        <div v-if="!chapterCards.length" class="meta desk-dims-note mt-2 leading-[1.6]">
          这一章还没有出场统计（<code>appearances.json</code> 由阶段 4 每章完成后更新）。
        </div>
        <div v-else class="desk-cards stack">
          <div v-for="c in chapterCards" :key="c.name" class="desk-card flex items-baseline gap-2 text-[13px]">
            <span class="desk-card-dot h-1.5 w-1.5 flex-none rounded-full bg-[color:var(--muted)]" :class="c.level === 'major' ? 'bg-[color:var(--accent)]' : (c.level === 'minor' ? 'bg-[color:var(--warn)]' : 'bg-[color:var(--muted)]')"></span>
            <span class="desk-card-name flex-1">{{ c.name }}</span>
            <span class="desk-card-meta flex-none text-xs text-[color:var(--muted)]">{{ c.kind }} · 出场 {{ c.hits }} 次</span>
          </div>
        </div>
      </div>

      <div class="desk-block rounded-lg border border-[color:var(--border)] px-3 py-2.5">
        <!-- 2026-12-02：加 flex-wrap。原来只有 flex（不换行），标题文字和后面
             那个长 meta（“用到 6 条 · 未回收伏笔 1”）挤在一行里，
             右栏一窄就把“这一章带了哪些资料”压成两行、“检索”拆成“检/索”。 -->
        <div class="desk-block-title mb-1.5 flex flex-wrap items-center gap-x-1.5 gap-y-0.5 font-semibold">
          这一章带了哪些资料
          <span class="meta" v-if="ctxSummary">用到 {{ ctxSummary.recalled }} 条 · 未回收伏笔 {{ ctxSummary.open_foreshadows }}</span>
        </div>
        <div v-if="ctx.loading" class="meta">读取中…</div>
        <div v-else-if="!ctx.data" class="meta">{{ ctx.error }}</div>
        <template v-else-if="ctxSummary">
          <div class="desk-ctx-grid grid gap-2 [grid-template-columns:repeat(auto-fit,minmax(96px,1fr))]">
            <div class="desk-ctx-item flex min-w-0 flex-col gap-px rounded-[7px] border border-[color:var(--border)] bg-[color-mix(in_srgb,var(--accent)_8%,transparent)] px-2 py-1.5">
              <b>{{ ctxSummary.recalled }}</b><span>用到的设定卡</span>
              <em>{{ dimText(ctxSummary.by_dim) }}</em>
            </div>
            <div class="desk-ctx-item flex min-w-0 flex-col gap-px rounded-[7px] border border-[color:var(--border)] bg-[color-mix(in_srgb,var(--accent)_8%,transparent)] px-2 py-1.5">
              <b>{{ ctxSummary.open_foreshadows }}</b><span>未回收伏笔</span>
              <em v-if="ctxSummary.stale_foreshadows">{{ ctxSummary.stale_foreshadows }} 条过期没回收</em>
              <em v-else>没有过期的</em>
            </div>
            <div class="desk-ctx-item flex min-w-0 flex-col gap-px rounded-[7px] border border-[color:var(--border)] bg-[color-mix(in_srgb,var(--accent)_8%,transparent)] px-2 py-1.5">
              <b>{{ ctxSummary.chars }}</b><span>上下文字数</span>
              <em v-if="ctxSummary.budget">
                前情摘要 {{ ctxSummary.allocated ? ctxSummary.allocated.rolling : 0 }}/{{ ctxSummary.budget.rolling_chars }} 字
                · 检索 {{ ctxSummary.allocated ? ctxSummary.allocated.recall : 0 }}/{{ ctxSummary.budget.recall_chars }} 字
              </em>
            </div>
          </div>
          <div v-if="ctxSummary.candidates" class="meta desk-dims-note mt-2 leading-[1.6]">
            找到 {{ ctxSummary.candidates }} 条，超出字数上限没放进来 {{ ctxSummary.dropped }} 条；
            前情摘要用了 {{ ctxSummary.rolling_chapters }} 章<template v-if="ctxSummary.rolling_omitted">（另有 {{ ctxSummary.rolling_omitted }} 章被裁）</template>。
          </div>
          <UiButton @click="ctxOpen = !ctxOpen">
            {{ ctxOpen ? "收起明细" : "看注入了哪几条" }}
          </UiButton>
          <div v-if="ctxOpen" class="desk-ctx-list mt-1.5 flex flex-col gap-[5px]">
            <div v-for="(c, i) in ctx.data.recalled" :key="i" class="desk-ctx-row text-[13px] leading-[1.6]">
              <span class="pill">{{ { foreshadow: '伏笔', character: '角色', state: '状态', relation: '关系' }[c.dim] || c.dim }}</span>
              <span class="desk-ctx-text [overflow-wrap:anywhere]">{{ c.text }}</span>
              <span class="meta">{{ c.why }}</span>
            </div>
            <div v-if="!ctx.data.recalled || !ctx.data.recalled.length" class="meta">
              这一章没有检索到相关历史 —— 不是漏了：找到的内容都和本章大纲关系不够近。
            </div>
          </div>
          <div v-if="ctx.data.hint" class="meta desk-dims-note mt-2 leading-[1.6]">{{ ctx.data.hint }}</div>
        </template>
      </div>

      <div class="desk-block rounded-lg border border-[color:var(--border)] px-3 py-2.5">
        <div class="desk-block-title mb-1.5 flex items-center gap-1.5 font-semibold">这一章本来要写成什么</div>
        <div v-if="outline.loading" class="meta">读取中…</div>
        <div v-else-if="outline.content" class="desk-outline max-h-[300px] overflow-auto whitespace-pre-wrap break-words text-[13px] leading-[1.75]">{{ outline.content }}</div>
        <div v-else class="meta">{{ outline.error }}</div>
      </div>

      <div class="desk-block rounded-lg border border-[color:var(--border)] px-3 py-2.5">
        <div class="desk-block-title mb-1.5 flex items-center gap-1.5 font-semibold">
          七维评审
          <span v-if="ledger.data && ledger.data.complete === false" class="pill st-warn">不完整</span>
        </div>
        <div v-if="ledger.loading" class="meta">读取中…</div>
        <template v-else-if="ledger.data">
          <div class="desk-dims stack">
            <div v-for="d in scoredDims" :key="d.code" class="desk-dim flex items-baseline gap-2 text-[13px]">
              <span class="desk-dim-label flex-1">{{ d.label }}</span>
              <span v-if="d.score != null" class="desk-dim-score w-[34px] flex-none text-right tabular-nums" :class="qualityClass(d.score)">{{ d.score }}</span>
              <span v-else class="desk-dim-score na">未举证</span>
            </div>
          </div>
          <div v-if="aestheticItems.length" class="desk-dims desk-dims-aes stack">
            <div v-for="d in aestheticItems" :key="d.code" class="desk-dim flex items-baseline gap-2 text-[13px]">
              <span class="desk-dim-label flex-1">{{ d.label }}</span>
              <span v-if="d.score != null" class="desk-dim-score w-[34px] flex-none text-right tabular-nums" :class="qualityClass(d.score)">{{ d.score }}</span>
              <span v-else class="desk-dim-score na">未举证</span>
            </div>
          </div>
          <div class="meta desk-dims-note mt-2 leading-[1.6]">
            “未举证”= 模型给的引句在本章原文里找不到，这一维**不计分**（不是扣分）。
          </div>
        </template>
        <div v-else class="meta">{{ ledger.error }}</div>
      </div>
    </aside>
  </div>
</template>
