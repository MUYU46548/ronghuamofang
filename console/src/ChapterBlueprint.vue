<template>
  <!-- 章节蓝图编辑器：结构化编辑单章大纲 -->
  <div class="bp-layout flex min-h-[60vh] gap-3.5">
    <!-- 左侧章节列表 -->
    <div class="bp-sidebar flex w-[220px] shrink-0 flex-col rounded-md border border-[color:var(--border)] bg-[color:var(--field-dim)]">
      <div class="bp-list-head flex items-center justify-between border-b border-[color:var(--border)] px-2.5 py-2 text-[13px] text-[color:var(--muted-foreground)]">
        <span>章节列表</span>
        <button class="mini" @click="loadList">刷新</button>
      </div>
      <div class="bp-chapter-list max-h-[65vh] flex-1 overflow-y-auto p-1">
        <div v-if="!chapters.length" class="bp-empty px-2 py-5 text-center text-[13px] text-[color:var(--muted-foreground)]">暂无章节大纲</div>
        <div
          v-for="c in chapters"
          :key="c.n"
          class="bp-chapter-item flex cursor-pointer items-center gap-1.5 rounded px-2 py-1.5 text-[13px] transition-[background-color] duration-150 hover:bg-[color:var(--field)]"
          :class="currentN === c.n
                    ? 'active bg-[rgba(124,92,200,0.2)] border-l-2 border-l-[color:var(--accent)]'
                    : ''"
          @click="selectChapter(c.n)"
        >
          <span class="bp-no min-w-[22px] font-mono font-semibold text-[color:var(--muted-foreground)]">{{ String(c.n).padStart(2, '0') }}</span>
          <span class="bp-ch-title flex-1 overflow-hidden text-ellipsis whitespace-nowrap">{{ c.title || '未命名' }}</span>
          <span v-if="dirty[c.n]" class="bp-dirty-mark text-[11px] text-[color:var(--warn)]">●</span>
        </div>
      </div>
    </div>

    <!-- 右侧编辑器 -->
    <div class="bp-main min-w-0 flex-1">
      <div v-if="!current" class="bp-empty-large px-5 py-[60px] text-center text-[14px] text-[color:var(--muted-foreground)]">点击左侧章节开始编辑</div>

      <div v-else class="bp-editor">
        <!-- 工具栏 -->
        <div class="bp-toolbar mb-2.5 flex items-center justify-between border-b border-[color:var(--border)] pb-2">
          <h3 class="m-0 text-[15px]">第 {{ currentN }} 章</h3>
          <div class="bp-actions row">
            <label class="bp-toggle flex cursor-pointer items-center gap-1 text-[13px] text-[color:var(--muted-foreground)]">
              <input class="m-0" type="checkbox" v-model="rawMode" />
              <span>原始 Markdown</span>
            </label>
            <button
              class="mini"
              title="同章生成 2-3 个方向明显不同的开头，并排对比后选一个当写作参照。不直接写稿，提交后进“改稿审核”页待审"
              @click="sampleOpen = !sampleOpen"
            >
              {{ sampleOpen ? "收起方向" : "选写作方向" }}
            </button>
            <button
              class="mini"
              title="打包本章讨论任务书（章大纲 + 设定 + 上一章 + 初稿 + 摘要）到剪贴板，粘贴给你的 Agent 开聊。结论会作为提案回到审核页签，你批准才写回大纲"
              @click="openDiscuss"
            >
              讨论此章
            </button>
            <button class="mini" @click="loadCurrent">重置</button>
            <button
              class="mini primary"
              :disabled="!isDirty || saving"
              @click="save"
            >
              {{ saving ? '保存中...' : '保存' }}
            </button>
          </div>
        </div>

        <!-- 分支样例选向（第 4 件 · 选项可视化）：工具栏按钮展开 -->
        <BranchSamplePanel
          :chapter="currentN || 0"
          :open="sampleOpen"
          @close="sampleOpen = false"
          @say="onSampleEvent"
        />

        <!-- 原始模式 -->
        <div v-if="rawMode" class="bp-raw-editor h-[60vh]">
          <textarea
            v-model="rawContent"
            class="bp-raw-area box-border h-full w-full resize-none rounded border border-[color:var(--border)] bg-[rgba(0,0,0,0.2)] p-2.5 font-mono text-[13px] leading-[1.6] text-[color:var(--ink)]"
            spellcheck="false"
            @input="markDirty"
          ></textarea>
        </div>

        <!-- 结构化编辑器 -->
        <div v-else class="bp-form flex flex-col gap-3.5">
          <!-- 章节名 -->
          <div class="bp-field stack">
            <label class="text-[13px] font-medium text-[color:var(--muted-foreground)]">章节名</label>
            <input
              v-model="form.title"
              class="bp-input box-border w-full rounded border border-[color:var(--border)] bg-[color:var(--field)] px-2 py-1.5 text-[13px] text-[color:var(--ink)] focus:border-[color:var(--accent)] focus:shadow-[0_0_0_1px_var(--accent-soft)] focus:outline-none"
              placeholder="如：观测站的星光"
              @input="markDirty"
            />
          </div>

          <!-- 核心事件 -->
          <div class="bp-field stack">
            <label class="text-[13px] font-medium text-[color:var(--muted-foreground)]">核心事件 <span class="bp-hint text-xs font-normal opacity-60">（至少 1 条）</span></label>
            <div class="bp-events stack">
              <div v-for="(ev, i) in form.events" :key="i" class="bp-event-row row-tight flex-1">
                <span class="bp-event-no min-w-[18px] text-[13px] text-[color:var(--muted-foreground)]">{{ i + 1 }}.</span>
                <input
                  v-model="form.events[i]"
                  class="bp-input box-border w-full rounded border border-[color:var(--border)] bg-[color:var(--field)] px-2 py-1.5 text-[13px] text-[color:var(--ink)] focus:border-[color:var(--accent)] focus:shadow-[0_0_0_1px_var(--accent-soft)] focus:outline-none"
                  placeholder="本章关键事件..."
                  @input="markDirty"
                />
                <button class="mini danger" @click="removeEvent(i)">×</button>
              </div>
            </div>
            <button class="mini" @click="addEvent">+ 添加事件</button>
          </div>

          <!-- 涉及角色 -->
          <div class="bp-field stack">
            <label class="text-[13px] font-medium text-[color:var(--muted-foreground)]">涉及角色 <span class="bp-hint text-xs font-normal opacity-60">（至少 1 个）</span></label>
            <div class="bp-roles flex min-h-[34px] flex-wrap gap-1 rounded border border-[color:var(--border)] bg-[color:var(--field-dim)] p-1.5">
              <span v-for="(r, i) in form.roles" :key="i" class="bp-role-tag inline-flex items-center gap-[3px] rounded-xl border border-[rgba(124,92,200,0.5)] bg-[rgba(124,92,200,0.2)] px-2 py-0.5 text-[13px]">
                {{ r }}
                <button class="bp-tag-remove cursor-pointer border-0 bg-transparent p-0 text-[14px] leading-none text-[color:var(--muted-foreground)] hover:text-[color:var(--bad)]" @click="removeRole(i)">×</button>
              </span>
              <input
                v-model="roleInput"
                class="bp-role-input min-w-[80px] flex-1 border-0 bg-transparent px-1 py-0.5 text-[13px] text-[color:var(--ink)] outline-none"
                placeholder="输入角色名，回车添加..."
                @keydown.enter.prevent="addRole"
                @keydown.,.prevent="addRole"
              />
            </div>
            <div v-if="charSuggestions.length" class="bp-suggestions flex flex-wrap items-center gap-1">
              <span class="bp-sugg-label text-xs text-[color:var(--muted-foreground)]">设定集角色：</span>
              <button
                v-for="c in charSuggestions"
                :key="c"
                class="mini"
                @click="addSuggestedRole(c)"
              >{{ c }}</button>
            </div>
          </div>

          <!-- 功能 -->
          <div class="bp-field stack">
            <label class="text-[13px] font-medium text-[color:var(--muted-foreground)]">功能</label>
            <select v-model="form.function" class="bp-select rounded border border-[color:var(--border)] bg-[color:var(--field)] px-2 py-1.5 text-[13px] text-[color:var(--ink)]" @change="markDirty">
              <option value="">（选择本章功能）</option>
              <option v-for="f in FUNC_CHOICES" :key="f" :value="f">{{ f }}</option>
            </select>
          </div>

          <!-- 衔接 -->
          <div class="bp-field stack">
            <label class="text-[13px] font-medium text-[color:var(--muted-foreground)]">承接</label>
            <input
              v-model="form.carryover"
              class="bp-input box-border w-full rounded border border-[color:var(--border)] bg-[color:var(--field)] px-2 py-1.5 text-[13px] text-[color:var(--ink)] focus:border-[color:var(--accent)] focus:shadow-[0_0_0_1px_var(--accent-soft)] focus:outline-none"
              placeholder="承接上一章的什么结尾..."
              @input="markDirty"
            />
          </div>

          <div class="bp-field stack">
            <label class="text-[13px] font-medium text-[color:var(--muted-foreground)]">钩子</label>
            <input
              v-model="form.hook"
              class="bp-input box-border w-full rounded border border-[color:var(--border)] bg-[color:var(--field)] px-2 py-1.5 text-[13px] text-[color:var(--ink)] focus:border-[color:var(--accent)] focus:shadow-[0_0_0_1px_var(--accent-soft)] focus:outline-none"
              placeholder="为下一章埋下什么钩子..."
              @input="markDirty"
            />
          </div>
        </div>

        <!-- 这一章发生了几件事（你来定）—— I3 的规定位置：章纲卡片下方。
             与“章节 → 判定详情”用的是同一个组件（JudgeEvents.vue），
             两处各写一份必然漂移。 -->
        <JudgeEvents :chapter="currentN" :events="judgeEvents" :hint="judgeHint"
                     :event-min="judgeMin"
                     :classes="judgeClasses" :class-source="judgeClassSource"
                     @say="say" @saved="() => loadJudgeEvents(currentN)" />
      </div>
    </div>

    <!-- 讨论意见输入（P0-1 简报投递）：内联弹层，不用 window.prompt（Electron 禁用） -->
    <div v-if="discussOpen" class="drawer-mask" @click.self="discussOpen = false">
      <div class="dialog">
        <h3 class="m-0 text-[15px]">讨论第 {{ currentN }} 章</h3>
        <div class="meta">
          打包本章讨论任务书到剪贴板（含章大纲 + 相关角色设定 + 上一章末尾 +
          本章初稿 + 滚动摘要 + 提交方式与禁止项），粘贴给你的 Agent 即可开聊。
          结论会作为提案回到“改稿审核”页，<strong>你批准才写回大纲</strong>。
        </div>
        <textarea v-model="discussNote" rows="3"
                  placeholder="想讨论什么？（留空 = 让 Agent 先自己提可讨论的问题）"></textarea>
        <div class="dialog-actions">
          <button class="mini" @click="discussOpen = false">取消</button>
          <button class="mini primary" :disabled="discussBusy"
                  @click="discussThisChapter">
            {{ discussBusy ? '打包中…' : '打包并复制任务书' }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, watch } from 'vue';

import { API } from "./apiBase.js";
import { copyToClipboard } from "./clipboard.js";
import BranchSamplePanel from "./BranchSamplePanel.vue";
import JudgeEvents from "./JudgeEvents.vue";

const emit = defineEmits(["toast"]);
const FUNC_CHOICES = ['铺垫', '推进', '转折', '高潮', '收束', 'transition'];

// ---- 状态 ----
const chapters = ref([]);
const currentN = ref(null);
const current = ref(null);        // 当前加载的原始 markdown
const rawContent = ref('');
// 盘上指纹（2026-11-20）：与整份大纲 / 设定集同一口径，null = 没拿到就不带。
const outlineMtime = ref(null);
const rawMode = ref(false);
const sampleOpen = ref(false);    // 分支样例选向面板（第 4 件 · 选项可视化）
const isDirty = ref(false);
const saving = ref(false);
const dirty = ref({});           // {n: true} 各章节脏状态

// “这一章发生了几件事（你来定）”—— I3 的原定位置就在分章页（04-交互定义）。
// 只读 /judge/events?outline=1（轻读：解析章纲 + 作者记录），**不跑** /judge/chapter
// 那套完整分析（三稿对照、骨架命中），分章页不需要。
const judgeEvents = ref([]);
const judgeHint = ref("");
// 分类表（作者在口径 J22 里定的）：章纲页与判定页必须拿到同一份，
// 否则同一章在两处点出来的分类名会不一样。
const judgeClasses = ref([]);
const judgeClassSource = ref("caliber");
const judgeMin = ref(2);

// 表单
const form = ref({
  title: '',
  events: [],
  roles: [],
  function: '',
  carryover: '',
  hook: '',
});
const roleInput = ref('');
const charSuggestions = ref([]); // 来自 setting.json 的角色建议

// ---- API ----
async function api(path, method = 'GET', body = null) {
  const opt = { method, headers: { 'Content-Type': 'application/json' } };
  if (body) opt.body = JSON.stringify(body);
  const r = await fetch(API + path, opt);
  let data = {};
  try { data = await r.json(); } catch (e) { /* empty */ }
  return { status: r.status, data };
}

// ---- 加载 ----
async function loadList() {
  const r = await api('/outline/chapters/list');
  if (r.status === 200) chapters.value = r.data.chapters || [];
}

async function loadSettingChars() {
  const r = await api('/setting/current');
  if (r.status === 200 && r.data.ok) {
    const chars = r.data.setting?.characters || [];
    charSuggestions.value = chars
      .map(c => c.name || c.id)
      .filter(Boolean)
      .slice(0, 30);
  }
}

async function selectChapter(n) {
  if (isDirty.value && !window.confirm('当前章节有未保存的修改，切换将丢失。继续？')) {
    return;
  }
  currentN.value = n;
  sampleOpen.value = false;   // 面板绑当前章号，切章即收起，免得看着 A 章的面板改 B 章
  await loadCurrent();
}

async function loadCurrent() {
  const n = currentN.value;
  if (!n) return;
  const r = await api(`/outline/chapters/get?n=${n}`);
  if (r.status === 200 && r.data.ok) {
    current.value = r.data.content;
    rawContent.value = r.data.content;
    // 盘上指纹（2026-11-20）：保存时带回。中间被 CLI / 外部 Agent / 另一个窗口
    // 改过 → 服务端 409 拒收，不会把别人的改动整份盖掉。
    outlineMtime.value = (typeof r.data.mtime === "number") ? r.data.mtime : null;
    parseContent(r.data.content);
    isDirty.value = false;
  }
  await loadJudgeEvents(n);
}

// 章纲事件 + 作者已勾记录（轻读）。章纲刚存过就要重拉：事件列表可能变了。
async function loadJudgeEvents(n) {
  if (!n) { judgeEvents.value = []; judgeHint.value = ""; judgeClasses.value = []; return; }
  const r = await api(`/judge/events?chapter=${n}&outline=1`);
  if (r.status === 200 && r.data.ok) {
    judgeEvents.value = r.data.outline_events || [];
    judgeHint.value = r.data.event_hint || "";
    judgeMin.value = r.data.event_min || 2;
    judgeClasses.value = r.data.event_classes || [];
    judgeClassSource.value = r.data.event_class_source || "caliber";
  } else {
    // 判定引擎不可用（例如还没跑过回测）不该让人以为"这章没有事件"
    judgeEvents.value = [];
    judgeHint.value = "";
  }
}

// ---- 解析 ----
function parseContent(md) {
  const f = { title: '', events: [], roles: [], function: '', carryover: '', hook: '', optTail: '' };

  // 优化点尾块（讨论沉淀）必须先切出来单独存 —— 只渲染骨架字段的话，
  // 用户在结构化视图里改一次保存，讨论成果就被静默删掉了（2026-10-18 修）。
  // 与后端 utils/chapter_blueprint.split_opt_sections 同一契约：从第一个
  // `## 【优化点` 起到文件尾都是优化点区，原样保留（含 <!--opt-anchor --> 注释）。
  let skeleton = md;
  const om = md.match(/^##\s*【优化点/m);
  if (om) {
    const idx = md.search(/^##\s*【优化点/m);
    skeleton = md.slice(0, idx);
    f.optTail = md.slice(idx).replace(/\s+$/, '');
  }

  // 标题
  const tm = skeleton.match(/^#{1,2}\s*第?\s*\d*\s*章?\s*(.+?)\s*$/m);
  if (tm) f.title = tm[1].trim();

  // 核心事件
  const em = skeleton.match(/-\s*核心事件[：:]\s*\n((?:\s*\d+[.、]\s*.+\n?)*)/);
  if (em) {
    const items = [...em[1].matchAll(/^\s*\d+[.、]\s*(.+?)\s*$/gm)];
    f.events = items.map(m => m[1].trim());
  }

  // 涉及角色
  const rm = skeleton.match(/-\s*涉及角色[：:]\s*(.+)/);
  if (rm) {
    f.roles = rm[1].split(/[；;、,，]\s*/).map(s => s.trim()).filter(Boolean);
  }

  // 功能
  const fm = skeleton.match(/-\s*功能[：:]\s*(.+)/);
  if (fm) f.function = fm[1].trim();

  // 衔接
  const cm = skeleton.match(/-\s*衔接[：:]\s*([\s\S]*?)(?=\n## |\n- |\Z)/);
  if (cm) {
    let raw = cm[1].trim();
    if (raw.includes('钩子')) {
      const parts = raw.split(/钩子[：:]?\s*/);
      f.carryover = parts[0].trim().replace(/[；;。]+$/, '');
      f.hook = parts[1]?.trim() || '';
    } else {
      f.carryover = raw.replace(/[；;。]+$/, '');
    }
  }

  form.value = f;
}

// ---- 渲染 ----
function renderContent() {
  const f = form.value;
  if (!f.title) return '';

  const lines = [`## ${f.title}`, ''];

  if (f.events.length) {
    lines.push('- 核心事件：');
    f.events.forEach((ev, i) => lines.push(`  ${i + 1}. ${ev}`));
    lines.push('');
  }

  if (f.roles.length) {
    lines.push(`- 涉及角色：${f.roles.join('；')}`);
    lines.push('');
  }

  if (f.function) {
    lines.push(`- 功能：${f.function}`);
    lines.push('');
  }

  if (f.carryover || f.hook) {
    let carry = f.carryover.replace(/[；;。]+$/, '');
    let hook = f.hook ? `钩子——${f.hook}` : '';
    lines.push(`- 衔接：${[carry, hook].filter(Boolean).join('；')}`);
    lines.push('');
  }

  // 优化点尾块原样拼回（讨论沉淀，只追加不覆盖）—— 少了这几行，
  // 用户在结构化视图保存一次就把讨论成果删了（2026-10-18 修）。
  if (f.optTail) {
    lines.push('');
    lines.push(f.optTail);
    lines.push('');
  }

  return lines.join('\n');
}

// ---- 操作 ----
function addEvent() {
  form.value.events.push('');
  markDirty();
}

function removeEvent(i) {
  form.value.events.splice(i, 1);
  markDirty();
}

function addRole() {
  const v = roleInput.value.trim();
  if (v && !form.value.roles.includes(v)) {
    form.value.roles.push(v);
    markDirty();
  }
  roleInput.value = '';
}

function removeRole(i) {
  form.value.roles.splice(i, 1);
  markDirty();
}

function addSuggestedRole(name) {
  if (!form.value.roles.includes(name)) {
    form.value.roles.push(name);
    markDirty();
  }
}

function markDirty() {
  isDirty.value = true;
  if (currentN.value) dirty.value[currentN.value] = true;
}

// ---- 讨论（P0-1 简报投递）----
/* 打包本章讨论任务书到剪贴板。用户切到 Agent 桌面端粘贴即可开聊 —— 复用他已
   有的讨论端（多轮记忆、能真读文件、能跑体检），不在墨坊里重造一个聊天框。
   任务书自包含：章大纲 + 相关角色设定 + 上一章末尾 + 本章初稿 + 滚动摘要 +
   提交方式与禁止项。结论经 POST /outline/discussion/apply 落提案，用户回墨坊在
   改稿审核页批准才写回大纲 —— 讨论发生在哪都行，落地与审批固定在这。

   ⚠️ 意见输入**不能用 window.prompt** —— Electron 禁用原生对话框，prompt()
   恒返回 null，函数会静默退出（用户点了没反应）。改用内联 textarea 弹层。 */
const discussOpen = ref(false);
const discussNote = ref('');
const discussBusy = ref(false);

function openDiscuss() {
  if (!currentN.value) return;
  discussNote.value = '';
  discussOpen.value = true;
}
async function discussThisChapter() {
  if (!currentN.value || discussBusy.value) return;
  const note = discussNote.value.trim();
  discussBusy.value = true;
  try {
    const q = '/outline/discussion/brief?n=' + currentN.value
      + (note ? '&note=' + encodeURIComponent(note) : '');
    const r = await api(q);
    if (r.status !== 200 || !r.data.ok) {
      say('打包失败: ' + (r.data.error || r.data.message || r.status));
      return;
    }
    await copyToClipboard(r.data.brief);
    discussOpen.value = false;
    say(`已复制第 ${currentN.value} 章讨论任务书（${r.data.chars} 字）—— `
      + '粘贴给你的 Agent 即可开聊；结论会作为提案回到“改稿审核”页等你批准');
  } catch (e) {
    say('打包失败: ' + (e.message || e));
  } finally {
    discussBusy.value = false;
  }
}

// ---- 保存 ----
async function save() {
  if (!currentN.value) return;
  let content;
  if (rawMode.value) {
    content = rawContent.value;
    if (!content.includes('核心事件')) return say('缺少“核心事件”字段');
    if (!content.includes('涉及角色')) return say('缺少“涉及角色”字段');
  } else {
    if (!form.value.title.trim()) return say('章节名不能为空');
    if (!form.value.events.length) return say('至少一条核心事件');
    if (!form.value.roles.length) return say('至少一个涉及角色');
    content = renderContent();
  }

  saving.value = true;
  try {
    const payload = { n: currentN.value, content };
    if (outlineMtime.value !== null) payload.expected_mtime = outlineMtime.value;
    const r = await api('/outline/chapters/save', 'POST', payload);
    if (r.status === 409) {
      say('盘上这份分章大纲已被改过（外部 Agent / 另一个窗口 / CLI），这次没保存。'
          + '点章节名重新读盘上那版，或复制你的改动后再重读。');
    } else if (r.status === 200 && r.data.ok) {
      say('已保存');
      isDirty.value = false;
      dirty.value[currentN.value] = false;
      // 刷新列表（标题可能变了）
      await loadList();
      // 章纲改了 → 核心事件可能增删 → 勾选区要跟着变
      await loadJudgeEvents(currentN.value);
    } else {
      say('保存失败: ' + (r.data.error || r.status));
    }
  } catch (e) {
    say('保存失败: ' + e.message);
  } finally {
    saving.value = false;
  }
}

// 提示通道（2026-10-31 修）：App.vue 监听的是 `@toast="say"`，但这里一直往
// `window._bpToast` 写 —— 而那个全局**从未被赋值**。结果“已保存 / 保存失败 /
// 缺少核心事件”全部静默：用户点了保存看着没反应（其实存了）。
function say(msg) {
  emit("toast", msg);
}

function onSampleEvent(kind) {
  // 分支样例面板事件（第 4 件）：提交落提案后，这一章的大纲**没有**变（要等
  // 你在“改稿审核”页批准），所以这里只提示，不重载当前章 —— 重载会把你正在
  // 编辑的未保存内容冲掉。
  if (kind === "sample_submitted") {
    say("方向样例已变成提案 —— 去“改稿审核”页批准后生效");
  }
}

// ---- 初始化 ----
onMounted(async () => {
  await loadList();
  await loadSettingChars();
});

// 监听 raw 模式切换时同步
watch(rawMode, (v) => {
  if (v && current.value) {
    // 切换到 raw：用当前 rawContent（可能是用户刚编辑的）
  } else if (!v && currentN.value) {
    // 切回结构化：从 rawContent 解析
    parseContent(rawContent.value);
  }
});
</script>
