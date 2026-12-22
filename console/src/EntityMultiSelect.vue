<script setup>
/**
 * 实体编号多选（2026-12-22，章后记录里“相关实体”用）。
 *
 * 只展示后端实体注册表给的带类型编号；作者点的是名字 + 类别，
 * 提交给后端的始终是 id。读不到实体时明确说读不到，不显示空表冒充 0。
 */
import { computed } from "vue";

const props = defineProps({
  entities: { type: Array, default: () => [] },
  modelValue: { type: Array, default: () => [] },
  disabled: { type: Boolean, default: false },
});
const emit = defineEmits(["update:modelValue"]);

const selected = computed(() => new Set(props.modelValue || []));

function toggle(entry, checked) {
  if (props.disabled) return;
  const next = new Set(props.modelValue || []);
  if (checked) next.add(entry.id);
  else next.delete(entry.id);
  emit("update:modelValue", Array.from(next));
}
</script>

<template>
  <div v-if="entities.length"
       class="grid max-h-[148px] grid-cols-2 gap-x-3 gap-y-0 overflow-y-auto rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field)] p-2"
       data-cl="cr-entity-list">
    <label v-for="e in entities" :key="e.id"
           class="flex min-h-[28px] min-w-0 cursor-pointer items-start gap-2 rounded-[var(--r-sm)] px-1 py-1 text-[length:var(--fs-ui)] leading-[1.4] text-[color:var(--ink)] hover:bg-[var(--field-hover)]"
           :data-entity-id="e.id" data-cl="cr-related-entity">
      <input type="checkbox" class="mt-[3px] h-[16px] w-[16px] shrink-0"
             style="accent-color: var(--accent)"
             :checked="selected.has(e.id)" :disabled="disabled"
             @change="toggle(e, $event.target.checked)" />
      <span class="min-w-0 break-words">
        <span class="text-[length:var(--fs-cap)] text-[color:var(--muted)]">{{ e.kind_label }} · </span>{{ e.name }}
      </span>
    </label>
  </div>
  <div v-else
       class="rounded-[var(--r-sm)] border border-dashed border-[var(--border)] bg-[var(--field-inset)] px-3 py-2 meta"
       data-cl="cr-entity-empty">
    读不到实体编号：当前设定集里没有可关联的条目（先在“设定”页补条目）。
  </div>
</template>
