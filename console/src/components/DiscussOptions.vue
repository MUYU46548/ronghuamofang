<template>
  <section v-if="options.length" class="discuss-options mt-2 rounded-md border border-[color:var(--border)] bg-[color:var(--card)] p-2 text-[13px]">
    <div class="mb-1 flex flex-wrap items-baseline gap-2">
      <b>这一轮的 {{ options.length }} 个改法</b>
      <span v-if="round" class="text-[color:var(--muted)]">第 {{ round }} 轮</span>
      <span class="text-[color:var(--muted)]">AI 提的候选，不是你已经定的；要选哪个，在下面以作者身份说。</span>
    </div>
    <div v-for="(o, i) in options" :key="o.id || i"
         class="option-item mb-2 rounded-[var(--r-sm)] border border-[color:var(--border)] bg-[color:var(--field)] p-2 last:mb-0">
      <div class="mb-1 flex flex-wrap items-baseline gap-2">
        <span class="pill">{{ o.id || letters[i] || (i + 1) }}</span>
        <b>{{ o.label }}</b>
        <span v-if="o.insufficient_basis" class="pill"
              :style="{ color: 'var(--ink-warn)', border: '1px solid var(--warn)' }">依据不足</span>
      </div>
      <dl class="option-diff m-0 grid grid-cols-[auto_1fr] gap-x-2 gap-y-1">
        <template v-for="k in keys" :key="k">
          <dt class="m-0 text-[color:var(--muted)]">{{ k }}</dt>
          <dd class="m-0 text-[color:var(--ink)]">{{ (o.diff4 && o.diff4[k]) || "无" }}</dd>
        </template>
      </dl>
      <div v-if="(o.risk_flags || []).length" class="option-risk mt-1 flex flex-wrap items-baseline gap-1">
        <span class="text-[color:var(--muted)]">风险</span>
        <span v-for="(r, j) in o.risk_flags" :key="j" class="pill"
              :style="{ color: 'var(--ink-warn)', border: '1px solid var(--warn)' }">{{ r }}</span>
      </div>
    </div>
  </section>
</template>

<script setup>
/* DKE v14 吸收（2026-12-21）：讨论里 AI 一轮给 2–4 个改法 + 四行差异（剧情/角色/伏笔账/代价）。
   只展示候选，不提供“这个进书里”之类的按钮 —— 作者要选就在下面以作者身份说，
   与“模型提候选、作者拍板”的既有纪律一致；也不出现引擎字段名。 */
defineProps({
  options: { type: Array, default: () => [] },
  round: { type: [Number, String], default: null },
});
const keys = ["剧情", "角色", "伏笔账", "代价"];
const letters = ["A", "B", "C", "D"];
</script>
