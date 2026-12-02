<script setup>
/**
 * 写作讨论（书级讨论面）· 2026-12-02
 *
 * ## 作者定案怎么来的
 *
 * 方寸问卷 `绒花墨坊-写前问询台-裁决层-20261202`：
 *   - S1 = 独立页签“**写作讨论**”，作为可选项不阻塞现有流水线
 *   - S2 = 题量 200 上限 / 15 下限 / 推荐 50
 *   - S3 = **按题材动态生成**题
 *   - S4 = **另起一份专门存答案**，后续能改
 *   - S7 = “要的就是多轮对话……DSH 在那里又不会跑”
 * 补充问答：**它就是对话面**（聊透了把结论写成规格书，题只是开场）；
 * **带着这本书的已答内容 + 设定集 + 大纲当上下文**；**题目由讨论产生**。
 *
 * 视觉形态（作者 2026-12-02 选 B）：“B 还不错，但底部抽屉完全可以往下面展开，
 * **不用挤掉中间的对话窗口**，防止对话区变矮。或者在对话区下面单独搞一条折叠开关都行。”
 * → 所以这里的抽屉是 **absolute 覆盖在下面**（不参与 flex 高度分配），
 *   展开时对话区高度**一点不变**，只是被遮住底部一截（仍可滚动）。
 *
 * ## 与章级讨论的区别（后端已按方案 D 实现）
 *
 * | | 章级 | 这里（书级） |
 * |---|---|---|
 * | 位置 | `data/discuss/03/` | `data/discuss/book/` |
 * | 读什么 | 本章大纲 + 正文 + 章约束 | 已答内容 + 设定 + 大纲 + 旧结论 |
 * | 证据 | quote 必须命中原文 | **禁止 quote**（没有原文可引） |
 *
 * 前端只传 `chapter: "book"`，其余全由后端 `BookContext` 决定。
 */
import { ref, computed, onMounted, onUnmounted, nextTick } from "vue";
import { API } from "./apiBase.js";
import UiButton from "./components/ui/UiButton.vue";

const props = defineProps({
  api: { type: Function, default: null },
});
const emit = defineEmits(["say"]);

function say(m) { emit("say", m); }

function call(path, method = "GET", body = null) {
  const fn = props.api || API;
  return fn(path, method, body);
}

function payload(r) {
  if (!r) return {};
  if (r.data && typeof r.data === "object") return r.data;
  return {};
}

// ---------------------------------------------------------------- 状态
const threads = ref([]);
const picked = ref("");
const text = ref("");
const rounds = ref("");
const busy = ref(false);
const aiBusy = ref(false);
const aiJob = ref("");
const err = ref("");
const drawerOpen = ref(false);
const newTopic = ref("");
const specInfo = ref(null);

const cur = computed(() => threads.value.find((t) => t.topic === picked.value) || null);
const decided = computed(() => (cur.value?.status === "decided"));
const draftKey = computed(() => "mofang_discuss_book_draft_" + (picked.value || "_"));

// 草稿：收起不丢、切主题不串味、刷新还在（与 ReviewConsole 同一套口径）
let draftTimer = null;
function keepDraft() {
  try { localStorage.setItem(draftKey.value, text.value); } catch (e) { /* 忽略 */ }
}
function loadDraft() {
  try {
    text.value = localStorage.getItem(draftKey.value) || "";
  } catch (e) { text.value = ""; }
}

// ---------------------------------------------------------------- 读
async function loadList() {
  err.value = "";
  try {
    const r = await call("/discuss/list?chapter=book");
    const d = payload(r);
    const all = d.threads || d.items || [];
    // 只留书级的（后端已按 chapter=book 过滤，这里再兜一层防旧数据）
    threads.value = all.filter((t) => String(t.chapter) === "book");
    if (!picked.value && threads.value.length) {
      picked.value = threads.value[0].topic;
    }
  } catch (e) {
    err.value = "读取讨论列表失败：" + String(e).slice(0, 120);
  }
}

async function openThread(t) {
  picked.value = t.topic;
  drawerOpen.value = false;
  loadDraft();
  await loadThread();
  loadSpec();
}

async function loadThread() {
  if (!picked.value) return;
  try {
    const r = await call(
      "/discuss/read?chapter=book&topic=" + encodeURIComponent(picked.value));
    const d = payload(r);
    rounds.value = d.markdown || d.text || d.content || "";
  } catch (e) {
    rounds.value = "";
  }
}

async function loadSpec() {
  try {
    const r = await call("/briefing/preview");
    specInfo.value = payload(r);
  } catch (e) {
    specInfo.value = null;
  }
}

// ---------------------------------------------------------------- 写
async function openNew() {
  const topic = newTopic.value.trim();
  if (!topic) { say("先写个讨论主题"); return; }
  busy.value = true;
  try {
    const r = await call("/discuss/open", "POST",
      { chapter: "book", topic, question: "这本书我想写一个什么样的故事？" });
    if (r.status !== 200) {
      say(payload(r).error || ("开题失败：HTTP " + r.status));
      return;
    }
    newTopic.value = "";
    picked.value = topic;
    say("已开题：" + topic);
    await loadList();
    await loadThread();
  } finally {
    busy.value = false;
  }
}

async function sayTurn(role) {
  const body = text.value.trim();
  if (!body) { say("先写这一轮要说什么"); return; }
  busy.value = true;
  try {
    const r = await call("/discuss/say", "POST",
      { chapter: "book", topic: picked.value, text: body, role });
    if (r.status !== 200) {
      say(payload(r).error || ("发言失败：HTTP " + r.status));
      return;
    }
    text.value = "";
    keepDraft();
    await loadThread();
    await loadList();
  } finally {
    busy.value = false;
  }
}

async function aiTurn() {
  if (aiBusy.value) { await stopAi(); return; }
  aiBusy.value = true;
  err.value = "";
  try {
    const r = await call("/discuss/ai_turn", "POST",
      { chapter: "book", topic: picked.value, hint: text.value.trim() });
    const d = payload(r);
    if (r.status === 403 && d.spend_blocked) {
      // 花销授权闸：这是设计，不是故障 —— 原样把原因说给用户，不吞
      say(d.error || "这一轮会花钱，需要你在桌面端授权");
      return;
    }
    if (r.status !== 200 && r.status !== 202) {
      say(d.error || ("AI 回合失败：HTTP " + r.status));
      return;
    }
    aiJob.value = d.job_id || "";
    if (d.mode === "self") {
      say("自任务模式：已出讨论任务书（没有调用模型）");
    }
    await loadThread();
    await loadList();
  } catch (e) {
    err.value = "AI 回合失败：" + String(e).slice(0, 120);
  } finally {
    aiBusy.value = false;
    aiJob.value = "";
  }
}

async function stopAi() {
  try {
    await call("/stop", "POST", { job_id: aiJob.value });
  } catch (e) { /* 忽略 */ }
  aiBusy.value = false;
  say("已叫停这一轮");
}

async function compress() {
  try {
    const r = await call("/discuss/compress", "POST",
      { chapter: "book", topic: picked.value });
    say("压缩结果：" + (payload(r).message || "已处理"));
  } catch (e) {
    say("压缩失败：" + String(e).slice(0, 80));
  }
}

/**
 * 定稿（作者拍板）：把讨论收敛成写作约束。
 *
 * 2026-12-02：这一步此前**界面里没有入口** —— 后端 `POST /discuss/decide` 一直在，
 * 但用户点不到，于是"聊得很透"永远停在聊。定稿是整条闭环的闸门：
 * 只有定稿过的讨论才会被 `merge-discuss` 搬进规格书（未定稿的只作提示）。
 *
 * 为什么在界面里收三个输入框而不是让 AI 自动总结：
 * 定稿 = 作者拍板（`decide` 端点在 Agent 禁名单外但走 GUI 双因子），
 * AI 可以建议，但不能替作者决定"这本书必须做到什么"。
 */
const decideForm = ref({ must: "", must_not: "", voice: "", summary: "" });
const decideOpen = ref(false);

function toggleDecide() {
  decideOpen.value = !decideOpen.value;
  if (decideOpen.value && cur.value) {
    // ⚠️ 表单在抽屉里（抽屉 = 结论区），抽屉默认是收着的。
    // 点“定稿”必须**同时展开抽屉**，否则用户点下去什么都不会发生 ——
    // 这正是 2026-12-02 真机验收抓到的第一个 bug（.db-decide 恒为 0）。
    drawerOpen.value = true;
    // 从已有结论回填（定过稿再改，不该从空白开始）
    // ⚠️ 约束在 `constraints` 子对象里，不在顶层 —— `discussion.decide` 的写入口径是
    // `state.update({"constraints": cons})`。按顶层读会永远回填空串，
    // 用户以为"上次的结论丢了"（2026-12-02 实测）。
    const c = cur.value.constraints || {};
    decideForm.value = {
      must: (c.must || []).join("\n"),
      must_not: (c.must_not || []).join("\n"),
      voice: (c.voice || []).join("\n"),
      summary: cur.value.summary || "",
    };
  }
}

async function submitDecide() {
  const lines = (s) => String(s || "").split("\n").map((x) => x.trim()).filter(Boolean);
  const body = {
    chapter: "book",
    topic: picked.value,
    must: lines(decideForm.value.must),
    must_not: lines(decideForm.value.must_not),
    voice: lines(decideForm.value.voice),
    summary: String(decideForm.value.summary || "").trim(),
  };
  if (!body.must.length && !body.must_not.length && !body.voice.length) {
    say("至少写一条约束（必须做到 / 绝不出现 / 人物口吻）—— 只写概括不算结论");
    return;
  }
  busy.value = true;
  try {
    const r = await call("/discuss/decide", "POST", body);
    const d = payload(r);
    if (r.status !== 200) {
      say(d.error || ("定稿失败：HTTP " + r.status));
      return;
    }
    say(d.message || "已定稿");
    decideOpen.value = false;
    await loadList();
    await loadThread();
  } finally {
    busy.value = false;
  }
}

async function mergeDiscussions() {
  busy.value = true;
  try {
    const r = await call("/briefing/merge-discuss", "POST", {});
    const d = payload(r);
    if (r.status === 403) {
      say(d.error || "合并结论会改规格书，只能在桌面端里做");
      return;
    }
    if (r.status !== 200) {
      say(d.error || ("合并失败：HTTP " + r.status));
      return;
    }
    const st = d.stats || {};
    let m = d.message || "已并进规格书";
    if (st.conflicts) {
      m += "（有 " + st.conflicts + " 处与已填内容冲突，已保留你填的值）";
    }
    say(m);
    await loadSpec();
  } finally {
    busy.value = false;
  }
}

/** 这一轮聊出的东西 → 写进设定集（要作者点头才落盘，符合 S4“能回来改”）。 */
async function writeSpec() {
  try {
    const r = await call("/briefing/apply", "POST", {});
    const d = payload(r);
    if (r.status === 403) {
      say(d.error || "写设定集只能你在桌面端做");
      return;
    }
    if (r.status !== 200) {
      say(d.error || ("写入失败：HTTP " + r.status));
      return;
    }
    say(d.message || "已写进设定集");
    await loadSpec();
  } catch (e) {
    say("写入失败：" + String(e).slice(0, 80));
  }
}

// ---------------------------------------------------------------- 生命周期
let pollTimer = null;
onMounted(async () => {
  await loadList();
  loadDraft();
  if (threads.value.length) await loadThread();
  await loadSpec();
  // AI 回合是异步的：轻量轮询（5 秒），只在 aiBusy 时读
  pollTimer = setInterval(async () => {
    if (!aiBusy.value) return;
    await loadThread();
  }, 5000);
});
onUnmounted(() => {
  if (pollTimer) clearInterval(pollTimer);
  if (draftTimer) clearTimeout(draftTimer);
});

function switchTo(t) { openThread(t); }
</script>

<template>
  <div class="db-wrap">
    <!-- 左：讨论列表 -->
    <aside class="db-side">
      <div class="db-side-head">
        <b>讨论</b>
        <span class="pill">{{ threads.length }} 条</span>
        <span style="flex:1"></span>
      </div>
      <div class="db-new">
        <input
          v-model="newTopic"
          class="db-input"
          placeholder="新讨论的主题（例：写什么）"
          @keyup.enter="openNew"
        />
        <UiButton :disabled="busy || !newTopic.trim()" @click="openNew">开题</UiButton>
      </div>
      <ul class="db-list">
        <li
          v-for="t in threads"
          :key="t.topic"
          :class="{ sel: t.topic === picked }"
          @click="switchTo(t)"
        >
          <div class="row1">
            <span class="name">{{ t.topic }}</span>
            <span class="pill" :class="t.status === 'decided' ? 'ok' : 'warn'">
              {{ t.status === "decided" ? "已定稿" : "待定" }}
            </span>
          </div>
          <div class="meta">{{ t.rounds || 0 }} 轮</div>
        </li>
        <li v-if="!threads.length" class="meta empty">
          还没有讨论。上面写个主题开题 —— 这里聊的是“写什么”，不属于任何一章。
        </li>
      </ul>
      <div class="db-side-foot meta">整本书层面 · 不属于任何一章</div>
    </aside>

    <!-- 右：对话 -->
    <section class="db-main">
      <header class="db-main-head">
        <b>{{ cur ? cur.topic : "写作讨论" }}</b>
        <span v-if="cur" class="pill" :class="decided ? 'ok' : 'warn'">
          {{ decided ? "已定稿" : "待定" }}
        </span>
        <span style="flex:1"></span>
        <UiButton v-if="cur" @click="compress">压缩老轮次</UiButton>
        <UiButton v-if="cur" @click="toggleDecide" title="把这一轮聊出来的东西收敛成写作约束（你拍板）">
          {{ decideOpen ? "收起定稿" : (decided ? "改定稿" : "定稿") }}
        </UiButton>
        <UiButton v-if="cur && decided" @click="mergeDiscussions"
                  title="把已定稿的讨论并进规格书（只能你本人做）">
          并进规格书
        </UiButton>
        <UiButton v-if="cur" @click="writeSpec" title="规格书 → 设定集（只能你本人做）">
          写进设定集
        </UiButton>
      </header>
      <div class="db-sub meta">
        带着这本书的已答内容 · 设定集 · 大纲当上下文。开写之前没有正文，所以不许引原文。
      </div>

      <div class="db-thread">
        <pre v-if="rounds" class="db-rounds">{{ rounds }}</pre>
        <div v-else class="meta db-empty">
          {{ cur ? "这条讨论还没有内容 —— 下面说一句，或让 AI 先开个头。" : "左边选一条讨论，或先开题。" }}
        </div>
      </div>

      <div class="db-compose">
        <textarea
          v-model="text"
          class="db-textarea"
          rows="3"
          placeholder="先说你的想法；空着就让 AI 接着说。让 AI 说时，这里是给它这一轮的提示。"
          @input="keepDraft"
        ></textarea>
        <div class="db-actions">
          <UiButton variant="primary" :disabled="!picked || busy" @click="aiTurn">
            {{ aiBusy ? "掐断这一轮" : "让 AI 说这一轮" }}
          </UiButton>
          <UiButton :disabled="!picked || busy || !text.trim()" @click="sayTurn('author')">
            以作者身份说
          </UiButton>
          <span style="flex:1"></span>
          <span class="meta">这一轮会花钱（DSH 订阅，token 照记）</span>
        </div>
      </div>

      <!-- 结论抽屉：**absolute 覆盖**，不参与高度分配 → 展开时对话区高度不变 -->
      <div class="db-drawer" :class="{ open: drawerOpen }">
        <button class="db-drawer-bar" @click="drawerOpen = !drawerOpen">
          <span class="arrow">{{ drawerOpen ? "▾" : "▸" }}</span>
          <b>这一轮聊出的 / 已记下的结论</b>
          <span class="pill" v-if="specInfo && specInfo.stats">
            人物 {{ specInfo.stats.characters }} · 设定 {{ specInfo.stats.world }}
            · 伏笔 {{ specInfo.stats.fragments }}
          </span>
          <span style="flex:1"></span>
          <span class="meta">{{ drawerOpen ? "收起" : "点开看" }}</span>
        </button>
        <div v-if="drawerOpen" class="db-drawer-body">
          <!-- 定稿表单：作者拍板的地方。放在抽屉里是因为抽屉就是“结论区”。 -->
          <div v-if="decideOpen" class="db-decide">
            <div class="db-decide-title">
              <b>定稿</b>
              <span class="meta">写清“必须做到什么 / 绝不出现什么”—— 只有定稿过的讨论才会进规格书</span>
            </div>
            <label class="db-decide-row">
              <span>一句话概括</span>
              <input v-model="decideForm.summary" class="db-input"
                     placeholder="这本书讲的是一个什么样的故事" />
            </label>
            <label class="db-decide-row">
              <span>必须做到（一行一条）</span>
              <textarea v-model="decideForm.must" class="db-textarea" rows="3"
                        placeholder="每章至少推进一件具体的事&#10;主角每次选择都要付代价"></textarea>
            </label>
            <label class="db-decide-row">
              <span>绝不出现（一行一条）</span>
              <textarea v-model="decideForm.must_not" class="db-textarea" rows="2"
                        placeholder="不写超自然设定&#10;不出现现代网络用语"></textarea>
            </label>
            <label class="db-decide-row">
              <span>人物口吻（一行一条）</span>
              <textarea v-model="decideForm.voice" class="db-textarea" rows="2"
                        placeholder="短句为主，少形容词"></textarea>
            </label>
            <div class="db-decide-foot">
              <UiButton variant="primary" :disabled="busy" @click="submitDecide">
                就这样定稿
              </UiButton>
              <span class="meta">定稿之后才能“并进规格书”</span>
            </div>
          </div>
          <!-- 抽屉内容自己滚动，不撑高对话区 -->
          <div class="db-drawer-scroll">
            <div v-if="!specInfo || !specInfo.exists" class="meta">
              还没有规格书。聊完之后点“写进设定集”就会生成。
            </div>
            <template v-else>
              <pre class="db-spec">{{ specInfo.markdown || "" }}</pre>
            </template>
          </div>
          <div class="db-drawer-foot">
            <UiButton variant="primary" @click="writeSpec">写进设定集</UiButton>
            <span class="meta">写完之后，第一步（归并素材）会因“没有素材但有设定集”直接跳过。</span>
          </div>
        </div>
      </div>
    </section>

    <div v-if="err" class="db-err">{{ err }}</div>
  </div>
</template>

<style>
.db-wrap {
  display: grid;
  grid-template-columns: 264px minmax(0, 1fr);
  gap: 12px;
  /* 高度交给父级（.content 里是卡片流），这里给个下限避免塌 */
  min-height: 520px;
  height: calc(100vh - 260px);
  position: relative;
}
@media (max-width: 900px) {
  .db-wrap { grid-template-columns: 1fr; height: auto; }
}

.db-side {
  display: flex; flex-direction: column; min-height: 0;
  background: var(--card); border: 1px solid var(--border);
  border-radius: var(--r-lg); overflow: hidden;
}
.db-side-head {
  display: flex; align-items: center; gap: 6px;
  padding: 10px 12px; border-bottom: 1px solid var(--border);
}
.db-new {
  display: flex; gap: 6px; padding: 8px 10px;
  border-bottom: 1px solid var(--border); background: var(--field-dim);
}
.db-input {
  flex: 1; min-width: 0; font: inherit; font-size: var(--fs-ui);
  padding: 4px 8px; border: 1px solid var(--border);
  border-radius: var(--r-sm); background: var(--field); color: var(--ink);
}
.db-list { list-style: none; margin: 0; padding: 6px; overflow: auto; flex: 1; }
.db-list li {
  padding: 6px 8px; border-radius: var(--r-sm); cursor: pointer; margin-bottom: 2px;
}
.db-list li:hover { background: var(--field-hover); }
.db-list li.sel { background: var(--field-on); }
.db-list .row1 { display: flex; align-items: center; gap: 6px; }
.db-list .name {
  flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  font-size: var(--fs-ui);
}
.db-list .empty { cursor: default; line-height: var(--lh-body); }
.db-side-foot { padding: 8px 12px; border-top: 1px solid var(--border); }

.db-main {
  display: flex; flex-direction: column; min-height: 0; position: relative;
  background: var(--card); border: 1px solid var(--border);
  border-radius: var(--r-lg); overflow: hidden;
}
.db-main-head {
  display: flex; align-items: center; gap: 8px;
  padding: 10px 12px; border-bottom: 1px solid var(--border);
}
.db-sub { padding: 0 12px 8px; }

.db-thread { flex: 1; overflow: auto; padding: 12px; min-height: 0; }
.db-rounds {
  margin: 0; white-space: pre-wrap; font-family: inherit;
  font-size: var(--fs-body); line-height: var(--lh-body); color: var(--ink);
}
.db-empty { line-height: var(--lh-body); }

.db-compose { border-top: 1px solid var(--border); padding: 8px 12px 12px; }
.db-textarea {
  width: 100%; resize: vertical; min-height: 56px; max-height: 180px;
  font: inherit; font-size: var(--fs-ui); line-height: var(--lh-body);
  padding: 8px; border: 1px solid var(--border); border-radius: var(--r-sm);
  background: var(--field); color: var(--ink);
}
.db-actions { display: flex; align-items: center; gap: 8px; margin-top: 8px; flex-wrap: wrap; }

/* ---------- 抽屉：absolute 覆盖，不挤对话区 ----------
   ⚠️ 这里**必须看起来像浮层**，否则高度数字没变、用户仍会读成“对话区被压扁了”
   （2026-12-02 目检实测：功能对、观感错）。浮层感靠三件事：
     ① 比对话区深一档的底（不是同一个 var(--field-dim)）
     ② 上沿一道投影（`box-shadow` 朝上）
     ③ 顶栏与内容之间有明确分界 */
.db-drawer {
  position: absolute; left: 0; right: 0; bottom: 0;
  border-top: 1px solid var(--border);
  /* 底色必须与对话区**不同**：实测对话区是纯白 (--card)，抽屉若也用 --card
     就只剩一条细阴影，观感上仍是“同一块布往下拉”（2026-12-02 目检两轮才定位）。
     这里用 --field-dim（比 --card 低一档的浅灰），配合 --shadow-up 才有明确浮层感。 */
  background: var(--field-dim);
  /* 阴影要够重才看得出：--field-dim 与 --card 只差十来个色阶，光靠底色对比不够 */
  box-shadow: var(--shadow-up);
  /* 展开时向上长，最多占 70% 高度；对话区高度**不变**，只是被遮住底部 */
  max-height: 70%;
  display: flex; flex-direction: column;
  border-bottom-left-radius: var(--r-lg); border-bottom-right-radius: var(--r-lg);
  z-index: 5;
}
/* 折叠条是抽屉的“把手”：比抽屉主体再深一档，否则同一片浅灰又糊在一起 */
.db-drawer-bar {
  display: flex; align-items: center; gap: 8px; width: 100%;
  font: inherit; font-size: var(--fs-ui); color: var(--ink);
  background: var(--field); border: 0; cursor: pointer;
  padding: 8px 12px; text-align: left;
  border-bottom: 1px solid var(--border);
}
.db-drawer-bar:hover { background: var(--field-hover); }
.db-drawer-bar .arrow { color: var(--muted); width: 12px; }
.db-drawer-body {
  display: flex; flex-direction: column; min-height: 0;
  border-top: 1px solid var(--border);
  max-height: calc(70vh - 40px);
}
.db-drawer-scroll { overflow: auto; padding: 10px 12px; min-height: 0; }
.db-spec {
  margin: 0; white-space: pre-wrap; font-family: inherit;
  font-size: var(--fs-ui); line-height: var(--lh-body);
}
.db-drawer-foot {
  display: flex; align-items: center; gap: 8px;
  padding: 8px 12px; border-top: 1px solid var(--border);
  background: var(--field-dim);
}

/* ---------- 定稿表单（作者拍板区） ----------
   放在抽屉内部：抽屉本来就是“结论区”，定稿是它唯一的写入口，
   分成两个地方会长出“我该在哪填”的问题。 */
.db-decide {
  display: flex; flex-direction: column; gap: 6px;
  padding: 10px 12px; border-bottom: 1px solid var(--border);
  background: var(--card);
  max-height: 52vh; overflow: auto;
}
.db-decide-title { display: flex; align-items: baseline; gap: 8px; margin-bottom: 2px; }
.db-decide-row {
  display: grid; grid-template-columns: 104px minmax(0, 1fr);
  gap: 8px; align-items: start;
}
.db-decide-row > span { font-size: var(--fs-cap); color: var(--muted); padding-top: 5px; }
.db-decide-row .db-textarea { min-height: 44px; }
.db-decide-foot { display: flex; align-items: center; gap: 10px; padding-top: 2px; }
@media (max-width: 620px) {
  .db-decide-row { grid-template-columns: 1fr; }
  .db-decide-row > span { padding-top: 0; }
}

.db-err {
  grid-column: 1 / -1; font-size: var(--fs-cap); color: var(--bad);
  background: color-mix(in srgb, var(--bad) 8%, var(--card));
  border: 1px solid color-mix(in srgb, var(--bad) 30%, var(--border));
  border-radius: var(--r-sm); padding: 6px 10px;
}
</style>
