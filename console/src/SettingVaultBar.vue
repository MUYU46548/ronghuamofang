<script setup>
/**
 * 设定库条（2026-12-06）—— 设定页顶部的“绑定的库 / 换库 / 从库同步”。
 *
 * 作者口径（log_20261206130843_wglild“下一步 B”原话）：
 *   “设定页顶部显示“绑定的设定库：路径”，带“换库”；
 *    “从库同步（合并）”：按名字比对，缺的补、有的不动、冲突只报，
 *   `timeline/plot_fragments` 永远不动；
 *    换书/新建书时给一个“从设定库带入设定”的勾选（默认开）。”
 *
 * 这里只做**展示与触发**：
 *  - 库路径 / 篇数来自 `GET /config/vault`（既有端点，不重复实现）；
 *  - 书签列表与切换来自 `GET /config/vaults` + `POST /config/vaults/switch`；
 *  - 合并语义**全在后端**（`POST /setting/vault_merge` →
 *    `obsidian_integrate.merge_setting_from_vault`），界面不判断“该补哪条”。
 *
 * 两个刻意的不做：
 *  ① 有未保存修改时**禁用**同步并说明原因 —— 否则盘上结果会盖掉内存里的编辑，
 *    而用户看不到是哪一步弄丢的（与设定集“刷新”同一条口径）；
 *  ② 冲突只列不改 —— 裁决在“素材裁决”里，由作者点。
 */
import { computed, onMounted, ref } from "vue";
import UiButton from "./components/ui/UiButton.vue";
import UiEmptyState from "./components/ui/UiEmptyState.vue";
import UiDialog from "./components/ui/UiDialog.vue";

const props = defineProps({
  api: { type: Function, required: true },
  // 设定集是否有未保存修改（App 的 settingDirty）—— 有就不许同步
  settingDirty: { type: Boolean, default: false },
});
const emit = defineEmits(["say", "merged", "manage-vaults"]);

const loading = ref(false);
const busy = ref(false);
const err = ref("");
const info = ref(null);          // GET /config/vault
const list = ref({ items: [], model: "multi", active_count: 0 });
const selPath = ref("");
const result = ref(null);        // POST /setting/vault_merge 的回执
// 同步是**改盘上设定集**的动作（作者 2026-12-07 第 4 条：“这到底是什么高危操作？”）：
// 它一次会新增/补空多条设定，改名撞车只报不自动改。所以点下去先弹应用内确认框，
// 把“会动什么、备份在哪、怎么退”摆在眼前，再真跑。
const confirmOpen = ref(false);

const others = computed(() => (list.value.items || []).filter((it) => !it.current && it.exists));
const current = computed(() => (list.value.items || []).find((it) => it.current) || null);
const canSwitch = computed(() => {
  const p = selPath.value;
  if (!p || busy.value) return false;
  return p.toLowerCase() !== String(info.value?.path || "").toLowerCase();
});

function short(p) {
  return String(p || "").replace(/\\/g, "/");
}

async function reload() {
  loading.value = true;
  err.value = "";
  try {
    const [r1, r2] = await Promise.all([
      props.api("/config/vault"),
      props.api("/config/vaults"),
    ]);
    if (r1.status !== 200 || !r1.data) {
      err.value = "读不到库路径（HTTP " + r1.status + "）"
        + (r1.data?.error ? "：" + r1.data.error : "");
    } else {
      info.value = r1.data;
    }
    if (r2.status === 200 && r2.data) {
      list.value = r2.data;
      if (selPath.value && !others.value.some((x) => x.path === selPath.value)) {
        selPath.value = "";
      }
    }
  } catch (e) {
    err.value = "读不到设定库：" + (e?.message || e);
  } finally {
    loading.value = false;
  }
}

async function switchVault() {
  if (!canSwitch.value) return;
  busy.value = true;
  err.value = "";
  try {
    const r = await props.api("/config/vaults/switch", "POST", { path: selPath.value });
    if (r.status !== 200 || !r.data?.ok) {
      err.value = r.data?.error || ("换库失败（HTTP " + r.status + "）");
      return;
    }
    emit("say", r.data.message || "已换库");
    selPath.value = "";
    result.value = null;
    await reload();
  } finally {
    busy.value = false;
  }
}

/** 点“从库同步”→ 先问一次（同步会改盘上设定集，不是只看一眼）。 */
function askSync() {
  if (busy.value || props.settingDirty) return;
  confirmOpen.value = true;
}

async function sync() {
  if (busy.value || props.settingDirty) return;
  confirmOpen.value = false;
  busy.value = true;
  err.value = "";
  result.value = null;
  try {
    const r = await props.api("/setting/vault_merge", "POST", {});
    if (r.status !== 200 || !r.data?.ok) {
      err.value = r.data?.error || ("同步失败（HTTP " + r.status + "）");
      return;
    }
    result.value = r.data;
    emit("say", r.data.message || "已从设定库同步");
    // 设定集被后端改写了 —— 让父组件按盘上重读（force，因为可能没标 dirty）
    emit("merged");
  } catch (e) {
    err.value = "同步失败：" + (e?.message || e);
  } finally {
    busy.value = false;
  }
}

onMounted(reload);
</script>

<template>
  <section class="card span-12" data-f="setting-vault-bar">
    <div class="card-head">
      <h3>设定库</h3>
      <span class="spacer"></span>
      <UiButton :disabled="loading || busy" @click="reload">刷新</UiButton>
      <!-- 2026-12-07（作者第 3 条：“管理我的库点下去打不开任何管理界面，而是跳到设置
           里的无关界面”）：旧实现只换到设置页，而设置**默认停在“引擎与模型”** ——
           库列表在“风格与提示词”那页最下面。于是用户落在无关的一页上，自然以为按钮坏了。
           现在同时把设置页的**分类**指到那一页（manage-vaults 由 App 处理）。 -->
      <UiButton :disabled="loading"
                title="去设置里管理库列表（路径 / 换库 / 五类目录 / 排除项）"
                @click="$emit('manage-vaults')">管理我的库</UiButton>
    </div>
    <div class="meta" style="margin: 0 0 8px;">
      绑定的库只读参与写作；换书 / 新建书可以从它把设定带进来。
    </div>
    <div v-if="loading" class="meta">读取库里…</div>

    <UiEmptyState v-else-if="!info?.configured" class="mt-2">
      <p style="margin: 0">
        还没绑定设定库。绑定之后，写作会从库里检索你定稿的设定，
        换书 / 新建书也能<b>从库里补设定</b>，不用每本重新导一遍。
      </p>
      <div class="mt-3 flex items-center justify-center gap-2 flex-wrap">
        <UiButton variant="primary" @click="$emit('manage-vaults')">去设置里绑定</UiButton>
        <template v-if="others.length">
          <span class="meta">或直接选一个已登记的库：</span>
          <select v-model="selPath" class="model-select" style="max-width: 320px">
            <option value="">选择库…</option>
            <option v-for="it in others" :key="it.path" :value="it.path">
              {{ it.name }} · {{ short(it.path) }}
            </option>
          </select>
          <UiButton :disabled="!canSwitch" @click="switchVault">设为当前库</UiButton>
        </template>
      </div>
    </UiEmptyState>

    <template v-else>
      <div class="flex items-center gap-2 flex-wrap">
        <span class="text-[length:var(--fs-ui)]"><b>绑定的设定库：</b></span>
        <code class="text-[13px] break-all" style="color: var(--muted)">{{ short(info.path) }}</code>
        <span class="pill st-done">只读</span>
        <span class="meta">{{ info.md_count }} 篇 markdown<span v-if="info.truncated">（超过 2 万，只数到这里）</span></span>
        <span v-if="!info.exists" class="pill st-rej">目录不在了（可能被移走）</span>
        <span v-else-if="!info.looks_like_obsidian" class="meta">· 普通文件夹也能用</span>
      </div>

      <div class="mt-2 flex items-center gap-2 flex-wrap">
        <select v-if="others.length" v-model="selPath" class="model-select" style="max-width: 300px">
          <option value="">换到别的库…</option>
          <option v-for="it in others" :key="it.path" :value="it.path">
            {{ it.name }} · {{ short(it.path) }}
          </option>
        </select>
        <UiButton v-if="others.length" :disabled="!canSwitch" @click="switchVault">换库</UiButton>
        <UiButton variant="primary" :disabled="busy || settingDirty" :title="settingDirty
          ? '设定集有未保存修改：先保存或点“刷新”放弃，再从库同步' : '把库里缺的设定补进来（有值的不动，冲突只列）—— 点下去会先问一次'"
          @click="askSync">
          {{ busy ? "同步中…" : "从库同步（合并）" }}
        </UiButton>
        <span class="meta">缺的补、有值不动、冲突只报；时间线与剧情碎片不动</span>
      </div>

      <div v-if="current && list.model === 'multi' && list.active_count > 1" class="meta mt-1">
        同时读 {{ list.active_count }} 个库（当前库 + 已启用的库，当前库优先）
      </div>
      <div v-if="settingDirty" class="meta mt-1" style="color: var(--warn)">
        设定集有未保存修改 —— 先保存（或点上方“刷新”放弃修改），再从库同步：
        否则盘上的合并结果会盖掉你内存里的改动。
      </div>
    </template>

    <div v-if="err" class="meta mt-2" style="color: var(--bad)">⚠ {{ err }}</div>

    <div v-if="result" class="mt-3 flex flex-col gap-1"
         style="border-top: 1px solid var(--border); padding-top: 8px">
      <div class="text-[length:var(--fs-ui)]">
        已同步：<b>新增 {{ result.added_count }}</b> 条 ·
        补空 {{ result.filled_count }} 处 ·
        分歧 {{ result.conflict_count }} 处（未自动改）
        <template v-if="(result.skipped_locked || []).length">
          · 标了“不可违逆”的跳过 {{ result.skipped_locked.length }} 条
        </template>
        <template v-if="result.kept_fragments">
          · 剧情碎片 / 时间线保留 {{ result.kept_fragments }} 条
        </template>
      </div>
      <div v-if="(result.added || []).length" class="meta">
        新增：{{ result.added.slice(0, 8).join("、") }}<span v-if="result.added_count > 8">…</span>
      </div>
      <div v-for="c in (result.conflicts || []).slice(0, 5)" :key="c.name + c.field" class="meta">
        分歧“{{ c.name }}”· {{ c.field }}：
        本书“{{ (c.values && c.values[0] && c.values[0].value) || "" }}”
        ↔ 库“{{ (c.values && c.values[1] && c.values[1].value) || "" }}”
      </div>
      <div v-if="(result.conflicts || []).length > 5" class="meta">
        …另有 {{ result.conflicts.length - 5 }} 处分歧，完整清单在 data/setting/vault_conflicts.json
      </div>
      <div v-if="(result.vault_conflicts || []).length" class="meta">
        库间同名 {{ result.vault_conflicts.length }} 条（已按“当前库优先”取用，不改任何笔记）
      </div>
      <div v-if="result.backup" class="meta break-all">合并前的设定集已备份：{{ short(result.backup) }}</div>
    </div>

    <!-- 同步的二次确认（2026-12-07，作者第 4 条：“这到底是什么高危操作？是否有二次确认？”）
         它确实会改盘上的设定集：新增条目、给空字段补值。不改的是有值的字段与
         plot_fragments / timeline，而且写前自动备份 —— 这三句必须在他点之前说清，
         而不是事后在回执里才出现。 -->
    <UiDialog v-model="confirmOpen" title="从设定库同步（合并）到这本书？" width="560px">
      <div class="flex flex-col gap-2 text-[length:var(--fs-ui)]">
        <p style="margin: 0">会改：<b>盘上的设定集</b>（<code>data/setting/setting.json</code>）。</p>
        <ul style="margin: 0 0 0 18px; padding: 0; line-height: 1.7;">
          <li>库里<b>有、本书没有</b>的条目 → 新增进来</li>
          <li>本书有这条但<b>字段空着</b>的 → 用库里的值补空</li>
          <li>两边<b>都有值且不一样</b>的 → 只列出分歧，<b>不自动改</b></li>
          <li>时间线、剧情碎片 → <b>不动</b>；标了“不可违逆”的条目 → 跳过</li>
        </ul>
        <p style="margin: 0">不会改：你的库本身（只读，一个文件都不写）。</p>
        <p style="margin: 0" class="meta">
          写之前会自动备份一份设定集，回执里给路径；想退回就恢复那个备份。
        </p>
      </div>
      <template #footer>
        <UiButton @click="confirmOpen = false">取消</UiButton>
        <UiButton variant="primary" :disabled="busy" @click="sync">确认同步</UiButton>
      </template>
    </UiDialog>
  </section>
</template>
