<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";

defineOptions({ inheritAttrs: false });

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  title: { type: String, default: "" },
  width: { type: String, default: "520px" },
  // 双轨（2026-12-27）：default = 既有弹窗外观（不变）；tool = 工具轨（扁平、4px 网格）；
  // paper = 纸墨轨（暖纸底、宋体）。默认值不动，旧页零变化。
  variant: { type: String, default: "default" },
});
const emit = defineEmits(["update:modelValue"]);
const boxEl = ref(null);
let lastFocused = null;

const isTool = computed(() => props.variant === "tool");
const isPaper = computed(() => props.variant === "paper");

const boxCls = computed(() => {
  if (isPaper.value) {
    return "w-full overflow-hidden rounded-[var(--r-sm)] border border-solid border-[color:var(--paper-rule)] bg-[var(--paper)] text-[color:var(--paper-ink)] font-[family-name:var(--font-serif)] text-[length:15px] leading-[1.75]";
  }
  if (isTool.value) {
    return "w-full overflow-hidden rounded-[var(--r-sm)] border border-solid border-[color:var(--border)] bg-[var(--card)] text-[length:13px] leading-[1.5] text-[color:var(--ink)]";
  }
  return "w-full overflow-hidden rounded-[var(--r-lg)] border border-[var(--border)] bg-[var(--card)] shadow-[var(--shadow)]";
});

const headCls = computed(() => {
  if (isPaper.value) return "flex items-center justify-between gap-[12px] border-x-0 border-t-0 border-b border-solid border-[color:var(--paper-rule)] px-[24px] py-[16px]";
  if (isTool.value) return "flex items-center justify-between gap-[12px] border-x-0 border-t-0 border-b border-solid border-[color:var(--border)] px-[16px] py-[12px]";
  return "flex items-center justify-between gap-3 border-x-0 border-t-0 border-b border-[var(--border)] px-4 py-3";
});

const titleCls = computed(() => {
  if (isPaper.value) return "m-0 text-[length:18px] leading-[1.5] font-semibold font-[family-name:var(--font-serif)]";
  if (isTool.value) return "m-0 text-[length:15px] leading-[1.5] font-semibold text-[color:var(--ink)]";
  return "text-[length:var(--fs-h3)] font-semibold text-[color:var(--ink)]";
});

const closeCls = computed(() => {
  if (isPaper.value) {
    return "inline-flex h-[28px] w-[28px] cursor-pointer appearance-none items-center justify-center rounded-[var(--r-sm)] border-0 bg-transparent p-0 text-[18px] leading-none text-[color:var(--paper-muted)] hover:bg-[var(--paper-wash)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--paper-seal)]";
  }
  if (isTool.value) {
    return "inline-flex h-[28px] w-[28px] cursor-pointer appearance-none items-center justify-center rounded-[var(--r-sm)] border-0 bg-transparent p-0 text-[18px] leading-none text-[color:var(--ink-soft)] hover:bg-[var(--field-hover)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]";
  }
  return "ui-dialog-close rounded-[var(--r-sm)] text-[18px] leading-none text-[color:var(--muted)] hover:bg-[var(--field-hover)]";
});

const bodyCls = computed(() => {
  if (isPaper.value) return "px-[24px] py-[16px] text-[length:15px] leading-[1.75] font-[family-name:var(--font-serif)]";
  if (isTool.value) return "px-[16px] py-[12px] text-[length:13px] leading-[1.5] text-[color:var(--ink)]";
  return "px-4 py-3 text-[length:var(--fs-ui)] text-[color:var(--ink)]";
});

const footCls = computed(() => {
  if (isPaper.value) return "flex justify-end gap-[8px] border-x-0 border-b-0 border-t border-solid border-[color:var(--paper-rule)] bg-[var(--paper-wash)] px-[24px] py-[16px]";
  if (isTool.value) return "flex justify-end gap-[8px] border-x-0 border-b-0 border-t border-solid border-[color:var(--border)] bg-[var(--field-inset)] px-[16px] py-[12px]";
  return "flex justify-end gap-2 border-x-0 border-b-0 border-t border-[var(--border)] bg-[var(--field-inset)] px-4 py-3";
});

function close() {
  emit("update:modelValue", false);
}

function focusables() {
  const root = boxEl.value;
  if (!root) return [];
  return Array.from(root.querySelectorAll(
    'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), ' +
    'textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
  )).filter((el) => {
    const cs = getComputedStyle(el);
    if (cs.display === "none" || cs.visibility === "hidden") return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  });
}

// 焦点进出（2026-12-27）：打开时把焦点移进弹窗、Tab 在弹窗内循环、关闭时还给原触发元素。
watch(() => props.modelValue, (open) => {
  if (open) {
    lastFocused = document.activeElement;
    nextTick(() => {
      const f = focusables();
      if (f[0] && f[0].focus) f[0].focus();
    });
  } else if (lastFocused && lastFocused.focus) {
    try { lastFocused.focus(); } catch { /* 触发元素已不在文档里 */ }
    lastFocused = null;
  }
});

function onKey(e) {
  if (!props.modelValue) return;
  if (e.key === "Escape") { close(); return; }
  if (e.key !== "Tab") return;
  const f = focusables();
  if (!f.length) { e.preventDefault(); return; }
  const root = boxEl.value;
  const active = document.activeElement;
  const inside = !!(root && active && root.contains(active));
  if (e.shiftKey) {
    if (!inside || active === f[0]) { e.preventDefault(); f[f.length - 1].focus(); }
  } else if (!inside || active === f[f.length - 1]) {
    e.preventDefault();
    f[0].focus();
  }
}
onMounted(() => window.addEventListener("keydown", onKey));
onBeforeUnmount(() => window.removeEventListener("keydown", onKey));
</script>

<template>
  <Teleport to="body">
    <div v-if="modelValue"
         class="fixed inset-0 z-[90] flex items-center justify-center bg-[var(--scrim)] p-4"
         @click.self="close">
      <div :class="boxCls" role="dialog" aria-modal="true" :aria-label="title || '弹窗'"
           :style="{ maxWidth: width }" ref="boxEl">
        <div :class="headCls">
          <h3 :class="titleCls">{{ title }}</h3>
          <button type="button" :class="closeCls"
                  title="关闭" aria-label="关闭" @click="close">×</button>
        </div>
        <div :class="bodyCls">
          <slot />
        </div>
        <div v-if="$slots.footer" :class="footCls">
          <slot name="footer" />
        </div>
      </div>
    </div>
  </Teleport>
</template>
