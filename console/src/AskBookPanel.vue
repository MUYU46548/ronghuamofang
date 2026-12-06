<script setup>
/**
 * 问这本书（2026-12-06）—— 只答“原文里写没写过”的通道。
 *
 * 作者原话（2026-12-06）：
 *   “我现在在绒花墨坊问‘荣安堂的专属移动战舰叫什么？是什么时候首次被提及的？
 *    原作中有没有记载过交付日期？’，它大概会炸，而且在小说里都是乱写的，会和既往设定冲突。”
 *
 * 所以这个面板**不做推测**：结论只来自 `GET /canon/ask`（读设定集/素材卡/名词表/正文三层稿），
 * 每条都带章 + 行 + 原句；没写就明说“没记载”，并给出“相近名字只是线索”的提醒。
 *
 * 为什么放在设定页顶部：问的是“这本书的设定里到底写了什么”，
 * 和“设定引用核对 / 设定版本”是同一类事，不该另开一个页签。
 */
import { computed, ref } from "vue";
import UiButton from "./components/ui/UiButton.vue";
import UiEmptyState from "./components/ui/UiEmptyState.vue";

const props = defineProps({ api: { type: Function, required: true } });

const q = ref("");
const busy = ref(false);
const result = ref(null);
const err = ref("");

const VERDICT = {
  grounded: { label: "有记载", cls: "st-done" },
  partial: { label: "部分有、部分没写", cls: "st-warn" },
  no_evidence: { label: "书里有这对象，但这件事没写", cls: "st-rej" },
  not_found: { label: "全书没有这个对象", cls: "st-failed" },
};

const verdict = computed(() => VERDICT[result.value?.verdict] || { label: "", cls: "st-pending" });

async function run() {
  const text = (q.value || "").trim();
  if (!text) return;
  busy.value = true;
  err.value = "";
  try {
    const r = await props.api("/canon/ask?q=" + encodeURIComponent(text));
    if (r.status !== 200 || !r.data) {
      result.value = null;
      err.value = "查不了（HTTP " + r.status + "）" + (r.data?.error ? "：" + r.data.error : "");
      return;
    }
    result.value = r.data;
  } catch (e) {
    result.value = null;
    err.value = "查不了：" + (e?.message || e);
  } finally {
    busy.value = false;
  }
}

function example() {
  q.value = "荣安堂的专属移动战舰叫什么？是什么时候首次被提及的？原作中有没有记载过交付日期？";
}
</script>

<template>
  <section class="card span-12">
    <div class="card-head">
      <h3>问这本书</h3>
      <span class="meta">只答原文里写没写过；没写就说没写，不推测</span>
    </div>

    <div class="flex flex-col gap-2">
      <textarea v-model="q" rows="2"
                class="w-full px-3 py-2 border border-solid border-[var(--border)] rounded-[var(--r-sm)] bg-[var(--field)] text-[color:var(--ink)] text-[length:var(--fs-ui)]"
                placeholder="例：荣安堂的专属移动战舰叫什么？什么时候首次被提及？有没有记载交付日期？"></textarea>
      <div class="flex items-center gap-2 flex-wrap">
        <UiButton variant="primary" :disabled="busy || !q.trim()" @click="run">
          {{ busy ? "查原文…" : "问一句" }}
        </UiButton>
        <UiButton :disabled="busy" @click="example">用示例问题</UiButton>
        <span class="meta">答案只来自设定集 / 素材卡 / 名词表 / 正文；每条都带“第几章第几行 + 原句”</span>
      </div>
    </div>

    <div v-if="err" class="meta mt-3" style="color: var(--bad)">⚠ {{ err }}</div>

    <div v-if="result" class="mt-4 flex flex-col gap-3">
      <div class="flex items-center gap-2 flex-wrap">
        <span class="pill" :class="verdict.cls">{{ verdict.label }}</span>
        <span class="text-[13px]">{{ result.headline }}</span>
        <span v-if="result.subject" class="meta">对象：{{ result.subject }} · 扫了 {{ result.chapters_scanned }} 章</span>
      </div>

      <div v-if="(result.setting_entries || []).length" class="flex flex-col gap-1">
        <span class="meta">设定集里的条目</span>
        <div v-for="e in result.setting_entries.slice(0, 4)" :key="e.where + e.quote" class="text-[13px]">
          · [{{ e.kind }}] {{ e.quote }} <span class="meta">← {{ e.where }}</span>
        </div>
      </div>

      <div v-for="(f, i) in result.findings" :key="i" class="flex flex-col gap-1">
        <div class="flex items-center gap-2 flex-wrap">
          <span class="pill" :class="f.status === 'grounded' ? 'st-done' : 'st-rej'">
            {{ f.status === "grounded" ? "有" : "没写" }}
          </span>
          <span class="text-[13px]">{{ f.clause }}</span>
        </div>
        <div class="text-[13px]">{{ f.answer }}</div>
        <div v-for="ev in (f.evidence || []).slice(0, 3)" :key="ev.chapter + ':' + ev.line"
             class="text-[13px]" style="padding-left: 16px">
          <span class="meta">第 {{ ev.chapter }} 章 第 {{ ev.line }} 行 · {{ ev.file }}</span><br>
          <span>{{ ev.quote }}</span>
        </div>
        <div v-if="f.note" class="meta" style="padding-left: 16px">提醒：{{ f.note }}</div>
      </div>

      <div v-if="(result.suggestions || []).length" class="flex flex-col gap-1">
        <span class="meta">相近名字（只是线索，不要拿它代替答案）</span>
        <div v-for="s in result.suggestions" :key="s.name" class="text-[13px]">
          · {{ s.name }} <span class="meta">（{{ s.kind }}，{{ s.why }}）</span>
        </div>
      </div>

      <div v-for="(n, i) in result.notes" :key="'n' + i" class="meta">注：{{ n }}</div>

      <div class="meta" style="border-top: 1px solid var(--border); padding-top: 8px">
        说明：{{ result.rule }}
      </div>
    </div>

    <UiEmptyState v-else-if="!err" class="mt-3">
      <p style="margin: 0">还没问。上面写一句，点“问一句”。</p>
      <p style="margin: 8px 0 0">
        它会去设定集、素材卡、名词表和正文里找原句，并告诉你“第几章第几行”。
        书上没写的，它会直接说“没记载”，不会替你编一个。
      </p>
    </UiEmptyState>
  </section>
</template>
