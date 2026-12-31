<script setup>
import { ref, computed, watch, onMounted, onUnmounted, nextTick } from "vue";
import { humanError } from "./humanError.js";
import { diffParagraphs } from "./diff.js";
import { copyToClipboard } from "./clipboard.js";
import { postJSON as guiPostJSON } from "./guiApi";
import ReviewConsole from "./ReviewConsole.vue";
import Stage5DiffPanel from "./Stage5DiffPanel.vue";
import BenchmarkPanel from "./BenchmarkPanel.vue";
import PlanBoardPanel from "./PlanBoardPanel.vue";
import SandboxQueue from "./SandboxQueue.vue";
import WritebackPanel from "./WritebackPanel.vue";
import DiscussionQueue from "./DiscussionQueue.vue";
import ParagraphRefinePanel from "./ParagraphRefinePanel.vue";
import ChapterEditor from "./ChapterEditor.vue";
import DshDiagPanel from "./DshDiagPanel.vue";
import ChapterDesk from "./ChapterDesk.vue";
import FieldRefinePanel from "./FieldRefinePanel.vue";
import UiButton from "./components/ui/UiButton.vue";
import UiIcon from "./components/ui/UiIcon.vue";
import UiDialog from "./components/ui/UiDialog.vue";
import OutlineView from "./OutlineView.vue";
import ScrapsPanel from "./ScrapsPanel.vue";
import RoleGraph from "./RoleGraph.vue";
import ChapterBlueprint from "./ChapterBlueprint.vue";
import ProofreadPanel from "./ProofreadPanel.vue";
import StylePanel from "./StylePanel.vue";
import CommandPalette from "./CommandPalette.vue";
import AboutDialog from "./AboutDialog.vue";
import DisclaimerDialog from "./DisclaimerDialog.vue";
import HelpPanel from "./HelpPanel.vue";
import { ackedDisclaimerAt, DISCLAIMER_ACK_KEY, DISCLAIMER_VERSION } from "./disclaimer.js";
import NewProjectWizard from "./NewProjectWizard.vue";
import QualityTrend from "./QualityTrend.vue";
import ConsistencyPanel from "./ConsistencyPanel.vue";
import ConsistencyLintPanel from "./ConsistencyLintPanel.vue";
import JudgePanel from "./JudgePanel.vue";
import DiscussThreadPanel from "./DiscussThreadPanel.vue";
import ChapterMetrics from "./ChapterMetrics.vue";
import EntryDiscuss from "./EntryDiscuss.vue";
import VaultDirsPanel from "./VaultDirsPanel.vue";
import ReviewLedgerPanel from "./ReviewLedgerPanel.vue";
import SettingVaultBar from "./SettingVaultBar.vue";
import SettingClosurePanel from "./SettingClosurePanel.vue";
// 存量库整理（2026-12-05）：盘点 / 候选 / 导出。命令行同源，界面只是入口。
import VaultOrganizePanel from "./VaultOrganizePanel.vue";
import AskBookPanel from "./AskBookPanel.vue";
import EntityDriftPanel from "./EntityDriftPanel.vue";
import RewriteAuditPanel from "./RewriteAuditPanel.vue";
import PunctFixCard from "./PunctFixCard.vue";
import ParagraphPoolPanel from "./ParagraphPoolPanel.vue";
import SettingVersionsPanel from "./SettingVersionsPanel.vue";
import SettingStalePanel from "./SettingStalePanel.vue";
import InteractionPanel from "./InteractionPanel.vue";
import PlotGraph from "./PlotGraph.vue";
import PlotBoard from "./PlotBoard.vue";
import TruncatedPanel from "./TruncatedPanel.vue";
import ForeshadowPanel from "./ForeshadowPanel.vue";
import ForeshadowLedgerPanel from "./ForeshadowLedgerPanel.vue";
import ChapterRecordsPanel from "./ChapterRecordsPanel.vue";
import VolumeHealthPanel from "./VolumeHealthPanel.vue";
import WorldRuleCardsPanel from "./WorldRuleCardsPanel.vue";
import LayeredCardsPanel from "./LayeredCardsPanel.vue";
import ChapterCheckPanel from "./ChapterCheckPanel.vue";
import HandoffPanel from "./HandoffPanel.vue";
import CompassPanel from "./CompassPanel.vue";
import WritingPresetsPanel from "./WritingPresetsPanel.vue";
import CostOverview from "./CostOverview.vue";
import WritingRulesPanel from "./WritingRulesPanel.vue";
import SkillsPanel from "./SkillsPanel.vue";
import WordlistsPanel from "./WordlistsPanel.vue";
import CandidatesPanel from "./CandidatesPanel.vue";
import OnboardingGuide from "./OnboardingGuide.vue";
// 2026-12-02：写作讨论（书级）+ 导航布局（预设分组 + 组内排序，作者问卷 S1/S9 定案）
import DiscussBookPanel from "./DiscussBookPanel.vue";
import NavLayoutPanel from "./NavLayoutPanel.vue";
import {
  GROUPS, NAV_ITEMS, PRESETS as NAV_PRESETS,
  defaultLayout, normalizeLayout, canonicalLayout,
  applyPreset, resolveGroupOrder,
} from "./navLayout.js";

// 审批门通知偏好
const GATE_NOTIFY_KEY = "mofang_gate_notify";
function gateNotifyEnabled() {
  return localStorage.getItem(GATE_NOTIFY_KEY) === "1";
}
function setGateNotify(on) {
  localStorage.setItem(GATE_NOTIFY_KEY, on ? "1" : "0");
}

import { API } from "./apiBase.js";

// 素材页签内的子视图：素材（materials/raw） / 碎片（materials/original_scraps）
const materialSub = ref("cards");
// 阶段 1 会读哪些 / 跳过哪些（GET /materials/scan，不调模型）。不让用户猜“算不算卡片”。
const materialScan = ref(null);
const materialScanOpen = ref(false);

// GUI 来源 token（2026-10-06 红队修复）：受保护写入端点要**双因子**（来源头 + 主进程
// 签发的 token）。只认来源头的话，任何本机进程加一个 `X-Mofang-Source: gui` 就能
// 伪造 GUI 绕过审批/删除/止烧阈值等全部守卫 —— 实测复现于 2026-10-06。
// token 经 preload IPC 取一次即可（每次主进程启动重新生成）。
// 浏览器预览模式没有 mofangAPI → 拿不到 token → 受保护端点 403，这是**正确**的
// fail-closed：预览模式本就不该能改成本/安全设置。
let _guiToken = "";
async function guiToken() {
  if (_guiToken) return _guiToken;
  try {
    _guiToken = (await window.mofangAPI?.getGuiToken?.()) || "";
  } catch (e) { /* 非 Electron 环境（浏览器预览）→ 保持空，下方不带该头 */ }
  return _guiToken;
}

async function apiOnce(path, method = "GET", body = null) {
  const opt = { method, headers: { "Content-Type": "application/json", "X-Mofang-Source": "gui" } };
  const tok = await guiToken();
  if (tok) opt.headers["X-Mofang-Token"] = tok;
  if (body) opt.body = JSON.stringify(body);
  const r = await fetch(API + path, opt);
  let data = {};
  try { data = await r.json(); } catch (e) { /* empty */ }
  return { status: r.status, data };
}

/* 施工权（2026-11-02，P5 · L-1/L-2）：AI 持锁时**所有写入口**都会 409。
   在这里统一处理一次，而不是让每个调用点各自记得看 409 —— 那种写法必然
   有的看有的不看，最后等于没装。人点了确认才接管，接管后重试**一次**。 */
async function api(path, method = "GET", body = null) {
  const r = await apiOnce(path, method, body);
  // 许可协议总闸（2026-11-18）：服务端说没确认 → 直接把强制弹窗拉回来。
  // 放在这里统一处理，而不是让每个调用点各自记得看 —— 那种写法必然有的看有的不看。
  if (r.status === 403 && r.data?.license_required) {
    licenseBlocked();
    return r;
  }
  if (r.status === 409 && r.data?.code === "LOCKED" && r.data?.can_takeover) {
    const yes = window.confirm(
      (r.data.error || "改稿权不在这边") + "\n\n要接管吗？\n"
      + "· 流水线会在下一章开始前停手，不会打断正在写的那一章\n"
      + "· 已写完的章全部保留\n"
      + "· 接管后由你说了算，改完点“释放”AI 才能继续"
    );
    if (!yes) return r;
    const t = await apiOnce("/lock/takeover", "POST", {});
    if (t.status !== 200) {
      say("接管失败：" + (t.data?.error || t.status));
      return r;
    }
    say("已接管改稿 —— 流水线会在下一章前停手");
    loadLock();
    return await apiOnce(path, method, body);   // 只重试一次，不循环
  }
  return r;
}

/* 施工权状态（L-5）。只读端点，走 apiOnce —— 别让 GET 也进 409 接管流程。 */
const lockState = ref({ held: false, text: "" });
/* 模板里不能直接用 Object：Vue 的模板作用域只有白名单全局（Math/Date 等），
   用 Object.keys 会静默渲染成空。包成函数。 */
function countKeys(o) {
  return (o && typeof o === "object") ? Object.keys(o).length : 0;
}
function shrinkTitle(o) {
  if (!o || typeof o !== "object") return "";
  return Object.entries(o).map(([n, v]) =>
    `第${n}章 ${v.before} → ${v.after} 字（压掉 ${Math.round(v.ratio * 100)}%）`).join("\n");
}
function whyTitle(o, kind) {
  if (!o || typeof o !== "object") return "";
  return Object.entries(o).map(([n, v]) => kind === "invalid"
    ? `第${n}章 ${v.words} 字（自评 ${v.quality ?? "-"}）：${v.why}`
    : `第${n}章 ${v.chars} 字 → ${v.path}`).join("\n");
}
/* 输入量偏大（2026-11-29）：给作者看的话，不是给开发看的字段名。
   为什么不写 token / 中位数：“一次发了多少 token”是开发口径，作者关心的是
   “这一章为什么特别贵、要不要停”。所以这里只说中文、倍数与大致篇幅。
   单位口径：后端记的 est_tokens 是 token 数，折算按 1 token ≈ 1.5 字符
   （与 utils/input_guard.estimate_input_tokens 同一个系数，反乘回来即字符数）。
   中文正文里字符数≈字数（标点也计），所以说“约 N 万字”并带“约”字。 */
function inputWarnTitle(o) {
  if (!o || typeof o !== "object") return "";
  const toChars = (tok) => (Number(tok) || 0) * 1.5;   // 与后端折算系数同源
  const lines = Object.entries(o).map(([n, v]) => {
    const est = toChars(v && v.est_tokens);
    const ratio = Number(v && v.ratio) || 0;
    const med = toChars(v && v.median);
    if (!est) return `第${n}章：这一次发出去的内容明显偏多`;
    let s = `第${n}章：这一次发出去约 ${_wan(est)} 字的内容`;
    if (med > 0 && ratio > 0) {
      s += `，是平时（约 ${_wan(med)} 字）的 ${ratio.toFixed(1)} 倍`;
    }
    return s;
  });
  return lines.join("\n")
    + "\n\n这一章会明显更贵。常见原因：设定集、前文或参考稿被整份塞进了这一章的任务里。"
    + "\n已经写完的部分不会白费；要不要停下来，看这一章值不值得。";
}
/* 数字转人话：123456 → 12.3 万 */
function _wan(n) {
  const v = Number(n) || 0;
  if (v >= 1e8) return (v / 1e8).toFixed(1) + " 亿";
  if (v >= 1e4) return (v / 1e4).toFixed(1) + " 万";
  return String(Math.round(v));
}
async function loadLock() {
  try {
    const r = await apiOnce("/lock", "GET");
    if (r.status === 200) lockState.value = r.data;
  } catch (e) { /* 顶栏状态坏了不该拖垮主界面 */ }
}
/* 指到即到（2026-11-02，F07）：缺陷单点“去精修这一段” → 切到精修页并选中那一段。
   以前只能记下段号、自己到另一个页签里翻。
   带 at 时间戳：同一段再点一次也要重新定位（否则 watch 不触发）。 */
const refineFocus = ref(null);
function gotoParagraph({ chapter, index }) {
  if (!chapter) return say("这一章还没打开，先在上面选一章");
  refineFocus.value = { chapter, index, at: Date.now() };
  switchTab("refine");
}

/* 讨论焦点（C16，2026-11-16）：判定缺陷卡上点"就这条开讨论"。
   以前讨论的入口只长在章节页签里，作者看到一条判据说"这句该商量"，
   得自己切页签、自己开题、自己把判据号和原句抄进去。这里把三样带过去：
   章号 / 主题（判定 J07：xxx）/ 待解决的问题，面板自己开好题并预填原句。
   at 是时间戳 —— 同一条缺陷再点一次也要重新定位（否则 watch 不触发）。 */
const discussFocus = ref(null);
function openDefectDiscuss(f) {
  if (!f || !f.chapter) return say("这一章还没打开，先在上面选一章");
  discussFocus.value = { ...f, at: Date.now() };
  switchTab("chapters");
}

/* 写完这章就停（2026-11-02，F04）：与“停止”是两个动作 ——
   停止立刻掐断（半截存残稿），这个等本章入稿、标完成后再停。 */
const finishChapterOn = ref(false);
async function loadFinishChapter() {
  try {
    const r = await apiOnce("/pipeline/finish_chapter", "GET");
    if (r.status === 200) finishChapterOn.value = !!r.data.on;
  } catch (e) { /* 只读状态 */ }
}
async function toggleFinishChapter() {
  const want = !finishChapterOn.value;
  const r = await api("/pipeline/finish_chapter", "POST", { on: want });
  if (r.status === 200) {
    finishChapterOn.value = !!r.data.on;
    say(r.data.message || (want ? "已登记：这一章写完就停" : "已取消"));
  } else {
    say("没登记上：" + (r.data?.error || r.status));
  }
}

/* 运行中插一句（2026-11-02，清单第 4 条）：只对下一章生效，用完即删。
   以前想改方向只能等它跑完再重写已写的章。 */
const interveneOpen = ref(false);
const interveneDraft = ref("");
const intervenePending = ref(null);
/* 裁定账本（2026-11-08，竞品三路之三）：插话用完即删，删了就查不到；
 * 这里读 `data/state/intervene_history.jsonl`，让“我在第几章插过什么、哪一章用掉的”
 * 事后还能回看。不调模型、只读。 */
const interveneHist = ref([]);
const interveneHistOpen = ref(false);
async function loadInterveneHistory() {
  try {
    const r = await apiOnce("/intervene/history?limit=30", "GET");
    if (r.status === 200) interveneHist.value = r.data.items || [];
  } catch (e) { /* 旁证：读不到不影响主界面 */ }
}
function toggleInterveneHistory() {
  interveneHistOpen.value = !interveneHistOpen.value;
  if (interveneHistOpen.value) loadInterveneHistory();
}
async function loadIntervene() {
  try {
    const r = await apiOnce("/intervene", "GET");
    if (r.status === 200) intervenePending.value = r.data.pending || null;
  } catch (e) { /* 只读状态，失败不影响主界面 */ }
}
async function sendIntervene() {
  const t = interveneDraft.value.trim();
  if (!t) return say("写一句你要它改什么");
  const r = await api("/intervene", "POST", { instruction: t });
  if (r.status === 200) {
    say("已登记：下一章写作时生效（用完即删）");
    interveneDraft.value = "";
    interveneOpen.value = false;
    loadIntervene();
    if (interveneHistOpen.value) loadInterveneHistory();
  } else {
    say("没登记上：" + (r.data?.error || r.status));
  }
}
async function takeOverLock() {
  const yes = window.confirm(
    "接管改稿？\n\n· 流水线会在下一章开始前停手（正在写的那一章会写完）\n"
    + "· 已写完的章全部保留\n· 改完点“释放”AI 才能继续");
  if (!yes) return;
  const r = await apiOnce("/lock/takeover", "POST", {});
  say(r.status === 200 ? "已接管改稿" : ("接管失败：" + (r.data?.error || r.status)));
  loadLock();
}
async function releaseLock() {
  const r = await apiOnce("/lock/release", "POST", {});
  say(r.status === 200 ? "已交还改稿，AI 可以继续" : ("释放失败：" + (r.data?.error || r.status)));
  loadLock();
}

const tab = ref("pipeline");

// ---------------------------------------------------------------- 导航布局（2026-12-02）
// 作者问卷 S9 定案：预设分组 + 组内自定义排序。逻辑在 navLayout.js（纯函数，
// 判据 tests/unit/test_nav_layout.py 钉住边界）；这里只做响应式包装与持久化。
const NAV_LAYOUT_KEY = "mofang_nav_layout";
function _loadNavLayout() {
  try {
    const raw = JSON.parse(localStorage.getItem(NAV_LAYOUT_KEY) || "null");
    return canonicalLayout(normalizeLayout(raw));
  } catch (e) {
    return canonicalLayout(defaultLayout());
  }
}
const navLayout = ref(_loadNavLayout());
/** 导航条上真正显示的项（按组顺序，已排掉收起的那些）。 */
const navVisibleGroups = computed(() => GROUPS.map((g) => ({
  ...g,
  items: resolveGroupOrder(navLayout.value, g.id)
    .map((id) => NAV_ITEMS.find((x) => x.id === id) || { id, label: id, group: g.id }),
})).filter((g) => g.items.length));
/** “更多”里收起的项（按组）。 */
const navMoreGroups = computed(() => GROUPS.map((g) => ({
  ...g,
  items: resolveGroupOrder(navLayout.value, g.id)
    .filter((id) => (navLayout.value.hidden || []).includes(id))
    .map((id) => NAV_ITEMS.find((x) => x.id === id) || { id, label: id, group: g.id }),
})).filter((g) => g.items.length));
const navMoreCount = computed(() =>
  (navLayout.value.hidden || []).length);
const navMoreOpen = ref(false);

/* 点空白处 / 按 Esc 收起“更多”下拉（2026-12-03）。
   为什么必做：下拉是 Teleport 到 body 的浮层，视觉上像吸附在侧栏，
   点别处不收起会让它挡着内容，而且用户没有“关掉它”的第二条路。 */
function onDocClickMore(e) {
  if (!navMoreOpen.value) return;
  const t = e.target;
  if (t && typeof t.closest === "function"
      && (t.closest(".tab-more") || t.closest(".nav-more-pop"))) return;
  navMoreOpen.value = false;
}

function onNavLayoutChange(next) {
  navLayout.value = next;
  // 当前页签被收起来了 → 仍然让它显示（否则用户会"页面还在但导航没有它"）
  // 这里不强制切走：作者可能就是临时收起它，不希望被踢走。
}
function pickNavPreset(id) {
  const r = applyPreset(id);
  if (!r.ok) { say(r.error); return; }
  const next = canonicalLayout(r.layout, NAV_ITEMS.map((x) => x.id));
  navLayout.value = next;
  try { localStorage.setItem(NAV_LAYOUT_KEY, JSON.stringify(next)); } catch (e) { /* 忽略 */ }
  say("导航已切到“" + (PRESETS.find((p) => p.id === id)?.label || id) + "”");
}
function resetNavLayout() {
  const next = canonicalLayout(defaultLayout());
  navLayout.value = next;
  try { localStorage.setItem(NAV_LAYOUT_KEY, JSON.stringify(next)); } catch (e) { /* 忽略 */ }
  say("导航已恢复默认");
}
/** 点击“更多”里的项：切过去并收起菜单。
 *
 * `asks`（要你定的事）不是页签而是抽屉入口，由 `switchTab` 统一分流
 * （那里是唯一入口，别在两个地方各写一份判断 —— 分散的分流迟早会不一致）。
 */
function switchTabFromMore(t) {
  navMoreOpen.value = false;
  switchTab(t);
}
const state = ref(null);
const models = ref(null);
/* 自任务引擎（engine: self）判定（2026-11-08，0.9.1 验收第 9/13/16 条）。
   self = 程序不调用任何模型，只出任务书。凡“要模型”的按钮在这个模式下必然不可用，
   旧行为是点下去才弹一句“用不了”，作者只会以为软件坏了。这里做成**常驻一条说明 +
   按钮直接禁用并给理由**，不让人反复试。
   注意：/stage/N/run 不在禁用范围 —— self 下它本该出任务书（那是它的正常工作）。 */
/* 引擎自检（2026-11-25）：只读，零模型调用。配置写的什么 / 还在不在白名单 / DSH 找不找得到。 */
const engineCheck = ref(null);
const engineChecking = ref(false);
async function loadEngineCheck() {
  engineChecking.value = true;
  try {
    const r = await api("/engine/check");
    engineCheck.value = (r.status === 200 && r.data) ? r.data : null;
  } catch (e) {
    engineCheck.value = null;
  } finally {
    engineChecking.value = false;
  }
}
onMounted(() => { loadEngineCheck(); });

const selfEngine = computed(() => !!models.value && models.value.engine === "self");
const SELF_ENGINE_HINT = "当前引擎是“自任务”（engine: self，只出任务书、不调模型），"
  + "这个功能要调用模型。切引擎：设置 → 引擎与模型（切回 dsh，由 DSH 调模型）；"
  + "不想切也行 —— 大纲精修与整章重写已经改成出任务书（写出草稿，你点采用才写回正式稿）。";
const costs = ref([]);
const costSummary = ref(null);
const costOverview = ref(null);   // 按日用量 + 本期进度 + 预测（GET /costs/overview）
const costView = ref("cost");   // "cost" | "usage" | "rates"
const rates = ref({});           // 定价表（合并视图）
const newRateName = ref("");     // 新增模型名称输入
const importOpen = ref(false);   // 定价批量导入面板展开
const importText = ref("");      // 粘贴的定价原文
const importReport = ref(null);  // 解析预览结果（含 plan/errors/warnings）
const importBusy = ref(false);
const providers = ref(null);    // provider status (no keys exposed)
const online = ref(false);
const toast = ref("");
const toastKind = ref("");
const lastJob = ref(null);      // { state, result }
const updateStatus = ref("等待检查");
const updateReady = ref(false);
const updateProgress = ref(0);
const checkingUpdate = ref(false);
const updaterInitialized = ref(false);
const updaterDev = ref(false);
const budgetPaused = ref(false);
const circuitBreakerShow = ref(false);
const settingEditOpen = ref(false);
const settingEditDisclaimer = ref(false);
let timer = null;
let toastTimer = null;
let updaterHandler = null;
let updaterCleanup = null;

/* 提示条（2026-11-25，提示批）
   · kind：'ok' / 'warn' / 'bad'，只决定左边那根 3px 色条；不传就是中性。
     为什么不整条上色：整条染色会把“提示”做成“警报”，而大部分提示只是回执。
   · 时长按字数走：原来固定 4500ms，一段带换行的长说明根本读不完就消失；
     现在 3500 + 每字 15ms，上限 9000。短回执反而更快消失。 */
function say(msg, kind) {
  toast.value = msg;
  toastKind.value = kind || "";
  clearTimeout(toastTimer);
  const ms = Math.min(9000, 3500 + String(msg || "").length * 15);
  toastTimer = setTimeout(() => { toast.value = ""; toastKind.value = ""; }, ms);
}

/* 执行方在做哪一步（2026-11-11，“过程可见”）。
   作者原话“踢一脚跑一下”：AI 干活时看不见走到哪步、卡在哪。
   这里只读心跳、不判断成败：超时（后端默认 180 秒）标黄，不阻断任何流程 ——
   把“没心跳”当成失败，会让离线跑批的人无辜被拦。 */
const activity = ref(null);
const activityText = computed(() => {
  const a = activity.value;
  if (!a || !a.current) return "";
  const s = a.idle_seconds;
  const ago = s == null ? "" : (s < 60 ? s + " 秒前" : Math.floor(s / 60) + " 分钟前");
  return (a.summary || "") + (ago ? " · " + ago : "");
});
const activityTitle = computed(() => {
  const a = activity.value;
  if (!a || !a.current) return "执行方还没报过进度";
  const last = (a.current.at || "") + "（" + (a.current.note || a.summary || "") + "）";
  const head = a.stale
    ? "⚠ 可能卡住了：已超过 " + Math.round((a.warn_seconds || 180) / 60) + " 分钟没有动静\n" : "";
  return head + "最后一步 " + last;
});

/* 执行方卡住时主动出声（2026-11-11）：界面变黄是“看得见”，系统通知才是“听得见”。
   作者原话“不催不动”。只在**从正常转超时**那一刻提醒一次，之后每 10 分钟最多一次 ——
   前端每 2.5 秒刷一次 /activity，不节流会把通知刷成瀑布。 */
let _staleNotifiedAt = 0;
function maybeNotifyStale(cur) {
  if (!cur || !cur.stale) return;
  const now = Date.now();
  if (now - _staleNotifiedAt < 10 * 60 * 1000) return;
  _staleNotifiedAt = now;
  const mins = Math.floor((cur.idle_seconds || 0) / 60);
  try {
    window.mofangAPI?.notifyGate?.({
      title: "绒花墨坊：执行方可能卡住了",
      body: (cur.summary || "没有进度") + "；已经 " + mins + " 分钟没有动静。",
    });
  } catch (e) { /* 通知失败不影响界面：它只是提示 */ }
}

/* ---------- 自检：能不能跑？试一章就知道（2026-11-24） ----------
   作者原话：“我不可能去看 data/state/progress.json 和 logs/runs.db 是否真出现
   chapter_log 行，也不会去看，那是你应该测的东西。”
   所以把“测”的结论搬到界面上：体检（不调模型）→ 试写一章（一次调用）→ 收据（不调模型）。
   三件事都走 /selftest/*，界面这里不自己猜任何状态。 */
const selftest = ref({ loading: false, pre: null, error: "",
                       running: false, chapter: null, receipt: null, note: "" });
let selftestLoaded = false;

async function loadSelftest() {
  selftest.value.loading = true; selftest.value.error = "";
  try {
    const r = await api("/selftest/preflight");
    if (r.status === 200) selftest.value.pre = r.data;
    else selftest.value.error = humanError(r, "体检");
  } catch (e) { selftest.value.error = String(e.message || e); }
  selftest.value.loading = false;
}

async function loadSelftestReceipt(chapter = null) {
  const r = await api("/selftest/receipt" + (chapter ? ("?chapter=" + chapter) : ""));
  if (r.status === 200) selftest.value.receipt = r.data;
}

async function runSelftestChapter() {
  if (!selftest.value.pre) await loadSelftest();
  const p = selftest.value.pre;
  if (!p || !p.can_run) return say((p && p.hint) || "体检没过，先看上面标红的那几项");
  const n = p.next_chapter;
  if (!n) return say(p.hint || "全书都写完了，没有可试写的章");
  if (!window.confirm(
      "试写第 " + n + " 章？\n\n会用 DSH 真跑一次（走你的订阅，1 次调用）。\n" +
      "跑完这里直接出结论：成了没有、多少字、耗时多久 —— 不用你去看任何文件。")) return;
  selftest.value.running = true; selftest.value.receipt = null;
  selftest.value.chapter = n;
  selftest.value.note = "已提交，正在试写第 " + n + " 章…";
  const r = await api("/selftest/chapter", "POST", { chapter: n });
  if (r.status !== 202) {
    selftest.value.running = false; selftest.value.note = "";
    return say("提交失败: " + ((r.data && (r.data.error || r.data.hint)) || r.status));
  }
  selftest.value.note = "正在试写第 " + n + " 章（任务号 " + r.data.job_id + "）…";
  refresh();
}

// 试跑结束后取收据的 watch 放在 isRunning 定义之后（见 stageDetail 附近）——
// 这里不能写：isRunning 是后面才声明的 const，此时还取不到。

async function refresh() {
  try {
    const [s, j, act] = await Promise.all([
      api("/state"),
      state.value && state.value.current_job ? api("/jobs/" + state.value.current_job) : Promise.resolve(null),
      api("/activity").catch(() => null),
    ]);
    if (s.status === 200) {
      state.value = s.data; online.value = true; budgetPaused.value = !!s.data?.budget?.paused;
      agentMode.value = !!s.data?.agent_mode;  // 同步 Agent 模式开关状态
      // 2026-11-25：引擎状态改由 /state 提供（/models 端点随 F8 第二步下线）
      models.value = { engine: s.data.engine || "" };
      noteJobTransition(s.data);
    }
    if (act && act.status === 200 && act.data) {
      activity.value = act.data;
      maybeNotifyStale(act.data);
    }
    if (j && j.status === 200) lastJob.value = j.data;
    guideReloadKey.value += 1;   // 引导的“下一步”跟着状态换（每 2.5s 一次，只读端点）
    // 自检体检只在拿到状态后拉一次（不调模型，但没必要每 2.5 秒问一遍）
    if (!selftestLoaded && state.value) { selftestLoaded = true; loadSelftest(); }
    loadLock();        // L-5：界面必须自己说出"锁在谁手里"，与状态同频刷新
    loadIntervene();   // 清单第 4 条：有没有待用的插话
    loadFinishChapter();  // F04：有没有登记“写完这章就停”
    // 成本页可见时同步刷新“当前运行”实时花费（与 state 同频 2.5s）
    if (tab.value === "cost") await refreshStreamingCost();
  } catch (e) {
    online.value = false;
  }
}

async function globalRefresh() {
  // 全局刷新：同时刷新所有页签数据
  await Promise.all([
    refresh(),
    refreshCosts(),
    refreshSandboxBadge(),
    refreshAppearances(),
    refreshAgentRuns(),
  ]);
  say('已全局刷新');
}

async function refreshCosts() {
  const [list, summary, overview] = await Promise.all([
    api("/costs"),
    api("/costs/summary"),
    api("/costs/overview"),
  ]);
  if (list.status === 200) costs.value = list.data.entries || [];
  if (summary.status === 200) costSummary.value = summary.data;
  // 总览失败不该连累明细表（它是可选的展示层，不是数据真源）。
  if (overview.status === 200) costOverview.value = overview.data;
}

const agentRuns = ref([]);
async function refreshAgentRuns() {
  if (!agentMode.value) { agentRuns.value = []; return; }
  const r = await api("/agent/runs");
  if (r.status === 200) agentRuns.value = r.data.runs || [];
}

const remedyResult = ref(null);
const remedyOpen = ref(false);
/* 一键补救建议此前只能逐条手抄（2026-10-17 用户反馈）—— 这里拼成一段
   可直接贴给外部 Agent / 存档的纯文本：每条一行“问题 → 建议（命令）”。 */
function remedyAsText() {
  const rr = remedyResult.value;
  if (!rr) return "";
  const lines = [];
  // 运行态与环境事实先写：外部 Agent 拿到这段不用再问“现在是不是在跑”
  const run = rr.runner || {};
  lines.push("[运行态] " + (run.why || "无记录"));
  if (run.pid) lines.push(`  pid=${run.pid} since=${run.since || "?"} stage=${run.stage ?? "?"}`);
  const f = rr.facts || {};
  lines.push(`[环境] 引擎=${f.engine || "?"} python=${f.python || "?"}`);
  // 体检明细（通过项也列，外部 Agent 才知道查过什么）
  const items = (rr.doctor && rr.doctor.items) || [];
  if (items.length) {
    lines.push(`[体检] ${items.filter((x) => x.ok).length}/${items.length} 通过`);
    for (const it of items) {
      lines.push(`  ${it.ok ? "✓" : "✗"} ${it.name}：${it.detail}`);
    }
  }
  for (const r of (rr.remedies || [])) {
    lines.push(`${r.blocking ? "[阻塞]" : "[提醒]"} ${r.issue} → ${r.action}：${r.command}`);
  }
  return lines.join("\n") || "（无建议项）";
}
async function copyRemedy() {
  const text = remedyAsText();
  if (!text || text === "（无建议项）") return say("没有可复制的建议");
  copyText(text, "补救建议已复制（" + (remedyResult.value?.remedies || []).length + " 条）");
}
async function runRemedy() {
  const r = await api("/remedy");
  if (r.status === 200) {
    remedyResult.value = r.data;
    remedyOpen.value = true;
  } else {
    say("补救检测失败: " + (r.data?.error || r.status));
  }
}

/* ---------- 定价编辑器 ---------- */
async function loadRates() {
  const r = await api("/costs/rates");
  if (r.status === 200 && r.data.rates) {
    rates.value = r.data.rates;
  }
}

async function saveRates() {
  // 构造要保存的自定义定价（仅包含有 in/out 的条目）
  const toSave = {};
  for (const [name, rate] of Object.entries(rates.value)) {
    if (rate.in != null && rate.out != null && name) {
      toSave[name] = {
        in: Number(rate.in) || 0,
        out: Number(rate.out) || 0,
        cache_read: Number(rate.cache_read) || 0,
      };
    }
  }
  const r = await api("/costs/rates", "POST", { rates: toSave });
  if (r.status === 200) {
    // 保存后按盘上重读（第 7 条）：别拿提交的本地副本当已落盘的样子
    await loadRates();
    say("定价已保存（" + r.data.saved + " 条）");
  } else {
    say("保存失败: " + (r.data.error || r.status));
  }
}

function addRate() {
  const name = newRateName.value.trim();
  if (!name) return;
  rates.value[name] = { name, in: 1.0, out: 4.0, cache_read: 0, source: "custom" };
  newRateName.value = "";
}

function removeRate(name) {
  delete rates.value[name];
}

/* ---------- 定价批量导入（两段式：预览 → 确认） ---------- */
function actionLabel(a) {
  return { new: "新增", override: "覆盖源码价", update: "更新自定义" }[a] || a;
}
function fmtRate(r) {
  if (!r) return "—";
  const f = (x) => (x == null ? "—" : x);
  return "in " + f(r.in) + " / out " + f(r.out) + " / cache " + f(r.cache_read);
}
function toggleImport() {
  importOpen.value = !importOpen.value;
  if (importOpen.value) importReport.value = null;
}
async function previewImport() {
  const t = (importText.value || "").trim();
  if (!t) { say("请先粘贴定价内容"); return; }
  importBusy.value = true;
  const r = await api("/costs/rates/import", "POST", { text: t, confirm: false });
  importBusy.value = false;
  importReport.value = r.data || null;
  if (r.status !== 200) say("解析失败: " + ((r.data && r.data.error) || r.status));
}
async function confirmImport() {
  const rep = importReport.value;
  if (!rep || !rep.ok) { say("请先解析预览，且确认无解析错误"); return; }
  const t = (importText.value || "").trim();
  importBusy.value = true;
  const r = await api("/costs/rates/import", "POST", { text: t, confirm: true });
  importBusy.value = false;
  importReport.value = r.data || null;
  if (r.status === 200) {
    say("已导入 " + r.data.saved + " 条定价（自定义共 " + r.data.custom_total + " 条）");
    importText.value = "";
    loadRates();
  } else {
    say("导入失败: " + ((r.data && r.data.error) || r.status));
  }
}

function switchToRefine(chapterNo) {
  pendingRefineChapter.value = chapterNo;
  switchTab('refine');
}

function switchTab(t) {
  // `asks` 不是页签（App.vue 里没有 `tab === 'asks'` 这个页面），
  // 它是右侧抽屉的入口。任何调用方误传它都只开抽屉、不换页 ——
  // 否则 tab 被设成 'asks'，主内容区渲染不出任何 section = 白屏
  // （2026-12-02 导航重做后从“更多”点它就是这个后果）。
  if (t === "asks") {
    asksOpen.value = !asksOpen.value;
    loadAgentAsks();
    return;
  }
  tab.value = t;
  if (t === "inbox") cameFromInbox.value = false;   // 回到收件箱即清掉"来路"标记
  if (t === "cost") {
    if (costs.value.length === 0) refreshCosts();
    refreshStreamingCost();
  }
  if (t === "project") { loadProjects(); loadVaultCfg(); }
  if (t === "outline" && outlineRef.value) outlineRef.value.load(false);
  if (t === "sandbox") {
    // 每次进来自查一次：产物可能在别处刚写完（徽标可能已过时）
    refreshSandboxBadge();
    if (sandboxRef.value) sandboxRef.value.load(false);
  }
  if (t === "settings") {
    if (!promptFiles.value.length) loadPromptList();
    if (!styleNotesLoaded.value) loadStyleNotes();
    loadForm();                // 文体：可能在别处改过（外部 Agent 也能写）
    loadTokenLimit();          // 止烧阈值：每次进设置页都重读（可能在别处改过）
    loadTargetWords();         // 单章字数区间：同上（可能在别处改过 / 配置被手改）
    loadDiscussCfg();          // 讨论设置（2026-11-16）：同上
    loadBookWords();           // 全书目标字数（2026-11-05）：与章数/单章区间一起显示
    loadTitleFormat();         // 章标题格式：同上
    loadEnhancedMode();        // 加强模式开关：同上
    loadAgentConnect();        // 接入其他 Agent：路径/MCP 状态每次重探（垫片可能刚代拉）
    loadKickoff();             // 启动提示词：项目根可能变，每次重读替换占位符
    loadDebugInfo();           // 诊断与调试：健康/路径/日志位置每次重探
    if (settingsTab.value === "diag") loadFactory();   // 出厂内容：停在诊断页时重读
  }
  if (t === "materials") loadMaterials();
  // 每次进章节页都按盘上重读（问题总账第 7 条）：CLI / 外部 Agent / 阶段重跑会改这些文件，
  // “加载过一次就永远不重读”等于让界面自己当第二份真源。40 章 = 120 次本地请求，约几百毫秒。
  if (t === "chapters") loadChapters();
  if (t === "story") loadSetting();
  if (t === "outline_chapters") loadOutlineChapters();
  if (t === "export") refreshExportState();
}

/* ---------- 外观配置 ---------- */
const theme = ref(localStorage.getItem("mofang_theme") || "purple");
const fontSize = ref(parseInt(localStorage.getItem("mofang_font_size") || "14"));

/* ---------- 左导航折叠（2026-12-31，用户 feedback #1：能否全部折叠到左侧） ---------- */
const sidebarCollapsed = ref(localStorage.getItem("mofang_sidebar_collapsed") === "1");
function applySidebarCollapsed(v) {
  document.body.classList.toggle("sidebar-collapsed", !!v);
  nextTick(syncTopbarHeight);
}
function toggleSidebar() {
  sidebarCollapsed.value = !sidebarCollapsed.value;
  railTip.value = null;
  try {
    localStorage.setItem("mofang_sidebar_collapsed", sidebarCollapsed.value ? "1" : "0");
  } catch (_e) { /* 隐私模式下写不进去也不影响本次布局 */ }
  applySidebarCollapsed(sidebarCollapsed.value);
}
applySidebarCollapsed(sidebarCollapsed.value);

/* ---------- 折叠态图标轨（2026-12-31 第三轮，参考小浣熊：图标 + 悬停出名字） ---------- */
const railTip = ref(null);
const NAV_ICONS = {
  pipeline: "play", chapters: "book", materials: "layers", story: "globe",
  outline: "map", outline_chapters: "git-branch", discuss_book: "message-square",
  review: "eye", refine: "pencil", sandbox: "check-square", proofread: "search",
  style: "text", refine_organize: "archive", cost: "bar-chart-2",
  asks: "help-circle", inbox: "inbox", project: "folder", settings: "settings",
  export: "export",
};
function navIcon(id) { return NAV_ICONS[id] || "folder"; }
function railBadge(it) {
  if (it.id === "sandbox") return reviewPending.value || 0;
  if (it.id === "asks") return askPending.value || 0;
  if (it.id === "inbox") return (pendingGates.value || []).length;
  return 0;
}
function railLabel(it) {
  const n = railBadge(it);
  return n > 0 ? it.label + "（" + n + "）" : it.label;
}
function railEnter(e, text) {
  const el = e && e.currentTarget;
  if (!el || !el.getBoundingClientRect) return;
  const r = el.getBoundingClientRect();
  railTip.value = {
    text,
    x: Math.round(r.right + 10),
    y: Math.max(22, Math.min(window.innerHeight - 22, Math.round(r.top + r.height / 2))),
  };
}
function railLeave() { railTip.value = null; }
function railClick(id) {
  railTip.value = null;
  navMoreOpen.value = false;
  switchTab(id);
}

/* ---------- 设置页分类（2026-10-06 对齐方寸设置页：侧边栏页签分类） ----------
   用户原话“设置项不该挤在一条长名单里，要像各大软件那样用侧边栏页签分类”；
   方寸实测：折叠解决的是"太长"，侧边栏解决的是"找不到"。当前分类记进 localStorage。 */
const SETTINGS_TABS = [
  { id: "model", name: "引擎与模型" },
  { id: "budget", name: "预算与止烧" },
  { id: "approval", name: "审批门" },
  { id: "notify", name: "通知与退出" },
  { id: "agent", name: "外部协作" },
  { id: "prompt", name: "风格与提示词" },
  { id: "word", name: "Word 模板" },
  { id: "general", name: "外观与更新" },
  { id: "diag", name: "运行状态" },
  // 手册放最后：它是"查"的地方，不是"配"的地方。放第一个会挡住默认分类
  // （默认停在“引擎与模型”，有 e2e 断言）。
  { id: "help", name: "使用手册" },
];
const settingsTab = ref(localStorage.getItem("mofang_settings_tab") || "model");
// 开发者选项（2026-11-20）：默认关。程序文件路径、子进程 PID、开发者工具这类东西
// 只帮得上“给协助者看日志”的场合，写小说的人看到只会以为软件是半成品，
// 所以默认不印在页面上，由诊断页底部的勾选框打开（状态存本机，不进配置）。
const devMode = ref(localStorage.getItem("mofang_dev_mode") === "1");
function setDevMode(e) {
  devMode.value = !!(e && e.target && e.target.checked);
  try {
    localStorage.setItem("mofang_dev_mode", devMode.value ? "1" : "0");
  } catch (_) { /* 隐私模式下写不了也不影响本次会话 */ }
}
function selectSettingsTab(id) {
  settingsTab.value = id;
  localStorage.setItem("mofang_settings_tab", id);
  // 出厂内容盘点只在进“诊断与调试”时拉：/factory/list 要逐文件算 sha256，
  // 没必要每次进设置页都跑一遍
  if (id === "diag") loadFactory();
  // Word 模板清单每次进都要重扫磁盘（用户可能刚往 templates/ 里放了新模板）
  if (id === "word") { loadWordTemplate(); loadWatermarkText(); }
  // 审批门每次进都重读：它可能被别的窗口/手工改过
  if (id === "approval") loadApprovalGates();
  // 知识库扫描面：每次进都重扫（用户可能刚改过库目录）
  if (id === "prompt") { loadVaultCfg(); loadVaults(); loadVaultScan(); }
  // 外部 Agent 花销授权：每次进都重读（可能已被别处撤销/用完）
  if (id === "agent") loadAgentSpend();
}

/* ---------- 审批门（2026-11-08，0.9.1 验收第 10/12 条） ----------
   作者问“阶段 3 / 阶段 4 为什么无需审批”。事实是门由 gates.require_approval 决定
   （出厂 [2, 6]），但此前只有手改 config/system.yaml 一条路 —— 界面上既看不到
   “哪几个阶段会停下来等你”，也改不了。这里给一张勾选表。
   写口在后端是**审批族**：只允许 GUI 来源，外部 Agent 不得替作者减少确认点。 */
const gateCfg = ref({ loading: false, saving: false, stages: [], factory: [2, 6],
                      names: {}, note: "", msg: "", error: "",
                      // 素材库陪跑/自主（2026-11-24）：这个键一直只读，界面上
                      // 看不到也改不了 —— 阶段 1 因此会"莫名其妙"多停一次。
                      material_autonomy: false });
async function loadApprovalGates() {
  gateCfg.value.loading = true; gateCfg.value.error = ""; gateCfg.value.msg = "";
  try {
    const r = await api("/config/approval_gates");
    if (r.status === 200 && r.data) {
      gateCfg.value.stages = r.data.stages || [];
      gateCfg.value.factory = r.data.factory || [2, 6];
      gateCfg.value.names = r.data.names || {};
      gateCfg.value.note = r.data.note || "";
      gateCfg.value.material_autonomy = !!r.data.material_autonomy;
    } else {
      gateCfg.value.error = humanError(r, "读取审批门设置");
    }
  } catch (e) { gateCfg.value.error = String(e.message || e); }
  gateCfg.value.loading = false;
}
function toggleGateStage(n) {
  const cur = gateCfg.value.stages.slice();
  const i = cur.indexOf(n);
  if (i >= 0) cur.splice(i, 1); else cur.push(n);
  cur.sort((a, b) => a - b);
  gateCfg.value.stages = cur;
}
async function saveApprovalGates() {
  gateCfg.value.saving = true; gateCfg.value.error = ""; gateCfg.value.msg = "";
  try {
    const r = await api("/config/approval_gates", "POST",
                        { stages: gateCfg.value.stages,
                          material_autonomy: !!gateCfg.value.material_autonomy });
    if (r.status === 200 && r.data) {
      gateCfg.value.stages = r.data.stages || [];
      if (typeof r.data.material_autonomy === "boolean") {
        gateCfg.value.material_autonomy = r.data.material_autonomy;
      }
      gateCfg.value.msg = r.data.message || "已保存";
      if (r.data.note) gateCfg.value.note = r.data.note;
      await refresh();
    } else {
      gateCfg.value.error = humanError(r, "读取审批门设置");
    }
  } catch (e) { gateCfg.value.error = String(e.message || e); }
  gateCfg.value.saving = false;
}

const THEMES = [
  { id: "purple", name: "雾灰紫", color: "#9b8fc4" },
  { id: "dark", name: "暗夜紫", color: "#7c83d4" },
  { id: "night-blue", name: "暗夜蓝", color: "#5a8fd4" },
  { id: "night-green", name: "暗夜绿", color: "#5cb88a" },
  { id: "night-warm", name: "暗夜暖", color: "#b8a08a" },
  { id: "pink", name: "樱粉", color: "#d48ca0" },
  { id: "blue", name: "天蓝", color: "#7dadde" },
  { id: "green", name: "翠绿", color: "#8ab89a" },
  { id: "orange", name: "暖橙", color: "#e09950" },
  { id: "gray", name: "灰白", color: "#9a9aa4" },
];

// 暗色主题清单：CSS 里所有 `.is-dark ...` 的公共覆盖都靠它生效。
// 新增暗色主题时**必须**同时加到这里，否则新主题会像当年的 night-* 一样裸奔
// （顶栏白半透明、输入框写死白底 → 部分界面看不清）。
const DARK_THEMES = ["dark", "night-blue", "night-green", "night-warm"];

// 分排展示（2026-10-06 用户反馈）：光看颜色圆圈分不清是亮是暗 ——
// 亮色一排、暗色一排，各带文字标识，一目了然。按 DARK_THEMES 动态分组，
// 以后加新主题只需登记进 DARK_THEMES，分排自动跟上。
const lightThemes = computed(() => THEMES.filter((t) => !DARK_THEMES.includes(t.id)));
const darkThemes = computed(() => THEMES.filter((t) => DARK_THEMES.includes(t.id)));
// 2026-11-21（问题表 P2-5）：主题只有圆点、没有色名，选完没法复述“我用的是哪个”。
// 圆点保留，下面补一行“当前：雾灰紫”。
const themeName = computed(() => {
  const hit = THEMES.find((t) => t.id === theme.value);
  return hit ? hit.name : theme.value;
});

function setTheme(t) {
  theme.value = t;
  localStorage.setItem("mofang_theme", t);
  document.documentElement.className =
    `theme-${t}` + (DARK_THEMES.includes(t) ? " is-dark" : "");
}

function setFontSize(px) {
  fontSize.value = px;
  localStorage.setItem("mofang_font_size", px.toString());
  document.documentElement.style.setProperty("--app-font-size", px + "px");
}

// 初始化外观
setTheme(theme.value);
setFontSize(fontSize.value);

/* ---------- 退出确认（2026-10-03 重做：不再用 window.beforeunload） ----------
 *
 * 旧实现把确认挂在 `window.beforeunload` 上，触发条件包含“有 stage 是 done 但未审批”
 * —— 那是审批门的**长期正常状态**（可持续数天）。于是每次关窗都弹 Chromium **原生**确认框：
 * 它无法自绘、可能跑到窗口后面、或被 Esc/取消吃掉 → 用户看到的就是“点了 X 没反应、
 * 关不掉、原因不明”，还会连带卡住“重启安装”。
 *
 * 现在按项目既有 GUI 纪律（破坏性操作走**应用内**确认框，不用原生对话框）改成：
 *   ① 渲染进程只 `setQuitBusy(hasUnfinishedJob)` 上报状态；
 *   ② 主进程在关窗时按需 `app:close-requested` 问过来；
 *   ③ 这里弹应用内对话框（复用“跳过阶段”那套抽屉 + 勾选护栏）；
 *   ④ 主进程有 5s 看门狗：本进程若挂了/没应答，它会强制退出，**绝不把用户关在应用里**。
 */
const hasUnfinishedJob = computed(() => {
  if (!state.value) return false;
  // 当前有运行中的 job，或存在未完成/待审批的 stage
  if (state.value.current_job) return true;
  const stages = state.value.stages || [];
  return stages.some((s) => s.status === "running" || (s.status === "done" && !s.approved && isGate(s.stage)));
});
const quitDlg = ref({ open: false, agreed: false, busy: false });

function setupExitGuard() {
  // ① 上报 busy（状态一变就推给主进程，主进程据此决定关窗要不要拦）
  watch(hasUnfinishedJob, (v) => {
    try { window.mofangAPI?.setQuitBusy?.(!!v); } catch (e) { /* 非 Electron 环境忽略 */ }
  }, { immediate: true });
  // ② 主进程问“确认退出吗”→ 弹应用内对话框（忙碌时才问；不忙主进程会直接放行）
  try {
    window.mofangAPI?.onCloseRequested?.(() => {
      if (!hasUnfinishedJob.value && !confirmOnExit.value) { window.mofangAPI.confirmQuit(); return; }
      // busy 决定文案与护栏（2026-10-07）：旧版无条件写“有流水线/待审批”，
      // 空闲时也这么说 = 误导；空闲仅因“退出必确认”而弹 → 免勾选、直接确认。
      const busy = hasUnfinishedJob.value;
      quitDlg.value = { open: true, agreed: !busy, busy };
    });
  } catch (e) { /* 非 Electron 环境忽略 */ }
}

function cancelQuit() {
  quitDlg.value = { open: false, agreed: false };
  try { window.mofangAPI?.cancelQuit?.(); } catch (e) { /* ignore */ }
}

function confirmQuit() {
  if (!quitDlg.value.agreed) return;
  try { window.mofangAPI?.confirmQuit?.(); } catch (e) { /* ignore */ }
}

// 退出必确认（2026-10-06 用户需求：防误触杀掉 Agent 运行；默认开，设置页可关）
const confirmOnExit = ref(true);
try {
  window.mofangAPI?.getConfirmOnExit?.().then((r) => {
    confirmOnExit.value = !!(r && r.confirmOnExit !== false);
  }).catch(() => {});
} catch (e) { /* 非 Electron 环境 */ }
function toggleConfirmOnExit() {
  confirmOnExit.value = !confirmOnExit.value;
  try { window.mofangAPI?.setConfirmOnExit?.(confirmOnExit.value); } catch (e) { /* ignore */ }
}

// 许可协议确认回调（2026-11-18 起改为**服务端落地**）。
// 顺序是硬要求：先 POST /license/ack，成功才写本地缓存、才关弹窗；
// 失败（403/500/网络）就把原因说清楚并**保持弹窗**——没签成不能放行。
async function onDisclaimerAck() {
  const r = await apiOnce("/license/ack", "POST", { agree: true });
  if (r.status !== 200 || !r.data?.ok) {
    const why = humanError(r, "读取");
    say("确认没有落地：" + why);
    return;
  }
  // 服务端已落盘，本地只留一个显示用的时间戳（ack 键仍随版本/指纹变化）
  try {
    localStorage.setItem(DISCLAIMER_ACK_KEY, JSON.stringify({
      v: DISCLAIMER_VERSION, at: new Date().toISOString(),
    }));
  } catch (e) { /* 缓存失败不影响判据：判据在服务端 */ }
  disclaimerAckedAt.value = ackedDisclaimerAt();
  disclaimerOpen.value = false;
  say("已确认许可协议，祝创作顺利");
  // 2026-12-31：首屏那轮 /config/target_words 是 403，会缓存一条“读取失败”；
  // 同意后必须重拉，否则红字与 5000/9000 兜底数一直挂着。
  loadTargetWords();
  // 确认前首屏那一轮 /state 是 403（界面按空处理），这里补一次，
  // 免得用户看到"同意完了还是空的、得手动刷新"。
  refresh();
  if (pendingAfterDisclaimer) {
    const fn = pendingAfterDisclaimer;
    pendingAfterDisclaimer = null;
    fn();
  }
}

/* ---------- 导出（P3 多平台发布） ---------- */
const exportCfg = ref({ format: "both", volSize: 5, includeFrontmatter: true });
const exporting = ref(false);
const exportMsg = ref("");
const exportHistory = ref([]);
/* 最新 Word 成品（顶栏“📕 成品”按钮）：**只认当前这本书**的成品，判据是
   `/state` 的 `artifacts`（后端扫 output/ 得到，且按书名过滤）。
   2026-11-04：旧实现取 `exportHistory` 里第一条 word —— 那是**整个 output/ 目录**
   的最新 docx，换书后旧书的成品还躺在那里，于是顶栏“成品”打开的是上一本书
   （作者实测：点开看到的章标题是上本书的“第9章划号”），而产物速览里写的却是
   新书路径。两处必须同源。 */
const latestDocx = computed(() => {
  const w = (state.value?.artifacts || []).find((a) => a.key === "word" && a.exists);
  return w ? w.path : "";
});

async function runExport() {
  if (exporting.value) return;
  const fmt = exportCfg.value.format; // both | md | docx —— 三个选项都真实生效（2026-10-17 修：此前只出 Markdown）
  if (!window.confirm(`确定导出？\n\n格式: ${fmt === "both" ? "Markdown + Word" : fmt === "docx" ? "仅 Word" : "仅 Markdown"}\n每卷 ${exportCfg.value.volSize} 章`)) return;
  exporting.value = true;
  exportMsg.value = "";
  const msgs = [];
  let okAll = false, lastPath = null;
  try {
    if (fmt === "md" || fmt === "both") {
      const r = await api("/export/markdown", "POST", {
        per_vol: exportCfg.value.volSize,
        include_frontmatter: !!exportCfg.value.includeFrontmatter,
      });
      if (r.status === 200 && r.data.ok) {
        okAll = true;
        msgs.push("Markdown: " + r.data.message);
        lastPath = r.data.path;
      } else {
        msgs.push("Markdown 导出失败: " + (r.data.error || r.data.message));
      }
    }
    if (fmt === "docx" || fmt === "both") {
      const r = await api("/export/word", "POST", {});
      if (r.status === 200 && r.data.ok) {
        okAll = true;
        msgs.push("Word: " + r.data.message);
        lastPath = lastPath || r.data.path;
      } else {
        msgs.push("Word 导出失败: " + (r.data.error || r.data.message));
      }
    }
    exportMsg.value = msgs.join("；");
    if (okAll) {
      // 记录不自己造 —— 重新扫 output/（本次导出已落盘，自然会出现）
      await refreshExportState();
      say("导出完成");
    }
  } catch (e) {
    exportMsg.value = "导出错误: " + (e.message || e);
  } finally {
    exporting.value = false;
  }
}

/* 最近导出 = **盘上事实**（2026-10-26，用户第 10 条“阶段8已经跑完了，暂无导出记录”）。
   原实现是前端内存 ref，只在“点了导出按钮”时 unshift —— orchestrator 跑阶段 7/8、
   Agent 走 CLI、刷新页面，三种情况都会让面板变空。现在直接读 output/ 里有什么。 */
async function refreshExportState() {
  const r = await api("/exports/history");
  if (r.status === 200 && r.data && r.data.ok) {
    exportHistory.value = r.data.items || [];
  }
}

function openExportDir(path) {
  if (window.mofangAPI?.openArtifact) {
    window.mofangAPI.openArtifact(path);
  } else {
    say("请在 Electron 中使用此功能");
  }
}

/* ---------- 章节大纲（B2） ---------- */
const outlineChapters = ref([]);
const outlineChapterContent = ref(null);
const outlineChapterN = ref(null);

async function loadOutlineChapters() {
  const r = await api("/outline/chapters/list");
  if (r.status === 200) outlineChapters.value = r.data.chapters || [];
}

async function loadOutlineChapter(n) {
  const r = await api(`/outline/chapters/get?n=${n}`);
  if (r.status === 200 && r.data.ok) {
    outlineChapterN.value = r.data.n;
    outlineChapterContent.value = r.data.content;
  } else {
    say("加载失败: " + (r.data.error || r.status));
  }
}

/* ---------- Story Bible（B1） ---------- */
const settingTab = ref("characters"); // characters | world | plot | timeline
const settingData = ref(null);
const settingLoaded = ref(false);
const settingDirty = ref(false);
// 盘上那一版的指纹（mtime）与“盘上已变但我们没敢覆盖本地修改”的标记（第 7 条）
const settingStamp = ref(null);
const settingExternalChange = ref(false);

async function loadSetting(force = false) {
  // 旧实现是 `if (settingLoaded.value) return;` —— 一次性门闩，三个后果都在用户路上：
  //   ①“刷新”按钮点了什么都不做（永远命中门闩）；
  //   ②保存后不回读 → 界面持自己内存里的副本，与盘上那份不是一个东西；
  //   ③进页不重读 → CLI / 外部 Agent / 阶段重跑改了设定集，界面永远不知道。
  // 现在：进页照读（每次进设定页按盘上重读，与章节页同一条规矩）；
  // 有未保存修改时**不静默覆盖**（只有用户点“刷新”才算他同意丢掉修改）。
  if (settingDirty.value && !force) {
    settingExternalChange.value = true;
    return false;
  }
  const r = await api("/setting/current");
  if (r.status === 200 && r.data.ok) {
    settingData.value = r.data.setting;
    settingStamp.value = r.data.mtime ?? null;   // 保存时带回：盘上变了就拒收
    settingLoaded.value = true;
    settingDirty.value = false;
    settingExternalChange.value = false;
    return true;
  }
  say("加载失败: " + (r.data.error || r.status));
  return false;
}

const settingEditor = ref({ open: false, key: '', idx: -1, item: null, group: '' });

function openSettingEditor(key, idx) {
  // world tab 的条目来自 settingItems() 拼接出的**副本**（带 _group 标记），
  // 直接按 settingData[key][idx] 取会取错对象，必须回列表里按身份找原件。
  let item;
  if (key === 'world') {
    const src = settingItems('world')[idx];
    if (!src) return;
    // 浅拷贝 + 解析出真实归属组：写回时按 (group, name) 定位，不凭 idx
    const { _group, ...rest } = src;
    item = { ...rest, _worldGroup: _group || 'locations' };
  } else {
    item = settingData.value?.[key]?.[idx];
  }
  if (!item) return;
  const copy = { ...item };
  // 初始化输入框：数组 → 换行/逗号分隔字符串（存回去时再解析回数组）
  if (key === 'characters' || key === 'world') {
    const tags = copy.tags;
    copy._tagsInput = Array.isArray(tags) ? tags.join(',') : (tags || '');
  }
  if (key === 'characters') {
    copy._traitsInput = Array.isArray(copy.traits) ? copy.traits.join('\n') : (copy.traits || '');
    copy._relationsInput = Array.isArray(copy.relations)
      ? copy.relations.map(r => [r.target, r.type, r.note].filter(Boolean).join(' | ')).join('\n')
      : '';
    // records（2026-10-24 OB34 素材）：证词体**多行原文**，用空行分条。
    // 不能用 traits 那种“每行一条”——一条证词本身就含多行，会被切碎。
    copy._recordsInput = Array.isArray(copy.records)
      ? copy.records.map(r => String(r).trim()).filter(Boolean).join('\n\n')
      : '';
  }
  if (key === 'world') {
    copy._factsInput = Array.isArray(copy.locked_facts) ? copy.locked_facts.join('\n') : '';
  }
  if (key === 'characters' || key === 'world') {
    // 时期 / 演变（2026-11-12，第 8 条）：演变切片按“时期：这一期的状态”每行一条，
    // 与 traits/records 同一套人机界面约定（数组 ↔ 多行文本）。
    copy._phasesInput = Array.isArray(copy.phases)
      ? copy.phases.map(p => (p && typeof p === 'object'
          ? [p.era, p.note].filter(Boolean).join('：')
          : String(p || ''))).filter(Boolean).join('\n')
      : '';
  }
  settingEditor.value = { open: true, key, idx, item: copy,
                          group: copy._worldGroup || '' };
}

function closeSettingEditor() {
  const { key, idx, item } = settingEditor.value;
  if (!key || !item) {
    settingEditor.value = { open: false, key: '', idx: -1, item: null, group: '' };
    return;
  }
  // 解析回数组：空行丢弃，避免保存后多出一堆 "" 让下游判据把条目判成非空
  if (key === 'characters' || key === 'world') {
    const tagsStr = (item._tagsInput || '').trim();
    item.tags = tagsStr ? tagsStr.split(',').map(t => t.trim()).filter(Boolean) : [];
    delete item._tagsInput;
    // 时期 / 演变（第 8 条）：一行一期，“时期：这一期的状态”。
    // 存回 JSON 用 { era, note }（与 setting_schema.normalize_period 认的形态一致），
    // 空行丢弃 —— 否则下游会把空字符串当“有值”，演变清单里冒出一堆空条目。
    const phases = (item._phasesInput || '').split('\n')
      .map(s => s.trim()).filter(Boolean)
      .map(line => {
        const i = line.search(/[：:]/);
        return i > 0
          ? { era: line.slice(0, i).trim(), note: line.slice(i + 1).trim() }
          : { era: line, note: '' };
      }).filter(p => p.era || p.note);
    if (phases.length) item.phases = phases; else delete item.phases;
    delete item._phasesInput;
    const per = String(item.period || '').trim();
    if (per) item.period = per; else delete item.period;
  }
  if (key === 'characters') {
    item.traits = (item._traitsInput || '').split('\n').map(s => s.trim()).filter(Boolean);
    delete item._traitsInput;
    item.relations = (item._relationsInput || '').split('\n').map(line => {
      const [target, type, ...rest] = line.split('|').map(s => s.trim());
      return target ? { target, type: type || '', note: rest.join(' | ').trim() } : null;
    }).filter(Boolean);
    delete item._relationsInput;
    // records：空行分条 → 数组（2026-10-24 OB34 素材）。逐字保留原文，
    // 只 trim 每条首尾空白，不动内部换行/标点 —— 证词的语气就活在这些细节里。
    const recsRaw = (item._recordsInput || '').trim();
    item.records = recsRaw
      ? recsRaw.split(/\n\s*\n/).map(s => s.trim()).filter(Boolean)
      : [];
    delete item._recordsInput;
    // 空 relations / records 存 [] 而不是 undefined：JSON 里不留 undefined，也不写 null
    if (!item.relations.length) delete item.relations;
    if (!item.records.length) delete item.records;
  }
  if (key === 'world') {
    item.locked_facts = (item._factsInput || '').split('\n').map(s => s.trim()).filter(Boolean);
    delete item._factsInput;
    if (!item.locked_facts.length) delete item.locked_facts;
  }
  delete item._worldGroup;

  if (key === 'world') {
    // 按真实归属组写回：副本没有原数组指针，靠 openSettingEditor 记下的组名定位。
    // 组名取不到（异常路径）时回落 locations，不静默丢条目。
    const w = settingData.value.world || (settingData.value.world = {});
    const grpName = settingEditor.value.group || 'locations';
    const grp = Array.isArray(w[grpName]) ? w[grpName] : (w[grpName] = []);
    const i = grp.findIndex(o => o.name === item.name);
    if (i >= 0) grp[i] = { ...item };
    else grp.push(item);
  } else if (settingData.value?.[key]) {
    settingData.value[key][idx] = { ...item };
  }
  settingDirty.value = true;
  settingEditor.value = { open: false, key: '', idx: -1, item: null, group: '' };
}

function addSettingItem(key) {
  if (!settingData.value) return;
  if (key === 'concepts') {
    if (!settingData.value.world) settingData.value.world = { concepts: [], all: [], locations: [], factions: [] };
    if (!settingData.value.world.concepts) settingData.value.world.concepts = [];
    settingData.value.world.concepts.push({ name: "新概念", type: "", tags: [], snippet: "", _tagsInput: "" });
    settingDirty.value = true;
    return;
  }
  if (!settingData.value[key]) settingData.value[key] = [];
  if (key === 'characters') {
    settingData.value[key].push({ name: "新角色", type: "", tags: [], snippet: "", locked: false, _tagsInput: "" });
  } else if (key === 'world') {
    settingData.value[key].push({ name: "新条目", type: "", tags: [], snippet: "", _tagsInput: "" });
  } else {
    settingData.value[key].push({ name: "新条目", description: "" });
  }
  settingDirty.value = true;
}

function removeSettingItem(key, idx) {
  if (!settingData.value?.[key]) return;
  if (!window.confirm(`确定删除 ${settingData.value[key][idx]?.name || "该条目"}？`)) return;
  settingData.value[key].splice(idx, 1);
  settingDirty.value = true;
}

async function refreshSetting() {
  // “刷新”以前是个死按钮（loadSetting 里的 settingLoaded 门闩让它永远 return）——
  // 用户点了没反应正是他点名的那一族。现在它会真的按盘上重读，且不静默丢未保存修改。
  if (settingDirty.value && !window.confirm(
      "你有未保存的修改，刷新会丢掉它们。\n\n继续刷新（显示盘上那一版）？")) return;
  const ok = await loadSetting(true);
  if (ok) say("已按盘上重读");
}

async function saveSetting() {
  if (!settingData.value) return;
  if (!window.confirm("确定保存设定集？\n\n修改会写进本机的设定文件，上一版自动留一份备份。")) return;
  // expected_mtime = 界面打开那一刻的盘上版本：中间别人改过盘就拒收，不静默覆盖。
  const r = await api("/setting/save", "POST", {
    setting: settingData.value,
    expected_mtime: settingStamp.value,
  });
  if (r.status === 200 && r.data.ok) {
    // 保存成功后**按盘上重读**（第 7 条）：界面只认盘上那一份，不再拿自己的副本当真相。
    await loadSetting(true);
    say("已保存");
  } else if (r.status === 409) {
    settingExternalChange.value = true;
    say("没有保存：盘上设定集已被改过（外部 Agent / 另一个窗口 / CLI）。"
        + "点“刷新”看盘上版本，再决定保存哪些。");
  } else {
    say("保存失败: " + (r.data.error || r.status));
  }
}

// 顶层键里只有这三类是“条目列表”；_meta / appearances 是元数据与统计，
// addSettingItem 若把它们当列表 push，会污染 setting.json 的结构。
const SETTING_LIST_KEYS = ['characters', 'plot_fragments', 'timeline'];

function settingItems(key) {
  if (!settingData.value) return [];
  if (key === 'concepts') {
    return settingData.value.world?.concepts || [];
  }
  if (key === 'world') {
    // 聚合真实分组（2026-10-24 修）：原实现读 world?.all —— 但 all 是**无人写入的
    // 死键**（全仓 grep 确认仅 setting_brief.py 读它、从不写），导致世界观 tab 恒显示
    // “暂无条目”，而磁盘上明明有 locations / items / factions / magic_system。
    // 现按真实分组拼接，并把 _group 记在条目副本上：条目要按组写回，不能凭名字猜
    // （重名时会写错组）。副本是浅拷贝，saveSetting 发的是 settingData，改动照常生效。
    const w = settingData.value.world || {};
    const out = [];
    for (const [group, list] of Object.entries(w)) {
      if (!Array.isArray(list)) continue;
      for (const it of list) out.push({ ...it, _group: group });
    }
    return out;
  }
  return settingData.value[key] || [];
}

function countItems(key) {
  return settingItems(key).length;
}

// 世界观分组的中文标签：setting.json 里是英文键（stage1 归并写入），
// 直接把英文键当徽标会让人以为是程序内部残留。
function worldGroupLabel(group) {
  const map = { locations: '地点', items: '物品', factions: '势力',
                concepts: '概念', magic_system: '力量体系' };
  return map[group] || group;
}

/* ---------- 角色关系图（方向2） ---------- */
// appearances 缺失不阻塞：降级为均一节点大小（RoleGraph 内部处理 null）
const appearances = ref(null);
const aliasMap = ref({});
const graphLoading = ref(false);
const graphHint = ref("");
const graphBook = ref({ name: "", chapters: 0 });

async function loadGraphBook() {
  // 关系图的时间轴上限与导出文件名用书名/章数；拿不到就由组件按出场统计兜底（不阻塞）。
  try {
    const cfg = await api("/config/project");
    if (cfg.status === 200 && cfg.data && cfg.data.ok) {
      const book = (cfg.data.config || {}).book || {};
      graphBook.value = {
        name: book.name || "",
        chapters: Number(book.chapters) || 0,
      };
    }
  } catch (e) { /* 降级：maxChapter 用出场统计/覆盖层区间算 */ }
}

function onGraphSettingChanged(payload) {
  // 关系图上加了/改名/删了人物：后端已经把 setting.json（和覆盖层/alias）改好，
  // 这里把父级那份换掉，角色/关系图两边立刻一致（人物操作前组件已挡住 settingDirty）。
  if (!payload || !payload.setting) return;
  settingData.value = payload.setting;
  if (payload.mtime !== undefined) settingStamp.value = payload.mtime;
  if (payload.alias && typeof payload.alias === "object") aliasMap.value = payload.alias;
  settingDirty.value = false;
  settingExternalChange.value = false;
}

async function loadAppearances() {
  graphLoading.value = true;
  try {
    const r = await api("/setting/appearances");
    if (r.status === 200 && r.data.ok) {
      appearances.value = r.data;
      aliasMap.value = r.data.alias || {};
      graphHint.value = "";
    } else {
      appearances.value = null;
      aliasMap.value = {};
      graphHint.value = r.data?.hint || ("出场数据加载失败 " + r.status);
    }
  } catch (e) {
    appearances.value = null;
    graphHint.value = "出场数据加载失败：" + (e.message || e);
  } finally {
    graphLoading.value = false;
  }
}

async function openSettingTab(k) {
  settingTab.value = k;
  if (k === "relation") {
    if (!appearances.value) await loadAppearances();
    if (!graphBook.value.name || !graphBook.value.chapters) await loadGraphBook();
  }
}

async function refreshAppearances() {
  const r = await api("/appearances/refresh", "POST", {});
  if (r.status !== 202 || !r.data.job_id) {
    say("重算失败: " + (r.data?.error || r.status));
    return;
  }
  const jid = r.data.job_id;
  say("正在重算出场统计…");
  for (let i = 0; i < 60; i++) {
    await new Promise((res) => setTimeout(res, 500));
    const j = await api("/jobs/" + jid);
    if (j.status === 200 && (j.data.state === "ok" || j.data.state === "failed")) {
      if (j.data.state === "ok") {
        say("出场统计已更新");
        await loadAppearances();
      } else {
        say("重算失败: " + (j.data.result || ""));
      }
      return;
    }
  }
  say("重算超时，请稍后手动刷新");
}

/* ---------- 大纲页签（结构化视图，任务1） ---------- */
/* 从收件箱跳转后要能一步回来：记一个"来路"标记，在内容区顶部显示返回按钮。
   仅当用户确实是从收件箱点进来的才显示，正常浏览其他页签不会被打扰。 */
const cameFromInbox = ref(false);
function gotoFromInbox(t) {
  cameFromInbox.value = true;
  switchTab(t);
}
function backToInbox() {
  cameFromInbox.value = false;
  switchTab("inbox");
}

const outlineRef = ref(null);
const outlineSummary = ref(null);
function onStructureLoaded(s) {
  outlineSummary.value = s;
}

/* ---------- 审核队列（“改稿审核”页：沙盒产物 + 讨论提案两个队列） ----------
   徽标数 = 两类待审计数之和（沙盒产物 + 讨论提案）。刻意**独立于页签是否打开**
   去轮询（节流 60s）：沙盒产物是后台写入时自动登记的，讨论提案是 agent 提交的，
   用户在别的页签干活时也可能新增，徽标不刷新就成了“有活等你但你看不见”。
   只在首页加载时拉一次 + 每次切到该页签刷新，避免无谓请求。 */
const sandboxRef = ref(null);
const discussionRef = ref(null);
const sandboxPending = ref(0);
const discussionPending = ref(0);
/** 顶部徽标显示两类待审之和（讨论提案也是“等你拍板”的活）。 */
const reviewPending = computed(() => sandboxPending.value + discussionPending.value);
async function loadSandboxQueue() {
  if (sandboxRef.value) sandboxRef.value.load(false);
  if (discussionRef.value) discussionRef.value.load(true);
  if (!sandboxRef.value) await refreshSandboxBadge();
}
/** 审核动作后组件广播 stats → 顶部徽标即时同步（不用再打一次接口）。 */
function onSandboxStats(st) {
  sandboxPending.value = (st && st.pending) || 0;
}
function onDiscussionStats(st) {
  discussionPending.value = (st && st.pending) || 0;
}

async function refreshSandboxBadge() {
  const [a, b] = await Promise.allSettled([
    api("/sandbox/queue"),
    api("/outline/discussions"),
  ]);
  if (a.status === "fulfilled" && a.value.status === 200) {
    sandboxPending.value = (a.value.data.stats && a.value.data.stats.pending) || 0;
  }
  if (b.status === "fulfilled" && b.value.status === 200) {
    discussionPending.value = (b.value.data.stats && b.value.data.stats.pending) || 0;
  }
}
function openSandboxTab() {
  switchTab("sandbox");
  if (sandboxRef.value) sandboxRef.value.load(false);
}

function openOutlineTab() {
  cameFromInbox.value = true;
  switchTab("outline");
  if (outlineRef.value) outlineRef.value.load(false);
}

/* 多方案生成（2026-11-26 重写）。
   原实现用 `window.prompt` 问“生成几份”—— Electron **禁用** window.prompt
   （prompt() 直接抛 "is and will not be supported"），异常到不了界面，
   表现就是“死按钮”，作者 2026-11-25 的原话是“生成3版大概率也是死按钮”。
   改成组件内对话框：份数可选、失败原因留在弹窗里。 */
const multiDraft = ref({ open: false, count: 3, busy: false, error: "" });

function openMultiDraftDlg() {
  multiDraft.value = { open: true, count: 3, busy: false, error: "" };
}

async function submitMultiDraft() {
  const n = Number(multiDraft.value.count) || 0;
  if (n < 2 || n > 5) {
    multiDraft.value.error = "份数须为 2-5（后端同样只收这四档）";
    return;
  }
  if (multiDraft.value.busy) return;
  multiDraft.value.busy = true;
  multiDraft.value.error = "";
  try {
    const r = await api("/stage/2/run-multi", "POST", { count: n });
    if (r.status === 202 && r.data && r.data.job_id) {
      multiDraft.value.open = false;
      say(`已提交多方案生成（${n} 份，任务 ${r.data.job_id}）—— 顶部状态条显示逐版进度`, "ok");
      watchJob(r.data.job_id, "多方案生成");
      refresh();
    } else {
      multiDraft.value.error = humanError(r, "提交");
    }
  } catch (e) {
    multiDraft.value.error = "提交请求没发出去：" + (e && e.message ? e.message : e);
  } finally {
    multiDraft.value.busy = false;
  }
}

const drafts = ref([]);
const draftsLoaded = ref(false);
const draftsDlgOpen = ref(false);
async function openDraftsDlg(count) {
  // 轮询 job 直到完成，然后加载 drafts
  const check = async () => {
    const s = await api("/state");
    if (!s.data.current_job) return true;
    await new Promise(r => setTimeout(r, 2000));
    return false;
  };
  // 简单方式：等 8s 再加载
  await new Promise(r => setTimeout(r, 8000));
  const r = await api("/outline/drafts");
  if (r.status === 200) {
    drafts.value = r.data.drafts || [];
    draftsLoaded.value = true;
    draftsDlgOpen.value = true;
  } else {
    say("加载方案失败: " + (r.data.error || r.status));
  }
}

async function openRefineDiffDlg() {
  await loadChapters();
  diffMode.value = true;
  switchTab("chapters");
}

/* ---------- diff 模式（润色逐章对比） ---------- */
const diffMode = ref(false);

/* ---------- 文体（config/project.yaml → book.form，2026-10-20） ----------
   为什么要有这个下拉：文体决定**哪些判据适用** —— 散文不该被要求"情节连贯/人物关系"，
   也不该要求"小目标/悬念钩子"；但此前只能在 yaml 里手写 `form: essay`，
   对不写代码的作者等于不存在（判据改好了、用户用不上 = 没改）。 */
const formPick = ref("");
const formCurrent = ref("");
const formOpts = ref([]);
const formDescribe = ref("");
const formWarn = ref("");

async function loadForm() {
  const r = await api("/config/form");
  if (r.status !== 200 || !r.data.ok) {
    formDescribe.value = "文体读取失败: " + (r.data.error || r.status);
    return;
  }
  formOpts.value = r.data.options || [];
  formCurrent.value = r.data.effective || "narrative";
  formPick.value = formCurrent.value;
  formDescribe.value = r.data.describe || "";
  formWarn.value = r.data.warning || "";
}

async function saveForm() {
  const next = formPick.value;
  if (!next || next === formCurrent.value) return;
  const opt = formOpts.value.find((o) => o.code === next) || {};
  const warnLine = opt.style_wired === false
    ? "\n\n注意：这个文体的**写法指导**还没接，写作提示词仍沿用叙事的写法"
      + "（检查项已按文体生效，但写出来的文风不会自动变）。"
    : "";
  if (!window.confirm(
      "切换文体为“" + (opt.label || next) + "”？\n\n"
      + "· 只改项目设置里的文体项，旧版本自动留底（可回滚）\n"
      + "· 影响：哪些检查项适用、写作时的文风要求\n"
      + "· 已经写好的章节**不会**被重新判定，只影响之后运行的阶段"
      + warnLine)) return;
  const r = await api("/config/form", "POST", { form: next });
  if (r.status !== 200 || !r.data.ok) {
    say("文体切换失败: " + (r.data.error || r.status));
    return;
  }
  say("文体已切换为“" + (opt.label || next) + "”，下次运行阶段生效");
  await loadForm();
}

/* ---------- 用户风格笔记（config/project.yaml → book.style_notes） ---------- */
const styleNotes = ref("");
const styleNotesDirty = ref(false);
const styleNotesLoaded = ref(false);

async function loadStyleNotes() {
  if (!window.mofangAPI?.styleNotesGet) {
    say("当前为浏览器预览模式，风格笔记需通过 Electron 启动");
    return;
  }
  const r = await window.mofangAPI.styleNotesGet();
  if (!r.ok) {
    say("风格笔记读取失败: " + (r.error || ""));
    return;
  }
  styleNotes.value = r.content || "";
  styleNotesDirty.value = false;
  styleNotesLoaded.value = true;
}

async function saveStyleNotes() {
  if (!window.mofangAPI?.styleNotesSave) return;
  if (!window.confirm(
      "确定保存风格笔记？\n\n"
      + "· 会存成项目设置的“风格笔记”\n"
      + "· 旧版会自动留底（可回滚）\n"
      + "· 下次运行写作（阶段4）/润色（阶段6）时生效\n"
      + "· 留空则完全不注入，不影响现有逻辑")) return;
  const r = await window.mofangAPI.styleNotesSave(styleNotes.value);
  if (!r.ok) {
    say("风格笔记保存失败: " + (r.error || ""));
    return;
  }
  // 保存后按盘上重读（第 7 条）：project.yaml 那一份才是真相，界面不留本地副本
  await loadStyleNotes();
  say("风格笔记" + (r.message || "已保存"));
}

/* ---------- Word 成品模板（config/project.yaml → book.word_template，件五） ----------
   面向用户的唯一入口（2026-10-10 拍板：“用户永远不会用终端”——面向用户的入口一律 GUI）：
   下拉选 templates/ 里的 .dotx/.docx + 打开模板目录 + 恢复默认，写入走
   后端 project_config 定向改写（保留注释 + 写前备份 + 写后回读）。 */
const wordTpl = ref({ files: [], current: "", default: "", current_exists: true });
const wordTplPick = ref("");
const wordTplDirty = ref(false);
const wordTplMsg = ref("");
const wordTplLoading = ref(false);

async function loadWordTemplate() {
  wordTplLoading.value = true;
  const r = await api("/config/word_template");
  wordTplLoading.value = false;
  if (r.status !== 200 || !r.data.ok) {
    wordTplMsg.value = "模板清单读取失败: " + (r.data.error || r.status);
    return;
  }
  wordTpl.value = r.data;
  wordTplPick.value = r.data.current || "";
  wordTplDirty.value = false;
  // 当前值指向的模板不在 templates/（被移走/改名）时**明说**，不静默显示空
  wordTplMsg.value = r.data.current && !r.data.current_exists
    ? "注意：当前配置的模板文件不在 templates/ —— " + r.data.current
    + "（导出时会停下并说清缺的是这个文件；清空该项会改用出厂保底模板 "
    + (r.data.default || "templates/出厂预设模板.docx") + "）"
    : "";
}

async function applyWordTemplate() {
  if (!wordTplPick.value) {
    wordTplMsg.value = "未选择模板（要回到出厂模板请点“恢复默认”）";
    return;
  }
  const r = await api("/config/word_template", "POST", { template: wordTplPick.value });
  if (r.status !== 200 || !r.data.ok) {
    wordTplMsg.value = "设置失败: " + (r.data.error || r.status);
    return;
  }
  await loadWordTemplate();
  wordTplMsg.value = r.data.message || ("已设为 " + wordTplPick.value);
}

async function resetWordTemplate() {
  const r = await api("/config/word_template", "POST", { reset: true });
  if (r.status !== 200 || !r.data.ok) {
    wordTplMsg.value = "恢复默认失败: " + (r.data.error || r.status);
    return;
  }
  await loadWordTemplate();
  wordTplMsg.value = r.data.message || "已恢复出厂模板";
}

async function openTemplatesDir() {
  if (!window.mofangAPI?.openArtifact) {
    say("当前为浏览器预览模式，打开目录需通过 Electron 启动");
    return;
  }
  const r = await window.mofangAPI.openArtifact("templates");
  if (r.ok) {
    say("已打开模板目录：把 .dotx / .docx 放进去就会出现在下拉里（重新读取可见）");
  } else {
    say("打开模板目录失败: " + (r.error || ""));
  }
}

/* ---------- 成品水印（Word 层，2026-12-29） ----------
   导出 Word 时把 book.watermark_text 写成每页页眉里的淡灰斜水印；
   字留空 = 关闭。水印跟着 Word 走，用户另存 PDF 时保留 —— 墨坊不写 PDF。 */
const wmText = ref("");
const wmMsg = ref("");
const wmBusy = ref(false);

async function loadWatermarkText() {
  try {
    const r = await api("/config/book_fields");
    if (r.status === 200 && r.data?.ok) {
      wmText.value = r.data.current?.watermark_text || "";
      wmMsg.value = "";
    }
  } catch (e) {
    wmMsg.value = "水印文字读取失败：" + (e?.message || e);
  }
}

async function saveWatermarkText() {
  if (wmBusy.value) return;
  wmBusy.value = true;
  wmMsg.value = "";
  try {
    const v = String(wmText.value || "").trim();
    if (v.length > 80) {
      wmMsg.value = "水印文字最多 80 个字 —— 水印是每页一行，太长会缩到看不清";
      return;
    }
    const r = await api("/config/book_fields", "POST", { watermark_text: v });
    if (r.status !== 200 || !r.data?.ok) {
      wmMsg.value = "没改成：" + (r.data?.error
        || humanError(r, "后台没回原因，看右下角连接状态"));
      return;
    }
    wmText.value = r.data.current?.watermark_text || "";
    wmMsg.value = v ? "已保存：下次导出 Word 生效（水印在页眉里，另存 PDF 保留）"
                    : "已清空：成品水印关闭";
    say(wmMsg.value);
  } catch (e) {
    wmMsg.value = "没改成：" + (e?.message || e);
  } finally {
    wmBusy.value = false;
  }
}

async function loadProjects(quiet = false) {
  const r = await api("/project/list");
  if (r.status === 200) {
    projects.value = r.data;
    if (!quiet) say("项目列表已刷新");
  } else {
    say("加载失败: " + (r.data.error || r.status));
  }
  // 出厂样例徽标（同一次进项目页顺带拉）：响应里的 `current` 只做两次书名比较，
  // 真正逐文件算 sha 的盘点部分本来就在这个端点里，诊断页复用同一个 ref。
  // 拉失败不影响项目页任何功能 —— 徽标是加分项，不能反过来拖垮主流程。
  loadFactory();
  // 出厂测试项目还原预览（0.6.22）：只读；is_factory=false 时面板整个不渲染。
  loadFactoryProject();
  // 本书信息（2026-12-06）：进项目页顺带读一次，免得要用户先点“刷新”
  loadBookFields();
}

/* ---------- 出厂测试项目一键还原（0.6.22） ---------- */
// 预设/样例跑过一轮后工作区堆满测试进度，此前没有“回到刚铺好状态”的入口。
// 边界（用户定调）：**仅出厂测试项目**可还原 —— 真书没有出厂标记，
// 这条路在服务端三重自检（标记/书名/出厂源）下天然碰不到它。
// 交互（0.7.0）：已是出厂状态按钮置灰；确认走弹窗 + 滑条解锁，不用 window.confirm（GUI 纪律）。
const factoryProject = ref(null);          // GET /factory/project 响应体
/* 脏判据（0.7.0）：wipe_plan.dirty 由后端按擦除白名单算出 —— 已是出厂状态时按钮置灰。
   判据放后端不放前端：白名单（WIPE_DIRS/…）只有后端知道，前端自己数目录会两边漂移。 */
const factoryResetDirty = computed(() =>
  !!(factoryProject.value && factoryProject.value.wipe_plan
     && factoryProject.value.wipe_plan.dirty));
async function loadFactoryProject() {
  try {
    const r = await api("/factory/project");
    factoryProject.value = (r.status === 200 && r.data) ? r.data : null;
  } catch (e) { factoryProject.value = null; }
}

/* 确认弹窗 + 滑条解锁（0.7.0）。旧交互“同位置点两次”被用户点名垃圾
   （2026-10-24：“放在同一个位置让人点两次什么意思”）—— 现在是两个动作、两个位置：
   弹窗列出将清除什么 → 按住滑块拖到最右解锁 → 点“开始还原”。中途松手弹回起点。 */
const factoryResetDialog = ref(false);
const factoryResetSlid = ref(false);
const factoryResetSlideX = ref(0);
const factoryResetTrack = ref(null);
const factoryResetCancel = ref(null);
let factoryResetSliding = false;

function factoryResetMax() {
  const el = factoryResetTrack.value;
  if (!el) return 0;
  const knob = el.querySelector(".slider-knob");
  const kw = knob ? knob.offsetWidth : 56;
  return Math.max(el.clientWidth - kw - 6, 0);   // 6 = 滑块两侧留白各 3px
}
async function openFactoryResetDialog() {
  if (!factoryResetDirty.value) return;
  factoryResetSlid.value = false;
  factoryResetSlideX.value = 0;
  factoryResetDialog.value = true;
  await nextTick();
  if (factoryResetCancel.value) factoryResetCancel.value.focus();   // 默认焦点给最保守选项
}
function closeFactoryResetDialog() {
  factoryResetDialog.value = false;
  factoryResetSliding = false;
  factoryResetSlid.value = false;
  factoryResetSlideX.value = 0;
}
function factoryResetSlideStart(e) {
  if (factoryResetSlid.value) return;
  factoryResetSliding = true;
  try { e.currentTarget.setPointerCapture(e.pointerId); } catch (err) { /* 捕获失败仍可拖（范围受限）*/ }
}
function factoryResetSlideMove(e) {
  if (!factoryResetSliding) return;
  const el = factoryResetTrack.value;
  if (!el) return;
  const max = factoryResetMax();
  const knob = el.querySelector(".slider-knob");
  const half = (knob ? knob.offsetWidth : 56) / 2;   // 指针按在滑块中间跟手
  const x = Math.min(Math.max(e.clientX - el.getBoundingClientRect().left - half, 0), max);
  factoryResetSlideX.value = x;
  if (max > 0 && x >= max - 1) {
    factoryResetSliding = false;
    factoryResetSlid.value = true;
  }
}
function factoryResetSlideEnd() {
  if (factoryResetSliding) {   // 没拖到底就松手 → 弹回起点，不给半解锁态
    factoryResetSliding = false;
    factoryResetSlideX.value = 0;
  }
}
async function resetFactoryProject() {
  if (!factoryResetSlid.value) return;   // 滑条没解锁不发请求（前端兜底，服务端仍要 confirm）
  const r = await api("/factory/project/reset", "POST", { confirm: true });
  if (r.status === 200 && r.data && r.data.ok) {
    say("已还原到出厂状态：" + (r.data.actions || []).join("；"));
  } else {
    say("还原失败: " + ((r.data && (r.data.error || r.data.message)) || r.status));
  }
  closeFactoryResetDialog();
  loadFactoryProject();
  loadProjects(true);
  refresh();
}

async function archiveCurrent() {
  if (!projects.value.current) {
    say("当前无项目可归档");
    return;
  }
  const finalName = archiveName.value.trim() || projects.value.current;
  if (!window.confirm(`确定归档当前项目为“${finalName}”？\n\n归档后这本的全部数据会搬进书档区（之后可在“项目”页签找回），工作区清空。`)) return;
  const r = await api("/project/archive", "POST", { name: finalName, yes: true });
  if (r.status === 200 && r.data.ok) {
    say("已归档: " + finalName);
    archiveName.value = "";
    loadProjects();
    refresh();
  } else {
    say("归档失败: " + (r.data.message || r.data.error || r.status));
  }
}

/** 判定页“归档这本书”之后：工作区已经空了，整页状态必须重载（2026-10-31）。
 *  不重载的话界面还停在上一个项目的阶段/章节上 —— 用户会以为归档没生效。 */
function onBookArchived() {
  loadProjects();
  refresh();
}

async function restoreProject(name) {
  // 从设定库带入（2026-12-06）：作者要的“换书不用重新导设定”。
  // 只在真绑了库且有已归档项目时才出现开关；默认开（勾选在列表上方）。
  const importVault = !!(vaultCfg.value.data?.configured && restoreImportVault.value);
  const tail = importVault
    ? "\n\n恢复后会从设定库把本书缺的设定补进来（已有的不动，冲突只列，时间线与剧情碎片不动）。"
    : "";
  if (!window.confirm(`确定恢复项目“${name}”？\n\n当前工作区数据将先自动归档，然后替换为 ${name} 的数据。${tail}`)) return;
  const r = await api("/project/restore", "POST", { name, yes: true, import_vault: importVault });
  if (r.status === 200 && r.data.ok) {
    say(r.data.message || ("已恢复: " + name));
    loadProjects();
    refresh();
  } else {
    say("恢复失败: " + (r.data.message || r.data.error || r.status));
  }
}

/* ---------- 归档：查看 / 删除（2026-10-06 补） ----------
   此前已归档项目每行只有“恢复”：想先看看里面有什么 → 只能整个恢复出来；
   想清掉 → 没有入口（switch_book.py 连删除函数都没有）。归档成了死胡同。
   现在：查看 = 只读列树 + 单文件预览；删除 = 应用内确认框 + 勾选护栏，
   默认进回收站（data/books/_trash），勾了“彻底删除”才真删。 */
const archViewer = ref({ open: false, name: "", root: "", entries: [], count: 0, total: 0,
                        truncated: false, loading: false, error: "",
                        current: "", content: "", contentLoading: false, contentError: "" });
const archDelete = ref({ open: false, name: "", confirm: "", agreed: false, purge: false,
                        busy: false, warn: "" });
// 换书时从设定库带入（2026-12-06）：默认开；只在已绑库时显示（模板里判 configured）
const restoreImportVault = ref(true);

function fmtSize(n) {
  const v = Number(n || 0);
  if (v < 1024) return v + " B";
  if (v < 1024 * 1024) return (v / 1024).toFixed(1) + " KB";
  return (v / 1024 / 1024).toFixed(1) + " MB";
}

async function openArchiveViewer(b) {
  archViewer.value = { open: true, name: b.name, root: "", entries: [], count: 0, total: 0,
                       truncated: false, loading: true, error: "",
                       current: "", content: "", contentLoading: false, contentError: "" };
  const r = await api("/project/archive/tree?name=" + encodeURIComponent(b.name));
  const v = archViewer.value;
  v.loading = false;
  if (r.status === 200 && r.data && r.data.ok) {
    v.root = r.data.root || "";
    v.entries = r.data.entries || [];
    v.count = r.data.count || 0;
    v.total = r.data.total_size || 0;
    v.truncated = !!r.data.truncated;
    if (v.entries.length) viewArchiveFile(v.entries[0].path);
  } else {
    v.error = (r.data && r.data.error) || ("读取失败 " + r.status);
  }
}

async function viewArchiveFile(rel) {
  const v = archViewer.value;
  v.current = rel;
  v.content = "";
  v.contentError = "";
  v.contentLoading = true;
  const r = await api("/project/archive/file?name=" + encodeURIComponent(v.name)
                      + "&path=" + encodeURIComponent(rel));
  v.contentLoading = false;
  if (r.status === 200 && r.data && r.data.ok) v.content = r.data.content;
  else v.contentError = (r.data && r.data.error) || ("读取失败 " + r.status);
}

function askDeleteArchive(b) {
  archDelete.value = { open: true, name: b.name, confirm: "", agreed: false,
                       purge: false, busy: false, warn: "" };
}

async function submitDeleteArchive() {
  const d = archDelete.value;
  if (!d.agreed || d.busy) return;
  if (d.confirm.trim() !== d.name) {
    d.warn = "请输入归档名“" + d.name + "”以确认（必须逐字一致）";
    return;
  }
  d.busy = true;
  d.warn = "";
  const r = await api("/project/archive/delete", "POST",
                      { name: d.name, confirm: d.confirm.trim(), purge: !!d.purge });
  d.busy = false;
  if (r.status === 200 && r.data && r.data.ok) {
    d.open = false;
    say(r.data.message || "已删除归档");
    loadProjects(true);
    refresh();
  } else {
    d.warn = (r.data && (r.data.error || r.data.message)) || ("删除失败 " + r.status);
  }
}

/* ---------- 生成前 token / 费用预估确认 ---------- */
const estDialog = ref({ open: false, loading: false, data: null, title: "", confirm: null });
const estSkipSession = ref(false);   // “本次会话不再提示”

function fmtTok(v) { return Number(v || 0).toLocaleString("zh-CN"); }

/** 打开预估确认框；stage 为 null 表示全流程。 */
async function confirmRunWithEstimate(title, stage, action) {
  if (estSkipSession.value) { await action(); return; }
  estDialog.value = { open: true, loading: true, data: null, title, confirm: action };
  try {
    const r = await api("/estimate" + (stage ? ("?stage=" + stage) : ""));
    if (r.status !== 200) throw new Error(r.data.error || ("HTTP " + r.status));
    estDialog.value.data = r.data;
  } catch (e) {
    estDialog.value.open = false;
    say("预估失败（仍可运行）：" + (e.message || e));
    if (window.confirm("预估失败，是否仍要运行？\n\n" + title)) await action();
    return;
  } finally {
    estDialog.value.loading = false;
  }
}

async function confirmEstimateRun() {
  const fn = estDialog.value.confirm;
  const skip = estSkipSession.value;
  estDialog.value = { open: false, loading: false, data: null, title: "", confirm: null };
  if (skip) say("本次会话已关闭运行前预估提示");
  if (fn) await fn();
}

function cancelEstimate() {
  estDialog.value = { open: false, loading: false, data: null, title: "", confirm: null };
}

/* 章范围（2026-11-02，清单第 1 条）：阶段 4 可以只写几章再回来看。
   留空 = 全部未完成章（旧行为）。 */
const chapterScopeDraft = ref("");
async function runStage(n, chapters = null) {
  if (agentRunGuard()) return;
  const scope = (n === 4 && chapters && String(chapters).trim()) ? String(chapters).trim() : null;
  await confirmRunWithEstimate(
    "运行阶段 " + n + "（" + (STAGE_NAMES[n] || "") + "）" + (scope ? " · 只写 " + scope : ""),
    n, () => doRunStage(n, scope));
}

async function doRunStage(n, chapters = null) {
  const body = {};
  if (n === 4 && chapters) body.chapters = chapters;
  const r = await api("/stage/" + n + "/run", "POST", body);
  if (r.status === 202) say("已提交 阶段" + n + "（任务号 " + r.data.job_id + "），进度见顶栏");
  else say("提交失败: " + (r.data.error || r.status));
  refresh();
}

async function runPipelineFull() {
  if (agentRunGuard()) return;
  await confirmRunWithEstimate("全自动运行流水线（从第一个未完成阶段跑到审批门）",
                               null, doRunPipelineFull);
}

async function doRunPipelineFull() {
  // ⚠️ 必须显式传 `only_stage: false`：后端把 URL 里的阶段号默认当成"只跑这一阶段"
  // （`only = int(rest)`），只有显式声明 false 才走 `from_stage` 起跑全程。
  // 漏传的后果是：点“全自动”实际只跑了阶段 1，界面却提示"已提交全流程运行"。
  const r = await api("/stage/1/run", "POST", { from_stage: 1, only_stage: false });
  if (r.status === 202) say("已提交全流程运行，进度见顶栏");
  else say("提交失败: " + (r.data.error || r.status));
  refresh();
}

async function runPipelineStreamFull() {
  if (agentRunGuard()) return;
  await confirmRunWithEstimate("流式全自动运行流水线", null, doRunPipelineStreamFull);
}

async function doRunPipelineStreamFull() {
  // 同 doRunPipelineFull：不传 only_stage:false 就只会跑阶段 1
  const r = await api("/stage/1/run", "POST",
                      { from_stage: 1, stream: true, only_stage: false });
  if (r.status === 202) {
    say("已提交流式全流程运行");
    if (streamSource) streamSource.close();
    streamText.value = "";
    streamFileText.value = "";
    streamFileInfo.value = "";
    streamJob.value = r.data.job_id;
    streamModel.value = "";
    streamCost.value = 0;
    streamStatus.value = "running";
    streamConnected.value = true;
    streamOpen.value = true;
    const es = new EventSource(API + "/stream/" + r.data.job_id);
    streamSource = es;
    es.onmessage = (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.type === "token") {
        streamText.value += msg.text;
      } else if (msg.type === "done") {
        streamStatus.value = msg.status || "ok";
        streamModel.value = msg.model || "";
        streamCost.value = msg.cost_yuan || 0;
        es.close();
        streamSource = null;
        streamConnected.value = false;
        refresh();
      }
    };
    es.onerror = () => {
      es.close();
      streamSource = null;
      streamConnected.value = false;
      if (streamStatus.value === "running") streamStatus.value = "failed";
      refresh();
    };
  } else {
    say("提交失败: " + (r.data.error || r.status));
  }
  refresh();
}

async function runPublish() {
  if (agentRunGuard()) return;
  if (!state.value) return say("状态未加载");
  const incomplete = state.value.stages.filter(s => s.status !== "done");
  if (incomplete.length > 0) {
    const stages = incomplete.map(s => s.stage).join(", ");
    return say(`阶段 ${stages} 尚未完成，无法生成成品`);
  }
  if (!window.confirm("确定要生成最终 Word 全书？\n\n将生成到 output/ 目录。")) return;
  const r = await api("/stage/7/run", "POST", {});
  if (r.status === 202) say("已提交生成 Word 成品（任务号 " + r.data.job_id + "）");
  else say("提交失败: " + (r.data.error || r.status));
  refresh();
}

/* 确认放行（2026-11-24，作者要求“全做完才值得我测、别让我反复点”）：
   默认 **确认并继续跑下一阶段** —— 原来确认完只刷新状态，用户还得回流水线
   再点一次“运行”，三个门就是三次多余点击。`continueRun=false` 是“只确认”旁路
   （阶段行里的确认按钮走这条，那里是细粒度控制，不替他决定要不要跑）。

   这里刻意**不走 runStage 的预估弹窗**：用户点“确认放行并继续”本身就是授权，
   再问一次“要不要运行”等于把同一次决定问两遍。DSH 走订阅、金额恒 0，预估框
   在这个引擎下几乎没有信息量。 */
async function approve(stage, revoke = false, continueRun = true) {
  const r = await api("/approve", "POST", { stage, revoke });
  if (r.status !== 200) {
    return say("操作失败: " + (r.data.message || r.data.error || ""));
  }
  say(revoke ? "已撤销审批（阶段" + stage + "）" : "已确认阶段" + stage);
  await refresh();
  if (revoke || !continueRun) return;
  const nx = nextAction.value;
  // 还有别的门没确认（同一次运行可能连撞两个门）→ 停在收件箱让用户接着看，
  // 不要替他确认下一道门。
  if (!nx || nx.kind !== "run") return;
  say("已确认阶段" + stage + "，继续运行阶段 " + nx.stage + "…");
  await doRunStage(nx.stage);
}

const rejectOpen = ref(false);
const rejectStage = ref(null);
const rejectReason = ref("");
function openReject(stage) {
  rejectStage.value = stage;
  rejectReason.value = "";
  rejectOpen.value = true;
}
async function submitReject() {
  const r = await api("/reject", "POST", { stage: rejectStage.value, reason: rejectReason.value, dry_run: false });
  rejectOpen.value = false;
  say(r.status === 200 ? "已打回阶段" + rejectStage.value : humanError(r, "打回"), r.status === 200 ? "" : "bad");
  refresh();
}

const refineOpen = ref(false);
const refineFeedback = ref("");
const refineBusy = ref(false);

/* 盯一个 job 到结束，把结果说给用户（2026-11-26）。
   为什么需要：精修 / 多方案这些 job **不走阶段状态机**，界面没有地方自然回传
   “成了还是败了”；旧代码“提交完就完事”，失败也只剩一条会消失的 toast。
   作者 2026-11-25 点完精修看到的是“卡在正在启动…”，而真正的错误没人报。 */
function watchJob(jid, label, onDone) {
  if (!jid) return;
  let polls = 0;
  const timer = setInterval(async () => {
    polls += 1;
    if (polls > 900) {                 // 30 分钟兜底：job 丢了也绝不无限转圈
      clearInterval(timer);
      say(label + " 等待超时（30 分钟）—— 请查看“📋 日志”", "warn");
      return;
    }
    let r;
    try { r = await apiOnce("/jobs/" + jid); } catch (e) { return; }  // 单次抖动不终止
    if (!r) return;
    if (r.status === 404) {
      clearInterval(timer);
      say(label + " 的任务记录已丢失（后端可能重启过）—— 请刷新状态确认", "warn");
      return;
    }
    if (r.status !== 200) return;
    const st = r.data && r.data.state;
    if (st === "running") return;
    clearInterval(timer);
    if (st === "ok") say(label + " 已完成", "ok");
    else say(label + " 失败：" + ((r.data && r.data.result) || "未知错误（看“📋 日志”）"), "bad");
    if (typeof onDone === "function") {
      try { await onDone(st, r.data); } catch (e) { /* 回调失败不掩盖任务结果 */ }
    }
    refresh();
  }, 3000);
}

async function submitRefine() {
  const fb = String(refineFeedback.value || "").trim();
  if (!fb) { say("请先写精修意见（例如：第3章侧重主角，合的收太快，加一场过渡）", "warn"); return; }
  if (refineBusy.value) return;
  refineBusy.value = true;
  try {
    const r = await api("/refine/outline", "POST", { feedback: fb });
    // 自任务模式（engine: self）不调模型，改出任务书 —— 必须把**文件路径**报出来，
    // 否则作者只会看到一句“已提交”，却不知道东西在哪、下一步该干什么（2026-11-08）。
    if (r.status === 202 && r.data && r.data.mode === "self") {
      refineOpen.value = false;
      refineFeedback.value = "";
      say("已出大纲精修任务书（不调用模型）：" + (r.data.task || "")
          + "。交给外部执行方改完大纲全文，再回来点“运行”（阶段 2）复核。");
      refresh();
      return;
    }
    if (r.status === 202 && r.data && r.data.job_id) {
      refineOpen.value = false;
      refineFeedback.value = "";
      say("精修已提交（任务 " + r.data.job_id + "）—— 顶部状态条会显示进度，完成后再报一次", "ok");
      watchJob(r.data.job_id, "大纲精修");
    } else {
      // 失败时**不关弹窗**：原因留在原地给人看（toast 会消失，弹窗不会）。
      say(humanError(r, "提交"), "bad");
    }
    refresh();
  } catch (e) {
    say("提交请求没发出去：" + (e && e.message ? e.message : e), "bad");
  } finally {
    refineBusy.value = false;
  }
}

/* ---------- 实时流式输出 ---------- */
const streamText = ref("");
const streamFileText = ref("");   // hermes/agent 用文件工具写正文：文件尾部才是“写到哪里”
const streamFileInfo = ref("");
const streamJob = ref(null);
const streamConnected = ref(false);
const streamModel = ref("");
const streamCost = ref(0);
const streamStatus = ref(""); // "running" | "ok" | "failed" | "stopped"
const streamOpen = ref(false);
let streamSource = null;

/* 2026-11-02：原来这里有一句“已暂停输出，可修改提示词后点恢复”，是三重谎：
   ① 暂停只停 SSE 推送（nf_api 的 _push 在等 Event），模型照跑、照计费；
   ② 本次请求的 prompt 在开跑时已经发出，改它不影响这一次；
   ③ 那个"修改提示词"输入框从来没有发送方（streamPromptOverride 全项目无消费）。
   所以：删掉输入框，提示语只陈述事实。真暂停 = 点“中断”。 */
async function pauseStream() {
  if (!streamJob.value) return;
  const r = await api("/stream/pause", "POST", { job_id: streamJob.value });
  if (r.status === 200 && r.data.ok) {
    streamStatus.value = "paused";
    say("已暂停显示：模型仍在生成、仍在计费。本次提示词已发出，改不了");
  } else {
    say("暂停失败: " + (r.data?.error || r.status));
  }
}

async function resumeStream() {
  if (!streamJob.value) return;
  const r = await api("/stream/resume", "POST", { job_id: streamJob.value });
  if (r.status === 200 && r.data.ok) {
    streamStatus.value = "running";
    say("已恢复显示（模型从未停止，计费也没有停过）");
  } else {
    say("恢复失败: " + (r.data?.error || r.status));
  }
}

/* ---------- 错误反馈（A4） ---------- */
const errorLog = ref([]); // [{time, message, detail}]
const showErrorLog = ref(false);

function logError(message, detail = "") {
  errorLog.value.unshift({
    time: new Date().toLocaleTimeString("zh-CN"),
    message,
    detail: detail.slice(0, 500),
  });
  if (errorLog.value.length > 50) errorLog.value.pop();
  say(message);
}

async function runStageStream(n) {
  if (agentRunGuard()) return;
  const r = await api("/stage/" + n + "/run", "POST", { stream: true });
  if (r.status !== 202) {
    say("提交失败: " + (r.data.error || r.status));
    return;
  }
  // 断开旧流
  if (streamSource) streamSource.close();
  streamText.value = "";
  streamFileText.value = "";
  streamFileInfo.value = "";
  streamJob.value = r.data.job_id;
  streamModel.value = "";
  streamCost.value = 0;
  streamStatus.value = "running";
  streamConnected.value = true;
  streamOpen.value = true;

  const es = new EventSource(API + "/stream/" + r.data.job_id);
  streamSource = es;
  es.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.type === "token") {
      streamText.value += msg.text;
    } else if (msg.type === "done") {
      streamStatus.value = msg.status || "ok";
      streamModel.value = msg.model || "";
      streamCost.value = msg.cost_yuan || 0;
      es.close();
      streamSource = null;
      streamConnected.value = false;
      refresh();
    }
  };
  es.onerror = () => {
    es.close();
    streamSource = null;
    streamConnected.value = false;
    if (streamStatus.value === "running") streamStatus.value = "failed";
    refresh();
  };
}

function stopStream() {
  if (!streamJob.value) return;
  api("/stop", "POST", { job_id: streamJob.value });
  streamStatus.value = "stopped";
  if (streamSource) {
    streamSource.close();
    streamSource = null;
  }
  streamConnected.value = false;
  refresh();
}

async function stopJob() {
  const jobId = state.value?.current_job;
  if (!jobId) return;
  const r = await api("/stop", "POST", { job_id: jobId });
  if (r.status === 200) {
    // 2026-10-26：写作阶段改走流式，停止会在几秒内真正中断当前章（半截不落盘）。
    // 说清"会发生什么"，而不是一句含糊的"当前阶段完成后停止"。
    say("已发送停止 —— 立刻中断，正在写的这一章半截会存成残稿（可采纳或丢掉）；想等这一章写完再停，用“写完这章就停”，已完成的章不受影响");
  } else {
    say(`停止失败: ${r.data?.error || r.status}`);
  }
}

/* ---------- 其他 ---------- */
const projects = ref({ current: "", archived: [] });
/* 出厂样例书徽标（2026-10-11 用户需求：“雾港核心工作区有数据，但没有任何显示标识”）。
   判据在后端 nf_api_domains/factory.py 的 current_sample_view()（当前书名 == 随包样例书名），
   前端只负责把结论摆出来 + 说清“删了会怎样”。 */
const factorySampleTip = computed(() => {
  const c = factory.value && factory.value.current;
  const t = (c && c.sample_title) || "示例书";
  return `当前书名与随包样例书《${t}》相同，但还原自检没过（出厂源缺失或不完整），`
    + "本次不提供一键还原。\n"
    + "若这本就是拿样例跑出来的测试项目：安装包重装可恢复 examples/sample-book 源，"
    + "届时项目页会重新出现“一键还原”面板。";
});
// 本书信息（2026-12-06）：书名/题材/章数随时可改 —— 原来只有首启向导能写，
// 跳过向导时界面上那句“可在设置 → 项目里补填”是假的（设置里根本没有这个入口）。
const bookFields = ref({ name: "", genre: "", chapters: null });
const bookFieldsMsg = ref("");
const bookFieldsBusy = ref(false);

async function loadBookFields() {
  try {
    const r = await api("/config/book_fields");
    if (r.status === 200 && r.data?.ok) {
      const c = r.data.current || {};
      bookFields.value = {
        name: c.name || "",
        genre: c.genre || "",
        chapters: c.chapters ?? null,
      };
    }
  } catch (e) { /* 读不到就留空，保存时再报 */ }
}

async function saveBookFields() {
  bookFieldsBusy.value = true;
  bookFieldsMsg.value = "";
  try {
    const body = {
      name: String(bookFields.value.name || "").trim(),
      genre: String(bookFields.value.genre || "").trim(),
      chapters: bookFields.value.chapters === "" || bookFields.value.chapters == null
        ? null : Number(bookFields.value.chapters),
    };
    if (body.chapters === null) delete body.chapters;
    const r = await api("/config/book_fields", "POST", body);
    if (r.status !== 200 || !r.data?.ok) {
      bookFieldsMsg.value = "没改成：" + (r.data?.error
        || humanError(r, "后台没回原因，看右下角连接状态"));
      return;
    }
    bookFieldsMsg.value = "已保存，下一轮运行生效（已完成的章节不受影响）";
    say("书名/题材/章数已更新");
    try { await refresh(); } catch (e) { /* 刷新失败不影响保存结果 */ }
  } catch (e) {
    bookFieldsMsg.value = "没改成：" + (e?.message || e);
  } finally {
    bookFieldsBusy.value = false;
  }
}

const archiveName = ref("");

/* ---------- 初始化向导（C1） ---------- */
const showInitWizard = ref(false);
const initConfirm = ref({ open: false, agreed: false, busy: false });
const initWizardStep = ref(1);
const initBookName = ref("");
const initBookType = ref("奇幻");
const initChapters = ref(10);
// 运行引擎：**默认 DSH**（2026-11-20 作者定案“绒花墨坊绑死 DSH，以后都走 DSH”）。
// 2026-11-24 修：这里原来默认空串 + 强制显式选择，选项里还**没有 dsh**，
// 底下一句还在推荐 direct / self —— 新建项目会被直接引到回退通道，
// 与定案相反。现在默认 dsh，其余三项标成回退通道，不再要求先选。
const initEngine = ref("dsh");
const initStyleNotes = ref("");
/* 本次会话里用户主动关掉向导 → 不再自动弹（2026-12-03）。
   关掉不等于“已经填好”：书名仍是空的，流水线页的“还差几项”会继续说；
   下次启动仍会弹（sessionStorage 不跨进程），所以不会悄悄漏掉。 */
const INIT_DISMISS_KEY = "mofang_init_wizard_dismissed";
function initWizardDismissed() {
  try { return sessionStorage.getItem(INIT_DISMISS_KEY) === "1"; } catch (e) { return false; }
}
function closeInitWizard() {
  showInitWizard.value = false;
  initConfirm.value = { open: false, agreed: false, busy: false };
  try { sessionStorage.setItem(INIT_DISMISS_KEY, "1"); } catch (e) { /* 忽略 */ }
  say("已跳过初始化：书名/题材/章数可在“项目”页的“本书信息”里改");
}

async function checkInitWizard() {
  // 首次加载时检查是否需要显示初始化向导
  const cfg = await api("/config/project");
  if (cfg.status === 200 && cfg.data.ok) {
    const book = cfg.data.config?.book || {};
    if (!book.name || book.name === "示例书名（待填写）" || !book.chapters) {
      if (initWizardDismissed()) return;   // 本次会话已主动关掉
      showInitWizard.value = true;
      // 每次回到默认 DSH：新建项目的正常路径只有这一条，回退通道要主动改。
      initEngine.value = "dsh";
      initBookName.value = book.name === "示例书名（待填写）" ? "" : (book.name || "");
      initBookType.value = book.type || "奇幻";
      initChapters.value = book.chapters || 10;
      initStyleNotes.value = book.style_notes || "";
    }
  }
}

/* 2026-12-31：二次确认改成应用内弹框 + 勾选护栏（S-12），不再用原生 window.confirm；
   确认文里也不再把内部代号 dsh 摆在用户脸上。 */
function submitInitWizard() {
  if (!initBookName.value.trim()) return say("请填写书名");
  if (!initChapters.value || initChapters.value < 1 || initChapters.value > 999) return say("章节数须在 1-999 之间");
  initConfirm.value = { open: true, agreed: false, busy: false };
}
async function confirmInitWizard() {
  const d = initConfirm.value;
  if (!d.agreed) return say("请先勾选确认项");
  d.busy = true;
  const r = await api("/project/init", "POST", {
    name: initBookName.value,
    type: initBookType.value,
    chapters: initChapters.value,
    style_notes: initStyleNotes.value,
    engine: initEngine.value || "dsh",
  });
  d.busy = false;
  if (r.status === 200 && r.data.ok) {
    initConfirm.value = { open: false, agreed: false, busy: false };
    showInitWizard.value = false;
    say("项目初始化完成");
    await refresh();
    await loadSelftest();   // 2026-12-31：初始化后高级检查自动刷新（此前只拉过一次，停在旧结论）
  } else {
    say("初始化失败: " + (r.data.error || r.data.message || r.status));
  }
}

/* ---------- 素材管理 ---------- */
const materials = ref([]);      // [{name, size, modified, kind, ext, md5}]
const materialsLoaded = ref(false);
const materialEdit = ref(null);  // {name, content} 正在编辑的素材
const materialEditDirty = ref(false);
const materialDir = ref("");
const newMaterialName = ref("");
const newMaterialContent = ref("");
const newMaterialOpen = ref(false);
// 索引与实物对账（2026-11-05，P2-3）：素材目录里躺着 `00_大纲收束索引.md` 这类
// 登记表，声称 96 篇而实际只有 41 篇。管线读素材一直以文件系统为准，但作者看索引
// 会以为齐了。这里把差异摆在页首 —— 以实物为准，别信登记表。
const materialReconcile = ref(null);
const reconcileOpen = ref(false);
// P0（2026-12-27）：素材台账摘要 + 上次归并回执 + 筛选/批量判定
const materialReceipt = ref(null);
const materialLedger = ref(null);
const materialReceiptOpen = ref(false);
const matFilter = ref("all");
const matQuery = ref("");
const matDecisionReason = ref("");
// P1（2026-12-27）：AI 初筛报告只读展示；扫描是后台 job，界面轮询。
const materialScreen = ref(null);
const matScreenBusy = ref(false);
// P2 加固：重新归并统一走应用内确认框（不用 window.confirm）；
// mode=cleanup 是“重新归并清理”——不把旧定稿快照放进提示词。
const matReMergeDlg = ref({
  open: false, mode: "normal", agreed: false, busy: false, warn: "",
});

/* ---------- 条目讨论入口（2026-11-05，试跑第 16 条） ----------
   素材卡 / 设定条目上各一个“讨论”；结论落 data/state/entry_discuss.json，
   定稿后可在同一个抽屉里“写回设定集”（走 /setting/status）。 */
const edTarget = ref(null);      // {kind, name, label} | null
const edRef = ref(null);
function openEntryDiscuss(kind, name, label) {
  edTarget.value = { kind, name, label: label || name };
  nextTick(() => edRef.value?.show?.());
}

async function loadMaterials() {
  const r = await api("/materials/list");
  if (r.status === 200) {
    materials.value = r.data.items || [];
    materialDir.value = r.data.dir || "";
    materialReceipt.value = r.data.receipt || null;
    materialLedger.value = r.data.ledger || null;
    materialsLoaded.value = true;
  } else {
    say("加载失败: " + (r.data.error || r.status));
  }
  // 对账失败不影响素材列表（它是提示，不是依赖）。
  const rc = await api("/materials/reconcile");
  materialReconcile.value = rc.status === 200 ? rc.data : null;
  // 阶段 1 会读哪些 / 跳过哪些（不调模型，只读）；失败同样不影响列表。
  const sc = await api("/materials/scan");
  materialScan.value = sc.status === 200 ? sc.data : null;
  await loadMaterialScreen();  // 上次 AI 初筛报告（P1）；失败不影响列表
  loadMatUndo();       // 可撤回操作清单（失败不影响列表）
}

async function loadMaterialScreen() {
  const r = await api("/materials/screen");
  materialScreen.value = r.status === 200 ? r.data : null;
}

/* ---------- 素材多选 / 批量搬运 / 撤回（2026-11-05，试跑第 6 条） ----------
   病：作者把素材误拖进“结构化卡片”，狂按撤回键无效，也没有任何批量入口。
   实现取“浏览器文件管理器那一套”最小可用集：
     点选 / Ctrl 加选 / Shift 连选 / 全选 → 底部批量条（移动 · 删除 · 取消）
   + 每次搬运/删除都进撤回栈（后端记日志，删除是搬进回收站、不是真删）。 */
const matSel = ref([]);            // 选中的文件名
const matLastIdx = ref(-1);        // Shift 连选的锚点
const matUndo = ref([]);           // 可撤回的操作（新的在前）
const matBusy = ref(false);
const matConfirmDelete = ref(false);

/* ---------- 素材台账：筛选 / 批量判定（P0，2026-12-27） ---------- */
const matStateCounts = computed(() => {
  const c = { undecided: 0, adopted: 0, uncertain: 0, rejected: 0 };
  for (const m of materials.value) {
    const k = m.state || "undecided";
    if (k in c) c[k] += 1;
  }
  return c;
});
const matConflictCount = computed(
  () => materials.value.filter((m) => (m.conflict_count || 0) > 0).length);
const matZeroCount = computed(
  () => materials.value.filter((m) => !!(m.receipt && m.receipt.zero_output)).length);
const matNotInModelCount = computed(
  () => materials.value.filter((m) => !!(m.receipt && m.receipt.in_model === false)).length);
const matNotRunCount = computed(() => materials.value.filter((m) => !m.receipt).length);
const matNoiseIndex = computed(() => {
  const idx = new Map();
  for (const n of ((materialScreen.value && materialScreen.value.noise) || [])) {
    if (n && n.sha256) idx.set(n.sha256, n);
  }
  return idx;
});
function matNoiseFor(m) {
  if (!m) return null;
  const st = m.state || "undecided";
  // 已明确采用的素材，AI 的“疑似噪音”建议不再顶在脸上；未判/存疑的才需要作者再判。
  if (st !== "undecided" && st !== "uncertain") return null;
  return matNoiseIndex.value.get(m.sha256) || null;
}
function matNoiseTitle(m) {
  const n = matNoiseFor(m);
  if (!n) return "";
  const q = String(n.quote || "").trim();
  return "AI 初筛候选（不是结论）：" + String(n.reason || "疑似低信息噪音")
    + (q ? "；原文：" + q : "") + "。判不判由你。";
}
const matAiNoiseCount = computed(
  () => materials.value.filter((m) => !!matNoiseFor(m)).length);
const matScreenCounts = computed(
  () => (materialScreen.value && materialScreen.value.counts) || {});
const matFilters = computed(() => [
  { key: "all", label: "全部", count: materials.value.length },
  { key: "undecided", label: "未判", count: matStateCounts.value.undecided },
  { key: "adopted", label: "采用", count: matStateCounts.value.adopted },
  { key: "uncertain", label: "存疑", count: matStateCounts.value.uncertain },
  { key: "rejected", label: "否决", count: matStateCounts.value.rejected },
  { key: "conflict", label: "有冲突", count: matConflictCount.value },
  { key: "ai_noise", label: "AI 疑似噪音", count: matAiNoiseCount.value },
  { key: "zero", label: "未进设定集", count: matZeroCount.value },
  { key: "not_in_model", label: "未进模型", count: matNotInModelCount.value },
  { key: "not_run", label: "未跑", count: matNotRunCount.value },
]);
const matFiltered = computed(() => {
  const f = matFilter.value;
  const q = matQuery.value.trim().toLowerCase();
  return materials.value.filter((m) => {
    if (q && !String(m.name || "").toLowerCase().includes(q)) return false;
    if (f === "all") return true;
    if (["undecided", "adopted", "uncertain", "rejected"].includes(f)) {
      return (m.state || "undecided") === f;
    }
    if (f === "conflict") return (m.conflict_count || 0) > 0;
    if (f === "ai_noise") return !!matNoiseFor(m);
    if (f === "zero") return !!(m.receipt && m.receipt.zero_output === true);
    if (f === "not_in_model") return !!(m.receipt && m.receipt.in_model === false);
    if (f === "not_run") return !m.receipt;
    return true;
  });
});
const MAT_STATE_LABELS = { undecided: "未判", adopted: "采用", uncertain: "存疑", rejected: "否决" };
function matStateLabel(m) {
  return m.state_label || MAT_STATE_LABELS[m.state || "undecided"] || "未判";
}
function matStateClass(m) {
  return ({ adopted: "st-done", uncertain: "st-gate", rejected: "st-failed" }[m.state] || "st-pending");
}
function matStateTitle(m) {
  const t = [matStateLabel(m)];
  if (m.state_reason) t.push(m.state_reason);
  if (m.state_at) t.push(m.state_at);
  if (m.conflict_count) t.push("待裁决冲突 " + m.conflict_count + " 处");
  return t.join(" · ");
}
function matReceiptStatusLabel(st) {
  return ({
    pending: "进了模型", dedup: "重复，已去重", throttled: "已定稿，未重读",
    incremental: "已并入上一轮（增量）",
    meta: "元文件，不读", unsupported: "类型不支持", failed: "归一化失败",
    not_run: "未进本轮", over_budget: "超上限，未进模型",
    adopted: "采用", uncertain: "存疑", rejected: "否决（未进）",
  }[st] || st || "未知");
}
function matReceiptText(m) {
  if (!m.receipt) return "未跑";
  const st = m.receipt.status;
  if (m.receipt.reused && st === "pending") return "未重跑（素材无变化）";
  if (st === "pending") {
    if (m.receipt.zero_output === true) return "进模型 · 未进设定集";
    if (typeof m.receipt.entries === "number") return "进模型 · 引用 " + m.receipt.entries + " 条";
    return "进模型";
  }
  if (st === "rejected") return "已否决，未进";
  return matReceiptStatusLabel(st);
}
function matReceiptClass(m) {
  if (!m.receipt) return "st-pending";
  if (m.receipt.status === "rejected") return "st-failed";
  if (m.receipt.zero_output === true) return "st-warn";
  if (m.receipt.status === "pending") return "st-done";
  return "st-pending";
}
function matReceiptTitle(m) {
  if (!m.receipt) return "上一轮素材归并之后新增或改过，下一轮才会进";
  const t = [matReceiptStatusLabel(m.receipt.status)];
  if (m.receipt.reason) t.push(m.receipt.reason);
  if (typeof m.receipt.entries === "number" && m.receipt.in_model) {
    t.push("设定集里引用它的条目：" + m.receipt.entries + " 条");
  }
  if (m.receipt.samples && m.receipt.samples.length) t.push("例：" + m.receipt.samples.join("；"));
  return t.join(" · ");
}
function matToggleAllVisible() {
  const names = matFiltered.value.map((m) => m.name);
  if (!names.length) return;
  const allOn = names.every((n) => matSel.value.includes(n));
  if (allOn) {
    matSel.value = matSel.value.filter((n) => !names.includes(n));
  } else {
    matSel.value = Array.from(new Set([...matSel.value, ...names]));
  }
}
async function matDecide(action) {
  if (!matSel.value.length || matBusy.value) return;
  const reason = matDecisionReason.value.trim();
  if (action === "reject" && !reason) {
    say("否决必须写理由：为什么不用它（无理由的否决留不住）");
    return;
  }
  const selected = materials.value.filter(
    (m) => matSel.value.includes(m.name) && m.sha256);
  if (!selected.length) {
    say("选中的素材缺少 sha256，刷新后再试");
    return;
  }
  const names = {};
  for (const m of selected) names[m.sha256] = m.name;
  matBusy.value = true;
  try {
    const r = await api("/materials/decision", "POST", {
      hashes: Object.keys(names), action, reason, names,
    });
    if (r.status === 200 && r.data.ok) {
      const label = { adopt: "标记为采用", uncertain: "标记为存疑",
        reject: "标记为否决", clear: "清除判定" }[action] || "已判定";
      const changed = r.data.changed ?? selected.length;
      const skipped = (r.data.skipped || []).length;
      say(label + "：" + changed + " 个" + (skipped ? "（" + skipped + " 个无需改动）" : "")
        + "；只记在素材上，否决在下次归并时生效");
      matDecisionReason.value = "";
      matClearSel();
      await loadMaterials();
    } else {
      say("判定失败: " + (r.data.error || r.status));
    }
  } catch (e) {
    say("判定失败: " + (e.message || e));
  } finally {
    matBusy.value = false;
  }
}

let matScreenTimer = null;
async function runMaterialScreen() {
  if (matScreenBusy.value) return;
  matScreenBusy.value = true;
  try {
    const r = await api("/materials/screen", "POST", {});
    if (r.status === 202 && r.data && r.data.job_id) {
      say("AI 初筛已开始（任务 " + r.data.job_id + "）—— 只产候选，不改判定", "ok");
      watchMaterialScreen(r.data.job_id);
    } else {
      matScreenBusy.value = false;
      say("AI 初筛没启动：" + humanError(r, "初筛"), "bad");
    }
  } catch (e) {
    matScreenBusy.value = false;
    say("AI 初筛请求没发出去：" + (e && e.message ? e.message : e), "bad");
  }
}
function watchMaterialScreen(jid) {
  if (!jid) { matScreenBusy.value = false; return; }
  if (matScreenTimer) clearInterval(matScreenTimer);
  let polls = 0;
  matScreenTimer = setInterval(async () => {
    polls += 1;
    if (polls > 900) {              // 30 分钟兜底：任务丢了也不无限转圈
      clearInterval(matScreenTimer);
      matScreenTimer = null;
      matScreenBusy.value = false;
      say("AI 初筛等待超时（30 分钟）—— 请查看“📋 日志”", "warn");
      return;
    }
    let r;
    try { r = await apiOnce("/jobs/" + jid); } catch (e) { return; }
    if (!r) return;
    if (r.status === 404) {
      clearInterval(matScreenTimer);
      matScreenTimer = null;
      matScreenBusy.value = false;
      say("AI 初筛的任务记录已丢失（后端可能重启过）—— 请刷新后再试", "warn");
      return;
    }
    if (r.status !== 200) return;
    const st = r.data && r.data.state;
    if (st === "running") return;
    clearInterval(matScreenTimer);
    matScreenTimer = null;
    matScreenBusy.value = false;
    if (st === "ok") {
      say(String((r.data && r.data.result) || "AI 初筛完成"), "ok");
      await loadMaterials();
    } else {
      say("AI 初筛失败：" + ((r.data && r.data.result) || "原因不明（看“📋 日志”）"), "bad");
    }
  }, 3000);
}
function openSettingConflicts() {
  switchTab("story");
  nextTick(() => {
    const el = document.querySelector('[data-panel="setting-closure"]');
    if (el) el.scrollIntoView({ block: "start" });
  });
}

function matIsSel(name) { return matSel.value.includes(name); }
function matRowClick(m, idx, ev) {
  const shift = !!(ev && ev.shiftKey);
  const meta = !!(ev && (ev.ctrlKey || ev.metaKey));
  if (shift && matLastIdx.value >= 0) {
    const a = Math.min(matLastIdx.value, idx), b = Math.max(matLastIdx.value, idx);
    const range = matFiltered.value.slice(a, b + 1).map((x) => x.name);
    matSel.value = Array.from(new Set([...matSel.value, ...range]));
    return;
  }
  if (meta) {
    matSel.value = matIsSel(m.name)
      ? matSel.value.filter((x) => x !== m.name)
      : [...matSel.value, m.name];
    matLastIdx.value = idx;
    return;
  }
  // 普通点击 = 只选这一条（再点一次取消）
  matSel.value = (matSel.value.length === 1 && matIsSel(m.name)) ? [] : [m.name];
  matLastIdx.value = idx;
  matConfirmDelete.value = false;
}
function matSelectAll() {
  matSel.value = Array.from(new Set([...matSel.value, ...matFiltered.value.map((m) => m.name)]));
  matLastIdx.value = matFiltered.value.length - 1;
}
function matClearSel() { matSel.value = []; matConfirmDelete.value = false; }

async function loadMatUndo() {
  const r = await api("/materials/undo");
  matUndo.value = (r.status === 200 && r.data.ok) ? (r.data.entries || []) : [];
}
async function matMove(to) {
  if (!matSel.value.length || matBusy.value) return;
  matBusy.value = true;
  try {
    const r = await api("/materials/move", "POST", { names: matSel.value, to });
    if (r.status === 200 && r.data.ok) {
      const n = (r.data.moved || []).length;
      const skip = (r.data.skipped || []).length;
      say("已移动 " + n + " 个到" + (to === "cards" ? "素材" : "碎片")
          + (skip ? "（" + skip + " 个跳过：" + r.data.skipped[0].reason + "）" : ""));
      matClearSel();
      await loadMaterials();
      await loadMatUndo();
    } else {
      say("移动失败: " + (r.data.error || r.status));
    }
  } catch (e) {
    say("移动失败: " + (e.message || e));
  } finally {
    matBusy.value = false;
  }
}
async function matDeleteBatch() {
  if (!matSel.value.length || matBusy.value) return;
  // 第一次点 = 武装确认（应用内确认，不用 window.confirm）
  if (!matConfirmDelete.value) { matConfirmDelete.value = true; return; }
  matBusy.value = true;
  try {
    const r = await api("/materials/delete", "POST",
                        { names: matSel.value, confirm: true });
    if (r.status === 200 && r.data.ok) {
      const n = (r.data.deleted || []).length;
      say("已删除 " + n + " 个（进回收站，可撤回）");
      matClearSel();
      await loadMaterials();
      await loadMatUndo();
    } else {
      say("删除失败: " + (r.data.error || r.status));
    }
  } catch (e) {
    say("删除失败: " + (e.message || e));
  } finally {
    matBusy.value = false;
    matConfirmDelete.value = false;
  }
}
async function matUndoLast() {
  if (!matUndo.value.length || matBusy.value) return;
  matBusy.value = true;
  try {
    const r = await api("/materials/undo", "POST", {});
    if (r.status === 200 && r.data.ok) {
      const n = (r.data.undone || []).length;
      say("已撤回一步（搬回 " + n + " 个文件）"
          + ((r.data.skipped || []).length ? "；" + r.data.skipped[0].reason : ""));
      matClearSel();
      await loadMaterials();
      await loadMatUndo();
    } else {
      say("撤回失败: " + ((r.data && r.data.error) || r.status));
    }
  } catch (e) {
    say("撤回失败: " + (e.message || e));
  } finally {
    matBusy.value = false;
  }
}

async function addMaterial() {
  if (!window.mofangAPI?.openFileDialog) {
    say("文件选择需通过 Electron 启动");
    return;
  }
  const r = await window.mofangAPI.openFileDialog({
    title: "添加素材到 materials/raw/",
    properties: ["openFile", "multiSelections"],
  });
  if (!r.ok) return say(r.error || "选择文件失败");
  for (const path of r.paths || []) {
    const a = await api("/materials/add", "POST", { src_path: path });
    if (a.status === 200 && a.data.ok) say("已添加: " + a.data.name);
    else say("添加失败: " + (a.data.error || a.status));
  }
  loadMaterials();
}

/* 酒馆资料导入（2026-11-07，竞品三路之二）：角色卡 .png/.json、世界书 .json。
 * 只写 materials/raw，同名素材卡默认不覆盖；归并仍走阶段 1 与作者审批。 */
async function importTavern() {
  if (!window.mofangAPI?.openFileDialog) {
    say("文件选择需通过 Electron 启动");
    return;
  }
  const r = await window.mofangAPI.openFileDialog({
    title: "导入酒馆角色卡 / 世界书（.png / .json）",
    properties: ["openFile", "multiSelections"],
    filters: [{ name: "酒馆资料", extensions: ["png", "json"] }],
  });
  if (!r.ok) return say(r.error || "选择文件失败");
  const a = await api("/materials/import_tavern", "POST", { paths: r.paths || [] });
  if (a.status === 200 && a.data.ok) {
    let msg = `已导入 ${a.data.written} 张素材卡`;
    if (a.data.skipped) msg += `，跳过 ${a.data.skipped} 个同名（不覆盖）`;
    say(msg);
  } else {
    const why = (a.data.results || [])
      .map((x) => x.error || ((x.skipped || [])[0] || {}).why || "")
      .filter(Boolean).join("；");
    say("导入失败: " + (a.data.error || why || a.status));
  }
  loadMaterials();
}

async function createMaterial() {
  const name = newMaterialName.value.trim();
  if (!name) return;
  const lower = name.toLowerCase();
  if (![".md", ".txt", ".markdown"].some((x) => lower.endsWith(x))) {
    say("新建素材须以 .md / .txt / .markdown 结尾");
    return;
  }
  const a = await api("/materials/new", "POST", { name, content: newMaterialContent.value });
  if (a.status === 200 && a.data.ok) {
    say("已创建: " + a.data.name);
    newMaterialName.value = "";
    newMaterialContent.value = "";
    newMaterialOpen.value = false;
    loadMaterials();
  } else {
    say("创建失败: " + (a.data.error || a.status));
  }
}

async function openMaterialEdit(name) {
  const r = await api("/materials/read/" + encodeURIComponent(name));
  if (r.status === 200 && r.data.ok) {
    materialEdit.value = { name, content: r.data.content };
    materialEditDirty.value = false;
  } else {
    say("读取失败: " + (r.data.error || r.status));
  }
}

async function saveMaterialEdit() {
  if (!materialEdit.value) return;
  if (!window.confirm(
      "确定保存“" + materialEdit.value.name + "”？\\n\\n修改立即生效。")) return;
  const a = await api("/materials/save", "POST", {
    name: materialEdit.value.name,
    content: materialEdit.value.content,
  });
  if (a.status === 200 && a.data.ok) {
    say("已保存");
    materialEditDirty.value = false;
    loadMaterials(); // refresh sizes
  } else {
    say("保存失败: " + (a.data.error || a.status));
  }
}

async function deleteMaterial(name, idx) {
  // 2026-11-05：不再用 window.confirm（Electron 原生框不可靠），改成
  // “选中 + 武装确认”——批量条里的“确认删除”是第二步；文件进回收站、可撤回。
  matSel.value = [name];
  matLastIdx.value = (typeof idx === "number" ? idx : -1);
  matConfirmDelete.value = true;
  say("已选中 1 个文件：点批量条里的“确认删除”执行（进回收站，可撤回）");
}

function openReMerge(mode) {
  matReMergeDlg.value = {
    open: true,
    mode: mode === "cleanup" ? "cleanup" : "normal",
    agreed: false, busy: false, warn: "",
  };
}

async function submitReMerge() {
  const d = matReMergeDlg.value;
  if (!d.agreed) { d.warn = "请先勾选确认项"; return; }
  if (d.busy) return;
  const cleanup = d.mode === "cleanup";
  d.busy = true;
  d.warn = "";
  try {
    const r = await api("/materials/remerge", "POST", cleanup ? { cleanup: true } : {});
    if (r.status === 202 && r.data && r.data.job_id) {
      const jid = r.data.job_id;
      d.open = false;
      d.busy = false;
      const label = cleanup ? "重新归并清理" : "重新归并";
      say(label + "已开始（任务 " + jid + "）", "ok");
      watchJob(jid, label, () => loadMaterials());
    } else {
      d.busy = false;
      d.warn = "没启动：" + humanError(r, cleanup ? "重新归并清理" : "重新归并");
    }
  } catch (e) {
    d.busy = false;
    d.warn = "请求没发出去：" + (e && e.message ? e.message : e);
  }
}

function materialKindLabel(m) {
  return { text: "文本", image: "图片", other: "其他" }[m.kind] || m.kind;
}

function materialIcon(m) {
  return m.kind === "image" ? "🖼" : m.kind === "other" ? "📦" : "📄";
}

function fmtBytes(b) {
  if (b < 1024) return b + " B";
  if (b < 1024 * 1024) return (b / 1024).toFixed(1) + " KB";
  return (b / 1024 / 1024).toFixed(2) + " MB";
}

/* ---------- 服务商/角色模型（2026-11-25 移除，作者定案）----------
   墨坊不再自带模型调用与 Key：模型、渠道、凭据全由 DSH profile 决定。
   原来这里有“服务商增删改 + 每角色选模型 + 写 API Key”三组逻辑与界面，
   已随 F8 第一步删除；后端 /providers/* 与 /models/* 端点同一批下线。 */








// 切换执行引擎。2026-10-31 之前界面上只有一行只读文字，切引擎必须手改 YAML。
const engBusy = ref(false);
// 回退通道默认收起（2026-11-24）：当前引擎不是 dsh 时模板条件会自动展开，
// 所以这里只管“dsh 下用户主动想看”的那一种情况。
const showFallbackEngines = ref(false);
async function switchEngine(eng) {
  if (!models.value || models.value.engine === eng || engBusy.value) return;
  engBusy.value = true;
  try {
    const r = await api("/config/engine", "POST", { engine: eng });
    if (r.status === 200) {
      models.value.engine = r.data.engine;
      say(r.data.message || "已切换引擎");
    } else {
      say("切换失败: " + (r.data?.error || r.status));
    }
  } finally {
    engBusy.value = false;
  }
}



// ---------- API Key 写入（2026-11-25 移除，作者定案）----------
// 墨坊不再持有 Key：凭据在 DSH 的 profile / $DSH_HOME/.env 里。
// 这里原来的“填入 Key / 在文件夹中显示 .env / /env/set”整段随 F8 第一步删除。

/* ---------- 熔断恢复 ---------- */
const restartFromStage = computed(() => {
  if (!state.value) return 1;
  const stages = state.value.stages || [];
  for (const s of stages) {
    if (s.status !== "done") return s.stage;
  }
  return 1;
});

const restartBusy = ref(false);
const restartError = ref("");

function openRestartDlg() {
  restartError.value = "";
  circuitBreakerShow.value = true;
}

/* 恢复运行（2026-11-26 重写）。
   原实现有两个静默洞，作者 2026-11-25 实测“点了两次界面上没有任何变化和提示”：
   ① 先关弹窗再 `window.confirm` —— Electron 下原生对话框可能拿不到焦点，返回 false
      时函数直接 return，界面既没关成功也没提示；
   ② `r.status !== 202` 之外没有任何 catch，fetch 抛错 = 未捕获的 rejection，静默。
   现在：确认动作就是这个按钮本身（弹窗已经说清后果），三态全部落到界面上 ——
   启动成功报任务号，失败把 HTTP 状态和原文留在弹窗里（toast 会消失，弹窗不会）。 */
async function confirmRestart() {
  if (restartBusy.value) return;
  const stage = restartFromStage.value;
  restartBusy.value = true;
  restartError.value = "";
  try {
    // P0-5：先清暂停标记，再启动。两步都成功才算“恢复并继续”；
    // 端点失败就把原因留在弹窗里（用户不再需要靠查盘判断）。
    const rr = await api("/budget/resume", "POST", {});
    if (rr.status !== 200) {
      restartError.value = `恢复失败（HTTP ${rr.status}）：`
        + (rr.data?.error || "后端没给原因，请查看“📋 日志”");
      say(restartError.value, "bad");
      return;
    }
    const r = await api(`/stage/${stage}/run`, "POST", { from_stage: stage });
    if (r.status === 202) {
      circuitBreakerShow.value = false;
      say(`已从阶段 ${stage} 启动（任务 ${r.data?.job_id || "?"}）`
          + (rr.data?.cleared ? "，暂停标记已清除" : "")
          + " —— 进度看顶部状态条", "ok");
      refresh();
    } else {
      restartError.value = `启动失败（HTTP ${r.status}）：`
        + (r.data?.error || "后端没给原因，请查看“📋 日志”");
      say(restartError.value, "bad");
    }
  } catch (e) {
    restartError.value = "启动请求没发出去：" + (e && e.message ? e.message : e);
    say(restartError.value, "bad");
  } finally {
    restartBusy.value = false;
  }
}

/* ---------- 中途修改设定 ---------- */
const originalSetting = ref(null);

async function openSettingEdit() {
  const r = await api("/setting/current");
  if (r.status === 200) {
    originalSetting.value = r.data.setting || {};
    settingEditDisclaimer.value = true;
  } else {
    say("加载设定失败");
  }
}

function cancelSettingEdit() {
  settingEditDisclaimer.value = false;
  originalSetting.value = null;
}

async function confirmSettingEdit() {
  settingEditDisclaimer.value = false;
  settingEditOpen.value = true;
  const r = await api("/setting/current");
  if (r.status === 200) {
    originalSetting.value = r.data.setting || {};
    settingStamp.value = r.data.mtime ?? null;   // 原文编辑也带同一枚指纹
  }
}

async function saveSettingEdit() {
  const r = await api("/setting/save", "POST", {
    setting: originalSetting.value,
    expected_mtime: settingStamp.value,
  });
  if (r.status === 200) {
    settingEditOpen.value = false;
    originalSetting.value = null;
    // 按盘上重读：主面板不能继续显示保存前的副本（第 7 条）
    await loadSetting(true);
    say("设定已保存，将在下一章节生效");
  } else if (r.status === 409) {
    say("没有保存：盘上设定集已被改过（外部 Agent / 另一个窗口 / CLI）。点“刷新”看盘上版本。");
  } else {
    say(`保存失败: ${r.data?.error || r.status}`);
  }
}

/* ---------- 提示词模板编辑器（prompts/stage[1-7]_*.md） ---------- */
const promptFiles = ref([]);       // [{name, stage, size, modified, backups}]
const promptName = ref("");        // 当前编辑的文件名
const promptContent = ref("");
const promptModified = ref("");
const promptBackups = ref([]);
const promptBackupSel = ref("");   // 选中的历史备份（待回滚）
const promptDirty = ref(false);
const promptLoading = ref(false);
// 出厂副本盘点：{name: {has_factory, diff:{current_lines, factory_lines, identical}}}
// 用户 2026-10-31：“如果被用户改坏了却不能还原默认提示词，就失去了最后的保底”——
// 保底在不在必须**看得见**，而不是点一下按钮才发现没有。
const promptFactory = ref({});

async function loadPromptFactory() {
  const r = await api("/prompts/factory", "GET");
  if (r.status !== 200 || !r.data?.items) return;
  const m = {};
  for (const it of r.data.items) m[it.name] = it;
  promptFactory.value = m;
}

function hasFactory(name) {
  return !!(name && promptFactory.value[name]?.has_factory);
}

// 当前模板是否已经等于出厂版（一致就没必要给"还原"按钮，避免误点覆盖自己刚改的）
function factoryIdentical(name) {
  return !!promptFactory.value[name]?.diff?.identical;
}

async function loadPromptList() {
  if (!window.mofangAPI?.promptsList) {
    say("当前为浏览器预览模式，提示词编辑器需通过 Electron 启动");
    return;
  }
  const r = await window.mofangAPI.promptsList();
  if (!r.ok) {
    say("模板列表加载失败: " + (r.error || ""));
    return;
  }
  promptFiles.value = r.items || [];
  loadPromptFactory();
  if (!promptName.value && promptFiles.value.length) {
    openPrompt(promptFiles.value[0].name);
  }
}

async function openPrompt(name) {
  if (promptDirty.value &&
      !window.confirm("当前模板有未保存的修改，切换后修改将丢失。确定继续？")) return;
  promptName.value = name;
  promptLoading.value = true;
  const r = await window.mofangAPI.promptsGet(name);
  promptLoading.value = false;
  if (!r.ok) {
    say("读取失败: " + (r.error || ""));
    return;
  }
  promptContent.value = r.content || "";
  promptModified.value = r.modified || "";
  promptBackups.value = r.backups || [];
  promptBackupSel.value = "";
  promptDirty.value = false;
}

// 从 prompts/history/ 回滚。走 HTTP 端点而不是本地覆盖文件 ——
// 回滚动作本身也要留痕（旧版仍进备份链），否则出问题时连对照物都没有。
async function restorePrompt(backup) {
  if (!promptName.value || !backup) return;
  if (!window.confirm(
      "用备份回滚 " + promptName.value + "？\n\n"
      + "· 备份文件：" + backup + "\n"
      + "· 当前版本会先留底（所以回滚本身也可撤销）\n"
      + "· 回滚后编辑器会重新载入")) return;
  const r = await api("/prompts/restore", "POST",
                      { name: promptName.value, backup });
  if (r.status === 200) {
    say(r.data?.message || "已回滚");
    await openPrompt(promptName.value);
    loadPromptList();
  } else {
    say("回滚失败: " + (r.data?.error || r.status));
  }
}

// 还原**出厂默认**（读 prompts/factory/，与 history 回滚是两件事）。
// history 存的是“你改过的版本”，它救不了三种事故：滚动淘汰（只留最近 50 份）、
// 用外部编辑器手改（history 里什么都没记）、升级覆盖。出厂副本只由发版流程写入。
async function restorePromptFactory() {
  if (!promptName.value) return;
  const d = promptFactory.value[promptName.value]?.diff || {};
  if (!window.confirm(
      "把 " + promptName.value + " 还原成出厂默认？\n\n"
      + "· 出厂版：" + (d.factory_lines ?? "?") + " 行；你现在的版本："
      + (d.current_lines ?? "?") + " 行\n"
      + "· 你现在的版本会先留底（还原本身也可撤销）\n"
      + "· 还原后编辑器会重新载入")) return;
  const r = await api("/prompts/factory_restore", "POST", { name: promptName.value });
  if (r.status === 200) {
    say(r.data?.message || "已还原出厂默认");
    await openPrompt(promptName.value);
    loadPromptList();
  } else {
    say("还原失败: " + (r.data?.error || r.status));
  }
}

async function savePrompt() {
  if (!promptName.value) return;
  if (!window.confirm(
      "确定保存 " + promptName.value + "？\n\n"
      + "· 旧版会自动留底\n"
      + "· 修改将在下次运行对应阶段时生效\n"
      + "· 若改坏可回滚取回旧版")) return;
  const r = await window.mofangAPI.promptsSave(promptName.value, promptContent.value);
  if (!r.ok) {
    say("保存失败: " + (r.error || ""));
    return;
  }
  promptDirty.value = false;
  say("已保存 " + promptName.value + (r.backup ? "（备份: " + r.backup + "）" : ""));
  // 保存后按盘上重读（问题总账第 7 条）：编辑器里那份必须等于 prompts/ 里的那份，
  // 顺带把备份链刷成盘上的真实列表（回滚下拉不能停在保存前）。
  await loadPromptList();
  if (promptName.value) await openPrompt(promptName.value);
}

/* ⚠️ 这张表必须与后端 STAGE_NAMES / orchestrator.STAGES 同步 —— 漏一个阶段，
   界面上那个阶段就"不存在"（用户 2026-10-26 第 9 条：“阶段 8 在客户端内直接不存在，
   只能靠 agent 提示的隐藏模式”）。后端真源：scripts/utils/stage_artifacts.py。 */
const STAGE_NAMES = {
  1: "素材→设定集", 2: "整体大纲", 3: "逐章大纲", 4: "逐章写作",
  5: "逻辑检查", 6: "润色", 7: "Word 成品", 8: "Markdown 导出",
};
const stageList = computed(() => {
  if (!state.value) return [];
  return state.value.stages.map((s) => ({ ...s, name: STAGE_NAMES[s.stage] || "" }));
});
/* 审批门集合（2026-11-05，试跑第 20 条）：
   **唯一判据在后端**（/state.approval_stages ← utils.approval_policy）。
   此前前端按 “done 且未 approved” 判，阶段 3（逐章大纲）跑完也长出“确认/待审批”，
   而 orchestrator 根本不为阶段 3 停 —— 用户点了放行，流水线毫无变化（“原因不明”）。
   后端没给字段（旧版）才回落到出厂口径 [2, 6]。 */
const approvalStages = computed(() => {
  const g = state.value && state.value.approval_stages;
  return Array.isArray(g) ? g.map(Number) : [2, 6];
});
function isGate(stage) { return approvalStages.value.includes(Number(stage)); }
const gateListText = computed(() =>
  approvalStages.value.slice().sort((a, b) => a - b).join("、"));
const pendingGates = computed(() => {
  if (!state.value) return [];
  return state.value.stages.filter((s) => s.status === "done" && !s.approved && isGate(s.stage));
});
const isRunning = computed(() => !!state.value?.current_job);
/* 试跑一章结束后自动取收据（2026-11-24）：放在 isRunning 之后 —— 这个 watch
   依赖它，写在声明之前会 TDZ 报错（比“忘了写”更难查的坑）。 */
watch(isRunning, async (now, before) => {
  if (before && !now && selftest.value.running) {
    selftest.value.running = false;
    await loadSelftestReceipt(selftest.value.chapter);
    selftest.value.note = "";
    await loadSelftest();
    const v = selftest.value.receipt && selftest.value.receipt.verdict;
    if (v) say(v.text);
  }
});
/* 当前在跑的阶段（没有则 null）。页面里多处要“现在在干嘛”，统一从这里取。 */
const runningStage = computed(() =>
  (state.value?.stages || []).find((s) => s.status === "running") || null);
/* 章级进度是否真的存在。
   2026-10-26 用户反馈“永恒 29%”：running 阶段没有 chapters_done/total_chapters
   时，旧的 progressPct 把它恒算成 0 增量 —— 于是 2 个阶段 done 之后进度条
   永远停在 2/8≈25%（旧版 7 阶段时是 2/7≈29%）不再动。
   现在分两种展示：有章级进度 → 显示百分比；没有 → 显示“阶段 N · 进行中（已 X 分）”
   这个**真话**，而不是一个不动的假数字。

   2026-10-27 再修一层：**当前这一章写到哪**也要算进去。
   用户原话“重写中，已写1字，但是进度99%……卡了很久”——重写单章时分母仍是
   全书章数，9/10 恒定 → 整体 99% 一动不动。stageFraction 给的是本章内进度
   （加强模式按段群 + 本群字数/配额；整章单发按字数/目标下限），拿不到就不假装。 */
function stageFraction(s) {
  if (!s) return 0;
  const chars = Number(s.current_chars) || 0;
  const groups = Number(s.total_groups) || 0;
  const curGroup = Number(s.current_group) || 0;
  if (groups > 0 && curGroup > 0) {
    // 已完成群 + 本群已写比例。卡在 0.99 而非 1：这一章没落盘/没标完成前
    // 不能宣称 100%（否则就是另一个“假绿灯”）。
    const doneGroups = Math.min(Math.max(curGroup - 1, 0), groups);
    const quota = Number(s.current_group_quota) || 0;
    const cur = quota > 0 ? Math.min(chars / quota, 1) : 0;
    return Math.min((doneGroups + cur) / groups, 0.99);
  }
  const low = Number((state.value?.chapter_target_words || [])[0]) || 0;
  if (low > 0 && chars > 0) return Math.min(chars / low, 0.99);
  return 0;
}
const hasStageFraction = computed(() => {
  const s = runningStage.value;
  if (!s) return false;
  if (stageFraction(s) > 0) return true;
  return (s.total_chapters || 0) > 0 && (s.chapters_done || 0) > 0;
});
const progressPct = computed(() => {
  if (!state.value) return 0;
  const stages = state.value.stages || [];
  if (!stages.length) return 0;
  let total = 0;
  let done = 0;
  for (const s of stages) {
    total += 1;
    if (s.status === "done" || s.status === "skipped") { done += 1; continue; }
    if (s.status !== "running") continue;
    const tc = s.total_chapters || 0;
    const cd = s.chapters_done || 0;
    const frac = stageFraction(s);
    // 有真实章级进度才画部分进度；没有就**不假装**（见 hasStageFraction）
    if (tc > 0 && (cd > 0 || frac > 0)) done += Math.min((cd + frac) / tc, 0.99);
  }
  return total > 0 ? Math.round((done / total) * 100) : 0;
});
/* 单章重写的“本章 %”（不拿全书进度冒充） */
const scopeChapterPct = computed(() => {
  const s = runningStage.value;
  if (!s || !s.rewrite_chapter) return null;
  return Math.round(stageFraction(s) * 100);
});
/* “已跑多久”：state 每 2.5s 刷新一次（引用变化），computed 因此会重算，
   不必单独开定时器。 */
function _elapsedText(startedAt) {
  if (!startedAt) return "";
  const t0 = new Date(String(startedAt).replace(" ", "T")).getTime();
  if (!isFinite(t0)) return "";
  const sec = Math.max(0, Math.floor((Date.now() - t0) / 1000));
  if (sec < 60) return sec + " 秒";
  const m = Math.floor(sec / 60);
  if (m < 60) return m + " 分";
  return Math.floor(m / 60) + " 小时 " + (m % 60) + " 分";
}
function _idleSeconds(iso) {
  if (!iso) return 0;
  const t = new Date(String(iso).replace(" ", "T")).getTime();
  if (!isFinite(t)) return 0;
  return Math.max(0, Math.floor((Date.now() - t) / 1000));
}
function _durationText(sec) {
  const m = Math.round(Math.max(0, Number(sec) || 0) / 60);
  if (m < 1) return "不到 1 分钟";
  if (m < 60) return m + " 分钟";
  return Math.floor(m / 60) + " 小时 " + (m % 60) + " 分钟";
}
/* “按当前速度还差多久”：用户 2026-11-25 原话“三套进度各答各的，无法判断还要多久”。
   有 run_started_at 才估（整轮的真实起点）；没有就不假装。百分比是阶段权重，
   不是时间权重，所以文案必须写“估算，仅供参考”。 */
const runEtaText = computed(() => {
  const raw = state.value && state.value.run_started_at;
  if (!raw) return "";
  const t0 = new Date(String(raw).replace(" ", "T")).getTime();
  if (!isFinite(t0)) return "";
  const pct = Number(progressPercent.value) / 100;
  if (pct <= 0.02 || pct >= 0.99) return "";
  const elapsedSec = Math.max(0, (Date.now() - t0) / 1000);
  if (elapsedSec < 120) return "";
  const remainSec = elapsedSec * (1 - pct) / pct;
  if (!isFinite(remainSec) || remainSec < 30) return "";
  return "已跑 " + _elapsedText(raw) + "，按当前速度约还要 " + _durationText(remainSec);
});
/* 会话账本（P2，2026-11-27）：短 id 只给一眼能认的标识；完整 id 放 title。 */
const writingSessionShortId = computed(() => {
  const s = state.value && state.value.writing_session;
  return s && s.id ? String(s.id).slice(0, 8) : "";
});
/* 进行中阶段的**具体事实**：第几章 / 第几群 / 本群多少字 / 多久没新字。
   比一个百分比更能回答“它是在推进还是卡住”（用户 2026-10-26/27 反复提的点）。 */
/* 失败原因短句（2026-11-24）：/state 现在会带回 stages[].error（后端已透出）。
   阶段卡位置窄，超过 200 字截断，全文放 title 里。 */
function shortErr(e) {
  const t = String(e || "").trim();
  if (!t) return "";
  return t.length > 200 ? t.slice(0, 200) + "…" : t;
}

function stageDetail(s) {
  if (!s || s.status !== "running") return "";
  const bits = [];
  if (s.rewrite_chapter) bits.push("重写第 " + s.rewrite_chapter + " 章");
  else if (s.current_chapter) bits.push("第 " + s.current_chapter + " 章");
  const groups = Number(s.total_groups) || 0;
  const curGroup = Number(s.current_group) || 0;
  const isFile = s.current_chars_source === "file";
  const fileWords = Number(s.current_group_words || s.current_chars) || 0;
  const fileBytes = Number(s.current_group_bytes) || 0;
  const textChars = Number(s.current_text_chars || s.current_chars) || 0;
  if (groups > 0 && curGroup > 0) {
    let g = "第 " + curGroup + "/" + groups + " 群";
    if (isFile) {
      // 正文写在文件里（hermes/agent 的 write_file）：报盘上事实，不报文本流。
      g += " · 本群约 " + fileWords + " 字";
      if (fileBytes > 0) g += " / " + fileBytes + " 字节";
    } else {
      const quota = Number(s.current_group_quota) || 0;
      // “文本流”是引擎侧说法，作者看不懂；直接说“已写 N/M 字”。
      if (quota > 0) g += " · 已写 " + textChars + "/" + quota + " 字";
    }
    bits.push(g);
  } else if (isFile) {
    bits.push("正文约 " + fileWords + " 字" + (fileBytes ? " / " + fileBytes + " 字节" : ""));
  } else if (textChars > 0) {
    bits.push("已写 " + textChars + " 字");
  }
  const idle = _idleSeconds(s.current_chars_at);
  if (idle >= 45) bits.push(Math.floor(idle) + " 秒无活动");
  return bits.join(" · ");
}
/* job 种类 → 人话（2026-11-26）。
   为什么需要：不是所有 job 都是“阶段”。精修/多方案/节点修订这些 job 没有
   对应的 stage 状态，旧代码落到兜底文案“正在启动…”并且**永远不换**——
   作者看到的就是“卡在正在启动”，而他真正需要知道的是“哪个任务在跑、跑到第几步”。 */
function jobKindLabel(kind) {
  const k = String(kind || "");
  if (!k) return "";
  if (/^stage[1-8]$/.test(k)) return "阶段 " + k.slice(5);
  if (k === "stages") return "多道工序";
  if (k === "stage2_multi") return "多方案生成";
  if (k === "refine_outline") return "大纲精修";
  if (k.startsWith("refine_node_")) return "节点修订";
  if (k.startsWith("refine_ch")) return "章节精修";
  return k;
}

const runningStageLabel = computed(() => {
  const s = runningStage.value;
  if (!s) {
    if (!state.value?.current_job) return "";
    // 非阶段 job：说清“是什么任务 + 走到第几步”，绝不再用“正在启动…”这种
    // 不含信息的兜底（它对用户唯一的作用是让人以为卡住了）。
    const j = lastJob.value || {};
    const kind = jobKindLabel(j.kind);
    const p = j.progress;
    if (p && (p.index || p.count)) {
      const head = kind || "任务";
      const step = `第 ${p.index || "?"} / ${p.count || "?"} 步`;
      return head + " · " + step + (p.message ? " · " + p.message : "");
    }
    const id = state.value.current_job;
    return (kind || "任务") + " 运行中（" + id + "）";
  }
  const name = "阶段 " + s.stage + " " + (STAGE_NAMES[s.stage] || "");
  const detail = stageDetail(s);
  if (detail) return name + " · " + detail;
  const total = s.total_chapters || 0;
  const done = s.chapters_done || 0;
  if (total > 0 && done > 0) return name + " · 已完成 " + done + "/" + total + " 章";
  const el = _elapsedText(s.started_at);
  return name + " · 进行中" + (el ? "（已 " + el + "）" : "");
});
/* 阶段名（含 8）。流水线卡片、收件箱等处复用它，避免各处再写一张表。 */
function stageNameOf(n) {
  return STAGE_NAMES[n] || "";
}

// 预计剩余成本（基于已完成阶段的平均成本）
const estimatedRemainingCost = computed(() => {
  if (!state.value || !costSummary.value) return null;
  const stages = state.value.stages || [];
  const doneStages = stages.filter(s => s.status === "done");
  if (!doneStages.length) return null;
  // 真源是 costSummary.totals.cost_yuan（/costs/summary 的 totals 子对象）。
  // 2026-10-24 修：原写 costSummary.value.total_yuan（字段不存在 → undefined），
  // 除法得 NaN → 流水线条渲染成“预计剩余 ¥NaN”。现在守卫到有限数才显示。
  const spentYuan = Number(costSummary.value?.totals?.cost_yuan);
  if (!isFinite(spentYuan)) return null;
  const avgCostPerStage = spentYuan / doneStages.length;
  const remaining = stages.filter(s => s.status !== "done").length;
  if (!remaining) return null;
  return (avgCostPerStage * remaining).toFixed(2);
});
const allDone = computed(() => {
  if (!state.value) return false;
  const stages = state.value.stages || [];
  return stages.length > 0 && stages.every((s) => s.status === "done");
});
const currentStageText = computed(() => {
  if (!state.value) return "—";
  const stages = state.value.stages || [];
  const running = stages.find((s) => s.status === "running" || s.status === "retrying");
  if (running) {
    const label = running.status === "retrying" ? "自动重试中" : "运行中";
    return "阶段 " + running.stage + "·" + (STAGE_NAMES[running.stage] || "") + "（" + label + "）";
  }
  // 2026-12-31：失败/被打回的阶段必须比“还有没跑的”优先 ——
  // 否则阶段 1 失败时会显示“阶段 2 待运行”，和下面的“下一步：运行阶段 1…上次运行失败”打架。
  const failed = stages.find((s) => s.status === "failed" || s.status === "rejected");
  if (failed) return "阶段 " + failed.stage + "·" + (STAGE_NAMES[failed.stage] || "") + "（需处理）";
  const pending = stages.find((s) => s.status === "pending");
  if (pending) return "阶段 " + pending.stage + "·" + (STAGE_NAMES[pending.stage] || "") + "（待运行）";
  if (stages.every((s) => s.status === "done")) return "全部完成";
  return "—";
});
/* 自检分组（2026-12-03）：7 项平铺时，"哪几项真拦路"要一行行读。
   拦路的（block）与提醒（warn）留在上面，已就绪的收成一行可展开 —— 卡片少一半高度，
   但信息一条不少（点一下就在）。 */
const selftestIssues = computed(() => {
  const items = (selftest.value.pre && selftest.value.pre.items) || [];
  const rank = { block: 0, warn: 1, info: 2 };
  return items.filter((it) => !it.ok)
    .slice()
    .sort((a, b) => (rank[a.level] ?? 3) - (rank[b.level] ?? 3));
});
const selftestReady = computed(() => {
  const items = (selftest.value.pre && selftest.value.pre.items) || [];
  return items.filter((it) => it.ok);
});
const selftestBlocks = computed(
  () => selftestIssues.value.filter((it) => it.level === "block").length);
const selftestWarns = computed(
  () => selftestIssues.value.filter((it) => it.level !== "block").length);
const selftestReadyNames = computed(
  () => selftestReady.value.map((it) => it.label).join(" · "));
const showReady = ref(false);

/* 订阅引擎口径（2026-12-03，作者问“花费是否准”）：dsh 走订阅，金额恒 0、token 照记。
   把 ¥0.00 直接摆在“累计花费”里，看起来像没算对 —— 这是口径问题，不是算法问题。
   所以订阅下改说“调用 N 次 · 订阅制不计费”，把真正的止烧闸门（token）留在旁边。 */
const subscriptionEngine = computed(
  () => !!(state.value && state.value.engine === "dsh"));
function fmtTokShort(v) {
  const n = Number(v) || 0;
  if (n >= 1e8) return (n / 1e8).toFixed(n % 1e8 ? 1 : 0) + " 亿";
  if (n >= 1e4) return (n / 1e4).toFixed(n % 1e4 ? 1 : 0) + " 万";
  return fmtTok(n);
}
const tokenLimitShort = computed(() => {
  const lim = state.value && state.value.budget && state.value.budget.token_limit;
  return lim ? fmtTokShort(lim.max_total_tokens) : "—";
});

const doneStages = computed(() => {
  if (!state.value) return 0;
  return state.value.stages.filter((s) => s.status === "done").length;
});
const totalStages = computed(() => {
  if (!state.value) return 7;
  return state.value.stages.length || 7;
});
const progressPercent = computed(() => progressPct.value);

function statusBadge(s) {
  return { pending: "待办", running: "进行中", done: "完成", failed: "失败", rejected: "已打回", retrying: "自动重试中", stopped: "已中断", partial: "按范围完成", awaiting_external: "等外部执行" }[s] || s;
}
function partsTitle(parts) {
  /* 段群进度（2026-11-03）：加强模式逐群落盘，拼装前这些字已经在盘上了。 */
  return Object.entries(parts || {})
    .map(([n, v]) => `第 ${n} 章：${v.done}/${v.total || "?"} 群 · 约 ${v.words || 0} 字`)
    .join("\n") + "\n\n点“运行”会从断点接着写（已写入的段落群不会重跑）。";
}
/* F17：不合格章的三条出路。都调既有端点，失败就照实说（不静默）。 */
async function fixInvalid(kind, invalidMap) {
  const ns = Object.keys(invalidMap || {}).map(Number).filter(Boolean).sort((a, b) => a - b);
  if (!ns.length) return;
  const n = ns[0];
  if (kind === "accept") {
    say(`第 ${n} 章按现状接受（判定页里可以逐条勾选，避免它一直报不合格）`);
    return;
  }
  const body = kind === "expand"
    ? { chapter: n, feedback: "这一章判不合格：请按目标字数补长，并逐条修正判定里的问题，不要改动别的段。" }
    : { n };
  const path = kind === "expand" ? "/refine/chapter" : "/chapters/rewrite";
  try {
    const r = await api(path, "POST", body);
    // self 模式：这两个动作都改成“出任务书”（草稿 + 你采用才落盘），没有 job（2026-11-08）
    if (r.status === 202 && r.data && r.data.mode === "self") {
      say(`第 ${n} 章：已出任务书（不调模型）\n${r.data.task}\n`
          + `交给外部执行方写到 ${r.data.draft}，写完回章节页点“采用草稿”。`);
    } else if (r.status === 200 || r.status === 202) {
      say(kind === "expand" ? `第 ${n} 章开始补长（进度看流水线页）` : `第 ${n} 章开始重写（旧稿已备份）`);
      setTimeout(loadState, 1200);
    } else {
      say(`没跑起来：${(r.data && (r.data.error || r.data.message)) || r.status}`);
    }
  } catch (e) {
    say("请求失败：" + e.message);
  }
}
// 金额的唯一格式（2026-11-21 定规则）：**两位小数**，非 0 但不足一分写“<¥0.01”。
// 此前全仓 5 种精度混用（toFixed 1/2/3/4/0 都在用），同一个成本页上
// ¥12.3456 / ¥0.0000 / ¥3.7500 / ¥50.0000 并排 —— 看着像四个不同的量。
// 为什么留“<¥0.01”而不是抹成 ¥0.00：一次真花钱的调用花掉 ¥0.004，写 0 就是谎。
function fmtYuan(v) {
  const n = Number(v || 0);
  if (!isFinite(n)) return "¥0.00";
  if (n !== 0 && Math.abs(n) < 0.01) return "<¥0.01";
  return (n < 0 ? "-¥" : "¥") + Math.abs(n).toFixed(2);
}
function fmtNum(v) { return Number(v || 0).toLocaleString("zh-CN"); }
/* 体积一律用既有的 fmtBytes（App.vue:1915），别再写第二份 —— 名字撞车会直接编译失败。 */
function fmtTime(iso) { return (iso || "").replace("T", " "); }

/* ============================================================
   UX 增强（2026-09-15）
   ① 一键工作流：选阶段 → 估成本 → 一键跑 → 跑完自动提示下一步
   ② 键盘快捷键 + 命令面板（Ctrl+K）
   ③ 失败/卡住阶段的错误恢复一级入口（重试 / 跳过 / 回退 / 日志）
   ============================================================ */

/* ---------- ① 一键工作流 ---------- */
// 页签注册表：数字键直接跳页签（13 个页签就是这套“工作阶段”导航）
const TAB_ORDER = [
  { t: "pipeline", name: "流水线", key: "1" },
  { t: "chapters", name: "章节", key: "2" },
  { t: "materials", name: "素材", key: "3" },
  { t: "story", name: "设定", key: "4" },
  { t: "outline", name: "大纲", key: "5" },
  { t: "outline_chapters", name: "分章", key: "6" },
  { t: "review", name: "审稿", key: "7" },
  { t: "sandbox", name: "改稿审核", key: "" },
  { t: "proofread", name: "校对", key: "8" },
  { t: "style", name: "文风", key: "9" },
  { t: "inbox", name: "收件箱", key: "0" },
  { t: "cost", name: "成本", key: "" },
  { t: "project", name: "项目", key: "" },
  { t: "settings", name: "设置", key: "" },
  { t: "export", name: "导出", key: "" },
];

// ---- 活一 自由模式：快速运行从"单选"改成"勾选集合" ----
// 勾几件跑几件；单数 quickStage 只读视图 = 最近一次勾的那件 —— 预估显示与按钮
// 禁用沿用旧读法，改动面就不再扩散到模板每一处。
const quickStages = ref([]);
const quickStage = computed(() => quickStages.value.length
  ? quickStages.value[quickStages.value.length - 1] : null);

function toggleQuickStage(n) {
  const i = quickStages.value.indexOf(n);
  if (i >= 0) quickStages.value.splice(i, 1);
  else quickStages.value = [...quickStages.value, n].sort((a, b) => a - b);
}

// 常用组合：起名存本地，下次一键回填（存 localStorage，不占后端）
const stageCombos = ref(JSON.parse(localStorage.getItem("mofang_stage_combos") || "[]"));
const comboName = ref("");
const comboPick = ref("");
// 自动跑下拉（2026-12-03）：两个模式收进一枚按钮，不再并排 + 挂说明。
const autoMenu = ref(null);
const advCheck = ref(null);
// B′（2026-12-03 作者选）：状态条只读；选择在独立弹层里 —— 两件事不再共用一枚胶囊。
const stagePickOpen = ref(false);
const rangeFrom = ref(5);
function pickFrom(n) {
  const from = Number(n) || 1;
  quickStages.value = stageList.value
    .filter((s) => s.stage >= from)
    .map((s) => s.stage);
}
function closeAutoMenu() { if (autoMenu.value) autoMenu.value.open = false; }
// “更多 ▾”（2026-12-05）：一键工作流标题行的低频动作与“重看引导”共用这一个入口。
// 只是换了入口，动作本身没变 —— 命令面板 / 快捷键键盘仍直达，插话记录仍在同一函数上。
const moreMenu = ref(null);
function closeMoreMenu() { if (moreMenu.value) moreMenu.value.open = false; }
function moreMenuPick(kind) {
  closeMoreMenu();
  if (kind === "palette") paletteOpen.value = true;
  else if (kind === "intervene") toggleInterveneHistory();
  else if (kind === "help") helpOpen.value = true;
  else if (kind === "guide") reopenGuide();
}

function pickAutoRun(stream) {
  closeAutoMenu();
  if (isRunning.value || agentRunLocked.value) return say(AGENT_LOCK_HINT);
  if (stream) runPipelineStreamFull(); else runPipelineFull();
}
// “N 项待处理”点得动：滚到页尾的高级检查并展开，而不是一个点不动的徽标。
function openAdvancedCheck() {
  const el = advCheck.value;
  if (!el) return;
  el.open = true;
  el.scrollIntoView({ behavior: "smooth", block: "center" });
}

function persistCombos() {
  localStorage.setItem("mofang_stage_combos", JSON.stringify(stageCombos.value));
}
function saveCombo() {
  const name = (comboName.value || "").trim();
  if (!name) return say("先给这组工序起个名字");
  if (!quickStages.value.length) return say("先勾选要保存的工序");
  const stages = [...quickStages.value].sort((a, b) => a - b);
  stageCombos.value = [...stageCombos.value.filter((c) => c.name !== name),
                       { name, stages }];
  persistCombos();
  comboName.value = "";
  say("已保存组合“" + name + "”：" + stages.join(","));
}
function applyCombo() {
  const c = stageCombos.value.find((x) => x.name === comboPick.value);
  if (!c) return;
  quickStages.value = [...c.stages];
  say("已回填组合“" + c.name + "”：" + c.stages.join(","));
}
function removeCombo() {
  if (!comboPick.value) return say("先选要删除的组合");
  stageCombos.value = stageCombos.value.filter((c) => c.name !== comboPick.value);
  persistCombos();
  say("已删除组合");
  comboPick.value = "";
}
const quickEstLoading = ref(false);
const quickEstData = ref(null);
const quickEstError = ref("");

// 下一步（单数）：卡片上的主按钮 / Space 键
const nextAction = computed(() => {
  if (!state.value) return null;
  const stages = state.value.stages || [];
  const gate = stages.find((s) => s.status === "done" && !s.approved && isGate(s.stage));
  if (gate) {
    return { kind: "approve", stage: gate.stage,
             label: "确认阶段 " + gate.stage + "·" + (STAGE_NAMES[gate.stage] || ""),
             hint: "审批门：看过生成的文件再放行" };
  }
  const pend = stages.find((s) => s.status !== "done");
  if (pend) {
    return { kind: "run", stage: pend.stage,
             label: "运行阶段 " + pend.stage + "·" + (STAGE_NAMES[pend.stage] || ""),
             hint: pend.status === "failed" ? "上次运行失败，可重试" : "从断点续跑" };
  }
  if (stages.length && stages.every((s) => s.status === "done")) {
    return { kind: "publish", label: "生成 Word 成品", hint: "八阶段已完成" };
  }
  return null;
});

// 阶段操作折叠（2026-11-21，作者拍板“保留步骤条，列表折叠”）：
// 阶段列表原来每行都摊着运行/流式/打回/跳过一整套按钮，七行叠起来像控制台。
// 默认只展开“下一步所在的那一行”，其余只留状态行；点行尾的展开箭头可手动开合
// （手动开过就记住，不再被下一步抢回去）。失败/打回/跳过的恢复区**不折叠** ——
// 出错时多一次点击才看到“重试”，是最不该省的。
const stageOpen = ref({});
function isStageOpen(s) {
  const k = s && s.stage;
  if (k == null) return true;
  if (Object.prototype.hasOwnProperty.call(stageOpen.value, k)) return !!stageOpen.value[k];
  const nx = nextAction.value;
  // 没有“下一步”可指（八阶段已跑完 / 还没载入）时全展开 —— 全折叠会让人找不到
  // 打回、重跑这些唯一还能做的动作。
  if (!nx || nx.stage == null) return true;
  return nx.stage === k;
}
function toggleStageOpen(s) {
  const k = s && s.stage;
  if (k == null) return;
  stageOpen.value = { ...stageOpen.value, [k]: !isStageOpen(s) };
}

// 候选下一步（复数）：跑完弹出的面板 + 命令面板用
const nextActions = computed(() => {
  const acts = [];
  if (!state.value) return acts;
  const stages = state.value.stages || [];
  const gate = stages.find((s) => s.status === "done" && !s.approved && isGate(s.stage));
  const pend = stages.find((s) => s.status !== "done");
  if (gate) {
    acts.push({ id: "approve:" + gate.stage, kind: "approve", stage: gate.stage,
                label: "确认阶段 " + gate.stage + "·" + (STAGE_NAMES[gate.stage] || "") + "（放行）",
                desc: "审批门 —— 可先去收件箱预览生成的文件" });
  }
  if (pend) {
    acts.push({ id: "run:" + pend.stage, kind: "run", stage: pend.stage,
                label: "运行阶段 " + pend.stage + "·" + (STAGE_NAMES[pend.stage] || ""),
                desc: "从该阶段续跑（先出费用预估）" });
  }
  if (stages[3] && stages[3].status === "done") {
    acts.push({ id: "tab:review", kind: "tab", tab: "review",
                label: "去审稿（章节审查 → 批量精修）",
                desc: "逐条接受/忽略 AI 发现，再一键精修" });
  }
  if (stages[5] && (stages[5].status === "done" || stages[5].status === "running")) {
    acts.push({ id: "tab:proofread", kind: "tab", tab: "proofread",
                label: "去校对（标点/错字/章节节奏）",
                desc: "不调模型的确定性检查，交付 Word 前必跑" });
  }
  if (stages.length && stages.every((s) => s.status === "done")) {
    acts.push({ id: "publish", kind: "publish",
                label: "生成 Word 成品", desc: "输出 output/{书名}_完整版.docx" });
  }
  acts.push({ id: "tab:chapters", kind: "tab", tab: "chapters",
              label: "浏览章节文件", desc: "raw / checked / refined 逐章对比" });
  return acts;
});

watch(quickStages, () => { if (quickStages.value.length) loadQuickEstimate(); },
      { deep: true });

async function loadQuickEstimate() {
  const sel = [...quickStages.value].sort((a, b) => a - b);
  quickEstData.value = null;
  quickEstError.value = "";
  if (!sel.length) return;
  quickEstLoading.value = true;
  // /estimate 一次只认一个 stage → 多选就并行取再相加（本地只读接口，很便宜）
  const rs = await Promise.all(sel.map((n) => api("/estimate?stage=" + n)));
  quickEstLoading.value = false;
  const bad = rs.find((r) => r.status !== 200);
  if (bad) {
    quickEstError.value = humanError(bad, "估算费用");
    return;
  }
  const at = (r, k) => r.data?.totals?.[k] || 0;
  quickEstData.value = {
    totals: {
      tokens_in: rs.reduce((s, r) => s + at(r, "tokens_in"), 0),
      tokens_out: rs.reduce((s, r) => s + at(r, "tokens_out"), 0),
      cost_yuan: rs.reduce((s, r) => s + at(r, "cost_yuan"), 0),
    },
    budget: { exceeds: rs.some((r) => r.data?.budget?.exceeds) },
  };
}

async function execNextAction(a) {
  if (!a) return say("没有可执行的下一步");
  if (a.kind === "run") return runStage(a.stage);
  if (a.kind === "approve") return approve(a.stage);
  if (a.kind === "publish") return runPublish();
  if (a.kind === "tab") return switchTab(a.tab);
  return say("未知的下一步类型: " + a.kind);
}

async function runNextAction() {
  await execNextAction(nextAction.value);
}

async function runQuickStage() {
  if (agentRunGuard()) return;
  const sel = [...quickStages.value].sort((a, b) => a - b);
  if (!sel.length) return say("请先勾选要运行的阶段");
  if (sel.length === 1) return runStage(sel[0]);   // 单选走原路（带预估确认框）
  await confirmRunWithEstimate(
    "运行所选 " + sel.length + " 道工序：" +
      sel.map((n) => n + "·" + (STAGE_NAMES[n] || "")).join(" → "),
    null, () => doRunStages(sel));
}

async function doRunStages(stages) {
  const r = await api("/stages/run", "POST", { stages });
  if (r.status === 202) {
    say("已提交 " + stages.length + " 道工序（任务号 " + r.data.job_id + "），进度见顶栏");
  } else if (r.status === 409 && Array.isArray(r.data.problems)) {
    // 后端执行前统一拦下并给全三要素，原样摊给用户（不跑一半才报）
    say("无法执行（缺上一阶段的文件）：" + r.data.problems.join(" ｜ "));
  } else {
    say("提交失败: " + (r.data.error || r.status));
  }
  refresh();
}

// ---- 活二 Word 导入（外部稿进墨坊）----
// 两段式：先“预检”拿切分清单（不落盘）→ 用户看过再“确认导入”。
// 后端不给 yes 就只出清单，红线“预检未过不落盘”在服务端也成立，不靠前端自觉。
const importPath = ref("");
const importTier = ref("raw");
const importSingle = ref(false);
const importSplitBy = ref("");
const importOverwrite = ref(false);
const docxBusy = ref(false);
const importPreview = ref(null);
const importResult = ref(null);

function importPayload(extra) {
  return Object.assign({
    path: (importPath.value || "").trim(),
    tier: importTier.value,
    single: importSingle.value,
    split_by: (importSplitBy.value || "").trim() || null,
    overwrite: importOverwrite.value,
  }, extra || {});
}

/* 成书提炼（0.7.13，集成自 SP-1024）：把一本**写完的书**抽成正典四表。
   两段式：预演（不调模型、不写盘）→ 开始提炼（后台 job）→ 合并预览 → 确认并进设定集。
   为什么不是一键：提炼要花 token 且会读出几十张卡，用户得先看见规模再决定。 */
const extractPath = ref("");
const extractName = ref("");
const extractPreview = ref(null);
const extractBusy = ref(false);
const extractStatus = ref(null);   // {text, detail, bad}
const extractCamp = ref("");       // 已建目录名（非空 = 同一本不再重复建）
const extractMerge = ref(null);    // 合并预演/结果
const mergeTake = ref([]);         // 同名冲突里勾了要覆盖的那几条（不勾就不写）
let extractTimer = null;

async function pickExtractBook() {
  try {
    const dlg = window.mofangAPI && window.mofangAPI.openFileDialog;
    if (!dlg) return say("这个环境没有系统文件对话框 —— 请在输入框里直接粘 .txt 路径");
    const r = await dlg({ title: "选择要提炼的书稿", properties: ["openFile"],
                          filters: [{ name: "文本", extensions: ["txt", "md"] }] });
    if (!r || r.canceled) return;
    if (r.filePaths && r.filePaths[0]) {
      extractPath.value = r.filePaths[0];
      extractPreview.value = null;
      extractCamp.value = "";
      extractMerge.value = null;
    }
  } catch (e) {
    say("文件对话框不可用：" + (e && e.message ? e.message : e) + " —— 请直接粘路径");
  }
}

async function previewExtractBook() {
  const p = extractPath.value.trim();
  if (!p) return say("先选择或粘贴书稿路径");
  extractBusy.value = true;
  extractPreview.value = null;
  extractCamp.value = "";
  extractMerge.value = null;
  const r = await api("/book_extract/preview", "POST", { path: p });
  extractBusy.value = false;
  if (r.status !== 200 || !r.data.ok) {
    return say("预演失败：" + ((r.data && r.data.error) || r.status));
  }
  extractPreview.value = r.data;
  if (!r.data.ok) say("预演提示：" + (r.data.hint || "章节数不够"));
}

async function startExtractBook() {
  const p = extractPath.value.trim();
  if (!p) return;
  extractBusy.value = true;
  extractMerge.value = null;
  const init = await api("/book_extract/init", "POST",
                         { path: p, name: extractName.value.trim() || undefined });
  if (init.status !== 200 || !init.data.ok) {
    extractBusy.value = false;
    return say("建目录失败：" + ((init.data && init.data.error) || init.status));
  }
  const name = init.data.name;
  extractCamp.value = name;
  const run = await api("/book_extract/run", "POST", { name });
  extractBusy.value = false;
  if (run.status !== 202) {
    return say("启动失败：" + ((run.data && run.data.error) || run.status));
  }
  extractStatus.value = { text: "提炼中…（" + name + "）",
                      detail: "后台跑，关掉面板也不影响；完成后回来点“合并预览”", bad: false };
  pollExtract(name);
}

function pollExtract(name) {
  if (extractTimer) clearTimeout(extractTimer);
  extractTimer = setTimeout(async () => {
    const r = await api("/book_extract/status?name=" + encodeURIComponent(name));
    if (r.status !== 200 || !r.data.ok) {
      extractStatus.value = { text: "读不到提炼进度", detail: (r.data && r.data.error) || String(r.status), bad: true };
      return;
    }
    const st = r.data.state || {};
    const done = r.data.summarized || 0;
    const total = r.data.chapters || 0;
    if (st.state === "running") {
      extractStatus.value = { text: "提炼中 … " + (st.stage_name || "") +
                                "（摘要 " + done + "/" + total + "）",
                          detail: "失败章重跑只补那一章，已完成的不会重烧", bad: false };
      pollExtract(name);
      return;
    }
    if (st.state === "failed") {
      extractStatus.value = { text: "提炼失败", detail: st.error || "（没有更详细的原因）", bad: true };
      return;
    }
    extractStatus.value = { text: "提炼完成：摘要 " + done + "/" + total,
                        detail: "点“合并预览”看看能并进设定集什么", bad: false };
  }, 2500);
}

async function previewExtractMerge() {
  if (!extractCamp.value) return say("先选一本要提炼的书");
  const r = await api("/book_extract/merge", "POST", { name: extractCamp.value });
  if (r.status !== 200) return say("合并预览失败：" + ((r.data && r.data.error) || r.status));
  extractMerge.value = r.data;
  mergeTake.value = [];            // 每次重新预演都从“一条都不覆盖”开始
}

async function confirmExtractMerge() {
  if (!extractCamp.value) return;
  const r = await api("/book_extract/merge", "POST",
                      { name: extractCamp.value, yes: true, take: mergeTake.value });
  if (r.status !== 200) return say("合并失败：" + ((r.data && r.data.error) || r.status));
  extractMerge.value = r.data;
  const taken = (r.data.overwritten || []).length;
  say(taken
    ? ("已并进设定集：按你勾的覆盖了 " + taken + " 条同名冲突，其余同名条目一个字没动（写前已自动备份）")
    : "已并进设定集（同名条目一个字没动；写前已自动备份旧设定，出问题可还原）");
}

async function pickImportDocx() {
  try {
    const dlg = window.mofangAPI && window.mofangAPI.openFileDialog;
    if (!dlg) {
      return say("这个环境没有系统文件对话框 —— 请在输入框里直接粘 .docx 路径");
    }
    const r = await dlg({ title: "选择要导入的 Word 稿",
                          properties: ["openFile"],
                          filters: [{ name: "Word 文档", extensions: ["docx"] }] });
    if (!r || r.canceled) return;
    if (r.filePaths && r.filePaths[0]) {
      importPath.value = r.filePaths[0];
      importPreview.value = null;
      importResult.value = null;
    }
  } catch (e) {
    say("文件对话框不可用：" + (e && e.message ? e.message : e) + " —— 请直接粘路径");
  }
}

async function previewDocxImport() {
  if (!importPayload().path) return say("先选择或粘贴要导入的 .docx 路径");
  docxBusy.value = true;
  importResult.value = null;
  const r = await api("/import/docx", "POST", importPayload());
  docxBusy.value = false;
  if (r.status !== 200) {
    importPreview.value = null;
    const s = [].concat(r.data.suggestions || [], r.data.suggestion || []).join(" ｜ ");
    return say("预检未过：" + (r.data.error || r.status) + (s ? " ｜ " + s : ""));
  }
  importPreview.value = r.data;
}

async function confirmDocxImport() {
  if (!importPreview.value) return say("先点“预检”看切分结果");
  docxBusy.value = true;
  const r = await api("/import/docx", "POST", importPayload({ yes: true }));
  docxBusy.value = false;
  if (r.status !== 200) {
    // conflict（同名章节已存在）不改走自动覆盖 —— 必须用户显式勾“允许覆盖”
    importResult.value = r.data;
    return say(r.data.error || ("导入失败 HTTP " + r.status));
  }
  importResult.value = r.data;
  say("导入成功：" + r.data.wrote + " 章 → data/chapters/" + r.data.tier + "/");
  importPreview.value = null;
  chaptersLoaded.value = false;
  loadChapters();
}

// 跑完自动提示下一步（②"完成后自动跳转"）：检测 job 从“有”到“无”的跳变
const nextPopup = ref(false);
const nextPopupDismissed = ref(localStorage.getItem("mofang_flow_popup") === "0");
const gateJustHit = ref(false); // 刚刚撞门（从非审批门状态跳到审批门）
let wasRunning = false;
let hadGate = false;
const gateArtifacts = ref({}); // {stage: [{path, kind, lines, files, chars, exists}]}

// 加载审批门的产物概况（行数/章节数/字数/是否为空）。
// 2026-10-24 修：原先这里硬编码只有 stage 1/2/6 三个分支，其余阶段（含 trial book
// 实际停着的 stage 4）拿到空 paths → 产物概况那一行永远空白。现在统一走后端
// `GET /gate/artifacts?stage=N`（判据在 utils.stage_artifacts 单源，能数目录里的
// 章节数/字数 —— 前端 readPreview 只读单文件，数不了目录）。旧版后端没有该端点时
// 回落到 readPreview，只对已知是文件的阶段有意义。
async function loadGateArtifacts() {
  // 分段审阅面板跟着 stage2 门一起加载：不加载的话用户点“确认放行”
  // 只会吃到一个 409，看不到“还差哪几段”—— 哑闸。
  if (pendingGates.value.some((g) => g.stage === 2)) await loadSegReview();
  else segReview.value = null;
  const agentGenerated = await isAgentModeConfigured();
  for (const g of pendingGates.value) {
    let items = null;
    try {
      const r = await api("/gate/artifacts?stage=" + g.stage);
      if (r.status === 200 && r.data && r.data.ok) items = r.data.artifacts || [];
    } catch (e) { items = null; }
    if (!items) {
      // 回落（旧后端）：只对产物是单文件的阶段给行数，目录阶段给空。
      const paths = { 1: ["data/setting/setting.json"], 2: ["data/outline/global.md"],
                      6: ["data/outline/polish_report.md"] }[g.stage] || [];
      items = [];
      for (const p of paths) {
        const r = await window.mofangAPI.readPreview(p);
        items.push({ path: p, kind: "file", exists: r.ok,
                     lines: r.ok ? r.content.split("\n").length : 0, files: 0, chars: 0 });
      }
    }
    // ⚠️ 必须无条件赋值：否则端点报错时该 stage 永远是 undefined，
    // 下面“读取中…”的分支会永久卡住（读取中 ≠ 一直读取中）。空数组 = “没有可展示的产物”。
    gateArtifacts.value[g.stage] = items.map((a) => ({ ...a, agent: agentGenerated }));
  }
}

// 是否配置了 Agent 模式（只读 /state 的 agent_mode 开关）。
// ⚠️ 原名 checkAgentOrigin(artifactPath) 注释声称"读取审计日志"但从未实现、
// 参数也没人用 —— 2026-10-11 工单 P1-6 更名纠偏：名实一致，别让它看起来像逐文件溯源。
async function isAgentModeConfigured() {
  try {
    const r = await api("/state");
    if (r.status !== 200) return false;
    return !!r.data?.agent_mode;
  } catch (e) {
    return false;
  }
}

// —— 丙4 分段审阅（收件箱 stage2 门内）——
// 一次读 5 万字的通读负担被拆成“逐段读”，但**放行门槛一分没松**：
// 全部分段通过才允许 approve stage2。勾一段 = 确认自己读过那一段。
// 判据单源在 utils.outline_segments.gate_status，这里只做展示与提交。
const segReview = ref(null);   // GET /outline/segments 的回显（null = 没开分段审批）
const segOpenId = ref("");     // 当前展开阅读的段号（点标题展开/收起）

async function loadSegReview() {
  try {
    const r = await api("/outline/segments");
    segReview.value = (r.status === 200 && r.data && r.data.ok) ? r.data : null;
  } catch (e) {
    segReview.value = null;   // 端点不可用时静默降级：面板不渲染，不影响整本审批
  }
}

async function setSeg(id, approved) {
  const r = await api("/outline/segments/set", "POST", { id, approved });
  if (r.status === 200 && r.data && r.data.ok) {
    say(approved
      ? `已标记 ${id} 通过（${r.data.approved}/${r.data.total}）` + (r.data.all_approved ? "，可以放行阶段2" : "")
      : `已撤销 ${id} 的通过标记（${r.data.approved}/${r.data.total}）`);
  } else {
    // 403 = 不是可信 GUI 来源（浏览器预览拿不到 token），400 = 段号不对
    say(r.data && (r.data.error || r.data.message) ? (r.data.error || r.data.message) : `操作失败: ${r.status}`);
  }
  await loadSegReview();
}

watch(pendingGates, loadGateArtifacts, { immediate: true });

// 撞门通知：当审批门出现时弹通知。
//
// 主路径 = **主进程系统通知**（mofangAPI.notifyGate → Electron new Notification().show()）：
// OS 级、无需授权，也就不存在“点了没反应”的权限死按钮。
// 浏览器预览模式（没有 mofangAPI）才回退到渲染进程的 Notification —— 那条老路
// 正是 2026-10-06 修掉的死按钮：requestPermission 只在 permission === "default"
// 时才动作，而打包态通常已是 granted/denied，点了什么都不发生，且结果从不回显。
function browserNotify(title, body) {
  try {
    if ("Notification" in window && Notification.permission === "granted") {
      new Notification(title, { body: body });
    }
  } catch (e) { /* 通知失败不该影响流程 */ }
}

function notifyGate(stage) {
  if (!gateNotify.value) return;
  const label = STAGE_NAMES[stage] || "未知阶段";
  const title = "绒花墨坊 — 阶段 " + stage + " 可审批";
  const body = label + " 已完成，点击进入收件箱审阅放行。";
  const api = window.mofangAPI;
  if (api && typeof api.notifyGate === "function") {
    api.notifyGate({ title: title, body: body }).then(function (r) {
      if (!r || !r.ok) browserNotify(title, body);
    }).catch(function () { browserNotify(title, body); });
  } else {
    browserNotify(title, body);
  }
}

// 通知通道说明（收件箱按钮旁的副文案）—— 说清“为什么不需要授权”
function notifyChannelLabel() {
  const api = window.mofangAPI;
  if (api && typeof api.notifyGate === "function") return "系统级通知，无需授权";
  if (!("Notification" in window)) return "当前环境不支持通知";
  if (Notification.permission === "granted") return "浏览器通知已授权";
  if (Notification.permission === "denied") return "浏览器通知被拒绝（请在站点设置里放开）";
  return "浏览器通知待授权（点按钮授权）";
}

// 通知开关：桌面版只翻开关；浏览器预览下顺带要权限（必须有用户手势才弹得出授权框）
async function toggleGateNotify() {
  const on = !gateNotify.value;
  gateNotify.value = on;
  setGateNotify(on);
  const api = window.mofangAPI;
  const isDesktop = api && typeof api.notifyGate === "function";
  if (!isDesktop && "Notification" in window && Notification.permission === "default") {
    try { await Notification.requestPermission(); } catch (e) { /* ignore */ }
  }
}

let lastFinishedKind = "";

function noteJobTransition(snap) {
  const nowRunning = !!snap?.current_job;
  // 撞门检测：上一拍没有审批门，这一拍出现了 → 通知+自动跳转
  const stages = snap?.stages || [];
  const newGate = stages.find((s) => s.status === "done" && !s.approved);
  if (!hadGate && newGate) {
    notifyGate(newGate.stage);
    gateJustHit.value = true;
    if (gateNotify.value) switchTab("inbox");
  }
  hadGate = !!newGate;
  if (wasRunning && !nowRunning) {
    lastFinishedKind = (lastJob.value?.kind || snap?.last_job?.kind || "") + "";
    // 跑完自动把“快速运行”的选择器推进到下一个未完成阶段
    const a = nextAction.value;
    if (a && a.kind === "run") quickStages.value = [a.stage];
    if (!nextPopupDismissed.value) nextPopup.value = true;
  }
  wasRunning = nowRunning;
}

const stage4Done = computed(() => state.value?.stages?.[3]?.status === "done");

// 状态首次加载后，把快速运行面板对齐到“下一个未完成阶段”
watch(state, () => {
  if (!quickStages.value.length && nextAction.value?.kind === "run") {
    quickStages.value = [nextAction.value.stage];
  }
});

// stage 4 完成后自动拉取章节质量数据（QualityTrend 首次加载触发）
watch(stage4Done, (done) => {
  if (done && Object.keys(chapterQuality.value).length === 0) {
    loadChapterQuality();
  }
});

function dismissNextPopupForever() {
  nextPopupDismissed.value = true;
  localStorage.setItem("mofang_flow_popup", "0");
  nextPopup.value = false;
  say("已关闭自动弹出（可用命令面板重新开启）");
}

function reenableNextPopup() {
  nextPopupDismissed.value = false;
  localStorage.setItem("mofang_flow_popup", "1");
  say("已开启“跑完自动提示下一步”");
}

/* ---------- ① 手动快照 ---------- */
async function doSnapshot() {
  const r = await api("/snapshot", "POST", { label: "手动快照" });
  if (r.status === 202 && r.data.job_id) say("快照任务已提交（任务号 " + r.data.job_id + "）");
  else say("快照失败: " + (r.data?.error || r.status));
  refresh();
}

/* ---------- ③ 错误恢复一级入口 ---------- */
// 跳过阶段：不用 window.confirm（Electron 原生对话框不可靠），走应用内确认框 + 勾选护栏
const skipDlg = ref({ open: false, stage: null, reason: "", agreed: false, busy: false, warn: "" });
function openSkipDlg(stage) {
  skipDlg.value = { open: true, stage, reason: "", agreed: false, busy: false, warn: "" };
}
async function submitSkipStage() {
  const d = skipDlg.value;
  if (!d.agreed) return say("请先勾选确认项");
  d.busy = true;
  const r = await api("/stage/skip", "POST",
                      { stage: d.stage, confirm: true, reason: d.reason || "GUI 人工跳过" });
  d.busy = false;
  if (r.status === 200 && r.data.ok) {
    say(r.data.message);
    if (r.data.missing?.length) d.warn = "缺这些文件：" + r.data.missing.join("、");
    skipDlg.value = { open: false, stage: null, reason: "", agreed: false, busy: false, warn: "" };
    refresh();
  } else {
    say("跳过失败: " + (r.data?.error || r.data?.message || r.status));
  }
}

async function retryStage(stage) {
  say("重试阶段 " + stage + " ……");
  await runStage(stage);
}

// 运行日志（失败排障）：读 nf_api/orchestrator 的标准输出尾部
const logDlg = ref({ open: false, loading: false, lines: [], path: "", hint: "", total: 0 });
async function openRunLog() {
  logDlg.value = { open: true, loading: true, lines: [], path: "", hint: "", total: 0 };
  const r = await api("/logs/tail?lines=400");
  if (r.status !== 200) {
    logDlg.value = { open: true, loading: false, lines: [], path: "",
                     hint: "读取日志失败: " + (r.data?.error || r.status), total: 0 };
    return;
  }
  logDlg.value = {
    open: true, loading: false,
    lines: r.data.lines || [], path: r.data.path || "",
    hint: r.data.hint || "", total: r.data.total_lines || 0,
  };
}

/* ---------- ② 键盘快捷键 + 命令面板 ---------- */
const paletteOpen = ref(false);
const helpOpen = ref(false);

/* ---------- 关于 / 新建项目（发布级入口） ---------- */
const aboutOpen = ref(false);

// 免责声明弹窗：first-run=首启强制（未同意不可关）；view=随时查看（关于/命令面板/设置页）
const disclaimerOpen = ref(false);
const disclaimerMode = ref("view");
let pendingAfterDisclaimer = null;   // 首启强制免责 ack 后再跑的引导/向导（2026-10-07）
const disclaimerAckedAt = ref("");
function openDisclaimer(mode = "view") {
  disclaimerMode.value = mode;
  disclaimerAckedAt.value = ackedDisclaimerAt();
  disclaimerOpen.value = true;
}
const newProjectOpen = ref(false);

function openAbout() { aboutOpen.value = true; }

/** 打开内置手册（设置 → 使用手册）。入口有三处：命令面板 / 引导卡 / 设置侧栏。 */
function openHelp() {
  switchTab("settings");
  selectSettingsTab("help");
}

/** 点左上角书名 → 项目页签（顺手把项目列表刷出来） */
function gotoProjectTab() {
  switchTab("project");
  say("→ 项目（新建 / 归档 / 恢复）");
}

/** 设定库条上的“管理我的库” → 设置页的**风格与提示词**分类，并滚到库那一块。
 *
 *  2026-12-07（作者第 3 条：“点下去打不开任何管理界面，而是跳转到设置中的无关界面”）。
 *  库列表（路径 / 换库 / 我的库 / 五类目录 / 排除项）一直住在那一页，
 *  但旧实现只 `switchTab('settings')` —— 设置默认停在“引擎与模型”，
 *  于是用户看到的是一页跟库无关的配置，以为按钮坏了。
 *
 *  ⚠️ 只切分类还不够：那一页最上面是“文体 / 风格笔记 / 提示词模板”，
 *  “库在哪”要往下滚好几屏 —— 那不还是“跳到了无关的地方”。所以切完再
 *  `scrollIntoView` 到 `.vault-path-box`（等一帧，让 v-show 先落下来）。
 *  只指分类、不新造第二个入口（与 SettingVaultBar 顶部的提示同一处）。 */
function gotoVaultManagement() {
  selectSettingsTab("prompt");     // 这一页每次进都会重扫库列表（见 selectSettingsTab）
  switchTab("settings");
  say("→ 设置 · 风格与提示词：库路径 / 我的库 / 五类目录都在这里");
  nextTick(() => {
    const el = document.querySelector(".vault-path-box");
    if (el && typeof el.scrollIntoView === "function") {
      el.scrollIntoView({ block: "center", behavior: "smooth" });
    }
  });
}

function openNewProject() {
  newProjectOpen.value = true;
}

async function onProjectCreated(msg) {
  newProjectOpen.value = false;
  await refresh();
  await loadProjects(true);          // 静默刷新，别把创建成功的 toast 顶掉
  say("新项目已创建：" + msg);
  switchTab("pipeline");
}

/** 工作区全新（没有跑过流水线）→ 冷启动引导 */
const isColdStart = computed(() => {
  if (!state.value) return false;
  const stages = state.value.stages || [];
  const allPending = stages.length > 0 && stages.every((s) => s.status === "pending");
  return allPending && !state.value.has_progress;
});

// 引导显示控制：冷启动时自动显示，用户可关闭；非冷启动时可通过按钮重看
const showGuide = ref(false);
const GUIDE_KEY = "mofang_guide_dismissed";
function dismissGuide() {
  showGuide.value = false;
  localStorage.setItem(GUIDE_KEY, "1");
}
function reopenGuide() {
  showGuide.value = true;
  localStorage.removeItem(GUIDE_KEY);
}

/* ---------- 新手序列引导（I-1，2026-11-03） ----------
   判据全部在后端 `/onboarding/status`（确定性、不调模型）；这里只负责两件事：
     · 把“下一步”的 action 翻译成真实的界面动作（切页签 / 开向导）；
     · 高亮目标控件 —— 旧版只写“去素材页签”，用户还得自己在页签里找入口。 */
const guideReloadKey = ref(0);

/** 高亮某个目标元素（3 秒脉冲）+ 滚到可见位置。找不到就静默（不假装点了）。 */
function spotlight(name) {
  if (!name || typeof document === "undefined") return;
  nextTick(() => {
    const el = document.querySelector('[data-ob="' + name + '"]');
    if (!el) return;
    try { el.scrollIntoView({ block: "center", behavior: "smooth" }); } catch (e) { /* 老内核 */ }
    el.classList.add("ob-spot");
    setTimeout(() => el.classList.remove("ob-spot"), 3200);
  });
}

/** 引导的“带我去”：action 形状见 scripts/nf_api_domains/onboarding.py */
function onboardingGo(action) {
  const a = action || {};
  if (a.kind === "new_project") { openNewProject(); return; }
  const t = a.tab || "pipeline";
  switchTab(t);
  if (a.settings_tab) selectSettingsTab(a.settings_tab);
  if (a.spot) spotlight(a.spot);
  say("→ " + ((TAB_ORDER.find((x) => x.t === t) || {}).name || t));
}

/** 引导卡底部“接入外部 Agent”入口：设置页 → Agent 接入分类。
    保留旧五步卡的能力入口 —— 新引导聚焦主线后，这条不能跟着消失。 */
function openAgentConnect() {
  switchTab("settings");
  selectSettingsTab("agent");
  say("→ 设置 · 外部协作");
}

const SHORTCUTS = [
  { k: "Ctrl + K", d: "命令面板（搜索一切操作）" },
  { k: "Space", d: "执行下一步 / 停止当前任务" },
  { k: "R", d: "刷新状态与成本" },
  { k: "1 – 9, 0", d: "切换页签（流水线/章节/素材/设定/大纲/分章/审稿/校对/文风/收件箱）" },
  { k: "?", d: "显示本快捷键表" },
  { k: "Esc", d: "关闭当前弹层" },
  { k: "↑ ↓ Enter", d: "命令面板内选择与执行" },
];

function isTypingTarget(el) {
  if (!el) return false;
  const tag = (el.tagName || "").toLowerCase();
  return tag === "input" || tag === "textarea" || tag === "select" || el.isContentEditable;
}

function onGlobalKey(e) {
  const k = e.key;
  // Ctrl/Cmd+K：输入框内也要能用
  if ((e.ctrlKey || e.metaKey) && (k === "k" || k === "K")) {
    e.preventDefault();
    paletteOpen.value = !paletteOpen.value;
    return;
  }
  if (k === "Escape") {
    if (paletteOpen.value) { paletteOpen.value = false; return; }
    if (helpOpen.value) { helpOpen.value = false; return; }
    if (navMoreOpen.value) { navMoreOpen.value = false; return; }
    return;
  }
  // 弹层打开时不吃其它按键（交给弹层自己处理）；免责声明首启强制模式同样锁键
  if (paletteOpen.value || helpOpen.value) return;
  if (disclaimerOpen.value && disclaimerMode.value === "first-run") return;
  if (isTypingTarget(e.target) || e.ctrlKey || e.metaKey || e.altKey) return;
  if (k === "?") { e.preventDefault(); helpOpen.value = true; return; }
  const tag = (e.target?.tagName || "").toLowerCase();
  const onControl = tag === "button" || tag === "a";
  if (k === " " || k === "Spacebar") {
    if (onControl) return;         // 焦点在按钮上时让按钮自己响应
    e.preventDefault();
    if (isRunning.value) stopJob(); else runNextAction();
    return;
  }
  if (k === "r" || k === "R") { e.preventDefault(); refresh(); say("已刷新状态"); return; }
  const hit = TAB_ORDER.find((t) => t.key && t.key === k);
  if (hit) { e.preventDefault(); switchTab(hit.t); say("→ " + hit.name + "（" + hit.key + "）"); }
}

const commands = computed(() => {
  const cs = [];
  const a = nextAction.value;
  if (a) {
    cs.push({ id: "next", group: "工作流", label: "执行下一步 · " + a.label,
              desc: a.hint, hint: "Space", keywords: "next 下一步" });
  }
  cs.push({ id: "flow.all", group: "工作流", label: "全自动运行（跑到审批门）",
            desc: "从第一个未完成阶段依次跑完，带运行前费用预估", keywords: "auto all 全自动" });
  cs.push({ id: "flow.stream", group: "工作流", label: "流式全自动运行",
            desc: "实时逐 token 输出，可暂停/中断", keywords: "stream 流式" });
  cs.push({ id: "publish", group: "工作流", label: "生成 Word 成品",
            desc: "output/{书名}_完整版.docx", keywords: "word docx 导出 成品" });
  cs.push({ id: "newproject", group: "工作流", label: "新建项目（一键创建）",
            desc: "归档当前项目 → 建空工作区 → 写 project.yaml", keywords: "new project 新建 项目 向导" });
  cs.push({ id: "snapshot", group: "工作流", label: "手动快照",
            desc: "history/ 留存一份当前状态，可回退", keywords: "snapshot 备份" });
  cs.push({ id: "desk", group: "章节", label: "打开审阅台（逐段改稿）",
            desc: "左章列表 / 中正文 / 右大纲与评审；也可以点章节列表里每章的“审阅”",
            keywords: "审阅台 desk 改稿 段落" });

  for (let n = 1; n <= 7; n++) {
    cs.push({ id: "stage.run:" + n, group: "运行阶段",
              label: "运行阶段 " + n + " · " + (STAGE_NAMES[n] || ""),
              desc: (state.value?.stages?.[n - 1]?.status === "done" ? "该阶段已完成，重跑会覆盖已有文件" : "带运行前费用预估"),
              keywords: "stage 阶段 " + n });
  }
  for (let n = 1; n <= 7; n++) {
    cs.push({ id: "stage.stream:" + n, group: "运行阶段",
              label: "流式运行阶段 " + n + " · " + (STAGE_NAMES[n] || ""),
              desc: "实时输出，可暂停改提示词", keywords: "stage stream 流式 " + n });
  }
  if (state.value) {
    for (const s of state.value.stages || []) {
      if (s.status === "done" && !s.approved) {
        cs.push({ id: "approve:" + s.stage, group: "审批", label: "确认放行阶段 " + s.stage,
                  desc: "审批门", keywords: "approve 审批 " + s.stage });
      }
      if (s.status === "failed" || s.status === "rejected") {
        cs.push({ id: "stage.run:" + s.stage, group: "错误恢复",
                  label: "重试阶段 " + s.stage + " · " + (STAGE_NAMES[s.stage] || ""),
                  desc: s.status === "failed" ? "上次失败" : "已被打回", keywords: "retry 重试 " + s.stage });
        cs.push({ id: "skip:" + s.stage, group: "错误恢复",
                  label: "跳过阶段 " + s.stage + "（标记完成继续跑）",
                  desc: "不生成文件，只放行后续阶段", keywords: "skip 跳过 " + s.stage });
        cs.push({ id: "reject:" + s.stage, group: "错误恢复",
                  label: "回退 / 打回阶段 " + s.stage,
                  desc: "清理该阶段及后续阶段的文件（history/ 里还有备份可回退）", keywords: "reject 打回 回退 " + s.stage });
      }
    }
  }
  for (const t of TAB_ORDER) {
    cs.push({ id: "tab:" + t.t, group: "跳转页签",
              label: "切换到 " + t.name + " 页签", hint: t.key || "",
              keywords: "tab go 页签 " + t.name });
  }
  cs.push({ id: "logs", group: "诊断", label: "查看运行日志", desc: "orchestrator / nf_api 输出尾部", keywords: "log 日志 报错" });
  cs.push({ id: "manual", group: "诊断", label: "打开使用手册", desc: "按主题查：判定怎么用 / 提示词怎么退 / 我的东西在哪",
            keywords: "manual 手册 帮助 文档 说明 教程 怎么用" });
  cs.push({ id: "about", group: "诊断", label: "关于绒花墨坊", desc: "版本 / 运行环境 / 数据位置 / 许可证", keywords: "about 关于 版本 许可" });
  cs.push({ id: "disclaimer", group: "诊断", label: "查看免责声明", desc: "AI 订阅合规 / 内容权属 / 风险自担 · 首次使用需确认", keywords: "disclaimer 免责 声明 条款 合规" });
  cs.push({ id: "refresh", group: "诊断", label: "刷新状态", hint: "R", keywords: "refresh 刷新" });
  cs.push({ id: "help", group: "诊断", label: "快捷键说明", hint: "?", keywords: "help 快捷键" });
  cs.push({ id: nextPopupDismissed.value ? "popup.on" : "popup.off", group: "诊断",
            label: nextPopupDismissed.value ? "开启“跑完自动提示下一步”" : "关闭“跑完自动提示下一步”",
            keywords: "popup 提示 自动" });
  for (const th of THEMES) {
    cs.push({ id: "theme:" + th.id, group: "外观", label: "切换到主题：" + th.name,
              keywords: "theme 主题 " + th.name });
  }
  for (const a2 of artifacts.value) {
    cs.push({ id: "open:" + a2.path, group: "打开文件", label: "打开 " + a2.label,
              desc: a2.path, keywords: "open 打开 " + a2.label });
  }
  return cs;
});

async function runCommand(id) {
  paletteOpen.value = false;
  if (!id) return;
  if (id === "next") return runNextAction();
  if (id === "newproject") return openNewProject();
  if (id === "manual") return openHelp();
  if (id === "about") return openAbout();
  if (id === "disclaimer") return openDisclaimer("view");
  if (id === "flow.all") return runPipelineFull();
  if (id === "flow.stream") return runPipelineStreamFull();
  if (id === "publish") return runPublish();
  if (id === "snapshot") return doSnapshot();
  if (id === "desk") return openDesk(1);
  if (id === "refresh") { await refresh(); return say("已刷新状态"); }
  if (id === "logs") return openRunLog();
  if (id === "help") { helpOpen.value = true; return; }
  if (id === "popup.on") return reenableNextPopup();
  if (id === "popup.off") return dismissNextPopupForever();
  if (id.startsWith("stage.run:")) return runStage(Number(id.split(":")[1]));
  if (id.startsWith("stage.stream:")) return runStageStream(Number(id.split(":")[1]));
  if (id.startsWith("approve:")) return approve(Number(id.split(":")[1]));
  if (id.startsWith("skip:")) return openSkipDlg(Number(id.split(":")[1]));
  if (id.startsWith("reject:")) return openReject(Number(id.split(":")[1]));
  if (id.startsWith("theme:")) return setTheme(id.slice(6));
  if (id.startsWith("open:")) return openArtifact(id.slice(5));
  if (id.startsWith("tab:")) {
    const t = id.slice(4);
    switchTab(t);
    const hit = TAB_ORDER.find((x) => x.t === t);
    return say(hit ? ("→ " + hit.name) : "已切换");
  }
  say("未知命令: " + id);
}

/* ---------- 章节浏览 ---------- */
const chapters = ref([]);      // [{n, files: {raw, checked, refined}}]
const chaptersLoaded = ref(false);
const pendingRefineChapter = ref(null);
const chapterQuality = ref({});  // {1: 7.5, 2: null, ...}
const chapterThreshold = ref(6);
const gateNotify = ref(gateNotifyEnabled());
const agentMode = ref(false);

/* Agent 模式权限清单（2026-10-24）。
 * 用户原话：“在客户端内根本分不清哪些会走 agent 哪些直接走内部配置 API，很混乱”。
 * 病根是说明文字硬编码在模板里（agent-bar 那行），而后端判据是
 * utils/agent_guard.FORBIDDEN_IN_AGENT_MODE —— 两处一旦漂移，界面就在说谎。
 * 这里改成读后端权威名单渲染，并在渲染时用后端给的 forbidden 集合**就地校验**
 * 硬编码那句话：对不上就当场告警，不等用户踩到才发现。 */
const agentPerms = ref(null);
const agentPermErr = ref('');
const agentPermOpen = ref(false);
const AGENT_BAR_CLAIM = {
  forbidden: ['/approve', '/reject', '/project/create', '/project/archive',
               '/project/restore', '/config/agent_mode'],
};

async function loadAgentPermissions() {
  try {
    const r = await api('/agent/permissions');
    if (r.status === 200 && r.data && r.data.ok) {
      agentPerms.value = r.data;
      agentPermErr.value = '';
      checkAgentBarClaim();
    } else {
      agentPermErr.value = (r.data && r.data.error) || ('HTTP ' + r.status);
    }
  } catch (e) {
    agentPermErr.value = '无法连接后端';
  }
}

// 就地校验：硬编码在 agent-bar 的那句话必须与后端名单一致。
// 不一致 = 界面在对用户说假话，必须当场暴露而不是等用户踩坑。
function checkAgentBarClaim() {
  const backend = new Set((agentPerms.value?.forbidden || []).map(f => f.path));
  const missing = AGENT_BAR_CLAIM.forbidden.filter(p => !backend.has(p));
  if (missing.length) {
    agentPermErr.value = '后端名单缺少界面承诺的条目（界面在说假话）：' + missing.join('、');
  }
}

watch(agentPermOpen, (on) => { if (on && !agentPerms.value) loadAgentPermissions(); });
// 设置页里的折叠块（2026-11-24）：展开时才拉权限清单，避免每次进设置都打后端。
function onPermToggle(e) {
  const open = !!(e && e.target && e.target.open);
  agentPermOpen.value = open;
}

function agentPermWhy(path) {
  const hit = (agentPerms.value?.forbidden || []).find(f => f.path === path);
  return hit ? hit.why : '';
}

/* ---------- 单章字数区间（chapter.target_words）----------
 * 为什么要有入口（2026-10-18 用户取证）：“一章两三千字，根本不合格。而且绒花墨坊
 * 似乎没有显示设置每章字数要求的地方。”此前只能手改 system.yaml 才能调篇幅。
 * 校验在后端（nf_api_domains.project._validate_target_words）—— 前端只回显错误，
 * 不自己写一份判据（否则两边必然漂移）。 */
const targetWords = ref({
  loading: true, busy: false, ok: true, msg: "",
  available: false,   // 2026-12-31：读不到之前不摆假数（旧兜底 5000/9000 会冒充真实篇幅标准）
  bounds: {}, preset: [],
  form: { low: "", high: "" },
});
/* 全书目标字数（2026-11-05，试跑第 24 条）：book.target_words 此前在界面上没有入口。
   它与章数、单章区间三者是**推算关系**，所以这里把三个数一起摆出来，
   差得太远时只提示、不拦（创作决策不该被闸门锁死）。 */
const bookWords = ref({
  loading: true, busy: false, ok: true, msg: "",
  chapters: 0, mid: 0, suggested: 0, current: 0,
  form: { value: 0 },
});
async function loadBookWords() {
  bookWords.value.loading = true;
  try {
    const r = await api('/config/book_target_words', 'GET');
    if (r.status === 200 && r.data.ok) {
      bookWords.value.chapters = Number(r.data.chapters || 0);
      bookWords.value.mid = Number(r.data.mid_chapter_words || 0);
      bookWords.value.suggested = Number(r.data.suggested || 0);
      bookWords.value.current = Number(r.data.current || 0);
      bookWords.value.form = { value: Number(r.data.current || 0) };
      bookWords.value.msg = "";
      bookWords.value.ok = true;
    } else {
      bookWords.value.msg = "读取失败: " + (r.data.error || r.status);
      bookWords.value.ok = false;
    }
  } catch (e) {
    bookWords.value.msg = "读取失败: " + (e.message || e);
    bookWords.value.ok = false;
  } finally {
    bookWords.value.loading = false;
  }
}
const bookWordsGap = computed(() => {
  const s = bookWords.value.suggested;
  const c = Number(bookWords.value.form.value || 0);
  if (!s || !c) return 0;
  return Math.round((c - s) / s * 100);
});
async function saveBookWords() {
  const v = parseInt(bookWords.value.form.value, 10);
  bookWords.value.busy = true;
  try {
    const r = await api('/config/book_target_words', 'POST', { target_words: v });
    bookWords.value.ok = !!(r.status === 200 && r.data.ok);
    bookWords.value.msg = bookWords.value.ok
      ? (r.data.message || "已保存") : ("保存失败: " + (r.data.error || r.status));
    if (bookWords.value.ok) { bookWords.value.current = v; await loadBookWords(); }
  } catch (e) {
    bookWords.value.ok = false;
    bookWords.value.msg = "保存失败: " + (e.message || e);
  } finally {
    bookWords.value.busy = false;
  }
}

async function loadTargetWords() {
  targetWords.value.loading = true;
  try {
    const r = await api('/config/target_words', 'GET');
    if (r.status === 200 && r.data.ok) {
      targetWords.value.bounds = r.data.bounds || {};
      targetWords.value.preset = r.data.preset || [];
      const cur = Array.isArray(r.data.current) && r.data.current.length === 2
        ? r.data.current : null;
      if (cur) {
        targetWords.value.form = { low: Number(cur[0]), high: Number(cur[1]) };
        targetWords.value.msg = "";
        targetWords.value.ok = true;
        targetWords.value.available = true;
      } else {
        targetWords.value.form = { low: "", high: "" };
        targetWords.value.msg = "读不到当前字数区间，请点“重试”";
        targetWords.value.ok = false;
        targetWords.value.available = false;
      }
    } else {
      targetWords.value.form = { low: "", high: "" };
      targetWords.value.msg = humanError(r, '读取字数区间');
      targetWords.value.ok = false;
      targetWords.value.available = false;
    }
  } catch (e) {
    targetWords.value.form = { low: "", high: "" };
    targetWords.value.msg = '读取字数区间失败：' + (e.message || e);
    targetWords.value.ok = false;
    targetWords.value.available = false;
  } finally {
    targetWords.value.loading = false;
  }
}
async function saveTargetWords() {
  if (!targetWords.value.available) return say("字数区间还没读出来，先点“重试”");
  // 输入框给的是字符串，先转整数再送 —— 后端只收 int，传 "5000" 会被判非整数
  const low = parseInt(targetWords.value.form.low, 10);
  const high = parseInt(targetWords.value.form.high, 10);
  targetWords.value.busy = true;
  try {
    const r = await api('/config/target_words', 'POST', { low, high });
    targetWords.value.ok = !!(r.status === 200 && r.data.ok);
    targetWords.value.msg = targetWords.value.ok
      ? (r.data.message || '已保存')
      : ('保存失败: ' + (r.data.error || r.status));
    if (targetWords.value.ok && Array.isArray(r.data.current)) {
      targetWords.value.form = { low: Number(r.data.current[0]),
                                 high: Number(r.data.current[1]) };
    }
  } catch (e) {
    targetWords.value.ok = false;
    targetWords.value.msg = '保存失败: ' + (e.message || e);
  } finally {
    targetWords.value.busy = false;
  }
}
async function resetTargetWords() {
  const p = targetWords.value.preset || [];
  if (!Array.isArray(p) || p.length !== 2) return;
  targetWords.value.busy = true;
  try {
    const r = await api('/config/target_words', 'POST', { low: Number(p[0]), high: Number(p[1]) });
    targetWords.value.ok = !!(r.status === 200 && r.data.ok);
    targetWords.value.msg = targetWords.value.ok
      ? ('已恢复出厂预设（单章 ' + p[0] + ' ~ ' + p[1] + ' 字）')
      : ('恢复失败: ' + (r.data.error || r.status));
    if (targetWords.value.ok && Array.isArray(r.data.current)) {
      targetWords.value.form = { low: Number(r.data.current[0]),
                                 high: Number(r.data.current[1]) };
    }
  } catch (e) {
    targetWords.value.ok = false;
    targetWords.value.msg = '恢复失败: ' + (e.message || e);
  } finally {
    targetWords.value.busy = false;
  }
}

/* ---------- 章标题格式（chapter.title_format）----------
 * 用户 2026-10-26 第 12 条：“用户期望第X章 XXX，实际上是第10章潜七十二，中间没有空格，
 * 是完全粘连的。做个章节名格式自定义不难吧？”
 * 判据在后端 nf_api_domains.project（必须含 {n}）；前端只回显，不另写一份。 */
const titleFormat = ref({
  loading: true, busy: false, ok: true, msg: "",
  preset: "第{n}章 {title}",
  placeholders: { "{n}": "章号（必需）", "{title}": "章名（可省略）" },
  form: "第{n}章 {title}",
});
const titleFormatPreview = computed(() => {
  const f = titleFormat.value.form || "";
  if (!f) return "";
  return f.replace("{n}", "10").replace("{title}", "潜七十二");
});
async function loadTitleFormat() {
  titleFormat.value.loading = true;
  try {
    const r = await api('/config/title_format', 'GET');
    if (r.status === 200 && r.data.ok) {
      titleFormat.value.preset = r.data.preset || "第{n}章 {title}";
      titleFormat.value.placeholders = r.data.placeholders || titleFormat.value.placeholders;
      titleFormat.value.form = r.data.current || titleFormat.value.preset;
      titleFormat.value.msg = "";
      titleFormat.value.ok = true;
    } else {
      titleFormat.value.msg = '读取失败: ' + (r.data.error || r.status);
      titleFormat.value.ok = false;
    }
  } catch (e) {
    titleFormat.value.msg = '读取失败: ' + (e.message || e);
    titleFormat.value.ok = false;
  } finally {
    titleFormat.value.loading = false;
  }
}
async function saveTitleFormat() {
  titleFormat.value.busy = true;
  try {
    const r = await api('/config/title_format', 'POST', { format: titleFormat.value.form });
    titleFormat.value.ok = !!(r.status === 200 && r.data.ok);
    titleFormat.value.msg = titleFormat.value.ok
      ? (r.data.message || '已保存')
      : ('保存失败: ' + (r.data.error || r.status));
    if (titleFormat.value.ok && r.data.current) {
      titleFormat.value.form = r.data.current;
    }
  } catch (e) {
    titleFormat.value.ok = false;
    titleFormat.value.msg = '保存失败: ' + (e.message || e);
  } finally {
    titleFormat.value.busy = false;
  }
}
async function resetTitleFormat() {
  titleFormat.value.form = titleFormat.value.preset || "第{n}章 {title}";
  await saveTitleFormat();
}

/* ---------- 知识库扫描面（/config/vault_scan + /config/vault_skip_dirs）----------
 * 为什么要有入口（2026-10-24 用户点名）：“扫描必须通用化且用户可配置，不要老是拿
 * 我自己的独一无二的私例当通例。”此前"哪些目录算正典"只能手改 system.local.yaml
 * —— 不懂开发的用户根本改不了，于是每个 AI 都要把当前这个库的目录名当通例写进代码。
 *
 * 这里的通用性来自**目录名取自用户库本身**：界面列出库里真实存在的顶层目录与篇数，
 * 用户勾掉不要的即可，代码里不出现任何具体目录名。
 *
 * exclude 是**完整列表语义**（勾选的全部 = 要排除的全部），后端整体替换写入。
 * 校验在后端（_validate_skip_dirs）—— 前端只回显错误，不自己写判据。 */
const vaultScan = ref({ loading: false, busy: false, ok: true, msg: "", data: null,
                        exclude: [], draft: "" });

/* 用户自定义排除的文件夹名（不是随包默认四项、不是恒排除的沙盒目录）。
 * 单一状态仍是 vaultScan.exclude：下面的勾选框与这里的名字标签读写同一个列表。 */
const vaultCustomExcludes = computed(() => {
  const d = vaultScan.value.data || {};
  const defaults = d.default_skip_dirs || [];
  const sandbox = d.sandbox_dir || "";
  return (vaultScan.value.exclude || []).filter(
    (n) => n && !defaults.includes(n) && n !== sandbox);
});

/* 库路径读写（2026-10-31）：此前只有“扫描面”，没有填路径的地方 ——
 * 第一次接库的人只能手改 config/system.yaml + system.local.yaml，
 * 还得先知道 local 覆盖优先。对“只用过笔记软件”的人这条路走不通。
 * 写盘落点由后端决定（local，不进 Git），前端只负责取值与回显结果。 */
const vaultCfg = ref({ loading: false, busy: false, ok: true, msg: "",
                       path: "", data: null });

/* 多库：2026-11-07 作者拍板改 B 模型（**多库同时读**）。
 * 口径（写死在后端，前端只回显，别在界面上另算一套）：
 *   - 当前库永远参与扫描，其余库按 enabled 开关（vaults.json 逐项）一起读；
 *   - 同名条目以当前库优先，被覆盖的在“检查同名冲突”里点名；
 *   - 停用/启用只改扫描范围，笔记文件一个都不动。 */
const vaults = ref({ loading: false, busy: false, ok: true, msg: "", items: [],
                     current: "", model: "multi", activeCount: 0, scan: null });

/* Agent 提问通道（2026-10-31）：外接 Agent 通过 MCP 的 nf_ask 提问，
 * 落在工作区 data/state/questions.json。**回答只能人点** ——
 * /ask/answer 在 Agent 禁用名单里（能自问自答的通道比没有更糟）。
 * 这里只做最轻的一件事：轮询未回答数 + 浮层里回答。 */
const agentAsks = ref({ items: [], msg: "" });
const asksOpen = ref(false);
const askDraft = ref({});
const askPending = computed(() => (agentAsks.value.items || []).length);
let askTimer = null;

async function loadAgentAsks() {
  try {
    const r = await api("/ask/pending", "GET");
    if (r.status === 200 && r.data.ok) {
      agentAsks.value.items = r.data.items || [];
    }
  } catch (e) {
    /* 轮询失败静默：这是辅助通道，不该在顶栏刷错误 */
  }
}

async function answerAsk(item, text) {
  const ans = String(text || "").trim();
  if (!ans) return;
  try {
    const r = await api("/ask/answer", "POST", { id: item.id, answer: ans });
    if (r.status === 200 && r.data.ok) {
      askDraft.value[item.id] = "";
      say("已回答，Agent 下次读取就能看到");
      await loadAgentAsks();
    } else {
      say("回答失败: " + (r.data.error || r.status));
    }
  } catch (e) {
    say("回答失败: " + (e.message || e));
  }
}

/* 选项按钮（2026-11-12）：选项可能是字符串（老通道）或 {value,label,note}（判据生成的）。
 * 点按钮走 value，自由输入走 answer —— 两条都记在同一条问题里。 */
function optValue(o) { return typeof o === "string" ? o : String((o && o.value) || ""); }
function optLabel(o) { return typeof o === "string" ? o : String((o && o.label) || optValue(o)); }
function optNote(o) { return typeof o === "string" ? "" : String((o && o.note) || ""); }
function optKey(o, i) { return optValue(o) || ("opt" + i); }

async function answerAskValue(item, o) {
  const v = optValue(o);
  if (!v) return;
  try {
    const r = await api("/ask/answer", "POST", { id: item.id, value: v });
    if (r.status === 200 && r.data.ok) {
      const eff = r.data.effect ? "（会按你的选择去做）" : "";
      say("已记下你的选择" + eff);
      await loadAgentAsks();
    } else {
      say("回答失败: " + (r.data.error || r.status));
    }
  } catch (e) {
    say("回答失败: " + (e.message || e));
  }
}

async function loadVaults() {
  vaults.value.loading = true;
  try {
    const r = await api("/config/vaults", "GET");
    if (r.status === 200 && r.data.ok) {
      vaults.value.items = r.data.items || [];
      vaults.value.current = r.data.current || "";
      vaults.value.model = r.data.model || "multi";
      vaults.value.activeCount = r.data.active_count || 0;
      vaults.value.ok = true;
    } else {
      vaults.value.ok = false;
      vaults.value.msg = "读取库列表失败: " + (r.data.error || r.status);
    }
  } catch (e) {
    vaults.value.ok = false;
    vaults.value.msg = "读取库列表失败: " + (e.message || e);
  }
  vaults.value.loading = false;
}

// 多库开关：只影响“这次扫描读不读它”，不改任何笔记文件。
async function toggleVault(item) {
  if (!item || item.current) return;
  vaults.value.busy = true;
  try {
    const r = await api("/config/vaults/enable", "POST",
                        { path: item.path, enabled: !item.enabled });
    vaults.value.ok = !!(r.status === 200 && r.data.ok);
    vaults.value.msg = vaults.value.ok ? (r.data.message || "已更新")
      : ("没改成: " + (r.data.error || r.status));
    if (vaults.value.ok) await loadVaults();
  } catch (e) {
    vaults.value.ok = false;
    vaults.value.msg = "没改成: " + (e.message || e);
  }
  vaults.value.busy = false;
}

// single ↔ multi：切到 single 不删任何书签，只是回到“一次读一个”。
async function setVaultModel(model) {
  vaults.value.busy = true;
  try {
    const r = await api("/config/vaults/model", "POST", { model });
    vaults.value.ok = !!(r.status === 200 && r.data.ok);
    vaults.value.msg = vaults.value.ok ? (r.data.message || "已更新")
      : ("没改成: " + (r.data.error || r.status));
    if (vaults.value.ok) await loadVaults();
  } catch (e) {
    vaults.value.ok = false;
    vaults.value.msg = "没改成: " + (e.message || e);
  }
  vaults.value.busy = false;
}

// 多库体检：每库篇数 + 同名冲突（当前库优先，被覆盖的点名）+ 书签里失效的目录。
async function checkVaultConflicts() {
  vaults.value.busy = true;
  try {
    const r = await api("/config/vaults/scan", "GET");
    if (r.status === 200 && r.data.ok) {
      vaults.value.scan = r.data;
      const n = (r.data.conflicts || []).length;
      vaults.value.ok = true;
      vaults.value.msg = n ? ("扫到 " + n + " 条同名条目（已按当前库优先取用）")
        : "没扫到同名条目";
    } else {
      vaults.value.ok = false;
      vaults.value.msg = "体检失败: " + (r.data.error || r.status);
    }
  } catch (e) {
    vaults.value.ok = false;
    vaults.value.msg = "体检失败: " + (e.message || e);
  }
  vaults.value.busy = false;
}

async function switchVault(item) {
  if (!item || item.current) return;
  vaults.value.busy = true;
  try {
    const r = await api("/config/vaults/switch", "POST", { path: item.path });
    vaults.value.ok = !!(r.status === 200 && r.data.ok);
    vaults.value.msg = vaults.value.ok ? (r.data.message || "已切换")
      : ("切换失败: " + (r.data.error || r.status));
    if (vaults.value.ok) {
      // 库变了 → 路径显示与扫描面都要跟着刷（否则界面上还是旧库的目录）
      await loadVaultCfg();
      await loadVaults();
      await loadVaultScan();
    }
  } catch (e) {
    vaults.value.ok = false;
    vaults.value.msg = "切换失败: " + (e.message || e);
  }
  vaults.value.busy = false;
}

async function removeVault(item) {
  if (!item) return;
  if (!window.confirm(`把“${item.name}”移出库列表？\n\n`
    + "只从列表里去掉，**笔记文件一个都不会动**；想再连回来，重新填一次路径就行。")) return;
  vaults.value.busy = true;
  try {
    const r = await api("/config/vaults/remove", "POST", { path: item.path });
    vaults.value.ok = !!(r.status === 200 && r.data.ok);
    vaults.value.msg = vaults.value.ok ? (r.data.message || "已移出")
      : ("移出失败: " + (r.data.error || r.status));
    if (vaults.value.ok) await loadVaults();
  } catch (e) {
    vaults.value.ok = false;
    vaults.value.msg = "移出失败: " + (e.message || e);
  }
  vaults.value.busy = false;
}

async function loadVaultCfg() {
  vaultCfg.value.loading = true;
  try {
    const r = await api("/config/vault", "GET");
    if (r.status === 200 && r.data.ok) {
      vaultCfg.value.data = r.data;
      vaultCfg.value.path = r.data.path || "";
      vaultCfg.value.ok = true;
      vaultCfg.value.msg = "";
    } else {
      vaultCfg.value.ok = false;
      vaultCfg.value.msg = "读取失败: " + (r.data.error || r.status);
    }
  } catch (e) {
    vaultCfg.value.ok = false;
    vaultCfg.value.msg = "读取失败: " + (e.message || e);
  }
  vaultCfg.value.loading = false;
}

async function pickVaultDir() {
  const dlg = window.mofangAPI && window.mofangAPI.openFileDialog;
  if (!dlg) { vaultCfg.value.msg = "选目录需通过桌面客户端启动"; vaultCfg.value.ok = false; return; }
  const r = await dlg({ title: "选择知识库目录（选库的根文件夹）",
                        properties: ["openDirectory"] });
  if (r && r.ok && r.paths && r.paths[0]) vaultCfg.value.path = r.paths[0];
}

async function saveVaultPath() {
  const p = (vaultCfg.value.path || "").trim();
  if (!p) { vaultCfg.value.ok = false; vaultCfg.value.msg = "先填一个目录路径"; return; }
  vaultCfg.value.busy = true;
  try {
    const r = await api("/config/vault", "POST", { path: p });
    vaultCfg.value.ok = !!(r.status === 200 && r.data.ok);
    vaultCfg.value.msg = vaultCfg.value.ok
      ? ((r.data.message || "已保存") + (r.data.warning ? " · " + r.data.warning : ""))
      : ("保存失败: " + (r.data.error || r.status));
    if (vaultCfg.value.ok) {
      vaultCfg.value.data = r.data;
      vaultCfg.value.path = r.data.path || p;
      // 2026-11-08：保存路径时顺手把当前库登记进书签列表。
      // 否则“我的库”是空的（它只列书签），多库开关与冲突检查根本没有入口——
      // 界面上看不出来的功能等于没做。失败不拦保存（登记只是便利）。
      try { await api("/config/vaults/add", "POST", { path: vaultCfg.value.path }); }
      catch (e) { /* 已在列表 / 目录不可用：保存本身已成功 */ }
      // 路径变了 → 扫描面与库列表都要刷（否则下面还列着旧库的目录）
      await loadVaults();
      await loadVaultScan();
    }
  } catch (e) {
    vaultCfg.value.ok = false;
    vaultCfg.value.msg = "保存失败: " + (e.message || e);
  }
  vaultCfg.value.busy = false;
}

/* 把一个库加入“我的库”书签（2026-11-08）：此前 **前端从不调用 /config/vaults/add**，
 * 书签只能手改 json —— 多库同时读在界面上等于没有入口。 */
async function addVaultEntry() {
  const p = (vaultCfg.value.path || "").trim();
  if (!p) return say("先把库路径填上（或点“选文件夹…”）");
  vaults.value.busy = true;
  try {
    const r = await api("/config/vaults/add", "POST", { path: p });
    vaults.value.ok = !!(r.status === 200 && r.data.ok);
    vaults.value.msg = vaults.value.ok ? (r.data.message || "已加入我的库")
      : ("加入失败: " + (r.data.error || r.status));
    if (vaults.value.ok) await loadVaults();
  } catch (e) {
    vaults.value.ok = false;
    vaults.value.msg = "加入失败: " + (e.message || e);
  }
  vaults.value.busy = false;
}

async function clearVaultPath() {
  if (!window.confirm("清空库路径？\n\n只是不再扫描知识库，笔记文件一个都不动。")) return;
  vaultCfg.value.busy = true;
  try {
    const r = await api("/config/vault", "POST", { clear: true });
    vaultCfg.value.ok = !!(r.status === 200 && r.data.ok);
    vaultCfg.value.msg = vaultCfg.value.ok ? (r.data.message || "已清空")
      : ("清空失败: " + (r.data.error || r.status));
    await loadVaultCfg();
    await loadVaultScan();
  } catch (e) {
    vaultCfg.value.ok = false;
    vaultCfg.value.msg = "清空失败: " + (e.message || e);
  }
  vaultCfg.value.busy = false;
}

async function loadVaultScan() {
  vaultScan.value.loading = true;
  try {
    const r = await api('/config/vault_scan', 'GET');
    if (r.status === 200 && r.data.ok) {
      vaultScan.value.data = r.data;
      // 勾选态 = 当前生效的完整排除集合（默认项 − 已放开项 ∪ 用户追加项
      // ∪ 沙盒名）。不能只从 top_dirs 反推：那会把“嵌套目录被排除”误当成
      // 整个顶层目录被排除，保存一次就扩大扫描排除面。
      vaultScan.value.exclude = (r.data.skip_dirs || []).slice();
      vaultScan.value.ok = true;
      vaultScan.value.msg = "";
    } else {
      vaultScan.value.ok = false;
      vaultScan.value.msg = '读取失败: ' + (r.data.error || r.status);
    }
  } catch (e) {
    vaultScan.value.ok = false;
    vaultScan.value.msg = '读取失败: ' + (e.message || e);
  } finally {
    vaultScan.value.loading = false;
  }
}

function isVaultDefaultSkipped(name) {
  // 区分"随包默认排除"与"用户自己排除"——不区分的话，用户会以为 .obsidian 是自己设的
  const d = vaultScan.value.data;
  return !!(d && (d.default_skip_dirs || []).includes(name));
}

function isVaultSandbox(name) {
  // 沙盒目录恒排除（系统唯一的可写位置）：后端也会拒，这里只是别让人白点
  const d = vaultScan.value.data;
  return !!(d && d.sandbox_dir && d.sandbox_dir === name);
}

/* 自定义排除：允许用户直接填库里任意层级的文件夹名（不必先出现在顶层清单里）。
 * 判据与后端 _validate_skip_dirs 同口径；后端仍是权威，这里只做即时报错以免
 * 用户把一个永远存不进去的名字攒在标签里。 */
function addVaultCustomSkip() {
  const name = String(vaultScan.value.draft || "").trim();
  const d = vaultScan.value.data || {};
  vaultScan.value.ok = true;
  if (!name) { vaultScan.value.ok = false; vaultScan.value.msg = "先填一个要排除的文件夹名"; return; }
  if (/[\\/]/.test(name) || name.includes("..")) {
    vaultScan.value.ok = false;
    vaultScan.value.msg = "只接受文件夹名（不要填路径或 ..）";
    return;
  }
  if (name.length > 100) {
    vaultScan.value.ok = false;
    vaultScan.value.msg = "文件夹名过长（最多 100 字）";
    return;
  }
  if (d.sandbox_dir && name === d.sandbox_dir) {
    vaultScan.value.ok = false;
    vaultScan.value.msg = "沙盒目录恒排除，不需要添加";
    return;
  }
  if (vaultScan.value.exclude.includes(name)) {
    vaultScan.value.ok = false;
    vaultScan.value.msg = `“${name}”已在排除清单里`;
    return;
  }
  vaultScan.value.exclude.push(name);
  vaultScan.value.draft = "";
  vaultScan.value.msg = `已加入排除清单：${name}（点“保存排除项”后生效）`;
}

function removeVaultCustomSkip(name) {
  vaultScan.value.exclude = (vaultScan.value.exclude || []).filter((n) => n !== name);
}

/* C3（2026-11-20）：勾/取消勾一个目录。
 * 取消勾选一个**默认排除**项 = 显式放开，先弹确认（写清代价）；
 * 取消后不立刻提交 —— “要提交吗”由保存按钮再问一次，两道都不许跳过。 */
function toggleVaultDir(d, ev) {
  const checked = !!(ev && ev.target && ev.target.checked);
  // 勾上 = 要排除
  if (checked) {
    if (!vaultScan.value.exclude.includes(d.name)) vaultScan.value.exclude.push(d.name);
    return;
  }
  const isDefault = isVaultDefaultSkipped(d.name);
  if (isDefault) {
    const ok = window.confirm(
      `要把 ${d.name} 收进检索面吗？\n\n` +
      `它是系统默认排除的目录。放开后，里面的文件会被当作你的设定/素材读进写作上下文 ——` +
      `对 .obsidian 这类目录，读到的是插件配置和工作区状态，不是你的正文。\n\n` +
      `保存时还会再确认一次。`);
    if (!ok) {
      if (ev && ev.target) ev.target.checked = true;   // 恢复勾选态
      return;
    }
  }
  const i = vaultScan.value.exclude.indexOf(d.name);
  if (i >= 0) vaultScan.value.exclude.splice(i, 1);
}

async function saveVaultSkip() {
  // 放开默认项时必须带 confirm:true（服务端第二道），这里先问一句
  const d = vaultScan.value.data || {};
  const defaults = d.default_skip_dirs || [];
  const unskip = defaults.filter((n) => !vaultScan.value.exclude.includes(n)
                                       && n !== d.sandbox_dir);
  if (unskip.length) {
    const ok = window.confirm(
      `确认放开系统默认排除？\n\n要放开的目录：${unskip.join('、')}\n\n` +
      `这些目录里的内容会进入检索面，可能被当成设定注入正文。` +
      `不确定就点“取消”，把它们重新勾回去。`);
    if (!ok) return;
  }
  vaultScan.value.busy = true;
  try {
    // 沙盒名由后端恒排除，不写进用户追加项（写了也只是冗余，还会让
    // system.local.yaml 里多一条用户设不了的“私人配置”）。
    const body = {
      exclude: (vaultScan.value.exclude || []).filter((n) => n !== d.sandbox_dir),
    };
    if (unskip.length) {
      // 显式字段：服务端只认 unskip（不从 exclude 反推，免得老调用方被读成“全放开”）
      body.unskip = unskip;
      body.confirm = true;
    }
    const r = await api('/config/vault_skip_dirs', 'POST', body);
    vaultScan.value.ok = !!(r.status === 200 && r.data.ok);
    vaultScan.value.msg = vaultScan.value.ok
      ? (r.data.message || '已保存')
      : ('保存失败: ' + (r.data.error || r.status));
    if (vaultScan.value.ok && r.data.scan) {
      // 后端回传最新扫描面 —— 用户立刻看到改动效果，不用自己点刷新
      vaultScan.value.data = r.data.scan;
      vaultScan.value.exclude = (r.data.scan.skip_dirs || []).slice();
    }
  } catch (e) {
    vaultScan.value.ok = false;
    vaultScan.value.msg = '保存失败: ' + (e.message || e);
  } finally {
    vaultScan.value.busy = false;
  }
}

/* ---------- 加强模式（chapter.enhanced_mode，第一波防御 · 任务三）----------
 * 单章拆段落群生成：逐群生成、每群落盘、拼装成章后走同一套校验。
 * 默认关（施工单口径“只手动开启”）；开启后单章字数达标率更高，
 * 代价是每章多次调用（成本也更高）。校验在后端（_validate_enhanced_mode）。 */
const enhancedMode = ref({
  loading: true, busy: false, ok: true, msg: "",
  enabled: false, groupWords: 1500, confirmArm: false,
});
/* 篇幅口径已经要求 5000+，加强模式却关着 → 设置页要把它说破。
   弱模型整章单发写不长不是"提示词没骂够"，是单次生成能力就到那儿了。 */
const enhancedRecommend = computed(() => {
  const low = Number((targetWords.value.form && targetWords.value.form.low) || 0);
  return low >= 4000 && !enhancedMode.value.enabled;
});
async function loadEnhancedMode() {
  enhancedMode.value.loading = true;
  try {
    const r = await api('/config/enhanced_mode', 'GET');
    if (r.status === 200 && r.data.ok) {
      enhancedMode.value.enabled = !!r.data.enabled;
      enhancedMode.value.groupWords = Number(r.data.group_words || 1500);
      enhancedMode.value.msg = "";
      enhancedMode.value.ok = true;
    } else {
      enhancedMode.value.msg = '读取失败: ' + (r.data.error || r.status);
      enhancedMode.value.ok = false;
    }
  } catch (e) {
    enhancedMode.value.msg = '读取失败: ' + (e.message || e);
    enhancedMode.value.ok = false;
  } finally {
    enhancedMode.value.loading = false;
  }
}
async function setEnhancedMode(next) {
  enhancedMode.value.busy = true;
  try {
    const r = await api('/config/enhanced_mode', 'POST', { enabled: next });
    enhancedMode.value.ok = !!(r.status === 200 && r.data.ok);
    enhancedMode.value.msg = enhancedMode.value.ok
      ? (r.data.message || '已保存')
      : ('保存失败: ' + (r.data.error || r.status));
    if (enhancedMode.value.ok) enhancedMode.value.enabled = !!r.data.enabled;
  } catch (e) {
    enhancedMode.value.ok = false;
    enhancedMode.value.msg = '保存失败: ' + (e.message || e);
  } finally {
    enhancedMode.value.busy = false;
    enhancedMode.value.confirmArm = false;
  }
}
function toggleEnhancedMode() {
  // 应用内两步确认（GUI 纪律：不用 window.confirm）：
  // 开启是"成本变高"方向 → 先武装确认条，再点一次才真发；关闭直接生效。
  if (enhancedMode.value.enabled) {
    setEnhancedMode(false);
    return;
  }
  if (!enhancedMode.value.confirmArm) {
    enhancedMode.value.confirmArm = true;
    enhancedMode.value.msg = "";
    return;
  }
  setEnhancedMode(true);
}

/* ---------- 止烧阈值（budget.token_limit）----------
 * 为什么放在设置页：hermes 下金额阈值恒不生效（订阅流量记账恒 0），
 * 止烧全靠这几个 token 上限；阈值要按实测调，看不见就只能猜。
 * 校验在后端（utils/cost_tracker.validate_token_limit）—— 前端只回显错误，
 * 不自己写一份判据（否则两边必然漂移）。 */
const tokenLimit = ref({
  loading: true, busy: false, ok: true, msg: "",
  bounds: {}, preset: {},
  form: { enabled: true, per_request_max_tokens: 200000, chapter_max_tokens: 200000,
          per_request_pause_hermes: false,
          max_total_tokens: 10000000, warn_ratio: 0.7 },
});
async function loadTokenLimit() {
  tokenLimit.value.loading = true;
  try {
    const r = await api('/config/token_limit', 'GET');
    if (r.status === 200 && r.data.ok) {
      tokenLimit.value.bounds = r.data.bounds || {};
      tokenLimit.value.preset = r.data.preset || {};
      tokenLimit.value.form = Object.assign({}, tokenLimit.value.preset, r.data.current || {});
      tokenLimit.value.msg = "";
      tokenLimit.value.ok = true;
    } else {
      tokenLimit.value.msg = '读取失败: ' + (r.data.error || r.status);
      tokenLimit.value.ok = false;
    }
  } catch (e) {
    tokenLimit.value.msg = '读取失败: ' + (e.message || e);
    tokenLimit.value.ok = false;
  } finally {
    tokenLimit.value.loading = false;
  }
}
async function saveTokenLimit() {
  tokenLimit.value.busy = true;
  try {
    const r = await api('/config/token_limit', 'POST', tokenLimit.value.form);
    tokenLimit.value.ok = !!(r.status === 200 && r.data.ok);
    tokenLimit.value.msg = tokenLimit.value.ok
      ? (r.data.message || '已保存')
      : ('保存失败: ' + (r.data.error || r.status));
    if (tokenLimit.value.ok && r.data.current) tokenLimit.value.form = Object.assign({}, r.data.current);
  } catch (e) {
    tokenLimit.value.ok = false;
    tokenLimit.value.msg = '保存失败: ' + (e.message || e);
  } finally {
    tokenLimit.value.busy = false;
  }
}
async function resetTokenLimit() {
  tokenLimit.value.busy = true;
  try {
    const r = await api('/config/token_limit', 'POST', tokenLimit.value.preset);
    tokenLimit.value.ok = !!(r.status === 200 && r.data.ok);
    tokenLimit.value.msg = tokenLimit.value.ok
      ? ('已恢复默认预设（单章 ' + tokenLimit.value.preset.chapter_max_tokens
         + ' / 累计 ' + tokenLimit.value.preset.max_total_tokens + '）')
      : ('恢复失败: ' + (r.data.error || r.status));
    if (tokenLimit.value.ok && r.data.current) tokenLimit.value.form = Object.assign({}, r.data.current);
  } catch (e) {
    tokenLimit.value.ok = false;
    tokenLimit.value.msg = '恢复失败: ' + (e.message || e);
  } finally {
    tokenLimit.value.busy = false;
  }
}

/* ---------- 讨论（discuss.ai_proactive / session_keep，2026-11-16） ----------
 * 为什么不放“提示词”页签：它不是模板内容，是**行为开关**——
 * AI 能不能自己找话题说一轮，以及带多少历史进请求。
 * 校验在后端（越界 400），前端只回显；不自己写第二份判据。 */
const discussCfg = ref({
  loading: true, busy: false, ok: true, msg: "",
  bounds: { session_keep: [0, 100], compress_after: [4, 500] },
  defaults: { ai_proactive: true, session_keep: 12, compress_after: 24 },
  form: { ai_proactive: true, session_keep: 12, compress_after: 24 },
});
async function loadDiscussCfg() {
  discussCfg.value.loading = true;
  try {
    const r = await api('/config/discuss', 'GET');
    if (r.status === 200 && r.data.ok) {
      discussCfg.value.bounds = r.data.bounds || discussCfg.value.bounds;
      discussCfg.value.defaults = r.data.defaults || discussCfg.value.defaults;
      discussCfg.value.form = Object.assign({}, discussCfg.value.defaults, r.data.current || {});
      discussCfg.value.msg = "";
      discussCfg.value.ok = true;
    } else {
      discussCfg.value.msg = '读取失败: ' + (r.data.error || r.status);
      discussCfg.value.ok = false;
    }
  } catch (e) {
    discussCfg.value.msg = '读取失败: ' + (e.message || e);
    discussCfg.value.ok = false;
  } finally {
    discussCfg.value.loading = false;
  }
}
async function saveDiscussCfg() {
  discussCfg.value.busy = true;
  try {
    const r = await api('/config/discuss', 'POST', {
      ai_proactive: !!discussCfg.value.form.ai_proactive,
      session_keep: Number(discussCfg.value.form.session_keep),
      compress_after: Number(discussCfg.value.form.compress_after),
    });
    discussCfg.value.ok = !!(r.status === 200 && r.data.ok);
    discussCfg.value.msg = discussCfg.value.ok
      ? (r.data.message || '已保存')
      : ('保存失败: ' + (r.data.error || r.status));
    if (discussCfg.value.ok && r.data.current) discussCfg.value.form = Object.assign({}, r.data.current);
  } catch (e) {
    discussCfg.value.ok = false;
    discussCfg.value.msg = '保存失败: ' + (e.message || e);
  } finally {
    discussCfg.value.busy = false;
  }
}

/* 2026-12-31：外部协作开关的二次确认改成应用内弹框 + 勾选护栏（S-12），不再用 window.confirm。 */
const agentSwitchDlg = ref({ open: false, target: false, agreed: false, busy: false });
function toggleAgentMode() {
  agentSwitchDlg.value = { open: true, target: !agentMode.value, agreed: false, busy: false };
}
async function confirmAgentMode() {
  const d = agentSwitchDlg.value;
  if (!d.agreed) return say("请先勾选确认项");
  d.busy = true;
  const r = await api('/config/agent_mode', 'POST', { agent_mode: d.target });
  d.busy = false;
  if (r.status === 200 && r.data.ok) {
    agentMode.value = d.target;
    agentSwitchDlg.value = { open: false, target: false, agreed: false, busy: false };
    say(r.data.message || (d.target ? '外部协作已开启' : '外部协作已关闭'));
  } else {
    say('切换失败: ' + (r.data.error || r.status));
  }
}

/* ---------- 外部 Agent 花销授权（C5，2026-11-20） ----------
 * 作者原话：“C5 外部 Agent 跑肯定花钱啊”。
 * 语义：花销端点（跑阶段 / 重写 / 审稿 …）在 agent_mode 下默认拒绝外部 Agent，
 * 作者在这里签“几次 + 几小时”，用完或到期自动失效 —— 不需要记得回来关。
 * self 引擎不调模型，闸不生效（界面如实说明，不假装在管）。 */
const spendCfg = ref({
  loading: false, busy: false, ok: null, msg: "",
  engine: "", status: {}, calls: 10, hours: 2,
});
async function loadAgentSpend() {
  spendCfg.value.loading = true;
  try {
    const r = await api('/config/agent_spend', 'GET');
    if (r.status === 200 && r.data.ok) {
      spendCfg.value.engine = r.data.engine || '';
      spendCfg.value.status = r.data.status || {};
      spendCfg.value.ok = true;
      spendCfg.value.msg = '';
    } else {
      spendCfg.value.ok = false;
      spendCfg.value.msg = '读取失败: ' + (r.data.error || r.status);
    }
  } catch (e) {
    spendCfg.value.ok = false;
    spendCfg.value.msg = '读取失败: ' + (e.message || e);
  } finally {
    spendCfg.value.loading = false;
  }
}
function spendRemainText() {
  const s = spendCfg.value.status || {};
  if (!s.max_calls) return '未授权';
  if (s.valid) return `有效 · 还剩 ${s.remaining}/${s.max_calls} 次 · ${s.expires_at} 前`;
  if (s.reason === 'expired') return `已到期（${s.expires_at}）`;
  if (s.reason === 'exhausted') return `已用完（${s.used}/${s.max_calls} 次）`;
  return '未授权';
}
async function grantAgentSpend() {
  const calls = Number(spendCfg.value.calls);
  const hours = Number(spendCfg.value.hours);
  if (!(calls >= 1 && calls <= 500)) { say('次数须在 1..500 之间'); return; }
  if (!(hours >= 0.1 && hours <= 72)) { say('有效期须在 0.1..72 小时之间'); return; }
  if (!window.confirm(
    `确认授权外部 Agent 花钱？\n\n最多 ${calls} 次，${hours} 小时内有效。\n\n` +
    '每一次都会真调模型：花的是你在 DSH 那边配的额度。' +
    '用完或到期会自动失效，不需要回来关。')) return;
  spendCfg.value.busy = true;
  try {
    const r = await api('/config/agent_spend', 'POST',
                        { action: 'grant', max_calls: calls, hours });
    spendCfg.value.ok = !!(r.status === 200 && r.data.ok);
    spendCfg.value.msg = spendCfg.value.ok
      ? (r.data.message || '已授权')
      : ('授权失败: ' + (r.data.error || r.status));
    if (spendCfg.value.ok && r.data.status) spendCfg.value.status = r.data.status;
  } catch (e) {
    spendCfg.value.ok = false;
    spendCfg.value.msg = '授权失败: ' + (e.message || e);
  } finally {
    spendCfg.value.busy = false;
  }
}
async function revokeAgentSpend() {
  if (!window.confirm('确认撤销花销授权？\n\n撤销后外部 Agent 跑阶段会被拒绝，' +
                      '直到你重新授权。')) return;
  spendCfg.value.busy = true;
  try {
    const r = await api('/config/agent_spend', 'POST', { action: 'revoke' });
    spendCfg.value.ok = !!(r.status === 200 && r.data.ok);
    spendCfg.value.msg = spendCfg.value.ok
      ? (r.data.message || '已撤销')
      : ('撤销失败: ' + (r.data.error || r.status));
    if (spendCfg.value.ok && r.data.status) spendCfg.value.status = r.data.status;
  } catch (e) {
    spendCfg.value.ok = false;
    spendCfg.value.msg = '撤销失败: ' + (e.message || e);
  } finally {
    spendCfg.value.busy = false;
  }
}
onMounted(loadAgentSpend);

/* ---------- Agent 模式运行锁（2026-10-17） ----------
 * Agent 模式 = 运行由外部 Agent 经 HTTP 驱动；GUI 的常规运行入口此时全部锁死，
 * 防“人点一下、Agent 跑一半”的双跑（两个 job 各烧一倍 token）。
 * 审批 / 打回 / 跳过 / 停止不受影响 —— 那几件事本来就只归桌面端。
 * 双保险：按钮 :disabled（可见锁）+ 这里的函数级守卫（命令面板 / Space / 下一步
 * 提示条 / 失败重试等所有调用路径都汇到这几个入口，模板之外也锁得住）。 */
const agentRunLocked = computed(() => !!agentMode.value);
// “下一步”的 run / publish 是运行类要锁；approve / tab 不锁
const nextRunLocked = computed(() =>
  !!agentMode.value && (nextAction.value?.kind === "run" || nextAction.value?.kind === "publish"));
const AGENT_LOCK_HINT =
  "外部协作已开启：运行由外部驱动；如需手动运行，请到“设置 → 外部协作”关闭它";
function agentRunGuard() {
  if (!agentMode.value) return false;
  say(AGENT_LOCK_HINT);
  return true;
}

/* ---------- 接入其他 Agent（2026-10-06 对齐方寸“接入页”） ---------- */
// 配置段在主进程按安装态/源码态生成真实路径；这里只展示、复制、打开目标文件。
const agentConnect = ref(null);
const acTab = ref('hermes');
const acKickoff = ref('');
async function loadAgentConnect() {
  if (!window.mofangAPI || !window.mofangAPI.agentConnectInfo) return;
  try {
    const r = await window.mofangAPI.agentConnectInfo();
    if (r && r.ok) agentConnect.value = r;
  } catch (e) { /* IPC 不可用（浏览器验收态）→ 隐藏该块 */ }
}
async function loadKickoff() {
  try {
    const r = await window.mofangAPI.readPreview('prompts/agent_kickoff.md');
    if (r && r.ok) {
      const root = (state.value && state.value.project_dir) || '';
      // 展示与复制**同源同截**（所见即所贴）：只留“提示词正文”标题之后的内容，
      // 标题之前的用法说明是写给人看的，进文本框就等于进剪贴板。
      acKickoff.value = kickoffBody(String(r.content || '')
        .replace(/\{\{PROJECT_ROOT\}\}/g, root));
    } else if (r && r.error && r.error.indexOf('文件不存在') === -1) {
      say('启动提示词读取失败: ' + r.error);
    }
  } catch (e) { /* 同上 */ }
}
function copyText(text, okMsg) {
  // 复制实现统一走 clipboard.js（Electron 下 navigator.clipboard 可能不可用，
  // 必须有 execCommand 回退）—— 此前 App.vue 与各组件各写一套，坑踩两遍。
  copyToClipboard(text).then((ok) => say(ok ? okMsg : "复制失败"));
}
function copyAcSnippet() {
  if (!agentConnect.value) return;
  const s = acTab.value === 'hermes'
    ? agentConnect.value.yamlSnippet : agentConnect.value.jsonSnippet;
  copyText(s, 'MCP 配置段已复制');
}
// 各阶段对应的主提示词模板名（按钮可见性 + 简报里告诉 Agent 模板在哪）
const STAGE_MAIN_PROMPT = {
  1: "stage1_materials.md",
  2: "stage2_global_outline.md",
  3: "stage3_chapter_outline.md",
  4: "stage4_writing.md",
  5: "stage5_check.md",
  6: "stage6_polish.md",
  // 7（Word）与 8（Markdown 导出）是**确定性步骤，没有 LLM 调用、没有提示词模板**。
  // 以前这里写 "" 且按钮用 `v-if="STAGE_MAIN_PROMPT[stage]"` 判存在 —— 空串是 falsy，
  // 于是阶段 7 连“复制任务”都没有（用户 2026-10-26 第 7 条：“阶段7不能复制任务，
  // 只能用不稳定的临时口头发令”）。判据改为 STAGE_TASK_INFO 是否有条目。
  7: "",
  8: "",
};
// 给外部 Agent 的任务简报用：阶段叫什么、跑完该看到什么产物
const STAGE_TASK_INFO = {
  1: { name: "素材归并 → 设定集", out: "data/setting/setting.json" },
  2: { name: "整体大纲", out: "data/outline/global.md（审批门）" },
  3: { name: "逐章大纲", out: "data/outline/chapters/NN.md" },
  4: { name: "逐章写作", out: "data/chapters/raw/NN.md" },
  5: { name: "逻辑检查", out: "data/chapters/checked/NN.md" },
  6: { name: "润色", out: "data/chapters/refined/NN.md（审批门）" },
  7: { name: "Word 成品", out: "output/{书名}_完整版.docx", det: true },
  8: { name: "Markdown 分卷导出", out: "output/{书名}_markdown/", det: true },
};

/* 一键复制给外部 Agent 的是**任务简报**，不是提示词原文（2026-10-11 实测改道）。
   为什么改：原实现把 prompts/stageN_*.md 全文原样塞进剪贴板，里面的花括号占位符
   只有流水线渲染时才填 —— 外部 Agent 拿到手第一件事就是按红线“这是模板不是任务，
   立即停下报告”，试跑一步没走就炸（用户原话：还没跑起来就炸了）。按钮的本意是
   “让 Agent 知道接下来干什么”，那么给它的就该是**可执行的任务**：跑哪条命令、
   产物落哪、退出码怎么读；模板留给它自己按需读，作为背景而不是任务书。
   ⚠ 简报里**不得出现成对花括号** —— 那正是外部 Agent 的停下判据，写了等于白改。 */
function stageTaskBrief(stage) {
  const root = (state.value && state.value.project_dir) || "（当前项目根）";
  const info = STAGE_TASK_INFO[stage] || { name: "阶段 " + stage, out: "见 AGENTS.md 关键路径" };
  const tpl = STAGE_MAIN_PROMPT[stage];  // 通道指引按执行形态给（2026-10-17）：安装态工作区没有 .venv、宿主 python 缺
  // PyYAML —— 原简报的裸 `python` CLI 行是条死路，是 13 次试跑指引层的根因之一。
  // runtime_python = 后端 /state 自报的解释器（安装态=自带 runtime，源码态=.venv）。
  const py = (state.value && state.value.runtime_python) || "";
  const form = (state.value && state.value.form) || "";
  const cliLine = py
    ? "  · CLI：" + py + " scripts\\orchestrator.py --stage " + stage
      + "（在项目根下执行；勿用裸 python —— 它多半缺 PyYAML 会被解释器守卫拦下）"
    : "  · CLI：用自带 runtime 或 .venv 的 python 跑 scripts\\orchestrator.py --stage " + stage
      + "（勿用裸 python）";
  const bg = tpl
    ? [
        "背景（只读参考，不是本任务）：",
        "本阶段提示词模板在 prompts/" + tpl + "。其中的花括号占位符由流水线渲染，",
        "读它可以了解任务细节，但**不要**手工填充占位符、不要把模板原文当任务执行；",
      ]
    : [
        "说明：本阶段是**确定性步骤**（不调用模型、没有提示词模板），",
        "它只把盘上已有章节做格式转换 —— 跑完直接核对“预期生成的文件”在不在即可。",
      ];
  return [
    "# 任务：执行绒花墨坊 阶段 " + stage + " —— " + info.name,
    "",
    "- 项目根：" + root + (form ? "（执行形态：" + form + "）" : ""),
    "- 执行（按推荐顺序任选其一）：",
    "  · HTTP（推荐，桌面客户端在跑即可用）：POST http://127.0.0.1:8765/stage/" + stage + "/run （外部协作已开启时）",
    cliLine,
    "  · GUI：流水线页签 → 阶段 " + stage + " →“运行”（外部协作开启时已锁定，请用前两条）",
    "- 预期生成的文件：" + info.out,
    "- 退出码：0=完成 · 1=阶段失败 · 2=预算用完自动停 · 3=等审批（报告后停下等用户） · 4=被中断",
    "",
    ...bg,
    "流水线状态文件（progress.json / runs.db / data/outline / data/chapters …）只有",
    "orchestrator 能写，手写文件 = 试跑不合格；审批与打回归用户（approve/reject 不碰）。",
  ].join("\n");
}

async function copyStagePrompt(stage) {
  // 判据从“有没有提示词模板”改成“有没有这个阶段”：阶段 7/8 无模板但**有任务**，
  // 它们同样需要能复制给外部 Agent（用户第 7 条）。
  if (!STAGE_TASK_INFO[stage]) {
    say("未知阶段 " + stage);
    return;
  }
  copyText(stageTaskBrief(stage),
    "阶段 " + stage + " 任务简报已复制（命令 + 要生成的文件 + 退出码）");
}
/* 人机分界：`## 提示词正文` 之前的“用法”引言是写给**人**看的（从哪复制、
   占位符怎么换），不是任务开场白的一部分。展示（文本框）与复制都走这一个函数，
   保证所见即所贴；标题被改没了就回退全文 —— 宁可多贴三行说明，也不能贴出空串。
   ⚠ 必须**整行锚定**匹配：说明文字里也会引用“## 提示词正文”这几个字，
   不锚定就会在说明句子中间下刀，把一半说明当成正文发出去（2026-10-11 自查抓到）。 */
const KICKOFF_MARKER = "## 提示词正文";
const KICKOFF_MARKER_RE = /^[ \t]*## 提示词正文[ \t]*$/m;
function kickoffBody(src) {
  const s = String(src || "");
  const m = s.match(KICKOFF_MARKER_RE);
  if (!m) return s;
  return s.slice((m.index || 0) + m[0].length).replace(/^[ \t]*\r?\n+/, "").trimEnd();
}
function copyKickoff() {
  const text = kickoffBody(acKickoff.value);
  if (!text) { say("启动提示词为空，未复制"); return; }
  copyText(text, text === String(acKickoff.value || "")
    ? "启动提示词已复制" : "启动提示词已复制（只含提示词正文）");
}
async function openAgentCfg(target) {
  const r = await window.mofangAPI.agentOpenConfig(target);
  if (r && r.ok) say(r.message || ('已打开: ' + r.path));
  else if (r && r.detected === false) say(r.error || '未检测到该客户端的配置文件');
  else say('打开失败: ' + ((r && r.error) || '未知错误'));
}

/* ---------- 让它自装（2026-10-06 对齐方寸“🤖 让它自装”· A 路线第三渠道） ----------
   方寸同款零写入：只生成一段贴给目标 agent 的指令（目标配置文件 + 按它家格式生成的
   配置段 + 自检步骤），写配置、重启、验证全由对方自己动手 —— 现地操作不盲猜。
   2026-12-23（卡 9997f63c）：配置落点按环境根动态探测，找不到就明说“未检测到”。 */
const acSelfTarget = ref('hermes');
const AC_SELF_META = {
  hermes: { name: 'Hermes', fmt: 'YAML（mcp_servers）', cfgKey: 'hermesConfig', yaml: true },
  claude: { name: 'Claude Code', fmt: 'JSON（mcpServers）', cfgKey: 'claudeConfig', yaml: false },
  cline: { name: 'Cline', fmt: 'JSON（mcpServers）', cfgKey: 'clineConfig', yaml: false },
};
// 三个目标的配置文件探测结果（主进程按环境根 + 存在性探；旧 IPC 形状也能回落读）
const acTargetList = computed(() => {
  const c = agentConnect.value;
  if (!c) return [];
  const t = (c && c.targets) || {};
  return ['hermes', 'claude', 'cline'].map((id) => {
    if (t[id]) return t[id];
    const p = c[AC_SELF_META[id].cfgKey] || '';
    return { id, name: AC_SELF_META[id].name, detected: !!p, configPath: p, checked: p ? [p] : [] };
  });
});
const acSelfText = computed(() => {
  const c = agentConnect.value;
  const m = AC_SELF_META[acSelfTarget.value];
  if (!c || !m) return '';
  const root = (state.value && state.value.project_dir) || '';
  const t = (c.targets && c.targets[acSelfTarget.value]) || null;
  const cfg = t
    ? (t.detected
      ? t.configPath
      : '（未检测到 —— 已按环境根探测 ' + t.checked.length + ' 处；按你自己的文档定位，不猜、不代写）')
    : (c[m.cfgKey] || '（未取到 —— 按你自己的文档定位，不猜、不代写）');
  const snippet = m.yaml ? c.yamlSnippet : c.jsonSnippet;
  const indented = String(snippet || '').split('\n').map((l) => '   ' + l).join('\n');
  // 2026-11-25 技能卡已删：自装指令不再有"安装技能卡"这一步（DSH 不读工作区 skills，
  // 卡里又是旧 nf_* 工具名）。只保留 MCP 配置 + 自检。
  return [
    '你是 ' + m.name + '。请自行完成“绒花墨坊”的 MCP 接入 —— 由你现地操作，比外部盲写更可靠：',
    '',
    '1）配置 MCP 服务（配置段已按你家格式 ' + m.fmt + ' 生成，可直接使用）：',
    '   目标配置文件：' + cfg,
    '   配置段：',
    indented,
    '   保存后按你自己的方式重启生效。',
    '   ⚠ 若你家配置格式与此不同，按你自己的文档改写，但 command 与 args 必须原样保留',
    '     （那是绒花墨坊的真实入口路径）。',
    '',
    '2）自检：连接后列出工具，应看到 25 个 nf_* 白名单工具（如 nf_get_state / nf_run_stage）；',
    '   再向用户汇报：配置写到哪了、怎么验证的。',
    '',
    '禁止项：审批/打回不经过 MCP（403 是设计）；不伪造来源头、不改 gates/提示词/模型；',
    '流水线状态文件只有 orchestrator 能写 —— 禁止手写文件冒充执行。',
  ].join('\n');
});
function copySelfInstall() {
  if (!acSelfText.value) { say('未取到配置信息，无法生成自装指令'); return; }
  copyText(acSelfText.value, '自装指令已复制 —— 粘贴给目标 Agent，让它自己装');
}

/* ---------- 诊断与调试（2026-10-06 对齐方寸“🩺 诊断”） ---------- */
const dbg = ref(null);
async function loadDebugInfo() {
  if (!window.mofangAPI || !window.mofangAPI.debugInfo) return;
  try {
    const r = await window.mofangAPI.debugInfo();
    if (r && r.ok) dbg.value = r;
  } catch (e) { /* IPC 不可用（浏览器验收态）→ 隐藏值 */ }
}
async function toggleDevtools() {
  const r = await window.mofangAPI.debugToggleDevtools();
  if (r && r.ok) say(r.open ? 'DevTools 已打开' : 'DevTools 已关闭');
  else say('DevTools 切换失败: ' + ((r && r.error) || '未知错误'));
  loadDebugInfo();
}
async function openBackendLog() {
  const r = await window.mofangAPI.debugOpenLog();
  if (r && r.ok) say('已打开日志: ' + r.path);
  else say((r && r.error) || '打开日志失败');
}
async function restartBackend() {
  say('正在重启后端…');
  const r = await window.mofangAPI.debugRestartApi();
  if (r && r.ok) { say('后端已重启，/health 正常'); refresh(); }
  else say('后端重启后未就绪 —— 用“查看运行日志”排查');
  loadDebugInfo();
}
function copyDiagnostics() {
  const d = dbg.value || {};
  copyText(JSON.stringify({
    version: d.version, packaged: d.packaged, platform: d.platform,
    electron: d.electron, apiBase: d.apiBase, apiHealthy: d.apiHealthy,
    apiChildPid: d.apiChildPid, codeRoot: d.codeRoot,
    projectRoot: d.projectRoot, projectRootSource: d.projectRootSource,
    logPath: d.logPath, engine: models.value ? models.value.engine : null,
    agentMode: agentMode.value, online: online.value,
    book: state.value ? state.value.book : null,
    copiedAt: new Date().toISOString(),
  }, null, 2), '诊断信息已复制');
}

/* ---------- 出厂内容（0.6.7 出厂/用户数据分治） ----------
   为什么放在“诊断与调试”：这条数据回答的正是“工作区里哪些东西不是我写的”——
   典型排障场景就是用户问“素材怎么多了几张卡”。盘点只读（GET /factory/list），
   归档是破坏性操作 → 走应用内确认框 + 勾选护栏（与跳过阶段同一套纪律，
   不用 window.confirm：Electron 原生对话框不可靠）。 */
const factory = ref(null);                       // GET /factory/list 的响应体
const facDlg = ref({ open: false, agreed: false, busy: false, warn: "" });

async function loadFactory() {
  try {
    const r = await api("/factory/list");
    factory.value = (r.status === 200) ? r.data : null;
    if (r.status !== 200) {
      factory.value = Object.assign({ _error: humanError(r, "读取出厂预设") },
                                    r.data || {});
    }
  } catch (e) {
    factory.value = { _error: String((e && e.message) || e) };
  }
}

function openFactoryClean() {
  facDlg.value = { open: true, agreed: false, busy: false, warn: "" };
}

async function submitFactoryClean() {
  const d = facDlg.value;
  if (!d.agreed) { d.warn = "请先勾选护栏确认项"; return; }
  d.busy = true;
  d.warn = "";
  try {
    const r = await api("/factory/clean", "POST", { confirm: true });
    if (r.status === 200 && r.data.ok) {
      // toast 必须带回收站路径：用户下一步就是“能不能捞回来”
      say(r.data.message || ("已归档 " + (r.data.count || 0) + " 个文件到 "
                             + (r.data.trash_dir || "回收站")));
      facDlg.value = { open: false, agreed: false, busy: false, warn: "" };
      loadFactory();
    } else {
      d.warn = humanError(r, "检查这一项");
    }
  } catch (e) {
    d.warn = String((e && e.message) || e);
  } finally {
    facDlg.value.busy = false;
  }
}

/* ---------- 章节列表：三层正文的**单一取数入口**（问题总账第 7 条，2026-11-12） ----------
 *
 * 病：每个章节行以前都用 `window.mofangAPI.readPreview()`（Electron 主进程 IPC）把全书
 * 3×N 个文件全文读进内存，且**只在保存那一刻**刷这一行。于是有两处第二真源：
 *   ① 浏览器 / headless 验收里没有这个通道，垫片只能编字符串 —— 界面数字来自假数据；
 *   ② CLI、外部 Agent、阶段重跑改了盘上的章，界面永远不知道（要手动重载整页）。
 * 现在统一走 HTTP `/chapters/content`，与编辑器、与盘上同一份真相（都由 ROOT 派生）。
 */
async function reloadChapterRow(n) {
  const files = { raw: null, checked: null, refined: null };
  // 先问“哪一层存在”，再取正文：不存在的层直接不请求。
  // 早先无条件三连取会用 404 表示“没有这一层”，浏览器控制台满屏红字、
  // 而“失败请求”里也混进了一堆正常的“没这一层”。
  const meta = await api("/chapters/layers?n=" + n);
  const layers = (meta.status === 200 && meta.data && meta.data.ok)
    ? (meta.data.layers || {}) : {};
  for (const layer of ["raw", "checked", "refined"]) {
    if (!(layers[layer] && layers[layer].exists)) continue;
    const r = await api("/chapters/content?n=" + n + "&layer=" + layer);
    files[layer] = (r.status === 200 && r.data && r.data.ok) ? (r.data.content || "") : null;
  }
  return { n, files };
}

/* 盘上被改过之后的**唯一收口**：重读这一行 + 让打开着的编辑器重读（见 chapterEpoch）。
   `bumpEditor=false` 用于“编辑器自己刚保存”的那一次 —— 它已经自己回读过了，
   再触发一次只会多读一遍盘（同一个真相读两次也是浪费）。 */
async function afterExternalChapterWrite(n, why, bumpEditor = true) {
  const cur = chapters.value.find((c) => c.n === n);
  if (cur) {
    const row = await reloadChapterRow(n);
    cur.files = row.files;
  }
  if (bumpEditor) chapterEpoch.value += 1;   // ChapterEditor 监听它 → 从盘上重读当前章
  loadChapterQuality();
  if (why) say(why);
}

let chaptersLoading = false;

async function loadChapters() {
  if (chaptersLoading) return;          // 连点页签/审阅按钮时别并发读三遍
  chaptersLoading = true;
  try {
    await _loadChapters();
  } finally {
    chaptersLoading = false;
  }
}

async function _loadChapters() {
  // 章数从 /config/project 读（HTTP，与“项目”页签同一来源）。
  // 旧实现读 `config/project.yaml` 文本再正则 —— 浏览器里没有文件通道时章数恒为 3，
  // 40 章的书只列出 3 行且不报错。
  let total = 3;
  const cfg = await api("/config/project");
  if (cfg.status === 200 && cfg.data && cfg.data.ok) {
    const book = (cfg.data.config || {}).book || {};
    if (book.chapters) total = Number(book.chapters) || 3;
  }
  // 质量阈值仍从 config/project.yaml 文本里读（没有对应端点）；读不到用默认 6，
  // **不因此中断章节列表**（以前 IPC 抛错会让整段列表都不生成）。
  try {
    const raw = await (window.mofangAPI && window.mofangAPI.readPreview
      ? window.mofangAPI.readPreview("config/project.yaml") : Promise.resolve({ ok: false }));
    if (raw && raw.ok) {
      const tm = String(raw.content || "").match(/quality_threshold:\s*([\d.]+)/);
      if (tm) chapterThreshold.value = parseFloat(tm[1]);
    }
  } catch (e) { /* 阈值只影响配色，读不到就用默认值 */ }
  const list = [];
  for (let n = 1; n <= total; n++) {
    list.push(await reloadChapterRow(n));
  }
  chapters.value = list;
  chaptersLoaded.value = true;
  // 加载质量评分
  loadChapterQuality();
  // 自任务草稿（有就显示“草稿 N 字 / 采用 / 放弃”）
  loadSelfDrafts();
}
/* ---------- 章节编辑器（2026-10-26，用户第 1 条“没有自带编辑器”） ---------- */
const editorN = ref(null);
/* 外部写盘计数器（问题总账第 7 条）：历史回退 / 整章重写 / 别处改稿之后 +1，
   打开着的 ChapterEditor 监听它 → 从盘上重读。没有它，编辑器里的 `text` 就是
   第二份真源：盘上已经回退成 v2，界面还在显示 v3，下一次保存再撞 409。 */
const chapterEpoch = ref(0);
/* 章节页签的两个视图：list（原有列表）/ desk（三栏审阅台）。
   2026-11-25 改：**默认 desk**。作者原话“这玩意现在像一个临时弹窗，不像改稿平台” ——
   以前的默认路径是“列表 → 点一行 → 弹出一个抽屉”，正文被压在遮罩下面、宽度只有 720，
   读一章像在看预览。三栏审阅台本来就是页面级形态（左章列表 / 中正文 / 右批注与设定），
   才是“改稿平台”该有的样子。列表仍然保留（右上角切），选择会记住。 */
const CHAPTER_VIEW_KEY = "mofang_chapter_view";
const chapterView = ref(localStorage.getItem(CHAPTER_VIEW_KEY) || "desk");
// 2026-11-08：从某一章直接进审阅台（此前只能从章节页右上角那个小按钮进，
// 用户反馈“根本找不到”）。这里带上章号，打开后中栏就是这一章。
const deskChapter = ref(1);
const chapterRecordsRef = ref(null);

// 章后检查 → 章后记录：只带草稿（prefill），不保存、不自动入账。
function carryToChapterRecords(payload) {
  const rr = chapterRecordsRef.value;
  if (!rr || typeof rr.prefill !== "function") {
    say("找不到“章后记录”面板：请先在章节列表里往下滚到“章后记录”。");
    return;
  }
  rr.prefill(payload || {});
  say("已带到章后记录草稿；核对后再点“确认并保存”");
}
function openDesk(chapter) {
  deskChapter.value = Number(chapter) || 1;
  switchTab("chapters");
  if (!chaptersLoaded.value) loadChapters();
  chapterView.value = "desk";
}
function toggleChapterView() {
  chapterView.value = chapterView.value === "desk" ? "list" : "desk";
  localStorage.setItem(CHAPTER_VIEW_KEY, chapterView.value);
  // 进审阅台时确保章节列表已加载（否则左栏空着，用户以为坏了）
  if (chapterView.value === "desk" && !chaptersLoaded.value) loadChapters();
}
function openEditor(n) {
  editorN.value = n;
}
/* 保存后只重载这一章的三层（loadChapters 会把全书 3×N 个文件全读一遍，
   40 章就是 120 次请求 —— 改一个字刷新整本书的列表太重）。
   2026-11-12：改为走 `afterExternalChapterWrite` 的同一入口（HTTP 取数 +
   通知打开着的编辑器），不再用 Electron 独有的 `readPreview`；顺带把失败说出来，
   而不是静默留一份旧行。 */
async function onChapterSaved(n) {
  await afterExternalChapterWrite(n, "", false);
}

/* ---- 重写本章（2026-10-26，用户：“如何整章重写？我想随便找一章跑”） ----
   为什么不是点“编辑”里的“让 AI 只改这一段”：那是**段落精修**，只在旧稿上
   改一段，不会触发加强模式、不会重算字数。要验证“拆群能不能写长”，必须让
   阶段 4 真的重写整章。

   后端做的事（/chapters/rewrite）：旧稿移到 rewrite_backup/ → 只跑阶段 4 的
   这一章。stage4 本身不备份，所以那个备份是用户唯一的后悔药。 */
const rewriting = ref(null);        // 正在重写的章号（null = 没在重写）

/* 重写完成后的统一收尾（SSE 与轮询两条路共用，避免两份逻辑漂移）。 */
async function _reportRewrite(n, state, result) {
  rewriting.value = null;
  // 重写是“盘上变了”最典型的一次：列表行 + 打开着的编辑器（也许正开着这一章）都要重读。
  await afterExternalChapterWrite(n, "", true);
  loadChapterQuality();
  if (state !== "ok") {
    say("第 " + n + " 章重写失败：" + (result || "未知错误"));
    refresh();
    return;
  }
  // 重写完成 → 报**盘上事实**：整章字数/字节 + 每群字数。
  // 用户明确要求过“run 完一章后把群字数和整章字节数发给我”——用来判断
  // enhanced_group_words（默认 1500）该不该调。这些数字本来就在盘上。
  let detail = "";
  try {
    const r = await api("/chapters/content?n=" + n + "&layer=raw");
    if (r.status === 200 && r.data) {
      const d = r.data;
      detail = "（" + d.words + " 字 / " + d.bytes + " 字节";
      const ps = d.parts || [];
      if (ps.length) {
        detail += "；" + ps.map((p) => "g" + p.idx + " " + p.words + " 字").join(" · ");
      }
      detail += "）";
    }
  } catch (e) { /* 只影响提示文案，不影响重写结果 */ }
  say("第 " + n + " 章重写完成" + detail);
  refresh();
}

/* 非流式/SSE 断开时的兜底轮询（旧行为，保留）。 */
function _pollRewrite(n, jobId) {
  let polls = 0;
  const timer = setInterval(async () => {
    polls += 1;
    if (polls > 900) {           // 30 分钟兜底，绝不无限转圈
      clearInterval(timer);
      rewriting.value = null;
      say("重写等待超时（30 分钟）—— 请查看“📋 日志”");
      return;
    }
    let j;
    try {
      j = await api("/jobs/" + jobId);
    } catch (e) {
      return;                    // 单次抖动不终止
    }
    if (!j || j.status !== 200 || (j.data && j.data.state === "running")) return;
    clearInterval(timer);
    streamStatus.value = j.data.state;
    _reportRewrite(n, j.data.state, j.data.result);
  }, 2500);
}

/* 重写的实时面板：token 是模型聊天，file 是**正在写的本章文件尾部**。
   hermes/agent 用 write_file 写正文，text 事件里没有正文 —— 文件尾部才是
   “写到哪里”的可核对事实（2026-10-27）。 */
function _openRewriteStream(n, jobId) {
  if (streamSource) streamSource.close();
  streamText.value = "";
  streamFileText.value = "";
  streamFileInfo.value = "";
  streamJob.value = jobId;
  streamModel.value = "";
  streamCost.value = 0;
  streamStatus.value = "running";
  streamConnected.value = true;
  streamOpen.value = true;

  const es = new EventSource(API + "/stream/" + jobId);
  streamSource = es;
  let settled = false;
  const close = () => {
    try { es.close(); } catch (e) { /* ignore */ }
    if (streamSource === es) streamSource = null;
    streamConnected.value = false;
  };
  const done = (state, result) => {
    if (settled) return;
    settled = true;
    clearTimeout(guard);
    close();
    streamStatus.value = state;
    _reportRewrite(n, state, result);
  };
  const guard = setTimeout(() => {
    if (settled) return;
    say("重写实时输出超时（30 分钟）");
    done("failed", "30 分钟无完成事件");
  }, 30 * 60 * 1000);

  es.onmessage = (ev) => {
    let msg;
    try { msg = JSON.parse(ev.data); } catch (e) { return; }
    if (msg.type === "token") {
      streamText.value += msg.text || "";
    } else if (msg.type === "file") {
      streamFileText.value = msg.text || "";
      streamFileInfo.value = (msg.name || "") + " · " + (msg.words || 0)
        + " 字 / " + (msg.bytes || 0) + " 字节";
    } else if (msg.type === "done") {
      done(msg.status || "ok", "");
    }
  };
  es.onerror = () => {
    if (settled) return;
    // SSE 断了不代表任务失败：退回轮询，别把正常 job 判死。
    settled = true;
    clearTimeout(guard);
    close();
    _pollRewrite(n, jobId);
  };
}

/* 外部 Agent 的任务简报：说清“调什么工具/端点”，不复制模板正文。
   注意**不要出现成对花括号**：外部 Agent 会把模板当任务（见 AGENTS 的简报纪律）。 */
function copyRewriteBrief(n) {
  const root = (state.value && state.value.project_dir) || "（以控制台显示的项目根为准）";
  const nn = String(n).padStart(2, "0");
  const text = [
    "重写第 " + n + " 章（外部 Agent 任务简报）",
    "",
    "项目根：" + root,
    "执行入口（二选一，优先 MCP）：",
    "1) MCP 工具 nf_rewrite_chapter，参数 n=" + n,
    "2) HTTP POST /chapters/rewrite，body 里 n=" + n + "（可选 stream 为 true）",
    "",
    "预期：旧稿移到 data/chapters/rewrite_backup/；完成后 data/chapters/raw/" + nn + ".md 更新。",
    "状态：GET /state 看阶段 4；或 GET /jobs/任务号。",
    "禁止：不要用 write_file 直接覆盖 data/chapters/raw 或 checked 或 refined —— 会绕过拼装、校验与备份。",
    "说明：重写只改 raw；要出成品需再跑阶段 5、6、7。",
  ].join("\n");
  copyText(text, "重写任务简报已复制（第 " + n + " 章）");
}

/* 按钮级派单（2026-11-08，作者：“这些全是有用的东西，不能点还有什么意义”）：
   self 模式下点“重写”不再禁用，也不报错 —— 改成出自包含任务书，外部写成草稿，
   他点“采用草稿”才换正式稿（先备份）。正式稿在采纳之前一个字节不动。 */
const selfDrafts = ref({});          // n -> {ok, words, reasons, mtime, path}
async function loadSelfDrafts() {
  try {
    const r = await api("/self/actions");
    if (r.status === 200 && r.data) {
      const m = {};
      (r.data.items || []).forEach((it) => { m[it.n] = it; });
      selfDrafts.value = m;
    }
  } catch (e) { /* 草稿列表不是主路径，失败就当作没有草稿 */ }
}
async function selfRewriteChapter(n) {
  const r = await api("/self/action/rewrite_chapter", "POST", { n });
  if (r.status === 202 && r.data) {
    say("已出第 " + n + " 章的重写任务书：" + r.data.task
        + " —— 交给外部执行方写到 " + r.data.draft + "，写完回来点“采用草稿”。");
    loadSelfDrafts();
  } else {
    say("出任务书失败：" + ((r.data && r.data.error) || r.status));
  }
}
async function applySelfDraft(n) {
  const ok = window.confirm("采用第 " + n + " 章的草稿？\n\n"
    + "· 正式稿会被草稿整份替换；旧稿先留底，可捞回\n"
    + "· 检查稿 / 润色稿不会动（要连下游一起换，用“重跑…”）");
  if (!ok) return;
  const r = await api("/self/action/apply", "POST", { n, confirm: true });
  if (r.status === 200) {
    say("已采用第 " + n + " 章的草稿（旧稿备份到 " + (r.data.backup || "无") + "）");
    await onChapterSaved(n);
    loadChapterQuality();
    loadSelfDrafts();
  } else {
    say("采用失败：" + ((r.data && r.data.error) || r.status));
  }
}
async function dropSelfDraft(n) {
  if (!window.confirm("放弃第 " + n + " 章的草稿？（正式稿不会动）")) return;
  const r = await api("/self/action/drop", "POST", { n });
  say(r.status === 200 ? "已放弃草稿（正式稿未动）" : ("放弃失败：" + ((r.data && r.data.error) || r.status)));
  loadSelfDrafts();
}
async function rewriteChapter(n) {
  if (agentRunGuard()) return;
  if (selfEngine.value) return selfRewriteChapter(n);
  const ok = window.confirm(
    "重写第 " + n + " 章？\n\n"
    + "· 会调用模型重新写整章（花 token，按当前字数标准与加强模式走）\n"
    + "· 旧稿先留底，不满意可以捞回\n"
    + "· 只换正文：检查稿与润色稿不会动；要把这一章的成品也换新，用“重跑…”\n"
    + "· 会打开实时输出面板：模型聊天 + 本章正文（文件尾部）");
  if (!ok) return;
  rewriting.value = n;
  try {
    const r = await api("/chapters/rewrite", "POST", { n, stream: true });
    if (r.status !== 202) {
      say("重写提交失败：" + ((r.data && r.data.error) || r.status));
      rewriting.value = null;
      return;
    }
    say("已开始重写第 " + n + " 章（任务号 " + r.data.job_id + "）—— 实时输出见下方面板");
    if (r.data.stream) {
      _openRewriteStream(n, r.data.job_id);
    } else {
      _pollRewrite(n, r.data.job_id);
    }
  } catch (e) {
    rewriting.value = null;
    say("重写出错：" + (e && e.message ? e.message : e));
  }
}

/* ---- 单章重跑（2026-11-04，task-20261104-002） ---------------------------------
   与“重写”不是一件事：重写只换 raw/NN.md；重跑把这一章的 checked /
   checked_pending / refined / 逐章评审一起作废重算，**别的章一个字节不动**。
   影响面由后端 GET /chapters/rerun/plan 给（与真正执行走同一份 inventory）——
   界面上列的清单就是即将发生的动作，不让前端自己猜、也不让用户自己猜。 */
const rerunDlg = ref({ open: false, n: 0, through: 6, items: [], busy: false });
const RERUN_SCOPES = [
  { through: 4, label: "只重写正文", desc: "只换 raw/NN.md（与“重写”等价，不碰下游）" },
  { through: 5, label: "正文 + 检查稿", desc: "连检查稿与逐章评审一起重算" },
  { through: 6, label: "正文 + 检查 + 润色", desc: "成品层的这一章也换成新稿（最常用）" },
];
const RERUN_ACTION = { rewrite: "重写", move: "备份后重算", recompute: "重算" };

async function loadRerunPlan() {
  const d = rerunDlg.value;
  try {
    const r = await api("/chapters/rerun/plan?n=" + d.n + "&through=" + d.through);
    d.items = (r.status === 200 && r.data && r.data.items) || [];
  } catch (e) {
    d.items = [];
  }
}
async function openRerunDialog(n) {
  if (agentRunGuard()) return;
  rerunDlg.value = { open: true, n, through: 6, items: [], busy: false };
  await loadRerunPlan();
}
function closeRerunDialog() {
  if (!rerunDlg.value.busy) rerunDlg.value.open = false;
}
async function submitRerun() {
  const d = rerunDlg.value;
  if (d.busy) return;
  d.busy = true;
  try {
    const r = await api("/chapters/rerun", "POST", { n: d.n, through: d.through });
    if (r.status !== 202) {
      say("重跑没起来：" + ((r.data && r.data.error) || r.status));
      d.busy = false;
      return;
    }
    const jid = r.data.job_id;
    say("已开始重跑第 " + d.n + " 章 —— " + (r.data.message || "后台执行中"));
    d.open = false;
    d.busy = false;
    _pollRerun(d.n, d.through, jid);
  } catch (e) {
    say("重跑请求失败：" + (e && e.message ? e.message : e));
    d.busy = false;
  }
}
function _pollRerun(n, through, jobId) {
  const started = Date.now();
  const scopeText = through >= 6 ? "正文/检查/润色" : (through >= 5 ? "正文/检查" : "正文");
  const timer = setInterval(async () => {
    if (Date.now() - started > 60 * 60 * 1000) {
      clearInterval(timer);
      say("第 " + n + " 章重跑等待超时（60 分钟）—— 请查看“日志”");
      return;
    }
    let j;
    try {
      j = await api("/jobs/" + jobId);
    } catch (e) {
      return;                    // 单次抖动不终止
    }
    if (!j || j.status !== 200 || (j.data && j.data.state === "running")) return;
    clearInterval(timer);
    await onChapterSaved(n);
    loadChapterQuality();
    const ok = j.data && j.data.state === "ok";
    say(ok
      ? "第 " + n + " 章重跑完成（" + scopeText + "）" + (j.data.result ? "：" + j.data.result : "")
      : "第 " + n + " 章重跑未完成：" + ((j.data && j.data.result) || (j.data && j.data.state) || "未知"));
    refresh();
  }, 2500);
}

async function loadChapterQuality() {
  try {
    const r = await api("/chapters/quality");
    if (r.status === 200 && r.data.ok) {
      const q = {};
      for (const c of r.data.chapters) {
        q[c.n] = c.quality;
      }
      chapterQuality.value = q;
    }
  } catch (e) { /* ignore */ }
}
function qualityClass(score) {
  if (score == null) return "st-pending";
  if (score >= 7) return "st-done";
  if (score >= 4) return "st-warn";
  return "st-failed";
}
const viewDoc = ref(null);     // { title, content }
const diffView = ref(null);     // { title, raw, refined }
const diffComputed = ref([]);   // [{type, raw, refined}]
function openDoc(title, content) {
  if (!content) return say("这份文件还没生成");
  viewDoc.value = { title, content };
}
function openDiff(title, raw, refined) {
  if (!raw || !refined) return say("需要原稿和润色稿都已生成");
  diffView.value = { title, raw, refined };
  diffComputed.value = diffParagraphs(raw, refined);
  console.log("[openDiff] diffComputed:", diffComputed.value.length, "items");
}

/* ---------- 章节历史版本（回退到上一版） ---------- */
const histOpen = ref(false);
const histN = ref(null);
const histLoading = ref(false);
const histBusy = ref(false);
const histVersions = ref([]);
const histCurrent = ref("");

async function openHistory(n) {
  histN.value = n;
  histOpen.value = true;
  histLoading.value = true;
  histVersions.value = [];
  const r = await api("/chapters/history?n=" + n);
  histLoading.value = false;
  if (r.status === 200 && r.data.ok) {
    histVersions.value = r.data.versions || [];
    histCurrent.value = r.data.current || "";
  } else {
    say("读取版本历史失败: " + (r.data?.error || r.status));
  }
}

async function restoreChapterVersion(v) {
  if (histBusy.value) return;
  const n = histN.value;
  if (!window.confirm(
      "确定把第 " + n + " 章回退到 v" + v.version + " ？\n\n"
      + "· 版本：v" + v.version + "（" + v.words + " 字，quality=" + (v.quality || "-") + "，"
      + v.mtime + "）\n"
      + "· 当前稿会先另存一版，回退本身也可回退\n"
      + "· 覆盖目标：" + (histCurrent.value || "（当前章文件）"))) return;
  histBusy.value = true;
  const r = await api("/chapters/restore", "POST", { n, version: v.version });
  histBusy.value = false;
  if (r.status === 200 && r.data.ok) {
    histOpen.value = false;
    // 2026-11-12（第 7 条）：回退也是“盘上变了”。以前这里只 loadChapters()，
    // 打开着的编辑器仍在显示回退前的稿子（下次保存还会撞 409）。
    await afterExternalChapterWrite(n, r.data.message || ("已回退第 " + n + " 章"));
  } else {
    say("回退失败: " + (r.data?.message || r.data?.error || r.status));
  }
}

/* ---------- 实时花费（成本页“当前运行”） ---------- */
const streamingCost = ref(null);

async function refreshStreamingCost() {
  const r = await api("/costs/streaming");
  if (r.status === 200) streamingCost.value = r.data;
}

const costBarPct = computed(() => {
  const p = Number(streamingCost.value?.pct || 0);
  return Math.max(0, Math.min(100, p));
});
const costBarClass = computed(() => {
  const p = costBarPct.value;
  if (p >= 90) return "danger";
  if (p >= (Number(streamingCost.value?.warn_ratio || 0.7) * 100)) return "warn";
  return "ok";
});

function fmtDur(s) {
  s = Math.max(0, Math.floor(Number(s || 0)));
  if (s < 60) return s + " 秒";
  if (s < 3600) return Math.floor(s / 60) + " 分 " + (s % 60) + " 秒";
  return Math.floor(s / 3600) + " 时 " + Math.floor((s % 3600) / 60) + " 分";
}

const previewText = ref("");
const previewPath = ref("");
async function preview(rel) {
  const r = await window.mofangAPI.readPreview(rel);
  if (!r.ok) return say(r.error);
  previewText.value = r.content;
  previewPath.value = rel;
}
async function openArtifact(rel) {
  const r = await window.mofangAPI.openArtifact(rel);
  if (!r.ok) say(r.error);
}

const artifacts = computed(() => {
  const list = state.value?.artifacts;
  if (Array.isArray(list) && list.length) return list;
  // 后端不可达（浏览器预览 / 服务没起）时给一份**全部标不存在**的骨架：
  // 宁可四个“尚未产出”，也不要四个点了报错的死按钮。
  return [
    { key: "setting", label: "设定集", path: "data/setting/setting.json", exists: false },
    { key: "material_review", label: "素材检查", path: "data/setting/material_review.md", exists: false },
    { key: "outline", label: "整体大纲", path: "data/outline/global.md", exists: false },
    { key: "manifest", label: "素材清单", path: "data/setting/materials_manifest.json", exists: false },
    { key: "word", label: "Word 成品",
      path: "output/" + (state.value?.book || "") + "_完整版.docx", exists: false },
  ];
});

async function checkForUpdates() {
  if (!window.mofangAPI?.updaterCheck) {
    updateStatus.value = "当前为浏览器预览，不支持自动更新";
    return;
  }
  try {
    const status = await window.mofangAPI.updaterStatus();
    if (status?.dev) {
      updateStatus.value = "开发模式不支持自动更新（仅安装版可用）";
      return;
    }
    if (status && status.initialized === false) {
      updateStatus.value = "本机未启用自动更新，请用“下载新版本”";
      return;
    }
    checkingUpdate.value = true;
    updateStatus.value = "正在检查…";
    const r = await window.mofangAPI.updaterCheck();
    if (r?.ok) {
      const v = r.version || "", cur = r.currentVersion || "";
      // 有新版本时主进程会另推 update-available / download-progress 事件覆盖此行
      updateStatus.value = (v && cur && v !== cur)
        ? `发现新版本 ${v}，正在下载…`
        : `已是最新版本（v${cur || "?"}）`;
    } else if (r?.noUpdate) {
      updateStatus.value = r.error || "暂无更新（当前已是最新版本）";
    } else {
      updateStatus.value = "检查失败：" + ((r && r.error) || "未知错误");
    }
  } catch (e) {
    // IPC 自身抛错（例如返回值不可序列化）也必须让按钮恢复可用 ——
    // 否则它会永远停在“检查中…”并保持 disabled，看起来就像功能消失了。
    updateStatus.value = "检查失败：" + String((e && e.message) || e);
  } finally {
    checkingUpdate.value = false;
  }
}

async function quitAndInstall() {
  if (window.mofangAPI?.updaterQuitAndInstall) {
    await window.mofangAPI.updaterQuitAndInstall();
  }
}

// “下载新版本”的手动兜底入口：自动更新在便携版 / 开发模式下不可用，
// 但用户永远需要一条能拿到新版本的路径（此前只在 dev 模式下显示，等于藏起来了）。
const RELEASES_URL = "https://github.com/MUYU46548/ronghuamofang/releases";
function openReleases() {
  if (window.mofangAPI?.openExternal) window.mofangAPI.openExternal(RELEASES_URL);
  else window.open(RELEASES_URL, "_blank");
}


/* 顶栏实测高度 → CSS 变量（2026-10-24）。
   抽屉遮罩要从顶栏下沿开始，否则 drawer-head 压在顶栏下、“关闭”按钮点不到。
   高度不能写死：顶栏是 sticky 流内元素，实测 103px，且随页面缩放变化
   （zoom 0.9 → 92px）。写死数字迟早漂移，所以这里实测并回写。 */
const topbarRef = ref(null);

function syncTopbarHeight() {
  const el = topbarRef.value;
  if (!el) return;
  // 侧栏导航（≥900px）时 topbar 是 fixed 的竖向面板，它的“高度”= 整屏，
  // 再写进 --topbar-h 会把内容顶下去一大段 —— 这种情况一律归零。
  if (window.innerWidth >= 900) {
    document.documentElement.style.setProperty("--topbar-h", "0px");
    return;
  }
  const h = Math.round(el.getBoundingClientRect().height);
  if (h > 0) document.documentElement.style.setProperty("--topbar-h", h + "px");
}

onMounted(() => {
  refresh();
  // 单章字数区间（2026-11-03）：流水线页现在也有直接入口，进页面就得有值 ——
  // 以前只在“设置”页签里读，用户根本没找到那个入口（“最高频最重要的流水线界面
  // 根本找不到入口，难道藏在什么奇怪的角落吗？”）。
  loadTargetWords();
  // 导出面板读盘（2026-10-26）：进页面就有内容，且切到导出页签时重扫一次
  // —— 阶段 7/8 刚跑完的产物**刷新即见**，不再需要"点过导出按钮"才记账。
  refreshExportState();
  watch(tab, (t) => { if (t === "export") refreshExportState(); });
  // 顶栏高度先同步一次：遮罩用它避让，晚一帧就会闪一下错位
  nextTick(syncTopbarHeight);
  window.addEventListener("resize", syncTopbarHeight);
  timer = setInterval(refresh, 2500);
  // 上次停在“Word 模板”页签时（localStorage 记住的），进来就把清单拉上，
  // 否则页面停在“读取中/空下拉”，得点一下别的再点回来才有数据
  if (settingsTab.value === "word") { loadWordTemplate(); loadWatermarkText(); }
  // 首屏拉一次待审数：沙盒产物是后台写入时自动登记的，不主动刷就看不见徽标
  refreshSandboxBadge();
  // 检查 updater 状态
  if (window.mofangAPI?.updaterStatus) {
    window.mofangAPI.updaterStatus().then((s) => {
      updaterDev.value = !!s?.dev;
      updaterInitialized.value = !!s?.initialized;
      if (updaterDev.value) {
        updateStatus.value = "开发模式（仅安装版支持自动更新）";
      } else if (!updaterInitialized.value) {
        // 便携版 / updater 初始化失败：别让用户以为“点了没反应”
        updateStatus.value = "本机未启用自动更新，请用“下载新版本”";
      } else {
        updateStatus.value = `当前 v${s?.version || "?"} · 可检查更新`;
      }
    }).catch(() => { updaterDev.value = false; });
  }
  // 退出确认
  setupExitGuard();
  // 键盘快捷键（UX-2）：Space/R/数字/?/Ctrl+K
  window.addEventListener("keydown", onGlobalKey);
  // 监听主进程推送的更新事件
  if (window.mofangAPI?.onUpdater) {
    updaterHandler = (data) => {
      if (data.type === "update-available") {
        updateStatus.value = `发现新版本 ${data.version}`;
      } else if (data.type === "download-progress") {
        updateProgress.value = data.percent;
        updateStatus.value = `下载中 ${data.percent.toFixed(1)}%`;
      } else if (data.type === "update-downloaded") {
        updateReady.value = true;
        updateStatus.value = `新版本已下载，可重启安装`;
      } else if (data.type === "no-update") {
        // 404 = 暂无发布，主进程已过滤掉冗长的 HTTP 响应体
        updateStatus.value = data.message || "暂无更新（当前已是最新版本）";
      } else if (data.type === "error") {
        updateStatus.value = "更新检查失败";
      }
    };
    updaterCleanup = window.mofangAPI.onUpdater(updaterHandler);
  }
  // 首启引导状态检测（监听 isColdStart 变化，state 加载完成后自动触发）
  watch(isColdStart, (v) => {
    if (v) {
      showGuide.value = !localStorage.getItem(GUIDE_KEY);
    } else {
      showGuide.value = false;
    }
  });
  // 免责声明首启强制确认（先于向导/引导/updater——合规确认优先于一切 UX）。
  // 2026-10-07：向导/引导/素材检查延后到**免责声明确认之后**执行，不叠层
  // （用户要求：新手检查放在免责声明之后）。
  const bootAfterDisclaimer = () => {
    // 首次检查是否需要显示初始化向导
    checkInitWizard();
    // 检查素材目录是否为空
    checkMaterialsEmpty();
    // 新手引导：没手动关闭过就展示（含非冷启动工作区的首启）——
    // 步骤与判据由 OnboardingGuide → /onboarding/status 自己取。
    if (!localStorage.getItem(GUIDE_KEY)) {
      showGuide.value = true;
    }
  };
  // 2026-11-18：先问服务端“这个工作区确认过许可协议没有”。
  // localStorage 只当显示缓存（换机器/清缓存不再影响判据，也不会被它冒充同意）。
  (async () => {
    const ok = await ensureLicense();
    if (ok === true) { bootAfterDisclaimer(); return; }
    if (ok === false) {
      openDisclaimer("first-run");
      pendingAfterDisclaimer = bootAfterDisclaimer;
      return;
    }
    // 服务不可达：这题问不到（不是“没同意”）→ 不弹协议，照常启动；
    // 各面板自己的 403 会说明白。宁可少弹一次，也不要拿服务故障冒充“未授权”。
    bootAfterDisclaimer();
  })();
});

/* ---------- 许可协议总闸（2026-11-18） ----------
   判据在服务端（scripts/utils/license.py）。localStorage 只当"显示用的缓存"，
   不再当"是否同意过"的答案 —— 旧版只有前端弹窗，后端从来不知道用户同意过，
   于是任何一条 HTTP/CLI 调用都能在不确认的情况下开始花钱
   （审计：docs/审计-AI调用入口与授权闸-20261118.md）。

   行为：
   · 启动先问 GET /license；acked=false / stale=true → 强制弹窗（不可关）；
   · 点“我已阅读并同意” → POST /license/ack（服务端落地）→ 成功后才写本地缓存；
   · 任何时候接口回 403 license_required → 重新拉起同一个弹窗（不重复叠层）。 */
const licenseChecked = ref(false);   // 仅在排障面板用：本轮是否问过服务端

async function ensureLicense() {
  licenseChecked.value = true;
  try {
    const r = await apiOnce("/license", "GET");
    const d = r.data || {};
    if (r.status === 200 && d.ok && d.acked) return true;
    return false;
  } catch (e) {
    // 本地服务暂时问不到：不放行也不吓人 —— 各面板自己会 403，界面不会静默工作。
    return null;
  }
}

function licenseBlocked() {
  if (disclaimerOpen.value && disclaimerMode.value === "first-run") return;  // 已在弹窗上
  pendingAfterDisclaimer = pendingAfterDisclaimer || null;
  openDisclaimer("first-run");
}

async function checkMaterialsEmpty() {
  // 提醒用户放置素材（仅首次）
  if (!state.value) return;
  const cfg = await api("/config/project");
  if (cfg.status !== 200 || !cfg.data.ok) return;
  const book = cfg.data.config?.book || {};
  if (book.name && book.name !== "示例书名（待填写）" && !book._materials_checked) {
    const r = await api("/materials/list");
    if (r.status === 200 && r.data.count === 0) {
      say("提示：materials/raw/ 暂无素材，放置素材后可运行流水线");
      // 标记已提醒，避免重复
      book._materials_checked = true;
    }
  }
}
onMounted(() => {
  // Agent 提问：进来先读一次，之后 20 秒轮询（不催，只是让 badge 能亮）
  loadAgentAsks();
  askTimer = setInterval(loadAgentAsks, 20000);
  document.addEventListener("click", onDocClickMore, true);
});

onUnmounted(() => {
  if (askTimer) clearInterval(askTimer);
  askTimer = null;
  clearInterval(timer);
  if (matScreenTimer) clearInterval(matScreenTimer);
  matScreenTimer = null;
  document.removeEventListener("click", onDocClickMore, true);
  window.removeEventListener("keydown", onGlobalKey);
  window.removeEventListener("resize", syncTopbarHeight);
  if (typeof updaterCleanup === 'function') updaterCleanup();
});
</script>

<template>
  <div class="bg-blobs" aria-hidden="true">
    <div class="blob blob-a"></div>
    <div class="blob blob-b"></div>
  </div>

  <header class="topbar" ref="topbarRef">
    <div class="brand">
      <!-- LOGO + 应用名 → 关于（版本/环境/数据位置/许可）；书名 → 项目页签 -->
      <button class="brand-btn" @click="openAbout" title="关于绒花墨坊：版本 / 运行环境 / 数据位置 / 开源许可">
        <!-- LOGO 是一张图（style.css 里的 .brand-mark 背景），不是文字：
             文字会被主题字色/字号连带改掉（2026-11-25 就变成过黑字）。 -->
        <span class="brand-mark" aria-hidden="true"></span>
        <span class="brand-name">绒花墨坊</span>
      </button>
      <button class="brand-sub-btn" @click="gotoProjectTab"
              title="当前项目 —— 点击进入项目管理（新建 / 归档 / 恢复）">
        {{ state ? state.book || "（未命名书）" : "未连接" }}
      </button>
      <UiButton
        v-if="!sidebarCollapsed"
        variant="default"
        track="tool"
        class="sidebar-toggle hidden h-[38px] w-[38px] px-[8px] min-[900px]:inline-flex"
        aria-label="折叠左侧栏"
        title="折叠左侧栏"
        :aria-expanded="true"
        @click="toggleSidebar"
      ><UiIcon name="panel-left" /></UiButton>
    </div>
    <!-- 导航（2026-12-02 重做：预设分组 + 组内自定义排序，作者问卷 S9 定案）
         **这一版与旧版的差别只在“渲染来源”**：旧版把 15 个按钮写死在模板里，
         现在由 `navLayout.js` 的 `navVisibleGroups` 驱动 —— 分组与顺序都可配，
         收起的项进“更多”。按钮文案、`active` 判定、`@click` 行为**一个都没改**，
         所以既有的 e2e 选择器（按文案 / `.tabs button` / `.tab-drawer`）全部照旧。

         三条必须保留的约束（改动前先看）：
         ① 组名保持“写作 / 审校 / 系统”，作者点名批评过“跑 / 料 / 改”这类缩写；
         ② “要你定的事”是**抽屉入口不是页签**，保留 `.tab-drawer` 标记（2026-11-21 P1-3）；
         ③ 徽标（reviewPending / askPending / pendingGates）挂法不变。 -->
    <!-- 折叠态：图标轨（参考小浣熊）：每个可见页签一个图标按钮，悬停/聚焦显示名称。 -->
    <nav v-if="sidebarCollapsed" class="side-rail" aria-label="折叠态导航">
      <div
        v-for="g in navVisibleGroups"
        :key="'rail-' + g.id"
        class="rail-group"
        role="group"
        :aria-label="g.label"
      >
        <UiButton
          v-for="it in g.items"
          :key="it.id"
          type="button"
          variant="ghost"
          track="tool"
          class="rail-item h-[40px] w-[40px] px-0"
          :class="(tab === it.id || (it.id === 'asks' && asksOpen)) ? 'rail-on' : ''"
          :aria-label="railLabel(it)"
          :aria-pressed="(tab === it.id || (it.id === 'asks' && asksOpen)) ? 'true' : 'false'"
          @mouseenter="railEnter($event, railLabel(it))"
          @mouseleave="railLeave"
          @focus="railEnter($event, railLabel(it))"
          @blur="railLeave"
          @click="railClick(it.id)"
        >
          <UiIcon :name="navIcon(it.id)" size="18" />
          <span v-if="railBadge(it) > 0" class="rail-dot" aria-hidden="true"></span>
        </UiButton>
      </div>
    </nav>
    <UiButton
      v-if="sidebarCollapsed"
      type="button"
      variant="default"
      track="tool"
      class="rail-item h-[40px] w-[40px] px-[8px]"
      aria-label="展开左侧栏"
      :aria-expanded="false"
      @mouseenter="railEnter($event, '展开左侧栏')"
      @mouseleave="railLeave"
      @focus="railEnter($event, '展开左侧栏')"
      @blur="railLeave"
      @click="toggleSidebar"
    ><UiIcon name="panel-left" size="18" /></UiButton>
    <nav class="tabs">
      <div
        v-for="g in navVisibleGroups"
        :key="g.id"
        class="tab-group"
        role="group"
        :aria-label="g.label"
        :title="g.label"
      >
        <span class="tab-group-title">{{ g.label }}</span>

        <button
          v-for="it in g.items"
          :key="it.id"
          :class="{ active: tab === it.id }"
          @click="switchTab(it.id)"
        >
          <template v-if="it.id === 'sandbox'">
            <span :title="reviewPending
              ? ('有 ' + reviewPending + ' 份改稿等你审（沙盒里的改稿 + 讨论提案）')
              : 'AI 改的稿会先到这里，你批了才写回'">{{ it.label }}</span>
            <span v-if="reviewPending" class="badge"
                  :title="'等你审的改稿：' + reviewPending + ' 份'">{{ reviewPending }}</span>
          </template>

          <template v-else-if="it.id === 'asks'">
            <span class="tab-drawer-inner"
                  :title="(askPending ? ('有 ' + askPending + ' 件事等你定；') : '')
                    + 'Agent 与检查结果要你作主的事（回答后 Agent 能读到）这个面板从右侧弹出，不换页'"
                  @click.stop="asksOpen = !asksOpen; loadAgentAsks()">{{ it.label }}</span>
            <span v-if="askPending" class="badge">{{ askPending }}</span>
          </template>

          <template v-else-if="it.id === 'inbox'">
            <span :title="pendingGates.length
              ? ('有 ' + pendingGates.length + ' 个审批门等你放行')
              : '跑完等你放行的阶段会出现在这里'">{{ it.label }}</span>
            <span v-if="pendingGates.length" class="badge"
                  :title="'等你放行的审批门：' + pendingGates.length + ' 个'">{{ pendingGates.length }}</span>
          </template>

          <template v-else>{{ it.label }}</template>
        </button>
      </div>

    </nav>
    <!-- 顶栏右侧的“下一步”（2026-11-11，作者要的方案 A）：原来是一条横贯全宽的紫色横幅，
         占一整行、还和 Agent 徽标说同一件事。收成这里一个按钮，完整说明进 title。 -->
    <div v-if="nextAction && !isRunning" class="next-inline">
      <!-- 全局“下一步”改成描边强调（2026-11-14）：它原来是实心紫，和页面内的主操作
           （审稿页的“运行审查”）抢同一个视觉焦点 —— 一屏两个紫按钮，用户不知道点哪个。 -->
      <button class="mini next-cta" :disabled="nextRunLocked"
              :title="(nextRunLocked ? AGENT_LOCK_HINT : (nextAction.hint || '')) + '｜' + nextAction.label"
              @click="runNextAction">▶ {{ nextAction.label }}</button>
    </div>
    <div class="topbar-tools">
    <div class="conn" :class="{ on: online }">{{ online ? "已连接" : "离线" }}</div>
    <!-- 执行方进度（2026-11-11，“过程可见”）：一眼看见“现在在做什么、停了多久”。
         超时只标黄并说明，不弹窗、不阻断 —— 离线跑批不该被拦。 -->
    <div v-if="activity && activity.current" class="activity-pill"
         :class="{ warn: activity.stale }" :title="activityTitle">
      <span class="ap-dot"></span>{{ activityText }}
    </div>
    <!-- 2026-11-08（0.9.1 验收第 1 条）：宽屏（≥900px）时这一整块不是顶栏，
         而是左侧竖栏的最底部。原来四个动作 + 连接态 + 徽标共用一个会折行的 flex，
         216px 宽里折成参差两行（作者原话：成品、补救等按钮挤在一起，弄个对称的四宫格也就算了）。
         这里把四个动作收进 .tools-grid：宽屏是 2×2 对称格，窄屏仍是横排。 -->
    <div class="tools-grid">
    <!-- 打开成品（2026-10-26，用户第 11 条：“连个打开成品的按钮都没有，还好有命令面板
         救了你”）。原来的入口埋在“流水线 → 产物速览”卡片底部，用户找不到。
         只在 output/ 里真有 docx 时出现 —— 没有成品就不给一个点了报错的按钮。 -->
    <!-- 2026-11-08：改成**常驻**（没有成品时禁用）。原来 v-if 藏起来，
         侧栏四宫格就只剩三格、右下空着 —— 作者要的是对称四宫格。
         保持“不可点”的原意：没有 docx 时按钮是禁用的，悬停说明什么时候才有。 -->
    <button class="mini" :disabled="!latestDocx" @click="openArtifact(latestDocx)"
            :title="latestDocx ? ('用系统默认程序打开最新 Word 成品：' + latestDocx)
                            : '还没有成品 —— 阶段 7 导出 Word 之后这里才能点'">📕 成品</button>
    <button class="mini" @click="runRemedy" title="一键补救：检测问题并给出修复建议">🩹 补救</button>
    <button class="mini" @click="openRunLog" title="运行日志（本机服务与流水线的输出尾部）—— 排障第一入口">📋 日志</button>
    <button class="mini global-refresh-btn" @click="globalRefresh" title="全局刷新（所有页签数据）">↻ 刷新</button>
    </div><!-- /tools-grid -->
    <div v-if="agentMode" class="agent-mode-badge" title="外部协作已开启：运行由外部驱动；要手动运行请到“设置 → 外部协作”关闭">外部驱动</div>
    <!-- 自任务模式徽标（2026-11-08）：与“外部驱动”同款中性药丸（2026-11-11 统一）——
         之前它是唯一一块橙黄实心，比徽标本身还抢眼。 -->
    <div v-if="selfEngine" class="agent-mode-badge" title="自任务引擎（engine: self）：不调用模型，只出任务书，所以 AI 类按钮不可用">自任务</div>
    </div>
  </header>

  <!-- 折叠态图标轨的悬停名称（像参考图的小浣熊：不用等系统 tooltip，立刻显示）。 -->
  <Teleport to="body">
    <div
      v-if="railTip"
      class="rail-tip"
      role="tooltip"
      :style="{ top: railTip.y + 'px', left: railTip.x + 'px' }"
    >{{ railTip.text }}</div>
  </Teleport>

  <!-- 自任务模式常驻说明（2026-11-08，0.9.1 验收第 9/13/16 条）：
       self 下“提精修 / 精修大纲 / 整章重写 / 运行审查 / 自动重写 / 语义审稿”必然不可用。
       旧行为是点下去才报一句“用不了”，作者点三四次以为软件坏了。先在这里说清楚。 -->
  <div v-if="selfEngine" class="self-mode-bar">
    <span class="smb-icon">◻</span>
    <span class="smb-text"><b>自任务模式：只出任务书，不调模型</b> —— 
      提精修 / 段落重写 / 运行审查 / 自动重写 / 语义审稿 这些要用模型的功能用不了；
      大纲精修与整章重写改成了“出任务书 → 写草稿 → 你采用才落盘”。
      任务书在 data/state/tasks/self/，交给外部执行方写、写完重跑即可。</span>
    <button class="mini" @click="switchTab('settings')" title="设置 → 引擎与模型：切回 dsh（由 DSH 调模型）">去切引擎</button>
  </div>

  <!-- 诊断（C 组“运行侧三态 → 诊断”的独立入口）：运行态 + 体检明细 + 补救建议 -->
  <div v-if="remedyOpen" class="drawer-mask" @click.self="remedyOpen = false">
    <div class="dialog diag-dlg">
      <h3 style="margin:0 0 10px;">🩺 诊断</h3>

      <!-- 运行态：现在到底在不在跑（比“状态卡上的 running”更可信） -->
      <div class="diag-block">
        <div class="diag-title">运行态</div>
        <div class="diag-row">
          <span class="pill" :class="remedyResult?.runner?.alive ? 'st-running'
                                     : (remedyResult?.runner?.stale ? 'st-failed' : 'st-done')">
            {{ remedyResult?.runner?.alive ? "在跑" : (remedyResult?.runner?.stale ? "失联残留" : "空闲") }}
          </span>
          <span class="meta diag-why">{{ remedyResult?.runner?.why || "没有运行记录" }}</span>
        </div>
        <div class="meta diag-facts">
          <span>引擎 {{ remedyResult?.facts?.engine || "?" }}</span>
          <span v-if="remedyResult?.facts?.dsh"
                :title="remedyResult.facts.dsh_detail || ''">DSH {{ remedyResult.facts.dsh }}</span>
          <span v-if="remedyResult?.runner?.pid">pid {{ remedyResult.runner.pid }}</span>
          <span v-if="remedyResult?.runner?.since">开始于 {{ remedyResult.runner.since }}</span>
          <span v-if="remedyResult?.runner?.stage != null">阶段 {{ remedyResult.runner.stage }}</span>
        </div>
      </div>

      <!-- 体检明细：通过项也列出来，用户才知道"查了什么" -->
      <div class="diag-block">
        <div class="diag-title">
          数据检查
          <span class="meta">
            {{ (remedyResult?.doctor?.items || []).filter((x) => x.ok).length }}
            / {{ (remedyResult?.doctor?.items || []).length }} 通过
          </span>
        </div>
        <div v-if="!(remedyResult?.doctor?.items || []).length" class="meta">
          没有检查项（可能还没跑过任何阶段）。
        </div>
        <div v-for="(it, i) in (remedyResult?.doctor?.items || [])" :key="i" class="diag-item">
          <span class="diag-mark" :class="{ ok: it.ok }">{{ it.ok ? "✓" : "✗" }}</span>
          <span class="diag-name">{{ it.name }}</span>
          <span class="meta diag-detail">{{ it.detail }}</span>
          <span v-if="!it.ok && (remedyResult?.doctor?.blocking || []).includes(it.name)"
                class="pill st-failed">阻塞</span>
        </div>
      </div>

      <!-- 问题 → 建议 -->
      <div class="diag-block">
        <div class="diag-title">补救建议</div>
        <div v-if="remedyResult && remedyResult.issues && remedyResult.issues.length === 0" class="meta">
          ✓ 未检测到问题，书档状态良好。
        </div>
        <div v-for="(r, i) in (remedyResult?.remedies || [])" :key="'r' + i" class="diag-remedy">
          <div style="display:flex; align-items:center; gap:8px;">
            <span :class="['pill', r.blocking ? 'st-failed' : 'st-warn']">{{ r.blocking ? "阻塞" : "提醒" }}</span>
            <b style="font-size:13px;">{{ r.issue }}</b>
          </div>
          <div class="meta" style="margin-top:4px;">{{ r.action }}</div>
          <code style="font-size: 12px; color: var(--accent);">{{ r.command }}</code>
        </div>
      </div>

      <div class="dialog-actions">
        <span class="spacer"></span>
        <button class="mini" @click="copyRemedy" title="把运行状态 + 检查明细 + 建议拼成一段纯文本复制（可直接贴给外部 Agent 或存档）">📋 复制全部</button>
        <button class="mini" @click="remedyOpen = false">关闭</button>
      </div>
    </div>
  </div>

  <!-- Agent 提问浮层（2026-10-31）：最小可用版 —— 问题 + 选项 + 自由回答 -->
  <div v-if="asksOpen" class="ask-panel">
    <div class="ask-head">
      <b>要你定的事</b>
      <span class="meta" v-if="askPending">{{ askPending }} 条待回答</span>
      <span class="meta" v-else>没有待回答的问题</span>
      <span class="spacer"></span>
      <button class="mini" @click="asksOpen = false">关闭</button>
    </div>
    <div v-for="q in agentAsks.items" :key="q.id" class="ask-item">
      <div class="ask-q">{{ q.question }}</div>
      <div class="ask-ctx" v-if="q.context">{{ q.context }}</div>
      <div class="ask-opts" v-if="q.options && q.options.length">
        <button v-for="(o, oi) in q.options" :key="optKey(o, oi)" class="mini"
                :class="{ primary: optValue(o) === q.default }"
                :title="optNote(o)"
                @click="answerAskValue(q, o)">
          {{ optLabel(o) }}<span v-if="optValue(o) === q.default" class="ask-def">（默认）</span>
        </button>
      </div>
      <div class="ask-row">
        <input v-model="askDraft[q.id]" class="ask-input"
               placeholder="或者自己写一句…（回车提交）"
               @keyup.enter="answerAsk(q, askDraft[q.id])" />
        <button class="mini primary" @click="answerAsk(q, askDraft[q.id])">回答</button>
      </div>
    </div>
    <div class="meta ask-foot">
      Agent 只能提问，不能替你回答 —— 这条通道的意义就是让它停下来问你。
    </div>
  </div>

  <!-- 施工权（2026-11-02，P5 · L-5）：谁在写这本书，界面自己说。
       原来两个 agent 同时用必炸 —— 锁只在 orchestrator 一处，写端点全裸写。 -->
  <div v-if="lockState.held" class="lockbar" :class="{ human: lockState.owner === 'human' }">
    <span>🔒 谁在改这本书：{{ lockState.text }}</span>
    <span class="meta" v-if="lockState.cmd">{{ lockState.cmd }}</span>
    <span class="spacer"></span>
    <button v-if="lockState.owner !== 'human'" class="mini" @click="takeOverLock"
            title="把改稿权拿过来；流水线会在下一章开始前停手，已写完的章保留">我来改（接管）</button>
    <button v-else class="mini primary" @click="releaseLock"
            title="释放后 AI 才能继续写">改完了，让 AI 继续</button>
  </div>

  <!-- 运行中插一句（2026-11-02，清单第 4 条）：只对下一章生效，用完即删。
       以前想改方向只能等它跑完、再重写已经写好的章。 -->
  <div v-if="interveneOpen || intervenePending" class="lockbar" style="border-color: var(--accent);">
    <span v-if="intervenePending && !interveneOpen" style="font-size: 13px;">
      待生效（下一章用掉）：{{ (intervenePending.instruction || "").slice(0, 60) }}
      <button class="mini" style="margin-left: 8px;" @click="interveneOpen = true">改</button>
    </span>
    <template v-else>
      <input v-model="interveneDraft"
             style="flex: 1; padding: 4px 8px; border-radius: 6px; border: 1px solid var(--border); background: var(--field); color: var(--ink); font-size: 13px;"
             placeholder="只对下一章生效，例如：这一章别写打斗，写两个人吃饭时的沉默"
             @keyup.enter="sendIntervene" />
      <button class="mini primary" @click="sendIntervene">登记</button>
      <button class="mini" @click="interveneOpen = false">取消</button>
    </template>
    <button class="mini" @click="toggleInterveneHistory"
            title="看插话记录：什么时候登记过什么、哪一章用掉的（用完即删，只有这里查得到）">
      {{ interveneHistOpen ? "收起记录" : "记录" }}
    </button>
  </div>

  <!-- 插话记录（2026-11-08）：只追加的流水，倒序；用完即删的指令也留痕 -->
  <div v-if="interveneHistOpen" class="lockbar" style="display: block; border-color: var(--border);">
    <div style="font-size: 13px; margin-bottom: 6px;">
      <b>插话记录</b><span class="meta">（最近 30 条；登记 / 被哪一章用掉）</span>
    </div>
    <div v-if="!interveneHist.length" class="meta">还没有记录。</div>
    <div v-for="(h, i) in interveneHist" :key="i" style="font-size: 13px; line-height: 1.7;">
      <span class="pill">{{ h.action === "used" ? "已用掉" : "登记" }}</span>
      <span class="meta">{{ h.at }}</span>
      <span style="margin-left: 6px;">{{ (h.instruction || "").slice(0, 80) }}</span>
    </div>
  </div>

  <!-- 运行进度条（全局） -->
  <div v-if="isRunning" class="runbar">
    <span class="run-dot"></span>
    <!-- 说人话：以前这里打的是 job_id + "运行中…"，用户原话“用户依旧不知道跑到哪一步”。
         现在给阶段名 + 第几章 / 已跑多久；job_id 挪到 title 里（排障时仍能拿到）。 -->
    <span :title="'job ' + (state.current_job || '')">{{ runningStageLabel || "任务执行中" }}</span>
    <span v-if="estimatedRemainingCost" class="run-cost">预计剩余 ¥{{ estimatedRemainingCost }}</span>
    <span class="spacer"></span>
    <button class="mini" @click="interveneOpen = !interveneOpen"
            title="运行中改方向：只对下一章生效，不改大纲、不重写已写的章">✎ 插一句</button>
    <button class="mini" :class="{ primary: finishChapterOn }" @click="toggleFinishChapter"
            :title="finishChapterOn
              ? '已登记：这一章写完后停手（点一下取消）'
              : '把手上的这一章写完再停 —— 那一章是完整的、已入稿；点运行从下一章继续'">
      {{ finishChapterOn ? "本章写完就停 · 已定" : "写完这章就停" }}
    </button>
    <button class="mini danger" @click="stopJob">停止</button>
    <!-- 单章重写只报“本章 %”，不拿全书进度冒充；没有真实进度就什么都不报 -->
    <span v-if="scopeChapterPct !== null" class="run-pct">本章 {{ scopeChapterPct }}%</span>
    <span v-else-if="hasStageFraction" class="run-pct">{{ progressPct }}%</span>
  </div>

  <!-- 实时流式输出面板 -->
  <div v-if="streamOpen" class="stream-panel">
    <div class="stream-head">
      <span class="run-dot" v-if="streamConnected"></span>
      <b>实时输出</b>
      <span v-if="streamJob" class="stream-job-id">{{ streamJob }}</span>
      <span class="spacer"></span>
      <span v-if="streamModel" class="pill st-done">{{ streamModel }}</span>
      <span v-if="streamCost > 0" class="stream-cost">{{ fmtYuan(streamCost) }}</span>
      <span v-if="streamStatus === 'running'" class="pill st-running">生成中</span>
      <span v-else-if="streamStatus === 'paused'" class="pill" style="background: var(--warn)">⏸ 已暂停显示（模型仍计费）</span>
      <span v-else-if="streamStatus === 'ok'" class="pill st-done">完成</span>
      <span v-else-if="streamStatus === 'stopped'" class="pill st-rej">已中断</span>
      <span v-else class="pill st-rej">{{ streamStatus }}</span>
      <button v-if="streamStatus === 'running'" class="mini" @click="pauseStream" title="暂停显示（模型不会停，仍计费）">⏸ 暂停显示</button>
      <button v-if="streamStatus === 'paused'" class="mini primary" @click="resumeStream" title="恢复显示">▶ 恢复显示</button>
      <button v-if="streamConnected" class="mini danger" @click="stopStream">中断</button>
      <button class="mini" @click="streamOpen = false; stopStream()">关闭</button>
    </div>
    <!-- 暂停只停显示，不停模型：这里不再放"改提示词"输入框（它原来没有发送方）。
         要改方向只有两条路：中断后重来，或在下次运行前改提示词。 -->
    <div v-if="streamStatus === 'paused'" style="padding: 12px; border-top: 1px solid var(--border); font-size: 13px; color: var(--muted); line-height: 1.7;">
      暂停的是<b>显示</b>，不是模型的笔：它还在生成、还在计费。<br>
      这一轮的提示词在开跑时就发出去了，此刻改它不影响这一轮。<br>
      要改方向 → 点“中断”（本章已写的字会丢）后重来，或在下次运行前改提示词。
    </div>
    <pre class="stream-body">{{ streamText || "等待输出…" }}</pre>
    <!-- hermes/agent 用 write_file 写正文：模型聊天里没有正文，文件尾部才是“写到哪里”。 -->
    <div v-if="streamFileText" class="stream-file">
      <div class="stream-file-head">
        本章正文（文件实时）<span class="meta">{{ streamFileInfo }}</span>
      </div>
      <pre class="stream-body">{{ streamFileText }}</pre>
    </div>
  </div>

  <main class="content">
    <!-- 预算暂停横幅 -->
    <div v-if="state?.budget?.paused" class="budget-banner">
      <span>⚠️ 已暂停：{{ state.budget.paused_message || "预算 / 单章 token 超限" }}</span>
      <span class="meta">本轮累计 {{ fmtTok(state.budget.tokens_used) }} token</span>
      <button class="mini primary" @click="openRestartDlg">恢复并继续</button>
      <button class="mini" @click="switchTab('cost')">查看详情</button>
    </div>

    <!-- 从收件箱跳转而来 → 一步返回 -->
    <div v-if="cameFromInbox && tab !== 'inbox'" class="backbar">
      <button class="mini" @click="backToInbox">← 返回收件箱</button>
      <span class="meta">从收件箱跳转而来；审批门（{{ pendingGates.length }} 项待处理）还在等着你</span>
    </div>


    <!-- 新手序列引导（I-1，2026-11-03）：判据在后端 /onboarding/status，
         界面只说“下一步点哪里”，并按 action 真跳页签 + 高亮目标控件。
         旧版五条并列文本已整块删除（新旧并存 = 用户不知道该看哪个）。 -->
    <OnboardingGuide v-if="tab === 'pipeline' && state && !disclaimerOpen"
                     :api="api" :visible="showGuide" :reload-key="guideReloadKey"
                     @dismiss="dismissGuide" @go="onboardingGo"
                     @help="openHelp" @agent="openAgentConnect" />


    <!-- 2026-11-24：这里原来常驻一条“Agent 模式 / 外部协作”横幅 + 可展开的权限清单。
         作者：“连那个横幅都可以永远不存在了，何必多此一举？” —— 开关与权限清单都在
         “设置 → 外部协作”里（同一件事只留一个入口），流水线页只留锁定事实：
         运行类按钮禁用时的 title 与顶栏“外部驱动”徽标会说明原因。 -->
    <!-- 自检卡（2026-11-24 → 2026-12-03 折叠）：作者原话“这本来就是一个几乎永远
         用不到的东西，却放在最顶上”。现在默认收起、沉到页尾，作为“高级检查”；
         结论仍由 /selftest/preflight 给，数据与入口一个都没少（见本页末尾）。 -->

    <!-- 流水线状态卡片：当前状态 + 下一步 + 实时进度 -->
    <section v-if="tab === 'pipeline' && state" class="card pipeline-status span-12">
      <div class="card-head">
        <h3>当前状态</h3>
        <span v-if="isRunning" class="pill st-running">运行中</span>
        <span v-else-if="pendingGates.length" class="pill st-gate">待审批 {{ pendingGates.length }}</span>
        <span v-else-if="allDone" class="pill st-done">全部完成</span>
        <button v-else-if="selftestBlocks" type="button" class="pill st-rej pill-btn"
                title="展开页尾的高级检查，看是哪几项、为什么拦路" @click="openAdvancedCheck">
          {{ selftestBlocks }} 项待处理 · 查看
        </button>
        <span v-else-if="selftestWarns" class="pill st-gate">{{ selftestWarns }} 项提醒</span>
        <span v-else class="pill st-pending">准备就绪</span>
      </div>
      <div class="ps-grid">
        <div class="ps-group">
          <div class="ps-item">
            <span class="ps-label">当前阶段</span>
            <span class="ps-value">{{ currentStageText }}</span>
            <span v-if="selftestBlocks" class="ps-sub">页尾“高级检查”里有 {{ selftestBlocks }} 项拦路</span>
            <span v-else-if="selftestWarns" class="ps-sub">{{ selftestWarns }} 项提醒，不拦路</span>
          </div>
          <div class="ps-item">
            <span class="ps-label">下一步</span>
            <span class="ps-value">{{ nextAction ? nextAction.label : '（已完成）' }}</span>
    <span class="ps-sub">{{ nextAction ? nextAction.hint : '八阶段都跑完了，可以出成品' }}</span>
          </div>
        </div>
        <div class="ps-group ps-group-num">
          <div class="ps-item">
            <span class="ps-label">预计消耗</span>
            <span class="ps-value">
              <!-- 2026-12-03：订阅引擎下金额恒 0（不是算错）。所以这一格改说 token ——
                   真正的计量单位；勾选过阶段就用 /estimate 的同源数字，没有就明说未估算。 -->
              <template v-if="quickEstLoading">预估中…</template>
              <template v-else-if="quickEstData">
                约 {{ fmtTokShort(quickEstData.totals.tokens_in + quickEstData.totals.tokens_out) }} token
              </template>
              <template v-else-if="estimatedRemainingCost && !subscriptionEngine">
                约 ¥{{ estimatedRemainingCost }}
                <span class="meta">（按已完成阶段均值估）</span>
              </template>
              <template v-else>未估算</template>
            </span>
            <span v-if="quickEstData && !quickEstLoading" class="ps-sub"
                  :title="'入 ' + fmtTok(quickEstData.totals.tokens_in) + ' / 出 ' + fmtTok(quickEstData.totals.tokens_out)">
              按 {{ quickStages.length }} 道估算
            </span>
            <span v-else class="ps-sub">勾选上方阶段后自动估算</span>
          </div>
          <div class="ps-item">
            <span class="ps-label">累计调用</span>
            <span class="ps-value">
              <template v-if="subscriptionEngine">{{ state.cost.calls }} 次</template>
              <template v-else>{{ fmtYuan(state.cost.spent_yuan) }} / {{ fmtYuan(state.cost.limit_yuan) }}</template>
            </span>
            <span v-if="!subscriptionEngine" class="ps-sub">本轮累计</span>
          </div>
          <!-- token 级熔断（订阅引擎下金额恒 0，真正的止烧闸门是 token）：不显示就等于让用户盲调阈值 -->
          <div class="ps-item" v-if="state.budget && state.budget.token_limit">
            <span class="ps-label">token 用量上限</span>
            <span class="ps-value" :class="{ 'bad-val': (state.budget.token_pct || 0) >= 70 }">
              <template v-if="!state.budget.token_limit.enabled">未启用</template>
              <template v-else>
                {{ fmtTok(state.budget.tokens_used) }} / {{ tokenLimitShort }}
                <span class="meta" v-if="state.budget.token_pct !== null">（{{ state.budget.token_pct }}%）</span>
              </template>
            </span>
            <span class="ps-sub">{{ subscriptionEngine ? "可手动设置，仅供参考" : "本 run 累计" }}</span>
          </div>
        </div>
      </div>
      <div v-if="isRunning" class="ps-progress">
        <div class="ps-progress-bar" :style="{ width: progressPercent + '%' }"></div>
        <span class="ps-progress-text" title="百分比 = 已完成阶段 + 正在写的那一章按段/字数折算；括号里是已完成的整阶段数">整本进度 {{ progressPercent }}%（已完成 {{ doneStages }}/{{ totalStages }} 个阶段；进行中的章节也计入）</span>
      </div>
      <div v-if="isRunning && runEtaText" class="ps-eta" title="按整轮已耗时间与当前进度线性推算，仅供参考；模型速度波动会让它偏大或偏小">
        {{ runEtaText }}（估算，仅供参考）
      </div>
      <div v-if="state.writing_session && state.writing_session.id" class="ps-eta"
           :title="'会话 id：' + state.writing_session.id + (state.writing_session.at ? '（最近更新 ' + fmtTime(state.writing_session.at) + '）' : '')">
        本卷会话 <b>{{ writingSessionShortId }}</b>
        · 已累计输入 {{ fmtTok(state.writing_session.tokens_in) }} / {{ fmtTok(state.writing_session.budget) }} token<span v-if="state.writing_session.pct != null">（{{ state.writing_session.pct }}%）</span>
        · 上次写到第 {{ state.writing_session.last_chapter }} 章
        · 换会话 {{ state.writing_session.rotations }} 次
        <span v-if="state.writing_session.relay_count"> · 接力包 {{ state.writing_session.relay_count }} 份</span>
        <span v-if="state.writing_session.pct != null && state.writing_session.pct >= 60" class="bad-val"> · 到 60% 自动换</span>
      </div>
    </section>

    <!-- 一键工作流（UX-1）：唯一的运行入口 —— 步骤条 + 下一步 + 选阶段预估 + 全自动 -->
    <section v-if="tab === 'pipeline' && state" class="card flow-strip span-12">
      <div class="card-head">
        <h3>一键工作流</h3>
        <span v-if="isRunning" class="pill st-running">运行中</span>
        <span class="spacer"></span>
        <!-- 2026-11-25 作者标注：“没地方刷新状态，没有刷新入口。”
             顶栏那个 ↻ 在窄窗/滚动到卡片时看不见 —— 本卡片自己带一个，
             和顶栏同一个动作（只重读状态，不重跑任何阶段）。 -->
        <UiButton  @click="globalRefresh"
                title="重新读一遍阶段状态 / 成本 / 徽标；不重跑任何阶段">↻ 刷新状态</UiButton>
        <!-- 2026-12-05：标题行原来并排 4 枚同权按钮（刷新状态 / Ctrl+K 命令面板 /
             插话记录 / ? 快捷键），作者列为“已知未改”。低频的三枚 + 页面顶端那个
             孤零零的“📖 重看引导”一起收进“更多 ▾”：标题行只留他点名要的“刷新状态”。
             功能一个不少 —— 这只是换入口，Ctrl+K / ? / 插话记录都还在菜单里。 -->
        <details ref="moreMenu" class="fq-auto-menu">
          <summary class="mini" title="命令面板 / 插话记录 / 快捷键 / 重看引导">更多 ▾</summary>
          <div class="fq-menu">
            <button type="button" class="fq-menu-item" @click="moreMenuPick('palette')">
              <b>Ctrl+K 命令面板</b>
              <span>搜索所有操作；键盘 Ctrl+K 亦然</span>
            </button>
            <button type="button" class="fq-menu-item" @click="moreMenuPick('intervene')">
              <b>{{ interveneHistOpen ? "收起插话记录" : "插话记录" }}</b>
              <span>什么时候登记过什么、哪一章用掉的（用完即删，只有这里查得到）</span>
            </button>
            <button type="button" class="fq-menu-item" @click="moreMenuPick('help')">
              <b>? 快捷键</b>
              <span>Ctrl+K / ? / 数字键各管什么</span>
            </button>
            <button v-if="!showGuide" type="button" class="fq-menu-item" @click="moreMenuPick('guide')">
              <b>📖 重看引导</b>
              <span>重新走一遍上手引导（已关掉时才在这里）</span>
            </button>
          </div>
        </details>
      </div>

      <!-- 阶段条只读（2026-12-03 B′）：状态就是状态，不再兼任选择。
           要选运行哪几道，用下面“选择阶段”的弹层；两者不共用同一枚胶囊。 -->
      <div class="flow-steps" aria-label="阶段进度">
        <template v-for="(s, i) in stageList" :key="s.stage">
          <span class="flow-step"
                :class="{ done: s.status === 'done', cur: nextAction && nextAction.stage === s.stage, bad: s.status === 'failed' || s.status === 'rejected', skip: s.skipped }"
                :title="(s.rejected ? '打回原因：' + s.rejected : STAGE_NAMES[s.stage]) + '（' + statusBadge(s.status) + '）'">
            <span class="fs-no">{{ s.status === 'done' ? '✓' : s.stage }}</span>
            <span class="fs-name">{{ STAGE_NAMES[s.stage] }}</span>
          </span>
          <span v-if="i < stageList.length - 1" class="fs-arrow">›</span>
        </template>
      </div>

      <div class="flow-next">
        <div class="fq-next-main">
          <span class="meta">下一步</span>
      <b>{{ nextAction ? nextAction.label : '（八阶段已完成，可生成成品或导出）' }}</b>
          <span class="meta" v-if="nextAction && nextAction.hint">· {{ nextAction.hint }}</span>
        </div>
        <span class="spacer"></span>
        <UiButton variant="primary"  :disabled="isRunning || !nextAction || nextRunLocked"
                data-ob="flow-run"
                :title="nextRunLocked ? AGENT_LOCK_HINT : ''" @click="runNextAction">
          ⏎ 执行下一步
        </UiButton>
        <!-- 2026-11-24：把“自动跑”和“其它动作”用一条细竖线隔开 ——
             一行 5 个按钮时，光靠 mini 的大小分不出哪一簇是“怎么跑”、哪一簇是“别的”。 -->
        <span class="fq-div"></span>
        <!-- 2026-12-03 第三版（作者：“依然丑，等于没修”）：
             两个自动跑按钮 + 一行说明，怎么排都是“按钮在上、文字在下”。
             改成一个下拉：平时只占一枚按钮，两个模式的差别写在菜单项里。 -->
        <details ref="autoMenu" class="fq-auto-menu">
          <summary class="mini" :class="{ 'fq-menu-idle': isRunning || agentRunLocked }">自动跑 ▾</summary>
          <div class="fq-menu">
            <button type="button" class="fq-menu-item" :disabled="isRunning || agentRunLocked"
                    @click="pickAutoRun(false)">
              <b>全自动</b>
              <span>从第一个未完成阶段跑到审批门就停，不显示过程</span>
            </button>
            <button type="button" class="fq-menu-item" :disabled="isRunning || agentRunLocked"
                    @click="pickAutoRun(true)">
              <b>流式全自动</b>
              <span>同上，边跑边显示，可随时暂停</span>
            </button>
          </div>
        </details>
        <UiButton :disabled="isRunning || agentRunLocked" @click="runPublish"
                :title="agentRunLocked ? AGENT_LOCK_HINT : '生成最终 Word 全书'">📄 Word 成品</UiButton>
        <UiButton @click="openSettingEdit" title="暂停流水线并编辑设定集（不影响已完成章节）">✏️ 中途改设定</UiButton>
      </div>

      <!-- 2026-12-31：外部协作开启时运行按钮被锁，把“为什么锁 + 去哪关”摆到明面上，
           不再只靠 hover title / 侧栏徽标（0130 新装首启实走）。 -->
      <div v-if="agentRunLocked" class="budget-banner" role="status">
        <span>外部协作已开启：运行由外部驱动，下面的运行按钮暂时锁着。</span>
        <button class="mini primary" @click="openAgentConnect">去“设置 → 外部协作”关闭</button>
      </div>

      <!-- 单章字数（2026-11-03，作者第 10 条）：最高频的流水线界面必须有入口。
           以前只有“设置 → 预算与止烧 → 单章字数”，作者原话“最高频最重要的流水线
           界面根本找不到入口，难道藏在什么奇怪的角落吗？”——他要一章不少于 8000 字。 -->
      <div class="flow-words">
        <span class="meta">每章字数</span>
        <input class="words-num" type="number" min="500" max="20000" step="100"
               v-model.number="targetWords.form.low" :disabled="targetWords.busy || !targetWords.available"
               title="单章字数下限：写完不到这个数会被判不合格并自动打回扩写" />
        <span class="meta">–</span>
        <input class="words-num" type="number" min="500" max="30000" step="100"
               v-model.number="targetWords.form.high" :disabled="targetWords.busy || !targetWords.available"
               title="单章字数上限：超过会被压回来" />
        <span class="meta">个汉字</span>
        <UiButton  :disabled="targetWords.busy || targetWords.loading || !targetWords.available"
                @click="saveTargetWords"
                title="保存后，下一次写作与校验立即按新标准（总量仍由章数控制）">保存</UiButton>
        <UiButton v-if="!targetWords.available && !targetWords.loading" @click="loadTargetWords"
                title="重新读取单章字数区间">重试</UiButton>
        <span v-if="targetWords.msg" class="meta words-msg"
              :class="{ bad: !targetWords.ok }">{{ targetWords.msg }}</span>
        <span class="spacer"></span>
        <!-- 2026-12-05：口径从“字数”改成“汉字数” —— 判定只数汉字（utils/word_count.py），
             写“字”会让作者按含标点理解，目标比判定天生高四分之一。 -->
        <span class="meta">例如：需要一章不少于 8000 个汉字（只数汉字，标点不算），将下限设为 8000。</span>
      </div>

      <div class="flow-quick">
        <div class="fq-head">
          <span class="fq-title">灵活运行</span>
          <span class="fq-tip">要跑不连续的几道（例如只跑 3 和 5），点“选择阶段”勾；只跑一段就直接用上面的“执行下一步”</span>
          <span class="spacer"></span>
          <button type="button" class="mini" :class="{ on: stagePickOpen }"
                  @click="stagePickOpen = !stagePickOpen">
            {{ stagePickOpen ? "收起选择" : "选择阶段" }}
          </button>
        </div>

        <div v-if="stagePickOpen" class="stage-picker">
          <div class="sp-grid">
            <label v-for="s in stageList" :key="'sp' + s.stage" class="sp-item"
                   :class="{ on: quickStages.includes(s.stage) }">
              <input type="checkbox" :checked="quickStages.includes(s.stage)"
                     @change="toggleQuickStage(s.stage)" />
              <span class="sp-no">{{ s.stage }}</span>
              <span class="sp-name">{{ STAGE_NAMES[s.stage] }}</span>
              <span class="sp-state" :class="'sp-' + s.status">{{ statusBadge(s.status) }}</span>
            </label>
          </div>
          <div class="sp-foot">
            <label class="sp-range">
              从第
              <select v-model.number="rangeFrom" @change="pickFrom(rangeFrom)">
                <option v-for="n in stageList" :key="'r' + n.stage" :value="n.stage">{{ n.stage }}</option>
              </select>
              阶段往后全选
            </label>
            <span class="sp-count">已选 {{ quickStages.length }} 道</span>
            <span class="spacer"></span>
            <button type="button" class="mini" @click="quickStages = []">清空</button>
            <button type="button" class="mini" @click="stagePickOpen = false">收起</button>
          </div>
        </div>

        <div class="fq-row fq-tools">
          <span class="flow-est" :class="{ warn: quickEstData?.budget?.exceeds }">
            <template v-if="!quickStages.length">未选择阶段</template>
            <template v-else-if="quickEstLoading">预估中…</template>
            <template v-else-if="quickEstData">
              已选 {{ quickStages.length }} 道 · 预计 {{ fmtTok(quickEstData.totals.tokens_in) }} 入 / {{ fmtTok(quickEstData.totals.tokens_out) }} 出
              <span v-if="!subscriptionEngine"> · {{ fmtYuan(quickEstData.totals.cost_yuan) }}</span>
              <span v-if="quickEstData.budget?.exceeds">⚠ 跑完将超预算</span>
            </template>
            <template v-else-if="quickEstError">预估不可用（仍可运行）：{{ quickEstError }}</template>
            <template v-else>未选择阶段</template>
          </span>
          <span class="spacer"></span>
          <span class="fq-combo">
            <select v-model="comboPick" class="model-select combo-sel"
                    @change="applyCombo" title="常用工序组合：选中即回填勾选">
              <option value="">组合…</option>
              <option v-for="c in stageCombos" :key="c.name" :value="c.name">
                {{ c.name }}（{{ c.stages.join(",") }}）
              </option>
            </select>
            <input v-model="comboName" class="combo-name" placeholder="组合名"
                   title="给当前这组勾选取个名字，下次一键回填"
                   @keyup.enter="saveCombo" />
            <UiButton :disabled="!quickStages.length" @click="saveCombo"
                    title="把当前勾选存为组合（存在本机浏览器里）">存组合</UiButton>
            <UiButton :disabled="!comboPick" @click="removeCombo"
                    title="删除所选组合">删除</UiButton>
          </span>
          <UiButton :disabled="isRunning || !quickStages.length" @click="loadQuickEstimate">重估</UiButton>
          <button class="mini fq-run" :disabled="isRunning || !quickStages.length || agentRunLocked"
                  :title="agentRunLocked ? AGENT_LOCK_HINT : '只跑勾选的阶段；不改变上面的“下一步”判定'"
                  @click="runQuickStage">▶ 运行所选</button>
        </div>
      </div>
    </section>

    <!-- 流水线（2026-11-29 F3）：两栏从"1.25fr 1fr 硬编码"改成 12 栏栅格。
         为什么改：`.grid-2` 的 1.25:1 是拍脑袋的比例，和页面上其它 52 处
         grid-template-columns 之间没有任何共同刻度。现在用 span-7 : span-5
         （7:5 = 1.4，落在统一的 12 栏刻度上；以后要调比例只改 span 数字，
         不再发明像素值）。外层 span-12 表示它占满页面栅格整行。 -->
    <section v-if="tab === 'pipeline' && state" class="span-12 grid12" data-f3="pipeline">
      <div class="card span-7">
        <h3>八阶段流水线</h3>
        <div class="progress"><div class="progress-in" :style="{ width: progressPct + '%' }"></div></div>
        <div v-for="s in stageList" :key="s.stage" class="stage-row">
          <div class="stage-info">
            <span class="stage-no" :class="{ lit: s.status === 'done', run: s.status === 'running' }">{{ s.stage }}</span>
            <span class="stage-name">{{ s.name }}</span>
            <span class="pill" :class="'st-' + s.status">{{ statusBadge(s.status) }}</span>
            <!-- 2026-10-27：进程被杀/重启后 progress.json 仍留 running，界面会一直
                 “运行中” + 一个不动的百分比（用户就是因此以为卡死）。GUI 内存里
                 没有任务时明说这是残留状态，并给出唯一正确动作（运行 = 断点续跑）。 -->
            <!-- 运行态真相（F02，2026-11-03）：不再只靠"GUI 内存里有没有 job"猜 ——
                 后端按记录里的 pid 判活（命令行起的 run 也能判对），s.stale 就是结论。 -->
            <span v-if="s.status === 'running' && (s.stale || !isRunning)" class="pill st-rej"
                  :title="s.stale_why || 'GUI 没有后台任务在跑。若你是在命令行跑流水线，请忽略；否则这是上次异常中断留下的状态 —— 点“运行”续跑（已完成章节不会重写），或“打回”重来。'">状态残留</span>
            <span v-if="s.status === 'done' && !s.approved && isGate(s.stage)" class="pill st-gate">待审批</span>
            <!-- 阶段 3 这类无门阶段跑完就直说“没有审批动作”，别让它看起来像漏了一步
                 （2026-11-05 试跑第 20 条：用户以为 AI 说“阶段 3 没有审批门”是个 bug）。 -->
            <span v-if="s.status === 'done' && !isGate(s.stage)" class="pill st-nogate"
                  :title="'本阶段不设审批门：跑完直接进下一阶段。审批门只有阶段 ' + gateListText + '（哪些阶段设门写在配置文件里，出厂默认阶段 2、4、6）'">
              无需审批
            </span>
            <!-- 2026-11-03（作者拍板）：按章范围跑完 = 部分完成，绝不是"完成"。
                 点"运行"就按剩余章续写（断点续跑，不重写已完成的章）。 -->
            <span v-if="s.status === 'partial'" class="pill st-gate"
                  :title="s.chapters_left && s.chapters_left.length ? ('还有第 ' + s.chapters_left.join('、') + ' 章没写。把剩下的章号填进范围再跑即可续写。') : '按章范围跑完，整本还没齐'">
              还有 {{ (s.chapters_left || []).length || '?' }} 章没写
            </span>
            <span v-if="s.skipped" class="pill st-skip" title="人工跳过，没有生成文件">已跳过</span>
            <span v-if="s.rejected" class="pill st-rej" :title="s.rejected">打回: {{ s.rejected.slice(0, 12) }}</span>
            <span v-if="s.needs_rewrite && s.needs_rewrite.length" class="pill st-rej"
                  :title="'未达质量线的章节：' + s.needs_rewrite.join('、')">
              待重写 {{ s.needs_rewrite.length }} 章
            </span>
            <!-- 2026-11-02（清单第 5 条）：字数是确定性判据，不达标不许显示“完成”。
                 以前这类章全判 ok（自评 8~9 分），用户看到的是“完成”。 -->
            <span v-if="countKeys(s.invalid)" class="pill st-rej"
                  :title="whyTitle(s.invalid, 'invalid')">
              不合格 {{ countKeys(s.invalid) }} 章
            </span>
            <!-- F17（2026-11-03）：判"不达标"之后必须有下一步 —— 只标红不给动作，
                 用户只能自己猜该点哪儿。三个动作都走既有端点，不新增后端。 -->
            <span v-if="countKeys(s.invalid)" class="fix-invalid">
              <UiButton  @click.stop="fixInvalid('expand', s.invalid)"
                      title="按目标字数补长并修正不合格项（会花 token）">去补长</UiButton>
              <UiButton  @click.stop="fixInvalid('rewrite', s.invalid)"
                      title="整章重写；旧稿会自动留底（可找回）">重写这章</UiButton>
              <UiButton  @click.stop="fixInvalid('accept', s.invalid)"
                      title="看着能接受就记下判断，别再重复报">接受不达标</UiButton>
            </span>
            <!-- 清单第 7 条：字数被下游压掉超过 10% 必须看得见（实测 7184 → 2474） -->
            <span v-if="countKeys(s.shrink)" class="pill st-rej"
                  :title="shrinkTitle(s.shrink)">
              字数缩水 {{ countKeys(s.shrink) }} 章
            </span>
            <!-- 清单第 3 条：停止时留下的半截已经存成残稿，别让人以为白写了 -->
            <!-- 段群进度进账（2026-11-03）：加强模式逐群落盘，拼装前这些字在盘上、
                 却不在任何界面里 —— 用户以为"这章没写"。 -->
            <span v-if="countKeys(s.parts)" class="pill st-gate" :title="partsTitle(s.parts)">
              {{ countKeys(s.parts) }} 章分段已写、尚未拼成整章
            </span>
            <span v-if="countKeys(s.partial)" class="pill st-gate"
                  :title="whyTitle(s.partial, 'partial')">
              有 {{ countKeys(s.partial) }} 段残稿
            </span>
            <!-- 输入量偏大（2026-11-29）：发请求前就量出来的“这一章为什么特别贵”。
                 放在这里而不是日志里 —— 作者不看日志，只看这一行。
                 措辞不用 token/中位数，见 inputWarnTitle 的注释。 -->
            <span v-if="countKeys(s.input_warn)" class="pill st-rej"
                  :title="inputWarnTitle(s.input_warn)">
              有 {{ countKeys(s.input_warn) }} 章发送内容偏大
            </span>
            <!-- 2026-10-27：进行中阶段把“第几群 / 本群多少字”摆在行内。
                 只给百分比时，用户无法判断 99% 是快完了还是卡死了。 -->
            <span v-if="stageDetail(s)" class="stage-sub">{{ stageDetail(s) }}</span>
            <button class="mini ghost stage-caret" @click="toggleStageOpen(s)"
                    :title="isStageOpen(s) ? '收起这一阶段的按钮（状态行保留）' : '展开这一阶段的运行 / 打回 / 跳过'">
              {{ isStageOpen(s) ? "收起" : "展开" }}
            </button>
          </div>
          <!-- 章范围（2026-11-02 清单第 1 条；2026-11-03 作者反馈重做）：只对阶段 4 显示。
               原样是挤在按钮行里的一个 78px 输入框，placeholder 写着“只写 1-3” ——
               作者原话：“文案‘只写1-3’极具误导性且部分情况下点击文本框无法输入”。
               两处都改：① 单独占一行、给足宽度（挤在 5 个按钮中间时点击落不到输入框上）；
               ② 文案说清“留空 = 全部”，不再把示例当说明。 -->
          <div v-if="s.stage === 4 && isStageOpen(s)" class="scope-row">
            <span class="meta">章范围</span>
            <input v-model="chapterScopeDraft" class="scope-input"
                   placeholder="留空 = 全部未完成章"
                   title="可选：只写这几章（1-3 / 1,3 / 1-3,7）。留空 = 按断点把没写完的全写完。" />
            <span class="meta">填了就只有这几章会写（例：1-3）；留空 = 全部未完成章</span>
          </div>
          <div v-if="isStageOpen(s)" class="stage-actions">
            <UiButton  :disabled="isRunning || agentRunLocked" :title="agentRunLocked ? AGENT_LOCK_HINT : (s.stage === 4 && chapterScopeDraft ? '只写 ' + chapterScopeDraft : '')" @click="runStage(s.stage, chapterScopeDraft)">运行</UiButton>
            <UiButton  :disabled="isRunning" @click="runStageStream(s.stage)" title="实时流式输出，可随时中断">流式运行</UiButton>
            <UiButton v-if="agentMode && STAGE_TASK_INFO[s.stage] && models.engine !== 'dsh'"  @click="copyStagePrompt(s.stage)" title="复制“执行本阶段”的任务简报给外部 Agent（项目根 + 命令 + 要生成的文件 + 退出码）。复制是只读操作，运行中也可用。阶段 7/8 是确定性步骤、无提示词模板，但同样可以复制任务。">复制任务</UiButton>
            <UiButton v-if="s.status === 'done' && !s.approved && isGate(s.stage)"  @click="approve(s.stage, false, false)" title="只确认这一阶段，不自动往下跑（主流程在“审批收件箱”里：确认放行并继续）">确认</UiButton>
            <button v-else-if="s.approved && isGate(s.stage)" class="mini" @click="approve(s.stage, true)">撤销</button>
            <!-- 2026-10-11 #9 收口：stage1 陪跑闸是合法审批点，后端 /reject 本就收 1-7，
                 这里不再用 >=2 把 stage1 的打回入口挡在门外 -->
            <UiButton v-if="s.status !== 'pending'" variant="danger-ghost"  :disabled="isRunning" @click="openReject(s.stage)">打回</UiButton>
            <!-- 2026-11-08（0.9.1 验收第 6 条）：作者问“我想跳过某些阶段，软件里有没有入口”。
                 原先只有**失败/打回之后**的恢复区才有“跳过此阶段”，正常待办的阶段找不到入口。
                 这里给待办阶段补一个显式入口，仍走同一套确认框（勾选护栏 + 事后回报缺了哪些产物）。 -->
            <UiButton v-if="s.status === 'pending'"  :disabled="isRunning"
                    title="跳过这一阶段：只标记“完成 + 已审批”，不会生成任何文件；下游缺什么就没什么（确认框会先列出这一跳会缺哪些东西）"
                    @click="openSkipDlg(s.stage)">跳过</UiButton>
          </div>
          <!-- 错误恢复一级入口（UX-3）：失败/被打回/跳过的恢复动作直接摆在卡片上 -->
          <div v-if="s.status === 'failed' || s.status === 'rejected' || s.skipped || (s.needs_rewrite && s.needs_rewrite.length)"
               class="stage-recovery">
            <span v-if="s.status === 'failed'" class="rec-msg" :title="s.error || ''">
              ⚠ 阶段 {{ s.stage }} 执行失败<span v-if="s.error">：{{ shortErr(s.error) }}</span><span v-else-if="lastJob?.result">（最近一次：{{ lastJob.result }}）</span>
            </span>
            <span v-else-if="s.status === 'rejected'" class="rec-msg">↩ 已被打回：{{ s.rejected }}</span>
            <span v-if="s.skipped" class="rec-msg">⏭ 已人工跳过{{ s.skip_reason ? "：" + s.skip_reason : "，未生成产物" }}</span>
            <span v-if="s.needs_rewrite && s.needs_rewrite.length" class="rec-msg">
              ✍ 第 {{ s.needs_rewrite.join('、') }} 章未达质量线
            </span>
            <span class="spacer"></span>
            <UiButton variant="primary"  :disabled="isRunning || agentRunLocked" :title="agentRunLocked ? AGENT_LOCK_HINT : ''" @click="retryStage(s.stage)">重试</UiButton>
            <UiButton  :disabled="isRunning" @click="openSkipDlg(s.stage)">跳过此阶段</UiButton>
            <UiButton  :disabled="isRunning" @click="openReject(s.stage)">回退（清下游）</UiButton>
            <!-- 2026-11-25：失败行里也要有刷新 —— 作者在这一行找不到“再看一眼状态”的入口，
                 只能去顶栏找。动作与顶栏 ↻ 完全相同。 -->
            <UiButton  @click="globalRefresh"
                    title="重新读一遍阶段状态（不会重跑任何阶段）">↻ 刷新状态</UiButton>
            <UiButton  @click="openRunLog">查看日志</UiButton>
            <UiButton v-if="s.needs_rewrite && s.needs_rewrite.length"  @click="switchTab('review')">去批量精修</UiButton>
          </div>
        </div>
      </div>

      <div class="card span-5">
        <h3>生成的文件</h3>
        <div v-for="a in artifacts" :key="a.key || a.path" class="art-row">
          <span class="art-label">{{ a.label }}</span>
          <span class="art-path">{{ a.path }}</span>
          <span class="spacer"></span>
          <!-- 尚未产出就直说，别给能点的死按钮（2026-11-03 第 7 条 → 2026-11-04 第 20 条
               再提：判据统一由后端按盘上事实上报 `exists`，前端不再自己猜） -->
          <span v-if="!a.exists" class="art-miss">尚未产出</span>
          <template v-else>
            <UiButton  @click="preview(a.path)">预览</UiButton>
            <UiButton  @click="openArtifact(a.path)">打开</UiButton>
          </template>
        </div>
        <!-- 2026-12-03：预算/调用笔数已在上面“当前状态”卡里说过一次，
             这里再来一遍就是同一句话印两处 —— 删掉，不重复。 -->
      </div>
    </section>

    <!-- 高级检查（自检卡，2026-12-03 折叠并沉底）：
         作者原话“那本来就是一个几乎永远用不到的东西，却放在最顶上”。
         默认收起，只有跑不动、怀疑环境时才展开；结论（能不能跑 / 试写一章 / 收据）
         一样不少，只是不再挡在每天要看的流水线前面。 -->
    <details v-if="tab === 'pipeline' && state" ref="advCheck"
             class="card selftest-card span-12 advanced-check" data-ob="selftest">
      <summary class="ac-head">
        <span class="ac-caret">▸</span>
        <h3>高级检查 · 试跑章节</h3>
        <span v-if="selftest.pre && selftest.pre.can_run" class="pill st-done">可以跑</span>
        <span v-else-if="selftestBlocks" class="pill st-rej">{{ selftestBlocks }} 项阻塞</span>
        <span v-else-if="selftestWarns" class="pill st-gate">{{ selftestWarns }} 项提醒</span>
        <span class="ac-note">阶段 1–3 跑完后，可在这里用 1 次真实调用试写一章，验证这条路能不能出正文；正常跑全书不需要这一步。</span>
      </summary>
      <div class="ac-body">
        <div class="ac-tools">
          <UiButton  :disabled="selftest.loading || isRunning" @click="loadSelftest">
            {{ selftest.loading ? "体检中…" : "重新体检" }}
          </UiButton>
        </div>
        <div v-if="selftest.error" class="empty st-empty-bad">{{ selftest.error }}</div>
        <div v-else-if="!selftest.pre" class="empty">体检中…</div>
        <template v-else>
          <div class="st-list">
            <div v-for="it in selftestIssues" :key="'i' + it.key" class="st-row"
                 :class="'lv-' + (it.level === 'block' ? 'block' : 'warn')">
              <span class="st-dot" :class="it.level === 'block' ? 'bad' : 'warn'"></span>
              <span class="st-label">{{ it.label }}</span>
              <span class="st-detail">{{ it.detail }}</span>
              <span class="st-tag">{{ it.level === 'block' ? '必须解决' : '建议处理' }}</span>
            </div>
            <button v-if="selftestReady.length" type="button" class="st-ok-line"
                    :title="showReady ? '收起已就绪项' : '展开已就绪项'"
                    @click="showReady = !showReady">
              <span class="st-dot ok"></span>
              环境就绪 {{ selftestReady.length }} 项
              <span class="st-ok-names">{{ selftestReadyNames }}</span>
              <span class="st-ok-toggle">{{ showReady ? "收起" : "展开" }}</span>
            </button>
            <template v-if="showReady">
              <div v-for="it in selftestReady" :key="'r' + it.key" class="st-row st-row-ok">
                <span class="st-dot ok"></span>
                <span class="st-label">{{ it.label }}</span>
                <span class="st-detail">{{ it.detail }}</span>
              </div>
            </template>
          </div>
          <div class="st-act">
            <button class="mini fq-run" :disabled="isRunning || !selftest.pre.can_run"
                    @click="runSelftestChapter">
              {{ selftest.running ? "试写中…" : "试写一章（1 次调用）" }}
            </button>
            <span class="meta">{{ selftest.pre.hint }}</span>
          </div>
          <div v-if="selftest.note" class="meta" style="margin-top: 6px;">{{ selftest.note }}</div>
          <div v-if="selftest.receipt" class="st-receipt" :class="'lv-' + (selftest.receipt.verdict.level || 'none')">
            <div class="st-verdict">{{ selftest.receipt.verdict.text }}</div>
            <div class="meta" v-if="selftest.receipt.file && selftest.receipt.file.hanzi">
              正文 {{ selftest.receipt.file.path }} · {{ selftest.receipt.file.title }} ·
              {{ fmtTok(selftest.receipt.file.hanzi) }} 汉字
            </div>
            <div class="meta" v-if="selftest.receipt.run">
              DSH 调用 {{ selftest.receipt.dsh_calls }} 次<template
                v-if="selftest.receipt.duration_sec"> · 耗时 {{ Math.floor(selftest.receipt.duration_sec / 60) }} 分 {{ selftest.receipt.duration_sec % 60 }} 秒</template>
            </div>
          </div>
        </template>
      </div>
    </details>

    <!-- 章节 -->
    <section v-if="tab === 'chapters'" class="card">
      <div class="card-head">
        <h3>章节文件（原稿 → 检查稿 → 润色稿）</h3>
        <!-- 审阅台（2026-10-26，用户第 2 条）：左章列表 / 中正文编辑 / 右大纲+七维，
             把“适合审阅、精修、讨论的形态”放进同一屏。列表视图保持原样。 -->
        <!-- 2026-11-21（问题表 P1-4）：原来这里并排两个按钮“审阅台 / 打开审阅台”，
             做的是同一件事，只差“从第几章开始”。合成一个：进审阅台就接着上次那一章，
             想从第一章开始就点列表里第 1 章的“审阅”。 -->
        <UiButton  :variant="(chapterView !== 'desk') ? 'primary' : 'default'"
                title="三栏审阅台：章列表 + 正文编辑/批注 + 本章大纲与七维评审（七个角度的检查）"
                @click="toggleChapterView">
          {{ chapterView === "desk" ? "回到列表" : "打开审阅台" }}
        </UiButton>
        <UiButton  @click="loadChapters">重新探测</UiButton>
        <UiButton  @click="loadChapterQuality" title="刷新质量评分">质量</UiButton>
      </div>

      <ChapterDesk v-if="chapterView === 'desk'" :api="api" :chapters="chapters" :self-engine="selfEngine"
                   :epoch="chapterEpoch"
                   :quality="chapterQuality" :initial-chapter="deskChapter" @say="say" />
      <template v-else>
      <!-- 多写几版再挑（B2，2026-11-06）：低分章重写时生成 3 个候选，
           这里三栏并排看分数与扣分理由，也可改用另一版。 -->
      <CandidatesPanel :api="api" :chapters="chapters" @say="say" />
      <!-- 这一章的体检（R1/R2/R5，2026-11-16）：节级字数 + 四个文风数 + 这一轮达标没有。
           节级表必须在界面上，而不是只在日志里（OB37 施工回执 §六 R1 的验收判据）。 -->
      <ChapterMetrics :api="api" :chapter="deskChapter" />
      <!-- 判定报告（P0，0.7.17）：整本一页 → 单章详情 → 合格标准。
           放在章节页签顶部（产品定义 04 §2.1：不新增顶层页签）。 -->
      <JudgePanel @say="say" @archived="onBookArchived" @goto-paragraph="gotoParagraph"
                  @open-discuss="openDefectDiscuss" />
      <!-- 讨论（2026-11-03 讨论构件）：讨论的结论会进写作提示词；定稿晚于正文 →
           该章判待重写。产品定义 04 §2.1：不新增顶层页签，挂在章节页签里。
           2026-11-16（C16）：章号不再写死 1 —— 跟着审阅台最近打开的那一章走，
           `focus` 由判定缺陷卡的"就这条开讨论"驱动。 -->
      <DiscussThreadPanel :api="api" :chapters="chapters" :default-chapter="deskChapter"
                          :focus="discussFocus" @say="say" />
      <!-- 条目讨论（2026-11-05，试跑第 16 条）：素材卡 / 设定条目上点“讨论”打开这里。
           与章节讨论是两套状态机（章节结论进提示词，条目结论只落 state、由作者写回设定集）。 -->
      <EntryDiscuss v-if="edTarget" ref="edRef" :api="api" :kind="edTarget.kind"
                    :name="edTarget.name" :kind-label="edTarget.label"
                    @say="say" @close="edTarget = null" />
      <!-- 活二 Word 导入：外部稿 → 当作"已写好的章节"。两段式：预检（不落盘）→ 确认 -->
      <details class="import-box" :open="!!importPath || !!importPreview || !!importResult">
        <summary>导入 Word 稿（外部稿件 → raw / checked / refined）</summary>
        <div class="import-row">
          <input v-model="importPath" class="import-path"
                 placeholder="把 .docx 的完整路径粘在这里（或点“浏览…”挑文件）"
                 @keyup.enter="previewDocxImport" />
          <UiButton  @click="pickImportDocx" title="用系统对话框挑文件">浏览…</UiButton>
          <select v-model="importTier" class="model-select" title="落位档 = 起点：导入到哪一层，就从哪道工序开始用">
            <option value="raw">原稿（从“逻辑检查”这步开始就能用）</option>
            <option value="checked">检查稿（从“润色”这步开始就能用）</option>
            <option value="refined">润色稿（可以直接出成品）</option>
          </select>
          <label class="import-opt"><input type="checkbox" v-model="importSingle" /> 整本当一章</label>
          <input v-model="importSplitBy" class="import-split"
                 placeholder="自定义分隔正则（可空，如 ^第.{1,6}幕）" />
          <label class="import-opt" title="目标层已有同名章节时才用得上；覆盖前会先打 before-import 快照">
            <input type="checkbox" v-model="importOverwrite" /> 允许覆盖同名章节
          </label>
          <UiButton  :disabled="docxBusy || !importPath.trim()" @click="previewDocxImport">预检（只看清单，不写入文件）</UiButton>
          <UiButton variant="primary"  :disabled="docxBusy || !importPreview" @click="confirmDocxImport">确认导入</UiButton>
        </div>
        <div v-if="importPreview" class="import-preview">
          <div class="meta">
            切分模式：{{ importPreview.pattern }} · 共 {{ importPreview.chapter_count }} 章 /
            {{ importPreview.total_chars }} 字（确认前一个文件都不会写）
          </div>
          <div v-if="importPreview.punct_check" class="import-punct"
               :class="importPreview.punct_check.state">
            <span class="import-punct-dot"></span>
            <span>标点字体体检：{{ importPreview.punct_check.text }}</span>
          </div>
          <pre class="import-list">{{ (importPreview.preview || []).join("\n") }}</pre>
          <div v-for="s in [].concat(importPreview.suggestions || [], importPreview.suggestion ? [importPreview.suggestion] : [])"
               :key="s" class="import-sugg">{{ s }}</div>
        </div>
        <div v-if="importResult" class="import-result" :class="{ bad: !importResult.ok }">
          <div>{{ importResult.ok
                ? ("导入成功：" + importResult.wrote + " 章 → data/chapters/" + importResult.tier + "/")
                : ("未完成：" + importResult.error) }}</div>
          <div v-if="importResult.snapshot_id" class="meta">
            回退点：{{ importResult.snapshot_id }}（python scripts/snapshot.py --restore {{ importResult.snapshot_id }} --yes）
          </div>
          <div v-if="importResult.doctor && importResult.doctor.note" class="meta">体检：{{ importResult.doctor.note }}</div>
          <div v-for="w in (importResult.warnings || [])" :key="w" class="meta">提示：{{ w }}</div>
        </div>
      </details>
      <!-- 成书提炼（0.7.13，集成自 SP-1024）：写完的书 → 正典四表。两段式：预演 → 后台跑 → 合并预览 -->
      <details class="import-box" :open="!!extractPath || !!extractPreview || !!extractStatus">
        <summary>成书提炼（从一本写完的书里抽出：角色 / 设定 / 时间线 / 伏笔 / 病灶词）</summary>
        <div class="import-row">
          <input v-model="extractPath" class="import-path"
                 placeholder="把书稿 .txt 的完整路径粘在这里（或点“浏览…”挑文件）" />
          <UiButton  @click="pickExtractBook" title="用系统对话框挑文件">浏览…</UiButton>
          <input v-model="extractName" class="import-split" placeholder="目录名（可空，默认文件名）" />
          <UiButton  :disabled="extractBusy || !extractPath.trim()" @click="previewExtractBook">预演（不调模型）</UiButton>
          <UiButton variant="primary"  :disabled="extractBusy || !extractPreview || !extractPreview.ok || !!extractCamp"
                  @click="startExtractBook">开始提炼</UiButton>
        </div>
        <div v-if="extractPreview" class="import-preview">
          <div class="meta">
            共 {{ extractPreview.chapter_count }} 章 / {{ extractPreview.total_chars }} 字 ·
            预计 {{ extractPreview.est_calls }} 次模型调用 · 预演没有写任何文件
          </div>
          <div v-if="extractPreview.hint" class="import-sugg">{{ extractPreview.hint }}</div>
        </div>
        <div v-if="extractStatus" class="import-result" :class="{ bad: extractStatus.bad }">
          <div>{{ extractStatus.text }}</div>
          <div class="meta">{{ extractStatus.detail }}</div>
        </div>
        <div v-if="extractCamp" class="import-row">
          <UiButton  @click="previewExtractMerge">合并预览（不写入文件）</UiButton>
          <UiButton v-if="extractMerge && !extractMerge.written" variant="primary"  @click="confirmExtractMerge">
            确认并进设定集
          </UiButton>
        </div>
        <div v-if="extractMerge" class="import-preview">
          <div class="meta">
            新角色 {{ (extractMerge.added_characters || []).length }} ·
            新设定 {{ (extractMerge.added_world || []).length }} ·
            新伏笔 {{ (extractMerge.added_fragments || []).length }} ·
            新时间线 {{ extractMerge.added_timeline }} ·
            {{ extractMerge.written ? "已写入（写前已备份）" : "还没写" }}
          </div>
          <pre class="import-list">{{ (extractMerge.added_characters || []).join("、") || "（没有新角色）" }}</pre>
          <!-- 同名冲突（2026-11-18）：默认一条都不动。同一个人在两本书里身份不同是
               创作判断，系统只把差异摊开，勾了才覆盖；锁定设定勾了也不覆盖。 -->
          <div v-if="(extractMerge.conflicts || []).length" class="import-sugg">
            <b>同名冲突 {{ extractMerge.conflicts.length }} 条</b>（不勾 = 保留设定集里原来那份，
            只增不改）：勾了的会覆盖内容，但保留原有编号与“锁定”状态。
            <div v-for="c in extractMerge.conflicts" :key="c.key" class="meta" style="margin-top: 6px;">
              <label :class="{ disabled: c.locked }">
                <input type="checkbox" :value="c.key" v-model="mergeTake" :disabled="c.locked" />
                <b>{{ c.name }}</b> · {{ c.note }}
              </label>
              <div style="padding-left: 20px;">
                <span v-for="(f, i) in (c.fields || [])" :key="i">
                  {{ f.field }}：{{ f.existing }} → <b>{{ f.incoming }}</b><span v-if="i < c.fields.length - 1">；</span>
                </span>
              </div>
            </div>
          </div>
          <div v-else-if="extractMerge.written === false" class="meta">
            没有同名冲突：这次全是新增，原有条目一条都不动。
          </div>
        </div>
      </details>
      <!-- P3: 一致性账本（跨章事实：死亡/物品/时间锚）—— 放在质量趋势之前，
           因为"第 3 章出现了第 2 章死的人"比"这章评分低"严重得多 -->
      <ConsistencyPanel />
      <!-- 一致性检查（2026-12-22）：字面规则（重复句 / 名字变体 / 角色断线 /
           伏笔原文回验 / 出场分布）。只读、不调模型；与上面的账本互补，不重复 -->
      <ConsistencyLintPanel @say="say" />
      <!-- 七维评审账本（2026-10-20）：七维分数 + 原文举证；未举证的维度不计分 -->
      <ReviewLedgerPanel />
      <!-- P2: 质量趋势图（外边距由组件自己的 mb-3.5 给，不再用 .qt-wrap 包一层） -->
      <QualityTrend :chapters="Object.keys(chapterQuality).map(n => ({n: +n, quality: chapterQuality[n]}))"
                    :threshold="chapterThreshold"
                    @gotoReview="switchTab('review')" @gotoRefine="switchTab('review')" />
      <div v-if="!chaptersLoaded" class="empty">点击“重新探测”加载章节文件</div>
      <div v-for="c in chapters" :key="c.n" class="chap-row">
        <span class="stage-no lit">{{ c.n }}</span>
        <span class="chap-name">第 {{ c.n }} 章</span>
        <span v-if="chapterQuality[c.n] != null" class="pill" :class="qualityClass(chapterQuality[c.n])">
          {{ chapterQuality[c.n] }}/10
        </span>
        <span v-else-if="c.files.raw" class="pill st-pending">未评分</span>
        <span class="spacer"></span>
        <!-- 编辑（2026-10-26，用户第 1 条）：此前只有只读预览，改一个字都要开外部编辑器 -->
        <UiButton  :variant="(!(c.files.raw || c.files.checked || c.files.refined)) ? 'ghost' : 'default'"
                title="就地编辑 / 段落批改（自带编辑器，写前自动备份）"
                @click="openEditor(c.n)">编辑</UiButton>
        <UiButton  title="在这一章打开三栏审阅台：左章列表 / 中正文 / 右大纲与评审"
                @click="openDesk(c.n)">审阅</UiButton>
        <!-- 自任务草稿（2026-11-08）：外部写完不一定合格 —— 判据过没过在这里一眼看到，
             采用才换正式稿，放弃则一个字不动。 -->
        <template v-if="selfDrafts[c.n]">
          <span class="pill" :class="selfDrafts[c.n].ok ? 'st-gate' : ''"
                :title="selfDrafts[c.n].ok ? '草稿已通过检查，可以采用' : ('草稿还不合格：' + (selfDrafts[c.n].reasons || []).join('；'))">
            草稿 {{ selfDrafts[c.n].words || 0 }} 字{{ selfDrafts[c.n].ok ? "" : "（未过）" }}</span>
          <UiButton variant="primary"  :disabled="!selfDrafts[c.n].ok" @click="applySelfDraft(c.n)"
                  title="用这份草稿替换正式稿（旧稿先备份到 rewrite_backup）">采用草稿</UiButton>
          <UiButton  @click="dropSelfDraft(c.n)" title="丢掉草稿，正式稿一个字不动">放弃</UiButton>
        </template>
        <!-- 重写本章：走阶段 4 重写整章（会花 token）。旧稿先备份到 rewrite_backup/
             ⚠️ 只换正文（2026-11-04 澄清文案）：检查稿/润色稿仍是旧的 —— 要连下游一起换用“重跑”。 -->
        <!-- 2026-11-08（0.9.1 验收第 13/16 条）：self 下这条必然失败 —— 直接禁用并说清原因，
             不再让作者点一次才被告知“用不了”。 -->
        <UiButton  :disabled="rewriting === c.n || isRunning || agentRunLocked"
                :title="selfEngine ? '自任务模式：出一份重写任务书给外部执行方，写完回来点“采用草稿”（正式稿在你采纳前不动）' : (agentRunLocked ? AGENT_LOCK_HINT : (isRunning ? '流水线正在跑，等它结束再重写' : '只重写正文（走阶段 4；旧稿先备份；检查稿/润色稿不动）'))"
                @click="rewriteChapter(c.n)">
          {{ rewriting === c.n ? "重写中…" : "重写" }}
        </UiButton>
        <!-- 重跑本章（2026-11-04，task-20261104-002）：正文/检查/润色按范围一起重算，
             别的章一个字节不动。影响面先列出来再确认（不靠用户猜）。 -->
        <UiButton  :disabled="isRunning || agentRunLocked || selfEngine"
                :title="selfEngine ? SELF_ENGINE_HINT : (agentRunLocked ? AGENT_LOCK_HINT : (isRunning ? '流水线正在跑，等它结束再重跑' : '重跑本章：正文/检查/润色按范围重算，别的章不动（会花 token）'))"
                @click="openRerunDialog(c.n)">重跑…</UiButton>
        <!-- 外部 Agent 的入口：复制**任务简报**（说清调哪个工具/端点、产物在哪、禁止直接写文件）。
             Agent 模式下 GUI 的运行类按钮会锁，但这份简报仍可复制（只读操作）。 -->
        <UiButton v-if="agentMode"  @click="copyRewriteBrief(c.n)"
                title="复制给外部 Agent 的重写任务简报（含 MCP 工具 / HTTP 端点 / 禁止项）">复制重写任务</UiButton>
        <UiButton  :variant="(!c.files.raw) ? 'ghost' : 'default'" @click="openDoc('第' + c.n + '章 原稿', c.files.raw)">原稿</UiButton>
        <UiButton  :variant="(!c.files.checked) ? 'ghost' : 'default'" @click="openDoc('第' + c.n + '章 检查稿', c.files.checked)">检查稿</UiButton>
        <UiButton  :variant="(!c.files.refined) ? 'ghost' : 'default'" @click="openDoc('第' + c.n + '章 润色稿', c.files.refined)">润色稿</UiButton>
        <UiButton  :variant="(!(c.files.raw && c.files.refined)) ? 'ghost' : 'default'" @click="openDiff('第' + c.n + '章 润色对比', c.files.raw, c.files.refined)">对比</UiButton>
        <UiButton  @click="openHistory(c.n)">历史</UiButton>
      </div>

      <!-- 残稿（2026-10-20）：截断的正文一直隔离在盘上，但人看不见 -->
      <TruncatedPanel @say="say" />
      <!-- 伏笔台账（2026-10-20）：从章大纲“悬念钩子”抽取，零额外 token -->
      <ForeshadowPanel @say="say" />
      <!-- 伏笔账本（2026-12-23，12-13 报告卡 2）：证据锚定 / 状态切换 / 作废 / 超期 -->
      <ForeshadowLedgerPanel @say="say" />
      <!-- 章后记录（2026-12-22，12-13 报告卡 3）：作者确认的事件 / 章报告 / 状态变化 -->
      <ChapterRecordsPanel ref="chapterRecordsRef" :chapters="chapters"
                           :initial-chapter="deskChapter" @say="say" />
      <!-- 开卷前体检（2026-12-22，12-13 报告卡 6）：只读；只列出有问题的参与实体 -->
      <VolumeHealthPanel />
      <!-- 世界规则卡（2026-12-22，12-13 报告卡 7）：草稿待作者确认，确认后才进写作上下文 -->
      <WorldRuleCardsPanel @say="say" />
      <!-- 分层状态卡（2026-12-23，第十二批接线）：规划卡 / 分卷状态卡 / 章段映射 -->
      <LayeredCardsPanel :chapters="chapters" @say="say" />
      <!-- 章后检查（2026-12-23，第十三批接线）：固定版本四类只读检查；结果只供阅读 -->
      <ChapterCheckPanel :chapters="chapters" @say="say" @carry="carryToChapterRecords" />
      <!-- 交接稿（2026-10-20，v0.10）：换模型/换会话的可携带形态 -->
      <HandoffPanel @say="say" />
      </template>

      <!-- 章节编辑器（2026-10-26）：就地编辑 + 段落批改，写前自动备份。
           放在 template 外 —— 列表视图与审阅台都要能随时打开它。 -->
      <ChapterEditor v-if="editorN" :self-engine="selfEngine" :api="api" :n="editorN"
                     :epoch="chapterEpoch"
                     @say="say" @close="editorN = null" @saved="onChapterSaved" />
    </section>

    <!-- 大纲（结构化视图 / 节点精修 / 版本对比 / 多方案） -->
    <section v-if="tab === 'outline'">
      <OutlineView ref="outlineRef" :api="api" :is-busy="isRunning" :book-name="state ? state.book : ''"
                   @say="say" @structure-loaded="onStructureLoaded"
                   @open-refine="refineOpen = true" />
      <!-- 规划四态（2026-11-04，M9）：AI 提案停在构想，采用/丢弃/写进正文是作者动作 -->
      <PlanBoardPanel @say="say" />
      <!-- 指南针（2026-10-21，roadmap 7.3）：全书终局锚点 -->
      <CompassPanel @say="say" />
      <!-- 情节图（2026-11-02，视频 v0.5 对标②）：按卷收起 / 选中只看相关 / 导成图片 -->
      <!-- 卡片式情节画布（2026-11-03，对标催更姬 02-planning 截图）：按卷分组、
           卡片点开即讨论；讨论中的主题以小黄条列出（点击跳到该章）。 -->
      <PlotBoard :api="api" />
      <PlotGraph :api="api" @say="say" />
    </section>

    <!-- 写作讨论（书级，2026-12-02 · 作者问卷 S1 定案为独立页签）
         与“章节”里的章级讨论不是一回事：这里讨论“写什么”，发生在开写之前，
         没有章、没有正文，常常连素材都没有。后端按方案 D 走 BookContext。 -->
    <section v-if="tab === 'discuss_book'">
      <DiscussBookPanel :api="api" @say="say" />
    </section>

    <!-- 审稿 -->
    <section v-if="tab === 'review'">
      <!-- 主工作区先上：审查报告 + 三块零花费检查。它才是这一页每天要用的东西。
           前面原本是两张“配置/空态”面板（阶段 5 裁定、判定基准集），首屏全是它们，
           真正要干活的地方被挤到第二屏 —— 2026-11-14 调序。 -->
      <ReviewConsole :self-engine="selfEngine" @goto-refine="switchToRefine" />

      <!-- 改稿前后对比（2026-12-06）：作者手工改完稿，最想知道的是“我改的这些说明了什么”。 -->
      <RewriteAuditPanel :api="api" />

      <div class="block-title">
        前置设置与裁定
        <span class="meta">（平时不用动：模型改稿逐条裁定、判定基准集）</span>
      </div>
      <Stage5DiffPanel @say="say" />
      <BenchmarkPanel @say="say" />
    </section>

    <!-- 精修（段落级定点重写 + 字段级定向改写） -->
    <section v-if="tab === 'refine'">
      <FieldRefinePanel />
      <div class="refine-sep"></div>
      <ParagraphRefinePanel :focus="refineFocus" :self-engine="selfEngine" />
    </section>

    <!-- 审核（沙盒产物审核队列：通过/驳回只改状态，不写文件、不碰 vault） -->
    <section v-if="tab === 'sandbox'">
      <!-- 成品回写（2026-12-27）：入口在改稿审核页顶部，三步向导（清单 → 放行 → 三栏审稿） -->
      <WritebackPanel :api="api" @say="say" />
      <DiscussionQueue ref="discussionRef" :api="api" @say="say" @stats="onDiscussionStats" />
      <SandboxQueue ref="sandboxRef" :api="api"
                    @say="say" @stats="onSandboxStats" />
    </section>

    <!-- 校对（stage 5.5） -->
    <section v-if="tab === 'proofread'">
      <ProofreadPanel @say="say" />
    </section>

    <!-- 文风分析 + 章节节奏 -->
    <section v-if="tab === 'style'">
      <!-- 作品写作约束（M12）：每本书一份，有内容才注入 stage4/stage6 -->
      <WritingRulesPanel :api="api" @say="say" />
      <!-- 写作手法：作者自己导入的写法（2026-11-19），按阶段绑定，确认才注入 -->
      <SkillsPanel :api="api" @say="say" />
      <StylePanel @say="say" />
    </section>

    <!-- Story Bible（B1） -->
    <!-- 设定库条（2026-12-06）：设定页顶部先说清“这本书绑的是哪个库”，
         再给“换库”与“从库同步（合并）”。库是长期资产、书只是消费者 ——
         换书/新建书不用重新导设定。 -->
    <section v-if="tab === 'story'" data-f="story-vault">
      <SettingVaultBar :api="api" :setting-dirty="settingDirty" @say="say"
                       @merged="loadSetting(true)"
                       @manage-vaults="gotoVaultManagement" />
    </section>

    <section v-if="tab === 'story' && settingData" class="card">
      <div class="card-head">
        <h3>设定集（角色 / 地点 / 伏笔都在这里）</h3>
        <span v-if="settingDirty" class="pill st-gate">已修改</span>
        <span v-if="settingExternalChange" class="pill st-warn">盘上已变</span>
        <span class="spacer"></span>
        <UiButton  @click="refreshSetting">刷新</UiButton>
        <UiButton variant="primary"  :disabled="!settingDirty" @click="saveSetting">保存</UiButton>
      </div>

      <div class="tabs-sub">
        <button :class="{ on: settingTab === 'characters' }" @click="openSettingTab('characters')">
          角色 ({{ countItems('characters') }})
        </button>
        <button :class="{ on: settingTab === 'world' }" @click="openSettingTab('world')">
          世界观 ({{ countItems('world') }})
        </button>
        <button :class="{ on: settingTab === 'concepts' }" @click="openSettingTab('concepts')">
          概念 ({{ countItems('concepts') }})
        </button>
        <button :class="{ on: settingTab === 'timeline' }" @click="openSettingTab('timeline')">
          时间线 ({{ countItems('timeline') }})
        </button>
        <button :class="{ on: settingTab === 'relation' }" @click="openSettingTab('relation')">
          关系图
        </button>
      </div>

      <div v-if="settingTab === 'relation'" style="margin-top: 12px;">
        <div v-if="graphHint" class="meta" style="margin-bottom: 8px;">{{ graphHint }}</div>
        <RoleGraph
          :setting="settingData"
          :appearances="appearances"
          :alias="aliasMap"
          :api="api"
          :setting-stamp="settingStamp"
          :setting-dirty="settingDirty"
          :book-chapters="graphBook.chapters"
          :book-title="graphBook.name"
          @refresh="refreshAppearances"
          @setting-changed="onGraphSettingChanged"
        />
      </div>

      <div v-else style="margin-top: 12px;">
        <div class="card-head">
          <h4>{{ { characters: '角色', world: '世界观', plot_fragments: '情节碎片', timeline: '时间线' }[settingTab] }}</h4>
          <span class="spacer"></span>
          <UiButton  @click="addSettingItem(settingTab)">+ 新增条目</UiButton>
        </div>

        <div v-if="!settingItems(settingTab).length" class="empty">暂无条目</div>
        <div v-for="(item, idx) in settingItems(settingTab)" :key="idx" class="setting-row" @click="openSettingEditor(settingTab, idx)">
          <div class="setting-row-name">{{ item.name || '未命名' }}
            <!-- 世界观 tab 是多分组拼接（locations/items/factions/…），不标分组
                 会让人以为它们是同一批东西，也无法判断自己在改哪一类 -->
            <span v-if="settingTab === 'world' && item._group" class="pill"
                  style="margin-left: 6px; font-weight: 400;">{{ worldGroupLabel(item._group) }}</span>
          </div>
          <!-- 回落到 role / snippet（2026-10-20）：stage1 归并写的是 role、vault 导入带 snippet，
               只有 description 是"第三种名字"。只认 description 会让整列显示"（无描述）"，
               看起来像设定集是空的（实测截图如此）。 -->
          <div class="setting-row-summary">
            {{ (item.description || item.detail || item.experience || item.role || item.snippet || '').slice(0, 60) || '（无描述）' }}
          </div>
          <span class="spacer"></span>
          <!-- 讨论（2026-11-05，试跑第 16 条）：想改这条设定时先商量，结论能写回状态 -->
          <UiButton  @click.stop="openEntryDiscuss(settingTab, item.name || '未命名',
                    { characters: '角色', world: '世界观', concepts: '概念', timeline: '时间线' }[settingTab] || settingTab)"
                  title="对这条开讨论：结论先单独存着，定稿后可写回设定集">讨论</UiButton>
          <UiButton variant="danger-ghost"  @click.stop="removeSettingItem(settingTab, idx)">删除</UiButton>
        </div>
      </div>
    </section>

    <!-- 设定库闭环（2026-10-20）：素材冲突三态拍板（采纳/否决/待定）。
         端点早就有，GUI 一直缺 —— 没它等于"机器裁不了的分歧永远悬着"。 -->
    <section v-if="tab === 'story'">
      <!-- 设定查询（2026-12-06）：作者问“灯枢堂的移动战舰叫什么、有没有记载交付日期”，
           原来只能得到编出来的答案。这里只回原文里写没写过，带章/行/原句。 -->
      <AskBookPanel :api="api" />
      <!-- 正文专名对账（2026-12-06）：正文自己冒出来的名字要当场看见，
           否则“写着写着和既往设定冲突”就永远只能事后靠人翻。 -->
      <EntityDriftPanel :api="api" />
      <!-- 设定引用核对（M10，2026-11-04）：改完章之后，哪些设定条目该复查 -->
      <SettingStalePanel :api="api" @say="say" />
      <SettingClosurePanel @say="say" />
      <!-- 设定版本（2026-11-02，视频③对标）：两版对照 + 一键恢复 -->
      <SettingVersionsPanel :api="api" @say="say" />
      <!-- 两人同场互动约束（C 组，2026-11-03）：关系不只在图上，还要能落成写法 -->
      <InteractionPanel :api="api" @say="say" />
    </section>

    <!-- 提炼整理（2026-12-05 问卷 Q6=C）：独立页签，名字叫“提炼整理”。
         语义按作者原话：全书完成之后才做 —— 中间态不稳定，整理出来的东西会白费。
         2026-12-06：说明与操作并进面板本身（原来是两张首尾相接的卡片 + 一大片空白），
         布局由 VaultOrganizePanel 内部的 12 栏栅格负责。 -->
    <section v-if="tab === 'refine_organize'">
      <VaultOrganizePanel @say="say" />
    </section>

    <div v-if="settingEditor.open" class="drawer-mask" @click.self="settingEditor.open = false">
      <div class="drawer" style="width: min(640px, 90vw);">
        <div class="drawer-head">
          <b>{{ settingEditor.item?.name || '编辑条目' }}</b>
          <span class="spacer"></span>
          <UiButton  @click="closeSettingEditor()">关闭</UiButton>
        </div>
        <div style="padding: 16px; max-height: 70vh; overflow-y: auto;">
          <label>名称 *</label>
          <input v-model="settingEditor.item.name" class="text-input" style="width: 100%; margin-bottom: 12px;" placeholder="条目名称" @input="settingDirty = true" />

          <template v-if="settingEditor.key === 'characters'">
            <label>身份 / 职业</label>
            <input v-model="settingEditor.item.role" class="text-input" style="width: 100%; margin-bottom: 12px;" placeholder="如：青石站巡道工（主角线索人物）" @input="settingDirty = true" />
            <label>类型</label>
            <input v-model="settingEditor.item.type" class="text-input" style="width: 100%; margin-bottom: 12px;" placeholder="如：主角 / 反派 / 配角" @input="settingDirty = true" />
            <label style="display: flex; gap: 6px; align-items: center; margin-bottom: 12px;">
              <input type="checkbox" v-model="settingEditor.item.locked" @change="settingDirty = true" />
              <span>locked（不可违逆）</span>
            </label>
            <label>性格要点（每行一条）</label>
            <textarea v-model="settingEditor.item._traitsInput" class="prompt-text" style="width: 100%; min-height: 96px; margin-bottom: 12px;" placeholder="每行一条，如：&#10;不多问也不多答&#10;认刻度不认人" @input="settingDirty = true"></textarea>
            <label>经历 / 背景</label>
            <textarea v-model="settingEditor.item.experience" class="prompt-text" style="width: 100%; min-height: 120px; margin-bottom: 12px;" placeholder="年龄、经历、能力、习惯…" @input="settingDirty = true"></textarea>
            <label>关系（每行：目标 | 类型 | 备注）</label>
            <textarea v-model="settingEditor.item._relationsInput" class="prompt-text" style="width: 100%; min-height: 88px; margin-bottom: 12px;" placeholder="如：&#10;韩拙 | 上下级 | 知道他有事瞒我&#10;林小满 | 同盟 | 因同一件旧事站到一边" @input="settingDirty = true"></textarea>
            <!-- 时期（2026-11-12，第 8 条）：不写 = 不分期，行为与以前完全一致 -->
            <label>时期（可选：这条设定只在哪一时期成立）</label>
            <input v-model="settingEditor.item.period" data-field="period" class="text-input" style="width: 100%; margin-bottom: 12px;" placeholder="如：卷一 / 战后 / 早期" @input="settingDirty = true" />
            <label>演变（可选：每行一期，写成“时期：这一期的状态”）</label>
            <textarea v-model="settingEditor.item._phasesInput" data-field="phases" class="prompt-text" style="width: 100%; min-height: 88px; margin-bottom: 12px;" placeholder="同一个角色/物品在不同时期状态不同时填这里，写作时按本章所处时期选用。&#10;如：&#10;早期：外观可见&#10;后期：收进皮下，只能用专用设备识别" @input="settingDirty = true"></textarea>
            <label>证词 / 他人评述（原文逐字保留，空行分条）</label>
            <textarea v-model="settingEditor.item._recordsInput" class="prompt-text" style="width: 100%; min-height: 110px; margin-bottom: 12px;" placeholder="素材里的多视角证词、他人评述、宇宙内文献。&#10;一条一段，条与条之间空一行。&#10;原文照抄，不要摘要 —— 语气和人物侧面就活在这些细节里。" @input="settingDirty = true"></textarea>
          </template>

          <template v-else-if="settingEditor.key === 'world'">
            <label>类型</label>
            <input v-model="settingEditor.item.type" class="text-input" style="width: 100%; margin-bottom: 12px;" placeholder="如：地点 / 势力 / 概念 / 物品" @input="settingDirty = true" />
            <label>标签（逗号分隔）</label>
            <input v-model="settingEditor.item._tagsInput" class="text-input" style="width: 100%; margin-bottom: 12px;" placeholder="如：人类,科技,都市" @input="settingDirty = true" />
            <label style="display: flex; gap: 6px; align-items: center; margin-bottom: 12px;">
              <input type="checkbox" v-model="settingEditor.item.locked" @change="settingDirty = true" />
              <span>locked（不可违逆）</span>
            </label>
            <label>详述</label>
            <textarea v-model="settingEditor.item.detail" class="prompt-text" style="width: 100%; min-height: 150px; margin-bottom: 12px;" placeholder="世界观条目详述..." @input="settingDirty = true"></textarea>
            <label>时期（可选：这条设定只在哪一时期成立）</label>
            <input v-model="settingEditor.item.period" data-field="period" class="text-input" style="width: 100%; margin-bottom: 12px;" placeholder="如：卷一 / 战后 / 早期" @input="settingDirty = true" />
            <label>演变（可选：每行一期，写成“时期：这一期的状态”）</label>
            <textarea v-model="settingEditor.item._phasesInput" data-field="phases" class="prompt-text" style="width: 100%; min-height: 88px; margin-bottom: 12px;" placeholder="早期有、后期取消的设定填这里，写作时按本章所处时期选用。&#10;如：&#10;早期：各站配专职司秤&#10;后期：司秤撤销，改由县署兼管" @input="settingDirty = true"></textarea>
            <label>不可违逆的事实（每行一条）</label>
            <textarea v-model="settingEditor.item._factsInput" class="prompt-text" style="width: 100%; min-height: 72px;" placeholder="如：&#10;二站台已封闭&#10;铁栏杆锈死" @input="settingDirty = true"></textarea>
          </template>

          <!-- 只读溯源（stage1 归并写入，人不改；显示出来是为了让人知道来源与状态，
               而不是让人以为这些字段丢了） -->
          <div v-if="settingEditor.item.status || settingEditor.item.source" class="meta"
               style="margin-top: 12px; padding-top: 10px; border-top: 1px dashed var(--border);">
            <template v-if="settingEditor.item.status">
              <span class="pill" :class="settingEditor.item.status === 'adopted' ? 'st-done' : 'st-warn'">
                {{ settingEditor.item.status === 'adopted' ? '已采纳' : settingEditor.item.status }}</span>
              <span v-if="settingEditor.item.status_reason"> {{ settingEditor.item.status_reason }}</span>
            </template>
            <template v-if="settingEditor.item.source"> · 来源：{{ settingEditor.item.source }}</template>
          </div>

          <template v-else>
            <label>描述</label>
            <textarea v-model="settingEditor.item.description" class="prompt-text" style="width: 100%; min-height: 200px;" placeholder="详细描述..." @input="settingDirty = true"></textarea>
          </template>

          <div class="meta" style="margin-top: 8px;">
            {{ ((settingEditor.item.description || settingEditor.item.snippet || '')).length }} 字符
          </div>
        </div>
      </div>
    </div>

    <!-- 章节大纲（B2） -->
    <!-- 分章大纲（章节蓝图编辑器 P2.2） -->
    <section v-if="tab === 'outline_chapters'" class="card">
      <ChapterBlueprint @toast="say" />
    </section>

    <!-- 收件箱 -->
    <section v-if="tab === 'inbox' && state" class="card" data-ob="gate-list">
      <div class="card-head">
        <h3>审批收件箱</h3>
        <span v-if="gateJustHit" class="pill st-gate">刚到达</span>
        <UiButton  :variant="(gateNotify) ? 'primary' : 'default'" @click="toggleGateNotify"
                title="审批门到达时弹通知；桌面版走主进程系统通知（OS 级），无需浏览器授权">
          🔔 通知 {{ gateNotify ? '已开' : '已关' }}
        </UiButton>
        <span class="meta">{{ notifyChannelLabel() }} · 撞门自动跳转收件箱</span>
      </div>
      <div v-if="!pendingGates.length" class="empty">暂无待审项 —— 审批门只在阶段 {{ gateListText }}（判据：配置文件里的审批门与素材自主设置）。阶段 3（逐章大纲）不设审批门，产物在“大纲 / 分章”页签查看；其余阶段跑完直接进下一阶段</div>
      <div v-for="s in pendingGates" :key="s.stage" class="gate-card">
        <div class="gate-head">
          <span class="stage-no">{{ s.stage }}</span>
          <b>{{ STAGE_NAMES[s.stage] }}</b>
          <span class="pill st-done">完成</span>
          <!-- 分段未全过时，“完成”只说明**跑完了**、不等于可以放行 ——
               徽标直接写清还差几段，免得绿“完成”和满屏“未通过”自相矛盾 -->
          <span v-if="s.stage === 2 && segReview && segReview.enabled && !segReview.all_approved"
                class="pill st-gate" title="阶段跑完了，但分段还没读完：全过才放行">
            分段 {{ segReview.approved }}/{{ segReview.total }}
          </span>
          <span class="spacer"></span>
          <UiButton variant="primary"  @click="approve(s.stage)"
                  title="确认这一阶段的结果，并自动继续跑下一阶段；再遇到审批门会再停">确认放行并继续</UiButton>
          <UiButton  @click="approve(s.stage, false, false)"
                  title="只确认、先不跑。想先干别的事时用这个">只确认</UiButton>
          <UiButton  v-if="s.stage === 2" @click="openOutlineTab">查看大纲结构</UiButton>
          <UiButton  v-if="s.stage === 2" @click="openMultiDraftDlg">多版本对比</UiButton>
          <UiButton  v-if="s.stage === 2" @click="refineOpen = true">精修意见</UiButton>
          <UiButton  v-if="s.stage === 6" @click="gotoFromInbox('chapters'); loadChapters()">章节润色稿</UiButton>
          <UiButton  v-if="s.stage === 6" @click="openRefineDiffDlg">逐章对比</UiButton>
          <UiButton variant="danger-ghost"  @click="openReject(s.stage)">打回</UiButton>
        </div>
        <div class="gate-files">
          <UiButton  v-if="s.stage === 1" @click="preview('data/setting/setting.json')">设定集原文</UiButton>
          <UiButton  v-if="s.stage === 1" @click="preview('data/setting/material_review.md')">素材检查报告</UiButton>
          <UiButton  v-if="s.stage === 2" @click="preview('data/outline/global.md')">预览原文</UiButton>
          <UiButton  v-if="s.stage === 2" @click="preview('data/outline/review_report.md')">检查报告</UiButton>
          <!-- 阶段 4 的审稿门（2026-11-24 起要签字）：签之前最该看的就是这份报告 -->
          <UiButton  v-if="s.stage === 4" @click="preview('data/outline/review_report.md')">审稿报告</UiButton>
          <UiButton  v-if="s.stage === 6" @click="preview('data/outline/polish_report.md')">润色检查报告</UiButton>
        </div>
        <!-- 产物摘要（2026-10-24：改读后端 /gate/artifacts，目录阶段也给得出章节数/字数） -->
        <div v-if="gateArtifacts[s.stage] && gateArtifacts[s.stage].length" class="gate-artifacts">
          <span class="meta">生成情况：</span>
          <span v-for="a in gateArtifacts[s.stage]" :key="a.path" class="gate-artifact-pill"
                :title="a.path + (a.exists ? '' : '（缺失）')">
            {{ a.path.split('/').slice(-1)[0] }}<template v-if="!a.exists">（缺失）</template><span v-else-if="a.kind === 'dir'"> ({{ a.files }} 篇 · {{ fmtTok(a.chars) }} 字)</span><span v-else> ({{ a.lines }} 行)</span>
            <span v-if="a.agent" class="agent-tag" title="这份文件由外部 Agent 生成">⚡Agent</span>
          </span>
        </div>
        <div v-else-if="gateArtifacts[s.stage] === undefined" class="meta">生成情况：读取中…</div>
        <!-- Stage 2: 大纲体检评分 -->
        <div v-if="s.stage === 2 && outlineSummary" class="gate-score">
          <span class="score-label">大纲评分:</span>
          <span class="score-val" :class="outlineSummary.score >= 70 ? 'ok' : outlineSummary.score >= 40 ? 'warn' : 'bad'">
            {{ outlineSummary.score }}/100
          </span>
          <span v-if="outlineSummary.issues?.length" class="score-issues">
            · {{ outlineSummary.issues.length }} 项待改进
          </span>
        </div>
        <!-- Stage 2: 分段审阅（丙4）—— 逐段读，全过才放行（分段不降低强度） -->
        <div v-if="s.stage === 2 && segReview && segReview.enabled" class="seg-review">
          <div class="seg-head">
            <b>分段审阅</b>
            <span class="pill" :class="segReview.all_approved ? 'st-done' : 'st-gate'">
              已通过 {{ segReview.approved }}/{{ segReview.total }}
            </span>
            <span class="meta">点标题读该段 → 读完打勾；全部通过才放行阶段2</span>
            <span class="spacer"></span>
            <UiButton  @click="loadSegReview()">刷新</UiButton>
          </div>
          <div v-if="!segReview.gate_ok" class="seg-gate-msg">{{ segReview.gate_message }}</div>
          <div v-for="sg in segReview.segments" :key="sg.id"
               class="seg-row" :class="{ on: sg.status === 'approved' }">
            <button class="seg-toggle" @click="segOpenId = (segOpenId === sg.id ? '' : sg.id)"
                    :title="segOpenId === sg.id ? '收起' : '展开阅读该段'">
              <span class="seg-id">{{ sg.id }}</span>{{ sg.title }}
              <span class="meta">{{ sg.chars }} 字</span>
            </button>
            <span class="pill" :class="sg.status === 'approved' ? 'st-done' : 'st-gate'">
              {{ sg.status === 'approved' ? '已通过' : '未通过' }}
            </span>
            <UiButton  :variant="(sg.status !== 'approved') ? 'primary' : 'default'"
                    @click="setSeg(sg.id, sg.status !== 'approved')">
              {{ sg.status === 'approved' ? '撤销' : '通过本段' }}
            </UiButton>
            <div v-if="segOpenId === sg.id" class="seg-text">{{ sg.text }}</div>
          </div>
          <div v-if="segReview.invalidations" class="meta">
            大纲改过 {{ segReview.invalidations }} 次 —— 每次改动都把全部分段打回未通过（旧审核不为新内容背书）
          </div>
        </div>
      </div>
    </section>

    <!-- 成本 -->
    <section v-if="tab === 'cost'" class="card">
      <div class="card-head">
        <h3>成本中心</h3>
        <div class="view-toggle">
          <button :class="{ on: costView === 'cost' }" @click="costView = 'cost'">费用</button>
          <button :class="{ on: costView === 'usage' }" @click="costView = 'usage'">用量</button>
          <button :class="{ on: costView === 'rates' }" @click="costView = 'rates'; loadRates()">定价</button>
        </div>
        <span class="spacer"></span>
        <UiButton  @click="refreshCosts" title="重新拉一次费用与用量">刷新</UiButton>
      </div>

      <!-- 当前运行：实时花费 / 已用 token / 预算进度（每 2.5s 随 state 刷新） -->
      <div v-if="streamingCost" class="run-cost">
        <div class="run-cost-head">
          <span class="run-dot" v-if="streamingCost.running"></span>
          <b>{{ streamingCost.running ? "当前运行" : "最近一次运行" }}</b>
          <span v-if="streamingCost.kind" class="pill st-running">{{ streamingCost.kind }}</span>
          <span v-if="streamingCost.run_id" class="meta">
            run #{{ streamingCost.run_id }} · {{ streamingCost.run_status || "-" }}
          </span>
          <span class="spacer"></span>
          <span class="meta" v-if="streamingCost.running">已运行 {{ fmtDur(streamingCost.elapsed_s) }}</span>
          <span class="meta" v-else>当前无任务在跑</span>
        </div>
        <div class="stat-row" style="margin-top: 8px;">
          <div class="cost-stat">
            <div class="stat-label">本次花费</div>
            <div class="stat-val">{{ fmtYuan(streamingCost.spent_yuan) }}</div>
            <div class="stat-sub">限额 {{ fmtYuan(streamingCost.limit_yuan) }}</div>
          </div>
          <div class="cost-stat">
            <div class="stat-label">本次 token（入 / 出 / 合计）</div>
            <div class="stat-val sm">{{ fmtNum(streamingCost.tokens_in) }} / {{ fmtNum(streamingCost.tokens_out) }} / {{ fmtNum(streamingCost.tokens_total) }}</div>
            <div class="stat-sub">
              缓存复用 {{ fmtNum(streamingCost.cache_read) }} token
              <template v-if="streamingCost.token_pct !== null && streamingCost.token_pct !== undefined">
                · 占 token 用量上限 <b>{{ streamingCost.token_pct }}%</b>
                <template v-if="streamingCost.token_limit && streamingCost.token_limit.max_total_tokens">
                  （上限 {{ fmtNum(streamingCost.token_limit.max_total_tokens) }}）
                </template>
              </template>
              <template v-else>· token 用量上限未启用</template>
            </div>
          </div>
          <!-- 上下文占用（2026-11-05，试跑第 23 条）：token 数只说明“花了多少”，
               这里说明“一次请求到底带了多大上下文”—— 后者才是篇幅/成本的主因。
               单次最大输入取本 run 里最重那一次，不取平均（平均会被小调用稀释）。 -->
          <div class="cost-stat">
            <div class="stat-label">上下文占用（单次最大输入）</div>
            <div class="stat-val sm">{{ fmtNum(streamingCost.max_call_tokens_in) }} token</div>
            <div class="stat-sub" v-if="streamingCost.context">
              盘上上下文 {{ fmtNum(streamingCost.context.total_chars) }} 字
              <template v-if="streamingCost.context.task_book">
                · 任务书 {{ streamingCost.context.task_book.files }} 份 / {{ fmtBytes(streamingCost.context.task_book.bytes) }}
              </template>
            </div>
            <div class="stat-sub" v-else>—</div>
          </div>
          <div class="cost-stat">
            <div class="stat-label">预算剩余</div>
            <div class="stat-val">{{ fmtYuan(streamingCost.budget_left) }}</div>
            <div class="stat-sub">
              {{ streamingCost.calls }} 次调用<template v-if="streamingCost.estimated_calls">（含估算 {{ streamingCost.estimated_calls }}）</template>
            </div>
          </div>
        </div>
        <div class="cost-progress">
          <div class="cost-progress-bar" :class="costBarClass" :style="{ width: costBarPct + '%' }"></div>
        </div>
        <div class="meta">
          已用 {{ costBarPct.toFixed(2) }}% 预算 · 预警线 {{ (Number(streamingCost.warn_ratio || 0.7) * 100).toFixed(0) }}%
          <span v-if="streamingCost.yield_yuan_per_min"> · 平均 {{ fmtYuan(streamingCost.yield_yuan_per_min) }}/分钟</span>
        </div>
        <!-- 上下文来源（2026-11-05，试跑第 23 条）：写作的 token 大头是“每次重发设定/大纲/前文”，
             把这些来源的字数摆出来，作者才知道该压缩哪一块。 -->
        <div v-if="streamingCost.context && streamingCost.context.sources && streamingCost.context.sources.length"
             class="ctx-sources">
          <div class="meta">
            上下文来源（盘上字数）：
            <span v-for="s in streamingCost.context.sources" :key="s.path" class="ctx-src"
                  :title="s.path + (s.exists ? '' : '（缺失）') + (s.note ? ' · ' + s.note : '')">
              {{ s.name }} {{ fmtNum(s.chars) }} 字<span v-if="!s.exists" class="ctx-miss">（缺）</span>
            </span>
          </div>
          <div v-if="streamingCost.context.note" class="meta">{{ streamingCost.context.note }}</div>
        </div>
        <div v-if="streamingCost.engine === 'dsh'" class="meta">
          订阅制：本次没有按量计费金额，只有 token 计数（来自那次调用回传的用量）。
        </div>
      </div>

      <!-- 用量总览（2026-11-28）：按日折线 + 本期进度 + 预测 + 按模型占比。
           放在“当前运行”之下、旧的四张数字卡之上 —— 作者进成本页先要看的是
           "照这个速度还够不够烧"，而不是四个横截面数字。 -->
      <CostOverview :data="costOverview" />

      <div v-if="costSummary" class="cost-cards">
        <div class="cost-stat">
          <div class="stat-label">
            {{ costSummary.totals.billing && costSummary.totals.billing.money_metered === false ? "累计费用（不计金额）" : "累计费用" }}
          </div>
          <div class="stat-val">
            {{ costSummary.totals.billing && costSummary.totals.billing.money_metered === false
               ? "订阅流量" : fmtYuan(costSummary.totals.cost_yuan) }}
          </div>
          <div class="stat-sub">预算 {{ fmtYuan(state?.cost.limit_yuan || 0) }}</div>
        </div>
        <div class="cost-stat">
          <div class="stat-label">输入 token</div>
          <div class="stat-val">{{ fmtNum(costSummary.totals.tokens_in) }}</div>
          <div class="stat-sub">其中缓存复用 {{ fmtNum(costSummary.totals.cache_read) }} token</div>
        </div>
        <div class="cost-stat">
          <div class="stat-label">输出 token</div>
          <div class="stat-val">{{ fmtNum(costSummary.totals.tokens_out) }}</div>
          <div class="stat-sub">
            {{ costSummary.totals.calls }} 次调用
            <template v-if="costSummary.totals.billing && costSummary.totals.billing.io_ratio">
              · 入/出 {{ costSummary.totals.billing.io_ratio }}:1
            </template>
          </div>
        </div>
      </div>

      <!-- 计价口径（F-4）：恒 0 不是免费；in/out 比例不是产出效率 -->
      <div v-if="costSummary && costSummary.totals.billing" class="billing-note">
        <div class="bn-line">
          <span class="pill" :class="costSummary.totals.billing.money_metered ? 'st-done' : 'st-warn'">
            {{ costSummary.totals.billing.money_metered ? "按量计价" : "订阅流量" }}
          </span>
          <span>{{ costSummary.totals.billing.note }}</span>
        </div>
        <div v-if="costSummary.totals.billing.io_ratio" class="bn-sub">
          {{ costSummary.totals.billing.io_note }}
        </div>
      </div>

      <!-- 按阶段 -->
      <div v-if="costSummary && costSummary.by_stage.length" style="margin-top: 14px;">
        <h4>按阶段</h4>
        <table class="cost-table">
          <thead>
            <tr><th>阶段</th><th>调用</th><th>入</th><th>缓存</th><th>出</th><th v-if="costView==='cost'">费用</th><th v-else>估算</th></tr>
          </thead>
          <tbody>
            <tr v-for="s in costSummary.by_stage" :key="s.stage">
              <td>{{ s.stage }} {{ s.name }}</td>
              <td>{{ s.calls }}</td>
              <td>{{ fmtNum(s.tokens_in) }}</td>
              <td>{{ fmtNum(s.cache_read) }}</td>
              <td>{{ fmtNum(s.tokens_out) }}</td>
              <td v-if="costView==='cost'">{{ fmtYuan(s.cost_yuan) }}</td>
              <td v-else>{{ s.estimated }}/{{ s.calls }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- 按模型 -->
      <div v-if="costSummary && costSummary.by_model.length" style="margin-top: 14px;">
        <h4>按模型</h4>
        <table class="cost-table">
          <thead>
            <tr><th>模型</th><th>调用</th><th>入</th><th>cache</th><th>出</th><th v-if="costView==='cost'">费用</th><th v-else>估算</th></tr>
          </thead>
          <tbody>
            <tr v-for="m in costSummary.by_model" :key="m.model">
              <td>{{ m.model }}</td>
              <td>{{ m.calls }}</td>
              <td>{{ fmtNum(m.tokens_in) }}</td>
              <td>{{ fmtNum(m.cache_read) }}</td>
              <td>{{ fmtNum(m.tokens_out) }}</td>
              <td v-if="costView==='cost'">{{ fmtYuan(m.cost_yuan) }}</td>
              <td v-else>{{ m.estimated }}/{{ m.calls }}</td>
            </tr>
          </tbody>
        </table>
      </div>

      <h4 style="margin-top: 14px;">流水明细（最近 100 笔）</h4>
      <table v-if="costs.length" class="cost-table">
        <thead>
          <tr><th>时间</th><th>阶段</th><th>模型</th><th>入</th><th>出</th><th>费用</th><th>来源</th></tr>
        </thead>
        <tbody>
          <tr v-for="c in costs" :key="c.id">
            <td>{{ fmtTime(c.called_at) }}</td>
            <td>{{ c.stage }}</td>
            <td>{{ c.model }}</td>
            <td>{{ c.tokens_in }}</td>
            <td>{{ c.tokens_out }}</td>
            <td>{{ fmtYuan(c.cost_yuan) }}</td>
            <td>{{ c.estimated ? "估算" : "实测" }}</td>
          </tr>
        </tbody>
      </table>
      <div v-else class="empty">暂无记账</div>

      <!-- 定价编辑器 -->
      <div v-if="costView === 'rates'" style="margin-top: 16px;">
        <h4>模型定价表（元/百万 token）</h4>
        <div class="meta" style="margin-bottom: 8px;">
          自定义定价覆盖源码刊例价。留空则使用默认值。保存后立即生效。
        </div>
        <table class="cost-table">
          <thead>
            <tr><th>模型</th><th>输入</th><th>输出</th><th>缓存</th><th>来源</th><th>操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="(rate, name) in rates" :key="name">
              <td><input v-model="rate.name" class="rate-input" /></td>
              <td><input v-model.number="rate.in" class="rate-input" type="number" step="0.01" /></td>
              <td><input v-model.number="rate.out" class="rate-input" type="number" step="0.01" /></td>
              <td><input v-model.number="rate.cache_read" class="rate-input" type="number" step="0.01" /></td>
              <td><span class="pill" :class="rate.source === 'custom' ? 'st-running' : 'st-done'">{{ rate.source === 'custom' ? '自定义' : '默认' }}</span></td>
              <td><UiButton  @click="removeRate(name)">删除</UiButton></td>
            </tr>
          </tbody>
        </table>
        <div style="display: flex; gap: 8px; margin-top: 8px; align-items: center;">
          <input v-model="newRateName" placeholder="模型名称（如 deepseek-v4-pro）" class="rate-input" style="max-width: 240px;" />
          <UiButton  @click="addRate">+ 添加</UiButton>
          <UiButton variant="primary"  @click="saveRates">保存定价</UiButton>
          <UiButton  @click="loadRates">重置</UiButton>
          <UiButton  @click="toggleImport">📋 批量导入</UiButton>
        </div>

        <!-- 批量导入：粘贴整张价格表 → 解析预览 → 确认（只覆盖同名条目） -->
        <div v-if="importOpen" class="rate-import">
          <div class="meta" style="margin-bottom: 6px;">
            粘贴整张价格表：每行“模型 输入价 输出价 [缓存价]”（分隔符随意），
            也可以直接粘贴一段现成的价目清单，程序会自己认格式。
            <b>先解析预览，确认无误再导入</b> —— 只覆盖同名条目，不会删除其他定价。
          </div>
          <textarea v-model="importText" class="rate-import-box" rows="6"
                    placeholder="kimi-k2.6  1.0  4.2  0.2&#10;deepseek-v4-pro  12  24  1"></textarea>
          <div style="display: flex; gap: 8px; margin-top: 6px; align-items: center;">
            <UiButton  @click="previewImport" :disabled="importBusy">解析预览</UiButton>
            <UiButton variant="primary"  @click="confirmImport"
                    :disabled="importBusy || !importReport || !importReport.ok">确认导入</UiButton>
            <span class="meta" v-if="importReport">
              格式 {{ importReport.format }} · 解析出 {{ importReport.count }} 条
            </span>
          </div>

          <div v-if="importReport">
            <div v-if="importReport.errors && importReport.errors.length" class="rate-import-err">
              <b>无法解析（{{ importReport.errors.length }} 项）——修正后才能导入：</b>
              <div v-for="(e, i) in importReport.errors" :key="'ie' + i">· {{ e }}</div>
            </div>
            <div v-if="importReport.warnings && importReport.warnings.length" class="rate-import-warn">
              <b>注意（{{ importReport.warnings.length }} 项）：</b>
              <div v-for="(w, i) in importReport.warnings" :key="'iw' + i">· {{ w }}</div>
            </div>
            <table class="cost-table" v-if="importReport.plan && importReport.plan.length">
              <thead>
                <tr><th>模型</th><th>动作</th><th>现有</th><th>导入后</th></tr>
              </thead>
              <tbody>
                <tr v-for="row in importReport.plan" :key="'ir' + row.model">
                  <td>{{ row.model }}</td>
                  <td>
                    <span class="pill" :class="row.action === 'new' ? 'st-done' : 'st-running'">
                      {{ actionLabel(row.action) }}
                    </span>
                  </td>
                  <td class="meta">{{ fmtRate(row.from) }}</td>
                  <td>{{ fmtRate(row.to) }}</td>
                </tr>
              </tbody>
            </table>
            <div v-if="importReport.applied" class="meta" style="margin-top: 6px;">
              ✅ 已导入 {{ importReport.saved }} 条<span v-if="importReport.backup">（原文件已备份到 {{ importReport.backup }}）</span>
            </div>
          </div>
        </div>
      </div>
    </section>

    <!-- 设置 -->
    <section v-if="tab === 'settings' && models" class="card">
      <div class="card-head">
        <h3>设置</h3>
      </div>
      <!-- 侧边栏页签分类（2026-10-06 对齐方寸设置页）：分类记进 localStorage，下次进来还停在那一页 -->
      <div class="set-layout">
        <nav class="set-nav">
          <button v-for="t in SETTINGS_TABS" :key="t.id" class="set-nav-btn"
                  :class="{ on: settingsTab === t.id }" @click="selectSettingsTab(t.id)">
            {{ t.name }}
          </button>
        </nav>
        <div class="set-panes">
          <div class="set-pane" v-show="settingsTab === 'model'">
      <h4>引擎与模型</h4>

      <!-- 引擎自检（2026-11-25）：引擎绑死 DSH 之后，最常见的失败是“DSH 没装 / 路径不对”，
           而在界面上它们只表现为“点了没反应”。这一行把它变成可诊断的。 -->
      <div class="eng-check" :class="{ bad: engineCheck && engineCheck.dsh_ok === false, warn: engineCheck && engineCheck.retired }">
        <span class="eng-check-k">引擎</span>
        <span class="eng-check-v">
          <template v-if="!engineCheck">读取中…</template>
          <template v-else>
            <b>{{ engineCheck.resolved === "self" ? "只出任务书（self）" : "DSH" }}</b>
            <template v-if="engineCheck.retired"> · <span class="eng-check-msg">配置写的是 {{ engineCheck.configured }}，已下线：{{ engineCheck.retired }}</span></template>
            <template v-else-if="engineCheck.dsh_ok === true"> · <span class="ok">可用</span></template>
            <template v-else-if="engineCheck.dsh_ok === false"> · <span class="eng-check-msg">{{ engineCheck.dsh_msg }}</span></template>
            <template v-else> · <span class="eng-check-msg">{{ engineCheck.dsh_msg }}</span></template>
          </template>
        </span>
        <UiButton  :disabled="engineChecking" @click="loadEngineCheck">{{ engineChecking ? "自检中…" : "重新自检" }}</UiButton>
      </div>

      <DshDiagPanel />

      <!-- ① 运行引擎（2026-10-31 之前只有一行只读文字，用户只能手改 YAML） -->
      <div class="eng-block">
        <div class="eng-head">
          <span class="eng-label">运行引擎</span>
          <span class="meta">对下一次运行生效，不需要重启客户端</span>
        </div>
        <div class="eng-cards">
          <!-- DSH 排第一（2026-11-20 定案：引擎固定 dsh）。顺序不是审美：
               打开设置第一眼就该是"我正在用的那个"，其余三张只是回退通道。 -->
          <button class="eng-card" :class="{ on: models.engine === 'dsh' }"
                  :disabled="engBusy" @click="switchEngine('dsh')">
            <div class="eng-card-top">
              <span class="eng-name">DSH 后台执行（唯一支持，走订阅）</span>
              <span v-if="models.engine === 'dsh'" class="eng-badge">使用中</span>
            </div>
            <div class="eng-desc">由 DeepSeek Harness 在后台逐个跑任务，走你的订阅额度；每步可能要等一会儿，但不用开界面。
              它只换“谁在跑”，读稿改稿仍在墨坊界面里做。</div>
            <div class="eng-tags"><span>走订阅</span><span>金额上限不生效</span><span>用你配的第三方渠道</span></div>
          </button>
        </div>
        <!-- 回退通道（2026-11-24）：作者定案“只走 DSH，哪怕 DSH 官方不更新，也是把 DSH
             搬过来当内核”。界面只该给他一张主卡；另外三张是 DSH 起不来时的退路，
             收起来 —— 平铺四张会让它们看起来像“可选方案”，而实际不是。 -->
        <div class="eng-fallback">
          <UiButton  @click="showFallbackEngines = !showFallbackEngines">{{ showFallbackEngines ? "收起回退通道" : "回退通道（一般不用）：只出任务书" }}</UiButton>
          <div class="eng-cards" v-show="showFallbackEngines || models.engine !== 'dsh'">
          <button class="eng-card" :class="{ on: models.engine === 'self' }"
                  :disabled="engBusy" @click="switchEngine('self')">
            <div class="eng-card-top">
              <span class="eng-name">只出任务书</span>
              <span v-if="models.engine === 'self'" class="eng-badge">使用中</span>
            </div>
            <div class="eng-desc">程序不调用任何模型：每阶段把任务书写到 data/state/tasks/self/，你执行完把文件写到位再点运行。</div>
            <div class="eng-tags"><span>不调模型</span><span>文件齐了就直接放行</span></div>
          </button>
          </div>
        </div>
        <div class="meta eng-note" v-if="models.engine === 'dsh'">
          DSH 模式下<b>用哪个模型由 DSH 自己决定</b>（它自己那套配置），墨坊只发任务书，
          不向 DSH 传模型名 —— 所以右下角这张表在本模式下不参与，也不给你填。
          金额上限不生效，花超自动停看“预算与止烧”里的 token 上限。
          用的是你在 DSH 里配好的模型与渠道（每次调用读 DSH 当前默认模型，不改你的配置），
          不用在这里填 Key；本机没装 DSH 时，点左侧的“补救”，弹出的自检里会写“DSH 不可用”；
          按提示装 DSH，或把它的入口路径填进配置。
        </div>
        <div class="meta eng-note" v-else-if="models.engine === 'self'">
          自任务模式下点了运行只会产出任务书（不花钱）：按任务书把文件写到指定路径，再点一次运行即续跑。
        </div>
        <div class="meta eng-note" v-else>
          读到的引擎名字不认识（不是 DSH 也不是自任务）。点左侧的“补救”，
          弹出的自检会点名是哪一项不对；也可以在“引擎与模型”里重新点一下 DSH 那张卡。
        </div>
      </div>

      <!-- ②③ 角色模型 / 服务商与密钥（2026-11-25 移除，作者定案）
           墨坊不再自带任何模型调用，也不持有 Key：
             · 用哪个模型、走哪个渠道，全由 DSH 自己的 profile 决定；
             · 所以这里没有“填 Key / 选供应商 / 按量计费”的入口了。
           保留这句说明而不是整块删掉，是为了让找过来的人知道**去哪改**（DSH 的配置），
           而不是以为功能丢了。 -->
      <div class="eng-block">
        <div class="eng-head">
          <span class="eng-label">模型与渠道</span>
        </div>
        <div class="meta">
          由 DSH 决定：模型、服务商、凭据都在 DSH 自己的配置里（以桌面端当前选中的为准；
          墨坊每次调用跟着读）。墨坊只发任务书、只收结果，不填 Key、不计金额，
          只记 token。
        </div>
      </div>

      <!-- ④ 合规提示（2026-10-04 用户指定文案，原样照录，静态展示，勿改写） -->
      <div class="eng-block">
        <div class="eng-head">
          <span class="eng-label">合规提示</span>
          <span class="pill st-gate">免责声明</span>
          <span class="spacer"></span>
          <UiButton  @click="openDisclaimer('view')">查看完整声明</UiButton>
        </div>
        <div class="model-disclaimer">若您的AI订阅仅可在编程工具（如 OpenClaw、OpenCode 等）中使用，请务必开启绒花墨坊的Agent模式，使用外部Agent调用绒花墨坊。否则您可能因以API调用的形式用于自动化脚本、自定义应用程序后端等被AI提供商封禁。因此造成的一切损失与绒花墨坊无关。若您继续使用绒花墨坊，则代表您已知悉并同意以上内容。</div>
      </div>
          </div><!-- /set-pane model -->
          <div class="set-pane" v-show="settingsTab === 'notify'">

      <!-- P1: 审批门通知 -->
      <h4 style="margin-top: 16px;">审批门通知</h4>
      <div class="gate-notify-row">
        <div>
          <div class="label">通知 + 自动跳转收件箱</div>
                      <div class="meta">审批门到达（阶段 2/6 完成未确认）时，自动切到收件箱页签并弹通知。桌面版走主进程<b>系统通知（无需授权）</b>；浏览器预览模式回退到浏览器通知。可关闭。</div>
        </div>
        <UiButton  :variant="(gateNotify) ? 'primary' : 'default'" @click="gateNotify = !gateNotify; setGateNotify(gateNotify)">{{ gateNotify ? '已开启' : '已关闭' }}</UiButton>
      </div>

      <!-- 退出必确认（2026-10-06 用户需求） -->
      <h4 style="margin-top: 16px;">退出确认</h4>
      <div class="gate-notify-row">
        <div>
          <div class="label">退出前必须确认</div>
          <div class="meta">点 X 关窗/退出时弹应用内确认框，防误触中断 Agent 运行（Agent 自主跑时尤其重要）。默认开启，可在下方按钮关闭。</div>
        </div>
        <UiButton  :variant="(confirmOnExit) ? 'primary' : 'default'" @click="toggleConfirmOnExit">{{ confirmOnExit ? '已开启' : '已关闭' }}</UiButton>
      </div>
          </div><!-- /set-pane notify -->
          <div class="set-pane" v-show="settingsTab === 'budget'">

      <!-- 止烧阈值（token 级熔断）：dsh 走订阅，金额阈值无效，止烧全靠这几个值 -->
      <h4 style="margin-top: 16px;">预算与止烧（花超了自动停）</h4>
      <div class="meta" style="line-height: 1.8; margin-bottom: 8px;">
        DSH 走订阅流量，<b>金额上限在这条通道上不生效</b>（记账一直是 0）——
        花超了要靠这里填的 token 上限来停。
        越界值会被拒绝；想关掉限制就取消上面的勾选，别填 0 或负数（那等于把这条线取消）。
        改动对<b>下一次运行</b>生效。
      </div>
      <div v-if="tokenLimit.loading" class="meta">读取中…</div>
      <template v-else>
        <div class="tl-grid">
          <label class="tl-field">
            <span class="label">启用 token 上限（超了就停）</span>
            <input type="checkbox" v-model="tokenLimit.form.enabled" />
          </label>
          <label class="tl-field">
            <span class="label">单请求输出上限（token，只观测）</span>
            <!-- step 按量级给（2026-11-26）：这一项的单位是万/十万，步长 1 要点一万次。
                 上下箭头一下 = 1000；下限/上限取后端 bounds，不在这里另写一份。
                 P0-5 起这一项不再触发熔断，只用于成本报告/估算。 -->
            <input type="number" step="1000"
                   :min="tokenLimit.bounds.per_request_max_tokens?.[0]"
                   :max="tokenLimit.bounds.per_request_max_tokens?.[1]"
                   v-model.number="tokenLimit.form.per_request_max_tokens" />
            <span class="meta">区间 {{ tokenLimit.bounds.per_request_max_tokens?.join(' ~ ') }}</span>
          </label>
          <label class="tl-field">
            <span class="label">单章预算（token，含段群/重试）</span>
            <!-- P0-5 的主力判据：一章累计超过它就停；正常一章 4~7 万，留到 20 万。 -->
            <input type="number" step="1000"
                   :min="tokenLimit.bounds.chapter_max_tokens?.[0]"
                   :max="tokenLimit.bounds.chapter_max_tokens?.[1]"
                   v-model.number="tokenLimit.form.chapter_max_tokens" />
            <span class="meta">区间 {{ tokenLimit.bounds.chapter_max_tokens?.join(' ~ ') }}</span>
          </label>
          <label class="tl-field">
            <span class="label">单轮累计上限（token）</span>
            <!-- 同上：这一项量级是千万，步长 1 毫无意义。 -->
            <input type="number" step="100000"
                   :min="tokenLimit.bounds.max_total_tokens?.[0]"
                   :max="tokenLimit.bounds.max_total_tokens?.[1]"
                   v-model.number="tokenLimit.form.max_total_tokens" />
            <span class="meta">区间 {{ tokenLimit.bounds.max_total_tokens?.join(' ~ ') }}</span>
          </label>
          <label class="tl-field">
            <span class="label">预警比例</span>
            <input type="number" step="0.05" v-model="tokenLimit.form.warn_ratio" />
            <span class="meta">区间 {{ tokenLimit.bounds.warn_ratio?.join(' ~ ') }}</span>
          </label>
          <label class="tl-field" style="grid-column: 1 / -1;">
            <span class="label">单次调用（只观测）</span>
            <span class="meta">P0-5 起只用于观测/成本报告，不再按“单次输出”自动停；
              真正会停的是上面的“单章预算”和“单轮累计上限”。</span>
          </label>
        </div>
        <div style="display: flex; gap: 8px; align-items: center; margin-top: 10px;">
          <UiButton variant="primary"  :disabled="tokenLimit.busy" @click="saveTokenLimit">{{ tokenLimit.busy ? '保存中…' : '保存阈值' }}</UiButton>
          <UiButton  :disabled="tokenLimit.busy" @click="resetTokenLimit">恢复默认预设</UiButton>
          <span class="meta">预设：单请求 {{ tokenLimit.preset.per_request_max_tokens }} ·
            累计 {{ tokenLimit.preset.max_total_tokens }}（{{ tokenLimit.preset.enabled ? '启用' : '停用' }}）</span>
        </div>
        <div v-if="tokenLimit.msg" class="meta tl-msg"
             :style="{ color: tokenLimit.ok ? 'var(--ok)' : 'var(--bad)', marginTop: '6px' }">
          {{ tokenLimit.msg }}
        </div>
      </template>

      <!-- 讨论（2026-11-16，C19）：AI 那一轮怎么开、带多少历史。
           为什么放在预算面板：这里每个勾都会让"点一次按钮 = 花一次钱"，
           与止烧阈值同一类东西（能不能自己开口 / 带多少上下文）。 -->
      <h4 style="margin-top: 16px;">讨论（AI 说一轮）</h4>
      <div class="meta" style="line-height: 1.8; margin-bottom: 8px;">
        讨论页签的“让 AI 说这一轮”会真调一次模型（花钱）。关掉“主动发言”后，
        你必须先写一句要它谈什么，它才不会自己找话题 —— 适合你只想让它按你的方向答的时候。
        窗口是带最近多少轮原文进请求；更早的轮次留在讨论稿里，随时能查。
      </div>
      <div v-if="discussCfg.loading" class="meta">读取中…</div>
      <template v-else>
        <!-- 讨论这一组也复用 tl-grid 的排版；加 `discuss` 类是为了让视觉验收能分清
             哪一块是"预算与止烧"的数值区（2026-11-16：两处同名类让 e2e 的 strict 选择器报错）。 -->
        <div class="tl-grid discuss">
          <label class="tl-field">
            <span class="label">允许 AI 主动发言（关掉后必须先写提示）</span>
            <input type="checkbox" v-model="discussCfg.form.ai_proactive" />
          </label>
          <label class="tl-field">
            <span class="label">带最近多少轮原文</span>
            <input type="number" min="0" max="100" v-model="discussCfg.form.session_keep" />
            <span class="meta">区间 {{ discussCfg.bounds.session_keep?.join(' ~ ') }}；0 = 只带背景不带历史</span>
          </label>
          <label class="tl-field">
            <span class="label">攒到多少轮就把更早的压成摘要</span>
            <input type="number" min="4" max="500" v-model="discussCfg.form.compress_after" />
            <span class="meta">区间 {{ discussCfg.bounds.compress_after?.join(' ~ ') }}；
              压缩只动给模型看的那份会话，讨论稿原文一个字不改</span>
          </label>
        </div>
        <div style="display: flex; gap: 8px; align-items: center; margin-top: 10px;">
          <UiButton variant="primary"  :disabled="discussCfg.busy" @click="saveDiscussCfg">{{ discussCfg.busy ? '保存中…' : '保存讨论设置' }}</UiButton>
          <span class="meta">默认：{{ discussCfg.defaults.ai_proactive ? '允许主动发言' : '必须先写提示' }} ·
            窗口 {{ discussCfg.defaults.session_keep }} 轮 · 压缩阈值 {{ discussCfg.defaults.compress_after }} 轮</span>
        </div>
        <div v-if="discussCfg.msg" class="meta tl-msg"
             :style="{ color: discussCfg.ok ? 'var(--ok)' : 'var(--bad)', marginTop: '6px' }">
          {{ discussCfg.msg }}
        </div>
      </template>

      <!-- 单章字数区间（chapter.target_words）：写作阶段按它约束篇幅，校验按它判定 -->
      <h4 style="margin-top: 20px;">单章字数（篇幅标准）</h4>
      <div class="meta" style="line-height: 1.8; margin-bottom: 8px;">
        写作提示词按它约束篇幅，章节校验与收尾检查按它判定。
        <b>全书总量请用章数控制</b>（如要 ≥20 万字就写 ≥40 章），不要靠抬高这里。
        越界值会被拒绝。改动对<b>下一次运行</b>生效。
      </div>
      <div v-if="targetWords.loading" class="meta">读取中…</div>
      <div v-else-if="!targetWords.available" class="meta" style="line-height: 1.8;">
        <span style="color: var(--bad);">{{ targetWords.msg || '读不到当前字数区间' }}</span>
        <UiButton  @click="loadTargetWords">重试</UiButton>
      </div>
      <template v-else>
        <div class="tw-grid">
          <label class="tw-field">
            <span class="label">单章下限（字）</span>
            <input type="number" v-model="targetWords.form.low" />
            <span class="meta">区间 {{ (targetWords.bounds.low || []).join(' ~ ') }}</span>
          </label>
          <label class="tw-field">
            <span class="label">单章上限（字）</span>
            <input type="number" v-model="targetWords.form.high" />
            <span class="meta">区间 {{ (targetWords.bounds.high || []).join(' ~ ') }}</span>
          </label>
        </div>
        <div style="display: flex; gap: 8px; align-items: center; margin-top: 10px;">
          <UiButton variant="primary"  :disabled="targetWords.busy" @click="saveTargetWords">{{ targetWords.busy ? '保存中…' : '保存字数区间' }}</UiButton>
          <UiButton  :disabled="targetWords.busy" @click="resetTargetWords">恢复出厂预设</UiButton>
          <span class="meta" v-if="Array.isArray(targetWords.preset) && targetWords.preset.length === 2">
            出厂预设：单章 {{ targetWords.preset[0] }} ~ {{ targetWords.preset[1] }} 字
          </span>
        </div>
        <div v-if="targetWords.msg" class="meta tl-msg"
             :style="{ color: targetWords.ok ? 'var(--ok)' : 'var(--bad)', marginTop: '6px' }">
          {{ targetWords.msg }}
        </div>
      </template>

      <!-- 全书目标字数（2026-11-05，试跑第 24 条）：此前只能手改 project.yaml。
           三者（章数 / 单章区间 / 全书目标）是推算关系，一起摆出来才看得出对不对。 -->
      <h4 style="margin-top: 20px;">全书目标字数</h4>
      <div class="meta" style="line-height: 1.8; margin-bottom: 8px;">
        全书目标只用于整体提示与显示；实际篇幅由<b>章数</b>与<b>单章区间</b>决定。
        三者推算：<b>{{ bookWords.chapters || "—" }} 章 × 单章中位 {{ bookWords.mid || "—" }} 字
        ≈ {{ bookWords.suggested ? bookWords.suggested.toLocaleString("zh-CN") : "—" }} 字</b>
        <span v-if="bookWordsGap && Math.abs(bookWordsGap) >= 25"
              style="color: var(--warn);">
          · 你填的数与推算差 {{ bookWordsGap > 0 ? "+" : "" }}{{ bookWordsGap }}%
          （差太多不影响写作，但总量目标会失真）
        </span>
      </div>
      <div v-if="bookWords.loading" class="meta">读取中…</div>
      <template v-else>
        <div class="tw-grid">
          <label class="tw-field">
            <span class="label">全书目标字数（字）</span>
            <input type="number" v-model="bookWords.form.value" min="3000" max="20000000" />
            <span class="meta">当前实际：{{ (bookWords.current || 0).toLocaleString("zh-CN") }} 字</span>
          </label>
        </div>
        <div style="display: flex; gap: 8px; align-items: center; margin-top: 10px;">
          <UiButton variant="primary"  :disabled="bookWords.busy" @click="saveBookWords">{{ bookWords.busy ? '保存中…' : '保存全书目标' }}</UiButton>
          <UiButton  :disabled="bookWords.busy || !bookWords.suggested"
                  title="按章数 × 单章中位填进去（不自动保存）"
                  @click="bookWords.form.value = bookWords.suggested">按推算填入</UiButton>
        </div>
        <div v-if="bookWords.msg" class="meta tl-msg"
             :style="{ color: bookWords.ok ? 'var(--ok)' : 'var(--bad)', marginTop: '6px' }">
          {{ bookWords.msg }}
        </div>
      </template>

      <!-- 章标题格式（chapter.title_format）：用户 2026-10-26 第 12 条要求“格式自定义” -->
      <h4 style="margin-top: 20px;" id="title-format">章标题格式（排版 / Word 相关）</h4>
      <div class="meta" style="line-height: 1.8; margin-bottom: 8px;">
        只影响<b>章标题行</b>（如“第10章潜七十二”→“第10章 潜七十二”），不改正文。
        <code>{n}</code> = 章号（必需，缺了会拒绝保存），<code>{title}</code> = 章名（可省略）。
        改动对<b>下一次保存 / 合并</b>生效；已生成的 docx 需重跑阶段 7。
      </div>
      <div v-if="titleFormat.loading" class="meta">读取中…</div>
      <template v-else>
        <div class="tw-grid">
          <label class="tw-field">
            <span class="label">格式</span>
            <input type="text" v-model="titleFormat.form" placeholder="第{n}章 {title}" />
            <span class="meta">效果预览：{{ titleFormatPreview || "（空）" }}</span>
          </label>
        </div>
        <div style="display: flex; gap: 8px; align-items: center; margin-top: 10px;">
          <UiButton variant="primary"  :disabled="titleFormat.busy" @click="saveTitleFormat">{{ titleFormat.busy ? '保存中…' : '保存格式' }}</UiButton>
          <UiButton  :disabled="titleFormat.busy" @click="resetTitleFormat">恢复默认</UiButton>
        </div>
        <div v-if="titleFormat.msg" class="meta tl-msg"
             :style="{ color: titleFormat.ok ? 'var(--ok)' : 'var(--bad)', marginTop: '6px' }">
          {{ titleFormat.msg }}
        </div>
      </template>

      <!-- 加强模式（chapter.enhanced_mode）：单章拆段落群生成 -->
      <h4 style="margin-top: 20px;">加强模式（单章拆段落群生成）</h4>
      <div class="meta" style="line-height: 1.8; margin-bottom: 8px;">
        开启后单章改为“章 → 段落群”分批生成（每群约 {{ enhancedMode.groupWords }} 字）：
        逐段群生成、每段群立刻写入文件（写到哪算到哪，下次接着写）、拼装成章后走同一套校验。
        <b>字数达标率更高，但每章调用次数与成本也更高</b>。关闭时整章单发。
        改动对<b>下一次运行</b>生效。
      </div>
      <!-- 联动提示（2026-10-26）：弱模型整章单发就是写不长，这是个"看不见的开关"。
           当篇幅口径已经要求 5000+ 而加强模式还关着时，必须在这里说破。 -->
      <div v-if="enhancedRecommend && targetWords.available" class="meta"
           style="margin-bottom: 8px; padding: 8px 10px; line-height: 1.8;
                  border-left: 2px solid var(--warn, #b8860b);
                  background: rgba(184, 134, 11, 0.08);">
        当前篇幅标准是单章 {{ targetWords.form.low }}–{{ targetWords.form.high }} 字，
        但加强模式关着。弱模型整章单发常常写到两三千字就收尾，再怎么重试也一样长
        （同一个模型、同一个目标，只会再短一次）。建议开启 —— 拆群后每群只背
        {{ enhancedMode.groupWords }} 字，拼起来才够。
        <br />不开启也能跑：出现字数不足时，阶段 4 会自动改用加强模式再试一次。
      </div>
      <div v-if="enhancedMode.loading" class="meta">读取中…</div>
      <template v-else>
        <div class="gate-notify-row">
          <div>
            <div class="label">加强模式（当前：{{ enhancedMode.enabled ? '已开启' : '已关闭' }}）</div>
            <div class="meta" v-if="enhancedMode.confirmArm">
              再点一次“{{ enhancedMode.enabled ? '关闭加强模式' : '确认开启' }}”才会生效 ——
              开启后每章多次调用，成本更高。
            </div>
          </div>
          <UiButton  :variant="(enhancedMode.enabled) ? 'primary' : 'default'"
                  :disabled="enhancedMode.busy" @click="toggleEnhancedMode">{{ enhancedMode.busy ? '保存中…'
              : (enhancedMode.enabled ? '关闭加强模式'
                : (enhancedMode.confirmArm ? '确认开启' : '开启（需二次确认）')) }}</UiButton>
        </div>
        <div v-if="enhancedMode.msg" class="meta tl-msg"
             :style="{ color: enhancedMode.ok ? 'var(--ok)' : 'var(--bad)', marginTop: '6px' }">
          {{ enhancedMode.msg }}
        </div>
      </template>
          </div><!-- /set-pane budget -->
          <!-- 审批门（2026-11-08，0.9.1 验收第 10/12 条）：勾上的阶段跑完停一次等你确认。
               此前只能手改 config/system.yaml，作者因此不知道阶段 3/4 为什么不停。 -->
          <div class="set-pane" v-show="settingsTab === 'approval'">
      <h4 style="margin-top: 16px;">审批门：哪些阶段跑完要停下来等你确认</h4>
      <div class="meta" style="line-height: 1.8; margin-bottom: 10px;">
        勾上的阶段跑完会停在“收件箱”，你点 <b>确认</b> 才往下走；没勾的阶段跑完直接进下一阶段。
        <b>出厂默认勾阶段 2、4、6</b>（4 = 正文写完的审稿门）。阶段 1 另外受“素材库陪跑”影响（关着的时候归并完也会停一次）。
        全部不勾 = 一路自动跑到底，中间没有确认点。
      </div>
      <div v-if="gateCfg.loading" class="meta">读取中…</div>
      <template v-else>
        <div class="gate-grid">
          <label v-for="n in 6" :key="'gate' + n" class="gate-row">
            <input type="checkbox" :checked="gateCfg.stages.includes(n)"
                   @change="toggleGateStage(n)" />
            <span>阶段 {{ n }} · {{ gateCfg.names[n] || '' }}</span>
            <span v-if="gateCfg.factory.includes(n)" class="meta">出厂默认就勾</span>
          </label>
        </div>
        <!-- 素材库陪跑 / 自主（2026-11-24）：原先只有 YAML 能改，界面上连"为什么
             阶段 1 也停了"都看不出来。放在门清单下面，因为它就是一道门。 -->
        <label class="gate-row" style="margin-top: 6px;">
          <input type="checkbox" v-model="gateCfg.material_autonomy" />
          <span>素材库自主：阶段 1 归并完不停</span>
          <span class="meta">不勾 = 归并完停一次，让你先看冲突清单（推荐）</span>
        </label>
        <div class="meta" style="margin: 8px 0 10px;">{{ gateCfg.note }}</div>
        <UiButton variant="primary"  :disabled="gateCfg.saving" @click="saveApprovalGates">{{ gateCfg.saving ? "保存中…" : "保存" }}</UiButton>
        <UiButton  :disabled="gateCfg.saving" @click="loadApprovalGates">重新读取</UiButton>
        <span v-if="gateCfg.msg" class="meta" style="margin-left: 10px;">{{ gateCfg.msg }}</span>
        <span v-if="gateCfg.error" class="meta" style="margin-left: 10px; color: var(--bad)">{{ gateCfg.error }}</span>
      </template>
          </div>

          <div class="set-pane" v-show="settingsTab === 'agent'">

      <!-- 外部协作（2026-11-24 收口到设置页）：只剩两种接法，别再叫“Agent 模式” -->
      <h4 style="margin-top: 16px;">外部协作（让外部程序驱动墨坊）</h4>
      <div class="gate-notify-row">
        <div>
          <div class="label">允许外部通过 HTTP API 调用</div>
          <div class="meta">
            推荐且唯一在维护的是 <b>DSH 专用协作</b>；其他 agent 平台走早期 MCP 通道，
            能用但<b>不保证后续维护</b>。墨坊内部不再保留内置模型调用。<br>
            ⚠️ 禁止性操作（审批 / 打回 / 归档 / 恢复 / 项目创建）仍只允许在本界面手动执行；
            外部生成的大纲与文件一律进入待审批，需你确认。
          </div>
        </div>
        <UiButton  :variant="(agentMode) ? 'on' : 'default'" @click="toggleAgentMode">{{ agentMode ? '已开启' : '已关闭' }}</UiButton>
      </div>

      <details class="perm-details" @toggle="onPermToggle">
        <summary class="meta">哪些操作外部不能代劳（后端直接 403）</summary>
        <div v-if="agentPermErr" class="error-strip">{{ agentPermErr }}</div>
        <div v-else-if="!agentPerms" class="meta">读取中…</div>
        <template v-else>
          <div class="perm-grid">
            <div>
              <h4>🚫 外部不可代劳（后端直接 403）</h4>
              <div v-for="f in agentPerms.forbidden" :key="f.path" class="perm-row">
                <code>{{ f.path }}</code><span class="meta">{{ f.why }}</span>
              </div>
            </div>
            <div>
              <h4>⚡ 可被外部驱动（经 HTTP API）</h4>
              <div v-for="i in agentPerms.internal" :key="i.path" class="perm-row">
                <code>{{ i.path }}</code><span class="meta">{{ i.why }}</span>
              </div>
            </div>
          </div>
          <div v-if="agentPerms.run_locked" class="meta" style="margin-top: 10px;">
            <b>当前运行锁：</b>
            <span v-for="(rl, i) in agentPerms.run_locked" :key="i">
              {{ rl.what }}（{{ rl.why }}）<span v-if="i < agentPerms.run_locked.length - 1">；</span>
            </span>
          </div>
        </template>
      </details>

      <!-- 花销闸（C5，2026-11-20）：外部 Agent 跑阶段要作者签额度，用完/到期自动失效 -->
      <div class="gate-notify-row" style="margin-top: 16px;">
        <div>
          <div class="label">外部 Agent 花销授权</div>
          <div class="meta">
            跑阶段 / 重写 / 审稿这些端点会<b>真调模型</b>，花的是你的额度。外部 Agent 默认不许跑，
            你需要在这里签“几次 + 几小时”，用完或到期自动失效（不用记着回来关）。<br>
            当前引擎：<b>{{ spendCfg.engine || '未知' }}</b>
            <span v-if="spendCfg.engine === 'self'">（self 只出任务书、不调模型，闸不生效）</span>
            <br>授权状态：<b :style="{ color: spendCfg.status.valid ? 'var(--ok)' : 'var(--muted)' }">{{ spendRemainText() }}</b>
          </div>
        </div>
        <div style="display: flex; gap: 6px; align-items: center; flex-wrap: wrap;">
          <input class="words-num" type="number" min="1" max="500" style="width: 78px;"
                 v-model.number="spendCfg.calls" :disabled="spendCfg.busy"
                 title="最多允许外部 Agent 跑几次花钱端点" />
          <span class="meta">次 /</span>
          <input class="words-num" type="number" min="0.1" max="72" step="0.5" style="width: 78px;"
                 v-model.number="spendCfg.hours" :disabled="spendCfg.busy"
                 title="授权有效期（小时）" />
          <span class="meta">小时内</span>
          <UiButton variant="primary"  :disabled="spendCfg.busy" @click="grantAgentSpend">授权</UiButton>
          <UiButton  :disabled="spendCfg.busy || !spendCfg.status.max_calls"
                  @click="revokeAgentSpend">撤销</UiButton>
        </div>
      </div>
      <div v-if="spendCfg.msg" class="meta tl-msg" :class="spendCfg.ok ? 'ok' : 'bad'"
           style="margin-top: 6px;">{{ spendCfg.msg }}</div>

      <!-- Agent 派发状态（P1-9: GUI 观测面） -->
      <div v-if="agentMode" style="margin-top: 8px;">
        <div class="label">最近派发任务</div>
        <div v-if="agentRuns.length === 0" class="meta">暂无派发记录</div>
        <div v-else>
          <div v-for="run in agentRuns.slice(0, 5)" :key="run.run_id"
               style="display: flex; align-items: center; gap: 8px; padding: 4px 0; border-bottom: 1px solid var(--border);">
            <span :class="['pill', run.status === 'done' ? 'st-ok' : run.status === 'error' ? 'st-failed' : 'st-running']">
              {{ run.status }}
            </span>
            <span class="meta" style="flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">
              {{ run.title || run.run_id }}
            </span>
            <span class="meta">{{ run.created_at?.slice(11, 19) || '' }}</span>
          </div>
        </div>
      </div>

      <!-- 接入其他 Agent（2026-10-06 对齐方寸“接入页”）：MCP 配置段 + kickoff -->
      <h4 style="margin-top: 16px;">接入其他 Agent（MCP 配置生成）</h4>
      <div class="meta" style="margin-bottom: 8px;">
        标准 MCP 客户端（Hermes / Claude Code / Cline / Cursor）配置一次即可接入；
        后端没启动时转接程序会<b>自动把它拉起来</b> nf_api（不想让它自动拉起就设环境变量
        <code>NF_BRIDGE_NO_AUTOSTART=1</code>）。审批/打回等禁止操作<b>不经过 MCP</b>，
        外部 Agent 拿不到 —— 这是设计，不是故障。
        <template v-if="agentConnect">
          <br>MCP 8766：
          <b :style="{ color: agentConnect.mcpListening ? 'var(--ok)' : 'var(--warn)' }">
            {{ agentConnect.mcpListening ? '监听中' : '未监听（客户端连接时自动拉起）' }}
          </b>
          · 运行形态：{{ agentConnect.packaged ? '安装版' : '源码版' }} v{{ agentConnect.version }}
        </template>
      </div>
      <div v-if="agentConnect" class="ac-block">
        <div class="ac-tabs">
          <UiButton  :variant="(acTab === 'hermes') ? 'primary' : 'default'"
                  @click="acTab = 'hermes'"
                  title="Hermes 用 YAML 配置，下面是可直接粘进配置文件的片段">Hermes（YAML）</UiButton>
          <UiButton  :variant="(acTab === 'json') ? 'primary' : 'default'"
                  @click="acTab = 'json'"
                  title="Claude Code / Cline 用 JSON 配置，下面是可直接粘进去的片段">Claude Code / Cline（JSON）</UiButton>
        </div>
        <pre class="ac-code">{{ acTab === 'hermes' ? agentConnect.yamlSnippet : agentConnect.jsonSnippet }}</pre>
        <div class="ac-actions">
          <UiButton variant="primary"  @click="copyAcSnippet">复制配置段</UiButton>
          <UiButton v-if="acTab === 'hermes'"  @click="openAgentCfg('hermes')">打开 Hermes 配置文件</UiButton>
          <template v-else>
            <UiButton  @click="openAgentCfg('claude')">打开 Claude 配置</UiButton>
            <UiButton  @click="openAgentCfg('cline')">打开 Cline 配置</UiButton>
          </template>
        </div>
        <div class="meta" style="margin-top: 4px; word-break: break-all;">
          配置文件探测（按环境根动态探测，不写死本机路径）：
          <div v-for="t in acTargetList" :key="t.id">
            · {{ t.name }}：
            <code v-if="t.detected">{{ t.configPath }}</code>
            <template v-else>未检测到（已查 {{ t.checked.length }} 处：{{ t.checked.join('；') || '环境根为空' }}）</template>
          </div>
          配置段里的路径按当前运行形态生成（安装版 = 安装目录资源，源码版 = 本仓库 .venv）；
          粘进对应客户端的 MCP 配置后重启客户端生效。
        </div>

        <div class="ac-kickoff">
          <div class="label" style="margin-top: 12px;">
            启动提示词（kickoff）—— 复制给外部 Agent 作开场白
          </div>
          <div class="meta">
            唯一来源是内置的任务书底稿；复制时自动把
            <code>&#123;&#123;PROJECT_ROOT&#125;&#125;</code> 占位符替换为项目根。
            防“AI 从头重建本项目 / 擅自绕过审批守卫”的第一道闸。
          </div>
          <textarea class="prompt-text" style="min-height: 150px; margin-top: 6px;"
                    :value="acKickoff" readonly spellcheck="false"
                    placeholder="读取中…"></textarea>
          <div class="ac-actions" style="margin-top: 6px;">
            <UiButton variant="primary"  :disabled="!acKickoff"
                    @click="copyKickoff">复制启动提示词</UiButton>
            <UiButton  @click="loadKickoff">重新读取</UiButton>
          </div>
        </div>

        <!-- 让它自装（2026-10-06 对齐方寸“🤖 让它自装”· A 路线第三渠道）：指令贴给目标 Agent，由它自己动手 -->
        <div class="ac-selfinstall">
          <div class="label" style="margin-top: 12px;">🤖 让它自装 —— 复制一段指令贴给目标 Agent，由它自己写配置并自检</div>
          <div class="ac-actions" style="margin-top: 6px;">
            <UiButton  :variant="(acSelfTarget === 'hermes') ? 'primary' : 'default'"
                    @click="acSelfTarget = 'hermes'">Hermes</UiButton>
            <UiButton  :variant="(acSelfTarget === 'claude') ? 'primary' : 'default'"
                    @click="acSelfTarget = 'claude'">Claude Code</UiButton>
            <UiButton  :variant="(acSelfTarget === 'cline') ? 'primary' : 'default'"
                    @click="acSelfTarget = 'cline'">Cline</UiButton>
            <UiButton variant="primary"  :disabled="!acSelfText" @click="copySelfInstall">复制自装指令</UiButton>
          </div>
          <textarea class="prompt-text" style="min-height: 110px; margin-top: 6px;"
                    :value="acSelfText" readonly spellcheck="false"
                    placeholder="读取中…（需先载入接入信息）"></textarea>
          <div class="meta" style="margin-top: 4px;">
            指令含：目标配置文件路径（探测到就写；未检测到会明说）+ 按该家格式生成的配置段 + 自检步骤。
            零写入 —— 绒花墨坊不代写对方的配置文件，现地操作不盲猜（方寸同款第三渠道）。
          </div>
        </div>
      </div><!-- /ac-block -->
          </div><!-- /set-pane agent -->
          <div class="set-pane" v-show="settingsTab === 'prompt'">

      <!-- 文体（决定哪些判据适用） -->
      <h4 style="margin-top: 16px;">文体（book.form）</h4>
      <div class="meta" style="margin-bottom: 8px;">
        决定<strong>哪些检查项适用</strong>：散文不会被要求“情节连贯 / 人物关系”，
        也不会被要求“小目标 / 悬念钩子”；叙事小说按全套检查项走。
        只影响之后运行的阶段，已写好的章节不会被重新判定。
      </div>
      <div class="provider-row">
        <select v-model="formPick" class="model-select" style="min-width: 260px;"
                :title="formDescribe">
          <option v-for="o in formOpts" :key="o.code" :value="o.code">
            {{ o.label }} —— {{ o.desc }}
          </option>
        </select>
        <UiButton variant="primary"  :disabled="!formPick || formPick === formCurrent"
                @click="saveForm">切换文体</UiButton>
        <span class="meta">{{ formDescribe }}</span>
      </div>
      <div v-if="formWarn" class="meta" style="color: var(--warn, #b8860b); margin-top: 4px;">
        ⚠ {{ formWarn }}
      </div>
      <div v-if="formPick && formOpts.find(o => o.code === formPick && o.style_wired === false)"
           class="meta" style="margin-top: 4px;">
        注意：该文体的**写法指导**尚未接入 —— 检查项会按文体生效，但写作提示词仍按叙事来写。
      </div>

      <!-- 用户风格笔记 -->
      <h4 style="margin-top: 16px;">用户风格笔记（book.style_notes）</h4>
      <div class="meta" style="margin-bottom: 8px;">
        手动补充的风格要求，与范文自动分析结论叠加注入写作（阶段4）与润色（阶段6）；
        冲突时以本节为准。留空则完全不注入。
      </div>
      <textarea class="prompt-text" style="min-height: 110px;" v-model="styleNotes"
                @input="styleNotesDirty = true" spellcheck="false"
                placeholder="例如：多用短句，少用形容词；对话带点方言味，避免书面腔…"></textarea>
      <div class="provider-row" style="margin-top: 6px;">
        <span class="meta">共 {{ styleNotes.length }} 字符（上限 4000）</span>
        <span v-if="styleNotesDirty" class="pill st-gate">已修改</span>
        <span class="spacer"></span>
        <UiButton  @click="loadStyleNotes">重新读取</UiButton>
        <UiButton variant="primary"  :disabled="!styleNotesDirty" @click="saveStyleNotes">保存笔记</UiButton>
      </div>

      <!-- 写作预设（2026-10-21，roadmap 10.3）：多套写作要求存档与切换 -->
      <WritingPresetsPanel @say="say" />

      <!-- 提示词模板编辑器 -->
      <h4 style="margin-top: 16px;">提示词模板（七个阶段各一份）</h4>
      <div class="meta" style="margin-bottom: 8px;">
        直接编辑阶段提示词；保存前会自动留底旧版（可回滚），下次运行对应阶段生效。
        <br>改坏了可以两步退回去：<b>回滚到此版本</b>（取你自己的历史备份）或
        <b>还原出厂默认</b>（取随包固化、你改不到的出厂版；只有它能在
        “history 被滚动淘汰 / 用外部编辑器手改 / 升级覆盖”之后救回来）。
      </div>
      <div class="prompt-editor">
        <div class="prompt-list">
          <div v-for="p in promptFiles" :key="p.name"
               class="prompt-item" :class="{ on: p.name === promptName }"
               :title="p.name + ' · ' + p.modified"
               @click="openPrompt(p.name)">
            <span class="pill st-done">S{{ p.stage }}</span>
            <span class="prompt-name">{{ p.name }}</span>
            <span class="spacer"></span>
            <span class="prompt-size">{{ p.size }}B</span>
          </div>
          <div v-if="!promptFiles.length" class="empty">未发现模板文件</div>
        </div>
        <div class="prompt-main">
          <div class="prompt-bar">
            <b>{{ promptName || "未选择模板" }}</b>
            <span v-if="promptDirty" class="pill st-gate">已修改</span>
            <span v-if="promptLoading" class="pill st-running">读取中</span>
            <span v-if="promptModified" class="prompt-size">最后修改 {{ promptModified }}</span>
            <span class="spacer"></span>
            <UiButton  :disabled="!promptName || promptLoading" @click="loadPromptList">刷新列表</UiButton>
            <UiButton  :disabled="!promptName || promptLoading" @click="openPrompt(promptName)">放弃修改</UiButton>
            <UiButton  :disabled="!promptName || !hasFactory(promptName) || factoryIdentical(promptName)"
                    :title="!hasFactory(promptName) ? '随包版本里没有这一份的出厂副本' : (factoryIdentical(promptName) ? '当前已与出厂默认一致' : '用随包的出厂版覆盖当前内容（当前版会先存进 history）')"
                    @click="restorePromptFactory">还原出厂默认</UiButton>
            <UiButton variant="primary"  :disabled="!promptName || !promptDirty" @click="savePrompt">保存</UiButton>
          </div>
          <textarea class="prompt-text" v-model="promptContent" @input="promptDirty = true"
                    :disabled="!promptName" spellcheck="false"
                    placeholder="从左侧列表选择一个模板文件…"></textarea>
          <div class="meta" style="display: flex; gap: 8px; align-items: center; flex-wrap: wrap;">
            <span>共 {{ promptContent.length }} 字符</span>
            <!-- 保底状态（2026-10-31）：改坏之前就要知道"能不能还原" -->
            <template v-if="promptName">
              <span v-if="!hasFactory(promptName)" class="pill st-gate"
                    title="随包版本里没有这一份的出厂副本——别把它改坏，history 只在你保存过之后才有留档">
                无出厂副本
              </span>
              <span v-else-if="factoryIdentical(promptName)" class="pill st-done">= 出厂默认</span>
              <span v-else class="pill st-running"
                    :title="'出厂 ' + (promptFactory[promptName]?.diff?.factory_lines ?? '?') + ' 行 / 当前 ' + (promptFactory[promptName]?.diff?.current_lines ?? '?') + ' 行'">
                已被修改（有出厂保底）
              </span>
            </template>
            <template v-if="promptBackups.length">
              <span>· 历史备份 {{ promptBackups.length }} 份（最多留 50 份）</span>
              <select v-model="promptBackupSel" class="model-select" style="max-width: 260px;">
                <option value="">选择要回滚的版本…</option>
                <option v-for="b in promptBackups.slice().reverse()" :key="b" :value="b">{{ b }}</option>
              </select>
              <UiButton  :disabled="!promptBackupSel"
                      @click="restorePrompt(promptBackupSel)">回滚到此版本</UiButton>
            </template>
            <span v-else>· 暂无历史备份（首次保存后才会有）</span>
          </div>
        </div>
      </div>
      <!-- 设定目录（2026-11-03）：产品级的通用做法 —— 目录名全部取自用户自己的库，
           代码里不出现任何具体目录名（换个人、换个库都不废）。 -->
      <VaultDirsPanel :api="api" />
      <!-- 知识库扫描面（2026-10-24）：目录名取自用户库本身，勾选排除 ——
           代码不猜任何库结构（曾因把某个真实库的目录名当通例写进代码而返工） -->
      <h4 style="margin-top: 16px;">知识库（Obsidian 库 / 存 markdown 的文件夹）</h4>

      <!-- 库路径（2026-10-31 补）：此前只能手改 yaml，第一次接库的人根本走不通 -->
      <div class="vault-path-box">
        <div class="eng-head" style="margin-bottom: 6px;">
          <span class="eng-label">库在哪</span>
          <span class="meta" v-if="vaultCfg.data && vaultCfg.data.configured">
            共 {{ vaultCfg.data.md_count }} 篇 markdown
            <span v-if="vaultCfg.data.truncated">（超过 2 万，只数到这里）</span>
            <span v-if="vaultCfg.data.looks_like_obsidian">· 是 Obsidian 库</span>
            <span v-else>· 没看到 .obsidian（普通文件夹也能用）</span>
          </span>
          <span class="meta" v-else>还没填 —— 填了才能扫描与导入设定集</span>
        </div>
        <div class="vault-path-row">
          <input v-model="vaultCfg.path" class="vault-path-input"
                 placeholder="知识库根目录（绝对路径；不确定就点“选文件夹”）"
                 @keyup.enter="saveVaultPath" />
          <UiButton  :disabled="vaultCfg.busy" @click="pickVaultDir">选文件夹…</UiButton>
          <UiButton variant="primary"  :disabled="vaultCfg.busy || !vaultCfg.path.trim()"
                  @click="saveVaultPath">{{ vaultCfg.busy ? "保存中…" : "保存路径" }}</UiButton>
          <UiButton  :disabled="vaults.busy || !vaultCfg.path.trim()"
                  title="把上面这个目录登记进“我的库”（多库同时读要先在列表里）"
                  @click="addVaultEntry">加入我的库</UiButton>
          <UiButton v-if="vaultCfg.data && vaultCfg.data.configured" 
                  :disabled="vaultCfg.busy" @click="clearVaultPath">清空</UiButton>
        </div>
        <div class="meta" style="margin-top: 6px;">
          <b>只读</b>：绒花墨坊只读你的笔记，从不写入这个目录（导出的字条落在项目沙盒里）。
          这份路径只保存在本机设置里（不进 Git，不会带到别人机器上）。
        </div>
        <div class="meta tl-msg" :class="vaultCfg.ok ? 'ok' : 'bad'"
             v-if="vaultCfg.msg">{{ vaultCfg.msg }}</div>
      </div>

      <!-- 我的库（2026-11-07 改 B 模型）：多库同时读，当前库永远参与 -->
      <div class="vault-list-box" v-if="vaults.items.length">
        <div class="eng-head" style="margin-bottom: 6px;">
          <span class="eng-label">我的库</span>
          <span class="meta">共 {{ vaults.items.length }} 个 ·
            <template v-if="vaults.model === 'multi'">
              <b>同时读 {{ vaults.activeCount }} 个</b>（当前库 + 已启用的库）
            </template>
            <template v-else>
              <b>单库模式：一次只有一个生效</b>（切换只换“当前用哪个”）
            </template>
            · 只改扫描范围，笔记文件不动</span>
          <span class="spacer"></span>
          <UiButton  :disabled="vaults.busy"
                  @click="setVaultModel(vaults.model === 'multi' ? 'single' : 'multi')">{{ vaults.model === 'multi' ? '改成单库模式' : '改成多库同时读' }}</UiButton>
          <UiButton  :disabled="vaults.busy" @click="checkVaultConflicts">检查同名冲突</UiButton>
        </div>
        <div v-for="it in vaults.items" :key="it.path" class="vault-item"
             :class="{ 'on': it.current, 'gone': !it.exists, off: !it.active }">
          <div class="vault-item-main">
            <div class="vault-item-name">
              {{ it.name }}
              <span v-if="it.current" class="vault-badge">正在使用</span>
              <span v-else-if="it.active" class="vault-badge">参与扫描</span>
              <span v-else class="vault-badge bad">已停用</span>
              <span v-if="!it.exists" class="vault-badge bad">目录不在了</span>
            </div>
            <div class="vault-item-path">{{ it.path }}</div>
          </div>
          <span class="meta" v-if="it.skip_dirs && it.skip_dirs.length">
            排除 {{ it.skip_dirs.length }} 个目录
          </span>
          <UiButton v-if="vaults.model === 'multi' && !it.current" 
                  :disabled="vaults.busy || !it.exists" @click="toggleVault(it)">{{ it.enabled ? '停用' : '启用' }}</UiButton>
          <UiButton v-if="!it.current"  :disabled="vaults.busy || !it.exists"
                  @click="switchVault(it)">切到这个库</UiButton>
          <UiButton v-if="!it.current"  :disabled="vaults.busy"
                  @click="removeVault(it)">移出列表</UiButton>
        </div>
        <div class="meta tl-msg" :class="vaults.ok ? 'ok' : 'bad'"
             v-if="vaults.msg">{{ vaults.msg }}</div>
        <div v-if="vaults.scan" class="meta" style="margin-top: 6px;">
          扫描面：角色 {{ vaults.scan.counts.characters }} · 世界观 {{ vaults.scan.counts.world }}
          · 年表 {{ vaults.scan.counts.timeline }}
          <template v-if="(vaults.scan.dead_roots || []).length">
            · <b class="bad">{{ vaults.scan.dead_roots.length }} 个书签目录不在了</b>
          </template>
          <div v-for="c in (vaults.scan.conflicts || []).slice(0, 8)"
               :key="c.name + c.kind" class="meta">
            同名“{{ c.name }}”：用 {{ c.kept }} 的，忽略 {{ c.dropped }} 的
          </div>
          <div v-if="(vaults.scan.conflicts || []).length > 8" class="meta">
            …另有 {{ vaults.scan.conflicts.length - 8 }} 条，完整清单在 data 里
          </div>
        </div>
      </div>

      <div class="meta" style="margin: 12px 0 8px;">
        <b>你接入并启用的库就是你选择信任的数据源</b>：写作时会从<b>当前库 + 已启用的库</b>里
        检索你定稿的设定。下面列出<b>当前库</b>扫到的目录 ——
        <b>勾掉的目录不进检索</b>（比如参考作品、草稿区）。目录名取自你的库本身，
        不需要改任何配置文件。每个库的排除项各自独立保存。
        <br>只接入你信任的目录：未排除的笔记会被读取，并可能作为提示词发给模型服务；
        API Key、密码、令牌等密钥和隐私信息不要放进读取路径。
      </div>
      <div v-if="vaultScan.loading" class="meta">读取中…</div>
      <div v-else-if="!vaultScan.data || !vaultScan.data.configured" class="meta">
        还没有库路径 —— 在上面“库在哪”填好并保存，这里就会列出扫描面。
        <UiButton  @click="loadVaultScan" style="margin-left: 8px;">重新读取</UiButton>
      </div>
      <!-- 三态（2026-11-05）：没启用 / 启用了但五类目录都没配 / 正常。
           旧版把“没配”也当故障，每次跑流水线刷三条警告（试跑 P2-4）。 -->
      <div v-else-if="vaultScan.data.state === 'unconfigured'" class="meta vault-state-warn">
        库路径有了，但<b>五类目录一个都没配</b> —— 写作时不会从库里注入任何词条
        （不是故障）。去上面的“设定目录”逐类点选，或让 AI 扫一遍给提案。
      </div>
      <template v-else>
        <div class="meta" style="margin-bottom: 6px;">
          共 <b>{{ vaultScan.data.total }}</b> 篇，其中
          <b>{{ vaultScan.data.scanned }}</b> 篇进入检索范围
          <span v-if="vaultScan.data.root_files">
            （另有 {{ vaultScan.data.root_files }} 篇在库根目录，不在任何子目录下）</span>
        </div>
        <div class="vault-dir-list">
          <label v-for="d in vaultScan.data.top_dirs" :key="d.name" class="vault-dir-row"
                 :class="{ 'is-excluded': d.excluded }">
            <!-- C3（2026-11-20）：默认排除项也能取消勾选，但**点的时候先问一句** ——
                 取消默认通常是想错了（以为在加白名单），真放开会把 .obsidian 里的
                 配置当设定读。沙盒目录恒排除，勾选框禁用并说明原因。 -->
            <input type="checkbox" :value="d.name"
                   :checked="vaultScan.exclude.includes(d.name)"
                   :disabled="isVaultSandbox(d.name)"
                   @change="toggleVaultDir(d, $event)" />
            <span class="vault-dir-name">{{ d.name }}</span>
            <span class="meta">{{ d.no_md ? '无 .md' : d.files + ' 篇' }}</span>
            <span class="meta" v-if="isVaultSandbox(d.name)">· 沙盒目录，恒排除（系统自己写回的文件，不可放开）</span>
            <span class="meta" v-else-if="isVaultDefaultSkipped(d.name) && !d.excluded"
                  style="color: var(--warn)">· 已放开系统默认（提交时会再确认一次）</span>
            <span class="meta" v-else-if="isVaultDefaultSkipped(d.name)">· 系统默认排除</span>
            <span class="meta" v-else-if="d.excluded">· 你已排除</span>
            <span class="meta" v-else-if="d.partial" style="color: var(--warn)">
              · 含被排除的子目录<template v-if="(d.nested_skip || []).length">（{{ d.nested_skip.join('、') }}）</template>
            </span>
          </label>
          <div v-if="!vaultScan.data.top_dirs || !vaultScan.data.top_dirs.length"
               class="meta">（库里没有子目录，只有根目录下的散页）</div>
        </div>
        <div class="vault-custom-box">
          <div class="meta">
            还可以自定义要排除的文件夹名（按名字匹配：库里<b>任意层级</b>的同名文件夹都会排除；
            不需要先出现在上面的顶层清单里）。
          </div>
          <div class="vault-custom-row">
            <input v-model="vaultScan.draft" class="vault-path-input vault-custom-input"
                   placeholder="文件夹名（如：草稿）" @keyup.enter="addVaultCustomSkip" />
            <UiButton :disabled="!vaultScan.draft.trim()" @click="addVaultCustomSkip">添加排除</UiButton>
          </div>
          <div v-if="vaultCustomExcludes.length" class="vault-custom-tags">
            <span v-for="n in vaultCustomExcludes" :key="n" class="vault-chip">
              {{ n }}
              <button type="button" class="vault-chip-x"
                      :aria-label="'移除排除：' + n" :title="'从排除清单移除 ' + n"
                      @click="removeVaultCustomSkip(n)">×</button>
            </span>
          </div>
        </div>
        <div style="display: flex; gap: 8px; margin-top: 8px; align-items: center; flex-wrap: wrap;">
          <UiButton variant="primary"  :disabled="vaultScan.busy" @click="saveVaultSkip">保存排除项</UiButton>
          <UiButton  :disabled="vaultScan.busy" @click="loadVaultScan">重新扫描</UiButton>
          <span class="meta tl-msg" :class="vaultScan.ok ? 'ok' : 'bad'"
                v-if="vaultScan.msg">{{ vaultScan.msg }}</span>
        </div>
      </template>
      <!-- 词表（B1，2026-11-06）：病灶词 / 合规词此前只能改配置文件，
           作者改完看不见生效没有。放在这里（风格与提示词）因为它决定“机器怎么看你的文字”。 -->
      <WordlistsPanel :api="api" @say="say" />
          </div><!-- /set-pane prompt -->
          <div class="set-pane" v-show="settingsTab === 'word'">

      <!-- Word 成品模板（件五 GUI 入口，立项契约修订 1：“用户永远不会用终端”） -->
      <h4 style="margin-top: 16px;">Word 成品模板（templates/*.dotx）</h4>
      <div class="meta" style="margin-bottom: 8px;">
        阶段7 用它生成成品 docx —— 换模板就是换整本书的版式（页面 / 标题层级 /
        字体行距 / 目录域）。把 <code>.dotx</code> 或 <code>.docx</code> 放进模板目录，
        这里点“重新读取”即可选到；选定后会存进项目设置（旧版自动留底），下次跑阶段7 生效。
      </div>
      <div class="bp-field">
        <label>当前模板</label>
        <select class="model-select" style="max-width: 460px;" v-model="wordTplPick"
                :disabled="wordTplLoading" @change="wordTplDirty = true">
          <option v-if="wordTpl.current && !wordTpl.current_exists" :value="wordTpl.current">
            {{ wordTpl.current }}（文件不在 templates/）
          </option>
          <option v-for="f in wordTpl.files" :key="f.path" :value="f.path">
            {{ f.name }}（{{ Math.round(f.size / 1024) }}KB · {{ f.mtime }}）
          </option>
          <option v-if="!wordTpl.files.length && !wordTpl.current" value="">
            （templates/ 下没有模板文件）
          </option>
        </select>
      </div>
      <div class="provider-row" style="margin-top: 6px;">
        <span class="meta">{{ wordTpl.files.length }} 个模板 · 字段 book.word_template</span>
        <span v-if="wordTplDirty" class="pill st-gate">已修改</span>
        <span class="spacer"></span>
        <UiButton  :disabled="wordTplLoading" @click="loadWordTemplate">重新读取</UiButton>
        <UiButton  @click="openTemplatesDir" title="在文件管理器里打开模板目录，把新模板放进去">打开模板目录</UiButton>
        <UiButton  @click="resetWordTemplate"
                title="恢复为出厂模板（旧配置自动备份）">恢复默认</UiButton>
        <UiButton variant="primary"  :disabled="!wordTplDirty" @click="applyWordTemplate">应用</UiButton>
      </div>
      <div v-if="wordTplLoading" class="meta" style="margin-top: 6px;">读取中…</div>
      <div v-else-if="wordTplMsg" class="meta" style="margin-top: 6px;">{{ wordTplMsg }}</div>
      <div class="meta" style="margin-top: 8px; opacity: 0.75;">
        出口校验：成品与模板逐项核对（占位符 / 章节层级 / 样式逐字一致 / 页面设置），
        基线就是这里选的这份模板。出厂默认：{{ wordTpl.default || "（读取中…）" }}。
      </div>

      <!-- 成品水印（2026-12-29）：做在 Word 页眉，PDF 仍由用户自己另存 -->
      <h4 style="margin-top: 16px;">成品水印（版权声明）</h4>
      <div class="meta" style="margin-bottom: 8px;">
        导出 Word 时自动在全文每页加一行淡灰色斜水印（写在页眉里，正文不动）；
        留空 = 不加。水印跟着 Word 走，另存为 PDF 时也会保留 —— 墨坊不直接导出 PDF。
      </div>
      <div class="bp-field">
        <label>水印文字</label>
        <input class="text-input" style="width: 460px; max-width: 100%;" v-model="wmText"
               maxlength="80" placeholder="例如：样稿 · 水印"
               @keyup.enter="saveWatermarkText" />
      </div>
      <div class="provider-row" style="margin-top: 8px;">
        <span class="meta">字段 book.watermark_text · 每本书各存一份；留空关闭</span>
        <span class="spacer"></span>
        <UiButton variant="primary" :disabled="wmBusy" @click="saveWatermarkText"
                  style="margin-left: 8px;">
          {{ wmBusy ? "保存中…" : "保存水印" }}
        </UiButton>
      </div>
      <div v-if="wmMsg" class="meta" style="margin-top: 8px;">{{ wmMsg }}</div>

      <!-- 成品标点修复（2026-12-06）：最后一道标点闸，默认开 -->
      <PunctFixCard :api="api" @say="say" />
          </div><!-- /set-pane word -->
          <div class="set-pane" v-show="settingsTab === 'general'">

      <!-- 导航布局（2026-12-02 · 作者问卷 S9 定案：预设分组 + 组内自定义排序） -->
      <h4 style="margin-top: 16px;">导航布局</h4>
      <div class="meta" style="margin-bottom: 8px;">
        导航上放哪些、什么顺序，都在这里改。改完立刻生效，不用重启。
      </div>
      <NavLayoutPanel :api="api" @say="say" @change="onNavLayoutChange" />

      <!-- 外观配置 -->
      <h4 style="margin-top: 16px;">外观配置</h4>
      <div class="meta" style="margin-bottom: 8px;">主题与字号即时生效，自动保存。</div>

      <div class="bp-field">
        <label>主题颜色</label>
        <div class="theme-group">
          <div class="theme-group-title">亮色主题</div>
          <div class="theme-swatches">
            <button
              v-for="t in lightThemes"
              :key="t.id"
              class="theme-swatch"
              :class="{ on: theme === t.id }"
              :style="{ background: t.color }"
              :title="t.name"
              @click="setTheme(t.id)"
            >
              <span v-if="theme === t.id" class="theme-check">✓</span>
            </button>
          </div>
        </div>
        <div class="theme-group">
          <div class="theme-group-title">暗色主题</div>
          <div class="theme-swatches">
            <button
              v-for="t in darkThemes"
              :key="t.id"
              class="theme-swatch"
              :class="{ on: theme === t.id }"
              :style="{ background: t.color }"
              :title="t.name"
              @click="setTheme(t.id)"
            >
              <span v-if="theme === t.id" class="theme-check">✓</span>
            </button>
          </div>
        </div>
        <div class="theme-current meta">当前：<b>{{ themeName }}</b>（颜色只是皮，不影响正文与数据）</div>
      </div>

      <div class="bp-field">
        <label>字号（{{ fontSize }}px）</label>
        <div class="font-size-control">
          <UiButton  @click="setFontSize(Math.max(10, fontSize - 1))">A-</UiButton>
          <input
            type="range"
            min="10"
            max="20"
            :value="fontSize"
            @input="setFontSize(parseInt($event.target.value))"
            class="font-slider"
          />
          <UiButton  @click="setFontSize(Math.min(20, fontSize + 1))">A+</UiButton>
        </div>
      </div>

      <!-- 自动更新 -->
      <h4 style="margin-top: 16px;">自动更新</h4>
      <div class="provider-row">
        <span class="art-path">{{ updateStatus }}</span>
        <span class="spacer"></span>
        <UiButton  @click="checkForUpdates" :disabled="checkingUpdate"
                :title="updaterDev ? '开发模式不支持自动更新（仅安装版可用）' : '向 GitHub 查询是否有新版本'">{{ checkingUpdate ? "检查中…" : "检查更新" }}</UiButton>
        <UiButton  @click="openReleases" title="在浏览器打开 GitHub Releases 手动下载">下载新版本</UiButton>
        <UiButton v-if="updateReady" variant="primary"  @click="quitAndInstall">重启安装</UiButton>
      </div>
      <div v-if="updaterDev || !updaterInitialized" class="meta" style="margin-top: 4px; opacity: 0.75;">
        这台机器上的自动更新没启用（{{ updaterDev ? "开发模式" : "安装方式不支持" }}）；
        请用“下载新版本”手动更新 —— 你的数据都存在本机，覆盖安装不会丢。
      </div>
      <div v-else-if="!updateReady" class="meta" style="margin-top: 4px; opacity: 0.75;">
        自动更新走 GitHub Releases：检查到新版本会自动下载，完成后这里出现“重启安装”。
      </div>
      <div v-if="updateProgress > 0 && updateProgress < 100" class="meta" style="margin-top: 4px;">
        下载进度: {{ updateProgress.toFixed(1) }}%
      </div>
          </div><!-- /set-pane general -->
          <div class="set-pane" v-show="settingsTab === 'diag'">

      <!-- 运行状态与排查（2026-10-06 对齐方寸“🩺 诊断”—— 像样的调试入口）
           2026-11-20 重写：原文整页是开发者面板（代码根 / 数据根 / 父进程 PID /
           项目根来源 / DevTools）。作者看不懂，也不需要 —— 他要的是
           “程序在不在跑、日志在哪、怎么重开”三件事。程序路径与 PID 收进
           下面的“显示开发者选项”，默认不印在页面上。 -->
      <h4 style="margin-top: 16px;">运行状态与排查</h4>
      <div class="meta" style="line-height: 1.8; margin-bottom: 8px;">
        程序：{{ dbg ? (dbg.packaged ? '安装版' : '源码版') + ' v' + dbg.version : '读取中…' }}
        · 后台服务：<b :style="{ color: dbg && dbg.apiHealthy ? 'var(--ok)' : 'var(--bad)' }">
          {{ dbg ? (dbg.apiHealthy ? '正常' : '没连上') : '…' }}</b>
        <br>你的数据在：<code>{{ dbg ? dbg.projectRoot : '-' }}</code>
        <br>运行日志在：<code>{{ dbg ? dbg.logPath : '-' }}</code>
        <template v-if="devMode && dbg">
          <br>程序文件在：<code>{{ dbg.codeRoot }}</code>
          · 子进程 PID {{ dbg.apiChildPid || '无（端口由别的进程服务）' }}
          · 项目根来源 {{ dbg.projectRootSource }}
        </template>
      </div>
      <div class="ac-actions" style="margin-top: 0;">
        <UiButton  @click="openRunLog">查看运行日志（400 行）</UiButton>
        <UiButton  @click="openBackendLog">打开日志文件</UiButton>
        <UiButton  @click="loadDebugInfo">刷新</UiButton>
        <UiButton  @click="copyDiagnostics">复制排查信息</UiButton>
        <UiButton  :disabled="isRunning" @click="restartBackend"
                :title="isRunning ? '正在写作，重启会打断当前这一章' : '把后台服务关掉重开（约 3-15 秒）'">重启后台服务</UiButton>
        <UiButton v-if="devMode"  @click="toggleDevtools" title="快捷键 Ctrl+Shift+I 或 F12">开发者工具</UiButton>
      </div>
      <div class="meta" style="margin-top: 4px; opacity: 0.75;">
        卡住了就按这个顺序来：先“查看运行日志”看它停在哪一步 → 还是不明白就把
        “复制排查信息”的内容贴给协助者 → 仍然不行再“重启后台服务”。
      </div>
      <div class="meta" style="margin-top: 14px;">
        <label style="display: inline-flex; align-items: center; gap: 6px; cursor: pointer;">
          <input type="checkbox" :checked="devMode" @change="setDevMode" />
          显示开发者选项（程序文件路径、开发者工具）
        </label>
      </div>

      <!-- 出厂内容（0.6.7 出厂/用户数据分治）：样例书曾被试跑搬进真实工作区，
           与用户自写的素材卡无标记可分辨 —— 这里把“机器发的”摊出来给用户看。 -->
      <h4 style="margin-top: 16px;">出厂内容</h4>
      <div class="meta" style="line-height: 1.8; margin-bottom: 8px;">
        <template v-if="factory && !factory._error">
          出厂清单：<b>{{ factory.manifest
            ? (factory.manifest.count + ' 个文件（版本 v' + factory.manifest.seed_version + '）')
            : '还没铺开（源码运行时不铺，或工作区还没第一次启动）' }}</b>
          · 样例目录：<b :style="{ color: factory.sample_root_exists ? 'var(--ok)' : 'var(--bad)' }">
            {{ factory.sample_root_exists ? '已随包' : '未找到' }}</b>
          <br>样例匹配：<b :style="{ color: (factory.match_count || 0) > 0 ? 'var(--warn)' : 'var(--ok)' }">
            {{ factory.match_count || 0 }} 个</b>
          <span v-if="!(factory.match_count || 0)">（未检出与出厂示例一致的文件）</span>
          <div v-if="(factory.match_count || 0)"
               style="max-height: 168px; overflow: auto; margin-top: 4px; padding: 6px 8px;
                      border: 1px solid var(--border); border-radius: 6px;">
            <div v-for="m in (factory.matches || []).slice(0, 20)" :key="m.path"
                 style="display: flex; gap: 8px; justify-content: space-between;">
              <code>{{ m.path }}</code>
              <span class="meta" style="white-space: nowrap;">同 {{ m.sample_rel }}</span>
            </div>
            <div v-if="(factory.match_count || 0) > 20" class="meta" style="margin-top: 4px;">
              … 其余 {{ factory.match_count - 20 }} 条未列出（本次最多显示 20 条）
            </div>
          </div>
        </template>
        <template v-else-if="factory && factory._error">读取失败：{{ factory._error }}</template>
        <template v-else>读取中…</template>
      </div>
      <div class="ac-actions" style="margin-top: 0;">
        <UiButton  @click="loadFactory">刷新出厂盘点</UiButton>
        <!-- 这一个保留裸 button：它的 :disabled 里含 `>`（match_count > 0），
             换 UiButton 时被单行正则截断过一次（App.vue:8696 编译失败）。
             属性里有 `>` 的按钮不交给脚本，手工改。 -->
        <button class="mini danger" @click="openFactoryClean"
                :disabled="!factory || !(factory.match_count > 0) || facDlg.busy"
                :title="!(factory && factory.match_count > 0)
                  ? '没有与出厂示例逐字节一致的文件，无可清理项'
                  : '把这些文件移入回收站（保留原相对路径，可手工捞回）'">
          清理出厂样例
        </button>
      </div>

          </div><!-- /set-pane diag -->
          <div class="set-pane" v-show="settingsTab === 'help'">
      <!-- 内置手册（2026-10-31）：用户要求"这些东西应该写在手册里持久化备查" -->
      <HelpPanel />
          </div><!-- /set-pane help -->
        </div><!-- /set-panes -->
      </div><!-- /set-layout -->
    </section>

    <!-- 导出面板（P3 多平台发布） -->
    <section v-if="tab === 'export'" class="card">
      <div class="card-head">
        <h3>多平台导出</h3>
        <span class="meta">Markdown 分卷 + Word 成品</span>
        <!-- 2026-11-05（试跑第 22 条）：作者三次找不到“章标题长什么样在哪改”。
             成品旁边给一句路径，比只在设置页里埋一个 h4 有用。 -->
        <span class="spacer"></span>
        <UiButton  @click="switchTab('settings')"
                title="章标题长什么样（第10章 潜七十二 / 第10章潜七十二）在“设置 → 章标题格式”">改章标题样式</UiButton>
      </div>

      <div class="export-grid">
        <!-- 导出配置 -->
        <div class="export-panel">
          <h4>导出配置</h4>

          <div class="bp-field">
            <label>导出格式</label>
            <select v-model="exportCfg.format" class="bp-select">
              <option value="both">Markdown + Word（双格式）</option>
              <option value="md">仅 Markdown</option>
              <option value="docx">仅 Word</option>
            </select>
          </div>

          <div v-if="exportCfg.format !== 'docx'" class="bp-field">
            <label>每卷章节数（仅 Markdown 分卷）</label>
            <input v-model.number="exportCfg.volSize" type="number" min="1" max="30" class="bp-input" />
          </div>

          <div class="bp-field">
            <label>
              <input type="checkbox" v-model="exportCfg.includeFrontmatter" />
              包含章首信息（书名、章号、作者等）
            </label>
          </div>

          <UiButton variant="primary"  :disabled="exporting" @click="runExport">{{ exporting ? '导出中...' : '开始导出' }}</UiButton>

          <div v-if="exportMsg" class="meta" style="margin-top: 8px;">{{ exportMsg }}</div>
        </div>

        <!-- 最近导出：读 output/ 的实际内容（含 orchestrator 跑阶段 7/8 的产物） -->
        <div class="export-panel">
          <h4>最近导出</h4>
          <div v-if="!exportHistory.length" class="bp-empty">
            还没有成品 —— 跑阶段 7（Word）或阶段 8（Markdown），或点上面的“开始导出”
          </div>
          <div v-for="h in exportHistory" :key="h.rel || h.path" class="export-history-item">
            <span class="export-time">{{ h.mtime_text }}</span>
            <span class="export-meta">
              {{ h.kind === 'word' ? 'Word 成品' : ('Markdown · ' + (h.files || 0) + ' 个分卷文件') }}
              · {{ h.name }}
            </span>
            <UiButton  @click="openExportDir(h.rel || h.path)">打开目录</UiButton>
            <!-- 2026-11-02（不可用清单第 9 条）：成品比源稿旧时必须自己说出来。
                 原来只有判定报告有 stale，成品侧一声不响 —— 用户改了正文还以为导出的是新的。 -->
            <div v-if="h.stale" style="flex-basis:100%; margin-top:6px; font-size: 13px; color: var(--warn); line-height:1.6;">
              ⚠ {{ h.stale_note }}
              <UiButton  style="margin-left:8px;" @click="runPublish">按当前稿重新生成</UiButton>
            </div>
          </div>
        </div>
      </div>
    </section>

    <!-- 旧段落池（2026-11-14，P1=A）：归档书里的合格段落，作者查了才用。 -->
    <ParagraphPoolPanel v-if="tab === 'materials'" @say="say" />

    <!-- 素材管理（A1 P0） -->
    <section v-if="tab === 'materials'" class="card">
      <div class="card-head mat-head">
        <h3>素材管理（materials/raw/）</h3>
        <span class="meta mat-count">{{ materials.length }} 个素材</span>
        <span class="spacer"></span>
        <div class="mat-head-actions">
          <UiButton  @click="addMaterial">添加素材</UiButton>
          <UiButton  @click="importTavern"
                  title="导入酒馆（SillyTavern）角色卡 .png/.json 或世界书 .json，落成 materials/raw 的素材卡；同名不覆盖">导入酒馆资料</UiButton>
          <UiButton  @click="newMaterialOpen = !newMaterialOpen">新建素材</UiButton>
          <!-- 撤回（2026-11-05，试跑第 6 条）：作者误拖后“狂按撤回键无效”。
               这里给一个真的撤回栈：移动搬回原目录、删除从回收站搬回。 -->
          <button class="mini" :disabled="matBusy || !matUndo.length"
                  :title="matUndo.length ? ('撤回：' + matUndo[0].label + ' ' + matUndo[0].count + ' 个文件') : '暂无可撤回的操作'"
                  @click="matUndoLast">
            ↶ 撤回上一步<span v-if="matUndo.length" class="meta">（{{ matUndo.length }}）</span>
          </button>
          <UiButton variant="primary"  @click="openReMerge('normal')">触发重归并</UiButton>
          <UiButton  @click="loadMaterials">刷新</UiButton>
        </div>
      </div>

      <!-- 索引与实物对账（2026-11-05）：素材目录里常混着 `00_大纲收束索引.md`、
           `碎片填充计划.md` 这类登记表，声称的篇数/日期和盘上实物对不上。管线读素材
           一律扫文件系统（登记表不参与生产），但作者看索引会以为素材齐了 —— 这里
           在页首明说“以实物为准”，差异明细可展开。 -->
      <div v-if="materialReconcile && materialReconcile.verdict !== 'no_meta'"
           style="margin-bottom: 12px; padding: 8px 10px; border-radius: 8px; line-height: 1.7;"
           :style="{ border: '1px solid var(--border)',
                     borderLeft: '3px solid ' + (materialReconcile.verdict === 'mismatch' ? 'var(--warn)' : 'var(--ok)') }">
        <div v-if="materialReconcile.verdict === 'mismatch'">
          <b style="color: var(--warn);">索引与实物不一致</b>
          <span class="meta" style="margin-left: 8px;">以实物为准 —— 流水线读素材只看文件夹里的文件，登记表不参与生产</span>
          <UiButton  style="margin-left: 8px;" @click="reconcileOpen = !reconcileOpen">{{ reconcileOpen ? '收起明细' : '看明细' }}</UiButton>
          <div class="meta" style="margin-top: 4px;">{{ materialReconcile.summary }}</div>
          <div v-if="reconcileOpen" style="margin-top: 8px; font-size: 13px;">
            <div v-for="m in materialReconcile.meta_files" :key="m.path" style="margin-bottom: 8px;">
              <div>
                <b>{{ m.name }}</b>
                <span class="meta" style="margin-left: 6px;">{{ m.consistent ? '一致' : '有差异' }}</span>
                <span class="meta" style="margin-left: 6px;">{{ m.path }}</span>
              </div>
              <div v-for="(issue, idx) in m.issues" :key="idx" class="meta">· {{ issue }}</div>
              <div v-if="m.diff.dates_missing.length" class="meta">
                找不到的日期：{{ m.diff.dates_missing.slice(0, 12).join('、') }}{{ m.diff.dates_missing.length > 12 ? ' …等 ' + m.diff.dates_missing.length + ' 个' : '' }}
              </div>
            </div>
          </div>
        </div>
        <div v-else class="meta">
          索引与实物一致（{{ materialReconcile.meta_files.length }} 份登记表，{{ materialReconcile.actual.dates_total }} 个日期）
        </div>
      </div>

      <div class="tabs-sub">
        <button :class="{ on: materialSub === 'cards' }" @click="materialSub = 'cards'">素材（阶段 1 会读）</button>
        <button :class="{ on: materialSub === 'scraps' }" @click="materialSub = 'scraps'">
          碎片（只存档）
        </button>
      </div>

      <!-- 说人话（2026-11-25 作者：“用户根本不知道自己的东西是不是结构化卡片”）：
           这里不用“卡片 / 碎片”考用户，直接说清哪个阶段会读、能放什么格式。 -->
      <div class="meta" style="margin: 0 0 10px; line-height: 1.7;">
        素材：任何 .md / .txt / .markdown / .docx 文档，不要求模板格式；阶段 1 只读“素材”。<br />
        碎片：还没整理的随手记录，只存档，不直接进阶段 1。
      </div>
      <div v-if="materialSub === 'cards' && materialScan && materialScan.ok" class="material-scan">
        <div class="material-scan-head">
          <span>阶段 1 会读 <b>{{ materialScan.read_count }}</b> 篇，跳过 <b>{{ materialScan.skip_count }}</b> 篇。</span>
          <UiButton  @click="materialScanOpen = !materialScanOpen">{{ materialScanOpen ? '收起清单' : '看清单' }}</UiButton>
        </div>
        <div v-if="materialScanOpen" class="material-scan-body">
          <div v-if="materialScan.read.length">
            <b>会读</b>：{{ materialScan.read.slice(0, 20).join('、') }}<span v-if="materialScan.read.length > 20"> …等 {{ materialScan.read.length }} 篇</span>
          </div>
          <div v-else class="meta">
            这个目录里没有可读的素材（只支持 .md / .txt / .markdown / .docx）。
          </div>
          <div v-if="materialScan.skipped.length" style="margin-top: 6px;">
            <b>跳过</b>：
            <span v-for="(s, i) in materialScan.skipped.slice(0, 20)" :key="s.name">
              {{ s.name }}<span class="meta">（{{ s.reason }}）</span>{{ i < Math.min(materialScan.skipped.length, 20) - 1 ? '、' : '' }}
            </span>
            <span v-if="materialScan.skipped.length > 20"> …等 {{ materialScan.skipped.length }} 篇</span>
          </div>
          <div v-if="materialScan.warnings && materialScan.warnings.length" class="meta" style="margin-top: 6px;">
            {{ materialScan.warnings.join('；') }}
          </div>
          <div class="meta" style="margin-top: 6px;">{{ materialScan.hint }}</div>
        </div>
      </div>

      <div v-if="materialSub === 'cards'">
        <div class="meta" style="margin-bottom: 12px;">
          目录: {{ materialDir }}
        </div>

        <!-- 素材台账（P0，2026-12-27）：筛选 + 上次归并。判否只阻止再进归并；
             未判的素材照常进，不强迫先逐条判一遍。 -->
        <template v-if="materials.length">
          <div class="mat-filters" role="group" aria-label="按素材状态筛选">
            <button v-for="f in matFilters" :key="f.key" type="button"
                    class="mat-filter" :class="{ on: matFilter === f.key }"
                    :aria-pressed="matFilter === f.key"
                    @click="matFilter = f.key">
              {{ f.label }}<span class="meta">{{ f.count }}</span>
            </button>
            <span class="spacer"></span>
            <input v-model="matQuery" class="text-input mat-query"
                   placeholder="按文件名筛" aria-label="按文件名筛选素材" />
          </div>
          <div v-if="materialReceipt && materialReceipt.available" class="material-receipt">
            <div class="material-receipt-head">
              <b>上次归并</b>
              <span class="pill" :class="materialReceipt.ok ? 'st-done' : 'st-failed'">
                {{ materialReceipt.ok ? "完成" : "未完成" }}
              </span>
              <span class="meta">
                {{ materialReceipt.generated_at || "时间未知" }} ·
                <template v-if="materialReceipt.reused">{{ materialReceipt.reuse_reason || "素材无变化，未重跑" }}</template>
                <template v-else>
                  进模型 {{ (materialReceipt.counts || {}).pending || 0 }} 篇 · 零产出 {{ materialReceipt.zero_output || 0 }} 篇
                  <template v-if="materialReceipt.incremental"> · 旧篇 {{ (materialReceipt.counts || {}).incremental || 0 }} 篇未重读</template>
                </template>
              </span>
              <span v-if="materialReceipt.incremental" class="pill st-done"
                    title="这次只读新增素材；已并入的旧素材不重读">增量</span>
              <span v-if="(materialReceipt.batches || 0) > 1" class="pill st-pending"
                    title="内联输入按批拆分，累计稿逐批续写">分 {{ materialReceipt.batches }} 批</span>
              <span v-if="materialReceipt.rejected_still_referenced" class="pill st-warn"
                    :title="'有 ' + materialReceipt.rejected_still_referenced + ' 篇已否决素材仍在设定集里被引用'">
                已否决仍引用 {{ materialReceipt.rejected_still_referenced }}
              </span>
              <span class="spacer"></span>
              <UiButton v-if="materialReceipt.rejected_still_referenced" variant="danger-ghost"
                        @click="openReMerge('cleanup')"
                        title="按当前未否决的素材重新归并，清掉仍在设定集里的已否决素材">
                重新归并清理
              </UiButton>
              <UiButton @click="materialReceiptOpen = !materialReceiptOpen">
                {{ materialReceiptOpen ? "收起" : "看明细" }}
              </UiButton>
            </div>
            <div v-if="!materialReceipt.ok" class="meta" style="color:var(--bad); margin-top: 4px;">
              上次未完成：{{ materialReceipt.error || "原因没记下来" }}
            </div>
            <div v-if="materialReceiptOpen" class="material-scan-body">
              <div v-if="materialReceipt.reused" class="meta">
                {{ materialReceipt.reuse_reason || "素材没有变化，这一轮没有重跑归并。" }}
              </div>
              <div v-if="materialReceipt.cleanup" class="meta">
                这次是重新归并清理：按当前未否决的素材全量重读，没有沿用旧的定稿快照。
              </div>
              <div v-if="(materialReceipt.resumed_batches || 0) > 0" class="meta">
                本轮有 {{ materialReceipt.resumed_batches }} 批沿用了上次未完成运行的结果（未重复调用模型）。
              </div>
              <div v-if="materialReceipt.rejected_still_referenced" class="meta"
                   style="color: var(--warn); margin-bottom: 4px;">
                有 {{ materialReceipt.rejected_still_referenced }} 篇已否决素材仍在设定集里被引用（否决只阻止再进归并，已有条目不会自动删除）。可以点“重新归并清理”按当前未否决的素材重读。
              </div>
              <div v-if="(materialReceipt.skipped || []).length">
                <b>没进模型的</b>
                <div v-for="s in materialReceipt.skipped" :key="s.status + ':' + s.name"
                     class="meta" style="margin-top: 2px;">
                  · {{ s.name }} —— {{ matReceiptStatusLabel(s.status) }}{{ s.reason ? "：" + s.reason : "" }}
                </div>
              </div>
              <div v-else class="meta">这一轮所有候选素材都进了模型。</div>
              <div v-if="(materialReceipt.untraced_entries || 0) > 0" class="meta" style="margin-top: 4px;">
                设定集里有 {{ materialReceipt.untraced_entries }} 条没有可追溯的素材出处。
              </div>
            </div>
          </div>
          <div v-else class="meta" style="margin-bottom: 10px; line-height: 1.7;">
            还没有素材归并记录；跑过一次阶段 1 后，这里会写清谁进了模型、谁没进。
          </div>
          <div class="mat-ai">
            <UiButton :disabled="matScreenBusy"
                      title="按素材量分批调用模型；只列候选，不自动改判定"
                      @click="runMaterialScreen">
              {{ matScreenBusy ? "初筛中…" : "AI 初筛素材" }}
            </UiButton>
            <template v-if="materialScreen && materialScreen.available">
              <span class="meta">
                上次初筛 {{ materialScreen.generated_at || "时间未知" }} ·
                扫了 {{ matScreenCounts.screened || 0 }} 篇 / {{ matScreenCounts.batches || 0 }} 批 ·
                冲突候选 {{ matScreenCounts.conflicts || 0 }} 处 ·
                疑似噪音 {{ matScreenCounts.noise || 0 }} 篇
              </span>
              <button v-if="matScreenCounts.conflicts" type="button" class="mini"
                      @click="openSettingConflicts">去设定页裁决</button>
              <span v-if="matScreenCounts.oversize_skipped" class="meta"
                    style="color: var(--warn);">
                另有 {{ matScreenCounts.oversize_skipped }} 篇太大没扫
              </span>
            </template>
            <span v-else-if="materialScreen && materialScreen.error"
                  class="meta" style="color: var(--bad);">
              初筛报告读不出来：{{ materialScreen.error }}
            </span>
            <span v-else class="meta">
              先用 AI 看一遍素材：只列冲突和疑似噪音候选，不自动改判定；素材改过请重扫。
            </span>
          </div>
        </template>

      <!-- 新建素材表单 -->
      <div v-if="newMaterialOpen" style="margin-bottom: 16px; padding: 12px; border: 1px solid var(--border); border-radius: 8px;">
        <h4>新建素材</h4>
        <div class="art-row" style="margin: 8px 0;">
          <span class="art-label">文件名</span>
          <input v-model="newMaterialName" class="text-input" placeholder="如：新角色_角色卡.md（可写 分类/文件名.md）" />
        </div>
        <textarea class="prompt-text" style="min-height: 120px;" v-model="newMaterialContent"
                  spellcheck="false" placeholder="素材正文（Markdown / 纯文本）"></textarea>
        <div class="provider-row" style="margin-top: 6px;">
          <span class="meta">须以 .md / .txt / .markdown 结尾</span>
          <span class="spacer"></span>
          <UiButton  @click="newMaterialOpen = false">取消</UiButton>
          <UiButton variant="primary"  @click="createMaterial">创建</UiButton>
        </div>
      </div>

      <!-- 素材列表 -->
      <div v-if="!materials.length" class="empty">
        <div style="margin-bottom: 12px;">暂无素材 —— 点击"添加素材"从其他地方复制文件到 raw/，或"新建素材"直接创建。</div>
        <!-- 2026-11-28：这段模板原来是空态里最大的东西，等于在说“你得按这个格式写”——
             与上面那句“不要求模板格式”直接打架（作者原话：用户根本不知道自己的东西算不算卡片）。
             现在收进折叠，标题先讲清“可不照抄”。 -->
        <details style="background: var(--card); border: 1px solid var(--border); border-radius: 8px; padding: 12px; margin-bottom: 12px;">
          <summary style="cursor: pointer; font-weight: 600;">可选：看一份示例（不按这个格式写也行）</summary>
          <pre style="margin: 8px 0 0; font-size: 13px; line-height: 1.6; color: var(--muted-foreground); overflow-x: auto;"># 角色：角色名

> 来源：你的设定库路径

## 基本信息

- 正式名称：xxx
- 种族：xxx
- 性别：xxx

## 外貌与生活

- 外貌描述...

## 人际关系

- 角色A：关系说明</pre>
        </details>
        <div class="meta">只要放进 materials/raw/ 的是 .md / .txt / .markdown / .docx，阶段 1 就会读；格式随意，上面只是示例。</div>
      </div>
      <!-- 批量操作条（2026-11-05）：选中才有，写明“会搬去哪”，不再拖完才知道扔错 -->
      <div v-if="matSel.length" class="mat-batch">
        <div class="mat-batch-row">
          <b>已选 {{ matSel.length }} 个</b>
          <span class="meta">点选 / Ctrl 加选 / Shift 连选</span>
          <span class="spacer"></span>
          <UiButton  :disabled="matBusy" @click="matMove('scraps')"
                  title="搬到 materials/original_scraps/（碎片：自由命名、私人数据）">→ 移到碎片（只存档）</UiButton>
          <UiButton  :disabled="matBusy" @click="matMove('cards')"
                  title="搬到 materials/raw/（素材：阶段 1 整理素材时会被读）">→ 移到素材（阶段 1 会读）</UiButton>
          <UiButton variant="danger-ghost"  :disabled="matBusy" @click="matDeleteBatch"
                  :title="matConfirmDelete ? '再点一次确认删除（进回收站，可撤回）' : '第一次点是选中确认，再点一次才真删'">{{ matConfirmDelete ? "确认删除（可撤回）" : "删除" }}</UiButton>
          <UiButton  :disabled="matBusy" @click="matClearSel">取消选择</UiButton>
        </div>
        <div class="mat-batch-decide">
          <span class="meta">判定（只记在素材上；否决的不会再进归并）</span>
          <input v-model="matDecisionReason" class="text-input"
                 placeholder="理由（否决必填）" aria-label="素材判定理由" />
          <UiButton :disabled="matBusy" @click="matDecide('adopt')">标为采用</UiButton>
          <UiButton :disabled="matBusy" @click="matDecide('uncertain')">标为存疑</UiButton>
          <UiButton variant="danger-ghost" :disabled="matBusy" @click="matDecide('reject')">否决所选</UiButton>
          <UiButton :disabled="matBusy" @click="matDecide('clear')">清除判定</UiButton>
        </div>
      </div>

      <div v-if="materials.length && !matFiltered.length" class="empty">
        没有符合当前筛选的素材。把上面的筛选改回“全部”，或清空文件名搜索。
      </div>

      <table v-if="matFiltered.length" class="cost-table mat-table">
        <thead>
          <tr>
            <th style="width: 28px;">
              <input type="checkbox"
                     :checked="matFiltered.length > 0 && matFiltered.every((m) => matIsSel(m.name))"
                     title="全选当前筛选结果" @change="matToggleAllVisible" />
            </th>
            <th>名称</th><th>判定</th><th>上次归并</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(m, idx) in matFiltered" :key="m.name"
              class="mat-row" :class="{ 'is-sel': matIsSel(m.name) }"
              @click="matRowClick(m, idx, $event)">
            <td>
              <input type="checkbox" :checked="matIsSel(m.name)"
                     @click.stop="matRowClick(m, idx, $event)" />
            </td>
            <td>
              <div class="mat-name">
                <span><span style="margin-right: 6px;">{{ materialIcon(m) }}</span>{{ m.name }}</span>
                <span class="meta">{{ materialKindLabel(m) }}{{ m.ext }} · {{ fmtBytes(m.size) }} · {{ m.modified }}</span>
              </div>
            </td>
            <td>
              <div class="mat-state-cell">
                <span class="pill" :class="matStateClass(m)" :title="matStateTitle(m)">{{ matStateLabel(m) }}</span>
                <span v-if="m.conflict_count" class="pill st-warn"
                      title="机器裁不了的分歧，去“设定 → 素材裁决”裁">冲突 {{ m.conflict_count }}</span>
                <span v-if="matNoiseFor(m)" class="pill st-warn" :title="matNoiseTitle(m)">AI 疑似噪音</span>
              </div>
            </td>
            <td>
              <span class="pill" :class="matReceiptClass(m)" :title="matReceiptTitle(m)">{{ matReceiptText(m) }}</span>
            </td>
            <td>
              <UiButton v-if="m.editable !== false && m.kind === 'text'" @click.stop="openMaterialEdit(m.name)">编辑</UiButton>
              <UiButton @click.stop="openEntryDiscuss('materials', m.name, '素材')"
                      title="对这份素材开讨论：结论先单独存着（不会自动进提示词）">讨论</UiButton>
              <UiButton @click.stop="openArtifact('materials/raw/' + m.name)">打开</UiButton>
              <UiButton variant="danger-ghost" @click.stop="deleteMaterial(m.name, idx)">删除</UiButton>
            </td>
          </tr>
        </tbody>
      </table>
      </div>

      <!-- 原始碎片（自由命名 / 私人数据 / 不进 Git）→ 勾选信息点 → 一键生成素材卡 -->
      <ScrapsPanel v-else />
    </section>
    <!-- 项目（书籍切换） -->
    <section v-if="tab === 'project'" class="card">
      <div class="card-head">
        <h3>项目管理</h3>
        <UiButton  @click="loadProjects">刷新</UiButton>
        <span class="spacer"></span>
        <UiButton variant="primary"  @click="openNewProject" title="一键新建：归档当前 → 建空工作区 → 写 project.yaml">＋ 新建项目</UiButton>
      </div>
      <div class="meta" style="margin-bottom: 12px;">
        当前项目：<b>{{ projects.current || "（未初始化）" }}</b>
        <!-- 出厂身份两条路（2026-10-23 重定义）：铺设标记（向导铺的预设）或
             书名 == 随包样例名（样例书直接跑出来的测试项目）—— 命中即有还原
             面板；两条都不命中的（真书）永远看不到。自检不过时退到“同名”提示。 -->
        <span v-if="factoryProject?.is_factory" class="pill st-warn"
              style="cursor: help;"
              :title="factoryProject.kind === 'preset' ? '这本由出厂预设铺设，下方有“一键还原”面板' : '这本是随包样例书直接跑出来的测试项目，下方有“一键还原”面板'"
              @click="say('出厂测试项目：可在下方“出厂测试项目”面板一键还原到刚铺好的状态')">
          出厂测试项目
        </span>
        <span v-else-if="factory?.current?.is_sample" class="pill"
              style="cursor: help;" :title="factorySampleTip"
              @click="say(factorySampleTip.replace(/\n/g, ' '))">
          与出厂样例同名
        </span>
        <span v-if="state?.has_work" class="pill st-gate">工作区有数据</span>
        <span v-else class="pill">工作区为空</span>
      </div>
      <div class="art-row" style="align-items: flex-start;">
        <span class="art-label">本书信息</span>
        <div style="display: flex; gap: 8px; flex: 1; flex-wrap: wrap;">
          <input v-model="bookFields.name" class="text-input" placeholder="书名"
                 style="flex: 1; min-width: 160px;" />
          <input v-model="bookFields.genre" class="text-input" placeholder="题材"
                 style="width: 140px;" />
          <input v-model.number="bookFields.chapters" type="number" min="1" max="999"
                 class="text-input" placeholder="章数" style="width: 96px;" />
          <UiButton variant="primary" :disabled="bookFieldsBusy" @click="saveBookFields">
            {{ bookFieldsBusy ? "保存中…" : "保存" }}
          </UiButton>
        </div>
      </div>
      <div class="meta" style="margin-top: 4px;">
        书名/题材/章数随时可改，下一轮运行生效；已经写出来的章节不受影响。
        <span v-if="bookFieldsMsg" :style="{ color: 'var(--ok)' }">{{ bookFieldsMsg }}</span>
      </div>
      <div v-if="projects.current" class="art-row">
        <span class="art-label">归档当前项目</span>
        <input v-model="archiveName" class="text-input" placeholder="留空使用当前书名" />
        <span class="spacer"></span>
        <UiButton  @click="archiveCurrent">归档</UiButton>
      </div>
      <!-- 出厂测试项目一键还原（0.6.22 建，0.7.0 重做）：只对出厂测试项目渲染；
           **已是出厂状态时按钮置灰**（没有可清内容就不该摆着等人点，2026-10-24 用户点名
           “已经清理完了按钮还在，很蠢”）；确认改弹窗滑条，不再同位置点两次；
           服务端三重自检兜底 —— 真书永远看不到这块。 -->
      <div v-if="factoryProject?.is_factory" class="art-row"
           style="margin-top: 10px; border: 1px solid var(--warn); border-radius: 8px; padding: 8px 10px;">
        <span class="art-label" title="这本是预设/样例铺设的出厂测试项目，可一键回到刚铺好的状态">
          出厂测试项目
        </span>
        <span v-if="!factoryResetDirty" class="meta">
          已是出厂状态（素材 {{ factoryProject.wipe_plan?.cards_now ?? '?' }} 张、无测试进度），
          无可还原内容
        </span>
        <span v-else class="meta">
          {{ factoryProject.wipe_plan
             ? `将清掉 ${factoryProject.wipe_plan.chapters_done} 章测试进度与评审记录，素材回到 ${factoryProject.wipe_plan.cards_factory} 张（当前 ${factoryProject.wipe_plan.cards_now} 张）；先自动快照`
             : '将清掉本书测试进度并铺回出厂素材；先自动快照' }}
        </span>
        <span class="spacer"></span>
        <UiButton  :disabled="!factoryResetDirty" @click="openFactoryResetDialog"
                :title="factoryResetDirty
                  ? '仅还原这本出厂测试项目；他书归档、写作预设、日志与导出成品都不动'
                  : '当前已是出厂状态，没有可还原的内容'">一键还原</UiButton>
      </div>
      <div v-if="projects.archived.length" style="margin-top: 14px;">
        <h4>已归档项目</h4>
        <!-- 换书带设定（2026-12-06）：恢复的书若已有同名条目就不动，
             只补库里多出来的；所以默认开也不会覆盖这本书自己的定稿。 -->
        <label v-if="vaultCfg.data && vaultCfg.data.configured" class="wiz-check"
               style="margin: 4px 0 8px; display: flex;">
          <input type="checkbox" v-model="restoreImportVault" />
          <span>恢复时从设定库带入缺失设定
            <span class="meta">（缺的补、已有的不动、冲突只列；时间线与剧情碎片不动）</span>
          </span>
        </label>
        <div v-for="b in projects.archived" :key="b.name" class="art-row">
          <span class="pill st-done">{{ b.display_name }}</span>
          <span class="art-path">{{ b.items }} 项 / {{ b.size_kb }} KB · {{ b.archived_at }}</span>
          <span class="spacer"></span>
          <UiButton  @click="openArchiveViewer(b)"
                  title="只读浏览这份归档里有什么（不改动任何数据）">查看</UiButton>
          <UiButton variant="primary"  @click="restoreProject(b.name)">恢复</UiButton>
          <UiButton variant="danger-ghost"  @click="askDeleteArchive(b)"
                  title="默认移入回收站 data/books/_trash，可手工找回">删除</UiButton>
        </div>
      </div>
      <div v-else class="empty">暂无归档项目</div>
      <div class="meta" style="margin-top: 14px; line-height: 1.9;">
        <b>新建项目</b>：点右上角“＋ 新建项目”，填书名/类型/章数即可 ——
        系统会自动快照、归档当前项目、建好空工作区并写好项目设置。<br>
        也可以在设置页直接改书名（不建议手工改配置文件）。
      </div>
    </section>
  </main>

  <!-- 出厂测试项目还原确认（0.7.0）：弹窗 + 滑条解锁。破坏性操作多步确认；
       旧“同位置点两次”被用户点名垃圾（2026-10-24），改为两个动作两个位置。
       默认焦点给“取消”（最保守选项）；ESC / 点遮罩可退出；滑条中途松手弹回。 -->
  <div v-if="factoryResetDialog" class="drawer-mask" @click.self="closeFactoryResetDialog">
    <div class="dialog" @keydown.esc="closeFactoryResetDialog">
      <h3>还原出厂测试项目《{{ factoryProject?.book_name || '（当前项目）' }}》</h3>
      <div class="meta" style="margin: 4px 0 2px;">将清除：</div>
      <ul v-if="factoryProject?.wipe_plan?.dirty_items?.length" class="factory-reset-list">
        <li v-for="it in factoryProject.wipe_plan.dirty_items" :key="it">{{ it }}</li>
      </ul>
      <div class="meta" style="margin-top: 8px; line-height: 1.8;">
        他书归档、写作预设、快照、日志、导出成品都不动；动手前先自动快照（history/ 可回退）。
      </div>
      <div class="slider-confirm" :class="{ done: factoryResetSlid }" ref="factoryResetTrack"
           @pointerdown="factoryResetSlideStart" @pointermove="factoryResetSlideMove"
           @pointerup="factoryResetSlideEnd" @pointercancel="factoryResetSlideEnd">
        <div class="slider-hint">{{ factoryResetSlid ? '已解锁，点“开始还原”执行' : '按住滑块，拖到最右 →' }}</div>
        <div class="slider-knob" :style="{ left: factoryResetSlideX + 'px' }">
          {{ factoryResetSlid ? '✓' : '→' }}
        </div>
      </div>
      <div class="dialog-actions">
        <UiButton  ref="factoryResetCancel" @click="closeFactoryResetDialog">取消</UiButton>
        <UiButton variant="danger-ghost"  :disabled="!factoryResetSlid" @click="resetFactoryProject">开始还原</UiButton>
      </div>
    </div>
  </div>

  <!-- 素材编辑抽屉 -->

  <div v-if="materialEdit" class="drawer-mask" @click.self="materialEdit = null">
    <div class="drawer" style="width: min(1000px, 92vw);">
      <div class="drawer-head">
        <b>{{ materialEdit.name }}</b>
        <span v-if="materialEditDirty" class="pill st-gate" style="margin-left: 8px;">已修改</span>
        <span class="spacer"></span>
        <UiButton  @click="loadMaterials">刷新列表</UiButton>
        <UiButton  @click="materialEdit = null">关闭</UiButton>
      </div>
      <textarea class="prompt-text" style="min-height: 60vh; font-family: var(--mono);"
                v-model="materialEdit.content"
                @input="materialEditDirty = true"
                spellcheck="false"></textarea>
      <div class="provider-row" style="margin-top: 6px;">
        <span class="meta">{{ materialEdit.content.length }} 字符</span>
        <span class="spacer"></span>
        <UiButton  @click="openMaterialEdit(materialEdit.name)">放弃修改</UiButton>
        <UiButton variant="primary"  :disabled="!materialEditDirty" @click="saveMaterialEdit">保存</UiButton>
      </div>
    </div>
  </div>

  <!-- 文档阅读器 -->
  <div v-if="viewDoc || previewPath" class="drawer-mask" @click.self="viewDoc = null; previewPath = ''">
    <div class="drawer">
      <div class="drawer-head">
        <b>{{ viewDoc ? viewDoc.title : previewPath }}</b>
        <span class="spacer"></span>
        <UiButton v-if="previewPath"  @click="openArtifact(previewPath)">打开所在目录</UiButton>
        <UiButton  @click="viewDoc = null; previewPath = ''">关闭</UiButton>
      </div>
      <pre class="preview-body">{{ viewDoc ? viewDoc.content : previewText }}</pre>
    </div>
  </div>

  <!-- 润色对比（段落 diff） -->
  <div v-if="diffView" class="drawer-mask" @click.self="diffView = null">
    <div class="drawer" style="width: min(1280px, 96vw);">
      <div class="drawer-head">
        <b>{{ diffView.title }}</b>
        <span class="spacer"></span>
        <UiButton  @click="diffView = null">关闭</UiButton>
      </div>
      <div class="diff-view">
        <div class="diff-col">
          <div class="diff-head">原稿</div>
          <div class="diff-body">
            <template v-if="diffComputed.length > 0">
              <div v-for="(p, i) in diffComputed" :key="i" 
                   :class="['diff-para', p.type === 'del' ? 'para-del' : p.type === 'add' ? 'para-empty' : '']">
                <span v-if="p.type === 'del' || p.type === 'same'">{{ p.content }}</span>
                <span v-else class="para-empty-mark">-</span>
              </div>
            </template>
            <div v-else class="diff-para">{{ diffView.raw }}</div>
          </div>
        </div>
        <div class="diff-col">
          <div class="diff-head">润色稿</div>
          <div class="diff-body">
            <template v-if="diffComputed.length > 0">
              <div v-for="(p, i) in diffComputed" :key="i" 
                   :class="['diff-para', p.type === 'add' ? 'para-add' : p.type === 'del' ? 'para-empty' : '']">
                <span v-if="p.type === 'add' || p.type === 'same'">{{ p.content }}</span>
                <span v-else class="para-empty-mark">-</span>
              </div>
            </template>
            <div v-else class="diff-para">{{ diffView.refined }}</div>
          </div>
        </div>
      </div>
    </div>
  </div>

  <!-- 运行前 token / 费用预估确认 -->
  <div v-if="estDialog.open" class="drawer-mask">
    <div class="dialog" style="width: min(760px, 94vw);">
      <h3>运行前预估</h3>
      <div class="meta" style="margin-bottom: 10px;">
        {{ estDialog.title }} —— 以下是本次预计消耗，确认后才真正开跑。
      </div>

      <div v-if="estDialog.loading" class="empty">正在估算…</div>

      <template v-else-if="estDialog.data">
        <div class="est-totals">
          <div class="cost-stat">
            <div class="stat-label">预计调用</div>
            <div class="stat-val">{{ estDialog.data.totals.calls }}</div>
            <div class="stat-sub">次模型请求</div>
          </div>
          <div class="cost-stat">
            <div class="stat-label">输入 token</div>
            <div class="stat-val">{{ fmtTok(estDialog.data.totals.tokens_in) }}</div>
            <div class="stat-sub">口径：{{ { history: '历史实测均值', heuristic: '字符折算', mixed: '实测 + 折算' }[estDialog.data.basis_source] || estDialog.data.basis_source }}</div>
          </div>
          <div class="cost-stat">
            <div class="stat-label">输出 token</div>
            <div class="stat-val">{{ fmtTok(estDialog.data.totals.tokens_out) }}</div>
            <div class="stat-sub">预计生成量</div>
          </div>
          <div class="cost-stat" v-if="!subscriptionEngine">
            <div class="stat-label">预计费用</div>
            <div class="stat-val" :class="{ 'bad-val': estDialog.data.budget.exceeds }">
              {{ fmtYuan(estDialog.data.totals.cost_yuan) }}
            </div>
            <div class="stat-sub" :class="{ 'bad-val': estDialog.data.budget.exceeds }">
              跑完 {{ fmtYuan(estDialog.data.budget.projected_yuan) }}
              / 上限 {{ fmtYuan(estDialog.data.budget.limit_yuan) }}
              （{{ estDialog.data.budget.projected_pct }}%{{ estDialog.data.budget.exceeds ? " ⚠ 超预算" : "" }}）
            </div>
          </div>
        </div>

        <div v-if="subscriptionEngine" class="meta" style="margin-bottom: 8px; line-height: 1.8;">
          当前走订阅引擎：模型调用用你的订阅，金额恒为 0；真正的上限看 token 上限（设置 → 预算与止烧）。
        </div>

        <div class="est-bar" v-if="!subscriptionEngine">
          <div class="est-bar-in" :style="{ width: Math.min(100, estDialog.data.budget.projected_pct) + '%' }"
               :class="{ over: estDialog.data.budget.exceeds }"></div>
        </div>

        <table class="cost-table" style="margin-top: 12px;">
          <thead>
            <tr><th>阶段</th><th>调用</th><th>输入</th><th>输出</th><th v-if="!subscriptionEngine">费用</th><th>依据</th></tr>
          </thead>
          <tbody>
            <tr v-for="s in estDialog.data.stages" :key="s.stage">
              <td>{{ s.stage }} {{ s.name }}</td>
              <td>{{ s.calls }}</td>
              <td>{{ fmtTok(s.tokens_in) }}</td>
              <td>{{ fmtTok(s.tokens_out) }}</td>
              <td v-if="!subscriptionEngine">{{ fmtYuan(s.cost_yuan) }}<span v-if="!s.rate_known" title="单价未知"> *</span></td>
              <td class="est-basis">{{ (s.basis || [])[0] || "-" }}</td>
            </tr>
          </tbody>
        </table>

        <div v-if="!subscriptionEngine && estDialog.data.unknown_rate_models.length" class="est-warn">
          ⚠ 以下模型还没登记价格（带 *），费用暂按同一档位的参考价估算，偏差可能很大：
          {{ estDialog.data.unknown_rate_models.join("、") }}。
          可到“设置 → 引擎与模型”的价目表里补上单价，再重新估算。
        </div>

        <div v-if="!subscriptionEngine" class="meta" style="margin-top: 8px;">
          {{ estDialog.data.disclaimer }}
        </div>
        <div v-else class="meta" style="margin-top: 8px; line-height: 1.8;">
          以上为 token 估算（仅供参考，非账单）；真实用量以“成本”页本轮累计为准。
        </div>

        <label class="est-skip">
          <input type="checkbox" v-model="estSkipSession" />
          本次会话不再提示（仍然可在“成本”页随时查看实际用量）
        </label>
      </template>

      <div class="dialog-actions">
        <UiButton  @click="cancelEstimate">取消</UiButton>
        <UiButton variant="primary"  :disabled="estDialog.loading" @click="confirmEstimateRun">确认运行</UiButton>
      </div>
    </div>
  </div>

  <!-- 打回表单 -->
  <div v-if="rejectOpen" class="drawer-mask" @click.self="rejectOpen = false">
    <div class="dialog">
      <h3>打回阶段 {{ rejectStage }}</h3>
      <div class="meta">将清理该阶段及后续阶段生成的文件（history/ 快照保留可回退），并撤销其审批。</div>
      <textarea v-model="rejectReason" rows="3" placeholder="打回原因（记录到 progress.json）"></textarea>
      <div class="dialog-actions">
        <UiButton  @click="rejectOpen = false">取消</UiButton>
        <UiButton variant="danger-ghost"  @click="submitReject">确认打回</UiButton>
      </div>
    </div>
  </div>

  <!-- 精修表单 -->
  <div v-if="refineOpen" class="drawer-mask" @click.self="refineOpen = false">
    <div class="dialog">
      <h3>大纲精修（增量修订）</h3>
      <div class="meta">不重跑阶段 2；旧版会自动留底（可找回）。</div>
      <textarea v-model="refineFeedback" rows="4" placeholder="例如：第3章侧重主角；合的部分收太快，加一场过渡"></textarea>
      <div class="dialog-actions">
        <UiButton  :disabled="refineBusy" @click="refineOpen = false">取消</UiButton>
        <UiButton variant="primary"  :disabled="refineBusy" @click="submitRefine">{{ refineBusy ? "提交中…" : "提交精修" }}</UiButton>
      </div>
    </div>
  </div>

  <div v-if="toast" class="toast" :class="toastKind">{{ toast }}</div>

  <!-- 多方案生成（2026-11-26：替换 window.prompt —— Electron 禁用原生 prompt） -->
  <div v-if="multiDraft.open" class="drawer-mask" @click.self="multiDraft.open = false">
    <div class="dialog" style="width: min(460px, 92vw);">
      <h3>生成多份大纲方案</h3>
      <div class="meta" style="margin-bottom: 12px; line-height: 1.7;">
        串行生成 N 份完整大纲，完成后可逐条勾选、拼成最终版。约需数分钟。
      </div>
      <label class="tl-field">
        <span class="label">份数（2-5，推荐 3）</span>
        <select v-model.number="multiDraft.count" class="model-select">
          <option v-for="n in [2, 3, 4, 5]" :key="n" :value="n">{{ n }} 份</option>
        </select>
      </label>
      <div v-if="multiDraft.error" class="meta"
           style="margin-top: 10px; color: var(--bad); line-height: 1.6;">
        ⚠ {{ multiDraft.error }}
      </div>
      <div class="dialog-actions">
        <span class="spacer"></span>
        <UiButton  :disabled="multiDraft.busy" @click="multiDraft.open = false">取消</UiButton>
        <UiButton variant="primary"  :disabled="multiDraft.busy" @click="submitMultiDraft">{{ multiDraft.busy ? "提交中…" : "开始生成" }}</UiButton>
      </div>
    </div>
  </div>

  <!-- ② 命令面板 -->
  <CommandPalette :open="paletteOpen" :commands="commands"
                  @close="paletteOpen = false" @pick="runCommand" />

  <!-- 关于（左上皮牌点击打开）：版本 / 环境 / 数据位置 / 快速上手 / 许可 -->
  <AboutDialog :open="aboutOpen" :api="api" :book="state ? state.book : ''"
               @close="aboutOpen = false"
               @goto="(t) => { aboutOpen = false; switchTab(t); }"
               @disclaimer="aboutOpen = false; openDisclaimer('view')" />

  <!-- 免责声明：首启强制确认（未勾选不可关）/ 随时查看（关于 · 命令面板 · 设置页） -->
  <DisclaimerDialog :open="disclaimerOpen" :mode="disclaimerMode" :acked-at="disclaimerAckedAt"
                    @close="disclaimerOpen = false"
                    @ack="onDisclaimerAck" />

  <!-- 新建项目向导（项目页签 / 命令面板入口） -->
  <NewProjectWizard :open="newProjectOpen" :api="api"
                    :current="projects.current || (state ? state.book : '')"
                    :has-work="!!state?.has_work"
                    :defaults="{ chapters: 12 }"
                    @close="newProjectOpen = false"
                    @created="onProjectCreated" />

  <!-- 单章重跑（2026-11-04，task-20261104-002）：范围 + 影响面清单 + 确认。
       走应用内对话框（不用 window.confirm）：破坏性动作要把"会动哪些文件"摆在眼前。 -->
  <div v-if="rerunDlg.open" class="drawer-mask" @click.self="closeRerunDialog">
    <div class="dialog" style="width: min(660px, 94vw);">
      <h3>重跑第 {{ rerunDlg.n }} 章</h3>
      <div class="meta" style="margin-top: 6px;">
        “重写”只换正文；“重跑”把这一章后续生成的文件一起作废并重算。
        <b>别的章一个字节不动。</b>
      </div>
      <div style="margin-top: 10px;">
        <label v-for="opt in RERUN_SCOPES" :key="opt.through"
               style="display: block; margin-top: 6px; cursor: pointer;">
          <input type="radio" name="rerun-through" :value="opt.through"
                 v-model.number="rerunDlg.through" @change="loadRerunPlan" />
          <b>{{ opt.label }}</b>
          <span class="meta"> —— {{ opt.desc }}</span>
        </label>
      </div>
      <table v-if="rerunDlg.items.length" class="cost-table" style="margin-top: 10px;">
        <tbody>
          <tr v-for="it in rerunDlg.items" :key="it.path">
            <td style="width: 92px;">{{ RERUN_ACTION[it.action] || it.action }}</td>
            <td style="font-family: monospace;">{{ it.path }}</td>
            <td style="width: 56px;">{{ it.exists ? "存在" : "暂无" }}</td>
          </tr>
        </tbody>
      </table>
      <div class="meta" style="margin-top: 10px;">
        旧文件先挪进留底区；动手前自动打整轮快照（备份不了就不动）。
        润色完成前阶段 6 会显示“按范围完成”，那是如实状态，不是失败。
      </div>
      <div class="dialog-actions">
        <UiButton  @click="closeRerunDialog">取消</UiButton>
        <span class="spacer"></span>
        <UiButton variant="primary"  :disabled="rerunDlg.busy" @click="submitRerun">{{ rerunDlg.busy ? "提交中…" : "确认重跑（会花 token）" }}</UiButton>
      </div>
    </div>
  </div>

  <!-- ② 快捷键说明 -->
  <div v-if="helpOpen" class="drawer-mask" @click.self="helpOpen = false">
    <div class="dialog" style="width: min(520px, 92vw);">
      <h3>键盘快捷键</h3>
      <table class="cost-table" style="margin-top: 8px;">
        <tbody>
          <tr v-for="s in SHORTCUTS" :key="s.k">
            <td style="width: 130px;"><kbd>{{ s.k }}</kbd></td>
            <td>{{ s.d }}</td>
          </tr>
        </tbody>
      </table>
      <div class="meta" style="margin-top: 10px;">
        数字键只在输入框外生效；快捷键与命令面板（Ctrl+K）是同一套操作的两条路径。
      </div>
      <div class="dialog-actions">
        <UiButton  @click="!nextPopupDismissed ? dismissNextPopupForever() : reenableNextPopup()">{{ nextPopupDismissed ? '开启“跑完自动提示下一步”' : '关闭“跑完自动提示下一步”' }}</UiButton>
        <span class="spacer"></span>
        <UiButton variant="primary"  @click="helpOpen = false">知道了</UiButton>
      </div>
    </div>
  </div>

  <!-- ① 跑完自动提示下一步 -->
  <div v-if="nextPopup" class="next-popup">
    <div class="np-head">
      <b>任务结束{{ lastFinishedKind ? '（' + lastFinishedKind + '）' : '' }}</b>
      <span v-if="lastJob?.result" class="pill st-done">{{ lastJob.result }}</span>
      <span class="spacer"></span>
      <UiButton  @click="nextPopup = false" title="稍后再说">✕</UiButton>
    </div>
    <div class="np-body">
      <div v-for="a in nextActions" :key="a.id" class="np-row">
        <div class="np-text">
          <div class="np-label">{{ a.label }}</div>
          <div class="meta">{{ a.desc }}</div>
        </div>
        <UiButton  :variant="(a.kind === 'run' || a.kind === 'publish') ? 'primary' : 'default'"
                @click="nextPopup = false; execNextAction(a)">执行</UiButton>
      </div>
    </div>
    <div class="np-foot">
      <UiButton  @click="dismissNextPopupForever">不再自动弹出</UiButton>
      <span class="spacer"></span>
      <UiButton  @click="nextPopup = false">稍后</UiButton>
    </div>
  </div>

  <!-- ③ 退出确认（**应用内**，替代 window.beforeunload 的 Chromium 原生框） -->
  <div v-if="quitDlg.open" class="drawer-mask" @click.self="cancelQuit">
    <div class="dialog" style="width: min(520px, 92vw);">
      <h3>退出绒花墨坊？</h3>
      <div v-if="quitDlg.busy" class="meta" style="line-height: 1.8; margin-bottom: 10px;">
        当前有正在运行的流水线，或存在<b>待审批阶段</b>。<br>
        · 退出会中止正在运行的任务（已完成阶段生成的文件保留，重跑从断点续上）<br>
        · 待审批阶段不受影响，下次打开仍停在审批门
      </div>
      <div v-else class="meta" style="line-height: 1.8; margin-bottom: 10px;">
        当前没有运行中的流水线，也没有待审批阶段，退出不会中断任何工作。<br>
        （“退出必确认”默认开启，可在设置页关闭）
      </div>
      <label v-if="quitDlg.busy" style="display: flex; gap: 8px; align-items: flex-start; margin-bottom: 10px;">
        <input type="checkbox" v-model="quitDlg.agreed" />
        <span>我已了解，确认退出</span>
      </label>
      <div class="dialog-actions">
        <UiButton  @click="cancelQuit">取消</UiButton>
        <UiButton variant="danger-ghost"  :disabled="!quitDlg.agreed" @click="confirmQuit">确认退出</UiButton>
      </div>
    </div>
  </div>

  <!-- 素材页“重新归并 / 重新归并清理”（P2 加固）：应用内确认框 + 勾选护栏，不用 window.confirm -->
  <div v-if="matReMergeDlg.open" class="drawer-mask" @click.self="matReMergeDlg.open = false">
    <div class="dialog" role="dialog" aria-modal="true"
         :aria-label="matReMergeDlg.mode === 'cleanup' ? '重新归并清理' : '重新归并'"
         style="width: min(620px, 92vw);">
      <h3>{{ matReMergeDlg.mode === 'cleanup' ? '重新归并清理' : '重新归并' }}</h3>
      <div class="meta" style="line-height: 1.8; margin-bottom: 12px;">
        <template v-if="matReMergeDlg.mode === 'cleanup'">
          有 <b>{{ (materialReceipt && materialReceipt.rejected_still_referenced) || 0 }}</b>
          篇已否决素材仍在设定集里被引用。这次会按当前未否决的素材重新生成设定集（阶段 1）：<br>
          · 不沿用旧的定稿快照；成功后定稿快照会按新设定更新<br>
          · 会重新调用模型；已写的大纲 / 章节可能需要重跑
        </template>
        <template v-else>
          将重新扫描素材，按当前素材生成新的设定集（阶段 1）；已有设定集会按新结果替换。会调用模型。
        </template>
      </div>
      <label style="display: flex; gap: 8px; align-items: center; min-height: 28px; margin-bottom: 12px;">
        <input type="checkbox" v-model="matReMergeDlg.agreed" />
        <span v-if="matReMergeDlg.mode === 'cleanup'">
          我明白：会按当前未否决的素材重跑阶段 1，定稿快照也会按新结果更新
        </span>
        <span v-else>我明白：会重新生成设定集，已有设定集会按新结果替换</span>
      </label>
      <div v-if="matReMergeDlg.warn" class="meta" style="color: var(--bad); margin-top: 8px;">{{ matReMergeDlg.warn }}</div>
      <div class="dialog-actions">
        <UiButton @click="matReMergeDlg.open = false">取消</UiButton>
        <UiButton variant="danger-ghost"
                  :disabled="!matReMergeDlg.agreed || matReMergeDlg.busy"
                  @click="submitReMerge">
          {{ matReMergeDlg.busy ? "处理中…" : (matReMergeDlg.mode === 'cleanup' ? '确认重新归并清理' : '确认重新归并') }}
        </UiButton>
      </div>
    </div>
  </div>

  <!-- ④ 跳过阶段确认（比 window.confirm 更明确：勾选护栏 + 事后回报缺失产物） -->
  <div v-if="skipDlg.open" class="drawer-mask" @click.self="skipDlg.open = false">    <div class="dialog" style="width: min(560px, 92vw);">
      <h3>跳过阶段 {{ skipDlg.stage }} · {{ STAGE_NAMES[skipDlg.stage] }}</h3>
      <div class="meta" style="line-height: 1.8; margin-bottom: 10px;">
        跳过只会把该阶段标记为“已完成 + 已审批”，<b>不会生成任何文件</b>：<br>
        · 该阶段该生成的文件若缺失，后续阶段可能直接失败<br>
        · progress.json 里会记下 skipped 标记，之后仍可用“打回”回到原状态
      </div>
      <label style="display: flex; gap: 8px; align-items: flex-start; margin-bottom: 10px;">
        <input type="checkbox" v-model="skipDlg.agreed" />
        <span>我确认跳过该阶段，并接受后续阶段可能因文件缺失而失败</span>
      </label>
      <label class="meta">跳过原因（记录到 progress.json，可留空）</label>
      <textarea v-model="skipDlg.reason" rows="2" placeholder="例如：素材不足，先放行后续阶段"></textarea>
      <div v-if="skipDlg.warn" class="meta" style="color: var(--bad); margin-top: 8px;">{{ skipDlg.warn }}</div>
      <div class="dialog-actions">
        <UiButton  @click="skipDlg.open = false">取消</UiButton>
        <UiButton variant="danger-ghost"  :disabled="!skipDlg.agreed || skipDlg.busy" @click="submitSkipStage">{{ skipDlg.busy ? '处理中…' : '确认跳过' }}</UiButton>
      </div>
    </div>
  </div>

  <!-- ⑤ 出厂样例清理确认（勾选护栏 + 明示回收站落点；不用 window.confirm） -->
  <div v-if="facDlg.open" class="drawer-mask" @click.self="facDlg.open = false">
    <div class="dialog" style="width: min(560px, 92vw);">
      <h3>清理出厂样例</h3>
      <div class="meta" style="line-height: 1.8; margin-bottom: 10px;">
        将把 <b>{{ factory ? (factory.match_count || 0) : 0 }}</b> 个与出厂示例
        <b>逐字节一致</b> 的素材文件移入回收站<br>
        <code>data/books/_trash/factory__时间戳/</code>（保留原相对路径，可手工捞回）。<br>
        不删除、不改动用户改过的文件，也不碰 progress.json 与未匹配文件。
      </div>
      <label style="display: flex; gap: 8px; align-items: flex-start; margin-bottom: 10px;">
        <input type="checkbox" v-model="facDlg.agreed" />
        <span>我已了解：仅移动与示例逐字节一致的文件</span>
      </label>
      <div v-if="facDlg.warn" class="meta" style="color: var(--bad); margin-top: 8px;">{{ facDlg.warn }}</div>
      <div class="dialog-actions">
        <UiButton  @click="facDlg.open = false">取消</UiButton>
        <UiButton variant="danger-ghost"  :disabled="!facDlg.agreed || facDlg.busy" @click="submitFactoryClean">{{ facDlg.busy ? '处理中…' : '确认归档' }}</UiButton>
      </div>
    </div>
  </div>

  <!-- ③ 运行日志（失败排障） -->
  <div v-if="logDlg.open" class="drawer-mask" @click.self="logDlg.open = false">
    <div class="dialog" style="width: min(900px, 94vw); max-height: min(84vh, 700px); display: flex; flex-direction: column;">
      <div style="display:flex; align-items:center; margin-bottom:10px; gap:8px;">
        <h3 style="margin:0;">运行日志</h3>
        <span class="meta">{{ logDlg.path }}</span>
        <span v-if="logDlg.total" class="meta">（共 {{ logDlg.total }} 行，显示末尾 {{ logDlg.lines.length }} 行）</span>
        <span class="spacer"></span>
        <UiButton  @click="openRunLog">刷新</UiButton>
        <UiButton  @click="logDlg.open = false">关闭</UiButton>
      </div>
      <div v-if="logDlg.loading" class="empty">读取中…</div>
      <div v-else-if="!logDlg.lines.length" class="empty">{{ logDlg.hint || '（日志为空）' }}</div>
      <pre v-else class="log-body">{{ logDlg.lines.join('\n') }}</pre>
    </div>
  </div>

  <!-- 熔断恢复对话框（shadcn-vue 试点：UiDialog + UiButton） -->
  <UiDialog v-model="circuitBreakerShow" title="⚠️ 预算 / 单章上限已到，流水线已暂停" width="520px">
    <div class="meta" style="margin-bottom: 10px;">
      已用 {{ fmtYuan(state.cost.spent_yuan) }} / 限额 {{ fmtYuan(state.cost.limit_yuan) }}
      · 本轮累计 {{ fmtTok(state.budget.tokens_used) }} token
    </div>
    <div v-if="state.budget.paused_message" class="meta" style="margin-bottom: 10px; line-height: 1.6;">
      {{ state.budget.paused_message }}
    </div>
    <div class="meta" style="margin-bottom: 10px; line-height: 1.6;">
      建议：到“设置 → 预算与止烧”把对应的上限调大（单章超了就调“单章预算”，
      整轮超了就调“单轮累计上限”），再点下面的按钮。
    </div>
    <div class="meta" style="margin-bottom: 4px; line-height: 1.6;">
      将从阶段 {{ restartFromStage }} 继续运行（该阶段之后的内容尚未生成）。<br>
      <strong>已完成的章节不会被重写</strong>，已完成阶段保持现状。
    </div>
    <div v-if="restartError" class="meta" style="margin-top: 10px; color: var(--bad, #b3261e); line-height: 1.6;">
      ⚠ {{ restartError }}
    </div>
    <template #footer>
      <UiButton variant="ghost" :disabled="restartBusy" @click="circuitBreakerShow = false">取消</UiButton>
      <UiButton variant="primary" :disabled="restartBusy" @click="confirmRestart">
        {{ restartBusy ? "正在启动…" : ("恢复并继续（从阶段 " + restartFromStage + "）") }}
      </UiButton>
    </template>
  </UiDialog>

  <!-- 中途修改设定免责声明 -->
  <div v-if="settingEditDisclaimer" class="drawer-mask">
    <div class="dialog" style="width: min(520px, 92vw);">
      <h3>⚠️ 中途修改设定</h3>
      <div class="meta" style="margin-bottom: 16px; line-height: 1.8;">
        <p><strong>免责声明：</strong></p>
        <ul style="padding-left: 20px; margin: 8px 0;">
          <li>修改设定只会影响<strong>后续章节</strong>的生成</li>
          <li>已完成的章节不会被重写</li>
          <li>滚动摘要会在下一章节自动包含新设定</li>
          <li>大纲不会自动重跑（除非您手动打回）</li>
        </ul>
        <p>继续？</p>
      </div>
      <div class="dialog-actions">
        <span class="spacer"></span>
        <UiButton  @click="cancelSettingEdit">取消</UiButton>
        <UiButton variant="primary"  @click="confirmSettingEdit">确认继续</UiButton>
      </div>
    </div>
  </div>

  <!-- 设定编辑面板 -->
  <div v-if="settingEditOpen" class="drawer-mask">
    <div class="dialog" style="width: min(760px, 94vw); height: min(80vh, 600px); display: flex; flex-direction: column;">
      <div style="display:flex; align-items:center; margin-bottom:12px;">
        <h3 style="margin:0;">编辑设定集</h3>
        <span class="spacer"></span>
        <span class="meta">修改后将在下一章节生效</span>
      </div>
      <textarea
        :value="JSON.stringify(originalSetting, null, 2)"
        @input="originalSetting = JSON.parse($event.target.value)"
        style="flex: 1; font-family: monospace; font-size: 13px; resize: none; border: 1px solid var(--border); border-radius: 8px; padding: 12px;"
        spellcheck="false"
      ></textarea>
      <div class="dialog-actions" style="margin-top: 12px;">
        <span class="spacer"></span>
        <UiButton  @click="settingEditOpen = false">取消</UiButton>
        <UiButton variant="primary"  @click="saveSettingEdit">保存</UiButton>
      </div>
    </div>
  </div>

  <!-- 章节历史版本（回退） -->
  <div v-if="histOpen" class="drawer-mask">
    <div class="dialog" style="width: min(680px, 94vw); max-height: min(80vh, 620px); display: flex; flex-direction: column;">
      <div style="display:flex; align-items:center; margin-bottom:10px;">
        <h3 style="margin:0;">第 {{ histN }} 章 · 版本历史</h3>
        <span class="spacer"></span>
        <UiButton  @click="histOpen = false">关闭</UiButton>
      </div>
      <div class="meta" style="margin-bottom:10px;">
        备份目录 data/chapters/history/ch{{ String(histN).padStart(2, "0") }}_vM.md ·
        当前稿：{{ histCurrent || "（无）" }}
      </div>
      <div v-if="histLoading" class="empty">读取中…</div>
      <div v-else-if="!histVersions.length" class="empty">
        暂无历史版本 —— 每次用“精修”改稿前会自动备份一版
      </div>
      <div v-else style="overflow:auto;">
        <table class="cost-table">
          <thead>
            <tr><th>版本</th><th>字数</th><th>quality</th><th>备份时间</th><th>文件</th><th></th></tr>
          </thead>
          <tbody>
            <tr v-for="v in histVersions" :key="v.version">
              <td>v{{ v.version }}</td>
              <td>{{ v.words }}</td>
              <td>{{ v.quality || "-" }}</td>
              <td>{{ v.mtime }}</td>
              <td class="title-cell">{{ v.file }}</td>
              <td>
                <UiButton variant="primary"  :disabled="histBusy"
                        @click="restoreChapterVersion(v)">回退到此版</UiButton>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="dialog-actions" style="margin-top:12px;">
        <span class="meta">回退前当前稿会再存一版，不会丢稿</span>
        <span class="spacer"></span>
        <UiButton  @click="openHistory(histN)">刷新</UiButton>
      </div>
    </div>
  </div>

  <!-- 初始化向导（C1） -->
  <div v-if="showInitWizard" class="drawer-mask" @click.self="closeInitWizard">
    <div class="dialog init-dlg" style="width: min(560px, 92vw);" role="dialog" aria-modal="true"
         aria-labelledby="init-dlg-title">
      <div class="init-dlg-head">
        <h3 id="init-dlg-title" style="margin:0;">项目初始化向导</h3>
        <span class="spacer"></span>
        <!-- 2026-12-03：作者点名“关不掉，没有任何关闭或叉叉按钮”。
             关闭是**允许**的：书名/章数在“设置 → 项目”里还能填（本文件 9182 行原本就这么写）。
             不能关的模态只会在用户还没想好书名时把人卡死在首屏。 -->
        <button class="init-close" aria-label="关闭初始化向导" title="关闭（稍后可在“设置 → 项目”里填）"
                @click="closeInitWizard">✕</button>
      </div>
      <div class="meta" style="margin-bottom: 12px;">
        首次使用绒花墨坊，请先配置书籍基本信息。所有设置后续可在“设置”页修改。
      </div>
      <div class="art-row" style="margin: 8px 0;">
        <span class="art-label">书名 *</span>
        <input v-model="initBookName" class="text-input" style="flex:1; min-width:0;" placeholder="如：示例书名" />
      </div>
      <div class="art-row" style="margin: 8px 0;">
        <span class="art-label">类型</span>
        <select v-model="initBookType" class="model-select" style="flex:0 0 160px; max-width:160px;">
          <option>奇幻</option>
          <option>科幻</option>
          <option>都市</option>
          <option>悬疑</option>
          <option>历史</option>
          <option>言情</option>
          <option>其他</option>
        </select>
      </div>
      <div class="art-row" style="margin: 8px 0;">
        <span class="art-label">章节数 *</span>
        <input v-model.number="initChapters" type="number" min="1" max="999" class="text-input" style="width: 120px;" />
      </div>
      <div class="art-row" style="margin: 8px 0; align-items: flex-start;">
        <span class="art-label">运行引擎</span>
        <div style="flex: 1; min-width: 0;">
          <!-- 2026-11-26：direct / hermes 两项已随 F8 删除后仍留在这里 ——
               选了会写出一个“下次启动必报 ERROR”的 engine 值。现在只留生效的两项。
               2026-12-03：选项文案原来有 50 多字，原生 select 会把选中项**整段画到框外**
               （作者截图里的“超出边框的超长条条”）。这里只留短名，解释放到下面一行。 -->
          <select v-model="initEngine" class="model-select" style="width:100%; min-width:0;">
            <option value="dsh">DSH 后台执行（推荐）</option>
            <option value="self">只出任务书（不调模型）</option>
          </select>
          <div class="meta" style="margin-top: 4px; line-height: 1.7;">
            默认 <b>DSH</b>：由本机 DeepSeek Harness 调模型，凭据与额度都在那边；
            墨坊自己不存密钥。随时可在“设置 → 引擎与模型”里切换。
          </div>
        </div>
      </div>
      <div class="art-row" style="margin: 8px 0; align-items: flex-start;">
        <span class="art-label">风格笔记</span>
        <div style="flex: 1; min-width: 0;">
          <textarea v-model="initStyleNotes" rows="3" class="prompt-text" style="width:100%;"
                    placeholder="可选：补充写作风格要求（可在设置页修改）"></textarea>
        </div>
      </div>
      <div class="dialog-actions">
        <!-- 明确给出“先不填”的出口，和右上角 ✕ 是同一件事的两个入口 -->
        <button class="mini" @click="closeInitWizard">稍后再说</button>
        <span class="meta">关掉也可在“项目”页的“本书信息”里改</span>
        <span class="spacer"></span>
        <UiButton variant="primary"  @click="submitInitWizard">确认初始化</UiButton>
      </div>
    </div>
  </div>

  <!-- 初始化确认（应用内弹框 + 勾选护栏；2026-12-31 替换原生 window.confirm，S-12） -->
  <div v-if="initConfirm.open" class="drawer-mask" @click.self="initConfirm.open = false">
    <div class="dialog" style="width: min(480px, 92vw);" role="dialog" aria-modal="true"
         aria-labelledby="init-confirm-title">
      <h3 id="init-confirm-title">确认初始化项目？</h3>
      <div class="meta" style="line-height: 1.8; margin-bottom: 10px;">
        书名：{{ initBookName }}<br>
        类型：{{ initBookType }}<br>
        章节数：{{ initChapters }}<br>
        将保存为这个项目的设置，随时可在“项目”页修改。
      </div>
      <label style="display: flex; gap: 8px; align-items: flex-start; margin-bottom: 10px;">
        <input type="checkbox" v-model="initConfirm.agreed" />
        <span>我确认用这组信息初始化项目</span>
      </label>
      <div class="dialog-actions">
        <UiButton  @click="initConfirm.open = false">取消</UiButton>
        <UiButton variant="primary"  :disabled="!initConfirm.agreed || initConfirm.busy"
                  @click="confirmInitWizard">{{ initConfirm.busy ? '初始化中…' : '确认初始化' }}</UiButton>
      </div>
    </div>
  </div>

  <!-- 外部协作开关确认（应用内弹框 + 勾选护栏；2026-12-31 替换原生 window.confirm，S-12） -->
  <div v-if="agentSwitchDlg.open" class="drawer-mask" @click.self="agentSwitchDlg.open = false">
    <div class="dialog" style="width: min(560px, 92vw);" role="dialog" aria-modal="true"
         aria-labelledby="agent-switch-title">
      <h3 id="agent-switch-title">确认{{ agentSwitchDlg.target ? '开启' : '关闭' }}外部协作？</h3>
      <div class="meta" style="line-height: 1.8; margin-bottom: 10px;">
        <template v-if="agentSwitchDlg.target">
          开启后，外部程序（推荐用 DSH）可以通过本机接口驱动墨坊跑流水线。
          为避免两边同时跑，界面上的运行按钮会暂时锁着。<br>
          审批 / 打回 / 归档 / 恢复 / 项目创建仍只允许在这个界面里手动做。
        </template>
        <template v-else>
          关闭后，DSH 与其他外部程序都无法再调用本机；界面上的运行按钮恢复可点。
        </template>
      </div>
      <label style="display: flex; gap: 8px; align-items: flex-start; margin-bottom: 10px;">
        <input type="checkbox" v-model="agentSwitchDlg.agreed" />
        <span>我确认{{ agentSwitchDlg.target ? '开启' : '关闭' }}外部协作</span>
      </label>
      <div class="dialog-actions">
        <UiButton  @click="agentSwitchDlg.open = false">取消</UiButton>
        <UiButton variant="primary"  :disabled="!agentSwitchDlg.agreed || agentSwitchDlg.busy"
                  @click="confirmAgentMode">{{ agentSwitchDlg.busy ? '处理中…' : (agentSwitchDlg.target ? '确认开启' : '确认关闭') }}</UiButton>
      </div>
    </div>
  </div>

  <!-- ⑤ 归档查看（只读）：内容清单 + 单文件预览 —— 不用“先恢复才能看” -->
  <div v-if="archViewer.open" class="drawer-mask" @click.self="archViewer.open = false">
    <div class="dialog" style="width: min(960px, 96vw); max-height: min(86vh, 760px); display: flex; flex-direction: column;">
      <div style="display:flex; align-items:center; margin-bottom:8px; gap:8px;">
        <h3 style="margin:0;">查看归档 · {{ archViewer.name }}</h3>
        <span class="meta">{{ archViewer.count }} 个文件 · {{ fmtSize(archViewer.total) }}</span>
        <span v-if="archViewer.truncated" class="meta">（条目过多，只显示前 {{ archViewer.count }} 项）</span>
        <span class="spacer"></span>
        <UiButton  @click="archViewer.open = false">关闭</UiButton>
      </div>
      <div class="meta" style="margin-bottom:8px;">
        {{ archViewer.root }} —— 只读预览，不改动任何数据；要动它请先“恢复”
      </div>
      <div v-if="archViewer.loading" class="empty">读取中…</div>
      <div v-else-if="archViewer.error" class="empty" style="color: var(--bad);">{{ archViewer.error }}</div>
      <template v-else>
        <div style="display:flex; gap:12px; min-height:0; flex:1;">
          <div style="width: 36%; overflow:auto; border-right:1px solid var(--border); padding-right:6px;">
            <div v-for="e in archViewer.entries" :key="e.path"
                 style="cursor:pointer; padding:3px 6px; font-size: 13px; border-radius:4px; word-break:break-all;"
                 :style="e.path === archViewer.current ? { background: 'var(--accent)', color: '#fff' } : {}"
                 @click="viewArchiveFile(e.path)">
              {{ e.path }}<span class="meta"> · {{ fmtSize(e.size) }}</span>
            </div>
            <div v-if="!archViewer.entries.length" class="empty">归档内没有文件</div>
          </div>
          <div style="flex:1; min-width:0; display:flex; flex-direction:column;">
            <div class="meta" style="margin-bottom:4px;">{{ archViewer.current || '（左侧点选文件）' }}</div>
            <div v-if="archViewer.contentLoading" class="empty">读取中…</div>
            <div v-else-if="archViewer.contentError" class="empty" style="color: var(--bad);">{{ archViewer.contentError }}</div>
            <pre v-else class="log-body" style="flex:1; overflow:auto; margin:0;">{{ archViewer.content }}</pre>
          </div>
        </div>
      </template>
    </div>
  </div>

  <!-- ⑥ 归档删除确认：应用内对话框 + 勾选护栏 + 输入书名（不用 window.confirm） -->
  <div v-if="archDelete.open" class="drawer-mask" @click.self="archDelete.open = false">
    <div class="dialog" style="width: min(560px, 92vw);">
      <h3>删除归档 · {{ archDelete.name }}</h3>
      <div class="meta" style="line-height: 1.9; margin-bottom: 10px;">
        · 默认移入回收站 <code>data/books/_trash/</code> —— 列表里不再显示，需要时可手工找回<br>
        · 勾选“彻底删除”则直接抹掉目录，<b style="color: var(--bad);">不可恢复</b><br>
        · 只影响这份归档，不动当前工作区
      </div>
      <label style="display: flex; gap: 8px; align-items: flex-start; margin-bottom: 10px;">
        <input type="checkbox" v-model="archDelete.purge" />
        <span>彻底删除（跳过回收站，不可恢复）</span>
      </label>
      <label style="display: flex; gap: 8px; align-items: flex-start; margin-bottom: 10px;">
        <input type="checkbox" v-model="archDelete.agreed" />
        <span>我确认删除归档“{{ archDelete.name }}”</span>
      </label>
      <label class="meta">输入归档名以确认</label>
      <input v-model="archDelete.confirm" class="text-input" :placeholder="archDelete.name" />
      <div v-if="archDelete.warn" class="meta" style="color: var(--bad); margin-top: 8px;">{{ archDelete.warn }}</div>
      <div class="dialog-actions">
        <UiButton  @click="archDelete.open = false">取消</UiButton>
        <UiButton variant="danger-ghost"  :disabled="!archDelete.agreed || archDelete.busy" @click="submitDeleteArchive">{{ archDelete.busy ? '处理中…' : (archDelete.purge ? '彻底删除' : '移入回收站') }}</UiButton>
      </div>
    </div>
  </div>
</template>
