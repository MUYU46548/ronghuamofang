<script setup>
/**
 * UiButton —— 按钮基座（2026-11-27 试点；2026-11-30 补两档 + 兼容类名）。
 *
 * ## 为什么带一个 `mini` 类名（不是遗留，是定位钩子）
 *
 * 既有 e2e 里有一批用例按 **`.mini` + 语义类** 定位按钮，最典型的是
 * `page.locator(".sb-item").nth(0).locator("button.mini.danger")`（沙盒驳回）
 * 与 `.item ... button.mini.primary`。换基座时如果只留 Tailwind 工具类，
 * 这些选择器会 **静默变成 0 命中** —— 报错形式是“按钮不存在”，看着像产品坏了，
 * 其实是定位钩子被删了（2026-11-29 F4 子项一在 `.forced` / `.chg` / `.on` 上连踩三次）。
 *
 * 所以：**`mini` + 语义类（`primary` / `danger` / `ghost` / `on`）始终挂在根元素上**，
 * 与 Tailwind 工具类并存。`mini` 的定义仍来自 style.css（视觉真源只有一处），
 * 工具类只做覆盖。这条由 `tests/unit/test_ui_base.py【U13】` 锁住（带反证）。
 *
 * `mini` 自带 `height:30px; padding:0 12px; border:1px solid var(--border)`，
 * 所以这里的工具类只是**在同值基础上补语义色**，不是从头定义几何。
 *
 * 不写私有样式块：样式全走 style.css 的基础类 + Tailwind 工具类。
 */
import { computed, useAttrs } from "vue";
import { cn } from "../../lib/cn";

defineOptions({ inheritAttrs: false });

const props = defineProps({
  // default | primary | ghost | danger | danger-ghost | on
  variant: { type: String, default: "default" },
  size: { type: String, default: "md" },         // sm | md
  // 双轨（2026-12-27）："" = 既有默认外观；tool = 显式工具轨（4px 网格、32px 高）；
  // paper = 纸墨轨（宋体 15px / 1.75、暖纸底、36px 高）。默认值不动，旧页零变化。
  track: { type: String, default: "" },
});
const attrs = useAttrs();

// 语义类名（第二个身份 = e2e 定位钩子），与 variant 一一对应。
//
// ⚠️ `danger`（实心）也必须带 `danger` 类名：既有用例按 `button.mini.danger`
// 定位“确认驳回”这类最终动作（e2e_ux_verify 的沙盒段就是这么写的），
// 2026-11-30 实心档一开始没挂类名 → 选择器 0 命中、报“按钮不存在”（超时 30s）。
// 类名是定位钩子，与"描边还是实心"无关：两者的区别在工具类上。
const LEGACY = {
  default: "",
  primary: "primary",
  ghost: "ghost",
  danger: "danger",
  "danger-ghost": "danger",
  on: "on",
};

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
  // 字色由下面的 `--btn-ink` 内联变量给（`text-white` 会被 `.mini.danger` 压掉，见下）。
  danger: "border-transparent bg-[var(--bad)] enabled:hover:brightness-[1.06]",
  // danger-ghost = style.css 的 `.mini.danger`：**描边式**（平时只是红字，hover 才红框）。
  // 与实心 danger 不是一个语义，不能合并：
  //   · danger-ghost 用于“删除 / 否决”这类入口按钮 —— 满屏红块会让每一行都在报警；
  //   · danger（实心）只用于“确认删除”这一步的最终动作（弹窗里的那一下）。
  // 2026-11-30 实测：`.mini.danger` 全仓 28 处，全是入口型，直接换成实心 danger 会整屏变红。
  "danger-ghost": "border-[var(--border)] bg-[var(--field)] text-[color:var(--ink-bad)] enabled:hover:border-[color:var(--bad)]",
  // on = style.css 的 `.mini.on`：**选中态**，中性反色（--ink 底 + --bg 字）。
  // 作者 2026-11-25 原话：“选中改浅底描边看起来像是没选中，建议选中态单开一种颜色”。
  // 为什么不直接用 primary：那样“我在这一页”和“现在该点这个”长得一模一样。
  on: "border-[var(--ink)] bg-[var(--ink)] text-[color:var(--bg)] enabled:hover:brightness-[1.06]",
};
// md 档与 `.mini` / `.btn` **逐项同值**：高度 30px、内边距 `0 12px`、gap 6px。
// 由 tests/unit/test_ui_base.py【U3】比对；改这里要同步改 style.css 的 .mini/.btn。
//
// ⚠️ 2026-11-30 实测坑：这里原来写 `px-3`（= 12px）却量出 **8px** ——
// `@tailwind utilities` 在 style.css **末尾**，而 `.mini` 的 `padding: 0 12px`
// 在它前面，同一条属性被 utilities 覆盖。`px-3` 只在 Tailwind 默认刻度下等于
// 12px，本项目改了间距刻度/或 tailwind-merge 解析成别的类时就会静默偏。
// 所以内边距/高度一律写**任意值**（`px-[12px]` / `h-[30px]`），与 style.css 同值，
// 不依赖刻度表。
const SIZES = {
  sm: "h-[28px] px-[8px] gap-1",
  md: "h-[30px] px-[12px] gap-1.5",
};

// 纸墨轨的语义色。字色与底色都走主题里新补的 --paper-* 令牌，不写死颜色。
const PAPER_VARIANTS = {
  default:
    "border-[color:var(--paper-rule)] bg-[var(--paper)] text-[color:var(--paper-ink)] enabled:hover:bg-[var(--paper-wash)]",
  primary:
    "border-transparent bg-[var(--paper-seal)] text-[color:var(--paper)] enabled:hover:brightness-[1.06]",
  ghost:
    "border-transparent bg-transparent text-[color:var(--paper-muted)] enabled:hover:bg-[var(--paper-wash)] enabled:hover:text-[color:var(--paper-ink)]",
  danger:
    "border-[color:var(--bad)] bg-[var(--paper)] text-[color:var(--ink-bad)] enabled:hover:bg-[var(--paper-wash)]",
  "danger-ghost":
    "border-[color:var(--paper-rule)] bg-[var(--paper)] text-[color:var(--ink-bad)] enabled:hover:border-[color:var(--bad)]",
  on:
    "border-[color:var(--paper-ink)] bg-[var(--paper-ink)] text-[color:var(--paper)] enabled:hover:brightness-[1.06]",
};

// 工具轨显式档：与 .mini 相比只把几何收到 4px 网格（32 高、12 内边距、8 间距）。
// 既有默认变体不传 track 时一个类都不加。
// 工具轨的 ghost 字色用 --ink-soft（每套主题 4.5:1 以上的次级文字档），
// 因为旧 `.mini.ghost` 的 0.35 不透明度在浅色主题上读不清；默认变体仍用 --muted。
const TOOL_GHOST =
  "border-transparent bg-transparent text-[color:var(--ink-soft)] enabled:hover:bg-[var(--field-dim)] enabled:hover:text-[color:var(--ink)]";
const TRACKS = {
  "": "",
  tool: "h-[32px] px-[12px] gap-[8px] font-[family-name:inherit]",
  paper:
    "h-[36px] px-[16px] gap-[8px] font-[family-name:var(--font-serif)] text-[length:15px] leading-[1.75]",
};

const classes = computed(() => cn(
  // `mini` 必须在第一个：它是 style.css 的视觉真源，也是 e2e 的定位钩子。
  "mini inline-flex items-center justify-center whitespace-nowrap rounded-[var(--r-sm)] border border-solid",
  "text-[length:var(--fs-ui)] font-medium transition-colors",
  "disabled:cursor-not-allowed disabled:opacity-50",
  "focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]",
  (props.track === "tool" && props.variant === "ghost" ? TOOL_GHOST
    : (props.track === "paper" ? PAPER_VARIANTS : VARIANTS)[props.variant]
      || (props.track === "paper" ? PAPER_VARIANTS : VARIANTS).default),
  LEGACY[props.variant] || "",
  SIZES[props.size] || SIZES.md,
  TRACKS[props.track] || "",
  attrs.class,
));

// 实心 danger 的字色必须走内联 style，不能靠 `text-white`：
// `.mini.danger { color: var(--ink-bad) }` 是**两条类**（特异性 0,2,0），
// 而在 Tailwind 里 `text-white` 只有一条（0,1,0）—— 描边档的深红字永远赢。
// 实测后果：底色 rgb(196,127,127) 配字色 rgb(158,79,79)，对比度约 1.6:1，读不出来。
// 用内联 style（1,0,0,0 优先级最高）最稳，也不用给全站塞 !important。
const attrsDisabled = computed(() =>
  attrs.disabled === "" || attrs.disabled === true || attrs.disabled === "true");
const inlineStyle = computed(() => {
  const parts = [];
  if (props.variant === "danger" && props.track !== "paper") {
    parts.push("color: var(--btn-primary-ink)");
  }
  // `.mini.primary` / `.mini.on` / `.mini.ghost` 是两条类（特异性 0,2,0），
  // 会压住纸墨轨/工具轨的新颜色与不透明度；内联样式优先级最高，只对 track 生效。
  if (props.track === "paper") {
    if (props.variant === "primary") {
      parts.push("color: var(--paper)", "background: var(--paper-seal)",
                 "border-color: var(--paper-seal)");
    }
    if (props.variant === "on") {
      parts.push("color: var(--paper)", "background: var(--paper-ink)",
                 "border-color: var(--paper-ink)");
    }
  }
  if (props.track && props.variant === "ghost") {
    parts.push(`opacity: ${attrsDisabled.value ? "0.5" : "1"}`);
  }
  return parts.length ? parts.join("; ") : undefined;
});

// attrs.class 已并入 classes，再随 v-bind 透一次会让 class 重复
// （2026-11-30 在 UiCard 上实测过 `mt-3 card mt-3 mt-3`）。
const passthrough = computed(() => {
  const { class: _cls, ...rest } = attrs;
  return rest;
});
</script>

<template>
  <button v-bind="passthrough" :class="classes" :style="inlineStyle">
    <slot />
  </button>
</template>
