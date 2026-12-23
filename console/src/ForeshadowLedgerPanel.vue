<script setup>
/**
 * 伏笔账本（2026-12-23，12-13 报告卡 2 的界面接线）。
 *
 * 数据源：GET /foreshadow/ledger；写请求全部走 guiApi.postJSON（GUI 双因子）。
 * 只做作者入口：新建伏笔 / 状态切换 / 埋设与收回证据锚定 / 证据作废（必填原因）/
 * 范围已写完标记（决定超期清单）。不调模型、不改正文、不改设定、没有删除记录入口。
 * 证据锚定与状态路线由后端 `utils/foreshadow_ledger.py` 判；界面只展示与提交。
 */
import { computed, onMounted, ref } from "vue";
import UiBadge from "./components/ui/UiBadge.vue";
import UiButton from "./components/ui/UiButton.vue";
import { API } from "./apiBase.js";
import { postJSON } from "./guiApi.js";

const emit = defineEmits(["say"]);

const data = ref(null);
const loading = ref(false);
const loadErr = ref("");

const summary = computed(() => (data.value && data.value.summary) || {});
const records = computed(() => (data.value && data.value.records) || []);
const overdue = computed(() => (data.value && data.value.overdue) || []);
const writtenScopes = computed(() => (data.value && data.value.written_scopes) || []);

const STATUS_LABEL = {
  planned: "已计划",
  planted: "已埋设",
  resolved: "已收回",
  abandoned: "已放弃",
};
const STATUS_VARIANT = {
  planned: "neutral",
  planted: "accent",
  resolved: "ok",
  abandoned: "neutral",
};
const ALLOWED = {
  planned: ["planted", "abandoned"],
  planted: ["resolved", "abandoned", "planned"],
  resolved: ["abandoned", "planted"],
  abandoned: ["planned", "planted"],
};
const SCOPES = [
  { key: "volume", label: "卷" },
  { key: "part", label: "篇" },
  { key: "scene", label: "场景" },
];
const SCOPE_LABEL = { volume: "卷", part: "篇", scene: "场景" };

function scopeLabel(s) {
  return SCOPE_LABEL[s] || s || "—";
}
function posText(p) {
  if (!p || !p.scope) return "未定";
  return scopeLabel(p.scope) + " " + (p.id || "（未填）");
}
function chapterNo(anchor) {
  const id = String((anchor && anchor.chapter_id) || "");
  const m = id.match(/^ch(\d+)$/);
  return m ? String(Number(m[1])) : id || "?";
}
function hasAnchor(rec, kind) {
  return !!(rec && rec[kind + "_evidence"]);
}
function isVoided(rec, kind) {
  return !!(rec && rec[kind + "_evidence_void"]);
}
function needsReview(rec, kind) {
  return !!(rec && rec[kind + "_needs_review"]);
}
function evBadge(rec, kind) {
  if (needsReview(rec, kind)) {
    const r = (rec[kind + "_evidence_review"] || {}).reason || "正文改过，旧引文需要复核";
    return { variant: "warn", text: "待复核", title: r };
  }
  if (isVoided(rec, kind)) {
    const v = rec[kind + "_evidence_void"] || {};
    return {
      variant: "neutral", text: "已作废", struck: true,
      title: "已作废（原因：" + (v.reason || "—") + "）；原引文与记录原样保留",
    };
  }
  if (hasAnchor(rec, kind)) {
    return { variant: "ok", text: "已记下", title: "引文已记下并固定到当时的章节版本，不可修改" };
  }
  return { variant: "neutral", text: "未记证据", title: "还没有证据；没有证据不能标为已埋设/已收回" };
}
function nextStatuses(rec) {
  return ALLOWED[rec.status] || [];
}
function statusActionLabel(to) {
  return "标为" + STATUS_LABEL[to];
}

async function load() {
  loading.value = true;
  loadErr.value = "";
  try {
    const r = await fetch(API + "/foreshadow/ledger");
    const d = await r.json().catch(() => ({}));
    if (r.status === 200 && d.ok) {
      data.value = d;
    } else {
      data.value = null;
      loadErr.value = d.error || ("读取失败：HTTP " + r.status);
    }
  } catch (e) {
    loadErr.value = String(e);
  } finally {
    loading.value = false;
  }
}

async function post(path, body) {
  const r = await fetch(API + path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Mofang-Source": "gui" },
    body: JSON.stringify(body),
  });
  return { status: r.status, data: await r.json().catch(() => ({})) };
}

// ---------------------------------------------------------------- 新建
function blankCreate() {
  return {
    title: "", content: "", target_effect: "",
    planting_scope: "volume", planting_id: "",
    resolution_scope: "volume", resolution_id: "",
  };
}
const showCreate = ref(false);
const createBusy = ref(false);
const createErr = ref("");
const createForm = ref(blankCreate());

function openCreate() {
  createForm.value = blankCreate();
  createErr.value = "";
  showCreate.value = true;
}
function cancelCreate() {
  if (createBusy.value) return;
  showCreate.value = false;
  createErr.value = "";
}
async function submitCreate() {
  if (createBusy.value) return;
  const f = createForm.value;
  createErr.value = "";
  if (!String(f.title || "").trim()) {
    createErr.value = "标题不能为空。";
    return;
  }
  if (!String(f.content || "").trim()) {
    createErr.value = "内容不能为空。";
    return;
  }
  if (!String(f.planting_id || "").trim() || !String(f.resolution_id || "").trim()) {
    createErr.value = "计划埋设位置与计划收回位置都要填编号（卷/篇/场景的编号或名称）。";
    return;
  }
  createBusy.value = true;
  try {
    const d = await postJSON("/foreshadow/ledger/create", {
      title: f.title,
      content: f.content,
      target_effect: f.target_effect,
      planting_position: { scope: f.planting_scope, id: String(f.planting_id).trim() },
      resolution_position: { scope: f.resolution_scope, id: String(f.resolution_id).trim() },
    });
    emit("say", d.message || "已新建伏笔（已计划）");
    showCreate.value = false;
    await load();
  } catch (e) {
    createErr.value = e && e.message ? e.message : String(e);
  } finally {
    createBusy.value = false;
  }
}

// ---------------------------------------------------------------- 证据
const evForm = ref(null);
const evBusy = ref(false);
const evErr = ref("");

function openEvidence(rec, kind) {
  evErr.value = "";
  evForm.value = {
    id: rec.id,
    kind,
    title: rec.title,
    chapter: "",
    quote: "",
  };
}
function cancelEvidence() {
  if (evBusy.value) return;
  evForm.value = null;
  evErr.value = "";
}
async function submitEvidence() {
  if (!evForm.value || evBusy.value) return;
  const f = evForm.value;
  evErr.value = "";
  const ch = String(f.chapter || "").trim();
  if (!/^\d+$/.test(ch) || Number(ch) <= 0) {
    evErr.value = "章号必须是从 1 开始的整数。";
    return;
  }
  if (!String(f.quote || "").trim()) {
    evErr.value = "引文不能为空（空着就保持未记证据，不冒充已核对）。";
    return;
  }
  evBusy.value = true;
  try {
    const d = await postJSON("/foreshadow/ledger/evidence", {
      id: f.id,
      kind: f.kind,
      chapter: Number(ch),
      quote: f.quote,
    });
    emit("say", d.message || "已记下证据");
    evForm.value = null;
    await load();
  } catch (e) {
    evErr.value = e && e.message ? e.message : String(e);
  } finally {
    evBusy.value = false;
  }
}

// ---------------------------------------------------------------- 作废证据
const voidForm = ref(null);
const voidReason = ref("");
const voidBusy = ref(false);
const voidErr = ref("");

function openVoid(rec, kind) {
  voidErr.value = "";
  voidReason.value = "";
  voidForm.value = { id: rec.id, kind, title: rec.title };
}
function cancelVoid() {
  if (voidBusy.value) return;
  voidForm.value = null;
  voidReason.value = "";
  voidErr.value = "";
}
async function submitVoid() {
  if (!voidForm.value || voidBusy.value) return;
  const reason = String(voidReason.value || "").trim();
  voidErr.value = "";
  if (!reason) {
    voidErr.value = "作废必须写原因 —— 以后才知道为什么放弃这条证据。";
    return;
  }
  voidBusy.value = true;
  try {
    const d = await postJSON("/foreshadow/ledger/evidence/void", {
      id: voidForm.value.id,
      kind: voidForm.value.kind,
      reason,
    });
    emit("say", d.message || "已作废证据（原引文与记录原样保留）");
    voidForm.value = null;
    voidReason.value = "";
    await load();
  } catch (e) {
    voidErr.value = e && e.message ? e.message : String(e);
  } finally {
    voidBusy.value = false;
  }
}

// ---------------------------------------------------------------- 状态
const statusBusy = ref("");
async function setStatus(rec, to) {
  if (statusBusy.value) return;
  statusBusy.value = rec.id + ":" + to;
  try {
    const d = await postJSON("/foreshadow/ledger/status", { id: rec.id, status: to });
    emit("say", d.message || ("已标为" + STATUS_LABEL[to]));
    await load();
  } catch (e) {
    emit("say", "状态切换失败：" + (e && e.message ? e.message : String(e)));
  } finally {
    statusBusy.value = "";
  }
}

// ---------------------------------------------------------------- 范围已写完
const scopeForm = ref({ scope: "volume", id: "" });
const scopeBusy = ref(false);
const scopeErr = ref("");

async function markScope(written) {
  if (scopeBusy.value) return;
  const f = scopeForm.value;
  scopeErr.value = "";
  const sid = String(f.id || "").trim();
  if (!sid) {
    scopeErr.value = "先填范围编号（卷/篇/场景的编号或名称）。";
    return;
  }
  scopeBusy.value = true;
  try {
    const d = await postJSON("/foreshadow/ledger/scope", {
      scope: f.scope, scope_id: sid, written,
    });
    emit("say", d.message || "已更新范围标记");
    await load();
  } catch (e) {
    scopeErr.value = e && e.message ? e.message : String(e);
  } finally {
    scopeBusy.value = false;
  }
}
async function unmarkScope(key) {
  const idx = String(key || "").indexOf(":");
  if (idx < 0) return;
  scopeForm.value = { scope: key.slice(0, idx), id: key.slice(idx + 1) };
  await markScope(false);
}

onMounted(load);
defineExpose({ load });
</script>

<template>
  <div class="sep-dashed" data-cl="foreshadow-ledger">
    <div class="row-baseline mb-2">
      <b class="text-[color:var(--ink)]">伏笔账本</b>
      <span class="meta" v-if="data">
        共 {{ summary.total || 0 }} 条 · 已计划 {{ summary.planned || 0 }}
        · 已埋设 {{ summary.planted || 0 }} · 已收回 {{ summary.resolved || 0 }}
        · 已放弃 {{ summary.abandoned || 0 }}
        · 超期 <span :class="{ 'text-[color:var(--warn)]': (summary.overdue || 0) > 0 }">{{ summary.overdue || 0 }}</span>
        · 待复核 {{ summary.needs_review || 0 }}
      </span>
      <span class="spacer"></span>
      <UiButton data-cl="fl-create-open" :disabled="loading" @click="openCreate">新建伏笔</UiButton>
      <UiButton data-cl="fl-refresh" :disabled="loading" @click="load">{{ loading ? "读取中…" : "刷新" }}</UiButton>
    </div>

    <div class="meta mb-2">
      伏笔证据账本：埋设/收回证据必须回到正文逐字核对；引文记下后不可修改（只能作废并写原因）；
      状态按固定路线切换（进入“已埋设/已收回”前必须先有未作废的对应证据）；
      超期只看你是否把该范围标为“已写完”。不调模型、不改正文与设定。
    </div>

    <div v-if="loadErr" class="meta mb-2 text-[color:var(--ink-bad)]" data-cl="fl-load-error">{{ loadErr }}</div>

    <div v-if="showCreate"
         class="mb-2 rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field-inset)] px-3 py-2"
         data-cl="fl-create-form">
      <b class="text-[color:var(--ink)]">新建伏笔</b>
      <div class="mt-2 grid grid-cols-1 gap-2 md:grid-cols-2">
        <label class="flex flex-col gap-1 text-[length:var(--fs-cap)] text-[color:var(--muted)]">
          标题
          <input v-model="createForm.title" data-cl="fl-create-title"
                 class="h-[30px] w-full rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field)] px-2 text-[length:var(--fs-ui)] text-[color:var(--ink)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                 placeholder="这条伏笔叫什么" />
        </label>
        <label class="flex flex-col gap-1 text-[length:var(--fs-cap)] text-[color:var(--muted)]">
          期望效果（可选）
          <input v-model="createForm.target_effect" data-cl="fl-create-effect"
                 class="h-[30px] w-full rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field)] px-2 text-[length:var(--fs-ui)] text-[color:var(--ink)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                 placeholder="希望它最后产生什么效果" />
        </label>
      </div>
      <label class="mt-2 flex flex-col gap-1 text-[length:var(--fs-cap)] text-[color:var(--muted)]">
        内容
        <textarea v-model="createForm.content" data-cl="fl-create-content" rows="3"
                  class="w-full rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field)] px-2 py-2 text-[length:var(--fs-ui)] text-[color:var(--ink)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                  placeholder="这条伏笔是什么、读者该记住什么"></textarea>
      </label>
      <div class="mt-2 grid grid-cols-1 gap-2 md:grid-cols-2">
        <div class="flex items-end gap-2">
          <label class="flex flex-col gap-1 text-[length:var(--fs-cap)] text-[color:var(--muted)]">
            计划埋设范围
            <select v-model="createForm.planting_scope" data-cl="fl-create-planting-scope"
                    class="h-[30px] rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field)] px-2 text-[length:var(--fs-ui)] text-[color:var(--ink)]">
              <option v-for="s in SCOPES" :key="s.key" :value="s.key">{{ s.label }}</option>
            </select>
          </label>
          <label class="flex flex-1 flex-col gap-1 text-[length:var(--fs-cap)] text-[color:var(--muted)]">
            计划埋设编号
            <input v-model="createForm.planting_id" data-cl="fl-create-planting-id"
                   class="h-[30px] w-full rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field)] px-2 text-[length:var(--fs-ui)] text-[color:var(--ink)]"
                   placeholder="例如 1 或 v1" />
          </label>
        </div>
        <div class="flex items-end gap-2">
          <label class="flex flex-col gap-1 text-[length:var(--fs-cap)] text-[color:var(--muted)]">
            计划收回范围
            <select v-model="createForm.resolution_scope" data-cl="fl-create-resolution-scope"
                    class="h-[30px] rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field)] px-2 text-[length:var(--fs-ui)] text-[color:var(--ink)]">
              <option v-for="s in SCOPES" :key="s.key" :value="s.key">{{ s.label }}</option>
            </select>
          </label>
          <label class="flex flex-1 flex-col gap-1 text-[length:var(--fs-cap)] text-[color:var(--muted)]">
            计划收回编号
            <input v-model="createForm.resolution_id" data-cl="fl-create-resolution-id"
                   class="h-[30px] w-full rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field)] px-2 text-[length:var(--fs-ui)] text-[color:var(--ink)]"
                   placeholder="例如 3 或 v2" />
          </label>
        </div>
      </div>
      <div class="mt-2 flex flex-wrap items-center gap-2">
        <UiButton variant="primary" data-cl="fl-create-submit" :disabled="createBusy" @click="submitCreate">保存伏笔</UiButton>
        <UiButton data-cl="fl-create-cancel" :disabled="createBusy" @click="cancelCreate">取消</UiButton>
      </div>
      <div v-if="createErr" class="meta mt-1 text-[color:var(--ink-bad)]" data-cl="fl-create-error">{{ createErr }}</div>
    </div>

    <div v-if="evForm"
         class="mb-2 rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field-inset)] px-3 py-2"
         data-cl="fl-ev-form">
      <div class="meta">
        给“{{ evForm.title }}”记{{ evForm.kind === "planted" ? "埋设" : "收回" }}证据：
        引文必须逐字来自第几章正文（保留空格与换行）。
      </div>
      <div class="mt-2 flex flex-wrap items-end gap-2">
        <label class="flex flex-col gap-1 text-[length:var(--fs-cap)] text-[color:var(--muted)]">
          章号
          <input v-model="evForm.chapter" data-cl="fl-ev-chapter" inputmode="numeric"
                 class="h-[30px] w-[88px] rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field)] px-2 text-[length:var(--fs-ui)] text-[color:var(--ink)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                 placeholder="第几章" />
        </label>
        <label class="flex min-w-[260px] flex-1 flex-col gap-1 text-[length:var(--fs-cap)] text-[color:var(--muted)]">
          正文引文
          <input v-model="evForm.quote" data-cl="fl-ev-quote"
                 class="h-[30px] w-full rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field)] px-2 text-[length:var(--fs-ui)] text-[color:var(--ink)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                 placeholder="从正文里复制原句" />
        </label>
        <UiButton variant="primary" data-cl="fl-ev-submit" :disabled="evBusy" @click="submitEvidence">保存证据</UiButton>
        <UiButton data-cl="fl-ev-cancel" :disabled="evBusy" @click="cancelEvidence">取消</UiButton>
      </div>
      <div v-if="evErr" class="meta mt-1 text-[color:var(--ink-bad)]" data-cl="fl-ev-error">{{ evErr }}</div>
    </div>

    <div v-if="voidForm"
         class="mb-2 rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field-inset)] px-3 py-2"
         data-cl="fl-void-form">
      <div class="meta">
        作废“{{ voidForm.title }}”的{{ voidForm.kind === "planted" ? "埋设" : "收回" }}证据：
        原引文与记录原样保留，只是不再算有效证据。
      </div>
      <div class="mt-2 flex flex-wrap items-end gap-2">
        <label class="flex min-w-[280px] flex-1 flex-col gap-1 text-[length:var(--fs-cap)] text-[color:var(--muted)]">
          作废原因（必填）
          <input v-model="voidReason" data-cl="fl-void-reason"
                 class="h-[30px] w-full rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field)] px-2 text-[length:var(--fs-ui)] text-[color:var(--ink)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                 placeholder="为什么要作废这条证据" />
        </label>
        <UiButton variant="primary" data-cl="fl-void-submit" :disabled="voidBusy" @click="submitVoid">确认作废</UiButton>
        <UiButton data-cl="fl-void-cancel" :disabled="voidBusy" @click="cancelVoid">取消</UiButton>
      </div>
      <div v-if="voidErr" class="meta mt-1 text-[color:var(--ink-bad)]" data-cl="fl-void-error">{{ voidErr }}</div>
    </div>

    <template v-if="data">
      <div v-if="overdue.length"
           class="mb-2 rounded-[var(--r-sm)] border border-[color:var(--warn)] bg-[color-mix(in_srgb,var(--warn)_8%,transparent)] px-3 py-2"
           data-cl="fl-overdue-list">
        <b class="text-[color:var(--ink)]">超期未收回 {{ overdue.length }} 条</b>
        <span class="meta">（回收范围已标为“已写完”，但没有有效收回证据）</span>
        <div v-for="r in overdue" :key="'od-' + r.id" class="meta mt-1">
          · {{ r.title }}（{{ r.id }}）：埋设于 {{ posText(r.planting_position) }}，计划收回于 {{ posText(r.resolution_position) }}
        </div>
      </div>

      <div class="mb-2 rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field-inset)] px-3 py-2"
           data-cl="fl-scope-box">
        <div class="flex flex-wrap items-end gap-2">
          <b class="text-[color:var(--ink)]">范围已写完</b>
          <select v-model="scopeForm.scope" data-cl="fl-scope-select" aria-label="范围"
                  class="h-[30px] rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field)] px-2 text-[length:var(--fs-ui)] text-[color:var(--ink)]">
            <option v-for="s in SCOPES" :key="s.key" :value="s.key">{{ s.label }}</option>
          </select>
          <input v-model="scopeForm.id" data-cl="fl-scope-id"
                 class="h-[30px] w-[120px] rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field)] px-2 text-[length:var(--fs-ui)] text-[color:var(--ink)]"
                 placeholder="范围编号" />
          <UiButton data-cl="fl-scope-mark" :disabled="scopeBusy" @click="markScope(true)">标记已写完</UiButton>
          <span class="meta">只影响“超期”判定，不改任何记录状态。</span>
        </div>
        <div v-if="writtenScopes.length" class="mt-2 flex flex-wrap items-center gap-2" data-cl="fl-scope-list">
          <span class="meta">当前已写完：</span>
          <span v-for="k in writtenScopes" :key="'ws-' + k"
                class="inline-flex items-center gap-1 rounded-[7px] border border-[var(--border)] bg-[var(--field)] px-2 py-1 text-[12px] text-[color:var(--ink)]">
            {{ k }}
            <UiButton data-cl="fl-scope-unmark" :disabled="scopeBusy" @click="unmarkScope(k)">取消</UiButton>
          </span>
        </div>
        <div v-if="scopeErr" class="meta mt-1 text-[color:var(--ink-bad)]" data-cl="fl-scope-error">{{ scopeErr }}</div>
      </div>

      <div v-if="!records.length" class="meta" data-cl="fl-empty">
        账本还是空的。点“新建伏笔”记下第一条；记完证据后，才能把状态标为“已埋设 / 已收回”。
      </div>

      <div v-else class="flex flex-col gap-2" data-cl="fl-records">
        <div v-for="rec in records" :key="rec.id"
             class="rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field)] px-3 py-2"
             :data-cl="'fl-record-' + rec.id">
          <div class="flex flex-wrap items-center gap-2">
            <b class="text-[color:var(--ink)]">{{ rec.title }}</b>
            <UiBadge :variant="STATUS_VARIANT[rec.status] || 'neutral'"
                     :struck="rec.status === 'abandoned'">
              {{ STATUS_LABEL[rec.status] || rec.status }}
            </UiBadge>
            <span class="meta">{{ rec.id }} · v{{ rec.version }}</span>
            <span v-if="rec.overdue" class="meta text-[color:var(--warn)]" data-cl="fl-overdue">超期</span>
            <span v-if="rec.planted_needs_review || rec.resolved_needs_review"
                  class="meta text-[color:var(--warn)]">待复核</span>
            <span class="spacer"></span>
            <UiButton v-for="to in nextStatuses(rec)" :key="rec.id + ':to:' + to"
                      :data-cl="'fl-status-' + to"
                      :disabled="!!statusBusy" @click="setStatus(rec, to)">
              {{ statusActionLabel(to) }}
            </UiButton>
          </div>
          <div class="meta mt-1 whitespace-pre-wrap">{{ rec.content }}</div>
          <div class="meta mt-1">
            计划埋设：{{ posText(rec.planting_position) }}
            · 计划收回：{{ posText(rec.resolution_position) }}
            <span v-if="rec.target_effect"> · 期望效果：{{ rec.target_effect }}</span>
          </div>

          <div class="mt-2 grid grid-cols-1 gap-2 md:grid-cols-2">
            <div v-for="kind in ['planted', 'resolved']" :key="rec.id + ':' + kind"
                 class="rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field-inset)] px-2 py-2"
                 :data-cl="'fl-ev-' + kind">
              <div class="flex flex-wrap items-center gap-2">
                <span class="meta">{{ kind === "planted" ? "埋设证据" : "收回证据" }}</span>
                <UiBadge :variant="evBadge(rec, kind).variant"
                         :struck="!!evBadge(rec, kind).struck"
                         :title="evBadge(rec, kind).title">
                  {{ evBadge(rec, kind).text }}
                </UiBadge>
                <span class="spacer"></span>
                <UiButton v-if="!hasAnchor(rec, kind)" :disabled="!!evBusy || !!voidBusy"
                          :data-cl="'fl-ev-open-' + kind" @click="openEvidence(rec, kind)">
                  记证据
                </UiButton>
                <UiButton v-else-if="!isVoided(rec, kind)" :disabled="!!evBusy || !!voidBusy"
                          :data-cl="'fl-void-open-' + kind" @click="openVoid(rec, kind)">
                  作废证据
                </UiButton>
              </div>
              <div v-if="hasAnchor(rec, kind)" class="meta mt-1"
                   :title="(rec[kind + '_evidence'] || {}).quote || ''">
                第 {{ chapterNo(rec[kind + '_evidence']) }} 章 · v{{ (rec[kind + '_evidence'] || {}).version }}
                · 偏移 {{ (rec[kind + '_evidence'] || {}).start }}
                · 引文：“{{ (rec[kind + '_evidence'] || {}).quote }}”
              </div>
              <div v-if="isVoided(rec, kind)" class="meta mt-1" data-cl="fl-ev-voided">
                作废原因：{{ (rec[kind + '_evidence_void'] || {}).reason || "—" }}
              </div>
              <div v-if="needsReview(rec, kind)" class="meta mt-1 text-[color:var(--warn)]">
                {{ (rec[kind + '_evidence_review'] || {}).reason || "正文改过，旧引文需要复核" }}
              </div>
            </div>
          </div>
        </div>
      </div>
    </template>

    <div v-else-if="!loadErr" class="meta" data-cl="fl-loading">读取中…</div>
  </div>
</template>
