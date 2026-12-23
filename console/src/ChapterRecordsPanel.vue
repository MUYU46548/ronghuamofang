<script setup>
/**
 * 章后记录（2026-12-22，12-13 报告卡 3）。
 *
 * 数据源：GET /chapter_records + /chapter_records/entities；写请求全部走 guiApi.postJSON
 * （带来源头 + 主进程签发 token），因此外部 Agent 不能替作者确认记录。
 *
 * 本面板只做“作者确认后保存”的入口：没有模型调用、没有候选生成、没有直接改文件的路径。
 * 保存后记录只读；要撤销只能在记录上作废并写原因（原记录保留）。
 */
import { computed, nextTick, onMounted, ref, watch } from "vue";
import UiBadge from "./components/ui/UiBadge.vue";
import UiButton from "./components/ui/UiButton.vue";
import UiField from "./components/ui/UiField.vue";
import UiInput from "./components/ui/UiInput.vue";
import EntityMultiSelect from "./EntityMultiSelect.vue";
import EntitySelect from "./EntitySelect.vue";
import { API } from "./apiBase.js";
import { postJSON } from "./guiApi.js";

const props = defineProps({
  chapters: { type: Array, default: () => [] },
  initialChapter: { type: [Number, String], default: 1 },
});
const emit = defineEmits(["say"]);

const TABS = [
  { key: "events", label: "事件" },
  { key: "reports", label: "章报告" },
  { key: "state_changes", label: "状态变化" },
];

function blankEvent() {
  return { title: "", content: "", quote: "", related: [] };
}
function blankReport() {
  return { summary: "", issues: "", quote: "", related: [] };
}
function blankChange() {
  return { kind: "mental", subject_id: "", object_id: "", from: "", to: "", quote: "" };
}

const chapter = ref(Number(props.initialChapter) || 1);
const tab = ref("events");
const data = ref(null);
const loading = ref(false);
const loadErr = ref("");

const entities = ref([]);
const entitiesLoaded = ref(false);
const entitiesErr = ref("");
const entitiesWarn = ref("");

const formOpen = ref(false);
const formErr = ref("");
const saving = ref(false);
const eventForm = ref(blankEvent());
const reportForm = ref(blankReport());
const changeForm = ref(blankChange());

const voidTarget = ref(null);
const voidReason = ref("");
const voidErr = ref("");
const voidBusy = ref(false);
const rootEl = ref(null);
const draftNotice = ref("");
let pendingDraft = null;

const chapterNos = computed(() => {
  const out = [];
  for (const c of props.chapters || []) {
    const n = Number(c && c.n);
    if (Number.isInteger(n) && n > 0 && !out.includes(n)) out.push(n);
  }
  if (!out.length) {
    const fallback = Number(props.initialChapter) || 1;
    out.push(Number.isInteger(fallback) && fallback > 0 ? fallback : 1);
  }
  return out.sort((a, b) => a - b);
});

const summary = computed(() => (data.value && data.value.summary) || {});
const currentRecords = computed(() => {
  const list = data.value && data.value[tab.value];
  return Array.isArray(list) ? list : [];
});
const tabLabel = computed(() => (TABS.find((t) => t.key === tab.value) || {}).label || "");

const characters = computed(() => entities.value.filter((e) => e.kind === "character"));
const items = computed(() => entities.value.filter((e) => e.kind === "item"));
const ownerEntities = computed(() =>
  entities.value.filter((e) => e.kind === "character" || e.kind === "faction"));
const entityById = computed(() => {
  const m = {};
  for (const e of entities.value) m[e.id] = e;
  return m;
});

const changeKind = computed(() => changeForm.value.kind);
const changeSubjectLabel = computed(() => ({
  mental: "人物",
  relationship: "人物 A",
  ownership: "物品",
}[changeKind.value] || "主体"));
const changeSubjectEntities = computed(() =>
  changeKind.value === "ownership" ? items.value : characters.value);
const changeSubjectEmpty = computed(() =>
  changeKind.value === "ownership" ? "请选择物品" : "请选择人物");
const fromLabel = computed(() => ({
  mental: "从什么心理状态",
  relationship: "从什么关系状态",
  ownership: "原归属",
}[changeKind.value] || "从"));
const toLabel = computed(() => ({
  mental: "变成什么心理状态",
  relationship: "变成什么关系状态",
  ownership: "新归属",
}[changeKind.value] || "到"));

function entityName(id) {
  const e = entityById.value[id];
  return e ? e.name : (id || "—");
}
function entityLabel(id) {
  const e = entityById.value[id];
  return e ? e.kind_label + " · " + e.name : (id || "—");
}
function relatedText(ids) {
  const a = (ids || []).map(entityLabel);
  return a.length ? a.join("、") : "—";
}
function ownerName(id) {
  return id ? entityName(id) : "无主";
}
function stateText(r) {
  if (r.kind === "mental") {
    return entityName(r.subject_id) + "：" + r.from + " → " + r.to;
  }
  if (r.kind === "relationship") {
    return entityName(r.subject_id) + " 对 " + entityName(r.object_id)
      + "：" + r.from + " → " + r.to;
  }
  if (r.kind === "ownership") {
    return entityName(r.subject_id) + "：" + ownerName(r.from) + " → " + ownerName(r.to);
  }
  return r.from + " → " + r.to;
}
function quoteShort(r) {
  const q = String((r.evidence && r.evidence.quote) || "");
  return q.length > 180 ? q.slice(0, 180) + "…" : q;
}
function reviewTitle(r) {
  return (r.evidence_review && r.evidence_review.reason)
    || "本章正文改动过：保存时的原文引文需要重新核对";
}
function recordLabel(r) {
  if (r.title) return "事件“" + r.title + "”";
  if (r.report_version != null && r.summary != null) return "第 " + r.report_version + " 版章报告";
  if (r.kind_label) return r.kind_label;
  return "这条记录";
}

function resetForm() {
  eventForm.value = blankEvent();
  reportForm.value = blankReport();
  changeForm.value = blankChange();
  formErr.value = "";
  draftNotice.value = "";
}
function openForm() {
  resetForm();
  formOpen.value = true;
  voidTarget.value = null;
  voidErr.value = "";
}
function closeForm() {
  if (saving.value) return;
  formOpen.value = false;
  formErr.value = "";
  draftNotice.value = "";
}
function selectTab(key) {
  if (tab.value === key) return;
  tab.value = key;
  formOpen.value = false;
  formErr.value = "";
  draftNotice.value = "";
  voidTarget.value = null;
  voidErr.value = "";
}

function applyDraft(d) {
  resetForm();
  const ch = Number(d && d.chapter) || chapter.value;
  if (d && d.type === "state_change") {
    tab.value = "state_changes";
    const f = blankChange();
    f.kind = d.kind || "mental";
    f.subject_id = d.subject_id || "";
    f.object_id = d.object_id || "";
    f.from = d.from || "";
    f.to = d.to || "";
    f.quote = d.quote || "";
    changeForm.value = f;
    draftNotice.value = "已从章后检查带入草稿（第 " + ch + " 章 · 状态变化）：确认无误后再点“确认并保存”，现在还没有入账。";
  } else {
    tab.value = "reports";
    const f = blankReport();
    f.issues = String((d && d.issue) || "").trim();
    f.quote = String((d && d.quote) || "");
    reportForm.value = f;
    draftNotice.value = "已从章后检查带入草稿（第 " + ch + " 章 · 章报告）：补上小结、确认无误后再点“确认并保存”，现在还没有入账。";
  }
  formOpen.value = true;
  voidTarget.value = null;
  voidErr.value = "";
  nextTick(() => {
    if (rootEl.value && rootEl.value.scrollIntoView) {
      rootEl.value.scrollIntoView({ block: "start", behavior: "smooth" });
    }
  });
}

/** 由章后检查面板触发：只填草稿，不调用保存接口。 */
function prefill(payload) {
  const ch = Number(payload && payload.chapter) || chapter.value;
  if (chapter.value !== ch) {
    pendingDraft = payload;
    chapter.value = ch;
    return;
  }
  applyDraft(payload);
}
function resetChangeRefs() {
  changeForm.value.subject_id = "";
  changeForm.value.object_id = "";
  changeForm.value.from = "";
  changeForm.value.to = "";
}

async function loadEntities() {
  entitiesErr.value = "";
  entitiesWarn.value = "";
  try {
    const r = await fetch(API + "/chapter_records/entities");
    const d = await r.json().catch(() => ({}));
    if (r.status !== 200 || !d.ok) {
      entities.value = [];
      entitiesErr.value = d.error || ("读不到实体编号（HTTP " + r.status + "）");
      return;
    }
    entities.value = Array.isArray(d.entities) ? d.entities : [];
    if (Array.isArray(d.errors) && d.errors.length) {
      entitiesWarn.value = d.errors.join("；");
    }
  } catch (e) {
    entities.value = [];
    entitiesErr.value = "读不到实体编号：" + (e && e.message ? e.message : e);
  } finally {
    entitiesLoaded.value = true;
  }
}

async function loadRecords() {
  const n = chapter.value;
  loading.value = true;
  loadErr.value = "";
  try {
    const r = await fetch(API + "/chapter_records?chapter=" + encodeURIComponent(n));
    const d = await r.json().catch(() => ({}));
    if (chapter.value !== n) return;
    if (r.status !== 200 || !d.ok) {
      data.value = null;
      loadErr.value = d.error || ("读不到章后记录（HTTP " + r.status + "）");
      return;
    }
    data.value = d;
  } catch (e) {
    if (chapter.value !== n) return;
    data.value = null;
    loadErr.value = "读不到章后记录：" + (e && e.message ? e.message : e);
  } finally {
    if (chapter.value === n) loading.value = false;
  }
}

async function refresh() {
  await Promise.all([loadEntities(), loadRecords()]);
}

async function saveForm() {
  if (saving.value) return;
  formErr.value = "";
  const n = chapter.value;
  let path = "";
  let body = null;
  if (tab.value === "events") {
    const f = eventForm.value;
    if (!f.title.trim() || !f.content.trim() || !f.quote.trim()) {
      formErr.value = "事件标题、事件内容和原文引文都要填。";
      return;
    }
    path = "/chapter_records/events";
    body = {
      chapter: n, title: f.title.trim(), content: f.content.trim(),
      quote: f.quote, related_entities: f.related || [],
    };
  } else if (tab.value === "reports") {
    const f = reportForm.value;
    if (!f.summary.trim() || !f.quote.trim()) {
      formErr.value = "报告小结和原文引文都要填。";
      return;
    }
    const issues = String(f.issues || "").split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
    if (issues.length > 50) {
      formErr.value = "遗留问题最多 50 条（现在 " + issues.length + " 条）。";
      return;
    }
    path = "/chapter_records/reports";
    body = {
      chapter: n, summary: f.summary.trim(), issues,
      quote: f.quote, related_entities: f.related || [],
    };
  } else {
    const f = changeForm.value;
    if (!f.subject_id || !f.quote.trim()) {
      formErr.value = "要选主体实体，并且填一句原文引文。";
      return;
    }
    if (f.kind === "relationship" && !f.object_id) {
      formErr.value = "人物关系状态要选两个人。";
      return;
    }
    if (f.kind !== "ownership" && (!String(f.from || "").trim() || !String(f.to || "").trim())) {
      formErr.value = "“从什么”和“变成什么”都要填。";
      return;
    }
    path = "/chapter_records/state-changes";
    body = {
      chapter: n, kind: f.kind, subject_id: f.subject_id,
      quote: f.quote,
    };
    if (f.kind === "relationship") body.object_id = f.object_id;
    if (f.kind === "ownership") {
      body.from = f.from || "";
      body.to = f.to || "";
    } else {
      body.from = String(f.from || "").trim();
      body.to = String(f.to || "").trim();
    }
  }
  saving.value = true;
  try {
    const res = await postJSON(path, body);
    emit("say", res.message || "已保存");
    formOpen.value = false;
    resetForm();
    await loadRecords();
  } catch (e) {
    formErr.value = e && e.message ? e.message : String(e);
  } finally {
    saving.value = false;
  }
}

function openVoid(r) {
  if (r.is_voided || voidBusy.value) return;
  voidTarget.value = r;
  voidReason.value = "";
  voidErr.value = "";
  formOpen.value = false;
  formErr.value = "";
}
function cancelVoid() {
  if (voidBusy.value) return;
  voidTarget.value = null;
  voidReason.value = "";
  voidErr.value = "";
}
async function confirmVoid() {
  if (!voidTarget.value || voidBusy.value) return;
  if (!voidReason.value.trim()) {
    voidErr.value = "作废必须写原因。";
    return;
  }
  voidBusy.value = true;
  voidErr.value = "";
  try {
    const res = await postJSON("/chapter_records/void", {
      id: voidTarget.value.id, reason: voidReason.value.trim(),
    });
    emit("say", res.message || "已作废；原记录保留");
    voidTarget.value = null;
    voidReason.value = "";
    await loadRecords();
  } catch (e) {
    voidErr.value = e && e.message ? e.message : String(e);
  } finally {
    voidBusy.value = false;
  }
}

watch(chapter, async () => {
  formOpen.value = false;
  formErr.value = "";
  draftNotice.value = "";
  voidTarget.value = null;
  voidErr.value = "";
  await loadRecords();
  if (pendingDraft) {
    const d = pendingDraft;
    pendingDraft = null;
    applyDraft(d);
  }
});
watch(chapterNos, (list) => {
  if (list.length && !list.includes(chapter.value)) chapter.value = list[0];
});

onMounted(async () => {
  await Promise.all([loadEntities(), loadRecords()]);
});
defineExpose({ refresh, prefill });
</script>

<template>
  <div ref="rootEl" class="sep-dashed" data-cl="chapter-records">
    <div class="mb-2 flex flex-wrap items-center gap-2">
      <b class="text-[color:var(--ink)]">章后记录</b>
      <span v-if="data" class="meta">
        第 {{ chapter }} 章 · 事件 {{ summary.events || 0 }} · 章报告 {{ summary.reports || 0 }} ·
        状态变化 {{ summary.state_changes || 0 }}
        <template v-if="summary.needs_review"> · 待复核 {{ summary.needs_review }}</template>
        <template v-if="summary.voided"> · 已作废 {{ summary.voided }}</template>
      </span>
      <span class="spacer"></span>
      <label class="flex items-center gap-2 text-[length:var(--fs-ui)] text-[color:var(--muted)]">
        章节
        <select v-model.number="chapter" aria-label="选择章节" data-cl="cr-chapter"
                class="model-select h-[30px] min-w-[88px] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]">
          <option v-for="n in chapterNos" :key="n" :value="n">{{ n }}</option>
        </select>
      </label>
      <UiButton :disabled="loading" @click="refresh">{{ loading ? "刷新中…" : "刷新" }}</UiButton>
    </div>

    <div class="meta mb-2">
      每章写完后，由作者确认这一章发生了什么；每条记录都从本章正文里摘一句原文，保存后不可修改。
    </div>
    <div v-if="entitiesErr" class="meta mb-2 text-[color:var(--ink-bad)]">{{ entitiesErr }}</div>
    <div v-if="entitiesWarn" class="meta mb-2">实体表有提醒：{{ entitiesWarn }}</div>

    <div class="mb-2 flex flex-wrap items-center gap-2">
      <UiButton v-for="t in TABS" :key="t.key"
                :variant="tab === t.key ? 'on' : 'default'"
                :aria-pressed="tab === t.key" :data-cl="'cr-tab-' + t.key"
                @click="selectTab(t.key)">
        {{ t.label }}<span v-if="data" class="ml-1 opacity-70">{{ summary[t.key] || 0 }}</span>
      </UiButton>
      <span class="spacer"></span>
      <UiButton variant="primary" data-cl="cr-new" :disabled="saving"
                @click="formOpen ? closeForm() : openForm()">
        {{ formOpen ? "收起表单" : "记一条" }}
      </UiButton>
    </div>

    <div v-if="voidTarget"
         class="mb-2 rounded-[var(--r-sm)] border border-[color:var(--bad)]/40 bg-[var(--field-inset)] px-3 py-2"
         data-cl="cr-void-box">
      <div class="meta">
        作废“{{ recordLabel(voidTarget) }}”：请写一句原因（必填）；原记录和引文会保留。
      </div>
      <div class="mt-2 flex flex-wrap items-center gap-2">
        <UiInput v-model="voidReason" class="min-w-[220px] flex-1" data-cl="cr-void-reason"
                 aria-label="作废原因" placeholder="为什么这条记录不要了" @keyup.enter="confirmVoid" />
        <UiButton variant="danger" data-cl="cr-void-confirm" :disabled="voidBusy"
                  @click="confirmVoid">{{ voidBusy ? "作废中…" : "确认作废" }}</UiButton>
        <UiButton :disabled="voidBusy" @click="cancelVoid">取消</UiButton>
      </div>
      <div v-if="voidErr" class="meta mt-1 text-[color:var(--ink-bad)]">{{ voidErr }}</div>
    </div>

    <div v-if="formOpen"
         class="mb-3 rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field-inset)] px-3 py-2"
         data-cl="cr-form">
      <div class="meta mb-2">正在记：{{ tabLabel }} · 第 {{ chapter }} 章</div>
      <div v-if="draftNotice" class="meta mb-2 border-l-2 border-[var(--warn)] bg-[var(--field-dim)] px-2 py-1"
           data-cl="cr-draft-hint">{{ draftNotice }}</div>
      <div v-if="entitiesLoaded && !entities.length" class="meta mb-2">
        读不到实体编号：当前设定集里没有可关联的条目；状态变化没法保存，请先去“设定”页补条目。
      </div>

      <div v-if="tab === 'events'" class="flex flex-col gap-3">
        <UiField label="事件标题" required>
          <UiInput v-model="eventForm.title" data-cl="cr-event-title" aria-label="事件标题"
                   placeholder="一句能认出来的标题" />
        </UiField>
        <UiField label="事件内容" required>
          <UiInput v-model="eventForm.content" multiline :rows="3" data-cl="cr-event-content"
                   aria-label="事件内容" placeholder="这一章实际发生了什么" />
        </UiField>
        <UiField label="相关实体" hint="可多选；只收当前设定集已有条目的编号（不填名字）">
          <EntityMultiSelect :entities="entities" v-model="eventForm.related" :disabled="saving" />
        </UiField>
        <UiField label="原文引文" required
                 hint="从本章正文里逐字复制一句；保存时钉到当前版本，正文后来改了会标“待复核”">
          <UiInput v-model="eventForm.quote" multiline :rows="2" data-cl="cr-event-quote" aria-label="事件原文引文"
                   placeholder="逐字粘贴本章正文里的一句" />
        </UiField>
      </div>

      <div v-else-if="tab === 'reports'" class="flex flex-col gap-3">
        <UiField label="报告小结" required>
          <UiInput v-model="reportForm.summary" multiline :rows="3" data-cl="cr-report-summary"
                   aria-label="章报告小结" placeholder="这一章之后，故事推进到哪里" />
        </UiField>
        <UiField label="遗留问题" hint="每行一条，最多 50 条；没有就留空">
          <UiInput v-model="reportForm.issues" multiline :rows="3" data-cl="cr-report-issues"
                   aria-label="章报告遗留问题" placeholder="一行一条" />
        </UiField>
        <UiField label="相关实体" hint="可多选；只收当前设定集已有条目的编号（不填名字）">
          <EntityMultiSelect :entities="entities" v-model="reportForm.related" :disabled="saving" />
        </UiField>
        <UiField label="原文引文" required
                 hint="从本章正文里逐字复制一句；保存时钉到当前版本，正文后来改了会标“待复核”">
          <UiInput v-model="reportForm.quote" multiline :rows="2" data-cl="cr-report-quote" aria-label="章报告原文引文"
                   placeholder="逐字粘贴本章正文里的一句" />
        </UiField>
      </div>

      <div v-else class="flex flex-col gap-3">
        <UiField label="变化类别" required>
          <select v-model="changeForm.kind" data-cl="cr-change-kind" aria-label="变化类别"
                  class="model-select h-[30px] w-full focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                  @change="resetChangeRefs">
            <option value="mental">人物心理状态</option>
            <option value="ownership">物品归属</option>
            <option value="relationship">人物关系状态</option>
          </select>
        </UiField>
        <div class="flex flex-wrap gap-3">
          <div class="min-w-[200px] flex-1">
            <UiField :label="changeSubjectLabel" required>
              <EntitySelect v-model="changeForm.subject_id" :entities="changeSubjectEntities"
                            :empty-label="changeSubjectEmpty" :disabled="saving"
                            data-cl="cr-change-subject" aria-label="变化主体" />
            </UiField>
          </div>
          <div v-if="changeKind === 'relationship'" class="min-w-[200px] flex-1">
            <UiField label="人物 B" required>
              <EntitySelect v-model="changeForm.object_id" :entities="characters"
                            empty-label="请选择人物" :disabled="saving"
                            data-cl="cr-change-object" aria-label="另一个人物" />
            </UiField>
          </div>
          <template v-if="changeKind === 'ownership'">
            <div class="min-w-[200px] flex-1">
              <UiField label="原归属" hint="空着表示无主 / 未知">
                <EntitySelect v-model="changeForm.from" :entities="ownerEntities"
                              empty-label="无主 / 未知" :disabled="saving || !ownerEntities.length"
                              data-cl="cr-change-from" aria-label="物品原归属" />
              </UiField>
            </div>
            <div class="min-w-[200px] flex-1">
              <UiField label="新归属" hint="空着表示无主 / 未知">
                <EntitySelect v-model="changeForm.to" :entities="ownerEntities"
                              empty-label="无主 / 未知" :disabled="saving || !ownerEntities.length"
                              data-cl="cr-change-to" aria-label="物品新归属" />
              </UiField>
            </div>
          </template>
        </div>
        <div v-if="changeKind !== 'ownership'" class="flex flex-wrap gap-3">
          <div class="min-w-[200px] flex-1">
            <UiField :label="fromLabel" required>
              <UiInput v-model="changeForm.from" data-cl="cr-change-from" :aria-label="fromLabel"
                       placeholder="之前的状态" />
            </UiField>
          </div>
          <div class="min-w-[200px] flex-1">
            <UiField :label="toLabel" required>
              <UiInput v-model="changeForm.to" data-cl="cr-change-to" :aria-label="toLabel"
                       placeholder="变成的状态" />
            </UiField>
          </div>
        </div>
        <UiField label="原文引文" required
                 hint="从本章正文里逐字复制一句；保存时钉到当前版本，正文后来改了会标“待复核”">
          <UiInput v-model="changeForm.quote" multiline :rows="2" data-cl="cr-change-quote" aria-label="状态变化原文引文"
                   placeholder="逐字粘贴本章正文里的一句" />
        </UiField>
      </div>

      <div v-if="formErr" class="meta mt-2 text-[color:var(--ink-bad)]" data-cl="cr-form-error">
        {{ formErr }}
      </div>
      <div class="mt-2 flex flex-wrap items-center gap-2">
        <UiButton variant="primary" data-cl="cr-save" :disabled="saving" @click="saveForm">
          {{ saving ? "保存中…" : "确认并保存" }}
        </UiButton>
        <UiButton :disabled="saving" @click="closeForm">取消</UiButton>
        <span class="meta">保存后只读；有误只能作废并写原因。</span>
      </div>
    </div>

    <div v-if="loadErr" class="meta text-[color:var(--ink-bad)]" data-cl="cr-load-error">{{ loadErr }}</div>
    <div v-else-if="loading && !data" class="meta">正在读取章后记录…</div>
    <template v-else-if="data">
      <div v-if="!currentRecords.length"
           class="rounded-[var(--r-sm)] border border-dashed border-[var(--border)] bg-[var(--field-inset)] px-4 py-4 meta"
           data-cl="cr-empty">
        这一章还没有{{ tabLabel }}。点“记一条”，从这一章正文里摘一句原文，记录作者确认的内容。
      </div>
      <div v-else class="flex flex-col gap-2" data-cl="cr-record-list">
        <div v-for="r in currentRecords" :key="r.id"
             class="rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field-inset)] px-3 py-2"
             data-cl="cr-record" :data-record-id="r.id" :data-record-type="tab">
          <div class="flex flex-wrap items-center gap-2">
            <b v-if="tab === 'events'" class="text-[color:var(--ink)]">{{ r.title }}</b>
            <b v-else-if="tab === 'reports'" class="text-[color:var(--ink)]">
              第 {{ r.report_version }} 版
            </b>
            <b v-else class="text-[color:var(--ink)]">{{ r.kind_label }}</b>
            <UiBadge v-if="r.needs_review" variant="warn" :title="reviewTitle(r)">待复核</UiBadge>
            <UiBadge v-if="r.is_voided" variant="bad" struck>已作废</UiBadge>
            <span class="spacer"></span>
            <UiButton v-if="!r.is_voided" variant="danger-ghost" data-cl="cr-void"
                      :disabled="loading || voidBusy" @click="openVoid(r)">作废</UiButton>
          </div>

          <template v-if="tab === 'events'">
            <div class="mt-1 whitespace-pre-wrap text-[length:var(--fs-ui)] leading-[var(--lh-body)]">
              {{ r.content }}
            </div>
            <div class="meta mt-1">相关实体：{{ relatedText(r.related_entities) }}</div>
          </template>

          <template v-else-if="tab === 'reports'">
            <div class="mt-1 whitespace-pre-wrap text-[length:var(--fs-ui)] leading-[var(--lh-body)]">
              {{ r.summary }}
            </div>
            <div v-if="r.issues && r.issues.length" class="mt-1">
              <div class="meta">遗留问题（{{ r.issues.length }}）</div>
              <ul class="mt-1 list-disc pl-5 text-[length:var(--fs-ui)] leading-[1.5]">
                <li v-for="(issue, i) in r.issues" :key="i">{{ issue }}</li>
              </ul>
            </div>
            <div class="meta mt-1">
              相关实体：{{ relatedText(r.related_entities) }} ·
              上一版：{{ r.previous_report_id || "无" }}
            </div>
          </template>

          <template v-else>
            <div class="mt-1 text-[length:var(--fs-ui)] leading-[1.5]">{{ stateText(r) }}</div>
          </template>

          <div class="meta mt-1" :title="(r.evidence && r.evidence.quote) || ''">
            原文：“{{ quoteShort(r) }}”
          </div>
        </div>
      </div>
    </template>
  </div>
</template>
