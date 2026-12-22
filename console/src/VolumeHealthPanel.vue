<script setup>
/**
 * 开卷前体检（2026-12-22，12-13 报告卡 6）。
 *
 * 数据源：GET /volume_health（只读，不调模型）。判据与判定逻辑唯一实现在
 * `utils.volume_health`，界面只做展示：选卷 → 体检 → 列出有问题的实体。
 * 没有问题的实体不显示；体检不改任何记录。
 */
import { onMounted, ref } from "vue";
import UiBadge from "./components/ui/UiBadge.vue";
import UiButton from "./components/ui/UiButton.vue";
import { API } from "./apiBase.js";

const volumes = ref([]);
const cardsExists = ref(false);
const volume = ref("");
const busy = ref(false);
const loadedOptions = ref(false);
const err = ref("");
const data = ref(null);

const REASON_VARIANT = {
  missing_source: "bad",
  unclaimed: "warn",
  before_start: "warn",
  voided: "bad",
  needs_review: "warn",
  unresolved_reference: "bad",
};

function errText(e) {
  return e && e.message ? e.message : String(e);
}

async function loadVolumes() {
  err.value = "";
  try {
    const r = await fetch(API + "/volume_health");
    const d = await r.json().catch(() => ({}));
    if (r.status !== 200 || !d.ok) {
      err.value = d.error || ("读不到可体检的卷（HTTP " + r.status + "）");
      volumes.value = [];
      return;
    }
    volumes.value = Array.isArray(d.volumes) ? d.volumes : [];
    cardsExists.value = !!d.cards_exists;
    if (!volume.value && volumes.value.length) volume.value = volumes.value[0];
  } catch (e) {
    err.value = "读不到可体检的卷：" + errText(e);
  } finally {
    loadedOptions.value = true;
  }
}

async function run() {
  if (busy.value || !volume.value) return;
  busy.value = true;
  err.value = "";
  try {
    const r = await fetch(API + "/volume_health?volume=" + encodeURIComponent(volume.value));
    const d = await r.json().catch(() => ({}));
    if (r.status !== 200 || !d.ok) {
      data.value = null;
      err.value = d.error || ("体检失败（HTTP " + r.status + "）");
      return;
    }
    data.value = d;
  } catch (e) {
    data.value = null;
    err.value = "体检失败：" + errText(e);
  } finally {
    busy.value = false;
  }
}

function onVolumeChange() {
  data.value = null;
  err.value = "";
}

onMounted(loadVolumes);
</script>

<template>
  <div class="sep-dashed" data-cl="volume-health">
    <div class="mb-2 flex flex-wrap items-center gap-2">
      <b class="text-[color:var(--ink)]">开卷前体检</b>
      <span class="meta">选一卷，检查该卷参与实体的资料是否齐、有没有作废/待复核记录</span>
      <span class="spacer"></span>
      <label class="flex items-center gap-2 text-[length:var(--fs-ui)] text-[color:var(--muted)]">
        卷
        <select v-model="volume" aria-label="选择要体检的卷" data-cl="vh-volume"
                :disabled="busy || !volumes.length" @change="onVolumeChange"
                class="model-select h-[30px] min-w-[88px] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]">
          <option v-for="v in volumes" :key="v" :value="v">{{ v }}</option>
        </select>
      </label>
      <UiButton variant="primary" data-cl="vh-run"
                :disabled="busy || !volume" @click="run">
        {{ busy ? "体检中…" : "开始体检" }}
      </UiButton>
    </div>
    <div class="meta mb-2">只读：不改任何记录、正文或设定；没有问题的实体不出现在结果里。</div>

    <div v-if="err" class="meta text-[color:var(--ink-bad)]" data-cl="vh-error">{{ err }}</div>

    <div v-else-if="loadedOptions && !volumes.length"
         class="rounded-[var(--r-sm)] border border-dashed border-[var(--border)] bg-[var(--field-inset)] px-4 py-3 meta"
         data-cl="vh-empty">
      还没有可体检的卷：先有分层状态卡、章段映射或章后记录（{{ cardsExists ? "有分层状态卡但没有卷号" : "还没有分层状态卡" }}）。
    </div>

    <template v-else-if="data">
      <div class="meta mb-2" data-cl="vh-summary">
        第 {{ data.volume }} 卷<template v-if="data.start_chapter">（起点章：第 {{ data.start_chapter }} 章）</template> ·
        参与实体 {{ (data.summary || {}).participants || 0 }} ·
        有问题 {{ (data.summary || {}).entities_with_problems || 0 }} ·
        健康 {{ (data.summary || {}).healthy || 0 }}
      </div>
      <div v-if="!(data.entities || []).length"
           class="rounded-[var(--r-sm)] border border-dashed border-[var(--border)] bg-[var(--field-inset)] px-4 py-3 meta"
           data-cl="vh-empty">
        这一卷没有需要处理的实体（没有问题的实体不列出）。
      </div>
      <div v-else class="flex flex-col gap-2" data-cl="vh-entity-list">
        <div v-for="e in data.entities" :key="e.entity_id"
             class="rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field-inset)] px-3 py-2"
             data-cl="vh-entity" :data-entity-id="e.entity_id">
          <div class="flex flex-wrap items-center gap-2">
            <b class="text-[color:var(--ink)]">{{ e.name || e.entity_id }}</b>
            <span class="meta">{{ e.entity_type_label }} · {{ e.entity_id }}</span>
          </div>
          <div class="mt-1 flex flex-col gap-1">
            <div v-for="p in e.problems" :key="p.reason" data-cl="vh-problem" :data-reason="p.reason">
              <div class="flex flex-wrap items-center gap-2">
                <UiBadge :variant="REASON_VARIANT[p.reason] || 'neutral'">{{ p.label }}</UiBadge>
                <span class="text-[length:var(--fs-ui)] leading-[var(--lh-body)]">{{ p.message }}</span>
              </div>
              <div class="meta">
                阻断来源：{{ (p.source_ids || []).length ? (p.source_ids || []).join("、") : "—" }}
              </div>
            </div>
          </div>
        </div>
      </div>
      <div v-for="(n, i) in data.notes || []" :key="i"
           class="meta mt-1.5 border-l-2 border-[var(--warn)] bg-[var(--field-inset)] px-2 py-1.5">
        {{ n }}
      </div>
    </template>

    <div v-else-if="loadedOptions && volumes.length && !err" class="meta">
      已选第 {{ volume }} 卷。点“开始体检”查看这一卷有哪些参与实体的资料需要处理。
    </div>
  </div>
</template>
