# 绒花墨坊（Ronghua Mofang）

> 基于 AI 的长篇小说创作工具 —— 机器包办苦力（素材归并 → 大纲 → 写作 → 检查 → 润色 → Word），你保留审批权和最终精修权。
> 八阶段流水线自动执行，关键节点设审批门：随时暂停、打回、重跑，token 用量逐笔记账并可熔断。

本项目使用 AI 辅助开发。

## 特性

- **八阶段流水线**：素材归并 → 整体大纲 → 逐章大纲 → 逐章写作 → 逻辑检查 → 润色 → Word 成品 → Markdown 分卷导出
- **一键工作流**：步骤条 + “执行下一步”（`Space`）+ 选阶段用量预估，跑到审批门自动暂停
- **审稿辅助**：章节审查出报告 → 逐条接受/忽略 → 批量精修建议（改稿前自动备份，字数 ±20% 铁律）
- **校对与文风**：确定性校对（标点/错字/节奏，零 token）+ 文风特征分析与偏差报告
- **断点续跑**：每章落盘 + 进度记录 + 用量记账，中断/熔断后从断点继续，不重复消耗
- **用量透明**：逐次调用记 token、按阶段汇总，超过 token 上限自动停（DSH 走订阅，金额恒 0）
- **Word 成品严格对照模板**：导出前自动核对模板占位符、章节层级、字体段落与页面设置，不合格不出成品
- **Word 模板可视化管理**：设置 →“Word 模板”下拉选 `.dotx`/`.docx`、一键打开模板目录、恢复出厂模板；写入自动备份，无需手改配置文件
- **数据本地存储**：素材、大纲、章节、成品全部留在本机；除交给 DSH 调用模型服务与自动更新（GitHub Releases）外不向外发送数据

## 安装与启动

### 方式一：安装包（Windows，推荐）

1. 到 [Releases](https://github.com/MUYU46548/ronghuamofang/releases) 下载
2. 安装并启动绒花墨坊
3. 首次启动可按向导进行设置，您也可以稍后自行更改

> 目前仅支持 Windows 操作系统，开发及测试环境为 Win 11，尚未在旧版系统上进行深入测试。

安装包未做代码签名，Windows SmartScreen 可能提示“未知发布者”，选“仍要运行”即可。为了您的设备安全，强烈建议只从官方供应渠道下载本应用，并核对哈希值，使用可靠杀毒软件进行安全扫描。

### 方式二：源码运行（开发/自定义）

前置：Windows 10/11、Python 3.11、Node.js 20+。

命令按 **PowerShell / cmd** 写（逐行执行，**不含 `&&`** —— Windows PowerShell 5.1 不认它）：

```powershell
git clone https://github.com/MUYU46548/ronghuamofang.git
cd ronghuamofang

python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

copy .env.example .env
# 想把 DSH 用的 provider key 放在项目里时才需要动 .env；
# 不填也行：只要 ~/.dsh/.env 里已经有 Key（桌面端配过），直接就能跑。
# 墨坊自己不读这些 Key，也不做任何模型调用，模型与渠道全由 DSH 决定。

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

也可以只用命令行跑流水线（见下方“命令行”）。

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
| `R` | 刷新状态与用量 |
| `1`–`9`、`0` | 切换页签（流水线/章节/素材/设定/大纲/分章/审稿/校对/文风/收件箱） |
| `?` | 快捷键说明 |
| `Esc` | 关闭当前弹层 |

点左上角 **LOGO** 打开“关于”（版本 / 运行环境 / 数据位置 / 快速上手 / 许可）；
点左侧 **书名** 直达“项目”页签。

“设置”页分十类：引擎与模型 / 预算与止烧 / 审批门 / 通知与退出 / 外部协作 /
风格与提示词 / Word 模板 / 外观与更新 / 运行状态 / 使用手册。

## 命令行（可选）

| 操作 | 命令（项目根，用 `.venv` 的 python） |
|------|--------------------------------------|
| **一屏全景** | `python scripts/nfctl.py status` |
| **环境自检** | `python scripts/nfctl.py check` |
| 全流程启动（断点续跑） | `python scripts/orchestrator.py` |
| 从阶段 N 重跑 / 只跑阶段 N | `python scripts/orchestrator.py --from N` / `--stage N` |
| 审批 / 撤销审批 | `python scripts/approve.py --stage N [--revoke]` |
| 打回阶段（清下游+重置） | `python scripts/reject.py --stage N "原因"` |
| 大纲精修 / 章节精修 | `python scripts/refine_outline.py "意见"` / `python scripts/refine_chapter.py 3 "意见"` |
| 多书切换 | `python scripts/switch_book.py --list` / `--archive` / `--restore "书名"` |
| 项目快照 | `python scripts/snapshot.py "标签"` |
| 本地 API 服务 | `python scripts/nf_api.py`（默认 127.0.0.1:8765） |
| 桌面控制台 | `console\启动控制台.bat` |

更细的命令与开发约定见 [AGENTS.md](AGENTS.md)。

## 数据与隐私

- 所有创作数据在本机：`data/`（运行产物）、`history/`（快照）、`output/`（成品）
- **墨坊不做任何模型调用，也不保存任何 API Key**：模型与渠道全部由 DSH 决定，凭据在 DSH 自己的配置里（`~/.dsh/.env`）。
  墨坊只发任务书、只收结果，界面里没有填 Key 的地方。
  项目 `.env` 仍可给 DSH 用（墨坊会把它注入 DSH 子进程环境），但墨坊自己不读。
- 支持只读接入 Obsidian 设定库（可生成 Markdown 供你手动导入）
- 知识库（设定库）由你自行选择接入的目录与排除的文件夹；未被排除的笔记可能作为提示词发给
  DSH 所连接的模型服务。外部 Agent 获得你授权后可读取你接入的文件。
  **API Key、密码、令牌等密钥和隐私信息请自行保管，不要放进知识库读取路径或会被读取的项目文件。**
- 除 DSH 调用模型和自动更新（GitHub Releases）外，程序不发起任何外部网络请求

## 常见问题

**Q：控制台显示“离线”？**
`nf_api` 子进程没起来。看 `%LOCALAPPDATA%\Temp\nf_api_child.log`，或在控制台内
命令面板 → “查看运行日志”。

**Q：外部 Agent（MCP）连不上？**
先确认桌面端（或 `python scripts/nf_api.py`）已启动，`http://127.0.0.1:8765/health` 可访问。
8766 是 MCP 传输层、8765 是服务本体，报错会指明卡在哪一层。
标准 MCP 客户端经随包的 stdio 桥接（`scripts/nf_mcp_stdio_bridge.py`）接入，配置段可在
“设置 → 外部协作”一键生成。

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

前端改动后构建：`cd console` → `npm run build`；本地打包：`npm run dist`（不发布）。
开发约定、命令大全与自检见 [AGENTS.md](AGENTS.md)。

## 赞助与支持

当前本应用**完全免费**。如果喜欢本应用，欢迎到[爱发电](https://afdian.com/a/muyu46548B?utm_source=copylink&utm_medium=link)支持作者！

## 许可

本体以 [MIT](LICENSE) 发布，© 2026 暮雨（MUYU46548）。
第三方组件许可见 [THIRD-PARTY.md](THIRD-PARTY.md)。
