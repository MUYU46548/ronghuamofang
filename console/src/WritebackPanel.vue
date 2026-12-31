<!--
  成品回写（2026-12-27）—— 成品 Word → 词条清单 → 放行 → 三栏审稿 → 库内沙盒。

  入口：挂在“改稿审核”页顶部（不是新顶级页签）。
  三步：
    1. 起批：选成品 Word / 模板目录 / 知识库根目录 → 出词条清单（此时不写草稿）；
    2. 清单页：逐条改名字、档位（新建 / 补充已有 / 不建）、模板列 → 保存修改 → 放行并生成草稿；
    3. 三栏审稿：队列｜草稿（可改 + 差异）｜只读库参考（双链 / 标题锚可点、搜索、同类别已有、索引页入口）。
  边界（界面也写清）：只有点“通过”才写库内沙盒；驳回只记理由；永不写设定库正文；
  审核状态不写进草稿开头的元数据块。放行 / 改清单 / 改草稿 / 通过 / 驳回只在桌面端可用。
-->
<template>
  <section class="flex flex-col gap-[12px]" data-writeback-panel="true">
    <!-- ============ 顶部工具条（2026-12-31 第三轮 B2=A：压成一行，操作后才出第二行状态） ============ -->
    <header class="flex min-h-[36px] shrink-0 flex-wrap items-center gap-[8px]">
      <h3 class="m-0 text-[length:15px] font-semibold leading-[1.4]">成品回写</h3>
      <template v-if="open">
        <!-- 2026-12-31（用户 feedback #4 + U2 修订）：步骤切换用带边框的按钮，看起来就是能点的东西。 -->
        <div v-if="mode !== 'wizard'" class="flex flex-wrap items-center gap-[8px]" role="group" aria-label="成品回写步骤">
          <UiButton
            v-for="it in modeItems"
            :key="it.id"
            track="tool"
            :variant="mode === it.id ? 'on' : 'default'"
            :disabled="it.disabled"
            :aria-pressed="mode === it.id ? 'true' : 'false'"
            @click="onModeClick(it.id)"
          >{{ it.label }}</UiButton>
        </div>
        <h4 v-else class="m-0 text-[length:15px] font-semibold leading-[1.4]">第 1 步 · 起一个新批次</h4>
        <span class="flex-1"></span>
        <span v-if="batch" class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
         待审 {{ countOf("pending") }} / 已通过 {{ countOf("approved") }} / 已驳回 {{ countOf("rejected") }}
        </span>
        <label v-if="mode !== 'wizard' && batches.length" class="flex items-center gap-[8px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
          <select
            :value="selectedBatchId"
            class="h-[32px] max-w-[240px] rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--field)] px-[8px] text-[length:13px] leading-[1.5] text-[color:var(--ink)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
            aria-label="选择已有的成品回写批次"
            @change="onPickBatch($event.target.value)"
          >
            <option v-for="b in batches" :key="b.batch_id" :value="b.batch_id">
              《{{ b.book }}》 {{ shortId(b.batch_id) }} · {{ b.released ? "已放行" : "未放行" }}
            </option>
          </select>
        </label>
        <UiButton v-if="mode === 'review' && batch" track="tool" @click="openRevDialog">新增修订建议</UiButton>
        <UiButton v-if="mode !== 'wizard'" track="tool" :disabled="busy === 'create'" @click="startWizard">新建一批</UiButton>
        <UiButton track="tool" @click="open = false"><UiIcon name="chevron-up" />收起</UiButton>
      </template>
      <template v-else>
        <span class="flex-1"></span>
        <span v-if="batch" class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
         待审 {{ countOf("pending") }} / 已通过 {{ countOf("approved") }} / 已驳回 {{ countOf("rejected") }}
        </span>
        <UiButton variant="primary" track="tool" @click="openPanel"><UiIcon name="chevron-down" />打开成品回写</UiButton>
      </template>
    </header>

    <template v-if="open">
      <!-- 状态行：只在有消息 / 错误 / 回执时出现；一行字，不套框。 -->
      <div v-if="err || msg || releaseReceipt" class="flex flex-col gap-[4px]">
        <div v-if="err" role="alert" class="text-[length:13px] leading-[1.5] text-[color:var(--ink-bad)]">{{ err }}</div>
        <div v-if="msg" class="text-[length:13px] leading-[1.5] text-[color:var(--ink-ok)]">{{ msg }}</div>
        <div v-if="releaseReceipt" class="flex flex-col gap-[4px]">
          <span class="text-[length:13px] font-semibold leading-[1.5] text-[color:var(--ink-bad)]">失败回执 · {{ releaseReceipt.at }}</span>
          <span class="text-[length:13px] leading-[1.5] text-[color:var(--ink)]">{{ releaseReceipt.message }}</span>
          <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">这一轮没有写出草稿（全有或全无）；清单保持“未放行”，修正后可直接重试。</span>
        </div>
      </div>

      <div v-if="loading && !batch && !batches.length" class="py-[8px] text-[length:13px] leading-[1.5] text-[color:var(--ink-soft)]">
        正在读取成品回写批次…
      </div>

      <UiEmptyState v-else-if="!batch && mode !== 'wizard'" track="tool">
        还没有成品回写批次。点“新建一批”，选成品 Word、模板目录与知识库根目录，墨坊会先出词条清单。
      </UiEmptyState>

      <!-- ============ 第 1 步：向导 ============ -->
      <UiCard
        v-else-if="mode === 'wizard'"
        variant="tool"
        flush
        class="p-[16px]"
        title="选成品 Word 与模板目录"
        note="起批只读成品 Word 并生成词条清单，不写任何草稿"
      >
        <div class="grid grid-cols-1 gap-[12px] md:grid-cols-2">
          <UiField label="成品 Word（.docx）" required hint="要写的成品终稿文件；只读" :error="fieldError('docx_path')" track="tool">
            <div class="flex flex-col gap-[8px]">
              <div class="flex items-center gap-[8px]">
                <UiInput
                  v-model="form.docx_path"
                  variant="tool"
                  class="min-w-0 flex-1"
                  :title="form.docx_path"
                  placeholder="填成品 Word 文件路径（.docx），或点“浏览…”选"
                  aria-label="成品 Word 路径"
                />
                <UiButton
                  track="tool"
                  class="shrink-0"
                  aria-label="选择成品 Word 文件"
                  title="用系统对话框选 .docx 文件"
                  @click="pickPath('docx_path', 'docx')"
                >浏览…</UiButton>
              </div>
              <div
                v-if="preview.docx.given"
                class="text-[length:13px] leading-[1.5]"
                :class="preview.docx.error ? 'text-[color:var(--ink-bad)]' : 'text-[color:var(--ink-soft)]'"
              >{{ preview.docx.error || docxInfoText }}</div>
            </div>
          </UiField>
          <UiField label="模板目录" required hint="目录里的 .md 模板都会列出来；解析不了的模板会被拒绝" :error="fieldError('template_dir')" track="tool">
            <div class="flex flex-col gap-[8px]">
              <div class="flex items-center gap-[8px]">
                <UiInput
                  v-model="form.template_dir"
                  variant="tool"
                  class="min-w-0 flex-1"
                  :title="form.template_dir"
                  placeholder="填模板文件夹路径，或点“浏览…”选"
                  aria-label="模板目录"
                />
                <UiButton
                  track="tool"
                  class="shrink-0"
                  aria-label="选择模板文件夹"
                  title="用系统对话框选模板文件夹"
                  @click="pickPath('template_dir', 'dir')"
                >浏览…</UiButton>
              </div>
              <div v-if="preview.template_dir.exists" class="text-[length:13px] leading-[1.5] text-[color:var(--ink-soft)]">
                找到模板 <b class="font-semibold text-[color:var(--ink)]">{{ preview.template_dir.count }}</b> 份：{{ templateNamesText }}
              </div>
              <div v-for="(w, wi) in fieldWarns('template_dir')" :key="wi" class="text-[length:13px] leading-[1.5] text-[color:var(--ink-warn)]">{{ w }}</div>
            </div>
          </UiField>
          <UiField label="知识库根目录" required hint="只读；成品只写知识库里的沙盒目录（建批时可改；必须是知识库内的子目录）" :error="fieldError('vault')" track="tool">
            <div class="flex flex-col gap-[8px]">
              <div class="flex items-center gap-[8px]">
                <UiInput
                  v-model="form.vault"
                  variant="tool"
                  class="min-w-0 flex-1"
                  :title="form.vault"
                  placeholder="填知识库根目录路径，或点“浏览…”选"
                  aria-label="知识库根目录"
                />
                <UiButton
                  track="tool"
                  class="shrink-0"
                  aria-label="选择知识库文件夹"
                  title="用系统对话框选知识库根文件夹"
                  @click="pickPath('vault', 'dir')"
                >浏览…</UiButton>
              </div>
              <div v-if="preview.vault.exists" class="text-[length:13px] leading-[1.5] text-[color:var(--ink-soft)]">
                已有词条 <b class="font-semibold text-[color:var(--ink)]">{{ preview.vault.entries }}</b> 条{{ vaultScopeText }}<span v-if="preview.vault.index_dir"> · 索引页 {{ preview.vault.index_pages }} 页</span>
              </div>
              <div v-for="(w, wi) in fieldWarns('vault')" :key="wi" class="text-[length:13px] leading-[1.5] text-[color:var(--ink-warn)]">{{ w }}</div>
            </div>
          </UiField>
          <UiField label="书名" hint="留空取 Word 文件名；用于仓库内的分子目录名" track="tool">
            <UiInput
              v-model="form.book_name"
              variant="tool"
              :placeholder="preview.docx.book_guess ? '留空则取 Word 文件名（' + preview.docx.book_guess + '）' : '留空则取 Word 文件名'"
              aria-label="书名"
            />
          </UiField>
          <UiField class="md:col-span-2" label="沙盒子目录（可选）" hint="留空用本机默认；必须位于知识库内，且不能是设定目录" :error="fieldError('sandbox_subdir')" track="tool">
            <div class="flex flex-col gap-[8px]">
              <div class="flex items-center gap-[8px]">
                <UiInput
                  v-model="form.sandbox_subdir"
                  variant="tool"
                  class="min-w-0 flex-1"
                  :title="form.sandbox_subdir"
                  :placeholder="'留空用本机默认沙盒目录（' + (preview.defaults.sandbox_subdir || 'rhmf-writeback') + '）'"
                  aria-label="沙盒子目录"
                />
                <UiButton
                  track="tool"
                  class="shrink-0"
                  aria-label="选择沙盒子文件夹"
                  title="用系统对话框在知识库内选一个文件夹（自动换算成相对库根目录的子目录）"
                  @click="pickPath('sandbox_subdir', 'sandbox')"
                >浏览…</UiButton>
              </div>
              <div v-if="preview.sandbox.ready" class="break-all font-[family-name:var(--mono)] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
                通过后落沙盒：{{ preview.sandbox.book_dir }}<span v-if="preview.sandbox.exists" class="text-[color:var(--ink-warn)]">（目录已存在，不会删旧文件）</span>
              </div>
            </div>
          </UiField>
        </div>

        <div v-if="previewSummary" class="mt-[12px] text-[length:13px] leading-[1.5]" :class="previewTone">{{ previewSummary }}</div>
        <div class="mt-[8px] flex flex-wrap items-center gap-[8px]">
          <UiButton variant="primary" track="tool" :disabled="busy === 'create'" @click="createBatch">
            {{ busy === "create" ? "正在生成清单…" : "生成词条清单" }}
          </UiButton>
          <UiButton track="tool" :disabled="previewing" @click="refreshPreview">
            {{ previewing ? "检查中…" : "重新检查路径" }}
          </UiButton>
          <span v-if="busy !== 'create'" class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">完成后进入清单页，不写草稿</span>
        </div>
        <div v-if="busy === 'create'" class="mt-[12px] flex flex-col gap-[8px] rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--field-inset)] px-[12px] py-[8px]" role="status">
          <span class="text-[length:13px] leading-[1.5] text-[color:var(--ink-warn)]">正在生成清单：已等 {{ formatElapsed(elapsed) }}；模型要读完整本书并拟清单，通常要几分钟，别关窗口</span>
          <div class="h-[4px] w-full overflow-hidden rounded-full bg-[var(--field)]">
            <div class="wb-indeterminate h-full w-1/3 rounded-full bg-[var(--accent)]"></div>
          </div>
        </div>
        <div v-if="preview.problems && preview.problems.length" class="mt-[12px] flex flex-col gap-[4px]">
          <span v-for="(p, pi) in preview.problems" :key="pi" class="text-[length:12px] leading-[1.5]" :class="p.level === 'block' ? 'text-[color:var(--ink-bad)]' : 'text-[color:var(--ink-warn)]'">{{ p.message }}</span>
        </div>
      </UiCard>

      <!-- ============ 第 2 步：清单页 ============ -->
      <div v-else-if="mode === 'list' && batch" class="flex flex-col gap-[12px]">
        <div class="grid grid-cols-2 gap-[8px] lg:grid-cols-4">
          <div class="flex min-w-0 flex-col gap-[4px] rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--card)] px-[12px] py-[8px]">
            <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">书名</span>
            <span class="truncate text-[length:18px] font-semibold leading-[1.4]">{{ batch.book }}</span>
          </div>
          <div class="flex min-w-0 flex-col gap-[4px] rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--card)] px-[12px] py-[8px]">
            <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">源快照 sha256</span>
            <span class="truncate font-[family-name:var(--mono)] text-[length:13px] leading-[1.5]" :title="batch.source.sha256">{{ (batch.source.sha256 || "").slice(0, 16) }}…</span>
          </div>
          <div class="flex min-w-0 flex-col gap-[4px] rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--card)] px-[12px] py-[8px]">
            <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">正文字数</span>
            <span class="text-[length:18px] font-semibold leading-[1.4]">{{ batch.source.chars || 0 }} 字</span>
          </div>
          <div class="flex min-w-0 flex-col gap-[4px] rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--card)] px-[12px] py-[8px]">
            <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">清单</span>
            <span class="text-[length:13px] leading-[1.5]">新建 {{ counts.new }} · 补充 {{ counts.supplement }} · 不建 {{ counts.skip }}</span>
          </div>
        </div>

        <div class="flex items-start gap-[12px]">
          <section class="flex min-w-0 flex-1 flex-col rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--card)]" aria-label="词条清单">
            <div class="flex flex-wrap items-center gap-[8px] border-b border-solid border-[var(--border)] px-[12px] py-[8px]">
              <h4 class="m-0 text-[length:15px] font-semibold leading-[1.4]">第 2 步 · 词条清单</h4>
              <span class="min-w-0 flex-1 text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
                放行前不写任何草稿。逐条改名字、档位、模板列；点“放行并生成草稿”后会给非“不建”的 {{ nonSkipCount }} 条逐条调模型写草稿（通常要几分钟）。
              </span>
              <span class="text-[length:12px] leading-[1.5]" :class="dirtyCount ? 'text-[color:var(--ink-warn)]' : 'text-[color:var(--ink-soft)]'">{{ dirtyCount ? dirtyCount + " 条未保存" : "清单已保存" }}</span>
              <UiButton track="tool" :disabled="!dirtyCount || !!busy" @click="saveList">保存修改</UiButton>
              <UiButton variant="primary" track="tool" :disabled="!!busy || !nonSkipCount" @click="releaseBatch">
                {{ busy === "release" ? "正在写草稿…" : "放行并生成草稿" }}
              </UiButton>
            </div>

            <div v-if="busy === 'release'" class="flex flex-col gap-[8px] border-b border-solid border-[var(--border)] px-[12px] py-[8px]" role="status">
              <div class="flex flex-wrap items-center gap-[8px] text-[length:13px] leading-[1.5]">
                <span class="font-semibold text-[color:var(--ink)]">正在生成草稿</span>
                <span>已写 {{ releaseDone }} / {{ releaseTotal }} 份</span>
                <span v-if="releaseProgress && releaseProgress.current" class="text-[color:var(--ink-soft)]">· 正在写：{{ releaseProgress.current }}</span>
                <span class="text-[color:var(--ink-soft)]">· 已等 {{ formatElapsed(elapsed) }}（模型逐条写，可能要几分钟；别关窗口）</span>
              </div>
              <div
                class="h-[8px] w-full overflow-hidden rounded-full bg-[var(--field-inset)]"
                role="progressbar"
                :aria-valuenow="releaseDone"
                :aria-valuemin="0"
                :aria-valuemax="releaseTotal"
                aria-label="放行进度"
              >
                <div class="h-full rounded-full bg-[var(--accent)] transition-[width] duration-[160ms]" :style="{ width: releasePercent + '%' }"></div>
              </div>
            </div>

            <div class="flex flex-wrap items-center gap-[8px] border-b border-solid border-[var(--border)] px-[12px] py-[8px]">
              <UiTabs v-model="listFilter" :items="listFilters" track="tool" label="词条清单筛选" />
              <UiInput
                v-model="listQuery"
                variant="tool"
                class="w-[200px]"
                placeholder="搜索词条名 / 类别…"
                aria-label="搜索词条清单"
              />
              <span class="flex-1"></span>
              <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">显示 {{ filteredListItems.length }} / {{ batch.items.length }} 条</span>
            </div>

            <div v-if="listCheckedIds.length" class="flex flex-wrap items-center gap-[8px] border-b border-solid border-[var(--border)] bg-[var(--field-inset)] px-[12px] py-[8px]">
              <span class="text-[length:13px] font-semibold leading-[1.5]">已选 {{ listCheckedIds.length }} 条</span>
              <label class="flex items-center gap-[4px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
                <span>批量档位</span>
                <select v-model="bulkDecision" class="h-[32px] rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--field)] px-[8px] text-[length:13px] leading-[1.5] text-[color:var(--ink)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]" aria-label="批量档位">
                  <option value="">（不变）</option>
                  <option value="new">新建词条</option>
                  <option value="supplement" :disabled="!bulkCanSupplement">补充已有词条</option>
                  <option value="skip">不建</option>
                </select>
              </label>
              <label class="flex items-center gap-[4px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
                <span>批量模板</span>
                <select v-model="bulkTemplate" class="h-[32px] rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--field)] px-[8px] text-[length:13px] leading-[1.5] text-[color:var(--ink)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]" aria-label="批量模板">
                  <option value="">（不变）</option>
                  <option v-for="t in batch.template_names || []" :key="t" :value="t">{{ t }}</option>
                </select>
              </label>
              <UiButton track="tool" :disabled="!bulkDecision && !bulkTemplate" @click="applyBulk">应用到所选</UiButton>
              <UiButton variant="ghost" track="tool" @click="clearListSelection">清除选择</UiButton>
            </div>

            <div class="min-h-0 flex-1 overflow-auto p-[12px]">
              <UiEmptyState v-if="!batch.items.length" track="tool" class="m-0">
                模型没有给出任何候选词条。回到第 1 步重新起一批，或换一份成品 Word。
              </UiEmptyState>
              <UiEmptyState v-else-if="!filteredListItems.length" track="tool" class="m-0">
                这个筛选或搜索下没有词条。切回“全部”或清空搜索词再试。
              </UiEmptyState>
              <div v-else class="overflow-x-auto">
                <table class="w-full table-fixed border-collapse text-[length:13px] leading-[1.5]">
                  <thead>
                    <tr>
                      <th class="sticky top-0 z-10 w-[40px] border-b border-solid border-[var(--border)] bg-[var(--field-head)] px-[8px] py-[8px] text-left">
                        <label class="inline-flex h-[28px] w-[28px] cursor-pointer items-center justify-center">
                          <input
                            type="checkbox"
                            :checked="allFilteredChecked"
                            :indeterminate.prop="someFilteredChecked && !allFilteredChecked"
                            aria-label="全选当前清单"
                            @change="toggleAllFiltered($event)"
                          />
                        </label>
                      </th>
                      <th class="sticky top-0 z-10 w-[200px] border-b border-solid border-[var(--border)] bg-[var(--field-head)] px-[8px] py-[8px] text-left text-[length:12px] font-semibold leading-[1.5] text-[color:var(--ink-soft)]">词条名</th>
                      <th class="sticky top-0 z-10 w-[96px] border-b border-solid border-[var(--border)] bg-[var(--field-head)] px-[8px] py-[8px] text-left text-[length:12px] font-semibold leading-[1.5] text-[color:var(--ink-soft)]">类别</th>
                      <th class="sticky top-0 z-10 w-[136px] border-b border-solid border-[var(--border)] bg-[var(--field-head)] px-[8px] py-[8px] text-left text-[length:12px] font-semibold leading-[1.5] text-[color:var(--ink-soft)]">档位</th>
                      <th class="sticky top-0 z-10 w-[168px] border-b border-solid border-[var(--border)] bg-[var(--field-head)] px-[8px] py-[8px] text-left text-[length:12px] font-semibold leading-[1.5] text-[color:var(--ink-soft)]">模板</th>
                      <th class="sticky top-0 z-10 w-[96px] border-b border-solid border-[var(--border)] bg-[var(--field-head)] px-[8px] py-[8px] text-left text-[length:12px] font-semibold leading-[1.5] text-[color:var(--ink-soft)]">库内</th>
                      <th class="sticky top-0 z-10 w-[64px] border-b border-solid border-[var(--border)] bg-[var(--field-head)] px-[8px] py-[8px] text-left text-[length:12px] font-semibold leading-[1.5] text-[color:var(--ink-soft)]">操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr
                      v-for="it in filteredListItems"
                      :key="it.id"
                      :class="listSelectedItem && it.id === listSelectedItem.id ? 'bg-[var(--field-on)]' : 'hover:bg-[var(--field-hover)]'"
                    >
                      <td class="border-b border-solid border-[var(--border)] px-[8px] py-[4px] align-top">
                        <label class="inline-flex h-[28px] w-[28px] cursor-pointer items-center justify-center">
                          <input type="checkbox" :checked="!!listChecked[it.id]" :aria-label="'选择 ' + it.name" @change="toggleListCheck(it.id, $event)" />
                        </label>
                      </td>
                      <td class="border-b border-solid border-[var(--border)] px-[8px] py-[4px] align-top">
                        <UiInput
                          :model-value="it.name"
                          variant="tool"
                          class="w-full"
                          aria-label="词条名"
                          @update:model-value="(v) => editField(it, 'name', v)"
                        />
                        <span v-if="dirty[it.id]" class="mt-[4px] block text-[length:12px] leading-[1.5] text-[color:var(--ink-warn)]">未保存</span>
                      </td>
                      <td class="border-b border-solid border-[var(--border)] px-[8px] py-[4px] align-top">
                        <UiInput
                          :model-value="it.category"
                          variant="tool"
                          class="w-full"
                          aria-label="类别"
                          @update:model-value="(v) => editField(it, 'category', v)"
                        />
                      </td>
                      <td class="border-b border-solid border-[var(--border)] px-[8px] py-[4px] align-top">
                        <select
                          :value="it.decision"
                          class="h-[32px] w-full rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--field)] px-[8px] text-[length:13px] leading-[1.5] text-[color:var(--ink)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                          :aria-label="it.name + ' 的档位'"
                          @change="editField(it, 'decision', $event.target.value)"
                        >
                          <option value="new">新建词条</option>
                          <option value="supplement" :disabled="!(it.library && it.library.exists)">补充已有词条</option>
                          <option value="skip">不建</option>
                        </select>
                      </td>
                      <td class="border-b border-solid border-[var(--border)] px-[8px] py-[4px] align-top">
                        <select
                          :value="it.template"
                          class="h-[32px] w-full rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--field)] px-[8px] text-[length:13px] leading-[1.5] text-[color:var(--ink)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                          :aria-label="it.name + ' 的模板'"
                          @change="editField(it, 'template', $event.target.value)"
                        >
                          <option value="">（未选）</option>
                          <option v-for="t in batch.template_names || []" :key="t" :value="t">{{ t }}</option>
                        </select>
                      </td>
                      <td class="border-b border-solid border-[var(--border)] px-[8px] py-[8px] align-top">
                        <UiBadge :variant="it.library && it.library.exists ? 'accent' : 'neutral'" track="tool">
                          {{ it.library && it.library.exists ? "库内已有" : "库内没有" }}
                        </UiBadge>
                      </td>
                      <td class="border-b border-solid border-[var(--border)] px-[8px] py-[4px] align-top">
                        <UiButton variant="ghost" track="tool" @click="listSelectedId = it.id">详情</UiButton>
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </div>
            <div class="border-t border-solid border-[var(--border)] px-[12px] py-[8px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
              放行后进入“三栏审稿”逐条通过 / 驳回；通过前草稿只在墨坊这边，不会进知识库。
              通过后落沙盒：{{ batch.sandbox_book_dir }}
            </div>
          </section>

          <aside class="flex w-[300px] shrink-0 flex-col gap-[12px]" aria-label="条目详情">
            <UiCard v-if="listSelectedItem" variant="tool" flush class="p-[12px]" title="条目详情" :note="listSelectedItem.id">
              <div class="flex flex-wrap items-center gap-[8px]">
                <UiBadge :variant="decisionBadge(listSelectedItem.decision)" track="tool">{{ decisionLabel(listSelectedItem.decision) }}</UiBadge>
                <UiBadge :variant="listSelectedItem.library && listSelectedItem.library.exists ? 'accent' : 'neutral'" track="tool">
                  {{ listSelectedItem.library && listSelectedItem.library.exists ? "库内已有" : "库内没有" }}
                </UiBadge>
              </div>
              <div v-if="listSelectedItem.library && listSelectedItem.library.exists" class="mt-[8px] break-all text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
                库内路径：{{ listSelectedItem.library.path }}
              </div>
              <div class="mt-[8px] flex flex-col gap-[4px] text-[length:13px] leading-[1.5]">
                <span class="text-[length:12px] font-semibold text-[color:var(--ink-soft)]">依据（章 · 段 · 引文）</span>
                <div v-for="(b, i) in listSelectedItem.basis || []" :key="i">
                  <span class="text-[length:12px] text-[color:var(--ink-soft)]">{{ b.chapter }} · 第 {{ b.paragraph }} 段</span>
                  <span>“{{ b.quote }}”</span>
                </div>
                <div v-if="!(listSelectedItem.basis || []).length" class="text-[length:13px] text-[color:var(--ink-warn)]">
                  没有有效依据（模型引文未命中正文）—— 放行前请确认。
                </div>
              </div>
              <div v-if="listSelectedItem.reason" class="mt-[8px] text-[length:13px] leading-[1.5] text-[color:var(--ink-soft)]">理由：{{ listSelectedItem.reason }}</div>
              <div v-if="listSelectedItem.note" class="mt-[8px] text-[length:13px] leading-[1.5] text-[color:var(--ink-warn)]">提示：{{ listSelectedItem.note }}</div>
            </UiCard>
            <UiEmptyState v-else track="tool">
              点表格里某一行的“详情”，在这里看依据、理由与库内路径。
            </UiEmptyState>
            <UiCard variant="tool" flush class="p-[12px]" title="放行说明" note="只写沙盒">
              <p class="m-0 text-[length:13px] leading-[1.6]">
                只写库内沙盒，永不改设定库正文。通过前草稿只在墨坊这边；点“通过”才落沙盒。
              </p>
            </UiCard>
          </aside>
        </div>
      </div>

      <!-- ============ 第 3 步：三栏审稿（2026-12-31 第三轮：单块白台面 + 细竖线，不再三个圆角卡片） ============ -->
      <div v-else-if="mode === 'review' && batch" class="flex h-[calc(100vh-128px)] min-h-[560px] items-stretch overflow-hidden rounded-[var(--r-sm)] bg-[var(--card)]">
          <!-- 左：队列 -->
          <aside
            v-if="!queueCollapsed"
            class="flex w-[240px] shrink-0 flex-col border-r border-solid border-[var(--border)]"
            aria-label="审稿队列"
          >
            <div class="flex shrink-0 items-center gap-[8px] px-[12px] pt-[8px]">
              <h5 class="m-0 flex-1 text-[length:13px] font-semibold leading-[1.5]">审稿队列</h5>
              <UiButton
                variant="default"
                track="tool"
                class="w-[32px] px-[8px]"
                aria-label="折叠审稿队列"
                title="折叠审稿队列"
                @click="queueCollapsed = true"
              ><UiIcon name="chevron-left" /></UiButton>
            </div>
            <div class="px-[8px] pt-[4px]">
              <UiTabs
                v-model="queueFilter"
                :items="queueFilters"
                track="tool"
                label="审稿队列筛选"
                class="[&>button]:px-[4px] [&>button]:gap-[2px]"
              />
            </div>
            <div class="flex min-h-0 flex-1 flex-col gap-[4px] overflow-auto p-[8px]">
              <UiButton
                v-for="it in filteredQueue"
                :key="it.id"
                type="button"
                variant="ghost"
                track="tool"
                class="h-auto min-h-[56px] w-full shrink-0 flex-col items-start justify-start gap-[4px] whitespace-normal rounded-[4px] px-[8px] py-[8px] text-left font-[family-name:inherit] font-normal !text-[color:var(--ink)]"
                :class="it.id === currentItemId ? 'bg-[var(--field-on)] hover:bg-[var(--field-on)]' : 'hover:bg-[var(--field-hover)]'"
                :aria-pressed="it.id === currentItemId ? 'true' : 'false'"
                @click="selectItem(it.id)"
              >
                <span class="flex items-center gap-[4px]">
                  <UiBadge :variant="statusBadge(it.status)" track="tool">{{ statusLabel(it.status) }}</UiBadge>
                  <UiBadge variant="neutral" track="tool">{{ kindLabel(it.kind) }}</UiBadge>
                  <span class="flex-1"></span>
                  <span class="font-[family-name:var(--mono)] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">{{ it.id }}</span>
                </span>
                <span class="truncate text-[length:13px] font-semibold leading-[1.5]">{{ it.name }}</span>
                <span v-if="it.kind !== 'revision' && it.template" class="truncate text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">{{ it.template }}</span>
                <span v-else-if="it.kind === 'revision'" class="truncate text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">{{ it.target_file }}</span>
              </UiButton>
              <UiEmptyState v-if="!filteredQueue.length" track="tool">
                这一栏没有条目。切到“全部”看看，或回到词条清单放行本批。
              </UiEmptyState>
            </div>
          </aside>

          <!-- 中：草稿 -->
          <section class="flex min-h-0 min-w-0 flex-1 flex-col gap-[8px] overflow-y-auto px-[16px] py-[10px]" aria-label="草稿">
            <UiEmptyState v-if="!currentItem" track="tool">
              还没有选中词条。从左边的队列里点一条开始审。
            </UiEmptyState>
            <template v-else>
              <div class="flex shrink-0 flex-col gap-[8px] border-b border-solid border-[var(--border)] pb-[12px]">
                <div class="flex flex-wrap items-center gap-[8px]">
                  <UiButton
                    v-if="queueCollapsed"
                    variant="default"
                    track="tool"
                    class="w-[32px] px-[8px]"
                    aria-label="展开审稿队列"
                    title="展开审稿队列"
                    :aria-expanded="false"
                    @click="queueCollapsed = false"
                  ><UiIcon name="panel-left" /></UiButton>
                  <h5 class="m-0 min-w-0 max-w-full truncate text-[length:15px] font-semibold leading-[1.4]">{{ currentItem.name }}</h5>
                  <UiBadge :variant="statusBadge(currentItem.status)" track="tool">{{ statusLabel(currentItem.status) }}</UiBadge>
                  <UiBadge variant="neutral" track="tool">{{ kindLabel(currentItem.kind) }}</UiBadge>
                  <UiBadge v-if="currentItem.kind !== 'revision'" :variant="recheckOk ? 'ok' : 'warn'" track="tool">
                    {{ recheckOk ? "结构回检通过" : "结构回检未过" }}
                  </UiBadge>
                  <span class="flex-1"></span>
                  <UiButton
                    v-if="currentItem.status !== 'approved'"
                    variant="primary"
                    track="tool"
                    :disabled="!!busy"
                    @click="reviewAction('approve')"
                  >{{ busy === "approve" ? "正在写入…" : "通过" }}</UiButton>
                  <UiButton
                    v-if="currentItem.status !== 'rejected'"
                    variant="danger-ghost"
                    track="tool"
                    :disabled="!!busy"
                    @click="askReject"
                  >驳回</UiButton>
                  <UiButton
                    v-if="currentItem.status !== 'pending'"
                    variant="ghost"
                    track="tool"
                    :disabled="!!busy"
                    @click="reviewAction('reset')"
                  >退回待审</UiButton>
                  <UiButton
                    v-if="refCollapsed"
                    variant="default"
                    track="tool"
                    class="w-[32px] px-[8px]"
                    aria-label="展开只读库参考"
                    title="展开只读库参考"
                    :aria-expanded="false"
                    @click="refCollapsed = false"
                  ><UiIcon name="panel-right" /></UiButton>
                </div>
                <div v-if="currentItem.kind !== 'revision'" class="flex flex-wrap items-center gap-[8px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
                  <span>模板 {{ currentItem.template || "（未选）" }}</span>
                  <span>sha {{ (currentItem.template_sha256 || "").slice(0, 12) || "—" }}</span>
                  <span v-if="!recheckOk && recheckErrors.length" class="text-[color:var(--ink-bad)]">回检未过：{{ recheckErrors.join("；") }}</span>
                </div>
                <div v-if="currentItem.reject_reason" class="rounded-[var(--r-sm)] border border-solid border-[color:var(--bad)] bg-[var(--field-inset)] px-[8px] py-[4px] text-[length:13px] leading-[1.5] text-[color:var(--ink-bad)]">
                  驳回理由：{{ currentItem.reject_reason }}
                </div>
                <div v-if="currentItem.kind !== 'revision' && currentItem.template_changed" class="rounded-[var(--r-sm)] border border-solid border-[color:var(--warn)] bg-[var(--field-inset)] px-[8px] py-[4px] text-[length:13px] leading-[1.5] text-[color:var(--ink-warn)]">
                  模板文件内容变了（sha256 不同）：不能再按旧回检通过，请重新起批或重新生成草稿。
                </div>
              </div>

              <!-- 修订建议 -->
              <template v-if="currentItem.kind === 'revision'">
                <div class="flex shrink-0 flex-col gap-[8px] text-[length:13px] leading-[1.6]">
                  <div>
                    <span class="text-[color:var(--ink-soft)]">文件：</span>{{ currentItem.target_file }}
                    <UiBadge :variant="currentItem.target_exists ? 'ok' : 'warn'" track="tool" class="ml-[4px]">
                      {{ currentItem.target_exists ? "库内存在" : "库内未找到" }}
                    </UiBadge>
                  </div>
                  <div><span class="text-[color:var(--ink-soft)]">理由：</span>{{ currentItem.reason }}</div>
                  <div><span class="text-[color:var(--ink-soft)]">出处：</span>{{ currentItem.source }}</div>
                  <div class="grid grid-cols-1 gap-[8px] md:grid-cols-2">
                    <div class="rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--field-inset)] p-[12px]">
                      <div class="mb-[4px] text-[length:12px] font-semibold text-[color:var(--ink-soft)]">改前</div>
                      <pre class="m-0 whitespace-pre-wrap font-[family-name:var(--mono)] text-[length:13px] leading-[1.6]">{{ currentItem.before }}</pre>
                    </div>
                    <div class="rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--field-inset)] p-[12px]">
                      <div class="mb-[4px] text-[length:12px] font-semibold text-[color:var(--ink-soft)]">改后</div>
                      <pre class="m-0 whitespace-pre-wrap font-[family-name:var(--mono)] text-[length:13px] leading-[1.6]">{{ currentItem.after }}</pre>
                    </div>
                  </div>
                  <div class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
                    通过只把这五项目写进库内沙盒的“修订建议”目录，不会改设定库里的文件。
                  </div>
                </div>
              </template>

              <!-- 词条草稿 -->
              <template v-else>
                <UiEditor
                  ref="draftEditorRef"
                  v-model="draftEdit"
                  :view="draftView"
                  :tabs="draftViews"
                  variant="code"
                  :preview-html="draftHtml"
                  height="fill"
                  class="min-h-[220px] flex-1"
                  aria-label="草稿正文（可改）"
                  :dirty="draftDirty"
                  saved-text="已保存"
                  dirty-text="有未保存修改"
                  @update:view="(v) => (draftView = v)"
                  @preview-click="onMdClick($event, 'draft')"
                >
                  <template #actions>
                    <UiButton
                      v-if="draftView !== 'preview'"
                      track="tool"
                      :disabled="!!busy || !draftDirty"
                      @click="saveDraft"
                    >{{ busy === "draft" ? "保存中…" : "保存草稿" }}</UiButton>
                  </template>
                </UiEditor>
                <span data-wb-hint="true" class="shrink-0 text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
                  提示：不要改标题行和字段名；缺内容写“（待补充）”；改字即回待审。
                </span>

                <div v-if="currentItem.kind === 'supplement'" class="flex shrink-0 flex-col gap-[4px]">
                  <!-- 2026-12-31 返工：去掉整行边框盒，改成安静的 ghost 行（文字 + 汇总 + 小箭头） -->
                  <UiButton
                    variant="ghost"
                    track="tool"
                    class="-mx-[16px] w-[calc(100%+32px)] justify-between px-[16px] font-[family-name:inherit] !text-[color:var(--ink)]"
                    :aria-expanded="diffOpen ? 'true' : 'false'"
                    aria-label="与现库词条的差异（展开或收起）"
                    :title="diffOpen ? '收起差异' : '展开差异'"
                    @click="toggleDiff"
                  >
                    <span class="flex min-w-0 items-center gap-[8px]">
                      <span class="text-[length:13px] font-semibold leading-[1.5]">与现库词条的差异</span>
                      <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">{{ diffCountText }}</span>
                    </span>
                    <UiIcon :name="diffOpen ? 'chevron-down' : 'chevron-right'" />
                  </UiButton>
                  <template v-if="diffOpen">
                    <div
                      class="flex h-[8px] w-full cursor-row-resize items-center justify-center rounded-[4px] hover:bg-[var(--field-hover)]"
                      role="separator"
                      aria-orientation="horizontal"
                      aria-label="拖动调整差异区高度"
                      title="拖动调整差异区高度"
                      @mousedown.prevent="startDiffDrag"
                    >
                      <span class="h-[3px] w-[36px] rounded-full bg-[var(--border)]" aria-hidden="true"></span>
                    </div>
                    <div
                      v-if="diffLines.length"
                      ref="diffBoxRef"
                      class="overflow-auto rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--field-inset)] p-[8px]"
                      :style="{ height: diffH + 'px' }"
                    >
                      <div
                        v-for="(ln, i) in diffLines"
                        :key="i"
                        class="whitespace-pre-wrap font-[family-name:var(--mono)] text-[length:12px] leading-[1.6]"
                        :class="diffLineClass(ln)"
                      >{{ ln || " " }}</div>
                    </div>
                    <UiEmptyState v-else track="tool">
                      还没有与现库词条的差异（草稿未生成，或现库词条读不到）。
                    </UiEmptyState>
                  </template>
                </div>

                <div v-if="currentItem.status === 'approved' && currentItem.sandbox_path" class="shrink-0 text-[length:13px] leading-[1.5] text-[color:var(--ink-ok)]">
                  已落沙盒：{{ currentItem.sandbox_path }}
                </div>
              </template>
            </template>
          </section>

          <!-- 右：只读库参考 -->
          <aside
            v-if="!refCollapsed"
            class="flex w-[300px] shrink-0 flex-col gap-[8px] overflow-y-auto border-l border-solid border-[var(--border)] p-[12px]"
            aria-label="库内参考"
          >
            <div class="flex shrink-0 items-center gap-[8px]">
              <h5 class="m-0 flex-1 text-[length:13px] font-semibold leading-[1.5]">只读库参考</h5>
              <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">只读</span>
              <UiButton
                variant="default"
                track="tool"
                class="w-[32px] px-[8px]"
                aria-label="折叠只读库参考"
                title="折叠只读库参考"
                @click="refCollapsed = true"
              ><UiIcon name="chevron-right" /></UiButton>
            </div>
            <div class="flex shrink-0 items-center gap-[8px]">
              <UiInput
                v-model="vaultQuery"
                variant="tool"
                class="min-w-0 flex-1"
                placeholder="搜索知识库…"
                aria-label="搜索知识库"
                @keyup.enter="doVaultSearch"
              />
              <UiButton track="tool" :disabled="searching" @click="doVaultSearch">搜索</UiButton>
            </div>
            <div v-if="vaultError" class="shrink-0 text-[length:12px] leading-[1.5] text-[color:var(--ink-bad)]">{{ vaultError }}</div>

            <UiEmptyState v-if="!vaultRef.vault_configured" track="tool" class="shrink-0">
              读不到知识库：先在建批时填对知识库根目录（只读）。
            </UiEmptyState>

            <template v-else>
              <div v-if="searchResults.length" class="flex max-h-[180px] shrink-0 flex-col gap-[2px] overflow-auto">
                <span class="px-[8px] pt-[4px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">搜索结果（{{ searchResults.length }}）</span>
                <UiButton
                  v-for="r in searchResults"
                  :key="r.path"
                  type="button"
                  variant="ghost"
                  track="tool"
                  class="h-auto min-h-[40px] w-full shrink-0 flex-col items-start justify-start gap-[4px] whitespace-normal rounded-[4px] px-[8px] py-[4px] text-left font-[family-name:inherit] font-normal !text-[color:var(--ink)]"
                  @click="openVaultPage(r.path)"
                >
                  <span class="text-[length:13px] font-semibold leading-[1.5]">{{ r.name }}</span>
                  <span class="line-clamp-2 text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">{{ r.snippet }}</span>
                </UiButton>
              </div>
              <div v-else-if="searchDone" class="shrink-0 text-[length:13px] leading-[1.5] text-[color:var(--ink-soft)]">
                没有找到“{{ searchedWord }}”相关词条。换个词再试。
              </div>

              <div v-if="currentItem && currentItem.kind === 'supplement' && vaultRef.existing" class="flex shrink-0 flex-col gap-[4px]">
                <span class="text-[length:12px] font-semibold leading-[1.5] text-[color:var(--ink-soft)]">现库词条</span>
                <UiButton
                  type="button"
                  variant="ghost"
                  track="tool"
                  class="h-auto min-h-[32px] w-full shrink-0 items-center justify-start whitespace-normal break-all rounded-[4px] px-[8px] py-[4px] text-left font-[family-name:inherit] font-normal !text-[color:var(--ink)]"
                  @click="openVaultPage(vaultRef.existing.path)"
                >{{ vaultRef.existing.path }}</UiButton>
              </div>

              <div class="flex shrink-0 flex-col gap-[4px]">
                <span class="text-[length:12px] font-semibold leading-[1.5] text-[color:var(--ink-soft)]">同类别已有</span>
                <div v-if="vaultRef.same_category && vaultRef.same_category.length" class="flex max-h-[160px] flex-col gap-[4px] overflow-auto">
                  <UiButton
                    v-for="e in vaultRef.same_category"
                    :key="e.path"
                    type="button"
                    variant="ghost"
                    track="tool"
                    class="h-auto min-h-[32px] w-full shrink-0 items-center justify-start whitespace-normal rounded-[4px] px-[8px] py-[4px] text-left font-[family-name:inherit] font-normal !text-[color:var(--ink)]"
                    @click="openVaultPage(e.path)"
                  >{{ e.name }}</UiButton>
                </div>
                <div v-else class="text-[length:13px] leading-[1.5] text-[color:var(--ink-soft)]">库内还没有同类别的词条。</div>
              </div>

              <div class="flex shrink-0 flex-col gap-[4px]">
                <span class="text-[length:12px] font-semibold leading-[1.5] text-[color:var(--ink-soft)]">索引页入口</span>
                <div v-if="vaultRef.indexes && vaultRef.indexes.length" class="flex flex-wrap gap-[4px]">
                  <UiButton
                    v-for="idx in vaultRef.indexes"
                    :key="idx.path"
                    type="button"
                    variant="ghost"
                    track="tool"
                    class="h-auto min-h-[28px] shrink-0 items-center justify-start gap-[4px] whitespace-normal rounded-[4px] px-[8px] text-left font-[family-name:inherit] font-normal !text-[color:var(--ink)]"
                    @click="openVaultPage(idx.path)"
                  >
                    {{ idx.name }}<span v-if="idx.recommended" class="text-[color:var(--ink-accent)]">· 推荐</span>
                  </UiButton>
                </div>
                <div v-else class="text-[length:13px] leading-[1.5] text-[color:var(--ink-soft)]">库里没有索引页（01 索引 为空或不存在）。</div>
              </div>

              <div v-if="rightPage" class="flex min-h-0 shrink-0 flex-col gap-[4px]">
                <div class="flex items-center gap-[8px]">
                  <span class="min-w-0 flex-1 break-all text-[length:13px] font-semibold leading-[1.5]" :title="rightPage.path">{{ rightPage.name }}</span>
                  <UiButton variant="ghost" track="tool" @click="rightPage = null">关闭</UiButton>
                </div>
                <div v-if="rightPage.headings && rightPage.headings.length" class="flex flex-wrap gap-[4px]">
                  <UiButton
                    v-for="h in rightPage.headings"
                    :key="h.anchor"
                    type="button"
                    variant="ghost"
                    track="tool"
                    class="h-auto min-h-[28px] shrink-0 items-center justify-start whitespace-normal rounded-[4px] px-[8px] text-left font-[family-name:inherit] font-normal text-[length:12px] leading-[1.5] !text-[color:var(--ink)]"
                    @click="scrollToHeading('right', h.text)"
                  >{{ h.text }}</UiButton>
                </div>
                <div ref="rightContentEl" class="md-content max-h-[360px] overflow-auto rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--card)] p-[12px]" v-html="rightPageHtml" @click="onMdClick($event, 'right')"></div>
              </div>
              <UiEmptyState v-if="!rightPage" track="tool" class="shrink-0">
                点草稿里的双链、同类别已有或索引页，就在这里看知识库原文（只读，不会改库）。
              </UiEmptyState>
            </template>
          </aside>
      </div>
    </template>

    <!-- ============ 驳回对话框 ============ -->
    <UiDialog v-model="rejectOpen" title="驳回这条" variant="tool" width="460px">
      <div class="flex flex-col gap-[8px]">
        <div class="text-[length:13px] leading-[1.5]">
          驳回“{{ currentItem ? currentItem.name : "" }}”。驳回只改状态并记下理由，不会写进知识库。
        </div>
        <div class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">理由写清“哪里不合格”，自己回头也看得懂。</div>
        <UiInput
          v-model="rejectNote"
          variant="tool"
          multiline
          :rows="3"
          placeholder="例如：第二节与正文冲突 / 依据不足"
          aria-label="驳回理由"
        />
      </div>
      <template #footer>
        <UiButton track="tool" @click="rejectOpen = false">取消</UiButton>
        <UiButton variant="danger" track="tool" :disabled="!rejectNote.trim() || !!busy" @click="doReject">确认驳回</UiButton>
      </template>
    </UiDialog>

    <!-- ============ 新增修订建议对话框 ============ -->
    <UiDialog v-model="revOpen" title="新增修订建议" variant="tool" width="600px">
      <div class="flex flex-col gap-[8px]">
        <div class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
          审稿时发现设定库旧笔记 / 索引有问题，写成修订建议：同队列审；通过后只落库内沙盒，不改知识库文件。
        </div>
        <UiField label="文件" required hint="知识库内相对路径，例如 某目录/词条.md" track="tool">
          <UiInput v-model="revForm.target_file" variant="tool" aria-label="修订建议·文件" />
        </UiField>
        <div class="grid grid-cols-1 gap-[8px] md:grid-cols-2">
          <UiField label="改前" required track="tool">
            <UiInput v-model="revForm.before" variant="tool" multiline :rows="3" aria-label="修订建议·改前" />
          </UiField>
          <UiField label="改后" required track="tool">
            <UiInput v-model="revForm.after" variant="tool" multiline :rows="3" aria-label="修订建议·改后" />
          </UiField>
        </div>
        <UiField label="理由" required track="tool">
          <UiInput v-model="revForm.reason" variant="tool" aria-label="修订建议·理由" />
        </UiField>
        <UiField label="出处" required hint="哪条正文或哪一页，按“章 · 段 · 引文”写清" track="tool">
          <UiInput v-model="revForm.source" variant="tool" aria-label="修订建议·出处" />
        </UiField>
        <div v-if="revError" class="text-[length:12px] leading-[1.5] text-[color:var(--ink-bad)]">{{ revError }}</div>
      </div>
      <template #footer>
        <UiButton track="tool" @click="revOpen = false">取消</UiButton>
        <UiButton variant="primary" track="tool" :disabled="!!busy" @click="submitRevision">加入审稿队列</UiButton>
      </template>
    </UiDialog>
  </section>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from "vue";
import UiBadge from "./components/ui/UiBadge.vue";
import UiButton from "./components/ui/UiButton.vue";
import UiCard from "./components/ui/UiCard.vue";
import UiDialog from "./components/ui/UiDialog.vue";
import UiEditor from "./components/ui/UiEditor.vue";
import UiEmptyState from "./components/ui/UiEmptyState.vue";
import UiField from "./components/ui/UiField.vue";
import UiIcon from "./components/ui/UiIcon.vue";
import UiInput from "./components/ui/UiInput.vue";
import UiTabs from "./components/ui/UiTabs.vue";
import { diffClasses, renderWritebackMarkdown } from "./writebackMd.js";

const props = defineProps({
  api: { type: Function, required: true },
  say: { type: Function, default: () => {} },
});

const open = ref(false);
const loading = ref(false);
const busy = ref("");
const err = ref("");
const msg = ref("");
const batches = ref([]);
const batch = ref(null);
const selectedBatchId = ref("");
const mode = ref("list");

const form = reactive({
  docx_path: "",
  template_dir: "",
  vault: "",
  book_name: "",
  sandbox_subdir: "",
});

/* 路径预检（2026-12-31）：选进来的文件/目录到底对不对、里面有什么，起批前先摊开。
   以前这里只有四个空文本框，用户得自己抄路径、抄完还看不见点到了什么。 */
const PREVIEW_EMPTY = () => ({
  ok: true,
  can_create: false,
  suggested_book: "",
  defaults: {
    vault: "", template_dir: "", sandbox_subdir: "rhmf-writeback",
    canonical_dirs: [], exclude_dirs: [], index_dir: "",
    has_local_config: false, local_config_rel: "config/writeback.local.yaml",
  },
  docx: {
    path: "", given: false, exists: false, is_file: false, name: "", bytes: 0,
    book_guess: "", chapters: [], paragraph_count: 0, chars: 0, error: "",
  },
  template_dir: {
    path: "", given: false, from_default: false, exists: false, is_dir: false,
    count: 0, templates: [], bad: [], error: "",
  },
  vault: {
    path: "", given: false, from_default: false, exists: false, is_dir: false,
    entries: 0, canonical_dirs: [], canonical_found: [], canonical_missing: [],
    exclude_dirs: [], index_dir: "", index_pages: 0, error: "",
  },
  sandbox: { subdir: "", book: "", book_dir: "", sandbox_root: "", exists: false, error: "", ready: false },
  problems: [],
});
const preview = ref(PREVIEW_EMPTY());
const previewing = ref(false);
const previewLoaded = ref(false);
const previewError = ref("");
const elapsed = ref(0);
const releaseProgress = ref(null);
const releaseReceipt = ref(null);
let elapsedTimer = 0;
let progressTimer = 0;

const dirty = reactive({});
const draftView = ref("split");
const draftEdit = ref("");
const queueFilter = ref("all");
const queueCollapsed = ref(readFlag("mofang_writeback_queue_collapsed"));
const refCollapsed = ref(readFlag("mofang_writeback_ref_collapsed"));
const diffOpen = ref(false);
const diffH = ref(220);
let diffDrag = null;
const currentItemId = ref("");
const listFilter = ref("all");
const listQuery = ref("");
const listSelectedId = ref("");
const listChecked = reactive({});
const bulkDecision = ref("");
const bulkTemplate = ref("");
const vaultQuery = ref("");
const searchedWord = ref("");
const searchDone = ref(false);
const searchResults = ref([]);
const searching = ref(false);
const vaultError = ref("");
const vaultRef = ref({ vault_configured: false, existing: null, same_category: [], indexes: [] });
const rightPage = ref(null);
const rejectOpen = ref(false);
const rejectNote = ref("");
const revOpen = ref(false);
const revError = ref("");
const revForm = reactive({ target_file: "", before: "", after: "", reason: "", source: "" });
const draftEditorRef = ref(null);
const rightContentEl = ref(null);
const diffBoxRef = ref(null);

function readFlag(key) {
  try { return localStorage.getItem(key) === "1"; } catch (_e) { return false; }
}
function writeFlag(key, value) {
  try { localStorage.setItem(key, value ? "1" : "0"); } catch (_e) { /* 记不住不影响本次布局 */ }
}

const STATUS_LABELS = { pending: "待审", approved: "已通过", rejected: "已驳回", skipped: "不建" };
const KIND_LABELS = { entry: "词条", supplement: "补充稿", revision: "修订建议", skip: "不建" };
const DECISION_LABELS = { new: "新建词条", supplement: "补充已有", skip: "不建" };
const DECISION_BADGE = { new: "accent", supplement: "neutral", skip: "neutral" };

const modeItems = computed(() => ([
  { id: "list", label: "词条清单" },
  { id: "review", label: "三栏审稿", disabled: !(batch.value && batch.value.released) },
]));
const queueFilters = computed(() => ([
  { id: "all", label: "全部", count: queueItems.value.length },
  { id: "pending", label: "待审", count: countOf("pending") },
  { id: "approved", label: "已通过", count: countOf("approved") },
  { id: "rejected", label: "已驳回", count: countOf("rejected") },
]));
const draftViews = [
  { id: "split", label: "左右对照" },
  { id: "preview", label: "草稿预览" },
  { id: "edit", label: "编辑草稿" },
];
const listFilters = computed(() => {
  const items = (batch.value && batch.value.items) || [];
  const cnt = (d) => items.filter((x) => x.decision === d).length;
  return [
    { id: "all", label: "全部", count: items.length },
    { id: "new", label: "新建", count: cnt("new") },
    { id: "supplement", label: "补充", count: cnt("supplement") },
    { id: "skip", label: "不建", count: cnt("skip") },
  ];
});
const filteredListItems = computed(() => {
  const items = (batch.value && batch.value.items) || [];
  const q = listQuery.value.trim().toLowerCase();
  return items.filter((it) => {
    if (listFilter.value !== "all" && it.decision !== listFilter.value) return false;
    if (!q) return true;
    return String(it.name || "").toLowerCase().includes(q)
      || String(it.category || "").toLowerCase().includes(q)
      || String(it.id || "").toLowerCase().includes(q);
  });
});
const listSelectedItem = computed(() => {
  const items = (batch.value && batch.value.items) || [];
  return items.find((x) => x.id === listSelectedId.value) || items[0] || null;
});
const listCheckedIds = computed(() => Object.keys(listChecked).filter((k) => listChecked[k]));
const allFilteredChecked = computed(() => filteredListItems.value.length > 0
  && filteredListItems.value.every((it) => !!listChecked[it.id]));
const someFilteredChecked = computed(() => filteredListItems.value.some((it) => !!listChecked[it.id]));
const bulkCanSupplement = computed(() => listCheckedIds.value.length > 0
  && listCheckedIds.value.every((id) => {
    const it = ((batch.value && batch.value.items) || []).find((x) => x.id === id);
    return !!(it && it.library && it.library.exists);
  }));

const queueItems = computed(() => {
  const b = batch.value;
  if (!b) return [];
  const entries = (b.items || []).filter((x) => x.decision !== "skip").map((x) => ({ ...x }));
  const revs = (b.revisions || []).map((x) => ({ ...x, kind: "revision" }));
  return entries.concat(revs).sort((a, b2) => {
    const ap = a.status === "pending" ? 0 : 1;
    const bp = b2.status === "pending" ? 0 : 1;
    if (ap !== bp) return ap - bp;
    return String(a.id).localeCompare(String(b2.id));
  });
});
const filteredQueue = computed(() => {
  if (queueFilter.value === "all") return queueItems.value;
  return queueItems.value.filter((x) => x.status === queueFilter.value);
});
const currentItem = computed(() => queueItems.value.find((x) => x.id === currentItemId.value) || null);
const recheckOk = computed(() => {
  const it = currentItem.value;
  return !!(it && it.recheck && it.recheck.ok);
});
const recheckErrors = computed(() => {
  const it = currentItem.value;
  return (it && it.recheck && Array.isArray(it.recheck.errors)) ? it.recheck.errors : [];
});
const draftDirty = computed(() => {
  const it = currentItem.value;
  return !!(it && draftEdit.value !== (it.draft_text || ""));
});
// 对照时预览必须跟“正在改的文本”实时走（不是已保存版本），否则左改右不动像假界面。
const draftHtml = computed(() => renderWritebackMarkdown(draftEdit.value || ""));
const diffLines = computed(() => {
  const t = currentItem.value ? currentItem.value.diff_text || "" : "";
  return t ? t.split(/\r?\n/).slice(0, 400) : [];
});
const diffCountText = computed(() => {
  const it = currentItem.value;
  if (!it) return "";
  const s = it.diff_summary || {};
  if (it.diff_text) return "新增 " + (s.added_lines ?? 0) + " 行 / 删除 " + (s.removed_lines ?? 0) + " 行";
  return "还没有差异";
});
const rightPageHtml = computed(() => (rightPage.value ? renderWritebackMarkdown(rightPage.value.content || "") : ""));

const dirtyCount = computed(() => Object.keys(dirty).length);
const nonSkipCount = computed(() => (batch.value ? (batch.value.items || []).filter((x) => x.decision !== "skip").length : 0));
const releaseTotal = computed(() => {
  const v = releaseProgress.value;
  const n = v ? Number(v.total) : 0;
  return Number.isFinite(n) && n > 0 ? n : nonSkipCount.value;
});
const releaseDone = computed(() => {
  const v = releaseProgress.value;
  const n = v ? Number(v.done) : 0;
  if (!Number.isFinite(n)) return 0;
  return Math.min(Math.max(n, 0), releaseTotal.value);
});
const releasePercent = computed(() => {
  const total = releaseTotal.value;
  return total > 0 ? Math.round((releaseDone.value / total) * 100) : 0;
});
const counts = computed(() => {
  const out = { new: 0, supplement: 0, skip: 0 };
  for (const it of (batch.value && batch.value.items) || []) {
    if (it.decision in out) out[it.decision] += 1;
  }
  return out;
});

const docxInfoText = computed(() => {
  const d = preview.value.docx;
  if (!d.given || d.error || !d.name) return "";
  const bits = [
    formatBytes(d.bytes),
    d.chapters && d.chapters.length ? d.chapters.length + " 章" : "",
    d.paragraph_count ? d.paragraph_count + " 段" : "",
    d.chars ? Number(d.chars).toLocaleString("zh-CN") + " 字" : "",
  ].filter(Boolean);
  return "已读到：" + d.name + (bits.length ? " · " + bits.join(" · ") : "");
});
const templateNamesText = computed(() => {
  const names = (preview.value.template_dir.templates || []).map((t) => t.name);
  if (!names.length) return "（无）";
  return names.slice(0, 6).join("、") + (names.length > 6 ? " 等 " + names.length + " 份" : "");
});
const vaultScopeText = computed(() => {
  const dirs = preview.value.vault.canonical_dirs || [];
  if (!dirs.length) return "（本机未配置扫描目录：会扫描整个知识库）";
  return "（扫描目录：" + dirs.join("、") + "）";
});
const missingRequired = computed(() => {
  const miss = [];
  if (!form.docx_path.trim()) miss.push("成品 Word");
  if (!form.template_dir.trim() && !preview.value.defaults.template_dir) miss.push("模板目录");
  if (!form.vault.trim() && !preview.value.defaults.vault) miss.push("知识库根目录");
  return miss;
});
const previewSummary = computed(() => {
  if (previewError.value) return previewError.value;
  if (previewing.value && !previewLoaded.value) return "正在检查所填路径…";
  const miss = missingRequired.value;
  if (miss.length) return "还差：" + miss.join("、");
  const blocks = (preview.value.problems || []).filter((p) => p.level === "block");
  if (blocks.length) return "有 " + blocks.length + " 项不可用：" + blocks[0].message;
  if (preview.value.can_create) return "预检通过：可以起批（会调用一次模型生成清单）";
  if (previewing.value) return "正在检查所填路径…";
  return "";
});
const previewTone = computed(() => {
  if (previewError.value) return "text-[color:var(--ink-bad)]";
  if ((preview.value.problems || []).some((p) => p.level === "block")) return "text-[color:var(--ink-bad)]";
  if (preview.value.can_create) return "text-[color:var(--ink-ok)]";
  return "text-[color:var(--ink-soft)]";
});

function shortId(id) {
  const s = String(id || "");
  return s.length > 18 ? s.slice(3, 18) : s;
}
function formatBytes(n) {
  const v = Number(n) || 0;
  if (v <= 0) return "";
  if (v >= 1024 * 1024) return (v / (1024 * 1024)).toFixed(1) + " MB";
  if (v >= 1024) return Math.round(v / 1024) + " KB";
  return v + " 字节";
}
function fieldProblems(field, level) {
  const list = Array.isArray(preview.value.problems) ? preview.value.problems : [];
  return list.filter((p) => p.field === field && (!level || p.level === level));
}
function fieldError(field) {
  const hit = fieldProblems(field, "block")[0];
  return hit ? hit.message : "";
}
function fieldWarns(field) {
  return fieldProblems(field, "warn").map((p) => p.message);
}
function countOf(status) {
  return queueItems.value.filter((x) => x.status === status).length;
}
function statusLabel(s) { return STATUS_LABELS[s] || s; }
function statusBadge(s) {
  if (s === "approved") return "ok";
  if (s === "rejected") return "bad";
  if (s === "pending") return "warn";
  return "neutral";
}
function kindLabel(k) { return KIND_LABELS[k] || k; }
function decisionLabel(d) { return DECISION_LABELS[d] || d; }
function decisionBadge(d) { return DECISION_BADGE[d] || "neutral"; }
function diffLineClass(ln) { return diffClasses(ln); }

async function call(path, method = "GET", body = null) {
  try {
    return await props.api(path, method, body);
  } catch (e) {
    return { status: -1, data: { error: String((e && e.message) || e) } };
  }
}
function clearMsg() { err.value = ""; msg.value = ""; releaseReceipt.value = null; }
function notify(text) {
  msg.value = text;
  try { props.say(text); } catch (_e) { /* 页面提示失败不影响动作 */ }
}

async function loadState(batchId = "") {
  loading.value = true;
  const q = batchId ? "?batch=" + encodeURIComponent(batchId) : "";
  const r = await call("/writeback/state" + q);
  loading.value = false;
  if (r.status !== 200 || !r.data || !r.data.ok) {
    err.value = "读不了成品回写状态：" + ((r.data && r.data.error) || r.status);
    return false;
  }
  batches.value = r.data.batches || [];
  if (r.data.batch) {
    batch.value = r.data.batch;
    selectedBatchId.value = r.data.batch.batch_id;
    ensureSelection();
  } else {
    batch.value = null;
    selectedBatchId.value = "";
  }
  return true;
}

async function loadBatchById(id) {
  const r = await call("/writeback/state?batch=" + encodeURIComponent(id));
  if (r.status !== 200 || !r.data || !r.data.ok || !r.data.batch) {
    err.value = "读不了这个批次：" + ((r.data && r.data.error) || r.status);
    return false;
  }
  batches.value = r.data.batches || batches.value;
  batch.value = r.data.batch;
  selectedBatchId.value = id;
  ensureSelection();
  return true;
}

function ensureSelection() {
  const list = queueItems.value;
  if (!list.length) {
    currentItemId.value = "";
    loadVaultRef(null);
    return;
  }
  const keep = list.find((x) => x.id === currentItemId.value);
  const pick = keep || list.find((x) => x.status === "pending") || list[0];
  selectItem(pick.id, true);
}

async function selectItem(id, silent = false) {
  currentItemId.value = id;
  const it = queueItems.value.find((x) => x.id === id) || null;
  draftView.value = "split";
  diffOpen.value = false;
  diffH.value = 220;
  draftEdit.value = it ? it.draft_text || "" : "";
  if (!silent) clearMsg();
  await loadVaultRef(it);
}

async function loadVaultRef(item) {
  rightPage.value = null;
  searchResults.value = [];
  searchDone.value = false;
  vaultError.value = "";
  vaultQuery.value = "";
  if (!batch.value) return;
  const q = "/writeback/vault/reference?batch=" + encodeURIComponent(batch.value.batch_id)
    + (item && item.kind !== "revision" ? "&item=" + encodeURIComponent(item.id) : "");
  const r = await call(q);
  if (r.status === 200 && r.data && r.data.ok) {
    vaultRef.value = r.data;
  } else {
    vaultRef.value = { vault_configured: false, existing: null, same_category: [], indexes: [] };
    vaultError.value = "读不了库内参考：" + ((r.data && r.data.error) || r.status);
  }
}

const WB_LAST_KEY = "nf.writeback.last";
let previewTimer = 0;
let previewSeq = 0;

function previewQuery() {
  const parts = [];
  for (const [k, v] of [
    ["docx_path", form.docx_path],
    ["template_dir", form.template_dir],
    ["vault", form.vault],
    ["sandbox_subdir", form.sandbox_subdir],
    ["book_name", form.book_name],
  ]) {
    const t = String(v || "").trim();
    if (t) parts.push(k + "=" + encodeURIComponent(t));
  }
  return parts.length ? "?" + parts.join("&") : "";
}

async function refreshPreview() {
  if (previewTimer) {
    clearTimeout(previewTimer);
    previewTimer = 0;
  }
  const seq = ++previewSeq;
  previewing.value = true;
  const r = await call("/writeback/preview" + previewQuery());
  if (seq !== previewSeq) return;
  previewing.value = false;
  if (r.status === 200 && r.data && r.data.ok) {
    preview.value = r.data;
    previewLoaded.value = true;
    previewError.value = "";
  } else {
    previewError.value = "路径预检失败：" + ((r.data && r.data.error) || r.status);
  }
}

function applyLastForm() {
  let last = null;
  try { last = JSON.parse(window.localStorage.getItem(WB_LAST_KEY) || "null"); } catch (_e) { last = null; }
  if (!last || typeof last !== "object") return;
  for (const k of ["docx_path", "template_dir", "vault", "sandbox_subdir", "book_name"]) {
    if (!String(form[k] || "").trim() && typeof last[k] === "string" && last[k].trim()) form[k] = last[k];
  }
}

function saveLastForm() {
  try {
    window.localStorage.setItem(WB_LAST_KEY, JSON.stringify({ ...form }));
  } catch (_e) { /* 记不住上次路径不影响起批 */ }
}

async function loadWizardDefaults() {
  // 顺序：当前已填 > 上次起批用过的路径（本机浏览器存储）> 工作区 writeback.local.yaml 的默认
  applyLastForm();
  const r = await call("/writeback/preview");
  const d = (r.status === 200 && r.data && r.data.ok && r.data.defaults) || null;
  if (d && d.has_local_config) {
    if (!form.vault.trim() && d.vault) form.vault = d.vault;
    if (!form.template_dir.trim() && d.template_dir) form.template_dir = d.template_dir;
    if (!form.sandbox_subdir.trim() && d.sandbox_subdir) form.sandbox_subdir = d.sandbox_subdir;
  }
  await refreshPreview();
}

async function pickPath(field, kind) {
  clearMsg();
  const dlg = window.mofangAPI && window.mofangAPI.openFileDialog;
  if (!dlg) {
    err.value = "浏览器预览里没有系统文件选择框 —— 请用桌面端打开，或直接在输入框里粘贴完整路径。";
    return;
  }
  const opts = kind === "docx"
    ? {
      title: "选择成品 Word（.docx）",
      properties: ["openFile"],
      filters: [{ name: "Word 文档", extensions: ["docx"] }, { name: "所有文件", extensions: ["*"] }],
      defaultPath: form.docx_path.trim(),
    }
    : kind === "sandbox"
      ? {
        title: "选择沙盒子文件夹（必须在知识库内）",
        properties: ["openDirectory"],
        defaultPath: form.vault.trim(),
      }
    : kind === "vault"
      ? {
        title: "选择知识库根目录（只读）",
        properties: ["openDirectory"],
        defaultPath: form.vault.trim(),
      }
      : {
        title: "选择模板目录",
        properties: ["openDirectory"],
        defaultPath: form.template_dir.trim(),
      };
  let r;
  try {
    r = await dlg(opts);
  } catch (e) {
    err.value = "打开文件选择框失败：" + String((e && e.message) || e);
    return;
  }
  if (!r || r.ok === false || r.canceled) {
    if (r && r.error && r.error !== "未选择文件") err.value = "选择失败：" + r.error;
    return;
  }
  const picked = (Array.isArray(r.paths) && r.paths[0]) || (Array.isArray(r.filePaths) && r.filePaths[0]) || "";
  if (!picked) return;
  if (field === "sandbox_subdir") {
    const rel = relInsideVault(picked);
    if (rel.error) {
      err.value = rel.error;
      return;
    }
    form.sandbox_subdir = rel.rel;
  } else {
    form[field] = picked;
  }
  await refreshPreview();
}

function relInsideVault(selected) {
  const norm = (s) => String(s || "").trim().replace(/\\/g, "/").replace(/\/+$/, "");
  const vault = norm(form.vault);
  const picked = norm(selected);
  if (!vault || !picked) return { error: "先选知识库根目录，才能在库里选沙盒子文件夹。" };
  const vLow = vault.toLowerCase();
  const pLow = picked.toLowerCase();
  if (pLow === vLow) return { error: "沙盒不能就是知识库根目录本身，请选库里的子文件夹。" };
  if (!pLow.startsWith(vLow + "/")) {
    return { error: "这个文件夹不在知识库根目录里（" + picked + "）。沙盒必须在库内。" };
  }
  return { rel: picked.slice(vault.length + 1) };
}

function formatElapsed(sec) {
  const s = Math.max(0, Math.floor(Number(sec) || 0));
  const m = Math.floor(s / 60);
  return m ? m + ":" + String(s % 60).padStart(2, "0") : s + " 秒";
}
function stopElapsed() {
  if (elapsedTimer) {
    clearInterval(elapsedTimer);
    elapsedTimer = 0;
  }
}
function startElapsed() {
  stopElapsed();
  elapsed.value = 0;
  elapsedTimer = setInterval(() => { elapsed.value += 1; }, 1000);
}
function stopProgressPoll() {
  if (progressTimer) {
    clearInterval(progressTimer);
    progressTimer = 0;
  }
}
function startProgressPoll(batchId) {
  stopProgressPoll();
  progressTimer = setInterval(async () => {
    const r = await call("/writeback/state?batch=" + encodeURIComponent(batchId));
    if (r.status === 200 && r.data && r.data.ok && r.data.batch) {
      const p = r.data.batch.release_progress;
      if (p && p.active !== false) releaseProgress.value = p;
    }
  }, 1500);
}

async function openPanel() {
  open.value = true;
  clearMsg();
  // 每次打开都现读状态：批次可能是别的进程/上一轮建的，不能拿上次缓存冒充现状。
  await loadState();
  if (batch.value) {
    mode.value = batch.value.released ? "review" : "list";
  } else {
    mode.value = "wizard";
    void loadWizardDefaults();
  }
}

function startWizard() {
  clearMsg();
  if (batch.value) {
    form.docx_path = (batch.value.source && batch.value.source.path) || form.docx_path;
    form.template_dir = batch.value.template_dir || form.template_dir;
    form.vault = batch.value.vault || form.vault;
    form.book_name = batch.value.book || "";
    form.sandbox_subdir = batch.value.sandbox_subdir || form.sandbox_subdir;
  }
  mode.value = "wizard";
  void loadWizardDefaults();
}

async function onModeChange(id) {
  if (id === "review" && !(batch.value && batch.value.released)) {
    mode.value = "list";
    err.value = "词条清单还没放行：先点“放行并生成草稿”，再进三栏审稿。";
    return;
  }
  clearMsg();
  if (id === "review" && batch.value) ensureSelection();
  if (id === "list" && batch.value) await loadBatchById(batch.value.batch_id);
}

function onModeClick(id) {
  if (id === mode.value) return;
  mode.value = id;
  void onModeChange(id);
}

/* ---------- 差异抽屉（U3=A：默认折叠成一行摘要，点开可拖高） ---------- */
async function toggleDiff() {
  diffOpen.value = !diffOpen.value;
  if (diffOpen.value) {
    await nextTick();
    if (diffBoxRef.value) diffBoxRef.value.scrollIntoView({ block: "nearest" });
  }
}
function startDiffDrag(e) {
  diffDrag = { y: e.clientY, h: diffH.value };
  window.addEventListener("mousemove", onDiffDrag);
  window.addEventListener("mouseup", stopDiffDrag);
}
function onDiffDrag(e) {
  if (!diffDrag) return;
  diffH.value = Math.min(360, Math.max(120, diffDrag.h + (e.clientY - diffDrag.y)));
}
function stopDiffDrag() {
  diffDrag = null;
  window.removeEventListener("mousemove", onDiffDrag);
  window.removeEventListener("mouseup", stopDiffDrag);
}

async function onPickBatch(id) {
  if (!id) return;
  clearMsg();
  const ok = await loadBatchById(id);
  if (ok) mode.value = batch.value && batch.value.released ? "review" : "list";
}

async function createBatch() {
  clearMsg();
  if (!form.docx_path.trim()) { err.value = "请填成品 Word 路径。"; return; }
  if (!form.template_dir.trim()) { err.value = "请填模板目录。"; return; }
  if (!form.vault.trim()) { err.value = "请填知识库根目录。"; return; }
  busy.value = "create";
  startElapsed();
  const r = await call("/writeback/create", "POST", {
    docx_path: form.docx_path.trim(),
    template_dir: form.template_dir.trim(),
    vault: form.vault.trim(),
    book_name: form.book_name.trim(),
    sandbox_subdir: form.sandbox_subdir.trim(),
  });
  stopElapsed();
  busy.value = "";
  if (r.status !== 200 || !r.data || !r.data.ok) {
    err.value = "生成清单失败：" + ((r.data && r.data.error) || r.status);
    return;
  }
  batch.value = r.data.batch;
  selectedBatchId.value = r.data.batch.batch_id;
  saveLastForm();
  for (const k of Object.keys(dirty)) delete dirty[k];
  mode.value = "list";
  notify("词条清单已生成：请逐条修改档位 / 模板列，再点“放行并生成草稿”。");
  await loadState(r.data.batch.batch_id);
}

function editField(it, field, value) {
  if (!dirty[it.id]) {
    dirty[it.id] = { decision: it.decision, template: it.template, name: it.name, category: it.category };
  }
  it[field] = value;
  dirty[it.id][field] = value;
  clearMsg();
}

/* ---------- 清单页：筛选 / 批量 / 多选 ---------- */
function resetListState() {
  listFilter.value = "all";
  listQuery.value = "";
  listSelectedId.value = "";
  for (const k of Object.keys(listChecked)) delete listChecked[k];
  bulkDecision.value = "";
  bulkTemplate.value = "";
}
function toggleListCheck(id) {
  if (listChecked[id]) delete listChecked[id];
  else listChecked[id] = true;
}
function toggleAllFiltered(ev) {
  const check = !!(ev && ev.target && ev.target.checked);
  for (const it of filteredListItems.value) {
    if (check) listChecked[it.id] = true;
    else delete listChecked[it.id];
  }
}
function clearListSelection() {
  for (const k of Object.keys(listChecked)) delete listChecked[k];
  bulkDecision.value = "";
  bulkTemplate.value = "";
}
function applyBulk() {
  const ids = listCheckedIds.value;
  if (!ids.length || (!bulkDecision.value && !bulkTemplate.value)) return;
  let n = 0;
  for (const id of ids) {
    const it = ((batch.value && batch.value.items) || []).find((x) => x.id === id);
    if (!it) continue;
    if (bulkDecision.value) editField(it, "decision", bulkDecision.value);
    if (bulkTemplate.value) editField(it, "template", bulkTemplate.value);
    n += 1;
  }
  bulkDecision.value = "";
  bulkTemplate.value = "";
  notify("已把批量修改应用到 " + n + " 条；点“保存修改”才会保存。");
}

async function saveList() {
  if (!batch.value || !dirtyCount.value) return true;
  clearMsg();
  busy.value = "list";
  const changes = Object.entries(dirty).map(([id, v]) => ({ id, ...v }));
  const r = await call("/writeback/list/save", "POST", { batch_id: batch.value.batch_id, changes });
  busy.value = "";
  if (r.status !== 200 || !r.data || !r.data.ok) {
    err.value = "保存清单失败：" + ((r.data && r.data.error) || r.status);
    return false;
  }
  for (const k of Object.keys(dirty)) delete dirty[k];
  batch.value = r.data.batch;
  notify("清单已保存。");
  return true;
}

async function releaseBatch() {
  clearMsg();
  if (!batch.value) return;
  if (dirtyCount.value) {
    const ok = await saveList();
    if (!ok) return;
  }
  busy.value = "release";
  startElapsed();
  releaseProgress.value = { active: true, total: nonSkipCount.value, done: 0, current: "" };
  startProgressPoll(batch.value.batch_id);
  const r = await call("/writeback/release", "POST", { batch_id: batch.value.batch_id });
  stopProgressPoll();
  stopElapsed();
  releaseProgress.value = null;
  busy.value = "";
  if (r.status !== 200 || !r.data || !r.data.ok) {
    const em = String((r.data && r.data.error) || r.status);
    err.value = "放行失败：" + em;
    releaseReceipt.value = {
      at: new Date().toLocaleTimeString("zh-CN", { hour12: false }),
      message: em,
    };
    return;
  }
  batch.value = r.data.batch;
  const made = (batch.value.items || []).filter((x) => x.draft_rel).length;
  mode.value = "review";
  queueFilter.value = "all";
  ensureSelection();
  notify("已放行：生成了 " + made + " 份草稿。逐条看过再点“通过”或“驳回”。");
  await loadState(batch.value.batch_id);
}

function onDraftEdit(v) {
  draftEdit.value = v;
}

async function saveDraft() {
  const it = currentItem.value;
  if (!it || !batch.value) return;
  clearMsg();
  busy.value = "draft";
  const r = await call("/writeback/draft/save", "POST", {
    batch_id: batch.value.batch_id,
    item_id: it.id,
    text: draftEdit.value,
  });
  busy.value = "";
  if (r.status !== 200 || !r.data || !r.data.ok) {
    err.value = "保存草稿失败：" + ((r.data && r.data.error) || r.status);
    return;
  }
  await loadBatchById(batch.value.batch_id);
  draftEdit.value = (currentItem.value && currentItem.value.draft_text) || draftEdit.value;
  notify(r.data.status === "pending"
    ? "草稿已保存。内容变了，状态自动回到待审。"
    : "草稿已保存。");
}

async function reviewAction(action) {
  const it = currentItem.value;
  if (!it || !batch.value) return;
  clearMsg();
  busy.value = action;
  const r = await call("/writeback/review", "POST", {
    batch_id: batch.value.batch_id,
    item_id: it.id,
    action,
  });
  busy.value = "";
  if (r.status !== 200 || !r.data || !r.data.ok) {
    err.value = "操作失败：" + ((r.data && r.data.error) || r.status);
    await loadBatchById(batch.value.batch_id);
    return;
  }
  await loadBatchById(batch.value.batch_id);
  notify(r.data.message || "已更新。");
}

function askReject() {
  rejectNote.value = "";
  rejectOpen.value = true;
}

async function doReject() {
  const it = currentItem.value;
  if (!it || !batch.value) return;
  const note = rejectNote.value.trim();
  if (!note) return;
  clearMsg();
  busy.value = "reject";
  const r = await call("/writeback/review", "POST", {
    batch_id: batch.value.batch_id,
    item_id: it.id,
    action: "reject",
    note,
  });
  busy.value = "";
  if (r.status !== 200 || !r.data || !r.data.ok) {
    err.value = "驳回失败：" + ((r.data && r.data.error) || r.status);
    return;
  }
  rejectOpen.value = false;
  await loadBatchById(batch.value.batch_id);
  notify(r.data.message || "已驳回。");
}

function openRevDialog() {
  revError.value = "";
  revForm.target_file = (vaultRef.value.existing && vaultRef.value.existing.path)
    || (currentItem.value && currentItem.value.library && currentItem.value.library.path)
    || (rightPage.value && rightPage.value.path) || "";
  revForm.before = "";
  revForm.after = "";
  revForm.reason = "";
  revForm.source = "";
  revOpen.value = true;
}

async function submitRevision() {
  if (!batch.value) return;
  revError.value = "";
  const missing = [];
  if (!revForm.target_file.trim()) missing.push("文件");
  if (!revForm.before.trim()) missing.push("改前");
  if (!revForm.after.trim()) missing.push("改后");
  if (!revForm.reason.trim()) missing.push("理由");
  if (!revForm.source.trim()) missing.push("出处");
  if (missing.length) {
    revError.value = "还缺：" + missing.join("、");
    return;
  }
  busy.value = "revision";
  const r = await call("/writeback/revision/add", "POST", {
    batch_id: batch.value.batch_id,
    target_file: revForm.target_file.trim(),
    before: revForm.before,
    after: revForm.after,
    reason: revForm.reason.trim(),
    source: revForm.source.trim(),
  });
  busy.value = "";
  if (r.status !== 200 || !r.data || !r.data.ok) {
    revError.value = "加入失败：" + ((r.data && r.data.error) || r.status);
    return;
  }
  revOpen.value = false;
  const newId = r.data.item && r.data.item.id;
  await loadBatchById(batch.value.batch_id);
  queueFilter.value = "all";
  if (newId) selectItem(newId);
  notify("修订建议已加入审稿队列。");
}

async function doVaultSearch() {
  vaultError.value = "";
  searchDone.value = false;
  if (!batch.value) return;
  const q = vaultQuery.value.trim();
  if (!q) {
    searchResults.value = [];
    return;
  }
  searching.value = true;
  const r = await call("/writeback/vault/search?batch=" + encodeURIComponent(batch.value.batch_id)
    + "&q=" + encodeURIComponent(q));
  searching.value = false;
  searchedWord.value = q;
  searchDone.value = true;
  if (r.status === 200 && r.data && r.data.ok) {
    searchResults.value = r.data.results || [];
  } else {
    searchResults.value = [];
    vaultError.value = "搜索失败：" + ((r.data && r.data.error) || r.status);
  }
}

async function openVaultPage(path) {
  if (!batch.value || !path) return;
  refCollapsed.value = false;
  vaultError.value = "";
  const r = await call("/writeback/vault/page?batch=" + encodeURIComponent(batch.value.batch_id)
    + "&path=" + encodeURIComponent(path));
  if (r.status === 200 && r.data && r.data.ok) {
    rightPage.value = r.data;
    await nextTick();
    if (rightContentEl.value) rightContentEl.value.scrollTop = 0;
  } else {
    vaultError.value = "读不了这一页：" + ((r.data && r.data.error) || r.status);
  }
}

async function openWiki(target, heading, from) {
  if (!target) {
    await scrollToHeading(from === "right" ? "right" : "draft", heading);
    return;
  }
  if (!batch.value) return;
  refCollapsed.value = false;
  vaultError.value = "";
  const r = await call("/writeback/vault/resolve?batch=" + encodeURIComponent(batch.value.batch_id)
    + "&target=" + encodeURIComponent(target));
  if (r.status === 200 && r.data && r.data.ok) {
    rightPage.value = r.data;
    await nextTick();
    if (heading) await scrollToHeading("right", heading);
  } else {
    vaultError.value = "库里没有这一页：" + target;
  }
}

async function scrollToHeading(which, text) {
  const t = String(text || "").trim();
  if (!t) return;
  if (which === "draft") {
    if (draftView.value === "edit") {
      draftView.value = "preview";
      await nextTick();
    }
    if (draftEditorRef.value) draftEditorRef.value.scrollPreviewToHeading(t);
    return;
  }
  const root = rightContentEl.value;
  if (!root) return;
  const els = Array.from(root.querySelectorAll("[data-wb-h]"));
  const exact = els.find((e) => (e.getAttribute("data-wb-h") || "").trim() === t);
  const hit = exact || els.find((e) => (e.getAttribute("data-wb-h") || "").trim().includes(t));
  if (hit && hit.scrollIntoView) hit.scrollIntoView({ block: "start" });
}

function onMdClick(ev, from) {
  const target = ev && ev.target;
  const el = target && target.closest ? target.closest("[data-wb-link]") : null;
  if (!el) return;
  ev.preventDefault();
  const link = el.getAttribute("data-wb-link") || "";
  const heading = el.getAttribute("data-wb-heading") || "";
  openWiki(link, heading, from);
}

watch(
  () => [form.docx_path, form.template_dir, form.vault, form.sandbox_subdir, form.book_name],
  () => {
    if (mode.value !== "wizard") return;
    previewError.value = "";
    if (previewTimer) clearTimeout(previewTimer);
    previewTimer = setTimeout(() => {
      previewTimer = 0;
      if (mode.value === "wizard") void refreshPreview();
    }, 300);
  },
  { flush: "post" },
);
watch(
  () => (batch.value ? batch.value.batch_id : ""),
  () => { resetListState(); },
);
watch(queueCollapsed, (v) => writeFlag("mofang_writeback_queue_collapsed", v));
watch(refCollapsed, (v) => writeFlag("mofang_writeback_ref_collapsed", v));
onBeforeUnmount(() => {
  if (previewTimer) clearTimeout(previewTimer);
  stopElapsed();
  stopProgressPoll();
  stopDiffDrag();
});

onMounted(() => {
  loadState();
});

defineExpose({ loadState });
</script>
