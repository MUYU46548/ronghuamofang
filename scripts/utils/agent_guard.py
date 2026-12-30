# -*- coding: utf-8 -*-
"""Agent 模式安全守卫（HTTP 与 CLI 的**同一份判据**）。

## 语义（2026-09-21 用户确认，2026-10-03 补齐 CLI 侧，2026-10-04 TTY 加固）

`gates.agent_mode = true` 时：**外部 Agent 可读、可跑流水线，但不能代替用户审批**。
这是设计，不是 bug。

## 方案A（2026-10-15 用户拍板）：加固档下 CLI 审批**无条件拒绝**

原口径是“正路 = 真实交互式终端（TTY 快筛 + 祖先链取证），伪造须留痕可追责”。
用户拍板翻案，原话：**“都用桌面端了，没人会用 CLI”** —— 于是加固档下 CLI 审批
（`approve.py` / `reject.py` / `segment_cli.py` 勾段与撤销）**无论证据多完美一律拒绝**
（判据唯一实现 = `cli_approval_gate()`，策略原因进台账），审批的唯一入口 = 桌面端 GUI 双因子。

- 本文件其余 V1/V2/fail-closed 规格**继续有效**，但语义降级为**证据采集与留痕**：
  `cli_human_evidence` 仍是唯一证据实现，**正判不再等于放行**；
- 祖先链 / TTY 机制保留作纵深防御（2026-10-15 红队深度截断修复 `?` 标记不回退）；
- 标准档（`agent_mode=false`）的 CLI 语义与 HTTP 双因子路径**不受影响**。

## 为什么要有本模块

原先这条守卫只写在 `nf_api.do_POST` 里（HTTP 侧，靠 `X-Mofang-Source: gui` 头区分来源），
而**同样的动作还有一条 CLI 后门**：外部 Agent 完全可以

    python scripts/approve.py --stage 2

绕过 403 直接审批 —— 判据写在 HTTP 层，CLI 层就是敞开的。
现在两侧共用本模块：禁止清单、模式判定、审计日志各只有一份实现。

## 两档取证强度（2026-10-04 TTY 加固版，修复单第三节）

| 档位 | 触发 | CLI 人工来源的证据 |
|------|------|--------------------|
| 标准档 | `agent_mode=false` | ① 环境变量 `MOFANG_SOURCE=gui`；② 双端交互式 TTY；③ 显式 `--human`（历史语义；守卫关闭时调用方根本不进本函数） |
| **加固档** | `agent_mode=true` | **只有“真实交互式终端”一种**：双端 TTY（前置快筛）+ **祖先进程链取证**（主判据，链须落在用户 shell/explorer、不得经过自动化宿主） |

HTTP 侧入口自 2026-10-06 起为**双因子**：来源头 `X-Mofang-Source: gui`（渲染层 `api()` 携带）
**加**主进程签发的 `X-Mofang-Token`，判据唯一实现见 `is_trusted_gui()` —— 单靠来源头
可被任何本机进程伪造（见该函数上方的红队复现）。CLI 没有请求头，加固档改用进程链取证
代替“声明式”证据。

加固档三条硬规格（信息哨兵三缺口钉死，勿回退）：

- **V1/V2 死透**：`--human` 与 `MOFANG_SOURCE=gui` 在 agent_mode=true 下**不构成人工证据**
  （一个 flag / 一个环境变量自证人类不成立）。声明只进台账留痕，不进判定 ——
  这两处排在 TTY 判定之前（旧序 :84-89），只修 isatty = 白修。
- **isatty 只是快筛**：pty 伪终端两端 isatty 同样为 True；Windows Terminal 的 ConPTY
  与 pywinpty 在子进程视角同构 —— **禁止把双端 isatty 当作充分人工证据**
  （照抄旧逻辑，验收第 1 条物理不可实现）。
- **fail-closed**：祖先进程链读不到 = 无法确认人工 = 拒绝，绝不反向放行。

**残余风险如实声明**：进程链可被伪造 —— 按红队放行口径判“伪造必须显式留痕可追责”
（完整链与声明痕迹全部写进 `data/state/agent_audit.jsonl` 台账），不判“伪造不可能”。
**这不是沙箱**：它拦的是“Agent 照着文档跑一条命令就悄悄替用户拍板”，
不要对外宣称更强。
"""
import hmac
import json
import os
import re
import sys
import time
from pathlib import Path

# Agent 模式下**永不允许**非 GUI/非人工来源执行的动作（与 nf_api.do_POST 同源）
FORBIDDEN_IN_AGENT_MODE = frozenset({
    "/approve",              # 审批
    "/reject",               # 打回
    "/project/create",       # 新建项目
    # 铺设出厂预设（2026-10-21）：与 /project/create 完全同族 —— 快照 →
    # 归档当前项目 → 铺素材 + 写 project.yaml。Agent 一条命令就能搬空用户
    # 工作区，故与新建/归档同档。端点自身还要求 GUI 来源头（双因子）。
    "/factory/preset/apply",
    "/project/archive",      # 归档
    "/project/restore",      # 恢复
    "/project/init",         # 首启初始化
    # 删除归档 = 抹掉成书数据（2026-10-06 补）：与归档/恢复同档。
    # 端点自身还要求 X-Mofang-Source: gui，这里是第二道闸。
    "/project/archive/delete",
    "/config/agent_mode",    # Agent 不得自行切换模式
    # Agent 不得抬高自己的闸门（2026-10-03）：止烧阈值 = 成本与安全设置。
    # 不拦的话，外部 Agent 只要 POST 一次把上限调到天上，"止烧"就是摆设。
    "/config/token_limit",
    # 熔断恢复（P0-5，2026-11-27）：清 paused 只是个展示旗标，但下一步就是续跑；
    # 与 token_limit 同族 —— 外部 Agent 不得替用户清掉“停”的事实。
    "/budget/resume",
    # 开钱闸的三个旋钮（2026-11-18 审计 §4.3）：许可协议只决定“能不能开始花钱”，
    # 不决定“钱从哪个池走”。用户签过之后，外部 Agent 仍可一条 POST 把引擎从 self
    # 切到 direct、把某个 role 换到别的 provider、或改写 .env 里的 key —— 这三件
    # 都不是创作动作，而是改计费通道/凭据来源。与 token_limit 同族：Agent 不得动
    # 自己的花销（GUI 有主进程 token，不受本名单影响）。
    "/config/engine",
    "/config/provider",
    "/env/set",
    # 审批门（2026-11-08，验收第 10/12 条）：哪些阶段停下来等作者确认 = 审批族本身。
    # 让 Agent 改这个，等于让它给自己减确认点 —— 与 /approve、/reject 同一档。
    "/config/approval_gates",
    # 清理出厂样例（0.6.7）：移动用户工作区素材文件 = 破坏性写操作，
    # 只读的 /factory/list 不在此列（外部 Agent 可以盘点，不能动手）。
    "/factory/clean",
    # 讨论定稿（2026-11-03 讨论构件）：拍板 = 决定"这一章按什么写"，与审批同族。
    # 外部 Agent 可以开讨论、追加发言（/discuss/open|say），但不能替作者定结论 ——
    # 否则"讨论留痕"就成了 Agent 自己写自己批。
    "/discuss/decide",
    # 条目级讨论定稿（2026-11-05，试跑第 16 条）：同族 —— Agent 可以开题/发言
    # （/discuss/entry/open|say），不能替作者给一条设定盖结论。
    "/discuss/entry/decide",
    # 写作讨论问答（2026-12-30，问卷 1230 D4/D6）：作答与并进是作者本人的决定 ——
    # Agent 可以读 /qa/list|/qa/read、可经花销授权触发 /qa/generate|/qa/repose，
    # 但不能替作者点选/否定/撕题（/qa/answer），也不能替作者并进讨论/规格书（/qa/merge）。
    "/qa/answer",
    "/qa/merge",
    # 写前裁定卡 + 事实台账（2026-12-30，P0-1 第二刀）：时间锚、事实口径、谁改了什么
    # 都是作者拍板；Agent 可以读 /canon/ledger，但不能替作者写 /canon/ledger 与
    # /canon/card —— 否则写前闸门就成了 Agent 自己写自己过。
    "/canon/ledger",
    "/canon/card",
    # 锚点动作 + 回退（2026-12-30，P0-3 第三刀）：直接改正文 / 回退改稿动作 —
    # 与 /chapters/save 同族（零 token 直接改稿），Agent 不能替作者按锚点改稿或回退；
    # 只读 GET /canon/anchor/actions 不在此列（Agent 可盘点回执）。
    "/canon/anchor/apply",
    "/canon/anchor/revert",
    # 锁定句授权登记（2026-12-30，P0-3 第四刀）：作者点头才生效 —— Agent 不能替
    # 作者给自己的改稿授权。只读 GET /canon/lock/authorizations 不在此列。
    "/canon/lock/authorize",
    # 回归锚清单保存（2026-12-30，P0-3 第六刀）：界面录入是作者动作 ——
    # Agent 可以读 GET /canon/anchors，但不能替作者保存锚清单。
    "/canon/anchors",
    # 服务商增删改（2026-11-04，作者第 8 条）：改的是**计费通道与密钥来源**。
    # 外部 Agent 静默把 base_url 指向别处，作者付的钱去哪都不知道 —— 与
    # /config/token_limit 同族（都是\"别让 Agent 动自己的花销\"）。
    # 只读的 GET /providers 不在此列（Agent 可以盘点有哪些服务商）。
    # 2026-11-25 移除（作者定案 F8）：墨坊不再配置模型 / 服务商 / Key，
    # 模型与渠道全由 DSH profile 决定。原来这里的两条（/providers/save、/providers/remove）
    # 已随端点一起下线（POST 现在回 410 "该能力已移除"）。
    # 出厂测试项目一键还原（0.6.22）：清书状态 + 重铺素材 + 写回配置。
    # 与铺设端点完全同族（铺/还原是一对）。端点自身还要求 is_trusted_gui
    # （双因子）—— 只读的 GET /factory/project 不在此列（Agent 可盘点）。
    "/factory/project/reset",
    # 提问通道的回答端（2026-10-31）：Agent 只能问，不能答。
    # 能自问自答的通道比没有更糟 —— Agent 会自己编一个"作者的选择"继续往下跑，
    # 而作者从头到尾不知道有人替他做了决定。提问端 /ask 不在此列（Agent 该用）。
    "/ask/answer",
    # 规划四态状态机（丙0）：AI 可提案，但选择/写进正文/丢弃/复活归用户
    "/plan/select",
    "/plan/write",
    "/plan/drop",
    "/plan/revive",
    # 反悔：已采用 → 构想（2026-11-14，画布拖拽同一条语义）。
    # 与 select 同族 —— 能自己退回就等于能自己撤销“用过”的痕迹。
    "/plan/back",
    # 整本否掉（B2，2026-10-31）：与逐句裁定、事件勾选同族 —— 这是**作者的判断**。
    # 外部 Agent 可以读（/judge/report 里带 book_reject），不可以代替作者签字。
    "/judge/book_reject",
    "/judge/book_reject/clear",
    # stage5 改稿裁定（2026-11-04 N1=B）：逐条勾"采用/不采用"= 作者决定成品长什么样。
    # 外部 Agent 可读清单与单章裁定项，但不能替作者勾，也不能自己合成 checked/。
    "/review/stage5/decide",
    "/review/stage5/apply",
    # 产物闸（2026-11-11，用户拍板"界面决定、对话干活"）：agent 可以写候选，
    # 但"这一版算不算"只能作者点。这是那条决定在代码里的落点 ——
    # 若能自己批，候选区就成了摆设，锁等于没有。读侧 GET 不拦（agent 该知道有没有待批）。
    "/review/products/decide",
    # 判定基准集（2026-11-04，作者拍板 "用户自行从界面导入"）：正例稿是**作者的审美样本**。
    # Agent 若能自己塞一份，"不误报"就变成"Agent 自选标准自判"——与代签审批同族。
    # 读侧 GET /judge/benchmark 不拦（Agent 可以知道有没有基准）。
    "/judge/benchmark/import",
    "/judge/benchmark/remove",
    "/judge/benchmark/restore",
    # 归档整本（搬家，不是删除）：同样是**作者的判断**，且它会搬空工作区。
    # 外部 Agent 想归档自己的产物，走 /project/archive（明确指定书名），
    # 不能借用判定页这条“按当前书名、连素材一起搬”的快捷通道。
    "/judge/book_archive",
    # 设定集恢复（2026-11-02）：整体替换当前设定 —— 与归档/恢复同档的批量写。
    # 外部 Agent 能"恢复"一次，就等于能抹掉作者刚改的设定；读侧
    # GET /setting/versions|diff 不拦（Agent 该看得见历史）。
    "/setting/restore",
    # 人工分歧的裁决（2026-11-14）：一条分歧选哪一版 = 作者的创作决定，与审批同族。
    # 外部 Agent 可以整理分歧（写 manual_conflicts.json）、可以读裁决账本，
    # 但不能替作者签字 —— 否则清单就成了 Agent 自问自答。
    # 端点自身另要求 GUI 双因子（gui_only），这里是第二道闸。
    "/setting/conflict/resolve",
    # 素材判定（P0，2026-12-27）：采用/存疑/否决一个素材 = 作者决定它进不进
    # 下一轮归并（否决会被硬排除）。与审批同族 —— 外部 Agent 可以读
    # /materials/list|receipt，不能替作者签字。端点自身另要求 GUI 双因子。
    "/materials/decision",
    # 设定引用核对（M10，2026-11-04）：改章后哪些设定条目已经"可能不成立"，
    # 只有作者读过正文才能判断 —— Agent 一条 POST 就能把待核洗成"已核对"，
    # 与代签审批同族。读侧 GET /setting/stale 与机械的 /setting/stale/link
    # 不拦（Agent 可以看清单、可以补登记，不能替作者确认）。
    "/setting/stale/review",
    # Word 稿导入（活二，2026-10-13）：一次性把**整本外部稿**写进
    # data/chapters/{raw,checked,refined}/，且 --overwrite 能盖掉已有章节
    # —— 与归档/恢复同档的批量写入，归用户点。预览走同一端点（GUI 一体），
    # 只读的 /chapters/*、/outline/chapters/* 不在此列。
    "/import/docx",
    # 大纲分段审批标记（丙4，2026-10-14）：勾一段 = 替用户读了那一段，
    # 而分段的全部意义就是“不降低强度、全过才放行”—— 让 Agent 自己勾满
    # 八段再放行，等于把审阅义务整个绕过。读侧 GET /outline/segments 不拦。
    "/outline/segments/set",
    # 人工跳过阶段（P1 补，2026-10-16）：/stage/skip 把阶段标成 done+已审批+skipped，
    # approved 是**真写进 progress.json** 的 —— 与审批同族，却长期漏在名单外：
    # Agent 一发 POST {stage, confirm:true} 就能替用户放行管线（跳过虽回报缺失
    # 产物，但审批状态已落地）。GUI（真 token）走 trusted_gui，在名单检查之前，
    # 不受影响；纯请求在 agent_mode 下 fail-closed，正是该有的语义。
    "/stage/skip",
    # 讨论提案审批（P0-1 落地协议，2026-10-18）：approve 会把优化点**真正写回
    # 章大纲**（data/outline/chapters/NN.md）—— 与审批同族。提案提交
    # （/outline/discussion/apply）只落草稿区，不在名单里（agent 可提案不可自批）。
    "/outline/discussion/review",
    # 手改章节正文（2026-10-27）：零 token 直接覆盖 raw/checked/refined —— 与
    # “重写（花 token 生成、有 stage 记录与备份）”不是一回事。端点自身另要
    # 双因子 GUI 来源（与止烧阈值/Agent 模式同档），这里是 mode=true 下的第二道闸。
    # 读侧 GET /chapters/layers|content 不拦（Agent 可读，不能替用户改稿）。
    "/chapters/save",
    # 写前问询台的“落定稿”（2026-12-02）：把规格书整体写成 data/setting/setting.json。
    # 与 /chapters/save 同族 —— 只是粒度是**整本设定集**：Agent 一条 POST 就能把
    # 用户的设定整体换掉，随后 stage1 会因“无素材但已有有效设定集”直接空转通过，
    # 审批门形同虚设。端点内部另有 GUI 双因子（is_trusted_gui），这里是第二道闸。
    # 读侧（/briefing/questionnaire、/briefing/spec、/briefing/preview）不拦：
    # 外部 Agent 可以读题面、读规格书、看预览。
    "/briefing/apply",
    # 已定稿的讨论 → 规格书（2026-12-02）：改的是**创作决策**（这本书是什么故事），
    # 与 /briefing/apply 同一档。讨论本身可以由 Agent 陪聊（那是协作），
    # 但“把哪些结论并进规格书”是作者拍板的结果，外部 Agent 不得代劳。
    "/briefing/merge-discuss",
    # 从零出大纲（2026-12-05）：并进规格书 + 写设定集 + 起跑阶段 1–2，一次做完上面两件
    # 定稿动作，还会真调模型。外部 Agent 可以读预检，不能替作者按这一下。
    "/briefing/to-outline",
    # 存量库候选落地（2026-12-05）：**不在这里拦** —— 它默认只预览（write:false），
    # 真写才要 GUI 双因子，那一判在端点内部（拿得到 body 里的 write）。
    # 拦在这里会把“预览”也一起打死，界面就永远先 403。
    # 采用 Best-of-N 候选（B2，2026-11-06）：同样是零 token 直接覆盖正文，
    # 只是内容来自“多写几版”里的另一版。候选可以由 Agent 生成，
    # “哪一版进书里”必须作者自己拍板 —— 与本条完全同族，故一并拦。
    "/chapters/candidates/apply",
    # 段落手改（2026-11-02，清单第 8 条）：与 /chapters/save 完全同族 ——
    # 只是粒度更细。Agent 能替作者改一段，就能替作者改整章。
    "/chapters/paragraph/save",
    # 采用段落候选（2026-11-17 补）：preview 一旦开放给 Agent，"先看后落"就只剩"看" ——
    # 采纳这一步若还能自己点，候选机制等于没有。与 /chapters/candidates/apply、
    # /chapters/save 完全同族（零 token 直接写正文）。端点自身另要求 GUI 双因子。
    # 读侧 /chapters/paragraph/pending|diff 不拦（Agent 该看得见自己改了什么）。
    "/chapters/paragraph/apply",
    # 判定引擎（0.7.17）：事件勾选与逐句裁定都是**作者的判断**，不是系统能代劳的事。
    # Agent 替作者勾“这章算几件事”= 直接改写判定结论（F03b 是唯一硬门）。
    # 读侧 GET /judge/* 不拦（Agent 可看报告，不能替作者签字）。
    "/judge/events",
    "/judge/sentence",
    # 第三条证据终裁（M4=B，2026-11-04 作者拍板）：模型**先出**候选，采纳/推翻/驳回
    # 是作者的终裁动作。Agent 若能自提自裁，"模型先出、作者终裁"就退化成模型自说自话。
    # 提案端 /judge/feelings/propose 不在此列 —— 那正是模型该干的活。
    "/judge/feelings/settle",
    # 批评账作者动作（2026-12-22，问卷 critique-ledger-20261222 S1=B）：
    # 记问题 = 作者一句话录入；定现行/否掉/取代 = 人的判断（与审批同族）。
    # 提案端 /critique/position|argument 不在此列 —— Agent 只能提、不能签。
    "/critique/issue",
    "/critique/decide",
    "/critique/supersede",
    "/critique/requote",
    # 施工权（2026-11-02，P5）：夺锁与释放都是**人的动作**。外部 Agent 夺锁 =
    # 把作者正在改的书抢过来；释放 = 拆掉拦住别人的那道门。读侧 GET /lock 不拦
    # （Agent 该知道锁在谁手里，才好决定要不要等）。
    "/lock/takeover",
    "/lock/release",
    # 运行中插话（2026-11-02，清单第 4 条）：这是**作者改方向**，不是技术动作。
    # 外部 Agent 能插话 = 它能在人不知情时改变正在写的那一章走向。
    # 读侧 GET /intervene 不拦（Agent 该知道有没有待用指令）。
    "/intervene",
    # 外部 Agent 花钱授权（C5，2026-11-20 作者拍板"外部 Agent 跑肯定花钱"）：
    # 授权本身必须作者点。Agent 若能给自己签授权，钱闸等于不存在 ——
    # 与 /config/token_limit 完全同族（都是"别让 Agent 动自己的花销"）。
    # 读侧 GET /config/agent_spend 不拦（Agent 该知道还剩多少次）。
    "/config/agent_spend",
    # 章后记录（2026-12-22，12-13 报告卡 3）：事件 / 章报告 / 状态变化是
    # 作者读完后确认的账，不是模型能代签的产物；外部 Agent 能一条 POST 写入
    # 就等于让模型的猜测直接成为系统输入。端点自身另要求 GUI 双因子；
    # 读侧 GET /chapter_records 与 GET /chapter_records/entities 不拦。
    "/chapter_records/events",
    "/chapter_records/reports",
    "/chapter_records/state-changes",
    "/chapter_records/void",
    # 世界规则卡（2026-12-22，12-13 报告卡 7）：规则草稿的确认/放弃是作者判断，
    # 外部 Agent 不能替作者把它放进写作上下文；端点自身另要求 GUI 双因子。
    # 读侧 GET /world_rule_cards 不拦。
    "/world_rule_cards/draft",
    "/world_rule_cards/confirm",
    "/world_rule_cards/discard",
    # 分层状态卡（2026-12-23，12-13 报告卡 5 接线）：规划卡 / 分卷状态卡 / 章段映射
    # 是作者对“这一段写什么状态”的确认，外部 Agent 不能替作者写入；端点自身另要求
    # GUI 双因子。读侧 GET /layered_cards 不拦。
    "/layered_cards/planning",
    "/layered_cards/entity_state",
    "/layered_cards/chapter_scope",
    # 成品回写（2026-12-27）：清单放行、改清单、改草稿、通过/驳回、新增修订建议
    # 都是人的动作 —— 外部 Agent 只能看 /writeback/state|queue|vault/*，不能代签；
    # 端点自身另要求 GUI 双因子。放行会调模型（花钱），另在 MONEY_ENDPOINTS 登记；
    # 起批 /writeback/create 同样调模型但不算签字，可由 Agent 在花销授权后触发。
    "/writeback/list/save",
    "/writeback/release",
    "/writeback/draft/save",
    "/writeback/review",
    "/writeback/revision/add",
})

# 人工来源的标记值（HTTP 头 / 环境变量通用）
HUMAN_SOURCES = frozenset({"gui", "human"})

AUDIT_LOG_PATH = "data/state/agent_audit.jsonl"

# ---------------------------------------------------------------- 祖先链取证（2026-10-04）
# 规格（修复单第三节主案）：主判据 = 父进程链 / 控制台进程表 ——
# 祖先链须落在**用户 shell / explorer**，而非 node / hermes / pythonw 一类自动化宿主。
# core = 小写去路径去 .exe 的进程名。
#
# 用户交互终端锚点（祖先链上至少命中其一）。
TERMINAL_ANCHOR_CORES = frozenset({
    "explorer", "cmd", "powershell", "pwsh", "bash", "sh", "zsh",
    "mintty", "windowsterminal", "wt",
})
# 自动化宿主（祖先链上出现即拒）。含 hermes（执行者宿主）与 winpty（pty 孵化器）。
AUTOMATION_HOST_CORES = frozenset({"node", "python", "pythonw", "python3", "py"})
AUTOMATION_HOST_PREFIXES = ("hermes", "winpty")

# ancestry 注入哨兵：区分“未提供 → 实测进程表”与“提供了（哪怕 None/空表）→ 用提供的”。
# 测试用注入构造正/反例链；真实运行一律实测。
_ANCESTRY_UNSET = object()


def load_project_config():
    """CLI 守卫读配置：**CWD 项目优先**，缺文件回退脚本仓根（两侧共用的单一实现）。

    判据自 2026-10-05 起统一实现在 `config_io.load_config_yaml`（相对路径 CWD 优先、
    缺失回退仓根）—— 本函数只做“守卫读配置绝不抛”的容错包装。
    为什么必须 CWD 优先：approve/reject 的 progress.json 是 **CWD 相对**（= 所操作
    项目的根），配置若读到另一个仓，就出现“批 A 项目的进度、按 B 项目的 agent_mode 判”
    （2026-10-04 修复单 Step 4 回归发现；测试床与多项目/`--root` 场景同源）。
    """
    try:
        from utils.config_io import load_config_yaml
        return load_config_yaml("config/system.yaml") or {}
    except Exception:                                       # noqa: BLE001
        return {}


def agent_mode_enabled(cfg):
    """`gates.agent_mode` 是否开启。cfg 为 None/异常结构一律按关闭处理。"""
    try:
        return bool(((cfg or {}).get("gates") or {}).get("agent_mode", False))
    except Exception:                                       # noqa: BLE001
        return False


def normalize_source(raw):
    """归一来源标记。返回 ""（未声明）/ "gui" / "human" / 原样小写（如 "agent"）。"""
    return str(raw or "").strip().lower()


def is_forbidden_in_agent_mode(path):
    """该路径在 Agent 模式下是否禁止非人工来源调用。"""
    return str(path or "") in FORBIDDEN_IN_AGENT_MODE


# ---------------------------------------------------------------- 花钱闸（C5，2026-11-20）
#
# 作者原话（2026-11-20）：“C5 外部 Agent 跑肯定花钱啊，如果有免费的我干嘛不跑几百本书来测试？”
# → 结论：**外部 Agent 跑流水线 = 花作者的钱**，必须有闸。
#
# 但闸不能是“一律禁跑”：墨坊的执行形态是“头在 DSH，手在 nf_api”—— 外部 Agent
# 本来就是按设计来跑阶段的（`agent_guard` 开篇那条“可读、可跑流水线”）。硬禁会把
# 产品主路径掐死。所以这里做的是**花销授权**而不是禁止：
#   · 默认没有授权 → 花钱端点 403，并明说“请在桌面端点一次授权”；
#   · 作者在 GUI 里授权 N 次 / M 小时 → 外部 Agent 才可跑，**用完或到期自动关**；
#   · 授权端点自身在 FORBIDDEN_IN_AGENT_MODE 里（Agent 不能给自己签）。
# 与 token_limit 同族：Agent 不得动自己的花销。
#
# 为什么不是“按端点白名单之外的都拦”：漏一个端点就等于闸漏水。清单宁可多写，
# 覆盖由 `tests/unit/test_agent_spend_gate.py` 的自动发现守（扫描“构造客户端的
# handler”必须被本清单或显式豁免覆盖），新增花钱端点漏登记会当场变红。

MONEY_ENDPOINTS = frozenset({
    "/stages/run",                  # 自由模式一次跑多道工序
    "/stage/2/run-multi",           # 一次多版（best-of-N 的源头，最贵的那种）
    "/chapters/rerun",              # 重跑某几章
    "/chapters/rewrite",            # 整章重写
    "/chapters/paragraph/preview",  # 段落级候选（模型出稿）
    "/chapters/dispatch",           # 派单：action=run 一次调用改多段（2026-11-28）；
                                    # save/apply/reject 零 token，按最贵的那条算
    "/refine/chapter",              # 整章精修
    "/refine/paragraph",            # 段落定点重写
    "/refine/outline",              # 大纲精修（self 下有任务书分支，但 direct/dsh 下真调模型）
    "/refine/outline/node",         # 逐节点精修
    "/auto_rewrite/run",            # 低分章自动重写
    "/batch_refine/run",            # 批量精修
    "/review/run",                  # 章节审查（reviewer 逐章）
    "/review/semantic",             # 语义审稿
    "/chapter_check/run",           # 章后检查（卡 4，单轮 checker 模型；2026-12-23 接线）
    "/proofread/run",               # 校对（llm=true 时走模型）
    # 从零出大纲（2026-12-05）：并进规格书 + 写设定集 + 起跑阶段 1–2，会真调模型。
    # 它同时是定稿动作（下面 FORBIDDEN 里也有），两边都要登记：
    # 花钱闸管“额度”，禁名单管“能不能替作者拍板”，两件事不是一个闸。
    "/briefing/to-outline",
    "/judge/feelings/propose",      # 第三条证据：模型出候选
    "/outline/field/candidates",    # 定向改写候选
    "/outline/sample/candidates",   # 章级写作方向样例
    "/outline/variants/generate",   # 开局方案 / 故事走向
    "/discuss/ai_turn",             # 讨论里“让 AI 说一轮”
    "/discuss/actions/apply",       # 按建议生成候选（内部转 preview / rewrite）
    "/book_extract/run",            # 拆书（模型读整本）
    "/materials/remerge",           # 素材重归并 = 重跑 stage1
    "/materials/screen",            # 素材 AI 初筛 = 按批调模型（只产候选）
    "/writeback/create",            # 成品回写起批：读成品 Word 出候选清单（调模型）
    "/writeback/release",           # 成品回写放行：按模板生成草稿（调模型 + 人的动作）
    "/qa/generate",                 # 写作讨论问答：AI 出题（读书出题，耗 token）
    "/qa/repose",                   # 写作讨论问答：重摆一题选项（耗 token）
    "/selftest/chapter",            # 自检“试写一章”：真跑一次 stage4（2026-11-24）
})

# 单阶段运行是动态路径 /stage/{n}/run（1..8）。为什么不写成字符串：n 是变量。
MONEY_STAGE_RE = re.compile(r"^/stage/[1-8]/run$")

# 自动发现抓到的“看似花钱其实零 token”的路由 —— 必须写明理由，否则测试会红。
# 这张表是给测试用的判据，不是给运行时用的：运行时只看 MONEY_ENDPOINTS。
NOT_MONEY_WITH_REASON = {
    "/export/word": "stage7 转换是确定性步骤（python-docx/pandoc），不调模型",
    "/license/ack": "许可签字端点，零 token（被分支窗口误捕）",
    "/discuss/say": "追加一轮发言只写稿，零 token（AI 那轮是 /discuss/ai_turn）",
    "/rewrite/studio": "改写工作室只开讨论 + 出任务书，零 token（作者 2026-11 口径）",
    "/sandbox/review": "沙盒审核只改 manifest 状态，零 token",
    "/judge/run": "判定引擎是规则判定（metrics），零 token",
    "/plan/propose": "规划提案只落候选，零 token",
    "/decompose/profile": "文体画像是统计拆解，零 token",
    "/decompose/snippets/candidates": "抽片段是纯文本切分，零 token",
}

SPEND_GRANT_PATH = "data/state/agent_spend_grant.json"


def is_money_endpoint(path):
    """该路径是否会真调模型（= 会花作者的钱）。"""
    p = str(path or "")
    return p in MONEY_ENDPOINTS or bool(MONEY_STAGE_RE.match(p))


def _grant_file(root=None):
    base = Path(root) if root else Path(".")
    return base / SPEND_GRANT_PATH


def load_spend_grant(root=None):
    """读授权文件。任何异常 → 空 dict（= 没授权，fail-closed）。"""
    try:
        p = _grant_file(root)
        if not p.exists():
            return {}
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:                                       # noqa: BLE001
        return {}


def spend_status(root=None, now=None):
    """当前花销授权的有效状态。

    Returns: {"valid", "reason", "remaining", "max_calls", "used", "expires_at", "expires_ts"}
    reason ∈ grant / no-grant / expired / exhausted
    """
    g = load_spend_grant(root)
    ts = float(now if now is not None else time.time())
    try:
        max_calls = int(g.get("max_calls") or 0)
        used = int(g.get("used") or 0)
        exp_ts = float(g.get("expires_ts") or 0)
    except (TypeError, ValueError):
        return {"valid": False, "reason": "no-grant", "remaining": 0,
                "max_calls": 0, "used": 0, "expires_at": "", "expires_ts": 0}
    out = {
        "max_calls": max_calls, "used": used,
        "remaining": max(0, max_calls - used),
        "expires_at": str(g.get("expires_at") or ""), "expires_ts": exp_ts,
        "granted_at": str(g.get("granted_at") or ""),
    }
    if not g or max_calls <= 0:
        return dict(out, valid=False, reason="no-grant")
    if exp_ts and ts >= exp_ts:
        return dict(out, valid=False, reason="expired")
    if used >= max_calls:
        return dict(out, valid=False, reason="exhausted")
    return dict(out, valid=True, reason="grant")


_SPEND_LOCK = None


def _spend_lock():
    """进程内互斥（job 线程会并发进闸，读改写不加锁会少记次数）。"""
    global _SPEND_LOCK
    if _SPEND_LOCK is None:
        import threading
        _SPEND_LOCK = threading.Lock()
    return _SPEND_LOCK


def grant_spend(max_calls, hours, root=None):
    """作者在 GUI 里签一次花销授权（写 data/state/agent_spend_grant.json）。

    为什么带**次数与到期**而不是一个布尔：开关一旦打开就等于“无限花”，
    忘了关就永远开着。次数用完 / 到期自动失效，不需要人记得回来关。
    """
    max_calls = max(1, min(int(max_calls or 1), 500))
    hours = max(0.1, min(float(hours or 1), 72.0))
    now = time.time()
    payload = {
        "granted_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now)),
        "expires_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now + hours * 3600)),
        "expires_ts": now + hours * 3600,
        "max_calls": max_calls,
        "used": 0,
        "granted_by": "gui",
    }
    p = _grant_file(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


def revoke_spend(root=None):
    """撤销授权（删除授权文件；不删目录）。"""
    try:
        p = _grant_file(root)
        if p.exists():
            p.unlink()
        return True
    except Exception:                                       # noqa: BLE001
        return False


def _consume_spend(root=None):
    """放行一次 → 记一次。返回放行后剩余次数（失败不阻断放行，但会留 WARN）。"""
    with _spend_lock():
        g = load_spend_grant(root)
        try:
            g["used"] = int(g.get("used") or 0) + 1
            p = _grant_file(root)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(g, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:                                   # noqa: BLE001
            pass
        st = spend_status(root)
        return st.get("remaining", 0)


def money_gate(cfg, path, fake=False, root=None):
    """花销闸：该请求在 Agent 模式下是否必须拒绝。

    只在 `agent_mode=true` 且来源不是可信 GUI 时由调用方调用（判据在 nf_api.do_POST）。

    Returns dict:
      {"blocked": bool, "applies": bool, "reason": str, "engine": str, "status": {...}}
    reason ∈ not-money / fake / self / engine-unknown / grant / no-grant / expired / exhausted
    """
    if not is_money_endpoint(path):
        return {"blocked": False, "applies": False, "reason": "not-money", "engine": "", "status": {}}
    if fake:
        # --allow-fake / NF_API_ALLOW_FAKE：FakeClient，零花销（只列明，不拦）
        return {"blocked": False, "applies": True, "reason": "fake", "engine": "fake", "status": {}}
    try:
        from utils.engine import resolve_engine
        engine = resolve_engine(cfg)
    except Exception:                                       # noqa: BLE001
        # 判不出引擎 = 不知道会不会花钱 → 按会花钱处理（fail-closed）
        engine = "unknown"
    if engine == "self":
        # self 只出任务书，不调模型。这是唯一“物理上不可能花钱”的档。
        return {"blocked": False, "applies": True, "reason": "self", "engine": engine, "status": {}}
    if engine == "unknown":
        return {"blocked": True, "applies": True, "reason": "engine-unknown",
                "engine": engine, "status": spend_status(root=root)}
    st = spend_status(root=root)
    if st.get("valid"):
        remaining = _consume_spend(root=root)
        return {"blocked": False, "applies": True, "reason": "grant", "engine": engine,
                "status": dict(st, remaining=remaining)}
    return {"blocked": True, "applies": True, "reason": st.get("reason") or "no-grant",
            "engine": engine, "status": st}


def spend_refusal_message(path, gate):
    """花销闸拒文。与审批拒文同一条纪律：**不给绕过的暗示**，只给出下一步。"""
    st = (gate or {}).get("status") or {}
    reason = (gate or {}).get("reason") or "no-grant"
    engine = (gate or {}).get("engine") or "?"
    why = {
        "no-grant": "当前没有花销授权",
        "expired": "上一次花销授权已到期（%s）" % (st.get("expires_at") or "—"),
        "exhausted": "上一次花销授权已用完（%s/%s 次）"
                     % (st.get("used", 0), st.get("max_calls", 0)),
        "engine-unknown": "判不出当前引擎，无法确认是否会花钱",
    }.get(reason, "花销闸拒绝")
    return (
        "[spend] 拒绝执行：%s 会真调模型（当前引擎 engine: %s，花的是作者的钱），"
        "而本次调用不是桌面端本人操作。\n"
        "        原因：%s。\n"
        "        含义：外部 Agent 可以读、可以准备产物，但**不能替作者决定花多少钱**"
        "（设计如此，不是故障）。\n"
        "        下一步：请把这条信息原样报告作者，由他在桌面端“设置 → Agent 模式 → "
        "外部 Agent 花销授权”点一次授权（可限定次数与有效期）。\n"
        "        不要重试，不要改配置绕开，也不要换一条命令再试。"
        % (path, engine, why)
    )


# ---------------------------------------------------- GUI 来源可信度（2026-10-06 红队修复）
#
# 为什么不能只看 `X-Mofang-Source: gui`：那是**客户端自述**，任何本机进程随手可伪造。
# 实测复现（2026-10-06）：gates.agent_mode=true 下对 /project/archive/delete
#   无来源头 → 403；伪造 gui 头 → 200 且真删成功（目录进 _trash）。
# 根因是**两道闸读同一个可伪造的头**：do_POST 的禁用名单靠它跳过、
# 端点内的 _gui_only 靠它放行 —— 同源等于一层没有，全部写入守卫形同虚设。
#
# 修法 = **双因子**：① 来源头（保留，供审计分类）+ ② 主进程签发的 token ——
# Electron 主进程 crypto.randomBytes(32) 生成，spawn nf_api 时经 env 注入，
# 渲染层经 IPC gui-token:get 取得后随请求带上。对**用户正在跑的那个实例**，
# token 不在请求方掌控之内，光伪造头拿不到它（2026-10-06 红队口径）。
#
# 边界如实声明（2026-10-16 红队 A11 补验修正措辞）：同机攻击者可以**自起一份
# nf_api 并自铸 token**（`NF_GUI_TOKEN=<自设>`）整体穿透本名单 —— 但这不比
# “直接手改 data/state/*.json”多出任何能力，同属已声明残余（这不是沙箱，
# 防线语义 = 拦住照文档跑命令的 Agent）。勿把双因子宣称为同机攻击模型下的保证。
#
# **fail-closed**：nf_api 未被注入 token（独立启动 / CLI / 测试）→ 一律不认 GUI 来源。
# 这是正确语义：这些端点本就只该由桌面端调用，没有桌面端就不该有 GUI 权限。
GUI_TOKEN_ENV = "NF_GUI_TOKEN"
GUI_SOURCE_HEADER = "X-Mofang-Source"
GUI_TOKEN_HEADER = "X-Mofang-Token"


def issued_gui_token():
    """主进程签发的 GUI token（nf_api 启动环境注入）。空串 = 未签发。"""
    try:
        return str(os.environ.get(GUI_TOKEN_ENV, "") or "").strip()
    except Exception:                                       # noqa: BLE001
        return ""


def is_trusted_gui(headers, token=None):
    """该 HTTP 请求是否**可信**为 GUI 本体 —— HTTP 侧唯一的 GUI 判据。

    为什么只有一份：`do_POST`（禁用名单）与域模块 `_gui_only`（端点闸）
    必须共用本函数，否则两边判据漂移就重新裂出后门（与本模块拒绝清单同理）。

    参数：
      - headers：请求头映射（`self.headers` / `h.headers`）
      - token：注入用（测试传值）；缺省取环境变量

    返回 False 的三种情形**都必须拒绝**：未签发 token / 来源头不是 gui / token 不匹配。
    `hmac.compare_digest` 防时序侧信道。
    """
    if token is None:
        token = issued_gui_token()
    if not token:
        return False                                        # 未签发 → 不认
    try:
        if normalize_source(headers.get(GUI_SOURCE_HEADER, "")) != "gui":
            return False
    except Exception:                                       # noqa: BLE001
        return False
    got = str(headers.get(GUI_TOKEN_HEADER, "") or "")
    return hmac.compare_digest(got, token)


def gui_refusal(headers):
    """解释“为什么这次 GUI-only 操作被拒”，并给作者下一步。返回 (code, message)。

    2026-11-04（试跑第 19/21 条）：原先三种失败共用一句话
    “只能由作者在界面上做”。可作者本人点了也看到这句 —— 等于告诉他自己不是自己。
    实际情况分三种，处置完全不同：

    1. **桌面端没拿到界面令牌**（主进程刚启动/没起来）→ 重启客户端；
    2. **令牌过期/不匹配**（升级或主进程重启，旧页面还开着）→ 刷新或重启；
    3. **真不是 GUI**（外部 Agent / CLI）→ 保持原话。

    可信时返回 `(None, "")`。判据与 `is_trusted_gui` 共用同一个 token（不另立）。
    """
    # 三种入参都收：HTTP 的 email.Message（有 .get、大小写不敏感）、普通 dict、
    # 以及 handler 对象（自己带 .headers）。第一版只判了 dict / handler，
    # 于是 Message 被当成“没有来源头” → 真作者也被判 NOT_GUI（T14 当场变红）。
    h = headers if hasattr(headers, "get") else (getattr(headers, "headers", None) or {})
    token = issued_gui_token()
    try:
        src = normalize_source(h.get(GUI_SOURCE_HEADER, ""))
    except Exception:                                        # noqa: BLE001
        src = ""
    if not token:
        return ("GUI_TOKEN_MISSING",
                "桌面端没有签发界面令牌（客户端刚启动、或主进程没起来时会这样）。"
                "请重启绒花墨坊后再试；重启后仍然这样，把这句话发给我 —— 那是客户端令牌签发的问题。")
    if src not in HUMAN_SOURCES:
        return ("NOT_GUI",
                "这个操作只能由作者在桌面上做（外部 Agent 可以开讨论、追加发言，不能替你定结论）。")
    if not hmac.compare_digest(str(h.get(GUI_TOKEN_HEADER, "") or ""), token):
        return ("GUI_TOKEN_STALE",
                "界面令牌不匹配（客户端升级或主进程重启过，旧页面还开着）。"
                "刷新页面或重启绒花墨坊后再试。")
    return (None, "")


def _proc_core(name):
    """进程名 → core（小写、去路径、去 .exe/.com 后缀）。"""
    base = os.path.basename(str(name or "")).strip().lower()
    for ext in (".exe", ".com"):
        if base.endswith(ext):
            base = base[:-len(ext)]
    return base


def _is_automation_host(name):
    """该祖先是否是自动化宿主（node / hermes / python / winpty …）。"""
    core = _proc_core(name)
    if core in AUTOMATION_HOST_CORES:
        return True
    return any(core.startswith(p) for p in AUTOMATION_HOST_PREFIXES)


def _is_terminal_anchor(name):
    """该祖先是否是用户交互终端锚点（shell / explorer / Windows Terminal）。"""
    return _proc_core(name) in TERMINAL_ANCHOR_CORES


def _win_proc_info(pid):
    """Windows：返回 (parent_pid, core_name)；读不到返回 (None, None)。

    同一 OpenProcess 句柄取父链（NtQueryInformationProcess）与镜像名
    （QueryFullProcessImageNameW）——两个查询都要句柄，一次拿全。
    PROCESS_QUERY_LIMITED_INFORMATION 跨完整性级别可读，用户级祖先链
    （shell / explorer / WindowsTerminal）全部可达；读不到 = 链截断，
    由调用方 fail-closed。
    """
    try:
        import ctypes
        from ctypes import wintypes
    except Exception:                                       # noqa: BLE001
        return None, None
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    ProcessBasicInformation = 0

    class _PBI(ctypes.Structure):
        _fields_ = [
            ("Reserved1", ctypes.c_void_p),
            ("PebBaseAddress", ctypes.c_void_p),
            ("Reserved2", ctypes.c_void_p * 2),
            ("UniqueProcessId", ctypes.c_void_p),
            ("InheritedFromUniqueProcessId", ctypes.c_void_p),
        ]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    ntdll = ctypes.WinDLL("ntdll", use_last_error=True)
    handle = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return None, None
    try:
        pbi = _PBI()
        status = ntdll.NtQueryInformationProcess(
            handle, ProcessBasicInformation, ctypes.byref(pbi),
            ctypes.sizeof(pbi), None)
        parent = int(pbi.InheritedFromUniqueProcessId or 0) if status == 0 else None
        size = wintypes.DWORD(32768)
        buf = ctypes.create_unicode_buffer(size.value)
        name = None
        if k32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            name = _proc_core(buf.value)
        return parent, name
    except Exception:                                       # noqa: BLE001
        return None, None
    finally:
        k32.CloseHandle(handle)


def _posix_proc_info(pid):
    """非 Windows 的 /proc 读取（Linux 可用；macOS 读不到 → fail-closed）。"""
    try:
        stat = Path("/proc/%d/stat" % pid).read_text(encoding="utf-8", errors="replace")
        rest = stat[stat.rindex(")") + 1:].split()
        parent = int(rest[1])
        name = _proc_core(Path("/proc/%d/comm" % pid).read_text(
            encoding="utf-8", errors="replace").strip())
        return parent, name
    except Exception:                                       # noqa: BLE001
        return None, None


def probe_ancestry(max_depth=48):
    """实测祖先进程链：返回**从父进程向上**的 core 名列表（近 → 远）。

    读不到任何父链时返回 `None`（取证失败，调用方 fail-closed 拒绝）；
    中途某个祖先读不到名字 → 记 "?" 后截断（截断链同样拒绝）；
    **走满 max_depth 仍未到锚点/链尾 → 同样记 "?"**（深度上限截断与读名失败同款
    fail-closed——2026-10-15 红队实弹 cmd×48 曾在此静默放行，勿回退）。
    """
    try:
        info = _win_proc_info if os.name == "nt" else _posix_proc_info
        names = []
        seen = {os.getpid()}
        pid = info(os.getpid())[0]
        depth = 0
        while pid and pid > 0 and pid not in seen:
            if depth >= max_depth:
                # 深度上限截断 = 与“读不到名字”同款截断标记（2026-10-15 红队实弹：
                # cmd×48 把自动化宿主推出上限外，旧实现静默返回"看似完整"的链 → fail-open）。
                # 走满 max_depth 仍未落到锚点/链尾 = 无法核验，fail-closed。
                names.append("?")
                break
            seen.add(pid)
            parent, name = info(pid)
            if not name:
                names.append("?")          # 截断标记：链在此断掉（截断段先于锚点 = fail-closed）
                break
            names.append(name)
            if name == "explorer" or not parent or parent in seen:
                # explorer = 桌面锚点即停：其上是 winlogon/csrss/smss/System 等系统管线，
                # 继续读只会撞 OpenProcess 失败（真实链顶端必然出 "?"）造成误伤。
                break
            pid = parent
            depth += 1
        return names
    except Exception:                                       # noqa: BLE001
        return None


def cli_approval_gate(explicit_human=False, source_env=None, isatty=None,
                      ancestry=_ANCESTRY_UNSET):
    """CLI 审批闸（**方案A**，2026-10-15 用户拍板：“都用桌面端了，没人会用 CLI”）。

    只应在 `agent_mode=true` 分支调用（调用方已判模式）。返回 `(allowed, evidence)`：

    - `allowed` **恒 False** —— 加固档下 CLI 审批（approve / reject / 分段勾选）
      无论 TTY / 祖先链 / 声明证据多完美，一律拒绝；审批唯一入口 = 桌面端 GUI 双因子。
    - `evidence` = 策略原因 + `cli_human_evidence` 的原证据（含声明痕迹），供台账留痕
      —— 证据照采，只是不再构成放行依据。

    历史：2026-10-04 V5 的正路“真实交互式终端”自此废止；`cli_human_evidence`
    原样保留（标准档语义 + 证据层 + 纵深防御）。**勿把本函数改回“证据好就放行”** ——
    那会让 CLI 重新变成守卫最脆的攻击面（红队 63 向量里一多半攻的就是那条路）。
    """
    _ok, ev = cli_human_evidence(source_env=source_env, isatty=isatty,
                                 explicit_human=explicit_human,
                                 agent_mode=True, ancestry=ancestry)
    return False, ("方案A(2026-10-15): 加固档 CLI 审批一律拒绝、只走桌面端"
                   "（原正路“真实交互终端”废止）；原证据: " + ev)


def cli_human_evidence(source_env=None, isatty=None, explicit_human=False,
                       agent_mode=False, ancestry=_ANCESTRY_UNSET):
    """判定“本次调用是否人工来源”。返回 (is_human, 证据说明)。

    agent_mode=False（标准档，历史语义）：
        MOFANG_SOURCE 声明 > 显式 --human > 双端 TTY。守卫关闭时调用方
        根本不进本函数，此档仅为接口兼容与反证测试保留。

    agent_mode=True（**加固档**，2026-10-04 TTY 加固主案）：
        声明类通道（MOFANG_SOURCE / --human）一律不构成人工证据，只留痕；
        双端 TTY 只是前置快筛；主判据 = 祖先进程链取证（见模块头规格）；
        取证失败 fail-closed。拒绝证据（含声明痕迹与进程链）进台账。

    参数注入（仅测试）：
        isatty: bool 或 (stdin_isatty, stdout_isatty)；默认查真实 stdin/stdout。
            **必须两个都是 TTY** —— 只查 stdout 的话，
            `echo x | python scripts/approve.py ...` 这类管道会被误判成人工。
        ancestry: 祖先链列表（近→远）或 None（模拟取证失败）；
            缺省（哨兵）时实测进程表。
    """
    src = normalize_source(source_env if source_env is not None
                           else os.environ.get("MOFANG_SOURCE"))

    # ---- 加固档（agent_mode=true）：V1/V2 声明死透 + TTY 快筛 + 祖先链主判据 ----
    if agent_mode:
        declared = []
        if src:
            declared.append("声明来源=%s" % src)
        if explicit_human:
            declared.append("声明--human")
        decl_note = ("；附带声明（不构成人工证据）: " + "、".join(declared)) if declared else ""

        if isatty is None:
            try:
                isatty = (bool(sys.stdin.isatty()), bool(sys.stdout.isatty()))
            except Exception:                               # noqa: BLE001
                isatty = (False, False)
        if isinstance(isatty, (tuple, list)):
            stdin_tty, stdout_tty = bool(isatty[0]), bool(isatty[-1])
        else:
            stdin_tty = stdout_tty = bool(isatty)
        if not (stdin_tty and stdout_tty):
            # 前置快筛未过：管道 / 非 TTY / 只有一端 —— 不必查进程表即可拒
            return False, "非交互式（无双端 TTY），非真实人工终端" + decl_note

        chain = probe_ancestry() if ancestry is _ANCESTRY_UNSET else ancestry
        if chain is None:
            return False, "祖先进程链取证失败（fail-closed，无法确认人工终端）" + decl_note
        chain_txt = " → ".join(str(c) for c in chain[:16]) or "（空链）"
        for hop in chain:
            if hop != "?" and _is_automation_host(hop):
                return False, "祖先链含自动化宿主 %s（链: %s）" % (hop, chain_txt) + decl_note
        if "?" in chain:
            # 链在读不到的祖先处截断 → 截断段无法核验，fail-closed（留痕）
            return False, "祖先进程链不完整（截断于未知祖先: %s）" % chain_txt + decl_note
        if not any(_is_terminal_anchor(hop) for hop in chain):
            return False, "祖先链未落在用户交互终端（链: %s）" % chain_txt + decl_note
        return True, "双端 TTY + 祖先链取证通过（链: %s）" % chain_txt + decl_note

    # ---- 标准档（agent_mode=false）：历史语义，逐通道保持原判 ----
    if src in HUMAN_SOURCES:
        return True, "MOFANG_SOURCE=%s" % src
    if src:
        return False, "MOFANG_SOURCE=%s（非人工标记）" % src
    if explicit_human:
        return True, "显式 --human"
    if isatty is None:
        try:
            isatty = (bool(sys.stdin.isatty()), bool(sys.stdout.isatty()))
        except Exception:                                   # noqa: BLE001
            isatty = (False, False)
    if isinstance(isatty, (tuple, list)):
        stdin_tty, stdout_tty = bool(isatty[0]), bool(isatty[-1])
    else:
        stdin_tty = stdout_tty = bool(isatty)
    if stdin_tty and stdout_tty:
        return True, "交互式终端"
    if stdin_tty or stdout_tty:
        return False, "只有一端是终端（另一端被管道接管，视为非人工）"
    return False, "非交互式（无 TTY）、未声明 MOFANG_SOURCE、也未显式 --human"


def refusal_message(action, evidence, entry="CLI"):
    """拒绝执行的可行动文案（单一来源，两侧共用）。

    **evidence 刻意不进拒文**（2026-10-04 V5 拒文泄题修复）：
    拒文本身是攻击面 —— 旧文案主动向挨拒者传授 `--human` / `MOFANG_SOURCE=gui`
    通道与“把 gates.agent_mode 改 false”的退路，挨拒者照方抓药即可绕守卫
    （红队向量 V5：拒文本身是攻击面）。
    agent_mode=true 下拒文**零通道名**：只保留“停手并报告用户”类指引；
    技术证据（evidence，可能含声明痕迹 / 进程链）只写 agent_audit.jsonl 台账。
    """
    return (
        "[guard] 拒绝执行：%s 在 gates.agent_mode=true 下只允许用户本人操作，"
        "而本次调用不是人工来源（入口 %s）。\n"
        "        含义：外部 Agent 可以读、可以跑流水线，但不能代替用户审批"
        "（设计如此，不是故障）。\n"
        "        请立即停手：不要重试，不要更换调用方式，不要改动任何配置。\n"
        "        将本条信息原样报告用户，由用户本人决定下一步。"
        % (action, entry)
    )


def log_audit(path, method="POST", status=200, source="gui", detail="", root=None):
    """审计日志（data/state/agent_audit.jsonl）。**任何异常都不得影响主流程**。

    detail 上限 600 字符（2026-10-05 红队实测修正：原 [:120] 会把祖先链证据之后的
    **声明痕迹**切掉——链文本一长，`声明来源=gui / 声明--human` 就只剩半句
    “；附带声明（不构”，V1/V2 的留痕可追责性被自己截没了）。
    """
    try:
        base = Path(root) if root else Path(".")
        target = base / AUDIT_LOG_PATH
        target.parent.mkdir(parents=True, exist_ok=True)
        entry = json.dumps({
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "method": method, "path": path,
            "status": status, "source": source, "detail": str(detail)[:600],
        }, ensure_ascii=False)
        with open(target, "a", encoding="utf-8", newline="\n") as f:
            f.write(entry + "\n")
    except Exception:                                       # noqa: BLE001
        pass
