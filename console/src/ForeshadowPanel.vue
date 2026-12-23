<script setup>
/**
 * 伏笔台账面板（2026-10-20，预警 P1 / roadmap v0.9.3）。
 *
 * 数据源：GET /foreshadow（只读盘，零额外 token）。
 * 逐条来自**章大纲的“悬念钩子”字段**（v0.7.2 起强制），
 * “推进”由后续章文本重合判定（bigram 交集 + 覆盖率双达标）。
 *
 * 关键取舍：**回收不自动判定**。文本相似不等于"解决了"，自动判会让台账变成谎话。
 * 所以“已回收 / 已放弃”只能人点，而且**必须写理由** —— 这是唯一能防止台账被
 * 随手清空的东西。人工标记压过机器判定（与素材裁决同口径）。
 *
 * 2026-11-28：样式迁到 Tailwind + 主题变量（scoped 样式块已摘除），
 * 表格 / 徽标 / 按钮换上新基座；状态四档由 `UiBadge` 的 variant 表达，
 * 不再靠 `.fsp-open/.fsp-closed` 这种一档一个类名（那正是漂移的源头）。
 * 有意保留：超期行整行淡琥珀底（`color-mix` 8%，与旧值同源）、
 * `fsp-ops` 列 nowrap（三颗按钮换行会撑高行高）。
 */
import { ref, computed, onMounted } from "vue";

import UiBadge from "./components/ui/UiBadge.vue";
import UiButton from "./components/ui/UiButton.vue";
import UiTable from "./components/ui/UiTable.vue";
import { API } from "./apiBase.js";

const emit = defineEmits(["say"]);

const data = ref(null);
const busy = ref(false);
const err = ref("");
// 记埋点原句（2026-12-22）：一致性检查只在有原句时才回正文逐字核对。
const editEvidence = ref(null);
const editBusy = ref(false);
const editErr = ref("");
// 作废已锚定的埋点原句（2026-12-23）：必须写原因；原引文/锚点原样保留。
const voidTarget = ref(null);
const voidReason = ref("");
const voidBusy = ref(false);
const voidErr = ref("");

const items = computed(() => (data.value && data.value.items) || []);
const summary = computed(() => (data.value && data.value.summary) || {});
const notes = computed(() => (data.value && data.value.notes) || []);
const needsReviewCount = computed(() => items.value.filter((r) => r.needs_review).length);

function isAnchored(row) {
  return !!(row && row.evidence_anchor);
}
function isVoided(row) {
  return !!(row && row.evidence_void);
}
function evidenceBadge(row) {
  if (row.needs_review) {
    return {
      variant: "warn", text: "待复核",
      title: (row.evidence_review && row.evidence_review.reason)
        || "正文改过，原句锚点可能需要复核",
    };
  }
  if (isVoided(row)) {
    return {
      variant: "neutral", text: "已作废", struck: true,
      title: "已作废（原因：" + (row.evidence_void.reason || "—") + "）；原引文与记录原样保留",
    };
  }
  if (isAnchored(row)) {
    return {
      variant: "ok", text: "已记原句",
      title: "原句已记下并固定到当时的正文版本（不可修改；要更换只能作废并写原因）",
    };
  }
  return {
    variant: "neutral", text: "未记原句",
    title: "还没有记埋点原句：这条不会被原文核对",
  };
}

const COLUMNS = [
  { key: "text", label: "线索" },
  { key: "planted", label: "埋设", cls: "whitespace-nowrap w-[88px]" },
  { key: "status", label: "状态", cls: "w-[92px]" },
  { key: "idle", label: "闲置", cls: "whitespace-nowrap w-[72px]" },
  { key: "ops", label: "操作", cls: "whitespace-nowrap" },
  // 新列放最后：既有列的序号是既有 e2e（e2e_panels_a_migrated）的定位锚点，
  // 插在中间会让“状态/操作”列错位（2026-12-22 实测 B5/B6 红）。
  { key: "evidence", label: "埋点原句", cls: "whitespace-nowrap w-[104px]" },
];

// 状态 → 徽标语义（四档）。open/advanced 用中性，回收/放弃给出可读的视觉差。
const BADGE = {
  open: { variant: "neutral", text: "未推进" },
  advanced: { variant: "accent", text: "已推进" },
  closed: { variant: "ok", text: "已回收" },
  abandoned: { variant: "neutral", text: "已放弃", struck: true },
};

function badgeOf(s) {
  return BADGE[s] || { variant: "neutral", text: s };
}

// 超期行整行淡琥珀底：颜色由主题色按 8% 调出（与旧 `tr.stale td` 同源），
// 判定条件留在组件里，UiTable 只负责把它加上某个 <tr>。
function rowCls(row) {
  return row.stale ? "bg-[color-mix(in_srgb,var(--warn)_8%,transparent)]" : "";
}

async function load() {
  busy.value = true;
  err.value = "";
  try {
    const r = await fetch(API + "/foreshadow");
    const d = await r.json().catch(() => ({}));
    if (r.status === 200 && d.ok) {
      data.value = d;
    } else {
      data.value = null;
      err.value = d.error || ("读取失败：HTTP " + r.status);
    }
  } catch (e) {
    err.value = String(e);
  } finally {
    busy.value = false;
  }
}

async function post(path, body) {
  const r = await fetch(API + path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Mofang-Source": "gui" },
    body: JSON.stringify(body),
  });
  return { status: r.status, data: await r.json().catch(() => ({})) };
}

async function mark(it, status) {
  const label = status === "closed" ? "已回收" : status === "abandoned" ? "已放弃" : "重新打开";
  let reason = "";
  if (status !== "open") {
    const v = window.prompt(
      `标记“${it.id}”为${label}。\n\n请写一句理由（必填）：\n`
      + `· 已回收：在哪一章、怎么解决的\n`
      + `· 已放弃：为什么这条不要了`,
      "");
    if (v === null) return;
    reason = String(v).trim();
    if (!reason) {
      emit("say", "“" + label + "”必须写理由 —— 否则以后没人知道为什么");
      return;
    }
  }
  busy.value = true;
  try {
    const r = await post("/foreshadow/status", { id: it.id, status, reason });
    if (r.status !== 200) {
      emit("say", "标记失败：" + (r.data.error || r.status));
      return;
    }
    emit("say", r.data.message || ("已标记为" + label));
    await load();
  } finally {
    busy.value = false;
  }
}

function openEvidence(row) {
  if (isAnchored(row)) {
    emit("say", "这条原句已记下且不可修改；要更换只能先作废并写原因。");
    return;
  }
  editErr.value = "";
  editEvidence.value = {
    id: row.id,
    text: row.text,
    planted: row.planted,
    chapter: row.planted == null ? "" : String(row.planted),
    evidence: row.evidence || "",
  };
}

function cancelEvidence() {
  if (editBusy.value) return;
  editEvidence.value = null;
  editErr.value = "";
}

function openVoid(row) {
  voidErr.value = "";
  voidReason.value = "";
  voidTarget.value = {
    id: row.id,
    text: row.text,
    evidence: row.evidence || "",
  };
}

function cancelVoid() {
  if (voidBusy.value) return;
  voidTarget.value = null;
  voidReason.value = "";
  voidErr.value = "";
}

async function confirmVoid() {
  if (!voidTarget.value || voidBusy.value) return;
  const reason = String(voidReason.value || "").trim();
  voidErr.value = "";
  if (!reason) {
    voidErr.value = "作废必须写原因 —— 以后才知道为什么放弃这条原句。";
    return;
  }
  voidBusy.value = true;
  try {
    const r = await post("/foreshadow/evidence/void", {
      id: voidTarget.value.id,
      reason,
    });
    if (r.status !== 200) {
      voidErr.value = "作废失败：" + (r.data.error || ("HTTP " + r.status));
      return;
    }
    emit("say", r.data.message || ("已作废 " + voidTarget.value.id + " 的埋点原句"));
    voidTarget.value = null;
    voidReason.value = "";
    await load();
  } finally {
    voidBusy.value = false;
  }
}

async function saveEvidence() {
  if (!editEvidence.value || editBusy.value) return;
  const cur = editEvidence.value;
  const evidence = String(cur.evidence || "").trim();
  const chapter = String(cur.chapter || "").trim();
  editErr.value = "";
  if (!evidence) {
    editErr.value = "原句不能为空 —— 空着就保持未核对，不会冒充已核对。";
    return;
  }
  if (chapter && !/^\d+$/.test(chapter)) {
    editErr.value = "埋点章号必须是整数。";
    return;
  }
  if (cur.planted == null && !chapter) {
    editErr.value = "这条伏笔没有埋点章号：先填第几章，才能回正文核对原句。";
    return;
  }
  editBusy.value = true;
  try {
    const r = await post("/foreshadow/evidence", {
      id: cur.id,
      evidence,
      planted_chapter: chapter ? Number(chapter) : null,
    });
    if (r.status !== 200) {
      editErr.value = "保存失败：" + (r.data.error || ("HTTP " + r.status));
      return;
    }
    emit("say", r.data.message || ("已记下 " + cur.id + " 的埋点原句"));
    editEvidence.value = null;
    await load();
  } finally {
    editBusy.value = false;
  }
}

onMounted(load);
defineExpose({ load });
</script>

<template>
  <div class="sep-dashed" data-cl="foreshadow">
    <div class="row-baseline mb-2">
      <b class="text-[color:var(--ink)]">伏笔清单</b>
      <span class="meta" v-if="data">
        共 {{ summary.total || 0 }} 条 · 未推进 {{ summary.open || 0 }}
        · 已推进 {{ summary.advanced || 0 }} · 已回收 {{ summary.closed || 0 }}
        · 超期 <span :class="{ 'text-[color:var(--warn)]': (summary.stale || 0) > 0 }">{{ summary.stale || 0 }}</span>
        <span v-if="needsReviewCount"> · 待复核 <span class="text-[color:var(--warn)]">{{ needsReviewCount }}</span></span>
      </span>
      <span class="spacer"></span>
      <UiButton :disabled="busy" @click="load">刷新</UiButton>
    </div>

    <div v-if="editEvidence"
         class="mb-2 rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field-inset)] px-3 py-2"
         data-cl="evidence-editor">
      <div class="meta">
        给“{{ editEvidence.id }}”记埋点原句（正文里要逐字出现的句子）：
        <span class="text-[color:var(--ink)]">{{ editEvidence.text }}</span>
      </div>
      <div class="mt-2 flex flex-wrap items-end gap-2">
        <label class="flex flex-col gap-1 text-[length:var(--fs-cap)] text-[color:var(--muted)]">
          埋点章号
          <input v-model="editEvidence.chapter" data-cl="evidence-chapter" inputmode="numeric"
                 class="h-[30px] w-[88px] rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field)] px-2 text-[length:var(--fs-ui)] text-[color:var(--ink)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                 placeholder="第几章" />
        </label>
        <label class="flex min-w-[260px] flex-1 flex-col gap-1 text-[length:var(--fs-cap)] text-[color:var(--muted)]">
          原句
          <input v-model="editEvidence.evidence" data-cl="evidence-text"
                 class="h-[30px] w-full rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field)] px-2 text-[length:var(--fs-ui)] text-[color:var(--ink)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                 placeholder="从正文里复制原句" />
        </label>
        <UiButton variant="primary" data-cl="evidence-save" :disabled="editBusy" @click="saveEvidence">保存原句</UiButton>
        <UiButton :disabled="editBusy" @click="cancelEvidence">取消</UiButton>
      </div>
      <div v-if="editErr" class="meta mt-1 text-[color:var(--ink-bad)]">{{ editErr }}</div>
      <div class="meta mt-1">保存后，一致性检查会拿这句话回正文逐字核对；没记原句的条目不会被当成已核对。已记下的原句不可修改，只能作废并写原因。</div>
    </div>

    <div v-if="voidTarget"
         class="mb-2 rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field-inset)] px-3 py-2"
         data-cl="evidence-void-editor">
      <div class="meta">
        作废“{{ voidTarget.id }}”的埋点原句：原引文与记录会原样保留，
        只是不再用于一致性核对。
        <span class="text-[color:var(--ink)]">{{ voidTarget.text }}</span>
      </div>
      <div class="mt-2 flex flex-wrap items-end gap-2">
        <label class="flex min-w-[280px] flex-1 flex-col gap-1 text-[length:var(--fs-cap)] text-[color:var(--muted)]">
          作废原因（必填）
          <input v-model="voidReason" data-cl="evidence-void-reason"
                 class="h-[30px] w-full rounded-[var(--r-sm)] border border-[var(--border)] bg-[var(--field)] px-2 text-[length:var(--fs-ui)] text-[color:var(--ink)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
                 placeholder="为什么要作废这条原句锚点" />
        </label>
        <UiButton variant="primary" data-cl="evidence-void-confirm" :disabled="voidBusy" @click="confirmVoid">
          确认作废
        </UiButton>
        <UiButton :disabled="voidBusy" data-cl="evidence-void-cancel" @click="cancelVoid">取消</UiButton>
      </div>
      <div v-if="voidErr" class="meta mt-1 text-[color:var(--ink-bad)]" data-cl="evidence-void-error">{{ voidErr }}</div>
    </div>

    <div v-if="err" class="meta text-[color:var(--bad)]">{{ err }}</div>

    <div v-else-if="data && !items.length" class="meta pb-0.5 pt-1">
      还没有可抽取的伏笔。清单来自章大纲的“悬念钩子”（阶段 3 每章一条），
      跑过阶段 3 之后这里会列出每章埋下的线。
    </div>

    <UiTable v-else-if="items.length" :columns="COLUMNS" :rows="items" row-key="id"
             :row-class="rowCls" data-cl="foreshadow-table">
      <template #cell-text="{ row }">
        <div class="leading-[1.5]">{{ row.text }}</div>
        <div class="meta mt-0.5">
          {{ row.id }}
          <span v-if="row.advanced && row.advanced.length">· 推进于第 {{ row.advanced.join('、') }} 章</span>
          <span v-else>· 埋下后一直没再提</span>
          <span v-if="row.source === 'human'"> · 人工：{{ row.reason }}</span>
        </div>
      </template>
      <template #cell-planted="{ row }">
        {{ row.planted == null ? "未定章" : ("第 " + row.planted + " 章") }}
      </template>
      <template #cell-evidence="{ row }">
        <UiBadge :variant="evidenceBadge(row).variant"
                 :struck="!!evidenceBadge(row).struck"
                 :title="evidenceBadge(row).title"
                 :data-cl="'evidence-badge-' + row.id">
          {{ evidenceBadge(row).text }}
        </UiBadge>
      </template>
      <template #cell-status="{ row }">
        <UiBadge :variant="badgeOf(row.status).variant" :struck="!!badgeOf(row.status).struck">
          {{ badgeOf(row.status).text }}
        </UiBadge>
      </template>
      <template #cell-idle="{ row }">
        <span :class="{ 'text-[color:var(--warn)]': row.stale }">{{ row.idle }} 章</span>
      </template>
      <template #cell-ops="{ row }">
        <div class="flex items-center gap-1 whitespace-nowrap">
          <UiButton :disabled="busy || row.status === 'closed'"
                    @click="mark(row, 'closed')">已回收</UiButton>
          <UiButton :disabled="busy || row.status === 'abandoned'"
                    @click="mark(row, 'abandoned')">已放弃</UiButton>
          <UiButton :disabled="busy || (row.status !== 'closed' && row.status !== 'abandoned')"
                    @click="mark(row, 'open')">重开</UiButton>
          <UiButton v-if="isAnchored(row) && !isVoided(row)" :disabled="busy || editBusy || voidBusy"
                    data-cl="evidence-void-open" @click="openVoid(row)"
                    title="已记下：原句不可修改，只能作废并写原因（原引文与记录原样保留）">
            作废原句
          </UiButton>
          <UiButton v-else-if="isVoided(row)" disabled title="这条原句已经作废，原始记录保留">
            已作废
          </UiButton>
          <UiButton v-else :disabled="busy || editBusy || voidBusy" @click="openEvidence(row)"
                    data-cl="evidence-open"
                    title="记下埋点原句，才能回正文逐字核对">
            记原句
          </UiButton>
        </div>
      </template>
    </UiTable>

    <div v-for="(n, i) in notes" :key="i"
         class="meta mt-1.5 border-l-2 border-[var(--warn)] bg-[var(--field-inset)] px-2 py-1.5">
      {{ n }}
    </div>
  </div>
</template>
