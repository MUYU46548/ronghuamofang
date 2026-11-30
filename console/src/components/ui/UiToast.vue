<script setup>
/**
 * UiToast —— 提示条的唯一封装（2026-11-30，F4 子项二第一批）。
 *
 * 为什么要有：全仓 8 处各写一遍提示条，三套写法互不一致：
 *   · App.vue：`<div v-if="toast" class="toast" :class="toastKind">`（全局，走 say()）
 *   · 四个面板：`<div v-if="localToast" class="toast">`（自己起 ref + 定时器）
 *   · 两个面板：`class="toast fixed bottom-5 right-5 z-[100] ... text-white"`（就地重设样式）
 * 其中 `text-white` 那两处在暗色主题下是「浅底白字」—— `.toast` 的底色是 --ink
 * （暗色主题下是浅色），写死白字正好把提示条读成一片白。这类错不会报错、截图不容易发现。
 *
 * **类名 `toast` 必须保留**：e2e 用 `page.locator(".toast")` 读提示（agent_lock、关于弹窗、
 * 沙盒队列等），删掉等于一批用例静默变成 0 命中。
 *
 * kind 只决定左边那根 3px 色条（style.css 的 `.toast.ok/.warn/.bad`），
 * **不整条上色** —— 整条染色会把“回执”做成“告警”（2026-11-25 作者定过）。
 *
 * 不写 `<style scoped>`：样式全走 style.css 的 `.toast` + Tailwind 工具类。
 */
import { computed, useAttrs } from "vue";
import { cn } from "../../lib/cn";

// 必须关掉自动透传：class 已并入 classes，Vue 再合一次就会在真机上
// 出现 `toast mt-2 mt-2` 这种重复（构建不报错，只有读 class 属性看得出）。
defineOptions({ inheritAttrs: false });

const props = defineProps({
  // 正文。空串 = 不渲染（调用方不用再套 v-if）
  message: { type: String, default: "" },
  // ok | warn | bad（空 = 中性）；只影响左侧色条
  kind: { type: String, default: "" },
});

const attrs = useAttrs();

const classes = computed(() => cn("toast", props.kind || "", attrs.class));

const passthrough = computed(() => {
  const { class: _cls, ...rest } = attrs;
  return rest;
});
</script>

<template>
  <div v-if="message || $slots.default" v-bind="passthrough" :class="classes">
    <slot>{{ message }}</slot>
  </div>
</template>
