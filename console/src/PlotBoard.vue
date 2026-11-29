<template>
  <div class="pboard my-2.5 rounded-[10px] border border-[color:var(--border)] px-3 py-2.5 [background-image:radial-gradient(var(--border)_1px,transparent_1px)] [background-size:24px_24px]">
    <div class="pboard-head row-wrap cursor-pointer flex items-center gap-2">
      <strong>情节画布</strong>
      <span class="pill">{{ cards.length }} 张卡片 · {{ seqLinks }} 条连线</span>
      <button class="mini" @click="collapseAll = !collapseAll">
        {{ collapseAll ? "全部展开" : "按卷收起" }}
      </button>
      <button class="mini" @click="load" title="重新读大纲">刷新</button>
      <span class="pboard-hint text-[13px] text-[color:var(--muted)]" v-if="note">{{ note }}</span>
    </div>

    <div class="pboard-vols mt-2.5 flex flex-col gap-4">
      <section v-for="v in volumes" :key="v.vol" class="pboard-vol rounded-xl border border-[color:var(--viz-volume-edge)] bg-[color-mix(in_srgb,var(--viz-volume-edge)_8%,transparent)] px-3 py-2.5">
        <header @click="toggle(v.vol)">
          <span class="pboard-vt text-[13px] font-semibold">第 {{ v.vol }} 卷</span>
          <span class="pill">{{ v.cards.length }} 章</span>
          <span class="pboard-caret ml-auto text-[color:var(--muted)]">{{ collapsed.has(v.vol) ? "▸" : "▾" }}</span>
        </header>
        <div v-if="!collapsed.has(v.vol)" class="pboard-row mt-2.5 flex flex-wrap items-stretch gap-2">
          <template v-for="(c, i) in v.cards" :key="c.n">
            <div class="pcard flex w-[220px] min-h-[116px] cursor-pointer flex-col gap-1 rounded-lg border border-[color:var(--border)] bg-[color:var(--card)] p-3 shadow-[0_1px_2px_rgba(0,0,0,.05)] transition-[border-color] duration-150 hover:border-[color:var(--accent)]" :class="picked === c.n ? 'border-[color:var(--accent)] shadow-[0_0_0_2px_color-mix(in_srgb,var(--accent)_30%,transparent)]' : ''"
                 @click="pick(c)">
              <div class="pcard-kind text-xs text-[color:var(--muted)]">第 {{ c.n }} 章</div>
              <div class="pcard-title text-[14px] font-semibold leading-[1.35]">{{ c.title || "（未命名）" }}</div>
              <div class="pcard-sum line-clamp-3 flex-1 overflow-hidden text-[13px] leading-[1.5] text-[color:var(--muted)]">{{ c.summary || "—" }}</div>
              <div class="pcard-foot flex items-center gap-1.5 text-xs text-[color:var(--muted)]">
                <span class="pcard-dot h-1.5 w-1.5 rounded-full" :class="c.written ? 'bg-[color:var(--viz-dot-ok)]' : (c.discussing ? 'bg-[color:var(--viz-gold)]' : 'bg-[color:var(--border)]')"></span>
                <span class="pcard-st">{{ c.written ? "已写正文" : (c.discussing ? "讨论中" : "未写") }}</span>
                <span class="pcard-meta" v-if="c.roles">· {{ c.roles }} 角色</span>
              </div>
            </div>
            <div v-if="i < v.cards.length - 1" class="parrow self-center text-[color:var(--muted)]">→</div>
          </template>
        </div>
      </section>
      <p v-if="!cards.length" class="muted">{{ empty || "还没有章大纲（data/outline/chapters/）。先跑阶段 3。" }}</p>
    </div>

    <div v-if="stickies.length" class="pboard-stickies mt-3 flex flex-wrap items-center gap-2">
      <span class="muted">讨论中：</span>
      <button v-for="s in stickies" :key="s.chapter + s.topic" class="sticky flex max-w-[240px] cursor-pointer flex-col gap-0.5 rounded-lg border border-[color:var(--viz-note-edge)] bg-[color:var(--viz-note-bg)] px-2.5 py-2 text-left text-[13px]"
              @click="openTalk(s.chapter)" :title="s.topic">
        <b>第 {{ s.chapter }} 章</b>
        <span>{{ s.topic.replace(/^审稿-/, "审稿 · ") }}</span>
        <span class="muted">{{ s.rounds || 0 }} 轮</span>
      </button>
    </div>

    <div v-if="picked" class="pboard-talk mt-3">
      <DiscussThreadPanel :api="api" :chapters="[]" :default-chapter="picked" />
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from "vue";
import DiscussThreadPanel from "./DiscussThreadPanel.vue";

const props = defineProps({
  api: { type: Function, required: true },
});

const cards = ref([]);
const linkCount = ref(0);
const note = ref("");
const empty = ref("");
const collapsed = ref(new Set());
const collapseAll = ref(false);
const picked = ref(0);
const stickies = ref([]);

const volumes = computed(() => {
  const map = new Map();
  for (const c of cards.value) {
    if (!map.has(c.vol)) map.set(c.vol, { vol: c.vol, cards: [] });
    map.get(c.vol).cards.push(c);
  }
  return [...map.values()].sort((a, b) => a.vol - b.vol);
});
const seqLinks = computed(() => linkCount.value);

function payload(r) {
  if (!r || r.status !== 200) return {};
  return r.data || {};
}

async function load() {
  try {
    const d = payload(await props.api("/outline/graph"));
    note.value = d.note || "";
    empty.value = d.note || "";
    const threads = payload(await props.api("/discuss/list")).threads || [];
    const talking = new Set(threads.filter((t) => t.status !== "decided")
                                   .map((t) => Number(t.chapter)));
    stickies.value = threads.filter((t) => t.status !== "decided");
    cards.value = (d.nodes || []).map((x) => ({
      n: x.n,
      vol: x.vol || 1,
      title: x.title || String(x.label || "").replace(/^第\d+章\s*/, ""),
      summary: x.function || (x.roles && x.roles.length ? "涉及：" + x.roles.join("、") : ""),
      roles: (x.roles || []).length,
      written: !!x.written || !!x.has_raw,
      discussing: talking.has(x.n),
    }));
    linkCount.value = (d.links || []).filter((l) => l.kind !== "role").length;
  } catch (e) {
    note.value = "读情节图失败：" + e.message;
  }
}

function toggle(vol) {
  const s = new Set(collapsed.value);
  s.has(vol) ? s.delete(vol) : s.add(vol);
  collapsed.value = s;
}

function pick(c) {
  picked.value = picked.value === c.n ? 0 : c.n;
}

function openTalk(n) {
  picked.value = n;
  const el = document.querySelector(".pboard-talk");
  if (el) el.scrollIntoView({ block: "nearest" });
}

onMounted(load);
</script>
