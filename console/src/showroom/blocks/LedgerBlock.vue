<!--
  用途：台账整页样板（工具轨）——顶部汇总 + 筛选页签 / 搜索 + 素材台账表格（UiTable）+ 选中行详情与回执；静态占位，不接真实数据。
  何时照抄：新建或迁移“素材台账 / 审阅账本 / 设定清单”这类清单 + 筛选 + 行详情 + 只读回执的页面时整页照抄；逐字读正文用编辑台，意见流转用审稿台。
  必用：UiTabs / UiInput / UiTable / UiBadge / UiButton / UiCard / UiEmptyState（../../components/ui/）；只走主题变量（--bg / --card / --field / --field-inset / --field-head / --field-hover / --ink / --muted / --border / --accent* / --ink-ok / --ink-bad / --ink-warn）；字号只有 18 / 15 / 13 / 12 四档。
  尺寸与间距：顶栏高 44px、padding 16px；汇总条四格 gap 8px；工具行 padding 12px 16px；主区表格 1fr + 详情 320px（栏间距 12px）；卡片内边距 12px；行/卡间距 8 / 12px；间距只取 4 的倍数；可点区 ≥ 28×28。
  能放：汇总数字、筛选页签、搜索框、素材台账表格（文件名 / 类型 / 裁决 / 批次 / 查看）、选中行详情、回执摘要、空态。
  不能放：真实素材文件名（只能取 examples/sample-book 或新造虚构名）、项目写盘、AI 初筛 / 归并调用、作者真实素材专名、把表格做成卡片堆、硬编码 hex、10–11px 字号。
  禁改：表头必须有浅底（--field-head），行悬停与选中可辨；状态必须“徽标 + 文字”；空表必须给空态文案（不得只写 0）；读不到必须说“读不到”；表内操作必须有文字名；焦点必须可见。
  可换：书名、素材文件名（限虚构白名单）、类型、裁决、批次、摘要、详情文案；换数据时保留四格汇总、三栏结构（工具行 / 表格 / 详情）与字号 / 间距档。
  参照真页：console/src/App.vue 的“素材”页签与“设定”页签（只借素材页的筛选 / 搜索 / 文件清单与设定页的条目裁决结构，不借任何接口与业务状态）；console/src/ParagraphPoolPanel.vue（只借“搜索框 + 下拉筛选 + 结果列表 + 空态说明”的排布，不借旧样式值）；console/src/ReviewLedgerPanel.vue（只借“台账清单 + 选中章看详情 + 只读不回写”的边界，不借七维分数与业务字段）；docs/agents/material-ledger.md 的“文件是内容真源，台账只记裁决与证据”。
-->
<template>
  <div class="flex h-full min-h-0 flex-col bg-[var(--bg)]" data-showroom-block="ledger">
    <header class="flex h-[44px] shrink-0 items-center gap-[12px] border-b border-[var(--border)] bg-[var(--card)] px-[16px]">
      <h1 class="text-[length:15px] font-semibold leading-[1.4]">台账</h1>
      <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">《雾港核心》 · 素材台账 · 静态占位</span>
      <span class="flex-1"></span>
      <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">19 张素材卡 · 本页截取 {{ rows.length }} 张</span>
      <UiButton variant="default" track="tool" @click="notice = '只读台账：判定改动仍在素材页完成（占位）'">查看归并说明</UiButton>
    </header>

    <div class="flex shrink-0 gap-[8px] px-[16px] pb-[8px] pt-[12px]">
      <div v-for="s in summary" :key="s.label" class="flex min-w-0 flex-1 flex-col gap-[4px] rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--card)] px-[12px] py-[8px]">
        <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">{{ s.label }}</span>
        <span class="text-[length:18px] font-semibold leading-[1.4]" :class="s.cls">{{ s.value }}</span>
      </div>
    </div>

    <div class="flex min-h-0 flex-1 gap-[12px] px-[16px] pb-[16px]">
      <!-- 主区：工具行 + 表格 -->
      <section class="flex min-w-0 flex-1 flex-col rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--card)]" aria-label="素材台账清单">
        <div class="flex flex-wrap items-center gap-[12px] border-b border-[var(--border)] px-[12px] py-[8px]">
          <UiTabs v-model="filter" :items="filterTabs" track="tool" label="素材裁决筛选" />
          <span class="flex-1"></span>
          <div class="w-[220px]">
            <UiInput v-model="query" variant="tool" placeholder="搜索文件名…" aria-label="搜索素材文件名" />
          </div>
        </div>
        <div class="min-h-0 flex-1 overflow-auto p-[12px]">
          <UiTable
            :columns="columns"
            :rows="filteredRows"
            row-key="id"
            variant="tool"
            :row-class="rowClass"
          >
            <template #cell-state="{ row }">
              <UiBadge :variant="row.badge" track="tool">{{ row.state }}</UiBadge>
            </template>
            <template #cell-batch="{ row }">
              <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">{{ row.batch }}</span>
            </template>
            <template #cell-ops="{ row }">
              <UiButton
                variant="ghost"
                track="tool"
                :aria-label="`查看${row.name}`"
                @click="selectRow(row.id)"
              >查看</UiButton>
            </template>
            <template #empty>
              <UiEmptyState track="tool">
                {{ query ? `没有匹配“${query}”的素材。清空搜索词再试。` : "这个筛选下没有素材。切回“全部”看看。" }}
              </UiEmptyState>
            </template>
          </UiTable>
          <div v-if="selected" class="mt-[12px] rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field-inset)] px-[12px] py-[8px] text-[length:13px] leading-[1.5]">
            <b>当前查看：{{ selected.name }}</b>
            <span class="ml-[8px] text-[length:12px] text-[color:var(--ink-soft)]">{{ selected.type }} · {{ selected.state }} · {{ selected.batch }}</span>
          </div>
        </div>
      </section>

      <!-- 右：详情 + 回执 + 空态 -->
      <aside class="flex w-[320px] shrink-0 flex-col gap-[12px]" aria-label="台账详情">
        <UiCard v-if="selected" variant="tool" flush class="p-[12px]" title="裁决详情" :note="selected.name">
          <div class="flex flex-wrap items-center gap-[8px]">
            <UiBadge :variant="selected.badge" track="tool">{{ selected.state }}</UiBadge>
            <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">{{ selected.type }} · {{ selected.batch }}</span>
          </div>
          <p class="mt-[8px] text-[length:13px] leading-[1.5]">{{ selected.reason }}</p>
          <p class="mt-[8px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">证据：{{ selected.evidence }}</p>
        </UiCard>

        <UiCard variant="tool" flush class="p-[12px]" title="本批回执" note="只读">
          <ul class="flex flex-col gap-[4px] text-[length:13px] leading-[1.5]">
            <li v-for="(line, i) in receipt" :key="i" class="flex gap-[8px]">
              <span class="shrink-0 text-[color:var(--ink-ok)]" aria-hidden="true">·</span>
              <span>{{ line }}</span>
            </li>
          </ul>
        </UiCard>

        <UiEmptyState track="tool">
          没有被否决仍引用的条目。否决后，阶段 1 不会再把它送进模型。
        </UiEmptyState>

        <div v-if="notice" class="rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field-inset)] px-[12px] py-[8px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
          {{ notice }}
        </div>
      </aside>
    </div>
  </div>
</template>

<script setup>
import { computed, ref } from "vue";
import UiBadge from "../../components/ui/UiBadge.vue";
import UiButton from "../../components/ui/UiButton.vue";
import UiCard from "../../components/ui/UiCard.vue";
import UiEmptyState from "../../components/ui/UiEmptyState.vue";
import UiInput from "../../components/ui/UiInput.vue";
import UiTable from "../../components/ui/UiTable.vue";
import UiTabs from "../../components/ui/UiTabs.vue";

const rows = ref([
  {
    id: 1,
    name: "沈砚_角色卡.md",
    type: "人物",
    state: "已采纳",
    badge: "ok",
    batch: "第 1 批",
    reason: "角色卡信息完整，直接进入设定集“人物”条目。",
    evidence: "沈砚 · 落魄机关术师（静态占位）",
  },
  {
    id: 2,
    name: "程砧_角色卡.md",
    type: "人物",
    state: "已采纳",
    badge: "ok",
    batch: "第 1 批",
    reason: "与边城守卫队的关系清楚，无冲突。",
    evidence: "程砧 · 边城守卫队长（静态占位）",
  },
  {
    id: 3,
    name: "机关术_概念卡.md",
    type: "概念",
    state: "待裁决",
    badge: "warn",
    batch: "第 1 批",
    reason: "与“灵气读数”口径有两处相近描述，需要作者定哪一条为准。",
    evidence: "机关术 · 以铜针与齿轮驱动灵力（静态占位）",
  },
  {
    id: 4,
    name: "玄翎卫_组织卡.md",
    type: "组织",
    state: "已采纳",
    badge: "ok",
    batch: "第 2 批",
    reason: "组织层级与朝廷暗卫的关系一致。",
    evidence: "玄翎卫 · 朝廷暗卫（静态占位）",
  },
  {
    id: 5,
    name: "雾港核心_概念卡.md",
    type: "概念",
    state: "待裁决",
    badge: "warn",
    batch: "第 2 批",
    reason: "“三年前失控”的表述与老师封印线冲突，需并入同一解释。",
    evidence: "雾港核心 · 被封印的远古装置（静态占位）",
  },
  {
    id: 6,
    name: "边城废屋_场景卡.md",
    type: "场景",
    state: "已否决",
    badge: "bad",
    batch: "第 1 批",
    reason: "作者已否决：与后面要用的“船坞入口”重复，保留后者的场景卡。",
    evidence: "边城废屋 · 已否决（静态占位）",
  },
]);

const filter = ref("all");
const query = ref("");
const selectedId = ref(1);
const notice = ref("");

const filterTabs = computed(() => [
  { id: "all", label: "全部", count: rows.value.length },
  { id: "ok", label: "已采纳", count: rows.value.filter((r) => r.state === "已采纳").length },
  { id: "warn", label: "待裁决", count: rows.value.filter((r) => r.state === "待裁决").length },
  { id: "bad", label: "已否决", count: rows.value.filter((r) => r.state === "已否决").length },
]);

const filteredRows = computed(() => {
  const q = query.value.trim();
  return rows.value.filter((r) => {
    const stateOk = filter.value === "all" || r.badge === filter.value;
    const qOk = !q || r.name.includes(q) || r.type.includes(q);
    return stateOk && qOk;
  });
});

const selected = computed(() => rows.value.find((r) => r.id === selectedId.value) || null);

const summary = computed(() => [
  { label: "本页素材", value: rows.value.length },
  { label: "已采纳", value: rows.value.filter((r) => r.state === "已采纳").length, cls: "text-[color:var(--ink-ok)]" },
  { label: "待裁决", value: rows.value.filter((r) => r.state === "待裁决").length, cls: "text-[color:var(--ink-warn)]" },
  { label: "已否决", value: rows.value.filter((r) => r.state === "已否决").length, cls: "text-[color:var(--ink-bad)]" },
]);

const receipt = [
  "进模型：5 张（4 张采纳 / 1 张待裁决）",
  "被否决挡掉：1 张",
  "没有任何可追溯产出：示例中没有（静态占位）",
];

const columns = [
  { key: "name", label: "素材文件", width: "36%" },
  { key: "type", label: "类型", width: "14%" },
  { key: "state", label: "裁决", width: "18%" },
  { key: "batch", label: "批次", width: "16%" },
  { key: "ops", label: "操作", width: "16%" },
];

function selectRow(id) {
  selectedId.value = id;
  notice.value = "";
}

function rowClass(row) {
  return row.id === selectedId.value ? "bg-[var(--field-on)]" : "";
}
</script>
