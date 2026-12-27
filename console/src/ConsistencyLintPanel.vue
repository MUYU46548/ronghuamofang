<script setup>
/**
 * 一致性检查（2026-12-22）—— 预制 consistency-linter 的增量规则长进墨坊。
 *
 * 数据源：`GET /consistency/report`（只读、每次现算、不调模型）。
 * 判据在 `utils/consistency_lint.py`，界面不做第二套判断。
 * 只报不拦：改哪一句由作者决定；语义矛盾不在规则范围内。
 *
 * 四块内容：
 *   - 摘要 + 说明（空章节/空设定/无原句要说清楚，不冒充通过）
 *   - 对比起点（上次保存的检查结果 → 新增 / 已解决 / 未变）
 *   - 检查结果（重复句 / 名字变体 / 角色断线 / 伏笔原文）
 *   - 出场分布（逐章色块；值来自设定集角色名 + 别名归并）
 */
import { ref, computed, onMounted } from "vue";
import { API } from "./apiBase.js";
import { postJSON } from "./guiApi.js";
import { humanError } from "./humanError.js";
import UiButton from "./components/ui/UiButton.vue";
import UiBadge from "./components/ui/UiBadge.vue";
import UiEmptyState from "./components/ui/UiEmptyState.vue";

const emit = defineEmits(["say"]);

const data = ref(null);
const busy = ref(false);
const saving = ref(false);
const err = ref("");
const saveErr = ref("");

const SEV = {
  error: { variant: "bad", label: "错误" },
  warn: { variant: "warn", label: "警告" },
  info: { variant: "neutral", label: "提示" },
};

function sevOf(f) {
  return SEV[f && f.severity] || SEV.info;
}
function fmtTime(s) {
  const v = String(s || "");
  return v ? v.replace("T", " ").slice(0, 16) : "";
}
function locationOf(f) {
  const bits = [];
  if (f.chapter != null) bits.push("第 " + f.chapter + " 章");
  if (f.file) bits.push(f.file);
  if (f.line) bits.push("第 " + f.line + " 行");
  return bits.join(" · ");
}

const summary = computed(() => data.value?.summary || { error: 0, warn: 0, info: 0, total: 0 });
const findings = computed(() => data.value?.findings || []);
const notes = computed(() => data.value?.notes || []);
const matrix = computed(() => data.value?.matrix || { cols: [], rows: [] });
const rows = computed(() => matrix.value.rows || []);
const cols = computed(() => matrix.value.cols || []);
const diff = computed(() => data.value?.baseline_diff || null);
const neverMet = computed(() => data.value?.never_met || []);
const majorRows = computed(() => rows.value.filter((r) => Number(r.span || 0) >= 10));
const fsStats = computed(() => data.value?.foreshadow?.stats || {});
const latestSnapshot = computed(() => data.value?.latest_snapshot || null);

function showTick(i) {
  if (cols.value.length <= 30) return true;
  const step = Math.max(1, Math.ceil(cols.value.length / 12));
  return i % step === 0;
}
function cellStyle(row, n) {
  if (!n) {
    return {
      background: "var(--field-dim)",
      boxShadow: "inset 0 0 0 1px var(--border)",
    };
  }
  const max = Math.max(1, Number(row.max || 1));
  const pct = Math.round(28 + 62 * Math.min(1, Number(n) / max));
  return { background: "color-mix(in srgb, var(--accent-strong) " + pct + "%, var(--field-dim))" };
}
function cellTitle(row, col, n) {
  return "第 " + (col?.no ?? "?") + " 章 · " + row.name + " 出场 " + (n || 0) + " 次";
}

async function load() {
  busy.value = true;
  err.value = "";
  try {
    const r = await fetch(API + "/consistency/report");
    const d = await r.json().catch(() => ({}));
    if (r.status === 200 && d.ok) {
      data.value = d;
    } else {
      data.value = null;
      err.value = humanError({ status: r.status, data: d }, "读取");
    }
  } catch (e) {
    data.value = null;
    err.value = "读取失败：" + String(e?.message || e);
  } finally {
    busy.value = false;
  }
}

async function saveBaseline() {
  if (saving.value || busy.value) return;
  saving.value = true;
  saveErr.value = "";
  try {
    await postJSON("/consistency/baseline", {});
    emit("say", "已把这次检查结果存为对比起点");
    await load();
  } catch (e) {
    saveErr.value = "保存失败：" + String(e?.message || e);
    emit("say", saveErr.value);
  } finally {
    saving.value = false;
  }
}

onMounted(load);
defineExpose({ load, saveBaseline });
</script>

<template>
  <div class="card" data-cl="card">
    <div class="card-head">
      <h3>一致性检查</h3>
      <span class="meta">只读 · 只做字面核对与统计，不生成也不修改正文</span>
      <span v-if="data" class="pill">{{ data.chapter_count }} 章</span>
      <span class="spacer"></span>
      <UiButton :disabled="busy || saving" @click="load">{{ busy ? "检查中…" : "重新检查" }}</UiButton>
      <UiButton data-cl="baseline-save" :disabled="busy || saving || !data" @click="saveBaseline"
                title="把这次检查结果存为对比起点；下次改稿后可以看出新增和已解决的问题">
        {{ saving ? "保存中…" : "存为对比起点" }}
      </UiButton>
    </div>

    <div v-if="err" class="meta text-[color:var(--ink-bad)]">{{ err }}</div>
    <div v-else-if="!data" class="meta">正在检查章节正文、设定与伏笔记录…</div>
    <template v-else>
      <div class="flex flex-wrap items-center gap-2">
        <UiBadge variant="bad">错误 {{ summary.error }}</UiBadge>
        <UiBadge variant="warn">警告 {{ summary.warn }}</UiBadge>
        <UiBadge variant="neutral">提示 {{ summary.info }}</UiBadge>
        <span class="meta">
          检查了 {{ data.chapter_count }} 章 · {{ data.lore?.character_count || 0 }} 个角色
          <span v-if="data.lore?.alias_count">（含 {{ data.lore.alias_count }} 个别名）</span>
          · 伏笔记录 {{ fsStats.total || 0 }} 条
          <span v-if="fsStats.evidence_checked">（有原句可核对 {{ fsStats.evidence_checked }} 条）</span>
        </span>
      </div>
      <div v-if="latestSnapshot" class="meta mt-2" data-cl="auto-snapshot">
        上次自动复查：{{ latestSnapshot.chapter != null
          ? "第 " + latestSnapshot.chapter + " 章写完后" : "手动"
        }} · {{ fmtTime(latestSnapshot.saved_at) }} · 错误 {{ latestSnapshot.summary?.error || 0 }}
        / 警告 {{ latestSnapshot.summary?.warn || 0 }} / 提示 {{ latestSnapshot.summary?.info || 0 }}
      </div>
      <div v-else class="meta mt-2" data-cl="auto-snapshot-empty">
        每章写完后会自动复查并留一份最近结果；现在还没有自动复查记录。
      </div>
      <div v-if="saveErr" class="meta mt-2 text-[color:var(--ink-bad)]">{{ saveErr }}</div>

      <div v-if="diff" class="mt-3 rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field-dim)] px-3 py-2"
           data-cl="baseline">
        <div class="flex flex-wrap items-center gap-2">
          <UiBadge variant="accent">对比起点</UiBadge>
          <span class="meta">上次保存 {{ fmtTime(diff.baseline_at) }} · {{ diff.baseline_chapters }} 章</span>
          <span class="spacer"></span>
          <UiBadge variant="bad">新增 {{ (diff.added || []).length }}</UiBadge>
          <UiBadge variant="ok">已解决 {{ (diff.fixed || []).length }}</UiBadge>
          <UiBadge variant="neutral">未变 {{ diff.unchanged || 0 }}</UiBadge>
        </div>
        <div v-if="(diff.added || []).length || (diff.fixed || []).length"
             class="mt-2 flex flex-col gap-1">
          <div v-for="(f, i) in (diff.added || []).slice(0, 6)" :key="'a' + i" class="meta">
            ＋ {{ f.title }}<span v-if="f.file">（{{ f.file }}）</span>
          </div>
          <div v-if="(diff.added || []).length > 6" class="meta">
            还有 {{ diff.added.length - 6 }} 条新增未列出
          </div>
          <div v-for="(f, i) in (diff.fixed || []).slice(0, 6)" :key="'f' + i" class="meta">
            － {{ f.title }}<span v-if="f.file">（{{ f.file }}）</span>
          </div>
          <div v-if="(diff.fixed || []).length > 6" class="meta">
            还有 {{ diff.fixed.length - 6 }} 条已解决未列出
          </div>
        </div>
      </div>
      <div v-else class="meta mt-3">
        还没有对比起点。检查完后点“存为对比起点”，下次改稿就能看出新增和已解决的问题。
      </div>

      <div v-for="(n, i) in notes" :key="'n' + i"
           class="meta mt-2 border-l-2 border-[var(--warn)] bg-[var(--field-inset)] px-2 py-1.5">
        {{ n }}
      </div>

      <div class="mt-4 border-t border-[var(--border)] pt-4">
        <div class="flex flex-wrap items-baseline gap-2">
          <h4 class="m-0 text-[length:var(--fs-body)] font-semibold text-[color:var(--ink)]">检查结果</h4>
          <span class="meta">每条都带文件、行号与原文；改哪里由你决定</span>
          <span class="spacer"></span>
          <span class="meta">共 {{ findings.length }} 条</span>
        </div>

        <UiEmptyState v-if="!findings.length" class="mt-3">
          {{ data.chapter_count === 0
            ? "还没有章节正文，读不到内容 —— 这不是通过。先写正文再来检查。"
            : "没有发现可字面核对的问题。这只说明规则覆盖到的部分干净，不等于全文无懈可击。" }}
        </UiEmptyState>

        <div v-else class="mt-3 flex flex-col gap-2">
          <div v-for="(f, i) in findings" :key="'f' + i"
               class="rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field-inset)] px-3 py-2"
               data-cl="finding">
            <div class="flex flex-wrap items-center gap-2">
              <UiBadge :variant="sevOf(f).variant">{{ sevOf(f).label }}</UiBadge>
              <span class="text-[length:var(--fs-ui)] font-semibold text-[color:var(--ink)]">{{ f.title }}</span>
              <span class="meta">{{ f.rule_label || f.rule }}</span>
            </div>
            <div class="meta mt-1">{{ f.message }}</div>
            <div v-if="f.snippet"
                 class="mt-1.5 border-l-2 border-[var(--border)] bg-[var(--field-dim)] px-2 py-1 text-[length:var(--fs-ui)] leading-[var(--lh-body)] text-[color:var(--ink)]">
              {{ f.snippet }}
            </div>
            <div class="meta mt-1">
              {{ locationOf(f) }}<span v-if="f.hint"> · {{ f.hint }}</span>
            </div>
          </div>
        </div>
      </div>

      <div class="mt-4 border-t border-[var(--border)] pt-4" data-cl="heat">
        <div class="flex flex-wrap items-baseline gap-2">
          <h4 class="m-0 text-[length:var(--fs-body)] font-semibold text-[color:var(--ink)]">出场分布</h4>
          <span class="meta">每列一章，色块越明显表示这一章出现得越多；悬停看章号和次数</span>
          <span class="spacer"></span>
          <span v-if="rows.length" class="meta">{{ rows.length }} 个角色 · {{ cols.length }} 章</span>
        </div>

        <UiEmptyState v-if="!cols.length || !rows.length" class="mt-3">
          {{ !cols.length ? "还没有章节正文，画不出出场分布。" : "设定集里还没有角色，画不出出场分布。" }}
        </UiEmptyState>

        <template v-else>
          <div class="mt-3 overflow-x-auto pb-1">
            <div class="inline-block min-w-max">
              <div class="flex items-center gap-1">
                <span class="w-[104px] flex-none"></span>
                <span v-for="(c, i) in cols" :key="'h' + c.no"
                      class="w-[16px] flex-none text-center text-[length:var(--fs-cap)] leading-none text-[color:var(--muted)]">
                  <template v-if="showTick(i)">{{ c.no }}</template>
                </span>
                <span class="w-[88px] flex-none"></span>
              </div>
              <div v-for="row in rows" :key="row.name" class="mt-1 flex items-center gap-1" data-cl="heat-row">
                <span class="w-[104px] flex-none truncate text-[length:var(--fs-ui)] text-[color:var(--ink)]"
                      :class="{ 'opacity-50': !row.total }" :title="row.name">{{ row.name }}</span>
                <span v-for="(n, i) in row.cells" :key="i"
                      class="h-[16px] w-[16px] flex-none rounded-[3px]"
                      :style="cellStyle(row, n)" data-cl="heat-cell"
                      :title="cellTitle(row, cols[i], n)" :aria-label="cellTitle(row, cols[i], n)"></span>
                <span class="w-[88px] flex-none whitespace-nowrap text-right text-[length:var(--fs-cap)] text-[color:var(--muted)]">
                  {{ row.total }} 次<span v-if="row.span"> / {{ row.span }} 章</span>
                </span>
              </div>
            </div>
          </div>

          <div class="mt-2 flex flex-wrap items-center gap-2" data-cl="never-met">
            <span class="meta">{{ majorRows.length
              ? "出现过 ≥10 章的主要角色里，从未在同一章出现过的："
              : "还没有出现满 10 章的主要角色，这一项暂时无从判断。" }}</span>
            <template v-if="majorRows.length">
              <UiBadge v-if="!neverMet.length" variant="neutral">没有</UiBadge>
              <UiBadge v-for="pair in neverMet" :key="pair.join('|')" variant="neutral"
                       data-cl="never-met-pair">{{ pair[0] }} × {{ pair[1] }}</UiBadge>
            </template>
          </div>
        </template>
      </div>
    </template>
  </div>
</template>
