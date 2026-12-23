<script setup>
/**
 * 一致性账本面板（P3）。
 *
 * 数据源：GET /story_state（只读）。
 * 账本由 stage4 每章落盘后增量更新，记的是"跨章事实"：谁在哪章死了、
 * 哪件物品被扔了、哪一年出现过。冲突是**代码**判的，不调模型。
 *
 * 这里只显示，不提供"一键修复"：矛盾该改哪一句只有作者知道，
 * 给个按钮自动改等于把判断权交给规则。
 */
import { ref, computed, onMounted } from "vue";

import { API } from "./apiBase.js";
import UiButton from "./components/ui/UiButton.vue";

const emit = defineEmits(["say"]);

const state = ref(null);
const busy = ref(false);
const err = ref("");

async function load() {
  busy.value = true;
  err.value = "";
  try {
    const r = await fetch(API + "/story_state");
    const d = await r.json().catch(() => ({}));
    if (r.status === 200 && d.ok) {
      state.value = d;
    } else {
      state.value = null;
      err.value = d.error || ("读取失败：HTTP " + r.status);
    }
  } catch (e) {
    err.value = String(e);
  }
  busy.value = false;
}

const conflictCount = computed(
  () => (state.value?.conflicts || []).filter((c) => c.level === "conflict").length);
const warningCount = computed(
  () => (state.value?.conflicts || []).filter((c) => c.level !== "conflict").length);
const needsReviewCount = computed(() => Number(state.value?.needs_review || 0));
const needsReviewChapters = computed(() => state.value?.needs_review_chapters || []);

function shortTime(s) {
  if (!s) return "";
  return String(s).replace("T", " ").slice(0, 16);
}

onMounted(load);
defineExpose({ load });
</script>

<template>
  <div class="card">
    <div class="card-head">
      <h3>一致性账本</h3>
      <span class="spacer"></span>
      <span class="meta" v-if="state && state.updated_at">更新于 {{ shortTime(state.updated_at) }}</span>
      <UiButton :disabled="busy" @click="load">{{ busy ? "读取中…" : "刷新" }}</UiButton>
    </div>
    <div class="meta">
      跨章事实账本：谁死了 / 东西去哪了 / 时间点。每次写作完成后自动更新，<b>不调模型、只报不拦</b>。
      冲突会给出章号与原文证据 —— 改哪一句由你定。
    </div>

    <div v-if="err" class="empty" style="padding:14px 0;">{{ err }}</div>
    <div v-else-if="!state" class="meta" style="padding:10px 0;">读取中…</div>
    <div v-else-if="!state.events" class="meta" style="padding:10px 0;">
      还没有账本 —— 跑过写作（阶段 4）之后每章自动生成。
    </div>
    <template v-else>
      <div class="cs-summary my-2.5 mb-2 flex flex-wrap items-baseline gap-4">
        <span class="cs-stat"><b>{{ state.events }}</b> 条事件</span>
        <span class="cs-stat" :class="{ 'bad-val': conflictCount }">
          <b>{{ conflictCount }}</b> 条冲突</span>
        <span class="cs-stat"><b>{{ warningCount }}</b> 条提示</span>
        <span class="cs-stat" :class="{ 'text-[color:var(--warn)]': needsReviewCount > 0 }">
          <b>{{ needsReviewCount }}</b> 条待复核</span>
      </div>

      <div v-if="needsReviewCount > 0" data-cl="cs-needs-review"
           class="cs-item my-2 rounded-md border-l-[3px] border-[color:var(--warn)] bg-[color:var(--field-dim)] px-3 py-2">
        <div class="text-[13px] leading-[1.75]">
          有 <b>{{ needsReviewCount }}</b> 条跨章事实引用的正文改过
          <span v-if="needsReviewChapters.length">（第 {{ needsReviewChapters.join("、") }} 章）</span>：
          旧引文锚点可能已失效，请回对应章核对；账本不会自动改写。
        </div>
      </div>

      <div v-if="!state.conflicts.length" class="meta cs-ok text-[color:var(--ok)]">未发现矛盾。</div>

      <div v-for="(c, i) in state.conflicts"
           :key="c.code + '-' + (c.chapter || 0) + '-' + (c.who || c.item || '') + '-' + i"
           class="cs-item my-2 rounded-md border-l-[3px] border-[color:var(--bad)] bg-[color:var(--field-dim)] px-3 py-2" :class="c.level === 'warning' ? 'border-l-[color:var(--warn)]' : ''">
        <div class="cs-head flex flex-wrap items-baseline gap-2">
          <span class="cs-tag flex-none rounded border border-[color:var(--border)] bg-[color:var(--field)] px-1.5 py-px text-xs" :class="c.level === 'conflict'
                    ? 'text-[color:var(--bad)] border-[color:var(--bad)]'
                    : 'text-[color:var(--warn)] border-[color:var(--warn)]'">
            {{ c.level === "conflict" ? "冲突" : "提示" }}</span>
          <span class="cs-ch flex-none font-semibold" v-if="c.chapter">第 {{ c.chapter }} 章</span>
          <span class="cs-detail flex-[1_1_240px]">{{ c.detail }}</span>
        </div>
        <div class="cs-ev mt-1.5 text-[13px] leading-[1.75] opacity-[0.78]" v-if="c.evidence && c.evidence.length">
          <div v-for="(e, j) in c.evidence" :key="j">· {{ e }}</div>
        </div>
      </div>
    </template>
  </div>
</template>

