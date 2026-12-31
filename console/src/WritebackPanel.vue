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
    <!-- ============ 入口条（改稿审核页顶部） ============ -->
    <div class="flex flex-wrap items-center gap-[12px] rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--card)] px-[16px] py-[12px]">
      <div class="flex min-w-0 flex-col gap-[4px]">
        <h3 class="m-0 text-[length:15px] font-semibold leading-[1.4]">成品回写</h3>
        <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
          成品 Word → 词条清单 → 放行 → 三栏审稿 → 库内沙盒（只写沙盒，不写设定库）
        </span>
      </div>
      <span class="flex-1"></span>
      <span v-if="batch" class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
        《{{ batch.book }}》 · 待审 {{ countOf("pending") }} / 已通过 {{ countOf("approved") }} / 已驳回 {{ countOf("rejected") }}
      </span>
      <UiButton v-if="!open" variant="primary" track="tool" @click="openPanel">打开成品回写</UiButton>
      <UiButton v-else track="tool" @click="open = false">收起</UiButton>
    </div>

    <template v-if="open">
      <!-- ============ 批次工具条 ============ -->
      <div class="flex flex-wrap items-center gap-[8px] rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--card)] px-[12px] py-[8px]">
        <UiTabs
          v-if="mode !== 'wizard'"
          v-model="mode"
          :items="modeItems"
          track="tool"
          label="成品回写步骤"
          @update:model-value="onModeChange"
        />
        <span v-else class="text-[length:13px] font-semibold leading-[1.5]">第 1 步 · 起一个新批次</span>
        <span class="flex-1"></span>
        <label v-if="mode !== 'wizard' && batches.length" class="flex items-center gap-[4px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
          <span>已有批次</span>
          <select
            :value="selectedBatchId"
            class="h-[32px] max-w-[280px] rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--field)] px-[8px] text-[length:12px] leading-[1.5] text-[color:var(--ink)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
            aria-label="选择已有的成品回写批次"
            @change="onPickBatch($event.target.value)"
          >
            <option v-for="b in batches" :key="b.batch_id" :value="b.batch_id">
              《{{ b.book }}》 {{ shortId(b.batch_id) }} · {{ b.released ? "已放行" : "未放行" }}
            </option>
          </select>
        </label>
        <UiButton v-if="mode !== 'wizard'" track="tool" :disabled="busy === 'create'" @click="startWizard">新建一批</UiButton>
      </div>

      <div v-if="err" class="rounded-[var(--r-sm)] border border-solid border-[color:var(--bad)] bg-[var(--field-inset)] px-[12px] py-[8px] text-[length:13px] leading-[1.5] text-[color:var(--ink-bad)]">
        {{ err }}
      </div>
      <div v-if="msg" class="rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--field-inset)] px-[12px] py-[8px] text-[length:13px] leading-[1.5] text-[color:var(--ink-ok)]">
        {{ msg }}
      </div>

      <div v-if="loading && !batch && !batches.length" class="rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--card)] p-[12px] text-[length:13px] leading-[1.5] text-[color:var(--ink-soft)]">
        正在读取成品回写批次…
      </div>

      <UiEmptyState v-else-if="!batch && mode !== 'wizard'" track="tool">
        还没有成品回写批次。点“新建一批”，选成品 Word、模板目录与知识库根目录，墨坊会先出词条清单。
      </UiEmptyState>

      <!-- ============ 第 1 步：向导 ============ -->
      <div v-else-if="mode === 'wizard'" class="flex flex-col gap-[12px] rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--card)] p-[16px]">
        <div class="flex flex-col gap-[4px]">
          <h4 class="m-0 text-[length:15px] font-semibold leading-[1.4]">选成品 Word 与模板目录</h4>
          <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
            起批只读成品 Word 并生成词条清单，不写任何草稿；原 Word 不会被改动（先复制一份当次快照）。
          </span>
        </div>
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
                  class="h-[32px] shrink-0"
                  aria-label="选择成品 Word 文件"
                  title="用系统对话框选 .docx 文件"
                  @click="pickPath('docx_path', 'docx')"
                >浏览…</UiButton>
              </div>
              <div
                v-if="preview.docx.given"
                class="text-[length:12px] leading-[1.5]"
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
                  class="h-[32px] shrink-0"
                  aria-label="选择模板文件夹"
                  title="用系统对话框选模板文件夹"
                  @click="pickPath('template_dir', 'dir')"
                >浏览…</UiButton>
              </div>
              <div v-if="preview.template_dir.exists" class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
                找到模板 <b class="font-semibold text-[color:var(--ink)]">{{ preview.template_dir.count }}</b> 份：{{ templateNamesText }}
              </div>
              <div v-for="(w, wi) in fieldWarns('template_dir')" :key="wi" class="text-[length:12px] leading-[1.5] text-[color:var(--ink-warn)]">{{ w }}</div>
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
                  class="h-[32px] shrink-0"
                  aria-label="选择知识库文件夹"
                  title="用系统对话框选知识库根文件夹"
                  @click="pickPath('vault', 'dir')"
                >浏览…</UiButton>
              </div>
              <div v-if="preview.vault.exists" class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
                已有词条 <b class="font-semibold text-[color:var(--ink)]">{{ preview.vault.entries }}</b> 条{{ vaultScopeText }}<span v-if="preview.vault.index_dir"> · 索引页 {{ preview.vault.index_pages }} 页</span>
              </div>
              <div v-for="(w, wi) in fieldWarns('vault')" :key="wi" class="text-[length:12px] leading-[1.5] text-[color:var(--ink-warn)]">{{ w }}</div>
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
                  class="h-[32px] shrink-0"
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
        <div class="flex flex-wrap items-center gap-[8px]">
          <UiButton variant="primary" track="tool" :disabled="busy === 'create'" @click="createBatch">
            {{ busy === "create" ? "正在生成清单…" : "生成词条清单" }}
          </UiButton>
          <UiButton track="tool" :disabled="previewing" @click="refreshPreview">
            {{ previewing ? "检查中…" : "重新检查路径" }}
          </UiButton>
          <span v-if="previewSummary" class="text-[length:12px] leading-[1.5]" :class="previewTone">{{ previewSummary }}</span>
          <span
            class="text-[length:12px] leading-[1.5]"
            :class="busy === 'create' ? 'text-[color:var(--ink-warn)]' : 'text-[color:var(--ink-soft)]'"
          >
            <template v-if="busy === 'create'">正在生成清单：已等 {{ formatElapsed(elapsed) }}；模型要读完整本书并拟清单，通常要几分钟，别关窗口</template>
            <template v-else>会调用一次模型；完成后进入清单页，不写草稿</template>
          </span>
        </div>
      </div>

      <!-- ============ 第 2 步：清单页 ============ -->
      <div v-else-if="mode === 'list' && batch" class="flex flex-col gap-[12px]">
        <div class="grid grid-cols-1 gap-[8px] sm:grid-cols-2 lg:grid-cols-4">
          <div class="flex min-w-0 flex-col gap-[4px] rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--card)] px-[12px] py-[8px]">
            <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">书名</span>
            <span class="truncate text-[length:15px] font-semibold leading-[1.4]">{{ batch.book }}</span>
          </div>
          <div class="flex min-w-0 flex-col gap-[4px] rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--card)] px-[12px] py-[8px]">
            <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">源快照 sha256</span>
            <span class="truncate font-[family-name:var(--mono)] text-[length:13px] leading-[1.5]" :title="batch.source.sha256">{{ (batch.source.sha256 || "").slice(0, 16) }}…</span>
          </div>
          <div class="flex min-w-0 flex-col gap-[4px] rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--card)] px-[12px] py-[8px]">
            <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">正文字数</span>
            <span class="text-[length:15px] font-semibold leading-[1.4]">{{ batch.source.chars || 0 }} 字</span>
          </div>
          <div class="flex min-w-0 flex-col gap-[4px] rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--card)] px-[12px] py-[8px]">
            <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">清单</span>
            <span class="text-[length:15px] font-semibold leading-[1.4]">新建 {{ counts.new }} · 补充 {{ counts.supplement }} · 不建 {{ counts.skip }}</span>
          </div>
        </div>

        <div class="flex flex-col rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--card)]">
          <div class="flex flex-wrap items-center gap-[8px] border-b border-solid border-[var(--border)] px-[12px] py-[8px]">
            <h4 class="m-0 text-[length:15px] font-semibold leading-[1.4]">第 2 步 · 词条清单</h4>
            <span class="min-w-0 flex-1 text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
              放行前不写任何草稿。逐条改名字、档位、模板列；点“放行并生成草稿”后会给非“不建”的 {{ nonSkipCount }} 条逐条调模型写草稿（通常要几分钟）。
            </span>
            <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
              {{ dirtyCount ? dirtyCount + " 条未保存" : "清单已保存" }}
            </span>
            <UiButton track="tool" :disabled="!dirtyCount || !!busy" @click="saveList">保存修改</UiButton>
            <UiButton variant="primary" track="tool" :disabled="!!busy || !nonSkipCount" @click="releaseBatch">
              {{ busy === "release" ? "正在写草稿…" : "放行并生成草稿" }}
            </UiButton>
          </div>

          <div v-if="busy === 'release'" class="flex flex-col gap-[8px] border-b border-solid border-[var(--border)] px-[12px] py-[8px]">
            <div class="flex flex-wrap items-center gap-[8px] text-[length:13px] leading-[1.5]">
              <span class="font-semibold text-[color:var(--ink)]">正在生成草稿</span>
              <span>已写 {{ releaseDone }} / {{ releaseTotal }} 份</span>
              <span v-if="releaseProgress && releaseProgress.current" class="text-[color:var(--ink-soft)]">· 正在写：{{ releaseProgress.current }}</span>
              <span class="text-[color:var(--ink-soft)]">· 已等 {{ formatElapsed(elapsed) }}（模型逐条写，可能要几分钟；别关窗口）</span>
            </div>
            <div
              class="h-[4px] w-full overflow-hidden rounded-full bg-[var(--field-inset)]"
              role="progressbar"
              :aria-valuenow="releaseDone"
              :aria-valuemin="0"
              :aria-valuemax="releaseTotal"
              aria-label="放行进度"
            >
              <div class="h-full rounded-full bg-[var(--accent)] transition-[width] duration-300" :style="{ width: releasePercent + '%' }"></div>
            </div>
          </div>

          <UiEmptyState v-if="!batch.items.length" track="tool" class="m-[12px]">
            模型没有给出任何候选词条。回到第 1 步重新起一批，或换一份成品 Word。
          </UiEmptyState>

          <div v-else class="flex flex-col">
            <div
              v-for="it in batch.items"
              :key="it.id"
              class="flex flex-col gap-[8px] border-b border-solid border-[var(--border)] px-[12px] py-[12px] last:border-b-0"
            >
              <div class="flex flex-wrap items-center gap-[8px]">
                <span class="font-[family-name:var(--mono)] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">{{ it.id }}</span>
                <UiBadge :variant="decisionBadge(it.decision)" track="tool">{{ decisionLabel(it.decision) }}</UiBadge>
                <UiInput
                  :model-value="it.name"
                  variant="tool"
                  class="w-[168px]"
                  aria-label="词条名"
                  @update:model-value="(v) => editField(it, 'name', v)"
                />
                <UiInput
                  :model-value="it.category"
                  variant="tool"
                  class="w-[96px]"
                  aria-label="类别"
                  @update:model-value="(v) => editField(it, 'category', v)"
                />
                <label class="flex items-center gap-[4px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
                  <span>档位</span>
                  <select
                    :value="it.decision"
                    class="h-[32px] rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--field)] px-[8px] text-[length:12px] leading-[1.5] text-[color:var(--ink)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                    :aria-label="it.name + ' 的档位'"
                    @change="editField(it, 'decision', $event.target.value)"
                  >
                    <option value="new">新建词条</option>
                    <option value="supplement" :disabled="!(it.library && it.library.exists)">补充已有词条</option>
                    <option value="skip">不建</option>
                  </select>
                </label>
                <label class="flex items-center gap-[4px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
                  <span>模板</span>
                  <select
                    :value="it.template"
                    class="h-[32px] max-w-[240px] rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--field)] px-[8px] text-[length:12px] leading-[1.5] text-[color:var(--ink)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                    :aria-label="it.name + ' 的模板'"
                    @change="editField(it, 'template', $event.target.value)"
                  >
                    <option value="">（未选）</option>
                    <option v-for="t in batch.template_names || []" :key="t" :value="t">{{ t }}</option>
                  </select>
                </label>
                <span class="flex-1"></span>
                <UiBadge :variant="it.library && it.library.exists ? 'accent' : 'neutral'" track="tool">
                  {{ it.library && it.library.exists ? "库内已有" : "库内没有" }}
                </UiBadge>
              </div>
              <div v-if="it.library && it.library.exists" class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
                库内路径：{{ it.library.path }}
              </div>
              <div class="flex flex-col gap-[4px] text-[length:12px] leading-[1.5]">
                <div v-for="(b, i) in it.basis || []" :key="i">
                  <span class="text-[color:var(--ink-soft)]">{{ b.chapter }} · 第 {{ b.paragraph }} 段</span>
                  <span>“{{ b.quote }}”</span>
                </div>
                <div v-if="!(it.basis || []).length" class="text-[color:var(--ink-warn)]">
                  没有有效依据（模型引文未命中正文）—— 放行前请确认。
                </div>
              </div>
              <div v-if="it.reason" class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
                理由：{{ it.reason }}
              </div>
              <div v-if="it.note" class="text-[length:12px] leading-[1.5] text-[color:var(--ink-warn)]">
                提示：{{ it.note }}
              </div>
            </div>
          </div>
          <div class="border-t border-solid border-[var(--border)] px-[12px] py-[8px] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
            放行后进入“三栏审稿”逐条通过 / 驳回；通过前草稿只在墨坊这边，不会进知识库。
            通过后落沙盒：{{ batch.sandbox_book_dir }}
          </div>
        </div>
      </div>

      <!-- ============ 第 3 步：三栏审稿 ============ -->
      <div v-else-if="mode === 'review' && batch" class="flex flex-col gap-[12px]">
        <div class="flex flex-wrap items-center gap-[8px] rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--card)] px-[12px] py-[8px]">
          <h4 class="m-0 text-[length:15px] font-semibold leading-[1.4]">第 3 步 · 三栏审稿</h4>
          <span class="min-w-0 flex-1 text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
            队列｜草稿（可改）｜只读库参考 —— 只有点“通过”才写库内沙盒；驳回只记理由。
          </span>
          <UiButton track="tool" @click="openRevDialog">新增修订建议</UiButton>
        </div>

        <div class="flex flex-wrap items-start gap-[12px]">
          <!-- 左：队列 -->
          <aside class="flex w-[252px] shrink-0 flex-col gap-[8px] rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--card)] p-[8px]" aria-label="审稿队列">
            <UiTabs v-model="queueFilter" :items="queueFilters" track="tool" label="审稿队列筛选" />
            <div class="flex max-h-[560px] flex-col gap-[8px] overflow-auto">
              <button
                v-for="it in filteredQueue"
                :key="it.id"
                type="button"
                class="flex flex-col gap-[4px] rounded-[var(--r-sm)] border border-solid px-[8px] py-[8px] text-left focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                :class="it.id === currentItemId ? 'border-[var(--accent)] bg-[var(--field-inset)]' : 'border-[var(--border)] bg-[var(--card)] hover:bg-[var(--field-hover)]'"
                :aria-pressed="it.id === currentItemId ? 'true' : 'false'"
                @click="selectItem(it.id)"
              >
                <span class="flex items-center gap-[4px]">
                  <UiBadge :variant="statusBadge(it.status)" track="tool">{{ statusLabel(it.status) }}</UiBadge>
                  <UiBadge variant="neutral" track="tool">{{ kindLabel(it.kind) }}</UiBadge>
                  <span class="flex-1"></span>
                  <span class="font-[family-name:var(--mono)] text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">{{ it.id }}</span>
                </span>
                <span class="text-[length:13px] font-semibold leading-[1.5]">{{ it.name }}</span>
                <span v-if="it.kind !== 'revision' && it.template" class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">{{ it.template }}</span>
                <span v-else-if="it.kind === 'revision'" class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">{{ it.target_file }}</span>
              </button>
              <UiEmptyState v-if="!filteredQueue.length" track="tool">
                这一栏没有条目。切到“全部”看看，或回到词条清单放行本批。
              </UiEmptyState>
            </div>
          </aside>

          <!-- 中：草稿 -->
          <section class="flex min-w-0 flex-1 flex-col gap-[12px] rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--card)] p-[12px]" aria-label="草稿">
            <UiEmptyState v-if="!currentItem" track="tool">
              还没有选中词条。从左边的队列里点一条开始审。
            </UiEmptyState>
            <template v-else>
              <div class="flex flex-wrap items-center gap-[8px]">
                <h5 class="m-0 text-[length:15px] font-semibold leading-[1.4]">{{ currentItem.name }}</h5>
                <UiBadge :variant="statusBadge(currentItem.status)" track="tool">{{ statusLabel(currentItem.status) }}</UiBadge>
                <UiBadge variant="neutral" track="tool">{{ kindLabel(currentItem.kind) }}</UiBadge>
                <template v-if="currentItem.kind !== 'revision'">
                  <UiBadge :variant="recheckOk ? 'ok' : 'warn'" track="tool">{{ recheckOk ? "结构回检通过" : "结构回检未过" }}</UiBadge>
                  <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
                    模板 {{ currentItem.template || "（未选）" }} · sha {{ (currentItem.template_sha256 || "").slice(0, 12) || "—" }}
                  </span>
                </template>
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
              </div>

              <div v-if="currentItem.reject_reason" class="rounded-[var(--r-sm)] border border-solid border-[color:var(--bad)] bg-[var(--field-inset)] px-[8px] py-[4px] text-[length:13px] leading-[1.5] text-[color:var(--ink-bad)]">
                驳回理由：{{ currentItem.reject_reason }}
              </div>
              <div v-if="currentItem.kind !== 'revision' && !recheckOk && recheckErrors.length" class="rounded-[var(--r-sm)] border border-solid border-[color:var(--bad)] bg-[var(--field-inset)] px-[8px] py-[4px] text-[length:12px] leading-[1.5] text-[color:var(--ink-bad)]">
                回检未过：{{ recheckErrors.join("；") }}
              </div>
              <div v-if="currentItem.kind !== 'revision' && currentItem.template_changed" class="rounded-[var(--r-sm)] border border-solid border-[color:var(--warn)] bg-[var(--field-inset)] px-[8px] py-[4px] text-[length:12px] leading-[1.5] text-[color:var(--ink-warn)]">
                模板文件内容变了（sha256 不同）：不能再按旧回检通过，请重新起批或重新生成草稿。
              </div>

              <!-- 修订建议 -->
              <template v-if="currentItem.kind === 'revision'">
                <div class="flex flex-col gap-[8px] text-[length:13px] leading-[1.6]">
                  <div>
                    <span class="text-[color:var(--ink-soft)]">文件：</span>{{ currentItem.target_file }}
                    <UiBadge :variant="currentItem.target_exists ? 'ok' : 'warn'" track="tool" class="ml-[4px]">
                      {{ currentItem.target_exists ? "库内存在" : "库内未找到" }}
                    </UiBadge>
                  </div>
                  <div><span class="text-[color:var(--ink-soft)]">理由：</span>{{ currentItem.reason }}</div>
                  <div><span class="text-[color:var(--ink-soft)]">出处：</span>{{ currentItem.source }}</div>
                  <div class="grid grid-cols-1 gap-[8px] md:grid-cols-2">
                    <div class="rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--field-inset)] p-[8px]">
                      <div class="mb-[4px] text-[length:12px] font-semibold text-[color:var(--ink-soft)]">改前</div>
                      <pre class="m-0 whitespace-pre-wrap font-[family-name:var(--mono)] text-[length:13px] leading-[1.5]">{{ currentItem.before }}</pre>
                    </div>
                    <div class="rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--field-inset)] p-[8px]">
                      <div class="mb-[4px] text-[length:12px] font-semibold text-[color:var(--ink-soft)]">改后</div>
                      <pre class="m-0 whitespace-pre-wrap font-[family-name:var(--mono)] text-[length:13px] leading-[1.5]">{{ currentItem.after }}</pre>
                    </div>
                  </div>
                  <div class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
                    通过只把这五项目写进库内沙盒的“修订建议”目录，不会改设定库里的文件。
                  </div>
                </div>
              </template>

              <!-- 词条草稿 -->
              <template v-else>
                <div class="flex flex-wrap items-center gap-[8px]">
                  <UiTabs v-model="draftView" :items="draftViews" track="tool" label="草稿视图" />
                  <span class="flex-1"></span>
                  <UiButton
                    v-if="draftView === 'edit'"
                    track="tool"
                    :disabled="!!busy || !draftDirty"
                    @click="saveDraft"
                  >{{ busy === "draft" ? "保存中…" : "保存草稿" }}</UiButton>
                  <span v-if="draftView === 'edit'" class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
                    保存前会先过结构回检；结构不对不给保存。改一个字符也会自动回到待审。
                  </span>
                </div>

                <div v-if="draftView === 'preview'" class="max-h-[540px] overflow-auto rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--field-inset)] p-[12px]">
                  <div ref="draftPreviewEl" class="wb-md" v-html="draftHtml" @click="onMdClick($event, 'draft')"></div>
                </div>
                <div v-else class="flex flex-col gap-[8px]">
                  <UiInput
                    :model-value="draftEdit"
                    variant="code"
                    multiline
                    :rows="18"
                    class="min-h-[360px] w-full"
                    aria-label="草稿正文（可改）"
                    @update:model-value="onDraftEdit"
                  />
                  <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
                    提示：正文里不要加标题行、不要改字段名；缺内容写“（待补充）”。
                  </span>
                </div>

                <div v-if="currentItem.kind === 'supplement'" class="flex flex-col gap-[4px]">
                  <div class="flex flex-wrap items-center gap-[8px]">
                    <h6 class="m-0 text-[length:13px] font-semibold leading-[1.5]">与现库词条的差异</h6>
                    <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">{{ diffCountText }}</span>
                  </div>
                  <div v-if="diffLines.length" class="max-h-[220px] overflow-auto rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--field-inset)] p-[8px]">
                    <div
                      v-for="(ln, i) in diffLines"
                      :key="i"
                      class="whitespace-pre-wrap font-[family-name:var(--mono)] text-[length:12px] leading-[1.5]"
                      :class="diffLineClass(ln)"
                    >{{ ln || " " }}</div>
                  </div>
                  <UiEmptyState v-else track="tool">
                    还没有与现库词条的差异（草稿未生成，或现库词条读不到）。
                  </UiEmptyState>
                </div>

                <div v-if="currentItem.status === 'approved' && currentItem.sandbox_path" class="text-[length:12px] leading-[1.5] text-[color:var(--ink-ok)]">
                  已落沙盒：{{ currentItem.sandbox_path }}
                </div>
              </template>
            </template>
          </section>

          <!-- 右：只读库参考 -->
          <aside class="flex w-[300px] shrink-0 flex-col gap-[8px] rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--card)] p-[8px]" aria-label="库内参考">
            <h5 class="m-0 text-[length:13px] font-semibold leading-[1.5]">只读库参考</h5>
            <div class="flex items-center gap-[4px]">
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
            <div v-if="vaultError" class="text-[length:12px] leading-[1.5] text-[color:var(--ink-bad)]">{{ vaultError }}</div>

            <UiEmptyState v-if="!vaultRef.vault_configured" track="tool">
              读不到知识库：先在建批时填对知识库根目录（只读）。
            </UiEmptyState>

            <template v-else>
              <div v-if="searchResults.length" class="flex max-h-[160px] flex-col gap-[4px] overflow-auto rounded-[var(--r-sm)] border border-solid border-[var(--border)] p-[4px]">
                <div class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">搜索结果（{{ searchResults.length }}）</div>
                <button
                  v-for="r in searchResults"
                  :key="r.path"
                  type="button"
                  class="flex flex-col items-start gap-[4px] rounded-[4px] px-[4px] py-[4px] text-left hover:bg-[var(--field-hover)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                  @click="openVaultPage(r.path)"
                >
                  <span class="text-[length:12px] font-semibold leading-[1.5]">{{ r.name }}</span>
                  <span class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">{{ r.snippet }}</span>
                </button>
              </div>
              <div v-else-if="searchDone" class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">
                没有找到“{{ searchedWord }}”相关词条。换个词再试。
              </div>

              <div v-if="currentItem && currentItem.kind === 'supplement' && vaultRef.existing" class="flex flex-col gap-[4px]">
                <div class="text-[length:12px] font-semibold leading-[1.5]">现库词条</div>
                <button
                  type="button"
                  class="flex min-h-[28px] items-center rounded-[4px] border border-solid border-[var(--border)] bg-[var(--field-inset)] px-[8px] text-left text-[length:12px] leading-[1.5] hover:bg-[var(--field-hover)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                  @click="openVaultPage(vaultRef.existing.path)"
                >{{ vaultRef.existing.path }}</button>
              </div>

              <div class="flex flex-col gap-[4px]">
                <div class="text-[length:12px] font-semibold leading-[1.5]">同类别已有</div>
                <div v-if="vaultRef.same_category && vaultRef.same_category.length" class="flex max-h-[140px] flex-col gap-[4px] overflow-auto">
                  <button
                    v-for="e in vaultRef.same_category"
                    :key="e.path"
                    type="button"
                    class="inline-flex min-h-[28px] items-center rounded-[4px] border border-solid border-[var(--border)] bg-[var(--field-inset)] px-[8px] text-left text-[length:12px] leading-[1.5] hover:bg-[var(--field-hover)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                    @click="openVaultPage(e.path)"
                  >{{ e.name }}</button>
                </div>
                <div v-else class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">库内还没有同类别的词条。</div>
              </div>

              <div class="flex flex-col gap-[4px]">
                <div class="text-[length:12px] font-semibold leading-[1.5]">索引页入口</div>
                <div v-if="vaultRef.indexes && vaultRef.indexes.length" class="flex flex-wrap gap-[4px]">
                  <button
                    v-for="idx in vaultRef.indexes"
                    :key="idx.path"
                    type="button"
                    class="inline-flex min-h-[28px] items-center gap-[4px] rounded-[4px] border border-solid border-[var(--border)] bg-[var(--field-inset)] px-[8px] text-[length:12px] leading-[1.5] hover:bg-[var(--field-hover)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                    @click="openVaultPage(idx.path)"
                  >
                    {{ idx.name }}<span v-if="idx.recommended" class="text-[color:var(--ink-accent)]">· 推荐</span>
                  </button>
                </div>
                <div v-else class="text-[length:12px] leading-[1.5] text-[color:var(--ink-soft)]">库里没有索引页（01 索引 为空或不存在）。</div>
              </div>

              <div v-if="rightPage" class="flex min-h-0 flex-col gap-[4px] rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--field-inset)] p-[8px]">
                <div class="flex items-center gap-[4px]">
                  <span class="min-w-0 flex-1 truncate text-[length:12px] font-semibold leading-[1.5]" :title="rightPage.path">{{ rightPage.name }}</span>
                  <UiButton variant="ghost" track="tool" @click="rightPage = null">关闭</UiButton>
                </div>
                <div v-if="rightPage.headings && rightPage.headings.length" class="flex flex-wrap gap-[4px]">
                  <button
                    v-for="h in rightPage.headings"
                    :key="h.anchor"
                    type="button"
                    class="inline-flex min-h-[28px] items-center rounded-[4px] border border-solid border-[var(--border)] bg-[var(--field)] px-[6px] text-[length:12px] leading-[1.5] hover:bg-[var(--field-hover)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                    @click="scrollToHeading('right', h.text)"
                  >{{ h.text }}</button>
                </div>
                <div ref="rightContentEl" class="wb-md max-h-[360px] overflow-auto rounded-[var(--r-sm)] border border-solid border-[var(--border)] bg-[var(--card)] p-[8px]" v-html="rightPageHtml" @click="onMdClick($event, 'right')"></div>
              </div>
              <UiEmptyState v-if="!rightPage" track="tool">
                点草稿里的双链、同类别已有或索引页，就在这里看知识库原文（只读，不会改库）。
              </UiEmptyState>
            </template>
          </aside>
        </div>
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
import UiDialog from "./components/ui/UiDialog.vue";
import UiEmptyState from "./components/ui/UiEmptyState.vue";
import UiField from "./components/ui/UiField.vue";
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
let elapsedTimer = 0;
let progressTimer = 0;

const dirty = reactive({});
const draftView = ref("preview");
const draftEdit = ref("");
const queueFilter = ref("all");
const currentItemId = ref("");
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
const draftPreviewEl = ref(null);
const rightContentEl = ref(null);

const STATUS_LABELS = { pending: "待审", approved: "已通过", rejected: "已驳回", skipped: "不建" };
const KIND_LABELS = { entry: "词条", supplement: "补充稿", revision: "修订建议", skip: "不建" };
const DECISION_LABELS = { new: "新建词条", supplement: "补充已有", skip: "不建" };
const DECISION_BADGE = { new: "accent", supplement: "neutral", skip: "neutral" };

const modeItems = computed(() => ([
  { id: "list", label: "词条清单" },
  { id: "review", label: "三栏审稿", disabled: !(batch.value && batch.value.released) },
]));
const queueFilters = computed(() => ([
  { id: "all", label: "全部" },
  { id: "pending", label: "待审" },
  { id: "approved", label: "已通过" },
  { id: "rejected", label: "已驳回" },
]));
const draftViews = [
  { id: "preview", label: "草稿预览" },
  { id: "edit", label: "编辑草稿" },
];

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
  return !!(it && draftView.value === "edit" && draftEdit.value !== (it.draft_text || ""));
});
const draftHtml = computed(() => renderWritebackMarkdown(currentItem.value ? currentItem.value.draft_text || "" : ""));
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
function clearMsg() { err.value = ""; msg.value = ""; }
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
  draftView.value = "preview";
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
    err.value = "放行失败：" + ((r.data && r.data.error) || r.status);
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
  if (which === "draft" && draftView.value !== "preview") {
    draftView.value = "preview";
    await nextTick();
  }
  const root = which === "right" ? rightContentEl.value : draftPreviewEl.value;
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
onBeforeUnmount(() => {
  if (previewTimer) clearTimeout(previewTimer);
  stopElapsed();
  stopProgressPoll();
});

onMounted(() => {
  loadState();
});

defineExpose({ loadState });
</script>
