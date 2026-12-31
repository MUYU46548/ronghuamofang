<!--
  用途：控件目录——两轨并排查标准：10 套主题色板与常用令牌、4 档字号、4px 间距与圆角、状态色、Button / Input / Tabs / 表格 / 表单 / 弹窗 / 空态 / 加载 / 错误；每节写“该用 / 不该用”。
  何时照抄：接到界面任务先读它查标准；写页面时按页类从编辑台 / 审稿台 / 台账 / 运行台 / 设置表单五块里选一块整页照抄，不整页照抄目录。
  必用：UiButton / UiInput / UiTabs / UiTable / UiField / UiBadge / UiDialog / UiEmptyState（../../components/ui/）、themes.js（../themes.js）；颜色只用 theme-* 变量（--bg / --card / --field / --field-inset / --ink / --muted / --accent / --accent-ink / --border / --ok / --warn / --bad / --ink-ok / --ink-bad / --ink-warn / --paper*）；字号只有 18 / 15 / 13 / 12 四档。
  尺寸与间距：四栏 280 / 340 / 1fr / 1fr（`grid-cols-[280px_340px_minmax(0,1fr)_minmax(0,1fr)]`）；栏间距 12px、节内 padding 12px、节间距 12px；间距只取 4 / 8 / 12 / 16 / 24 / 32；可点区 ≥ 28×28；圆角只用 4 / --r-sm 8 / --r-lg 12。
  能放：主题切换与色板、字号、间距圆角、状态色、两轨 Button / Input / Tabs、表格、表单、弹窗入口、空态、加载、错误，以及每节的“该用 / 不该用”。
  不能放：业务组件、store / API / 真实数据、新增基座控件、硬编码 hex、10–11px 或第 5 档字号、侧栏 / 长滚动导航、直角引号。
  禁改：字号只许 18 / 15 / 13 / 12；正文（15px 纸墨 / 13px 工具）不得低于 13；间距只许 4 的倍数；颜色只许主题变量；每节必须保留“该用 / 不该用”；两轨并排展示不得合并成一套；主题切换只走 themes.js 的 10 套既有主题。
  可换：目录标题、示例文案与表格行、样本文段；换示例时保留令牌名、字号档、间距档、组件尺寸与“该用 / 不该用”的写法。
  参照真页：console/src/App.vue 的主题选择块（只借 10 套主题清单与 theme-* / is-dark 写法）；console/src/StylePanel.vue 的 tabs-sub 页签与表单分区（只借分区结构）。目录本身另起，不 import 业务页。
-->
<template>
  <div class="h-full overflow-auto bg-[var(--bg)] p-[12px]" data-showroom-block="catalog">
    <div class="mb-[12px] flex flex-wrap items-baseline gap-x-[12px] gap-y-[4px]">
      <h1 class="text-[length:18px] font-semibold leading-[1.4]">界面控件目录</h1>
      <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">双轨：工具轨（无衬线 13 / 1.5）与纸墨轨（宋体 15 / 1.75）</span>
      <span class="flex-1"></span>
      <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">当前主题：{{ themeName }} · 静态占位，不接数据</span>
    </div>

    <div class="grid grid-cols-[280px_340px_minmax(0,1fr)_minmax(0,1fr)] items-start gap-[12px]">
      <!-- 第一栏：主题 + 状态色 -->
      <div class="flex min-w-0 flex-col gap-[12px]">
        <section class="rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--card)] p-[12px]">
          <div class="mb-[8px] flex items-baseline gap-[8px]">
            <h2 class="text-[length:15px] font-semibold leading-[1.4]">主题与色板</h2>
            <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">10 套主题 · 18 个常用令牌</span>
          </div>
          <div class="grid grid-cols-2 gap-[4px]">
            <button
              v-for="t in THEMES"
              :key="t.id"
              type="button"
              :class="themeChipCls(t.id)"
              :aria-pressed="t.id === showroomTheme ? 'true' : 'false'"
              :title="`切到${t.name}（${t.mode}色）`"
              @click="setShowroomTheme(t.id)"
            >{{ t.name }} · {{ t.mode }}</button>
          </div>
          <div class="mt-[8px] grid grid-cols-2 gap-x-[8px] gap-y-[4px]">
            <div v-for="tok in tokens" :key="tok.name" class="flex min-w-0 items-center gap-[4px]">
              <span
                class="h-[12px] w-[12px] shrink-0 rounded-[4px] border border-[color:var(--border)]"
                :style="{ background: `var(${tok.name})` }"
              ></span>
              <span class="truncate font-[family-name:var(--mono)] text-[length:12px] leading-[1.4] text-[color:var(--ink-soft)]" :title="`${tok.name} · ${tok.role}`">{{ tok.name }}</span>
            </div>
          </div>
          <p class="mt-[8px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
            <b class="text-[color:var(--ink-ok)]">该用</b> 主题语义令牌（底 / 字 / 强调 / 状态 / 纸墨）；
            <b class="text-[color:var(--ink-bad)]">不该用</b> 裸色值、另一套 --ui-* 命名层或只对亮色成立的近白底。
          </p>
        </section>

        <section class="rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--card)] p-[12px]">
          <div class="mb-[8px] flex items-baseline gap-[8px]">
            <h2 class="text-[length:15px] font-semibold leading-[1.4]">状态色</h2>
            <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">四色 · 文字必须随状态出现</span>
          </div>
          <div class="flex flex-wrap items-center gap-[8px]">
            <UiBadge variant="ok" track="tool">已完成</UiBadge>
            <UiBadge variant="warn" track="tool">待裁决</UiBadge>
            <UiBadge variant="bad" track="tool">失败</UiBadge>
            <UiBadge variant="accent" track="tool">进行中</UiBadge>
            <UiBadge variant="neutral" track="tool">未开始</UiBadge>
          </div>
          <p class="mt-[8px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
            <b class="text-[color:var(--ink-ok)]">该用</b> 语义色 + 文字（读不到就说“读不到”，不写 0）；
            <b class="text-[color:var(--ink-bad)]">不该用</b> 只靠颜色表达状态，或把失败画成待办。
          </p>
        </section>
      </div>

      <!-- 第二栏：字号 + 间距圆角 + Tabs + 加载 -->
      <div class="flex min-w-0 flex-col gap-[12px]">
        <section class="rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--card)] p-[12px]">
          <div class="mb-[8px] flex items-baseline gap-[8px]">
            <h2 class="text-[length:15px] font-semibold leading-[1.4]">字号</h2>
            <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">四档 · 正文不小于 13</span>
          </div>
          <div class="flex flex-col gap-[4px]">
            <div class="flex items-baseline justify-between gap-[8px]">
              <span class="font-[family-name:var(--font-serif)] text-[length:18px] font-semibold leading-[1.4]">雾港核心</span>
              <span class="shrink-0 text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">18 · 标题</span>
            </div>
            <div class="flex items-baseline justify-between gap-[8px]">
              <span class="font-[family-name:var(--font-serif)] text-[length:15px] leading-[1.75]">潮声压着船坞。</span>
              <span class="shrink-0 text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">15 · 纸墨正文 / 1.75</span>
            </div>
            <div class="flex items-baseline justify-between gap-[8px]">
              <span class="text-[length:13px] leading-[1.5]">第 12 章 · 待校对</span>
              <span class="shrink-0 text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">13 · 工具界面</span>
            </div>
            <div class="flex items-baseline justify-between gap-[8px]">
              <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">上次保存 2 分钟前</span>
              <span class="shrink-0 text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">12 · 辅助</span>
            </div>
          </div>
          <p class="mt-[8px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
            <b class="text-[color:var(--ink-ok)]">该用</b> 18 / 15 / 13 / 12 四档；纸墨正文 15 / 1.75，工具正文 13 / 1.5；
            <b class="text-[color:var(--ink-bad)]">不该用</b> 10–11px、第 5 档或无衬线做作品正文。
          </p>
        </section>

        <section class="rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--card)] p-[12px]">
          <div class="mb-[8px] flex items-baseline gap-[8px]">
            <h2 class="text-[length:15px] font-semibold leading-[1.4]">间距与圆角</h2>
            <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">4px 网格</span>
          </div>
          <div class="flex flex-wrap items-center gap-x-[12px] gap-y-[4px]">
            <span v-for="sp in spacingSteps" :key="sp" class="flex items-center gap-[4px]">
              <span class="block h-[8px] rounded-[4px] bg-[var(--accent-soft)]" :style="{ width: sp + 'px' }"></span>
              <span class="font-[family-name:var(--mono)] text-[length:12px] leading-[1.4] text-[color:var(--ink-soft)]">{{ sp }}</span>
            </span>
          </div>
          <div class="mt-[8px] flex items-center gap-[12px]">
            <span v-for="r in radii" :key="r.label" class="flex items-center gap-[4px]">
              <span class="block h-[24px] w-[24px] border border-[color:var(--border)] bg-[var(--field)]" :class="r.cls"></span>
              <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">{{ r.label }}</span>
            </span>
          </div>
          <p class="mt-[8px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
            <b class="text-[color:var(--ink-ok)]">该用</b> 4 / 8 / 12 / 16 / 24 / 32 与 4 / --r-sm / --r-lg；
            <b class="text-[color:var(--ink-bad)]">不该用</b> 6 / 10 / 13 / 15 这类散值。
          </p>
        </section>

        <section class="rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--card)] p-[12px]">
          <div class="mb-[8px] flex items-baseline gap-[8px]">
            <h2 class="text-[length:15px] font-semibold leading-[1.4]">Tabs</h2>
            <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">UiTabs · 两轨</span>
          </div>
          <div class="flex flex-col gap-[8px]">
            <div>
              <div class="mb-[4px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">工具轨 · 32px</div>
              <UiTabs v-model="toolTab" :items="toolTabs" track="tool" label="工具轨页签示例" />
            </div>
            <div>
              <div class="mb-[4px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">纸墨轨 · 40px</div>
              <UiTabs v-model="paperTab" :items="paperTabs" track="paper" label="纸墨轨页签示例" />
            </div>
          </div>
          <p class="mt-[8px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
            <b class="text-[color:var(--ink-ok)]">该用</b> 同层视图切换（正文 / 批注 / 版本）；焦点走 outline；
            <b class="text-[color:var(--ink-bad)]">不该用</b> 把页签当导航菜单，或把选中态只画成浅底描边。
          </p>
        </section>

        <section class="rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--card)] p-[12px]">
          <div class="mb-[8px] flex items-baseline gap-[8px]">
            <h2 class="text-[length:15px] font-semibold leading-[1.4]">加载</h2>
            <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">两轨</span>
          </div>
          <div class="flex flex-col gap-[8px]">
            <div class="flex items-center gap-[8px] rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field-inset)] px-[12px] py-[8px] text-[length:13px] leading-[1.5]">
              <span class="inline-block h-[16px] w-[16px] shrink-0 animate-spin rounded-full border-2 border-[color:var(--border)] border-t-[color:var(--accent)] motion-reduce:animate-none" aria-hidden="true"></span>
              <span>正在读取第 12 章…</span>
            </div>
            <div class="flex items-center gap-[8px] rounded-[var(--r-sm)] border border-[var(--paper-rule)] bg-[var(--paper)] px-[12px] py-[8px] font-[family-name:var(--font-serif)] text-[length:15px] leading-[1.75] text-[color:var(--paper-ink)]">
              <span class="inline-block h-[16px] w-[16px] shrink-0 animate-spin rounded-full border-2 border-[color:var(--paper-rule)] border-t-[color:var(--paper-seal)] motion-reduce:animate-none" aria-hidden="true"></span>
              <span>正在载入引文…</span>
            </div>
          </div>
          <p class="mt-[8px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
            <b class="text-[color:var(--ink-ok)]">该用</b> 说清正在等什么（哪一章 / 哪一份）；
            <b class="text-[color:var(--ink-bad)]">不该用</b> 只转圈不说话，或把加载写成 0。
          </p>
        </section>

        <section class="rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--card)] p-[12px]">
          <div class="mb-[8px] flex items-baseline gap-[8px]">
            <h2 class="text-[length:15px] font-semibold leading-[1.4]">滚动条</h2>
            <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">.scroll-slim</span>
          </div>
          <div class="scroll-slim h-[140px] overflow-auto rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field-inset)] p-[12px]">
            <p v-for="n in 8" :key="n" class="m-0 py-[4px] text-[length:13px] leading-[1.5] text-[color:var(--ink)]">
              第 {{ n }} 行：滚动条 10px 宽，滑块走主题灰半透明，鼠标悬停加深；深浅主题自动跟。
            </p>
          </div>
          <p class="mt-[8px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
            <b class="text-[color:var(--ink-ok)]">该用</b> 侧栏、长列表、抽屉里可滚动的内容统一加 <span class="font-[family-name:var(--mono)]">.scroll-slim</span>；
            <b class="text-[color:var(--ink-bad)]">不该用</b> 每处再写一份 ::-webkit-scrollbar，或同时写 scrollbar-width 把滑块样式吃掉。
          </p>
        </section>
      </div>

      <!-- 第三栏：Button + Input + 表单 + 弹窗 -->
      <div class="flex min-w-0 flex-col gap-[12px]">
        <section class="rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--card)] p-[12px]">
          <div class="mb-[8px] flex items-baseline gap-[8px]">
            <h2 class="text-[length:15px] font-semibold leading-[1.4]">Button</h2>
            <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">UiButton · 两轨</span>
          </div>
          <div class="flex flex-col gap-[8px]">
            <div>
              <div class="mb-[4px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">工具轨 · 32px</div>
              <div class="flex flex-wrap items-center gap-[8px]">
                <UiButton variant="default" track="tool">保存草稿</UiButton>
                <UiButton variant="primary" track="tool">继续写作</UiButton>
                <UiButton variant="ghost" track="tool">更多</UiButton>
                <UiButton variant="danger-ghost" track="tool">移除</UiButton>
              </div>
            </div>
            <div>
              <div class="mb-[4px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">纸墨轨 · 36px</div>
              <div class="flex flex-wrap items-center gap-[8px]">
                <UiButton variant="default" track="paper">标注此句</UiButton>
                <UiButton variant="primary" track="paper">引用到审稿</UiButton>
                <UiButton variant="ghost" track="paper">收起</UiButton>
              </div>
            </div>
          </div>
          <p class="mt-[8px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
            <b class="text-[color:var(--ink-ok)]">该用</b> 一屏一个主按钮；危险动作先描边、确认时才实心；
            <b class="text-[color:var(--ink-bad)]">不该用</b> 满屏同级主按钮、把可点元素做小于 28×28，或只放图标不留文字名。
          </p>
        </section>

        <section class="rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--card)] p-[12px]">
          <div class="mb-[8px] flex items-baseline gap-[8px]">
            <h2 class="text-[length:15px] font-semibold leading-[1.4]">Input</h2>
            <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">UiInput · 两轨</span>
          </div>
          <div class="flex flex-col gap-[8px]">
            <div>
              <div class="mb-[4px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">工具轨 · 32px</div>
              <UiInput v-model="sampleTitle" variant="tool" aria-label="章节标题示例" />
            </div>
            <div>
              <div class="mb-[4px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">纸墨轨 · 正文框</div>
              <UiInput v-model="samplePaper" variant="paper" multiline :rows="2" class="min-h-[72px]" aria-label="正文段落示例" />
            </div>
          </div>
          <p class="mt-[8px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
            <b class="text-[color:var(--ink-ok)]">该用</b> 工具输入 13px、纸墨正文框宋体 15 / 1.75、焦点可见；
            <b class="text-[color:var(--ink-bad)]">不该用</b> 白底写死白色、无 label / aria-label、把正文框做成 13px 无衬线。
          </p>
        </section>

        <section class="rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--card)] p-[12px]">
          <div class="mb-[8px] flex items-baseline gap-[8px]">
            <h2 class="text-[length:15px] font-semibold leading-[1.4]">表单</h2>
            <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">UiField + UiInput · 工具轨</span>
          </div>
          <div class="flex flex-col gap-[8px]">
            <UiField label="单章字数区间（汉字）" hint="只数汉字；出厂默认 4000–7200。" required track="tool">
              <div class="grid grid-cols-2 gap-[8px]">
                <UiInput v-model.number="minWords" type="number" variant="tool" aria-label="字数下限" />
                <UiInput v-model.number="maxWords" type="number" variant="tool" aria-label="字数上限" />
              </div>
            </UiField>
            <UiField label="单轮 token 上限" hint="止烧闸门；越界值会被拒绝并说清区间。" track="tool">
              <UiInput v-model.number="tokenLimit" type="number" variant="tool" aria-label="单轮 token 上限" />
            </UiField>
          </div>
          <p class="mt-[8px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
            <b class="text-[color:var(--ink-ok)]">该用</b> 标签 + 说明 / 错误 + 控件三段固定；
            <b class="text-[color:var(--ink-bad)]">不该用</b> 让用户猜单位，或把错误写成整页弹窗。
          </p>
        </section>

        <section class="rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--card)] p-[12px]">
          <div class="mb-[8px] flex items-baseline gap-[8px]">
            <h2 class="text-[length:15px] font-semibold leading-[1.4]">弹窗</h2>
            <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">UiDialog · 两轨入口</span>
          </div>
          <div class="flex flex-wrap items-center gap-[8px]">
            <UiButton variant="default" track="tool" @click="dlgTool = true">打开工具轨弹窗</UiButton>
            <UiButton variant="default" track="paper" @click="dlgPaper = true">打开纸墨弹窗</UiButton>
          </div>
          <p class="mt-[8px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
            <b class="text-[color:var(--ink-ok)]">该用</b> 应用内弹窗做二次确认，底部两键（取消 / 确认）；
            <b class="text-[color:var(--ink-bad)]">不该用</b> 原生 confirm、整页遮死或把不可逆动作放在第一下。
          </p>
        </section>
      </div>

      <!-- 第四栏：表格 + 空态 + 错误 -->
      <div class="flex min-w-0 flex-col gap-[12px]">
        <section class="rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--card)] p-[12px]">
          <div class="mb-[8px] flex items-baseline gap-[8px]">
            <h2 class="text-[length:15px] font-semibold leading-[1.4]">表格</h2>
            <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">UiTable · 工具轨 · 8/4</span>
          </div>
          <UiTable :columns="columns" :rows="rows" row-key="id" variant="tool" :row-class="rowClass">
            <template #cell-state="{ row }">
              <UiBadge :variant="row.tone" track="tool">{{ row.state }}</UiBadge>
            </template>
            <template #cell-ops="{ row }">
              <UiButton variant="ghost" track="tool" :aria-label="`查看${row.name}`" @click="openRow(row)">查看</UiButton>
            </template>
          </UiTable>
          <p class="mt-[8px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
            <b class="text-[color:var(--ink-ok)]">该用</b> 表头浅底、行悬停浅底、数值右对齐 / 状态有文字；
            <b class="text-[color:var(--ink-bad)]">不该用</b> 行高随内容乱跳、把按钮挤成图标、空表不给空态。
          </p>
        </section>

        <section class="rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--card)] p-[12px]">
          <div class="mb-[8px] flex items-baseline gap-[8px]">
            <h2 class="text-[length:15px] font-semibold leading-[1.4]">空态</h2>
            <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">UiEmptyState · 两轨</span>
          </div>
          <div class="flex flex-col gap-[8px]">
            <UiEmptyState track="tool">还没有章节记录。先跑阶段 4（逐章写作），或到章节页导入 Word 稿。</UiEmptyState>
            <UiEmptyState track="paper">这一章还没有可引用的段落。先把光标放进正文，选中一句再点“引用”。</UiEmptyState>
          </div>
          <p class="mt-[8px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
            <b class="text-[color:var(--ink-ok)]">该用</b> 原因 + 下一步动作，读不到就直说“读不到”；
            <b class="text-[color:var(--ink-bad)]">不该用</b> 空白页、只写 0，或拿加载中冒充空态。
          </p>
        </section>

        <section class="rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--card)] p-[12px]">
          <div class="mb-[8px] flex items-baseline gap-[8px]">
            <h2 class="text-[length:15px] font-semibold leading-[1.4]">错误</h2>
            <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">两轨 · 说清发生了什么</span>
          </div>
          <div class="flex flex-col gap-[8px]">
            <div class="rounded-[var(--r-sm)] border border-[color:var(--bad)] bg-[var(--field-inset)] px-[12px] py-[8px] text-[length:13px] leading-[1.5] text-[color:var(--ink-bad)]">
              读不到这一章的审稿意见（服务未响应）。可以重试，或先打开已有草稿。
            </div>
            <div class="rounded-[var(--r-sm)] border border-[color:var(--bad)] bg-[var(--paper)] px-[12px] py-[8px] font-[family-name:var(--font-serif)] text-[length:15px] leading-[1.75] text-[color:var(--ink-bad)]">
              这一章正文读不到。请确认文件还在，再重试。
            </div>
          </div>
          <p class="mt-[8px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
            <b class="text-[color:var(--ink-ok)]">该用</b> 原因 + 可做的下一步 + --ink-bad；
            <b class="text-[color:var(--ink-bad)]">不该用</b> 一句“出错啦”、吞掉错误，或把读不到写成 0。
          </p>
        </section>
      </div>
    </div>

    <UiDialog v-model="dlgTool" variant="tool" title="归并这一批素材？" width="420px">
      <p class="m-0 text-[length:13px] leading-[1.5]">
        会把“机关术_概念卡”“雾港核心_概念卡”等 8 张素材卡送进阶段 1；已有设定集先保留，成功后才替换。
      </p>
      <template #footer>
        <UiButton variant="default" track="tool" @click="dlgTool = false">取消</UiButton>
        <UiButton variant="primary" track="tool" @click="dlgTool = false">开始归并</UiButton>
      </template>
    </UiDialog>

    <UiDialog v-model="dlgPaper" variant="paper" title="把这段引文带进审稿？" width="460px">
      <p class="m-0">引文会随审稿意见一起保存；原文不会被改写，只记录“引用了哪一句”。</p>
      <template #footer>
        <UiButton variant="default" track="paper" @click="dlgPaper = false">先留着</UiButton>
        <UiButton variant="primary" track="paper" @click="dlgPaper = false">带去审稿</UiButton>
      </template>
    </UiDialog>
  </div>
</template>

<script setup>
import { computed, ref } from "vue";
import UiBadge from "../../components/ui/UiBadge.vue";
import UiButton from "../../components/ui/UiButton.vue";
import UiDialog from "../../components/ui/UiDialog.vue";
import UiEmptyState from "../../components/ui/UiEmptyState.vue";
import UiField from "../../components/ui/UiField.vue";
import UiInput from "../../components/ui/UiInput.vue";
import UiTable from "../../components/ui/UiTable.vue";
import UiTabs from "../../components/ui/UiTabs.vue";
import { THEMES, showroomTheme, setShowroomTheme } from "../themes.js";

const themeName = computed(() => {
  const hit = THEMES.find((t) => t.id === showroomTheme.value);
  return hit ? `${hit.name}（${hit.mode}）` : showroomTheme.value;
});

function themeChipCls(id) {
  const active = id === showroomTheme.value;
  return [
    "h-[28px] cursor-pointer truncate rounded-[var(--r-sm)] border border-solid px-[8px] font-[family-name:inherit] text-left text-[length:12px] leading-[1.5]",
    "focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]",
    active
      ? "border-[color:var(--accent-ink)] bg-[var(--field-on)] font-semibold text-[color:var(--ink)]"
      : "border-[color:var(--border)] bg-[var(--field)] text-[color:var(--ink-soft)] hover:bg-[var(--field-hover)] hover:text-[color:var(--ink)]",
  ].join(" ");
}

const tokens = [
  { name: "--bg", role: "页面底" },
  { name: "--card", role: "卡片 / 面板底" },
  { name: "--field", role: "控件底" },
  { name: "--field-inset", role: "弱化 / 只读底" },
  { name: "--ink", role: "主文字" },
  { name: "--muted", role: "次要文字" },
  { name: "--accent", role: "强调色块 / 描边" },
  { name: "--accent-strong", role: "主按钮底" },
  { name: "--accent-soft", role: "浅强调底" },
  { name: "--accent-ink", role: "强调色当文字" },
  { name: "--border", role: "1px 边" },
  { name: "--ok", role: "成功色块" },
  { name: "--warn", role: "警示色块" },
  { name: "--bad", role: "失败色块" },
  { name: "--paper", role: "纸墨暖底" },
  { name: "--paper-ink", role: "纸墨正文" },
  { name: "--paper-muted", role: "纸墨次要" },
  { name: "--paper-seal", role: "纸墨印记 / 边" },
];

const spacingSteps = [4, 8, 12, 16, 24, 32];
const radii = [
  { label: "4", cls: "rounded-[4px]" },
  { label: "r-sm 8", cls: "rounded-[var(--r-sm)]" },
  { label: "r-lg 12", cls: "rounded-[var(--r-lg)]" },
];

const toolTab = ref("body");
const toolTabs = [
  { id: "body", label: "正文" },
  { id: "notes", label: "批注", count: 3 },
  { id: "versions", label: "版本" },
];
const paperTab = ref("quote");
const paperTabs = [
  { id: "quote", label: "摘录" },
  { id: "source", label: "考据" },
  { id: "review", label: "评语" },
];

const sampleTitle = ref("第 12 章 雾港来客");
const samplePaper = ref("潮声压着船坞外的石阶，沈砚把手里的机关匣合上，回头看了一眼雾里亮起的灯。");
const minWords = ref(4000);
const maxWords = ref(7200);
const tokenLimit = ref(10000000);

const columns = [
  { key: "name", label: "章节", width: "46%" },
  { key: "state", label: "状态", width: "28%" },
  { key: "ops", label: "操作", width: "26%" },
];
const rows = [
  { id: 1, name: "边城来客", state: "已完成", tone: "ok" },
  { id: 2, name: "雾港遗址", state: "待裁决", tone: "warn" },
  { id: 3, name: "七锁回环", state: "草稿", tone: "neutral" },
];

const dlgTool = ref(false);
const dlgPaper = ref(false);

function openRow(row) {
  // 静态占位：点击只切换选中行，不读写真实项目。
  selectedRow.value = row.id;
}
const selectedRow = ref(0);
function rowClass(row) {
  return row.id === selectedRow.value ? "bg-[var(--field-on)]" : "";
}
</script>
