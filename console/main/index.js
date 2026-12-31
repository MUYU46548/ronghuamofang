// 绒花墨坊桌面控制台 — Electron 主进程
const { app, BrowserWindow, ipcMain, shell, Menu, dialog, Notification } = require("electron");
app.disableHardwareAcceleration();
const { spawn, spawnSync } = require("child_process");
const crypto = require("crypto");
const path = require("path");
const fs = require("fs");
const { shouldGuardClose, closeAskTimedOut, killTreeArgv,
        shouldRetryPortProbe, parseNetstatListeningPids,
        MAX_PORT_PROBE_RETRIES } = require("./quitGuard");
// 抢端口前的"能不能杀"判据（2026-11-20）：纯函数模块，node 可直测
const { decidePortTakeover, takeoverDetail, shouldKeepWaiting,
        decideStartupPort, isOursProcess } = require("./portTakeover");
// 审批门一次性迁移（2026-11-24）：纯函数模块，node 可直测
const { migrateRequireApproval } = require("./gateMigrate");
const { planCaliberAlign, alignCaliberText } = require("./caliberMigrate");
// 提示词升级判据（2026-11-28）：纯函数，node 可直测。见 main/promptRefresh.js 头注释。
const promptRefreshMod = require("./promptRefresh");
// 项目根显式解析（2026-10-04 Step 4c 根修）：纯函数模块，node 可直测
const { configFileFor, resolveProjectRoot, persistRoot } = require("./project-root");
// 外部应用落点探测（2026-12-23 · 卡 9997f63c）：按环境根动态探测，不写死本机路径
const appProbe = require("./appProbe");

// ---------------------------------------------------------------------------
// 退出守卫状态（2026-10-03：修“关不掉”）
//
// 旧实现把退出确认挂在渲染进程的 window.beforeunload 上，触发条件含
// “有 stage 是 done 但未审批”= 审批门的长期正常状态 → 每次关窗都弹
// Chromium 原生框；该框可能跑到窗口后面、或被 Esc 吃掉 → 用户以为"关不掉"。
// 现在：渲染进程只上报 busy，**主进程**决定拦不拦，确认走应用内对话框，
// 并且永远有看门狗兜底（宁可丢掉一次确认，也不能把用户关在应用里）。
// ---------------------------------------------------------------------------
let rendererBusy = false;      // 渲染进程上报：有运行中 job / 未审批阶段
let isQuitting = false;        // 用户已确认退出或已在退出流程中
let lastCloseAskAt = 0;        // 上次询问时间（连点合并）
let closeAskTimer = null;      // 看门狗定时器
let closeAskAnswered = false;  // 渲染进程已回执（确认框已接手）→ 看门狗退场
let updateInstalling = false;  // 正在装更新（此时不许硬退出）
let confirmOnExit = true;      // 退出必确认（默认开；设置页可关，存 console-settings.json）

// ---------------------------------------------------------------- GUI 来源 token（2026-10-06 红队修复）
// 为什么要有：受保护写入端点（审批/打回/归档增删改/止烧阈值/Agent 模式）原先只认
// `X-Mofang-Source: gui` 这个**客户端自述头**，任何本机进程（curl / 外部 Agent）
// 随手加一个就能绕过全部守卫 —— 实测伪造后 /project/archive/delete 返回 200 真删成功。
// 现改为双因子：来源头 + 本 token。token 由主进程生成，只有两条出口：
//   ① spawn nf_api 时经 env `NF_GUI_TOKEN` 注入（Python 侧校验）；
//   ② 渲染层经 IPC `gui-token:get` 取得，随请求头 `X-Mofang-Token` 带上。
// 外部 Agent 走 HTTP 拿不到它（在主进程内存里），伪造来源头无用。
// 每次启动重新生成 → 会话级，不落盘、不持久化（泄漏也只影响当次会话）。
const guiToken = crypto.randomBytes(32).toString("hex");

// 退出确认设置持久化（userData/console-settings.json；损坏/缺失视为默认开）
function readConsoleSettings() {
  try {
    return JSON.parse(fs.readFileSync(
      path.join(app.getPath("userData"), "console-settings.json"), "utf8")) || {};
  } catch (e) { return {}; }
}
function writeConsoleSettings(patchObj) {
  try {
    fs.mkdirSync(app.getPath("userData"), { recursive: true });
    fs.writeFileSync(
      path.join(app.getPath("userData"), "console-settings.json"),
      JSON.stringify({ ...readConsoleSettings(), ...patchObj }, null, 2));
    return true;
  } catch (e) { console.error("[console] 写设置失败:", e && e.message); return false; }
}

function killTree(pid) {
  /** 杀整棵进程树（Windows 用 taskkill /T，连孙子一起）。返回是否失败。 */
  const spec = killTreeArgv(pid, process.platform);
  if (!spec) return false;
  try {
    spawnSync(spec.argv[0], spec.argv.slice(1), { windowsHide: true, timeout: 10000 });
    return true;
  } catch (e) {
    console.error("[console] killTree failed:", e && e.message);
    return false;
  }
}

function askRendererToClose() {
  /** 拦住关窗 → 问渲染进程（应用内确认框）。同时启动看门狗。 */
  lastCloseAskAt = Date.now();
  closeAskAnswered = false;
  if (!mainWindow || mainWindow.isDestroyed()) { forceQuit("no-window"); return; }
  try { mainWindow.webContents.send("app:close-requested"); }
  catch (e) { console.error("[console] send close-requested failed:", e && e.message); }
  if (closeAskTimer) clearTimeout(closeAskTimer);
  const askedAt = lastCloseAskAt;
  // 看门狗：渲染进程挂了/在 reload/根本没接这个通道 → 到点强制退出。
  closeAskTimer = setTimeout(() => {
    if (!isQuitting && closeAskTimedOut({ askedAt, now: Date.now(),
                                          acked: closeAskAnswered })) {
      console.error("[console] 关窗确认超时（渲染进程未应答）→ 强制退出");
      forceQuit("ask-timeout");
    }
  }, 5000);
}

function forceQuit(why) {
  /** 无条件退出：先杀整棵树，再硬退（任何异常都不许挡住退出）。 */
  console.log("[console] forceQuit:", why);
  isQuitting = true;
  if (closeAskTimer) { clearTimeout(closeAskTimer); closeAskTimer = null; }
  stopApi();
  try { app.exit(0); } catch (e) { process.exit(0); }
}

// 自动更新（生产模式 + 非 portable 模式）
let autoUpdater = null;
let updateAvailable = false;
let updateDownloaded = false;

function setupAutoUpdater() {
  if (process.env.NODE_ENV === "development") return;
  // 未打包（源码直跑 electron .）时自动更新没有意义，且 electron-updater 会打印
  // "Skip checkForUpdates because application is not packed" 这类干扰日志
  if (!app.isPackaged) return;
  if (process.windowsStore || process.env.PORTABLE_EXEC_DIR) return;
  try {
    const { autoUpdater: au } = require("electron-updater");
    autoUpdater = au;
    autoUpdater.autoDownload = true;
    autoUpdater.autoInstallOnAppQuit = true;
    autoUpdater.allowDowngrade = false;
    autoUpdater.logger = console;

    autoUpdater.on("checking-for-update", () => {
      console.log("[updater] checking for updates...");
    });
    autoUpdater.on("update-available", (info) => {
      console.log("[updater] update available:", info.version);
      updateAvailable = true;
      if (mainWindow) {
        mainWindow.webContents.send("updater", {
          type: "update-available",
          version: info.version,
          releaseNotes: info.releaseNotes,
        });
      }
    });
    autoUpdater.on("update-not-available", () => {
      console.log("[updater] already up to date");
      // 主动回推：主动检查后若“没有新版本”，只靠 checkForUpdates() 的返回值
      // 前端拿不到结论（结果对象不可序列化），必须走事件
      if (mainWindow) {
        mainWindow.webContents.send("updater", {
          type: "no-update",
          message: `已是最新版本（v${app.getVersion()}）`,
        });
      }
    });
    autoUpdater.on("download-progress", (progress) => {
      console.log(`[updater] downloading ${progress.percent.toFixed(1)}%`);
      if (mainWindow) {
        mainWindow.webContents.send("updater", {
          type: "download-progress",
          percent: progress.percent,
          bytesPerSecond: progress.bytesPerSecond,
        });
      }
    });
    autoUpdater.on("update-downloaded", (info) => {
      console.log("[updater] update downloaded, installs on quit");
      updateDownloaded = true;
      if (mainWindow) {
        mainWindow.webContents.send("updater", {
          type: "update-downloaded",
          version: info.version,
        });
      }
    });
    autoUpdater.on("error", (err) => {
      const msg = err.message || "";
      if (msg.includes("404") || msg.includes("no published versions")) {
        console.log("[updater] no update available (no GitHub release found)");
        // 404 = 暂无发布，不把完整 HTTP 响应体发给前端（避免用户看到巨大错误）
        if (mainWindow) {
          mainWindow.webContents.send("updater", {
            type: "no-update",
            message: "暂无更新（当前已是最新版本）",
          });
        }
      } else {
        console.error("[updater] error:", msg.slice(0, 120));
        if (mainWindow) {
          mainWindow.webContents.send("updater", {
            type: "error",
            message: msg.slice(0, 200),
          });
        }
      }
    });
  } catch (e) {
    console.error("[updater] init failed:", e.message);
  }
}

// 双轨路径：打包态 vs 源码态
const isPackaged = app.isPackaged;
const ROOT = isPackaged
  ? path.join(process.resourcesPath, "payload")
  : path.resolve(__dirname, "..", "..");
const PY = isPackaged
  ? path.join(process.resourcesPath, "runtime", "python", "python.exe")
  : path.join(ROOT, ".venv", "Scripts", "pythonw.exe");
const API_PORT_DEFAULT = 8765;
// 2026-11-24：8765 不再是写死的唯一解。若被**别人的程序**占着，启动时换到 8770+ 的空闲端口
// （陌生进程一个都不碰，见 portTakeover.decideStartupPort）；
// 只在“占用者是我们自己的 nf_api / 正在跑的流水线”时才仍用 8765 走老路（问一句或等它写完）。
let API_PORT = API_PORT_DEFAULT;

// 工作区目录（可写）—— 默认值**按态分流**：
//   打包态 → %APPDATA%\绒花墨坊\workspace
//            用户可写、与安装目录解耦，升级不丢数据；便携版不放 temp
//            （每次解压路径不同 + 旧进程锁目录 = 端口冲突）
//   源码态 → 项目根 ROOT
//            **开发即用项目数据**：data/ materials/ config/ .env 全部直读，
//            改了 scripts/ 立即生效。
//            此前源码态也走 appdata，后果是“改项目代码零生效 + 界面看到的是
//            一个空壳工作区（书名待填写 / 暂无素材 / API 未配置）”，开发时
//            完全无法自测，且不报任何错（2026-09-23 排查）。
//
// ⚠️ 2026-10-04 根修（修复单 Step 4c）：默认值之上还有**显式配置**层 ——
// 项目根优先由 --project-root 启动参数 / NF_ROOT 环境变量 / 记忆配置文件决定
// （实现与优先级见 project-root.js），消除“安装版 GUI 无条件指 %APPDATA%
// 工作区 → 与 orchestrator 源码树静默分裂”（双 progress.json、审批门不可见、
// GUI 批准落空 —— 本轮试写事故 P0 病根）。解析结果连同来源
// （source=cli|env|config|default）打启动日志，**无静默回退**。
function defaultWorkspaceDir() {
  if (!isPackaged) return ROOT;
  return path.join(app.getPath("appData"), "绒花墨坊", "workspace");
}

let projectRootResolved = null;   // { root, source } —— 解析一次，进程内恒定

function resolveAndRememberProjectRoot() {
  const cliRoot = app.commandLine.hasSwitch("project-root")
    ? app.commandLine.getSwitchValue("project-root") : "";
  const envRoot = process.env.NF_ROOT || "";
  const cfgFile = configFileFor(app.getPath("appData"));
  const hit = resolveProjectRoot({
    cliRoot, envRoot, configFile: cfgFile, defaultDir: defaultWorkspaceDir(),
    log: console.log, warn: console.warn,
  });
  if (cliRoot && hit.source === "cli") {
    // “启动参数记住项目根”：写进配置文件，下次启动不再需要参数
    if (persistRoot(cfgFile, hit.root, fs)) {
      console.log("[console] projectRoot 已记住 →", cfgFile);
    } else {
      console.warn("[console] projectRoot 记忆写入失败（本次运行仍生效）:", cfgFile);
    }
  }
  projectRootResolved = hit;
  return hit;
}

function getWorkspaceDir() {
  if (!projectRootResolved) resolveAndRememberProjectRoot();
  return projectRootResolved.root;
}

function getWorkspaceSource() {
  getWorkspaceDir();
  return projectRootResolved.source;
}

// 种子版本号。**改动 payload 内容（scripts/ 或 prompts/）时必须 +1**，
// 否则老用户永远拿不到新代码 —— 见下方 seedWorkspace() 的升级刷新逻辑。
//
// 历史：本轮（2026-09-19）之前 seedWorkspace() 在 .seeded 存在时直接 return，
// 于是“只在首次安装时播种”变成了“永远不再更新”。桌面端用户升级 App 后
// workspace 里跑的还是旧版 orchestrator/stage*/prompts，而 config/ 下的
// system.yaml 又是新的 → 新配置撞旧代码，各种诡异失败且无法从 UI 诊断。
//
// v3（2026-09-23）：payload 内 scripts/ 有实质变更 —— nf_api_domains/misc.py
//   新增 costs/rates 端点、nf_api_domains/project.py 修 Agent 模式签名、
//   utils/cost_tracker.py 增自定义定价读写。按上面的规则 +1，
//   否则已装 0.3.0 的用户升级后 ws 里跑的仍是旧后端。
//
// v4（2026-09-29，①执行单 v2.2）：payload 内 scripts/ + prompts/ 再次实质变更 ——
//   utils/validator.py 解析层容错、utils/llm_client.py 的 reasoning-JSON 捞回与
//   segment 指令移尾、stage2 锚点闸门、orchestrator 质量闸门、nf_mcp 补两把钥匙 +
//   分层指引、stage5 输入构造修复。**必须在 electron-builder 之前 bump**：
//   SEED_VERSION 会被编进 main/index.js（→ app.asar），而 payload 是 electron-builder
//   的 extraResources 在 dist 时从活的 ../scripts、../prompts 现拷的。
//   顺序反了（先 dist 再 bump）→ 装出来的包 SEED_VERSION 还是旧值，用户永远不会刷新。
// v5（2026-09-29 同日，第二批）：payload 再次变更 —— scripts/nf_api.py 的 CORS
//   预检放行 `X-Mofang-Source`（前端每次都发这个头，原先 Allow-Headers 只列了
//   Content-Type → 非 Electron 的浏览器上下文里所有请求被拦）。
//   仍遵守同一条顺序纪律：**先 bump 再 electron-builder**。
// v6（2026-09-29 同日，第三批）：payload 再变 —— `/state` 的 progress.json 改经 ROOT 解析、
//   `--root` 解析加 resolve()、`/about` 版本改“ROOT 优先 → 代码仓库兜底”、
//   `progress_manager` 损坏时不再静默降级（告警 + 留原件）。
//   仍遵守同一条顺序纪律：**先 bump 再 electron-builder**。
// v7（2026-09-29 同日，第四批）：定价批量导入上线 —— payload 新增
//   `POST /costs/rates/import`（后端 utils/cost_tracker 的解析/合并三层 + 域 handler），
//   renderer 侧定价面板加“批量导入”粘贴框。**先 bump 再 electron-builder**。
// v8（2026-09-30，第五批）：`--root` 路径纪律存量清理 —— payload 里
//   nf_api.py 的 12 处相对数据路径改经 ROOT（含 `GLOBAL`/`HISTORY_DIR` 由 _set_root 派生）、
//   nf_api_domains/outline.py 的体检路径。**先 bump 再 electron-builder**。
// v9（2026-09-30，第六批）：payload 新增 `scripts/nf_mcp_stdio_bridge.py`（MCP stdio 垫片，
//   执行单 ⑤前置步0），并在 nf_mcp.py 文件头补上垫片指引。**先 bump 再 electron-builder**。
// v10（2026-09-30，第七批）：垫片文件头里的配置示例改成 `<项目根>` 占位符（原来写的是
//   开发机绝对路径，不该入库），payload 因此再次变化。**先 bump 再 electron-builder**。
// v11（2026-09-30，同批收尾）：payload 新增 `scripts/nf_mcp_handshake_check.py`
//   （MCP 真机握手自检，用户可自己验证接入）、`scripts/nfctl.py` 的 `release-check` 子命令。
//   **先 bump 再 electron-builder**。
// v12（2026-10-01，第八批）：payload 多处变更 ——
//   · `utils/setting_schema.py` 新增 `is_locked` 公开入口（locked 判据单点复用）；
//   · `obsidian_bridge.py` 新增 `check_locked_violations`（locked 结构性违例：缺失/
//     丢锁定/改名）+ `locked` 子命令，`check_consistency` 把它从“未实现”移入“已实现”；
//   · `switch_book.py` 归档范围纳入 `config/` 与 `materials/`（换书不再丢配置与素材卡），
//     并保证归档后工作区仍有 `system.yaml` 与 `project.yaml` 骨架；
//   · `nf_api.py` 的 `/config/provider` 在切供应商后回报模型不匹配的 warning；
//   · `nfctl.py` 新增 `model-check` 子命令（换模型前的通道自检）；
//   · `cost_tracker.py` 补 LongCat 定价占位、`config/system.yaml` 预置 `longcat` provider。
//   **先 bump 再 electron-builder**。
// v13（2026-10-01，第九批）：payload 再变 ——
//   · `utils/template_loader.py`：缺模板时给可执行恢复方式 + 残留占位符告警；
//   · `proofread.py`：修 `load_template` 漏 `.md` 与占位符从未填充两处真 bug；
//   · `stage4_writing.py`：连续失败止损 + 章间预算熔断（`stage5_check` / `stage6_polish` 同步）；
//   · `nfctl.py` 的 `check` 增加提示词模板体检（清单从 `load_template()` 调用点反推）；
//   · 新增 `POST /env/set`（GUI 内写 API Key）与 `POST /prompts/restore`（模板回滚）。
// v14（2026-10-01，第十批）：payload 再变 —— 断点续跑的产物有效性判据
//   （`utils/verify_chapter.is_usable_output`：stage5 的 checked、stage6 的 refined
//   不再"文件存在就跳过"，空壳/残稿会被识别并重跑）。**先 bump 再 electron-builder**。
// v15（2026-10-01，第十一批）：第二轮系统审查的 11 处修复 ——
//   · `orchestrator.py` 后置钩子抽成 `_post_stage()`（"首次失败→重试成功"也要跑，
//     否则审稿门 review_after_stage4 会被跳过）；
//   · `stage3_chapter_outline.py` 断点判据复用 `check_chapter_outline`；
//   · `stage7_convert.py` 的 `merge_book` 逐章取优（不再只取第一个非空目录）+ 校验章数；
//   · `reject.py` 补 `data/outline/chapters`（stage3 自己的产物）与 `data/summaries`；
//   · `utils/cost_tracker.py` 修缓存 token 双重计价；
//   · `utils/verify_chapter.py` 的截断判据不再误伤“……”结尾；
//   · `snapshot.py` 恢复以"全部成功"为成功条件；
//   · `utils/progress_manager.py` 容忍"合法 JSON 但顶层不是对象"；
//   · `nf_api.py` 的 `build_state` 补顶层 `agent_mode`；
//   · `nf_mcp.py` 的 `nf_run_stage` 阶段上限改 7（与后端一致）；
//   · `nf_api.py` 的 GET 分发链加兜底（`do_GET` → `_do_GET_raw`）—— 任何 handler
//     抛异常此前会让请求**直接挂起**（socketserver 断连，无 400 无 500）；
//   · `nf_api_domains/refine.py` 两处裸相对路径改经 `api.ROOT`。
//   **先 bump 再 electron-builder**。
// v16（2026-10-06，第十二批）：payload 内 scripts/ + prompts/ 再次实质变更 ——
//   nf_mcp_stdio_bridge.py 自启动（代拉 nf_api + 项目根同链解析）、
//   prompts/agent_kickoff.md 新增（外部 Agent 启动提示词）。
//   **先 bump 再 electron-builder**。
// v17（2026-10-06，第十三批）：payload 内 scripts/ + prompts/ 再次实质变更 ——
//   · prompts/*.md 清除死字段 `model: hy3`（全项目无一处代码读它；真源是
//     config/system.yaml 的 model.*，三份副本同步）；utils/template_loader.py
//     文档同步 + 新增 tests/unit/test_prompt_frontmatter.py 防回潮；
//   · nf_api_domains/project.py 新增归档“查看/删除”三端点
//     （tree / file / delete，默认进回收站，agent 侧 403）+ nf_api 薄转发；
//   · switch_book.list_books 跳过 _trash；agent_guard 禁用名单加 /project/archive/delete。
//   **先 bump 再 electron-builder**。
// 2026-10-06：GUI 来源双因子（来源头 + 主进程 token）+ 版本号优先取 app.getVersion，
// 安装版不再显示“vdev”+ 退出必确认默认开。scripts/prompts/templates 均有实质变更。
// v19（2026-10-06，第十四批）：payload 内 prompts/agent_kickoff.md 实质变更 ——
//   新增“开发态 ≠ 客户端”三条红线（管线状态只 orchestrator 写 / 含 {{...}} 模板停下报告 /
//   声明工作态并不混用）。console/src/*（App.vue / AboutDialog.vue / style.css）再次变更 ——
//   设置页侧栏分类 + Agent 接入“让它自装”第三渠道 + 关于页清理“内部代号 NovelForge”。
//   **先 bump 再 electron-builder**。
// v20（2026-10-06，第十五批）：payload 内 scripts/ 实质变更 ——
//   · 新增 utils/interp_guard.py 解释器守卫：裸 python 缺 PyYAML 时 stderr 留痕
//     [py-guard] 自动切 venv 重跑（NF_PY_GUARD 防拉锯）；切不动 orchestrator 退 1
//     给可行动命令、nfctl check 转阻塞项“当前解释器”（--json stdout 不受污染）。
//   · orchestrator.py / nfctl.py 两入口挂守卫 + nfctl 自检新增解释器判据
//     （2026-10-06 试跑连炸五次的真根因：裸 python 缺 yaml 被误诊成 .venv 缺依赖）。
//   · tests/unit/test_interp_guard.py 20 断言（含“藏掉 yaml”反证）。
//   **先 bump 再 electron-builder**。
// v21（2026-10-07，第十六批）：payload 内 scripts/ 实质变更 ——
//   · nf_mcp_stdio_bridge.py：项目根解析补“注册表 User NF_ROOT”兜底 ——
//     长驻进程（Hermes 网关）的环境变量可能过期/缺失，与新起的 GUI 解析出
//     不同的数据根 → GUI 与 MCP 垫片双根分裂（2026-10-07 事故）。
//   · 随包新增 skills/（extraResources：技能卡随版本分发）。
//   · Electron 主进程（asar 内，不走种子）：8765 双绑接管 + 退出确认回执
//     （确认框不再被 5s 看门狗计时强退）。
// **先 bump 再 electron-builder**。
// v22（2026-10-07，第十七批，0.6.7 出厂/用户数据分治）：payload scripts 变更 ——
//   · 新增域模块 nf_api_domains/factory.py：`GET /factory/list`（出厂清单 + 样例
//     逐字节命中盘点，只读）与 `POST /factory/clean`（confirm 护栏 → 移进
//     data/books/_trash/factory__<时间戳>/，只动 materials/ 开头的路径）；
//   · 新增 utils/factory_manifest.py（sha256 / 清单读写 / 样例检测 / 清理硬边界）；
//   · agent_guard 禁用名单加 /factory/clean（只读 list 不拦，清理只许用户本人动手）；
//   · 同批 seedWorkspace 播种后写 data/state/factory_manifest.json（出厂清单）。
//   · 随包新增 examples/（extraResources → payload/examples，样例书成为比对真源）。
// **先 bump 再 electron-builder**。
// v25（2026-10-11，第十八批，0.6.10 用户可见三修）：payload scripts/prompts 变更 ——
//   · nf_api_domains/factory.py：新增 `current_sample_view()` 并随 /factory/list 回
//     `current`（当前书名 ↔ 样例书名，项目页“出厂测试项目”徽标据此点亮）；
//   · prompts/agent_kickoff.md：补“复制只取提示词正文”的人机分界说明；
//   · 前端（asar，不走种子）：项目页出厂徽标 / 启动提示词剥离说明书 /
//     阶段复制改任务简报（原样贴模板会被外部 Agent 按红线判“模板不是任务”停工）。
// **先 bump 再 electron-builder**。
// v97（2026-11-23，0.9.13）：payload 两处实质变更，都是**修错**不是加功能 ——
//   · scripts/utils/setting_brief.py：预算硬裁**真的会超预算**。提示行
//     "（另有 N 行未内联…）"原来在裁完正文之后才追加，自己不占预算，于是
//     "裁到 budget"实际是"budget + 提示行长度"；budget=120 实测 242（超 122）。
//     提示行里嵌 p.as_posix() 的绝对路径，长度可长可短 → 在边界附近**时红时绿**
//     （单测连跑 41 次全过、偶发一次报 242，差点被当成 flaky 放过去）。
//     现改为先预留提示行额度再裁，并对提示行本身做兜底截断；极小预算（1/5/20/60）
//     实测也不再越界。
//   · scripts/nfctl.py：① 测试临时根不再泄漏 —— 全仓 69 个测试文件用
//     tempfile.mkdtemp() 且从不清理，本机 %TEMP% 堆到 **46,188 个目录 / 8.6 GB**，
//     随后 e2e 报 net::ERR_NO_BUFFER_SPACE（句柄耗尽），被误当成"界面坏了"排查两轮。
//     现给测试子进程本轮专用 TMPDIR/TEMP/TMP，跑完整棵删除（69 个文件一行未改）；
//     ② `nfctl test --pattern` 不再崩 —— render_test_results 假定 errors 元素都是 dict，
//     窄跑路径会塞字符串，实测 AttributeError 让"只跑某个用例"完全不可用。
// 2026-12-30（0.12.0）→ 108：payload 实质变更：
//   · scripts/utils/setting_writeback.py：成品回写模板忠实性（frontmatter 块列表固定行 +
//     YAML 合法性硬检 + 引用块防嵌套）
//   · scripts/utils/fact_ledger.py / anchor_guard.py / qa.py：写前裁定卡、回归锚、问答
//   · scripts/nf_api_domains/canon_ledger.py + PreWritePanel.vue / WritebackPanel.vue
//   · console/src/help/18-writeback.md 等内置手册同步
// 2026-12-30（0.13.0）→ 110：payload 实质变更（OB35 后续缺口 P0-3 / P1-1 / P1-2 / P1-3 / P2-1 / P2-2）：
//   · scripts/utils：provenance / anchor_actions / lock_auth / author_voice / rewrite_audit（句级）/
//     canonical_doc / action_receipt / structure_warning / reader_stop / docx_punct 严格字体
//   · scripts：stage4 注入声纹与改稿回读、structure_warning 章前闸；stage7/post_misc 导出严格闸门 + 回执
//   · console/src：PreWritePanel 回归锚、RewriteAuditPanel 句级账、派生回执/结构预警文案与内置手册同步
// 2026-12-31（0.13.2）→ 112：DSH 插件层（问卷 1231 N1=C）：payload 实质变更 ——
//   · scripts/nf_api_domains/project.py：/whoami 增只读 desktop_present（桌面端启动时签发
//     NF_GUI_TOKEN = 在场；不含令牌值、不给写权限）—— DSH 插件据此修“桌面端开着却显示没开”
//   · scripts/utils/acceptance_line.py + scripts/nfctl.py acceptance：§5.9 验收参照线（问卷 N2=A）
//   · console/src/help/02-judge.md：作者向手册同步
// 2026-12-31（0.13.3）→ 113：payload 实质变更（对外文案清理 + 工作区 AI 说明）：
//   · prompts/workspace_ai.md（新）：给用户工作区根的 AGENTS.md（仅在工作区缺该文件时播种）
//   · scripts/utils/license.py + console/src/disclaimer.js：许可声明 v2.2（外部 Agent 描述校正）
//   · prompts/agent_kickoff.md：设置页名称 / 出厂审批门 2、4、6 等过期文案
// 2026-12-31（0.13.4）→ 114：payload 实质变更（成品回写向导：选路径 + 路径预检）：
//   · scripts/utils/setting_writeback.py：preview_batch_inputs（只读预检；不写盘、不调模型）
//   · scripts/nf_api_domains/writeback.py + scripts/nf_api.py：GET /writeback/preview
//   · console/src/WritebackPanel.vue：浏览按钮（系统文件/目录框）、选完当场预览、
//     记住上次路径 / 本机默认自动填、沙盒子目录在库内选并换算相对路径
//   · console/main/index.js：open-file-dialog 支持 defaultPath（初始目录，不改变返回语义）
// 2026-12-31（0.13.5）→ 115：payload 实质变更（DSH 默认模型跟随 + 成品回写进度/刷新）：
//   · scripts/utils/dsh_model_overlay.py（新）+ dsh_client.py / llm_client.py：每次调用读 DSH 桌面
//     当前 agent-default-model + 所选 provider 定义，以附加 --patch 给 headless（旧 opencode-go 401 根因）
//   · scripts/utils/setting_writeback.py：放行进度、并发 4 路生成草稿、错误带 stderr_tail
//   · console/src/WritebackPanel.vue：打开面板现读状态、生成/放行等待计时、放行已写 x/y + 进度条
//   · config/system.yaml：dsh.follow_dsh_default_model 默认 true
//   · console/src/App.vue / console/src/help/05-engine.md：文案同步（模型由 DSH 当前配置定）
// 2026-12-31（0.13.1）→ 111：首启收尾（卡 0131-新装首启收尾0130-实走-6）。payload 本身无实质变更
//   （改的是 console/src 首启交互 + 内置手册；随版本抬种子，让已装工作区做一次例行刷新并标记版本）：
//   · console/src/App.vue：许可后重拉字数区间 / 读不到不冒充 / 外部协作锁提示 /
//     向导与外部协作改应用内确认框 / 初始化后高级检查刷新 / 试写文案 / 订阅引擎预估不显示 ¥
//   · console/src/help/01-start.md、05-engine.md 与界面同源
// 2026-12-30（0.12.1）→ 109：payload 实质变更（发布卫生修复）：
//   · scripts/nfctl.py：打包核验新增 payload_config_leaks —— gitignored 的本机配置
//     （*.local.yaml / project.yaml / license_ack.json / history/）混进安装包一律 FAIL
//   · console/package.json：payload/config 排除上述本机文件（0.12.0 曾把作者的
//     system.local.yaml / writeback.local.yaml / project.yaml / history/ 发进安装包）
//   · console/main/index.js：配置播种逐文件过滤，缺 project.yaml 由随包 example 生成
// 2026-12-23（卡 9997f63c）→ 107：payload 实质变更：
//   · scripts/utils/app_probe.py（新）：按环境根动态探测 DSH 落点
//   · scripts/utils/dsh_client.py：resolve_dsh_bin 不再只查 LOCALAPPDATA
//   · scripts/nf_api_domains/dsh_diag.py：_dsh_asar_candidates 走 app_probe
const SEED_VERSION = 115;
// 历史：0.11.0 → 106（设定库绑定 + 从库同步，2026-12-06）：payload 实质变更 ——
                           //   · scripts/obsidian_integrate.py：merge_vault_into_setting（多库源 / 绝对路径备份 /
                           //     不写空 setting.json）+ merge_setting_from_vault(vault_data=)
                           //   · scripts/nf_api_domains/project.py：POST /setting/vault_merge
                           //   · scripts/nf_api.py：act_project_create(import_vault=) / /project/restore 带入
                           //   · scripts/nf_api_domains/vault_tools.py：候选分页 offset/limit/total/truncated
                           //   · scripts/nf_api_domains/vault_dirs.py：保存后清缓存（保存即生效）
                           //   · console/src/SettingVaultBar.vue（新）、VaultOrganizePanel 分页、NewProjectWizard 勾选
                           // 历史：0.10.1 → 105（设定查询四处修复）——
                           //   · scripts/utils/canon_qa.py：空工作区判 no_book（原来答“全书没有这个对象”，误导）
                           //   · scripts/nfctl.py：发版闸补上 leak_scan
                           //   · console/src/AskBookPanel.vue：改名“设定查询”、删写死示例、显示在查哪本书
                           //   · console/src/AboutDialog.vue：8 秒上限 + 失败原因（原来永远“读取中…”）
                           // 历史：0.10.0 → 104（考据问答 / 专名对账 / 成品标点闸）——
                           //   · scripts/utils/canon_qa.py、nf_api_domains/canon_qa.py、nf_api_domains/rewrite_audit.py
                           //   · scripts/utils/punct_fix.py、scripts/utils/docx_punct.py + scripts/stage7_convert.py
                           //   · scripts/utils/text_norm.py（嵌套直角引号按层级配对）
                           // 历史：0.9.18 → 103（流水线页外观收口）——
                           //   · scripts/nf_api_domains/selftest.py：体检“书名与章数”缺哪项说哪项。
                           //   · scripts/nf_api_domains/discuss_thread.py：/discuss/read 支持书级
                           //     （原来 int("book") 直接 400，写作讨论永远显示“没有内容”）；
                           //   · scripts/utils/discussion.py：新增 load_ai_payload（界面读最近一轮用量）；
                           //   · scripts/utils/license.py：条款升到 v2.0（免责声明重写，旧 ack 失效）；
                           //   · scripts/nf_api_domains/selftest.py：体检文案去黑话（provider/nf_api）；
                           //   · scripts/nfctl.py：打包核验按**包里真实版本**报，payload 清单补三份文件。
                           // 0.9.15 → 界面测试版（2026-12-02）：payload 实质变更，必须刷新已装工作区 ——
                           //   · scripts/utils/discuss_to_spec.py：新增（讨论定稿 → 规格书 brain，
                           //     补上“聊完还得再填一遍问卷”那段断点）；
                           //   · scripts/utils/facts.py：新增（materials/facts/ 事实依据注入 stage4）；
                           //   · scripts/nf_api_domains/briefing.py：新增 POST /briefing/merge-discuss；
                           //   · scripts/nf_api_domains/chapters.py：_layer_label 把 raw/checked/refined
                           //     翻成“原稿/检查稿/润色稿”（原来界面直接显示 refined）；
                           //   · scripts/nf_api.py：load_all 保证返回 dict（空 system.yaml 会让成本页 500）；
                           //   · scripts/utils/agent_guard.py：merge-discuss 进 Agent 禁名单。
                           // 顺序纪律：**先 bump 再 electron-builder** —— SEED_VERSION 编进
                           // app.asar，payload 是 dist 时现拷的；反了用户永远不刷新。
                           // 0.9.15 收尾（2026-11-28）：
                           //   · scripts/utils/outline_panel.py：AI 节点精修加了并发安全
                           //     （写盘前比内容 + 先校验内存再落盘），旧的会静默抹掉外部改动；
                           //   · scripts/utils/ai_voice.py：新增篇章层密度判据（冒号/数字）；
                           //   · scripts/utils/cost_tracker.py：单章 300 万 / 单轮累计 5 亿；
                           //   · scripts/nf_api_domains/misc.py：新增 GET /costs/overview；
                           //   · scripts/human_edit_rate.py：新增（人工改动率）；
                           //   · prompts/stage4_writing.md：新增"篇章习惯"四条；
                           //   · config/system.yaml：token_limit 两档放宽。
                           // 顺序纪律：**先 bump 再 electron-builder** —— SEED_VERSION 编进
                           // app.asar，payload 是 dist 时现拷的；反了用户永远不刷新。
                           // 0.9.10 交付底子 ——
                            //   · payload scripts：obsidian.unskip_dirs（默认排除项可显式放开；
                            //     get_skip_dirs = 默认 − unskip ∪ 追加 ∪ 沙盒；沙盒恒排除、
                            //     放开必须 confirm，端点只认显式 unskip 字段不从 exclude 反推）；
                            //   · payload scripts：agent_guard 花销闸（22 个花钱端点 +
                            //     /stage/{1,8}/run；授权=次数+到期、用完自动失效；授权端点进禁单，
                            //     Agent 不能给自己签；self / --allow-fake 放行）；
                            //   · payload scripts：nf_mcp_handshake_check 修假绿（nf_get_state
                            //     原先只判"返回是 dict"，许可未确认时 403 载荷也是 dict → 永远绿）；
                            //   · 前端（asar）：排除项取消勾选二次确认 + 沙盒框禁用说明；
                            //     设置 → Agent 模式 → 外部 Agent 花销授权（次数/小时 + 授权/撤销）。
                            // 0.9.5: 读改链语义补齐 —— 候选卡显式写“模型的理解”（没写标“未复述”）、
                            //   批注按未收口/已收口分组并可一键跳到段落、精修页签改称“直接改正文”。
                            //   payload prompts：stage4_refine_paragraph 新增 ===INTENT=== 段。
                            //   工作区刷新判据仍是 sha256 逐文件比对；docs 与泄露门禁归零属账目。
                            //   · 前端（asar）：内容区单档 1600px、多库面板（启用/停用/冲突检查/加入我的库）、
                            //     段落快捷改法、酒馆导入按钮、插话记录、判定事件分类表编辑器
                            //   · 前端（asar）：左侧 216px 导航（写作/审校/系统 + 底部工具栏）、
                            //     顶部只留情境状态条；审阅台右栏“本章出场”、三色状态点、
                            //     未保存切章拦截；ChapterEditor 内联时侧栏只在批注模式出现
                            //   · payload scripts：索引对账 + 阶段 5 结构指标（0.7.43/0.7.44 已带）
                            //   · 前端（asar）：ChapterDesk 三栏（左 220 / 中 1fr / 右 280）、
                            //     右栏“本章出场”、左栏三色状态点、未保存切章拦截条；
                            //     ChapterEditor 内联时侧栏只在“段落批注”模式出现
                            //   · payload scripts：无改动
                            //   · payload scripts：utils/judge/structure.py（六项确定性指标）、
                            //     judge_structure.py、nf_api_domains/runtime.py（GET /review/structure）、
                            //     stage5_check.py（自动落盘 structure.json|md）、
                            //     utils/judge/caliber.py（J16–J21）
                            //   · 前端（asar）：审稿账本拆“逻辑七维（流程）/ 结构指标（文学抽样）”
                            //   · payload scripts：utils/meta_detect.py（元文件判据单一实现）、
                            //     utils/index_reconcile.py、index_reconcile.py、
                            //     nf_api_domains/materials.py（GET /materials/reconcile）
                            //   · 前端（asar）：素材页顶部“索引与实物不一致”横幅
                            //   · payload scripts：新 ask.py 域、nf_mcp 加 6 个工具、
                            //     chapters/content 缺省取最高存在层、agent_guard 加 /ask/answer
                            //   · 前端（asar）：顶栏“Agent 提问”+ 回答浮层
                            // 0.7.36: M4 第三条证据（模型先出、作者终裁）+ 单章重跑 + 规划画布
                            //   · payload scripts：utils/judge/feelings.py（新）、utils/judge/caliber.py
                            //     （producer/settled_by + J15）、nf_api_domains/judge.py（feelings 三端点
                            //     + caliber/upgrade）、utils/chapter_rerun.py（新）、
                            //     agent_guard 加 /judge/feelings/settle
                            //   · payload prompts：judge_feelings.md（新）
                            //   · 前端（asar）：单章“第三条证据”块、改标准“产出方 / 谁终裁”列、
                            //     规划四态画布视图、章节行“重跑…”范围单选
                            // 0.7.28: 写作提示词补叙事技术要求（治"写出来没劲"）
                            //   · payload prompts：stage4_writing.md 3240→5909 字符
                            //     （目标-阻碍-变化 / 展示不讲述 / 具体压倒抽象 /
                            //      感官预算 / 节奏 / 对白潜台词 + AI 腔短语禁令）
                            //   · prompts/factory 已 --sync
                            // 0.7.27: 多库（A 模型：一次一个生效 + 书签切换 + 每库排除项）
                            //   · payload scripts：project.py 增 GET /config/vaults 与
                            //     add/switch/remove 四个端点（书签存 data/state/vaults.json）
                            //   · 前端（asar）：设置页“我的库”列表 + 切换/移出
                            // 0.7.26: 整本否掉一键归档 + 设置页可填库路径
                            //   · payload scripts：switch_book.py（archive 加 reason → _meta.why）、
                            //     obsidian_bridge.py（vault/sandbox 路径改实时读，不再模块级固化）、
                            //     nf_api_domains/project.py（GET/POST /config/vault）、
                            //     nf_api_domains/judge.py（POST /judge/book_archive）、agent_guard +1
                            //   · 前端（asar）：判定页归档按钮；设置页“库在哪”+ 选文件夹
                            // 0.7.25: B2 整本否掉 + R05 判据引文 + R1 判据失效告警 + R11 导出合规
                            //   · payload scripts：judge/backtest.py（refs/alerts/持久化 run 字段）、
                            //     judge/records.py（book_reject + history）、judge 域两个新端点、
                            //     agent_guard 禁用名单 +2
                            //   · 前端（asar）：判定页否掉区/告警条/引文列；手册补三节
                            // 0.7.24: 事件勾选文案人话化 + 内置手册（作者向）
                            //   · payload scripts 变更：judge/records.py 增 rejected/judged/total，
                            //     nf_api_domains/judge.py 回传 rejected 与已过目进度
                            //   · 前端（asar）：JudgeEvents 文案重写 + “不算一件事”标记；
                            //     新增 src/help/*.md 六篇 + md.js 渲染器 + HelpPanel（设置第 9 项）
                            // 0.7.23: I3 事件勾选落到分章页 + 逐事件证据 + 主题变量收口
                            //   · payload 内 scripts/ 变更：judge/records.py（evidences/counted_events）、
                            //     judge/verdict.py（两个计数）、judge/rules.py（字面重合提示）、
                            //     nf_api_domains/judge.py（/judge/events?outline=1 轻读）
                            //   · 前端（asar）：JudgeEvents.vue、分章页接线、8 个未定义主题变量收口
                            // 0.7.22: 提示词出厂保底 + 引擎可切换 + 配置写入不再吃注释
                            //   · scripts/prompts 变更：新增 scripts/prompt_factory.py、
                            //     新增 prompts/factory/（16 份出厂副本，**不 seed 用户就拿不到保底**）、
                            //     obsidian_bridge 排除项热更、nf_api 的 PROMPTS_DIR 改为随 --root 派生
                            //     （此前打包态“界面写 payload、运行时读 workspace”）、
                            //     config_io 支持顶层键、/config/engine 新增、配置写入改定向改写
                            //   · 前端（asar，不走种子）：设置页“引擎与模型”重做
                            // 0.7.21: 判定报告上屏证据分级（能力区 / demo 区）
                            // 0.7.20: 拆锁③——默认不注入风格规格（book.style_rule 显式选择才注入）
                            // 0.7.19: 判定引擎收口（影响面预览 / 成品过期 / 证据分级）
                            // 0.7.18: 判定引擎吃用户行内大纲形态 + 骨架解析不再崩
                            // 0.7.17: 判定引擎（utils/judge + judge.py + /judge/*）+ 三处拆锁 + 预算联动
                            // 0.7.16: 样例稿（范文）使用声明门（/style/sample_consent + 403 need_consent）
                            // 0.7.15: 失败文案去术语（不再露内部函数名与引擎配置键）
                            // 0.7.14: 统一命名（成书提炼 / book_extract），端点与数据目录同步改名
                            // 0.7.13: 成书提炼管线（utils/book_extract + book_extract.py）+ 病灶词扫描
                            // （nfctl cliche / quality_checklist 只报告）
                            // 0.7.12: 重写失败自动恢复旧稿（_rewrite_job_result）；/chapters/save
                            // 改 GUI-only（双因子 + 禁用名单）；AGENTS 拆成 docs/agents/
                            // 0.7.11: 重写接 SSE（token + 文件尾）+ hermes 文件进度/心跳；
                            // 加强模式停止传播；MCP nf_rewrite_chapter
                            // 0.7.10: 阶段 8 可放行（VALID_STAGES 收口）+ 单章重写
                            // 进度按“本章/段群”报，不再恒 99%；/chapters/content 报
                            // 群字数与整章字节
                            // 0.7.9: GUI“重写本章”—— 旧稿备份到 rewrite_backup/、NF_STAGE4_ONLY 只写指定章   // 0.7.8: 弱模型写不长 → 自动转加强模式补量（字数不足优先拆群，
                            // 不再整章重生成白烧输入）；配置补 chapter.enhanced_mode；
                            // 设置页把“篇幅 5000+ 却没开拆群”说破
//   · prompts/: stage5 加七维 JSON 契约、stage4 加记忆块、stage3 加卷弧块、stage2 加设定摘要、
//     新增 volume_plan.md —— **payload 变了，不 bump 用户永远拿不到新提示词**。

// 只播种/刷新**代码与提示词**目录。
// 刻意不含 data/：那是用户产物（章节、设定、大纲），任何情况下都不能被覆盖。
// config/ 也不在列表里 —— 它承载用户填的书名/路径/模型选择，
// 缺文件时才补，绝不做覆盖式刷新。
const SEED_CODE_DIRS = ["scripts", "prompts", "templates"];
const SEED_CONFIG_DIR = "config";

// ---- 升级时**不覆盖用户改动**的目录（2026-10-31 用户拍板）----
//
// 提示词是**创作资产**，不是纯代码：用户会改 stage5 的检查项、stage4 的口吻要求。
// 旧策略是升级 force 覆盖整个 prompts/（理由写在原注释里：旧提示词与新代码不兼容
// 比"丢自定义"更危险）—— 那个理由在**没有还原出口**时成立，现在有了：
// 界面“还原出厂默认”读 `prompts/factory/`，用户随时能退回官方版。
//
// 所以改成：升级时 prompts/ 只**补缺失文件**，已有文件一律不动。
// 判据：用户在界面里改过的东西，不能因为装新版就消失。
const SEED_KEEP_USER_EDITS = ["prompts"];
// 例外：`prompts/factory/` 是**出厂副本**，必须随版本刷新 ——
// 它不是用户内容，而且不刷新的话“还原出厂默认”会把用户退回上一版的提示词。
const SEED_FORCE_REFRESH_SUBDIRS = ["factory"];
// 例外（2026-11-05）：`prompts/agent_kickoff.md` 是**产品说明**，不是创作资产 ——
// 它写的是“这个软件怎么用、审批门在哪”。它停在旧版时，外部 Agent 会按错的规则干活
// （试跑第 20 条：旧版一个字都没提审批门，Agent 只能猜，于是“阶段 3 没有门”被当成 bug）。
// 所以它随版本刷新；真被用户手改过时先备份到 `prompts/history/`，不静默吞掉。
const SEED_FORCE_REFRESH_FILES = ["prompts/agent_kickoff.md"];

// ---- 出厂清单（0.6.7 出厂/用户数据分治）----
// 播种把哪些文件**实际复制**进工作区，就往 data/state/factory_manifest.json 记哪些
// （相对路径 + sha256）。为什么必须记：历史上 examples/sample-book 的素材卡被试跑
// 手工搬进真实工作区，与用户自己写的卡**没有任何标记可分辨** —— “哪些是机器发的”
// 没有账可查，GUI 的“出厂内容”面板就只能靠逐字节比对样例（那是另一条检测线，
// 见 nf_api_domains/factory.py）。本清单回答的是“这次播种动了哪些文件”。
//
// 合并语义：已记的保留，本次复制的追加/覆盖（与 Python 侧
// utils/factory_manifest.write_manifest 同一口径）；只在**真的复制过文件**时才落盘，
// “无事可做”不写生成时间。
// 播种时**永不复制的目录与文件**（2026-11-29 真机发现）。
//
// 为什么：开发态下 payload/scripts 指向仓库 scripts/，里面有 267 个 __pycache__/*.pyc。
// 实测两个归档工作区的 factory_manifest.json 里记着 16 / 20 个 pyc —— 这些是**编译缓存**，
// Python 版本一变（3.11 → 3.14）、源码一改就消失或重写，于是：
//   · 升级比对时它们永远"对不上"，把真实漂移盖住；
//   · 出厂清单变成一个记账噪声源（用户看不出哪些文件才是机器发的）。
// 打包时 package.json 的 files 已经排除了它们（`!**/__pycache__/**`），
// 但**开发态跑 seedWorkspace 不经过那层过滤** —— 所以判据必须落在这里，
// 而不是只写在打包配置里。
const SEED_SKIP_DIRS = new Set([
  "__pycache__", ".git", ".venv", "venv", "node_modules", ".pytest_cache", ".mypy_cache",
]);
const SEED_SKIP_FILE_RE = /\.(pyc|pyo|pyd)$|~$|\.swp$|^\.DS_Store$/i;

// config/ 里藏着**本机私密文件**（用户点名 2026-12-30：本机模板/库目录这类
// 路径发布时不能跟着走）。它们本来就 gitignored，但旧版打包把整个 ../config 塞进
// payload/config，播种又整目录拷 —— 作者的本地库设置就随安装包发给了别人。
// 这里再做一层兜底（package.json 侧负责不打包，这里负责不播种）：
//   · *.local.yaml / *.local.yml（system.local / writeback.local）
//   · project.yaml（每本书不同；新工作区用随包的 project.yaml.example 生成骨架）
//   · license_ack.json（本机许可同意记录）
//   · history/（配置备份）与 *.bak*（手改残留）
const SEED_CONFIG_SKIP_RE = /(^|[\\/])(?:.*\.local\.ya?ml|project\.yaml|license_ack\.json|.*\.bak(?:$|[-.]))$|(?:^|[\\/])history(?:[\\/]|$)/i;

function seedSkipConfig(name) {
  return SEED_CONFIG_SKIP_RE.test(name);
}

function seedSkipDir(name) {
  return SEED_SKIP_DIRS.has(name);
}

function seedSkipFile(name) {
  return SEED_SKIP_FILE_RE.test(name);
}

function listFilesUnder(base, dir, out) {
  for (const ent of fs.readdirSync(dir, { withFileTypes: true })) {
    if (ent.isDirectory() && seedSkipDir(ent.name)) continue;
    if (ent.isFile() && seedSkipFile(ent.name)) continue;
    const p = path.join(dir, ent.name);
    if (ent.isDirectory()) listFilesUnder(base, p, out);
    else if (ent.isFile()) out.push(path.relative(base, p));
  }
  return out;
}

// 升级时对“用户可能改过”的目录做**保守更新**：
//   · 目标文件不存在            → 复制（新版新增的模板要给到）
//   · 存在，且 sha 与出厂清单一致 → 用户没动过 → 用新版覆盖（官方更新照发）
//   · 存在，且 sha 与出厂副本一致 → 盘上就是上一版官方原文 → 也用新版覆盖
//   · 存在，且两路都不符         → 用户改过 → 一个字不动
// topLevel=true 表示 srcDir 是 payload 下那一层（只有那一层的 factory/ 需要刷新）。
//
// ⚠️ `factoryShas` 必须是**本次播种开始之前**抓的快照（见 snapshotFactoryShas）。
// 为什么：factory/ 子目录在上面那个分支里被 force 刷成了新版，如果这里再去读它，
// 读到的就是新版 —— “上一版官方原文”这个参照当场就没了，顶层提示词又会全被判成
// 用户改过（2026-11-28 现场实测：先刷 factory 再比，5 份全部误判 user-edited）。
function copyMissingOnly(base, srcDir, dstDir, out, topLevel, prevFiles, stats, factoryShas) {
  let ents = [];
  try {
    ents = fs.readdirSync(srcDir, { withFileTypes: true });
  } catch (e) {
    console.warn("[console] seedWorkspace: 读取 " + srcDir + " 失败，跳过:", e && e.message);
    return;
  }
  for (const ent of ents) {
    // 2026-11-29：编译缓存 / VCS 元数据一律不播种（见 SEED_SKIP_DIRS 上方的说明）。
    // 判据必须落在这里而不只是 listFilesUnder —— 那是“记账时”的过滤，
    // 而这里才是“真的往用户工作区拷文件”的那一步。两处都要，缺一处就漏。
    if (ent.isDirectory() && seedSkipDir(ent.name)) continue;
    if (ent.isFile() && seedSkipFile(ent.name)) continue;
    const s = path.join(srcDir, ent.name);
    const d = path.join(dstDir, ent.name);
    if (ent.isDirectory()) {
      if (topLevel && SEED_FORCE_REFRESH_SUBDIRS.includes(ent.name)) {
        // 出厂副本：必须随版本刷新（否则“还原出厂默认”给出的是旧版提示词）
        fs.cpSync(s, d, { recursive: true, force: true });
        listFilesUnder(base, d, out);
        console.log("[console] seedWorkspace: 已刷新 " + ent.name + "/（出厂副本）");
        continue;
      }
      fs.mkdirSync(d, { recursive: true });
      copyMissingOnly(base, s, d, out, false, prevFiles, stats);
      continue;
    }
    if (!ent.isFile()) continue;
    const relDst = path.relative(base, d).split(path.sep).join("/");
    if (SEED_FORCE_REFRESH_FILES.includes(relDst)) {
      // 产品说明类文件：随版本刷新；若用户手改过，先留一份再覆盖。
      let cur = null;
      try { cur = sha256OfFile(d); } catch (e) { cur = null; }
      const next = sha256OfFile(s);
      if (cur && cur !== next) {
        try {
          const hist = path.join(dstDir, "history");
          fs.mkdirSync(hist, { recursive: true });
          const stamp = new Date().toISOString().replace(/[-:T]/g, "").slice(0, 14);
          fs.copyFileSync(d, path.join(hist, ent.name.replace(/\.md$/, "") + ".before-refresh-" + stamp + ".md"));
        } catch (e) {
          console.warn("[console] seedWorkspace: 备份 " + relDst + " 失败:", e && e.message);
        }
      }
      if (cur !== next) {
        fs.copyFileSync(s, d);
        out.push(relDst);
        stats.updated += 1;
      } else {
        stats.kept += 1;
      }
      continue;
    }
    if (!fs.existsSync(d)) {
      fs.copyFileSync(s, d);
      out.push(path.relative(base, d));
      stats.added += 1;
      continue;
    }
    const rel = path.relative(base, d).split(path.sep).join("/");
    const recorded = prevFiles && prevFiles[rel];
    let cur = null;
    try { cur = sha256OfFile(d); } catch (e) { cur = null; }
    // 判据抽到 main/promptRefresh.js（纯函数，node 可直测 —— 判据必须能跑）。
    // 三路见该文件头：清单 sha / **出厂副本 sha** / 其余判为用户改过。
    //
    // 为什么补第二路（2026-11-28）：`factory_manifest.json` 只记 `prompts/factory/*`，
    // **顶层 `prompts/*.md` 一条都没记**（factory/ 走 force 刷新分支，不进 seededRels）
    // → recorded 恒 undefined → 所有顶层提示词全被判成"用户改过"、永远不更新。
    // 实测：0.9.15 工作区里 stage4_expand / stage4_group / stage4_refine / stage6_polish
    // 四份停在 11-24 旧版，且能在 git 历史里逐字节匹配到旧提交 —— 不是用户改的。
    let facSha = null;
    if (promptRefreshMod && promptRefreshMod.isUserEditablePrompt(rel)) {
      const key = rel.slice("prompts/".length);
      if (factoryShas && Object.prototype.hasOwnProperty.call(factoryShas, key)) {
        facSha = factoryShas[key];              // 播种前快照：上一版官方原文
      }
    }
    const verdict = promptRefreshMod
      ? promptRefreshMod.decideRefresh({ rel, curSha: cur, recordedSha: recorded, factorySha: facSha })
      : { follow: Boolean(recorded && cur && recorded === cur), reason: "fallback" };
    if (verdict.follow) {
      fs.copyFileSync(s, d);
      out.push(path.relative(base, d));
      stats.updated += 1;
    } else {
      stats.kept += 1;
      if (verdict.reason === "user-edited") stats.userKept = (stats.userKept || 0) + 1;
    }
  }
}

function sha256OfFile(p) {
  return require("crypto").createHash("sha256").update(fs.readFileSync(p)).digest("hex");
}

// 播种**开始之前**抓一份出厂副本的 sha 快照：{ "stage4_writing.md": "<sha>" }。
//
// 为什么必须在播种前抓（2026-11-28 实测的坑）：`prompts/factory/` 在播种过程中会被
// force 刷成**新版**（SEED_FORCE_REFRESH_SUBDIRS）。顶层提示词的升级判据要拿
// “上一版官方原文”当参照 —— 一旦 factory/ 先被刷新，那个参照就消失了，
// 所有顶层提示词又会全被判成“用户改过”（实测 5 份全误判），
// 于是“升级不覆盖工作区提示词”这个 bug 换个形式复活。
//
// 读不到就返回空表：宁可这一轮不刷（保守），也不能拿新内容冒充旧原文。
function snapshotFactoryShas(ws) {
  const out = {};
  const dir = path.join(ws, "prompts", "factory");
  let ents = [];
  try {
    ents = fs.readdirSync(dir, { withFileTypes: true });
  } catch (e) {
    return out;                                  // 没有 factory/（首装/老工作区）→ 空表
  }
  for (const ent of ents) {
    if (!ent.isFile() || !ent.name.endsWith(".md")) continue;
    try {
      out[ent.name] = sha256OfFile(path.join(dir, ent.name));
    } catch (e) { /* 单个文件读不到只少一条参照，不影响其它文件 */ }
  }
  return out;
}

// payload 与工作区**逐文件按内容**比对（只用于代码目录）。
// 返回 {missing, changed, samples}。
//
// 为什么按内容比、而不是只认版本号（2026-11-03）：版本号是**人填的**，
// 忘填/填错就整次发版静默失效 —— 0.7.29/0.7.30 就是这样：payload 里是新代码，
// 工作区还是 11-01 那一版，291 个文件不一致，界面上一个字都不提示。
// sha256 比的是"盘上到底是什么"，这才是"这套软件真的装上了吗"的判据。
// 代价：**工作区里的 scripts/ 不是用户资产** —— 手改过的会被下一次启动覆盖到
// payload 的样子（prompts/ 不在此列，它仍走"保留用户改动"那套）。
function countCodeDrift(srcDir, dstDir) {
  const out = { missing: 0, changed: 0, samples: [] };
  if (!fs.existsSync(srcDir) || !fs.existsSync(dstDir)) return out;
  const walk = (rel) => {
    for (const ent of fs.readdirSync(path.join(srcDir, rel), { withFileTypes: true })) {
      if (ent.name === "__pycache__") continue;      // 解释器缓存，不是代码
      const r = rel ? path.join(rel, ent.name) : ent.name;
      if (ent.isDirectory()) { walk(r); continue; }
      if (!ent.isFile()) continue;
      const s = path.join(srcDir, r), t = path.join(dstDir, r);
      try {
        if (!fs.existsSync(t)) {
          out.missing += 1;
        } else if (sha256OfFile(s) !== sha256OfFile(t)) {
          out.changed += 1;
          if (out.samples.length < 5) out.samples.push(r);
        }
      } catch (e) {
        out.changed += 1;                            // 读不动 = 按不一致处理（宁可多刷一次）
        if (out.samples.length < 5) out.samples.push(r);
      }
    }
  };
  walk("");
  return out;
}

function recordFactoryManifest(ws, relPaths) {
  if (!relPaths || !relPaths.length) return;
  try {
    const crypto = require("crypto");
    const file = path.join(ws, "data", "state", "factory_manifest.json");
    fs.mkdirSync(path.dirname(file), { recursive: true });
    let prev = {};
    try { prev = JSON.parse(fs.readFileSync(file, "utf8")); } catch (e) { /* 无/损坏 → 空清单 */ }
    if (!prev || typeof prev !== "object") prev = {};
    const files = Object.assign({}, (prev.files && typeof prev.files === "object") ? prev.files : {});
    for (const rel of relPaths) {
      const key = String(rel).split(path.sep).join("/");
      try {
        files[key] = crypto.createHash("sha256")
          .update(fs.readFileSync(path.join(ws, rel))).digest("hex");
      } catch (e) { /* 单个文件读不到不该毁掉整份清单 */ }
    }
    const prevVer = parseInt(prev.seed_version, 10) || 0;
    fs.writeFileSync(file, JSON.stringify({
      seed_version: Math.max(prevVer, SEED_VERSION),
      generated_at: new Date().toISOString(),
      files,
    }, null, 2) + "\n");
    console.log("[console] seedWorkspace: 出厂清单已更新（" + Object.keys(files).length
                + " 个文件，本次记录 " + relPaths.length + " 个）");
  } catch (e) {
    // 清单是**账本**，写不进去绝不能连累播种本身
    console.error("[console] factory_manifest 写入失败（不阻断播种）:", e && e.message);
  }
}

// 首启/升级：种子 payload 进 workspace + 建 data/ 目录结构
// 打包态：从 process.resourcesPath/payload 复制；源码态：从项目根目录 ROOT 复制
//
// 四种情形：
//   ① 全新安装（无 .seeded）      → 全量播种
//   ② 老版本升级（.seed-version 落后）→ 刷新代码目录（force 覆盖），保留 data/
//   ③ 已是最新版本                → 只补缺失目录（幂等，不改任何已有文件）
//   ④ 安装包版本变了（.seed-app-version ≠ 当前版本）→ **同样刷新代码目录**
//
// ④ 是 2026-11-03 补的，补的是一个会**静默吃掉整次发版**的坑：
//   代码刷新原来只认 `SEED_VERSION` 一个人工常量。0.7.29 / 0.7.30 改了
//   scripts/ 却没 bump 它（担心“升级会覆盖用户配置”——其实配置走的是下面
//   `migrateConfigKeys` / 只补缺那套，与这个常量无关），结果：安装包里的
//   payload 是新代码，用户工作区里跑的还是首装那一版。
//   实测后果：0.7.30 装上后，工作区 scripts 落后 291 个文件，
//   `utils/pause_flag.py` 根本不存在 → “写完这章就停”点了必然 404；
//   `orchestrator.py` 缺 `chapters` 参数 → 章范围框填了也不生效；
//   stage4 还是老的（1547 行 vs 1850 行）→ 阶段 4 全灭。
//   **判据**：`SEED_CODE_DIRS`（代码/模板）与安装包版本绑定；`prompts` 仍走
//   `SEED_KEEP_USER_EDITS` 的“只补缺/保留用户改动”，配置仍只做键级迁移。
// 出厂配置的**键级升级**（2026-10-26，用户第 13 条“每章只有两千多字”）。
//
// 为什么必须做：上面的 config 播种是“只补缺、绝不覆盖”—— 老用户升到新版，
// system.yaml 仍是**首装那一版**。实测：安装态工作区（seed v47，已是最新安装包）
// 的 chapter.target_words 还是 [2000, 5500]，而当前出厂是 [5000, 9000]。
// 于是 2500 字一章就落在区间内 → 校验绿灯 → 扩写永不触发 → 整本书偏短，
// 而全程没有任何告警（用户看到的是“体检 PASS=14”）。
//
// 纪律：**只改用户没动过的键**。判据 = 当前值逐项等于**旧出厂值**；
// 用户自己调过（哪怕调小了）就一个字不动 —— 那是他的创作决策。
const SEED_CONFIG_MIGRATIONS = [
  {
    rel: "system.yaml",
    why: "单章字数下限从 2000 提到 5000（旧默认让 2500 字的章直接过检）",
    // 行内列表写法：target_words: [2000, 5500]
    // ⚠ 一律用 [ \t]，不用 \s：\s 会吃换行，跨行匹配可能删掉相邻配置行。
    // 捕获组只到冒号（不含尾随空白），替换时统一补一个空格 —— 块列表形式
    // 冒号后本来就没有空格，若按“原样保留”替换会写出 `target_words:[5000, 9000]`
    // （YAML 仍合法，但格式变了，且用户会以为被别的工具改过）。
    inline: /^([ \t]*target_words:)[ \t]*\[[ \t]*2000[ \t]*,[ \t]*5500[ \t]*\]/m,
    // 块列表写法：
    //   target_words:
    //   - 2000
    //   - 5500
    block: /^([ \t]*target_words:)[ \t]*\r?\n([ \t]*-[ \t]*2000[ \t]*\r?\n[ \t]*-[ \t]*5500[ \t]*\r?\n)/m,
    to: "[5000, 9000]",
  },
];

function migrateConfigKeys(ws) {
  for (const m of SEED_CONFIG_MIGRATIONS) {
    const file = path.join(ws, SEED_CONFIG_DIR, m.rel);
    if (!fs.existsSync(file)) continue;
    let text;
    try {
      text = fs.readFileSync(file, "utf8");
    } catch (e) {
      console.log(`[console] seedWorkspace: 读 ${m.rel} 失败，跳过配置升级: ${e.message}`);
      continue;
    }
    const before = text;
    if (m.inline && m.inline.test(text)) {
      text = text.replace(m.inline, "$1 " + m.to);
    } else if (m.block && m.block.test(text)) {
      text = text.replace(m.block, "$1 " + m.to + "\n");
    }
    if (text === before) continue;      // 用户改过 / 已是新值 → 不动
    try {
      fs.writeFileSync(file, text, "utf8");
      console.log(`[console] seedWorkspace: 配置升级 ${m.rel} → ${m.to}（${m.why}）`);
    } catch (e) {
      console.log(`[console] seedWorkspace: 写 ${m.rel} 失败，配置升级未生效: ${e.message}`);
    }
  }
}

// 拆群开关的**回退迁移**（2026-10-26 补 true → 2026-11-25 改回 false）。
//
// 2026-10-26：target_words 抬到 5000 后，老工作区没有 chapter.enhanced_mode
// 这个键，代码默认 false → “5000 字标准 + 整章单发”。当时那批弱模型写不长
// （“像后台有个看不见的开关拧死了一样”），所以这里自动补了一条 true。
// 2026-11-25（P0-1，证据 docs/盘点-跑书试跑-20261125.md）：engine: dsh 之后
// 拆群成了纯放大 —— 第 1 章第 1 段群 15 分钟、输出 74,628 token、只产 1482 汉字
// （50 token/字）；6 章 × 6 群 = 36 次冷启动 + 同一本书读 36 遍。dsh 的模型会
// 思考、不缺篇幅，拆群对它只剩成本。
//
// 所以现在只做一件事：**把当年自动补进去的那条 true 改回 false**。
// - 键缺失 → 不再补（代码默认就是 false = 整章单发）；
// - 用户自己设的值 → 一个字不动（纪律同前：显式设置过就不碰）；
// - 靠标记 `2026-10-26 自动补充` 认出“这是我们写的”，认不出就别动 ——
//   宁可少改，也不替用户改他自己设的开关。
function ensureEnhancedMode(ws) {
  const file = path.join(ws, SEED_CONFIG_DIR, "system.yaml");
  if (!fs.existsSync(file)) return;
  let text;
  try {
    text = fs.readFileSync(file, "utf8");
  } catch (e) {
    console.log(`[console] seedWorkspace: 读 system.yaml 失败，跳过加强模式迁移: ${e.message}`);
    return;
  }
  const lines = text.split("\n");
  const hit = lines.findIndex(l => l.includes("2026-10-26 自动补充"));
  if (hit < 0) return;                                  // 没有自动补过的痕迹 → 什么都不做
  // 自动补的块 = 若干注释行 + `enhanced_mode: true`；只认这一种形态。
  let j = hit;
  while (j < lines.length && /^[ \t]*#/.test(lines[j])) j += 1;
  if (!/^[ \t]*enhanced_mode:[ \t]*true[ \t]*\r?$/.test(lines[j] || "")) return;
  const indent = (lines[j].match(/^[ \t]*/) || [""])[0];
  const eol = lines[j].endsWith("\r") ? "\r" : "";      // CRLF 文件别改坏行尾
  lines.splice(hit, j - hit + 1,
    indent + "# 2026-11-25 改回整章单发：“会思考”的模型不缺篇幅，拆群只是把同一本书" + eol,
    indent + "# 重发 N 遍（实测 50 token/字、每群 15 分钟）。字数不足时会自动转拆群。" + eol,
    indent + "enhanced_mode: false" + eol);
  try {
    fs.writeFileSync(file, lines.join("\n"), "utf8");
    console.log("[console] seedWorkspace: chapter.enhanced_mode 由自动补的 true 改回 false"
                + "（dsh 下整章单发；用户自己设过的不动）");
  } catch (e) {
    console.log(`[console] seedWorkspace: 写 system.yaml 失败，加强模式未改回: ${e.message}`);
  }
}

/** 把阶段 4 并进工作区配置的审批门（只在它仍是旧出厂值 [2,6] 时动手）。
 *
 *  为什么不用“合并 yaml”：那会重写整份配置、吃掉 172 行注释，还可能改掉用户的模型选择。
 *  这里是**定点文本插入**，只在那一行列表里加 `- 4`，其余一字不动；
 *  动之前先写 `.bak-gate4`，失败也不阻断启动（门少一道不等于软件不能用）。
 */
function migrateGate4(cfgDir) {
  try {
    const p = path.join(cfgDir, "system.yaml");
    if (!fs.existsSync(p)) return;                    // 首启：等下文的配置复制
    const src = fs.readFileSync(p, "utf8");
    const r = migrateRequireApproval(src);
    if (!r.changed) return;
    fs.writeFileSync(p + ".bak-gate4", src, "utf8");
    fs.writeFileSync(p, r.text, "utf8");
    console.log("[console] 审批门：已把阶段 4（审稿门）并入（旧值 [2,6] → [2,4,6]，"
                + "备份 system.yaml.bak-gate4）");
  } catch (e) {
    console.warn("[console] 审批门迁移跳过（不影响启动）:", e && e.message);
  }
}

/** 把判定口径的 J01/J02 对齐到写作区间（只在口径**从未被作者改过**时动手）。
 *
 *  为什么需要（2026-11-29）：`nfctl check` 一直报“判定口径与写作区间同源”——
 *  老工作区的 data/judge/caliber.json 是按 2026-10-29 的出厂值 5000/9000 生成的，
 *  而今天的出厂值是 4000/7200。界面上的双向联动只在**有人动手改**时才触发，
 *  作者从没改过字数，所以联动一次都没跑过，caliber 就永远停在旧出厂值。
 *  caliber.upgrade() 救不了：它只补 producer/settled_by，不改数值。
 *
 *  安全边界：calibrated=true 或 history 非空（= 作者动过）→ 一个字都不动。
 *  动之前留 .bak-caliber；失败不阻断启动。
 */
function migrateCaliber(docRoot) {
  try {
    const dir = path.join(docRoot, "data", "judge");
    const p = path.join(dir, "caliber.json");
    if (!fs.existsSync(p)) return;                     // 还没生成：首次判定时按出厂建
    const cfgP = path.join(docRoot, SEED_CONFIG_DIR, "system.yaml");
    if (!fs.existsSync(cfgP)) return;
    const cfgsrc = fs.readFileSync(cfgP, "utf8");
    // 只取 chapter.target_words（轻量，不整份 parse —— 保住注释与用户排版）
    const m = cfgsrc.match(/^\s*target_words\s*:\s*\[([^\]]*)\]/m);
    if (!m) return;
    const tw = m[1].split(",").map((x) => parseInt(x.trim(), 10))
      .filter((n) => Number.isFinite(n));
    if (tw.length < 2) return;
    const src = fs.readFileSync(p, "utf8");
    let doc;
    try { doc = JSON.parse(src); } catch (e) { return; }   // 读不出来就别碰
    const plan = planCaliberAlign(doc, tw);
    if (!plan) return;                                 // 没动过才有 plan
    const r = alignCaliberText(src, plan);
    if (!r.changed) return;
    fs.writeFileSync(p + ".bak-caliber", src, "utf8");
    fs.writeFileSync(p, r.text, "utf8");
    console.log("[console] 判定口径：J01/J02 已对齐写作区间 "
                + "(" + tw[0] + "-" + tw[1] + "，备份 caliber.json.bak-caliber)");
  } catch (e) {
    console.warn("[console] 判定口径对齐跳过（不影响启动）:", e && e.message);
  }
}

function seedWorkspace() {
  const ws = getWorkspaceDir();

  // 源码态：工作区 == 项目根，代码/提示词/模板本来就在那儿，无需播种。
  // 必须在此短路 —— 否则下面 payloadRoot 也等于 ROOT，cpSync(ROOT/x, ROOT/x)
  // 会“自己复制自己”，Node 直接抛 ERR_FS_CP_EINVAL。
  if (!isPackaged) {
    console.log("[console] seedWorkspace: 源码态跳过播种（workspace = 项目根）");
    return;
  }

  // 显式配置的项目根（--project-root / NF_ROOT / 记忆配置）**绝不播种**：
  // 它可能指向用户的源码仓库，payload 播种（升级时 force 覆盖）会把外部项目
  // 的 scripts/prompts 换成本次安装包的快照 —— 播种只属于默认工作区。
  if (getWorkspaceSource() !== "default") {
    console.log("[console] seedWorkspace: 项目根为显式配置（source="
                + getWorkspaceSource() + "），跳过播种（保护外部项目代码）");
    return;
  }

  // 打包态专用（源码态已在上面短路返回）
  const payloadRoot = path.join(process.resourcesPath, "payload");

  const seededMarker = path.join(ws, ".seeded");
  const versionMarker = path.join(ws, ".seed-version");
  // 安装包版本印记（情形 ④）。与 SEED_VERSION 分开：前者是**事实**（这次装的是
  // 哪个版本的包），后者是**结构迁移代次**（哪一批文件需要改名/删除）。
  // 现有安装没有这个文件 → 读成空串 → 必然 ≠ 当前版本 → 下一次启动就会自修。
  const appVersionMarker = path.join(ws, ".seed-app-version");
  let seededAppVersion = "";
  try {
    seededAppVersion = fs.readFileSync(appVersionMarker, "utf8").trim();
  } catch (e) { /* 文件不存在 = 从未按版本记过 */ }
  let seededVersion = 0;
  try {
    seededVersion = parseInt(fs.readFileSync(versionMarker, "utf8").trim(), 10) || 0;
  } catch (e) { /* 文件不存在 = 版本 0 */ }

  const packVersion = String(app.getVersion() || "");
  const firstRun = !fs.existsSync(seededMarker);
  const codeStale = seededVersion < SEED_VERSION || seededAppVersion !== packVersion;

  // 情形 ⑤：**内容自检** —— 不信版本号，直接按 sha256 比 payload 与工作区的 scripts/。
  // 这是对"更新软件为什么不同步"的正面回答：同步与否由**盘上内容**决定，不再由
  // 人有没有记得改一个常量决定。比不上的文件数 > 0 就当作该刷新。
  let drift = { missing: 0, changed: 0, samples: [] };
  if (!firstRun) {
    try {
      drift = countCodeDrift(path.join(payloadRoot, "scripts"),
                             path.join(ws, "scripts"));
    } catch (e) {
      console.warn("[console] seedWorkspace: 代码自检失败，退回只看版本号:",
                   e && e.message);
    }
  }
  const driftCount = drift.missing + drift.changed;
  const stale = codeStale || driftCount > 0;   // 下游“旧文件移除 / 日志文案”沿用同一判据

  if (!firstRun && !stale) return;   // 情形 ③：无事可做

  // 本次**实际复制**的文件（相对路径）→ 收尾统一写进出厂清单
  const seededRels = [];

  // 出厂副本的**播种前**快照（2026-11-28）：顶层提示词的升级判据要拿它当
  // “上一版官方原文”的参照。必须在任何 force 刷新之前抓 —— 见 snapshotFactoryShas。
  const factoryShas = snapshotFactoryShas(ws);

  for (const d of SEED_CODE_DIRS) {
    const src = path.join(payloadRoot, d);
    const dst = path.join(ws, d);
    if (!fs.existsSync(src)) continue;
    if (firstRun || !fs.existsSync(dst)) {
      fs.cpSync(src, dst, { recursive: true });
      listFilesUnder(ws, dst, seededRels);
    } else if (SEED_KEEP_USER_EDITS.includes(d)) {
      // 用户可能改过的目录：按出厂清单的 sha 判“改没改过”，见 copyMissingOnly 头注释。
      // 出厂清单在**本次播种之前**读（recordFactoryManifest 会在收尾时重写它）。
      let prevFiles = {};
      try {
        const mp = path.join(ws, "data", "state", "factory_manifest.json");
        if (fs.existsSync(mp)) {
          prevFiles = (JSON.parse(fs.readFileSync(mp, "utf8")).files) || {};
        }
      } catch (e) {
        prevFiles = {};
        console.warn("[console] seedWorkspace: 出厂清单读不出来，"
                     + "本次按“用户改过”保守处理:", e && e.message);
      }
      const stats = { added: 0, updated: 0, kept: 0 };
      copyMissingOnly(ws, src, dst, seededRels, true, prevFiles, stats, factoryShas);
      console.log(`[console] seedWorkspace: ${d} 保守更新 —— 新增 ${stats.added} · `
                  + `随版本更新 ${stats.updated}（你没改过）· 保留 ${stats.kept}（你改过）`);
    } else {
      // 升级刷新：force 覆盖代码。
      fs.cpSync(src, dst, { recursive: true, force: true });
      listFilesUnder(ws, dst, seededRels);
      console.log(`[console] seedWorkspace: 已刷新 ${d}（种子 v${seededVersion} → v${SEED_VERSION}）`);
    }
  }

  // 0.7.14：提炼入口统一改名（旧入口名 → 成书提炼），工作区里的旧文件按清单删掉。
  // 为什么必须删：上面只做“覆盖 + 补缺”，已移除的文件会原地留着 —— 旧 eat_book.py
  // 与 utils/eatbook/ 会和新代码并存，用户在终端里仍会看到旧名（seed 不负责删除）。
  // 只删确切知道的这几条路径，不做目录级猜测；任何一条失败都不阻断启动。
  if (stale && !firstRun) {
    for (const rel of ["scripts/eat_book.py",
                       "scripts/nf_api_domains/eatbook.py",
                       path.join("scripts", "utils", "eatbook")]) {
      const target = path.join(ws, rel);
      try {
        if (fs.existsSync(target)) {
          fs.rmSync(target, { recursive: true, force: true });
          console.log("[console] seedWorkspace: 已移除改名前的旧文件 " + rel);
        }
      } catch (e) {
        console.warn("[console] seedWorkspace: 旧文件移除失败（不影响启动）:", rel,
                     e && e.message);
      }
    }
    // 旧产物目录同理改名（0.7.13 只有这一个来路，直接搬，不合并）
    try {
      const oldDir = path.join(ws, "data", "eatbook");
      const newDir = path.join(ws, "data", "book_extract");
      if (fs.existsSync(oldDir) && !fs.existsSync(newDir)) {
        fs.renameSync(oldDir, newDir);
        console.log("[console] seedWorkspace: data/eatbook → data/book_extract");
      }
    } catch (e) {
      console.warn("[console] seedWorkspace: 产物目录改名失败（不影响启动）:",
                   e && e.message);
    }
  }

  const cfgSrc = path.join(payloadRoot, SEED_CONFIG_DIR);
  const cfgDst = path.join(ws, SEED_CONFIG_DIR);
  if (fs.existsSync(cfgSrc)) {
    const copyConfigFile = (f) => {
      if (seedSkipConfig(f)) return false;
      const s = path.join(cfgSrc, f);
      const t = path.join(cfgDst, f);
      if (!fs.statSync(s).isFile()) return false;
      fs.mkdirSync(cfgDst, { recursive: true });
      fs.copyFileSync(s, t);
      seededRels.push(path.join(SEED_CONFIG_DIR, f));
      return true;
    };
    if (!fs.existsSync(cfgDst)) {
      for (const f of fs.readdirSync(cfgSrc)) {
        if (copyConfigFile(f)) console.log(`[console] seedWorkspace: 播种配置 ${f}`);
      }
    } else {
      // 逐文件补缺：**只在整个文件缺失时**才从 payload 复制。
      // ⚠️ 这只做到“文件粒度”，**不会**把新版本新增的 provider 并进用户已有的
      // system.yaml —— 键级合并得改写用户配置，而 yaml 序列化会丢掉全部注释、
      // 也可能覆盖用户的模型选择，风险大于收益，所以刻意不做。
      // 升级后要用新 provider，请手动把 payload 里 config/system.yaml 的对应段落
      // 贴进工作区那份；`python scripts/nfctl.py model-check <provider>` 可确认是否已到位。
      // .env 天然安全（它不在 payload 里）。
      for (const f of fs.readdirSync(cfgSrc)) {
        if (seedSkipConfig(f)) continue;      // 本机私密 / 每书文件不播种（见上）
        const s = path.join(cfgSrc, f);
        const t = path.join(cfgDst, f);
        if (fs.statSync(s).isFile() && !fs.existsSync(t)) {
          fs.copyFileSync(s, t);
          seededRels.push(path.join(SEED_CONFIG_DIR, f));
          console.log(`[console] seedWorkspace: 补充配置 ${f}`);
        }
      }
    }
    // 新工作区 / 缺 project.yaml 的旧工作区：从随包的 project.yaml.example 生成骨架。
    // 为什么不能再靠随包带作者的 project.yaml：那是每本书不同的用户文件（gitignored），
    // 以前整个 ../config 打进 payload 等于把自己的书配置发给别人，干净安装起来还顶着
    // 别人的书名。README 一直是“复制 example 再改”，现在播种按这个口径自动做。
    const projDst = path.join(cfgDst, "project.yaml");
    if (fs.existsSync(cfgDst) && !fs.existsSync(projDst)) {
      const exSrc = path.join(cfgSrc, "project.yaml.example");
      const exDst = path.join(cfgDst, "project.yaml.example");
      try {
        if (fs.existsSync(exDst)) fs.copyFileSync(exDst, projDst);
        else if (fs.existsSync(exSrc)) fs.copyFileSync(exSrc, projDst);
        if (fs.existsSync(projDst)) {
          seededRels.push(path.join(SEED_CONFIG_DIR, "project.yaml"));
          console.log("[console] seedWorkspace: 由 project.yaml.example 生成 project.yaml 骨架");
        }
      } catch (e) {
        console.warn("[console] seedWorkspace: 生成 project.yaml 失败（不影响启动）:", e && e.message);
      }
    }
  }

  // 工作区根部给 AI 的说明（卡 0132 / 0130 下一步 1）：DSH 默认会读工作区根的 AGENTS.md。
  // 只在缺失时播种 —— 用户可能在这个文件里写自己的项目规矩，不能覆盖。
  try {
    const wsAgents = path.join(ws, "AGENTS.md");
    const guideSrc = path.join(payloadRoot, "prompts", "workspace_ai.md");
    if (!fs.existsSync(wsAgents) && fs.existsSync(guideSrc)) {
      fs.copyFileSync(guideSrc, wsAgents);
      seededRels.push("AGENTS.md");
      console.log("[console] seedWorkspace: 已补工作区 AGENTS.md（给 AI 的说明）");
    }
  } catch (e) {
    console.warn("[console] seedWorkspace: 补工作区 AGENTS.md 失败（不影响启动）:",
                 e && e.message);
  }

  // config 键级升级：只动“仍是旧出厂值”的键（用户改过的一律不碰）
  migrateConfigKeys(ws);
  // 拆群开关的回退迁移：把 2026-10-26 自动补的 true 改回 false（用户自己设过的不动）
  ensureEnhancedMode(ws);

  // 出厂清单：把本次真正落盘的文件记进 data/state/factory_manifest.json（合并写）
  recordFactoryManifest(ws, seededRels);

  // 预建 data/ 目录结构（幂等，已有内容不受影响）
  ["data/state", "data/outline/chapters", "data/setting", "data/chapters/raw", "data/chapters/checked", "data/chapters/refined", "data/books"].forEach(d => {
    fs.mkdirSync(path.join(ws, d), { recursive: true });
  });

  fs.writeFileSync(seededMarker, "1");
  fs.writeFileSync(versionMarker, String(SEED_VERSION));
  fs.writeFileSync(appVersionMarker, packVersion);
  if (stale && !firstRun) {
    // ⚠️ 措辞（2026-11-24）：drift 是**刷新前**的基线，不是刷新后的结果。
    // 原句“内容自检发现 N 个文件与安装包不一致”读起来像“刷新完了还是不一致”，
    // 直接把人引到“我的改动没生效”的结论上（我自己就被误导过一次）。
    const why = driftCount > 0
      ? (`刷新前有 ${driftCount} 个文件与安装包不一致`
         + `（缺失 ${drift.missing} / 内容不同 ${drift.changed}`
         + (drift.samples.length ? `，例如 ${drift.samples.slice(0, 3).join("、")}` : "")
         + "）—— 已按安装包内容覆盖")
      : `种子 v${seededVersion} → v${SEED_VERSION}`;
    console.log(`[console] seedWorkspace: 代码已刷新到 ${packVersion}（${why}；用户 data/ 未受影响）`);
  }
}
// 2026-11-25：随包技能卡（payload/skills）与 syncSkills() 同步逻辑一并删除。
// 删因：Hermes 时代遗留；DSH 不读工作区 skills，卡里又是旧 nf_* 工具名。
// 若将来再接外部 agent，按各家自己的技能目录格式生成，不再随包分发。

let BASE = "http://127.0.0.1:" + API_PORT;

let apiProc = null;
let mainWindow = null;

// ---------------------------------------------------------------- 抢端口前先问一句（2026-11-20）
// 旧实现启动时**无条件**杀掉占 8765 的实例。而流水线就跑在 nf_api 自己的进程里
// （nf_api 顶层 `from orchestrator import run`，所以 data/state/run.lock 里的 pid
// 就是 nf_api 的 pid）→ 双击图标 = 把正在写的那一章连进程一起杀掉，界面不报任何错。
// 现在：占端口的进程如果**正是**运行锁的持有者，先弹框问，不许静默杀。
const PIPELINE_WAIT_TICK_MS = 8000;
const PIPELINE_WAIT_MAX_TICKS = 45;      // 约 6 分钟；到点重新问一次，不把应用永久卡在离线态
let pipelineWait = null;                 // {ticks} —— 用户已选"等它写完"

function readRunLockHolder() {
  /** 读 <ws>/data/state/run.lock（与 scripts/utils/run_lock.py 同一份格式）。
   *
   *  没有文件 → null（没有流水线）。文件在但读不出来 → null 也是"不知道"，
   *  交给判据按"没锁"处理并打日志：拦人的理由必须是**读得出的证据**，
   *  读不出来的坏锁如果也去拦，一个陈年坏文件会让软件每次启动都弹框，比丢稿更难解释。
   */
  try {
    const p = path.join(getWorkspaceDir(), "data", "state", "run.lock");
    const d = JSON.parse(fs.readFileSync(p, "utf8"));
    return d && typeof d === "object" ? d : null;
  } catch (e) {
    if (e && e.code !== "ENOENT") {
      console.warn("[console] run.lock 读不出来（按没有流水线处理）:", e.message);
    }
    return null;
  }
}

/** netstat 一次拿全：{端口号 → [pid...]}（只收 LISTENING 行）。
 *
 *  一次 netstat 而不是每个候选端口各跑一遍：换端口时要扫 20 个候选，
 *  逐端口 findstr 在慢机器上能把启动拖到十几秒。
 */
function netstatListeners() {
  const map = new Map();
  try {
    const out = require("child_process").execSync("netstat -ano | findstr LISTENING",
      { stdio: "pipe" }).toString();
    out.split(/\r?\n/).forEach((line) => {
      const pm = line.match(/:(\d+)\s+\S+\s+LISTENING\s+(\d+)/);
      if (!pm) return;
      const port = parseInt(pm[1], 10);
      const pid = String(pm[2]);
      if (!port || !pid || pid === "0") return;
      if (!map.has(port)) map.set(port, []);
      const arr = map.get(port);
      if (arr.indexOf(pid) < 0) arr.push(pid);
    });
  } catch (e) { /* netstat 不可用 = 当作没人占 */ }
  return map;
}

const _cmdlineCache = new Map();
function processCmdline(pid) {
  /** 取某个 PID 的命令行（只用于判定“是不是我们自己的 nf_api”，判完缓存）。
   *
   *  只在端口**已被占用**时才调它 —— 空机器启动一次都不跑，不拖慢冷启动。
   */
  const key = String(pid);
  if (_cmdlineCache.has(key)) return _cmdlineCache.get(key);
  let cmd = "";
  try {
    const r = spawnSync("powershell", ["-NoProfile", "-Command",
      "(Get-CimInstance Win32_Process -Filter \"ProcessId=" + key
      + "\").CommandLine"], { encoding: "utf8", timeout: 4000, windowsHide: true });
    cmd = String((r && r.stdout) || "").trim();
  } catch (e) { /* 取不到 = 不认作自己人（宁可不杀） */ }
  _cmdlineCache.set(key, cmd);
  return cmd;
}

function planStartupPort() {
  /** 启动时定端口（2026-11-24，作者问“用户电脑本来就有 8765 怎么办”）。
   *
   *  三种结果：
   *    · 8765 空着 → 用它；
   *    · 占着的是**我们自己的** nf_api / 持锁的流水线 → 仍用 8765，
   *      后面走既有的“先问一句 / 等它写完”；
   *    · 占着的是陌生程序 → **一个都不杀**，换 8770 起第一个空闲端口，
   *      并把实际地址交给渲染层（否则界面会一直打 8765 上的别人 = 永远离线）。
   */
  const map = netstatListeners();
  const pids = (map.get(API_PORT_DEFAULT) || []).slice();
  const cands = [];
  for (let i = 0; i < 20; i += 1) cands.push(8770 + i);
  const cmds = {};
  pids.forEach((pid) => { cmds[pid] = processCmdline(pid); });
  const d = decideStartupPort({
    defaultPort: API_PORT_DEFAULT,
    portPids: pids,
    lock: readRunLockHolder(),
    cmdlines: cmds,
    candidates: cands,
    takenPorts: Array.from(map.keys()),
  });
  if (d.action === "switch" || d.action === "keep-busy") {
    console.warn("[console] 端口：" + d.note);
  }
  API_PORT = d.port;
  BASE = "http://127.0.0.1:" + API_PORT;
  return d;
}

function killPortOccupants(port) {
  /** 清掉占用 port 的既有监听进程。
   *
   *  返回 {pids, waiting}：waiting=true = 文件正被写、用户选了等 → **一个都不杀**
   *  （调用方负责稍后重试，别当成失败去计重试次数）。
   */
  if (process.platform !== "win32") return { pids: [], waiting: false };
  // 只走一处 netstat（netstatListeners）：这里原本自己再跑一份 findstr，
  // 与上面那份判据各写各的 —— 实测会漏改（2026-11-20 血账）。
  const pids = (netstatListeners().get(Number(port)) || []).slice();
  if (!pids.length) return { pids, waiting: false };

  const lock = readRunLockHolder();
  const d = decidePortTakeover({ lock, portPids: pids });
  if (d.action === "ask") {
    if (!pipelineWait) {
      let choice = 1;   // 弹不出来就按旧的杀（打不开软件是更硬的问题）
      try {
        // 单参形式：不传 browserWindow（此时窗口还没建），避免"第一个参数必须是
        // BrowserWindow"那类签名差异 —— 这段代码跑在 spawn 之前，窗口必然不存在。
        choice = dialog.showMessageBoxSync({
          type: "warning",
          title: "有任务正在写",
          message: "上一次的任务还在写这一本，现在杀掉它会丢掉正在写的那一章。",
          detail: takeoverDetail(lock) + "\n\n"
                  + "等它写完再开，界面上会暂时显示离线；"
                  + "选下面那个按钮会立刻中断，那一段不会进盘。",
          buttons: ["等它写完（推荐）", "强制中断，丢掉正在写的那一章"],
          defaultId: 0,
          cancelId: 0,
          noLink: true,
        });
      } catch (e) {
        console.error("[console] 询问对话框弹不出来，按旧行为清场:", e && e.message);
        choice = 1;
      }
      if (choice === 0) {
        pipelineWait = { ticks: 0 };
        console.log("[console] 8765 上有个正在写的实例（pid " + d.lockPid
                    + "），按用户选择等它写完，不杀。");
        try {
          new Notification({ title: "正在等上一次任务写完",
                             body: "写完后会自动接管；界面上暂时显示离线。" }).show();
        } catch (e) { /* 通知不可用不影响等 */ }
        return { pids, waiting: true };
      }
    } else {
      return { pids, waiting: true };     // 已在等 → 继续等，不重复弹框
    }
  }

  pids.forEach((pid) => {
    // 2026-11-24：**陌生程序一个都不杀**。旧行为是“不是持锁者就杀”，
    // 但占端口的可能是别人的软件（作者之问：用户电脑本来就有 8765 怎么办）。
    // 陌生 → 跳过；启动阶段 planStartupPort 已换到别的端口，
    // 走到这里只可能是竞态（刚被别人抢走），留给重试/提示。
    if (String(pid) !== String(d.lockPid || "") && !isOursProcess(processCmdline(pid))) {
      console.warn("[console] port " + port + " 被陌生进程占用（PID " + pid
                   + "）→ 不动它，改用其他端口或等它释放");
      return;
    }
    console.log("[console] port " + port + " 被既有实例占用（无本会话 GUI token）"
                + " → 杀 PID " + pid + "（树）"
                + (d.lockPid === String(pid) ? "（用户选了强制中断，持锁实例）" : ""));
    if (!killTree(parseInt(pid))) {
      try { process.kill(parseInt(pid)); } catch (e) { /* ignore */ }
    }
  });
  pipelineWait = null;
  return { pids, waiting: false };
}

function schedulePipelineWaitRetry(tryNo) {
  /** 等流水线写完期间的重试：不占端口探测的 3 次配额，到点回去重新问人。 */
  if (!pipelineWait) { startApi(tryNo); return; }
  pipelineWait.ticks += 1;
  if (!shouldKeepWaiting({ ticks: pipelineWait.ticks, maxTicks: PIPELINE_WAIT_MAX_TICKS })) {
    console.log("[console] 已等待约 " + Math.round(
      PIPELINE_WAIT_MAX_TICKS * PIPELINE_WAIT_TICK_MS / 1000) + " 秒仍未写完 → 再问一次");
    pipelineWait = null;
  }
  setTimeout(() => startApi(tryNo), PIPELINE_WAIT_TICK_MS);
}

function startApi(attempt) {
  const tryNo = attempt || 1;
  // 本进程已拉起过 → 不重复 spawn（重启走 debug:restart-api 的 stopApi 前置）。
  if (apiProc) return;
  if (!fs.existsSync(PY)) {
    console.error("[console] python not found:", PY);
    return;
  }
  const net = require("net");
  const tester = net.createServer();
  tester.once("error", (e) => {
    if (e.code === "EADDRINUSE") {
      console.warn(`[console] port ${API_PORT} in use (attempt ${tryNo}), 先判能不能杀...`);
      // Kill whatever is using our port, then retry。
      // ⚠️ 必须杀**整棵树**：旧实现 process.kill(pid) 只杀那一个 PID，
      // 上一轮遗留的 nf_api 孙进程会继续占着端口 → 下轮又撞 → 无限重试。
      // 2026-11-20：这条路以前是**自己另写一份 netstat + 裸杀**，和上面那条
      // 各杀各的 —— 于是"先问一句"只在前一条生效，这条照样把正在写的章打死。
      // 现在两条都走 killPortOccupants，杀不杀只有一处判据。
      const take = killPortOccupants(API_PORT);
      if (take.waiting) {
        try { tester.close(); } catch (err) { /* ignore */ }
        schedulePipelineWaitRetry(tryNo);      // 等它写完，不计入探测重试配额
        return;
      }
      // 重试**有上限**（2026-10-03）：旧实现无条件递归，端口被一个杀不掉的进程占住时
      // 会每秒重试到天荒地老（每次还漏一个 net.Server），界面看起来就是"应用起不来"。
      if (!shouldRetryPortProbe(tryNo)) {
        console.error(`[console] port ${API_PORT} 连续 ${MAX_PORT_PROBE_RETRIES} 次被占用且无法释放`
                      + " → 放弃自动清理；界面会显示离线，"
                      + "请手动结束占用该端口的进程（或重启电脑）后重开应用。");
        try { tester.close(); } catch (e) { /* ignore */ }
        return;
      }
      setTimeout(() => {
        try { tester.close(); } catch (e) { /* ignore */ }
        startApi(tryNo + 1);
      }, 1000);
      return;
    }
    console.error("[console] port probe error:", e);
    try { tester.close(); } catch (err) { /* ignore */ }
  });
  tester.once("listening", () => {
    tester.close();
    // 双绑接管（2026-10-07）：Windows 下 SO_REUSEADDR 会让“端口空闲”探测在
    // 既有实例（MCP 垫片自启 / 上轮遗留）仍在监听时假成功 —— 不清场就双绑，
    // 新连接落进无 GUI token 的旧实例，受保护写入全 403（gui(untrusted)）。
    // spawn 前先清场：8765 只允许本进程注入了本会话 token 的实例持有。
    // 2026-11-20：清场前先判"那个实例是不是正在写" —— 是就等人点头（见 killPortOccupants）。
    const take = killPortOccupants(API_PORT);
    if (take.waiting) {
      schedulePipelineWaitRetry(tryNo);
      return;
    }
    const ws = getWorkspaceDir();
    fs.mkdirSync(ws, { recursive: true });
    const apiScript = path.join(ws, "scripts", "nf_api.py");
    // 日志跟着工作区走：打包态 → %LOCALAPPDATA%\Temp，源码态 → 项目根\Temp
    // （源码态若还写 LOCALAPPDATA，排查时根本找不到这份日志）
    const logDir = isPackaged
      ? path.join(process.env.LOCALAPPDATA || ROOT, "Temp")
      : path.join(ROOT, "Temp");
    fs.mkdirSync(logDir, { recursive: true });
    const logPath = path.join(logDir, "nf_api_child.log");
    const out = fs.openSync(logPath, "a");
    const cmd = PY;
    const args = [apiScript, "--port", String(API_PORT), "--root", ws];
    console.log("[console] spawn nf_api:", cmd, args.join(" "));
    apiProc = spawn(cmd, args, {
      cwd: ws,
      stdio: ["ignore", out, out],
      windowsHide: true,
      // GUI 来源双因子：把会话 token 注入 nf_api 环境（Python 侧 agent_guard 读它
      // 判定“请求是否真来自本桌面端”）。漏注入 = nf_api 不认任何 GUI 来源 →
      // 受保护端点一律 403（fail-closed，宁可拒绝也不放行）。
      // 出厂样例真源（0.6.7）：打包态样例书随包住在安装目录
      // resources/payload/examples，而 nf_api 的 ROOT 被 --root 指向工作区
      // （工作区里没有 examples）→ 不注入这个变量，/factory/list 就永远
      // “样例目录不存在”，出厂内容检测在安装版上等于失效。
      // 源码态 ROOT 就是仓库根，无需注入（注入了也无害：按存在性取）。
      env: isPackaged
        ? { ...process.env, NF_GUI_TOKEN: guiToken,
            NF_SAMPLE_ROOT: path.join(process.resourcesPath, "payload", "examples"),
            NF_APP_VERSION: app.getVersion() }
        : { ...process.env, NF_GUI_TOKEN: guiToken,
            NF_APP_VERSION: app.getVersion() },
    });
    console.log("[console] nf_api child started pid=", apiProc.pid, "log ->", logPath);
    apiProc.on("error", (e) => console.error("[console] nf_api spawn failed:", e));
    apiProc.on("exit", (code) => {
      console.log("[nf_api] exited code=", code);
      apiProc = null;
    });
  });
  tester.listen(API_PORT);
}

function stopApi() {
  if (apiProc) {
    const pid = apiProc.pid;
    // ⚠️ 先杀**整棵树**（2026-10-03）：实测 nf_api 自己还孵着孙进程，
    // 只 `apiProc.kill()` 会让孙子成孤儿继续占 8765 与句柄 —— 那正是
    // “退出后端口还占着 / 下次启动撞端口 / 应用像没死透”的来源。
    if (pid && !killTree(pid)) {
      try { apiProc.kill(); } catch (e) { /* ignore */ }
    }
    apiProc = null;
  }
}

async function waitForApi(timeoutMs = 15000) {
  const t0 = Date.now();
  while (Date.now() - t0 < timeoutMs) {
    try {
      const r = await fetch(BASE + "/health");
      if (r.ok) return true;
    } catch (e) { /* not ready */ }
    await new Promise((r) => setTimeout(r, 400));
  }
  return false;
}

// 数据/产物类路径解析：**workspace 优先，代码根（ROOT）兜底**。
//
// 为什么不能只认 ROOT：打包态 ROOT 指向安装目录里的 `resources/payload`
// （随安装包只读，且 extraResources 里**没有** data/），而 `.env`、`data/`、
// `output/` 全在 workspace（`%APPDATA%\绒花墨坊\workspace`）。
// 用 ROOT 去解析 `.env` 必然“文件不存在”—— 这正是设置页“在文件夹中显示”
// 点了没反应、关于弹窗“打开”按钮打不开产物的根因（2026-10-01 实测反馈）。
function resolveExisting(relPath) {
  const wsAbs = path.resolve(getWorkspaceDir(), relPath);
  if (fs.existsSync(wsAbs)) return wsAbs;
  const rootAbs = path.resolve(ROOT, relPath);
  if (fs.existsSync(rootAbs)) return rootAbs;
  return wsAbs;   // 都不存在 → 回 workspace，报错信息指向用户真实数据区
}

function pathAllowed(p) {
  const norm = path.resolve(p).replace(/\\/g, "/").toLowerCase();
  // 两个根都要算：源码态二者相同（去重无害），打包态分别是 workspace 与 payload。
  // ⚠️ 旧实现只按 ROOT 前缀 slice 计算相对路径 —— 打包态下 workspace 里的路径
  // 会切出一段垃圾 rel，命中不了任何白名单分支，于是**所有**指向用户数据的
  // 打开/预览请求都被判“路径不在白名单”。
  const roots = [...new Set([getWorkspaceDir(), ROOT].map(
    (r) => r.replace(/\\/g, "/").toLowerCase()))];
  let rel = null;
  for (const r of roots) {
    if (norm === r) { rel = ""; break; }
    if (norm.startsWith(r + "/")) { rel = norm.slice(r.length + 1); break; }
  }
  if (rel === null) return false;
  if (rel === "") return true;
  // 允许直接打开这几个白名单目录本身（关于弹窗的“打开目录”按钮）
  // templates = 件五“打开模板目录”：用户要把 .dotx 放进去才能在设置页选到
  if (["data", "output", "logs", "materials", "config", "templates"].includes(rel)) return true;
  if (rel.startsWith("data/") || rel.startsWith("output/")) return true;
  if ((rel.startsWith("logs/") || rel.startsWith("materials/")) && /\.(md|log|json)$/.test(rel)) return true;
  if (rel.startsWith("config/") && /\.(yaml|yml)$/.test(rel)) return true;
  // Agent kickoff 提示词（单一事实源 prompts/agent_kickoff.md）：
  // “接入其他 Agent”设置块要读它展示/复制。精确到这一个文件，不放开整个 prompts/。
  if (rel === "prompts/agent_kickoff.md") return true;
  // 注意：.env 含明文密钥，**刻意不放入外部打开白名单** —— 不再允许用外部编辑器
  // 直接打开（2026-09-19 审查 S7）。如需编辑密钥，请用 GUI 设置页的专用入口，
  // 或由用户自行在文件管理器中打开。
  return false;
}

ipcMain.handle("read-preview", async (e, relPath) => {
  try {
    const abs = resolveExisting(relPath);
    if (!pathAllowed(abs)) return { ok: false, error: "路径不在白名单: " + relPath };
    if (!fs.existsSync(abs)) return { ok: false, error: "文件不存在: " + relPath };
    const stat = fs.statSync(abs);
    if (stat.size > 2 * 1024 * 1024) return { ok: false, error: "文件过大（>2MB）" };
    return { ok: true, content: fs.readFileSync(abs, "utf-8"), size: stat.size };
  } catch (err) {
    return { ok: false, error: String(err) };
  }
});

ipcMain.handle("open-artifact", async (e, relPath) => {
  const abs = resolveExisting(relPath);
  if (!pathAllowed(abs)) return { ok: false, error: "路径不在白名单" };
  const r = await shell.openPath(fs.existsSync(abs) ? abs : path.dirname(abs));
  return r ? { ok: false, error: r } : { ok: true };
});

// 直接用系统默认程序打开文件（用户显式点击“打开”时调用）
ipcMain.handle("open-file", async (e, relPath) => {
  const abs = resolveExisting(relPath);
  if (!pathAllowed(abs)) return { ok: false, error: "路径不在白名单" };
  const r = await shell.openPath(fs.existsSync(abs) ? abs : path.dirname(abs));
  return r ? { ok: false, error: r } : { ok: true };
});

// 在文件管理器中定位 `.env`（含明文密钥：**只定位、不打开**）。
// 2026-09-19 审查 S7 决定程序不代为用外部编辑器打开密钥文件，但当时的实现
// 却把路径解析成 `ROOT/.env`（打包态 = 安装目录里的 payload，那里根本没有 .env）
// → 恒返回“文件不存在”，前端又没检查返回值、照样提示成功 —— 用户看到的是
// “点了没反应”。现在改为解析到 workspace（后端写 .env 的地方），并把
// 失败如实体现在返回值里。本 IPC 只服务 .env，不接受任意路径。
ipcMain.handle("reveal-in-folder", async (e, relPath) => {
  try {
    if (path.basename(String(relPath || "")) !== ".env") {
      return { ok: false, error: "该操作仅支持 .env" };
    }
    const abs = resolveExisting(".env");
    const norm = abs.replace(/\\/g, "/").toLowerCase();
    const allowedRoots = [getWorkspaceDir(), ROOT].map(
      (r) => r.replace(/\\/g, "/").toLowerCase() + "/");
    if (!allowedRoots.some((r) => norm.startsWith(r))) {
      return { ok: false, error: "路径越界" };
    }
    if (!fs.existsSync(abs)) return { ok: false, error: "文件不存在: " + abs };
    shell.showItemInFolder(abs);
    return { ok: true, path: abs };
  } catch (err) {
    return { ok: false, error: String(err) };
  }
});

ipcMain.handle("open-file-dialog", async (e, options = {}) => {
  const openOptions = {
    title: options.title || "选择文件",
    properties: options.properties || ["openFile"],
    filters: options.filters || [
      { name: "素材文件", extensions: ["txt", "md", "markdown", "docx", "doc", "png", "jpg", "jpeg", "gif", "webp"] },
      { name: "所有文件", extensions: ["*"] },
    ],
  };
  // 2026-12-31：可选起始目录（只作系统对话框的初始位置，不改变返回值语义）。
  const start = typeof options.defaultPath === "string" ? options.defaultPath.trim() : "";
  if (start) openOptions.defaultPath = start;
  const result = await dialog.showOpenDialog(mainWindow, openOptions);
  if (result.canceled || !result.filePaths?.length) {
    return { ok: false, error: "未选择文件" };
  }
  return { ok: true, paths: result.filePaths };
});

// ---------------------------------------------------------------------------
// 接入其他 Agent（2026-10-06 对齐方寸“接入其他 Agent”设置页）
// 生成 MCP 配置段（按安装态/源码态算真实路径）+ 打开目标配置文件。
// 纪律：路径**全在主进程计算**，渲染进程只拿结果；open 只接受三个固定 target，
// 不接受任意路径（否则这就是一个任意文件打开后门）。
function agentConnectPaths() {
  const os = require("os");
  // MCP 客户端 spawn 的是**stdio 进程** → 必须 console 版 python.exe
  // （源码态 PY 用的 pythonw.exe 没有 stdio，配置段里不能用它）。
  const pythonCmd = isPackaged
    ? path.join(process.resourcesPath, "runtime", "python", "python.exe")
    : path.join(ROOT, ".venv", "Scripts", "python.exe");
  const bridgePath = isPackaged
    ? path.join(process.resourcesPath, "payload", "scripts", "nf_mcp_stdio_bridge.py")
    : path.join(ROOT, "scripts", "nf_mcp_stdio_bridge.py");
  // 2026-11-25 技能卡已删（Hermes 时代遗留；DSH 不读工作区 skills，
  // 且卡里写的是旧 nf_* 工具名，与 DSH 的 mofang_* 对不上）。
  // 自装指令只保留 MCP 配置，不再指向 SKILL.md。
  // 2026-12-23（卡 9997f63c）：三家配置落点不再写死 —— 按环境根 + 存在性探测；
  // 找不到就是 detected:false + checked 列表，页面/自装指令如实说“未检测到”。
  const targets = appProbe.probeConnectTargets({
    env: process.env,
    exists: (p) => fs.existsSync(p),
    homedir: os.homedir(),
  });
  return {
    pythonCmd, bridgePath,
    targets,
    hermesConfig: targets.hermes.configPath,
    claudeConfig: targets.claude.configPath,
    clineConfig: targets.cline.configPath,
    hermesDetected: targets.hermes.detected,
    claudeDetected: targets.claude.detected,
    clineDetected: targets.cline.detected,
  };
}

ipcMain.handle("agent-connect:info", async () => {
  const p = agentConnectPaths();
  const jsonSnippet = JSON.stringify({
    mcpServers: {
      novelforge: { command: p.pythonCmd, args: [p.bridgePath] },
    },
  }, null, 2);
  const yamlSnippet = [
    "mcp_servers:",
    "  novelforge:",
    "    command: " + p.pythonCmd,
    "    args:",
    "      - " + p.bridgePath,
    "    enabled: true",
  ].join("\n");
  // MCP 8766 现状探针（垫片自启动只覆盖 8765；8766 由 nf_api 连带拉起）
  const mcpListening = await new Promise((resolve) => {
    try {
      const net = require("net");
      const sock = net.connect({ host: "127.0.0.1", port: 8766, timeout: 400 });
      sock.on("connect", () => { sock.destroy(); resolve(true); });
      sock.on("error", () => resolve(false));
      sock.on("timeout", () => { sock.destroy(); resolve(false); });
    } catch (e) { resolve(false); }
  });
  return {
    ok: true,
    packaged: isPackaged,
    version: app.getVersion(),
    pythonCmd: p.pythonCmd,
    bridgePath: p.bridgePath,
    hermesConfig: p.hermesConfig,
    claudeConfig: p.claudeConfig,
    clineConfig: p.clineConfig,
    hermesDetected: p.hermesDetected,
    claudeDetected: p.claudeDetected,
    clineDetected: p.clineDetected,
    targets: p.targets,
    jsonSnippet, yamlSnippet,
    mcpListening,
    mcpConfigured: false,   // 客户端配置在外部文件里，本进程无法可靠判读——由用户点“打开”自查
  };
});

ipcMain.handle("agent-connect:open-config", async (e, target) => {
  try {
    const p = agentConnectPaths();
    const t = p.targets[String(target || "")];
    if (!t) return { ok: false, error: "未知目标: " + target };
    const abs = t.configPath;
    // 找不到就如实说“未检测到”，不拿预期路径冒充已找到、也不乱开目录
    if (!t.detected || !abs) {
      return {
        ok: false, detected: false, existed: false, path: "", checked: t.checked,
        error: "未检测到 " + t.name + " 的配置文件（已按环境根探测 " + t.checked.length + " 处："
          + t.checked.join("；") + "）。装好对应客户端后重开本页再探；不要凭空造目录。",
      };
    }
    if (fs.existsSync(abs)) {
      const err = await shell.openPath(abs);
      return err ? { ok: false, error: err, path: abs }
                 : { ok: true, path: abs, existed: true };
    }
    // 文件还没有 → 打开所在目录（让用户看清位置；绝不代创建外部工具的配置）
    const dir = path.dirname(abs);
    const err2 = fs.existsSync(dir) ? await shell.openPath(dir) : "";
    return { ok: !err2, path: abs, existed: false,
             message: "配置文件尚不存在，已打开所在目录: " + dir };
  } catch (err) {
    return { ok: false, error: String(err) };
  }
});

// ---------------------------------------------------------------------------
// 诊断与调试入口（2026-10-06 对齐方寸“诊断日志抽屉 / 🩺 诊断页签”）
// 纪律：全部是**固定目标**操作（自家日志文件、DevTools、自家后端进程），
// 不接受渲染进程传来的任意路径 / 任意命令 —— 否则这就是后门。
function nfApiLogPath() {
  const logDir = isPackaged
    ? path.join(process.env.LOCALAPPDATA || ROOT, "Temp")
    : path.join(ROOT, "Temp");
  return path.join(logDir, "nf_api_child.log");
}

ipcMain.handle("debug:info", async () => {
  // 后端健康与“谁在服务 8765”分开报：GUI 自己的子进程挂了但外部进程在服务
  // 时，光看 apiProc 会误判。
  let healthOk = false;
  try {
    const r = await fetch(BASE + "/health");
    healthOk = r.ok;
  } catch (e) { /* 离线 */ }
  return {
    ok: true,
    version: app.getVersion(),
    packaged: isPackaged,
    platform: process.platform,
    electron: process.versions.electron,
    node: process.versions.node,
    logPath: nfApiLogPath(),
    logExists: fs.existsSync(nfApiLogPath()),
    codeRoot: ROOT,                       // 代码根（源码仓 / 安装目录 payload）
    projectRoot: getWorkspaceDir(),       // 数据根（项目根 = 书稿所在）
    projectRootSource: getWorkspaceSource(),
    apiBase: BASE,
    apiChildPid: apiProc ? apiProc.pid : null,
    apiHealthy: healthOk,
    devtoolsOpen: mainWindow ? mainWindow.webContents.isDevToolsOpened() : false,
  };
});

// 打开后端日志文件（固定路径，唯一目标）
ipcMain.handle("debug:open-log", async () => {
  const p = nfApiLogPath();
  if (!fs.existsSync(p)) {
    return { ok: false, path: p, error: "日志文件尚不存在: " + p };
  }
  const err = await shell.openPath(p);
  return err ? { ok: false, path: p, error: err } : { ok: true, path: p };
});

// DevTools 开关（打包态没有开发菜单 —— 这就是“像样的调试入口”的开发者半边）
ipcMain.handle("debug:devtools", async () => {
  if (!mainWindow) return { ok: false, error: "窗口不存在" };
  const wc = mainWindow.webContents;
  if (wc.isDevToolsOpened()) {
    wc.closeDevTools();
    return { ok: true, open: false };
  }
  wc.openDevTools({ mode: "detach" });
  return { ok: true, open: true };
});

// 重启后端 API（杀自家子进程 → 重新 startApi → 等 /health）
ipcMain.handle("debug:restart-api", async () => {
  stopApi();
  startApi();
  const healthy = await waitForApi(20000);
  return { ok: healthy, healthy, logPath: nfApiLogPath() };
});

// 审批门系统通知（2026-10-06 修“通知权限是死按钮”）
//
// 旧实现：渲染进程 Notification.requestPermission()。它只在 permission === "default"
// 时才动作，而打包态 Electron 里权限通常已是 granted/denied → 按钮点了毫无反应，
// 且授权结果从不回显 —— 用户看到的就是一颗死按钮（而且就算点了也常常弹不出通知）。
//
// 现在：主进程 new Notification().show()，OS 级通知、**无需授权**、不存在权限弹窗。
// 方寸桌面版同款方案（fangcun/desktop/src/main/services/notifier.ts）。
// 渲染进程保留浏览器通知作为回退（浏览器预览模式下没有 mofangAPI）。
ipcMain.handle("notify:gate", async (e, opts) => {
  try {
    const o = opts || {};
    if (!Notification.isSupported()) {
      return { ok: false, error: "当前系统不支持桌面通知" };
    }
    const n = new Notification({
      title: String(o.title || "绒花墨坊"),
      body: String(o.body || ""),
      silent: false,
    });
    n.show();
    return { ok: true, mode: "system" };
  } catch (err) {
    return { ok: false, error: String((err && err.message) || err) };
  }
});

// 打开外部链接（关于页的 GitHub/许可等）。只放行 http(s)，其它协议一律拒绝
ipcMain.handle("open-external", async (e, url) => {
  try {
    const u = new URL(String(url || ""));
    if (u.protocol !== "http:" && u.protocol !== "https:") {
      return { ok: false, error: "只允许打开 http/https 链接" };
    }
    await shell.openExternal(u.toString());
    return { ok: true };
  } catch (err) {
    return { ok: false, error: String((err && err.message) || err) };
  }
});

// 应用与运行环境概览（关于弹窗的 Electron 侧信息）
ipcMain.handle("app:about", async () => ({
  version: app.getVersion(),
  electron: process.versions.electron,
  chrome: process.versions.chrome,
  node: process.versions.node,
  packaged: app.isPackaged,
  userDataDir: app.getPath("userData"),
  // projectRoot = **用户数据根**（.env / data / output 所在处）；
  // 打包态它与安装目录里的 codeRoot（payload）不是同一个地方，
  // 排查“东西写到哪去了”时必须能分别看到。
  projectRoot: getWorkspaceDir(),
  codeRoot: ROOT,
  apiPort: API_PORT,
}));

// 提示词模板：代理到 nf_api（白名单/备份逻辑以 Python 侧为唯一真源，此处再做一次前置校验）
const PROMPT_NAME_RE = /^stage[1-7]_.*\.md$/;

function promptNameAllowed(name) {
  if (typeof name !== "string" || !name) return false;
  if (name.includes("..") || name.includes("/") || name.includes("\\")) return false;
  return PROMPT_NAME_RE.test(name);
}

async function apiJson(path, method = "GET", body = null) {
  const opt = { method, headers: { "Content-Type": "application/json" } };
  if (body) opt.body = JSON.stringify(body);
  const r = await fetch(BASE + path, opt);
  let data = {};
  try { data = await r.json(); } catch (e) { /* 非 JSON 响应 */ }
  return { status: r.status, data };
}

ipcMain.handle("prompts:list", async () => {
  try {
    const r = await apiJson("/prompts/list");
    if (r.status !== 200) return { ok: false, error: r.data.error || "HTTP " + r.status };
    return { ok: true, items: r.data.items || [], count: r.data.count || 0 };
  } catch (err) {
    return { ok: false, error: "nf_api 不可用: " + String(err && err.message || err) };
  }
});

ipcMain.handle("prompts:get", async (e, name) => {
  if (!promptNameAllowed(name)) return { ok: false, error: "文件名不在白名单: " + String(name) };
  try {
    const r = await apiJson("/prompts/get?name=" + encodeURIComponent(name));
    if (r.status !== 200) return { ok: false, error: r.data.error || "HTTP " + r.status };
    return { ok: true, ...r.data };
  } catch (err) {
    return { ok: false, error: "nf_api 不可用: " + String(err && err.message || err) };
  }
});

ipcMain.handle("prompts:save", async (e, name, content) => {
  if (!promptNameAllowed(name)) return { ok: false, error: "文件名不在白名单: " + String(name) };
  if (typeof content !== "string") return { ok: false, error: "content 必须为字符串" };
  try {
    const r = await apiJson("/prompts/save", "POST", { name, content });
    if (r.status !== 200) return { ok: false, error: r.data.error || "HTTP " + r.status };
    return { ok: true, ...r.data };
  } catch (err) {
    return { ok: false, error: "nf_api 不可用: " + String(err && err.message || err) };
  }
});

// 用户风格笔记：代理到 nf_api（project.yaml 定向改写 + 备份逻辑以 Python 侧为唯一真源）
ipcMain.handle("style-notes:get", async () => {
  try {
    const r = await apiJson("/config/style_notes");
    if (r.status !== 200) return { ok: false, error: r.data.error || "HTTP " + r.status };
    return { ok: true, content: r.data.content || "" };
  } catch (err) {
    return { ok: false, error: "nf_api 不可用: " + String((err && err.message) || err) };
  }
});

ipcMain.handle("style-notes:save", async (e, content) => {
  if (typeof content !== "string") return { ok: false, error: "content 必须为字符串" };
  if (content.length > 4000) return { ok: false, error: "风格笔记过长（上限 4000 字）" };
  try {
    const r = await apiJson("/config/style_notes", "POST", { content });
    if (!r.data.ok) return { ok: false, error: r.data.error || r.data.message || "HTTP " + r.status };
    return { ok: true, message: r.data.message || "已保存" };
  } catch (err) {
    return { ok: false, error: "nf_api 不可用: " + String((err && err.message) || err) };
  }
});

// 自动更新 IPC
//
// ⚠️ 返回值必须**只含可序列化字段**：`autoUpdater.checkForUpdates()` 的结果里有
// `cancellationToken`（CancellationToken 实例，带 EventEmitter）与 `downloadPromise`，
// 直接经 IPC 回传会触发 "An object could not be cloned"，invoke 直接 reject。
// 前端当时没有 try/catch → 未捕获的 rejection，`checkingUpdate` 永远停在 true，
// 按钮卡在“检查中…”并保持 disabled —— 表现就是“检查更新点了没反应 / 功能没了”。
ipcMain.handle("updater:check", async () => {
  if (!autoUpdater) {
    return { ok: false, uninitialized: true,
             error: "本机未启用自动更新（开发模式或便携版），请用“下载新版本”" };
  }
  try {
    const result = await autoUpdater.checkForUpdates();
    const info = (result && result.updateInfo) || {};
    return {
      ok: true,
      currentVersion: app.getVersion(),
      version: info.version || "",
      releaseDate: info.releaseDate || "",
    };
  } catch (e) {
    const msg = e.message || "";
    if (msg.includes("404") || msg.includes("no published versions")) {
      return { ok: false, noUpdate: true, error: "暂无更新（当前已是最新版本）" };
    }
    return { ok: false, error: msg.slice(0, 200) };
  }
});

ipcMain.handle("updater:quitAndInstall", () => {
  if (autoUpdater && updateDownloaded) {
    // 更新安装期间**关掉硬退出看门狗**：安装器要接管退出流程，
    // 5 秒后强杀 Electron 可能打断安装器启动（用户点了“重启安装”却什么都没发生）。
    updateInstalling = true;
    if (closeAskTimer) { clearTimeout(closeAskTimer); closeAskTimer = null; }
    autoUpdater.quitAndInstall();
  }
});

ipcMain.handle("updater:status", () => ({
  available: updateAvailable,
  downloaded: updateDownloaded,
  initialized: autoUpdater !== null,
  packaged: app.isPackaged,
  portable: !!process.env.PORTABLE_EXEC_DIR,
  version: app.getVersion(),
  dev: process.env.NODE_ENV === "development" || !app.isPackaged,
}));

// ---- GUI 来源 token（2026-10-06 红队修复）----
// 渲染层 api() 从这里取会话 token，随请求头带给 nf_api。
// 只发给本应用渲染进程（contextIsolation 下外部脚本摸不到 mofangAPI）。
ipcMain.handle("gui-token:get", () => guiToken);

// ---- 退出守卫 IPC（2026-10-03）----
// 渲染进程上报 busy（有运行中 job / 未审批阶段）；主进程据此决定关窗要不要拦。
ipcMain.on("app:busy", (e, busy) => { rendererBusy = !!busy; });
// ---- 退出必确认设置（2026-10-06：默认任何关窗都确认，设置页可关）----
ipcMain.handle("app:get-confirm-on-exit", () => ({ ok: true, confirmOnExit }));
ipcMain.handle("app:set-confirm-on-exit", (e, v) => {
  confirmOnExit = !!v;
  const ok = writeConsoleSettings({ confirmOnExit });
  console.log("[console] confirmOnExit ->", confirmOnExit);
  return { ok, confirmOnExit };
});

// 渲染进程回执“确认框已弹出/已接手”（2026-10-07 修“几秒后自动退出”）：
// 收到回执立刻撤看门狗 —— 确认框在场绝不计时自动退；没回执才走 5s 强退
// （渲染进程死掉时兜底，不把用户关在应用里）。
ipcMain.on("app:close-answered", () => {
  closeAskAnswered = true;
  if (closeAskTimer) { clearTimeout(closeAskTimer); closeAskTimer = null; }
});

// 用户在应用内确认框里点了“确认退出”→ 真正关窗（isQuitting=true 后 close 不再被拦）。
ipcMain.handle("app:quit-confirmed", () => {
  isQuitting = true;
  if (closeAskTimer) { clearTimeout(closeAskTimer); closeAskTimer = null; }
  console.log("[console] 用户确认退出");
  stopApi();
  if (mainWindow && !mainWindow.isDestroyed()) mainWindow.close();
  else forceQuit("confirmed-no-window");
  return { ok: true };
});
// 用户点了“取消”→ 只记一笔，让下次关窗还能再问（不改变 busy 状态）。
ipcMain.handle("app:quit-canceled", () => {
  console.log("[console] 用户取消退出");
  if (closeAskTimer) { clearTimeout(closeAskTimer); closeAskTimer = null; }
  lastCloseAskAt = 0;
  return { ok: true };
});

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1280,
    height: 860,
    minWidth: 980,
    minHeight: 640,
    title: "绒花墨坊",
    // Windows 用多尺寸 ICO（系统按 DPI 自动选帧，避免高分屏模糊）；其余平台用 256px PNG
    icon: path.join(__dirname, "..", "build", process.platform === "win32" ? "icon.ico" : "icon.png"),
    autoHideMenuBar: true,
    backgroundColor: "#eef0f4",
    webPreferences: {
      preload: path.join(__dirname, "..", "preload", "index.js"),
      contextIsolation: true,
      nodeIntegration: false,
      // 端口可能不是 8765（见 decideStartupPort）→ 由 preload 转给渲染层，
      // 免得界面一直打 8765 上的**别人**（那正是"界面永远离线"的样子）。
      additionalArguments: ["--nf-api-base=" + BASE],
    },
  });
  if (process.env.NODE_ENV === "development") {
    mainWindow.loadURL("http://localhost:5180");
    mainWindow.webContents.openDevTools({ mode: "detach" });
  } else {
    mainWindow.loadFile(path.join(__dirname, "..", "renderer", "dist", "index.html"));
  }
  // ---- 调试入口快捷键（2026-10-06 对齐方寸）----
  // 打包态没有开发菜单可点，Ctrl+Shift+I / F12 是开发者的常驻通道；
  // 普通用户的入口在 设置 → 诊断与调试（日志 / 重启后端 / 诊断信息）。
  // preventDefault 后由这里唯一处理，不与 Chromium 默认快捷键叠成“按一次开两次”。
  mainWindow.webContents.on("before-input-event", (event, input) => {
    if (input.type !== "keyDown") return;
    const isToggle = input.key === "F12"
      || (input.control && input.shift && (input.key === "I" || input.key === "i"));
    if (!isToggle) return;
    event.preventDefault();
    const wc = mainWindow && mainWindow.webContents;
    if (!wc) return;
    if (wc.isDevToolsOpened()) wc.closeDevTools();
    else wc.openDevTools({ mode: "detach" });
  });
  // ---- 退出守卫（2026-10-03 修“关不掉”）----
  // 关窗时**由主进程**决定拦不拦：渲染进程只上报 busy，确认走应用内对话框。
  // 判据在 quitGuard.shouldGuardClose（纯函数，可单测）。
  mainWindow.on("close", (e) => {
    if (!shouldGuardClose({ rendererBusy, isQuitting, lastAskAt: lastCloseAskAt,
                            now: Date.now(), confirmOnExit })) {
      return;                       // 没在忙 / 已确认 / 连点合并 → 放行
    }
    e.preventDefault();
    askRendererToClose();
  });
  mainWindow.on("closed", () => { mainWindow = null; });
  // 外链一律交给系统浏览器；窗口内导航只允许本地页面（file:// 与 dev server）
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:/i.test(url)) shell.openExternal(url);
    return { action: "deny" };
  });
  mainWindow.webContents.on("will-navigate", (e, url) => {
    const okLocal = url.startsWith("file://") || url.startsWith("http://localhost:5180");
    if (!okLocal) {
      e.preventDefault();
      if (/^https?:/i.test(url)) shell.openExternal(url);
    }
  });
  mainWindow.show();
  mainWindow.focus();
  mainWindow.center();
  mainWindow.maximize();
}

app.whenReady().then(async () => {
  confirmOnExit = readConsoleSettings().confirmOnExit !== false;   // 默认开
  seedWorkspace();
  // 审批门的配置迁移（2026-11-24）：工作区的 config/system.yaml **永远不会被升级覆盖**
  // （seedWorkspace 只补缺失文件），所以阶段 4 那道新门必须在这里单独迁一次 ——
  // 否则老用户永远看不到它，功能等于没做。放在 seedWorkspace 之后：首启时配置刚播下来。
  migrateGate4(path.join(getWorkspaceDir(), SEED_CONFIG_DIR));
  // 判定口径对齐（2026-11-29）：与审批门同族 —— 工作区的 data/ 不会被升级覆盖，
  // 旧出厂值 5000/9000 会一直留着，跟写作区间 4000-7200 对不上（同一章两个结论）。
  // 只在口径从未被作者改过时动手（calibrated/history 是那道闸）。
  migrateCaliber(getWorkspaceDir());
  // 2026-11-25：syncSkills() 已删（随包技能卡不再分发）
  const ws = getWorkspaceDir();
  const seedMarker = path.join(ws, ".seeded");
  const configOk = fs.existsSync(path.join(ws, "config", "system.yaml"));
  console.log("[console] app ready, ROOT=", ROOT, "workspace=", ws, "seeded=", fs.existsSync(seedMarker), "configOk=", configOk);
  if (!configOk) {
    console.error("[console] FATAL: workspace missing config/system.yaml after seedWorkspace()");
    dialog.showErrorBox("启动失败", "工作区配置文件缺失，请尝试删除 %APPDATA%\\绒花墨坊\\workspace 后重新启动。");
    app.quit();
    return;
  }
  setupAutoUpdater();
  // 定端口要在 startApi（spawn）与 createWindow（把地址交给渲染层）**之前**：
  // 8765 被别人的程序占着时这里会换到 8770+，见 planStartupPort。
  planStartupPort();
  startApi();
  const ok = await waitForApi();
  console.log("[console] nf_api health:", ok ? "ok" : "timeout");
  if (!ok) console.error("[console] nf_api health check timed out (UI will show offline)");
  createWindow();
  // 启动后 3 秒检查更新（避免阻塞 UI 初始化）
  if (autoUpdater) {
    setTimeout(() => {
      autoUpdater.checkForUpdates().catch((e) => console.error("[updater] check failed:", e.message));
    }, 3000);
  }
  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on("window-all-closed", () => {
  isQuitting = true;
  stopApi();
  app.quit();
});

// 退出流程：先标记 isQuitting（让 close 处理器不再拦），再杀子树，
// 最后挂一个**硬退出看门狗** —— 任何环节卡住（子进程杀不掉、窗口不肯关）
// 都会在 5 秒后被 `app.exit(0)` 强制收场。宁可丢掉一次清理，也不能把用户关在应用里。
app.on("before-quit", () => {
  isQuitting = true;
  if (closeAskTimer) { clearTimeout(closeAskTimer); closeAskTimer = null; }
  stopApi();
  const t = setTimeout(() => {
    if (updateInstalling) return;   // 更新安装器接管中，不抢它的退出
    console.error("[console] 退出流程超时（5s）→ 强制 exit");
    forceQuit("before-quit-timeout");
  }, 5000);
  if (t.unref) t.unref();          // 正常退出时不要因为这个 timer 多活 5 秒
});
app.on("quit", () => { isQuitting = true; });
process.on("exit", stopApi);
