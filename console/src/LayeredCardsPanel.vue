<script setup>
/**
 * 分层状态卡（2026-12-23，第十二批接线：12-13 报告卡 5）。
 *
 * 数据源：GET /layered_cards + GET /chapter_records/entities（只读）。
 * 写动作只有作者的：规划卡（卷/篇/场景）、角色/势力分卷状态卡、章段映射——
 * 全部走 guiApi.postJSON（GUI 双因子）。后端另有数据层校验（层级、字段上限、
 * 实体编号、0–100 等），错误原样显示。
 *
 * 本面板不调模型、不生成内容、不改正文/设定/章后记录。
 */
import { computed, onMounted, ref } from "vue";
import UiButton from "./components/ui/UiButton.vue";
import UiField from "./components/ui/UiField.vue";
import UiInput from "./components/ui/UiInput.vue";
import EntityMultiSelect from "./EntityMultiSelect.vue";
import EntitySelect from "./EntitySelect.vue";
import { API } from "./apiBase.js";
import { postJSON } from "./guiApi.js";

const props = defineProps({
  chapters: { type: Array, default: () => [] },
});
const emit = defineEmits(["say"]);

const TABS = [
  { key: "planning", label: "规划卡", hint: "卷 / 篇 / 场景各自的前提、冲突、转折点、起止状态" },
  { key: "state", label: "分卷状态卡", hint: "角色或势力在这一卷的目标、状态、弧线进度" },
  { key: "scope", label: "章段映射", hint: "每一章属于哪个卷/篇/场景、有哪些参与实体" },
];
const LEVELS = [
  { key: "volume", label: "卷" },
  { key: "part", label: "篇" },
  { key: "scene", label: "场景" },
];
const STATE_FIELDS = [
  ["participation_scope", "参与程度"],
  ["current_goal", "当前目标"],
  ["start_state", "开始状态"],
  ["planned_end_state", "计划结束状态"],
  ["arc_progress", "弧线进度"],
  ["psychological_state", "心理状态"],
  ["public_state", "公开状态"],
  ["hidden_state", "隐藏状态"],
];
const PLAN_FIELDS = [
  ["premise", "前提"],
  ["major_conflict", "主要冲突"],
  ["key_turning_points", "关键转折点"],
  ["start_state", "开始状态"],
  ["end_state", "结束状态"],
  ["continuity_notes", "连续性备注"],
];

const tab = ref("planning");
const data = ref(null);
const loading = ref(false);
const loadErr = ref("");

const entities = ref([]);
const entitiesLoaded = ref(false);
const entitiesErr = ref("");

const formOpen = ref(false);
const saving = ref(false);
const formErr = ref("");
const planForm = ref(blankPlan());
const stateForm = ref(blankState());
const scopeForm = ref(blankScope());

function blankPlan() {
  return {
    level: "volume", card_id: "", volume: "", part: "",
    premise: "", major_conflict: "", key_turning_points: "",
    start_state: "", end_state: "", continuity_notes: "",
  };
}
function blankState() {
  return {
    volume: "", entity_id: "", participation_scope: "", current_goal: "",
    start_state: "", planned_end_state: "", arc_progress: 0,
    psychological_state: "", public_state: "", hidden_state: "",
  };
}
function blankScope() {
  return { chapter: 1, volume: "", part: "", scene: "", participants: [] };
}

function errText(e) {
  return e && e.message ? e.message : String(e);
}

const planning = computed(() => (data.value && data.value.planning) || {
  volume: {}, part: {}, scene: {},
});
const planningVolume = computed(() => planning.value.volume || {});
const planningPart = computed(() => planning.value.part || {});
const planningScene = computed(() => planning.value.scene || {});
const stateVolumes = computed(() => ((data.value && data.value.entity_states) || {}).volume || {});
const scopes = computed(() => (data.value && data.value.chapter_scopes) || {});
const exists = computed(() => !!(data.value && data.value.exists));

const planCount = computed(() =>
  Object.keys(planningVolume.value).length
  + Object.keys(planningPart.value).length
  + Object.keys(planningScene.value).length);
const stateCount = computed(() =>
  Object.values(stateVolumes.value).reduce(
    (n, cards) => n + (cards && typeof cards === "object" ? Object.keys(cards).length : 0), 0));
const scopeCount = computed(() => Object.keys(scopes.value).length);

const volumeIds = computed(() => Object.keys(planningVolume.value));
const partIdsByVolume = computed(() => {
  const out = {};
  for (const vol of volumeIds.value) out[vol] = [];
  for (const [pid, c] of Object.entries(planningPart.value)) {
    const vol = c && c.volume;
    if (vol && out[vol]) out[vol].push(pid);
  }
  return out;
});
const sceneIdsByPart = computed(() => {
  const out = {};
  for (const [sid, c] of Object.entries(planningScene.value)) {
    const key = (c && c.volume ? c.volume : "") + "/" + (c && c.part ? c.part : "");
    if (!out[key]) out[key] = [];
    out[key].push(sid);
  }
  return out;
});
const planParentParts = computed(() =>
  (partIdsByVolume.value[planForm.value.volume] || []));
const planParentScenes = computed(() =>
  (sceneIdsByPart.value[(planForm.value.volume || "") + "/" + (planForm.value.part || "")] || []));
const planIsVolume = computed(() => planForm.value.level === "volume");
const planNeedsPart = computed(() => planForm.value.level === "scene");

const stateEntities = computed(() =>
  entities.value.filter((e) => e.kind === "character" || e.kind === "faction"));
const participantEntities = computed(() =>
  entities.value.filter((e) => ["character", "location", "faction", "item", "concept"].includes(e.kind)));
const entityById = computed(() => {
  const m = {};
  for (const e of entities.value) m[e.id] = e;
  return m;
});

function entityLabel(id) {
  const e = entityById.value[id];
  return e ? e.kind_label + " · " + e.name : (id || "—");
}
function entityName(id) {
  const e = entityById.value[id];
  return e ? e.name : (id || "—");
}
function participantsText(ids) {
  const arr = (ids || []).map(entityLabel);
  return arr.length ? arr.join("、") : "（未设参与实体）";
}
function cardParentText(c) {
  const bits = [];
  if (c && c.volume) bits.push("卷 " + c.volume);
  if (c && c.part) bits.push("篇 " + c.part);
  return bits.length ? "（" + bits.join("，") + "）" : "";
}
function planText(c) {
  const val = c && c.key_turning_points;
  return Array.isArray(val) ? val.join("；") : (val || "");
}
function scopeChapters() {
  return Object.keys(scopes.value).map((x) => Number(x)).filter((n) => Number.isInteger(n))
    .sort((a, b) => a - b);
}
function chapterOptions() {
  const out = scopeChapters();
  const fromList = (props.chapters || []).map((c) => Number(c && c.n))
    .filter((n) => Number.isInteger(n) && n > 0);
  for (const n of fromList) if (!out.includes(n)) out.push(n);
  if (!out.length) out.push(1);
  return out.sort((a, b) => a - b);
}

async function load() {
  loading.value = true;
  errReset();
  try {
    const r = await fetch(API + "/layered_cards");
    const d = await r.json().catch(() => ({}));
    if (r.status !== 200 || !d.ok) {
      loadErr.value = d.error || ("读不到分层状态卡（HTTP " + r.status + "）");
      data.value = null;
      return;
    }
    data.value = d;
  } catch (e) {
    loadErr.value = "读不到分层状态卡：" + errText(e);
  } finally {
    loading.value = false;
  }
}

async function loadEntities() {
  try {
    const r = await fetch(API + "/chapter_records/entities");
    const d = await r.json().catch(() => ({}));
    if (r.status !== 200 || !d.ok) {
      entitiesErr.value = d.error || ("读不到实体编号（HTTP " + r.status + "）");
      return;
    }
    entities.value = Array.isArray(d.entities) ? d.entities : [];
    entitiesLoaded.value = true;
  } catch (e) {
    entitiesErr.value = "读不到实体编号：" + errText(e);
  }
}

function errReset() {
  loadErr.value = "";
  formErr.value = "";
}

function switchTab(key) {
  if (tab.value === key) return;
  tab.value = key;
  formOpen.value = false;
  formErr.value = "";
}

function closeForm() {
  if (saving.value) return;
  formOpen.value = false;
  formErr.value = "";
}

function onPlanLevelChange() {
  if (planIsVolume.value) {
    planForm.value.volume = "";
    planForm.value.part = "";
  } else if (planForm.value.level === "part") {
    planForm.value.part = "";
  }
}
function onPlanVolumeChange() {
  if (planForm.value.level === "scene") planForm.value.part = "";
}
function onScopeVolumeChange() {
  scopeForm.value.part = "";
  scopeForm.value.scene = "";
}
function onScopePartChange() {
  scopeForm.value.scene = "";
}

function openPlanForm(level, cardId, card) {
  const c = card || {};
  planForm.value = {
    level: level || "volume",
    card_id: cardId || "",
    volume: c.volume || "",
    part: c.part || "",
    premise: c.premise || "",
    major_conflict: c.major_conflict || "",
    key_turning_points: Array.isArray(c.key_turning_points)
      ? c.key_turning_points.join("\n") : "",
    start_state: c.start_state || "",
    end_state: c.end_state || "",
    continuity_notes: c.continuity_notes || "",
  };
  formErr.value = "";
  formOpen.value = true;
}
function editPlan(level, cardId, card) {
  switchTab("planning");
  openPlanForm(level, cardId, card);
}

function openStateForm(volume, eid, card) {
  const c = card || {};
  stateForm.value = {
    volume: volume || "",
    entity_id: eid || "",
    participation_scope: c.participation_scope || "",
    current_goal: c.current_goal || "",
    start_state: c.start_state || "",
    planned_end_state: c.planned_end_state || "",
    arc_progress: c.arc_progress == null ? 0 : c.arc_progress,
    psychological_state: c.psychological_state || "",
    public_state: c.public_state || "",
    hidden_state: c.hidden_state || "",
  };
  formErr.value = "";
  formOpen.value = true;
}
function editState(vol, eid, card) {
  switchTab("state");
  openStateForm(vol, eid, card);
}

function openScopeForm(chapter, entry) {
  const e = entry || {};
  scopeForm.value = {
    chapter: chapter == null ? (chapterOptions()[0] || 1) : Number(chapter),
    volume: e.volume || "",
    part: e.part || "",
    scene: e.scene || "",
    participants: Array.isArray(e.participants) ? [...e.participants] : [],
  };
  formErr.value = "";
  formOpen.value = true;
}
function editScope(chapter, entry) {
  switchTab("scope");
  openScopeForm(chapter, entry);
}

function planPayload() {
  return {
    level: planForm.value.level,
    card_id: planForm.value.card_id.trim(),
    volume: planForm.value.volume || undefined,
    part: planForm.value.part || undefined,
    premise: planForm.value.premise,
    major_conflict: planForm.value.major_conflict,
    key_turning_points: String(planForm.value.key_turning_points || "")
      .split(/\r?\n/).map((s) => s.trim()).filter((s) => s.length > 0),
    start_state: planForm.value.start_state,
    end_state: planForm.value.end_state,
    continuity_notes: planIsVolume.value ? undefined : planForm.value.continuity_notes,
  };
}
function statePayload() {
  return {
    volume: stateForm.value.volume.trim(),
    entity_id: stateForm.value.entity_id,
    participation_scope: stateForm.value.participation_scope,
    current_goal: stateForm.value.current_goal,
    start_state: stateForm.value.start_state,
    planned_end_state: stateForm.value.planned_end_state,
    arc_progress: stateForm.value.arc_progress,
    psychological_state: stateForm.value.psychological_state,
    public_state: stateForm.value.public_state,
    hidden_state: stateForm.value.hidden_state,
  };
}
function scopePayload() {
  return {
    chapter: scopeForm.value.chapter,
    volume: scopeForm.value.volume.trim(),
    part: scopeForm.value.part.trim(),
    scene: scopeForm.value.scene.trim(),
    participants: scopeForm.value.participants,
  };
}

async function savePlan() {
  if (saving.value) return;
  const p = planPayload();
  if (!p.card_id) {
    formErr.value = "请填规划卡编号（如 v1 / p1 / s1）";
    return;
  }
  if (!planIsVolume.value && !p.volume) {
    formErr.value = "篇卡和场景卡必须写所属卷（先在卷规划卡里建好）";
    return;
  }
  if (planNeedsPart.value && !p.part) {
    formErr.value = "场景卡必须写所属篇（先在篇规划卡里建好）";
    return;
  }
  saving.value = true;
  formErr.value = "";
  try {
    const res = await postJSON("/layered_cards/planning", p);
    emit("say", res.message || "已保存规划卡");
    formOpen.value = false;
    await load();
  } catch (e) {
    formErr.value = errText(e);
  } finally {
    saving.value = false;
  }
}

async function saveState() {
  if (saving.value) return;
  const p = statePayload();
  if (!p.volume) {
    formErr.value = "请填卷编号（如 v1）";
    return;
  }
  if (!p.entity_id) {
    formErr.value = "请选择角色或势力";
    return;
  }
  saving.value = true;
  formErr.value = "";
  try {
    const res = await postJSON("/layered_cards/entity_state", p);
    emit("say", res.message || "已保存分卷状态卡");
    formOpen.value = false;
    await load();
  } catch (e) {
    formErr.value = errText(e);
  } finally {
    saving.value = false;
  }
}

async function saveScope() {
  if (saving.value) return;
  const p = scopePayload();
  if (!Number.isInteger(p.chapter) || p.chapter <= 0) {
    formErr.value = "章号必须是从 1 开始的整数";
    return;
  }
  if (!p.volume) {
    formErr.value = "请填卷编号（先在卷规划卡里建好）";
    return;
  }
  saving.value = true;
  formErr.value = "";
  try {
    const res = await postJSON("/layered_cards/chapter_scope", p);
    emit("say", res.message || "已设置章段映射");
    formOpen.value = false;
    await load();
  } catch (e) {
    formErr.value = errText(e);
  } finally {
    saving.value = false;
  }
}

onMounted(() => {
  load();
  loadEntities();
});
defineExpose({ load, reloadEntities: loadEntities });
</script>

<template>
  <div class="sep-dashed" data-cl="layered-cards">
    <div class="mb-2 flex flex-wrap items-center gap-2">
      <b class="text-[color:var(--ink)]">分层状态卡</b>
      <span class="meta" data-cl="lc-summary">
        规划卡 {{ planCount }} 张（卷 {{ volumeIds.length }} / 篇 {{ Object.keys(planningPart).length }} /
        场景 {{ Object.keys(planningScene).length }}）· 状态卡 {{ stateCount }} 张 · 章段 {{ scopeCount }} 章
      </span>
      <span class="spacer"></span>
      <UiButton :disabled="loading || saving" data-cl="lc-refresh" @click="load">
        {{ loading ? "刷新中…" : "刷新" }}
      </UiButton>
    </div>
    <div class="meta mb-2">
      写每一卷/篇/场景要写什么，以及角色/势力在这一卷的状态；写作上下文只送这里填的白名单字段，
      章段映射决定每一章用哪一段的规划卡与哪些参与实体。
    </div>

    <div v-if="loadErr" class="meta mb-2 text-[color:var(--ink-bad)]" data-cl="lc-error">{{ loadErr }}</div>
    <div v-if="entitiesErr" class="meta mb-2 text-[color:var(--ink-bad)]" data-cl="lc-entities-error">
      {{ entitiesErr }}
    </div>

    <div class="mb-3 flex flex-wrap items-center gap-2">
      <UiButton v-for="t in TABS" :key="t.key"
                :variant="tab === t.key ? 'on' : 'default'"
                :aria-pressed="tab === t.key" :data-cl="'lc-tab-' + t.key"
                @click="switchTab(t.key)">
        {{ t.label }}<span v-if="data" class="ml-1 opacity-70">{{
          t.key === "planning" ? planCount
            : (t.key === "state" ? stateCount : scopeCount) }}</span>
      </UiButton>
      <span class="spacer"></span>
      <UiButton variant="primary" data-cl="lc-new" :disabled="saving"
                @click="formOpen ? closeForm() : (tab === 'planning' ? openPlanForm('volume') : (tab === 'state' ? openStateForm() : openScopeForm()))">
        {{ formOpen ? "收起表单" : (tab === "planning" ? "记一张规划卡" : (tab === "state" ? "记一张状态卡" : "设一个章段")) }}
      </UiButton>
    </div>
    <div class="meta mb-2" data-cl="lc-tab-hint">
      {{ (TABS.find((t) => t.key === tab) || {}).hint }}
    </div>

    <!-- 表单（只做作者确认后的保存；没有生成/推荐按钮） -->
    <div v-if="formOpen"
         class="mb-3 rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field-inset)] px-3 py-2"
         data-cl="lc-form">
      <template v-if="tab === 'planning'">
        <div class="meta mb-2">规划卡 · 层级与编号必填；未传字段沿用旧值，新建留空。</div>
        <div class="flex flex-wrap gap-3">
          <div class="min-w-[160px] flex-1">
            <UiField label="层级" required>
              <select v-model="planForm.level" data-cl="lc-plan-level" aria-label="规划卡层级"
                      @change="onPlanLevelChange"
                      class="model-select h-[30px] w-full focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]">
                <option v-for="lv in LEVELS" :key="lv.key" :value="lv.key">{{ lv.label }}</option>
              </select>
            </UiField>
          </div>
          <div class="min-w-[200px] flex-1">
            <UiField label="卡编号" required hint="如 v1 / p1 / s1">
              <UiInput v-model="planForm.card_id" data-cl="lc-plan-id" aria-label="规划卡编号"
                       placeholder="v1 / p1 / s1" />
            </UiField>
          </div>
          <div v-if="!planIsVolume" class="min-w-[160px] flex-1">
            <UiField label="所属卷" required>
              <select v-model="planForm.volume" data-cl="lc-plan-volume" aria-label="所属卷"
                      @change="onPlanVolumeChange"
                      class="model-select h-[30px] w-full focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]">
                <option value="">请选择卷</option>
                <option v-for="v in volumeIds" :key="v" :value="v">{{ v }}</option>
              </select>
            </UiField>
          </div>
          <div v-if="planNeedsPart" class="min-w-[160px] flex-1">
            <UiField label="所属篇" required>
              <select v-model="planForm.part" data-cl="lc-plan-part" aria-label="所属篇"
                      :disabled="!planParentParts.length"
                      class="model-select h-[30px] w-full focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]">
                <option value="">{{ planParentParts.length ? "请选择篇" : "还没有篇规划卡" }}</option>
                <option v-for="p in planParentParts" :key="p" :value="p">{{ p }}</option>
              </select>
            </UiField>
          </div>
        </div>
        <div class="mt-3 flex flex-col gap-3">
          <UiField label="前提" hint="1000 字以内">
            <UiInput v-model="planForm.premise" multiline :rows="2" data-cl="lc-plan-premise"
                     aria-label="规划卡前提" placeholder="这一卷/篇/场景一句话前提" />
          </UiField>
          <UiField label="主要冲突" hint="2000 字以内">
            <UiInput v-model="planForm.major_conflict" multiline :rows="2" data-cl="lc-plan-conflict"
                     aria-label="规划卡主要冲突" placeholder="这一段的主要冲突" />
          </UiField>
          <UiField label="关键转折点" hint="一行一条，最多 20 条">
            <UiInput v-model="planForm.key_turning_points" multiline :rows="3" data-cl="lc-plan-points"
                     aria-label="关键转折点" placeholder="一行一条" />
          </UiField>
          <div class="flex flex-wrap gap-3">
            <div class="min-w-[220px] flex-1">
              <UiField label="开始状态" hint="2000 字以内">
                <UiInput v-model="planForm.start_state" multiline :rows="2" data-cl="lc-plan-start"
                         aria-label="开始状态" placeholder="开始时是什么状态" />
              </UiField>
            </div>
            <div class="min-w-[220px] flex-1">
              <UiField label="结束状态" hint="2000 字以内">
                <UiInput v-model="planForm.end_state" multiline :rows="2" data-cl="lc-plan-end"
                         aria-label="结束状态" placeholder="结束时变成什么状态" />
              </UiField>
            </div>
          </div>
          <UiField v-if="!planIsVolume" label="连续性备注" hint="只有篇卡和场景卡有">
            <UiInput v-model="planForm.continuity_notes" multiline :rows="2" data-cl="lc-plan-continuity"
                     aria-label="连续性备注" placeholder="衔接下一段要注意什么" />
          </UiField>
        </div>
        <div v-if="formErr" class="meta mt-2 text-[color:var(--ink-bad)]" data-cl="lc-form-error">{{ formErr }}</div>
        <div class="mt-2 flex flex-wrap items-center gap-2">
          <UiButton variant="primary" data-cl="lc-save" :disabled="saving" @click="savePlan">
            {{ saving ? "保存中…" : "确认并保存" }}
          </UiButton>
          <UiButton :disabled="saving" @click="closeForm">取消</UiButton>
          <span class="meta">保存后进写作上下文白名单（当前段/参与实体由章段映射决定）。</span>
        </div>
      </template>

      <template v-else-if="tab === 'state'">
        <div class="meta mb-2" v-if="entitiesLoaded && !stateEntities.length">
          读不到可建状态卡的角色/势力：当前设定集里没有可关联的条目（先去“设定”页补条目）。
        </div>
        <div class="flex flex-wrap gap-3">
          <div class="min-w-[180px] flex-1">
            <UiField label="卷编号" required hint="如 v1">
              <UiInput v-model="stateForm.volume" data-cl="lc-state-volume" aria-label="卷编号"
                       list="lc-volume-options" placeholder="v1" />
            </UiField>
          </div>
          <div class="min-w-[220px] flex-1">
            <UiField label="角色或势力" required>
              <EntitySelect v-model="stateForm.entity_id" :entities="stateEntities"
                            empty-label="请选择角色或势力" :disabled="saving || !stateEntities.length"
                            data-cl="lc-state-entity" aria-label="状态卡实体" />
            </UiField>
          </div>
        </div>
        <div class="mt-3 flex flex-col gap-3">
          <div class="flex flex-wrap gap-3">
            <div class="min-w-[220px] flex-1">
              <UiField label="参与程度">
                <UiInput v-model="stateForm.participation_scope" data-cl="lc-state-scope"
                         aria-label="参与程度" placeholder="本卷参与程度" />
              </UiField>
            </div>
            <div class="min-w-[220px] flex-1">
              <UiField label="当前目标" hint="1000 字以内">
                <UiInput v-model="stateForm.current_goal" data-cl="lc-state-goal"
                         aria-label="当前目标" placeholder="这一卷想做什么" />
              </UiField>
            </div>
          </div>
          <div class="flex flex-wrap gap-3">
            <div class="min-w-[220px] flex-1">
              <UiField label="开始状态" hint="2000 字以内">
                <UiInput v-model="stateForm.start_state" multiline :rows="2" data-cl="lc-state-start"
                         aria-label="状态卡开始状态" placeholder="本卷开始时" />
              </UiField>
            </div>
            <div class="min-w-[220px] flex-1">
              <UiField label="计划结束状态" hint="2000 字以内">
                <UiInput v-model="stateForm.planned_end_state" multiline :rows="2"
                         data-cl="lc-state-planned-end" aria-label="计划结束状态" placeholder="本卷结束时计划" />
              </UiField>
            </div>
          </div>
          <div class="flex flex-wrap gap-3">
            <div class="min-w-[160px] flex-1">
              <UiField label="弧线进度" hint="0–100 的整数">
                <UiInput v-model.number="stateForm.arc_progress" type="number" min="0" max="100"
                         data-cl="lc-state-arc" aria-label="弧线进度" />
              </UiField>
            </div>
            <div class="min-w-[220px] flex-1">
              <UiField label="心理状态" hint="1000 字以内">
                <UiInput v-model="stateForm.psychological_state" data-cl="lc-state-psych"
                         aria-label="心理状态" placeholder="心理状态" />
              </UiField>
            </div>
          </div>
          <div class="flex flex-wrap gap-3">
            <div class="min-w-[220px] flex-1">
              <UiField label="公开状态" hint="1000 字以内">
                <UiInput v-model="stateForm.public_state" data-cl="lc-state-public"
                         aria-label="公开状态" placeholder="别人看到的身份/状态" />
              </UiField>
            </div>
            <div class="min-w-[220px] flex-1">
              <UiField label="隐藏状态" hint="1000 字以内">
                <UiInput v-model="stateForm.hidden_state" data-cl="lc-state-hidden"
                         aria-label="隐藏状态" placeholder="只有自己知道的" />
              </UiField>
            </div>
          </div>
        </div>
        <div v-if="formErr" class="meta mt-2 text-[color:var(--ink-bad)]" data-cl="lc-form-error">{{ formErr }}</div>
        <div class="mt-2 flex flex-wrap items-center gap-2">
          <UiButton variant="primary" data-cl="lc-save" :disabled="saving" @click="saveState">
            {{ saving ? "保存中…" : "确认并保存" }}
          </UiButton>
          <UiButton :disabled="saving" @click="closeForm">取消</UiButton>
          <span class="meta">只有角色和势力有分卷状态卡；地点/物品/概念没有。</span>
        </div>
      </template>

      <template v-else>
        <div class="meta mb-2" v-if="entitiesLoaded && !participantEntities.length">
          读不到参与实体：当前设定集里没有可关联的条目（先去“设定”页补条目）。
        </div>
        <div class="flex flex-wrap gap-3">
          <div class="min-w-[120px] w-[140px]">
            <UiField label="章号" required>
              <UiInput v-model.number="scopeForm.chapter" type="number" min="1"
                       data-cl="lc-scope-chapter" aria-label="章号" />
            </UiField>
          </div>
          <div class="min-w-[160px] flex-1">
            <UiField label="卷编号" required>
              <UiInput v-model="scopeForm.volume" data-cl="lc-scope-volume" aria-label="章段卷编号"
                       @change="onScopeVolumeChange"
                       list="lc-volume-options" placeholder="v1" />
            </UiField>
          </div>
          <div class="min-w-[160px] flex-1">
            <UiField label="篇编号" hint="没有可留空">
              <UiInput v-model="scopeForm.part" data-cl="lc-scope-part" aria-label="章段篇编号"
                       @change="onScopePartChange"
                       list="lc-part-options" placeholder="p1" />
            </UiField>
          </div>
          <div class="min-w-[160px] flex-1">
            <UiField label="场景编号" hint="没有可留空">
              <UiInput v-model="scopeForm.scene" data-cl="lc-scope-scene" aria-label="章段场景编号"
                       list="lc-scene-options" placeholder="s1" />
            </UiField>
          </div>
        </div>
        <div class="mt-3">
          <UiField label="参与实体" hint="可多选；只收实体编号（角色/地点/势力/物品/概念；不填名字）">
            <EntityMultiSelect :entities="participantEntities" v-model="scopeForm.participants"
                               :disabled="saving" />
          </UiField>
        </div>
        <div v-if="formErr" class="meta mt-2 text-[color:var(--ink-bad)]" data-cl="lc-form-error">{{ formErr }}</div>
        <div class="mt-2 flex flex-wrap items-center gap-2">
          <UiButton variant="primary" data-cl="lc-save" :disabled="saving" @click="saveScope">
            {{ saving ? "保存中…" : "确认并保存" }}
          </UiButton>
          <UiButton :disabled="saving" @click="closeForm">取消</UiButton>
          <span class="meta">章段映射决定写作时用哪一段的规划卡与哪些参与实体。</span>
        </div>
      </template>
    </div>

    <!-- 空态：整个文件还没有卡 -->
    <div v-if="data && !exists && tab === 'planning' && !formOpen"
         class="rounded-[var(--r-sm)] border border-dashed border-[var(--border)] bg-[var(--field-inset)] px-4 py-3 meta"
         data-cl="lc-empty">
      还没有分层状态卡。先点“记一张规划卡”建一张卷规划卡，再建它下面的篇/场景卡；
      然后给角色/势力建分卷状态卡，最后给要写的章设章段映射。
    </div>

    <!-- 规划卡列表 -->
    <div v-if="tab === 'planning'" class="flex flex-col gap-3" data-cl="lc-planning-list">
      <template v-for="lv in LEVELS" :key="lv.key">
        <div v-if="Object.keys(planning[lv.key]).length" :data-cl="'lc-plan-group-' + lv.key">
          <div class="meta mb-1">{{ lv.label }}规划卡（{{ Object.keys(planning[lv.key]).length }}）</div>
          <div class="flex flex-col gap-2">
            <div v-for="(c, cid) in planning[lv.key]" :key="lv.key + ':' + cid"
                 class="rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field-inset)] px-3 py-2"
                 data-cl="lc-plan-card" :data-level="lv.key" :data-card-id="cid">
              <div class="flex flex-wrap items-center gap-2">
                <b class="text-[color:var(--ink)]">{{ cid }}</b>
                <span class="meta">{{ lv.label }}{{ cardParentText(c) }}</span>
                <span class="spacer"></span>
                <UiButton data-cl="lc-plan-edit" :disabled="saving"
                          @click="editPlan(lv.key, cid, c)">编辑</UiButton>
              </div>
              <template v-for="f in PLAN_FIELDS" :key="f[0]">
                <div v-if="(f[0] !== 'continuity_notes' || lv.key !== 'volume')
                          && (f[0] === 'key_turning_points' ? planText(c) : (c && c[f[0]]))"
                     class="meta mt-1">
                  <span v-if="f[0] === 'key_turning_points'">{{ f[1] }}：{{ planText(c) }}</span>
                  <span v-else>{{ f[1] }}：{{ c[f[0]] }}</span>
                </div>
              </template>
            </div>
          </div>
        </div>
      </template>
      <div v-if="data && exists && !planCount && !formOpen" data-cl="lc-plan-empty"
           class="rounded-[var(--r-sm)] border border-dashed border-[var(--border)] bg-[var(--field-inset)] px-4 py-3 meta">
        还没有规划卡。先建一张卷规划卡，再建篇/场景卡。
      </div>
    </div>

    <!-- 分卷状态卡列表 -->
    <div v-if="tab === 'state'" class="flex flex-col gap-3" data-cl="lc-state-list">
      <template v-for="(cards, vol) in stateVolumes" :key="'vol:' + vol">
        <div v-if="cards && Object.keys(cards).length" :data-cl="'lc-state-group-' + vol">
          <div class="meta mb-1">卷 {{ vol }} 的状态卡（{{ Object.keys(cards).length }}）</div>
          <div class="flex flex-col gap-2">
            <div v-for="(c, eid) in cards" :key="vol + ':' + eid"
                 class="rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field-inset)] px-3 py-2"
                 data-cl="lc-state-card" :data-volume="vol" :data-entity-id="eid">
              <div class="flex flex-wrap items-center gap-2">
                <b class="text-[color:var(--ink)]">{{ entityName(eid) }}</b>
                <span class="meta">{{ eid }} · 卷 {{ vol }}</span>
                <span class="spacer"></span>
                <UiButton data-cl="lc-state-edit" :disabled="saving"
                          @click="editState(vol, eid, c)">编辑</UiButton>
              </div>
              <template v-for="f in STATE_FIELDS" :key="f[0]">
                <div v-if="f[0] === 'arc_progress' || (c && c[f[0]])" class="meta mt-1">
                  <span v-if="f[0] === 'arc_progress'">{{ f[1] }}：{{ c.arc_progress == null ? 0 : c.arc_progress }}%</span>
                  <span v-else>{{ f[1] }}：{{ c[f[0]] }}</span>
                </div>
              </template>
            </div>
          </div>
        </div>
      </template>
      <div v-if="data && !stateCount && !formOpen" data-cl="lc-state-empty"
           class="rounded-[var(--r-sm)] border border-dashed border-[var(--border)] bg-[var(--field-inset)] px-4 py-3 meta">
        还没有分卷状态卡。给角色或势力建一张，写清这一卷的目标、起止状态与弧线进度。
      </div>
    </div>

    <!-- 章段映射列表 -->
    <div v-if="tab === 'scope'" class="flex flex-col gap-2" data-cl="lc-scope-list">
      <div v-for="n in scopeChapters()" :key="'scope:' + n"
           class="rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field-inset)] px-3 py-2"
           data-cl="lc-scope-card" :data-chapter="n">
        <div class="flex flex-wrap items-center gap-2">
          <b class="text-[color:var(--ink)]">第 {{ n }} 章</b>
          <span class="meta">
            卷 {{ scopes[String(n)].volume || "—" }}
            <template v-if="scopes[String(n)].part"> / 篇 {{ scopes[String(n)].part }}</template>
            <template v-if="scopes[String(n)].scene"> / 场景 {{ scopes[String(n)].scene }}</template>
          </span>
          <span class="spacer"></span>
          <UiButton data-cl="lc-scope-edit" :disabled="saving"
                    @click="editScope(n, scopes[String(n)])">编辑</UiButton>
        </div>
        <div class="meta mt-1">参与实体：{{ participantsText(scopes[String(n)].participants) }}</div>
      </div>
      <div v-if="data && !scopeCount && !formOpen" data-cl="lc-scope-empty"
           class="rounded-[var(--r-sm)] border border-dashed border-[var(--border)] bg-[var(--field-inset)] px-4 py-3 meta">
        还没有设置章段映射。至少给要写的章设卷与参与实体，写作上下文才知道用哪一段。
      </div>
    </div>

    <datalist id="lc-volume-options">
      <option v-for="v in volumeIds" :key="'dv:' + v" :value="v" />
    </datalist>
    <datalist id="lc-part-options">
      <option v-for="p in Object.keys(planningPart)" :key="'dp:' + p" :value="p" />
    </datalist>
    <datalist id="lc-scene-options">
      <option v-for="s in Object.keys(planningScene)" :key="'ds:' + s" :value="s" />
    </datalist>
  </div>
</template>
