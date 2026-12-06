<script setup>
/**
 * 设定查询（2026-12-06）—— 只答“原文里写没写过”的通道。
 *
 * 作者原话（2026-12-06）：
 *   “我现在在绒花墨坊问‘灯枢堂的专属移动战舰叫什么？是什么时候首次被提及的？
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
  // 2026-12-06：空工作区不是“书里没写”——是这里没有这本书。
  no_book: { label: "这个工作区里没有这本书", cls: "st-failed" },
};

// 正在查哪本书、哪个工作区（查询结果里带回来的）
const scope = computed(() => {
  const d = result.value;
  if (!d) return "";
  return (d.book ? ("《" + d.book + "》") : "（无书名）")
    + " · 正文 " + (d.has_text ? "有" : "无")
    + " · 设定集 " + (d.has_setting ? "有" : "无");
});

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
    err.value = "读不到后台（" + (e?.message || e) + "）—— 看右下角是不是“未连接”；"
      + "服务没起时这个查询用不了。";
  } finally {
    busy.value = false;
  }
}

</script>

<template>
  <section class="card span-12">
    <div class="card-head">
      <h3>设定查询</h3>
      <span class="meta">只答原文里写没写过；没写就说没写，不推测</span>
    </div>

    <div class="flex flex-col gap-2">
      <textarea v-model="q" rows="2"
                class="w-full px-3 py-2 border border-solid border-[var(--border)] rounded-[var(--r-sm)] bg-[var(--field)] text-[color:var(--ink)] text-[length:var(--fs-ui)]"
                placeholder="问一件这本书里写过或没写过的事，例：主角第一次出场在哪一章？"></textarea>
      <div class="flex items-center gap-2 flex-wrap">
        <UiButton variant="primary" :disabled="busy || !q.trim()" @click="run">
          {{ busy ? "查原文…" : "查一下" }}
        </UiButton>
        <span class="meta">答案只来自设定集 / 素材卡 / 名词表 / 正文；每条都带“第几章第几行 + 原句”</span>
      </div>
    </div>

    <div v-if="err" class="meta mt-3" style="color: var(--bad)">⚠ {{ err }}</div>

    <div v-if="result" class="mt-4 flex flex-col gap-3">
      <div class="flex items-center gap-2 flex-wrap">
        <span class="pill" :class="verdict.cls">{{ verdict.label }}</span>
        <span class="text-[13px]">{{ result.headline }}</span>
      </div>
      <!-- 你在查哪本书：空工作区里“查不到”多半是开错了项目，不是书上没写 -->
      <div class="meta">
        正在查：{{ scope }}<template v-if="result.subject"> · 对象：{{ result.subject }} ·
        扫了 {{ result.chapters_scanned }} 章</template>
      </div>
      <div v-if="result.root" class="meta" style="word-break: break-all">工作区：{{ result.root }}</div>
      <div v-if="result.verdict === 'no_book'" class="meta" style="color: var(--warn)">
        这不是“书上没写”：这个工作区里既没有正文也没有设定集。先去“流水线”跑阶段 1/2，
        或到“项目”页确认你打开的是哪本书。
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
