<script setup>
/**
 * UiCard —— 卡片容器的唯一封装（2026-11-30，F4 子项二第一批）。
 *
 * 为什么要有：`.card` 全仓 118 处，每个面板都手写
 * `<div class="card"><div class="card-head"><h3>标题</h3><span class="meta">说明</span>
 *  <span class="spacer"></span>按钮…`。三件后果：
 *   ① `.spacer` 的位置靠手记，漏写就变成“标题与按钮挤在一起、右边全空”；
 *   ② 有的面板 `<h3>`、有的 `<h4>`（ProofreadPanel 里两种并存），层级靠运气；
 *   ③ 想加“副标题/右上角动作区”就跟标题抢同一行，每处各写一遍 flex。
 *
 * **类名 `card` / `card-head` 一律保留**（它们有两个身份）：
 *   ① 视觉真源仍是 style.css 的 `.card`（含 `.card .card` 嵌套退化成底色分组那条规则）；
 *   ② e2e 用 `page.locator(".card")` / `section.card` / `div.card:has(...)` 定位，
 *      删掉类名等于让一批用例静默变成 0 命中（2026-11-29 血账：类名钩子踩过三次）。
 *
 * 不写 `<style scoped>`：样式全走 style.css 的基础类 + Tailwind 工具类。
 * 默认渲染 `<div>`（不是 `<section>`）：既有模板里两种标签都有，e2e 的
 * `div.card:has(.rl-table)` 认的是 div —— 默认值必须与现状一致，标签由调用方按语义传。
 *
 * 标题只提供 `<h3>`：style.css 里只有 `.card h3` 与 `.card-head h3` 两条规则，
 * **没有 `.card h4`** —— 面板里现存的 `<h4>` 是裸标签（吃浏览器默认字号）。
 * 需要 h4 的场合走 `#head` 插槽自己写，不要在这里加一个“看起来能选”的档位。
 *
 * ## 两个必须知道的实现细节（2026-11-30 真机实测踩过）
 *
 * 1. **`inheritAttrs: false` 是必须的**。默认 `inheritAttrs: true` 时 Vue 会把
 *    `class` 同时合到根元素上 —— 而根元素又通过 `:class="classes"` 拿到了 `attrs.class`，
 *    于是同一个 `class="mt-3"` 在真机上出现三次（`mt-3 card mt-3 mt-3`）。
 *    视觉无差别、构建不报错，只有读 `getAttribute('class')` 才看得出来。
 * 2. **`$slots` 要在模板里直接读**，不要 `useSlots()` 存进 computed —— 插槽是函数，
 *    会被缓存住首次结果，条件渲染的 `#actions` 后出现时会一直不显示。
 */
import { computed, useAttrs } from "vue";
import { cn } from "../../lib/cn";

defineOptions({ inheritAttrs: false });

const props = defineProps({
  // 默认 div；语义是「一个独立区块」时可传 section
  as: { type: String, default: "div" },
  // 标题（渲染成 h3，与 style.css 的 `.card h3` 同源）
  title: { type: String, default: "" },
  // 标题右侧的浅色说明（`.meta`）
  note: { type: String, default: "" },
  // 去掉下外边距（放进 grid12、或作为卡片列表末项时用）
  flush: { type: Boolean, default: false },
});

const attrs = useAttrs();

const classes = computed(() => cn(
  "card",
  props.flush ? "mb-0" : "",
  attrs.class,
));

// 只把「非 class」的属性透到根元素上：class 已并入 classes，
// 再随 v-bind 透一次就会在真机上重复（`mt-3 card mt-3 mt-3`）。
const passthrough = computed(() => {
  const { class: _cls, ...rest } = attrs;
  return rest;
});
</script>

<template>
  <component :is="as" v-bind="passthrough" :class="classes">
    <!-- 有标题 / 说明 / 任一头部插槽才渲染头部：都没有就只出内容区，
         不凭空多出一个空的 flex 行（那会让卡片顶部凭空多半行留白）。 -->
    <div v-if="title || note || $slots.head || $slots.actions" class="card-head">
      <h3 v-if="title">{{ title }}</h3>
      <slot name="head" />
      <span v-if="note" class="meta">{{ note }}</span>
      <span class="spacer"></span>
      <slot name="actions" />
    </div>
    <slot />
  </component>
</template>
