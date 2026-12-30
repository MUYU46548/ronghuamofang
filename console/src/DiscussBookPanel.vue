<script setup>
/**
 * 写作讨论（书级讨论面）· 2026-12-02 立项 / 2026-12-03 重做
 *
 * ## 这次重做解决了什么（作者 2026-12-03 的七条里，五条落在这个页）
 *
 * 1. **内容明明有、界面说没有**：后端 `/discuss/read` 对 `chapter=book` 直接
 *    400（`int("book")`），列表写“4 轮”、正文区永远“这条讨论还没有内容”。
 *    后端已修（`discuss_thread.handle_discuss_read` 走 `_scope`）；
 *    前端也不再只吃一段裸 markdown，而是按 `messages[]` 一条一条渲染。
 * 2. **右侧没有滚动条、也拉不动**：对话区以前靠 `height: calc(100vh - 260px)`
 *    猜高度，按钮被抽屉盖住；现在整页是“列表 / 会话 / 仪表盘”三栏，
 *    会话区 `flex:1 + min-height:0 + overflow:auto`，滚动条显式画出来。
 * 3. **“在下面点、点完上面又被藏起来”**：结论区原来是 absolute 覆盖层，
 *    展开就压住对话与输入框。现在它是右栏的一张卡，展开只滚动它自己。
 * 4. **写作讨论不可用的真正原因**：没有连接态、没有会话信息、没有 token 与时长、
 *    没有排版。现在右栏常驻“连接 / 会话 / 消耗”三张卡，正文按角色气泡 + Markdown。
 * 5. **看不见 AI 正在说什么**：接 `/stream/{job}`，边写边显示（与章级讨论同一套）。
 *
 * ## 视觉形态
 *
 * 作者 2026-12-02 选 B 时说的是“底部抽屉往下面展开、不要挤掉中间的对话窗口”。
 * 2026-12-03 真机反馈是“点完上面又被藏起来了，极度难受”—— 覆盖式抽屉本身违背了
 * 他要的“同时看见”。所以结论改成**右栏卡片**：对话区高度固定、结论区自己滚，
 * 两者互不遮挡。这比“覆盖但不压实”更接近他的原话（“不用挤掉”）。
 *
 * ## 与章级讨论的区别（后端按方案 D 实现）
 *
 * | | 章级 | 这里（书级） |
 * |---|---|---|
 * | 位置 | `data/discuss/03/` | `data/discuss/book/` |
 * | 读什么 | 本章大纲 + 正文 + 章约束 | 已答内容 + 设定 + 大纲 + 旧结论 |
 * | 证据 | quote 必须命中原文 | **禁止 quote**（没有原文可引） |
 */
import { ref, computed, onMounted, onUnmounted, nextTick } from "vue";
import { API } from "./apiBase.js";
import { renderMarkdown } from "./md.js";
import UiButton from "./components/ui/UiButton.vue";
import DiscussOptions from "./components/DiscussOptions.vue";
import DiscussEvidenceReport from "./components/DiscussEvidenceReport.vue";
import BriefingPanel from "./BriefingPanel.vue";
import CritiquePanel from "./CritiquePanel.vue";
import QaPanel from "./QaPanel.vue";
import PreWritePanel from "./PreWritePanel.vue";

const props = defineProps({
  api: { type: Function, default: null },
});
const emit = defineEmits(["say"]);

function say(m) { emit("say", m); }

function call(path, method = "GET", body = null) {
  const fn = props.api || API;
  return fn(path, method, body);
}

function payload(r) {
  if (!r) return {};
  if (r.data && typeof r.data === "object") return r.data;
  return {};
}

// ---------------------------------------------------------------- 状态
const threads = ref([]);
const picked = ref("");
const text = ref("");
const busy = ref(false);
const aiBusy = ref(false);
const aiJob = ref("");
const aiRaw = ref("");          // 流式原文（JSON 未闭合，展示前要抽 text）
const aiNote = ref("");
const aiStartedAt = ref(0);
const aiTick = ref(0);          // 每秒自增，驱动“已用时”重算
const err = ref("");
const newTopic = ref("");
const specInfo = ref(null);
// 从零出大纲（2026-12-05）：先预检（只读），预检过了再点一次才真跑（会调模型）。
const outlinePre = ref(null);
const outlineReady = ref(false);
const outlineJob = ref("");

// 当前讨论的三份数据：机读状态 / 结构化轮次 / 最近一轮 AI 用量
const state = ref({});
const messages = ref([]);
const aiMeta = ref({});
/* DKE v14 吸收（2026-12-21）：最近一轮 AI 若给了 2–4 个改法，经 /discuss/read 的
   options 带回；旧轮次方案不冒充当前候选（API 只认最近一次 AI 轮）。 */
const options = ref([]);
const optionsRound = ref(null);
const nextStep = ref(null);

// 仪表盘：连接（DSH）、本书消耗
const dsh = ref(null);
const dshErr = ref("");
const bookState = ref(null);
/* 成稿期二态（2026-12-30）：服务端 /discuss/list 返回 `draft_ready`（与第三语境
   同一个判据 `discuss_context.book_draft_ready`）；副标题据此说清能不能引原文。 */
const bookDraftReady = ref(false);

const cur = computed(() => threads.value.find((t) => t.topic === picked.value) || null);
const decided = computed(() => (cur.value?.status === "decided"));
const draftKey = computed(() => "mofang_discuss_book_draft_" + (picked.value || "_"));

const engine = computed(() => String(bookState.value?.engine || "").toLowerCase());
const engineLabel = computed(() => {
  if (engine.value === "dsh") return "DSH 后台执行";
  if (engine.value === "self") return "自任务（不调模型）";
  return engine.value || "读取中";
});
const agentMode = computed(() => !!bookState.value?.agent_mode);
const budget = computed(() => bookState.value?.budget || {});
const tokensUsed = computed(() => Number(budget.value.tokens_used || 0));
const tokenLimit = computed(() => Number(budget.value.token_limit?.max_total_tokens
  || budget.value.token_limit || 0));
const tokenPct = computed(() => {
  if (!tokenLimit.value) return null;
  return Math.round((tokensUsed.value / tokenLimit.value) * 1000) / 10;
});

/** DSH 三端诊断里最该被看见的那一行（不把整张表糊上来）。 */
const dshLine = computed(() => {
  const d = dsh.value;
  if (!d) return dshErr.value || "读取中…";
  const ver = d.dsh?.version ? "v" + d.dsh.version : "版本读不到";
  const prof = d.profile?.name ? "profile " + d.profile.name : "profile 未知";
  return "DSH " + ver + " · " + prof;
});
const pluginLine = computed(() => {
  const p = dsh.value?.plugin;
  if (!p) return "";
  if (!p.version) return "墨坊插件未安装（诊断只说 DSH 在不在，不影响本页读写）";
  return "插件 v" + p.version + (p.in_bundles ? "（已进 bundles）" : "（未进 bundles，不会加载）");
});
const dshBad = computed(() => (dsh.value?.checks || []).filter((c) => c.status === "bad"));

/** 本讨论的“跨度”（首轮到最近一轮），人话。 */
function humanSpan(ms) {
  if (!ms || ms < 0) return "—";
  const min = Math.floor(ms / 60000);
  if (min < 1) return "不到 1 分钟";
  if (min < 60) return min + " 分钟";
  const h = Math.floor(min / 60);
  if (h < 24) return h + " 小时 " + (min % 60) + " 分钟";
  return Math.floor(h / 24) + " 天 " + (h % 24) + " 小时";
}
function tsOf(s) {
  const t = Date.parse(String(s || ""));
  return Number.isFinite(t) ? t : 0;
}
const spanText = computed(() => {
  const msgs = messages.value;
  if (msgs.length < 2) return "—";
  const a = tsOf(msgs[0].at);
  const b = tsOf(msgs[msgs.length - 1].at);
  return a && b ? humanSpan(b - a) : "—";
});
const aiRounds = computed(() => messages.value.filter((m) => m.role === "ai").length);
const usage = computed(() => {
  const u = aiMeta.value?.usage || {};
  const tin = Number(u.prompt_tokens || u.input_tokens || 0);
  const tout = Number(u.completion_tokens || u.output_tokens || 0);
  if (!tin && !tout) return null;
  return { tin, out: tout, total: Number(u.total_tokens || (tin + tout)) };
});
const aiElapsed = computed(() => {
  if (!aiBusy.value || !aiStartedAt.value) return 0;
  // aiTick 只用于触发重算
  void aiTick.value;
  return Math.floor((Date.now() - aiStartedAt.value) / 1000);
});

// ---------------------------------------------------------------- 草稿
let draftTimer = null;
function keepDraft() {
  try { localStorage.setItem(draftKey.value, text.value); } catch (e) { /* 忽略 */ }
}
function loadDraft() {
  try { text.value = localStorage.getItem(draftKey.value) || ""; } catch (e) { text.value = ""; }
}

// ---------------------------------------------------------------- 读
async function loadList() {
  err.value = "";
  try {
    const r = await call("/discuss/list?chapter=book");
    const d = payload(r);
    const all = d.threads || d.items || [];
    threads.value = all.filter((t) => String(t.chapter) === "book");
    bookDraftReady.value = !!d.draft_ready;
    if (!picked.value && threads.value.length) picked.value = threads.value[0].topic;
    if (picked.value && !threads.value.some((t) => t.topic === picked.value)) {
      picked.value = threads.value[0]?.topic || "";
    }
  } catch (e) {
    err.value = "读取讨论列表失败：" + String(e).slice(0, 120);
  }
}

async function loadThread(forceBottom = false) {
  if (!picked.value) {
    state.value = {}; messages.value = []; aiMeta.value = {};
    options.value = []; optionsRound.value = null;
    return;
  }
  try {
    const r = await call("/discuss/read?chapter=book&topic=" + encodeURIComponent(picked.value));
    const d = payload(r);
    if (r.status !== 200) {
      state.value = {};
      messages.value = [];
      aiMeta.value = {};
      options.value = [];
      optionsRound.value = null;
      err.value = d.error || ("读取讨论失败：HTTP " + r.status);
      return;
    }
    state.value = d.state || {};
    messages.value = Array.isArray(d.messages) ? d.messages : [];
    aiMeta.value = d.ai || {};
    options.value = (d.options && d.options.options) || [];
    optionsRound.value = (d.options && d.options.round) || null;
    nextStep.value = d.next_step || null;
    // 轮询时只在“人本来就在底部”才追新 —— 否则作者往上翻旧轮次会被每 5 秒拽回底部
    await scrollToBottom(forceBottom);
  } catch (e) {
    err.value = "读取讨论失败：" + String(e).slice(0, 120);
  }
}

async function loadSpec() {
  try {
    const r = await call("/briefing/preview");
    specInfo.value = payload(r);
  } catch (e) {
    specInfo.value = null;
  }
}

/** 连接与消耗：都只读；读不到就如实说读不到（不报 0）。 */
async function loadDiagnostics() {
  try {
    const [st, dg] = await Promise.all([
      call("/state"),
      call("/dsh/diagnose").catch(() => null),
    ]);
    if (st && st.status === 200) bookState.value = payload(st);
    if (dg && dg.status === 200 && payload(dg).ok) {
      dsh.value = payload(dg);
      dshErr.value = "";
    } else {
      dshErr.value = "DSH 诊断读不到（不影响聊天，只是一个信息面）";
    }
  } catch (e) {
    dshErr.value = "连接信息读不到：" + String(e).slice(0, 80);
  }
}

async function openThread(t) {
  picked.value = t.topic;
  loadDraft();
  await loadThread(true);
  await loadSpec();
}

// ---------------------------------------------------------------- 写
async function openNew() {
  const topic = newTopic.value.trim();
  if (!topic) { say("先写个讨论主题"); return; }
  busy.value = true;
  try {
    const r = await call("/discuss/open", "POST",
      { chapter: "book", topic, question: "这本书我想写一个什么样的故事？" });
    if (r.status !== 200) {
      say(payload(r).error || ("开题失败：HTTP " + r.status));
      return;
    }
    newTopic.value = "";
    picked.value = topic;
    say("已开题：" + topic);
    await loadList();
    await loadThread(true);
  } finally {
    busy.value = false;
  }
}

async function sayTurn(role) {
  const body = text.value.trim();
  if (!body) { say("先写这一轮要说什么"); return; }
  busy.value = true;
  try {
    const r = await call("/discuss/say", "POST",
      { chapter: "book", topic: picked.value, text: body, role });
    if (r.status !== 200) {
      say(payload(r).error || ("发言失败：HTTP " + r.status));
      return;
    }
    text.value = "";
    keepDraft();
    await loadThread(true);
    await loadList();
  } finally {
    busy.value = false;
  }
}

/** 从流式 JSON 里抽 `text` 字段（与章级讨论同一份口径，别在两边各写一套）。 */
function previewHuman(raw) {
  const s = String(raw || "");
  const m = s.match(/"text"\s*:\s*"((?:[^"\\]|\\.)*)/);
  if (!m) return s;
  const frag = m[1];
  try {
    return JSON.parse('"' + frag + '"');
  } catch (e) {
    return frag.replace(/\\n/g, "\n").replace(/\\"/g, '"').replace(/\\\\/g, "\\");
  }
}
const aiPreview = computed(() => previewHuman(aiRaw.value));

let aiSource = null;
function closeStream() {
  if (aiSource) {
    try { aiSource.close(); } catch (e) { /* 已关闭 */ }
    aiSource = null;
  }
}
function connectStream(jobId) {
  closeStream();
  const es = new EventSource(API + "/stream/" + jobId);
  aiSource = es;
  es.onmessage = (ev) => {
    let m = {};
    try { m = JSON.parse(ev.data); } catch (e) { return; }
    if (m.type === "token") {
      aiRaw.value += m.text || "";
      scrollToBottom(false);
      return;
    }
    if (m.type !== "done") return;
    closeStream();
    endAi();
    const st = m.status || "ok";
    if (st === "ok") {
      say("AI 说完了这一轮");
    } else if (st === "stopped") {
      say("已叫停：这一轮没有记进讨论 —— 写了一半的残片另存着，不会混进正文或设定。");
    } else {
      say("AI 这一轮失败了：" + (m.result || "没有返回原因"));
    }
    loadThread(true);
    loadList();
    loadDiagnostics();
  };
  es.onerror = () => {
    closeStream();
    endAi();
    say("与后台的连接断了（这一轮可能还在跑：稍后刷新看结果，别急着重来一次）");
  };
}

function endAi() {
  aiBusy.value = false;
  aiJob.value = "";
  aiRaw.value = "";
  aiNote.value = "";
  aiStartedAt.value = 0;
}

async function aiTurn() {
  if (aiBusy.value) { await stopAi(); return; }
  if (!picked.value) { say("先选一条讨论（或开题）"); return; }
  closeStream();
  aiBusy.value = true;
  aiRaw.value = "";
  aiNote.value = "正在装配上下文并启动…";
  aiStartedAt.value = Date.now();
  try {
    const r = await call("/discuss/ai_turn", "POST",
      { chapter: "book", topic: picked.value, hint: text.value.trim() });
    const d = payload(r);
    if (r.status === 403 && d.spend_blocked) {
      endAi();
      say(d.error || "这一轮会花钱，需要你在桌面端授权");
      return;
    }
    if (r.status !== 200 && r.status !== 202) {
      endAi();
      say(d.error || ("AI 回合失败：HTTP " + r.status));
      return;
    }
    aiJob.value = d.job_id || "";
    if (d.mode === "self") {
      endAi();
      say(d.message || "自任务模式：已出讨论任务书（没有调用模型）");
      await loadThread(true);
      return;
    }
    if (d.job_id) {
      aiNote.value = "正在写…";
      connectStream(d.job_id);
    } else {
      endAi();
      await loadThread(true);
    }
  } catch (e) {
    endAi();
    say("AI 回合失败：" + String(e).slice(0, 120));
  }
}

async function stopAi() {
  try {
    await call("/stop", "POST", { job_id: aiJob.value });
  } catch (e) { /* 忽略 */ }
  say("已请求叫停这一轮");
}

async function compress() {
  try {
    const r = await call("/discuss/compress", "POST",
      { chapter: "book", topic: picked.value });
    say("压缩结果：" + (payload(r).message || "已处理"));
  } catch (e) {
    say("压缩失败：" + String(e).slice(0, 80));
  }
}

// ---------------------------------------------------------------- 结论 / 定稿
const decideForm = ref({ must: "", must_not: "", voice: "", authority: "", summary: "" });
const decideOpen = ref(false);
const specOpen = ref(false);

/* 写前问询台（D-387，2026-12-07）。**入口只有这一个** ——
   作者问卷 `0-11-0-收尾拍板-20261206` S1=C 的验收线原文：
   “选定后入口只能有一个：不许在流水线/设置里再放第二个‘写前问询台’入口。”
   所以它挂在本页的头部动作区，别处（流水线 / 设置 / 项目页）一律不放。 */
const briefingOpen = ref(false);
function openBriefing() { briefingOpen.value = true; }
const critiqueOpen = ref(false);
/* 写作讨论问答（2026-12-30，问卷 1230 D1=A）：独立问答分区，挂在写作讨论页头部
   动作区（唯一入口，不新增顶层页签）；数据只存墨坊自己（data/qa + data/preferences）。 */
const qaOpen = ref(false);
/* 写前裁定卡 + 事实记录（2026-12-30，P0-1 第二刀）：与 问询台/批评记录/问答
   同一族，只在写作讨论页头部留唯一入口；稿件层与设定层的数据由 PreWritePanel 读。 */
const prewriteOpen = ref(false);

function toggleDecide() {
  decideOpen.value = !decideOpen.value;
  if (decideOpen.value) {
    specOpen.value = true;   // 结论卡展开：定稿表单就在里面
    const c = cur.value?.constraints || {};
    decideForm.value = {
      must: (c.must || []).join("\n"),
      must_not: (c.must_not || []).join("\n"),
      voice: (c.voice || []).join("\n"),
      authority: (c.authority || []).join("\n"),
      summary: cur.value?.summary || "",
    };
    // 表单在右栏底部：展开后把右栏滚到它，别让“就这样定稿”掉到视口外
    nextTick(() => {
      const el = railEl.value;
      if (el) el.scrollTop = el.scrollHeight;
    });
  }
}

async function submitDecide() {
  const lines = (s) => String(s || "").split("\n").map((x) => x.trim()).filter(Boolean);
  const body = {
    chapter: "book",
    topic: picked.value,
    must: lines(decideForm.value.must),
    must_not: lines(decideForm.value.must_not),
    voice: lines(decideForm.value.voice),
    authority: lines(decideForm.value.authority),
    summary: String(decideForm.value.summary || "").trim(),
  };
  if (!body.must.length && !body.must_not.length && !body.voice.length
      && !body.authority.length) {
    say("至少写一条约束（必须做到 / 绝不出现 / 人物口吻 / 裁判源）—— 只写概括不算结论");
    return;
  }
  busy.value = true;
  try {
    const r = await call("/discuss/decide", "POST", body);
    const d = payload(r);
    if (r.status !== 200) { say(d.error || ("定稿失败：HTTP " + r.status)); return; }
    say(d.message || "已定稿");
    decideOpen.value = false;
    await loadList();
    await loadThread(true);
  } finally {
    busy.value = false;
  }
}

async function mergeDiscussions() {
  busy.value = true;
  try {
    const r = await call("/briefing/merge-discuss", "POST", {});
    const d = payload(r);
    if (r.status === 403) { say(d.error || "合并结论会改规格书，只能在桌面端里做"); return; }
    if (r.status !== 200) { say(d.error || ("合并失败：HTTP " + r.status)); return; }
    const st = d.stats || {};
    let m = d.message || "已并进规格书";
    if (st.conflicts) m += "（有 " + st.conflicts + " 处与已填内容冲突，已保留你填的值）";
    say(m);
    await loadSpec();
  } finally {
    busy.value = false;
  }
}

async function writeSpec() {
  try {
    const r = await call("/briefing/apply", "POST", {});
    const d = payload(r);
    if (r.status === 403) { say(d.error || "写设定集只能你在桌面端做"); return; }
    if (r.status !== 200) { say(d.error || ("写入失败：HTTP " + r.status)); return; }
    say(d.message || "已写进设定集");
    await loadSpec();
  } catch (e) {
    say("写入失败：" + String(e).slice(0, 80));
  }
}

// ---------------------------------------------------------------- 从零出大纲
// 作者 2026-12-05：“我手上根本什么都没有，想用讨论功能从头搓一个大纲出来，能做到吗？”
// 原来要接力三次（并进规格书 / 写进设定集 / 去流水线点阶段 2），缺什么也没人说。
// 这里两步：先预检（只读，缺什么直接列出来）→ 确认开始（真跑，会调模型）。
async function toOutline() {
  busy.value = true;
  try {
    const r = await call("/briefing/to-outline", "POST", {});
    const d = payload(r);
    outlinePre.value = d.preflight || null;
    if (r.status === 403) { outlineReady.value = false; say(d.error || "只能在桌面端里做"); return; }
    if (r.status === 400) { outlineReady.value = false; say(d.error || "还差几项，见下面"); return; }
    if (r.status !== 200) { outlineReady.value = false; say(d.error || ("预检失败：HTTP " + r.status)); return; }
    outlineReady.value = true;
    say(d.hint || "预检通过：再点一次“确认开始”");
  } catch (e) {
    say("预检失败：" + String(e).slice(0, 80));
  } finally {
    busy.value = false;
  }
}

async function startOutline() {
  busy.value = true;
  try {
    const r = await call("/briefing/to-outline", "POST", { confirm: true });
    const d = payload(r);
    if (r.status === 403) { say(d.error || "只能在桌面端里做"); return; }
    if (r.status === 202) {
      outlineJob.value = d.job_id || "";
      outlineReady.value = false;
      say("已开始出大纲：阶段 1（设定集）→ 阶段 2（大纲）");
      return;
    }
    if (r.status === 409) { say(d.error || "已有任务在跑，等它结束再点"); return; }
    say(d.error || ("没能开始：HTTP " + r.status));
  } catch (e) {
    say("启动失败：" + String(e).slice(0, 80));
  } finally {
    busy.value = false;
  }
}

// ---------------------------------------------------------------- 展示工具
function fmtTime(s) {
  const t = tsOf(s);
  if (!t) return "";
  const d = new Date(t);
  const p = (n) => String(n).padStart(2, "0");
  return (d.getMonth() + 1) + "-" + p(d.getDate()) + " " + p(d.getHours()) + ":" + p(d.getMinutes());
}
function gapText(i) {
  const cur = messages.value[i];
  const prev = messages.value[i - 1];
  if (!cur || !prev) return "";
  const a = tsOf(prev.at), b = tsOf(cur.at);
  if (!a || !b) return "";
  return "隔 " + humanSpan(b - a);
}
function whoLabel(role) {
  return role === "author" ? "你" : (role === "editor" ? "编辑" : "AI");
}
function whoClass(role) {
  return role === "author" ? "author" : (role === "editor" ? "editor" : "ai");
}
function chars(s) {
  return [...String(s || "")].length;
}

// ---------------------------------------------------------------- 滚动
const threadEl = ref(null);
const railEl = ref(null);
async function scrollToBottom(force = true) {
  await nextTick();
  const el = threadEl.value;
  if (!el) return;
  if (!force) {
    const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 120;
    if (!nearBottom) return;
  }
  el.scrollTop = el.scrollHeight;
}

// ---------------------------------------------------------------- 生命周期
let pollTimer = null;
let tickTimer = null;
onMounted(async () => {
  await loadDiagnostics();
  await loadList();
  loadDraft();
  if (threads.value.length) {
    await loadThread(true);
    await loadSpec();
  }
  // AI 回合是异步的：没有流时也要能看到结果（5 秒）；同时驱动“已用时”
  pollTimer = setInterval(async () => {
    if (!aiBusy.value) return;
    await loadThread(false);   // 轮询不许把正在往上翻的人拽回底部
    await loadDiagnostics();
  }, 5000);
  tickTimer = setInterval(() => { if (aiBusy.value) aiTick.value += 1; }, 1000);
});
onUnmounted(() => {
  closeStream();
  if (pollTimer) clearInterval(pollTimer);
  if (tickTimer) clearInterval(tickTimer);
  if (draftTimer) clearTimeout(draftTimer);
});

function switchTo(t) { openThread(t); }
</script>

<template>
  <div class="db-wrap">
    <!-- 左：讨论列表 -->
    <aside class="db-side">
      <div class="db-side-head">
        <b>讨论</b>
        <span class="pill">{{ threads.length }} 条</span>
        <span style="flex:1"></span>
      </div>
      <div class="db-new">
        <input
          v-model="newTopic"
          class="db-input"
          placeholder="新讨论的主题（例：写什么）"
          @keyup.enter="openNew"
        />
        <UiButton :disabled="busy || !newTopic.trim()" @click="openNew">开题</UiButton>
      </div>
      <ul class="db-list">
        <li
          v-for="t in threads"
          :key="t.topic"
          :class="{ sel: t.topic === picked }"
          @click="switchTo(t)"
        >
          <div class="row1">
            <span class="name">{{ t.topic }}</span>
            <span class="pill" :class="t.status === 'decided' ? 'ok' : 'warn'">
              {{ t.status === "decided" ? "已定稿" : "待定" }}
            </span>
          </div>
          <div class="meta">{{ t.rounds || 0 }} 轮 · {{ fmtTime(t.updated_at) }}</div>
        </li>
        <li v-if="!threads.length" class="meta empty">
          还没有讨论。上面写个主题开题 —— 这里聊的是“写什么”，不属于任何一章。
        </li>
      </ul>
      <div class="db-side-foot meta">
        <span class="db-dot" :class="{ on: engine === 'dsh' }"></span>
        整本书层面 · 不属于任何一章
      </div>
    </aside>

    <!-- 中：会话 -->
    <section class="db-main">
      <header class="db-main-head">
        <b class="db-title">{{ cur ? cur.topic : "写作讨论" }}</b>
        <span v-if="cur" class="pill" :class="decided ? 'ok' : 'warn'">
          {{ decided ? "已定稿" : "待定" }}
        </span>
        <span class="db-chip" :class="{ on: engine === 'dsh' }" :title="dshLine">
          {{ engineLabel }}
        </span>
        <span style="flex:1"></span>
        <div class="db-head-actions">
          <DiscussEvidenceReport :api="api || API" chapter="book" :topic="picked" />
          <!-- 写前问询台：全站唯一入口（D-387 验收线） -->
          <UiButton data-f="open-briefing" @click="openBriefing"
                    title="三层 15 题，把“这本书是什么故事”先问清楚；可选项，不走也能写">
            写前问询台
          </UiButton>
          <UiButton data-f="open-critique" @click="critiqueOpen = true"
                    title="记下否定过的写法与理由；写作前会合并进提示词">
            批评记录
          </UiButton>
          <UiButton data-f="open-qa" @click="qaOpen = true"
                    title="AI 出题：点选 / 改一句 / 否定 / 撕题反问；答完由你点并进讨论定稿或规格书">
            问答
          </UiButton>
          <UiButton data-f="open-prewrite" @click="prewriteOpen = true"
                    title="写前裁定卡与事实记录：逐章填时间、在场、知情、道具、数值、目标与作者原句锁定">
            写前裁定
          </UiButton>
          <UiButton v-if="cur" :disabled="busy || !messages.length" @click="compress"
                    title="把老轮次压成摘要（只动模型视图，讨论原文不改）">压缩老轮次</UiButton>
          <UiButton v-if="cur" @click="toggleDecide"
                    title="把这一轮聊出来的东西收敛成写作约束（你拍板）">
            {{ decideOpen ? "收起定稿" : (decided ? "改定稿" : "定稿") }}
          </UiButton>
          <UiButton v-if="cur && decided" @click="mergeDiscussions"
                    title="把已定稿的讨论并进规格书（只能你本人做）">并进规格书</UiButton>
        </div>
      </header>
      <div class="db-sub meta">
        {{ bookDraftReady
          ? "带着这本书的已答内容 · 设定集 · 大纲当上下文。全书已成稿：可以跨章引原文，证据会标来源。"
          : "带着这本书的已答内容 · 设定集 · 大纲当上下文。写前还没有正文，引不了原文。" }}
      </div>

      <div class="db-thread" ref="threadEl">
        <template v-if="messages.length">
          <div v-for="(m, i) in messages" :key="m.round || i"
               class="db-msg" :class="whoClass(m.role)">
            <div class="db-msg-av" aria-hidden="true">{{ whoLabel(m.role) }}</div>
            <div class="db-msg-body">
              <div class="db-msg-meta">
                <b>{{ whoLabel(m.role) }}</b>
                <span>第 {{ m.round }} 轮</span>
                <span v-if="m.at">{{ fmtTime(m.at) }}</span>
                <span v-if="gapText(i)" class="db-gap">{{ gapText(i) }}</span>
                <span class="db-chars">{{ chars(m.text) }} 字</span>
              </div>
              <div class="db-bubble md-body" v-html="renderMarkdown(m.text)"></div>
            </div>
          </div>
        </template>
        <div v-else-if="!picked" class="db-empty">
          左边选一条讨论，或先开题。
        </div>
        <div v-else class="db-empty">
          这条讨论还没有内容 —— 在下面说一句，或让 AI 先开个头。
        </div>

        <!-- 流式：边写边看见（作者 2026-12-03：“各种对话气泡都在哪里”） -->
        <div v-if="aiBusy" class="db-msg ai db-msg-live">
          <div class="db-msg-av" aria-hidden="true">AI</div>
          <div class="db-msg-body">
            <div class="db-msg-meta">
              <b>AI</b>
              <span class="db-live">{{ aiNote || "正在写…" }}</span>
              <span class="db-chars">{{ aiElapsed }} 秒 · {{ chars(aiPreview) }} 字</span>
            </div>
            <div class="db-bubble md-body is-live">
              <template v-if="aiPreview">{{ aiPreview }}</template>
              <span v-else class="meta">正在等第一个字…</span>
              <span class="db-caret" aria-hidden="true"></span>
            </div>
          </div>
        </div>

        <!-- DKE v14 吸收：AI 给了 2–4 个改法时的方案卡（四行差异 + 风险/依据不足）。 -->
        <DiscussOptions v-if="options.length" :options="options" :round="optionsRound" />
      </div>

      <div class="db-compose">
        <textarea
          v-model="text"
          class="db-textarea"
          rows="2"
          placeholder="先说你的想法；空着就让 AI 接着说。让 AI 说时，这里是给它这一轮的提示。"
          @input="keepDraft"
        ></textarea>
        <div class="db-actions">
          <UiButton variant="primary" :disabled="!picked || busy" @click="aiTurn">
            {{ aiBusy ? "掐断这一轮" : "让 AI 说这一轮" }}
          </UiButton>
          <UiButton :disabled="!picked || busy || !text.trim()" @click="sayTurn('author')">
            以作者身份说
          </UiButton>
          <span style="flex:1"></span>
          <span class="meta">AI 轮走 DSH 订阅，token 照记 —— 见右栏“消耗”</span>
        </div>
      </div>
    </section>

    <!-- 右：仪表盘（连接 / 会话 / 消耗 / 结论） -->
    <aside class="db-rail" ref="railEl">
      <section class="db-card">
        <div class="db-card-head">
          <b>连接</b>
          <span class="pill" :class="engine === 'dsh' ? 'ok' : 'warn'">{{ engineLabel }}</span>
        </div>
        <div class="db-kv"><span>本机服务</span><b>{{ bookState ? "已连上" : "读不到" }}</b></div>
        <div class="db-kv"><span>DSH</span><b :title="dsh?.dsh?.from || ''">{{ dshLine }}</b></div>
        <div v-if="pluginLine" class="db-kv"><span>墨坊插件</span><span class="db-v">{{ pluginLine }}</span></div>
        <div class="db-kv"><span>外部驱动</span><b>{{ agentMode ? "开（外部 Agent 可调）" : "关" }}</b></div>
        <div class="db-kv"><span>模型</span>
          <span class="db-v">{{ aiMeta?.model || "由 DSH profile 决定" }}</span>
        </div>
        <div v-if="dshBad.length" class="db-warn">
          {{ dshBad.map((c) => c.label + "：" + c.detail).join("；") }}
        </div>
      </section>

      <section class="db-card">
        <div class="db-card-head"><b>会话</b>
          <span v-if="cur" class="pill" :class="decided ? 'ok' : 'warn'">{{ decided ? "已定稿" : "待定" }}</span>
        </div>
        <div class="db-kv"><span>轮次</span><b>{{ messages.length }} 轮（AI {{ aiRounds }}）</b></div>
        <div class="db-kv"><span>开始</span><span class="db-v">{{ fmtTime(cur?.created_at) || "—" }}</span></div>
        <div class="db-kv"><span>最近</span><span class="db-v">{{ fmtTime(cur?.updated_at) || "—" }}</span></div>
        <div class="db-kv"><span>跨度</span><span class="db-v">{{ spanText }}</span></div>
        <div v-if="nextStep" class="db-next">
          <span class="db-next-tag">{{ nextStep.role === "ai" ? "轮到 AI" : "轮到你" }}</span>
          <span>{{ nextStep.ask }}</span>
        </div>
      </section>

      <section class="db-card">
        <div class="db-card-head"><b>消耗</b>
          <span class="meta">token 按 DSH 记账</span>
        </div>
        <div class="db-kv"><span>本书已用</span>
          <b v-if="tokenLimit">{{ tokensUsed.toLocaleString() }} / {{ tokenLimit.toLocaleString() }}（{{ tokenPct }}%）</b>
          <span v-else class="db-v">本卷没有设 token 上限</span>
        </div>
        <div class="db-kv"><span>最近一轮 AI</span>
          <span v-if="usage" class="db-v">输入 {{ usage.tin.toLocaleString() }} · 输出 {{ usage.out.toLocaleString() }}</span>
          <span v-else class="db-v">没有记账（旧讨论 / 自任务 / 还没跑过 AI）</span>
        </div>
        <div class="db-kv"><span>这一轮</span>
          <span class="db-v">{{ aiBusy ? aiElapsed + " 秒（进行中）" : (aiMeta?.at ? fmtTime(aiMeta.at) : "—") }}</span>
        </div>
        <div v-if="aiMeta?.finish_reason && aiMeta.finish_reason !== 'stop'" class="db-warn">
          上一轮 finish_reason={{ aiMeta.finish_reason }} —— 可能被截断，读一遍再说
        </div>
      </section>

      <section class="db-card db-card-spec" :class="{ 'is-deciding': decideOpen }">
        <button class="db-card-head db-card-toggle" @click="specOpen = !specOpen"
                :aria-expanded="specOpen ? 'true' : 'false'">
          <span class="db-arrow">{{ specOpen ? "▾" : "▸" }}</span>
          <b>结论 / 规格书</b>
          <span class="pill" v-if="specInfo && specInfo.stats">
            人物 {{ specInfo.stats.characters }} · 设定 {{ specInfo.stats.world }}
            · 伏笔 {{ specInfo.stats.fragments }}
          </span>
          <span style="flex:1"></span>
          <span class="meta">{{ specOpen ? "收起" : "展开" }}</span>
        </button>
        <div v-if="specOpen" class="db-spec-body">
          <!-- 定稿表单：作者拍板的地方 -->
          <div v-if="decideOpen" class="db-decide">
            <div class="db-decide-title">
              <b>定稿</b>
              <span class="meta">写清“必须做到什么 / 绝不出现什么”—— 只有定稿过的讨论才会进规格书</span>
            </div>
            <label class="db-decide-row">
              <span>一句话概括</span>
              <input v-model="decideForm.summary" class="db-input"
                     placeholder="这本书讲的是一个什么样的故事" />
            </label>
            <label class="db-decide-row">
              <span>必须做到</span>
              <textarea v-model="decideForm.must" class="db-textarea" rows="3"
                        placeholder="一行一条：每章至少推进一件具体的事&#10;主角每次选择都要付代价"></textarea>
            </label>
            <label class="db-decide-row">
              <span>绝不出现</span>
              <textarea v-model="decideForm.must_not" class="db-textarea" rows="2"
                        placeholder="一行一条：不写超自然设定&#10;不出现现代网络用语"></textarea>
            </label>
            <label class="db-decide-row">
              <span>人物口吻</span>
              <textarea v-model="decideForm.voice" class="db-textarea" rows="2"
                        placeholder="一行一条：短句为主，少形容词"></textarea>
            </label>
            <label class="db-decide-row">
              <span>裁判源</span>
              <textarea v-model="decideForm.authority" class="db-textarea" rows="2"
                        placeholder="一行一条：正文、设定、年表、旧稿冲突时以哪一层为准"></textarea>
            </label>
            <div class="db-decide-foot">
              <UiButton variant="primary" :disabled="busy" @click="submitDecide">就这样定稿</UiButton>
              <span class="meta">定稿之后才能“并进规格书”</span>
            </div>
          </div>

          <div class="db-spec-scroll">
            <template v-if="specInfo && specInfo.exists">
              <div class="md-body" v-html="renderMarkdown(specInfo.markdown || '')"></div>
            </template>
            <div v-else class="meta db-spec-empty">
              还没有规格书。聊完之后点下面的“写进设定集”就会生成。
            </div>
          </div>
          <div class="db-spec-foot">
            <UiButton variant="primary" @click="writeSpec">写进设定集</UiButton>
            <UiButton :disabled="busy" @click="toOutline"
                      title="先预检：缺什么、该去哪补，直接说">出大纲</UiButton>
            <UiButton v-if="outlineReady" variant="primary" :disabled="busy"
                      @click="startOutline"
                      title="会调用模型：阶段 1（设定集）→ 阶段 2（大纲），约 1–2 次">确认开始</UiButton>
            <span class="meta">写完第一步（归并素材）会因“没有素材但有设定集”直接跳过。</span>
          </div>
          <div v-if="outlinePre && (outlinePre.missing || []).length" class="meta db-spec-empty">
            还差：{{ outlinePre.missing.join("；") }}
          </div>
          <div v-else-if="outlineReady" class="meta db-spec-empty">
            预检通过：讨论 → 规格书 → 设定集 → 阶段 1–2。点“确认开始”才真跑（会调模型）。
          </div>
          <div v-if="outlineJob" class="meta db-spec-empty">
            任务已开始：{{ outlineJob }}（跑完大纲在 data/outline/global.md）
          </div>
        </div>
      </section>
    </aside>

    <div v-if="err" class="db-err">{{ err }}</div>

    <!-- 写前问询台（D-387：并进写作讨论页，不新增页签） -->
    <BriefingPanel :api="call" :open="briefingOpen" @update:open="briefingOpen = $event"
                   @say="say" @saved="() => { loadSpec(); }" />
    <CritiquePanel :api="call" :open="critiqueOpen"
                   @update:open="critiqueOpen = $event" @say="say" />
    <QaPanel :api="call" :open="qaOpen" @update:open="qaOpen = $event"
             @say="say" @merged="loadSpec" />
    <PreWritePanel :api="call" :open="prewriteOpen" @update:open="prewriteOpen = $event" />
  </div>
</template>

<style>
/* ============================================================ 布局
   2026-12-03 重做：三栏（列表 248 / 会话自适应 / 仪表盘 320）。
   整页高度 = 视口 - content 的上下 padding（20+20），**内容不靠窗口滚动**：
   会话区和右栏各自滚，滚动条显式画出来（作者原话“右侧没有任何滚动条，也根本无法下拉”）。

   ⚠ 滚动条只写 ::-webkit-*：Chromium 里一旦写 `scrollbar-width`，webkit 伪元素会被忽略
   （项目侧栏踩过，见 style.css 里 `.topbar .tabs` 的长注释）。 */
.db-wrap {
  display: grid;
  grid-template-columns: 248px minmax(0, 1fr) 320px;
  gap: 12px;
  height: calc(100vh - 40px);
  min-height: 560px;
  position: relative;
}
@media (max-width: 1180px) {
  /* 中等宽度：仪表盘落到下面，变成两列卡片；页面恢复滚动 */
  .db-wrap { grid-template-columns: 240px minmax(0, 1fr); height: auto; }
  .db-rail { grid-column: 1 / -1; display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
  .db-main { min-height: 560px; }
}
@media (max-width: 900px) {
  .db-wrap { grid-template-columns: 1fr; }
  .db-rail { grid-template-columns: 1fr; }
}

.db-side {
  display: flex; flex-direction: column; min-height: 0;
  background: var(--card); border: 1px solid var(--border);
  border-radius: var(--r-lg); overflow: hidden;
}
.db-side-head {
  display: flex; align-items: center; gap: 6px;
  padding: 10px 12px; border-bottom: 1px solid var(--border);
}
.db-new {
  display: flex; gap: 6px; padding: 8px 10px;
  border-bottom: 1px solid var(--border); background: var(--field-dim);
}
.db-input {
  flex: 1; min-width: 0; font: inherit; font-size: var(--fs-ui);
  padding: 4px 8px; border: 1px solid var(--border);
  border-radius: var(--r-sm); background: var(--field); color: var(--ink);
}
.db-list { list-style: none; margin: 0; padding: 6px; overflow: auto; flex: 1; }
.db-list::-webkit-scrollbar { width: 8px; }
.db-list::-webkit-scrollbar-thumb {
  background: color-mix(in srgb, var(--muted) 40%, transparent); border-radius: 4px;
}
.db-list li {
  padding: 6px 8px; border-radius: var(--r-sm); cursor: pointer; margin-bottom: 2px;
}
.db-list li:hover { background: var(--field-hover); }
.db-list li.sel { background: var(--field-on); }
.db-list .row1 { display: flex; align-items: center; gap: 6px; }
.db-list .name {
  flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  font-size: var(--fs-ui);
}
.db-list .empty { cursor: default; line-height: var(--lh-body); }
.db-side-foot {
  display: flex; align-items: center; gap: 6px;
  padding: 8px 12px; border-top: 1px solid var(--border);
}
.db-dot { width: 7px; height: 7px; border-radius: 50%; background: var(--muted); opacity: .55; }
.db-dot.on { background: var(--ok); opacity: 1; }

.db-main {
  display: flex; flex-direction: column; min-height: 0; min-width: 0;
  background: var(--card); border: 1px solid var(--border);
  border-radius: var(--r-lg); overflow: hidden;
}
.db-main-head {
  display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
  padding: 10px 12px; border-bottom: 1px solid var(--border);
}
.db-title { font-size: var(--fs-ui); }
.db-chip {
  font-size: var(--fs-cap); color: var(--muted);
  border: 1px solid var(--border); border-radius: 999px; padding: 1px 8px;
}
.db-chip.on { color: var(--ok); border-color: color-mix(in srgb, var(--ok) 45%, var(--border)); }
.db-head-actions { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.db-sub { padding: 0 12px 8px; }

.db-thread { flex: 1; overflow-y: auto; padding: 12px; min-height: 0; }
/* 显式滚动条：Windows 默认 overlay 滚动条在浅色底上几乎看不见 */
.db-thread::-webkit-scrollbar { width: 10px; }
.db-thread::-webkit-scrollbar-track { background: transparent; }
.db-thread::-webkit-scrollbar-thumb {
  background: color-mix(in srgb, var(--muted) 38%, transparent);
  border-radius: 5px; border: 2px solid transparent; background-clip: padding-box;
}
.db-thread::-webkit-scrollbar-thumb:hover { background: color-mix(in srgb, var(--muted) 60%, transparent); }
.db-empty { line-height: var(--lh-body); }

/* 消息：角色气泡（作者右、AI 左、编辑居中偏左） */
.db-msg { display: flex; gap: 8px; margin-bottom: 14px; align-items: flex-start; }
.db-msg.author { flex-direction: row-reverse; }
.db-msg-av {
  flex: none; width: 28px; height: 28px; border-radius: 50%;
  display: grid; place-items: center; font-size: 12px; font-weight: 700;
  background: var(--field-on); color: var(--accent-strong);
  border: 1px solid var(--border);
}
.db-msg.author .db-msg-av { background: var(--accent); color: #fff; border-color: transparent; }
.db-msg.editor .db-msg-av { background: var(--field); color: var(--muted); }
.db-msg-body { min-width: 0; max-width: min(86%, 720px); }
.db-msg.author .db-msg-body { text-align: left; }
.db-msg-meta {
  display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap;
  font-size: var(--fs-cap); color: var(--muted); margin-bottom: 4px;
}
.db-msg.author .db-msg-meta { justify-content: flex-end; }
.db-msg-meta b { color: var(--ink); font-size: var(--fs-cap); }
.db-msg.author .db-msg-meta b { color: var(--accent-strong); }
.db-gap { opacity: .8; }
.db-chars { opacity: .8; }
.db-live { color: var(--accent-strong); }
.db-bubble {
  background: var(--field-inset); border: 1px solid var(--border);
  border-radius: 12px; padding: 8px 12px;
  font-size: var(--fs-body); line-height: var(--lh-body); color: var(--ink);
  overflow-wrap: anywhere;
}
.db-msg.author .db-bubble {
  background: color-mix(in srgb, var(--accent) 12%, var(--card));
  border-color: color-mix(in srgb, var(--accent) 30%, var(--border));
}
.db-msg.editor .db-bubble { border-style: dashed; }
.db-bubble.is-live { border-color: var(--accent); }
.db-caret {
  display: inline-block; width: 7px; height: 15px; margin-left: 2px;
  background: var(--accent); vertical-align: -2px; animation: db-blink 1s steps(2) infinite;
}
@keyframes db-blink { 50% { opacity: 0; } }
.db-msg-live { margin-bottom: 6px; }

/* 气泡里的 Markdown（md.js 的产物）：给它一份“正文”排版，而不是浏览器默认 */
.md-body > *:first-child { margin-top: 0; }
.md-body > *:last-child { margin-bottom: 0; }
.md-body p { margin: 0 0 6px; }
.md-body ul, .md-body ol { margin: 4px 0 6px; padding-left: 20px; }
.md-body li { margin: 2px 0; }
.md-body h2, .md-body h3, .md-body h4, .md-body h5 {
  margin: 10px 0 4px; font-size: var(--fs-ui); line-height: 1.5;
}
.md-body blockquote {
  margin: 6px 0; padding: 4px 10px; border-left: 3px solid var(--accent);
  background: var(--field-dim); color: var(--ink); border-radius: 0 6px 6px 0;
}
.md-body code {
  font-family: ui-monospace, "Cascadia Code", Consolas, monospace; font-size: 12px;
  background: var(--field); border: 1px solid var(--border);
  border-radius: 4px; padding: 0 4px;
}
.md-body pre.md-code {
  margin: 6px 0; padding: 8px 10px; overflow: auto;
  background: var(--field-dim); border: 1px solid var(--border); border-radius: 8px;
}
.md-body pre.md-code code { background: transparent; border: 0; padding: 0; }
.md-body table.md-table { border-collapse: collapse; width: 100%; margin: 6px 0; }
.md-body table.md-table th, .md-body table.md-table td {
  border: 1px solid var(--border); padding: 3px 8px; text-align: left;
}

.db-compose { border-top: 1px solid var(--border); padding: 8px 12px 12px; }
.db-textarea {
  width: 100%; resize: vertical; min-height: 52px; max-height: 180px;
  font: inherit; font-size: var(--fs-ui); line-height: var(--lh-body);
  padding: 8px; border: 1px solid var(--border); border-radius: var(--r-sm);
  background: var(--field); color: var(--ink);
}
.db-textarea:focus { outline: none; border-color: var(--accent); }
.db-actions { display: flex; align-items: center; gap: 8px; margin-top: 8px; flex-wrap: wrap; }

/* ============================================================ 右栏仪表盘 */
.db-rail {
  display: flex; flex-direction: column; gap: 12px;
  min-height: 0; overflow-y: auto; padding-right: 2px;
}
.db-rail::-webkit-scrollbar { width: 8px; }
.db-rail::-webkit-scrollbar-thumb {
  background: color-mix(in srgb, var(--muted) 35%, transparent); border-radius: 4px;
}
.db-card {
  background: var(--card); border: 1px solid var(--border);
  border-radius: var(--r-lg); padding: 10px 12px; flex: none;
}
.db-card-head { display: flex; align-items: center; gap: 8px; margin-bottom: 6px; }
.db-card-head b { font-size: var(--fs-ui); }
.db-kv {
  display: flex; align-items: baseline; gap: 8px;
  font-size: var(--fs-cap); color: var(--muted); padding: 3px 0;
}
.db-kv > b { color: var(--ink); font-weight: 600; font-size: var(--fs-cap); }
.db-kv > span:first-child { flex: none; min-width: 58px; }
.db-v { color: var(--ink); overflow-wrap: anywhere; }
.db-warn {
  margin-top: 6px; padding: 5px 8px; border-radius: 6px;
  font-size: var(--fs-cap); color: var(--ink-bad);
  background: color-mix(in srgb, var(--bad) 10%, var(--card));
  border: 1px solid color-mix(in srgb, var(--bad) 25%, var(--border));
}
.db-next {
  margin-top: 6px; padding: 6px 8px; border-radius: 6px;
  background: var(--field-dim); font-size: var(--fs-cap); line-height: 1.6;
  display: flex; gap: 6px; align-items: flex-start;
}
.db-next-tag {
  flex: none; font-weight: 600; color: var(--accent-strong);
}
.db-card-spec { display: flex; flex-direction: column; min-height: 0; }
/* 定稿表单展开时先把规格书预览让位（表单本身还会在卡内滚）：
   否则“就这样定稿”会被挤到视口外，作者得先找按钮才能签字。 */
.db-card-spec.is-deciding .db-spec-scroll { display: none; }
.db-card-toggle {
  width: 100%; border: 0; background: transparent; cursor: pointer;
  font: inherit; text-align: left; padding: 0; margin-bottom: 0;
}
.db-arrow { color: var(--muted); width: 12px; }
.db-spec-body { display: flex; flex-direction: column; min-height: 0; margin-top: 8px; }
.db-spec-scroll {
  max-height: 32vh; overflow: auto; padding-right: 2px;
}
.db-spec-scroll::-webkit-scrollbar { width: 8px; }
.db-spec-scroll::-webkit-scrollbar-thumb {
  background: color-mix(in srgb, var(--muted) 35%, transparent); border-radius: 4px;
}
.db-spec-empty { line-height: 1.7; }
.db-spec-foot {
  display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
  margin-top: 8px; padding-top: 8px; border-top: 1px solid var(--border);
}

/* 定稿表单（作者拍板区）：在结论卡内部，自己滚 */
.db-decide {
  display: flex; flex-direction: column; gap: 6px;
  padding: 8px; margin-bottom: 8px; border: 1px solid var(--border);
  border-radius: var(--r-sm); background: var(--field-dim);
  max-height: 46vh; overflow: auto;
}
.db-decide-title { display: flex; align-items: baseline; gap: 8px; margin-bottom: 2px; }
.db-decide-title b { flex: none; white-space: nowrap; }
.db-decide-row { display: grid; grid-template-columns: 64px minmax(0, 1fr); gap: 8px; align-items: start; }
.db-decide-row > span { font-size: var(--fs-cap); color: var(--muted); padding-top: 5px; }
.db-decide-row .db-textarea { min-height: 40px; }
.db-decide-foot { display: flex; align-items: center; gap: 10px; padding-top: 2px; flex-wrap: wrap; }

.db-err {
  position: absolute; left: 12px; right: 12px; bottom: 12px; z-index: 6;
  font-size: var(--fs-cap); color: var(--bad);
  background: color-mix(in srgb, var(--bad) 8%, var(--card));
  border: 1px solid color-mix(in srgb, var(--bad) 30%, var(--border));
  border-radius: var(--r-sm); padding: 6px 10px;
  box-shadow: var(--shadow);
}
</style>
