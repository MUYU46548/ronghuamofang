<script setup>
/* BranchSamplePanel —— 分支样例选向工作台（第 4 件 · 选项可视化，2026-10-18）
 *
 * 为什么存在：用户反馈“竞品有选项可视化，分支样例方向直观可选，显然根本没做进
 * 绒花墨坊里”。此前 stage4 只吃 5 个骨架字段，“这一章该用什么基调写”**没有
 * 任何入口** —— 方向是隐含的、不可比的、也不能被用户拍板。
 *
 * 与定向改写（FieldRefinePanel）的分工：那个改**章大纲的某个字段**（结构层），
 * 这个定**整章的写作方向**（基调/视角/节奏）。两者的产物都走同一条落地协议：
 * 落提案 → 进“改稿审核”页待审 → 用户批准才写回。**不直接写稿**。
 *
 * 挂载位置：分章页签“选写作方向”按钮展开的抽屉里 —— 用户正看着章大纲，
 * 这是决定“这章怎么写”最自然的时机。
 *
 * 关键交互：三个方向**并排对比**（不是下拉），因为“直观可选”的前提是能一眼
 * 看出差别；选定后可就地改，提交的是编辑框里的文本。 */
import { ref, computed, watch, onMounted } from "vue";
import { API } from "./apiBase.js";
import { postJSON } from "./guiApi.js";

const props = defineProps({
  chapter: { type: Number, default: 0 },
  open: { type: Boolean, default: false },
});
const emit = defineEmits(["close", "say"]);

const KINDS = [
  { key: "tone", label: "基调" },
  { key: "pov", label: "视角" },
  { key: "pace", label: "节奏" },
];
const KIND_HINT = {
  tone: "克制隐忍 / 外放热烈 / 冷峻疏离",
  pov: "主角内聚焦 / 全知俯瞰 / 旁观者侧写",
  pace: "密集聚焦单场景 / 舒缓铺陈多线 / 快慢交替",
};

const kind = ref("tone");
const note = ref("");
const samples = ref([]);
const chosenIdx = ref(-1);
const editedText = ref("");
const candidateBasis = ref(null);   // 这批样例按哪版章大纲得出的（提交时带给后端复核）
const generating = ref(false);
const submitting = ref(false);
const meta = ref(null);
const existing = ref([]);        // 这一章已选定的方向（读回显示）
const loadingExisting = ref(false);
const toast = ref("");
let toastTimer = null;

function say(msg) {
  toast.value = msg;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (toast.value = ""), 5000);
}

async function getJSON(path) {
  const r = await fetch(API + path, { headers: { "X-Mofang-Source": "gui" } });
  let data = {};
  try { data = await r.json(); } catch (e) { /* 空响应 */ }
  return { status: r.status, data };
}

/* 差异度量（2026-11-05）：三张卡并排不等于“可比” —— 用户原话是
   “不许三坨文本让人自己找不同”。高亮 + 这排数字回答“差在哪”。 */
const HIGHLIGHT_K = 8;      // 独有片段的最小长度：短于 8 字的差异大多是虚词噪声
const HIGHLIGHT_MAX = 0.55; // 独有比例超过这个值 = 三条本来就完全不同，全亮等于没重点

function shingleSet(text, k) {
  const clean = String(text || "").replace(/\s+/g, "");
  const set = new Set();
  for (let i = 0; i + k <= clean.length; i++) set.add(clean.slice(i, i + k));
  return set;
}

function textStats(text) {
  const s = String(text || "").trim();
  const chars = s.replace(/\s/g, "").length;
  const sentences = s.split(/[。！？…]+/).map(x => x.trim()).filter(Boolean);
  const avg = sentences.length ? Math.round(chars / sentences.length) : 0;
  const talk = sentences.filter(x => /[“"]/.test(x)).length;
  return { chars, avg, talk };
}

const compare = computed(() => {
  const list = samples.value;
  const sets = list.map(s => shingleSet(s.text, 4));
  return list.map((s, i) => {
    const st = textStats(s.text);
    let sim = 0;
    let cnt = 0;
    sets.forEach((other, j) => {
      if (j === i) return;
      let inter = 0;
      other.forEach(g => { if (sets[i].has(g)) inter += 1; });
      const union = sets[i].size + other.size - inter || 1;
      sim += inter / union;
      cnt += 1;
    });
    return { ...st, sim: cnt ? Math.round((sim / cnt) * 100) : 0 };
  });
});

const segments = computed(() => {
  const list = samples.value;
  if (list.length < 2) return list.map(s => [{ t: s.text || "", hi: false }]);
  const sets = list.map(s => shingleSet(s.text, HIGHLIGHT_K));
  return list.map((s, i) => {
    const others = new Set();
    sets.forEach((st, j) => { if (j !== i) st.forEach(g => others.add(g)); });
    const text = s.text || "";
    const clean = [];
    const where = [];                      // clean 下标 → 原文下标（空白不占位）
    for (let p = 0; p < text.length; p++) {
      if (!/\s/.test(text[p])) { clean.push(text[p]); where.push(p); }
    }
    const mark = new Array(text.length).fill(false);
    for (let p = 0; p + HIGHLIGHT_K <= clean.length; p++) {
      const gram = clean.slice(p, p + HIGHLIGHT_K).join("");
      if (others.has(gram)) continue;
      for (let q = p; q < p + HIGHLIGHT_K; q++) mark[where[q]] = true;
    }
    const ratio = clean.length ? mark.filter(Boolean).length / clean.length : 0;
    if (ratio > HIGHLIGHT_MAX) return [{ t: text, hi: false }];
    const out = [];
    let buf = "";
    let cur = null;
    for (let p = 0; p < text.length; p++) {
      const hi = mark[p];
      if (cur === null) { cur = hi; buf = text[p]; }
      else if (hi === cur) buf += text[p];
      else { out.push({ t: buf, hi: cur }); buf = text[p]; cur = hi; }
    }
    if (buf) out.push({ t: buf, hi: cur });
    return out;
  });
});

/* 读这一章已经选过哪些方向（面板打开时刷新一次） */
async function loadExisting() {
  if (!props.chapter) { existing.value = []; return; }
  loadingExisting.value = true;
  try {
    const d = await postJSON("/outline/sample/current", { chapter: props.chapter });
    existing.value = d.samples || [];
  } catch (e) {
    existing.value = [];
  } finally {
    loadingExisting.value = false;
  }
}

async function pollJob(jobId, tries = 150) {
  for (let i = 0; i < tries; i++) {
    await new Promise(r => setTimeout(r, 2000));
    const r = await getJSON("/jobs/" + jobId);
    if (r.status !== 200) { say("查询任务状态失败"); return null; }
    if (r.data.state !== "running") return r.data;
  }
  say("任务仍在运行，稍后刷新看看");
  return null;
}

async function generate() {
  if (!props.chapter) { say("先在左侧选一章"); return; }
  if (generating.value) return;
  generating.value = true;
  samples.value = [];
  chosenIdx.value = -1;
  editedText.value = "";
  candidateBasis.value = null;
  meta.value = null;
  try {
    const r = await postJSON("/outline/sample/candidates", {
      chapter: props.chapter, kind: kind.value, note: note.value,
    });
    if (!r.job_id) { say("提交失败：后端没有返回任务号"); return; }
    const done = await pollJob(r.job_id);
    if (done && done.state === "ok") {
      const p = done.result || {};
      samples.value = p.samples || [];
      candidateBasis.value = p.basis || null;
      meta.value = {
        cost_yuan: p.cost_yuan, model: p.model,
        tokens_in: p.tokens_in, tokens_out: p.tokens_out,
      };
      say(`拿到 ${samples.value.length} 个方向 —— 并排对比，挑一个`);
    } else if (done && done.state === "error") {
      say(done.error || done.result?.error || "生成失败");
    }
  } catch (e) {
    say("生成失败: " + (e.message || e));
  } finally {
    generating.value = false;
  }
}

function pick(i) {
  chosenIdx.value = i;
  editedText.value = samples.value[i].text || "";
}

function clearSamples() {
  samples.value = [];
  chosenIdx.value = -1;
  editedText.value = "";
  candidateBasis.value = null;
}

async function submit() {
  const text = editedText.value.trim();
  if (!text) { say("先挑一个方向"); return; }
  if (submitting.value) return;
  submitting.value = true;
  try {
    const s = chosenIdx.value >= 0 ? samples.value[chosenIdx.value] : null;
    // 只有从候选卡里选的才带依据；直接手写的样本没有这份依据。
    const basis = chosenIdx.value >= 0 ? candidateBasis.value : null;
    const d = await postJSON("/outline/sample/submit", {
      chapter: props.chapter, kind: kind.value,
      label: s ? (s.label || "") : "",
      text, why: s ? (s.why || "") : "", note: note.value, basis,
    });
    if (d.ok) {
      say("已变成待审提案 —— 去“改稿审核”页批准后才会进这章的写作参照");
      samples.value = [];
      chosenIdx.value = -1;
      editedText.value = "";
      candidateBasis.value = null;
      await loadExisting();
      emit("say", "sample_submitted");
    } else {
      say(d.error || "提交失败");
    }
  } catch (e) {
    say("提交失败: " + (e.message || e));
  } finally {
    submitting.value = false;
  }
}

watch(() => props.open, (v) => { if (v) loadExisting(); });
onMounted(() => { if (props.open) loadExisting(); });
</script>

<template>
  <div v-if="open" class="bs-wrap my-2.5 mb-3.5 rounded-lg border border-[color:var(--border)] bg-[color:var(--bg)] px-3.5 py-3">
    <div class="bs-head mb-1 flex items-center justify-between gap-2.5">
      <h3>选写作方向 · 第 {{ chapter }} 章</h3>
      <button class="mini" @click="emit('close')">收起</button>
    </div>
    <div class="bs-hint mb-3 text-[13px] leading-[1.6] text-[color:var(--muted)]">
      同一章出几个<strong>方向明显不同</strong>的开头，先比“同一件事，三种写法”再动笔。
      <strong>不直接写稿</strong>：提交后进“改稿审核”页待审，你批准才成为这章的写作参照。
    </div>

    <div class="bs-controls mb-2.5 flex flex-wrap items-center gap-2">
      <label>方向维度</label>
      <select v-model="kind" class="bs-select rounded-md border border-[color:var(--border)] bg-[color:var(--bg)] px-2.5 py-1.5 text-[13px]">
        <option v-for="k in KINDS" :key="k.key" :value="k.key">{{ k.label }}</option>
      </select>
      <span class="bs-kind-hint text-[13px] text-[color:var(--muted)]">{{ KIND_HINT[kind] }}</span>
    </div>

    <div class="bs-note mb-2.5">
      <label>你的意见（可选）</label>
      <textarea class="w-full resize-y rounded-md border border-[color:var(--border)] bg-[color:var(--bg)] px-2.5 py-2 font-[inherit] text-[13px] leading-[1.6]" v-model="note" rows="2"
                placeholder="例如：这章气氛要压下来，别写得太热闹（留空 = 按大纲最自然的三种可能分叉）"></textarea>
    </div>

    <div class="bs-actions mb-3 flex items-center gap-2.5">
      <button class="mini primary" :disabled="generating || !chapter" @click="generate">
        {{ generating ? "生成中…（约 30-90 秒）" : "生成方向样例" }}
      </button>
      <span v-if="meta" class="bs-meta text-[13px] text-[color:var(--muted)]">
        {{ meta.model }} · 约 {{ (meta.cost_yuan || 0).toFixed(2) }} 元
      </span>
    </div>

    <!-- 并排对比：三张卡片横向排，差别一眼可见 -->
    <div v-if="samples.length" class="bs-cands mt-3 border-t border-[color:var(--border)] pt-3">
      <div class="bs-label mb-1.5 text-[13px] text-[color:var(--muted)]">
        方向 {{ samples.length }} 个（并排对比，点卡片选定）
        <span v-if="samples.length > 1" class="bs-legend text-[color:var(--muted)]">
          · 高亮 = 这条独有的说法；三条差得太远时不全亮，改看卡片底部的数字
        </span>
      </div>
      <div class="bs-card-row mb-3 flex gap-2.5 overflow-x-auto pb-1">
        <div v-for="(s, i) in samples" :key="i"
             class="bs-card min-w-[240px] flex-[1_1_0] cursor-pointer rounded-lg border border-[color:var(--border)] px-3 py-2.5 transition-[border-color,background-color] duration-150 hover:border-[color:var(--accent)]" :class="chosenIdx === i ? 'border-[color:var(--accent)] bg-[color:var(--accent-soft)]' : ''" @click="pick(i)">
          <div class="bs-card-head mb-2 flex flex-col gap-0.5">
            <span class="bs-card-no text-[13px] font-semibold text-[color:var(--accent-ink)]">{{ s.label || "方向 " + (i + 1) }}</span>
            <span v-if="s.why" class="bs-card-why text-[13px] text-[color:var(--muted)]">{{ s.why }}</span>
          </div>
          <div class="bs-card-text max-h-[260px] overflow-y-auto whitespace-pre-wrap pr-1 text-[13px] leading-[1.7]">
            <template v-for="(seg, k) in segments[i]" :key="k">
              <mark v-if="seg.hi" class="bs-hi rounded-sm bg-[color:var(--accent-soft)] px-px text-inherit">{{ seg.t }}</mark>
              <template v-else>{{ seg.t }}</template>
            </template>
          </div>
          <div class="bs-card-stats mt-2 flex flex-wrap items-baseline border-t border-dashed border-[color:var(--border)] pt-2 text-xs tabular-nums text-[color:var(--muted)]">
            <span><b>{{ compare[i].chars }}</b> 字</span>
            <span>均句长 <b>{{ compare[i].avg }}</b> 字</span>
            <span>对话 <b>{{ compare[i].talk }}</b> 句</span>
            <span v-if="samples.length > 1">与其它相似 <b>{{ compare[i].sim }}%</b></span>
          </div>
        </div>
      </div>

      <div class="bs-edit mb-3">
        <div class="bs-label mb-1.5 text-[13px] text-[color:var(--muted)]">选中的样例（可就地改，提交的是这里的文本）</div>
        <textarea class="w-full resize-y rounded-md border border-[color:var(--border)] bg-[color:var(--bg)] px-2.5 py-2 font-[inherit] text-[13px] leading-[1.6]" v-model="editedText" rows="5"
                  placeholder="点上面某张卡片，或直接在这里写"></textarea>
      </div>

      <div class="bs-actions mb-3 flex items-center gap-2.5">
        <button class="mini primary" :disabled="submitting || !editedText.trim()" @click="submit">
          {{ submitting ? "提交中…" : "提交为写作参照（进待审队列）" }}
        </button>
        <button class="mini" @click="clearSamples">
          清空
        </button>
      </div>
    </div>

    <!-- 已选定的方向（读回） -->
    <div v-if="existing.length" class="bs-existing mt-3 border-t border-[color:var(--border)] pt-3">
      <div class="bs-label mb-1.5 text-[13px] text-[color:var(--muted)]">这一章已选定的方向（写作时会作为参照注入）</div>
      <div v-for="(e, i) in existing" :key="i" class="bs-ex-item mb-2 rounded-md border border-[color:var(--border)] px-2.5 py-2">
        <div class="bs-ex-head mb-1 flex items-baseline gap-2">
          <span class="bs-ex-title text-[13px] font-semibold">{{ e.title }}</span>
          <span v-if="e.kind" class="bs-ex-kind text-xs text-[color:var(--muted)]">{{ e.kind }}</span>
        </div>
        <div class="bs-ex-body max-h-[120px] overflow-y-auto whitespace-pre-wrap text-[13px] leading-[1.6] text-[color:var(--muted)]">{{ e.body }}</div>
      </div>
    </div>

    <div v-if="toast" class="bs-toast mt-3 rounded-lg border border-[color:var(--accent)] bg-[color:var(--accent-soft)] px-3.5 py-2.5 text-[13px]">{{ toast }}</div>
  </div>
</template>

