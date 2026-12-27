<script setup>
/**
 * UiEmptyState —— 空态基座（2026-11-27 试点；2026-12-27 补双轨变体）。
 *
 * 空态必须有文案：调用方在默认插槽里写清“为什么空 + 下一步做什么”，
 * 基座只保证它居中、能读、有边。track="tool" / "paper" 分别落在工具轨与纸墨轨，
 * 并把几何收到 4px 网格（默认变体一个类都不改）。
 */
import { computed } from "vue";

const props = defineProps({
  // "" = 既有默认；tool = 工具轨；paper = 纸墨轨
  track: { type: String, default: "" },
});

const rootCls = computed(() => {
  if (props.track === "paper") {
    return "flex flex-col items-center justify-center gap-[8px] rounded-[var(--r-sm)] border border-dashed border-[color:var(--paper-rule)] bg-[var(--paper)] px-[24px] py-[32px] text-center";
  }
  if (props.track === "tool") {
    return "flex flex-col items-center justify-center gap-[8px] rounded-[var(--r-sm)] border border-dashed border-[color:var(--border)] bg-[var(--field-inset)] px-[16px] py-[24px] text-center";
  }
  return "flex flex-col items-center justify-center gap-2 rounded-[var(--r-lg)] border border-dashed border-[var(--border)] bg-[var(--field-inset)] px-6 py-8 text-center";
});

const iconCls = computed(() => (props.track
  ? "text-[length:15px] leading-none text-[color:var(--ink-soft)]"
  : "text-[22px] leading-none text-[color:var(--muted)] opacity-70"));

const textCls = computed(() => {
  if (props.track === "paper") {
    return "text-[length:15px] leading-[1.75] font-[family-name:var(--font-serif)] text-[color:var(--paper-muted)]";
  }
  if (props.track === "tool") {
    return "text-[length:13px] leading-[1.5] text-[color:var(--ink-soft)]";
  }
  return "text-[length:var(--fs-ui)] leading-[var(--lh-body)] text-[color:var(--muted)]";
});
</script>

<template>
  <div :class="rootCls" data-empty-state="true">
    <div :class="iconCls">
      <slot name="icon">◇</slot>
    </div>
    <div :class="textCls">
      <slot />
    </div>
  </div>
</template>
