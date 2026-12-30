<script setup>
/**
 * 写前裁定卡 + 事实记录（2026-12-30 · P0-1 第二刀：界面录入）
 *
 * 挂在“写作讨论”页头部动作区的一个“写前裁定”按钮 + 一个弹层（`UiDialog`），
 * 不新增顶层页签、不另放第二个入口（与写前问询台 / 批评记录 / 问答同一族）。
 *
 * 数据全部来自 `/canon/ledger`（后端在 `utils/fact_ledger.py` / `nf_api_domains/canon_ledger.py`）：
 *   - GET  `/canon/ledger?chapter=N`：事实记录 + 第 N 章裁定卡 + 写前检查结果；
 *   - POST `/canon/ledger`：保存事实记录（`facts` / `cognition`）；
 *   - POST `/canon/card`：保存本章裁定卡（`time_anchor` 必填）。
 *
 * 判据只有一份：`fact_ledger.check()` —— 面板不另算冲突，只把 `check` 的
 * issues/warnings 摊出来。保存只走后端，不在界面里写文件。
 *
 * 界面纪律（S-10 / S-11）：
 *   - 只用 `Ui*` 基座 + 全局工具类（.row-wrap / .meta）+ 主题变量；
 *   - 不写 `<style scoped>`、不写死 hex；类名 `pw-` 前缀；字号只用 12/13/14/15 档；
 *   - 读不出 / 空 / 保存失败 / 校验被拒都有文案（不冒充保存成功）。
 */
import { computed, ref, watch } from "vue";
import UiButton from "./components/ui/UiButton.vue";
import UiDialog from "./components/ui/UiDialog.vue";

const props = defineProps({
  api: { type: Function, required: true },
  open: { type: Boolean, default: false },
});
const emit = defineEmits(["update:open"]);

const loading = ref(false);
const saving = ref(false);
const err = ref("");
const note = ref("");
const active = ref(false);
const chapters = ref(0);
const chapter = ref(1);
const facts = ref([]);
const cognition = ref([]);
const cardExists = ref(false);
const inherited = ref([]);
const cardWarnings = ref([]);
const check = ref({ active: false, ok: true, issues: [], warnings: [] });
const cardForm = ref(emptyCard());
const anchors = ref([]);
const anchorsCheck = ref({ active: false, ok: true, issues: [], warnings: [] });
const anchorsWarnings = ref([]);
const anchorsErr = ref("");

const inheritHint = computed(() => (inherited.value.length
  ? "继承上一章：" + inherited.value.join("、")
  : ""));

const STATES = [
  { k: "settled", t: "已裁" },
  { k: "open", t: "待裁" },
  { k: "superseded", t: "已被取代" },
  { k: "rejected", t: "已作废" },
];

function emptyCard() {
  return {
    time_anchor: "", location: "", present: "", knowledge: "", props: "",
    key_values: [], goals: "", locked_quotes: "", inherit: false,
  };
}
function lines(s) {
  return String(s || "").split("\n").map((x) => x.trim()).filter(Boolean);
}
function dictToLines(obj) {
  if (!obj || typeof obj !== "object" || Array.isArray(obj)) return "";
  return Object.keys(obj).map((k) => {
    const vals = Array.isArray(obj[k]) ? obj[k] : (obj[k] ? [obj[k]] : []);
    return String(k) + "：" + vals.map((x) => String(x).trim()).filter(Boolean).join("；");
  }).join("\n");
}
function linesToDict(s) {
  const out = {};
  for (const line of String(s || "").split("\n")) {
    const t = line.trim();
    if (!t) continue;
    const i = t.search(/[：:]/);
    if (i <= 0) continue;
    const k = t.slice(0, i).trim();
    const vals = t.slice(i + 1).split(/[；;]/).map((x) => x.trim()).filter(Boolean);
    if (!k || !vals.length) continue;
    out[k] = (out[k] || []).concat(vals);
  }
  return out;
}
function normFact(f) {
  f = f && typeof f === "object" ? f : {};
  return {
    subject: String(f.subject || ""), attribute: String(f.attribute || ""),
    value: String(f.value == null ? "" : f.value),
    source: String(f.source || ""), state: String(f.state || "open"),
  };
}
function normCog(c) {
  c = c && typeof c === "object" ? c : {};
  return {
    subject: String(c.subject || ""), attribute: String(c.attribute || ""),
    value: String(c.value == null ? "" : c.value), who: String(c.who || ""),
    source: String(c.source || ""),
  };
}
function normKv(k) {
  k = k && typeof k === "object" ? k : {};
  return {
    subject: String(k.subject || ""), attribute: String(k.attribute || ""),
    value: String(k.value == null ? "" : k.value),
  };
}
function fill(d) {
  active.value = !!d.active;
  chapters.value = Number(d.chapters || 0);
  const led = d.ledger || {};
  facts.value = (led.facts || []).map(normFact);
  cognition.value = (led.cognition || []).map(normCog);
  const c = d.card || {};
  cardExists.value = !!c.exists;
  inherited.value = c.inherited || [];
  cardWarnings.value = c.warnings || [];
  const raw = c.data || {};
  cardForm.value = {
    time_anchor: String(raw.time_anchor || ""),
    location: String(raw.location || ""),
    present: Array.isArray(raw.present) ? raw.present.join("\n") : "",
    knowledge: dictToLines(raw.knowledge),
    props: dictToLines(raw.props),
    key_values: Array.isArray(raw.key_values) ? raw.key_values.map(normKv) : [],
    goals: Array.isArray(raw.goals) ? raw.goals.join("\n") : "",
    locked_quotes: Array.isArray(raw.locked_quotes) ? raw.locked_quotes.join("\n") : "",
    inherit: !!raw.inherit,
  };
  check.value = d.check || { active: false, ok: true, issues: [], warnings: [] };
}

function normAnchor(a) {
  a = a && typeof a === "object" ? a : {};
  return {
    id: String(a.id || ""),
    text: String(a.text || a.quote || ""),
    kind: String(a.kind || "must_not_exist"),
    scope: String(a.scope || "book"),
    chapter: a.chapter == null ? "" : String(a.chapter),
    note: String(a.note || ""),
  };
}
function fillAnchors(d) {
  anchorsCheck.value = (d && d.check) || { active: false, ok: true, issues: [], warnings: [] };
  anchorsWarnings.value = (d && d.warnings) || [];
  anchors.value = ((d && d.anchors) || []).filter((a) => a && typeof a === "object").map(normAnchor);
}
async function loadAnchors() {
  anchorsErr.value = "";
  try {
    const r = await props.api("/canon/anchors", "GET");
    const d = (r && r.data) || {};
    if (!r || r.status !== 200 || d.ok === false) {
      throw new Error(d.error || ("HTTP " + ((r && r.status) || "?")));
    }
    fillAnchors(d);
  } catch (e) {
    anchorsErr.value = "读不到回归锚：" + String(e.message || e).slice(0, 160);
  }
}
function addAnchor() {
  anchors.value.push({ id: "", text: "", kind: "must_not_exist",
    scope: "book", chapter: "", note: "" });
}
async function saveAnchors() {
  if (saving.value) return;
  saving.value = true;
  err.value = "";
  note.value = "";
  anchorsErr.value = "";
  try {
    const payload = anchors.value.map((a) => ({
      id: String(a.id || "").trim(),
      text: String(a.text || "").trim(),
      kind: String(a.kind || "must_not_exist"),
      scope: String(a.scope || "book"),
      chapter: a.scope === "chapter"
        ? (String(a.chapter || "").trim() === "" ? null : Number(a.chapter))
        : null,
      note: String(a.note || "").trim(),
    }));
    const r = await props.api("/canon/anchors", "POST", { anchors: payload });
    const d = (r && r.data) || {};
    if (!r || r.status !== 200 || d.ok === false) {
      throw new Error(d.error || ("HTTP " + ((r && r.status) || "?")));
    }
    fillAnchors(d);
    note.value = d.message || "已保存回归锚";
  } catch (e) {
    anchorsErr.value = "没保存回归锚：" + String(e.message || e).slice(0, 160);
  } finally {
    saving.value = false;
  }
}

async function load(quiet = false) {
  if (loading.value) return;
  loading.value = true;
  err.value = "";
  if (!quiet) note.value = "";
  const anchorsPromise = loadAnchors();
  try {
    const n = Math.max(1, Number(chapter.value) || 1);
    chapter.value = n;
    const r = await props.api("/canon/ledger?chapter=" + n, "GET");
    const d = (r && r.data) || {};
    if (!r || r.status !== 200 || d.ok === false) {
      throw new Error(d.error || ("HTTP " + ((r && r.status) || "?")));
    }
    fill(d);
  } catch (e) {
    err.value = "读不到写前记录：" + String(e.message || e).slice(0, 160);
  } finally {
    await anchorsPromise;
    loading.value = false;
  }
}

function changeChapter() {
  chapter.value = Math.max(1, Number(chapter.value) || 1);
  load();
}

function addFact() {
  facts.value.push({ subject: "", attribute: "", value: "", source: "", state: "open" });
}
function addCog() {
  cognition.value.push({ subject: "", attribute: "", value: "", who: "", source: "" });
}
function addKv() {
  cardForm.value.key_values.push({ subject: "", attribute: "", value: "" });
}

async function saveLedger() {
  if (saving.value) return;
  saving.value = true;
  err.value = "";
  note.value = "";
  try {
    const r = await props.api("/canon/ledger", "POST", {
      chapter: Math.max(1, Number(chapter.value) || 1),
      facts: facts.value.map((f) => ({ ...f })),
      cognition: cognition.value.map((c) => ({ ...c })),
    });
    const d = (r && r.data) || {};
    if (!r || r.status !== 200 || d.ok === false) {
      throw new Error(d.error || ("HTTP " + ((r && r.status) || "?")));
    }
    fill(d);
    note.value = d.message || "已保存事实记录";
  } catch (e) {
    err.value = "没保存事实记录：" + String(e.message || e).slice(0, 160);
  } finally {
    saving.value = false;
  }
}

async function saveCard() {
  if (saving.value) return;
  const n = Math.max(1, Number(chapter.value) || 1);
  const anchor = String(cardForm.value.time_anchor || "").trim();
  if (!anchor) {
    err.value = "第 " + n + " 章的时间锚不能空（每章都要写自己的时间）";
    return;
  }
  saving.value = true;
  err.value = "";
  note.value = "";
  try {
    const r = await props.api("/canon/card", "POST", {
      chapter: n,
      time_anchor: anchor,
      location: String(cardForm.value.location || "").trim(),
      present: lines(cardForm.value.present),
      knowledge: linesToDict(cardForm.value.knowledge),
      props: linesToDict(cardForm.value.props),
      key_values: cardForm.value.key_values.map((k) => ({
        subject: String(k.subject || "").trim(),
        attribute: String(k.attribute || "").trim(),
        value: String(k.value == null ? "" : k.value).trim(),
      })),
      goals: lines(cardForm.value.goals),
      locked_quotes: lines(cardForm.value.locked_quotes),
      inherit: !!cardForm.value.inherit,
    });
    const d = (r && r.data) || {};
    if (!r || r.status !== 200 || d.ok === false) {
      throw new Error(d.error || ("HTTP " + ((r && r.status) || "?")));
    }
    fill(d);
    note.value = d.message || "已保存本章裁定卡";
  } catch (e) {
    err.value = "没保存本章裁定卡：" + String(e.message || e).slice(0, 160);
  } finally {
    saving.value = false;
  }
}

watch(() => props.open, (v) => {
  if (v) load();
});

defineExpose({ load });
</script>

<template>
  <UiDialog :model-value="open" title="写前裁定卡与事实记录" width="1040px"
            @update:model-value="$emit('update:open', $event)">
    <div class="pw-wrap" data-f="pw-dialog">
      <div class="row-wrap pw-head">
        <span class="pw-pill" :class="{ ok: active && check.ok, warn: active && !check.ok }"
              data-f="pw-status">
          {{ !active ? "未启用" : (check.ok ? "已启用 · 通过" : "已启用 · 未通过") }}
        </span>
        <span class="meta pw-note">
          写前先读事实记录，再读本章裁定卡；同一属性两个值、缺时间锚等会挡住下一章开写，
          这里会先摊出来让你裁。
        </span>
        <span style="flex: 1"></span>
        <UiButton :disabled="loading" data-f="pw-reload" @click="load(false)">重新读取</UiButton>
      </div>
      <div v-if="err" class="pw-err" data-f="pw-err">⚠ {{ err }}</div>
      <div v-else-if="note" class="pw-ok" data-f="pw-ok">✓ {{ note }}</div>

      <div v-if="loading" class="pw-empty">读写前记录…</div>
      <div v-else class="pw-scroll">
        <div class="pw-sec" data-f="pw-check">
          <div class="row-wrap pw-sec-head">
            <b>写前检查 · 第 {{ chapter }} 章</b>
            <span class="meta" v-if="chapters">全书配置 {{ chapters }} 章</span>
            <span style="flex: 1"></span>
            <span v-if="inheritHint" class="meta">{{ inheritHint }}</span>
          </div>
          <div v-if="!check.active" class="meta pw-empty-line">
            还没启用：事实记录和本章裁定卡都还没有。填好并保存后，写前检查才会生效。
          </div>
          <ul v-else-if="check.ok" class="pw-check-list">
            <li class="pw-good">通过：没有冲突，第 {{ chapter }} 章时间锚在。</li>
          </ul>
          <ul v-else class="pw-check-list">
            <li v-for="(it, i) in check.issues" :key="'i' + i" class="pw-bad">
              ⚠ {{ it.detail || it.code || "未通过项" }}
            </li>
          </ul>
          <ul v-if="check.warnings && check.warnings.length" class="pw-check-list">
            <li v-for="(w, i) in check.warnings" :key="'w' + i" class="meta">提示：{{ w }}</li>
          </ul>
          <ul v-if="cardWarnings && cardWarnings.length" class="pw-check-list">
            <li v-for="(w, i) in cardWarnings" :key="'cw' + i" class="meta">裁定卡：{{ w }}</li>
          </ul>
        </div>

        <div class="pw-sec" data-f="pw-anchors">
          <div class="row-wrap pw-sec-head">
            <b>回归锚</b>
            <span class="pw-pill" data-f="pw-anchor-status"
                  :class="{ ok: anchorsCheck.active && anchorsCheck.ok, warn: anchorsCheck.active && !anchorsCheck.ok }">
              {{ !anchorsCheck.active ? "未启用" : (anchorsCheck.ok ? "已启用 · 通过" : "已启用 · 未通过") }}
            </span>
            <span class="meta">整本书或指定章：已修掉、不许再出现的句子选“不许出现”，必须保留的选“必须出现”。</span>
            <span style="flex: 1"></span>
            <UiButton :disabled="saving" data-f="pw-add-anchor" @click="addAnchor">＋ 回归锚</UiButton>
            <UiButton variant="primary" :disabled="saving" data-f="pw-save-anchors"
                      @click="saveAnchors">保存回归锚</UiButton>
          </div>
          <div v-if="anchorsErr" class="pw-err" data-f="pw-anchor-err">⚠ {{ anchorsErr }}</div>
          <ul v-if="anchorsCheck.active && anchorsCheck.ok" class="pw-check-list">
            <li class="pw-good" data-f="pw-anchor-pass">通过：回归锚与作者原句锁定都满足（锚 {{ anchorsCheck.anchors || 0 }} 条）。</li>
          </ul>
          <ul v-else-if="anchorsCheck.active" class="pw-check-list" data-f="pw-anchor-issues">
            <li v-for="(it, i) in (anchorsCheck.issues || [])" :key="'ai' + i" class="pw-bad">
              ⚠ {{ it.detail || it.code || "回归锚未通过项" }}
            </li>
          </ul>
          <ul v-if="anchorsCheck.warnings && anchorsCheck.warnings.length" class="pw-check-list">
            <li v-for="(w, i) in anchorsCheck.warnings" :key="'aw' + i" class="meta">回归锚提示：{{ w }}</li>
          </ul>
          <div v-if="!anchors.length" class="meta pw-empty-line" data-f="pw-anchor-empty">
            还没有回归锚条目 —— 点“＋ 回归锚”写第一条。没保存前不算启用，不会当作通过。
          </div>
          <div v-for="(a, i) in anchors" :key="'a' + i"
               class="row-wrap items-center" data-f="pw-anchor-row">
            <input class="pw-input pw-w-l" v-model="a.text" data-f="pw-anchor-text"
                   placeholder="要守的原句（整句）" />
            <select class="pw-select pw-w-s" v-model="a.kind" data-f="pw-anchor-kind"
                    title="这条锚是必须出现还是不许出现">
              <option value="must_not_exist">不许出现</option>
              <option value="must_exist">必须出现</option>
            </select>
            <select class="pw-select pw-w-s" v-model="a.scope" data-f="pw-anchor-scope"
                    title="作用域：全书或指定章">
              <option value="book">全书</option>
              <option value="chapter">指定章</option>
            </select>
            <input v-if="a.scope === 'chapter'" class="pw-input pw-w-xs" type="number"
                   min="1" v-model="a.chapter" data-f="pw-anchor-chapter" placeholder="章号" />
            <input class="pw-input pw-w-m" v-model="a.note" data-f="pw-anchor-note"
                   placeholder="备注（可选）" />
            <UiButton variant="danger-ghost" :disabled="saving"
                      @click="anchors.splice(i, 1)">删</UiButton>
          </div>
          <ul v-if="anchorsWarnings && anchorsWarnings.length" class="pw-check-list">
            <li v-for="(w, i) in anchorsWarnings" :key="'awn' + i" class="meta">回归锚读入：{{ w }}</li>
          </ul>
        </div>

        <div class="pw-sec" data-f="pw-facts">
          <div class="row-wrap pw-sec-head">
            <b>事实记录（整本书）</b>
            <span class="meta">同一 (主体, 属性) 有 ≥2 个不同值且未裁，会挡住开写。</span>
            <span style="flex: 1"></span>
            <UiButton :disabled="saving" data-f="pw-add-fact" @click="addFact">＋ 事实</UiButton>
            <UiButton :disabled="saving" data-f="pw-add-cog" @click="addCog">＋ 人物认知</UiButton>
            <UiButton variant="primary" :disabled="saving" data-f="pw-save-ledger"
                      @click="saveLedger">保存事实记录</UiButton>
          </div>
          <div v-if="!facts.length" class="meta pw-empty-line">还没有事实 —— 点“＋ 事实”写第一条。</div>
          <div v-for="(f, i) in facts" :key="'f' + i" class="row-wrap items-center" data-f="pw-fact-row">
            <input class="pw-input pw-w-s" v-model="f.subject" data-f="pw-fact-subject"
                   placeholder="主体（谁 / 什么）" />
            <input class="pw-input pw-w-m" v-model="f.attribute" data-f="pw-fact-attribute"
                   placeholder="属性（如 枪长 / 称谓）" />
            <input class="pw-input pw-w-l" v-model="f.value" data-f="pw-fact-value"
                   placeholder="值" />
            <input class="pw-input pw-w-m" v-model="f.source" data-f="pw-fact-source"
                   placeholder="来源（如 正文第3章）" />
            <select class="pw-select pw-w-s" v-model="f.state" data-f="pw-fact-state"
                    title="状态">
              <option v-for="s in STATES" :key="s.k" :value="s.k">{{ s.t }}</option>
            </select>
            <UiButton variant="danger-ghost" :disabled="saving" @click="facts.splice(i, 1)">删</UiButton>
          </div>
          <div class="pw-sub-title">人物认知 / 话术（人物可以记错或说谎，不参与冲突）</div>
          <div v-if="!cognition.length" class="meta pw-empty-line">还没记人物认知 —— 点“＋ 人物认知”。</div>
          <div v-for="(c, i) in cognition" :key="'c' + i" class="row-wrap items-center" data-f="pw-cog-row">
            <input class="pw-input pw-w-s" v-model="c.subject" data-f="pw-cog-subject"
                   placeholder="主体" />
            <input class="pw-input pw-w-m" v-model="c.attribute" data-f="pw-cog-attribute"
                   placeholder="属性" />
            <input class="pw-input pw-w-l" v-model="c.value" data-f="pw-cog-value"
                   placeholder="人物以为的值" />
            <input class="pw-input pw-w-s" v-model="c.who" data-f="pw-cog-who"
                   placeholder="谁知道 / 谁说" />
            <input class="pw-input pw-w-m" v-model="c.source" data-f="pw-cog-source"
                   placeholder="来源" />
            <UiButton variant="danger-ghost" :disabled="saving" @click="cognition.splice(i, 1)">删</UiButton>
          </div>
        </div>

        <div class="pw-sec" data-f="pw-card">
          <div class="row-wrap pw-sec-head">
            <b>本章裁定卡</b>
            <label class="pw-inline-label">第
              <input class="pw-input pw-w-xs" type="number" min="1" v-model.number="chapter"
                     data-f="pw-chapter" @change="changeChapter" />
              章
            </label>
            <span class="meta">时间锚必填；勾“继承上一章”后，空着的地点 / 在场 / 知情 / 道具 / 数值 / 目标会沿用上一章。</span>
            <span style="flex: 1"></span>
            <UiButton variant="primary" :disabled="saving" data-f="pw-save-card"
                      @click="saveCard">保存本章裁定卡</UiButton>
          </div>
          <div v-if="!cardExists" class="meta pw-empty-line" data-f="pw-card-empty">
            第 {{ chapter }} 章还没有裁定卡 —— 填好时间锚后点“保存本章裁定卡”就会建出来。
          </div>
          <div class="pw-grid2">
            <label class="pw-field">
              <span>时间锚（必填）</span>
              <input class="pw-input" v-model="cardForm.time_anchor" data-f="pw-time-anchor"
                     placeholder="如 2025-11 或 2026年5月" />
            </label>
            <label class="pw-field">
              <span>地点</span>
              <input class="pw-input" v-model="cardForm.location" data-f="pw-location"
                     placeholder="如 旧城档案馆" />
            </label>
          </div>
          <label class="pw-field">
            <span>在场人物（一行一个）</span>
            <textarea class="pw-textarea" rows="2" v-model="cardForm.present"
                      data-f="pw-present" placeholder="一行一个：主角"></textarea>
          </label>
          <div class="pw-grid2">
            <label class="pw-field">
              <span>谁知道什么（一行一个：角色：条目；条目）</span>
              <textarea class="pw-textarea" rows="3" v-model="cardForm.knowledge"
                        data-f="pw-knowledge"
                        placeholder="主角：任务文书&#10;师姐：主角要去找档案"></textarea>
            </label>
            <label class="pw-field">
              <span>随身道具（一行一个：角色：道具；道具）</span>
              <textarea class="pw-textarea" rows="3" v-model="cardForm.props"
                        data-f="pw-props" placeholder="主角：长枪"></textarea>
            </label>
          </div>
          <div class="pw-field">
            <span>关键数值（会与事实记录对账）</span>
            <div v-if="!cardForm.key_values.length" class="meta pw-empty-line">还没有关键数值。</div>
            <div v-for="(kv, i) in cardForm.key_values" :key="'kv' + i"
                 class="row-wrap items-center" data-f="pw-kv-row">
              <input class="pw-input pw-w-s" v-model="kv.subject" placeholder="主体" />
              <input class="pw-input pw-w-m" v-model="kv.attribute" placeholder="属性（如 枪长）" />
              <input class="pw-input pw-w-l" v-model="kv.value" placeholder="值（如 2米）" />
              <UiButton variant="danger-ghost" :disabled="saving"
                        @click="cardForm.key_values.splice(i, 1)">删</UiButton>
            </div>
            <div class="row-wrap">
              <UiButton :disabled="saving" data-f="pw-add-kv" @click="addKv">＋ 关键数值</UiButton>
            </div>
          </div>
          <label class="pw-field">
            <span>本章目标（一行一个）</span>
            <textarea class="pw-textarea" rows="2" v-model="cardForm.goals"
                      data-f="pw-goals" placeholder="一行一个：推进哪件事 / 让谁做选择"></textarea>
          </label>
          <label class="pw-field">
            <span>作者原句锁定（一行一句；被改动会在导出前被拦下）</span>
            <textarea class="pw-textarea" rows="2" v-model="cardForm.locked_quotes"
                      data-f="pw-locked"
                      placeholder="一行一句：这些句子一个字也别动"></textarea>
          </label>
          <label class="pw-checkbox">
            <input type="checkbox" v-model="cardForm.inherit" data-f="pw-inherit" />
            继承上一章（地点 / 在场 / 知情 / 道具 / 数值 / 目标；时间锚不继承）
          </label>
          <div v-if="inherited.length" class="meta" data-f="pw-inherited">
            本次从上一章继承了：{{ inherited.join("、") }}。
          </div>
        </div>
      </div>
    </div>
  </UiDialog>
</template>

<style>
/* 不写 `<style scoped>`、不写死 hex：只留 `pw-` 前缀皮肤的独有样式；
   骨架用全局工具类（.row-wrap / .meta），颜色用主题变量。 */
.pw-wrap { display: flex; flex-direction: column; gap: 12px; min-height: 0; }
.pw-head { align-items: center; }
.pw-note { max-width: 62%; line-height: 1.5; }
.pw-pill {
  font-size: 12px; font-weight: 600; padding: 4px 8px; border-radius: 999px;
  background: var(--accent-soft); color: var(--chip-ink);
}
.pw-pill.ok { background: color-mix(in srgb, var(--ok) 22%, transparent); color: var(--ink-ok); }
.pw-pill.warn { background: color-mix(in srgb, var(--warn) 22%, transparent); color: var(--ink-warn); }
.pw-input, .pw-select, .pw-textarea {
  font: inherit; font-size: 13px; color: var(--ink);
  border: 1px solid var(--border); border-radius: var(--r-sm);
  background: var(--field); padding: 4px 8px; min-height: 28px;
}
.pw-input:focus-visible, .pw-select:focus-visible, .pw-textarea:focus-visible {
  outline: 2px solid var(--accent); outline-offset: 2px;
}
.pw-textarea { width: 100%; resize: vertical; }
.pw-w-xs { width: 64px; }
.pw-w-s { width: 128px; }
.pw-w-m { width: 180px; }
.pw-w-l { flex: 1; min-width: 160px; }
.pw-field { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); min-width: 0; }
.pw-grid2 { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.pw-sec {
  border: 1px solid var(--border); border-radius: var(--r-md); padding: 12px;
  background: var(--field-dim); display: flex; flex-direction: column; gap: 8px;
}
.pw-sec-head { align-items: center; gap: 8px; }
.pw-sub-title { font-size: 12px; color: var(--muted); margin-top: 4px; }
.pw-empty-line { line-height: 1.6; }
.pw-empty { padding: 24px 8px; color: var(--muted); text-align: center; line-height: 1.7; }
.pw-err { color: var(--ink-bad); font-size: 13px; }
.pw-ok { color: var(--ink-ok); font-size: 13px; }
.pw-good { color: var(--ink-ok); }
.pw-bad { color: var(--ink-bad); }
.pw-check-list { margin: 0; padding-left: 18px; display: flex; flex-direction: column; gap: 4px; font-size: 13px; line-height: 1.6; }
.pw-checkbox { display: flex; align-items: center; gap: 8px; font-size: 13px; color: var(--ink); }
.pw-inline-label { display: inline-flex; align-items: center; gap: 4px; font-size: 12px; color: var(--muted); }
.pw-scroll {
  max-height: min(58vh, 520px); overflow: auto; padding-right: 4px;
  display: flex; flex-direction: column; gap: 12px;
}
.pw-scroll::-webkit-scrollbar { width: 8px; }
.pw-scroll::-webkit-scrollbar-thumb {
  background: color-mix(in srgb, var(--muted) 40%, transparent); border-radius: 4px;
}
</style>
