<!--
  用途：编辑台整页样板——顶部工具条 + 三栏（左章列表工具轨 / 中间正文纸墨轨 / 右侧检查器工具轨）；静态占位，不接真实数据。
  何时照抄：新建或迁移“章节编辑 / 审阅台（编辑态）”这类左列表 + 正文 + 右侧依据的页面时整页照抄；只读查看用审稿台，表格类用台账。
  必用：UiButton / UiCard / UiInput / UiBadge / UiEmptyState（../../components/ui/）；工具轨 13px 无衬线 + 1px 边 + 4px 网格；纸墨轨用 --font-serif + 15px / 1.75 + --paper / --paper-ink / --paper-muted / --paper-rule / --paper-seal；字号只有 18 / 15 / 13 / 12 四档。
  尺寸与间距：工具条高 44px、padding 16px；左栏 220px、右栏 280px、中栏 1fr（纸卡最大 680px，内边距 24px）；栏间距与卡片间距 12px；正文段间距 16px；所有间距为 4 的倍数；可点区 ≥ 28×28。
  能放：上一章 / 下一章、章节搜索、章列表（状态点 + 字数）、正文标题与段落、纸墨轨标注动作、检查器（本章状态 / 写作依据 / 出场设定 / 批注空态）、保存草稿。
  不能放：真实章文件读写、API 调用、项目切换、未保存拦截逻辑、作者真实素材专名、全屏正文铺满工具轨、硬编码 hex、10–11px 字号。
  禁改：左列表与右检查器必须工具轨，中间正文必须纸墨轨；段首缩进 2em、行高 1.75；正文不得低于 13px（本样板 15px）；可点元素必须有文字名与焦点 outline；空态必须有文案；不把读不到写成 0。
  可换：书名、章名、段落正文、字数与状态、检查器各块的标题与示例值；换章文案时保留三栏宽度、字号档、间距档与双轨分工。
  参照真页：console/src/ChapterDesk.vue（只借三栏结构：左章列表 + 中正文 + 右写作依据；借章状态三色点与“左 / 中 / 右”层级，不借 API 加载、未保存拦截、localStorage 栏宽记忆与任何业务数据）；console/src/ChapterEditor.vue（只借正文纸墨化排版：15px / 1.75、段首缩进、右侧检查器分块；不借编辑器组件、批注/精修逻辑、旧样式值）；console/src/App.vue 的系列章节工具栏（只借“上一章 / 下一章 / 保存草稿”的排布）。
-->
<template>
  <div class="flex h-full min-h-0 flex-col bg-[var(--bg)]" data-showroom-block="editor">
    <header class="flex h-[44px] shrink-0 items-center gap-[8px] border-b border-[var(--border)] bg-[var(--card)] px-[16px]">
      <UiButton variant="ghost" track="tool" :disabled="currentIndex <= 0" @click="step(-1)">上一章</UiButton>
      <UiButton variant="ghost" track="tool" :disabled="currentIndex >= chapters.length - 1" @click="step(1)">下一章</UiButton>
      <span class="h-[16px] w-[1px] bg-[var(--border)]" aria-hidden="true"></span>
      <span class="text-[length:13px] font-semibold leading-[1.5]">第 {{ chapter.n }} 章</span>
      <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">《雾港核心》 · 第一卷 · 共 {{ chapters.length }} 章</span>
      <span class="flex-1"></span>
      <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">{{ chapter.words }} 汉字 · {{ savedText }}</span>
      <UiButton variant="primary" track="tool" @click="saveDraft">保存草稿</UiButton>
    </header>

    <div class="flex min-h-0 flex-1">
      <!-- 左：章列表（工具轨） -->
      <aside class="flex w-[220px] shrink-0 flex-col border-r border-[var(--border)] bg-[var(--card)]">
        <div class="flex items-baseline justify-between gap-[8px] px-[12px] pb-[8px] pt-[12px]">
          <h2 class="text-[length:15px] font-semibold leading-[1.4]">章节</h2>
          <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">{{ chapters.length }} 章</span>
        </div>
        <div class="px-[12px] pb-[8px]">
          <UiInput
            v-model="query"
            variant="tool"
            placeholder="搜索章名或章号…"
            class="placeholder:text-[color:var(--ink-soft)]"
            aria-label="搜索章节"
          />
        </div>
        <nav class="flex min-h-0 flex-1 flex-col gap-[4px] overflow-auto px-[8px] pb-[12px]" aria-label="章节列表">
          <button
            v-for="c in filteredChapters"
            :key="c.n"
            type="button"
            :class="chapterCls(c.n)"
            :aria-current="c.n === chapter.n ? 'true' : undefined"
            @click="selectChapter(c.n)"
          >
            <span class="mt-[4px] h-[8px] w-[8px] shrink-0 rounded-[4px]" :class="dotCls(c.status)" aria-hidden="true"></span>
            <span class="flex min-w-0 flex-1 flex-col gap-[4px] text-left">
              <span class="block truncate text-[length:13px] font-semibold leading-[1.5]">第 {{ c.n }} 章 {{ c.title }}</span>
              <span class="block truncate text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">{{ c.statusLabel }} · {{ c.words }} 汉字</span>
            </span>
          </button>
          <UiEmptyState v-if="!filteredChapters.length" track="tool">
            没有匹配“{{ query }}”的章节。清空搜索词再试。
          </UiEmptyState>
        </nav>
        <div class="border-t border-[var(--border)] px-[12px] py-[8px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
          《雾港核心》 · 示例书 · 静态占位
        </div>
      </aside>

      <!-- 中：正文（纸墨轨） -->
      <section class="flex min-w-0 flex-1 justify-center overflow-auto px-[24px] py-[20px]" aria-label="正文编辑区">
        <UiCard variant="paper" flush class="h-fit w-full max-w-[680px]">
          <div class="mb-[20px] flex items-start gap-[12px] border-b border-[color:var(--paper-rule)] pb-[16px]">
            <div class="flex min-w-0 flex-1 flex-col gap-[4px]">
              <div class="font-[family-name:var(--font-serif)] text-[length:12px] leading-[1.5] text-[color:var(--paper-muted)]">《雾港核心》 · 第 {{ chapter.n }} 章</div>
              <h1 class="font-[family-name:var(--font-serif)] text-[length:18px] font-semibold leading-[1.5]">{{ chapter.title }}</h1>
            </div>
            <span
              class="inline-flex h-[28px] w-[28px] shrink-0 items-center justify-center rounded-[4px] border border-[color:var(--paper-seal)] font-[family-name:var(--font-serif)] text-[length:15px] font-semibold leading-none text-[color:var(--paper-seal)]"
              aria-hidden="true"
            >稿</span>
          </div>

          <div class="flex flex-col gap-[16px] font-[family-name:var(--font-serif)] text-[length:15px] leading-[1.75] text-[color:var(--paper-ink)]">
            <p
              v-for="(para, i) in chapter.paras"
              :key="i"
              class="[text-indent:2em]"
              data-body-text="true"
            >{{ para }}</p>
          </div>

          <div class="mt-[20px] flex flex-wrap items-center gap-[8px] border-t border-[color:var(--paper-rule)] pt-[16px]">
            <UiButton variant="default" track="paper" @click="markText = '已选中第 2 段（占位）'">标注此句</UiButton>
            <UiButton variant="primary" track="paper" @click="markText = '已引用到审稿台（占位）'">引用到审稿</UiButton>
            <UiButton variant="ghost" track="paper" @click="markText = ''">收起</UiButton>
            <span v-if="markText" class="font-[family-name:var(--font-serif)] text-[length:15px] leading-[1.75] text-[color:var(--paper-muted)]">{{ markText }}</span>
          </div>
        </UiCard>
      </section>

      <!-- 右：检查器（工具轨） -->
      <aside class="flex w-[280px] shrink-0 flex-col gap-[12px] overflow-auto border-l border-[var(--border)] bg-[var(--card)] p-[12px]" aria-label="检查器">
        <UiCard variant="tool" flush class="p-[12px]" title="本章状态" note="静态占位">
          <div class="grid grid-cols-2 gap-[8px] text-[length:13px] leading-[1.5]">
            <div class="flex flex-col gap-[4px]">
              <span class="text-[length:12px] text-[color:var(--ink-soft)]">稿层</span>
              <UiBadge :variant="chapter.badge" track="tool">{{ chapter.statusLabel }}</UiBadge>
            </div>
            <div class="flex flex-col gap-[4px]">
              <span class="text-[length:12px] text-[color:var(--ink-soft)]">汉字</span>
              <span class="font-semibold">{{ chapter.words }}</span>
            </div>
            <div class="flex flex-col gap-[4px]">
              <span class="text-[length:12px] text-[color:var(--ink-soft)]">段落</span>
              <span class="font-semibold">{{ chapter.paras.length }}</span>
            </div>
            <div class="flex flex-col gap-[4px]">
              <span class="text-[length:12px] text-[color:var(--ink-soft)]">批注</span>
              <span class="font-semibold">{{ chapter.notes }}</span>
            </div>
          </div>
        </UiCard>

        <UiCard variant="tool" flush class="p-[12px]" title="写作依据" note="本章大纲">
          <p class="text-[length:13px] leading-[1.5]">
            {{ chapter.goal }}
          </p>
          <ul class="mt-[8px] flex flex-col gap-[4px] text-[length:13px] leading-[1.5] text-[color:var(--ink-soft)]">
            <li v-for="(item, i) in chapter.beats" :key="i" class="flex gap-[8px]">
              <span class="shrink-0 text-[color:var(--ink-ok)]" aria-hidden="true">✓</span>
              <span>{{ item }}</span>
            </li>
          </ul>
        </UiCard>

        <UiCard variant="tool" flush class="p-[12px]" title="出场设定" note="本章">
          <div class="flex flex-wrap gap-[4px]">
            <UiBadge v-for="name in chapter.cast" :key="name" variant="accent" track="tool">{{ name }}</UiBadge>
          </div>
        </UiCard>

        <UiEmptyState track="tool">
          还没有针对这一段的批注。选中正文一句，再点“标注此句”。
        </UiEmptyState>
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

const chapters = [
  {
    n: 1,
    title: "边城来客",
    status: "ok",
    badge: "ok",
    statusLabel: "润色稿已就绪",
    words: "3,842",
    notes: 2,
    goal: "程砧带着老师的旧信找上沈砚，逼他动身去雾港。",
    beats: ["废屋里的机关匣给出线索", "程砧亮出守卫队调令", "信上留着封印印记"],
    cast: ["沈砚", "程砧"],
    paras: [
      "雨停在半夜。边城的石板路还湿着，灯笼在风里轻轻打转，像是有人隔着雾在数更。沈砚把最后一根铜针收进匣中，听见门外有靴子踩过水洼的声音。",
      "“沈师傅，开门。”程砧的声音隔着门板传进来，不高，却压住了整条巷子的风声，“玄翎卫的调令，你接不接都得看。”",
      "沈砚没有立刻动。他低头看了看桌上那封旧信，信角沾着一点暗色的泥，封印印记在灯下泛着冷光。那是三年前从雾港遗址带回来的东西，他不该留着。",
    ],
  },
  {
    n: 2,
    title: "雾港遗址",
    status: "warn",
    badge: "warn",
    statusLabel: "只有检查稿",
    words: "3,517",
    notes: 4,
    goal: "两人进雾港遗址找到封印遗迹，玄翎卫出现。",
    beats: ["灵力读数异常", "核心舱有七锁回环痕迹", "玄翎卫截住去路"],
    cast: ["沈砚", "程砧", "玄翎卫"],
    paras: [
      "潮声压着船坞外的石阶，沈砚把手里的机关匣合上，回头看了一眼雾里亮起的灯。遗址入口比记忆里低矮，门楣上的雾港印记被盐风磨去了一半。",
      "“你确定是这里？”程砧问。沈砚没有答话，只把掌心贴到门侧的石槽上，指尖传来一阵极轻的震动，像是地底有什么东西翻了个身。",
      "门内忽然亮起一圈幽蓝色的纹路，七锁回环的轮廓沿着墙壁依次展开。雾里有人吹了一声短哨，玄翎卫的灯从两侧合拢过来。",
    ],
  },
  {
    n: 3,
    title: "七锁回环",
    status: "neutral",
    badge: "neutral",
    statusLabel: "只有原稿",
    words: "1,204",
    notes: 0,
    goal: "沈砚明白老师以身封印核心，继承其意志重封。",
    beats: ["遗言与封印术式对上", "放下“是自己失控”的旧念", "重新封印雾港核心"],
    cast: ["沈砚", "程砧", "祝鹤川"],
    paras: [
      "七道锁环一明一暗地转着，沈砚看见老师留下的最后一笔刻痕。那笔迹他太熟了——每个转折都在说：不是你的错，是我选的。",
    ],
  },
];

const currentN = ref(1);
const query = ref("");
const savedText = ref("上次保存 2 分钟前");
const markText = ref("");

const currentIndex = computed(() => chapters.findIndex((c) => c.n === currentN.value));
const chapter = computed(() => chapters[currentIndex.value] || chapters[0]);
const filteredChapters = computed(() => {
  const q = query.value.trim();
  if (!q) return chapters;
  return chapters.filter((c) => `第${c.n}章 ${c.title}`.includes(q) || c.title.includes(q) || String(c.n) === q);
});

function selectChapter(n) {
  currentN.value = n;
  markText.value = "";
}

function step(delta) {
  const next = currentN.value + delta;
  const hit = chapters.find((c) => c.n === next);
  if (hit) {
    currentN.value = next;
    markText.value = "";
  }
}

function saveDraft() {
  savedText.value = "刚刚已保存（占位）";
}

function dotCls(status) {
  if (status === "ok") return "bg-[var(--ok)]";
  if (status === "warn") return "bg-[var(--warn)]";
  return "bg-[var(--border)]";
}

function chapterCls(n) {
  const active = n === currentN.value;
  return [
    "flex w-full min-h-[52px] items-start gap-[8px] rounded-[var(--r-sm)] border border-solid px-[8px] py-[8px] font-[family-name:inherit] text-left",
    "focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]",
    active
      ? "border-[color:var(--accent-ink)] bg-[var(--field-on)] text-[color:var(--ink)]"
      : "border-transparent bg-transparent text-[color:var(--ink)] hover:bg-[var(--field-hover)]",
  ].join(" ");
}
</script>
