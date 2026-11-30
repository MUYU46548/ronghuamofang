<script setup>
import { computed, useAttrs } from "vue";
import { cn } from "../../lib/cn";

defineOptions({ inheritAttrs: false });

const props = defineProps({
  // default | primary | ghost | danger | danger-ghost | on
  variant: { type: String, default: "default" },
  size: { type: String, default: "md" },         // sm | md
});
const attrs = useAttrs();

// 六档语义与 style.css 的 `.btn-*` / `.mini.*` 层同源（2026-11-25 L1-c 定案；
// 2026-11-30 补 danger-ghost 与 on，见下方注释）：
//   primary = 现在该点的那个（--accent-strong 底 + --btn-primary-ink 字）。
//   十套主题实测：strong 配白字 4.60–4.71:1，而 --accent 配白字只有 2.23–3.47:1
//   —— 用 accent 做底的主按钮看着像“灰按钮”，作者 2026-11-25 明确否掉过。
//   ghost 字色用 --muted（与 .btn-ghost 一致）：次级动作不该和主按钮抢视线。
const VARIANTS = {
  default: "border-[var(--border)] bg-[var(--field)] text-[color:var(--ink)] enabled:hover:bg-[var(--field-hover)]",
  primary: "border-transparent bg-[var(--accent-strong)] text-[color:var(--btn-primary-ink)] enabled:hover:brightness-[1.06]",
  ghost: "border-transparent bg-transparent text-[color:var(--muted)] enabled:hover:bg-[var(--field-dim)] enabled:hover:text-[color:var(--ink)]",
  danger: "border-transparent bg-[var(--bad)] text-white enabled:hover:brightness-[1.06]",
  // danger-ghost = style.css 的 `.mini.danger`：**描边式**（平时只是红字，hover 才红框）。
  // 与实心 danger 不是一个语义，不能合并：
  //   · danger-ghost 用于「删除 / 否决」这类入口按钮 —— 满屏红块会让每一行都在报警；
  //   · danger（实心）只用于「确认删除」这一步的最终动作（弹窗里的那一下）。
  // 2026-11-30 实测：`.mini.danger` 全仓 28 处，全是入口型，直接换成实心 danger 会整屏变红。
  "danger-ghost": "border-[var(--border)] bg-[var(--field)] text-[color:var(--ink-bad)] enabled:hover:border-[color:var(--bad)]",
  // on = style.css 的 `.mini.on`：**选中态**，中性反色（--ink 底 + --bg 字）。
  // 作者 2026-11-25 原话：「选中改浅底描边看起来像是没选中，建议选中态单开一种颜色」。
  // 为什么不直接用 primary：那样「我在这一页」和「现在该点这个」长得一模一样。
  on: "border-[var(--ink)] bg-[var(--ink)] text-[color:var(--bg)] enabled:hover:brightness-[1.06]",
};
// md 的高度必须等于 `.mini` / `.btn` 的 30px —— 同一行里输入框(30px)与按钮不该一高一矮。
// 由 tests/unit/test_ui_base.py【U3】比对；改这里要同步改 style.css 的 .mini/.btn。
const SIZES = {
  sm: "h-7 px-2 gap-1",
  md: "h-[30px] px-3 gap-1.5",
};

const classes = computed(() => cn(
  "inline-flex items-center justify-center whitespace-nowrap rounded-[var(--r-sm)] border border-solid",
  "text-[length:var(--fs-ui)] font-medium transition-colors",
  "disabled:cursor-not-allowed disabled:opacity-50",
  "focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]",
  VARIANTS[props.variant] || VARIANTS.default,
  SIZES[props.size] || SIZES.md,
  attrs.class,
));
</script>

<template>
  <button v-bind="attrs" :class="classes">
    <slot />
  </button>
</template>
