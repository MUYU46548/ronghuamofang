<template>
  <span class="inline-flex">
    <UiButton data-f="open-evidence-report" :disabled="busy || !api" @click="run"
              :title="title || '只读核对讨论里引的原文现在还在不在正文里'">
      {{ busy ? "核验中…" : "核验引文" }}
    </UiButton>
    <UiDialog v-model="open" title="讨论引文核验" width="780px">
      <div class="flex max-h-[70vh] flex-col gap-3 overflow-auto pr-1" data-f="evidence-report">
        <div v-if="err" class="rounded-[var(--r-sm)] border border-[color:var(--bad)] px-3 py-2 text-[13px] leading-[1.5] text-[color:var(--ink-bad)]" role="alert">
          {{ err }}
        </div>
        <template v-if="report">
          <p class="m-0 text-[13px] leading-[1.6] text-[color:var(--muted)]">
            只读核对：看已记下的讨论里引的原文，今天还在不在正文里。不改讨论稿、不改正文，
            也不改变“整轮引文都对不上就不落盘”的规矩。
          </p>
          <div v-if="notes.length" class="rounded-[var(--r-sm)] border border-[color:var(--warn)] px-3 py-2 text-[13px] leading-[1.5]">
            <div v-for="(n, i) in notes" :key="i">{{ n }}</div>
          </div>
          <div v-if="!threads.length" class="rounded-[var(--r-sm)] border border-[color:var(--border)] px-3 py-4 text-[13px] leading-[1.6] text-[color:var(--muted)]">
            没有找到带结构化记录的讨论。这不是“都没问题”。
          </div>
          <section v-for="t in threads" :key="t.file || (t.chapter + ':' + t.topic)"
                   class="rounded-[var(--r-sm)] border border-[color:var(--border)] p-3 text-[13px] leading-[1.6]">
            <div class="flex flex-wrap items-baseline gap-2">
              <b>{{ scopeLabel(t.chapter) }} · {{ t.topic || "（无主题）" }}</b>
              <span v-if="t.round != null" class="text-[color:var(--muted)]">第 {{ t.round }} 轮</span>
              <span v-if="t.model" class="text-[color:var(--muted)]">{{ t.model }}</span>
            </div>
            <div class="mt-1 flex flex-wrap items-center gap-2">
              <span v-if="t.summary && t.summary.verified" class="pill ok">对得上 {{ t.summary.verified }}</span>
              <span v-if="t.summary && t.summary.unverified" class="pill warn">对不上 {{ t.summary.unverified }}</span>
              <span v-if="t.summary && t.summary.not_applicable" class="pill">非引文 {{ t.summary.not_applicable }}</span>
              <span v-if="t.summary && t.summary.all_quotes_missed" class="pill warn">这一轮引文全部对不上</span>
            </div>
            <p v-if="t.note" class="mt-1 mb-0 text-[color:var(--muted)]">{{ t.note }}</p>
            <div v-for="(it, i) in (t.evidence || [])" :key="i"
                 class="mt-2 rounded-[var(--r-sm)] bg-[color:var(--field)] p-2">
              <div class="flex flex-wrap items-baseline gap-2">
                <span class="pill" :class="it.verified === true ? 'ok' : (it.verified === false ? 'warn' : '')">
                  {{ statusText(it) }}
                </span>
                <span v-if="it.changed_since_turn" class="pill warn">和当时记的不一样</span>
                <span class="text-[color:var(--muted)]">{{ it.kind === "quote" ? "引文" : (it.kind || "条目") }}</span>
                <span v-if="it.chapter" class="text-[color:var(--muted)]">第 {{ it.chapter }} 章</span>
              </div>
              <div v-if="it.quote" class="mt-1 whitespace-pre-wrap break-words">“{{ it.quote }}”</div>
              <div v-if="it.why" class="mt-1 text-[color:var(--muted)]">当时说：{{ it.why }}</div>
              <div v-if="it.reason" class="mt-1 text-[color:var(--muted)]">{{ it.reason }}</div>
            </div>
          </section>
        </template>
      </div>
      <template #footer>
        <UiButton data-f="close-evidence-report" @click="open = false">关闭</UiButton>
      </template>
    </UiDialog>
  </span>
</template>

<script setup>
/* 讨论引文逐条核验（2026-12-23）：把已有的 GET /discuss/evidence-report 接到界面。
   只读、只在点按钮时现查；不改 discuss_ai 的整轮硬规则，也不写任何文件。 */
import { computed, ref } from "vue";
import UiButton from "./ui/UiButton.vue";
import UiDialog from "./ui/UiDialog.vue";

const props = defineProps({
  api: { type: Function, required: true },
  // 章号（数字 / "3"）或 "book"；空 = 全部
  chapter: { type: [Number, String], default: "" },
  // 讨论主题（文件名 slug）；空 = 该范围全部
  topic: { type: String, default: "" },
  title: { type: String, default: "" },
});

const busy = ref(false);
const open = ref(false);
const err = ref("");
const report = ref(null);
const threads = computed(() => (report.value && report.value.threads) || []);
const notes = computed(() => (report.value && report.value.notes) || []);

function scopeLabel(ch) {
  return ch === "book" ? "整本书" : ("第 " + ch + " 章");
}

function statusText(it) {
  if (it.verified === true) return "对得上";
  if (it.verified === false) {
    return it.status === "no_body" ? "没正文可核" : "对不上";
  }
  return "不适用";
}

async function run() {
  if (busy.value) return;
  busy.value = true;
  err.value = "";
  try {
    const parts = [];
    if (props.chapter !== "" && props.chapter != null) {
      parts.push("chapter=" + encodeURIComponent(String(props.chapter)));
    }
    if (props.topic) parts.push("topic=" + encodeURIComponent(props.topic));
    const url = "/discuss/evidence-report" + (parts.length ? "?" + parts.join("&") : "");
    const r = await props.api(url);
    const d = (r && r.data) || {};
    if (!r || r.status !== 200 || d.ok === false) {
      err.value = d.error || ("核验没跑起来（HTTP " + (r ? r.status : "?") + "）");
      report.value = null;
      open.value = true;
      return;
    }
    report.value = d;
    open.value = true;
  } catch (e) {
    err.value = "核验没跑起来：" + String((e && e.message) || e);
    report.value = null;
    open.value = true;
  } finally {
    busy.value = false;
  }
}
</script>
