<script setup>
/**
 * 校对面板（stage 5.5：润色后、交付 Word 前）。
 *
 * 数据源：GET /proofread/report（schema 与 review_report 对齐）
 * 触发：  POST /proofread/run {scope, llm, dry_run}
 * 闭环：  勾选"建议" → POST /refine/chapter 定向精修本章（复用既有精修链路）
 *
 * 确定性检查（标点/错字/格式/节奏）零 token；LLM 语义校对默认关闭，需显式勾选。
 */
import { ref, computed, onMounted } from "vue";

import { API } from "./apiBase.js";
const emit = defineEmits(["say"]);

async function api(path, method = "GET", body = null) {
  const opt = { method, headers: { "Content-Type": "application/json" } };
  if (body) opt.body = JSON.stringify(body);
  const r = await fetch(API + path, opt);
  let data = {};
  try { data = await r.json(); } catch (e) { /* empty */ }
  return { status: r.status, data };
}

function say(msg) { emit("say", msg); }

const report = ref(null);
const running = ref(false);
const scope = ref("");          // "" = 自动（refined > checked > raw）
const useLlm = ref(false);
const expanded = ref(new Set());
const picked = ref({});         // { "章号_findingId": true } 默认全选
const refining = ref(null);     // 正在精修的章号

const chapters = computed(() => (report.value?.chapters || []).filter((c) => c.n !== null));
const rhythmChapter = computed(() => (report.value?.chapters || []).find((c) => c.n === null));
const summary = computed(() => report.value?.summary || {});
const rhythm = computed(() => report.value?.rhythm || {});

const pickedCount = computed(() =>
  Object.values(picked.value).filter(Boolean).length);
const totalFindings = computed(() =>
  chapters.value.reduce((s, c) => s + (c.findings?.length || 0), 0));

function wordBars() {
  const rs = (rhythm.value.chapters || {});
  const ns = Object.keys(rs).map(Number).sort((a, b) => a - b);
  if (!ns.length) return [];
  const max = Math.max(...ns.map((n) => rs[n].word_count || 1));
  const outlierNs = new Set((rhythm.value.outliers || []).map((o) => o.n));
  return ns.map((n) => ({
    n,
    h: Math.max(2, Math.round(((rs[n].word_count || 0) / max) * 100)),
    words: rs[n].word_count,
    outlier: outlierNs.has(n),
    dialogue: rs[n].dialogue_ratio,
  }));
}

const sevIcon = (s) => ({ error: "🔴", warn: "🟡", info: "🔵" }[s] || "⚪");
const typeLabel = (t) => ({
  punct: "标点", typo: "错字", format: "格式",
  rhythm: "节奏", grammar: "语句", fact: "设定", name: "称谓", other: "其他",
}[t] || t);
/** 严重度 → 左边框色 + 淡底（原来由 .finding-row.sev-* 承担）。 */
const sevClass = (s) => ({
  error: "border-l-[color:var(--bad)] bg-[rgba(196,127,127,0.06)]",
  warn: "border-l-[color:var(--warn)] bg-[rgba(201,162,106,0.06)]",
  info: "border-l-[color:var(--accent)] bg-[rgba(155,143,196,0.06)]",
}[s] || "border-l-[color:var(--accent)] bg-[rgba(155,143,196,0.06)]");

function toggleChapter(n) {
  const s = expanded.value;
  s.has(n) ? s.delete(n) : s.add(n);
}

function keyOf(cn, f) { return `${cn}_${f.id}`; }

function initPicks(rep) {
  const p = {};
  for (const c of rep.chapters || []) {
    if (c.n === null) continue;
    for (const f of c.findings || []) p[keyOf(c.n, f)] = true;
  }
  picked.value = p;
}

function toggleAll(flag) {
  const p = { ...picked.value };
  for (const c of chapters.value) {
    for (const f of c.findings || []) p[keyOf(c.n, f)] = flag;
  }
  picked.value = p;
}

function pickedOf(c) {
  return (c.findings || []).filter((f) => picked.value[keyOf(c.n, f)]);
}

async function loadReport(silent = false) {
  const r = await api("/proofread/report");
  if (r.status === 200 && Array.isArray(r.data.chapters)) {
    report.value = r.data;
    initPicks(r.data);
    if (!silent) say("校对报告已加载");
  } else if (r.status === 404) {
    report.value = null;
    if (!silent) say("暂无校对报告 —— 点击“运行校对”开始检查");
  } else {
    say("报告读取失败: " + (r.data.error || r.status));
  }
}

async function runProofread() {
  if (running.value) return;
  const opts = [];
  opts.push("范围：" + (scope.value || "自动（润色稿 > 检查稿 > 原稿）"));
  opts.push("确定性检查：标点 / 错字 / 格式 / 节奏（零 token）");
  if (useLlm.value) opts.push("AI 语义校对：开启（会消耗 token）");
  if (!window.confirm("确定运行校对？\n\n" + opts.join("\n"))) return;
  running.value = true;
  try {
    const r = await api("/proofread/run", "POST", {
      scope: scope.value || null, llm: useLlm.value, dry_run: false,
    });
    if (r.status !== 202) { say("提交失败: " + (r.data.error || r.status)); return; }
    say("校对任务已提交: " + r.data.job_id);
    for (let i = 0; i < 300; i++) {
      await new Promise((res) => setTimeout(res, 2000));
      const j = await api("/jobs/" + r.data.job_id);
      if (j.status !== 200) break;
      if (j.data.state !== "running") {
        if (j.data.state === "ok") { say(j.data.result || "校对完成"); await loadReport(true); }
        else say("校对失败: " + (j.data.result || j.data.error || ""));
        return;
      }
    }
    say("校对仍在运行，可稍后点“刷新报告”查看");
  } catch (e) {
    say("错误: " + (e.message || e));
  } finally {
    running.value = false;
  }
}

/** 把选中 finding 的建议拼成一条精修意见。 */
function buildFeedback(list) {
  return list.map((f) => {
    const sug = f.suggestion || f.suggested_action || "";
    const loc = f.location ? "（位置：" + f.location + "）" : "";
    return `【${typeLabel(f.type)}】${f.detail}${loc}` + (sug ? " → " + sug : "");
  }).join("\n");
}

async function refineChapter(c) {
  const list = pickedOf(c);
  if (!list.length) return say("请先勾选本章至少一条建议");
  if (!window.confirm(
    `确定按 ${list.length} 条建议精修第 ${c.n} 章？\n\n`
    + "· 复用章节精修流程（同一个接口 refine_chapter）\n"
    + "· 旧稿自动留底（可回退）\n"
    + "· ±20% 字数铁律仍然生效")) return;
  refining.value = c.n;
  try {
    const r = await api("/refine/chapter", "POST", {
      chapter: c.n, feedback: buildFeedback(list), dry_run: false,
    });
    // self 模式不调模型：后端出的是**任务书**，没有 job —— 必须把路径报出来（2026-11-08），
    // 否则作者只会看到一句“已提交”，却不知道东西在哪。
    if (r.status === 202 && r.data && r.data.mode === "self") {
      say(`第 ${c.n} 章：已出精修任务书（不调模型）
${r.data.task}
`
          + `交给外部执行方写到 ${r.data.draft}，写完回章节页点“采用草稿”。`);
    } else if (r.status === 202) {
      say(`第 ${c.n} 章精修已提交（任务号 ${r.data.job_id}）`);
    } else {
      say("提交失败: " + ((r.data && r.data.error) || r.status));
    }
  } catch (e) {
    say("错误: " + (e.message || e));
  } finally {
    refining.value = null;
  }
}

onMounted(() => loadReport(true));
</script>

<template>
  <div class="proofread-panel">
    <div class="card">
      <div class="card-head">
        <h3>校对（润色后、交付前）</h3>
        <span class="spacer"></span>
        <select v-model="scope" class="model-select" title="校对哪一版稿件">
          <option value="">自动（润色稿优先）</option>
          <option value="refined">润色稿</option>
          <option value="checked">检查稿</option>
          <option value="raw">原稿</option>
        </select>
        <label class="llm-toggle flex items-center gap-1 text-[13px] text-[color:var(--muted)]" title="AI 语义校对会消耗 token，默认关闭">
          <input type="checkbox" v-model="useLlm" />
          AI 语义校对
        </label>
        <button class="mini primary" :disabled="running" @click="runProofread">
          {{ running ? "校对中…" : "运行校对" }}
        </button>
        <button class="mini" @click="loadReport(false)">刷新报告</button>
      </div>
      <div class="meta">
        确定性检查（标点配对 / 省略号破折号统一 / 全半角 / 高频错字 / 的地得 / 别名混用 / 字数节奏）
        零 token 开销；AI 语义校对负责设定矛盾、称谓混乱、病句，需显式开启。
      </div>
    </div>

    <div v-if="!report" class="card empty">
      暂无校对报告 —— 点击“运行校对”开始检查（不会改动任何稿件）
    </div>

    <template v-else>
      <div class="card">
        <h4>问题统计</h4>
        <div class="stat-row flex flex-wrap gap-3.5">
          <div class="cost-stat min-w-[120px] flex-1 rounded-[10px] bg-[color:var(--bg)] px-3 py-2.5"><div class="stat-label">校对章节</div>
            <div class="stat-val">{{ summary.chapters }}</div>
            <div class="stat-sub text-xs text-[color:var(--muted)]">范围 {{ report.scope }}</div></div>
          <div class="cost-stat min-w-[120px] flex-1 rounded-[10px] bg-[color:var(--bg)] px-3 py-2.5"><div class="stat-label">问题总数</div>
            <div class="stat-val">{{ summary.issues }}</div>
            <div class="stat-sub text-xs text-[color:var(--muted)]">{{ report.use_llm ? "含 LLM 语义校对" : "纯确定性" }}</div></div>
          <div class="cost-stat min-w-[120px] flex-1 rounded-[10px] bg-[color:var(--bg)] px-3 py-2.5"><div class="stat-label">🔴 错误</div>
            <div class="stat-val bad-val">{{ summary.error }}</div>
            <div class="stat-sub text-xs text-[color:var(--muted)]">必须改</div></div>
          <div class="cost-stat min-w-[120px] flex-1 rounded-[10px] bg-[color:var(--bg)] px-3 py-2.5"><div class="stat-label">🟡 警告</div>
            <div class="stat-val warn-val text-[color:var(--warn)]">{{ summary.warn }}</div>
            <div class="stat-sub text-xs text-[color:var(--muted)]">建议改</div></div>
          <div class="cost-stat min-w-[120px] flex-1 rounded-[10px] bg-[color:var(--bg)] px-3 py-2.5"><div class="stat-label">🔵 提示</div>
            <div class="stat-val">{{ summary.info }}</div>
            <div class="stat-sub text-xs text-[color:var(--muted)]">自行判断</div></div>
        </div>
      </div>

      <!-- 章节节奏 -->
      <div class="card">
        <div class="card-head">
          <h4>章节节奏</h4>
          <span class="spacer"></span>
          <span class="meta" v-if="rhythm.word_count">
            均值 {{ rhythm.word_count.mean }} 字（σ={{ rhythm.word_count.std }}，CV={{ rhythm.word_count.cv }}）
          </span>
        </div>
        <div v-if="!wordBars().length" class="empty">无节奏数据</div>
        <template v-else>
          <div class="bars flex h-[130px] items-end gap-1 px-0 pb-0 pt-2">
            <div v-for="b in wordBars()" :key="b.n" class="bar-col flex h-full flex-1 flex-col items-center justify-end"
                 :title="`第${b.n}章 · ${b.words} 字 · 对话占比 ${(b.dialogue * 100).toFixed(1)}%`">
              <div class="bar w-full max-w-[40px] rounded-t bg-[color:var(--accent-soft)] transition-[height] duration-300" :class="b.outlier ? 'bg-[color:var(--warn)]' : ''" :style="{ height: b.h + '%' }"></div>
              <div class="bar-x mt-[3px] text-[11px] text-[color:var(--muted)]">{{ b.n }}</div>
            </div>
          </div>
          <div class="meta">
            <span v-if="rhythm.outliers?.length" class="bad-val text-[color:var(--bad)]">
              字数离群：{{ rhythm.outliers.map((o) => `第${o.n}章 ${o.delta_pct > 0 ? "+" : ""}${o.delta_pct}%`).join("、") }}
            </span>
            <span v-else>各章字数分布均匀 ✓</span>
            <span v-if="rhythm.dialogue_ratio">
              · 对话占比 {{ (rhythm.dialogue_ratio.min * 100).toFixed(1) }}% ~
              {{ (rhythm.dialogue_ratio.max * 100).toFixed(1) }}%
              （均 {{ (rhythm.dialogue_ratio.mean * 100).toFixed(1) }}%）
            </span>
          </div>
          <div v-for="f in (rhythmChapter?.findings || [])" :key="f.id" class="rhythm-note mt-1.5 text-[13px] text-[color:var(--ink)]">
            {{ sevIcon(f.severity) }} {{ f.detail }}
            <span v-if="f.suggestion" class="meta">— {{ f.suggestion }}</span>
          </div>
        </template>
      </div>

      <!-- 批量操作 -->
      <div class="card">
        <div class="card-head">
          <span class="meta">已勾选 <b>{{ pickedCount }}</b> / {{ totalFindings }} 条建议</span>
          <span class="spacer"></span>
          <button class="mini" @click="toggleAll(true)">全选</button>
          <button class="mini" @click="toggleAll(false)">全不选</button>
        </div>
      </div>

      <!-- 逐章问题 -->
      <div v-for="c in chapters" :key="c.n" class="card chapter-card overflow-hidden p-0">
        <div class="chapter-head flex cursor-pointer select-none items-center gap-2.5 px-4 py-3 hover:bg-[rgba(155,143,196,0.06)]" @click="toggleChapter(c.n)">
          <span class="stage-no" :class="c.findings?.length ? 'bg-[color:var(--accent)] text-white' : ''">{{ c.n }}</span>
          <span class="chapter-title font-medium">{{ c.title }}</span>
          <span class="finding-count text-[13px] text-[color:var(--muted)]">{{ c.word_count }} 字 · {{ c.findings?.length || 0 }} 条</span>
          <span class="spacer"></span>
          <button class="mini primary" :disabled="refining === c.n || !pickedOf(c).length"
                  @click.stop="refineChapter(c)">
            {{ refining === c.n ? "提交中…" : `按建议精修（${pickedOf(c).length}）` }}
          </button>
          <span class="expand-icon text-[11px] text-[color:var(--muted)]">{{ expanded.has(c.n) ? "▼" : "▶" }}</span>
        </div>

        <div v-if="expanded.has(c.n)" class="chapter-body border-t border-[color:var(--border)] px-4 py-3">
          <div v-if="!c.findings?.length" class="no-issues py-2 text-[13px] text-[color:var(--ok)]">无问题 ✓</div>
          <div v-for="f in c.findings" :key="f.id" class="finding-row mb-2 rounded-lg border-l-[3px] border-l-transparent px-3 py-2.5" :class="sevClass(f.severity)">
            <div class="finding-header mb-1 flex items-center gap-2">
              <input type="checkbox" v-model="picked[keyOf(c.n, f)]" />
              <span class="sev-icon text-[13px]">{{ sevIcon(f.severity) }}</span>
              <span class="finding-type text-[13px] font-medium">{{ typeLabel(f.type) }}</span>
              <span v-if="f.source === 'llm'" class="pill st-running">模型</span>
              <span class="finding-id ml-auto text-xs text-[color:var(--muted)]">{{ f.id }}</span>
            </div>
            <div class="finding-detail mb-[3px] text-[13px] leading-[1.6]">{{ f.detail }}</div>
            <div v-if="f.location" class="finding-loc text-[13px] text-[color:var(--muted)]">位置：{{ f.location }}</div>
            <div v-if="f.suggestion" class="finding-suggestion mt-0.5 text-[13px] text-[color:var(--muted)]">建议：{{ f.suggestion }}</div>
          </div>
        </div>
      </div>

      <div class="card meta">
        报告会存进工作区（一份数据 + 一份可读版）·
        确定性部分完全离线，不消耗 token ·
        “按建议精修”走现有的章节精修流程（自动备份 + ±20% 字数铁律）
      </div>
    </template>
  </div>
</template>
