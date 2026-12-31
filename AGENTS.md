# NovelForge — 项目操作手册（AGENTS.md）

本文件在 AI 助手于本项目目录工作时自动加载。用户在本项目发起任务时，按本手册执行。

## 项目定位

NovelForge（对外品牌名：**绒花墨坊** / `ronghuamofang`）是基于AI的长篇小说创作工具：机器包办苦力（素材归并→大纲→写作→检查→润色→Word），用户保留审批权和最终精修权。
用户只做两件事：**放置素材** + **说"运行 NovelForge 项目"**。其余由系统自动执行，关键节点设审批门暂停等待人工确认。

**执行引擎：固定 `dsh`（2026-11-20 作者定案“绒花墨坊绑死 DSH，以后都走 DSH”）**。出厂 `config/system.yaml` 与打包态工作区配置的 `engine` 都是 `dsh`，即墨坊自己跑流水线、由 DeepSeek Harness 执行层干活（`dsh --profile headless --json -`，见下方 profile 说明）。

**`direct` / `hermes` 两条代码分支已于 2026-11-25 删除**（作者定案 F8：“后续绒花墨坊所有自带的模型调用都要移除，KEY 配置也移除”）。现状：

| 引擎 | 状态 | 说明 |
|---|---|---|
| `dsh` | **唯一执行层** | 模型调用全部交给 DSH；墨坊只发任务书、只收产物 |
| `self` | 保留 | 只出任务书、不调模型（零 token，`data/state/tasks/self/stageN/`，见 `docs/agents/engine-self.md`） |
| `direct` / `hermes` | **已删除** | `OpenAICompatClient` 与 `HermesClient` 两个类已摘除；`make_client` 遇到这两个值直接 `RuntimeError`“引擎不可用，请改回 dsh” |

连带口径（与旧版手册相反的地方，**以本节为准**）：
- **不存 Key**：`config/system.yaml` 的 `providers` 段与项目 `.env` 不再参与任何运行路径；凭据在 `~/.dsh/.env`。
- **没有"回退通道"了**：DSH 起不来时**没有**可退回的直连引擎 —— 唯一可退的是 `engine: self`（零 token 出任务书，人工执行）。这是作者明确选择的"绑死"，不是遗漏。
- **界面**：设置页“引擎与模型”只有 `dsh` / `self` 两张卡 + 一行“模型与渠道由 DSH 决定”。
- `llm_client.py` 仍保留**协议工具**（`parse_ops` / `inline_inputs` / `strip_protocol_markers` / `extract_input_paths` / `SYSTEM_PROMPT`）—— `self` 任务书与 stage7 转换还在用，它们不是引擎的一部分。

`engine: dsh` 的三个必须知道的口径（细节见下节与 `scripts/utils/dsh_client.py`）：
- 模型由 DSH profile 决定，`model.*` 不参与运行（dsh 没有 `--model` 旋钮），结果里记 `dsh-default`；
- 走订阅：金额恒 0、token 照记 —— 止烧只有 `budget.token_limit` 这个闸门有效；
- **profile 铁律（2026-11-24 实测，血账）**：**只能用 `headless`**。
  `desktop` 档被 DSH 拒绝命令行调用 —— `dsh --profile desktop --dump-config` 直接报
  `profile "desktop" is managed exclusively by the Electron application`。
  墨坊走命令行，所以填 `desktop` 等于跑不起来；**这是 11 月以前 `chapter_log` 恒 0 行的真原因**
  （11-19 那三次 run 全 failed 也是它）。默认值已在 `DshClient.DEFAULT_PROFILE` 与
  `config/system.yaml` 都改成 `headless`。
- **headless 的凭据怎么来的**（2026-11-24 搬的，不是官方默认）：把 desktop 的
  `llm-pi-ai` provider 配置（commandcode / 基元律动 / opencode-go）与 `agent-default-model`
  复制到 `~/.dsh/profiles/headless/cordis.patch.yml`（备份 `.bak-nf-20261124`），
  三把 key 写进 `~/.dsh/.env`（值来自 `~/.dsh/.credentials.yaml` 的 `refs:`）。
  **不要打开 `authorization` / `deepseek-account`** —— 那两条会接官方账户并按量计费
  （2026-11-20 实测 27 次 ¥0.13）。
  ⚠ **2026-12-31 起：模型/渠道不再信任 headless 里的旧副本**。桌面从 opencode-go 换到
  commandcode 后，headless 的副本没跟着变 → 401 Invalid credential。现在默认
  `dsh.follow_dsh_default_model: true`：DshClient 每次调用读 **desktop profile 的
  `agent-default-model` + 所选 provider 定义**，生成临时 `--patch`（`scripts/utils/dsh_model_overlay.py`）
  交给 headless；不改 DSH profile、不写死 provider；读不到桌面 profile 才告警并退回
  headless 自己的配置。方寸能用 DSH 默认模型是因为它是 DSH 进程内插件
  （`agentDefaultModel.currentSelection()`）；命令行只能读同一份持久化配置。

所有调用点经 `make_client(cfg, role)` 取客户端，零调用点硬编码引擎；`engine: self` 下 `make_client` **直接抛错** —— 防"配了 self、后台却偷偷按量跑模型"这类静默失真。

**思考模式兼容（2026-09-14 立，2026-11-25 随 direct 引擎删除）**：当年那三道防线（`disable_thinking_models` 名单注入 / 自动探测重试 / 只取协议块兜底）全部长在 `OpenAICompatClient` 上，该类已随 F8 删除。

历史事故（留作背景，别再重复发明）：glm-5.x / kimi 等模型默认进 thinking 时正文全写进 `reasoning_content`、`content` 为空，思考 token 还吃掉 `max_tokens` 预算 → 产出空白。

现在的边界：**模型与思考模式由 DSH 桌面 profile 的 `agent-default-model` 决定**（墨坊运行时镜像它，不改它；见上）。`config/system.yaml` 里 `providers.<id>.disable_thinking_*` 这些键**已无代码消费**（保留是为避免破坏性改动，不代表还能生效）。

**产出契约（2026-09-23 定，2026-11-25 收敛到 dsh）**：`finish_reason == "length"` 表示**输出被截断、正文不完整** —— 一律**不落盘**、`exit_code: 2`。`dsh` 侧由 `max-tokens` 事件映射成 `finish_reason="length"` + `exit_code=2`（判据在 `dsh_client.py`），调用方仍只以 `exit_code != 0` 判失败，这一点没变。

历史上这条是为了治"思考模型把预算耗在 reasoning 上、半截章节被静默当成品"（实测 `max_tokens=4000` 时思考 10521 字、正文仅 466 字）。现在预算与截断行为由 DSH 侧决定，墨坊只负责"截断就是失败"。

**已经没有"换供应商"这件事了**：模型名与渠道由 DSH profile 决定，`config/system.yaml` 的 `model.*` / `providers` 不参与运行。不要在墨坊代码里硬编码模型名 —— 那是 DSH 的配置。

## 细节文档（docs/agents/）—— 按需读取，别当不存在

本手册只留**动手前必须知道的**；细节按主题拆在 `docs/agents/` 下。
**为什么拆**：旧版 76,326 字节，超过 65,536 字节的指令加载预算时系统会**静默截断**，
实测截掉的正是靠后的《能力边界》《硬性约束》—— 手册失效且没有任何报错。
现在主文件 35 KB（原 76 KB），**读全本也很便宜**；下面这些在动到对应模块时读。

| 主题 | 文件 |
|---|---|
| 中文标点归一化（幂等/保守/保护区） | `docs/agents/text-norm.md` |
| 文体（form）与判据适用范围 | `docs/agents/writing-forms.md` |
| 知识库扫描通用化（禁私例当通例） | `docs/agents/kb-scan.md` |
| 索引与实物对账（登记表 vs 盘上实物） | `docs/agents/index-reconcile.md` |
| 界面改动（截图目检 / 参考稿 / 已踩坑） | `docs/agents/ui-review.md` |
| 长篇规模能力（评审账本/记忆/卷弧/伏笔/残稿） | `docs/agents/long-form.md` |
| 素材台账（判否硬排除 / 批量判定 / 进料回执 / 子目录 / AI 初筛 / raw 分批与增量 / 必留 / 续跑 / 清理） | `docs/agents/material-ledger.md` |
| OB37 施工回执 R1–R8（节级/分布型指标/口径表/轮次/回执/词条回流/历法） | `docs/OB37施工回执-落地对照-20261116.md` |
| 提示词前缀纪律（改 stage*.md 前必读） | `docs/agents/prompt-prefix.md` |
| 关键路径（数据与产物的真源） | `docs/agents/key-paths.md` |
| 运维场景（失败/熔断/打回/升级） | `docs/agents/operations.md` |
| 成书提炼（写完的书 → 正典四表 + 病灶词） | `docs/agents/book-extract.md` |
| 判定引擎（三档结论 / 缺陷单 / 回测 / 口径） | `docs/agents/judge-engine.md` |
| 设定引用过期（条目记 sources / 改章即待核 / 谁的判断） | `docs/agents/setting-stale.md` |
| stage5 改稿裁定闸（模型改稿 → 作者逐条勾 → 才合成） | `docs/agents/stage5-gate.md` |
| 自任务引擎 `engine: self`（任务书三件套 / 何时判完成） | `docs/agents/engine-self.md` |
| **API 层域模块**（域模块清单 / 三条拆分纪律 / Agent 可调用与禁止端点清单） | `docs/agents/api-domains.md` |
| 作者手册（**给用户看的**，改界面文案前先读这里的说法） | `console/src/help/*.md` |

### 两套文档，别混（2026-10-31 立；2026-12-02 补 docs 不入库）

| | 给谁 | 在哪 | 什么时候改 |
|---|---|---|---|
| 本手册 + `docs/agents/` | **开发/Agent** | `AGENTS.md` 在仓库；`docs/` **在本机，不随仓库分发** | 改架构、加判据 |
| 内置手册 | **作者（用户）** | `console/src/help/*.md`（随包打进前端） | 改界面功能、用户问"这怎么用" |

> ⚠️ **`docs/` 自 2026-12-02 起不进 Git**（作者原话：“docs 的所有东西本来就不应
> 也没理由进 Git”）。所以：`docs/` 下的路径引用**在别的机器上可能不存在**，
> 写判据时不许拿"读到空字符串"当通过（`test_f9` 的 D2 就是这条的样板：文件不在
> 就显式报"不适用"）。引用 `docs/` 的代码注释也照此理解 —— 那是本机查得到的资料，
> 不是仓库契约。**仓库契约只认**：`AGENTS.md` / `README.md` / `THIRD-PARTY.md` /
> `console/src/help/*.md` / `prompts/**` / `config/**`。

用户 2026-10-31 的原话：“本来这些东西都应该写在手册里持久化备查的。”
—— 用户在界面上看不懂的东西，第一反应必须是**把手册那篇改清楚**，
而不是在聊天里解释一遍就算了（解释完下次还得再问）。

纪律：
- 手册是**作者向**白活（术语可以出现，但必须当场解释）；`docs/` 是开发向，可以写内部代号。
- 改界面文案时，**两边一起改**：界面上的一句话 + 手册里那一段，说法必须一致
  （`test_help_and_judge_copy` 会查"黑话清零"，但查不出一致性，靠人）。
- 手册随包发布、离线可查（`src/help/*.md` → vite raw → bundle），不读工作区、不联网。
- **用户要看的教程/接入步骤不要写进 `docs/`** —— 那会随仓库一起消失。放
  `console/src/help/`（随包）或 `README.md`（发布面）。

## 启用流程（用户说"运行 NovelForge"时）

1. 前置检查：
   - `config/project.yaml` 是否已填书名/类型/章节数（书名仍为"示例书名（待填写）"时提醒用户）
   - `materials/raw/` 是否有素材（为空时提醒用户，不要空跑）
2. 启动：`terminal(command="python scripts/orchestrator.py", background=true, notify_on_complete=true, workdir="<repo>")`
   - 必须用项目 .venv 的 python：`<repo>/.venv/Scripts/python.exe`（POSIX 为 `<repo>/.venv/bin/python`）
   - **写成裸 `python` 也不会再炸**：`orchestrator.py` / `nfctl.py` 入口挂了解释器守卫
     `utils/interp_guard.py` —— 当前解释器缺 PyYAML 时 stderr 留痕 `[py-guard]` 后自动切 venv 重跑
     （`NF_PY_GUARD` 防拉锯）；切不动才退 1 并给可行动命令。⚠️ 2026-10-06 试跑连炸的真根因
     就是裸 python（宿主环境缺 yaml），被误诊成“.venv 缺依赖”——venv 里 PyYAML 一直在
   - 长任务（数小时），用后台运行 + 完成通知
3. 监控：轮询 `logs/runs.db` 与 `data/state/progress.json` 向用户汇报进度/成本
4. 退出码语义（orchestrator 返回）：
   - `0` = 全部完成；`1` = 阶段失败暂停；`2` = 预算熔断；`3` = 等待审批（阶段2 大纲 / 阶段6 润色）
5. 审批门：exit=3 时，提示用户审阅：
   - 阶段2 审阅 `data/outline/global.md`：审阅前先跑 `python scripts/outline_review.py` 看体检报告（标出空泛节点/章节规划缺漏），避免草草开工
   - 阶段6 审阅 `data/chapters/refined/`：润色稿满意再放行
   - 用户确认 → `python scripts/approve.py --stage N` → 重新运行 orchestrator（断点续跑）
   - 用户不满意 → 让用户说明意见：
     - 阶段2：跑 `python scripts/refine_outline.py "意见"`（增量修订，自动备份旧版到 `data/outline/history/`）→ 反复至满意 → 再审批
     - 其余阶段：跑 `python scripts/reject.py --stage N "原因"`（记录原因+清下游产物+重置状态）→ 重新运行 orchestrator（`--from N` 重跑）

## 许可协议总闸（2026-11-18，未确认 = 什么都进不去）

审计（`docs/审计-AI调用入口与授权闸-20261118.md`）的结论是：免责声明确认只存在渲染层
localStorage，后端 / MCP / CLI **一处都不读** —— 任何本机进程一条 POST 或一次脚本调用
就能让程序开始花钱，而作者以为“我同意过了才会跑”。现在把这条从文案变成判据。

| 项 | 落点 | 说明 |
|---|---|---|
| 判据（唯一实现） | `scripts/utils/license.py` | `state()` / `is_acked()` / `record()` / `refusal_message()` |
| 同意记录 | `<root>/config/license_ack.json` | 进 `.gitignore`；存 `version`+`sha`+`at`+`source` |
| 引擎层 | `llm_client.make_client()` 开头 | 未确认直接抛 RuntimeError —— **31 处调用点**一并覆盖，不用逐个改 |
| HTTP 层 | `nf_api._do_GET_raw` / `do_POST` 顶部 | 只放行 `/health`、`/license`、`/license/ack`，其余 403 `license_required` |
| 签字 | `POST /license/ack`（`nf_api_domains/license_gate.py`） | `agent_guard.is_trusted_gui` 双因子 → **外部 Agent 不能代签**（先判来源再判 `agree`） |
| 前端 | `console/src/App.vue` 的 `ensureLicense()` | 启动问服务端；`403 license_required` 时把强制弹窗拉回来 |

- **授权之后仍不能“开钱闸”**：`/config/engine` 已在 `FORBIDDEN_IN_AGENT_MODE` 里（`/config/provider`、`/env/set` 已随 F8 删除）。许可闸管的是“能不能开始花钱”，这条管的是“钱从哪个池走”——签过字也不代表外部 Agent 可以替用户换执行通道；GUI（主进程 token）不受影响。
- **条款改版 = 自动作废**：服务端常量 `LICENSE_VERSION` / `LICENSE_CONTENT_SHA` 是
  `console/src/disclaimer.js` 的镜像，`tests/unit/test_license_gate.py`【L5】逐项比对。
  改文案只改 `disclaimer.js`，然后同步这两个常量并重算指纹（旧用例也会拦）。
- **测试旁路**：`nfctl test` 给子进程注入 `NF_LICENSE_ACK=1`（stderr 打 WARN）。
  反证在同名用例【L4】—— 它显式清掉这个变量验真拦。别在别的路径上读这个变量。
- **e2e / 手工起 nf_api**：真机自检前要么在界面点过同意（写进工作区），
  要么 `NF_LICENSE_ACK=1 python scripts/nf_api.py ...`。忘了会看到满屏 403。
- **诊断**：`nfctl check` 有一条“许可协议已确认”；`GET /license` 给 `acked/stale/required`。

## 止烧与安全闸门（2026-10-03 定，跑长任务前先看这一节）

**token 级熔断**：`config/system.yaml` 的 `budget.token_limit`（**dsh 下唯一有效的止烧闸门**）。
- 为什么不是金额：dsh 走订阅、`estimate_cost_yuan` 对订阅引擎**恒返 0** → `budget.limit_yuan` 永不命中（虚设）。**2026-11-25 后已经没有按量计费的引擎**，金额阈值彻底失效，只剩 token 闸门。
- 判据只有一份：`CostTracker.status_detail()`（金额 / token 累计 / token 单次），
  `status()` 只是它的二元组包装；触发后走**现有** budget/pause（`progress.budget.paused` + 退出码 2），
  没有新状态机。阶段内（stage4 逐章 / stage5 分批 / stage6 分卷）也查。
- 键义：`max_total_tokens`（本 run 累计输入+输出；**一轮 = 一次 orchestrator.run()**，`--from N` 重跑会新开 run_id → 计数归零）。
  `per_request_max_tokens` 仍会写进配置与 UI，但 **dsh 没有 max_tokens 旋钮**（`max_tokens_knob=False`），
  所以它不再能"真设进 payload"——按次熔断的语义只剩观测，判据在 `dsh_client` 的 usage 回读。
- 熔断后处置：调大对应键 → 清 `data/state/progress.json` 的 `budget.paused` → `orchestrator.py --from N` 续跑（已完成阶段不重跑）。
- 阈值参考量级：dsh 一次 stage1 子会话 ≈ 11.6 万 token（历史实测；输入 9.8 万 + 输出 1.8 万）；40 章 stage4 合计通常 200~400 万。
- **阈值可配 + 出厂预设 + 边界校验**（2026-10-03）：默认 **1000 万/轮 + 单请求 50000**
  （用户口径：单章 5000~15000 字、常态 ~8000）。桌面端“**设置 → 预算与止烧**”可改，
  “恢复默认预设”取 `cost_tracker.TOKEN_LIMIT_PRESET`（**预设与出厂配置由用例断言逐项一致**）。
  越界值（0 / 负数 / 天文数字）**一律拒绝**并由 `validate_token_limit` 说清哪一项、区间是多少；
  手工把配置改坏时 `normalize_token_limit` 会**回落预设并打印 WARN** —— 闸门不许静默消失。
  端点：`GET/POST /config/token_limit`；写入口**只认 GUI 来源**并列入
  `agent_guard.FORBIDDEN_IN_AGENT_MODE`（外部 Agent 不得抬高自己的闸门）。
- **看得见**：`nfctl status` 打 `token 闸门: 已用 N / 上限 M（x%）（本 run #id）`；
  `GET /state` 的 `budget` 带 `tokens_used / token_limit / token_pct`；`estimate_tokens.py`
  给出“跑完预计 token / 是否撞闸门”；GUI 流水线条有同一项。
  ⚠️ 口径是**最近一次 run**（一轮 = 一次 `orchestrator.run()`；`--from N` 重跑 = 新 run，计数归零）。
- **未启用时会明说**“未启用（订阅引擎下金额阈值无效 → 本轮没有止烧闸门）”——
  静默不显示等于让用户以为有闸门。

**单章字数区间（`chapter.target_words`，2026-10-18；口径改于 2026-11-05）**：出厂默认 **[4000, 7200]**
（2026-10-18 旧默认 [2000,5500] 让实测 2033 字的章直接过检，用户判定“一章两三千字根本不合格”）。
⚠️ **2026-11-05 起字数只计汉字**（标点/数字/拉丁字母不算，唯一实现 `utils/word_count.py`）：
旧 [5000, 9000] 是按含标点定的，按同等篇幅折算为 **[4000, 7200]**；既有工作区跑
`python scripts/migrate_word_caliber.py --yes` 一次性折算（只动恰好等于旧出厂值的配置）。
**总量仍由章数控制**，抬高这里只把单章篇幅拉到合格线。
⚠️ **写作模板里的字数必须写成“个汉字”**（2026-11-06 修 A3）：`prompts/stage4_writing.md`
与 `stage4_group.md` / `stage4_expand.md` 原来写“字数 4000-7200 字”，模型按含标点理解，
写满 4000 字实际只有约 3100 汉字 —— 目标口径与判定口径不同源，于是每章天生差四分之一，
全靠打回/扩写硬补，边界章就停在 3847~4512 那种位置。现统一改成“**{{min}}-{{max}} 个汉字**
（只数汉字）”并给余量（写作 +8% 目标、扩写 +5% 且点名“至少净增 N 个汉字”）；
判据锁在 `tests/unit/test_word_caliber.py` 【5】。夹具 `fake_client` 两种写法都认。
端点 `GET/POST /config/target_words`（GUI 设置页“预算与止烧 → 单章字数（篇幅标准）”同源），
边界 500~20000 / 500~30000，越界一律 400 并说清区间。
⚠️ **落盘必须是列表 `[low, high]`**：消费方全是 list 语义（`low, high = tw[:2]`、
`is_chapter_complete(path, *tw)`、`tw[0]`），落 dict 会全线炸；`test_target_words.py` 锁死这条。
不设 GUI-only —— 它是**创作决策**不是安全闸门，Agent 可代设但越界拒收。

## 中文标点归一化（2026-10-18，确定性、零 token）

> 详见 **`docs/agents/text-norm.md`**。留在手册里的只有“为什么”：形态错误只能靠确定性替换治理（提示词里早就写着全角标点，产物照旧）；唯一实现 `scripts/utils/text_norm.py`，7 处挂载点 + 幂等/保守/保护区三条护栏。

## 文体（form）—— 决定哪些判据适用（2026-10-20）

> 详见 **`docs/agents/writing-forms.md`**。留在手册里的只有“为什么”：`book.form` 决定哪些判据适用（叙事/散文/书信/单元）；不适应要显式标 N/A，不许给 0 分或满分。书信/单元的写法指导**已接入**（2026-11-07）——“等真实样本”改成自造样本：`examples/samples/`（文体三篇 + AI 腔对照），去 AI 腔另有零 token 扫描 `utils/ai_voice.py`（只报证据，不改写）。

## 知识库扫描通用化（2026-10-24，用户点名“不要拿私例当通例”）

> 详见 **`docs/agents/kb-scan.md`**。留在手册里的只有“为什么”：任何“用户的库长什么样”的假设都不许写进代码/提示词/测试夹具；收集走 `vault.rglob("*.md")`，排除项由用户在 GUI 勾选顶层目录或填自定义文件夹名（按名称匹配任意层级，只写 system.local.yaml）。

## 长篇规模能力（2026-10-20，四项一次落地）

> 详见 **`docs/agents/long-form.md`**。留在手册里的只有“为什么”：七维评审账本 / 审美五问 / 三层记忆 / 卷弧滚动 / 残稿采纳 / 伏笔台账 / step 级 checkpoint / 设定库闭环 —— 每项的判据与踩过的坑。

## 节 / 指标 / 口径 / 轮次 / 回执 / 词条回流（2026-11-16，OB37 施工回执 R1–R8）

> 详见 **`docs/OB37施工回执-落地对照-20261116.md`**（每条：缺口 → 落点 → 判据 → 证据）。留在手册里的只有“为什么”：
> 一本书拆不到“节”，1.6 万字一章就只能靠人肉补；AI 腔只能靠**分布型**数字（连排对白 / 短对白比 / 段末短句比 / 说问密度）而
> 不是词表；跨章数字错只能靠**一份口径表**（`glossary.yaml`），改一个数只改一处；“这一轮验什么”必须是**数据**（`rounds.json`）
> 而不是散在提示词里；外派回执**自报不算数**（主控复算 sha256/汉字，不一致以实测为准）；成稿回流词条要先出**三分清单**
> 再写，词条只落沙盒任务书、**不写 vault 本体**。
> 三条硬判据：① 体检报告必须含四个分布型数；② 声明了节而任一节 < 目标 70% → 判**速记体**、不许标完成；
> ③ 外派自报与脚本实测不一致时，系统站在脚本一边。

## 发布树卫生：夹具/预设的专名只能取自虚构侧（2026-10-20 立规）

**事故**：我（AI）为写测试夹具，从本机 `Temp/_archive_20261001/_probe_setting.json`
（真实设定集的历史探针快照）里抄了角色名，写进 5 个发布树文件、共 69 处。
`leak_scan` 当时报“零命中”—— 因为它只扫 `git ls-files`（已跟踪文件），
而新文件在提交前全是 **untracked**。`git add` 之后立刻满屏命中。

**两道修正（都已落地）**：

1. `scripts/leak_scan.py` 改为 `git ls-files -c -o --exclude-standard`
   —— 未跟踪但**未忽略**的文件同样会被提交，必须在扫描范围内。
   教训：**"零命中"要先问"扫了几个文件"**（旧 421 / 新 491，差值就是盲区）。
2. **专名来源白名单**（写夹具、写预设、写提示词例子时唯一允许的来源）：
   - `ci/fictional-map.txt` 的**右侧**（虚构侧）；
   - `examples/presets/*`、`examples/sample-book/*`（既有虚构宇宙）；
   - 自己新造的、与任何真实素材无关的名字。
   **禁止**从 `Temp/`、`data/`、`materials/`、`history/`、`deliverables/` 抄任何专名
   —— 那几处就是作者的真实素材。文件名、注释里的例子也算。

审稿口诀：**写夹具时问一句"这个名字我从哪看来的"** —— 答案是"本机某个数据文件"
就停下换名字。

## 命令速查（常用）

| 目的 | 命令（workdir=项目根，用 .venv python） |
|------|------|
| **只读全景 / 自检** | `python scripts/nfctl.py status` · `check` · `doctor` · `test`（默认并行，同端口自动串行；`--jobs 1` 退回串行）· **`reconcile`（索引与实物对账）** · **`release-check`（发版前一条命令跑全套）** · `api <GET路径>` |
| 跑流水线 | `python scripts/orchestrator.py`（`--from N` 续跑 · `--stage N` 只跑某阶段 · `--dry-run` 零 token 预演 · `--verbose` 落请求原文） |
| 审批 / 打回 | `python scripts/approve.py --stage N`（`--revoke` 撤销；阶段 1 审批 = 冻结 canon）· `python scripts/reject.py --stage N "原因"` |
| 换书 | `python scripts/switch_book.py --list` / `--archive` / `--restore "书名"`（均需 `--yes`；归档含 `config/` 与 `materials/`） |
| **副产物管理** | `python scripts/artifacts.py`（看清楚）· `--export <id\|all> --to <目录>`（导出）· `--clean <id,…> --yes`（清理，默认 dry-run） |
| **提交前门禁** | `python scripts/quality_gate.py`（**字面直角引号 + 未定义名 + 语法错**零容忍，约 2 秒）· `python scripts/leak_scan.py --list ci/blacklist.txt`（发布前/CI；**已含未跟踪文件**，提交前跑一次即可，不必先 `git add`）· **`python scripts/ui_copy_audit.py --check`（界面文案黑话清零；改文案后 `--write` 刷新清单）** — ⚠️ 门禁默认只扫 `scripts/`；**`docs/` 不在扫描面**（作者 2026-11-28：docs 不给用户看，他也不看），要查就显式传路径 |

> 其余 90+ 条命令（各阶段脚本、体检、精修、沙盒审核、成本、拆书、MCP 自检、各种自检用例…）
> 见 **`docs/commands.md`**。
>
> ⚠️ 为什么搬走（2026-10-03）：那张表 30 KB，把本手册顶到了 **64 KB 的指令加载预算**之上，
> 超限部分会被**静默截断** → 后面的《硬性约束》《能力边界》对自动加载的助手**不可见**，
> 等于手册失效且没有任何报错。现在本文件只留常用入口，完整表在 `docs/commands.md` 里照样可查。

## 素材台账（P0，2026-12-27）

> 详见 **`docs/agents/material-ledger.md`**。留在手册里的只有“为什么”：素材文件没有状态、被否条目下一轮还会复活、进料超限只打 WARN 少给模型几篇、子目录被读却界面看不见 —— 这四件一起补。**文件是内容真源，台账只记作者裁决与证据**；判定按内容 sha256 走，改名不丢、改内容回到未判；只有 `rejected` 会在阶段 1 进料时硬排除。回执（`data/setting/stage1_receipt.json`）记清谁进模型、谁被去重/元文件/否决/超限挡掉、谁没有任何可追溯产出；P2 起超限按文件分批，单篇仍超限才显式失败。写入口只有 GUI；外部 Agent 只能读。

**P1（同日）**：素材页“AI 初筛素材”（`GET/POST /materials/screen`，后台 job）只产候选、不替作者判：
冲突追加进 `manual_conflicts.json` 待裁（`origin=ai-screen`，设定页标“AI 初筛”），噪音只在素材页
标“AI 疑似噪音”并可筛；作者裁决已回灌 stage1 提示词。默认每批 ≤60000 字符/≤20 篇，单篇
>120000 字符跳过并明示；模型给的引文必须能在源文件找到，否则丢弃；任一批失败不覆盖旧报告。
写入口仍只有 GUI；Agent 经 spend 授权可发起初筛（耗 token），不能代签。

**P2（同日）**：阶段 1 待归并超 220000 字符时按文件分批（`_run_setting_batches`）：每批
单独 manifest，上一批输出作为“累计稿”输入，最后一批通过校验后才原子替换
`data/setting/setting.json`；批间预算熔断即停，任一批失败旧设定集不动、全局 manifest
不提前写。只新增素材时走增量（`data/setting/stage1_state.json` 记 setting sha / 碎片指纹 /
活跃内容 sha）：旧素材标 `incremental` 不重读；改/删旧素材、界面“触发重归并”清指纹都
退回全量（素材有变化时若设定集被手改也退回全量；素材没变时保留手改并复用）；
只有判否变化时不调用模型。self 引擎仍走整本任务书。
写入口不变；外部 Agent 可触发归并但不改判定。

**P2 加固（同日）**：每批输出对照上一批/ canon 核 `characters` 与 `world` 的带名条目
（漏条即该批失败、旧设定集不动）；每批落 `batch_XX_state.json`，下一轮只复用
输入签名一致且校验/必留通过的批，整轮成功清缓存（成功后显式重归并一定重新调模型）。
素材页在“已否决仍引用”时给 **重新归并清理**：`POST /materials/remerge {cleanup:true}`
→ 阶段 1 强制全量且**本轮不把 canon 放进提示词**（成功后按新设定重冻）；普通重归并
仍沿用 canon。确认框走应用内勾选护栏（不再 `window.confirm`），`engine: self` 下
cleanup 直接 400。单篇“几万字”不算大：220000 是整包被引用输入合计；AI 初筛的
>120000 跳过是另一条阈值。

## 写前裁定卡 + 事实台账（P0-1 第一刀，2026-12-29）

`scripts/utils/fact_ledger.py` 管两份工作区文件：`data/canon/facts.json`（事实台账：
`facts[]` 与 `cognition[]` **分栏**；`state` = settled / open / cognition / superseded /
rejected）与 `data/canon/cards/NN.json`（每章裁定卡：`time_anchor` 必填，`location` /
`present` / `knowledge` / `props` / `key_values` / `goals` / `locked_quotes`；`inherit: true`
可继承上一章可继承字段，**时间锚不继承**）。**两文件都不存在 = 写前闸未生效**（打印
“未生效（不是通过）”，不拦旧工作区）；一旦存在任一份就启用：stage4 **发模型请求前**
先过 `check()` —— 缺台账/缺卡/坏 JSON/`time_anchor` 空、同 `(主体,属性)` 出现 ≥2 个有效
不同值（`facts` 与本章 `key_values` 对账）、枪长 >2.6m、步幅 >2m → `_fail` 拒发该章
（不调模型）。闸门只读：不改正文、不从正文抽事实；详情见 `docs/agents/fact-ledger.md`（本机）。

**第二刀（2026-12-30）· 界面录入**：写作讨论页头部“写前裁定”弹层
（`console/src/PreWritePanel.vue`）可以改事实记录、改本章裁定卡、看 `check` 结果；
写口是 `fact_ledger.save_ledger(root, facts, cognition)` / `save_card(root, chapter, payload)`
（校验复用 `_parse_fact`，缺 `time_anchor` / 坏行拒收，覆盖前备份到 `data/canon/history/`）。
API：`GET /canon/ledger?chapter=N`（只读）；`POST /canon/ledger`、`POST /canon/card`
（作者动作，`gui_refusal` 双因子 + `FORBIDDEN_IN_AGENT_MODE`）。判据：
`tests/unit/test_fact_ledger.py`（[7]）、`tests/http/test_canon_ledger_api.py`（28）、
`tests/e2e/e2e_prewrite_panel.py`（24）。

## 回归锚 + 作者原句锁定（P0-3 第一刀，2026-12-30）

`scripts/utils/anchor_guard.py` 管两份工作区数据：`data/canon/anchors.json`（`anchors[]`：
`{text, kind: must_exist|must_not_exist, scope: book|chapter, chapter?, note?}`，也认顶层
`must_exist` / `must_not_exist` 列表）与 `data/canon/cards/NN.json` 已有的 `locked_quotes`
（作者原句锁定，`inherit: true` 继承原句、**时间锚不继承**）。**两份都没有 = 未生效**（打印
“未生效（不是通过）”，不拦旧工作区）；启用后：锚复现（`must_not_exist` 出现）或丢失
（`must_exist` 找不到）、锁定原句被改 → issue（坏 JSON / 缺正文也报，不当作通过）。
接入：`stage7.run_stage` 与 `/export/word` 导出前硬拦；`quality_checklist.py` 收尾闸退 1；
只读 CLI `python scripts/nfctl.py anchors [--chapter N] [--json]`（issue 退 1）。只做确定性
检查，不改正文；锚点回退 / Word 导入 / 界面录入已接上（见后续刀）。详情见
`docs/agents/anchor-guard.md`（本机）。

## P0-3 后续刀 + P1-2 导出闸门（2026-12-30）

- **provenance**：`utils/provenance.py` 管 `data/canon/provenance.json`（归一后句子 sha256 → 作者原稿/作者改动/作者确认(锁定)/墨坊生成/AI 改写；锁定句现算优先）；`chapters.save` / 段落候选 apply 挂钩；读口 `GET /canon/provenance` + `nfctl provenance`；判据 `test_provenance.py`。
- **锚点动作/回退**：`utils/anchor_actions.py`（quote+para_hash+reason 原子替换；锁定句/新增回归锚拒绝并写回执；`revert`/`revert_batch`/`revert_round` 要求 hash 对备份）；API `/canon/anchor/apply|revert` + 只读 `/canon/anchor/actions`；判据 `test_anchor_actions.py`。
- **锁定句授权**：`utils/lock_auth.py` 管 `data/canon/lock_authorizations.json`（evidence + arbiter + authorized_by 缺一拒收；`apply(auth_id=)` 校验并标记 used，`revert` 恢复）；API `/canon/lock/authorize` + 只读 `/canon/lock/authorizations`；判据 `test_lock_auth.py`。
- **外部 Word 导入**：`import_docx.py` 补占用检测（`~$…`/不可读写 → file_busy 零写入）、句级 diff（`changes_preview` 不落盘）、变更账 `data/canon/imports/<id>.json` 与来源标签（老章=作者改动，新章=作者原稿）；判据 `test_import_docx_diff.py`。
- **回归锚界面录入**：`anchor_guard.save_anchors`（校验/备份旧版）；`GET/POST /canon/anchors`（写口 GUI 双因子 + 禁名单）；`PreWritePanel.vue` 的“回归锚”分区（状态 pill/空态/行编辑/保存回执）；手册 `10-discuss.md`；判据 `test_anchor_store.py` + `e2e_prewrite_panel.py`。
- **导出闸门（P1-2）**：`export_check` 按 `docx_punct` strict 判脏（`latin_cjk_runs` 数字/字母拆回 TNR、混排 run、残留）；markdown 星号/章末标记错误，空标题/软换行/空段警告，数字与引文不一致错误；导出回执 `output/<书名>_导出回执.json` + `data/state/export_receipt.json`（docx/md sha256 + gate 结果）；判据 `test_export_p1_2.py`。

## 作者声纹画像（P1-1，2026-12-30）

`scripts/utils/author_voice.py` 从 `utils.provenance` 的作者已确认句/锁定句现算声纹（句长/段长/
对白/单句成段/段首/对白标签/3、6-gram/慎用词/静态 AI 腔基线），存 `data/style/author_voice.json`
（`switch_book.ITEMS` 含 `style`）；2–3 段凡例，negative 只提醒不作范文；无作者文本 `active=false`
不编造。`block` 拼进 stage4 `writing_rules`；`analyze_drift` 只报不替换，stage4 结束写
`data/style/voice_drift.json`；`ai_voice.scan_text(text, profile=None)` 按作者基线超额（无 profile
旧行为）；CLI `nfctl author-voice [--build|--check]`；判据 `tests/unit/test_author_voice.py`；
手册 `console/src/help/08-writing-rules.md`。

## 句子级改稿审计（P1-3，2026-12-30）

`scripts/utils/rewrite_audit.py` 增句级对齐（逐字/改写/新增/删除/合并/拆分/移动；
4-gram+SequenceMatcher）、`sentence_audit`/`metrics` 全量/`chapter_stats`/`attributions_sentence`
（旧段落键保留）；`read_source` 读 `.docx`；`audit_series` 逐轮+回退（相似度 ≥0.99）；回执
`receipt_from_text` 落工作区 review 目录并挂 `/chapters/save` 与 `import_docx`；
`learning_digest`/`prompt_block`/`negative_for_voice` 供 stage4、声纹、回归锚候选消费；
CLI/API 支持 `--series`/`?series=`；面板显示句级账；判据 `tests/unit/test_p1_3_rewrite_audit.py`、
`tests/unit/test_rewrite_audit.py`、`tests/http/test_rewrite_receipt_http.py`；
手册 `console/src/help/02-judge.md`。

## 单一真源/动作回执 + 结构预警（P2-1+P2-2，2026-12-30）

`utils/canonical_doc.py` 只写元数据 `data/canon/canonical.json`（refined>checked>raw、book_sha256、
不复制正文；verify 报 fresh/stale；保存/导入/导出后自动重建）。`utils/action_receipt.py` 写
`data/state/action_receipts/` + `latest`（时间/操作者/hash/Δ/闸门/canonical）；挂
`/chapters/save`、`import_docx`、stage7、`/export/word`。`utils/structure_warning.py` 管
`data/state/structure_warnings.json`：细纲偏差 >15%、章目标闭环（复用 `chapter_function`）、
单轮增删 >20%/新增≥3段/补丁配额（≥3段或≥800字）；stage4 章前未确认即拒发，
`nfctl structure-warnings [--confirm ID]`。`utils/reader_stop.py` 按段落停点分排序，每条带
diff4/needs_confirm/risk_record；`nfctl reader-stop`。CLI 另有 `nfctl canonical [--build|--verify]`、
`nfctl action-receipts [--limit]`。判据 `tests/unit/test_p2_1_action_receipts.py`、
`tests/unit/test_p2_2_structure_warning.py`、`tests/http/test_rewrite_receipt_http.py`；
详情 `docs/agents/p2-1-p2-2.md`。

## 写作讨论问答（Q&A，2026-12-30 · 问卷 1230 已拍板）

`scripts/utils/qa.py` 管数据层：书内 `data/qa/`（`decks/<id>.json` 题面 +
`answers/<id>.json` 六态记录；`switch_book.ITEMS` 含 `qa`，随书归档）与总则
`data/preferences/`（跨书，不在 ITEMS）；`scripts/utils/qa_ai.py` + `prompts/discuss_qa*.md`
做 AI 出题/重摆（D3=B：只由 AI 出题、每次必须带出处 `src`；不再 ≤6，单卷 1–80 题，多卷可到几百；
与已有问答重复的题丢弃并列 dropped）；六态 `pick/amend/reject(理由可选)/askback/skip/self`
（history 只追加，`answered` 只算 pick/amend 的不同题）。端点 `/qa/list|/qa/read`（只读）；
`/qa/generate|/qa/repose`（耗 token → MONEY + NEEDS_MODEL）；`/qa/answer|/qa/merge`（作者动作 →
禁名单 + GUI 双因子）。`merge` 只把 pick/amend 并进已定稿书级讨论及规格书（未答/被否/反问/
跳过/自判不进；总则卷拒绝并进）。界面（写作讨论页“问答”入口 + 弹层）见卡 P0-B；详情 →
`docs/agents/qa.md`（本机）。

## 成书提炼（把写完的书变成正典，2026-10-27 集成自 SP-1024）

素材卡 → 设定集走阶段 1；**已经写完的一本书 → 正典四表**走成书提炼。
GUI：章节页签“成书提炼”折叠块（预演 → 后台跑 → 合并预览 → 确认）；CLI 同源：
`python scripts/book_extract.py init <书.txt> --name X` → `run X --dry-run`（零 token 预演）→
`run X` → `status X` → `merge X --yes`。产物在 `data/book_extract/X/`（摘要/角色/设定/时间线/
伏笔/冲突/病灶/报告/成本）；**断点续跑**（摘要落盘即算完成，失败章重跑只补它）、
**并库只增不改**（同名角色一个字都不动，写前备份 `data/setting/history/`）、
**零 token 可预演**。真跑走 `make_client`（dsh 下由 DSH 执行，**本机不存 Key**）。
病灶词扫描另有零 token 出口：`python scripts/nfctl.py cliche [--chapter N]`
（`quality_checklist` 末尾也只报告、不阻断验收）。细节 → `docs/agents/book-extract.md`。

## 判定引擎（P0，2026-10-29）

**一句话**：确定性规则产依据 → 作者勾事件 → 三档结论 → 单一记录；**零 token、断网可跑、没有分数**。
GUI：章节页签顶部“判定”摘要条 → 整本一页 → 单章（缺陷卡 + 事件勾选）→ 改标准。
CLI：`python scripts/judge.py run` → `report` / `chapter N` / `destroy N` / `events` / `sentence` / `caliber`。
产物：口径 `data/judge/caliber.json`、判定记录 `data/judge/records.json`（**只有这一个写点**）。
三条界：① 规则只产依据，档位只在 `verdict.decide`；② 阈值只在口径表（代码里硬编码 = 造空判据）；
③ 事件勾选与逐句裁定是**作者本人**动作（`/judge/events`、`/judge/sentence` 对 Agent 403）。
**第三条证据（M4=B，2026-11-04）**：判据清单每条带 `producer`（rules/model/author）与
`settled_by`；J15 = **模型先出候选、作者终裁**（`/judge/feelings/propose` 只收证据，
带档位/终裁 → 400；终裁 `/judge/feelings/settle` 对 Agent 403）。老口径表缺产出方时
`needs_upgrade` 只报告，`POST /judge/caliber/upgrade` 显式补登记（产新版本）。
真跑：`python scripts/judge_feelings.py --chapter N`（`--dry-run` 零调用）。
同时拆了三处锁：stage4 的“擅长克制叙事”“不得新增关键情节”、无范文的“中立克制”兜底；
stage5/6 的 `max_tokens` 抬到 **40000/25000**，并在开跑前做**预算—篇幅联动校验**（装不下不发请求）。
**六项结构指标（F06，2026-11-05）**：七维只验“引句能否命中原文”，不判断好坏 —— 实测 8.14 分、
4 批 complete，同一份文本 1269 句对白仅 33 句问号。`utils/judge/structure.py` 补六项确定性指标
（问号占对白 / 连续单回合问答 / 角色句长差 / 极短独立段密度 / 对话段占比 / 平均段长），阈值在口径表
**J16–J21**（缺判据 = 缺口径，不回落默认值），越线**只标“需人工抽样”并点名章节**，
不给文学分、不合成总分。出口：stage5 落盘 `data/review/structure.json|md`、`GET /review/structure`、
`python scripts/judge_structure.py`。
**容量口径（2026-10-30 修）**：判据一律按**本次请求实际要产出的总字数**算，不是单章最大字数 ——
stage5 的批大小由“装得下几章”反推（`judge.budget.items_per_request`），stage6 改成**一章一次请求**
（旧实现整卷一次发，40 章要一口气回 13 章全文，任何 max_tokens 都装不下）；实际上限取
`min(提示词声明, config 的 per_request_max_tokens)`（`judge.budget.effective_max_tokens`）；
stage4 也补了同一道校验（此前是唯一既不设上限、也不校验的阶段）。
细节 → `docs/agents/judge-engine.md`。

## DSH 执行层（`engine: dsh`，2026-11-17 接入；**冻结资产**）

> **冻结**：这一层只保留“引擎替换”这半边，不再扩。读改链走墨坊界面（章节编辑器的候选/采用），
> 需要 DSH 会话里读改时由 `dsh-ronghuamofang` 插件转调（旧名 `dsh-novelforge` 仍认）——
> 不在墨坊仓里再加 DSH 专属逻辑。
> 依据与“不做清单”：`docs/开发路线-读改接进DSH-20261117.md`。

**一句话**：`engine: dsh` 时，每次模型调用改成跑一次
`dsh --profile headless --json -`（任务从 stdin 进，stdout 是 NDJSON 事件流，退出码是权威判据）。
**只认 `headless`**（2026-11-24 实测：`desktop` 被 DSH 拒绝命令行调用）。
客户端在 `scripts/utils/dsh_client.py`（契约沿用已删除的 `HermesClient`：`run_task` / `run_task_stream` /
`_post_chat` / `_post_chat_stream` / `write_task` / `writes_files=True` —— 所以 31 个调用点零改动）。

- **白名单/模型**：dsh **没有** `--model` 旋钮（desktop / headless 都没有）；模型取
  **DSH 桌面 profile 当前的 `agent-default-model`**，经 `--patch` 镜像给 headless（2026-12-31），
  `model.*` 不参与；结果里 `model` 记 `dsh-default`（不冒充具体模型名）。
- **没有 max_tokens 旋钮**：所以 stage4 的"目标字数装不下输出上限"容量闸门在 dsh 下**跳过**
  （判据是客户端属性 `max_tokens_knob=False`，不写死引擎名）—— 否则 `budget.per_request_max_tokens`
  一旦小于目标字数，就会在**没调用模型之前**判失败，是一条纯虚构的失败（2026-11-24 修）。
- **记账口径**：订阅引擎统一判据（`utils/engine.SUBSCRIPTION_ENGINES`）——金额恒 0、token 照记
  （usage 取 `step_end` 事件的 `inputTokens/outputTokens/cacheReadTokens`），止烧只有 token 闸门有效。
- **成功判据**：进程退出 0 **且** `final.reason.kind == "completed"`。`max-tokens` 映射成
  `finish_reason="length"` + `exit_code=2`（截断一律当失败）；退出 0 但没有 `final`
  也是失败（fail-closed，不许假成功）。
- **失败可见**：`dsh` 找不到 → `exit_code=127` + 可行动报错（装 DSH / 在 `config/system.yaml`
  的 `dsh.bin` 写路径 / 环境变量 `NF_DSH_BIN`）；超时 → `124` 结构化；停止 → 杀整棵进程树
  （Windows 上是 cmd.exe → Electron 两层，只杀直接子进程会留孤儿）。
- **凭据（坑，写在这里免得再查）**：`desktop` **调不通**（见上）。`headless` 的 key 来自 `~/.dsh/.env`。
  `headless` 档**禁用** DSH GUI 的登录态存储，按“启动环境 → 工作目录 `.env` → `$DSH_HOME/.env`”
  找 provider key；要用桌面端登录态需在 `$DSH_HOME/profiles/headless/cordis.patch.yml`
  把 credentials / authorization / deepseek-account 三行打开。**本项目不替用户改那个文件**。
- **自检**：`nfctl check` 有“DSH 可用”一项（`engine: dsh` 时不可用是阻塞项）。
- **写作任务边界（2026-11-27，P0-B）**：阶段 1–4 的生成任务（任务名前缀
  `stage1_setting` / `stage2_global_outline` / `stage3_batch` / `stage4_ch`）由 `DshClient`：
  ① 把任务书正文直接放进 stdin（不再让模型先读任务文件）；② 每次调用带 `--patch`，
  禁 `tool-pwsh` / `tool-bash` / `tool-fs-search` / `tool-jobs` / `tool-skill` /
  `tool-agent-team` / `tool-web`，保留 `tool-fs`（正文要落盘）。开关 `dsh.writing_boundary`
  （默认 true）。为什么：实测一个段群 68 步 / 7.4 万输出 token，正文只占 15%，其余花在
  逛目录、读 `prompts/` 与 `scripts/`、用 pwsh 数字数、反复 edit 过检 —— 这些校验墨坊
  自己会做（确定性、零 token）。判据：`tests/unit/test_dsh_client.py` 的 `test_writing_boundary`。
- 判据：`tests/unit/test_dsh_client.py`（107 条，全离线 .bat 桩）、
  `tests/http/test_config_writes_http.py` 的 C1c（切到 dsh 真写盘 + 注释不丢）。

## 自任务引擎（`engine: self`，2026-11-04 落地）

**一句话**：程序**不调用任何模型**，只把"这一步该写什么、写到哪、什么样算合格"写成任务书；
调用方执行完、把产物写到指定路径后，再跑一次即按**盘上产物**续跑。零 token。

- 三件套（阶段 1~6 各自模块）：`emit_tasks`（出任务书，返回 `{stage,tasks[],hint,done,blocked}`）、
  `self_done`（按产物判完成）、`settle_self`（确定性收尾：补滚动摘要/补账、合并润色报告、
  碎片多批合并、vault_links）。公共件在 `utils/self_tasks.py`（协议头 + `strip_protocol`）。
- 编排：`orchestrator._self_stage`。产物齐 → 标 done 继续（**审批门照旧**）；不齐 → 出任务书、
  progress 标 `awaiting_external`、退出码 3。阶段 7/8 纯本地，照常 `run_stage`。
- **判完成不许只看 `artifact_gate`**：`STAGE_ARTIFACTS[4]` 只是"raw 目录非空"，写一章就"完成"。
  所以每阶段都有 `self_done`，判据与真跑同一份实现（阶段 4 = 每章 `is_chapter_complete`）。
- 阶段 4 **一章一交回**（下一章任务书要吃上一章的衔接段与滚动摘要）；阶段 5 的账本
  （`data/review/batchN.json`）要求写在协议头里 —— self 下 `self_done(5)` **不校验账本**（已声明边界）。
- `make_client` 在 self 下**直接抛错**：任何阶段误走 `run_stage` 都会当场炸，不许静默降级成真花钱。
- self 下**不跑**需要模型的既有钩子（`auto_rewrite` / `review_after_stage4` / `semantic_review` /
  `setting_refine_auto` / LLM 校对），也不做阶段前后快照 —— 改动是新增任务书文件，不动既有产物。
- 判据：`tests/unit/test_engine_self.py`（`nfctl test` 会跑）。
细节 → `docs/agents/engine-self.md`。

## 外部 Agent 接入（nfctl / HTTP / MCP）

外部 Agent（Hermes / WorkBuddy）接本项目走**三条通道**：

1. **CLI（默认）**：项目脚本，不需要起服务。先跑 `python scripts/nfctl.py status`（全景）
   + `check`（自检），再按上表取具体命令。
2. **HTTP**（`nf_api` on `127.0.0.1:8765`）：只在需要“正在跑的那个任务”的状态、
   流式 token、SSE 时才用。只读转发用 `nfctl.py api <GET路径>`。
3. **MCP**：`nf_mcp.py` 在 **TCP 127.0.0.1:8766** 暴露白名单工具（`tools/list` 数量
   **以 `nf_mcp.MCP_TOOLS` 为唯一事实来源，勿写死**；2026-11-17 为 51 个 = 48 HTTP
   loopback + 3 LOCAL 直调），`tools/call` 经 HTTP loopback 复用
   现有域模块。审批类/项目类/模式切换端点**永不**暴露给 MCP。
   **读改链（2026-11-17 补齐）**：Agent 面有 `nf_refine_paragraph`（= `preview`，**只算不落**）、
   `nf_paragraph_pending|diff|drop`、`nf_chapters_paragraphs`、`nf_chapter_annotations`、
   `nf_structure_metrics`、`nf_metrics_annotate`；`POST /chapters/paragraph/apply`（采用，写正文）
   **不在**白名单且要求 GUI 双因子 —— 候选 Agent 可生成，进不进书归作者。
   判据：`tests/unit/test_read_modify_surface.py`。
   **垫片自启动（2026-10-06）**：`nf_mcp_stdio_bridge.py` 起来时若 8765 `/health` 不通
   会**代拉一次 nf_api**（连带起 8766），最多等 12s；逃生门 `NF_BRIDGE_NO_AUTOSTART=1`
   （测试/握手自检必设）。配置段在 GUI“设置 → 外部协作”按运行态生成；
   外部 Agent 启动提示词单一事实源 `prompts/agent_kickoff.md`（同页一键复制）。
   ⚠️ **8766 不是标准 MCP 传输**（是 TCP + 换行分帧的裸 JSON-RPC）——标准 MCP 客户端
   （Hermes / Claude Code / Cline）**必须经 stdio 垫片**接入：
   `scripts/nf_mcp_stdio_bridge.py`（stdio ↔ 8766 双向透传；`mcpServers` 配置示例见该文件头）。
   三层报错都带层号，别拿一层的错去修另一层的服务：
   **stdio 垫片 → 8766（nf_mcp 传输层）→ 8765（nf_api 服务本体）**。
   接入步骤 / 三级验证 / 排错对照表 → `docs/mcp-connect.md`；
   一条命令自检 → `python scripts/nf_mcp_handshake_check.py`（自起 18765/18766，不碰你在用的端口）。

**专属接线卡已删除（2026-11-25）**：`skills/` 目录（`nf-{memory,plan,project,revise,write}`
+ `worldbuilding/ronghuamofang`）是 Hermes 时代的产物。`engine: dsh` 后 **DSH 不读工作区
`skills/`**（它只读 `~/.dsh/skills/` 与插件内置），且卡里写的是旧 `nf_*` 工具名，
与 DSH 里的 `mofang_*` 对不上 —— 留着只会误导。删除已随 git 提交留痕；
Hermes 侧 AppData 副本未动（那是另一套目录，不进 Git）。

**Agent 模式守卫**：`gates.agent_mode = true` 时，非 GUI 来源（GUI 判据 = 双因子：来源头 **加**
主进程签发 token，光带头子不算）调用 `/approve`、`/reject`、`/project/create|archive|restore|init`、
`/config/agent_mode`、**`/config/token_limit`**（止烧阈值：Agent 不得抬高自己的闸门）、
**`/factory/clean`**（出厂样例清理：Agent 可用只读 `/factory/list` 盘点，不得动手搬素材）、
**`/stage/skip`**（跳过阶段 = 标 done+已审批，与审批同族，2026-10-16 补入名单）、
**`/chapters/save`**（手改正文：零 token 直接覆盖三层稿 —— 与“重写（花 token 生成、有备份与
自动恢复）”不是一回事，2026-10-27 补入名单）
返回 **403**。含义是：**外部 Agent 可读、可跑流水线，但不能代替用户审批** —— 这是设计，不是 bug。
另外设置类写入（`/config/agent_mode`、`/config/token_limit`）**无论模式如何都要求 GUI 来源头**；
`/chapters/save` 同档（与 agent_mode 无关也要求双因子 GUI 来源）。
双因子的边界如实声明（2026-10-16 红队 A11）：同机攻击者可自起一份 nf_api 并自铸 `NF_GUI_TOKEN`
整体穿透本名单 —— 但这不比“直接手改 `data/state/*.json`”多出任何能力，同属已声明残余
（防线语义 = 拦住照文档跑命令的 Agent，**不是沙箱**）。

## 提示词前缀纪律（2026-09-23 定，改 `prompts/stage*.md` 前必读）

> 详见 **`docs/agents/prompt-prefix.md`**。留在手册里的只有“为什么”：改 `prompts/stage*.md` 前必读：body 里 `---` 之前必须逐章逐字不变，否则前缀缓存命中率从 77.6% 崩到 1.2%。

## 提示词的两条保底纪律（2026-10-31）

**① 出厂副本是唯一真保底，history 不是。** `prompts/history/` 存的是**用户的改动**，
救不了三种事故：滚动淘汰（每模板只留 50 份）、外部编辑器手改（不留痕）、升级覆盖。
`prompts/factory/` 是出厂版独立副本，**只由发版流程写入**：
改完 `prompts/stage*.md` → `python scripts/prompt_factory.py --sync --yes` → 提交 factory 变更。
⚠️ **不许把 `--sync` 挂进自动流程**（打包脚本顺手跑一次，就会把用户改坏的样子固化成保底）。
`nfctl release-check` 会查：缺副本 = FAIL（真的没得还原），内容不一致 = 只报告。

**② 配置写入口必须保注释。** 现在只剩 `/config/engine`（`/config/provider` 与 `/models/switch` 已随 F8 删除），一律走 `utils.config_io.set_section_scalars`（定向改写 + 备份 + 回读校验）。
历史上后两个用 `yaml.dump(整份 cfg)` 覆盖写 —— **system.yaml 的 172 行注释随之消失**
（止烧口径、白名单理由、provider 注意事项都在注释里），用户点一次下拉就没了，且无提示。
`config_io` 支持空 `section_path` 写**顶层键**（`engine` 就是顶层），缩进按 0 算 ——
曾经按 `indent+2` 写出 `" engine: direct"`，整份 YAML 解析失败。

**③ 打包态 `prompts/` 只有一份真源。** `PROMPTS_DIR` 由 `_set_root()` 随 `--root` 派生
（workspace 优先、代码区兜底），与流水线 `load_template` 的 cwd 相对读取同源。
此前 GUI 写 `resources/payload/prompts`、运行时读 `workspace/prompts` ——
界面说“下次运行生效”，实际永远不生效。**新增任何路径常量都要在 `_set_root` 里刷新。**

**④ 升级不再覆盖用户改过的提示词（2026-10-31 用户拍板）。**
`SEED_KEEP_USER_EDITS = ["prompts"]`：升级时 `prompts/` **只补缺失文件**，已有文件一律不动；
`SEED_FORCE_REFRESH_SUBDIRS = ["factory"]` 是例外 —— 出厂副本必须随版本刷新，
否则“还原出厂默认”给出的是上一版的提示词。判据在 `test_failure_paths` F7
（探针从源码抽这两个常量，改回 force 覆盖 → 立刻红）。
⚠️ 改这条等于动“提示词算用户数据还是出厂资产”的产品决策，不是清垃圾。

**⑤ 代码同步看内容，不看版本号（2026-11-03，作者追问“为什么更新软件不会同步”）。**
`seedWorkspace` 启动时把 `payload/scripts` 与工作区 `scripts/` **逐文件比 sha256**
（`countCodeDrift`），不一致就刷新；`.seed-app-version` 只用来提前跳过比较。
**为什么**：原来只认人工常量 `SEED_VERSION`，0.7.29/0.7.30 改了 scripts 却没 bump，
于是“已是最新”直接 return —— 工作区落后 291 个文件、`utils/pause_flag.py` 都不存在，
“写完这章就停”必然 404，而界面上一个字都不提示。
**语义**：工作区的 `scripts/` **不是用户资产**（手改会被下次启动纠正回安装包版本）；
`prompts/` 仍保留用户改动，`data/` 一个字节不动。
**判据**：`test_failure_paths` F7 情形④/⑤（含“内容一致时不再重写”的幂等断言）。
**同一族的第二个坑（已一起堵）**：`npm run dist` 原来**不跑 `vite build`** —— 改完 `src/`
直接打包，asar 里装的是上一次的 `renderer/dist`（后端新、前端旧，方向相反但一样静默）。
现在 `dist`/`pack` 先 `npm run build`，且 `assert-runtime.js` 会比对 `src/` 与
`renderer/dist/assets` 的 mtime，源码更新就 fail-fast 中止打包。

## 架构：API 层的域模块拆分（P2）

`scripts/nf_api.py` 是分发器，端点实现住在 `scripts/nf_api_domains/` 的域模块里。
**改 API 前读 `docs/agents/api-domains.md`**（域模块清单 / 三条拆分纪律 / 加新端点的写法 /
Agent 模式可调用与禁止调用端点清单）。日常只需记住两个会**静默**坏掉的坑：

- 域模块取 `nf_api` 模块级名字一律 `import nf_api as api` + `api.ROOT`，
  **禁止** `from nf_api import ROOT`（拷成死值 → `--root` 与临时项目根全失效）。
- API 层禁止写 `Path("data/...")` 相对路径，统一 `api.ROOT / ...`（会在 `--root` 场景静默读错项目）。
- `nf_api.py` 的 `__main__` 别名守卫**勿删**（删了 `/jobs/{id}` 恒 404，且纯单测全绿）。

## 关键路径

> 详见 **`docs/agents/key-paths.md`**。留在手册里的只有“为什么”：所有数据/产物路径与它们的真源（设定集、大纲、章节三层、快照、归档、模板、备份……）。

## 运维场景

> 详见 **`docs/agents/operations.md`**。留在手册里的只有“为什么”：阶段失败 / 熔断 / 用户打回 / GUI 排障 / 素材更新 / 跨版本升级的标准处置与退出码。

## 能力边界（2026-09-21 实证，勿重复夸大）

**本系统是“确定性流水线 + 单轮 LLM 调用”，没有 agent 层。** 执行层是 `dsh`（DeepSeek Harness），模型**无工具调用、无自主多轮循环、无记忆**（DSH 自身有工具，但墨坊给它的任务书是单轮的）。“多轮迭代”全部靠外层（用户或外部 agent）驱动。以下是逐项实证的能力边界：

| 能力 | 现状 | 缺口 |
|---|---|---|
| 大纲多轮迭代 | ✅ 每轮备份 `global_vN.md` 可回溯；体检零 token；**✅ 收敛判断**（`--trend`：done/improving/stalled/mixed + 建议）；**✅ 迭代成本进账本**（`stage=2` + `chapter=版本号`，`cost_report --by-outline` 逐轮可见） | — |
| 调设定库 | ⚠️ 能导入能注入 | ❌ 整体替换非合并 ❌ 无增量同步 ❌ 大纲阶段不注入 vault 词条（只给 `setting.json` 路径）。**注：冲突消解靠机器规则解决不了（哪个设定更对是创作决策）—— 若要合并，需要“把冲突摊出来让用户当场决断”的交互，而非自动规则** |
| 反向写沙盒等审核 | ✅ **审核状态机**（`pending/approved/rejected` + 独立状态库 + 审核队列 CLI + 孤儿检测）；✅ **大纲迭代阶段可回写**（`outline_export.py` 导出审核包，只写沙盒不改产物）；✅ **GUI“审核”页签**（队列 / 预览 / 通过 / 驳回 / 退回，徽标提示待审数） | ❌ 完书后通道未接审核状态机；❌ 无“一键粘贴进 vault”——**刻意不做**（见下） |
| 迭代后给开工方向 | ✅ **`outline_advisor.py`**按严重度给候选方案（结构问题 > 退化 > 有 THIN > 停滞 > 开工），每个方案含依据 + 目标条目 + **可执行 next_step** + 调用次数 + 取舍；✅ **GUI 大纲页签“趋势 / 建议”抽屉**（趋势表 + 候选方案 + 逐条“AI 精修此条”一键提交） | ❌ 只给方案不自动执行（刻意：`start_writing` 是用户的决定，不是系统的）；❌ 结构性问题（如四节缺失）无自动改法，如实说“需手工处理” |

**回写设定库的硬边界（2026-09-21 用户确认）**：任何回写设定库（Obsidian vault
或后续新增支持的其它设定库）的动作，**一律只写沙盒目录产出草稿样本，
永不直接覆盖 vault / 正典内容**。决策权始终在用户手里 —— 系统负责“把候选摊出来
+ 标清来源与状态”，用户负责“选哪个、什么时候入库”。基于此：

- 沙盒是**唯一可写位置**；vault 本体只读（`obsidian_bridge` 的写入函数全部落沙盒）。
- 审核状态（`pending/approved/rejected`）存在独立的 `data/state/sandbox_manifest.json`，
  **不写进产物 frontmatter** —— 否则用户粘贴时会把内部状态一起带进 vault 词条。
- 内容变了（sha256 比对）自动重置为 `pending`：**绝不让旧审核为新内容背书**。
- 系统**不提供**“通过后自动写入 vault”的通道。也不应新增 —— 那等于绕过用户决策。

**收敛判断的口径**（确定性，不是 LLM 判断）：主键 `issues + thin`（越小越好），
看最近 `window`（默认 3）轮 —— 最新为 0 = `done`（可开工）；持续下降 = `improving`；
完全不变 = `stalled`（收益递减，建议换角度/补素材/开工）；有升有降 = `mixed`（建议回看哪几条在反复）。

**结论**：绒花墨坊负责“手”（确定性地读写文件、调 LLM、算成本、留备份、做体检），
**“脑”需要外层 agent**（读体检 → 判断收敛 → 给方向 → 调 refine → 审沙盒产物）。
两者是互补而非替代关系。

## 硬性约束

- **Obsidian 设定库只读**：永不写入 vault；系统仅通过 `materials/` 与项目内 `data/` 工作
- `data/`、`history/` 不进 Git（由 history/ 快照承担版本职责）；`prompts/`、`config/`、`scripts/` 进 Git
- **用户私人数据不进 Git**：`materials/original_scraps/`（及 `_backup/`）永不随源码仓库走，后续由独立的
  导入/导出功能承担迁移；碎片→卡片落盘一律由 Python 执行（模型写入白名单只有 `data/**`），且覆盖前先备份
- **模型凭据**：只有 `dsh` 一条路（DeepSeek Harness `headless` 档执行）。key 在 `~/.dsh/.env`，**本项目不存 Key、不读项目 `.env`**。`config/system.yaml` 里的 `providers` / `model` / `RATES` 是**历史配置**，已无运行路径消费（保留是为了不破坏既有工作区；不要因为“看着没用”就删，但也不要以为改它能影响运行）。**模型与渠道以 DSH 桌面 profile 为准** —— 要换模型、换渠道在 DSH 里改（写桌面 `cordis.patch.yml`），墨坊每次调用跟着读；不要改 headless 里那份旧副本。
- **DSH（engine: dsh，唯一执行层）**：任务文件必须自包含（`dsh --profile headless` 无 `--model`，模型取桌面 profile 当前默认值并经 `--patch` 镜像，见上）；进程 cwd = workspace 就是 sandbox 写范围，`_infer_workdir` 从任务书路径反推项目根，**不要给它传相对路径任务书**；没有实时审批通道（`approval_policy: never`），任务书里不要要求“等人确认”的动作，一律会被拒
- **本地 API（nf_api.py）**：函数级复用 orchestrator/approve/reject/refine，不经过 Hermes 子进程；客户端注入走 `_client_for_env`（默认 make_client 真引擎，`NF_API_ALLOW_FAKE=1`/`--allow-fake` 时注入 FakeClient——**仅限测试**，自测脚本运行会清空 data/ 运行产物）；服务默认只绑 127.0.0.1
- **GUI 交互纪律**：① 运行入口唯一（流水线页签顶部的“一键工作流”条，旧的 `.run-all-bar` 已删——
  新增运行按钮一律并入该条，不让两套入口并存）；② 破坏性操作走应用内确认框 + 勾选护栏，不用
  `window.confirm`（Electron 原生对话框不可靠）；③ 新 CSS 一律用主题变量（`--ok/--bad/--warn/--accent`），
  硬编码色值在暗色主题下会看不清；④ 新增/改前端后必须跑真机视觉验收
  （用户明确要求：不许只跑冒烟测试就交付）—— **一条命令**：`python tests/e2e/run_all.py`
  （或 `nfctl e2e`）。它自己起四个服务、端口自动避让、每轮新起 mock、跑完只杀自己起的 PID；
  缺依赖/缺服务时报“未执行”而不是几十条假红。别手工起服务（漏一个只会得到超时假红）；⑤ 前端 API 基址可用 `window.__NF_API_BASE__` 覆盖，
  便于在不干扰用户 8765 实例的前提下验收
- **新建项目只有一个入口**：“项目”页签 →“＋ 新建项目”（`POST /project/create`：快照 → 归档当前 →
  建空工作区 → 写 project.yaml）。手工改 `config/project.yaml` 只算高级用法，不要写进引导文案；
  首启向导（`POST /project/init`）走同一实现，**必须真写盘**（历史上的静默丢弃已修）
- **project.yaml 只用定向改写**：一律经 `utils/project_config.set_book_fields()`（按行替换 + 备份 +
  写后回读校验），**不要整份 dump**，否则注释与排版全丢。多行值用块标量 `|-`（用 `|` 会多带一个换行，
  导致回读不一致）
- 破坏性操作前必须先 `snapshot.py` + 征求用户确认（删除章节产物、删除原始碎片、覆盖写已存在的素材卡）
