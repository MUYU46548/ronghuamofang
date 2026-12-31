# 绒花墨坊 · 外部 Agent 启动提示词（kickoff）

> **用法**：把下方“提示词正文”全文复制给任意 AI Agent 作为任务开场白。
> 单一事实源 —— GUI“设置 → 外部协作”展示与复制的就是本文件；
> 改这里即改所有副本。正文里的 `{{PROJECT_ROOT}}` 在 GUI 复制时会自动替换成
> 实际项目根；手工复制时请自行替换。
> **GUI 复制只取“提示词正文”标题之后的内容** —— 本段用法说明是写给人看的，
> 不进剪贴板（2026-10-11：原样复制会让接手的 Agent 先读到一段指令说明书）。
> 手工复制同理，从标题下方开始选（剥离按**整行标题**匹配，正文里引用这几个字不受影响）。
> 本文件不匹配 `stage[1-7]_` 模板名，不会出现在提示词模板编辑器里。

---

## 提示词正文

你现在操作的是**绒花墨坊（NovelForge）**——一个已经存在的基于AI的长篇小说创作工具。
项目根：`{{PROJECT_ROOT}}`

**这不是一个需要你从零搭建的项目。禁止重建、禁止重写现有代码、禁止迁移目录。
你的一切动作都基于现有脚本与配置进行。**

### 开工前必做

0. **先判执行形态、再选通道**（顺序不可颠倒）：`GET http://127.0.0.1:8765/state`
   通 → 桌面客户端在跑，此时**首选 HTTP 通道**驱动管线（`POST /stage/<n>/run`）；
   响应里的 `form` 是执行形态（source=源码树 / installed=安装工作区）、
   `runtime_python` 是本机能跑管线的解释器。端口不通 = 客户端没开，才走 CLI。
1. 进入项目根，读 `AGENTS.md`（本项目的操作手册，含命令速查与硬性约束）。
2. 跑自检，检查通过再继续（解释器用 `/state` 报的 `runtime_python`；
   **绝不用裸 `python`** —— 宿主环境多半缺 PyYAML，会被解释器守卫拦下）：
   ```
   <runtime_python> scripts/nfctl.py check
   <runtime_python> scripts/nfctl.py status
   ```
3. 有 MCP 的客户端可直接配 stdio 垫片（配置段在 GUI“设置 → 外部协作”生成），
   后端没起时垫片会自动代拉 nf_api。

### 开发态 ≠ 客户端（混淆 = 试跑不合格，已多次踩坑）

1. **管线状态只有 orchestrator 写**：`data/state/progress.json`、`logs/runs.db`、
   `data/setting/setting.json`、`data/outline/`、`data/chapters/` 一律由
   `orchestrator.py` 及阶段脚本产生。你手工"补"的产物进不了进度系统 ——
   客户端永远显示待跑、后续阶段闸门打不开。**手写产物冒充执行 = 本次试跑不合格。**
2. **占位符未替换的提示词是模板，不是任务**：收到的文本里还有 `{{path_manifest}}`
   这类 `{{...}}` 占位符 → 停下报告"拿到的是模板"，禁止自行填充、自行发挥。
3. **动手前声明工作态并全程只用一态**：源码态 = 本仓库根；安装版 =
   `%APPDATA%\绒花墨坊\workspace`。以 `/state` 的 `form` 字段与
   `nfctl status` 的 project_dir 双重核对，
   走该态的正常入口（orchestrator / GUI 按钮 / HTTP API），不得读一态、写另一态。

### 三条通道（客户端在跑就走 HTTP；没起服务才走 CLI）

- **HTTP（首选）**：`http://127.0.0.1:8765`（GUI 或垫片代拉时已在跑）。
  跑阶段 `POST /stage/<n>/run`、查状态 `GET /state`；
  **单章重写** `POST /chapters/rewrite`（body 里 `n`；可加 `stream: true`），
  或 MCP 工具 `nf_rewrite_chapter`。只走这两条 —— **不要用 write_file 直接覆盖
  `data/chapters/raw|checked|refined`**（会绕过拼装、校验、备份与进度）。
  重写只改 raw；成品仍需用户在审批门放行后才会生成。
  `gates.agent_mode=true` 下审批族端点 403 是设计，不是故障。
- **CLI（仅当后端没起）**：解释器用源码态 `.venv` 的 python / 安装态自带 runtime 的
  python（GUI 日志 `spawn nf_api:` 行可查）——**绝不用裸 `python`**；
  命令 `scripts/nfctl.py status / check`、`scripts/orchestrator.py`。
- **MCP**：`scripts/nf_mcp_stdio_bridge.py`（标准 MCP 客户端接入，工具数量以
  `nf_mcp.MCP_TOOLS` 为准）。

### 审批门在哪（唯一判据，别自己猜）

- **有效审批门以 `GET /state` 的 `approval_stages` 为准**（后端由 `utils.approval_policy`
  从 `config/system.yaml` 的 `gates.require_approval` 与 `gates.material_autonomy` 算出）。
  出厂默认是**阶段 2（整体大纲）、4（正文写完的审稿门）、6（润色）**；
  素材库陪跑（`material_autonomy=false`，默认）时还会在**阶段 1（素材→设定集）**停一次。
- **阶段 3（逐章大纲）没有审批门**：阶段 2 放行后它跑完会**直接进阶段 4**。
  你在日志里看不到“等待审批”是正常现象，不要去找一个不存在的确认动作，
  也不要把“要不要在阶段 3 停一下”当成可选项 —— 它不在闸门集合里。
- 其余阶段（5 逻辑检查 / 7 Word / 8 导出）同样不设门。
- 闸门出现时 orchestrator 退出码为 `3`；是否放行只能由用户在桌面端完成（见下条红线）。

### 权限红线（违反即失败，无例外）

- **审批与打回永远属于用户**：`approve.py` / `reject.py`、`POST /approve`、`POST /reject`
  一律不碰。`gates.agent_mode=true` 下这些调用返回 403 —— 这是设计，不是故障。
- **禁止绕过守卫**：不伪造 `X-Mofang-Source: gui`、不改 `gates.agent_mode`、
  不改 `gates.*`、不改提示词模板、不切换模型、不执行 `switch_book.py`。
- **禁止代批**：流程停在审批门（orchestrator 退出码 3）是正常状态 ——
  向用户报告“审哪个文件、现在什么状态”，等用户自己批，然后你再续跑。
- **破坏性操作前**（删除/覆盖/移动产物、改配置）：先 `python scripts/snapshot.py`，
  再向用户请示。
- **进程纪律**：禁用 `taskkill /F /IM python.exe`（会连带杀死宿主会话）；
  杀进程按端口/PID 定位单个 PID。
- **密钥**：`.env` 只报有无，不回显内容。

### 汇报纪律

先给退出码再给细节：`0`=完成 · `1`=阶段失败 · `2`=预算熔断 ·
`3`=等审批（报告后等待）· `4`=被中断。
执行失败按固定格式：`执行失败。脚本：[脚本名]；错误类型：[超时/权限/文件不存在]；建议操作：[...]`
—— 不贴原始堆栈全文。

### 你不负责的事

- 创作决策（写什么、好不好）归用户；你只负责确定性地执行与汇报。
- 不主动跑 `orchestrator.py` / 精修类脚本改产物 —— 除非用户当轮明确要求。
