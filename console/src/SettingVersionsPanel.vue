<script setup>
// 设定版本：列出 / 两版对照 / 一键恢复（2026-11-02，视频③对标）。
//
// 为什么要有：`data/setting/history/setting_vN.json` 一直在写，但人看不见也拿不回来 ——
// 改错了只能去目录里翻 json 手工比对。这里把它接到界面上。
//
// 数据源：GET /setting/versions · GET /setting/diff?v=N · POST /setting/restore
// 附加（F21）：GET /setting/provenance?name=X · GET /setting/names —— 条目来源链路
//
// 2026-11-30（F4 子项二第一批）：卡片换 `UiCard`、按钮换 `UiButton`、状态徽标换 `UiBadge`。
// 类名 `card` / `card-head` 由 UiCard 保留，e2e 的 `.card` / `.card-head` 钩子不受影响。
import { ref, onMounted } from "vue";

import { humanError } from "./humanError.js";
import UiButton from "./components/ui/UiButton.vue";
import UiCard from "./components/ui/UiCard.vue";
import UiBadge from "./components/ui/UiBadge.vue";

const props = defineProps({ api: { type: Function, required: true } });
const emit = defineEmits(["say"]);

const versions = ref([]);
const live = ref({ exists: false, counts: {} });
const loading = ref(false);
const diffData = ref(null);
const diffFor = ref(null);
const busy = ref(false);

/* F21：条目来源链路。回答“这个值从哪版起 / 哪次导入带来的”。 */
const names = ref({ characters: [], world: [] });
const provName = ref("");
const prov = ref(null);
const provBusy = ref(false);

function say(msg) { emit("say", msg); }

async function load() {
  loading.value = true;
  try {
    const r = await props.api("/setting/versions");
    if (r.status === 200) {
      versions.value = r.data.items || [];
      live.value = r.data.live || { exists: false, counts: {} };
    } else {
      say("读版本列表失败：" + (r.data?.error || r.status));
    }
  } finally {
    loading.value = false;
  }
}

async function showDiff(v) {
  diffData.value = null;
  diffFor.value = v;
  const r = await props.api(`/setting/diff?v=${v}`);
  if (r.status === 200) diffData.value = r.data;
  else say("看差异失败：" + (r.data?.error || r.status));
}

async function restore(v) {
  const yes = window.confirm(
    `恢复到 v${v}？\n\n· 当前设定会先被存成新的一版（恢复本身也能回退）\n`
    + "· 设定会被整体替换，不是合并\n· 改完的段落/大纲不受影响");
  if (!yes) return;
  busy.value = true;
  try {
    const r = await props.api("/setting/restore", "POST", { v });
    if (r.status === 200) {
      say(r.data.message || `已恢复到 v${v}`);
      diffData.value = null;
      await load();
    } else {
      say("恢复失败：" + (r.data?.error || r.message || r.status));
    }
  } finally {
    busy.value = false;
  }
}

function countsText(c) {
  if (!c) return "";
  const parts = [];
  if (c.characters) parts.push("角色 " + c.characters);
  if (c.world) parts.push("世界 " + c.world);
  return parts.join(" · ") || "空";
}

function fieldText(v) {
  if (Array.isArray(v)) return v.join("、");
  if (v === true) return "是";
  if (v === false) return "否";
  return String(v ?? "（空）");
}

/* ---------- F21：条目来源 ---------- */
async function loadNames() {
  const r = await props.api("/setting/names");
  if (r.status === 200 && r.data && r.data.ok) {
    names.value = { characters: r.data.characters || [], world: r.data.world || [] };
  }
}

async function traceIt(name) {
  const n = String(name ?? provName.value ?? "").trim();
  if (!n) { say("先填要追溯的条目名"); return; }
  provName.value = n;
  provBusy.value = true;
  try {
    const r = await props.api("/setting/provenance?name=" + encodeURIComponent(n));
    if (r.status === 200) {
      prov.value = r.data;
    } else {
      prov.value = { found: false, why: humanError(r, "读取版本记录") };
    }
  } finally {
    provBusy.value = false;
  }
}

onMounted(async () => {
  await load();
  await loadNames();
});
</script>

<template>
  <UiCard class="mt-3" data-panel="setting-versions" title="设定版本"
          note="每次覆盖设定前自动备份；改错了能找回">
    <template #actions>
      <span class="meta">当前：{{ countsText(live.counts) }}</span>
      <UiButton :disabled="loading" @click="load">{{ loading ? "读取中…" : "刷新" }}</UiButton>
    </template>

    <div v-if="!versions.length" class="meta py-2.5">
      还没有历史版本 —— 设定被覆盖或补全过一次之后，这里会出现可回退的版本。
    </div>

    <div v-for="v in versions" :key="v.v" class="border-b border-[color:var(--border)] py-2">
      <div class="flex items-center gap-2.5">
        <b>v{{ v.v }}</b>
        <span class="meta">{{ v.at }}</span>
        <span class="meta">{{ countsText(v.counts) }}</span>
        <span v-if="!v.readable" class="pill st-rej">文件读不出来</span>
        <span class="spacer"></span>
        <UiButton :disabled="!v.readable" @click="showDiff(v.v)">看差异</UiButton>
        <UiButton :disabled="!v.readable || busy" @click="restore(v.v)">恢复这一版</UiButton>
      </div>
    </div>

    <!-- 差异：added / removed / changed（字段级） -->
    <div v-if="diffData && diffFor"
         class="mt-3 rounded-[10px] border border-solid border-[color:var(--border)] p-3">
      <div class="mb-2 flex items-center gap-2.5">
        <b>{{ diffData.from }} → {{ diffData.to }}</b>
        <span class="meta">
          新增 {{ diffData.counts?.character?.added || 0 }} ·
          删除 {{ diffData.counts?.character?.removed || 0 }} ·
          改动 {{ diffData.counts?.character?.changed || 0 }}
        </span>
        <span class="spacer"></span>
        <UiButton @click="diffData = null">关闭</UiButton>
      </div>

      <div v-if="diffData.added.length" class="mb-1.5">
        <UiBadge variant="ok">新增</UiBadge>
        <span class="meta">{{ diffData.added.join("、") }}</span>
      </div>
      <div v-if="diffData.removed.length" class="mb-1.5">
        <UiBadge variant="bad">删除</UiBadge>
        <span class="meta">{{ diffData.removed.join("、") }}</span>
      </div>

      <div v-for="c in diffData.changed" :key="c.name" class="my-2 text-[13px]">
        <b>{{ c.name }}</b>
        <div v-for="f in c.fields" :key="f.field" class="ml-3 text-[color:var(--muted)]">
          {{ f.label }}：<s>{{ fieldText(f.from) }}</s> →
          <b class="text-[color:var(--ink)]">{{ fieldText(f.to) }}</b>
        </div>
      </div>

      <div v-if="!diffData.added.length && !diffData.removed.length && !diffData.changed.length"
           class="meta">
        角色条目没有差别（世界条目的变化单独列在 /setting/diff 的 world 字段里）。
      </div>
    </div>

    <!-- F21：条目来源链路（哪版进来 / 现在这个值从哪版起 / 哪个文件导入） -->
    <div class="prov-block">
      <div class="card-head mb-1.5">
        <h3>条目来源</h3>
        <span class="meta">这条是第几版进来的 · 现在这个值从哪版起 · 由哪个文件导入</span>
        <span class="spacer"></span>
      </div>
      <div class="prov-row">
        <input class="prov-input" list="prov-names" v-model="provName"
               placeholder="条目名（如 沈砚）" @keyup.enter="traceIt()" />
        <datalist id="prov-names">
          <option v-for="n in names.characters" :key="'c' + n" :value="n"></option>
          <option v-for="n in names.world" :key="'w' + n" :value="n"></option>
        </datalist>
        <UiButton variant="primary" :disabled="provBusy" @click="traceIt()">
          {{ provBusy ? "追溯中…" : "追溯" }}
        </UiButton>
      </div>

      <div v-if="prov && !prov.found" class="meta prov-empty">
        {{ prov.why || "没找到这个条目" }}
      </div>
      <div v-else-if="prov" class="prov-result">
        <div class="prov-sum">
          <UiBadge variant="ok">{{ prov.kind === "world" ? "世界条目" : "角色" }}</UiBadge>
          <b>{{ prov.name }}</b>
          <span class="meta" v-if="prov.first_seen">
            最早出现在 {{ prov.first_seen.label }}<template v-if="prov.first_seen.at">（{{ prov.first_seen.at }}）</template>
          </span>
          <span class="meta" v-else-if="!prov.traceable">无可追溯历史</span>
        </div>
        <div v-if="prov.why" class="prov-note meta">{{ prov.why }}</div>

        <div class="prov-table">
          <div class="prov-tr prov-th"><span>字段</span><span>当前值</span><span>从这个版本起</span></div>
          <div class="prov-tr" v-for="f in prov.field_since" :key="f.field">
            <span>{{ f.field }}</span>
            <span>{{ fieldText(f.value) }}</span>
            <span><b>{{ f.since }}</b></span>
          </div>
        </div>

        <div v-if="prov.changed_in && prov.changed_in.length" class="prov-changes">
          <div class="meta mb-1">改动记录（越靠后越新）</div>
          <div v-for="c in prov.changed_in" :key="c.label" class="prov-change">
            <b>{{ c.label }}</b>
            <span class="meta">{{ c.at }}</span> · {{ c.fields.join("、") }}
          </div>
        </div>

        <div class="prov-imports">
          <span class="meta">导入来源：</span>
          <template v-if="prov.imports && prov.imports.length">
            <span v-for="i in prov.imports" :key="i.source" class="prov-imp">{{ i.source }}</span>
          </template>
          <span v-else class="meta">{{ prov.imports_note || "无法指认导入文件" }}</span>
        </div>
      </div>
    </div>
  </UiCard>
</template>
