<script setup>
/**
 * 提炼整理（2026-12-05）—— 盘点 → 候选 → 导出 → 审核清单。
 *
 * 作者问卷 Q6=C：独立页签，名字叫“提炼整理”；语义是**全书完成之后**才做
 * （中间态不稳定，整理出来下次改稿就废了）。
 *
 * 三条口径与 CLI 同一份实现（/vault/plan、/vault/candidates、/vault/export、/vault/review），
 * 这里只负责把结果摆出来，不在界面里做第二套判断。
 *
 * 为什么没有 <style scoped>：项目判据 test_ui_base 规定根组件最多一个 scoped 块，
 * 新组件一律用工具类 + 主题变量（硬编码色值在暗色主题下会看不清）。
 */
import { ref } from "vue";
import UiButton from "./components/ui/UiButton.vue";

const props = defineProps({
  apiBase: { type: String, default: "" },
  say: { type: Function, default: () => {} },
});

const dir = ref("");
const busy = ref(false);
const plan = ref(null);
const cands = ref(null);
const lastExport = ref("");
const review = ref(null);
// 审核清单在**导出目录**里，不在源目录；拿错目录会一直读不到（2026-12-05 实测）。
const exportDir = ref("");
const batchSize = ref(10);
const confirmBatch = ref(null);

async function call(path, method = "GET", body = null) {
  // 与全站一致：可用 window.__NF_API_BASE__ 覆盖（e2e / 非默认端口）。
  const base = props.apiBase || (typeof window !== "undefined" && window.__NF_API_BASE__) || "";
  const r = await fetch(base + path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  let data = {};
  try { data = await r.json(); } catch { /* 空回执 */ }
  return { status: r.status, data };
}

function srcDir() {
  return (dir.value || "").trim();
}

async function runPlan() {
  const d = srcDir();
  if (!d) { props.say("先填一个目录：你的 Obsidian 库，或任意 Markdown 目录"); return; }
  busy.value = true;
  try {
    const r = await call("/vault/plan?dir=" + encodeURIComponent(d));
    if (r.status !== 200) { props.say(r.data.error || ("盘点失败：HTTP " + r.status)); return; }
    plan.value = r.data.plan || null;
    props.say("盘点完成（只读，没有改任何文件）");
  } finally { busy.value = false; }
}

async function runCandidates() {
  const d = srcDir();
  if (!d) { props.say("先填一个目录"); return; }
  busy.value = true;
  try {
    const r = await call("/vault/candidates", "POST", { dir: d, limit: 40 });
    if (r.status !== 200) { props.say(r.data.error || ("预览失败：HTTP " + r.status)); return; }
    cands.value = r.data.result || null;
    props.say("预览 " + ((cands.value?.candidates || []).length) + " 条候选（还没写文件）");
  } finally { busy.value = false; }
}

async function runExport(write) {
  const d = srcDir();
  if (!d) { props.say("先填一个目录"); return; }
  busy.value = true;
  try {
    const r = await call("/vault/export", "POST",
                         { dir: d, write: !!write, batch_size: Number(batchSize.value) || 0 });
    if (r.status === 403) { props.say(r.data.error || "只能在桌面端里做"); return; }
    if (r.status !== 200) { props.say(r.data.error || ("导出失败：HTTP " + r.status)); return; }
    if (write) {
      // 清单在导出目录里；把后端回报的目标目录记下来，后面读清单用它。
      exportDir.value = (r.data.target && r.data.target.dir) || "";
    }
    lastExport.value = write
      ? "已写 " + (r.data.written || []).length + " 个候选文件（每批 " + batchSize.value + " 条）"
      : "预览：将写 " + (r.data.written || []).length + " 个（未写入）";
    props.say(lastExport.value);
    if (write && exportDir.value) await runReview();
  } finally { busy.value = false; }
}

/** 读审核清单：待审 / 已通过 / 已驳回。 */
async function runReview() {
  busy.value = true;
  try {
    if (!exportDir.value) {
      // 还没在页面里导出过：先问后端“现在会写到哪”，别拿源目录去读。
      const t = await call("/vault/target");
      if (t.status === 200 && t.data.target && t.data.target.dir) {
        exportDir.value = t.data.target.dir;
      }
    }
    const d = (exportDir.value || "").trim();
    if (!d) {
      props.say("还没配导出目录：去设置里填 Obsidian 库路径，或改用兼容 Markdown 模式");
      return;
    }
    const r = await call("/vault/review?dir=" + encodeURIComponent(d));
    if (r.status !== 200) { props.say(r.data.error || ("读清单失败：HTTP " + r.status)); return; }
    review.value = r.data.summary || null;
  } finally { busy.value = false; }
}

/** 改一条状态（通过 / 驳回）。写清单 = 裁决，只有桌面端能点。 */
async function setStatus(item, status) {
  const d = (exportDir.value || "").trim();
  if (!d) { props.say("还没导出过：先点“导出（会写文件）”"); return; }
  busy.value = true;
  try {
    const r = await call("/vault/review", "POST",
                         { dir: d, name: item.source || item.name, status });
    if (r.status === 403) { props.say(r.data.error || "只能在桌面端里做"); return; }
    if (r.status !== 200) { props.say(r.data.error || ("改状态失败：HTTP " + r.status)); return; }
    props.say("已标记：" + item.name + " → " + status);
    await runReview();
  } finally { busy.value = false; }
}

/** 整批：先问一句再改（问卷 Q3=B），只动“待审”的。 */
function askBatch(status) {
  const pend = (review.value?.items || []).filter((x) => (x.status || "待审") === "待审");
  if (!pend.length) { props.say("没有待审的条目"); return; }
  confirmBatch.value = {
    status, count: pend.length,
    names: pend.map((x) => x.source || x.name),
  };
}

async function doBatch() {
  const c = confirmBatch.value;
  confirmBatch.value = null;
  if (!c) return;
  const d = (exportDir.value || "").trim();
  if (!d) { props.say("还没导出过：先点“导出（会写文件）”"); return; }
  busy.value = true;
  try {
    const r = await call("/vault/review", "POST",
                         { dir: d, names: c.names, status: c.status });
    if (r.status === 403) { props.say(r.data.error || "只能在桌面端里做"); return; }
    if (r.status !== 200) { props.say(r.data.error || ("整批失败：HTTP " + r.status)); return; }
    props.say("整批" + c.status + "：" + (r.data.changed || 0) + " 条");
    await runReview();
  } finally { busy.value = false; }
}
</script>

<template>
  <section class="card span-12 flex flex-col gap-[10px]">
    <div class="card-head">
      <h3>提炼整理</h3>
      <span class="meta">只读盘点 → 候选 → 落到沙盒/导出目录；不碰你的库本体</span>
    </div>

    <div class="flex items-center gap-2 flex-wrap">
      <input v-model="dir" type="text"
             class="h-[30px] px-[10px] border border-solid border-[var(--border)] rounded-[var(--r-sm)] bg-[var(--field)] text-[color:var(--ink)] text-[length:var(--fs-ui)] grow basis-[320px] min-w-[220px]"
             placeholder="你的 Obsidian 库目录，或任意 Markdown 目录（例：我的文档\笔记）" />
      <UiButton :disabled="busy" @click="runPlan">盘点</UiButton>
      <UiButton :disabled="busy" @click="runCandidates">预览候选</UiButton>
      <UiButton :disabled="busy" @click="runExport(false)">导出预览</UiButton>
      <UiButton variant="primary" :disabled="busy" @click="runExport(true)">导出（会写文件）</UiButton>
      <span class="meta flex items-center gap-1">
        每批
        <input v-model.number="batchSize" type="number" min="0" max="100"
               class="h-[28px] w-[64px] px-2 border border-solid border-[var(--border)] rounded-[var(--r-sm)] bg-[var(--field)] text-[color:var(--ink)]" />
        条
      </span>
      <UiButton :disabled="busy" @click="runReview">读审核清单</UiButton>
    </div>

    <div v-if="plan" class="flex gap-4 flex-wrap">
      <div class="flex items-baseline gap-1 min-w-[64px]">
        <b class="text-[18px]">{{ plan.total_md }}</b><span class="text-[12px] text-[color:var(--muted)]">个 .md</span>
      </div>
      <div class="flex items-baseline gap-1 min-w-[64px]">
        <b class="text-[18px]">{{ plan.docs }}</b><span class="text-[12px] text-[color:var(--muted)]">算资料</span>
      </div>
      <div class="flex items-baseline gap-1 min-w-[64px]">
        <b class="text-[18px]">{{ plan.meta }}</b><span class="text-[12px] text-[color:var(--muted)]">元文件</span>
      </div>
      <div class="flex items-baseline gap-1 min-w-[64px]">
        <b class="text-[18px]">{{ (plan.duplicates || []).length }}</b><span class="text-[12px] text-[color:var(--muted)]">组重复</span>
      </div>
      <div class="flex items-baseline gap-1 min-w-[64px]">
        <b class="text-[18px]">{{ (plan.conflicts || []).length }}</b><span class="text-[12px] text-[color:var(--muted)]">组同名冲突</span>
      </div>
    </div>

    <div v-if="(plan?.conflicts || []).length" class="text-[13px]">
      <div class="meta">同名但内容不同（不替你裁决，自己看）：</div>
      <ul class="mt-1.5 pl-4 leading-[1.8]">
        <li v-for="c in plan.conflicts.slice(0, 6)" :key="c.name">
          <b>{{ c.name }}</b> ——
          <span v-for="(f, i) in c.files" :key="f.path">
            {{ i ? " / " : "" }}{{ f.path }}（{{ f.chars }} 字）
          </span>
        </li>
      </ul>
    </div>

    <div v-if="cands" class="text-[13px]">
      <div class="meta">
        候选 {{ (cands.candidates || []).length }} 条（按路径/标题关键词分类，可能不准）
      </div>
      <ul class="mt-1.5 pl-4 leading-[1.8]">
        <li v-for="c in (cands.candidates || []).slice(0, 10)" :key="c.cat + c.name">
          <span class="inline-block px-1.5 rounded-full text-[12px] bg-[var(--accent-soft)] text-[color:var(--ink-accent)]">{{ c.cat }}</span>
          {{ c.name }}
          <span class="meta">← {{ c.source }}</span>
        </li>
      </ul>
    </div>

    <div v-if="lastExport" class="meta text-[color:var(--ok)]">{{ lastExport }}</div>

    <div v-if="review" class="text-[13px]">
      <div class="meta">
        审核清单：共 {{ review.total }} 条 ·
        待审 {{ review.by_status?.["待审"] || 0 }} /
        已通过 {{ review.by_status?.["已通过"] || 0 }} /
        已驳回 {{ review.by_status?.["已驳回"] || 0 }}
      </div>
      <div class="flex items-center gap-2 flex-wrap mt-1.5">
        <UiButton :disabled="busy" @click="askBatch('已通过')">整批通过</UiButton>
        <UiButton :disabled="busy" @click="askBatch('已驳回')">整批驳回</UiButton>
        <span v-if="confirmBatch" class="meta">
          确定把 {{ confirmBatch.count }} 条待审全部标成“{{ confirmBatch.status }}”？
        </span>
        <UiButton v-if="confirmBatch" variant="primary" :disabled="busy" @click="doBatch">确认</UiButton>
        <UiButton v-if="confirmBatch" :disabled="busy" @click="confirmBatch = null">取消</UiButton>
      </div>
      <ul class="mt-1.5 pl-4 leading-[1.8]">
        <li v-for="it in (review.items || []).slice(0, 20)" :key="(it.id || it.name) + '|' + it.source"
            class="flex items-center gap-2 flex-wrap">
          <span class="inline-block px-1.5 rounded-full text-[12px] bg-[var(--accent-soft)] text-[color:var(--ink-accent)]">{{ it.status }}</span>
          {{ it.name }}
          <span class="meta">← {{ it.source }}</span>
          <UiButton v-if="it.status !== '已通过'" :disabled="busy" @click="setStatus(it, '已通过')">通过</UiButton>
          <UiButton v-if="it.status !== '已驳回'" :disabled="busy" @click="setStatus(it, '已驳回')">驳回</UiButton>
        </li>
      </ul>
    </div>
  </section>
</template>
