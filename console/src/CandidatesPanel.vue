<template>
  <div class="cand-panel my-2.5 mb-1" data-panel="candidates">
    <div class="cand-head row-wrap">
      <b>多写几版再挑（Best-of-N）</b>
      <select v-model.number="n" class="model-select" style="max-width: 140px;">
        <option v-for="c in chapters" :key="c.n" :value="c.n">第 {{ c.n }} 章</option>
      </select>
      <UiButton :disabled="busy" @click="load">{{ busy ? "读取中…" : "查看候选" }}</UiButton>
      <span class="spacer"></span>
      <span class="meta">重写时多写</span>
      <select v-model.number="mode" class="model-select" style="max-width: 120px;" @change="saveMode">
        <option :value="0">关闭（1 版）</option>
        <option :value="2">2 版</option>
        <option :value="3">3 版</option>
        <option :value="5">5 版</option>
      </select>
      <span class="meta">{{ msg }}</span>
    </div>
    <div v-if="data.structureCriteriaMissing && data.structureCriteriaMissing.length" class="meta cand-note my-1.5 mb-2.5 leading-[1.7]">
      这几项结构标准还没设：{{ data.structureCriteriaMissing.join(" / ") }}（在“判定 → 改标准”里补上，重新择优才有）。
    </div>
    <div v-if="data.judgeDefaulted && data.judgeDefaulted.length" class="meta cand-note my-1.5 mb-2.5 leading-[1.7]">
      判定依据里有几条用的是<b>出厂默认标准</b>（{{ data.judgeDefaulted.join(" / ") }} 没有设值）——
      它算出来的“几处”不是按你的标准算的，补上口径再看更准。
    </div>
    <div v-if="data.judgeOutlineMissing" class="meta cand-note my-1.5 mb-2.5 leading-[1.7]">
      本章还没有章纲：章纲类两条（章纲密度、事件落地）无从判断 —— 不是“通过”，是没依据。
    </div>
    <div class="meta cand-note my-1.5 mb-2.5 leading-[1.7]">
      同一章重写时多写几版，按字数 / 病灶词 / 段落 / 复读 / 预算五项打分，
      <b>每条扣分都写清楚</b>；自动留下分最高的一版，你也可以改用另一版。
      分数只用来比几版之间谁更稳，不是“这章写得好不好”的结论。
      要改正文请去章节编辑器 —— 它改的永远是已经存下来的那一版；想换版本，先在这里点“用这版”。
      <span v-if="mode > 0" class="cand-cost mt-1 block text-[color:var(--warn)]">当前开着：一次重写会调用 {{ mode }} 次模型（花费也是 {{ mode }} 倍）。</span>
    </div>

    <div v-if="!exists" class="meta cand-empty rounded-lg border border-dashed border-[color:var(--border)] px-3 py-2.5">{{ emptyText }}</div>
    <div v-else class="cand-grid grid gap-2.5 [grid-template-columns:repeat(3,minmax(0,1fr))]">
      <div v-for="c in candidates" :key="c.id" class="cand-col flex min-w-0 flex-col gap-1.5 rounded-lg border border-[color:var(--border)] bg-[color:var(--card)] px-3 py-2.5"
           :class="(c.id === appliedId)
                    ? 'border-[color:var(--accent)] shadow-[inset_0_0_0_1px_var(--accent)]'
                    : (c.id === data.chosen ? 'border-[color:var(--ok)]' : '')">
        <div class="cand-col-head row-tight">
          <b>{{ labelOf(c.id) }}</b>
          <span v-if="c.id === data.chosen" class="pill st-done" title="自动择优选中的就是这版">自动选中</span>
          <span v-if="c.id === appliedId" class="pill st-gate" title="你手动采用了这版">你在用</span>
          <span class="spacer"></span>
          <b class="cand-score text-lg" :class="scoreClass(c.score)">{{ c.score == null ? "—" : c.score }}</b>
        </div>
        <div class="meta">字数 {{ c.words ?? "?" }}<template v-if="c.status !== 'ok'"> · 生成失败</template></div>
        <ul class="cand-reasons m-0 list-disc pl-[18px] text-[13px] leading-[1.65]">
          <li v-for="(r, i) in (c.reasons || [])" :key="i"
              :class="(String(r).indexOf('偏') >= 0 || String(r).indexOf('低于') >= 0 || String(r).indexOf('超出') >= 0) ? 'text-[color:var(--warn)]' : ''">
            {{ r }}
          </li>
        </ul>
        <!-- 结构指标（2026-11-17）：五维分数只看“篇幅 / 病灶 / 复读 / 段落”；
             这六项回答“对白死不死板、有没有说教味”。越线只标“需人工抽样”，
             不合成总分、也不改排序 —— 证据归你，选谁仍是你点。 -->
        <div v-if="c.status === 'ok'" class="cand-struct text-[13px] leading-[1.5]">
          <template v-if="c.structure && c.structure.triggered && c.structure.triggered.length">
            <div class="cand-struct-t mb-0.5"><span class="pill st-gate">结构：需人工抽样</span></div>
            <ul class="cand-struct-list m-0 list-disc pl-4 text-[color:var(--warn)]">
              <li v-for="t in c.structure.triggered" :key="t.code">
                {{ t.label }} {{ fmtStruct(t.value, t.unit) }}（线 {{ fmtStruct(t.limit, t.unit) }}）
              </li>
            </ul>
          </template>
          <div v-else-if="c.structure && c.structure.metrics" class="meta">结构指标：六项都在标准内</div>
          <div v-else class="meta">结构指标没算出来（判定标准没设全，或这一版没有可用数据）</div>
        </div>
        <!-- 判定依据预览（2026-11-18）：这版一进阶段 5 会被哪几条确定规则拦下。
             只给依据、不给档位 —— 分数照旧只用来排序，结论归判定引擎与你。 -->
        <div v-if="c.status === 'ok'" class="cand-judge border-t border-dashed border-[color:var(--border)] pt-1 text-[13px] leading-[1.55]">
          <template v-if="c.judge && c.judge.by_rule && c.judge.by_rule.length">
            <div class="cand-judge-t flex flex-wrap items-baseline gap-1">
              <b>判定依据：{{ c.judge.by_rule.length }} 条规则会拦</b>
              <span class="meta">（共 {{ c.judge.total }} 处）</span>
            </div>
            <ul class="cand-judge-list m-0 mt-0.5 list-disc pl-4">
              <li v-for="r in c.judge.by_rule" :key="r.criterion">
                <b>{{ r.name }}</b> · {{ r.hits }} 处<template v-if="r.fix"> · 改法：{{ r.fix }}</template>
                <div class="meta cand-judge-why text-xs opacity-85">{{ r.why }}</div>
              </li>
            </ul>
          </template>
          <div v-else-if="c.judge && c.judge.total === 0" class="meta">
            判定依据：这几条确定规则一条都没触发<template v-if="c.judge.outline_used === false">（但本章没有章纲，章纲类两条无从判断）</template>
          </div>
          <div v-else-if="data.judgeAvailable === false" class="meta">
            判定依据没算出来：{{ data.judgeReason }}
          </div>
          <div v-else class="meta">判定依据：这版生成时还没有这项预览（再跑一次多写几版就有）</div>
        </div>
        <pre class="cand-text m-0 max-h-[190px] overflow-auto whitespace-pre-wrap rounded-md border border-[color:var(--border)] bg-[color:var(--field-inset)] px-2.5 py-2 font-serif text-[13px] leading-[1.75] text-[color:var(--ink)]">{{ preview(c.text) }}</pre>
        <button class="mini cand-apply mt-auto" :disabled="busy || c.status !== 'ok' || c.id === appliedId"
                :class="{ danger: confirmId === c.id }"
                @click="apply(c)">{{ c.id === appliedId ? "已采用"
                  : (confirmId === c.id ? "确认替换正文？" : "用这版") }}</button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from "vue";
import UiButton from "./components/ui/UiButton.vue";

const props = defineProps({
  api: { type: Function, required: true },
  chapters: { type: Array, default: () => [] },
});
const emit = defineEmits(["say"]);

const n = ref(1);
const busy = ref(false);
const msg = ref("");
const exists = ref(false);
const data = ref({ chosen: "", candidates: [] });
const appliedId = ref("");
const confirmId = ref("");
const mode = ref(0);          // gates.best_of_n：0=关，2/3/5=版数

const candidates = computed(() => {
  // 按分数降序排（拿不到分数的排最后）：三栏并排时，最该看的那版在最左边。
  return (data.value.candidates || []).slice().sort((a, b) => {
    const sa = a.score == null ? -1 : a.score;
    const sb = b.score == null ? -1 : b.score;
    return sb - sa;
  });
});
const emptyText = computed(() => msg.value
  || "这一章还没有候选。它只在“低分章重写”时生成 —— 右上角把“重写时多写”设成 2~5 版，"
     + "下次重写这一章时才会多写几版。");

async function saveMode() {
  busy.value = true;
  try {
    const d = payload(await props.api("/config/best_of_n", "POST", { value: mode.value }));
    mode.value = d.current;
    msg.value = d.message || "已保存";
    emit("say", msg.value);
  } catch (e) {
    msg.value = "设置失败：" + e.message;
  } finally {
    busy.value = false;
  }
}

function payload(r) {
  if (!r || r.status !== 200 || (r.data && r.data.ok === false)) {
    const e = (r && r.data && r.data.error) || (r && r.status) || "请求失败";
    throw new Error(String(e));
  }
  return r.data || {};
}

function labelOf(id) {
  const i = String(id || "").replace(/^cand/, "");
  return "第 " + (i || "?") + " 版";
}

/** 结构指标取值：比例 → 百分比，字/组 → 原值（与阶段 5 报告同一读法）。 */
function fmtStruct(v, unit) {
  if (v === null || v === undefined) return "—";
  if (unit === "比例") return (Number(v) * 100).toFixed(1) + "%";
  return String(v);
}

function scoreClass(s) {
  if (s == null) return "";
  if (s >= 80) return "text-[color:var(--ok)]";
  if (s >= 60) return "text-[color:var(--warn)]";
  return "text-[color:var(--bad)]";
}

/** 预览：只显示开头，点开整章要看就去审阅台（这里三栏并排，塞全文会互相顶。 */
function preview(text) {
  const s = String(text || "").replace(/\r/g, "");
  return s.length > 260 ? s.slice(0, 260) + "…（后续内容在章节编辑器里看）" : s;
}

async function load() {
  if (!candidates.value.length) exists.value = false;
  busy.value = true;
  msg.value = "";
  try {
    const [cfg, d] = await Promise.all([
      props.api("/config/best_of_n").catch(() => null),
      props.api("/chapters/candidates?n=" + n.value),
    ]);
    if (cfg && cfg.status === 200 && cfg.data && cfg.data.ok) mode.value = cfg.data.current || 0;
    const data_ = payload(d);
    exists.value = !!data_.exists;
    data.value = { chosen: data_.chosen || "", candidates: data_.candidates || [],
                   structureCriteriaMissing: data_.structure_criteria_missing || [],
                   judgeAvailable: data_.judge_available,
                   judgeReason: data_.judge_reason || "",
                   judgeDefaulted: data_.judge_defaulted || [],
                   judgeOutlineMissing: !!data_.judge_outline_missing };
    appliedId.value = data_.applied_by_author || "";
    msg.value = data_.exists
      ? ("共 " + (data_.candidates || []).length + " 版，自动选中 " + (data_.chosen || "未定"))
      : (data_.note || "");
  } catch (e) {
    exists.value = false;
    msg.value = "读取候选失败：" + e.message;
  } finally {
    busy.value = false;
  }
}

async function apply(c) {
  // 两步确认（应用内按钮状态，不用 window.confirm：Electron 原生对话框在渲染进程里不可靠）
  if (confirmId.value !== c.id) {
    confirmId.value = c.id;
    msg.value = "再点一次“确认替换正文？”就会用这版覆盖本章（旧稿自动进章节历史）";
    return;
  }
  confirmId.value = "";
  busy.value = true;
  try {
    const d = payload(await props.api("/chapters/candidates/apply", "POST",
                                     { n: n.value, id: c.id }));
    appliedId.value = c.id;
    msg.value = d.message || "已采用";
    emit("say", msg.value);
  } catch (e) {
    msg.value = "采用失败：" + e.message;
  } finally {
    busy.value = false;
  }
}

watch(n, () => { exists.value = false; data.value = { chosen: "", candidates: [] }; msg.value = ""; });
onMounted(() => {
  if (props.chapters.length) n.value = props.chapters[0].n;
});
</script>
