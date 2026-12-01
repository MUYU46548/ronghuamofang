<template>
  <!-- 不受控的 details：绑 `:open` 会在每次数据刷新时把面板按回关闭状态
       （Vue 重渲染把 open 属性写回 ref 的值），作者正在看的表会突然合上 ——
       2026-11-16 真机验收踩到，别再加回来。 -->
  <details data-metrics="box" class="my-2.5 rounded-lg border border-[color:var(--border)] px-2.5 py-2">
    <summary class="cursor-pointer font-semibold">
      这一章的体检（节 / 文风 / 这一轮）
      <span class="muted" v-if="loaded">
        · 第 {{ n }} 章 {{ chapterHanzi }} 汉字
        <template v-if="sec.declared"> · {{ sec.section_count }} 节</template>
      </span>
    </summary>

    <div data-metrics="row" class="my-2 flex flex-wrap items-center gap-2.5">
      <label>第
        <input v-model.number="n" type="number" min="1" data-metrics="no" class="w-16 rounded-[var(--r-sm)] border border-[color:var(--border)] bg-[color:var(--field)] px-1.5 py-0.5 text-[color:var(--ink)]" @change="reload" />
        章</label>
      <label class="muted">这一轮
        <select v-model="roundPick" @change="switchRound" data-metrics="sel" class="rounded-[var(--r-sm)] border border-[color:var(--border)] bg-[color:var(--field)] px-1.5 py-0.5 text-[color:var(--ink)]">
          <option v-for="r in rounds" :key="r.name" :value="r.name">{{ r.name }}（{{ r.goal }}）</option>
        </select>
      </label>
      <UiButton @click="reload">重算</UiButton>
      <UiButton variant="primary"  :disabled="busy || !loaded" @click="annotate"
              @pointerup="annotatePointer"
              title="把结构问题变成段落批注：批注带段号与原句，改哪一段由你点">
        把命中项变成批注
      </UiButton>
      <span data-metrics="msg" class="muted" v-if="msg">{{ msg }}</span>
    </div>

    <div v-if="!loaded && !busy" class="muted">还没有这一章的体检数据（先有正文）。</div>

    <template v-if="loaded">
      <!-- 节级：一章写几节、每节多少字、哪一节空了 -->
      <div data-metrics="sec">
        <div class="my-2 mb-1 flex flex-wrap items-baseline gap-2">
          <b>节</b>
          <span class="muted" v-if="sec.declared">{{ sec.why }}</span>
          <span class="muted" v-else>这一章的大纲没有分节 —— 按整章算（不是问题）</span>
        </div>
        <table v-if="sec.declared" data-metrics="table" class="w-full border-collapse text-[13px]">
          <thead><tr><th class="border-b border-[color:var(--border)] px-1.5 py-[3px] text-left">节</th><th class="border-b border-[color:var(--border)] px-1.5 py-[3px] text-left">名字</th><th class="border-b border-[color:var(--border)] px-1.5 py-[3px] text-left">汉字</th><th class="border-b border-[color:var(--border)] px-1.5 py-[3px] text-left">目标</th><th class="border-b border-[color:var(--border)] px-1.5 py-[3px] text-left">做到</th><th class="border-b border-[color:var(--border)] px-1.5 py-[3px] text-left">状态</th></tr></thead>
          <tbody>
            <tr v-for="s in sec.sections" :key="s.n">
              <td class="border-b border-[color:var(--border)] px-1.5 py-[3px] text-left">{{ s.n }}</td>
              <td class="border-b border-[color:var(--border)] px-1.5 py-[3px] text-left">{{ s.name || "—" }}</td>
              <td class="border-b border-[color:var(--border)] px-1.5 py-[3px] text-left">{{ s.hanzi }}</td>
              <td class="border-b border-[color:var(--border)] px-1.5 py-[3px] text-left">{{ s.target || "—" }}</td>
              <td class="border-b border-[color:var(--border)] px-1.5 py-[3px] text-left">{{ s.ratio ? Math.round(s.ratio * 100) + "%" : "—" }}</td>
              <td class="border-b border-[color:var(--border)] px-1.5 py-[3px] text-left">
                <span v-if="s.ok" class="text-[color:var(--ok)]">够了</span>
                <span v-else-if="!s.undeclared" class="text-[color:var(--bad)]">太短</span>
                <span v-else class="muted">多写的</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- 四个分布型指标 -->
      <div data-metrics="style">
        <div class="my-2 mb-1 flex flex-wrap items-baseline gap-2">
          <b>文风</b>
          <span class="muted">只看数字，不改稿：改成什么样由你定</span>
        </div>
        <div data-metrics="grid" class="grid gap-2 [grid-template-columns:repeat(auto-fit,minmax(170px,1fr))]">
          <div v-for="m in metricRows" :key="m.key" data-metrics="cell" class="flex flex-col gap-0.5 rounded-md border px-2 py-1.5"
               :class="m.bad ? 'border-[color:var(--bad)]' : 'border-[color:var(--border)]'">
            <span class="text-lg font-semibold">{{ m.value }}</span>
            <span class="text-[13px]">{{ m.label }}</span>
            <span class="muted">{{ m.hint }}</span>
          </div>
        </div>
      </div>

      <!-- 这一轮达标没有 -->
      <div data-metrics="round">
        <div class="my-2 mb-1 flex flex-wrap items-baseline gap-2">
          <b>这一轮“{{ rnd.round || "—" }}”</b>
          <span :class="rnd.ok ? 'text-[color:var(--ok)]' : 'text-[color:var(--bad)]'">{{ rnd.ok ? "达标" : "还差" }}</span>
          <span class="muted" v-if="rnd.goal">目标：{{ rnd.goal }}</span>
        </div>
        <ul class="my-1 list-disc pl-[18px] text-[13px]">
          <li v-for="c in rnd.checks || []" :key="c.key">
            <span :class="c.ok ? 'text-[color:var(--ok)]' : 'text-[color:var(--bad)]'">{{ c.ok ? "✓" : "✗" }}</span>
            {{ checkLabel(c.key) }}：{{ c.actual }}（要 {{ c.expr }}）
          </li>
        </ul>
        <div class="muted" v-if="!rnd.ok">差的项：{{ (rnd.gaps || []).map(checkLabel).join("、") }}</div>
      </div>
    </template>
  </details>
</template>

<script setup>
import { computed, ref, watch } from "vue";
import UiButton from "./components/ui/UiButton.vue";

const props = defineProps({
  api: { type: Function, required: true },
  chapter: { type: Number, default: 1 },
});

const n = ref(props.chapter || 1);
const loaded = ref(false);
const busy = ref(false);
const msg = ref("");
const sec = ref({ declared: false, sections: [] });
const met = ref({ style: {} });
const rnd = ref({ checks: [] });
const rounds = ref([]);
const roundPick = ref("");

const LABELS = {
  dialogue_runs_per_chapter: "连排对白（处）",
  short_dialogue_ratio: "≤12 字的对白占比",
  end_short_ratio: "段末短句占比",
  say_ask_per_10k: "“说/问”每万字",
  sections_covered: "节覆盖",
  section_min: "最短一节字数",
  chapter_min: "本章汉字",
  short_para_ratio: "碎段占比",
};
const HINTS = {
  dialogue_runs_per_chapter: "连续三段以引号开头 = 一处问答阶梯",
  short_dialogue_ratio: "对白太短、连着来，读起来像谁也不好好说话",
  end_short_ratio: "每段都想用一句漂亮话收尾，是模板腔",
  say_ask_per_10k: "说话人交代得太密，动作与场景就被挤掉了",
};

function checkLabel(k) { return LABELS[k] || k; }
function payload(r) { return (r && r.data) || {}; }

const chapterHanzi = computed(() => met.value.hanzi || met.value.style?.hanzi || 0);
const metricRows = computed(() => {
  const s = met.value.style || {};
  const f = Object.fromEntries((((met.value.gate || {}).fails) || []).map((x) => [x.code, x]));
  return [
    { key: "dialogue_runs", label: LABELS.dialogue_runs_per_chapter, value: s.dialogue_runs ?? "—",
      hint: HINTS.dialogue_runs_per_chapter, bad: !!f.dialogue_runs },
    { key: "short_dialogue_ratio", label: LABELS.short_dialogue_ratio,
      value: s.short_dialogue_ratio != null ? Math.round(s.short_dialogue_ratio * 100) + "%" : "—",
      hint: HINTS.short_dialogue_ratio, bad: !!f.short_dialogue_ratio },
    { key: "end_short_ratio", label: LABELS.end_short_ratio,
      value: s.end_short_ratio != null ? Math.round(s.end_short_ratio * 100) + "%" : "—",
      hint: HINTS.end_short_ratio, bad: !!f.end_short_ratio },
    { key: "say_ask_per_10k", label: LABELS.say_ask_per_10k, value: s.say_ask_per_10k ?? "—",
      hint: HINTS.say_ask_per_10k, bad: !!f.say_ask_per_10k },
  ];
});

async function loadRounds() {
  try {
    const d = payload(await props.api("/rounds", "GET"));
    rounds.value = d.rounds || [];
    roundPick.value = (d.current && d.current.name) || (rounds.value[0]?.name || "");
  } catch (e) { /* 轮次表读不到不影响体检 */ }
}

async function switchRound() {
  if (!roundPick.value) return;
  try {
    await props.api("/rounds", "POST", { current: roundPick.value });
    await loadEval();
  } catch (e) {
    msg.value = "切轮次失败：" + e.message;
  }
}

async function loadEval() {
  const d = payload(await props.api("/rounds/evaluate", "POST",
    { n: n.value, round: roundPick.value || undefined }));
  if (d && d.checks) rnd.value = d;
}

async function reload() {
  busy.value = true;
  msg.value = "";
  try {
    const ms = payload(await props.api(`/chapters/metrics?n=${n.value}`, "GET"));
    if (!ms.style) {
      loaded.value = false;
      msg.value = ms.error || "这一章还没有正文";
      return;
    }
    met.value = ms;
    const ss = payload(await props.api(`/chapters/sections?n=${n.value}`, "GET"));
    sec.value = ss.declared !== undefined ? ss : { declared: false, sections: [] };
    await loadEval();
    loaded.value = true;
  } catch (e) {
    loaded.value = false;
    msg.value = "体检读不到：" + e.message;
  } finally {
    busy.value = false;
  }
}

/* 为什么还挂 pointerup（2026-11-16 真机验收实测）：
   在这个面板里，真实鼠标点击会出现 pointerdown / mousedown / pointerup 都到达按钮、
   却**不产生 click 事件**（同排的"重算"按钮正常）。JS 派发 click 能触发，说明
   handler 没问题，是节点在按下与抬起之间被替换掉了 → 浏览器不再合成 click。
   加一个 pointerup 兜底：同一动作 300ms 内只执行一次，鼠标与键盘都只跑一遍。 */
let lastAnnotateTs = 0;
function annotatePointer() {
  if (Date.now() - lastAnnotateTs < 300) return;
  annotate();
}

async function annotate() {
  lastAnnotateTs = Date.now();
  busy.value = true;
  try {
    const d = payload(await props.api("/chapters/metrics/annotate", "POST", { n: n.value }));
    msg.value = d.message || ("已生成 " + (d.created || 0) + " 条批注");
  } catch (e) {
    msg.value = "生成批注失败：" + e.message;
  } finally {
    busy.value = false;
  }
}

watch(() => props.chapter, (v) => { if (v) { n.value = v; if (loaded.value) reload(); } });
loadRounds();
</script>
