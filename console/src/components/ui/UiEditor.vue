<script setup>
/**
 * UiEditor —— 共用编辑器基座（2026-12-31，双轨基座补员，M2/M3=A）。
 *
 * ## 为什么要有
 *
 * 成品回写草稿编辑原来只是一个 18 行等宽 textarea，预览只能切页签，改一句＝来回切两次；
 * 章节编辑器 / 提示词 / 素材编辑各自一套。这里给一份可照抄的公共件：
 *   - 编辑 / 只看预览 / 左右对照 三态（默认左右对照，窄于约 500px 自动上下堆叠）；
 *   - **原生 textarea 内核**（保输入法 / 浏览器撤销 / Ctrl+A 复制干净文本）；
 *   - 工具条：视图切换、汉字数 / 行数、已保存 / 未保存；
 *   - 左右对照时双向滚动同步（按住比例联动，80ms 防回弹）。
 *
 * ## 双轨
 *   - variant="code"（默认）：工具轨，等宽 13px / 1.7，弱化底；
 *   - variant="paper"：纸墨轨，宋体 15px / 1.75，暖纸底。
 * 字号只用 13 / 15 两档（工具说明用 12），几何走 4px 网格，颜色全走主题变量。
 *
 * 不写私有样式块：样式全走 Tailwind 工具类 + 主题变量。
 */
import { computed, ref, useAttrs } from "vue";
import { cn } from "../../lib/cn";
import UiButton from "./UiButton.vue";

defineOptions({ inheritAttrs: false });

const props = defineProps({
  modelValue: { type: String, default: "" },
  previewHtml: { type: String, default: "" },
  // split（左右对照） / preview（只看预览） / edit（只看编辑）
  view: { type: String, default: "split" },
  // code | paper
  variant: { type: String, default: "code" },
  // 内容区高度（px 数字或任意 CSS 长度）；传 "fill" = 撑满父级剩余高度
  // （父级必须是 flex 列且有确定的剩余高度：根元素吃 flex-1 min-h-0，内部分栏跟着拉伸）。
  height: { type: [Number, String], default: 420 },
  placeholder: { type: String, default: "" },
  // 给 textarea 的读屏名（e2e 也按它取输入框）
  ariaLabel: { type: String, default: "正文" },
  dirty: { type: Boolean, default: false },
  savedText: { type: String, default: "已保存" },
  dirtyText: { type: String, default: "未保存" },
  showToolbar: { type: Boolean, default: true },
  tabs: {
    type: Array,
    default: () => ([
      { id: "split", label: "左右对照" },
      { id: "preview", label: "只看预览" },
      { id: "edit", label: "只看编辑" },
    ]),
  },
});

const emit = defineEmits(["update:modelValue", "update:view", "preview-click"]);
const attrs = useAttrs();
const taRef = ref(null);
const previewRef = ref(null);

const words = computed(() => (String(props.modelValue || "").match(/[\u3400-\u4dbf\u4e00-\u9fff]/g) || []).length);
const lineCount = computed(() => (props.modelValue ? props.modelValue.replace(/\r\n?/g, "\n").split("\n").length : 0));
const showEdit = computed(() => props.view === "edit" || props.view === "split");
const showPreview = computed(() => props.view === "preview" || props.view === "split");
const isFill = computed(() => props.height === "fill");
const boxStyle = computed(() => (
  isFill.value
    ? {}
    : { height: typeof props.height === "number" ? props.height + "px" : props.height }
));

const EDIT_COMMON = [
  "box-border w-full flex-1 min-h-0 resize-none rounded-[var(--r-sm)] border border-solid p-[12px]",
  "focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2",
];
const EDIT_VARIANTS = {
  code:
    "border-[color:var(--border)] bg-[var(--field-inset)] text-[color:var(--ink)] font-[family-name:var(--mono)] text-[length:13px] leading-[1.7] focus-visible:outline-[var(--accent)]",
  paper:
    "border-[color:var(--paper-rule)] bg-[var(--paper)] text-[color:var(--paper-ink)] font-[family-name:var(--font-serif)] text-[length:15px] leading-[1.75] focus-visible:outline-[var(--paper-seal)]",
};
const editCls = computed(() => cn(
  EDIT_COMMON,
  EDIT_VARIANTS[props.variant] || EDIT_VARIANTS.code,
  props.variant === "paper"
    ? "placeholder:text-[color:var(--paper-muted)]"
    : "placeholder:text-[color:var(--ink-soft)]",
));
const rootCls = computed(() => cn(
  "flex flex-col gap-[8px]",
  isFill.value ? "min-h-0 flex-1" : "",
  attrs.class,
));

function onInput(e) {
  emit("update:modelValue", e.target.value);
}
function onView(v) {
  emit("update:view", v);
}

// 双向滚动同步：按滚动比例联动，80ms 内忽略对侧回灌的事件，避免来回弹。
let syncing = false;
let syncTimer = 0;
function syncScroll(from, to) {
  if (syncing || !from || !to || props.view !== "split") return;
  const maxFrom = from.scrollHeight - from.clientHeight;
  const maxTo = to.scrollHeight - to.clientHeight;
  if (maxFrom <= 0 || maxTo <= 0) return;
  syncing = true;
  to.scrollTop = (from.scrollTop / maxFrom) * maxTo;
  clearTimeout(syncTimer);
  syncTimer = setTimeout(() => { syncing = false; }, 80);
}
function onEditScroll() {
  syncScroll(taRef.value, previewRef.value);
}
function onPreviewScroll() {
  syncScroll(previewRef.value, taRef.value);
}

function scrollPreviewToHeading(text) {
  const t = String(text || "").trim();
  if (!t || !previewRef.value) return;
  const els = Array.from(previewRef.value.querySelectorAll("[data-wb-h]"));
  const exact = els.find((e) => (e.getAttribute("data-wb-h") || "").trim() === t);
  const hit = exact || els.find((e) => (e.getAttribute("data-wb-h") || "").trim().includes(t));
  if (hit && hit.scrollIntoView) hit.scrollIntoView({ block: "start" });
}

function focusEdit() {
  if (taRef.value) taRef.value.focus();
}

defineExpose({ scrollPreviewToHeading, focusEdit });
</script>

<template>
  <div :class="rootCls" data-ui-editor="true" :data-editor-view="view">
    <div v-if="showToolbar" class="flex flex-wrap items-center gap-[8px]">
      <!-- 2026-12-31（用户 feedback #6 + U2 修订）：视图切换用带边框的按钮，看起来就是能点的东西。 -->
      <div class="flex flex-wrap items-center gap-[4px]" role="group" aria-label="编辑器视图">
        <UiButton
          v-for="t in tabs"
          :key="t.id"
          track="tool"
          :variant="view === t.id ? 'on' : 'default'"
          :aria-pressed="view === t.id ? 'true' : 'false'"
          @click="onView(t.id)"
        >{{ t.label }}</UiButton>
      </div>
      <span class="flex-1"></span>
      <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">{{ words }} 汉字 · {{ lineCount }} 行</span>
      <span
        class="text-[length:12px] leading-[1.5]"
        :class="dirty ? 'text-[color:var(--ink-warn)]' : 'text-[color:var(--ink-soft)]'"
      >{{ dirty ? dirtyText : savedText }}</span>
      <slot name="actions" />
    </div>

    <div class="ui-editor-panes" :class="isFill ? 'min-h-0 flex-1' : ''" :style="boxStyle">
      <div v-if="showEdit" class="flex min-h-0 min-w-0 flex-1 flex-col">
        <textarea
          ref="taRef"
          class="ui-editor-textarea"
          :class="editCls"
          :value="modelValue"
          :placeholder="placeholder"
          :aria-label="ariaLabel"
          spellcheck="false"
          @input="onInput"
          @scroll="onEditScroll"
        ></textarea>
      </div>
      <div
        v-if="showPreview"
        ref="previewRef"
        class="ui-editor-preview min-h-0 min-w-0 flex-1 overflow-auto rounded-[var(--r-sm)] border border-solid border-[color:var(--paper-rule)] bg-[var(--paper)] p-[12px] font-[family-name:var(--font-serif)] text-[length:15px] leading-[1.75] text-[color:var(--paper-ink)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--paper-seal)] [&>.md-content]:min-h-full"
        tabindex="0"
        aria-label="预览"
        @scroll="onPreviewScroll"
        @click="(e) => emit('preview-click', e)"
      >
        <div class="md-content md-paper" v-html="previewHtml"></div>
        <p v-if="!previewHtml" class="m-0 text-[length:13px] leading-[1.75] text-[color:var(--paper-muted)]">
          还没有可预览的内容。左边写点东西，这里会实时显示排版结果。
        </p>
      </div>
    </div>
  </div>
</template>
