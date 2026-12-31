<script setup>
// “关于”弹窗（发布级必备）：版本 / 运行环境 / 数据位置 / 快速上手 / 许可与链接。
// 入口：左上角 LOGO 或应用名点击；命令面板“关于绒花墨坊”。
import { ref, watch } from "vue";

import { humanError } from "./humanError.js";
import UiButton from "./components/ui/UiButton.vue";
const props = defineProps({
  open: { type: Boolean, default: false },
  api: { type: Function, required: true },   // App.vue 的 api(path, method, body)
  book: { type: String, default: "" },
});
const emit = defineEmits(["close", "goto", "disclaimer"]);

const info = ref(null);
const loading = ref(false);
const err = ref("");
const app = ref(null);   // Electron 侧信息（打包版才有，浏览器预览为 null）

// Electron/Chrome 版本从 UA 里取（Electron 的 UA 自带 Electron/x.y.z）
const ua = navigator.userAgent || "";
const uaMatch = (re) => (ua.match(re) || [])[1] || "-";
const electronVer = uaMatch(/Electron\/([\d.]+)/);
const chromeVer = uaMatch(/Chrome\/([\d.]+)/);
const isElectron = !!window.mofangAPI;

async function load() {
  loading.value = true;
  err.value = "";
  try {
    // 2026-12-06：原来只有 `await props.api(...)` —— 后端没起/请求挂着时，
    // 这个 Promise 永远不 settle，界面就永远停在“读取中…”，用户以为弹窗坏了。
    // 现在给 8 秒上限，并把失败原因说清楚（不是“未知错误”）。
    const r = await Promise.race([
      props.api("/about"),
      new Promise((_resolve, reject) =>
        setTimeout(() => reject(new Error("8 秒内没有响应")), 8000)),
    ]);
    if (r && r.status === 200 && r.data?.ok) info.value = r.data;
    else err.value = humanError(r || {}, "");
  } catch (e) {
    err.value = "读不到运行信息（" + (e?.message || e) + "）—— 看右下角是不是“未连接”，"
      + "或桌面端/后台服务没起";
  } finally {
    loading.value = false;
  }
  // Electron 侧信息（可选）：打包版能拿到真实 Electron 版本与用户数据目录
  if (window.mofangAPI?.appAbout) {
    try {
      app.value = await window.mofangAPI.appAbout();
    } catch (e) { app.value = null; }
  }
}

watch(() => props.open, (v) => { if (v) load(); });

function openDir(rel) {
  if (!window.mofangAPI?.openArtifact) return;
  window.mofangAPI.openArtifact(rel).then((r) => {
    if (!r.ok) alert("打不开：" + (r.error || ""));
  });
}

function openExternal(url) {
  if (window.mofangAPI?.openExternal) window.mofangAPI.openExternal(url);
}

// 平台名：后端给的是 Node 的 process.platform（win32 / darwin / linux），那是给代码看的。
// 2026-11-20：界面上只该出现用户认得的名字；认不得的原样显示，不猜。
function osName(p) {
  const k = String(p || "").toLowerCase();
  const hit = { win32: "Windows", darwin: "macOS", linux: "Linux" }[k];
  return hit || (p || "—");
}

// ---------- 版本更新（与设置页共用主进程 IPC，判定口径只有一处） ----------
// 以前“关于”里只有“下载新版本”外链 —— 用户找不到“检查更新”，
// 会以为这功能被砍了。这里补上，并把失败原因说清楚（不再只显示一行错误码）。
const updStatus = ref("");
const updChecking = ref(false);

// 每次重新打开都清掉上一次的检查结果（避免显示陈旧提示）
watch(() => props.open, (v) => { if (v) updStatus.value = ""; });

async function checkUpdate() {
  if (!window.mofangAPI?.updaterCheck) {
    updStatus.value = "当前为浏览器预览，不支持自动更新";
    return;
  }
  try {
    const st = await window.mofangAPI.updaterStatus();
    if (st?.dev) {
      updStatus.value = "开发模式不支持自动更新（仅安装版可用）";
      return;
    }
    if (st && st.initialized === false) {
      updStatus.value = "本机未启用自动更新，请用“下载新版本”";
      return;
    }
    updChecking.value = true;
    updStatus.value = "正在检查…";
    const r = await window.mofangAPI.updaterCheck();
    if (r?.ok) {
      const v = r.version || "", cur = r.currentVersion || "";
      updStatus.value = (v && cur && v !== cur)
        ? `发现新版本 ${v}（正在下载，完成后可重启安装）`
        : `已是最新版本（v${cur || "?"}）`;
    } else if (r?.noUpdate) {
      updStatus.value = r.error || "暂无更新（当前已是最新版本）";
    } else {
      updStatus.value = "检查失败：" + ((r && r.error) || "未知错误");
    }
  } catch (e) {
    updStatus.value = "检查失败：" + String((e && e.message) || e);
  } finally {
    updChecking.value = false;
  }
}

const STEPS = [
  { t: "放素材", d: "设定卡进 materials/raw/；随手写的碎片进 materials/original_scraps/" },
  { t: "建项目", d: "“项目”页签 →“＋ 新建项目”（书名/类型/章数，自动归档旧项目）" },
  { t: "跑流水线", d: "“流水线”→“执行下一步”（Space）；审批门在“收件箱”" },
  { t: "验收交付", d: "审稿逐条决策 → 校对体检 → 导出 Word 成品" },
];
</script>

<template>
  <div v-if="open" class="drawer-mask" @click.self="$emit('close')">
    <div class="dialog about-dlg">
      <div class="about-head">
        <span class="brand-mark">绒</span>
        <div>
          <div class="about-title">绒花墨坊<span class="about-ver">v{{ app?.version || info?.version || "…" }}</span></div>
          <div class="meta">基于 AI 的长篇小说创作工具</div>
        </div>
        <span class="spacer"></span>
      </div>

      <div class="about-scroll">
        <div v-if="loading" class="empty">读取中…</div>
        <div v-else-if="err" class="meta" style="color: var(--bad);">
          读取版本信息失败：{{ err }}（后端未连接时属正常）
        </div>

        <template v-else-if="info">
          <p class="about-lead">
            输入混沌素材，输出结构化长篇小说（Markdown → Word）：八阶段流水线自主执行，
            你只保留审批权（暂停 / 打回 / 重跑），每一笔都记账，花超了会自动停。
          </p>

          <h4 class="about-h">快速上手</h4>
          <ol class="about-steps">
            <li v-for="s in STEPS" :key="s.t"><b>{{ s.t }}</b><span>{{ s.d }}</span></li>
          </ol>

          <h4 class="about-h">运行环境</h4>
          <table class="cost-table">
            <tbody>
              <tr><td style="width:130px;">绒花墨坊</td><td>v{{ app?.version || info.version }}</td>
                  <td style="width:110px;">Python</td><td>{{ info.python }}</td></tr>
              <tr><td>Electron</td><td>{{ app?.electron || (isElectron ? electronVer : "（浏览器预览）") }}</td>
                  <td>平台</td><td>{{ osName(info.platform) }}</td></tr>
              <tr><td>Chromium</td><td>{{ app?.chrome || chromeVer }}</td>
                  <td>当前项目</td><td>{{ book || "（未命名）" }}</td></tr>
              <tr><td>运行方式</td>
                  <td>{{ app ? (app.packaged ? "安装版（打包）" : "源码运行") : "浏览器预览" }}</td>
                  <td>API 端口</td><td>{{ app?.apiPort || 8765 }}</td></tr>
            </tbody>
          </table>

          <h4 class="about-h">数据位置（全部在本机，不上传）</h4>
          <div class="about-path">
            <div class="ap-row" :title="info.project_root">
              <span class="ap-label">你的项目</span>
              <span class="ap-hint">书名、类型、每章字数</span>
              <UiButton @click="openDir('config/project.yaml')">打开</UiButton>
            </div>
            <div class="ap-row" :title="info.data_dir">
              <span class="ap-label">写作内容</span>
              <span class="ap-hint">素材、大纲、章节、设定集</span>
              <UiButton @click="openDir('data/books')">打开</UiButton>
            </div>
            <div class="ap-row" :title="info.output_dir">
              <span class="ap-label">成品输出</span>
              <span class="ap-hint">导出的 Word 与 Markdown</span>
              <UiButton @click="openDir('output')">打开</UiButton>
            </div>
            <div v-if="app?.userDataDir" class="ap-row" :title="app.userDataDir">
              <span class="ap-label">配置与缓存</span>
              <span class="ap-hint">程序自己的设置，不用手动改</span>
              <span style="width:52px;"></span>
            </div>
          </div>
          <div class="meta">
            · 数据全在本机：程序会自动留快照与章节备份，改坏了能找回；除了交给 DSH 去调模型，不向外发送任何内容<br>
            · 墨坊不存 API Key（模型与凭据都由 DSH 管）；Obsidian 设定库是只读的
          </div>

          <h4 class="about-h">版本更新</h4>
          <div class="about-links">
            <UiButton @click="checkUpdate" :disabled="updChecking">
              {{ updChecking ? "检查中…" : "检查更新" }}
            </UiButton>
            <UiButton @click="openExternal(info.repo + '/releases')">下载新版本</UiButton>
          </div>
          <div class="meta" style="margin-top: 6px;">
            {{ updStatus || `当前 v${app?.version || info?.version || "…"}；检查更新需要能访问 GitHub Releases` }}
          </div>

          <h4 class="about-h">许可与链接</h4>
          <div class="about-links">
            <UiButton @click="openExternal(info.repo)">GitHub 仓库</UiButton>
            <UiButton @click="openExternal(info.repo + '/releases')">下载新版本</UiButton>
            <UiButton @click="openExternal(info.repo + '/blob/main/LICENSE')">开源许可（MIT）</UiButton>
            <UiButton @click="openExternal(info.repo + '/issues')">问题反馈</UiButton>
            <UiButton @click="$emit('disclaimer')" title="AI 订阅合规 / 内容权属 / 风险自担 · 首次使用需确认">免责声明</UiButton>
            <UiButton @click="$emit('close'); $emit('goto', 'settings')">打开设置</UiButton>
          </div>
          <div class="meta" style="margin-top: 8px;">
            © 2026 暮雨（MUYU46548）。本程序以 MIT 许可发布；内置第三方组件：
            Electron（MIT）、Vue 3（MIT）、python-docx（MIT）、lxml（BSD-3）、PyYAML（MIT）、pdfminer.six（MIT），
            完整清单见仓库 THIRD-PARTY.md。
          </div>
        </template>
      </div>

      <div class="dialog-actions">
        <span class="meta">绒花墨坊 v{{ app?.version || info?.version || "…" }}</span>
        <span class="spacer"></span>
        <UiButton @click="$emit('close'); $emit('goto', 'pipeline')">前往流水线</UiButton>
        <UiButton variant="primary" @click="$emit('close')">关闭</UiButton>
      </div>
    </div>
  </div>
</template>
