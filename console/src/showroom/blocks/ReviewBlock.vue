<!--
  用途：审稿台整页样板——左操作区（工具轨：筛选页签 / 意见列表 / 处理决定） + 右引文（纸墨轨：章节原文与高亮段）；静态占位，不接真实数据。
  何时照抄：新建或迁移“审稿 / 校对 / 一致性检查”这类左意见列表 + 右原文引用的页面时整页照抄；逐字编辑正文用编辑台，批次台账用台账。
  必用：UiTabs / UiButton / UiBadge / UiCard / UiInput / UiEmptyState（../../components/ui/）；工具轨 13px 无衬线 + 1px 边 + 4px 网格；引文纸墨轨用 --font-serif + 15px / 1.75 + --paper / --paper-ink / --paper-rule / --paper-seal；字号只有 18 / 15 / 13 / 12 四档。
  尺寸与间距：顶栏高 44px、padding 16px；左操作区 360px、右引文 1fr（纸卡最大 720px，内边距 24px）；栏间距 12px；卡片间距 12px；所有间距为 4 的倍数；可点区 ≥ 28×28。
  能放：顶部工具栏、筛选页签、意见卡（严重度 + 标题 + 摘要）、处理决定（采纳 / 标记不处理 / 自定义意见）、章节标题与正文段落、当前意见对应的原文高亮、意见详情。
  不能放：真实审稿接口调用、项目读写、自动改写正文、作者真实素材专名、把正文放进工具轨、硬编码 hex、10–11px 字号。
  禁改：左操作区必须工具轨，右引文必须纸墨轨；意见卡与状态必须有文字（不能只靠颜色）；当前页签必须有 2px 内阴影选中态；空筛选结果必须有空态文案；正文不得低于 13px（本样板 15px）；焦点必须可见。
  可换：章节名、意见标题 / 摘要 / 状态 / 高亮段、示例正文、按钮文案；换文时保留栏宽、字号档、间距档、双轨分工与空态。
  参照真页：console/src/ReviewConsole.vue（只借结构：顶部操作区、意见卡列表、每条意见的采纳 / 评论 / 处理动作，不借 API、debounce、三份稿对照与任何业务数据）；console/src/ChapterDesk.vue 与 console/src/ChapterEditor.vue 的阅读排版（只借 15px / 1.75 与段首缩进；不借编辑/批注逻辑）；console/src/App.vue 的审稿页签外壳（只借工具栏层次，不借旧样式值）。
-->
<template>
  <div class="flex h-full min-h-0 flex-col bg-[var(--bg)]" data-showroom-block="review">
    <header class="flex h-[44px] shrink-0 items-center gap-[12px] border-b border-[var(--border)] bg-[var(--card)] px-[16px]">
      <h1 class="text-[length:15px] font-semibold leading-[1.4]">审稿台</h1>
      <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">《雾港核心》 · 第 2 章 雾港遗址</span>
      <span class="flex-1"></span>
      <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">静态占位 · 不接审稿接口</span>
      <UiButton variant="ghost" track="tool" @click="note = '已导出审稿意见（占位）'">导出意见</UiButton>
      <UiButton variant="primary" track="tool" @click="note = '已开始运行审查（占位）'">运行审查</UiButton>
    </header>

    <div class="flex min-h-0 flex-1">
      <!-- 左：操作区（工具轨） -->
      <aside class="flex w-[360px] shrink-0 flex-col border-r border-[var(--border)] bg-[var(--card)]" aria-label="审稿操作区">
        <div class="px-[12px] pt-[12px]">
          <UiTabs v-model="filter" :items="filterTabs" track="tool" label="审稿意见筛选" />
        </div>
        <div class="flex min-h-0 flex-1 flex-col gap-[8px] overflow-auto p-[12px]">
          <button
            v-for="(f, i) in filtered"
            :key="f.id"
            type="button"
            :class="findingCls(f)"
            :aria-pressed="f.id === currentId ? 'true' : 'false'"
            @click="selectFinding(f.id)"
          >
            <span class="flex items-center gap-[8px]">
              <UiBadge :variant="f.badge" track="tool">{{ f.severity }}</UiBadge>
              <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">{{ f.kind }} · 第 {{ f.para + 1 }} 段</span>
              <span class="flex-1"></span>
              <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">{{ f.stateLabel }}</span>
            </span>
            <span class="mt-[8px] block text-[length:13px] font-semibold leading-[1.5]">{{ f.title }}</span>
            <span class="mt-[4px] block text-[length:13px] leading-[1.5] text-[color:var(--ink-soft)]">{{ f.desc }}</span>
          </button>
          <UiEmptyState v-if="!filtered.length" track="tool">
            这个筛选下没有审稿意见。切回“全部”看看，或重新运行审查。
          </UiEmptyState>
        </div>

        <UiCard v-if="currentFinding" variant="tool" flush class="m-[12px] p-[12px]" title="处理决定" :note="currentFinding.title">
          <UiField label="自定义意见（占位，不发送）" hint="写清“哪一句、怎么改”，下次审查才可核对。" track="tool">
            <UiInput v-model="comment" variant="tool" multiline :rows="2" class="min-h-[72px]" aria-label="自定义审稿意见" />
          </UiField>
          <div class="mt-[8px] flex flex-wrap items-center gap-[8px]">
            <UiButton variant="primary" track="tool" @click="decide('已采纳该意见（占位）')">采纳意见</UiButton>
            <UiButton variant="default" track="tool" @click="decide('已标记不处理（占位）')">标记不处理</UiButton>
            <span v-if="note" class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">{{ note }}</span>
          </div>
        </UiCard>
      </aside>

      <!-- 右：引文（纸墨轨） -->
      <section class="flex min-w-0 flex-1 flex-col gap-[8px] overflow-auto px-[24px] py-[16px]" aria-label="引文区">
        <div class="flex items-center gap-[8px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
          <span>引文 · 纸墨轨</span>
          <span class="h-[16px] w-[1px] bg-[var(--border)]" aria-hidden="true"></span>
          <span v-if="currentFinding">当前高亮：第 {{ currentFinding.para + 1 }} 段 · {{ currentFinding.kind }}</span>
        </div>
        <UiCard variant="paper" flush class="h-fit w-full max-w-[720px] self-center">
          <div class="mb-[20px] flex items-start gap-[12px] border-b border-[color:var(--paper-rule)] pb-[16px]">
            <div class="flex min-w-0 flex-1 flex-col gap-[4px]">
              <div class="font-[family-name:var(--font-serif)] text-[length:12px] leading-[1.5] text-[color:var(--paper-muted)]">《雾港核心》 · 第 2 章</div>
              <h2 class="font-[family-name:var(--font-serif)] text-[length:18px] font-semibold leading-[1.5]">雾港遗址</h2>
            </div>
            <span
              class="inline-flex h-[28px] w-[28px] shrink-0 items-center justify-center rounded-[4px] border border-[color:var(--paper-seal)] font-[family-name:var(--font-serif)] text-[length:15px] font-semibold leading-none text-[color:var(--paper-seal)]"
              aria-hidden="true"
            >审</span>
          </div>

          <div class="flex flex-col gap-[16px] font-[family-name:var(--font-serif)] text-[length:15px] leading-[1.75] text-[color:var(--paper-ink)]">
            <p
              v-for="(para, i) in paras"
              :key="i"
              class="[text-indent:2em]"
              data-body-text="true"
              :class="currentFinding && currentFinding.para === i ? 'rounded-[4px] bg-[var(--paper-wash)]' : ''"
            >{{ para }}</p>
          </div>

          <div v-if="currentFinding" class="mt-[20px] border-t border-[color:var(--paper-rule)] pt-[16px]">
            <div class="font-[family-name:var(--font-serif)] text-[length:15px] leading-[1.75] text-[color:var(--paper-ink)]">
              <span class="text-[color:var(--paper-seal)] font-semibold">审稿意见</span>：{{ currentFinding.advice }}
            </div>
            <div class="mt-[8px] font-[family-name:var(--font-serif)] text-[length:12px] leading-[1.5] text-[color:var(--paper-muted)]">
              引文只读；改不改、怎么改由作者决定。采纳意见只会写进审稿记录，不会直接改正文。
            </div>
          </div>
        </UiCard>
      </section>
    </div>
  </div>
</template>

<script setup>
import { computed, ref } from "vue";
import UiBadge from "../../components/ui/UiBadge.vue";
import UiButton from "../../components/ui/UiButton.vue";
import UiCard from "../../components/ui/UiCard.vue";
import UiEmptyState from "../../components/ui/UiEmptyState.vue";
import UiField from "../../components/ui/UiField.vue";
import UiInput from "../../components/ui/UiInput.vue";
import UiTabs from "../../components/ui/UiTabs.vue";

const paras = [
  "潮声压着船坞外的石阶，沈砚把手里的机关匣合上，回头看了一眼雾里亮起的灯。遗址入口比记忆里低矮，门楣上的雾港印记被盐风磨去了一半。",
  "“你确定是这里？”程砧问。沈砚没有答话，只把掌心贴到门侧的石槽上，指尖传来一阵极轻的震动，像是地底有什么东西翻了个身。",
  "门内忽然亮起一圈幽蓝色的纹路，七锁回环的轮廓沿着墙壁依次展开。雾里有人吹了一声短哨，玄翎卫的灯从两侧合拢过来。",
];

const findings = ref([
  {
    id: "f1",
    title: "对白密度偏高",
    desc: "连续两段以对话推进，建议补一句动作或环境描写。",
    severity: "提示",
    badge: "warn",
    kind: "节奏",
    para: 1,
    state: "open",
    stateLabel: "待处理",
    advice: "保留“你确定是这里？”这一句，后半句可补一个动作细节，别让对话悬空。",
  },
  {
    id: "f2",
    title: "长旁白压缩",
    desc: "第 3 段背景交代偏长，可删去重复的“三年前”。",
    severity: "建议",
    badge: "bad",
    kind: "行文",
    para: 2,
    state: "open",
    stateLabel: "待处理",
    advice: "把“三年前”只留一处，其余用动作带出。",
  },
  {
    id: "f3",
    title: "设定名一致",
    desc: "“七锁回环”“雾港核心”写法一致，无问题。",
    severity: "通过",
    badge: "ok",
    kind: "一致性",
    para: 0,
    state: "done",
    stateLabel: "已处理",
    advice: "这一项不需要动作。",
  },
  {
    id: "f4",
    title: "视角漂移",
    desc: "末段从沈砚视角切到玄翎卫，确认是否刻意。",
    severity: "提示",
    badge: "warn",
    kind: "视角",
    para: 2,
    state: "open",
    stateLabel: "待处理",
    advice: "若有意切视角，补一句转场；若无意，改回沈砚能听见 / 看见的写法。",
  },
]);

const filter = ref("all");
const filterTabs = computed(() => {
  const all = findings.value;
  return [
    { id: "all", label: "全部", count: all.length },
    { id: "open", label: "待处理", count: all.filter((f) => f.state === "open").length },
    { id: "done", label: "已处理", count: all.filter((f) => f.state === "done").length },
  ];
});
const filtered = computed(() => {
  if (filter.value === "all") return findings.value;
  return findings.value.filter((f) => f.state === filter.value);
});

const currentId = ref("f1");
const currentFinding = computed(() => findings.value.find((f) => f.id === currentId.value) || null);
const comment = ref("");
const note = ref("");

function selectFinding(id) {
  currentId.value = id;
  note.value = "";
}

function decide(text) {
  note.value = text;
}

function findingCls(f) {
  const active = f.id === currentId.value;
  return [
    "flex w-full flex-col rounded-[var(--r-sm)] border border-solid p-[12px] text-left text-[color:var(--ink)]",
    "focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]",
    active
      ? "border-[color:var(--accent-ink)] bg-[var(--field-on)]"
      : "border-[color:var(--border)] bg-[var(--field)] hover:bg-[var(--field-hover)]",
  ].join(" ");
}
</script>
