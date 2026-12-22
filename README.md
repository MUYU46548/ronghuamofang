# 绒花墨坊（Ronghua Mofang）

> 基于AI的长篇小说创作工具 —— 机器包办苦力（素材归并→大纲→写作→检查→润色→Word），你保留审批权和最终精修权。
> 八阶段流水线自动执行，关键节点设审批门：随时暂停、打回、重跑，token 用量逐笔记账并可熔断。

**对外品牌名：绒花墨坊**（`ronghuamofang`）。

> 界面截图见应用内“关于”页，或 GitHub Releases 的发布说明。
> 本仓库不放截图：`docs/` 是开发向的工作记录，不随仓库分发（见 `.gitignore` 说明）。

本项目**使用AI辅助开发**。

## 特性

- **八阶段流水线**：素材归并 → 整体大纲 → 逐章大纲 → 逐章写作 → 逻辑检查 → 润色 → Word 成品 → Markdown 分卷导出
- **一键工作流**：步骤条 + “执行下一步”（`Space`）+ 选阶段费用预估，跑到审批门自动暂停
- **审稿辅助**：章节审查出报告 → 逐条接受/忽略 → 批量精修建议（改稿前自动备份，字数 ±20% 铁律）
- **校对与文风**：确定性校对（标点/错字/节奏，零 token）+ 文风特征分析与偏差报告
- **断点续跑**：每章落盘 + `progress.json` + SQLite 记账，中断/熔断后从断点继续，不重复烧 token
- **成本估算透明**：逐次调用记 token、按阶段聚合、撞上 token 上限自动停（DSH 走订阅，金额恒 0）
- **模板与代码分离**：提示词在 `prompts/`、Word 版式在 `templates/`，改文件即可，无需改代码
- **Word 成品出口校验**：`template_check.py` 逐项核对成品与模板（四占位符零残留 / 章节层级逐条映射 / 字体段落与模板**逐字一致** / 页面设置 / 目录域 / 章前分页），零 LLM，退出码 0 才算过关
- **Word 模板图形化管理**：设置 →“Word 模板”下拉选 `.dotx`/`.docx`、一键打开模板目录、恢复出厂模板；写入自动备份，无需手改配置文件
- **数据本地存储**：素材、大纲、章节、成品全部留在本机；除模型 API 和自动更新（GitHub Releases）外不向外发送数据

## 安装与启动

### 方式一：安装包（Windows，推荐）

1. 到 [Releases](https://github.com/MUYU46548/ronghuamofang/releases) 下载
2. 安装并启动绒花墨坊
3. 首次启动可按向导进行设置，您也可以稍后自行更改

> 目前仅支持Windows操作系统，开发及测试环境为Win 11，尚未在旧版系统上进行深入测试。

绒花墨坊现已支持开箱即用的**桌面端**，您可以直接从Release中下载最新版。

安装包未做代码签名，Windows SmartScreen可能提示"未知发布者"，选“仍要运行”即可。为了您的设备安全，强烈建议只从官方供应渠道下载本应用，并核对哈希值，使用可靠杀毒软件进行安全扫描。

### 方式二：源码运行（开发/自定义）

前置：Windows 10/11、Python 3.11、Node.js 20+。

命令按 **PowerShell / cmd** 写（逐行执行，**不含 `&&`** —— Windows PowerShell 5.1 不认它）：

```powershell
git clone https://github.com/MUYU46548/ronghuamofang.git
cd ronghuamofang

python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

copy .env.example .env
# 只有一种情况要动 .env：你想把 DSH 用的 provider key 放在项目里。
# DSH 的 headless 档按“启动进程的环境 → 工作目录 .env → ~/.dsh/.env”找 Key，
# 而墨坊会把项目 .env 注入子进程环境 —— 所以填在这里 DSH 也拿得到。
# 不填也行：只要 ~/.dsh/.env 里已经有 Key（桌面端配过），直接就能跑。
# 墨坊自己不读这些 Key、也不做任何模型调用，模型与渠道全由 DSH 决定。

# config/project.yaml 发布后不再随仓库分发（里面是你的书名/署名/剧情）。
# 它不存在时才复制模板；已存在就别执行这一行（会覆盖你写的书名）：
copy config\project.yaml.example config\project.yaml

cd console
npm install        # 自带 prepare 步骤，会拉 Electron 运行时
npm run build      # 生成 renderer/dist（生产模式加载它）
cd ..
```

> 用 Git Bash 的话：`copy` → `cp`，`\` → `/`，其余逐行相同。

启动桌面控制台：

```powershell
.\console\启动控制台.bat
# 等价于 console\node_modules\electron\dist\electron.exe . --disable-gpu
```

也可以只用命令行跑管线（见下方“常用命令”）。

## 首次使用（四步）

1. **放素材** —— `materials/raw/` 放设定卡（`.md`）；随手写的碎片丢 `materials/original_scraps/`（自由命名、不进 Git）
2. **建项目** —— “项目”页签 →“＋ 新建项目”（书名/类型/章数一键创建，自动快照并归档旧项目）
3. **跑流水线** —— “流水线”页签 →“一键工作流 → 执行下一步”；审批门出现在“收件箱”
4. **验收交付** —— “审稿”逐条决策 →“校对”体检 →“导出”出 Word 成品

### 控制台快捷键

| 按键 | 作用 |
|------|------|
| `Ctrl + K` | 命令面板（搜索所有操作：运行阶段 / 切页签 / 审稿 / 导出 / 主题） |
| `Space` | 执行下一步 / 停止当前任务 |
| `R` | 刷新状态与成本 |
| `1`–`9`、`0` | 切换页签（流水线/章节/素材/设定/大纲/分章/审稿/校对/文风/收件箱） |
| `?` | 快捷键说明 |
| `Esc` | 关闭当前弹层 |

点左上角 **LOGO** 打开“关于”（版本 / 运行环境 / 数据位置 / 快速上手 / 许可）；
点左侧 **书名** 直达“项目”页签。

“设置”页分八类：引擎与模型 / 预算与止烧 / 通知与退出 / Agent 接入 /
风格与提示词 / **Word 模板** / 外观与更新 / 诊断与调试。

## 常用命令

| 操作 | 命令（项目根，用 `.venv` 的 python） |
|------|--------------------------------------|
| **一屏全景（先跑这条）** | `python scripts/nfctl.py status`（离线，不启服务） |
| **环境自检** | `python scripts/nfctl.py check`（含配置重复键检测） |
| **全量测试** | `python scripts/nfctl.py test`（跑 tests/ 全部自检） |
| 全流程启动（断点续跑） | `python scripts/orchestrator.py` |
| 从阶段 N 重跑 | `python scripts/orchestrator.py --from N` |
| 只跑阶段 N | `python scripts/orchestrator.py --stage N` |
| 审批 / 撤销审批 | `python scripts/approve.py --stage 2 [--revoke]` |
| 打回阶段（清下游+重置） | `python scripts/reject.py --stage N "原因"` |
| 大纲精修（定向修订） | `python scripts/refine_outline.py "意见"` |
| 章节精修 | `python scripts/refine_chapter.py 3 "意见"` |
| 章节审查 / 批量精修 | `python scripts/chapter_review.py` / `python scripts/batch_refine.py --report data/outline/review_report.json` |
| 校对（确定性，零 token） | `python scripts/proofread.py --scope refined` |
| 生成前费用预估 | `python scripts/estimate_tokens.py [--stage 4]` |
| 成本报告 | `python scripts/cost_report.py [--by-chapter]` |
| 多书切换 | `python scripts/switch_book.py --list` / `--archive` / `--restore "书名"` |
| 项目快照 | `python scripts/snapshot.py "标签"` |
| 本地 API 服务 | `python scripts/nf_api.py`（默认 127.0.0.1:8765） |
| Word 成品出口校验（零 LLM） | `python scripts/template_check.py` |
| 桌面控制台 | `console\启动控制台.bat` |

完整命令表（90+ 条，含全部自检脚本）见 `docs/commands.md`（本机开发向）；开发约定、踩坑与阶段语义见 `AGENTS.md`。

## 目录结构

请以最新代码结构为准，本小节仅供参考。

```
ronghuamofang/
├── console/          # Electron 桌面控制台（main / preload / src + Vite 构建产物）
├── scripts/          # orchestrator.py 主调度 + stage1-7 + nf_api.py + utils/
├── prompts/          # 八阶段提示词模板（可热改）+ reference/ 实战咒语
├── templates/        # Word 版式模板（.dotx / .docx）
├── config/           # system.yaml（预算/闸门等运行口径）+ project.yaml（书名/类型/章数）
├── materials/        # raw/ 结构化素材卡；original_scraps/ 私人碎片（不进 Git）
├── data/             # 运行时数据：setting/outline/chapters/summaries/state（不进 Git）
├── history/          # 版本快照（每阶段成功后自动生成，不进 Git）
├── logs/             # runs.db（运行/章节/成本 SQLite）
├── output/           # 最终交付 *.docx（不进 Git）
├── docs/             # 开发向工作记录与截图（**不随仓库分发**；用户手册在 console/src/help/）
└── Temp/             # 开发期自检脚本与截图（不进 Git）
```

## 数据与隐私

- 所有创作数据在本机：`data/`（运行产物）、`history/`（快照）、`output/`（成品）
- **墨坊不做任何模型调用，也不保存任何 API Key**（2026-11-25 起）：
  模型与渠道全部由 DSH 决定，凭据在 DSH 自己的配置里（`~/.dsh/.env`）。
  墨坊只发任务书、只收结果，界面里没有填 Key 的地方。
  项目 `.env` 仍可给 DSH 用（墨坊会把它注入 DSH 子进程环境），但墨坊自己不读。
- 支持 Obsidian 设定库只读引用（`obsidian_postprocess.py` 生成 markdown 文件，可手动导入 Obsidian）
- 知识库（设定库）由你自行选择接入的目录与排除的文件夹；未被排除的笔记可能作为提示词发给
  DSH 所连接的模型服务。外部 Agent 获得你授权后可读取你接入的文件。
  **API Key、密码、令牌等密钥和隐私信息请自行保管，不要放进知识库读取路径或会被读取的项目文件。**
- 除 DSH 调用模型和自动更新（GitHub Releases）外，程序不发起任何外部网络请求

## 常见问题

**Q：控制台显示“离线”？**
`nf_api` 子进程没起来。看 `%LOCALAPPDATA%\Temp\nf_api_child.log`，或在控制台内
命令面板 → “查看运行日志”。

**Q：外部 Agent（MCP）连不上 / 报“8766”的错？**
两层要分清：**8766 = MCP 传输层**，**8765 = 服务本体（nf_api）**。若报“无法连接 8765 服务本体”，缺的是**服务本体**：在项目根跑
`python scripts/nf_api.py`（或直接打开控制台），确认 `http://127.0.0.1:8765/health`
可访问后重试 —— 8766 的报错不代表 8765 有问题，别拿 A 层的错去修 B 层的服务。
另：8766 是“TCP + 换行分帧”的**非标** JSON-RPC，标准 MCP 客户端
（Claude Code / Cline / Hermes）**不能直连** —— 仓库里已提供 stdio 垫片
`scripts/nf_mcp_stdio_bridge.py`，把 `mcpServers` 的 `command` 指向项目 venv 的 python、
`args` 指向它即可。**完整接入步骤、三级验证方法与排错对照表见该文件头部的注释**；一条命令自检：
`python scripts/nf_mcp_handshake_check.py`（真 nf_api + 真 nf_mcp + 官方 MCP SDK 全链路握手）。

**Q：想换模型 / 换渠道？**
墨坊里没有这个开关了。模型、服务商、凭据全在 DSH 那边配
（`$DSH_HOME/profiles/headless/cordis.patch.yml` 的 `agent-default-model`，Key 在 `~/.dsh/.env`）。
改完 DSH 那边，墨坊下一次运行自动生效 —— 墨坊不传模型名，只把任务书递过去。

**Q：想换一本书继续写？**
“项目”页签 →“＋ 新建项目”（自动归档当前书），或“恢复”已归档项目。

**Q：改稿怕丢？**
每次精修前自动备份到 `data/chapters/history/`，可在“章节 → 历史”一键回退；
运行前也会自动快照到 `history/`。

## 开发

```powershell
cd console
npm run build      # 改前端后必须构建（生产模式加载 renderer/dist）
npm run dist       # 本地打包（不发布）
cd ..
```

跑自检前先装开发依赖：`.venv/Scripts/python.exe -m pip install -r requirements-dev.txt`

改动后请跑对应自检（都在 `tests/`，不进 Git）：

| 自检 | 命令 | 覆盖 |
|------|------|------|
| **全量（一条命令）** | `python scripts/nfctl.py test` | `tests/` 下全部自检，退出码 0 = 全过 |
| 质量门 | `python scripts/quality_gate.py` | pyflakes 未定义名必须为 0 |
| GUI↔API 契约 | `python tests/e2e/test_gui_api_contract.py` | 前端每个 `api()` 都有同方法后端分支 |
| 真机视觉验收 | `python tests/e2e/e2e_ux_verify.py` | Playwright 点击/按键 + 截图 + console 报错 |
| 项目向导/关于端点 | `python tests/http/test_project_wizard_api_http.py` | 新建项目、风格笔记、`/about` |
| UX 端点 | `python tests/http/test_ux_flow_api_http.py` | `/stage/skip`、`/logs/tail` |

开发约定、踩坑与阶段语义见 `AGENTS.md`；历次变更见 `CHANGELOG.md`。

## 赞助与支持

当前本应用**完全免费**。如果喜欢本应用，欢迎到[爱发电](https://afdian.com/a/muyu46548B?utm_source=copylink&utm_medium=link)支持作者！

## 许可

本体以 [MIT](LICENSE) 发布，© 2026 暮雨（MUYU46548）。
第三方组件许可见 [THIRD-PARTY.md](THIRD-PARTY.md)。
