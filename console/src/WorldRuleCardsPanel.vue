<script setup>
/**
 * 世界规则卡（2026-12-22，12-13 报告卡 7）。
 *
 * 数据源：GET /world_rule_cards（只读）。写动作只有作者的：
 * “从现有规则生成草稿”“确认”“放弃”——全部走 guiApi.postJSON（GUI 双因子）。
 * 草稿状态是“待作者确认”；确认前不会进入写作上下文（writing_context 只取 confirmed）。
 */
import { onMounted, ref } from "vue";
import UiBadge from "./components/ui/UiBadge.vue";
import UiButton from "./components/ui/UiButton.vue";
import { API } from "./apiBase.js";
import { postJSON } from "./guiApi.js";

const emit = defineEmits(["say"]);

const cards = ref([]);
const summary = ref({});
const exists = ref(false);
const loading = ref(false);
const busy = ref(false);
const err = ref("");

const STATUS = {
  pending_confirmation: { variant: "warn", label: "待作者确认" },
  confirmed: { variant: "ok", label: "已确认" },
  discarded: { variant: "neutral", label: "已放弃" },
};

function errText(e) {
  return e && e.message ? e.message : String(e);
}

function scopeText(c) {
  if (c.scope_type === "entities") {
    const ids = c.scope_entity_ids || [];
    return "限定对象：" + (ids.length ? ids.join("、") : "（未列对象）");
  }
  return "全局";
}

async function load() {
  loading.value = true;
  err.value = "";
  try {
    const r = await fetch(API + "/world_rule_cards");
    const d = await r.json().catch(() => ({}));
    if (r.status !== 200 || !d.ok) {
      err.value = d.error || ("读不到世界规则卡（HTTP " + r.status + "）");
      cards.value = [];
      return;
    }
    cards.value = Array.isArray(d.cards) ? d.cards : [];
    summary.value = d.summary || {};
    exists.value = !!d.exists;
  } catch (e) {
    err.value = "读不到世界规则卡：" + errText(e);
  } finally {
    loading.value = false;
  }
}

async function draft() {
  if (busy.value) return;
  busy.value = true;
  err.value = "";
  try {
    const res = await postJSON("/world_rule_cards/draft", {});
    emit("say", res.message || "已生成草稿");
    await load();
  } catch (e) {
    err.value = errText(e);
  } finally {
    busy.value = false;
  }
}

async function act(card, action) {
  if (busy.value) return;
  const label = action === "confirm" ? "确认" : "放弃";
  busy.value = true;
  err.value = "";
  try {
    const res = await postJSON("/world_rule_cards/" + action, { id: card.id });
    emit("say", res.message || ("已" + label + " " + card.id));
    await load();
  } catch (e) {
    err.value = errText(e);
  } finally {
    busy.value = false;
  }
}

onMounted(load);
defineExpose({ load });
</script>

<template>
  <div class="sep-dashed" data-cl="world-rule-cards">
    <div class="mb-2 flex flex-wrap items-center gap-2">
      <b class="text-[color:var(--ink)]">世界规则卡</b>
      <span class="meta">
        待作者确认 {{ summary.pending_confirmation || 0 }} ·
        已确认 {{ summary.confirmed || 0 }} ·
        已放弃 {{ summary.discarded || 0 }}
      </span>
      <span class="spacer"></span>
      <UiButton :disabled="loading || busy" @click="load">{{ loading ? "刷新中…" : "刷新" }}</UiButton>
      <UiButton variant="primary" data-cl="wrc-draft" :disabled="busy" @click="draft">
        {{ busy ? "处理中…" : "从现有规则生成草稿" }}
      </UiButton>
    </div>
    <div class="meta mb-2">
      草稿来自你现有的世界规则条目（配置里的规则表 + 设定集里的规则）；确认前不会进入写作上下文，确认后才算数。
    </div>

    <div v-if="err" class="meta text-[color:var(--ink-bad)]" data-cl="wrc-error">{{ err }}</div>
    <div v-else-if="!loading && !cards.length"
         class="rounded-[var(--r-sm)] border border-dashed border-[var(--border)] bg-[var(--field-inset)] px-4 py-3 meta"
         data-cl="wrc-empty">
      还没有世界规则卡。点“从现有规则生成草稿”，会把你现有的规则条目整理成待确认草稿（例外的条件和效果分开列）。
    </div>
    <div v-else class="flex flex-col gap-2" data-cl="wrc-list">
      <div v-for="c in cards" :key="c.id"
           class="rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field-inset)] px-3 py-2"
           data-cl="wrc-card" :data-card-id="c.id" :data-status="c.status">
        <div class="flex flex-wrap items-center gap-2">
          <b class="text-[color:var(--ink)]">{{ c.name }}</b>
          <UiBadge :variant="(STATUS[c.status] || {}).variant || 'neutral'">
            {{ (STATUS[c.status] || {}).label || c.status }}
          </UiBadge>
          <span class="meta">{{ c.category || "未分类" }} · 优先级 {{ c.rule_order }} · {{ scopeText(c) }}</span>
          <span class="spacer"></span>
          <template v-if="c.status === 'pending_confirmation'">
            <UiButton variant="primary" data-cl="wrc-confirm" :disabled="busy"
                      @click="act(c, 'confirm')">确认</UiButton>
            <UiButton variant="danger-ghost" data-cl="wrc-discard" :disabled="busy"
                      @click="act(c, 'discard')">放弃</UiButton>
          </template>
        </div>
        <div class="mt-1 whitespace-pre-wrap text-[length:var(--fs-ui)] leading-[var(--lh-body)]">
          {{ c.statement }}
        </div>
        <div v-if="c.enforcement" class="meta mt-1">强制方式：{{ c.enforcement }}</div>
        <div v-if="(c.exceptions || []).length" class="mt-1">
          <div class="meta">例外（{{ c.exceptions.length }}）</div>
          <ul class="mt-1 list-disc pl-5 text-[length:var(--fs-ui)] leading-[1.5]">
            <li v-for="(ex, i) in c.exceptions" :key="i">
              条件：{{ ex.condition || "—" }}；效果：{{ ex.effect || "—" }}
            </li>
          </ul>
        </div>
        <div v-for="(n, i) in c.notes || []" :key="i" class="meta mt-1">{{ n }}</div>
      </div>
    </div>
  </div>
</template>
