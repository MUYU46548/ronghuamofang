<script setup>
/**
 * 改稿前后对比（2026-12-06）—— 从**你自己的删改**反推写作判据。
 *
 * 作者原话：
 *   “我正在手工改稿 OB35，改完进行前后对比，马上有‘哪里要重写’‘为什么要重写’
 *    ‘怎么重写’‘绒花墨坊怎么把文写好’的真实判据。”
 *
 * 数据源 `GET /rewrite/audit`（`utils/rewrite_audit`，与命令行 `nfctl rewrite-audit`
 * 同一份实现）。只读、只比字面：同义改写记成“重述”，不猜你的意图。
 * 判据草案只出**出现 ≥2 次**的归因 —— 一次是偶然，两次才是习惯。
 */
import { computed, ref } from "vue";
import UiButton from "./components/ui/UiButton.vue";
import UiEmptyState from "./components/ui/UiEmptyState.vue";

const props = defineProps({ api: { type: Function, required: true } });

const before = ref("");
const after = ref("");
const name = ref("");
const busy = ref(false);
const data = ref(null);
const err = ref("");

const pct = (b, a) => {
  const n = Number(b) || 0;
  const m = Number(a) || 0;
  if (!n) return "—";
  const v = ((m - n) / n) * 100;
  return (v > 0 ? "+" : "") + v.toFixed(1) + "%";
};

const headline = computed(() => {
  const d = data.value;
  if (!d) return "";
  const mb = d.metrics?.before || {};
  const ma = d.metrics?.after || {};
  return "汉字 " + mb.hanzi + " → " + ma.hanzi + "（" + pct(mb.hanzi, ma.hanzi) + "）"
    + " · 段 " + mb.paragraphs + " → " + ma.paragraphs
    + " · 句均长 " + mb.avg_sentence + " → " + ma.avg_sentence
    + " · 对白段 " + mb.dialogue_paragraphs + " → " + ma.dialogue_paragraphs;
});

const sentenceLine = computed(() => {
  const sa = data.value?.sentence_audit;
  if (!sa) return "";
  const pct1 = (v) => ((Number(v) || 0) * 100).toFixed(1) + "%";
  return "句级：旧句 " + sa.before_count + " → 新句 " + sa.after_count
    + " · 逐字保留 " + pct1(sa.exact_ratio_after)
    + " · 新句占比 " + pct1(sa.new_ratio_after)
    + " · 0.8 宽松匹配 " + pct1(sa.matched_08_ratio_after)
    + " · 合并 " + (sa.merged_count || 0)
    + " / 拆分 " + (sa.split_count || 0)
    + " / 移动 " + (sa.moved_count || 0)
    + " · 6-gram 复读 " + ((data.value.metrics?.after?.top_6grams || []).length);
});

const sentenceAttributions = computed(() => {
  const rows = data.value?.attributions_sentence || [];
  return rows.filter((a) => !["新增句", "删除句", "合并", "拆分", "移动",
    "移动改写", "整句删除"].includes(a.tag));
});

async function run() {
  const b = (before.value || "").trim();
  const a = (after.value || "").trim();
  if (!b || !a) {
    err.value = "两个路径都要填（相对工作区：文件或目录）";
    return;
  }
  busy.value = true;
  err.value = "";
  try {
    const qs = "/rewrite/audit?before=" + encodeURIComponent(b)
      + "&after=" + encodeURIComponent(a)
      + (name.value.trim() ? "&name=" + encodeURIComponent(name.value.trim()) : "");
    const r = await props.api(qs);
    if (r.status !== 200 || !r.data) {
      data.value = null;
      err.value = "对比失败（HTTP " + r.status + "）" + (r.data?.error ? "：" + r.data.error : "");
      return;
    }
    data.value = r.data;
  } catch (e) {
    data.value = null;
    err.value = "对比失败：" + (e?.message || e);
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <section class="card span-12">
    <div class="card-head">
      <h3>改稿前后对比</h3>
      <span class="meta">规则来自你自己的删改：哪里改了 / 为什么 / 怎么改</span>
    </div>

    <div class="grid12">
      <label class="span-5 flex flex-col gap-2">
        <span class="meta">改前（文件或目录）</span>
        <input v-model="before" type="text"
               class="h-[30px] w-full px-[10px] border border-solid border-[var(--border)] rounded-[var(--r-sm)] bg-[var(--field)] text-[color:var(--ink)] text-[length:var(--fs-ui)]"
               placeholder="例：Temp/ob35/改前" />
      </label>
      <label class="span-5 flex flex-col gap-2">
        <span class="meta">改后（文件或目录）</span>
        <input v-model="after" type="text"
               class="h-[30px] w-full px-[10px] border border-solid border-[var(--border)] rounded-[var(--r-sm)] bg-[var(--field)] text-[color:var(--ink)] text-[length:var(--fs-ui)]"
               placeholder="例：Temp/ob35/改后" />
      </label>
      <label class="span-2 flex flex-col gap-2">
        <span class="meta">这轮叫什么（可选）</span>
        <input v-model="name" type="text"
               class="h-[30px] w-full px-[10px] border border-solid border-[var(--border)] rounded-[var(--r-sm)] bg-[var(--field)] text-[color:var(--ink)] text-[length:var(--fs-ui)]"
               placeholder="OB35 第一章" />
      </label>
    </div>

    <div class="flex items-center gap-2 flex-wrap mt-3">
      <UiButton variant="primary" :disabled="busy" @click="run">
        {{ busy ? "比对中…" : "对比" }}
      </UiButton>
      <span class="meta">只读工作区里的 .md / .txt / .docx；只比字面，不改任何文件</span>
    </div>

    <div v-if="err" class="meta mt-3" style="color: var(--bad)">⚠ {{ err }}</div>

    <div v-if="data" class="mt-4 flex flex-col gap-4">
      <div class="text-[13px]">{{ headline }}</div>
      <div v-if="sentenceLine" class="text-[13px]" style="color: var(--ink-mute)">
        {{ sentenceLine }}
      </div>

      <div class="flex flex-col gap-2">
        <span class="meta">三、为什么要重写（按归因计数）</span>
        <div v-for="a in data.attributions" :key="a.tag" class="text-[13px]">
          <b>{{ a.tag }}</b> × {{ a.count }} <span class="meta">—— {{ a.fix }}</span>
        </div>
        <span v-if="!data.attributions" class="meta">没有可归因的改动。</span>
      </div>

      <div v-if="sentenceAttributions.length" class="flex flex-col gap-2">
        <span class="meta">句级归因（合并/拆分/移动单列，不算纯删除）</span>
        <div v-for="a in sentenceAttributions.slice(0, 8)" :key="'s-' + a.tag"
             class="text-[13px]">
          <b>{{ a.tag }}</b> × {{ a.count }}
          <span v-if="a.examples && a.examples.length" class="meta">
            —— 如：{{ a.examples[0] }}
          </span>
        </div>
      </div>

      <div class="flex flex-col gap-2">
        <span class="meta">二、哪里要重写（前 {{ Math.min(data.changes.length, 12) }} 处 / 共 {{ data.change_count }} 处）</span>
        <div v-for="(c, i) in data.changes.slice(0, 12)" :key="i" class="text-[13px]">
          <span class="meta">
            第 {{ c.before_idx === null ? "-" : c.before_idx + 1 }} 段 ·
            {{ (c.tags || []).join(" / ") }} · {{ c.kind }}
          </span>
          <div v-if="c.before" style="padding-left: 16px">改前：{{ c.before }}</div>
          <div v-if="c.after" style="padding-left: 16px">改后：{{ c.after }}</div>
        </div>
        <span v-if="data.change_count > 12" class="meta">
          …还有 {{ data.change_count - 12 }} 处（用命令行 nfctl rewrite-audit 看全）
        </span>
      </div>

      <div class="flex flex-col gap-2">
        <span class="meta">五、绒花墨坊该怎么写（规则草案，待你确认）</span>
        <div v-for="c in data.criteria" :key="c.id" class="text-[13px]">
          <b>[{{ c.id }}]</b> {{ c.rule }}
          <div class="meta" style="padding-left: 16px">依据：{{ c.basis }}</div>
        </div>
        <span v-if="!data.criteria" class="meta">
          这次改动还不足以形成规则（同一类改动至少 2 次）。
        </span>
      </div>

      <div v-for="(n, i) in data.notes" :key="'n' + i" class="meta">注：{{ n }}</div>
    </div>

    <UiEmptyState v-else-if="!err" class="mt-3">
      <p style="margin: 0">填“改前 / 改后”两个路径，点“对比”。</p>
      <p style="margin: 8px 0 0">
        它会逐段对齐，告诉你哪几段被删、被改、被加了，并按你的改动归因（删总结句 / 删模糊词 /
        拆句 / 改成对白…），最后只把**出现两次以上**的归因写成写作规则草案 —— 一次改动是偶然。
      </p>
    </UiEmptyState>
  </section>
</template>
