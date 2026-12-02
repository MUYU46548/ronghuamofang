<script setup>
/**
 * 导航布局设置（2026-12-02 · 作者问卷 S9 定案）
 *
 * 作者原话：“在 C 的基础上参考方寸现有实现（若干个工作区预设分组 + 自定义功能排序）。
 * 实际上 A 也不错，但“跑”、“料”、“改”不是人话，不是中文，用户看不懂。”
 *
 * ## 这个面板做什么
 *
 * 三件事，**都不需要重启**：
 *   ① 选预设（日常 / 写书 / 改稿 / 全量）—— 点一下立刻换；
 *   ② 组内拖拽排序（跨组拖**不接受**，那是重新分类不是排序）；
 *   ③ 逐项收起 / 放回（有上限 16、下限 6，越界当场说人话，不默默不改）。
 *
 * ## 为什么这里只画一个"画布"而不直接改导航
 *
 * 设置页改的是 `navLayout`（存在 localStorage），导航条读同一个值。
 * 好处：**设置页永远能看到全集**（包括已收起的），而导航条只显示可见的 ——
 * 两个视图同源，不会出现"设置里勾了但导航没有"。
 *
 * ## 三条硬规矩（来自 `navLayout.js`，本组件只负责把它们画出来）
 *
 * 1. 未知 id 丢弃但**不整体回落**（用户拖了半天的成果不该被一条脏数据抹掉）；
 * 2. 上下限只夹取、不静默重置 —— 越界时**当场说人话**；
 * 3. 预设身份**从内容反推**（`canonicalPreset`），不能只信存下来的字段。
 *    否则"点日常回不到出厂那套"。
 */
import { ref, computed, watch } from "vue";
import {
  GROUPS, NAV_ITEMS, PRESETS, MIN_VISIBLE, MAX_VISIBLE,
  defaultLayout, normalizeLayout, canonicalLayout, canonicalPreset,
  applyPreset, splitVisible, resolveGroupOrder, groupCounts,
  toggleVisible, moveItem, isDefaultLayout, describeLayout,
} from "./navLayout.js";
import UiButton from "./components/ui/UiButton.vue";

const props = defineProps({
  api: { type: Function, default: null },
});
const emit = defineEmits(["say", "change"]);

const STORAGE_KEY = "mofang_nav_layout";

function say(m) {
  emit("say", m);
}

function load() {
  try {
    const raw = JSON.parse(localStorage.getItem(STORAGE_KEY) || "null");
    return canonicalLayout(normalizeLayout(raw));
  } catch (e) {
    return canonicalLayout(defaultLayout());
  }
}

const layout = ref(load());
const dragId = ref("");
const overIdx = ref(-1);
const overGroup = ref("");

const currentPreset = computed(() => layout.value.preset);
const presetDesc = computed(() => {
  const p = PRESETS.find((x) => x.id === currentPreset.value);
  return p ? p.desc : "你自己拖出来的顺序";
});
const visibleCount = computed(() => NAV_ITEMS.length - (layout.value.hidden || []).length);
const hiddenCount = computed(() => (layout.value.hidden || []).length);

/** 每一组的项（按当前布局顺序），带"是否可见"标记 —— 这是画布要的数据。 */
const groupRows = computed(() => GROUPS.map((g) => ({
  ...g,
  counts: groupCounts(layout.value, g.id),
  items: resolveGroupOrder(layout.value, g.id).map((id) => {
    const meta = NAV_ITEMS.find((x) => x.id === id) || { id, label: id, group: g.id };
    return { ...meta, visible: !(layout.value.hidden || []).includes(id) };
  }),
})));

function persist(next, msg) {
  layout.value = next;
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
    emit("change", next);
  } catch (e) {
    say("保存失败：" + String(e).slice(0, 80));
    return;
  }
  if (msg) say(msg);
}

// ---------------------------------------------------------------- 预设
function pickPreset(id) {
  const r = applyPreset(id);
  if (!r.ok) {
    say(r.error);
    return;
  }
  persist(canonicalLayout(r.layout, NAV_ITEMS.map((x) => x.id)),
    "已切到“" + (PRESETS.find((p) => p.id === id)?.label || id) + "”");
}

function resetDefault() {
  persist(canonicalLayout(defaultLayout()), "已恢复默认布局");
}

// ---------------------------------------------------------------- 收起/放回
function toggle(id) {
  const r = toggleVisible(layout.value, id);
  if (!r.ok) {
    // 越界要**当场说人话**，不默默不改（默默不改就是"点了没反应"）
    say(r.error);
    return;
  }
  // 校正 preset 身份：改过任何一项就不再自称某套预设
  persist(canonicalLayout(r.layout, NAV_ITEMS.map((x) => x.id)));
}

// ---------------------------------------------------------------- 组内拖拽
function onDragStart(id, groupId, ev) {
  dragId.value = id;
  overGroup.value = groupId;
  if (ev && ev.dataTransfer) {
    ev.dataTransfer.effectAllowed = "move";
    // Firefox 不加这行不会开始拖
    try { ev.dataTransfer.setData("text/plain", id); } catch (e) { /* 忽略 */ }
  }
}

function onDragOver(groupId, idx, ev) {
  // 跨组**不接受**：悬停时也不给视觉反馈，免得用户以为能拖过去
  if (overGroup.value && overGroup.value !== groupId) return;
  overIdx.value = idx;
  overGroup.value = groupId;
}

function onDrop(groupId, idx) {
  const id = dragId.value;
  dragId.value = "";
  overIdx.value = -1;
  const keep = overGroup.value;
  overGroup.value = "";
  if (!id) return;
  if (keep && keep !== groupId) {
    say("只能在本组内调整顺序（跨组等于重新分类，不在这一版里）");
    return;
  }
  const r = moveItem(layout.value, id, idx, groupId);
  if (!r.ok) {
    say(r.error);
    return;
  }
  persist(canonicalLayout(r.layout, NAV_ITEMS.map((x) => x.id)));
}

function onDragEnd() {
  dragId.value = "";
  overIdx.value = -1;
  overGroup.value = "";
}

// ---------------------------------------------------------------- 文案
const summary = computed(() => {
  const name = describeLayout(layout.value);
  return `当前：${name} · 显示 ${visibleCount.value} 个 · 收起 ${hiddenCount.value} 个`;
});
const isDefault = computed(() => isDefaultLayout(layout.value));
const atMax = computed(() => visibleCount.value >= Math.min(MAX_VISIBLE, NAV_ITEMS.length));
const atMin = computed(() => visibleCount.value <= MIN_VISIBLE);

// 外部改了 localStorage（另一个窗口）→ 重读
watch(() => props.api, () => { /* 占位：本面板不依赖后端 */ });
</script>

<template>
  <div class="nav-layout">
    <div class="nl-head">
      <div>
        <h4 style="margin: 0 0 4px;">导航布局</h4>
        <div class="meta">{{ summary }}</div>
      </div>
      <span class="spacer" style="flex: 1"></span>
      <UiButton v-if="!isDefault" @click="resetDefault">恢复默认</UiButton>
    </div>

    <!-- 预设 -->
    <div class="nl-presets">
      <button
        v-for="p in PRESETS"
        :key="p.id"
        class="nl-preset"
        :class="{ on: currentPreset === p.id }"
        :title="p.desc"
        @click="pickPreset(p.id)"
      >
        <b>{{ p.label }}</b>
        <span>{{ p.visible.length }} 个在外</span>
      </button>
    </div>
    <div class="meta" style="margin: 6px 0 12px">{{ presetDesc }}</div>

    <!-- 画布：三组各一栏 -->
    <div class="nl-canvas">
      <section v-for="g in groupRows" :key="g.id" class="nl-group">
        <header>
          <b>{{ g.label }}</b>
          <span class="meta">{{ g.counts.visible }}/{{ g.counts.total }}</span>
        </header>
        <ul class="nl-list">
          <li
            v-for="(it, i) in g.items"
            :key="it.id"
            class="nl-item"
            :class="{
              off: !it.visible,
              dragging: dragId === it.id,
              over: overGroup === g.id && overIdx === i,
            }"
            draggable="true"
            @dragstart="onDragStart(it.id, g.id, $event)"
            @dragover.prevent="onDragOver(g.id, i, $event)"
            @drop.prevent="onDrop(g.id, i)"
            @dragend="onDragEnd"
          >
            <span class="nl-grip" title="拖我调整顺序">⋮⋮</span>
            <span class="nl-name">{{ it.label }}</span>
            <span v-if="it.isNew" class="nl-new">新</span>
            <span class="spacer" style="flex: 1"></span>
            <button
              class="nl-toggle"
              :class="{ off: !it.visible }"
              :disabled="it.visible ? atMin : atMax"
              :title="it.visible
                ? (atMin ? `至少要留 ${MIN_VISIBLE} 个在外面` : '收进“更多”')
                : (atMax ? `最多放 ${MAX_VISIBLE} 个在外面` : '放回导航')"
              @click.stop="toggle(it.id)"
            >{{ it.visible ? "收" : "放" }}</button>
          </li>
        </ul>
      </section>
    </div>

    <div class="meta nl-tip">
      拖 ⋮⋮ 调整顺序（只能在本组内拖）。收起的东西在导航的“更多”里，随时能放回来。
      至少留 <b>{{ MIN_VISIBLE }}</b> 个在外面 —— 这是唯一的下限，防止把工具全收没了找不到。
      上限就是全部 <b>{{ NAV_ITEMS.length }}</b> 个，都放得下。
    </div>
  </div>
</template>

<style>
.nav-layout { display: flex; flex-direction: column; gap: 8px; }
.nl-head { display: flex; align-items: flex-start; gap: 8px; }

.nl-presets { display: flex; flex-wrap: wrap; gap: 8px; }
.nl-preset {
  border: 1px solid var(--border); background: var(--field); cursor: pointer;
  border-radius: var(--r-sm); padding: 6px 12px; font: inherit; color: var(--ink);
  display: flex; flex-direction: column; gap: 1px; line-height: var(--lh-tight);
  text-align: left;
}
.nl-preset b { font-size: var(--fs-ui); }
.nl-preset span { font-size: var(--fs-cap); color: var(--muted); }
.nl-preset:hover { background: var(--field-hover); }
.nl-preset.on {
  border-color: var(--accent-soft); background: var(--field-on);
}
.nl-preset.on b { color: var(--accent-strong); }

/* 画布：三栏并列。窄屏自动落成单列（.nl-group 自己有最小宽度） */
.nl-canvas {
  display: grid; gap: 10px;
  grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
  align-items: start;
}
.nl-group {
  border: 1px solid var(--border); border-radius: var(--r-md);
  background: var(--field-dim); padding: 8px;
}
.nl-group header {
  display: flex; align-items: baseline; gap: 6px; margin-bottom: 6px;
  padding: 0 2px;
}
.nl-group header b { font-size: var(--fs-ui); }
.nl-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 4px; }

.nl-item {
  display: flex; align-items: center; gap: 6px;
  background: var(--card); border: 1px solid var(--border);
  border-radius: var(--r-sm); padding: 5px 8px;
  font-size: var(--fs-ui); cursor: grab;
}
.nl-item:hover { border-color: var(--accent-soft); }
.nl-item.off { opacity: 0.55; background: var(--field-dim); }
.nl-item.dragging { opacity: 0.35; }
.nl-item.over { box-shadow: inset 0 2px 0 var(--accent-strong); }

.nl-grip { color: var(--muted); font-size: 11px; letter-spacing: -1px; cursor: grab; }
.nl-name { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.nl-new {
  font-size: var(--fs-cap); padding: 0 5px; border-radius: 999px;
  background: color-mix(in srgb, var(--accent) 22%, var(--field));
  color: var(--accent-strong);
}

.nl-toggle {
  font: inherit; font-size: var(--fs-cap); cursor: pointer;
  border: 1px solid var(--border); background: var(--field);
  color: var(--ink); border-radius: 999px; padding: 1px 9px;
  line-height: 1.5;
}
.nl-toggle:hover:not(:disabled) { border-color: var(--accent-soft); color: var(--accent-strong); }
/* “放”是可选动作，不能看着像禁用 —— 用强调色描边 + 深字（实测原样式被读成 disabled） */
.nl-toggle.off {
  color: var(--accent-strong); border-color: var(--accent-soft);
  background: var(--field-on);
}
.nl-toggle:disabled { opacity: 0.4; cursor: not-allowed; }

.nl-tip { margin-top: 4px; line-height: var(--lh-body); }
</style>
