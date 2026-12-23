<script setup>
/**
 * 章后检查（2026-12-23，第十三批接线：12-13 报告卡 4）。
 *
 * 只读：选章 → 读取可勾选的世界规则 / 未作废状态变化记录 → 勾选 → 点“开始检查”才调用
 * 一次模型（花 token）；结果只供作者阅读，不写入正文 / 设定 / 章后记录。是否入账由作者
 * 到“章后记录”里另行记录。写路径只有 POST /chapter_check/run（后台 job / 轮询 /jobs）。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import UiButton from "./components/ui/UiButton.vue";
import { API } from "./apiBase.js";
import { postJSON } from "./guiApi.js";

const props = defineProps({
  chapters: { type: Array, default: () => [] },
});
const emit = defineEmits(["say", "carry"]);

const TYPES = [
  { key: "world_rules", label: "世界规则",
    hint: "规则连同例外、适用范围与优先级一起判断" },
  { key: "item_ownership", label: "物品归属",
    hint: "对照你勾选的物品归属状态变化记录" },
  { key: "relationship_state", label: "人物关系状态",
    hint: "对照你勾选的人物关系状态变化记录" },
  { key: "mental_state", label: "人物心理状态",
    hint: "对照你勾选的心理状态记录；最多返回一条新状态建议" },
];
const TYPE_LABEL = Object.fromEntries(TYPES.map((t) => [t.key, t.label]));
const MAX_POLLS = 600;

const chapter = ref(1);
const entities = ref([]);
const options = ref({ world_rules: [], item_ownership: [], relationship_state: [], mental_state: [] });
const chapterExists = ref(false);
const warnings = ref([]);
const rulesSource = ref("");
const loading = ref(false);
const err = ref("");
const selected = ref({ world_rules: [], item_ownership: [], relationship_state: [], mental_state: [] });
const running = ref(false);
const jobId = ref("");
const result = ref(null);
const jobErr = ref("");
let pollTimer = null;
let pollCount = 0;

function errText(e) {
  return e && e.message ? e.message : String(e);
}

const chapterNos = computed(() => {
  const out = [];
  for (const c of props.chapters || []) {
    const n = Number(c && c.n);
    if (Number.isInteger(n) && n > 0 && !out.includes(n)) out.push(n);
  }
  if (!out.length) out.push(Number(chapter.value) || 1);
  return out.sort((a, b) => a - b);
});
const selectedCount = computed(() =>
  Object.values(selected.value).reduce((n, arr) => n + (Array.isArray(arr) ? arr.length : 0), 0));
const stats = computed(() => (result.value && result.value.stats) || {});
const usage = computed(() => (result.value && result.value.usage) || {});
const discardedReasons = computed(() => {
  const by = stats.value.discarded_by_reason || {};
  return Object.entries(by).map(([k, v]) => k + " " + v + " 条").join("；");
});
const suggestion = computed(() => (result.value && result.value.mental_state_suggestion) || null);

function findings(kind) {
  const f = (result.value && result.value.findings) || {};
  return Array.isArray(f[kind]) ? f[kind] : [];
}

function entityName(id) {
  const e = (entities.value || []).find((x) => x.id === id);
  return e ? e.name : (id || "—");
}

function ruleText(rule) {
  const s = String((rule && rule.statement) || "");
  return s.length > 90 ? s.slice(0, 90) + "…" : s;
}

function recordLabel(kind, rec) {
  const ch = "第 " + (rec.chapter == null ? "?" : rec.chapter) + " 章";
  if (rec.kind === "mental") {
    return ch + " · " + (rec.character_name || rec.character_id || "人物")
      + "：" + (rec.from || "—") + " → " + (rec.to || "—");
  }
  if (rec.kind === "relationship") {
    return ch + " · " + (rec.from_character_name || "人物 A") + " 对 "
      + (rec.to_character_name || "人物 B") + "：" + (rec.from || "—")
      + " → " + (rec.to || "—");
  }
  return ch + " · " + (rec.item_name || rec.item_id || "物品") + "："
    + (rec.from_owner_name || "无主") + " → " + (rec.to_owner_name || "无主");
}

// 只把结果带到章后记录草稿：不保存、不调接口、不自动入账（作者要自己点确认保存）。
function carryFinding(f) {
  if (!result.value) return;
  emit("carry", {
    type: "report",
    chapter: result.value.chapter || chapter.value,
    issue: String((f && f.message) || "").trim(),
    quote: String((f && f.quote) || ""),
  });
}

function carrySuggestion() {
  if (!result.value || !suggestion.value) return;
  emit("carry", {
    type: "state_change",
    kind: "mental",
    chapter: result.value.chapter || chapter.value,
    subject_id: suggestion.value.character_id || "",
    from: "",
    to: suggestion.value.state || "",
    quote: String(suggestion.value.quote || ""),
  });
}

function resetSelectionAndResult() {
  selected.value = { world_rules: [], item_ownership: [], relationship_state: [], mental_state: [] };
  result.value = null;
  jobErr.value = "";
}

async function loadEntities() {
  try {
    const r = await fetch(API + "/chapter_records/entities");
    const d = await r.json().catch(() => ({}));
    if (r.status === 200 && d.ok) entities.value = Array.isArray(d.entities) ? d.entities : [];
  } catch (e) {
    /* 名字只用于显示；读不到不影响检查 */
  }
}

async function loadOptions() {
  if (running.value) return;
  loading.value = true;
  err.value = "";
  resetSelectionAndResult();
  try {
    const r = await fetch(API + "/chapter_check/options?chapter=" + encodeURIComponent(chapter.value));
    const d = await r.json().catch(() => ({}));
    if (r.status !== 200 || !d.ok) {
      err.value = d.error || ("读不到可勾选资料（HTTP " + r.status + "）");
      options.value = { world_rules: [], item_ownership: [], relationship_state: [], mental_state: [] };
      chapterExists.value = false;
      warnings.value = [];
      rulesSource.value = "";
      return;
    }
    const opts = d.options || {};
    options.value = {
      world_rules: Array.isArray(opts.world_rules) ? opts.world_rules : [],
      item_ownership: Array.isArray(opts.item_ownership) ? opts.item_ownership : [],
      relationship_state: Array.isArray(opts.relationship_state) ? opts.relationship_state : [],
      mental_state: Array.isArray(opts.mental_state) ? opts.mental_state : [],
    };
    chapterExists.value = !!d.chapter_exists;
    warnings.value = Array.isArray(d.warnings) ? d.warnings : [];
    rulesSource.value = d.rules_source || "";
  } catch (e) {
    err.value = "读不到可勾选资料：" + errText(e);
  } finally {
    loading.value = false;
  }
}

function toggle(kind, id, checked) {
  const cur = new Set(selected.value[kind] || []);
  if (checked) cur.add(id);
  else cur.delete(id);
  selected.value = { ...selected.value, [kind]: Array.from(cur) };
}

function stopPolling() {
  if (pollTimer) { clearTimeout(pollTimer); pollTimer = null; }
}

async function pollJob() {
  if (!running.value) return;
  try {
    const r = await fetch(API + "/jobs/" + encodeURIComponent(jobId.value));
    const d = await r.json().catch(() => ({}));
    if (r.status !== 200) {
      jobErr.value = d.error || ("读取检查状态失败（HTTP " + r.status + "）");
      running.value = false;
      return;
    }
    if (d.state === "ok") {
      result.value = d.result || {};
      running.value = false;
      emit("say", "章后检查完成（只读，未写入任何记录）");
      return;
    }
    if (d.state === "failed") {
      jobErr.value = typeof d.result === "string"
        ? d.result : JSON.stringify(d.result || "检查失败");
      running.value = false;
      return;
    }
    pollCount += 1;
    if (pollCount > MAX_POLLS) {
      jobErr.value = "检查仍在运行（模型可能较慢）；可以稍后重新检查，结果不会写入任何记录。";
      running.value = false;
      return;
    }
    pollTimer = setTimeout(pollJob, 1200);
  } catch (e) {
    jobErr.value = "读取检查状态失败：" + errText(e);
    running.value = false;
  }
}

async function runCheck() {
  if (running.value || !selectedCount.value) return;
  running.value = true;
  result.value = null;
  jobErr.value = "";
  err.value = "";
  pollCount = 0;
  try {
    const res = await postJSON("/chapter_check/run", {
      chapter: Number(chapter.value),
      selection: {
        world_rules: [...(selected.value.world_rules || [])],
        item_ownership: [...(selected.value.item_ownership || [])],
        relationship_state: [...(selected.value.relationship_state || [])],
        mental_state: [...(selected.value.mental_state || [])],
      },
    });
    jobId.value = res.job_id || "";
    if (!jobId.value) {
      jobErr.value = res.message || "检查已开始，但没有拿到任务编号";
      running.value = false;
      return;
    }
    emit("say", res.message || "已开始章后检查（一次模型调用）");
    stopPolling();
    pollTimer = setTimeout(pollJob, 800);
  } catch (e) {
    err.value = errText(e);
    running.value = false;
  }
}

watch(chapter, () => { loadOptions(); });
onMounted(() => { loadEntities(); loadOptions(); });
onBeforeUnmount(stopPolling);
defineExpose({ loadOptions });
</script>

<template>
  <div class="sep-dashed" data-cl="chapter-check">
    <div class="mb-2 flex flex-wrap items-center gap-2">
      <b class="text-[color:var(--ink)]">章后检查</b>
      <span class="meta">对一个固定的章节版本做四类只读检查：世界规则 / 物品归属 / 人物关系状态 / 人物心理状态</span>
      <span class="spacer"></span>
      <UiButton :disabled="loading || running" data-cl="cc-reload" @click="loadOptions">
        {{ loading ? "读取中…" : "刷新可选资料" }}
      </UiButton>
    </div>
    <div class="meta mb-2">
      只把你在下面勾选的规则与状态记录交给检查；点“开始检查”会调用一次模型（花 token）。
      结果只供你阅读：不改正文、不改设定、不写章后记录；是否入账由你到“章后记录”里另行记录。
    </div>

    <div class="mb-2 flex flex-wrap items-center gap-2">
      <span class="meta">章号</span>
      <select v-model.number="chapter" data-cl="cc-chapter" aria-label="要检查的章号"
              :disabled="running"
              class="model-select h-[30px] min-w-[110px] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]">
        <option v-for="n in chapterNos" :key="n" :value="n">第 {{ n }} 章</option>
      </select>
      <span v-if="!loading" class="meta" data-cl="cc-chapter-state">
        {{ chapterExists ? "本章有正文（检查前会固定当前版本）" : "本章还没有正文：检查不会开始，请先写正文" }}
      </span>
    </div>
    <div v-if="warnings.length" class="meta mb-2 text-[color:var(--ink-bad)]" data-cl="cc-warnings">
      <div v-for="(w, i) in warnings" :key="i">{{ w }}</div>
    </div>
    <div v-if="err" class="meta mb-2 text-[color:var(--ink-bad)]" data-cl="cc-error">{{ err }}</div>

    <div v-for="t in TYPES" :key="t.key" class="mb-3" :data-cl="'cc-group-' + t.key">
      <div class="meta mb-1">
        <b class="text-[color:var(--ink)]">{{ t.label }}</b> ·
        可勾选 {{ (options[t.key] || []).length }} 条 · {{ t.hint }}
        <span v-if="t.key === 'world_rules' && rulesSource" data-cl="cc-rules-source">
          · {{ rulesSource === "rule_cards"
            ? "规则来自已确认的世界规则卡"
            : "规则来自设定集 / 规则表" }}
        </span>
      </div>
      <div v-if="(options[t.key] || []).length"
           class="grid max-h-[190px] grid-cols-1 gap-1 overflow-y-auto rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field)] p-2">
        <template v-for="item in options[t.key]" :key="t.key + ':' + item.id">
          <label v-if="t.key === 'world_rules'"
                 class="flex min-h-[30px] min-w-0 cursor-pointer items-start gap-2 rounded-[var(--r-sm)] px-1 py-1 text-[length:var(--fs-ui)] leading-[1.4] text-[color:var(--ink)] hover:bg-[var(--field-hover)]"
                 data-cl="cc-rule" :data-rule-id="item.id">
            <input type="checkbox" class="mt-[3px] h-[16px] w-[16px] shrink-0"
                   style="accent-color: var(--accent)"
                   :checked="(selected.world_rules || []).includes(item.id)"
                   :disabled="running"
                   @change="toggle('world_rules', item.id, $event.target.checked)" />
            <span class="min-w-0 break-words">
              <b>{{ item.name }}</b>
              <span v-if="item.category" class="text-[length:var(--fs-cap)] text-[color:var(--muted)]">
                · {{ item.category }}
              </span>
              <span v-if="ruleText(item)" class="text-[length:var(--fs-cap)] text-[color:var(--muted)]"
                    :title="item.statement || ''"> — {{ ruleText(item) }}</span>
            </span>
          </label>
          <label v-else
                 class="flex min-h-[30px] min-w-0 cursor-pointer items-start gap-2 rounded-[var(--r-sm)] px-1 py-1 text-[length:var(--fs-ui)] leading-[1.4] text-[color:var(--ink)] hover:bg-[var(--field-hover)]"
                 data-cl="cc-record" :data-kind="t.key" :data-record-id="item.id">
            <input type="checkbox" class="mt-[3px] h-[16px] w-[16px] shrink-0"
                   style="accent-color: var(--accent)"
                   :checked="(selected[t.key] || []).includes(item.id)"
                   :disabled="running"
                   @change="toggle(t.key, item.id, $event.target.checked)" />
            <span class="min-w-0 break-words">{{ recordLabel(t.key, item) }}</span>
          </label>
        </template>
      </div>
      <div v-else class="rounded-[var(--r-sm)] border border-dashed border-[var(--border)] bg-[var(--field-inset)] px-4 py-2 meta"
           :data-cl="'cc-empty-' + t.key">
        <template v-if="t.key === 'world_rules'">
          还没有可勾选的世界规则。先在“世界规则卡”里确认规则，或在设定集 / 规则表里补规则，再回来刷新。
        </template>
        <template v-else>
          还没有可勾选的{{ t.label }}记录。先在“章后记录”里记一条对应的状态变化，再回来刷新。
        </template>
      </div>
    </div>

    <div class="mb-2 flex flex-wrap items-center gap-2">
      <UiButton variant="primary" data-cl="cc-run" :disabled="running || selectedCount === 0"
                @click="runCheck">
        {{ running ? "检查中…" : "开始检查（调用一次模型）" }}
      </UiButton>
      <span class="meta" data-cl="cc-selection-count">已勾选 {{ selectedCount }} 条资料</span>
    </div>

    <div v-if="running" class="meta mb-2" data-cl="cc-job">
      正在检查（一次模型调用）… 完成后会逐条列出疑点；检查只读，不会写入任何记录。
    </div>
    <div v-if="jobErr" class="meta mb-2 text-[color:var(--ink-bad)]" data-cl="cc-job-error">
      {{ jobErr }}
    </div>

    <div v-if="result" class="mb-2 rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field-inset)] px-3 py-2"
         data-cl="cc-result">
      <div class="flex flex-wrap items-center gap-2">
        <b class="text-[color:var(--ink)]">检查结果</b>
        <span class="meta" data-cl="cc-revision">
          第 {{ result.chapter }} 章 · 版本 {{ (result.revision || {}).version || "—" }} ·
          revision {{ (result.revision || {}).revision_id || "—" }} ·
          {{ (result.revision || {}).layer || "当前" }} 层
        </span>
        <span class="spacer"></span>
        <span class="meta" data-cl="cc-stats">疑点 {{ stats.findings || 0 }} 条 · 丢弃 {{ stats.discarded || 0 }} 条</span>
      </div>
      <div class="meta mt-1">
        模型：{{ result.model || "—" }} · 输入 {{ usage.prompt_tokens || 0 }} / 输出 {{ usage.completion_tokens || 0 }} token ·
        结果只供阅读
      </div>
      <div v-if="discardedReasons" class="meta mt-1 text-[color:var(--ink-bad)]" data-cl="cc-discarded">
        丢弃原因：{{ discardedReasons }}
      </div>

      <div v-for="t in TYPES" :key="t.key" class="mt-2" :data-cl="'cc-findings-' + t.key">
        <div class="meta mb-1">
          <b class="text-[color:var(--ink)]">{{ t.label }}</b> · {{ findings(t.key).length }} 条
        </div>
        <div v-if="findings(t.key).length" class="flex flex-col gap-2">
          <div v-for="(f, i) in findings(t.key)" :key="t.key + ':f:' + i"
               class="rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field)] px-3 py-2"
               data-cl="cc-finding" :data-category="t.key">
            <div class="text-[length:var(--fs-ui)] leading-[var(--lh-body)]">{{ f.message }}</div>
            <div class="meta mt-1">来源：{{ (f.source_ids || []).join("、") || "—" }}</div>
            <div class="meta mt-1" :title="f.quote || ''">
              引文（位置 {{ f.start }}）：{{ f.quote }}
            </div>
            <div class="mt-2">
              <UiButton data-cl="cc-carry-finding" :disabled="running"
                        title="把这条疑点带到章后记录的“章报告 · 遗留问题”草稿里；不会自动保存，要你在章后记录里确认"
                        @click="carryFinding(f)">带去章后记录</UiButton>
            </div>
          </div>
        </div>
        <div v-else class="meta">这一类没有疑点。</div>
      </div>

      <div v-if="suggestion" class="mt-2 rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field)] px-3 py-2"
           data-cl="cc-suggestion">
        <b class="text-[color:var(--ink)]">心理状态建议（只供参考）</b>
        <div class="mt-1 text-[length:var(--fs-ui)]">
          {{ entityName(suggestion.character_id) }}（{{ suggestion.character_id }}）：
          新状态建议“{{ suggestion.state }}”
        </div>
        <div class="meta mt-1" :title="suggestion.quote || ''">
          引文（位置 {{ suggestion.start }}）：{{ suggestion.quote }}
        </div>
        <div class="mt-2">
          <UiButton data-cl="cc-carry-suggestion" :disabled="running"
                    title="带到章后记录的“状态变化”草稿里（人物已选好，新状态和引文已填）；不会自动保存"
                    @click="carrySuggestion()">带去记状态变化</UiButton>
        </div>
      </div>

      <div class="meta mt-2">
        只读：没有修改正文、设定或章后记录。点疑点旁的“带去章后记录”只会填好章后记录的草稿，
        仍要你核对并点“确认并保存”才入账。
      </div>
    </div>

    <div v-if="!result && !running && !jobErr && selectedCount === 0"
         class="rounded-[var(--r-sm)] border border-dashed border-[var(--border)] bg-[var(--field-inset)] px-4 py-3 meta"
         data-cl="cc-empty">
      先勾选要对照的规则或状态记录（不勾不会调用模型），再点“开始检查”。
      这里只列疑点，不会改动任何记录。
    </div>
  </div>
</template>
