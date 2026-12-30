<script setup>
/**
 * 写作讨论问答（2026-12-30 · 问卷 1230：D1=A / D3=B / D4=A / D5=C+ / D6=B）
 *
 * ## 入口唯一
 *
 * 挂在本页（DiscussBookPanel）头部动作区的一个“问答”按钮 + 一个弹层（`UiDialog`），
 * 不新增顶层页签、不另放第二个入口（与“写前问询台”同一族的唯一入口口径）。
 *
 * ## 数据契约（全部来自 `/qa/*`，后端在 `utils/qa.py` / `qa_ai.py`）
 *
 * | 端点 | 用途 |
 * |---|---|
 * | `GET /qa/list?scope=book|general` | 卷清单（本书 / 总则跨书） |
 * | `GET /qa/read?scope=&deck=` | 题面 + 每题当前答案/历史 + summary |
 * | `POST /qa/generate` | AI 出题（耗 token；题数 1–80；卷内可累计到几百） |
 * | `POST /qa/repose` | 重摆一题（再摆几个 / 撕题反问后重出） |
 * | `POST /qa/answer` | 作者六态作答（pick/amend/reject/askback/skip/self） |
 * | `POST /qa/merge` | 并进书级讨论定稿 / 并进规格书（只取 pick/amend；作者本人点） |
 *
 * ## 界面纪律（S-11 / S-10）
 *
 * - 只用 `Ui*` 基座 + 全局工具类（`.row` / `.stack` / `.row-wrap` / `.meta`）+ 主题变量；
 *   **不写 `<style scoped>`**、**不写死 hex**；类名 `qa-` 前缀；字号只用 11/12/13/14/15/17/18/22 档；
 * - 六态都能点到：选这个 / 否定这个（理由可空）/ 改一句 / 这题问错了（反问）/ 跳过 / 我自判；
 * - 空态、读不到、出错都有文案；没数据不说 0；总则卷不显示并进按钮并说明原因；
 * - 每题“记录”可展开看历史（谁/何时/什么动作/理由/选项快照）。
 */
import { computed, ref, watch } from "vue";
import UiButton from "./components/ui/UiButton.vue";
import UiDialog from "./components/ui/UiDialog.vue";

const props = defineProps({
  api: { type: Function, required: true },
  open: { type: Boolean, default: false },
});
const emit = defineEmits(["update:open", "say", "merged"]);

const PAGE_SIZE = 8;
const MAX_COUNT = 80;

// ---------------------------------------------------------------- 状态
const scope = ref("book");
const decks = ref([]);
const loading = ref(false);
const err = ref("");
const currentId = ref("");
const deckData = ref(null);          // /qa/read 的返回
const busy = ref(false);
const genBusy = ref(false);
const genCount = ref(20);
const genMode = ref("batch");
const genTopic = ref("");
const genOutcome = ref("");
const genErr = ref("");
const mergeOutcome = ref("");
const page = ref(0);
const stepIndex = ref(0);
const onlyUnset = ref(false);
const historyOpen = ref("");
const editMode = ref("");            // amend | askback | self | reject_q | reject_opt
const editQid = ref("");
const editK = ref("");
const editText = ref("");
const editLabel = ref("");

const deck = computed(() => deckData.value?.deck || null);
const summary = computed(() => deckData.value?.summary || {
  locked: [], askback: [], open: [], rejected: [], skipped: [], self: [],
});
const questions = computed(() => deck.value?.questions || []);
const answered = computed(() => Number(deckData.value?.answered || 0));
const total = computed(() => Number(deckData.value?.total || 0));
const lockedCount = computed(() => (summary.value.locked || []).length);

const counts = computed(() => ({
  locked: (summary.value.locked || []).length,
  askback: (summary.value.askback || []).length,
  open: (summary.value.open || []).length,
  rejected: (summary.value.rejected || []).length,
  skipped: (summary.value.skipped || []).length,
  self: (summary.value.self || []).length,
}));

const unsetQuestions = computed(() => questions.value.filter(
  (q) => !["pick", "amend"].includes(q.state)));
const filtered = computed(() => (onlyUnset.value ? unsetQuestions.value : questions.value));
const pageCount = computed(() => Math.max(1, Math.ceil(filtered.value.length / PAGE_SIZE)));
const paged = computed(() => {
  const p = Math.min(Math.max(0, page.value), pageCount.value - 1);
  return filtered.value.slice(p * PAGE_SIZE, (p + 1) * PAGE_SIZE);
});
const stepQ = computed(() => {
  if (!filtered.value.length) return null;
  const i = Math.min(Math.max(0, stepIndex.value), filtered.value.length - 1);
  return filtered.value[i];
});
const displayQuestions = computed(() => (deck.value?.mode === "step"
  ? (stepQ.value ? [stepQ.value] : [])
  : paged.value));

const editHint = computed(() => ({
  amend: "改一句：用你自己的说法代替选项（必填）",
  askback: "这题问错了（反问）：说清为什么问错了，交回 AI 重出这道题（必填）",
  self: "我自判，不再问：写一句自己的决定（可空）",
  reject_q: "否定整题：理由可空；被否的题不会并进下游",
  reject_opt: "否定这个选项：理由可空；这个选项仍会被保留在题面里，只是标成已否",
}[editMode.value] || ""));

const STATE_LABEL = {
  open: "未答", pick: "已选", amend: "已改一句", reject: "已否",
  askback: "已撕题反问", skip: "已跳过", self: "你自判",
};
const STATE_PILL = {
  open: "", pick: "ok", amend: "ok", reject: "warn",
  askback: "warn", skip: "", self: "warn",
};

function stateLabel(s) { return STATE_LABEL[s] || s || "未答"; }
function statePill(s) { return STATE_PILL[s] || ""; }
function isLocked(q) { return ["pick", "amend"].includes(q.state); }
function pickedKey(q) { return (q.answer || {}).kind === "pick" ? String((q.answer || {}).k || "") : ""; }
function rejectedKeys(q) {
  return (q.history || []).filter((h) => h.kind === "reject" && h.k).map((h) => String(h.k));
}
function fmtTime(s) {
  const t = String(s || "");
  if (!t) return "—";
  return t.replace("T", " ").slice(0, 16);
}

function payload(r) {
  if (!r) return {};
  if (r.data && typeof r.data === "object") return r.data;
  return {};
}

function say(m) { emit("say", m); }
function okMsg(m) { say(m); }

// ---------------------------------------------------------------- 读 / 出题
async function loadDecks() {
  loading.value = true;
  err.value = "";
  try {
    const r = await props.api("/qa/list?scope=" + encodeURIComponent(scope.value), "GET");
    const d = payload(r);
    if (r.status !== 200 || d.ok === false) {
      err.value = d.error || ("读卷清单失败：HTTP " + r.status);
      decks.value = [];
      return;
    }
    decks.value = d.decks || [];
    if (!decks.value.some((x) => x.id === currentId.value && x.ok !== false)) {
      const first = decks.value.find((x) => x.ok !== false) || decks.value[0];
      if (first) await loadDeck(first.id);
      else { currentId.value = ""; deckData.value = null; }
    }
  } catch (e) {
    err.value = "读卷清单失败：" + String(e).slice(0, 120);
  } finally {
    loading.value = false;
  }
}

async function loadDeck(deckId) {
  if (!deckId) { deckData.value = null; return; }
  try {
    const r = await props.api("/qa/read?scope=" + encodeURIComponent(scope.value)
      + "&deck=" + encodeURIComponent(deckId), "GET");
    const d = payload(r);
    if (r.status !== 200 || d.ok === false) {
      err.value = d.error || ("读这卷失败：HTTP " + r.status);
      return;
    }
    const changed = currentId.value !== deckId;
    currentId.value = deckId;
    deckData.value = d;
    historyOpen.value = "";
    closeEdit();
    if (changed) { page.value = 0; stepIndex.value = 0; onlyUnset.value = false; }
    page.value = Math.min(page.value, pageCount.value - 1);
    if (stepIndex.value > Math.max(0, filtered.value.length - 1)) {
      stepIndex.value = Math.max(0, filtered.value.length - 1);
    }
  } catch (e) {
    err.value = "读这卷失败：" + String(e).slice(0, 120);
  }
}

async function refreshCurrent() {
  await loadDecks();
  if (currentId.value) await loadDeck(currentId.value);
}

function switchScope(s) {
  if (scope.value === s) return;
  scope.value = s;
  currentId.value = "";
  deckData.value = null;
  decks.value = [];
  err.value = "";
  genOutcome.value = "";
  genErr.value = "";
  mergeOutcome.value = "";
  closeEdit();
  loadDecks();
}

async function generate() {
  if (genBusy.value) return;
  const n = Number(genCount.value);
  if (!Number.isFinite(n) || n < 1 || n > MAX_COUNT) {
    genErr.value = "题数要在 1–" + MAX_COUNT + " 之间（想要几百题就多出几卷累计）";
    return;
  }
  genBusy.value = true;
  genErr.value = "";
  genOutcome.value = "";
  mergeOutcome.value = "";
  try {
    const r = await props.api("/qa/generate", "POST", {
      scope: scope.value, mode: genMode.value, count: n, topic: String(genTopic.value || "").trim(),
    });
    const d = payload(r);
    if (r.status !== 200 || d.ok === false) {
      const its = (d.issues || []).slice(0, 3).join("；");
      genErr.value = (d.error || ("出题失败：HTTP " + r.status)) + (its ? "（" + its + "）" : "");
      return;
    }
    const dk = d.deck || {};
    let msg = "已出新卷《" + (dk.title || dk.id || "") + "》（" + (dk.questions || []).length + " 题）";
    if ((d.dropped || []).length) msg += "；有 " + d.dropped.length + " 道因与已有问答重复被丢弃";
    genOutcome.value = msg;
    say(msg);
    decks.value = [];
    await loadDecks();
    if (dk.id) await loadDeck(dk.id);
  } catch (e) {
    genErr.value = "出题失败：" + String(e).slice(0, 120);
  } finally {
    genBusy.value = false;
  }
}

// ---------------------------------------------------------------- 六态作答
async function postAnswer(body) {
  if (busy.value) return;
  busy.value = true;
  err.value = "";
  genOutcome.value = "";
  genErr.value = "";
  mergeOutcome.value = "";
  try {
    const r = await props.api("/qa/answer", "POST", {
      scope: scope.value, deck: currentId.value, ...body,
    });
    const d = payload(r);
    if (r.status !== 200 || d.ok === false) {
      err.value = d.error || ("作答失败：HTTP " + r.status);
      return false;
    }
    closeEdit();
    await refreshCurrent();
    return true;
  } catch (e) {
    err.value = "作答失败：" + String(e).slice(0, 120);
    return false;
  } finally {
    busy.value = false;
  }
}

async function pick(q, k) {
  if (busy.value) return;
  await postAnswer({ qid: q.id, kind: "pick", k });
}

async function skip(q) {
  if (busy.value) return;
  await postAnswer({ qid: q.id, kind: "skip" });
}

function openEdit(mode, q, k = "", label = "") {
  editMode.value = mode;
  editQid.value = q.id;
  editK.value = k;
  editLabel.value = label;
  editText.value = "";
}
function closeEdit() {
  editMode.value = "";
  editQid.value = "";
  editK.value = "";
  editLabel.value = "";
  editText.value = "";
}

async function submitEdit() {
  const t = String(editText.value || "").trim();
  if (editMode.value === "amend") {
    if (!t) { err.value = "改一句要写你的说法"; return; }
    await postAnswer({ qid: editQid.value, kind: "amend", text: t });
  } else if (editMode.value === "askback") {
    if (!t) { err.value = "撕题反问要写一句：这题为什么问错了"; return; }
    await postAnswer({ qid: editQid.value, kind: "askback", text: t });
  } else if (editMode.value === "self") {
    await postAnswer({ qid: editQid.value, kind: "self", text: t });
  } else if (editMode.value === "reject_q") {
    await postAnswer({ qid: editQid.value, kind: "reject", text: t, reason: t });
  } else if (editMode.value === "reject_opt") {
    await postAnswer({ qid: editQid.value, kind: "reject", k: editK.value, reason: t });
  }
}

async function repose(q) {
  if (busy.value) return;
  busy.value = true;
  err.value = "";
  genOutcome.value = "";
  genErr.value = "";
  mergeOutcome.value = "";
  try {
    const tip = q.state === "askback" ? String((q.answer || {}).text || "") : "";
    const r = await props.api("/qa/repose", "POST", {
      scope: scope.value, deck: currentId.value, qid: q.id, tip,
    });
    const d = payload(r);
    if (r.status !== 200 || d.ok === false) {
      err.value = d.error || ("重摆失败：HTTP " + r.status);
      return;
    }
    okMsg("已重出 " + q.id + " 第 " + d.variant + " 版选项");
    await refreshCurrent();
  } catch (e) {
    err.value = "重摆失败：" + String(e).slice(0, 120);
  } finally {
    busy.value = false;
  }
}

// ---------------------------------------------------------------- 并进（作者本人点）
async function merge(target) {
  if (busy.value || scope.value !== "book" || !currentId.value) return;
  busy.value = true;
  err.value = "";
  genOutcome.value = "";
  genErr.value = "";
  mergeOutcome.value = "";
  try {
    const r = await props.api("/qa/merge", "POST", {
      scope: "book", deck: currentId.value, target,
    });
    const d = payload(r);
    if (r.status === 403) {
      err.value = d.error || "并进要作者在桌面上点（外部 Agent 不能代签）";
      return;
    }
    if (r.status !== 200 || d.ok === false) {
      err.value = d.error || ("并进失败：HTTP " + r.status);
      return;
    }
    mergeOutcome.value = d.message || "已并进";
    okMsg(mergeOutcome.value);
    if (target === "spec") emit("merged");
    await refreshCurrent();
  } catch (e) {
    err.value = "并进失败：" + String(e).slice(0, 120);
  } finally {
    busy.value = false;
  }
}

// ---------------------------------------------------------------- 翻页 / 逐题 / 记录
function prevPage() { if (page.value > 0) page.value -= 1; }
function nextPage() { if (page.value < pageCount.value - 1) page.value += 1; }
function prevStep() {
  if (stepIndex.value > 0) stepIndex.value -= 1;
}
function nextStep() {
  if (stepIndex.value < filtered.value.length - 1) stepIndex.value += 1;
}
function toggleFilter() {
  onlyUnset.value = !onlyUnset.value;
  page.value = 0;
  stepIndex.value = 0;
}
function toggleHistory(qid) {
  historyOpen.value = historyOpen.value === qid ? "" : qid;
}

watch(() => props.open, (v) => {
  if (v) {
    err.value = "";
    genErr.value = "";
    genOutcome.value = "";
    mergeOutcome.value = "";
    loadDecks();
  }
});

defineExpose({ load: loadDecks });
</script>

<template>
  <UiDialog :model-value="open" title="写作讨论问答" width="1040px"
            @update:model-value="$emit('update:open', $event)">
    <div class="qa-wrap" data-f="qa-dialog">
      <div class="row-wrap qa-head">
        <span class="qa-pill" data-f="qa-progress">已答 {{ answered }} / {{ total }}</span>
        <button class="qa-tab" :class="{ on: scope === 'book' }" data-f="qa-scope-book"
                @click="switchScope('book')">本书</button>
        <button class="qa-tab" :class="{ on: scope === 'general' }" data-f="qa-scope-general"
                @click="switchScope('general')">总则（跨书）</button>
        <span class="meta qa-head-note">
          {{ scope === "book"
            ? "AI 读这本书的材料出题；答一题算一题。"
            : "跨书总则：通用偏好 / 品味，换书不丢。" }}
        </span>
      </div>
      <div class="row-wrap qa-genbar">
        <span class="meta">问 AI 出题：</span>
        <label class="qa-inline-label">题数
          <input class="qa-input qa-count" type="number" min="1" :max="MAX_COUNT"
                 v-model.number="genCount" data-f="qa-count" />
        </label>
        <select class="qa-select" v-model="genMode" data-f="qa-mode">
          <option value="batch">按卷批量</option>
          <option value="step">逐题</option>
        </select>
        <input class="qa-input qa-topic" v-model="genTopic" data-f="qa-topic"
               placeholder="想重点问什么（可空）" />
        <UiButton variant="primary" data-f="qa-generate" :disabled="genBusy || loading"
                  @click="generate"
                  title="调模型读这本书的材料出一卷带选项的题（会花 token；一次最多 80 题，多出几卷累计到几百）">
          {{ genBusy ? "AI 出题中…" : "让 AI 出题" }}
        </UiButton>
      </div>

      <div v-if="genErr" class="qa-err" data-f="qa-err">⚠ {{ genErr }}</div>
      <div v-if="genOutcome" class="qa-ok" data-f="qa-ok">{{ genOutcome }}</div>
      <div v-if="mergeOutcome" class="qa-ok" data-f="qa-ok">{{ mergeOutcome }}</div>
      <div v-if="err" class="qa-err" data-f="qa-err">⚠ {{ err }}</div>

      <div v-if="loading" class="qa-empty">读问答…</div>
      <div v-else-if="!decks.length" class="qa-empty" data-f="qa-empty">
        还没有问答卷。点上方“让 AI 出题”—— 它会读讨论 / 设定 / 大纲 / 规格书，出一卷带选项的题。
      </div>

      <div v-else class="qa-body">
        <aside class="qa-side">
          <div class="qa-side-title row">
            <b>问答卷</b>
            <span class="meta">{{ decks.length }} 卷</span>
          </div>
          <ul class="qa-deck-list">
            <li v-for="d in decks" :key="d.id" class="qa-deck"
                :class="{ sel: d.id === currentId }" data-f="qa-deck" :data-deck="d.id"
                @click="loadDeck(d.id)">
              <div class="row qa-deck-row">
                <span class="qa-deck-title">{{ d.title || d.id }}</span>
                <span style="flex: 1"></span>
                <span class="pill" :class="d.answered ? 'ok' : 'warn'">{{ d.answered || 0 }}/{{ d.total || 0 }}</span>
              </div>
              <div class="meta">{{ d.mode === "step" ? "逐题" : "按卷" }} · {{ fmtTime(d.created_at) }}</div>
              <div v-if="d.ok === false" class="qa-err">读不出：{{ d.error || "坏数据" }}</div>
            </li>
          </ul>
        </aside>

        <section class="qa-main">
          <template v-if="deck">
            <div class="row-wrap qa-deck-head">
              <b class="qa-deck-name" data-f="qa-deck-title">{{ deck.title || deck.id }}</b>
              <span class="qa-pill ok">已锁定 {{ counts.locked }}</span>
              <span v-if="counts.askback" class="qa-pill warn">反问 {{ counts.askback }}</span>
              <span v-if="counts.rejected" class="qa-pill warn">已否 {{ counts.rejected }}</span>
              <span v-if="counts.skipped" class="qa-pill">跳过 {{ counts.skipped }}</span>
              <span v-if="counts.self" class="qa-pill warn">你自判 {{ counts.self }}</span>
              <span v-if="counts.open" class="qa-pill">未答 {{ counts.open }}</span>
              <span style="flex: 1"></span>
              <UiButton v-if="deck.mode !== 'step'" :variant="onlyUnset ? 'on' : 'default'"
                        data-f="qa-only-unset"
                        :disabled="!unsetQuestions.length" @click="toggleFilter">
                只看未定（{{ unsetQuestions.length }}）
              </UiButton>
            </div>
            <div class="meta qa-deck-sub">
              {{ deck.mode === "step"
                ? "逐题：一题一屏，可“再摆几个”/“跳过”。"
                : "按卷：一页 8 题，翻页看。" }}
            </div>

            <div v-if="!filtered.length" class="qa-empty" data-f="qa-empty">
              这一卷没有符合条件的题（可能都被你定了）。把“只看未定”关掉看全部。
            </div>

            <template v-else>
              <div v-if="deck.mode === 'step'" class="row qa-stepnav">
                <UiButton data-f="qa-step-prev" :disabled="stepIndex <= 0"
                          @click="prevStep">上一题</UiButton>
                <span class="meta">第 {{ Math.min(stepIndex + 1, filtered.length) }} / {{ filtered.length }} 题</span>
                <UiButton data-f="qa-step-next" :disabled="stepIndex >= filtered.length - 1"
                          @click="nextStep">下一题</UiButton>
                <span style="flex: 1"></span>
                <UiButton :variant="onlyUnset ? 'on' : 'default'"
                          :disabled="!unsetQuestions.length" @click="toggleFilter">
                  只看未定
                </UiButton>
              </div>
              <div v-else class="row qa-pagenav">
                <UiButton data-f="qa-page-prev" :disabled="page <= 0"
                          @click="prevPage">上一页</UiButton>
                <span class="meta">第 {{ Math.min(page + 1, pageCount) }} / {{ pageCount }} 页</span>
                <UiButton data-f="qa-page-next" :disabled="page >= pageCount - 1"
                          @click="nextPage">下一页</UiButton>
              </div>

              <div class="qa-scroll" data-f="qa-list">
                <article v-for="q in displayQuestions" :key="q.id" class="qa-q"
                         :class="{ 'is-done': isLocked(q) }" data-f="qa-q" :data-qid="q.id">
                  <div class="row-wrap qa-q-head">
                    <span class="qa-qid">{{ q.id }}</span>
                    <b class="qa-q-title">{{ q.nav || "问答" }}</b>
                    <span class="pill" :class="statePill(q.state)" data-f="qa-state">{{ stateLabel(q.state) }}</span>
                    <span v-if="q.variant_count > 1" class="meta">第 {{ q.variant_count }} 版</span>
                    <span style="flex: 1"></span>
                    <span class="meta">{{ (q.history || []).length }} 次作答</span>
                    <button class="qa-linkbtn" data-f="qa-history-toggle"
                            :aria-expanded="historyOpen === q.id ? 'true' : 'false'"
                            @click="toggleHistory(q.id)">
                      {{ historyOpen === q.id ? "收起记录" : "记录" }}
                    </button>
                  </div>

                  <p class="qa-ask">{{ q.ask }}</p>
                  <div class="meta qa-now">【现状】{{ q.now }}</div>

                  <div class="stack qa-opts">
                    <div v-for="o in q.options" :key="o.k" class="qa-opt"
                         :class="{ on: pickedKey(q) === o.k, rejected: rejectedKeys(q).includes(o.k) }"
                         data-f="qa-opt" :data-k="o.k">
                      <div class="row-wrap qa-opt-top">
                        <span class="qa-key">{{ o.k }}</span>
                        <b class="qa-opt-t">{{ o.t }}</b>
                        <span class="qa-opt-d">{{ o.d }}</span>
                        <span style="flex: 1"></span>
                        <UiButton :variant="pickedKey(q) === o.k ? 'on' : 'default'"
                                  data-f="qa-pick" :data-k="o.k"
                                  :disabled="busy" @click="pick(q, o.k)">
                          {{ pickedKey(q) === o.k ? "已选这个" : "选这个" }}
                        </UiButton>
                        <UiButton variant="danger-ghost" data-f="qa-reject-opt" :data-k="o.k"
                                  :disabled="busy" @click="openEdit('reject_opt', q, o.k, o.t)">
                          否定这个
                        </UiButton>
                      </div>
                      <div class="meta qa-opt-sub">
                        日常后果：{{ o.daily }} · 可回滚：{{ o.rollback }}
                      </div>
                    </div>
                  </div>

                  <div class="qa-meta">
                    <div><span class="qa-meta-k">【意见】</span>{{ q.opinion }}</div>
                    <div><span class="qa-meta-k">【验收线】</span>{{ q.line }}</div>
                    <div><span class="qa-meta-k">【出处】</span>{{ q.src }}</div>
                    <div><span class="qa-meta-k">【不答的代价】</span>{{ q.notAnswer }}</div>
                    <div v-if="q.look"><span class="qa-meta-k">【看一眼】</span>{{ q.look }}</div>
                  </div>

                  <div class="row-wrap qa-q-actions">
                    <UiButton data-f="qa-amend" :disabled="busy"
                              @click="openEdit('amend', q)">改一句</UiButton>
                    <UiButton variant="danger-ghost" data-f="qa-askback" :disabled="busy"
                              @click="openEdit('askback', q)">这题问错了…</UiButton>
                    <UiButton data-f="qa-skip" :disabled="busy" @click="skip(q)">跳过</UiButton>
                    <UiButton data-f="qa-self" :disabled="busy"
                              @click="openEdit('self', q)">我自判，不再问</UiButton>
                    <UiButton variant="danger-ghost" data-f="qa-reject-q" :disabled="busy"
                              @click="openEdit('reject_q', q)">否定整题…</UiButton>
                    <UiButton data-f="qa-repose" :disabled="busy" @click="repose(q)"
                              title="调模型为这道题重摆一版选项（也用于撕题反问后重出）">
                      {{ q.state === "askback" ? "重出这道题" : "再摆几个" }}
                    </UiButton>
                  </div>

                  <div v-if="editQid === q.id" class="qa-edit" data-f="qa-edit">
                    <div class="meta qa-edit-hint">{{ editHint }}</div>
                    <div v-if="editMode === 'reject_opt'" class="meta">否定选项 {{ editK }}：{{ editLabel }}</div>
                    <textarea class="qa-textarea" rows="2" v-model="editText"
                              data-f="qa-edit-text"
                              :placeholder="editMode === 'self' || editMode === 'reject_q' || editMode === 'reject_opt'
                                ? '理由（可空）' : '写在这里…'"></textarea>
                    <div class="row-wrap">
                      <UiButton variant="primary" data-f="qa-edit-submit" :disabled="busy"
                                @click="submitEdit">提交</UiButton>
                      <UiButton data-f="qa-edit-cancel" @click="closeEdit">取消</UiButton>
                    </div>
                  </div>

                  <div v-if="historyOpen === q.id" class="qa-history" data-f="qa-history">
                    <div v-if="!(q.history || []).length" class="meta">这题还没有作答记录。</div>
                    <div v-for="(h, i) in q.history" :key="i" class="qa-hist-row">
                      <span class="pill">{{ stateLabel(h.kind) }}</span>
                      <span class="meta">{{ fmtTime(h.at) }}</span>
                      <span v-if="h.k && h.option_t">{{ h.k }}. {{ h.option_t }}</span>
                      <span v-if="h.text">{{ h.text }}</span>
                      <span v-if="h.reason" class="meta">（理由：{{ h.reason }}）</span>
                    </div>
                  </div>
                </article>
              </div>
            </template>
          </template>
          <div v-else class="qa-empty">
            左边选一卷问答，或点上方“让 AI 出题”。
          </div>
        </section>
      </div>
    </div>

    <template #footer>
      <span class="meta qa-foot-note">
        {{ scope === "book"
          ? "并进只收已答（点选 / 改一句）；未答、被否、反问、跳过、自判都不进下游。"
          : "总则跨书，不进某一本书的书级讨论或规格书。" }}
      </span>
      <template v-if="scope === 'book'">
        <UiButton data-f="qa-merge-discuss" :disabled="busy || !lockedCount"
                  :title="lockedCount ? '把已答题写成已定稿书级讨论（只能你本人点）' : '先答几题（点选/改一句）再并进'"
                  @click="merge('discuss')">并进书级讨论定稿</UiButton>
        <UiButton variant="primary" data-f="qa-merge-spec" :disabled="busy || !lockedCount"
                  :title="lockedCount ? '书级讨论定稿 → 规格书 brain（只能你本人点）' : '先答几题（点选/改一句）再并进'"
                  @click="merge('spec')">并进规格书</UiButton>
      </template>
      <span v-if="scope === 'book' && !lockedCount" class="meta">（还没有已答题）</span>
    </template>
  </UiDialog>
</template>

<style>
/* 不写 `<style scoped>`、不写死 hex：只留 `qa-` 前缀皮肤的独有样式；
   骨架用全局工具类（.row / .stack / .row-wrap / .meta），颜色用主题变量。 */
.qa-wrap { display: flex; flex-direction: column; gap: 12px; min-height: 0; }
.qa-head { align-items: center; }
.qa-head-note { max-width: 60%; line-height: 1.5; }
.qa-genbar { justify-content: flex-end; align-items: center; gap: 8px; }
.qa-inline-label { display: inline-flex; align-items: center; gap: 4px; font-size: 12px; color: var(--muted); }
.qa-pill {
  font-size: 12px; font-weight: 600; padding: 4px 8px; border-radius: 999px;
  background: var(--accent-soft); color: var(--chip-ink);
}
.qa-pill.ok { background: color-mix(in srgb, var(--ok) 22%, transparent); color: var(--ink-ok); }
.qa-pill.warn { background: color-mix(in srgb, var(--warn) 22%, transparent); color: var(--ink-warn); }
.qa-tab {
  font: inherit; font-size: 13px; min-height: 28px; padding: 4px 12px; border-radius: var(--r-sm);
  border: 1px solid var(--border); background: var(--field); color: var(--muted); cursor: pointer;
}
.qa-tab.on { color: var(--ink); border-color: var(--accent); background: var(--field-on); }
.qa-tab:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.qa-input, .qa-select, .qa-textarea {
  font: inherit; font-size: 13px; color: var(--ink);
  border: 1px solid var(--border); border-radius: var(--r-sm);
  background: var(--field); padding: 4px 8px; min-height: 28px;
}
.qa-input:focus-visible, .qa-select:focus-visible, .qa-textarea:focus-visible {
  outline: 2px solid var(--accent); outline-offset: 2px;
}
.qa-count { width: 64px; }
.qa-topic { width: 170px; }
.qa-textarea { width: 100%; resize: vertical; }
.qa-err { color: var(--ink-bad); font-size: 13px; }
.qa-ok { color: var(--ink-ok); font-size: 13px; }
.qa-empty { padding: 24px 8px; color: var(--muted); text-align: center; line-height: 1.7; }
.qa-body { display: grid; grid-template-columns: 220px minmax(0, 1fr); gap: 12px; min-height: 0; }
.qa-side {
  display: flex; flex-direction: column; gap: 8px; min-height: 0;
  border: 1px solid var(--border); border-radius: var(--r-md);
  padding: 12px; background: var(--field-dim);
}
.qa-side-title { justify-content: space-between; }
.qa-deck-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 8px; overflow: auto; max-height: 52vh; }
.qa-deck-list::-webkit-scrollbar, .qa-scroll::-webkit-scrollbar { width: 8px; }
.qa-deck-list::-webkit-scrollbar-thumb, .qa-scroll::-webkit-scrollbar-thumb {
  background: color-mix(in srgb, var(--muted) 40%, transparent); border-radius: 4px;
}
.qa-deck {
  border: 1px solid var(--border); border-radius: var(--r-sm); padding: 8px;
  background: var(--card); cursor: pointer; display: flex; flex-direction: column; gap: 4px;
}
.qa-deck:hover { background: var(--field-hover); }
.qa-deck.sel { border-color: var(--accent); background: var(--field-on); }
.qa-deck-title { font-size: 13px; color: var(--ink); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.qa-main { display: flex; flex-direction: column; gap: 8px; min-width: 0; min-height: 0; }
.qa-deck-head { align-items: center; gap: 8px; }
.qa-deck-name { font-size: 15px; color: var(--ink); }
.qa-deck-sub { line-height: 1.5; }
.qa-pagenav, .qa-stepnav { align-items: center; gap: 8px; }
.qa-scroll {
  max-height: min(54vh, 500px); overflow: auto; padding-right: 4px;
  display: flex; flex-direction: column; gap: 12px;
}
.qa-q {
  border: 1px solid var(--border); border-radius: var(--r-md);
  padding: 12px; background: var(--field-dim);
  display: flex; flex-direction: column; gap: 8px;
}
.qa-q.is-done { border-color: color-mix(in srgb, var(--ok) 45%, var(--border)); }
.qa-q-head { align-items: center; gap: 8px; }
.qa-qid { font-size: 12px; font-weight: 700; padding: 4px 8px; border-radius: var(--r-sm); background: var(--field-on); color: var(--ink-accent); }
.qa-q-title { font-size: 13px; color: var(--ink); }
.qa-ask { margin: 0; font-size: 14px; line-height: 1.6; color: var(--ink); }
.qa-now { line-height: 1.6; }
.qa-opts { gap: 8px; }
.qa-opt { border: 1px solid var(--border); border-radius: var(--r-sm); padding: 8px; background: var(--card); }
.qa-opt.on { border-color: var(--accent); background: var(--field-on); }
.qa-opt.rejected { border-style: dashed; }
.qa-opt-top { align-items: center; gap: 8px; }
.qa-key {
  font-size: 12px; font-weight: 700; min-width: 24px; text-align: center;
  padding: 4px 8px; border-radius: var(--r-sm); background: var(--field-inset); color: var(--ink);
  border: 1px solid var(--border);
}
.qa-opt-t { font-size: 13px; color: var(--ink); }
.qa-opt-d { font-size: 12px; color: var(--muted); }
.qa-opt-sub { line-height: 1.5; margin-top: 4px; }
.qa-meta { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--ink-mute); line-height: 1.6; }
.qa-meta-k { color: var(--muted); font-weight: 600; }
.qa-q-actions { gap: 8px; }
.qa-linkbtn {
  font: inherit; font-size: 12px; min-height: 28px; padding: 4px 8px; cursor: pointer;
  border: 1px solid var(--border); border-radius: var(--r-sm);
  background: var(--field); color: var(--muted);
}
.qa-linkbtn:hover { background: var(--field-hover); color: var(--ink); }
.qa-linkbtn:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.qa-edit {
  border: 1px solid var(--border); border-radius: var(--r-sm); padding: 8px;
  background: var(--card); display: flex; flex-direction: column; gap: 8px;
}
.qa-edit-hint { line-height: 1.5; }
.qa-history {
  border-top: 1px solid var(--border); padding-top: 8px;
  display: flex; flex-direction: column; gap: 4px;
}
.qa-hist-row { display: flex; flex-wrap: wrap; align-items: baseline; gap: 8px; font-size: 12px; color: var(--ink); }
.qa-foot-note { margin-right: auto; max-width: 46%; line-height: 1.5; }
</style>
