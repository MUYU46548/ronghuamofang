<script setup>
/**
 * 正文专名对账（2026-12-06）—— “写着写着冒出来的新东西”当场点名。
 *
 * 作者原话：“在小说里都是乱写的，会和既往设定冲突。”
 * 冲突的入口往往不是写错一句话，是**新专名悄悄长出来**：这一章自己起了个名字，
 * 设定集里没有，下一章再提到它时就已经对不上了。
 *
 * 数据源：`GET /canon/entities`（只读；判据在 `utils/canon_qa.entity_drift`，
 * 与命令行 `nfctl entities` 同一份实现，界面不做第二套判断）。
 * 纪律：只报不改 —— 补进设定集还是改正文，是作者的签字。
 */
import { ref } from "vue";
import UiButton from "./components/ui/UiButton.vue";
import UiEmptyState from "./components/ui/UiEmptyState.vue";

const props = defineProps({ api: { type: Function, required: true } });

const busy = ref(false);
const data = ref(null);
const err = ref("");

const VERDICT = {
  clean: { label: "没查到未登记的专名", cls: "st-done" },
  unregistered: { label: "有未登记的专名", cls: "st-rej" },
  no_text: { label: "还没有正文", cls: "st-pending" },
};

async function run() {
  busy.value = true;
  err.value = "";
  try {
    const r = await props.api("/canon/entities");
    if (r.status !== 200 || !r.data) {
      data.value = null;
      err.value = "扫不了（HTTP " + r.status + "）" + (r.data?.error ? "：" + r.data.error : "");
      return;
    }
    data.value = r.data;
  } catch (e) {
    data.value = null;
    err.value = "扫不了：" + (e?.message || e);
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <section class="card span-12">
    <div class="card-head">
      <h3>正文专名对账</h3>
      <span class="meta">正文在用、设定集里没有的名字 —— 只报不改</span>
    </div>

    <div class="flex items-center gap-2 flex-wrap">
      <UiButton variant="primary" :disabled="busy" @click="run">
        {{ busy ? "扫正文…" : "扫一遍" }}
      </UiButton>
      <span v-if="data" class="pill" :class="VERDICT[data.verdict]?.cls || 'st-pending'">
        {{ VERDICT[data.verdict]?.label || data.verdict }}
      </span>
      <span v-if="data" class="meta">
        扫了 {{ data.chapters_scanned }} 章 · 已知专名 {{ data.checked_names }} 个 ·
        未登记 {{ data.found_total }} 个
      </span>
      <span v-else class="meta">只读正文与设定，不改任何文件</span>
    </div>

    <div v-if="err" class="meta mt-3" style="color: var(--bad)">⚠ {{ err }}</div>

    <div v-if="data && data.found_total" class="mt-3 flex flex-col gap-2">
      <div v-for="it in data.found" :key="it.name" class="text-[13px]" style="padding-left: 4px">
        <div>
          <b>{{ it.name }}</b>
          <span class="meta">出现 {{ it.count }} 次 · 首见 第 {{ it.first.chapter }} 章 第 {{ it.first.line }} 行</span>
        </div>
        <div class="meta" style="padding-left: 16px">原句：{{ it.first.quote }}</div>
      </div>
      <div v-if="data.found_total > data.found.length" class="meta">
        …还有 {{ data.found_total - data.found.length }} 个（用命令行 nfctl entities 看全）
      </div>
      <div class="meta" style="border-top: 1px solid var(--border); padding-top: 8px">
        怎么处置：要么补进设定集（它已经是书里的一部分），要么改回已有条目 ——
        只留正文不登记，下一章就会和它打架。
      </div>
    </div>

    <UiEmptyState v-else-if="data" class="mt-3">
      {{ data.verdict === "no_text"
        ? "还没有正文（data/chapters 下没有稿）—— 没东西可对，不是“对上了”。"
        : "没查到未登记的专名：正文里的名字在设定集/素材卡/名词表里都能找到。" }}
    </UiEmptyState>

    <UiEmptyState v-else-if="!err" class="mt-3">
      <p style="margin: 0">还没扫。点“扫一遍”，它会拿正文里出现的名字去设定集里核对。</p>
      <p style="margin: 8px 0 0">
        只认带后缀的名词（城/山/堂/舰/号…）与引号里的名字，所以会漏、不会瞎报；
        每条都给“第几章第几行 + 原句”，你自己判断补设定还是改正文。
      </p>
    </UiEmptyState>
  </section>
</template>
