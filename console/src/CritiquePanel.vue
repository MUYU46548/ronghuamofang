<script setup>
/**
 * 批评记录（2026-12-22，问卷 `critique-ledger-20261222` S1=B）
 *
 * 挂在“写作讨论”页里的弹层（与写前问询台同一挂载点思路，**不新增顶层页签**）。
 * 只做三件作者动作：记问题 / 提写法 / 定现行或否掉；另给“否掉”带一句理由。
 * 服务端用 GUI 双因子确认“作者本人点过”，外部 Agent 调这些端点会被 403。
 *
 * 数据契约：
 *   GET  /critique/map      → {ok, book, issues[], health, stats, signature}
 *   POST /critique/issue    → 记一条问题（GUI-only）
 *   POST /critique/position → 给问题提写法（Agent 可调，服务端按来源写 by）
 *   POST /critique/argument → 写反对理由（Agent 可调）
 *   POST /critique/decide   → 定现行/否掉（GUI-only）
 *   POST /critique/supersede→ 用新写法取代现行（GUI-only，双向链接）
 *   GET  /critique/map_html → 只读批评地图快照（自包含 HTML）
 *
 * 2026-12-23 三问落地：默认一句话，可展开三层（候选写法 + 理由）；
 * 每条写法下面可补支持/反对理由；旧 7 条不迁移；节点连线图等模型稳定后再做。
 */
import { computed, reactive, ref, watch } from "vue";
import UiButton from "./components/ui/UiButton.vue";
import UiDialog from "./components/ui/UiDialog.vue";

const props = defineProps({
  api: { type: Function, required: true },
  open: { type: Boolean, default: false },
});
const emit = defineEmits(["update:open", "say"]);

const loading = ref(false);
const busy = ref(false);
const err = ref("");
const issues = ref([]);
const health = ref({ ok: true, problems: [] });
const book = ref("");
const newText = ref("");
const newDepth = ref("structure");
const newScope = ref("book");
const newChapter = ref("");
const newTerm = ref("");
const newQuote = ref("");
const expandThree = ref(false);
const newPosition = ref("");
const newArgStance = ref("pro");
const newArgText = ref("");
const reasons = reactive({});
const drafts = reactive({});
const argDrafts = reactive({});
const argStances = reactive({});
const mapOpen = ref(false);
const mapHtml = ref("");
const mapBusy = ref(false);
const anchorRows = ref([]);
const anchorBusy = ref(false);
const anchorErr = ref("");
const anchorLoaded = ref(false);
const requoteDrafts = reactive({});
const requoteChapters = reactive({});

const anchorByPos = computed(() => {
  const m = {};
  for (const r of anchorRows.value) if (r && r.position) m[r.position] = r;
  return m;
});
const missingAnchors = computed(
  () => anchorRows.value.filter((r) => r && r.state === "missing"));
const missingCount = computed(() => missingAnchors.value.length);
const issueCount = computed(() => issues.value.length);
const openIssueCount = computed(() => issues.value.filter((i) => i.status !== "settled").length);
const acceptedCount = computed(() => issues.value.reduce(
  (n, i) => n + (i.positions || []).filter((p) => p.status === "accepted").length, 0));
const problemCount = computed(() => (health.value.problems || []).length);

function depthLabel(d) {
  return { root: "根基", structure: "结构", surface: "表层" }[d] || d || "—";
}
function statusLabel(s) {
  return {
    open: "待定", accepted: "已定", rejected: "已否",
    superseded: "已被取代", amended: "部分修订",
  }[s] || s || "—";
}
function statusClass(s) {
  if (s === "accepted") return "ok";
  if (s === "rejected" || s === "superseded") return "warn";
  return "";
}
function whereText(iss) {
  const bits = [];
  if (iss.chapter) bits.push("第 " + iss.chapter + " 章");
  if (iss.term) bits.push("词：" + iss.term);
  if (iss.quote) bits.push("原句：" + iss.quote);
  return bits.join(" · ");
}
function currentOf(iss) {
  return (iss.positions || []).find((p) => p.status === "accepted") || null;
}
function anchorMissing(p) {
  const r = anchorByPos.value[p.id];
  return !!(r && r.state === "missing");
}

async function loadAnchors() {
  if (anchorBusy.value) return;
  anchorBusy.value = true;
  anchorErr.value = "";
  try {
    const r = await props.api("/critique/anchors");
    const d = (r && r.data) || {};
    if (!r || r.status !== 200 || !d.ok) {
      anchorErr.value = d.error || ("原句复查没跑起来（HTTP " + (r ? r.status : "?") + "）");
      anchorRows.value = [];
      return;
    }
    anchorRows.value = d.rows || [];
    anchorLoaded.value = true;
  } catch (e) {
    anchorErr.value = "原句复查没跑起来：" + String((e && e.message) || e);
  } finally {
    anchorBusy.value = false;
  }
}

async function requote(p) {
  const quote = String(requoteDrafts[p.id] || "").trim();
  if (!quote) { err.value = "把改稿后还在文里的新原句贴进来再保存"; return; }
  const chRaw = String(requoteChapters[p.id] ?? "").trim();
  const body = { position: p.id, quote };
  if (chRaw) body.chapter = chRaw;
  const d = await call("/critique/requote", body, "已换原句");
  if (d) requoteDrafts[p.id] = "";
}

async function reload() {
  loading.value = true;
  err.value = "";
  try {
    const r = await props.api("/critique/map");
    const d = (r && r.data) || {};
    if (!r || r.status !== 200 || !d.ok) {
      err.value = (d && d.error) || ("读不到批评记录（HTTP " + (r ? r.status : "?") + "）");
      return;
    }
    issues.value = d.issues || [];
    health.value = d.health || { ok: true, problems: [] };
    book.value = d.book || "";
    for (const iss of issues.value) {
      for (const p of iss.positions || []) {
        if (!argStances[p.id]) argStances[p.id] = "pro";
      }
    }
    // 原句复验单独起一轮，不挡列表先出来；不进写作同步路径。
    loadAnchors();
  } catch (e) {
    err.value = "读不到批评记录：" + String((e && e.message) || e);
  } finally {
    loading.value = false;
  }
}

async function call(path, body, okMsg) {
  if (busy.value) return null;
  busy.value = true;
  err.value = "";
  try {
    const r = await props.api(path, "POST", body);
    const d = (r && r.data) || {};
    if (!r || r.status !== 200 || !d.ok) {
      err.value = d.error || ("操作失败（HTTP " + (r ? r.status : "?") + "）");
      return null;
    }
    if (okMsg) emit("say", okMsg);
    await reload();
    return d;
  } catch (e) {
    err.value = "操作失败：" + String((e && e.message) || e);
    return null;
  } finally {
    busy.value = false;
  }
}

async function recordIssue() {
  const text = String(newText.value || "").trim();
  if (!text) { err.value = "先写一句你不满意的地方"; return; }
  const scope = newScope.value || "book";
  const chapterRaw = String(newChapter.value || "").trim();
  if (scope !== "book" && !chapterRaw) { err.value = "选了章/词级时要填章号"; return; }
  if (scope === "term" && !String(newTerm.value || "").trim()) {
    err.value = "选了词级时要填哪个词"; return;
  }
  const body = {
    text, depth: newDepth.value || "surface", scope,
    chapter: scope === "book" ? null : chapterRaw,
    term: scope === "term" ? String(newTerm.value || "").trim() : "",
    quote: String(newQuote.value || "").trim(),
  };
  const d = await call("/critique/issue", body, "已记下这个问题");
  if (!d) return;
  newText.value = "";
  newQuote.value = "";

  // 默认只记一句话；展开三层时把候选写法与理由一并落下。
  const posText = String(newPosition.value || "").trim();
  if (!posText) {
    expandThree.value = false;
    return;
  }
  const p = await call("/critique/position", { issue: d.id, text: posText }, "");
  if (!p) return;
  newPosition.value = "";
  const argText = String(newArgText.value || "").trim();
  if (!argText) {
    expandThree.value = false;
    return;
  }
  const a = await call("/critique/argument", {
    position: p.id, text: argText, stance: newArgStance.value || "pro",
  }, "已记下问题、写法与理由");
  if (a) {
    newArgText.value = "";
    expandThree.value = false;
  }
}

async function propose(iss) {
  const text = String(drafts[iss.id] || "").trim();
  if (!text) return;
  const d = await call("/critique/position", { issue: iss.id, text }, "已提一个写法");
  if (d) drafts[iss.id] = "";
}

async function setCurrent(iss, p) {
  const cur = currentOf(iss);
  if (cur && cur.id !== p.id) {
    const d = await call("/critique/supersede", { old: cur.id, new: p.id },
                         "已让新写法取代旧的");
    if (!d) return;
    // 取代只把旧写法作废，新写法仍是待定；再点一次“定为现行”
    await call("/critique/decide", { position: p.id, status: "accepted" }, "已定为现行");
    return;
  }
  await call("/critique/decide", { position: p.id, status: "accepted" }, "已定为现行");
}

async function reject(p) {
  const reason = String(reasons[p.id] || "").trim();
  if (!reason) { err.value = "否掉时请写一句理由（不写理由下次还会被重提）"; return; }
  const a = await call("/critique/argument", {
    position: p.id, text: reason, stance: "con",
  }, "");
  if (!a) return;
  await call("/critique/decide", { position: p.id, status: "rejected", note: reason },
             "已否掉并记下理由");
  reasons[p.id] = "";
}

async function addArgument(p) {
  const text = String(argDrafts[p.id] || "").trim();
  if (!text) return;
  const d = await call("/critique/argument", {
    position: p.id, text, stance: argStances[p.id] || "pro",
  }, "已记下理由");
  if (d) argDrafts[p.id] = "";
}

async function openMap() {
  if (mapBusy.value) return;
  mapBusy.value = true;
  err.value = "";
  try {
    const dark = typeof localStorage !== "undefined"
      && localStorage.getItem("mofang_theme") === "dark";
    const r = await props.api("/critique/map_html" + (dark ? "?dark=1" : ""));
    const d = (r && r.data) || {};
    if (!r || r.status !== 200 || !d.ok || !d.html) {
      err.value = d.error || ("读不到批评地图（HTTP " + (r ? r.status : "?") + "）");
      return;
    }
    mapHtml.value = d.html;
    mapOpen.value = true;
  } catch (e) {
    err.value = "读不到批评地图：" + String((e && e.message) || e);
  } finally {
    mapBusy.value = false;
  }
}

watch(() => props.open, (v) => {
  if (v) {
    err.value = "";
    mapOpen.value = false;
    mapHtml.value = "";
    anchorRows.value = [];
    anchorErr.value = "";
    anchorLoaded.value = false;
    for (const k of Object.keys(requoteDrafts)) delete requoteDrafts[k];
    for (const k of Object.keys(requoteChapters)) delete requoteChapters[k];
    reload();
  }
});
</script>

<template>
  <UiDialog :model-value="open" title="批评记录" width="840px"
            @update:model-value="$emit('update:open', $event)">
    <div class="cq-wrap" data-f="critique-dialog">
      <div class="cq-top">
        <span class="meta">记下你否定过的写法与理由。写作前会合并进提示词：已否的不要再提，已定的必须守住。</span>
        <span v-if="book" class="pill">{{ book }}</span>
      </div>
      <template v-if="!mapOpen">
      <div class="cq-stats">
        <span class="pill">问题 {{ issueCount }}</span>
        <span class="pill ok">已定 {{ acceptedCount }}</span>
        <span class="pill warn">未结 {{ openIssueCount }}</span>
        <span v-if="problemCount" class="pill warn" :title="JSON.stringify(health.problems)">账本结构问题 {{ problemCount }}</span>
        <span v-if="missingCount" class="pill warn" data-f="critique-anchor-missing"
              :title="missingAnchors.map((r) => r.text).join('；')">原句找不到 {{ missingCount }}</span>
        <span v-if="anchorErr" class="pill warn" :title="anchorErr">原句还没复查成</span>
        <span style="flex: 1"></span>
        <UiButton :disabled="anchorBusy || loading || busy" data-f="critique-anchor-recheck"
                  @click="loadAnchors">{{ anchorBusy ? "复查中…" : "复查原句" }}</UiButton>
        <UiButton :disabled="loading || busy || mapBusy" data-f="critique-map-btn"
                  @click="openMap">看批评地图</UiButton>
        <UiButton :disabled="loading || busy" @click="reload">刷新</UiButton>
      </div>
      <div v-if="anchorErr" class="cq-err" role="alert" data-f="critique-anchor-err">
        原句复查没有跑起来：{{ anchorErr }}。这不是“都没问题”。
      </div>

      <section class="cq-new">
        <label class="cq-label">记一条新问题</label>
        <textarea v-model="newText" class="cq-textarea" rows="2"
                  placeholder="哪里不对？例如：这章结尾在替读者算账"></textarea>
        <div class="cq-row">
          <select v-model="newDepth" class="cq-input" aria-label="问题层级">
            <option value="surface">表层：一个词 / 一句话</option>
            <option value="structure">结构：这一章 / 这条线</option>
            <option value="root">根基：整本书的前提</option>
          </select>
          <select v-model="newScope" class="cq-input" aria-label="作用范围">
            <option value="book">整本书</option>
            <option value="chapter">某一章</option>
            <option value="term">某个词</option>
          </select>
          <input v-if="newScope !== 'book'" v-model="newChapter" class="cq-input cq-narrow"
                 inputmode="numeric" placeholder="章号" aria-label="章号" />
          <input v-if="newScope === 'term'" v-model="newTerm" class="cq-input cq-narrow"
                 placeholder="哪个词" aria-label="词" />
        </div>
        <div class="cq-row">
          <input v-if="newScope !== 'book'" v-model="newQuote" class="cq-input cq-grow"
                 placeholder="原句（可选，用来钉住位置）" aria-label="原文原句" />
          <button type="button" class="cq-linkbtn" data-f="critique-expand-btn"
                  :aria-expanded="expandThree ? 'true' : 'false'"
                  @click="expandThree = !expandThree">
            {{ expandThree ? "收起三层" : "展开三层（可选）" }}
          </button>
        </div>
        <div v-if="expandThree" class="cq-expand" data-f="critique-expand">
          <input v-model="newPosition" class="cq-input"
                 placeholder="候选写法（可选）：例如只留一个具体物象" aria-label="候选写法" />
          <div class="cq-row">
            <select v-model="newArgStance" class="cq-input cq-narrow" aria-label="理由方向">
              <option value="pro">支持</option>
              <option value="con">反对</option>
            </select>
            <input v-model="newArgText" class="cq-input cq-grow"
                   placeholder="理由（可选）" aria-label="理由" />
          </div>
          <div class="meta">三层都可留空；只写一句话就是默认记法。</div>
        </div>
        <div class="cq-row" style="justify-content: flex-end">
          <UiButton variant="primary" :disabled="busy || !newText.trim()" @click="recordIssue">
            记下这个问题
          </UiButton>
        </div>
      </section>

      <div v-if="err" class="cq-err" role="alert">⚠ {{ err }}</div>

      <div class="cq-list">
        <div v-if="loading && !issues.length" class="cq-empty">正在读批评记录…</div>
        <div v-else-if="err && !issues.length" class="cq-empty bad">读不到批评记录：{{ err }}</div>
        <div v-else-if="!issues.length" class="cq-empty">
          还没有批评记录。先在上面记一条你不满意的地方。
        </div>

        <section v-for="iss in issues" :key="iss.id" class="cq-issue" :data-depth="iss.depth">
          <header class="cq-issue-head">
            <span class="pill">{{ depthLabel(iss.depth) }}</span>
            <b class="cq-issue-text">{{ iss.text }}</b>
            <span class="meta">{{ whereText(iss) }}</span>
            <span class="pill" :class="iss.status === 'settled' ? 'ok' : ''">
              {{ iss.status === "settled" ? "已结案" : "未结" }}
            </span>
          </header>

          <div v-for="p in iss.positions || []" :key="p.id" class="cq-pos">
            <div class="cq-pos-head">
              <span class="pill" :class="statusClass(p.status)">{{ statusLabel(p.status) }}</span>
              <span class="cq-pos-text">{{ p.text }}</span>
              <span v-if="p.version > 1" class="meta">第 {{ p.version }} 版</span>
              <span v-if="anchorMissing(p)" class="pill warn" data-f="critique-anchor-missing-row"
                    title="正文改过或这句原文已经不在文里了，换一句还在文里的原句">原句找不到</span>
            </div>
            <div v-if="p.quote" class="meta cq-quote">原句：{{ p.quote }}</div>
            <div v-if="anchorMissing(p)" class="cq-requote" data-f="critique-requote-row">
              <input v-model="requoteChapters[p.id]" class="cq-input cq-narrow"
                     inputmode="numeric" :placeholder="p.chapter ? '章号 ' + p.chapter : '章号'"
                     :aria-label="'换原句的章号：' + p.text" />
              <input v-model="requoteDrafts[p.id]" class="cq-input cq-grow"
                     placeholder="贴一句改稿后还在文里的新原句…"
                     :aria-label="'换原句的新原句：' + p.text"
                     @keydown.enter.prevent="requote(p)" />
              <UiButton :disabled="busy || anchorBusy || !String(requoteDrafts[p.id] || '').trim()"
                        @click="requote(p)">换原句</UiButton>
            </div>
            <div v-if="(p.args || []).length" class="cq-args">
              <span v-for="(a, ai) in p.args" :key="ai" class="cq-arg">
                {{ a.stance === "pro" ? "支持" : "反对" }}：{{ a.text }}
              </span>
            </div>
            <div v-if="p.status === 'open'" class="cq-actions">
              <input v-model="reasons[p.id]" class="cq-input cq-reason"
                     placeholder="否掉时写一句理由…" aria-label="否掉理由" />
              <UiButton :disabled="busy" @click="setCurrent(iss, p)"
                        :title="currentOf(iss) ? '新写法取代当前现行，再定为现行' : '定为现行'">
                {{ currentOf(iss) ? "取代现行" : "定为现行" }}
              </UiButton>
              <UiButton variant="danger-ghost" :disabled="busy" @click="reject(p)">否掉</UiButton>
            </div>
            <div class="cq-addarg">
              <select v-model="argStances[p.id]" class="cq-input cq-narrow" aria-label="理由方向">
                <option value="pro">支持</option>
                <option value="con">反对</option>
              </select>
              <input v-model="argDrafts[p.id]" class="cq-input cq-grow"
                     placeholder="给这条写法记一条理由…" aria-label="理由"
                     @keydown.enter.prevent="addArgument(p)" />
              <UiButton :disabled="busy || !String(argDrafts[p.id] || '').trim()"
                        @click="addArgument(p)">记理由</UiButton>
            </div>
          </div>

          <div v-if="!iss.positions || !iss.positions.length" class="meta cq-empty-line">
            还没有候选写法 —— 在下面提一个。
          </div>
          <div class="cq-propose">
            <input v-model="drafts[iss.id]" class="cq-input"
                   placeholder="给这个问题提一种具体写法…"
                   :aria-label="'给“' + iss.text + '”提写法'"
                   @keydown.enter.prevent="propose(iss)" />
            <UiButton :disabled="busy || !String(drafts[iss.id] || '').trim()"
                      @click="propose(iss)">提一个写法</UiButton>
          </div>
        </section>
      </div>
      </template>
      <template v-else>
        <div class="cq-mapbar">
          <UiButton @click="mapOpen = false">返回列表</UiButton>
          <span class="meta">只读快照：只把记下来的问题、写法、理由摊开，不结案、不改状态。</span>
        </div>
        <iframe class="cq-map-frame" :srcdoc="mapHtml" data-f="critique-map-frame"
                title="批评地图"></iframe>
      </template>
    </div>
  </UiDialog>
</template>

<style>
/* 与写作讨论页同一套主题变量；间距一律 4 的倍数，正文 >= 13px。 */
.cq-wrap { display: flex; flex-direction: column; gap: 12px; max-height: 74vh; }
.cq-top { display: flex; align-items: flex-start; gap: 8px; }
.cq-top .meta { flex: 1; line-height: 1.5; }
.cq-stats { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.cq-new { display: flex; flex-direction: column; gap: 8px; padding: 12px; border: 1px solid var(--border); border-radius: var(--r-sm); background: var(--field-inset); }
.cq-label { font-size: var(--fs-ui); font-weight: 600; color: var(--ink); }
.cq-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.cq-textarea, .cq-input {
  font: inherit; font-size: var(--fs-ui); color: var(--ink);
  border: 1px solid var(--border); border-radius: var(--r-sm);
  background: var(--field); padding: 8px;
}
.cq-textarea { width: 100%; resize: vertical; min-height: 56px; line-height: 1.5; }
.cq-input { min-width: 0; padding: 6px 8px; }
.cq-narrow { width: 96px; }
.cq-grow { flex: 1; }
.cq-textarea:focus, .cq-input:focus { outline: 2px solid var(--accent); outline-offset: 1px; }
.cq-err { padding: 8px 12px; border: 1px solid var(--bad); border-radius: var(--r-sm); color: var(--ink-bad); font-size: var(--fs-ui); line-height: 1.5; }
.cq-list { flex: 1; min-height: 0; display: flex; flex-direction: column; gap: 12px; overflow: auto; padding-right: 4px; }
.cq-empty { padding: 20px 12px; color: var(--muted); font-size: var(--fs-ui); line-height: 1.6; }
.cq-empty.bad { color: var(--ink-bad); }
.cq-empty-line { padding: 4px 0; }
.cq-issue { border: 1px solid var(--border); border-left: 3px solid var(--border); border-radius: var(--r-sm); padding: 12px; display: flex; flex-direction: column; gap: 8px; }
.cq-issue[data-depth="root"] { border-left-color: var(--bad); }
.cq-issue[data-depth="structure"] { border-left-color: var(--warn); }
.cq-issue[data-depth="surface"] { border-left-color: var(--accent); }
.cq-issue-head { display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; }
.cq-issue-text { font-size: var(--fs-ui); color: var(--ink); line-height: 1.5; }
.cq-pos { display: flex; flex-direction: column; gap: 4px; padding-left: 12px; border-left: 1px solid var(--border); }
.cq-pos-head { display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; }
.cq-pos-text { font-size: var(--fs-ui); color: var(--ink); line-height: 1.5; }
.cq-quote { line-height: 1.5; }
.cq-args { display: flex; flex-direction: column; gap: 4px; }
.cq-arg { font-size: var(--fs-ui); color: var(--muted); line-height: 1.5; }
.cq-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.cq-requote { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.cq-requote .cq-input { min-width: 0; }
.cq-reason { flex: 1; min-width: 160px; }
.cq-propose { display: flex; align-items: center; gap: 8px; }
.cq-propose .cq-input { flex: 1; }
.cq-linkbtn {
  min-height: 32px; padding: 4px 10px; border: 1px solid var(--border);
  border-radius: var(--r-sm); background: var(--field); color: var(--ink);
  font: inherit; font-size: var(--fs-ui); cursor: pointer;
}
.cq-linkbtn:hover { background: var(--field-hover); }
.cq-linkbtn:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
.cq-expand { display: flex; flex-direction: column; gap: 8px; padding-top: 4px; }
.cq-addarg { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.cq-addarg .cq-input { min-width: 0; }
.cq-mapbar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.cq-mapbar .meta { flex: 1; line-height: 1.5; }
.cq-map-frame { width: 100%; height: 60vh; border: 1px solid var(--border); border-radius: var(--r-sm); background: #fff; }
</style>
