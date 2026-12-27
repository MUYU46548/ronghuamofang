<!--
  用途：运行台整页样板（工具轨）——顶部当前状态卡（当前阶段 / 下一步 / token 用量 / 进度条）+ 左侧八阶段列表 + 右侧写作讨论（消息流 + 输入）；静态占位，不接真实数据。
  何时照抄：新建或迁移“流水线 / 运行进度 / 写作讨论”这类状态卡 + 阶段清单 + 侧边会话的页面时整页照抄；台账类用台账，逐字编辑用编辑台。
  必用：UiCard / UiBadge / UiButton / UiInput（../../components/ui/）；只走主题变量（--bg / --card / --field / --field-inset / --field-head / --field-hover / --ink / --muted / --border / --accent / --accent-soft / --accent-ink / --ok / --warn / --bad）；字号只有 18 / 15 / 13 / 12 四档。
  尺寸与间距：顶栏高 44px、padding 16px；状态卡内边距 12px；主区左侧阶段清单一栏 + 右侧讨论 360px（栏间距 12px）；阶段行 padding 8px 0；卡片内边距 12px；间距只取 4 / 8 / 12 / 16；可点区 ≥ 28×28。
  能放：运行状态徽标、当前阶段、下一步、token 用量与进度条、八阶段状态行、阶段动作、写作讨论消息流、讨论输入与发送。
  不能放：真实流水线接口、项目读写、开始 / 取消 / 审批调用、作者真实素材专名、把进度写成假百分比、硬编码 hex、10–11px 字号。
  禁改：当前状态卡固定“当前阶段 / 下一步 / token 用量 / 进度条”四项；阶段行必须“序号方块 + 阶段名 + 说明 + 状态徽标”；状态必须文字 + 颜色；讨论输入必须有 aria-label；空态必须有文案；焦点必须可见。
  可换：书名、阶段名 / 说明 / 状态、token 数字、进度百分比、讨论消息与发送者、按钮文案；换数据时保留布局与字号 / 间距档。
  参照真页：console/src/App.vue 的“流水线”页（只借“当前状态”卡的当前阶段 / 下一步 / token 用量上限 / 进度条结构，以及阶段行的序号方块 + 状态徽标；不借任何接口、审批与业务状态）；console/src/DiscussBookPanel.vue 的“讨论列表 + 会话 + 输入”结构（只借书级讨论的会话区与输入框，不借线程切换、定稿、压缩、并进规格书等业务）；console/src/DiscussThreadPanel.vue 的消息块层级（只借“发送者 + 时间 + 正文”的消息行）。
-->
<template>
  <div class="flex h-full min-h-0 flex-col bg-[var(--bg)]" data-showroom-block="run">
    <header class="flex h-[44px] shrink-0 items-center gap-[12px] border-b border-[var(--border)] bg-[var(--card)] px-[16px]">
      <h1 class="text-[length:15px] font-semibold leading-[1.4]">运行台</h1>
      <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">《雾港核心》 · 流水线 / 写作讨论 · 静态占位</span>
      <span class="flex-1"></span>
      <UiButton variant="default" track="tool" @click="notice = '已请求暂停后处理（占位）'">暂停后处理</UiButton>
      <UiButton variant="primary" track="tool" @click="notice = '已请求继续运行（占位）'">继续运行</UiButton>
    </header>

    <div class="flex min-h-0 flex-1 flex-col gap-[12px] p-[16px]">
      <UiCard variant="tool" flush class="p-[12px]">
        <div class="flex flex-wrap items-center gap-[16px]">
          <div class="flex items-center gap-[8px]">
            <UiBadge variant="accent" track="tool">运行中</UiBadge>
            <div class="flex flex-col gap-[4px]">
              <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">当前阶段</span>
              <span class="text-[length:15px] font-semibold leading-[1.4]">第 4 阶段 · 逐章写作</span>
            </div>
          </div>
          <span class="h-[28px] w-[1px] bg-[var(--border)]" aria-hidden="true"></span>
          <div class="flex flex-col gap-[4px]">
            <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">下一步</span>
            <span class="text-[length:13px] leading-[1.5]">继续写第 3 章 · 还剩 1 章</span>
          </div>
          <span class="flex-1"></span>
          <div class="flex flex-col gap-[4px] text-right">
            <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">token 用量上限</span>
            <span class="text-[length:13px] leading-[1.5] font-semibold">42.6 万 / 1000 万（4.3%）</span>
          </div>
        </div>
        <div class="mt-[8px] h-[8px] w-full overflow-hidden rounded-[4px] bg-[var(--accent-soft)]" aria-hidden="true">
          <div class="h-full w-[62%] rounded-[4px] bg-[var(--accent)]"></div>
        </div>
        <div class="mt-[8px] flex flex-wrap items-center gap-[8px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
          <span>整本进度 62%（已完成 3 / 8 个阶段；进行中的章节也计入）</span>
          <span v-if="notice" class="text-[color:var(--ink-accent)]">{{ notice }}</span>
        </div>
      </UiCard>

      <div class="flex min-h-0 flex-1 gap-[12px]">
        <!-- 阶段列表（工具轨） -->
        <section class="flex min-h-0 flex-1 flex-col rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--card)] p-[12px]" aria-label="流水线阶段">
          <div class="mb-[4px] flex items-baseline gap-[8px]">
            <h2 class="text-[length:15px] font-semibold leading-[1.4]">阶段进度</h2>
            <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">8 个阶段 · 3 个已完成</span>
          </div>
          <div class="flex min-h-0 flex-1 flex-col overflow-auto">
            <div
              v-for="(s, i) in stages"
              :key="s.no"
              class="flex items-center gap-[12px] border-b border-[var(--border)] px-[4px] py-[8px] last:border-b-0"
              :class="s.active ? 'bg-[var(--field-on)]' : ''"
            >
              <span
                class="inline-flex h-[28px] w-[28px] shrink-0 items-center justify-center rounded-[4px] bg-[var(--accent-soft)] text-[length:13px] font-bold leading-none text-[color:var(--chip-ink)]"
                aria-hidden="true"
              >{{ s.no }}</span>
              <div class="flex min-w-0 flex-1 flex-col gap-[4px]">
                <div class="flex items-center gap-[8px]">
                  <span class="text-[length:13px] font-semibold leading-[1.5]">{{ s.name }}</span>
                  <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">{{ s.sub }}</span>
                </div>
                <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">{{ s.desc }}</span>
              </div>
              <UiBadge :variant="s.badge" track="tool">{{ s.state }}</UiBadge>
              <UiButton
                v-if="s.action"
                variant="ghost"
                track="tool"
                @click="notice = '占位：打开编辑台（不切页）'"
              >{{ s.action }}</UiButton>
            </div>
          </div>
        </section>

        <!-- 写作讨论（工具轨） -->
        <section class="flex min-h-0 w-[360px] shrink-0 flex-col" aria-label="写作讨论">
          <UiCard variant="tool" flush class="flex min-h-0 flex-1 flex-col p-[12px]" title="写作讨论" note="书级 · 3 条">
            <div class="flex min-h-0 flex-1 flex-col gap-[8px] overflow-auto">
              <div
                v-for="(m, i) in messages"
                :key="i"
                class="flex flex-col gap-[4px] rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field-inset)] px-[12px] py-[8px]"
              >
                <div class="flex items-center gap-[8px]">
                  <span class="text-[length:12px] font-semibold leading-[1.5]">{{ m.from }}</span>
                  <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">{{ m.at }}</span>
                </div>
                <p class="text-[length:13px] leading-[1.5]">{{ m.text }}</p>
              </div>
            </div>
            <div class="mt-[8px] flex shrink-0 flex-col gap-[8px] border-t border-[var(--border)] pt-[8px]">
              <UiInput
                v-model="draft"
                variant="tool"
                multiline
                :rows="2"
                class="min-h-[72px]"
                placeholder="写给写作助手的讨论…"
                aria-label="写作讨论输入"
              />
              <div class="flex items-center gap-[8px]">
                <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">只在书级讨论里用，不属于任何一章</span>
                <span class="flex-1"></span>
                <UiButton variant="default" track="tool" :disabled="!draft.trim()" @click="sendDraft">发送</UiButton>
              </div>
            </div>
          </UiCard>
        </section>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref } from "vue";
import UiBadge from "../../components/ui/UiBadge.vue";
import UiButton from "../../components/ui/UiButton.vue";
import UiCard from "../../components/ui/UiCard.vue";
import UiInput from "../../components/ui/UiInput.vue";

const stages = [
  { no: 1, name: "素材归并", sub: "19 张素材卡 → 设定集", desc: "设定集已生成，可随时查看。", state: "已完成", badge: "ok", action: "" },
  { no: 2, name: "全书大纲", sub: "5 卷 · 已审批", desc: "作者已签字，后面不会再自动改。", state: "已审批", badge: "ok", action: "" },
  { no: 3, name: "分章大纲", sub: "3 章 · 已审批", desc: "第 3 章目标已下发到写作。", state: "已审批", badge: "ok", action: "" },
  { no: 4, name: "逐章写作", sub: "第 2 / 3 章 · 进行中", desc: "正在写第 2 章；写完后交给审查。", state: "进行中", badge: "accent", action: "打开编辑台", active: true },
  { no: 5, name: "逐批审查", sub: "等第 3 章写完", desc: "审查会先出意见，再等你确认。", state: "未开始", badge: "neutral", action: "" },
  { no: 6, name: "精修", sub: "等审查完成", desc: "只改你已经采纳的意见。", state: "未开始", badge: "neutral", action: "" },
  { no: 7, name: "合并成书", sub: "等精修完成", desc: "按章顺序合并，保留备份。", state: "未开始", badge: "neutral", action: "" },
  { no: 8, name: "导出 Word", sub: "等合并完成", desc: "按模板出 Word，可在成品里打开。", state: "未开始", badge: "neutral", action: "" },
];

const messages = ref([
  { from: "作者", at: "10:12", text: "沈砚在雾港遗址不要一次就把七锁回环讲透，留一半给第 3 章。" },
  { from: "写作助手", at: "10:14", text: "收到。第 2 章只写纹路亮起与玄翎卫出现，不解释锁环的来历。" },
  { from: "作者", at: "10:15", text: "对，老师的线索也先藏住，别提前说破。" },
]);
const draft = ref("");
const notice = ref("");

function sendDraft() {
  const text = draft.value.trim();
  if (!text) return;
  messages.value.push({ from: "作者", at: "刚刚", text });
  draft.value = "";
  notice.value = "已发送到讨论（占位，不调模型）";
}
</script>
