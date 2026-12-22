<script setup>
/**
 * 实体编号单选（2026-12-22，章后记录的状态变化用）。
 *
 * 与后端 `/chapter_records/entities` 的带类型编号同源；不传名字。
 */
const props = defineProps({
  entities: { type: Array, default: () => [] },
  modelValue: { type: [String, null], default: "" },
  emptyLabel: { type: String, default: "请选择" },
  disabled: { type: Boolean, default: false },
});
const emit = defineEmits(["update:modelValue"]);
</script>

<template>
  <select :value="modelValue || ''" :disabled="disabled"
          class="model-select h-[30px] w-full focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
          @change="emit('update:modelValue', $event.target.value)">
    <option value="">{{ emptyLabel }}</option>
    <option v-for="e in entities" :key="e.id" :value="e.id">{{ e.kind_label }} · {{ e.name }}</option>
  </select>
</template>
