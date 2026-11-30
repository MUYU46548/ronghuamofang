<script setup>
/**
 * 规划四态（2026-11-04，M9 决议“接全量”的第一步：点选采用）。
 *
 * 后端早有这套状态机（utils/plan_state.py + /plan/*），但前端零调用 ——
 * 作者看不到"AI 提了哪些构想、哪些已采用"，只能通读全文。
 *
 * 语义：AI 只能 propose，条目停在 idea；**采用 / 丢弃 / 写进正文都是作者动作**
 * （Agent 调用这四个端点会被 403）。
 *
 * 两个视图（2026-11-04，task-20261104-004）：清单 + 画布（四列看板）。
 * **共用同一份 /plan/list 与同一组 /plan/* 写端点** —— 画布不是另一套状态，
 * 在画布上点“采用”与在清单上点“采用”写的是同一条记录（data/state/plan.json）。
 */
import { ref, computed, onMounted } from "vue";
import { API } from "./apiBase.js";
import { postJSON } from "./guiApi.js";
import UiButton from "./components/ui/UiButton.vue";
import UiCard from "./components/ui/UiCard.vue";

const emit = defineEmits(["say"]);

const TABS = [
  ["idea", "构想", "AI 提的、你还没定的"],
  ["selected", "已采用", "你点头了，还没写进正文"],
  ["written", "已写进正文", ""],
  ["dropped", "已丢弃", "可复活"],
];
const VIEWS = [["list", "清单"], ["canvas", "画布"]];
// 每种状态能做什么（清单与画布共用同一张表，别写两份）。
// 第三项是 **UiButton 的 variant**，不是 CSS 类名 —— 原来写的是 "primary" / "bad-btn"，
// 靠 `:class` 动态绑到 `.mini` 上。`bad-btn` 在 style.css 里**从来没有定义过**
// （grep 零命中），等于一个空转的类名；丢弃这类入口动作现在走 `danger-ghost`
// （描边式红字，与 `.mini.danger` 同源），不整行变红。
const ACTIONS = {
  idea: [["select", "采用", "primary"], ["drop", "丢弃", "danger-ghost"]],
  selected: [["write", "写进正文", "primary"], ["back", "退回构想", "default"], ["drop", "丢弃", "danger-ghost"]],
  dropped: [["revive", "复活回构想", "default"]],
};

const items = ref([]);
const stats = ref({});
const tab = ref("idea");
const view = ref("list");
const busy = ref(false);
const err = ref("");
const hint = ref("");
const reason = ref("");
const refPath = ref("");
const openWrite = ref("");       // 哪条在填"写进正文"的引用路径

const shown = computed(() => items.value.filter((x) => x.status === tab.value));
const byStatus = computed(() => {
  const out = {};
  for (const t of TABS) out[t[0]] = items.value.filter((x) => x.status === t[0]);
  return out;
});

function say(m) {
  hint.value = m;
  emit("say", m);
}

async function get(path) {
  const r = await fetch(API + path);
  const d = await r.json().catch(() => ({}));
  if (r.status !== 200) throw new Error(d.error || "HTTP " + r.status);
  return d;
}

async function post(path, body) {
  return postJSON(path, body);
}

async function load() {
  busy.value = true;
  err.value = "";
  try {
    const d = await get("/plan/list");
    items.value = d.items || [];
    stats.value = d.stats || {};
  } catch (e) {
    err.value = String(e.message || e);
  } finally {
    busy.value = false;
  }
}

async function act(kind, it) {
  busy.value = true;
  err.value = "";
  try {
    if (kind === "select") {
      await post("/plan/select", { id: it.id, reason: reason.value });
      say(`已采用：${it.title}`);
    } else if (kind === "drop") {
      await post("/plan/drop", { id: it.id, reason: reason.value || "作者丢弃" });
      say(`已丢弃：${it.title}`);
    } else if (kind === "revive") {
      await post("/plan/revive", { id: it.id, reason: reason.value });
      say(`已复活回构想：${it.title}`);
    } else if (kind === "back") {
      // 反悔：已采用 → 构想。与“拖回构想列”是同一条语义。
      await post("/plan/back", { id: it.id, reason: reason.value });
      say(`已退回构想：${it.title}`);
    } else if (kind === "write") {
      if (!refPath.value.trim()) return say("先填写进了哪一章（如第 3 章）");
      await post("/plan/write", { id: it.id, ref_path: refPath.value.trim(), reason: reason.value });
      say(`已标为写进正文：${it.title}`);
      openWrite.value = "";
      refPath.value = "";
    }
    reason.value = "";
    await load();
    // 清单视图按动作跳栏（画布四列都在，不需要跳）
    if (view.value === "list") {
      tab.value = kind === "select" ? "selected" : kind === "drop" ? "dropped"
        : kind === "revive" || kind === "back" ? "idea" : tab.value;
    }
  } catch (e) {
    err.value = String(e.message || e);
  } finally {
    busy.value = false;
  }
}

// ---------- 画布拖拽（2026-11-14，P2=A：拖动 = 作者拍板） ----------
// 为什么允许拖动：点按钮与拖卡片是同一个动作的两种手感。落点即状态：
// 拖进“已采用”＝采用，拖进“已丢弃”＝丢弃，拖回“构想”＝反悔（selected → idea）。
// 写进正文例外：它必须指名写到哪一章，拖进来只把输入框打开，绝不静默失败。
const dragItem = ref(null);
const dragOver = ref("");

function onDragStart(it, ev) {
  dragItem.value = it;
  try {
    ev.dataTransfer.setData("text/plain", it.id);
    ev.dataTransfer.effectAllowed = "move";
  } catch (e) { /* 老环境不支持 dataTransfer，本地状态足够 */ }
}

async function onDrop(target) {
  const it = dragItem.value;
  dragOver.value = "";
  dragItem.value = null;
  if (!it || it.status === target) return;
  if (target === "selected") { await act("select", it); return; }
  if (target === "dropped") { await act("drop", it); return; }
  if (target === "idea") { await act(it.status === "dropped" ? "revive" : "back", it); return; }
  if (target === "written") {
    openWrite.value = it.id;
    say("写进正文要指名写到哪一章：填下面的路径再点确认（这一条不能只靠拖）");
  }
}

onMounted(load);
</script>

<template>
  <UiCard data-panel="plan-board" title="规划四态（构想 → 采用 → 写进正文）">
    <template #actions>
      <span class="views mr-2 inline-flex gap-1">
        <UiButton v-for="v in VIEWS" :key="v[0]"
                  :variant="view === v[0] ? 'on' : 'default'"
                  :data-view="v[0]"
                  @click="view = v[0]">{{ v[1] }}</UiButton>
      </span>
      <UiButton :disabled="busy" @click="load">刷新</UiButton>
    </template>

    <!-- 2026-11-21（问题表 P1-7）：理由输入框原来和“刷新”挤在一排，
         看成三个动作并列。单独一行、说清它是给谁记的。 -->
    <div class="plan-reason-row -mt-1 mb-2.5 flex items-center gap-2">
      <span class="meta">操作理由</span>
      <input v-model="reason" class="reason w-[200px] rounded-md border border-[color:var(--border)] bg-[color:var(--field)] px-2.5 py-2 text-[13px] text-[color:var(--ink)]"
             placeholder="可选：会记进操作记录，回看时知道当时为什么这么定" />
    </div>

    <p class="meta">
      AI 提的方案只会停在<b>构想</b>；<b>采用 / 丢弃 / 写进正文</b>都是你的动作。
      外接 Agent 可以提案，但不能替你点这些按钮。清单与画布是同一份数据
      ，在哪边点都一样。
      <b>画布上也可以直接拖</b>：拖进“已采用”＝采用，拖回“构想”＝反悔，
      拖进“已丢弃”＝丢弃；拖进“已写进正文”会先要你填章路径。
    </p>

    <div v-if="err" class="err my-1.5 text-[color:var(--bad)]">{{ err }}</div>
    <div v-if="hint" class="meta">{{ hint }}</div>

    <!-- ---------- 清单视图 ---------- -->
    <template v-if="view === 'list'">
    <div class="tabs-sub">
      <button v-for="t in TABS" :key="t[0]" :class="{ on: tab === t[0] }" @click="tab = t[0]"
              :title="t[2]">
        {{ t[1] }}<span class="n">{{ stats[t[0]] || 0 }}</span>
      </button>
    </div>

    <div v-if="!shown.length" class="meta">
      {{ tab === "idea" ? "没有待定的构想（AI 提方案时会出现在这里）。" : "这一栏是空的。" }}
    </div>

    <div v-for="it in shown" :key="it.id" class="item mb-2 rounded-md border border-[color:var(--border)] p-2">
      <div class="item-head row-tight">
        <strong>{{ it.title }}</strong>
        <span class="meta">· {{ it.source || "unknown" }} · {{ it.updated_at || "" }}</span>
        <span class="spacer"></span>
        <span class="pill" :class="it.status">{{ it.status }}</span>
      </div>
      <div v-if="it.summary" class="summary mt-1 whitespace-pre-wrap">{{ it.summary }}</div>
      <div v-if="it.ref_path" class="meta">已写进：{{ it.ref_path }}</div>

      <div class="actions mt-1.5 flex flex-wrap items-center gap-1.5">
        <template v-if="it.status === 'idea'">
          <UiButton variant="primary" :disabled="busy" @click="act('select', it)">采用</UiButton>
          <UiButton variant="danger-ghost" :disabled="busy" @click="act('drop', it)">丢弃</UiButton>
        </template>
        <template v-else-if="it.status === 'selected'">
          <UiButton variant="primary" :disabled="busy"
                    @click="openWrite = openWrite === it.id ? '' : it.id">写进正文</UiButton>
          <UiButton :disabled="busy" @click="act('back', it)">退回构想</UiButton>
          <UiButton variant="danger-ghost" :disabled="busy" @click="act('drop', it)">丢弃</UiButton>
          <input v-if="openWrite === it.id" v-model="refPath" class="refpath w-[260px] rounded-md border border-[color:var(--border)] bg-[color:var(--field)] px-2.5 py-2 text-[13px] text-[color:var(--ink)]"
                 placeholder="data/chapters/raw/03.md" />
          <UiButton v-if="openWrite === it.id" variant="primary" :disabled="busy"
                    @click="act('write', it)">确认</UiButton>
        </template>
        <template v-else-if="it.status === 'dropped'">
          <UiButton :disabled="busy" @click="act('revive', it)">复活回构想</UiButton>
        </template>
        <span v-else class="meta">已写进正文，无需操作</span>
      </div>
    </div>
    </template>

    <!-- ---------- 画布视图（2026-11-04，task-20261104-004）---------- -->
    <div v-else class="canvas mt-2.5 grid gap-2 overflow-x-auto [grid-template-columns:repeat(4,minmax(180px,1fr))]" data-testid="plan-canvas">
      <div v-for="t in TABS" :key="t[0]" class="col min-h-[90px] rounded-md border border-[color:var(--border)] bg-[color-mix(in_srgb,var(--card)_86%,transparent)] p-2" :data-col="t[0]"
           :class="dragOver === t[0]
             ? 'border-[color:var(--accent)] bg-[color-mix(in_srgb,var(--accent)_10%,transparent)]'
             : ''"
           @dragover.prevent="dragOver = t[0]"
           @dragleave="dragOver = (dragOver === t[0] ? '' : dragOver)"
           @drop.prevent="onDrop(t[0])">
        <div class="col-head mb-1.5 flex items-center justify-between text-[13px]">
          <b>{{ t[1] }}</b>
          <span class="n">{{ byStatus[t[0]].length }}</span>
        </div>
        <div v-if="!byStatus[t[0]].length" class="col-empty px-0 py-1 text-[13px] text-[color:var(--muted-foreground)]">空</div>
        <div v-for="it in byStatus[t[0]]" :key="it.id" class="tile mb-1.5 rounded-md border border-[color:var(--border)] bg-[color:var(--card)] p-1.5 cursor-grab active:cursor-grabbing" :data-id="it.id"
             draggable="true"
             @dragstart="onDragStart(it, $event)">
          <div class="tile-head text-[13px]"><strong>{{ it.title }}</strong></div>
          <div v-if="it.summary" class="tile-sum mt-[3px] line-clamp-3 overflow-hidden text-[13px] opacity-90">{{ it.summary }}</div>
          <div class="meta">{{ it.source || "unknown" }} · {{ it.updated_at || "" }}</div>
          <div v-if="it.ref_path" class="meta">已写进：{{ it.ref_path }}</div>
          <div class="actions mt-1.5 flex flex-wrap items-center gap-1.5">
            <UiButton v-for="a in (ACTIONS[it.status] || [])" :key="a[0]"
                      :variant="a[2]" :disabled="busy" :data-act="a[0]"
                      @click="a[0] === 'write' ? (openWrite = openWrite === it.id ? '' : it.id) : act(a[0], it)">
              {{ a[1] }}
            </UiButton>
            <input v-if="openWrite === it.id && it.status === 'selected'" v-model="refPath"
                   class="refpath w-[260px] rounded-md border border-[color:var(--border)] bg-[color:var(--field)] px-2.5 py-2 text-[13px] text-[color:var(--ink)]" placeholder="data/chapters/raw/03.md" />
            <UiButton v-if="openWrite === it.id && it.status === 'selected'" variant="primary"
                      :disabled="busy" data-act="write-confirm" @click="act('write', it)">确认</UiButton>
          </div>
        </div>
      </div>
    </div>
  </UiCard>
</template>


