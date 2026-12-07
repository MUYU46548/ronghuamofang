<script setup>
/**
 * 写前问询台（D-387：并进“写作讨论”页，**不新增页签**）
 *
 * ## 决策来源
 *
 * 作者问卷 `0-11-0-收尾拍板-20261206` 的 S1 选 **C. 并进“写作讨论”页**；
 * 验收线原文：**“选定后入口只能有一个：不许在流水线/设置里再放第二个‘写前问询台’入口。”**
 * 所以这个组件只有一个挂载点（DiscussBookPanel 里的一个按钮 + 一个弹层），
 * 别的地方不许再放第二个入口。
 *
 * ## 为什么是弹层而不是第四栏
 *
 * 写作讨论页是三栏（列表 / 会话 / 仪表盘），每栏都已经被占满；15 道题塞进任何一栏
 * 都会把对话挤走 —— 而那正是作者 2026-12-03 骂过的“点完上面又被藏起来”。
 * 弹层不动三栏布局，题面自己滚。
 *
 * ## 数据契约（全部来自既有后端，一行没改）
 *
 * | 端点 | 用途 |
 * |---|---|
 * | `GET /briefing/questionnaire` | 三层 15 题的题面 + 每题验收判据 |
 * | `GET /briefing/spec` | 已答的规格书（没答过 = `exists:false`，不是 404） |
 * | `POST /briefing/spec {spec}` | 保存（备份 + 回读校验在 `utils.briefing.save_spec`） |
 * | `GET /briefing/preview` | 人读正文 + 映射统计 |
 * | `POST /briefing/apply` | 写进 `setting.json`（GUI 双因子，外部 Agent 403） |
 *
 * ## 三条界面纪律
 *
 * 1. **未答就是未答**：不预选任何默认值。后端 `save_spec` 也明确“未答的题不补默认值”。
 * 2. **每题都带验收判据**（`accept`）：作者要知道“我选了这个，怎么算做到了”。
 * 3. **保存 ≠ 定稿**：保存只写 `data/spec/spec.json`；写进设定集是另一个按钮，
 *    而且要 GUI 双因子 —— 这两步不能合成一步。
 */
import { computed, ref, watch } from "vue";
import UiButton from "./components/ui/UiButton.vue";
import UiDialog from "./components/ui/UiDialog.vue";

const props = defineProps({
  api: { type: Function, required: true },
  open: { type: Boolean, default: false },
});
const emit = defineEmits(["update:open", "say", "saved"]);

const loading = ref(false);
const saving = ref(false);
const applying = ref(false);
const err = ref("");
const q = ref(null);            // questionnaire 响应
const spec = ref({ answers: {}, plan: {}, brain: {} });
const exists = ref(false);
const applied = ref(null);      // apply 回执
const tab = ref("q");           // q = 答题 / preview = 看规格书
// 分批（S2，2026-12-07）：题库按题材有 40+ 题，一次糊上去没人答完。
// 后端 `GET /briefing/questionnaire` 已回 page / batch_index / batch_count。
const batchIdx = ref(0);

const questions = computed(() => (q.value && q.value.questions) || []);
const layers = computed(() => (q.value && q.value.layers) || []);
/** 当前批要显示的题（后端切好的）；回退到全部（老后端没 page 字段时）。 */
const page = computed(() => {
  const p = (q.value && q.value.page) || [];
  return p.length ? p : questions.value;
});
const batchCount = computed(() => (q.value && q.value.batch_count) || 1);
const batchIndex = computed(() => (q.value && q.value.batch_index) || 0);
const answeredCount = computed(() => Object.keys(spec.value.answers || {}).length);
const total = computed(() => (q.value && q.value.total) || questions.value.length || 15);
/** 这一批里还差几题没答（决定“下一批”按钮要不要催）。 */
const pageLeft = computed(() => page.value.filter((x) => !ans(x.id)).length);

function byLayerInPage(lid) {
  return page.value.filter((x) => x.layer === lid);
}

/** 一道题的答案对象。**读不到 = 没答**，不造默认值。 */
function ans(qid) {
  return (spec.value.answers || {})[qid] || null;
}
function isPick(qid, oid) {
  const a = ans(qid);
  return !!(a && a.mode === "pick" && a.oid === oid);
}
function isCustom(qid) {
  const a = ans(qid);
  return !!(a && a.mode === "custom");
}
function isVeto(qid) {
  const a = ans(qid);
  return !!(a && a.mode === "veto");
}

function pick(qid, oid) {
  const a = { mode: "pick", oid: Number(oid) };
  setAns(qid, a);
}
function veto(qid) {
  setAns(qid, { mode: "veto" });
}
function customOn(qid) {
  const a = ans(qid);
  const text = (a && a.mode === "custom" && a.text) || "";
  setAns(qid, { mode: "custom", text });
}
function customText(qid, e) {
  const text = String((e && e.target && e.target.value) || "");
  setAns(qid, { mode: "custom", text });
}
function clearAns(qid) {
  const m = { ...(spec.value.answers || {}) };
  delete m[qid];
  spec.value.answers = m;
}
function setAns(qid, a) {
  spec.value.answers = { ...(spec.value.answers || {}), [qid]: a };
}

/** 有答案但有“自己写却空着”的题 → 后端会 400，先在前端说清是哪题。 */
const customBlank = computed(() => {
  const a = spec.value.answers || {};
  return Object.keys(a).filter((k) => a[k] && a[k].mode === "custom"
    && !String(a[k].text || "").trim());
});

async function load(batch) {
  loading.value = true;
  err.value = "";
  // ⚠️ 翻批时**不能**用盘上的 spec 覆盖内存里的 answers（2026-12-07 实测）：
  // 作者在第 1 批答了 3 题、还没点保存就翻到第 2 批 —— 那样会把刚答的抹掉，
  // 而且界面上“已答”徽标会突然全消失。所以：
  //   · 首次打开（batch==null 且还没题面）：以盘上为准（那是上次保存的）；
  //   · 之后翻批：**只更新题面**，answers 继续用内存里的（含未保存的改动）。
  const firstLoad = (batch == null && !q.value);
  try {
    const want = batch == null ? batchIdx.value : batch;
    const [rq, rs] = await Promise.all([
      props.api("/briefing/questionnaire" + (want ? "?batch=" + want : "")),
      props.api("/briefing/spec"),
    ]);
    if (rq.status !== 200 || !rq.data || !rq.data.ok) {
      err.value = "读不到题面（HTTP " + rq.status + "）"
        + (rq.data?.error ? "：" + rq.data.error : "");
    } else {
      q.value = rq.data;
      batchIdx.value = rq.data.batch_index || 0;
    }
    if (firstLoad && rs.status === 200 && rs.data && rs.data.ok) {
      exists.value = !!rs.data.exists;
      const s = rs.data.spec || {};
      // 只取我们认得的字段；后端还存 plan/brain/characters/outline/entities，
      // 那些由讨论页与其它入口写，这里**原样带回去**，不许丢掉。
      spec.value = {
        ...s,
        answers: { ...(s.answers || {}) },
      };
    } else if (!firstLoad) {
      // 翻批：只把“盘上有没有存过”这一件事更新，答案保持内存里的。
      exists.value = exists.value || !!(rs.data && rs.data.exists);
    }
  } catch (e) {
    err.value = "读不到问询台：" + (e?.message || e);
  } finally {
    loading.value = false;
  }
}

async function save() {
  if (customBlank.value.length) {
    err.value = "这几题选了“自己写”但没写内容："
      + customBlank.value.map(qLabel).join("、");
    return;
  }
  saving.value = true;
  err.value = "";
  try {
    const r = await props.api("/briefing/spec", "POST", { spec: spec.value });
    if (r.status !== 200 || !r.data?.ok) {
      err.value = r.data?.error || ("保存失败（HTTP " + r.status + "）");
      return;
    }
    exists.value = true;
    emit("say", r.data.message || "规格书已保存");
    emit("saved");
  } catch (e) {
    err.value = "保存失败：" + (e?.message || e);
  } finally {
    saving.value = false;
  }
}

async function applyToSetting() {
  applying.value = true;
  err.value = "";
  applied.value = null;
  try {
    const r = await props.api("/briefing/apply", "POST", {});
    if (r.status !== 200 || !r.data?.ok) {
      err.value = r.data?.error || ("写进设定集失败（HTTP " + r.status + "）");
      return;
    }
    applied.value = r.data;
    emit("say", r.data.message || "已写进设定集");
    emit("saved");
  } catch (e) {
    err.value = "写进设定集失败：" + (e?.message || e);
  } finally {
    applying.value = false;
  }
}

function qLabel(qid) {
  const hit = questions.value.find((x) => x.id === qid);
  return hit ? hit.q : qid;
}

// 打开时才拉数据：题目与已答内容都可能在别处被改过（比如讨论页并进规格书）
watch(() => props.open, (v) => {
  if (v) {
    tab.value = "q"; applied.value = null; err.value = "";
    batchIdx.value = 0;                    // 每次打开都从第一批开始（别停在上次那批）
    load(0);
  }
});

defineExpose({ load });
</script>

<template>
  <UiDialog :model-value="open" title="写前问询台" width="920px"
            @update:model-value="$emit('update:open', $event)">
    <!-- ⚠️ `data-f` 必须挂在这里，不能挂在 <UiDialog> 上：
         UiDialog 是 `inheritAttrs: false`，挂在组件上的属性会被**静默丢掉**
         （e2e 第一次就踩到：选择器找不到元素，看起来像“弹层没打开”）。 -->
    <div class="bf-wrap" data-f="briefing-dialog">
      <div class="row-wrap bf-head">
        <span class="bf-pill" :class="{ ok: answeredCount > 0 }">
          已答 {{ answeredCount }} / {{ total }}
        </span>
        <!-- 分批导航（S2，2026-12-07）：题库按题材有 40+ 题，一次糊上去没人答完。 -->
        <span v-if="batchCount > 1" class="bf-batch" data-f="briefing-batch">
          第 {{ batchIndex + 1 }} / {{ batchCount }} 批<template
            v-if="pageLeft">（这批还剩 {{ pageLeft }} 题）</template>
        </span>
        <span class="meta">
          这是<b>可选项</b>，不走也能写；但走一遍，AI 少瞎猜。
          答案存在这本书的“故事规格书”里，随时能回来改。
        </span>
        <span style="flex: 1"></span>
        <button class="bf-tab" :class="{ on: tab === 'q' }" @click="tab = 'q'">答题</button>
        <button class="bf-tab" :class="{ on: tab === 'preview' }" @click="tab = 'preview'">看结果</button>
      </div>

      <div v-if="loading" class="bf-empty">读题面…</div>
      <div v-else-if="err && !q" class="bf-empty bad">⚠ {{ err }}</div>

      <div v-else-if="tab === 'q'" class="bf-scroll">
        <section v-for="L in layers" :key="L.id" class="bf-layer">
          <h4 class="bf-layer-title">{{ L.name }}</h4>
          <div class="meta bf-layer-desc">{{ L.desc }}</div>

          <div v-for="item in byLayerInPage(L.id)" :key="item.id" class="bf-q">
            <div class="bf-q-head">
              <b class="bf-q-title">{{ item.q }}</b>
              <span v-if="item.meta" class="meta">{{ item.meta }}</span>
              <span style="flex: 1"></span>
              <span v-if="ans(item.id)" class="bf-badge">已答</span>
              <button v-if="ans(item.id)" class="bf-clear" @click="clearAns(item.id)">清空</button>
            </div>

            <div class="stack bf-opts">
              <label v-for="(o, i) in item.opts" :key="i" class="bf-opt"
                     :class="{ on: isPick(item.id, i) }">
                <input type="radio" :name="item.id" :checked="isPick(item.id, i)"
                       @change="pick(item.id, i)" />
                <span class="bf-opt-t">{{ o.t }}</span>
                <span class="bf-opt-d">{{ o.d }}</span>
              </label>

              <label class="bf-opt" :class="{ on: isCustom(item.id) }">
                <input type="radio" :name="item.id" :checked="isCustom(item.id)"
                       @change="customOn(item.id)" />
                <span class="bf-opt-t">自己写</span>
                <span class="bf-opt-d">上面的选项都不合适</span>
              </label>
              <textarea v-if="isCustom(item.id)" class="bf-textarea" rows="2"
                        :value="(ans(item.id) || {}).text || ''"
                        placeholder="用你自己的话说清这一条"
                        @input="customText(item.id, $event)"></textarea>

              <label class="bf-opt bf-opt-veto" :class="{ on: isVeto(item.id) }">
                <input type="radio" :name="item.id" :checked="isVeto(item.id)"
                       @change="veto(item.id)" />
                <span class="bf-opt-t">这题先留白</span>
                <span class="bf-opt-d">写作时按留白处理，不瞎猜</span>
              </label>
            </div>

            <div class="bf-accept">怎么算做到了：{{ item.accept }}</div>
          </div>
        </section>
      </div>

      <div v-else class="bf-scroll">
        <div v-if="!exists" class="bf-empty">
          还没有规格书。答完题点下面的“保存问卷”就会生成第一版。
        </div>
        <div v-else class="meta">
          已答 {{ answeredCount }} 题。正文可在“结论 / 规格书”卡里看完整版
          （那里是同一个文件，不重复渲染）。
        </div>
      </div>

      <div v-if="err && q" class="bf-err">⚠ {{ err }}</div>
      <div v-if="applied" class="bf-ok">
        已写进设定集：人物 {{ applied.stats?.characters ?? "?" }} ·
        设定 {{ applied.stats?.world ?? "?" }} ·
        伏笔 {{ applied.stats?.fragments ?? "?" }}。
        {{ applied.hint || "" }}
      </div>
    </div>

    <template #footer>
      <span class="meta bf-foot-note">
        保存只写规格书；写进设定集是另一步（会动 setting.json，写前自动备份）。
      </span>
      <!-- 分批导航：上一批 / 下一批。没答完也允许翻（留白是合法状态）。 -->
      <UiButton v-if="batchCount > 1 && batchIndex > 0" data-f="bf-prev"
                :disabled="loading" @click="load(batchIndex - 1)">上一批</UiButton>
      <UiButton v-if="batchCount > 1 && batchIndex < batchCount - 1" data-f="bf-next"
                :disabled="loading" @click="load(batchIndex + 1)">下一批</UiButton>
      <UiButton :disabled="saving || loading" @click="save">
        {{ saving ? "保存中…" : "保存问卷" }}
      </UiButton>
      <UiButton variant="primary" :disabled="applying || !answeredCount"
                :title="answeredCount ? '把规格书写进设定集（阶段 1 会因此直接跳过素材归并）' : '先答几题再写'"
                @click="applyToSetting">
        {{ applying ? "写入中…" : "写进设定集" }}
      </UiButton>
    </template>
  </UiDialog>
</template>

<style>
/* 刻意**不用** `<style scoped>`：与 DiscussBookPanel（`.db-*`）同一套做法 ——
   类名已经用 `bf-` 前缀隔离，不需要 scoped；而根组件里新增 scoped 会撞
   `test_ui_base` 的“只剩 RoleGraph 一家”阈值。 */
.bf-wrap { display: flex; flex-direction: column; gap: 10px; min-height: 0; }
/* 骨架一律用全局工具类（`.row` / `.stack` / `.row-wrap`），不在这里重写等价规则 ——
   `test_ui_unified` 的 E1 会判红。这里只留本组件独有的皮肤。 */
.bf-head { align-items: center; }
.bf-pill {
  font-size: 12px; font-weight: 600; padding: 1px 9px; border-radius: 999px;
  background: var(--accent-soft); color: var(--chip-ink);
}
.bf-pill.ok { background: color-mix(in srgb, var(--ok) 22%, transparent); color: var(--ink-ok); }
.bf-batch {
  font-size: 12px; font-weight: 600; padding: 1px 9px; border-radius: 999px;
  border: 1px solid var(--border); color: var(--ink);
}
.bf-tab {
  font: inherit; font-size: 13px; padding: 2px 10px; border-radius: var(--r-sm);
  border: 1px solid var(--border); background: var(--field); color: var(--muted); cursor: pointer;
}
.bf-tab.on { color: var(--ink); border-color: var(--accent); background: var(--field-on); }
.bf-scroll {
  max-height: min(58vh, 520px); overflow: auto; padding-right: 4px;
  display: flex; flex-direction: column; gap: 14px;
}
.bf-scroll::-webkit-scrollbar { width: 8px; }
.bf-scroll::-webkit-scrollbar-thumb {
  background: color-mix(in srgb, var(--muted) 40%, transparent); border-radius: 4px;
}
.bf-layer-title { margin: 0; font-size: var(--fs-ui); }
.bf-layer-desc { margin: 2px 0 8px; }
.bf-q {
  border: 1px solid var(--border); border-radius: var(--r-md);
  padding: 8px 10px; margin-bottom: 8px; background: var(--field-dim);
}
.bf-q-head { display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; margin-bottom: 6px; }
.bf-q-title { font-size: var(--fs-ui); }
.bf-badge {
  font-size: 12px; padding: 0 7px; border-radius: 999px;
  background: color-mix(in srgb, var(--ok) 20%, transparent); color: var(--ink-ok);
}
.bf-clear {
  font: inherit; font-size: 12px; padding: 0 6px; border: 1px solid var(--border);
  border-radius: var(--r-sm); background: transparent; color: var(--muted); cursor: pointer;
}
.bf-clear:hover { color: var(--bad); border-color: var(--bad); }
.bf-opts { gap: 4px; }
.bf-opt {
  display: grid; grid-template-columns: 16px minmax(0, auto) minmax(0, 1fr);
  align-items: baseline; gap: 8px;
  padding: 5px 8px; border-radius: var(--r-sm); cursor: pointer;
  border: 1px solid transparent;
}
.bf-opt:hover { background: var(--field-hover); }
.bf-opt.on { border-color: var(--accent); background: var(--field-on); }
.bf-opt input { margin: 0; accent-color: var(--accent); }
.bf-opt-t { font-size: var(--fs-ui); color: var(--ink); }
.bf-opt-d { font-size: 12px; color: var(--muted); }
.bf-opt-veto .bf-opt-t { color: var(--muted); }
.bf-textarea {
  width: 100%; font: inherit; font-size: var(--fs-ui); padding: 5px 8px;
  border: 1px solid var(--border); border-radius: var(--r-sm);
  background: var(--field); color: var(--ink); resize: vertical;
}
.bf-accept {
  margin-top: 6px; font-size: 12px; line-height: 1.6;
  color: var(--muted); border-left: 2px solid var(--border); padding-left: 8px;
}
.bf-empty { padding: 18px 0; color: var(--muted); text-align: center; }
.bf-empty.bad { color: var(--bad); }
.bf-err { color: var(--bad); font-size: var(--fs-ui); }
.bf-ok { color: var(--ink-ok); font-size: var(--fs-ui); }
.bf-foot-note { margin-right: auto; max-width: 46%; line-height: 1.5; }
</style>
