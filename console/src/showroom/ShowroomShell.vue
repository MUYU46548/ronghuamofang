<!--
  用途：墨坊界面样板房的承载壳——顶部只放品牌、六块切换（UiTabs 工具轨）、10 套主题下拉、上一块 / 下一块；
        地址即文件，一屏只挂一块。
  何时照抄：不要照抄承载壳；它只服务样板房。业务页面按页类去 blocks/ 里选一块照抄。
  必用：UiTabs（../components/ui/UiTabs.vue）、UiButton（../components/ui/UiButton.vue）、themes.js；
        token 全部走 style.css 的 --bg / --card / --field / --ink / --muted / --border / --accent。
  尺寸与间距：顶栏高 48px、padding 16px、控件高 32px；间距只取 4 / 8 / 12 / 16；可点区 ≥ 28×28。
  能放：品牌（绒花墨坊 · 界面样板房）、六块页签、主题下拉（10 套）、上一块 / 下一块、一块内容。
  不能放：侧栏、总览、搜索、业务数据、生产环境入口、旧页菜单项。
  禁改：只在开发模式挂载（main.js 的 import.meta.env.DEV 守卫）；主题只切 10 套既有主题；
        不 import App.vue / apiBase / 业务组件；源文件路径与 README.md 的地址表保持一致。
  可换：品牌副标题、上一块 / 下一块文案、主题记忆键。
  参照真页：无（承载壳另起；只沿用 App.vue 的 theme-* / is-dark 写法与 --mono 类语义令牌口径）。
-->
<template>
  <div
    class="flex h-screen flex-col overflow-hidden bg-[var(--bg)] text-[color:var(--ink)]"
    data-showroom-shell="true"
  >
    <header
      class="flex h-[48px] shrink-0 items-center gap-[12px] border-b border-[var(--border)] bg-[var(--card)] px-[16px]"
    >
      <div class="flex min-w-0 shrink-0 items-center gap-[8px]">
        <span
          class="inline-flex h-[24px] w-[24px] items-center justify-center rounded-[4px] bg-[var(--ink)] font-[family-name:var(--font-serif)] text-[length:15px] font-semibold leading-none text-[color:var(--bg)]"
          aria-hidden="true"
        >样</span>
        <div class="flex min-w-0 flex-col">
          <span class="font-[family-name:var(--font-serif)] text-[length:15px] font-semibold leading-[1.2]">绒花墨坊 · 界面样板房</span>
          <span class="text-[length:12px] leading-[1.2] text-[color:var(--ink-soft)]">开发模式 · 静态占位</span>
        </div>
      </div>

      <UiTabs
        class="min-w-0 flex-1"
        :model-value="current.id"
        :items="tabs"
        track="tool"
        label="样板房分区"
        @update:model-value="go"
      />

      <div class="flex shrink-0 items-center gap-[8px]">
        <label for="showroom-theme" class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">主题</label>
        <select
          id="showroom-theme"
          class="h-[32px] rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--field)] pl-[8px] pr-[24px] font-[family-name:inherit] text-[length:13px] leading-[1.5] text-[color:var(--ink)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
          :value="showroomTheme"
          aria-label="切换主题"
          @change="onThemeChange"
        >
          <option v-for="t in THEMES" :key="t.id" :value="t.id">{{ t.name }}（{{ t.mode }}）</option>
        </select>
        <UiButton variant="ghost" track="tool" :disabled="!prev" @click="goPrev">上一块</UiButton>
        <UiButton variant="ghost" track="tool" :disabled="!next" @click="goNext">下一块</UiButton>
      </div>
    </header>

    <main class="min-h-0 flex-1 overflow-hidden">
      <component :is="current.component" />
    </main>
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref } from "vue";
import UiTabs from "../components/ui/UiTabs.vue";
import UiButton from "../components/ui/UiButton.vue";
import { THEMES, showroomTheme, setShowroomTheme } from "./themes.js";
import CatalogBlock from "./blocks/CatalogBlock.vue";
import EditorBlock from "./blocks/EditorBlock.vue";
import ReviewBlock from "./blocks/ReviewBlock.vue";
import LedgerBlock from "./blocks/LedgerBlock.vue";
import RunBlock from "./blocks/RunBlock.vue";
import SettingsBlock from "./blocks/SettingsBlock.vue";

const BLOCKS = [
  { id: "catalog", label: "控件目录", path: "console/src/showroom/blocks/CatalogBlock.vue", component: CatalogBlock },
  { id: "editor", label: "编辑台", path: "console/src/showroom/blocks/EditorBlock.vue", component: EditorBlock },
  { id: "review", label: "审稿台", path: "console/src/showroom/blocks/ReviewBlock.vue", component: ReviewBlock },
  { id: "ledger", label: "台账", path: "console/src/showroom/blocks/LedgerBlock.vue", component: LedgerBlock },
  { id: "run", label: "运行台", path: "console/src/showroom/blocks/RunBlock.vue", component: RunBlock },
  { id: "settings", label: "设置表单", path: "console/src/showroom/blocks/SettingsBlock.vue", component: SettingsBlock },
];

const tabs = BLOCKS.map((b) => ({ id: b.id, label: b.label }));
const SHOWROOM_RE = /^#\/showroom(\/|$)/;

function parseHash() {
  const raw = window.location.hash || "";
  const rest = raw.replace(/^#\/showroom\/?/, "").split("?")[0].replace(/\/+$/, "");
  const hit = BLOCKS.find((b) => b.id === rest);
  return hit ? hit.id : "catalog";
}

const routeId = ref(parseHash());
const current = computed(() => BLOCKS.find((b) => b.id === routeId.value) || BLOCKS[0]);
const currentIndex = computed(() => BLOCKS.findIndex((b) => b.id === current.value.id));
const prev = computed(() => BLOCKS[currentIndex.value - 1] || null);
const next = computed(() => BLOCKS[currentIndex.value + 1] || null);

function go(id) {
  if (!BLOCKS.some((b) => b.id === id)) return;
  if (routeId.value === id && window.location.hash.includes(id)) return;
  window.location.hash = `#/showroom/${id}`;
}

function goPrev() {
  if (prev.value) go(prev.value.id);
}

function goNext() {
  if (next.value) go(next.value.id);
}

function onThemeChange(e) {
  setShowroomTheme(e.target.value);
}

function onHashChange() {
  if (!SHOWROOM_RE.test(window.location.hash || "")) return;
  routeId.value = parseHash();
}

onMounted(() => {
  setShowroomTheme(showroomTheme.value);
  window.addEventListener("hashchange", onHashChange);
});

onUnmounted(() => window.removeEventListener("hashchange", onHashChange));
</script>
