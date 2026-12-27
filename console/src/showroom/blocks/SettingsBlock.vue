<!--
  用途：设置表单整页样板（工具轨）——左侧分组导航 + 右侧两栏设置卡（预算与止烧 / 素材与归并 / 文风预设 / 导出 / 引擎与模型）；静态占位，不接真实数据。
  何时照抄：新建或迁移“设置 / 项目 / 导出 / 文风”这类左侧分组 + 右侧表单卡片的页面时整页照抄；只读台账用台账，审稿操作用审稿台。
  必用：UiCard / UiField / UiInput / UiTabs / UiButton / UiBadge（../../components/ui/）；只走主题变量（--bg / --card / --field / --field-inset / --field-head / --field-hover / --ink / --muted / --border / --accent* / --ok / --warn / --bad；纸墨轨 --paper* 不用于本页）；字号只有 18 / 15 / 13 / 12 四档。
  尺寸与间距：顶栏高 44px、padding 16px；左导航 200px、右表单区 1fr（两列卡片，列间距 12px、卡间距 12px）；卡片内边距 12px；表单行间距 8px；控件高 32px；间距只取 4 / 8 / 12 / 16 / 24；可点区 ≥ 28×28。
  能放：左侧分组导航、预算与止烧、素材归并与批大小、文风预设与作者风格笔记、导出格式、引擎与模型卡片、保存 / 恢复默认。
  不能放：真实设置写入接口、项目切换 / 归档、模型 Key 或渠道配置、作者真实素材专名、未保存拦截逻辑、硬编码 hex、10–11px 字号。
  禁改：所有表单行必须是 UiField（label → 控件 → hint / error 三段）；主操作一屏一个（保存设置）；危险 / 重置动作放次位；控件必须有文字名或 aria-label；选中态不许只用浅底描边；焦点必须可见。
  可换：分组名、字段名 / 说明 / 示例值、预设名、引擎卡文案、导出格式名；换字段时保留左导航 + 两栏卡片结构、字号 / 间距档与 UiField 三段结构。
  参照真页：console/src/App.vue 的“设置”页签（只借分组与“预算与止烧 / 引擎与模型 / 外观与更新”的卡片结构，不借写接口与业务状态）；console/src/StylePanel.vue 的“文风”页签（只借 tabs-sub 子页签与表单分区，不借业务字段与旧样式值）；console/src/WritingPresetsPanel.vue（只借写作预设块的结构）；console/src/VaultDirsPanel.vue（只借目录设置的字段排布，不借读写逻辑）。
-->
<template>
  <div class="flex h-full min-h-0 flex-col bg-[var(--bg)]" data-showroom-block="settings">
    <header class="flex h-[44px] shrink-0 items-center gap-[12px] border-b border-[var(--border)] bg-[var(--card)] px-[16px]">
      <h1 class="text-[length:15px] font-semibold leading-[1.4]">设置表单</h1>
      <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">《雾港核心》 · 设置 / 导出 / 文风 · 静态占位</span>
      <span class="flex-1"></span>
      <span v-if="notice" class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">{{ notice }}</span>
      <UiButton variant="default" track="tool" @click="resetSample">恢复默认</UiButton>
      <UiButton variant="primary" track="tool" @click="notice = '已保存（占位，不写盘）'">保存设置</UiButton>
    </header>

    <div class="flex min-h-0 flex-1 gap-[12px] p-[16px]">
      <!-- 左：分组导航 -->
      <nav class="flex w-[200px] shrink-0 flex-col gap-[4px]" aria-label="设置分组">
        <button
          v-for="g in groups"
          :key="g.id"
          type="button"
          :class="navCls(g.id)"
          :aria-current="pane === g.id ? 'page' : undefined"
          @click="goSection(g.id)"
        >{{ g.label }}</button>
        <span class="flex-1"></span>
        <p class="px-[12px] py-[8px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
          设置只影响这本书；试试改完点“保存设置”，这里不会真的写盘。
        </p>
      </nav>

      <!-- 右：两栏设置卡 -->
      <div class="min-h-0 flex-1 overflow-auto">
        <div class="grid grid-cols-2 items-start gap-[12px]">
          <UiCard id="set-budget" variant="tool" flush class="p-[12px]" title="预算与止烧" note="订阅引擎下只看 token">
            <div class="flex flex-col gap-[8px]">
              <UiField label="单轮 token 上限" hint="本 run 累计输入 + 输出；越界值会被拒绝并说清区间。" required track="tool">
                <UiInput v-model.number="tokenLimit" type="number" variant="tool" aria-label="单轮 token 上限" />
              </UiField>
              <UiField label="单章字数区间（汉字）" hint="只数汉字；出厂默认 4000–7200。" track="tool">
                <div class="grid grid-cols-2 gap-[8px]">
                  <UiInput v-model.number="minWords" type="number" variant="tool" aria-label="单章字数下限" />
                  <UiInput v-model.number="maxWords" type="number" variant="tool" aria-label="单章字数上限" />
                </div>
              </UiField>
            </div>
          </UiCard>

          <UiCard id="set-merge" variant="tool" flush class="p-[12px]" title="素材与归并" note="批次">
            <div class="flex flex-col gap-[8px]">
              <UiField label="单批素材字符上限" hint="超过就按文件分批，上一批输出作为下一批的累计稿。" track="tool">
                <UiInput v-model.number="batchChars" type="number" variant="tool" aria-label="单批素材字符上限" />
              </UiField>
              <div class="flex items-center gap-[12px]">
                <div class="flex min-w-0 flex-1 flex-col gap-[4px]">
                  <span class="text-[length:13px] leading-[1.5] text-[color:var(--ink-soft)]">归并前先读旧设定集</span>
                  <span class="text-[length:13px] leading-[1.5]">关闭时下一轮会从空设定集重来（占位）。</span>
                </div>
                <UiButton
                  variant="default"
                  track="tool"
                  :aria-pressed="mergeReadsOld ? 'true' : 'false'"
                  @click="mergeReadsOld = !mergeReadsOld"
                >{{ mergeReadsOld ? "已开启" : "已关闭" }}</UiButton>
              </div>
            </div>
          </UiCard>

          <UiCard id="set-style" variant="tool" flush class="p-[12px]" title="文风" note="预设 + 作者笔记">
            <div class="flex flex-col gap-[8px]">
              <div>
                <div class="mb-[4px] text-[length:13px] leading-[1.5] text-[color:var(--ink-soft)]">写作预设</div>
                <UiTabs v-model="preset" :items="presetTabs" track="tool" label="写作预设" />
              </div>
              <UiField label="作者风格笔记" hint="留空就按预设走；写在这里的要求优先。" track="tool">
                <UiInput
                  v-model="styleNote"
                  variant="tool"
                  multiline
                  :rows="3"
                  class="min-h-[96px]"
                  aria-label="作者风格笔记"
                />
              </UiField>
            </div>
          </UiCard>

          <UiCard id="set-export" variant="tool" flush class="p-[12px]" title="导出" note="成品形态">
            <div class="flex flex-col gap-[8px]">
              <div>
                <div class="mb-[4px] text-[length:13px] leading-[1.5] text-[color:var(--ink-soft)]">导出格式</div>
                <UiTabs v-model="exportKind" :items="exportTabs" track="tool" label="导出格式" />
              </div>
              <UiField label="成品文件名" hint="只写书名，扩展名由导出步骤补。" track="tool">
                <UiInput v-model="exportName" variant="tool" aria-label="成品文件名" />
              </UiField>
            </div>
          </UiCard>

          <UiCard id="set-engine" variant="tool" flush class="col-span-2 p-[12px]" title="引擎与模型" note="模型与渠道由 DSH 决定">
            <div class="grid grid-cols-2 gap-[12px]">
              <div class="flex flex-col gap-[8px] rounded-[var(--r-sm)] border border-[color:var(--accent-ink)] bg-[var(--field-on)] p-[12px]">
                <div class="flex items-center gap-[8px]">
                  <span class="text-[length:13px] font-semibold leading-[1.5]">dsh</span>
                  <UiBadge variant="accent" track="tool">唯一执行层</UiBadge>
                  <span class="flex-1"></span>
                  <UiBadge variant="ok" track="tool">当前</UiBadge>
                </div>
                <p class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
                  模型调用全部交给 DSH；墨坊只发任务书、只收产物。不存 Key，不配渠道。
                </p>
              </div>
              <div class="flex flex-col gap-[8px] rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field)] p-[12px]">
                <div class="flex items-center gap-[8px]">
                  <span class="text-[length:13px] font-semibold leading-[1.5]">self</span>
                  <UiBadge variant="neutral" track="tool">零 token</UiBadge>
                </div>
                <p class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
                  只出任务书、不调模型；你自己写产物再续跑。切到这里不花钱，但每一步要你亲自做。
                </p>
              </div>
            </div>
          </UiCard>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref } from "vue";
import UiBadge from "../../components/ui/UiBadge.vue";
import UiButton from "../../components/ui/UiButton.vue";
import UiCard from "../../components/ui/UiCard.vue";
import UiField from "../../components/ui/UiField.vue";
import UiInput from "../../components/ui/UiInput.vue";
import UiTabs from "../../components/ui/UiTabs.vue";

const groups = [
  { id: "budget", label: "预算与止烧" },
  { id: "merge", label: "素材与归并" },
  { id: "style", label: "文风" },
  { id: "export", label: "导出" },
  { id: "engine", label: "引擎与模型" },
];
const pane = ref("budget");
const notice = ref("");

function navCls(id) {
  const active = id === pane.value;
  return [
    "h-[36px] w-full cursor-pointer rounded-[var(--r-sm)] border border-solid px-[12px] text-left font-[family-name:inherit] text-[length:13px] leading-[1.5]",
    "focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]",
    active
      ? "border-[color:var(--accent-ink)] bg-[var(--field-on)] font-semibold text-[color:var(--ink)]"
      : "border-transparent bg-transparent text-[color:var(--ink-soft)] hover:bg-[var(--field-hover)] hover:text-[color:var(--ink)]",
  ].join(" ");
}

function goSection(id) {
  pane.value = id;
  const hit = document.getElementById(`set-${id}`);
  if (hit && hit.scrollIntoView) hit.scrollIntoView({ block: "start", behavior: "smooth" });
}

const tokenLimit = ref(10000000);
const minWords = ref(4000);
const maxWords = ref(7200);
const batchChars = ref(220000);
const mergeReadsOld = ref(true);

const preset = ref("cold");
const presetTabs = [
  { id: "cold", label: "冷峻克制" },
  { id: "soft", label: "细腻抒情" },
  { id: "oral", label: "口语叙事" },
];
const styleNote = ref("多用短句，少用形容词；对话要带一点盐风味的硬气。");

const exportKind = ref("word");
const exportTabs = [
  { id: "word", label: "Word 成品" },
  { id: "md", label: "Markdown 初稿" },
];
const exportName = ref("雾港核心");

function resetSample() {
  tokenLimit.value = 10000000;
  minWords.value = 4000;
  maxWords.value = 7200;
  batchChars.value = 220000;
  mergeReadsOld.value = true;
  preset.value = "cold";
  styleNote.value = "多用短句，少用形容词；对话要带一点盐风味的硬气。";
  exportKind.value = "word";
  exportName.value = "雾港核心";
  notice.value = "已恢复示例默认值（占位）";
}
</script>
