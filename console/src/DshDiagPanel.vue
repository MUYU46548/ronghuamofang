<template>
  <div class="dsh-diag mb-1.5 mt-3.5 border-t border-[rgba(127,127,127,0.22)] pt-2.5">
    <div class="dsh-head flex items-center justify-between gap-2">
      <h4>DSH 诊断</h4>
      <UiButton :disabled="loading" @click="load">
        {{ loading ? "自检中…" : "重新自检" }}
      </UiButton>
    </div>
    <div class="meta dsh-lead mb-2 mt-1">
      三端：墨坊本体 ↔ DSH 基座 ↔ dsh-novelforge 插件。只读安装包与 DSH 的配置档，不改任何配置。
    </div>

    <div v-if="error" class="dsh-error whitespace-pre-wrap text-xs text-[color:var(--bad)]">{{ error }}</div>
    <template v-else-if="data">
      <div class="dsh-facts mb-1 flex flex-wrap gap-x-3.5 gap-y-1.5 text-xs opacity-[0.78]">
        <span>profile <b>{{ data.profile.name }}</b></span>
        <span>墨坊 <b>v{{ data.app.version || "?" }}</b></span>
        <span>DSH <b>{{ data.dsh.version || "未读到" }}</b></span>
        <span>插件 <b>{{ data.plugin.version || "未装" }}</b></span>
        <span>bundles <b>{{ data.profile.bundles.length }}</b></span>
      </div>
      <div v-for="c in data.checks" :key="c.key" class="dsh-row grid items-baseline gap-x-2 gap-y-[3px] border-b border-dashed border-[rgba(127,127,127,0.22)] py-[5px] text-[13px] [grid-template-columns:54px_110px_1fr]" :class="'st-' + c.status">
        <span class="dsh-badge justify-self-start whitespace-nowrap rounded-[9px] border border-current px-[7px] text-xs leading-[18px]"
              :class="badgeColor(c.status)">{{ statusLabel(c.status) }}</span>
        <span class="dsh-label font-semibold">{{ c.label }}</span>
        <span class="dsh-detail break-all">{{ c.detail }}</span>
        <span v-if="c.action" class="dsh-action text-xs opacity-[0.72] [grid-column:2/-1]">{{ c.action }}</span>
      </div>
      <div class="meta dsh-time mt-1.5">检查于 {{ localTime(data.checked_at) }}</div>
    </template>
    <div v-else-if="!loading" class="meta">还没自检。</div>
  </div>
</template>

<script setup>
import { ref, onMounted } from "vue";
import { API } from "./apiBase.js";
import UiButton from "./components/ui/UiButton.vue";

const data = ref(null);
const error = ref("");
const loading = ref(false);

const STATUS = { ok: "正常", unknown: "未验", warn: "注意", bad: "有问题" };
const statusLabel = (s) => STATUS[s] || s;

function localTime(iso) {
  try { return new Date(iso).toLocaleString(); } catch { return iso || ""; }
}

async function load() {
  loading.value = true;
  error.value = "";
  try {
    const r = await fetch(API + "/dsh/diagnose", { cache: "no-store" });
    const body = await r.json().catch(() => null);
    if (!r.ok || !body || body.ok === false) {
      throw new Error((body && body.error) || ("HTTP " + r.status));
    }
    data.value = body;
  } catch (e) {
    error.value = "DSH 诊断失败：" + String((e && e.message) || e);
  } finally {
    loading.value = false;
  }
}

onMounted(load);

/** 状态 → badge 文字色（原来由 .st-xxx .dsh-badge 后代选择器承担）。 */
function badgeColor(st) {
  if (st === "ok") return "text-[color:var(--ok)]";
  if (st === "warn") return "text-[color:var(--warn)]";
  if (st === "bad") return "text-[color:var(--bad)]";
  return "text-[color:var(--muted)]";
}
</script>
