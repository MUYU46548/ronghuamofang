<script setup>
/* FieldRefinePanel —— 定向改写工作台（第 3 件 · C 兜底，2026-10-18）
 *
 * 为什么存在：Hermes 不在场时讨论入口不能断。这里给一条**单轮**轻链路：
 * 选一个章大纲字段 → 写一句意见 → 一次调用产出 2-3 个候选 → 挑一个（可就地改）
 * → 落提案进“改稿审核”页待审队列 → 你批准才写回章大纲。
 *
 * 与段落级精修（ParagraphRefinePanel）的分工：那个改的是**章节正文**（data/chapters/），
 * 这个改的是**章大纲**（data/outline/chapters/）的一个字段。粒度都是“一处”，
 * 都不做整章重写 —— 2026-10-18 用户裁定“整章重写意义不大”。
 *
 * 与 Hermes 讨论（分章页签“讨论此章”）的分工：那是多轮、有工具、有记忆的重通道；
 * 这里是单轮、无工具的轻兜底。两者产物走同一条落地协议，你在同一个队列里审批。
 *
 * 红线：候选**不直接写稿**。submit 只落提案，写回发生在你点“批准”之后。 */
import { ref, onMounted } from "vue";
import UiButton from "./components/ui/UiButton.vue";
import UiToast from "./components/ui/UiToast.vue";
import { API } from "./apiBase.js";

const FIELD_DEFS = [
  { key: "title",     label: "章节标题" },
  { key: "events",    label: "核心事件" },
  { key: "roles",     label: "涉及角色" },
  { key: "function",  label: "章节功能" },
  { key: "carryover", label: "承接" },
  { key: "hook",      label: "钩子" },
];

const chapterN = ref(null);
const field = ref("events");
const note = ref("");
const currentValue = ref("");
const candidates = ref([]);
const chosenIdx = ref(-1);
const editedText = ref("");
const candidateBasis = ref(null);   // 这批候选按哪版章大纲得出的（提交时带回给后端复核）
const loadingValue = ref(false);
const generating = ref(false);
const submitting = ref(false);
const meta = ref(null);          // {cost_yuan, model, tokens_in, tokens_out}
const toast = ref("");
let toastTimer = null;

function say(msg) {
  toast.value = msg;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (toast.value = ""), 4500);
}

async function api(path, method = "GET", body = null) {
  const opt = { method, headers: { "Content-Type": "application/json" } };
  if (body) opt.body = JSON.stringify(body);
  const r = await fetch(API + path, opt);
  let data = {};
  try { data = await r.json(); } catch (e) { /* 空响应 */ }
  return { status: r.status, data };
}

function fieldLabel(key) {
  const f = FIELD_DEFS.find(x => x.key === key);
  return f ? f.label : key;
}

/* 读当前字段值（切字段 / 输章号时预填，让用户知道在改什么） */
async function loadValue() {
  if (!chapterN.value || !field.value) return;
  loadingValue.value = true;
  candidates.value = [];
  chosenIdx.value = -1;
  candidateBasis.value = null;
  meta.value = null;
  try {
    const r = await api("/outline/field/current", "POST", {
      chapter: chapterN.value, field: field.value,
    });
    if (r.status === 200 && r.data.ok) {
      currentValue.value = r.data.value || "";
    } else {
      currentValue.value = "";
      say(r.data.error || "读取失败");
    }
  } catch (e) {
    say("读取失败: " + (e.message || e));
  } finally {
    loadingValue.value = false;
  }
}

/* 生成候选（单轮 LLM，走后台 job —— 与段落精修同一套 start_job 约定） */
async function generate() {
  if (!chapterN.value) { say("先填章节号"); return; }
  if (generating.value) return;
  generating.value = true;
  candidates.value = [];
  chosenIdx.value = -1;
  candidateBasis.value = null;
  meta.value = null;
  try {
    const r = await api("/outline/field/candidates", "POST", {
      chapter: chapterN.value, field: field.value, note: note.value,
    });
    if (r.status !== 202) { say(r.data.error || "提交失败"); return; }
    const done = await pollJob(r.data.job_id);
    if (done && done.state === "ok") {
      const p = done.result || {};
      candidates.value = p.candidates || [];
      candidateBasis.value = p.basis || null;
      meta.value = {
        cost_yuan: p.cost_yuan, model: p.model,
        tokens_in: p.tokens_in, tokens_out: p.tokens_out,
      };
      say(`拿到 ${candidates.value.length} 个候选 —— 挑一个，或就地改`);
    }
  } catch (e) {
    say("生成失败: " + (e.message || e));
  } finally {
    generating.value = false;
  }
}

async function pollJob(jobId, tries = 150) {
  for (let i = 0; i < tries; i++) {
    await new Promise(r => setTimeout(r, 2000));
    const r = await api("/jobs/" + jobId);
    if (r.status !== 200) { say("查询任务状态失败"); return null; }
    if (r.data.state !== "running") return r.data;
  }
  say("任务仍在运行，稍后刷新看看");
  return null;
}

function pick(i) {
  chosenIdx.value = i;
  editedText.value = candidates.value[i].text;   // 预填到编辑框，可就地改
}

function clearCandidates() {
  candidates.value = [];
  chosenIdx.value = -1;
  editedText.value = "";
  candidateBasis.value = null;
}

/* 提交所选 → 落提案（不写稿；写回发生在“改稿审核”页批准之后） */
async function submit() {
  const text = editedText.value.trim();
  if (!text) { say("先挑一个候选或自己写内容"); return; }
  if (submitting.value) return;
  submitting.value = true;
  try {
    const why = chosenIdx.value >= 0 ? (candidates.value[chosenIdx.value].why || "") : "";
    // 只有从候选卡里选的才带依据；直接手写的文本没有这份依据，按原行为提交。
    const basis = chosenIdx.value >= 0 ? candidateBasis.value : null;
    const r = await api("/outline/field/submit", "POST", {
      chapter: chapterN.value, field: field.value, text,
      why, note: note.value, basis,
    });
    if (r.status === 200 && r.data.ok) {
      say("已变成待审提案 —— 去“改稿审核”页批准后才会写回章大纲");
      candidates.value = [];
      chosenIdx.value = -1;
      editedText.value = "";
      candidateBasis.value = null;
      await loadValue();
    } else {
      say(r.data.error || "提交失败");
    }
  } catch (e) {
    say("提交失败: " + (e.message || e));
  } finally {
    submitting.value = false;
  }
}

onMounted(() => { /* 不自动加载：用户填了章号才有意义 */ });
</script>

<template>
  <div class="fr-wrap relative pb-2" data-panel="field-refine">
    <div class="fr-head">
      <h3 class="mb-1 mt-0 text-lg">定向改写（候选对比）</h3>
      <div class="fr-hint mb-3.5 text-[13px] leading-[1.6] text-[color:var(--muted)]">
        选一个章大纲字段 → 写句意见 → 挑一个候选。<strong>不直接写稿</strong>：
        提交后进“改稿审核”页待审，你批准才写回。Hermes 不在场时用这条轻量通道。
      </div>
    </div>

    <div class="fr-controls mb-2.5 flex flex-wrap items-center gap-2">
      <label>章节号</label>
      <input type="number" min="1" max="999" v-model.number="chapterN"
             class="fr-input w-[90px] rounded-md border border-[color:var(--border)] px-2.5 py-1.5 text-[13px]" placeholder="如 3"
             @keydown.enter="loadValue" />
      <label>字段</label>
      <select v-model="field" class="fr-select rounded-md border border-[color:var(--border)] bg-[color:var(--bg)] px-2.5 py-1.5 text-[13px]" @change="loadValue">
        <option v-for="f in FIELD_DEFS" :key="f.key" :value="f.key">
          {{ f.label }}
        </option>
      </select>
      <UiButton :disabled="loadingValue || !chapterN" @click="loadValue">
        {{ loadingValue ? "读取中…" : "读当前值" }}
      </UiButton>
    </div>

    <div class="fr-note mb-2.5">
      <label>你的意见</label>
      <textarea class="w-full resize-y rounded-md border border-[color:var(--border)] bg-[color:var(--bg)] px-2.5 py-2 font-[inherit] text-[13px] leading-[1.6]" v-model="note" rows="2"
                placeholder="例如：说服那段太生硬，该用更具体的旧创案例（留空 = 让它自己改进）"></textarea>
    </div>

    <div class="fr-actions mb-3 flex items-center gap-2.5">
      <UiButton variant="primary" :disabled="generating || !chapterN" @click="generate">
        {{ generating ? "生成中…（约 20-60 秒）" : "生成候选" }}
      </UiButton>
      <span v-if="meta" class="fr-meta text-[13px] text-[color:var(--muted)]">
        {{ meta.model }} · 约 {{ (meta.cost_yuan || 0).toFixed(2) }} 元
      </span>
    </div>

    <!-- 当前值 -->
    <div v-if="currentValue" class="fr-current mb-3.5">
      <div class="fr-label mb-1.5 text-[13px] text-[color:var(--muted)]">当前“{{ fieldLabel(field) }}”</div>
      <pre class="fr-pre whitespace-pre-wrap break-words rounded-md border border-[color:var(--border)] px-3 py-2.5 text-[13px] leading-[1.7]">{{ currentValue }}</pre>
    </div>

    <!-- 候选卡片 -->
    <div v-if="candidates.length" class="fr-cands mt-3 border-t border-[color:var(--border)] pt-3">
      <div class="fr-label mb-1.5 text-[13px] text-[color:var(--muted)]">候选 {{ candidates.length }} 个（点卡片选中，选中后可改）</div>
      <div class="fr-cand-list">
        <div v-for="(c, i) in candidates" :key="i"
             class="fr-cand cursor-pointer rounded-lg border border-[color:var(--border)] px-3 py-2.5 transition-[border-color,background-color] duration-150 hover:border-[color:var(--accent)]" :class="chosenIdx === i ? 'border-[color:var(--accent)] bg-[color:var(--accent-soft)]' : ''"
             @click="pick(i)">
          <div class="fr-cand-head mb-1.5 flex items-baseline gap-2.5">
            <span class="fr-cand-no text-[13px] font-semibold text-[color:var(--accent-ink)]">候选 {{ i + 1 }}</span>
            <span v-if="c.why" class="fr-cand-why text-[13px] text-[color:var(--muted)]">{{ c.why }}</span>
          </div>
          <div class="fr-cand-text whitespace-pre-wrap text-[13px] leading-[1.7]">{{ c.text }}</div>
        </div>
      </div>

      <div class="fr-edit mb-3">
        <div class="fr-label mb-1.5 text-[13px] text-[color:var(--muted)]">
          选中的内容（可就地改，提交的是这里的文本）
        </div>
        <textarea class="w-full resize-y rounded-md border border-[color:var(--border)] bg-[color:var(--bg)] px-2.5 py-2 font-[inherit] text-[13px] leading-[1.6]" v-model="editedText" rows="4"
                  placeholder="点上面某个候选，或直接在这里写"></textarea>
      </div>

      <div class="fr-actions mb-3 flex items-center gap-2.5">
        <UiButton variant="primary" :disabled="submitting || !editedText.trim()"
                @click="submit">
          {{ submitting ? "提交中…" : "提交为提案（进待审队列）" }}
        </UiButton>
        <UiButton @click="clearCandidates">
          清空候选
        </UiButton>
      </div>
    </div>

    <UiToast :message="toast" class="fr-toast" />
  </div>
</template>

