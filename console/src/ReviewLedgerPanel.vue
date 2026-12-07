<script setup>
/**
 * 七维评审账本面板（2026-10-20，台账二·“七维评审 + 原文举证”）。
 *
 * 数据源：GET /review/ledger（只读；?chapter=N 取单章明细）。
 * 账本由 stage5 每批落盘（data/review/NN.json），七维分数**必须**有原文举证
 * 才算分 —— 这条判据由 `utils/review_ledger` 在落盘时执行，界面只负责显示
 * “哪一维没算分、为什么”。
 *
 * 为什么不给"重算"按钮：重算是模型行为（要烧钱），而且要重跑 stage5 才有新原稿。
 * 这里只读，避免把一个看板做成第二个写入口。
 */
import { ref, computed, onMounted } from "vue";

import { API } from "./apiBase.js";
import { humanError } from "./humanError.js";
import UiButton from "./components/ui/UiButton.vue";

const emit = defineEmits(["say"]);

const data = ref(null);
const busy = ref(false);
const err = ref("");
const pick = ref(null);      // 选中的章号
const detail = ref(null);
const detailErr = ref("");
// 结构指标（2026-11-05）：七维只验“引句能否对上原文”，不判断好坏。这块把
// “对白死板 / 段落形态”这类**可确定性算**的东西摆出来，只提示人工抽样。
const struct = ref(null);
// 定位（2026-12-07）：越线项拆到段级。**只有点了才拉** —— 它要读正文重算，
// 而这个面板的纪律是“只读、不制造结论”，别在加载时就顺手算一遍。
const located = ref(null);
const locating = ref(false);
const locateErr = ref("");
// 口径升级（2026-12-07）：老工作区的 `caliber.json` 是 15 条（J01–J15），
// 没有 J16–J21 —— 于是六项结构指标**一项也判不了**，界面只写了“先升级”
// 却没有按钮。这就是“报警不收尾”。
const upgrading = ref(false);
const upgradeMsg = ref("");

async function upgradeCaliber() {
  upgrading.value = true;
  upgradeMsg.value = "";
  try {
    const r = await fetch(API + "/judge/caliber/upgrade", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    });
    const d = await r.json().catch(() => ({}));
    if (r.status !== 200 || !d.ok) {
      upgradeMsg.value = "升级失败：" + humanError(r, "补齐检查项");
      return;
    }
    const added = d.added || [];
    upgradeMsg.value = d.changed
      ? ("已升级到 v" + d.version + (added.length ? "（补了 " + added.join("、") + "）" : ""))
      : "检查标准已是最新";
    emit("say", upgradeMsg.value);
    await load();                        // 升级完重读，六项才可能算得出来
  } catch (e) {
    upgradeMsg.value = "升级失败：" + String(e).slice(0, 120);
  } finally {
    upgrading.value = false;
  }
}

async function loadLocated() {
  locating.value = true;
  locateErr.value = "";
  try {
    const r = await fetch(API + "/review/structure/locate");
    const d = await r.json().catch(() => ({}));
    if (r.status === 200 && d.ok) located.value = d.exists ? d : null;
    else locateErr.value = d.error || ("读取失败：HTTP " + r.status);
  } catch (e) {
    locateErr.value = String(e);
  } finally {
    locating.value = false;
  }
}

async function load() {
  busy.value = true;
  err.value = "";
  try {
    const r = await fetch(API + "/review/ledger");
    const d = await r.json().catch(() => ({}));
    if (r.status === 200 && d.ok) {
      data.value = d;
      aesQuestions.value = d.aesthetic_questions || [];
    } else {
      data.value = null;
      err.value = d.error || ("读取失败：HTTP " + r.status);
    }
  } catch (e) {
    err.value = String(e);
  }
  try {
    const r2 = await fetch(API + "/review/structure");
    const d2 = await r2.json().catch(() => ({}));
    struct.value = r2.status === 200 && d2.ok ? d2 : null;
  } catch (e) {
    struct.value = null;
  }
  busy.value = false;
}

async function openChapter(n) {
  pick.value = n;
  detail.value = null;
  detailErr.value = "";
  try {
    const r = await fetch(API + "/review/ledger?chapter=" + n);
    const d = await r.json().catch(() => ({}));
    if (r.status === 200 && d.ok) detail.value = d;
    else detailErr.value = d.error || ("读取失败：HTTP " + r.status);
  } catch (e) {
    detailErr.value = String(e);
  }
}

const dims = computed(() => data.value?.dimensions || []);
const rows = computed(() => data.value?.chapters || []);
const sum = computed(() => data.value?.summary || {});
const completeCount = computed(() => rows.value.filter((r) => r.complete).length);

// 结构指标（文学抽样提示）
const structDims = computed(() => struct.value?.dimensions || []);
const structSum = computed(() => struct.value?.summary || {});
const structNeed = computed(() => structSum.value.needs_sampling || []);
const structRows = computed(() => (struct.value?.chapters || []).filter((c) => c.needs_sampling));

function fmtMetric(d, v) {
  if (v == null) return "—";
  return d.unit === "比例" ? (v * 100).toFixed(1) + "%" : Number(v).toFixed(1);
}

function triggerText(t) {
  const d = structDims.value.find((x) => x.code === t.code);
  const line = d && d.unit === "比例" ? (t.limit * 100).toFixed(1) + "%" : t.limit;
  const val = d && d.unit === "比例" ? (t.value * 100).toFixed(1) + "%" : t.value;
  return `${t.label} ${val}（${t.direction === "min" ? "低于" : "高于"}线 ${line}）`;
}

/* 定位结果自带 unit，不再去 structDims 里找 —— 定位端点每次重算，
   可能包含 /review/structure 缓存里还没有的新章（作者刚手改过稿）。 */
function fmtLocatedValue(r) {
  if (r.value == null) return "—";
  return r.unit === "比例" ? (r.value * 100).toFixed(1) + "%" : Number(r.value).toFixed(2);
}
function fmtLocatedLimit(r) {
  if (r.limit == null) return "—";
  return r.unit === "比例" ? (r.limit * 100).toFixed(1) + "%" : r.limit;
}

function scoreCls(v) {
  if (v == null) return "text-xs text-[color:var(--muted)] opacity-70";
  if (v >= 8) return "text-[color:var(--ok)]";
  if (v >= 6) return "text-[color:var(--warn)]";
  return "font-semibold text-[color:var(--bad)]";
}

function dimRows() {
  const r = detail.value;
  if (!r) return [];
  return (dims.value.length ? dims.value : Object.keys(r.dims || {}).map((k) => ({ code: k, label: k })))
    .map((d) => ({ ...d, rec: (r.dims || {})[d.code] || {} }));
}

// 审美五问：整块来自 detail.aesthetic（老账本没有 → 返回空数组，界面不显示这块）
const aesQuestions = ref([]);
function aesRows() {
  const r = detail.value;
  const items = r?.aesthetic?.items || {};
  const src = aesQuestions.value.length
    ? aesQuestions.value
    : Object.keys(items).map((k) => ({ code: k, label: items[k]?.label || k }));
  return src.map((q) => ({ ...q, rec: items[q.code] || {} }));
}

onMounted(load);
defineExpose({ load });
</script>

<template>
  <div class="card">
    <div class="card-head">
      <h3>审稿账本（七维流程 + 结构指标）</h3>
      <span class="spacer"></span>
      <!-- 举证数与均分只在下面的“逻辑七维（流程）”块里显示一次 ——
           卡片头再说一遍会和块内重复，同屏两个“均分”反而让人以为是两个分。 -->
      <UiButton :disabled="busy" @click="load">{{ busy ? "读取中…" : "刷新" }}</UiButton>
    </div>
    <div class="meta">
      这一页有两件事，别混着看：<b>七维流程</b>（七个角度的检查）=流程（引句能不能对上原文、维缺不缺）；
      <b>结构指标</b>=文学抽样提示（对白与段落形态）。两者都<b>不给文学分</b> —— 写得好不好只能你自己看。
    </div>

    <div v-if="err" class="empty" style="padding:14px 0;">{{ err }}</div>
    <div v-else-if="!data" class="meta" style="padding:10px 0;">读取中…</div>
    <div v-else-if="!rows.length" class="meta" style="padding:10px 0;">
      还没有账本 —— 跑过逻辑检查（阶段 5）之后每章自动生成。
    </div>
    <template v-else>
      <div class="rl-block-head mb-0.5 mt-3.5 flex flex-wrap items-baseline gap-2.5">
        <b>七维流程（七个角度的检查）</b>
        <span class="meta">完整举证 {{ completeCount }} / {{ rows.length }} 章
          <template v-if="sum.mean != null"> · 流程均分 {{ sum.mean }}（不代表写得好）</template>
        </span>
      </div>
      <table class="rl-table mt-2.5 w-full border-collapse text-[13px]">
        <thead>
          <tr>
            <th>章</th>
            <th v-for="d in dims" :key="d.code">{{ d.label }}</th>
            <th title="七维流程分：只反映举证与维度是否齐全，不代表文学质量">流程均分</th>
            <th>审美</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in rows" :key="r.chapter" :class="pick === r.chapter ? 'bg-[color:var(--field-on)]' : ''"
              @click="openChapter(r.chapter)">
            <td class="rl-ch font-semibold">{{ r.chapter }}</td>
            <td v-for="d in dims" :key="d.code" :class="scoreCls(r.scores?.[d.code])">
              {{ r.scores?.[d.code] != null && r.complete === false && (r.unverified || []).includes(d.code)
                 ? "未举证" : (r.scores?.[d.code] ?? "—") }}
            </td>
            <td :class="scoreCls(r.mean)">{{ r.mean ?? "—" }}</td>
            <td :class="scoreCls(r.aesthetic_mean)">
              {{ r.aesthetic_mean != null ? r.aesthetic_mean : (r.aesthetic_complete ? "—" : "未评") }}
            </td>
          </tr>
        </tbody>
      </table>
      <div class="meta" style="margin-top:6px;">
        “未举证”= 该维的引用在本章原文里找不到（或引得太短/分数越界），按规则不计分。
      </div>
    </template>

    <!-- 结构指标（2026-11-05）：与七维并列的**另一件事** —— 七维验“引句对不对”，
         这块算“对白/段落形态是否可疑”。只提示人工抽样，不给文学分、不合成总分。 -->
    <div class="rl-split mt-4 border-t border-dashed border-[color:var(--border)] pt-2.5">
      <div class="rl-block-head mb-0.5 mt-3.5 flex flex-wrap items-baseline gap-2.5">
        <b>结构指标（文学抽样提示）</b>
        <span class="meta" v-if="struct && struct.exists">
          需抽样 {{ structNeed.length }} 章 · 只提示抽样，不判合格、不合成总分
        </span>
      </div>
      <div v-if="!struct || struct.exists === false" class="meta" style="padding:6px 0;">
        {{ (struct && struct.hint) || "还没有结构指标 —— 跑过阶段 5（逻辑检查）之后自动生成。" }}
      </div>
      <template v-else>
        <div v-if="struct.missing_criteria && struct.missing_criteria.length"
             class="meta" style="color: var(--warn); padding: 4px 0;">
          检查标准里还没有 {{ struct.missing_criteria.join("、") }}这几条 —— 这几项本轮判不了。          <!-- 2026-12-07：原来这里只写“先升级口径表”，**没有按钮**。
               老工作区的检查标准只有 15 条（J01–J15），六项结构指标全是“没这条”，
               等于这个面板对老用户完全无效，而他还不知道能修。 -->
          <UiButton :disabled="upgrading" data-f="caliber-upgrade"
                    title="把新增的检查项（J16–J21）补进判定标准；旧版本留档，不改你已经定过的数值"
                    style="margin-left: 8px;"
                    @click="upgradeCaliber">
            {{ upgrading ? "升级中…" : "补齐检查项" }}
          </UiButton>
          <span v-if="upgradeMsg" class="meta" style="margin-left: 6px;">{{ upgradeMsg }}</span>
        </div>
        <div class="rl-metrics my-2 grid gap-2 [grid-template-columns:repeat(auto-fit,minmax(150px,1fr))]">
          <div v-for="d in structDims" :key="d.code" class="rl-metric rounded-lg border border-[color:var(--border)] bg-[color:var(--field-dim)] px-2.5 py-2">
            <div class="rl-metric-label text-[13px] text-[color:var(--muted)]">{{ d.label }}</div>
            <div class="rl-metric-value text-lg font-semibold leading-[1.4]">{{ fmtMetric(d, (structSum.metrics_mean || {})[d.code]) }}</div>
            <div class="meta">全书均值 · 触发 {{ (structSum.triggered_count || {})[d.code] || 0 }} 章</div>
          </div>
        </div>
        <div v-if="structNeed.length" class="rl-need">
          <div class="meta" style="margin-bottom: 4px;">需人工抽样（点章号看七维明细）：</div>
          <div v-for="c in structRows" :key="c.chapter" class="rl-need-row my-1 flex flex-wrap items-baseline gap-2">
            <UiButton @click="openChapter(c.chapter)">第 {{ c.chapter }} 章</UiButton>
            <span class="meta">{{ c.triggered.map(triggerText).join("；") }}</span>
          </div>
          <!-- 定位（2026-12-07 闭环第一步）：只说“越线”是报警，不报“是哪几段”就没有下一步。 -->
          <div class="mt-2 flex flex-wrap items-center gap-2">
            <UiButton :disabled="locating" data-f="structure-locate" @click="loadLocated">
              {{ locating ? "定位中…" : "定位到第几段" }}
            </UiButton>
            <span class="meta">只把越线项拆到段级，告诉你哪几段贡献了它 —— 改不改、怎么改由你定</span>
          </div>
          <div v-if="locateErr" class="meta" style="color: var(--bad)">⚠ {{ locateErr }}</div>
          <div v-if="located" class="rl-located mt-2">
            <div v-for="c in (located.chapters || [])" :key="'loc' + c.chapter">
              <template v-if="(c.located || []).length">
                <div class="meta" style="margin-top: 6px;"><b>第 {{ c.chapter }} 章</b></div>
                <div v-for="r in c.located" :key="c.chapter + r.code"
                     class="my-1 rounded-md border-l-[3px] border-l-[color:var(--warn)] bg-[color:var(--field-dim)] px-2.5 py-1.5">
                  <div class="flex flex-wrap items-baseline gap-2">
                    <b class="text-[13px]">{{ r.label }}</b>
                    <span class="meta">{{ fmtLocatedValue(r) }}（{{ r.direction === "min" ? "低于" : "高于" }}线 {{ fmtLocatedLimit(r) }}）</span>
                  </div>
                  <div class="meta">{{ r.hint }}</div>
                  <div v-if="r.items_kind === 'speakers'">
                    <div v-for="it in (r.items || [])" :key="it.speaker" class="meta">
                      · {{ it.speaker }}：{{ it.turns }} 句，平均 {{ it.avg }} 字
                    </div>
                    <div v-if="(r.items || []).length < 2" class="meta">
                      （说话人不足两人 —— 这一项判不了，不是合格）
                    </div>
                  </div>
                  <div v-else>
                    <div v-for="(it, i) in (r.items || [])" :key="i" class="meta">
                      <template v-if="it.pairs">
                        · 最长一串 {{ it.pairs }} 组，第 {{ it.from_para }}–{{ it.to_para }} 段：{{ it.sample }}
                      </template>
                      <template v-else-if="it.quote">
                        · 第 {{ it.para }} 段（陈述句，不是提问）：{{ it.quote }}
                      </template>
                      <template v-else>
                        · 第 {{ it.para }} 段（{{ it.hanzi }} 汉字）：{{ it.text }}
                      </template>
                    </div>
                  </div>
                </div>
              </template>
            </div>
          </div>
        </div>
        <div v-else class="meta" style="padding: 4px 0;">
          本轮没有越线项 —— 指标不等于评价，仍建议抽读一章。
        </div>
      </template>
    </div>

    <div v-if="detail" class="rl-detail mt-3.5 border-t border-[color:var(--border)] pt-2.5">
      <div class="card-head">
        <h4>第 {{ detail.chapter }} 章</h4>
        <span class="spacer"></span>
        <span class="meta" v-if="detail.summary">{{ detail.summary }}</span>
      </div>
      <div v-for="d in dimRows()" :key="d.code" class="rl-dim my-[7px] rounded-md border-l-[3px] border-l-[color:var(--border)] bg-[color:var(--field-dim)] px-3 py-[7px]" :class="scoreCls(d.rec.score)">
        <div class="rl-dim-head flex flex-wrap items-baseline gap-2.5">
          <b>{{ d.rec.label || d.label }}</b>
          <span class="rl-score font-semibold">{{ d.rec.verified ? d.rec.score + " / 10" : "未计分" }}</span>
          <span class="meta" v-if="!d.rec.verified">{{ d.rec.reason }}</span>
        </div>
        <blockquote v-if="d.rec.quote" class="rl-quote my-1.5 whitespace-pre-wrap break-words rounded-none border-l-2 border-[color:var(--border)] bg-[color:var(--field-inset)] px-2.5 py-1.5 text-[13px] leading-[1.7]">{{ d.rec.quote }}</blockquote>
        <div class="meta" v-if="d.rec.note">{{ d.rec.note }}</div>
      </div>

      <!-- 审美五问（2026-10-20）：七维管"没写错"，五问管"写得好不好"。
           另开一块、独立判据（一问一句，同一句只算第一处）；老账本没有这块 → 整块不显示。 -->
      <template v-if="aesRows().length">
        <div class="rl-aes-head mb-0.5 mt-3.5 flex flex-wrap items-baseline gap-2.5 border-t border-dashed border-[color:var(--border)] pt-2.5">
          <b>审美五问（五个审美问题）</b>
          <span class="meta">
            {{ detail.aesthetic_complete ? "五问齐全" : "有未举证的问题" }}
            <template v-if="detail.aesthetic?.mean != null"> · 均分 {{ detail.aesthetic.mean }}</template>
          </span>
        </div>
        <div v-for="q in aesRows()" :key="q.code" class="rl-dim my-[7px] rounded-md border-l-[3px] border-l-[color:var(--border)] bg-[color:var(--field-dim)] px-3 py-[7px]" :class="scoreCls(q.rec.score)">
          <div class="rl-dim-head flex flex-wrap items-baseline gap-2.5">
            <b>{{ q.rec.label || q.label }}</b>
            <span class="rl-score font-semibold">{{ q.rec.verified ? q.rec.score + " / 10" : "未计分" }}</span>
            <span class="meta" v-if="!q.rec.verified">{{ q.rec.reason }}</span>
          </div>
          <blockquote v-if="q.rec.quote" class="rl-quote my-1.5 whitespace-pre-wrap break-words rounded-none border-l-2 border-[color:var(--border)] bg-[color:var(--field-inset)] px-2.5 py-1.5 text-[13px] leading-[1.7]">{{ q.rec.quote }}</blockquote>
          <div class="meta" v-if="q.rec.note">{{ q.rec.note }}</div>
        </div>
      </template>
    </div>
    <div v-else-if="detailErr" class="meta" style="padding:8px 0;">{{ detailErr }}</div>
  </div>
</template>

