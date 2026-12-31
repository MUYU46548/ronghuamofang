<script setup>
/**
 * UiTabs —— 页签条基座（2026-12-27，双轨基座补员）。
 *
 * 为什么要有：旧 `.tabs` 是整站侧栏导航，`.tabs-sub` 是面板里另一种子页签，
 * 两套几何与选中态各自长着；样板房与后续迁页需要一根**统一、可照抄**的页签条。
 * 这里只做水平页签条（items + 当前项），不碰导航布局、不做侧栏。
 *
 * 双轨：
 *   · track="tool"（默认）—— 无衬线 13px、32px 高、扁平、1px 边，工具区用；
 *   · track="paper"       —— 宋体 15px、40px 高、暖纸底，纸墨区（引文 / 阅读）用。
 *
 * 不写 <style scoped>：样式全走 Tailwind 工具类 + 主题变量。
 * 可点区 32×40 高（两者均 ≥ 28×28）；焦点态用 focus-visible outline；
 * 选中态只加底部 2px 内阴影 + 加粗，不写死颜色（全部走主题令牌）。
 */
import { computed, useAttrs } from "vue";
import { cn } from "../../lib/cn";

defineOptions({ inheritAttrs: false });

const props = defineProps({
  modelValue: { type: String, default: "" },
  // [{ id, label, count? }]
  items: { type: Array, default: () => [] },
  // tool | paper
  track: { type: String, default: "tool" },
  // 页签条的读屏名（不是可选项：没有文字名的可点元素不算合格）
  label: { type: String, default: "页签" },
});

const emit = defineEmits(["update:modelValue", "change"]);
const attrs = useAttrs();

const rootCls = computed(() => cn(
  "flex items-stretch gap-[4px] border-x-0 border-t-0 border-b border-solid",
  props.track === "paper"
    ? "border-[color:var(--paper-rule)]"
    : "border-[color:var(--border)]",
  attrs.class,
));

const RING = "focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2";

function tabCls(item) {
  const active = item.id === props.modelValue;
  if (props.track === "paper") {
    return cn(
      "inline-flex h-[40px] cursor-pointer items-center gap-[4px] whitespace-nowrap appearance-none border-0 bg-transparent px-[16px]",
      "text-[length:15px] leading-[1.75] font-[family-name:var(--font-serif)]",
      RING, "focus-visible:outline-[var(--paper-seal)]",
      active
        ? "font-semibold text-[color:var(--paper-ink)] shadow-[inset_0_-2px_0_var(--paper-seal)]"
        : "text-[color:var(--paper-muted)] hover:bg-[var(--paper-wash)] hover:text-[color:var(--paper-ink)]",
    );
  }
  return cn(
    "inline-flex h-[32px] cursor-pointer items-center gap-[4px] whitespace-nowrap appearance-none border-0 bg-transparent px-[12px]",
    "font-[family-name:inherit] text-[length:13px] leading-[1.5]",
    RING, "focus-visible:outline-[var(--accent)]",
    active
      ? "font-semibold text-[color:var(--ink)] shadow-[inset_0_-2px_0_var(--accent-ink)]"
      : "text-[color:var(--ink-soft)] hover:bg-[var(--field-hover)] hover:text-[color:var(--ink)]",
  );
}

function select(item) {
  if (item.disabled) return;
  if (item.id !== props.modelValue) emit("update:modelValue", item.id);
  emit("change", item.id);
}

const passthrough = computed(() => {
  const { class: _cls, ...rest } = attrs;
  return rest;
});
</script>

<template>
  <div v-bind="passthrough" :class="rootCls" role="tablist" :aria-label="label">
    <button
      v-for="item in items"
      :key="item.id"
      type="button"
      role="tab"
      :aria-selected="item.id === modelValue ? 'true' : 'false'"
      :disabled="item.disabled"
      :class="tabCls(item)"
      @click="select(item)"
    >
      <span>{{ item.label }}</span>
      <span v-if="item.count != null" class="text-[length:12px]">{{ item.count }}</span>
    </button>
  </div>
</template>
