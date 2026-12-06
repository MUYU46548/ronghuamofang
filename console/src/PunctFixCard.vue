<script setup>
/**
 * 成品标点修复（2026-12-06）——stage7 出完 docx 后的最后一道标点闸。
 *
 * 作者原话：“防止 AI 瞎搞标点，而且前面的判据全没抓出来，相当于最后阶段的成品把关。”
 * 默认**开启**；这里的开关写在 `config/system.yaml` 的 `output.punct_fix`（保注释、备份、回读）。
 *
 * 三层分工（规则只有一份实现）：
 *   形态 = `utils/text_norm`；文档层（run 对齐 + 标点字体）= `utils/docx_punct`；本卡只配开关。
 */
import { onMounted, ref } from "vue";
import UiButton from "./components/ui/UiButton.vue";

const props = defineProps({
  api: { type: Function, required: true },
  say: { type: Function, default: () => {} },
});

const loading = ref(false);
const saving = ref(false);
const msg = ref("");
const err = ref("");
const cur = ref({ enabled: true, fix_font: true, font: "", on_unbalanced: "warn", extra_literal: [] });
const defaults = ref(null);
const dirty = ref(false);

async function load() {
  loading.value = true;
  err.value = "";
  try {
    const r = await props.api("/config/punct_fix");
    if (r.status !== 200 || !r.data?.ok) {
      err.value = "读不了配置（HTTP " + r.status + "）" + (r.data?.error ? "：" + r.data.error : "");
      return;
    }
    cur.value = { ...r.data.current, extra_literal: [...(r.data.current.extra_literal || [])] };
    defaults.value = r.data.defaults;
    dirty.value = false;
    msg.value = "";
  } catch (e) {
    err.value = "读不了配置：" + (e?.message || e);
  } finally {
    loading.value = false;
  }
}

function touch() { dirty.value = true; msg.value = ""; }

function addRule() {
  cur.value.extra_literal.push({ from: "", to: "" });
  touch();
}
function delRule(i) {
  cur.value.extra_literal.splice(i, 1);
  touch();
}

async function save() {
  saving.value = true;
  err.value = "";
  msg.value = "";
  try {
    const rules = (cur.value.extra_literal || [])
      .filter((x) => String(x.from || "").trim())
      .map((x) => ({ from: String(x.from), to: String(x.to || "") }));
    const body = {
      enabled: !!cur.value.enabled,
      fix_font: !!cur.value.fix_font,
      font: String(cur.value.font || "").trim(),
      on_unbalanced: cur.value.on_unbalanced,
      extra_literal: rules,
    };
    const r = await props.api("/config/punct_fix", "POST", body);
    if (r.status !== 200 || !r.data?.ok) {
      err.value = "保存失败（HTTP " + r.status + "）" + (r.data?.error ? "：" + r.data.error : "");
      return;
    }
    cur.value = { ...r.data.current, extra_literal: [...(r.data.current.extra_literal || [])] };
    dirty.value = false;
    msg.value = "已保存，下一次生成 docx 生效。";
    props.say("成品标点修复已保存");
  } catch (e) {
    err.value = "保存失败：" + (e?.message || e);
  } finally {
    saving.value = false;
  }
}

onMounted(load);
</script>

<template>
  <h4 style="margin-top: 24px;">成品标点修复（默认开）</h4>
  <div class="meta" style="margin-bottom: 8px; line-height: 1.8">
    阶段7 生成 docx 之后，把中文标点洗一遍：半角 <code>"</code> → “ ”，直角引号 → “ ”，
    <code>...</code> → ……，<code>—</code> → ——，并给破折号/引号/省略号补上中文字体
    （否则 Word 会按西文字体排，看着像一根直杠）。
    它只看标点与标点字体，不动正文；配不平的引号只警告、不硬改。
  </div>

  <div class="bp-field">
    <label>开关</label>
    <label style="display: flex; align-items: center; gap: 8px;">
      <input type="checkbox" v-model="cur.enabled" @change="touch" />
      <span>生成成品时执行标点修复（关掉就完全不动 docx）</span>
    </label>
  </div>
  <div class="bp-field">
    <label>修字体</label>
    <label style="display: flex; align-items: center; gap: 8px;">
      <input type="checkbox" v-model="cur.fix_font" @change="touch" :disabled="!cur.enabled" />
      <span>同时把标点所在 run 的字体改成中文字体（推荐）</span>
    </label>
  </div>
  <div class="bp-field">
    <label>字体</label>
    <input type="text" v-model="cur.font" @input="touch" :disabled="!cur.enabled || !cur.fix_font"
           style="max-width: 320px;"
           placeholder="留空 = 按样式的中文字体" />
  </div>
  <div class="bp-field">
    <label>配不平时</label>
    <select class="model-select" style="max-width: 320px;" v-model="cur.on_unbalanced"
            @change="touch" :disabled="!cur.enabled">
      <option value="warn">只警告（推荐：宁可留脏，也不造错）</option>
      <option value="fail">当失败（删成品，与“校验不过不出文件”一致）</option>
    </select>
  </div>

  <div class="meta" style="margin: 12px 0 4px">
    追加规则（可选，字面替换，按顺序执行。默认方案已经覆盖常见标点，这里只补你自己的偏好）
  </div>
  <div v-for="(r, i) in cur.extra_literal" :key="i" class="provider-row" style="margin-top: 4px; gap: 8px;">
    <input type="text" v-model="r.from" @input="touch" placeholder="把…替换成（原文）" style="width: 160px;" />
    <span class="meta">→</span>
    <input type="text" v-model="r.to" @input="touch" placeholder="替换为（可留空＝删掉）" style="width: 160px;" />
    <UiButton :disabled="!cur.enabled" @click="delRule(i)">删除</UiButton>
  </div>
  <div class="provider-row" style="margin-top: 8px;">
    <span class="meta">
      {{ cur.extra_literal.length }} 条追加规则 · 字段 output.punct_fix
      <template v-if="defaults">
        · 出厂默认：{{ defaults.enabled ? "开" : "关" }}
      </template>
    </span>
    <span v-if="dirty" class="pill st-gate">已修改</span>
    <span class="spacer"></span>
    <UiButton :disabled="!cur.enabled" @click="addRule">加一条</UiButton>
    <UiButton :disabled="loading || saving" @click="load">刷新</UiButton>
    <UiButton variant="primary" :disabled="!dirty || saving" @click="save">保存</UiButton>
  </div>
  <div v-if="err" class="meta" style="margin-top: 8px; color: var(--bad)">⚠ {{ err }}</div>
  <div v-else-if="msg" class="meta" style="margin-top: 8px; color: var(--ok)">{{ msg }}</div>
</template>
